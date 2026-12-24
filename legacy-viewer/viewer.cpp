// Standalone Win32 XP SP3/7 camera viewer. No proprietary code or hardware SDK.
// Based on the project's DirectShow bridge; application-owned buffers, no camera lamp writes.
#include <windows.h>
#include <dshow.h>
#include <dvdmedia.h>
// Avoid requiring Win32 CRT startup, C++ RTL, DirectX libs or a browser runtime.
extern "C" void* memcpy(void* dst,const void* src,size_t n){volatile BYTE* d=(BYTE*)dst;const volatile BYTE*s=(const BYTE*)src;while(n--)*d++=*s++;return dst;}
extern "C" void* memset(void* dst,int v,size_t n){volatile BYTE*d=(BYTE*)dst;while(n--)*d++=(BYTE)v;return dst;}
static const CLSID CLS_dev={0x62be5d10,0x60eb,0x11d0,{0xbd,0x3b,0x00,0xa0,0xc9,0x11,0xce,0x86}};
static const IID IID_dev={0x29840822,0x5b84,0x11d0,{0xbd,0x3b,0x00,0xa0,0xc9,0x11,0xce,0x86}};
static const GUID CAT_video={0x860bb310,0x5d01,0x11d0,{0xbd,0x3b,0x00,0xa0,0xc9,0x11,0xce,0x86}};
static const IID IID_bag={0x55272a00,0x42cb,0x11ce,{0x81,0x35,0x00,0xaa,0x00,0x4b,0xb8,0x51}};
static const GUID CLS_graph={0xe436ebb3,0x524f,0x11ce,{0x9f,0x53,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const IID IID_graph={0x56a868a9,0x0ad4,0x11ce,{0xb0,0x3a,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const GUID CLS_builder={0xbf87b6e1,0x8c27,0x11d0,{0xb3,0xf0,0x00,0xaa,0x00,0x37,0x61,0xc5}};
static const IID IID_builder={0x93e5a4e0,0x2d50,0x11d2,{0xab,0xfa,0x00,0xa0,0xc9,0xc6,0xe3,0x8d}};
static const IID IID_base={0x56a86895,0x0ad4,0x11ce,{0xb0,0x3a,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const CLSID CLS_grab={0xc1f400a0,0x3f08,0x11d3,{0x9f,0x0b,0x00,0x60,0x08,0x03,0x9e,0x37}};
static const CLSID CLS_null={0xc1f400a4,0x3f08,0x11d3,{0x9f,0x0b,0x00,0x60,0x08,0x03,0x9e,0x37}};
static const IID IID_grab={0x6b652fff,0x11fe,0x4fce,{0x92,0xad,0x02,0x66,0xb5,0xd7,0xc7,0x8f}};
static const GUID MT_video={0x73646976,0x0000,0x0010,{0x80,0x00,0x00,0xaa,0x00,0x38,0x9b,0x71}};
static const GUID MT_rgb={0xe436eb7d,0x524f,0x11ce,{0x9f,0x53,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const GUID PIN_cap={0xfb6c4281,0x0353,0x11d1,{0x90,0x5f,0x00,0x00,0xc0,0xcc,0x16,0xba}};
static const GUID FMT_video={0x05589f80,0xc356,0x11ce,{0xbf,0x01,0x00,0xaa,0x00,0x55,0x59,0x5a}};
static const GUID FMT_video2={0xf72a76a0,0xeb0a,0x11d0,{0xac,0xe4,0x00,0x00,0xc0,0xcc,0x16,0xba}};
static const IID IID_control={0x56a868b1,0x0ad4,0x11ce,{0xb0,0x3a,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const IID IID_events={0x56a868b6,0x0ad4,0x11ce,{0xb0,0x3a,0x00,0x20,0xaf,0x0b,0xa7,0x70}};
static const IID IID_exposure={0xc6e13370,0x30ac,0x11d0,{0xa1,0x8c,0x00,0xa0,0xc9,0x11,0x89,0x56}};
struct Grab: IUnknown {
 virtual HRESULT STDMETHODCALLTYPE SetOneShot(BOOL)=0;
 virtual HRESULT STDMETHODCALLTYPE SetMediaType(const AM_MEDIA_TYPE*)=0;
 virtual HRESULT STDMETHODCALLTYPE GetConnectedMediaType(AM_MEDIA_TYPE*)=0;
 virtual HRESULT STDMETHODCALLTYPE SetBufferSamples(BOOL)=0;
 virtual HRESULT STDMETHODCALLTYPE GetCurrentBuffer(long*,long*)=0;
 virtual HRESULT STDMETHODCALLTYPE GetCurrentSample(IMediaSample**)=0;
 virtual HRESULT STDMETHODCALLTYPE SetCallback(IUnknown*,long)=0;
};
template<class T> static void drop(T*&o){if(o){o->Release();o=0;}}
static HINSTANCE inst; static HWND mainW,video,combo,statusL,ui[40]; static int uiN;
enum {START=100,STOP,SCAN,FREEZE,FULL,BRDN,BRUP,CODN,COUP,EXDN,EXUP,EXAUTO,RESET};
static HWND buttons[RESET-START+1];
static IMoniker* devs[64]; static int nd;
static IBaseFilter *src,*filter,*nul; static IGraphBuilder* graph; static ICaptureGraphBuilder2* builder;
static Grab* grab; static IMediaControl* ctrl; static IMediaEvent* events; static IAMCameraControl* hw;
static BYTE *raw,*pixels; static LONG width,height,srcStride,dstStride; static DWORD capacity; static BITMAPINFO dib;
// Single most recent sample; callback never waits on the UI. The UI copies to its own buffer.
static CRITICAL_SECTION frameLock; static BOOL lockOK; static BYTE* pending;
static volatile LONG sinkRefs; static DWORD serial,seen;
static const IID IID_cb={0x0579154a,0x2b53,0x4994,{0xb0,0xd0,0xe7,0x73,0x14,0x8e,0xff,0x85}};
static const IID IID_unk={0,0,0,{0xc0,0,0,0,0,0,0,0x46}};
static BOOL same(const GUID&,const GUID&);
struct CallbackObject;
struct CallbackVTable {
 HRESULT (WINAPI *query)(CallbackObject*,REFIID,void**);
 ULONG (WINAPI *add)(CallbackObject*); ULONG (WINAPI *release)(CallbackObject*);
 HRESULT (WINAPI *sample)(CallbackObject*,double,IMediaSample*);
 HRESULT (WINAPI *buffer)(CallbackObject*,double,BYTE*,long);
};
struct CallbackObject {const CallbackVTable* vtable;};
static ULONG WINAPI ref(CallbackObject*){return InterlockedIncrement(&sinkRefs);}
static ULONG WINAPI unref(CallbackObject*){return InterlockedDecrement(&sinkRefs);}
static HRESULT WINAPI qi(CallbackObject*s,REFIID id,void**out){if(!out)return E_POINTER;*out=0;
 if(!same(id,IID_cb)&&!same(id,IID_unk))return E_NOINTERFACE;*out=s;ref(s);return S_OK;}
static HRESULT WINAPI sample(CallbackObject*,double,IMediaSample*){return S_OK;}
static HRESULT WINAPI buffer(CallbackObject*,double,BYTE*p,long n){
 if(p&&n>0&&TryEnterCriticalSection(&frameLock)){if(pending&&DWORD(n)>=capacity){CopyMemory(pending,p,capacity);++serial;}LeaveCriticalSection(&frameLock);}return S_OK;
}
static const CallbackVTable vt={qi,ref,unref,sample,buffer};static CallbackObject cb={&vt};
static long emin,emax,estep,ecaps,eval,emode; static BOOL expOK,live,paused,have,full,timeoutSeen; static DWORD last;
static int bright,contrast; static BYTE lut[256]; static RECT restore;
static void say(const wchar_t*t){SetWindowTextW(statusL,t);}
static BOOL contains(const wchar_t*s,const wchar_t*t){for(;s&&*s;++s){unsigned i=0;for(;t[i]&&s[i];++i){wchar_t a=s[i],b=t[i];if(a>=L'A'&&a<=L'Z')a+=32;if(a!=b)break;}if(!t[i])return TRUE;}return FALSE;}
static void dropDevs(){for(int i=0;i<nd;++i)drop(devs[i]);nd=0;}
static HRESULT scan(BOOL show){
 dropDevs();if(show)SendMessageW(combo,CB_RESETCONTENT,0,0);
 ICreateDevEnum*d=0;IEnumMoniker*e=0;HRESULT hr=CoCreateInstance(CLS_dev,0,CLSCTX_INPROC_SERVER,IID_dev,(void**)&d);
 if(SUCCEEDED(hr))hr=d->CreateClassEnumerator(CAT_video,&e,0);
 int pref=-1;
 if(hr==S_OK&&e){IMoniker*m=0;
 while(nd<64&&e->Next(1,&m,0)==S_OK){IPropertyBag*b=0;VARIANT label,path;VariantInit(&label);VariantInit(&path);
 if(SUCCEEDED(m->BindToStorage(0,0,IID_bag,(void**)&b))){b->Read(L"FriendlyName",&label,0);b->Read(L"DevicePath",&path,0);}
 const wchar_t*s=(label.vt==VT_BSTR&&label.bstrVal)?label.bstrVal:L"Видеоустройство";
 if(path.vt==VT_BSTR&&contains(path.bstrVal,L"vid_04b8")&&contains(path.bstrVal,L"pid_0f01"))pref=nd;
 if(show)SendMessageW(combo,CB_ADDSTRING,0,(LPARAM)s);
 devs[nd++]=m;m=0;VariantClear(&label);VariantClear(&path);drop(b);
 }}
 drop(e);drop(d);
 if(show){if(nd)SendMessageW(combo,CB_SETCURSEL,pref>=0?pref:0,0);
 say(FAILED(hr)?L"Не удалось получить список камер.":nd?L"Выберите камеру и нажмите «Пуск».":L"Камеры не найдены. Проверьте USB и драйвер, затем нажмите «Обновить».");}
 return hr;
}
static BYTE adj(int v,int b,int c){int p=((v-128)*(100+c))/100+128+b;return (BYTE)(p<0?0:p>255?255:p);}
static void tables(){for(int i=0;i<256;i++)lut[i]=adj(i,bright,contrast);}
static void states(){EnableWindow(combo,!live);EnableWindow(buttons[START-START],!live&&nd);EnableWindow(buttons[SCAN-START],!live);
 EnableWindow(buttons[STOP-START],live);EnableWindow(buttons[FREEZE-START],live&&have);
 EnableWindow(buttons[EXDN-START],live&&expOK&&(ecaps&2));EnableWindow(buttons[EXUP-START],live&&expOK&&(ecaps&2));
 EnableWindow(buttons[EXAUTO-START],live&&expOK&&(ecaps&1));}
static void stop(){
 KillTimer(mainW,1);if(ctrl)ctrl->Stop();if(grab)grab->SetCallback(0,0);
 if(lockOK){EnterCriticalSection(&frameLock);if(pending)HeapFree(GetProcessHeap(),0,pending);pending=0;serial=seen=0;LeaveCriticalSection(&frameLock);}
 drop(events);drop(hw);drop(ctrl);drop(grab);drop(nul);drop(filter);drop(src);drop(builder);drop(graph);
 if(raw)HeapFree(GetProcessHeap(),0,raw);if(pixels)HeapFree(GetProcessHeap(),0,pixels);raw=pixels=0;capacity=0;
 live=paused=have=expOK=timeoutSeen=FALSE;SetWindowTextW(buttons[FREEZE-START],L"Стоп-кадр");states();InvalidateRect(video,0,TRUE);
}
#define TRY(x) do{HRESULT r=(x);if(FAILED(r))return r;}while(0)
static BOOL same(const GUID&a,const GUID&b){const BYTE*p=(const BYTE*)&a,*q=(const BYTE*)&b;for(int i=0;i<16;++i)if(p[i]!=q[i])return FALSE;return TRUE;}
static HRESULT openCam(int id){
 TRY(devs[id]->BindToObject(0,0,IID_base,(void**)&src));
 TRY(CoCreateInstance(CLS_graph,0,CLSCTX_INPROC_SERVER,IID_graph,(void**)&graph));
 TRY(CoCreateInstance(CLS_builder,0,CLSCTX_INPROC_SERVER,IID_builder,(void**)&builder));
 TRY(builder->SetFiltergraph(graph));TRY(graph->AddFilter(src,L"Camera"));
 TRY(CoCreateInstance(CLS_grab,0,CLSCTX_INPROC_SERVER,IID_base,(void**)&filter));
 TRY(filter->QueryInterface(IID_grab,(void**)&grab));TRY(graph->AddFilter(filter,L"RGB frames"));
 AM_MEDIA_TYPE in={};in.majortype=MT_video;in.subtype=MT_rgb;TRY(grab->SetMediaType(&in));
 TRY(grab->SetOneShot(FALSE));TRY(grab->SetBufferSamples(FALSE));
 TRY(CoCreateInstance(CLS_null,0,CLSCTX_INPROC_SERVER,IID_base,(void**)&nul));TRY(graph->AddFilter(nul,L"Null renderer"));
 TRY(builder->RenderStream(&PIN_cap,&MT_video,src,filter,nul));
 AM_MEDIA_TYPE got={};TRY(grab->GetConnectedMediaType(&got));BITMAPINFOHEADER b={};BOOL rgb=same(got.subtype,MT_rgb);
 if(got.pbFormat&&same(got.formattype,FMT_video)&&got.cbFormat>=sizeof(VIDEOINFOHEADER))b=((VIDEOINFOHEADER*)got.pbFormat)->bmiHeader;
 else if(got.pbFormat&&same(got.formattype,FMT_video2)&&got.cbFormat>=sizeof(VIDEOINFOHEADER2))b=((VIDEOINFOHEADER2*)got.pbFormat)->bmiHeader;
 if(got.pbFormat)CoTaskMemFree(got.pbFormat);drop(got.pUnk);
 if(!rgb||b.biBitCount!=24||b.biCompression!=BI_RGB||b.biWidth<1||b.biWidth>4096||!b.biHeight||b.biHeight< -4096||b.biHeight>4096)return VFW_E_INVALIDMEDIATYPE;
 width=b.biWidth;height=b.biHeight<0?-b.biHeight:b.biHeight;dstStride=(width*3+3)&~3;srcStride=dstStride;
 if(b.biSizeImage>=DWORD(dstStride*height)&&b.biSizeImage%height==0 && b.biSizeImage<=48u*1024u*1024u)srcStride=b.biSizeImage/height;
 capacity=srcStride*height;if(capacity>48u*1024u*1024u)return E_OUTOFMEMORY;
 raw=(BYTE*)HeapAlloc(GetProcessHeap(),0,capacity);pixels=(BYTE*)HeapAlloc(GetProcessHeap(),HEAP_ZERO_MEMORY,dstStride*height);
 pending=(BYTE*)HeapAlloc(GetProcessHeap(),0,capacity);if(!raw||!pixels||!pending)return E_OUTOFMEMORY;
 TRY(grab->SetCallback((IUnknown*)&cb,1));
 dib.bmiHeader=b;dib.bmiHeader.biSize=sizeof(BITMAPINFOHEADER);dib.bmiHeader.biSizeImage=dstStride*height;dib.bmiHeader.biClrUsed=0;
 TRY(graph->QueryInterface(IID_control,(void**)&ctrl));graph->QueryInterface(IID_events,(void**)&events);
 src->QueryInterface(IID_exposure,(void**)&hw);
 if(hw){long def=0;expOK=SUCCEEDED(hw->GetRange(CameraControl_Exposure,&emin,&emax,&estep,&def,&ecaps))&&SUCCEEDED(hw->Get(CameraControl_Exposure,&eval,&emode))&&emin<=emax;if(estep<1)estep=1;}
 TRY(ctrl->Run());return S_OK;
}
static void adjust(){if(!have)return;for(int y=0;y<height;y++){BYTE*s=raw+y*srcStride,*d=pixels+y*dstStride;
 if(!bright&&!contrast)CopyMemory(d,s,width*3);else for(int i=0;i<width*3;i++)d[i]=lut[s[i]];}InvalidateRect(video,0,FALSE);}
static void tick(){
 if(events){long code;LONG_PTR p,q;while(events->GetEvent(&code,&p,&q,0)==S_OK){BOOL lost=(code==EC_DEVICE_LOST||code==EC_ERRORABORT);
 events->FreeEventParams(code,p,q);if(lost){stop();say(L"Захват прерван. Проверьте камеру и подключите её снова.");return;}}}
 if(!live||paused)return;
 BOOL fresh=FALSE;if(TryEnterCriticalSection(&frameLock)){if(serial!=seen&&pending){CopyMemory(raw,pending,capacity);seen=serial;fresh=TRUE;}LeaveCriticalSection(&frameLock);}
 if(fresh){BOOL first=!have;have=TRUE;adjust();last=GetTickCount();if(first||timeoutSeen){timeoutSeen=FALSE;say(L"Изображение с камеры. F11 — полный экран, пробел — стоп-кадр.");states();}}
 else if(GetTickCount()-last>5000&&!timeoutSeen){timeoutSeen=TRUE;say(L"Нет нового кадра. Проверьте USB, драйвер и другие программы захвата.");}
}
static void layout(){
 RECT r;GetClientRect(mainW,&r);int w=r.right,h=r.bottom;
 if(full){MoveWindow(video,0,0,w,h,TRUE);return;}
 MoveWindow(combo,10,9,w-303,230,TRUE);MoveWindow(buttons[SCAN-START],w-285,8,90,28,TRUE);
 MoveWindow(buttons[START-START],w-189,8,82,28,TRUE);MoveWindow(buttons[STOP-START],w-101,8,91,28,TRUE);
 MoveWindow(video,10,44,w-20,h-144,TRUE);int y=h-93;
 int row1[]={FREEZE,FULL,BRDN,BRUP,CODN,COUP},row2[]={EXDN,EXUP,EXAUTO,RESET};
 for(int i=0;i<6;i++)MoveWindow(buttons[row1[i]-START],10+(w-16)*i/6,y,(w-16)/6-4,25,TRUE);
 for(int i=0;i<4;i++)MoveWindow(buttons[row2[i]-START],10+(w-16)*i/4,y+29,(w-16)/4-4,25,TRUE);
 MoveWindow(statusL,12,h-32,w-24,29,TRUE);
}
static void fullscreen(){
 if(!full){GetWindowRect(mainW,&restore);full=TRUE;for(int i=0;i<uiN;i++)ShowWindow(ui[i],SW_HIDE);
 MONITORINFO mi={};mi.cbSize=sizeof(mi);GetMonitorInfoW(MonitorFromWindow(mainW,MONITOR_DEFAULTTONEAREST),&mi);
 SetWindowLongW(mainW,GWL_STYLE,WS_POPUP|WS_VISIBLE|WS_CLIPCHILDREN);SetWindowPos(mainW,HWND_TOP,mi.rcMonitor.left,mi.rcMonitor.top,mi.rcMonitor.right-mi.rcMonitor.left,mi.rcMonitor.bottom-mi.rcMonitor.top,SWP_FRAMECHANGED);
 }else{full=FALSE;SetWindowLongW(mainW,GWL_STYLE,WS_OVERLAPPEDWINDOW|WS_VISIBLE|WS_CLIPCHILDREN);
 SetWindowPos(mainW,HWND_NOTOPMOST,restore.left,restore.top,restore.right-restore.left,restore.bottom-restore.top,SWP_FRAMECHANGED);
 for(int i=0;i<uiN;i++)ShowWindow(ui[i],SW_SHOW);}
 layout();SetFocus(mainW);
}
static void exposure(int id){if(!expOK||!hw)return;
 if(FAILED(hw->Get(CameraControl_Exposure,&eval,&emode))){say(L"Драйвер не вернул текущую экспозицию.");return;}
 long flag=id==EXAUTO?1:2;if(!(ecaps&flag))return;
 long v=eval;if(id==EXDN && v>emin)v=(v-emin<estep)?emin:v-estep;
 if(id==EXUP&&v<emax)v=(emax-v<estep)?emax:v+estep;
 if(FAILED(hw->Set(CameraControl_Exposure,v,flag))){say(L"Драйвер отклонил изменение экспозиции.");return;}
 if(SUCCEEDED(hw->Get(CameraControl_Exposure,&eval,&emode))){wchar_t s[128];wsprintfW(s,L"Экспозиция: %ld (%s).",eval,(emode&1)?L"авто":L"вручную");say(s);}
}
static void action(int id){
 if(id==SCAN&&!live){scan(TRUE);states();return;}
 if(id==START&&!live){int i=(int)SendMessageW(combo,CB_GETCURSEL,0,0);if(i<0||i>=nd)return;
 HRESULT r=openCam(i);if(FAILED(r)){stop();wchar_t s[200];wsprintfW(s,L"Не удалось открыть камеру (0x%08lX). Проверьте драйвер, USB и другие программы.",(unsigned long)r);say(s);}
 else{live=TRUE;last=GetTickCount();states();say(L"Ожидание первого кадра…");SetTimer(mainW,1,50,0);}return;}
 if(id==STOP){stop();say(L"Захват остановлен.");return;}if(id==FULL){fullscreen();return;}
 if(id==FREEZE&&live&&have){paused=!paused;SetWindowTextW(buttons[FREEZE-START],paused?L"Продолжить":L"Стоп-кадр");say(paused?L"Стоп-кадр: показ зафиксирован.":L"Захват продолжен.");last=GetTickCount();return;}
 if(id==EXDN||id==EXUP||id==EXAUTO){exposure(id);return;}
 if(id==BRUP&&bright<120)bright+=10;else if(id==BRDN&&bright> -120)bright-=10;
 else if(id==COUP&&contrast<100)contrast+=10;else if(id==CODN&&contrast> -80)contrast-=10;
 else if(id==RESET)bright=contrast=0;else return;
 tables();adjust();wchar_t s[128];wsprintfW(s,L"Яркость: %d    Контраст: %d%%    (обработка изображения в программе)",bright,100+contrast);say(s);
}
static LRESULT CALLBACK vidproc(HWND w,UINT m,WPARAM a,LPARAM b){
 if(m==WM_PAINT){PAINTSTRUCT ps;HDC dc=BeginPaint(w,&ps);RECT r;GetClientRect(w,&r);FillRect(dc,&r,(HBRUSH)GetStockObject(BLACK_BRUSH));
 if(have&&pixels&&width&&height){int rw=r.right,rh=r.bottom,dw=rw,dh=MulDiv(rw,height,width);if(dh>rh){dh=rh;dw=MulDiv(rh,width,height);}SetStretchBltMode(dc,COLORONCOLOR);
 StretchDIBits(dc,(rw-dw)/2,(rh-dh)/2,dw,dh,0,0,width,height,pixels,&dib,DIB_RGB_COLORS,SRCCOPY);}
 else{SetTextColor(dc,RGB(215,218,222));SetBkMode(dc,TRANSPARENT);SelectObject(dc,GetStockObject(DEFAULT_GUI_FONT));
 DrawTextW(dc,live?L"Ожидание кадра…":L"Документ-камера • нет изображения",-1,&r,DT_SINGLELINE|DT_CENTER|DT_VCENTER);}
 EndPaint(w,&ps);return 0;}
 if(m==WM_ERASEBKGND)return 1;if(m==WM_LBUTTONDBLCLK){fullscreen();return 0;}return DefWindowProcW(w,m,a,b);
}
static HWND child(const wchar_t*cls,const wchar_t*name,DWORD flags,int id){HWND w=CreateWindowExW(0,cls,name,WS_VISIBLE|WS_CHILD|flags,0,0,1,1,mainW,(HMENU)(INT_PTR)id,inst,0);
 SendMessageW(w,WM_SETFONT,(WPARAM)GetStockObject(DEFAULT_GUI_FONT),TRUE);ui[uiN++]=w;return w;}
static LRESULT CALLBACK mainproc(HWND w,UINT m,WPARAM a,LPARAM b){
 if(m==WM_CREATE){mainW=w;combo=child(L"COMBOBOX",L"",CBS_DROPDOWNLIST|WS_VSCROLL|WS_TABSTOP,400);
 const wchar_t*labels[]={L"Пуск",L"Стоп",L"Обновить",L"Стоп-кадр",L"Полный экран",L"Яркость −",L"Яркость +",L"Контраст −",L"Контраст +",L"Экспозиция −",L"Экспозиция +",L"Автоэкспозиция",L"Сброс коррекции"};
 for(int i=START;i<=RESET;i++)buttons[i-START]=child(L"BUTTON",labels[i-START],BS_PUSHBUTTON|WS_TABSTOP,i);
 statusL=child(L"STATIC",L"",SS_LEFT,500);video=CreateWindowW(L"ELPDC11Video",L"",WS_CHILD|WS_VISIBLE,0,0,1,1,w,0,inst,0);
 tables();scan(TRUE);states();return 0;}
 if(m==WM_GETMINMAXINFO){MINMAXINFO*p=(MINMAXINFO*)b;p->ptMinTrackSize.x=550;p->ptMinTrackSize.y=400;return 0;}
 if(m==WM_SIZE){if(video)layout();return 0;}
 if(m==WM_COMMAND&&HIWORD(a)==BN_CLICKED&&LOWORD(a)>=START&&LOWORD(a)<=RESET){action(LOWORD(a));return 0;}
 if(m==WM_TIMER&&a==1){tick();return 0;}if(m==WM_DESTROY){stop();dropDevs();PostQuitMessage(0);return 0;}return DefWindowProcW(w,m,a,b);
}
static DWORD run(){
 LPCWSTR cmd=GetCommandLineW();if(contains(cmd,L"--selftest")){
 tables();if(adj(0,-120,100)!=0||adj(255,120,100)!=255||lut[173]!=173||adj(20,30,0)!=50||!contains(L"USB#VID_04B8&PID_0F01",L"pid_0f01"))return 1;
 // Exercise the real frame callback and RGB copy without creating a synthetic camera.
 BYTE dst[16]={},srcTest[16]={1,2,3,4,5,6,0,0,10,20,30,40,50,60,0,0};
 if(!InitializeCriticalSectionAndSpinCount(&frameLock,0))return 7;
 pending=dst;capacity=16;serial=0;buffer(&cb,0,srcTest,8);if(serial!=0){DeleteCriticalSection(&frameLock);return 1;}
 buffer(&cb,0,srcTest,16);pending=0;DeleteCriticalSection(&frameLock);
 return serial==1&&dst[0]==1&&dst[13]==60?0:1;}
 HRESULT hr=CoInitializeEx(0,COINIT_APARTMENTTHREADED);if(FAILED(hr))return 3;
 if(contains(cmd,L"--probe-cameras")){hr=scan(FALSE);int result=FAILED(hr)?3:nd?0:2;dropDevs();CoUninitialize();return result;}
 inst=GetModuleHandleW(0);WNDCLASSW c={};c.style=CS_DBLCLKS;c.hInstance=inst;c.hCursor=LoadCursorW(0,IDC_ARROW);c.lpfnWndProc=vidproc;c.lpszClassName=L"ELPDC11Video";
 if(!RegisterClassW(&c)){CoUninitialize();return 4;}
 c.lpfnWndProc=mainproc;c.lpszClassName=L"ELPDC11Legacy";c.hIcon=LoadIconW(0,IDI_APPLICATION);c.hbrBackground=(HBRUSH)(COLOR_BTNFACE+1);
 if(!RegisterClassW(&c)){CoUninitialize();return 4;}
 if(!InitializeCriticalSectionAndSpinCount(&frameLock,0)){CoUninitialize();return 7;}lockOK=TRUE;sinkRefs=1;
 HWND w=CreateWindowW(c.lpszClassName,L"ELPDC11 • Документ-камера | Legacy",WS_OVERLAPPEDWINDOW|WS_CLIPCHILDREN,CW_USEDEFAULT,CW_USEDEFAULT,760,550,0,0,inst,0);
 if(!w){DeleteCriticalSection(&frameLock);CoUninitialize();return 5;}ShowWindow(w,SW_SHOWNORMAL);UpdateWindow(w);MSG msg;int n;
 while((n=GetMessageW(&msg,0,0,0))>0){if(msg.message==WM_KEYDOWN&&(msg.lParam&(1L<<30))==0){if(msg.wParam==VK_F11||(msg.wParam==VK_ESCAPE&&full)){fullscreen();continue;}
 if(msg.wParam==VK_SPACE&&(full||GetFocus()==mainW)){action(FREEZE);continue;}}if(!IsDialogMessageW(w,&msg)){TranslateMessage(&msg);DispatchMessageW(&msg);}}
 DeleteCriticalSection(&frameLock);lockOK=FALSE;CoUninitialize();return n<0?6:0;
}
extern "C" void WINAPI app_entry(){ExitProcess(run());}
