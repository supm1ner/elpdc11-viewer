// Windows SDK only. Run graph access on a single COM-initialized worker.
// The grabber copies at most one sample on a streaming thread; no disk or network.
#include <windows.h>
#include <dshow.h>
#include <dvdmedia.h>
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <memory>
#include <mutex>
#include <new>
#include <string>
#include <vector>

namespace {
constexpr size_t kMaxFrame = 32u<<20;
template<class T> struct Com {
    T* p=nullptr;
    Com()=default; Com(const Com&)=delete; Com& operator=(const Com&)=delete;
    ~Com(){reset();}
    void reset(){if(p){p->Release(); p=nullptr;}}
    T** put(){reset();return &p;}
    T* operator->()const{return p;}
    explicit operator bool()const{return p!=nullptr;}
};
void clear_media(AM_MEDIA_TYPE& mt) {
    if(mt.pbFormat) CoTaskMemFree(mt.pbFormat);
    if(mt.pUnk) mt.pUnk->Release();
    mt={};
}
void delete_media(AM_MEDIA_TYPE* mt){if(mt){clear_media(*mt);CoTaskMemFree(mt);}}
std::string utf8(const wchar_t* w){
    if(!w || !*w)return {};
    int n=WideCharToMultiByte(CP_UTF8,0,w,-1,nullptr,0,nullptr,nullptr);
    if(n<=1)return {};
    std::string r(static_cast<size_t>(n),'\0');
    WideCharToMultiByte(CP_UTF8,0,w,-1,r.data(),n,nullptr,nullptr);
    r.pop_back();return r;
}
std::string bag_string(IPropertyBag* b,LPCOLESTR key){
    VARIANT v;VariantInit(&v);std::string out;
    if(SUCCEEDED(b->Read(key,&v,nullptr)) && v.vt==VT_BSTR) out=utf8(v.bstrVal);
    VariantClear(&v);return out;
}
// Exact public COM ABI of the system Sample Grabber, omitted from newer SDK headers.
const CLSID grabber_clsid={0xc1f400a0,0x3f08,0x11d3,{0x9f,0x0b,0x00,0x60,0x08,0x03,0x9e,0x37}};
const CLSID null_clsid={0xc1f400a4,0x3f08,0x11d3,{0x9f,0x0b,0x00,0x60,0x08,0x03,0x9e,0x37}};
const IID grabber_iid={0x6b652fff,0x11fe,0x4fce,{0x92,0xad,0x02,0x66,0xb5,0xd7,0xc7,0x8f}};
const IID grabcb_iid={0x0579154a,0x2b53,0x4994,{0xb0,0xd0,0xe7,0x73,0x14,0x8e,0xff,0x85}};
struct GrabCB : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE SampleCB(double,IMediaSample*)=0;
    virtual HRESULT STDMETHODCALLTYPE BufferCB(double,BYTE*,long)=0;
};
struct GrabIf : IUnknown {
    virtual HRESULT STDMETHODCALLTYPE SetOneShot(BOOL)=0;
    virtual HRESULT STDMETHODCALLTYPE SetMediaType(const AM_MEDIA_TYPE*)=0;
    virtual HRESULT STDMETHODCALLTYPE GetConnectedMediaType(AM_MEDIA_TYPE*)=0;
    virtual HRESULT STDMETHODCALLTYPE SetBufferSamples(BOOL)=0;
    virtual HRESULT STDMETHODCALLTYPE GetCurrentBuffer(long*,long*)=0;
    virtual HRESULT STDMETHODCALLTYPE GetCurrentSample(IMediaSample**)=0;
    virtual HRESULT STDMETHODCALLTYPE SetCallback(GrabCB*,long)=0;
};
struct FrameSink final: GrabCB {
    std::atomic<ULONG> refs{1};std::mutex lock;std::vector<uint8_t> last;
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void** out) override {
        if(!out)return E_POINTER;*out=nullptr;
        if(id!=IID_IUnknown && id!=grabcb_iid)return E_NOINTERFACE;
        *out=static_cast<GrabCB*>(this);AddRef();return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return ++refs;}
    ULONG STDMETHODCALLTYPE Release() override {auto n=--refs;if(!n)delete this;return n;}
    HRESULT STDMETHODCALLTYPE SampleCB(double,IMediaSample*) override{return S_OK;}
    HRESULT STDMETHODCALLTYPE BufferCB(double,BYTE* p,long n) override {
        if(!p||n<1||static_cast<size_t>(n)>kMaxFrame)return S_OK;
        try{std::unique_lock<std::mutex> g(lock,std::try_to_lock); if(g.owns_lock())last.assign(p,p+n);} catch(...){}
        return S_OK;
    }
};
using DeviceCb=void (*)(void*,const char*,const char*);
using FrameCb=void (*)(void*,const uint8_t*,size_t);
struct Info {int32_t width,height;double fps;int32_t jpeg,bottom_up,stride;};
struct Prop {int32_t min,max,step,value,can_auto,can_manual,automatic;};
HRESULT devices(DeviceCb report,void* ctx,const char* match,IBaseFilter** result){
    Com<ICreateDevEnum> dev; HRESULT hr=CoCreateInstance(CLSID_SystemDeviceEnum,nullptr,CLSCTX_INPROC_SERVER,IID_ICreateDevEnum,reinterpret_cast<void**>(dev.put()));if(FAILED(hr))return hr;
    Com<IEnumMoniker> en;hr=dev->CreateClassEnumerator(CLSID_VideoInputDeviceCategory,en.put(),0);
    if(hr!=S_OK)return FAILED(hr)?hr:(match?VFW_E_NOT_FOUND:S_OK);
    Com<IMoniker> m;
    while(en->Next(1,m.put(),nullptr)==S_OK){
        Com<IPropertyBag> bag;hr=m->BindToStorage(nullptr,nullptr,IID_IPropertyBag,reinterpret_cast<void**>(bag.put()));if(FAILED(hr))continue;
        std::string label=bag_string(bag.p,L"FriendlyName"), id=bag_string(bag.p,L"DevicePath");
        if(id.empty()){LPOLESTR disp=nullptr;Com<IBindCtx> bc;if(SUCCEEDED(CreateBindCtx(0,bc.put())) && SUCCEEDED(m->GetDisplayName(bc.p,nullptr,&disp)) && disp){id=utf8(disp);CoTaskMemFree(disp);}}
        if(id.empty())continue;
        if(match && id==match)return m->BindToObject(nullptr,nullptr,IID_IBaseFilter,reinterpret_cast<void**>(result));
        if(report)report(ctx,id.c_str(),label.empty()?"USB Camera":label.c_str());
    }
    return match?VFW_E_NOT_FOUND:S_OK;
}
struct Session {
    Com<FrameSink> sink;
    Com<IGraphBuilder> graph;Com<ICaptureGraphBuilder2> builder;Com<IBaseFilter> source,filter,renderer;
    Com<GrabIf> grab;Com<IMediaControl> run;Com<IMediaEvent> event;
    Com<IAMVideoProcAmp> proc;Com<IAMCameraControl> camera;
    Info info{};
    ~Session(){if(run)run->Stop();if(grab)grab->SetCallback(nullptr,0);}
};
bool parse_video(AM_MEDIA_TYPE* mt,BITMAPINFOHEADER*& bmi,REFERENCE_TIME*& avg) {
    if(!mt||!mt->pbFormat)return false;
    if(mt->formattype==FORMAT_VideoInfo && mt->cbFormat>=sizeof(VIDEOINFOHEADER)){
        auto* v=reinterpret_cast<VIDEOINFOHEADER*>(mt->pbFormat);bmi=&v->bmiHeader;avg=&v->AvgTimePerFrame;return true;}
    if(mt->formattype==FORMAT_VideoInfo2 && mt->cbFormat>=sizeof(VIDEOINFOHEADER2)){
        auto* v=reinterpret_cast<VIDEOINFOHEADER2*>(mt->pbFormat);bmi=&v->bmiHeader;avg=&v->AvgTimePerFrame;return true;}
    return false;
}
bool configure(Session& s,int w,int h,int fps){
    Com<IAMStreamConfig> cfg;
    if(FAILED(s.builder->FindInterface(&PIN_CATEGORY_CAPTURE,&MEDIATYPE_Video,s.source.p,IID_IAMStreamConfig,reinterpret_cast<void**>(cfg.put()))))return false;
    int count=0,bytes=0;if(FAILED(cfg->GetNumberOfCapabilities(&count,&bytes))||count<=0||count>4096||bytes<int(sizeof(VIDEO_STREAM_CONFIG_CAPS))||bytes>65536)return false;
    std::vector<BYTE> caps(bytes); AM_MEDIA_TYPE* best=nullptr;double score=1e30;
    for(int i=0;i<count;++i){
        AM_MEDIA_TYPE* mt=nullptr;
        if(FAILED(cfg->GetStreamCaps(i,&mt,caps.data()))){delete_media(mt);continue;}
        BITMAPINFOHEADER* b=nullptr;REFERENCE_TIME* avg=nullptr;
        if(parse_video(mt,b,avg) && b->biWidth>0 && b->biWidth<=4096 && b->biHeight>=-4096 && b->biHeight<=4096 && b->biHeight!=0){
            auto* c=reinterpret_cast<VIDEO_STREAM_CONFIG_CAPS*>(caps.data());
            REFERENCE_TIME desired=10000000LL/fps, interval=*avg;
            if(c->MinFrameInterval>0 && c->MaxFrameInterval>=c->MinFrameInterval)
                interval=std::clamp(desired,c->MinFrameInterval,c->MaxFrameInterval);
            double diff=std::abs(double(b->biWidth)-w)+std::abs(double(std::abs(b->biHeight))-h);
            double rank=diff*100.0+(mt->subtype==MEDIASUBTYPE_MJPG?0.0:5.0)+(interval>0?std::abs(1e7/interval-fps):100.);
            if(rank<score){score=rank;delete_media(best);best=mt;mt=nullptr;if(interval>0)*avg=interval;}
        }
        delete_media(mt);
    }
    if(!best)return false;
    const bool mj=best->subtype==MEDIASUBTYPE_MJPG;
    HRESULT hr=cfg->SetFormat(best);delete_media(best);return SUCCEEDED(hr)&&mj;
}
#define TRY(X) do{HRESULT step=(X);if(FAILED(step))return step;}while(0)
HRESULT build(const char* id,int w,int h,int fps,bool force_rgb,Session& s) {
    TRY(devices(nullptr,nullptr,id,s.source.put()));
    TRY(CoCreateInstance(CLSID_FilterGraph,nullptr,CLSCTX_INPROC_SERVER,IID_IGraphBuilder,reinterpret_cast<void**>(s.graph.put())));
    TRY(CoCreateInstance(CLSID_CaptureGraphBuilder2,nullptr,CLSCTX_INPROC_SERVER,IID_ICaptureGraphBuilder2,reinterpret_cast<void**>(s.builder.put())));
    TRY(s.builder->SetFiltergraph(s.graph.p));TRY(s.graph->AddFilter(s.source.p,L"Document camera"));
    bool jpeg=configure(s,w,h,fps) && !force_rgb;
    TRY(CoCreateInstance(grabber_clsid,nullptr,CLSCTX_INPROC_SERVER,IID_IBaseFilter,reinterpret_cast<void**>(s.filter.put())));
    TRY(s.filter->QueryInterface(grabber_iid,reinterpret_cast<void**>(s.grab.put())));
    TRY(s.graph->AddFilter(s.filter.p,L"Frame sink"));
    AM_MEDIA_TYPE target{};target.majortype=MEDIATYPE_Video;target.subtype=jpeg?MEDIASUBTYPE_MJPG:MEDIASUBTYPE_RGB24;
    TRY(s.grab->SetMediaType(&target));TRY(s.grab->SetOneShot(FALSE));TRY(s.grab->SetBufferSamples(FALSE));
    TRY(CoCreateInstance(null_clsid,nullptr,CLSCTX_INPROC_SERVER,IID_IBaseFilter,reinterpret_cast<void**>(s.renderer.put())));
    TRY(s.graph->AddFilter(s.renderer.p,L"Null renderer"));
    TRY(s.builder->RenderStream(&PIN_CATEGORY_CAPTURE,&MEDIATYPE_Video,s.source.p,s.filter.p,s.renderer.p));
    AM_MEDIA_TYPE got{};TRY(s.grab->GetConnectedMediaType(&got));
    BITMAPINFOHEADER* b=nullptr;REFERENCE_TIME* avg=nullptr;
    if(!parse_video(&got,b,avg)||b->biWidth<=0||b->biWidth>4096||b->biHeight==0||b->biHeight>4096||b->biHeight< -4096){clear_media(got);return VFW_E_INVALIDMEDIATYPE;}
    jpeg=got.subtype==MEDIASUBTYPE_MJPG;
    if(!jpeg && (got.subtype!=MEDIASUBTYPE_RGB24 || b->biBitCount!=24)){clear_media(got);return VFW_E_INVALIDMEDIATYPE;}
    int height=std::abs(b->biHeight),stride=(b->biWidth*3+3)&~3;
    if(!jpeg && b->biSizeImage && b->biSizeImage%height==0 && b->biSizeImage/height>=static_cast<DWORD>(stride) && b->biSizeImage<=kMaxFrame)stride=static_cast<int>(b->biSizeImage/height);
    s.info={static_cast<int32_t>(b->biWidth),height,*avg>0?1e7/static_cast<double>(*avg):0.0,jpeg?1:0,b->biHeight>0?1:0,stride};clear_media(got);
    s.sink.p=new FrameSink;
    TRY(s.grab->SetCallback(s.sink.p,1));TRY(s.graph->QueryInterface(IID_IMediaControl,reinterpret_cast<void**>(s.run.put())));
    s.graph->QueryInterface(IID_IMediaEvent,reinterpret_cast<void**>(s.event.put()));
    s.source->QueryInterface(IID_IAMVideoProcAmp,reinterpret_cast<void**>(s.proc.put()));
    s.source->QueryInterface(IID_IAMCameraControl,reinterpret_cast<void**>(s.camera.put()));
    return s.run->Run();
}
long prop_id(int code){switch(code){case 0:return CameraControl_Exposure;case 1:return VideoProcAmp_Brightness;case 2:return VideoProcAmp_Contrast;default:return CameraControl_Zoom;}}
HRESULT get_prop(Session& s,int code,Prop* p){
    long lo=0,hi=0,st=0,def=0,flags=0,val=0,applied=0;long id=prop_id(code);
    if(code==0||code==3){if(!s.camera)return E_NOINTERFACE;TRY(s.camera->GetRange(id,&lo,&hi,&st,&def,&flags));TRY(s.camera->Get(id,&val,&applied));}
    else {if(!s.proc)return E_NOINTERFACE;TRY(s.proc->GetRange(id,&lo,&hi,&st,&def,&flags));TRY(s.proc->Get(id,&val,&applied));}
    *p={lo,hi,std::max(1L,st),val,(flags & 1)?1:0,(flags & 2)?1:0,(applied & 1)?1:0};return S_OK;
}
} // namespace

extern "C" {
int32_t dc_init(){return CoInitializeEx(nullptr,COINIT_MULTITHREADED);}
void dc_fini(){CoUninitialize();}
int32_t dc_list(DeviceCb cb,void* ctx){try{return devices(cb,ctx,nullptr,nullptr);}catch(...){return E_OUTOFMEMORY;}}
int32_t dc_start(const char* id,int w,int h,int fps,void** out,Info* info){
    try{
        *out=nullptr;HRESULT hr=E_FAIL;
        for(bool rgb: {false,true}){
            auto s=std::make_unique<Session>();hr=build(id,w,h,fps,rgb,*s);
            if(SUCCEEDED(hr)){*info=s->info;*out=s.release();return S_OK;}
            if(hr==E_ACCESSDENIED || hr==VFW_E_NOT_FOUND||hr==REGDB_E_CLASSNOTREG)break;
        }
        return hr;
    } catch(...){return E_OUTOFMEMORY;}
}
int32_t dc_frame(void* raw,FrameCb cb,void* ctx) {
    try{auto& s=*static_cast<Session*>(raw);
        if(s.event){long code;LONG_PTR p1,p2;while(s.event->GetEvent(&code,&p1,&p2,0)==S_OK){
            auto fatal=code==EC_ERRORABORT || code==EC_STREAM_ERROR_STOPPED || (code==EC_DEVICE_LOST && p2==0);
            s.event->FreeEventParams(code,p1,p2);if(fatal)return VFW_E_WRONG_STATE;
        }}
        std::lock_guard<std::mutex> l(s.sink->lock);
        if(!s.sink->last.empty()){cb(ctx,s.sink->last.data(),s.sink->last.size());s.sink->last.clear();}
        return S_OK;
    } catch(...){return E_FAIL;}
}
int32_t dc_get(void* raw,int code,Prop* out){return get_prop(*static_cast<Session*>(raw),code,out);}
int32_t dc_set(void* raw,int code,int val,int automatic,Prop* out){auto& s=*static_cast<Session*>(raw);Prop p{};
    TRY(get_prop(s,code,&p));if((automatic && !p.can_auto)||(!automatic && !p.can_manual))return E_NOTIMPL;
    if(automatic)val=std::clamp(p.value,p.min,p.max);
    if(val<p.min || val>p.max || (!automatic && ((int64_t(val)-p.min)%p.step)!=0))return E_INVALIDARG;
    long id=prop_id(code),flags=automatic?1L:2L;
    if(code==0||code==3){TRY(s.camera->Set(id,val,flags));}else{TRY(s.proc->Set(id,val,flags));}
    return get_prop(s,code,out);
}
void dc_stop(void* raw){delete static_cast<Session*>(raw);}
}
