import {computed,ref,shallowRef,onMounted,onUnmounted,watch,nextTick} from 'vue'
import {invoke,isTauri} from '@tauri-apps/api/core'
import {makeChart} from './chart'

type Camera={id:string;label:string;isEpson:boolean}
type Control={name:string;min:number;max:number;step:number;value:number;canAuto:boolean;canManual:boolean;autoMode:boolean}
type NativeInfo={width:number;height:number;fps:number;format:string;controls:Control[]}
type Source='idle'|'test'|'live'
const round=(v:number)=>Math.round(v*100)/100
const controlKeys={exposure:'exposureTime',brightness:'brightness',contrast:'contrast',zoom:'zoom'} as Record<string,string>
const isEpsonName=(n:string)=>/elpdc[ -]?11|04b8.*0f01|epson.*document/i.test(n)
function readable(e:any){const name=e?.name||'';const msgs:Record<string,string>={NotFoundError:'Камера не найдена. Подключи её по USB и обнови список.',NotAllowedError:'Доступ к камере запрещён. Проверь разрешения камеры для приложений в Windows.',NotReadableError:'Не удалось занять камеру. Закрой ArcSoft, Teams или другую программу с видео.',OverconstrainedError:'Камера не поддерживает выбранный режим. Попробуй меньшее разрешение.'};return msgs[name]||String(e?.message||e||'Неизвестная ошибка')}

export function useViewer(){
 const desktop=isTauri(),engine=ref<'native'|'web'>(desktop?'native':'web'), cameras=ref<Camera[]>([]),selected=ref(''),res=ref('1280x960'),desiredFps=ref(30)
 const source=ref<Source>('idle'),frozen=ref(false),busy=ref(false),waiting=ref(false),hasImage=ref(false),error=ref(''),notice=ref(''),full=ref(false)
 const exposure=ref(0),contrast=ref(100),brightness=ref(100),rotation=ref(0),mirror=ref(false),controls=ref<Control[]>([]),hwBusy=ref(false)
 const cw=ref(0),ch=ref(0),rate=ref(0),format=ref(''),seen=ref(''),saved=ref(''), frame=ref<HTMLCanvasElement|null>(null),stageEl=ref<HTMLElement|null>(null)
 const selectedCamera=computed(()=>cameras.value.find(c=>c.id===selected.value))
 const anyImage=computed(()=>source.value!=='idle'&&hasImage.value)
 let stream:MediaStream|null=null,video:HTMLVideoElement|null=null,latest:CanvasImageSource|null=null,test:HTMLCanvasElement|null=null,still:HTMLCanvasElement|null=null
 let nativeActive=false,generation=0,pollTimer=0,raf=0,noticeTimer=0,firstTimer=0,webCb=-1,lastT=-1,refreshId=0
 const isCapture=computed(()=>source.value==='live'),isTest=computed(()=>source.value==='test')
 function flash(msg:string){notice.value=msg;clearTimeout(noticeTimer);noticeTimer=window.setTimeout(()=>notice.value='',3800)}
 function target(){return res.value.split('x').map(Number) as [number,number]}
 function paint(){
   const can=frame.value;const content=frozen.value&&still?still:latest;if(!can||!content||!cw.value||!ch.value)return
   const swap=rotation.value%180!==0,w=swap?ch.value:cw.value,h=swap?cw.value:ch.value;
   if(can.width!==w||can.height!==h){can.width=w;can.height=h}
   const ctx=can.getContext('2d',{alpha:false});if(!ctx)return
   ctx.save();ctx.translate(w/2,h/2);if(mirror.value)ctx.scale(-1,1);ctx.rotate(rotation.value*Math.PI/180)
   ctx.filter='brightness('+((brightness.value/100)*Math.pow(2,exposure.value))+') contrast('+(contrast.value/100)+')'
   ctx.drawImage(content,-cw.value/2,-ch.value/2,cw.value,ch.value);ctx.restore()
 }
 function first(){if(!hasImage.value){hasImage.value=true;waiting.value=false;clearTimeout(firstTimer)}}
 function releaseLatest(){if(typeof ImageBitmap!=='undefined'&&latest instanceof ImageBitmap)latest.close();latest=null}
 async function cleanup(){
   ++generation;clearTimeout(firstTimer);cancelAnimationFrame(raf);clearTimeout(pollTimer)
   if(video){if(webCb!==-1&&(video as any).cancelVideoFrameCallback)(video as any).cancelVideoFrameCallback(webCb);webCb=-1;video.pause();video.srcObject=null;video=null}
   if(stream){for(const t of stream.getTracks()){t.onended=null;t.stop()}stream=null}
   const stopNative=nativeActive;nativeActive=false;source.value='idle';frozen.value=false;waiting.value=false;hasImage.value=false;releaseLatest();still=null;test=null
   controls.value=[];cw.value=0;ch.value=0;rate.value=0;format.value='';seen.value='';lastT=-1
   if(stopNative){await invoke('native_stop').catch(()=>{})}
 }
 async function refresh(){
   const id=++refreshId;let list:Camera[]=[]
   try{if(engine.value==='native'){
     list=(await invoke<Camera[]>('native_list')).map(d=>({...d,isEpson:d.isEpson||isEpsonName(d.label)}))
   }else{
     if(!navigator.mediaDevices?.enumerateDevices)throw Error('В этой среде недоступен доступ к видеоустройствам.')
     list=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='videoinput'&&d.deviceId).map((d,i)=>({id:d.deviceId,label:d.label||('Камера '+(i+1)),isEpson:isEpsonName(d.label)}))
   }
   if(id!==refreshId)return;cameras.value=list;if(!list.some(d=>d.id===selected.value))selected.value=list.find(d=>d.isEpson)?.id||''
   }catch(e){if(id===refreshId){cameras.value=[];selected.value='';error.value=readable(e)}}
 }
 async function permission(){
   if(busy.value||engine.value!=='web'||isCapture.value)return;busy.value=true;error.value=''
   let tmp:MediaStream|undefined
   try{tmp=await navigator.mediaDevices.getUserMedia({video:true,audio:false});await refresh();flash('Доступ разрешён. Выбери камеру и нажми «Подключить».')}catch(e){error.value=readable(e)}
   finally{tmp?.getTracks().forEach(t=>t.stop());busy.value=false}
 }
 function webControls(track:MediaStreamTrack){
   const caps:any=track.getCapabilities?.()??{}, settings:any=track.getSettings?.()??{}
   controls.value=Object.entries(controlKeys).flatMap(([name,key])=>{
     const range=caps[key];if(!range||!Number.isFinite(range.min)||!Number.isFinite(range.max)||range.max<=range.min)return []
     const modes:string[]=Array.isArray(caps.exposureMode)?caps.exposureMode:[];
     return [{name,min:range.min,max:range.max,step:range.step||1,value:settings[key]??range.min,canAuto:name==='exposure'&&modes.includes('continuous'),canManual:name!=='exposure'||!modes.length||modes.includes('manual'), autoMode:name==='exposure'&&settings.exposureMode==='continuous'}]
   })
 }
 async function applyControl(control:Control,value:number,autoMode:boolean){
   if(hwBusy.value||!isCapture.value)return;hwBusy.value=true;error.value='';const gen=generation
   try{if(engine.value==='native'){
      const changed=await invoke<Control>('native_control',{name:control.name,value,autoMode});if(gen===generation)controls.value=controls.value.map(c=>c.name===control.name?changed:c)
   }else{const t=stream?.getVideoTracks()[0];if(!t)return;let advanced:Record<string,number|string>={}
     const caps:any=t.getCapabilities?.()??{}
     if(control.name==='exposure'&&Array.isArray(caps.exposureMode)){if(autoMode&&control.canAuto)advanced.exposureMode='continuous';else if(caps.exposureMode.includes('manual'))advanced.exposureMode='manual'}
     if(!autoMode)advanced[controlKeys[control.name]]=value;await t.applyConstraints({advanced:[advanced] as MediaTrackConstraintSet[]})
     if(gen===generation){webControls(t);const found=controls.value.find(c=>c.name===control.name);if(found&&(found.autoMode!==autoMode||(!autoMode&&Math.abs(found.value-value)>control.step*.51)))flash('Драйвер не подтвердил новое значение.')}
   }}catch(e){if(gen===generation)error.value=readable(e)}finally{hwBusy.value=false}
 }
 async function start(){
   if(busy.value||!selectedCamera.value)return;busy.value=true;error.value='';saved.value='';await cleanup();const gen=generation
   try{const [w,h]=target(), fps=desiredFps.value,cam=selectedCamera.value!;seen.value=cam.label;source.value='live';waiting.value=true
   if(engine.value==='native'){
     nativeActive=true;const info=await invoke<NativeInfo>('native_start',{deviceId:cam.id,width:w,height:h,fps})
     if(gen!==generation)return;cw.value=info.width;ch.value=info.height;rate.value=info.fps;format.value=info.format;controls.value=info.controls||[]
     const poll=async()=>{if(gen!==generation)return;try{
      const data=await invoke<ArrayBuffer|number[]>('native_frame');if(gen!==generation)return
      const buff=Array.isArray(data)?new Uint8Array(data):data
      if(buff.byteLength){const image=await createImageBitmap(new Blob([buff as BlobPart],{type:'image/jpeg'}));if(gen!==generation){image.close();return}releaseLatest();latest=image;cw.value=image.width;ch.value=image.height;first();if(!frozen.value)paint()}
      if(gen===generation)pollTimer=window.setTimeout(poll,Math.max(3,Math.floor(1000/Math.max(1,fps))-5))
      }catch(e){if(gen===generation){await cleanup();error.value=readable(e)}}};poll()
   }else{
     const s=await navigator.mediaDevices.getUserMedia({audio:false,video:{deviceId:{exact:cam.id},width:{ideal:w},height:{ideal:h},frameRate:{ideal:fps}}})
     if(gen!==generation){s.getTracks().forEach(t=>t.stop());return}stream=s;const t=s.getVideoTracks()[0];if(!t)throw Error('Нет видеодорожки')
     const v=document.createElement('video');video=v;v.muted=true;v.playsInline=true;v.srcObject=s;await v.play();if(gen!==generation)return
     const st=t.getSettings();rate.value=st.frameRate||0;format.value='WebView';webControls(t);latest=v
     t.onended=()=>{if(gen===generation){void cleanup();error.value='Камера отключена. Подключи её и обнови список.'}}
     const got=()=>{if(gen!==generation)return;if(v.readyState>=2&&v.videoWidth&&v.currentTime!==lastT){cw.value=v.videoWidth;ch.value=v.videoHeight;lastT=v.currentTime;first();if(!frozen.value)paint()}
       if((v as any).requestVideoFrameCallback)webCb=(v as any).requestVideoFrameCallback(got);else raf=requestAnimationFrame(got)};got()
   }
   if(!hasImage.value&&gen===generation)firstTimer=window.setTimeout(()=>{if(gen===generation&&!hasImage.value)error.value='Камера открыта, но кадр ещё не получен. Проверь режим USB: Application или выбери меньшее разрешение.'},8000)
   }catch(e){if(gen===generation){await cleanup();error.value=readable(e)}}finally{busy.value=false}
 }
 async function testMode(){if(busy.value)return;busy.value=true;await cleanup();error.value='';saved.value='';test=makeChart();latest=test;cw.value=test.width;ch.value=test.height;source.value='test';seen.value='Оптика · лист 04';format.value='RGB';first();await nextTick();paint();busy.value=false}
 async function stop(){if(busy.value)return;busy.value=true;await cleanup();error.value='';busy.value=false}
 async function switchEngine(e:string){if(!desktop||busy.value||engine.value===e)return;busy.value=true;await cleanup();engine.value=e==='native'?'native':'web';selected.value='';cameras.value=[];error.value='';await refresh();busy.value=false}
 function freeze(){if(!anyImage.value)return;if(!frozen.value&&latest){still=document.createElement('canvas');still.width=cw.value;still.height=ch.value;still.getContext('2d')!.drawImage(latest,0,0,cw.value,ch.value);frozen.value=true}else{frozen.value=false;still=null}paint()}
 function reset(){exposure.value=0;brightness.value=100;contrast.value=100;rotation.value=0;mirror.value=false;paint()}
 async function snap(){if(!anyImage.value||!frame.value)return;const data=frame.value.toDataURL('image/png');const name='Fizik-'+new Date().toISOString().replace(/[:.]/g,'-')+'.png'
 try{if(desktop){const path=await invoke<string>('save_snapshot',{pngBase64:data.split(',')[1]});saved.value=path;flash('Снимок сохранён: '+path)}else{const link=document.createElement('a');link.download=name;link.href=data;link.click();saved.value=name;flash('Снимок сохранён')}}catch(e){error.value=readable(e)}}
 async function fullscreen(){if(!stageEl.value)return;try{if(document.fullscreenElement)await document.exitFullscreen();else await stageEl.value.requestFullscreen()}catch{flash('Полный экран недоступен в этом окне')}}
 function onFs(){full.value=!!document.fullscreenElement}
 function key(e:KeyboardEvent){const tag=(e.target as Element)?.tagName;if(['INPUT','SELECT','TEXTAREA','BUTTON'].includes(tag)||e.repeat||e.ctrlKey||e.metaKey||e.altKey||!anyImage.value)return;
 if(e.code==='Space'){e.preventDefault();freeze()}else if(e.code==='KeyF')fullscreen();else if(e.code==='KeyS')snap()}
 const fix=()=>{exposure.value=1;brightness.value=100;contrast.value=95;flash('Осветление +1 EV применено к изображению')}
 watch([exposure,brightness,contrast,rotation,mirror],paint)
 onMounted(()=>{refresh();document.addEventListener('keydown',key);document.addEventListener('fullscreenchange',onFs)})
 onUnmounted(()=>{void cleanup();clearTimeout(noticeTimer);document.removeEventListener('keydown',key);document.removeEventListener('fullscreenchange',onFs)})
 return {desktop,engine,cameras,selected,selectedCamera,res,desiredFps,source,busy,frozen,waiting,hasImage,anyImage,error,notice,full,exposure,brightness,contrast,rotation,mirror,controls,hwBusy,cw,ch,rate,format,seen,saved,frame,stageEl,isCapture,isTest,refresh,permission,applyControl,start,stop,switchEngine,testMode,freeze,reset,snap,fullscreen,fix,round}
}
