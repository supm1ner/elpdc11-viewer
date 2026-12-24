#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use base64::{engine::general_purpose::STANDARD, Engine};
use serde::Serialize;
use std::io::Write;
use tauri::Manager;

#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct Device { id: String, label: String, is_epson: bool }
#[derive(Clone, Debug, Serialize)]
#[serde(rename_all = "camelCase")]
struct Control {
    name: String, min:i32, max:i32, step:i32, value:i32,
    can_auto:bool, can_manual:bool, auto_mode:bool,
}
#[derive(Clone, Debug, Serialize)]
struct Video {width:u32, height:u32, fps:f64, format:String, controls:Vec<Control>}

#[cfg(windows)] mod native;
#[cfg(not(windows))] mod native {
    use super::*;
    #[derive(Default)] pub struct Session;
    impl Session {
        pub fn list(&mut self)->Result<Vec<Device>,String>{Err("DirectShow доступен только в Windows.".into())}
        pub fn start(&mut self,_:String,_:u32,_:u32,_:u32)->Result<Video,String>{Err("Выберите режим WebView для этой ОС.".into())}
        pub fn stop(&mut self){}
        pub fn frame(&mut self)->Result<Vec<u8>,String>{Err("DirectShow недоступен.".into())}
        pub fn control(&mut self,_:String,_:i32,_:bool)->Result<Control,String>{Err("DirectShow недоступен.".into())}
    }
}
type Work = Box<dyn FnOnce(&mut native::Session)+Send>;
struct Camera { tx:std::sync::mpsc::SyncSender<Work> }
impl Camera {
    fn new()->Result<Self,std::io::Error>{
        let (tx,rx)=std::sync::mpsc::sync_channel::<Work>(8);
        std::thread::Builder::new().name("fizik-camera".into()).spawn(move||{
            let mut s=native::Session::default();
            while let Ok(f)=rx.recv(){f(&mut s)}
        })?; Ok(Self{tx})
    }
    async fn call<T,F>(&self,f:F)->Result<T,String> where
        T:Send+'static, F:FnOnce(&mut native::Session)->Result<T,String>+Send+'static{
        let tx=self.tx.clone();
        tauri::async_runtime::spawn_blocking(move||{
            let (done,r)=std::sync::mpsc::channel();
            tx.try_send(Box::new(move|s|{let _=done.send(f(s));}))
                .map_err(|_|"Камера занята. Повторите после завершения операции.".to_string())?;
            r.recv().map_err(|_|"Поток камеры остановлен.".to_string())?
        }).await.map_err(|e|e.to_string())?
    }
}
#[tauri::command]
async fn native_list(s:tauri::State<'_,Camera>)->Result<Vec<Device>,String>{
    s.call(|n|n.list()).await
}
#[tauri::command]
async fn native_start(device_id:String,width:u32,height:u32,fps:u32,s:tauri::State<'_,Camera>)->Result<Video,String>{
    if device_id.is_empty() || device_id.len()>8192 || !(1..=4096).contains(&width) || !(1..=4096).contains(&height) || !(1..=120).contains(&fps){return Err("Недопустимый режим камеры.".into());}
    s.call(move|n|n.start(device_id,width,height,fps)).await
}
#[tauri::command]
async fn native_stop(s:tauri::State<'_,Camera>)->Result<(),String>{s.call(|n|{n.stop();Ok(())}).await}
#[tauri::command]
async fn native_frame(s:tauri::State<'_,Camera>)->Result<tauri::ipc::Response,String>{s.call(|n|n.frame()).await.map(tauri::ipc::Response::new)}
#[tauri::command]
async fn native_control(name:String,value:i32,auto_mode:bool,s:tauri::State<'_,Camera>)->Result<Control,String>{s.call(move|n|n.control(name,value,auto_mode)).await}
#[tauri::command]
async fn save_snapshot(app:tauri::AppHandle,png_base64:String)->Result<String,String>{
    let dir=app.path().picture_dir().map_err(|_|"Папка Изображения не найдена.".to_string())?.join("Fizik");
    tauri::async_runtime::spawn_blocking(move||{
        let data=png_base64.strip_prefix("data:image/png;base64,").unwrap_or(&png_base64);
        if data.len()>48*1024*1024{return Err("Снимок слишком большой.".into());}
        let bytes=STANDARD.decode(data).map_err(|_|"Некорректный снимок.".to_string())?;
        if bytes.len()<33 || !bytes.starts_with(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR") {return Err("Ожидался PNG.".into());}
        std::fs::create_dir_all(&dir).map_err(|e|format!("Не удалось открыть Изображения/Fizik: {e}"))?;
        let t=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis();
        for n in 0..100 {
            let path=dir.join(format!("Fizik-{t}-{n:02}.png"));
            match std::fs::OpenOptions::new().write(true).create_new(true).open(&path) {
                Ok(mut file)=>{
                    if let Err(e)=file.write_all(&bytes).and_then(|_|file.flush()){drop(file);let _=std::fs::remove_file(&path);return Err(e.to_string());}
                    return Ok(path.to_string_lossy().into_owned());
                }
                Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>continue,
                Err(e)=>return Err(e.to_string())
            }
        }Err("Не удалось выбрать имя файла.".into())
    }).await.map_err(|e|e.to_string())?
}
fn main(){
    // Diagnostic for a fresh Windows machine or headless CI: enumerate, never
    // bind any source filter, never start capture, and never require WebView2.
    if std::env::args_os().skip(1).any(|x|x=="--probe-cameras"){
        let mut cam=native::Session::default();
        match cam.list(){
            Ok(devices)=>{println!("Camera enumeration OK: {} video input(s).",devices.len());for d in devices{println!("{}",d.label);}return;}
            Err(e)=>{eprintln!("{e}");std::process::exit(2);}
        }
    }
    tauri::Builder::default().manage(Camera::new().expect("camera worker"))
        .invoke_handler(tauri::generate_handler![native_list,native_start,native_stop,native_frame,native_control,save_snapshot])
        .on_window_event(|w,e|{if matches!(e,tauri::WindowEvent::Destroyed){let _=w.state::<Camera>().tx.try_send(Box::new(|s|s.stop()));}})
        .run(tauri::generate_context!()).expect("Fizik: ошибка рабочего окна");
}
