// Windows only. The DirectShow graph is owned exclusively by the camera worker.
use super::{Control,Device,Video};
use std::ffi::{c_char,c_void,CStr,CString};
use std::time::{Duration,Instant};
const NAMES:[&str;4]=["exposure","brightness","contrast","zoom"];
#[repr(C)]#[derive(Default,Copy,Clone)]struct Info{w:i32,h:i32,fps:f64,jpeg:i32,bottom_up:i32,stride:i32}
#[repr(C)]#[derive(Default)]struct Prop{min:i32,max:i32,step:i32,value:i32,can_auto:i32,can_manual:i32,automatic:i32}
type DevCb=extern "C" fn(*mut c_void,*const c_char,*const c_char);
type FrameCb=extern "C" fn(*mut c_void,*const u8,usize);
extern "C"{
    fn dc_init()->i32;fn dc_fini();
    fn dc_list(cb:DevCb,ctx:*mut c_void)->i32;
    fn dc_start(id:*const c_char,w:i32,h:i32,fps:i32,out:*mut *mut c_void,info:*mut Info)->i32;
    fn dc_stop(cam:*mut c_void);
    fn dc_get(cam:*mut c_void,code:i32,out:*mut Prop)->i32;
    fn dc_set(cam:*mut c_void,code:i32,val:i32,automatic:i32,out:*mut Prop)->i32;
    fn dc_frame(cam:*mut c_void,cb:FrameCb,ctx:*mut c_void)->i32;
}
fn hr(code:i32,action:&str)->Result<(),String>{
    if code>=0{return Ok(());}
    let hint=match code as u32{
        0x80070005=>"Разрешите настольным приложениям доступ к камере в настройках Windows.",
        0x80070020|0x800700aa=>"Закройте ArcSoft и другие программы, использующие камеру.",
        0x80040216|0x80070490=>"Проверьте USB и режим камеры Application, затем обновите список.",
        0x80040154=>"Компонент DirectShow не установлен; попробуйте режим WebView.",
        _=>"Проверьте подключение и режим Application; при необходимости закройте ArcSoft.",
    };
    Err(format!("{action}: 0x{:08X}. {hint}",code as u32))
}
extern "C" fn device_cb(ctx:*mut c_void,id:*const c_char,label:*const c_char){
    // Context is a live Vec<Device>; C++ callback is synchronous on the owning thread.
    unsafe{
        let id=CStr::from_ptr(id).to_string_lossy().into_owned();
        let label=CStr::from_ptr(label).to_string_lossy().into_owned();
        let lower=id.to_ascii_lowercase();
        let is_epson=(lower.contains("vid_04b8") && lower.contains("pid_0f01")) || label.to_ascii_lowercase().contains("elpdc11");
        (&mut *ctx.cast::<Vec<Device>>()).push(Device{id,label,is_epson});
    }
}
extern "C" fn frame_cb(ctx:*mut c_void,data:*const u8,len:usize){
    if !data.is_null() && len>0 && len<=32*1024*1024{unsafe{(&mut *ctx.cast::<Vec<u8>>()).extend_from_slice(std::slice::from_raw_parts(data,len));}}
}
pub struct Session{cam:*mut c_void,init:i32,info:Info,received:Instant}
impl Default for Session{
    fn default()->Self {Self{cam:std::ptr::null_mut(),init:unsafe{dc_init()},info:Info::default(),received:Instant::now()}}
}
impl Drop for Session{fn drop(&mut self){self.stop();if self.init>=0{unsafe{dc_fini()}}}}
fn prop(i:usize,p:Prop)->Control{Control{name:NAMES[i].to_owned(),min:p.min,max:p.max,step:p.step,value:p.value,can_auto:p.can_auto!=0,can_manual:p.can_manual!=0,auto_mode:p.automatic!=0}}
impl Session{
    pub fn list(&mut self)->Result<Vec<Device>,String>{hr(self.init,"Не удалось открыть COM")?;let mut devices=Vec::<Device>::new();hr(unsafe{dc_list(device_cb,(&mut devices as *mut Vec<Device>).cast())},"Не удалось получить список камер")?;Ok(devices)}
    pub fn start(&mut self,id:String,w:u32,h:u32,fps:u32)->Result<Video,String>{
        hr(self.init,"Не удалось открыть COM")?;
        let c=CString::new(id).map_err(|_|"Некорректный идентификатор камеры.".to_string())?;
        self.stop(); let mut info=Info::default();
        hr(unsafe{dc_start(c.as_ptr(),w as i32,h as i32,fps as i32,&mut self.cam,&mut info)},"Не удалось запустить DirectShow")?;
        self.info=info;self.received=Instant::now();
        let controls=(0..4).filter_map(|i|{let mut p=Prop::default();(unsafe{dc_get(self.cam,i as i32,&mut p)}>=0).then(||prop(i,p))}).collect();
        Ok(Video{width:info.w as u32,height:info.h as u32,fps:info.fps,format:if info.jpeg!=0{"MJPEG"}else{"RGB24"}.into(),controls})
    }
    pub fn stop(&mut self){if !self.cam.is_null(){unsafe{dc_stop(self.cam)};self.cam=std::ptr::null_mut();}}
    pub fn frame(&mut self)->Result<Vec<u8>,String>{
        if self.cam.is_null(){return Err("Камера остановлена.".into());}
        let mut bytes=Vec::new();
        if let Err(e)=hr(unsafe{dc_frame(self.cam,frame_cb,(&mut bytes as *mut Vec<u8>).cast())},"Захват прерван"){self.stop();return Err(e);}
        if bytes.is_empty(){if self.received.elapsed()>Duration::from_secs(8){self.stop();return Err("Камера не передала кадр за 8 секунд. Проверьте USB, закройте другие программы или выберите другое разрешение.".into());} return Ok(bytes);}
        self.received=Instant::now();
        if self.info.jpeg!=0{
            if !bytes.starts_with(&[0xff,0xd8]){return Err("Камера вернула некорректный MJPEG-кадр.".into());}
            return Ok(bytes)
        }
        let(w,h,stride)=(self.info.w as usize,self.info.h as usize,self.info.stride as usize);
        if stride<w*3 || bytes.len()<stride*h || w>4096 || h>4096{return Err("Драйвер вернул неполный RGB-кадр.".into());}
        let mut rgb=vec![0u8;w*h*3];
        for y in 0..h{
            let src_y=if self.info.bottom_up!=0{h-1-y}else{y};
            let src=&bytes[src_y*stride..src_y*stride+w*3];
            for (p,q) in src.chunks_exact(3).zip(rgb[y*w*3..(y+1)*w*3].chunks_exact_mut(3)){q.copy_from_slice(&[p[2],p[1],p[0]]);}
        }
        let mut jpeg=Vec::new();
        jpeg_encoder::Encoder::new(&mut jpeg,85).encode(&rgb,w as u16,h as u16,jpeg_encoder::ColorType::Rgb).map_err(|e|e.to_string())?;
        Ok(jpeg)
    }
    pub fn control(&mut self,name:String,value:i32,auto_mode:bool)->Result<Control,String>{
        if self.cam.is_null(){return Err("Камера остановлена.".into());}
        let i=NAMES.iter().position(|v|*v==name).ok_or("Неизвестный параметр камеры.")?;
        let mut p=Prop::default();
        hr(unsafe{dc_set(self.cam,i as i32,value,auto_mode as i32,&mut p)},"Драйвер не применил настройку")?;Ok(prop(i,p))
    }
}
