<script setup lang="ts">
import {ref,computed} from 'vue'
import {Aperture,Camera,ChevronDown,SlidersHorizontal,Radio,ScanLine,Maximize2,Minimize2,Pause,Play,Square,RotateCw,FlipHorizontal2,Undo2,Scan,Sun,Contrast,Focus,Power,RefreshCw,Usb,ChevronRight,Monitor,TriangleAlert,X,Check,Plus,Minus,ArrowUpRight,PanelRightOpen} from 'lucide-vue-next'
import {useViewer} from './viewer'
const {desktop,engine,cameras,selected,selectedCamera,res,desiredFps,source,busy,frozen,waiting,hasImage,anyImage,error,notice,full,exposure,brightness,contrast,rotation,mirror,controls,hwBusy,cw,ch,rate,format,seen,saved,frame,stageEl,isCapture,isTest,refresh,permission,applyControl,start,stop,switchEngine,testMode,freeze,reset,snap,fullscreen,fix,round}=useViewer()
const tab=ref<'image'|'source'>('image')
const status=computed(()=>isTest.value?'Тестовый лист':frozen.value?'Стоп-кадр':isCapture.value?(hasImage.value?'Камера подключена':'Ожидание кадра'):'Камера не подключена')
const outputs=['640x480','800x600','1024x768','1280x960','1280x1024','1600x1200']
const labels:Record<string,string>={exposure:'Экспозиция',brightness:'Яркость',contrast:'Контраст',zoom:'Оптический зум'}
const value=(e:Event)=>Number((e.target as HTMLInputElement).value)
const cssRange=(v:number,lo:number,hi:number)=>({'--p':((v-lo)/(hi-lo)*100)+'%'})
function openSource(){tab.value='source'}
async function openTest(){await testMode();tab.value='image'}
</script>
<template>
<div class="shell">
<header class="top">
  <div class="brand"><div class="brand-mark" aria-hidden="true"><svg viewBox="0 0 42 42"><g fill="none" stroke="currentColor" stroke-width="3"><path d="M7 17V8h9M26 8h9v9M35 26v9h-9M16 35H7v-9"/><circle cx="21" cy="21" r="7"/></g></svg></div><div><strong>Фокус</strong><small>ДОКУМЕНТ-КАМЕРА</small></div></div>
  <div class="head-status" :class="{active:isCapture&&hasImage,sample:isTest}"><i/>{{status}}</div>
  <button class="snap" :disabled="!anyImage" @click="snap"><Camera :size="17"/>Снимок <kbd>S</kbd></button>
</header>
<main>
<div class="page-title"><div><div class="eyebrow"><span class="slash"></span> ОПТИЧЕСКАЯ ЛАБОРАТОРИЯ</div><h1>Рабочий стол</h1></div>
  <button class="chart-link" :class="{chosen:isTest}" @click="openTest" :disabled="busy"><ScanLine :size="16"/>Тестовый лист<ArrowUpRight :size="14"/></button>
</div>
<div class="layout">
<section class="view-panel" ref="stageEl">
<div class="stage-head"><span class="section-title"><span class="reticle-small"></span> Поле просмотра</span><span class="source-tag" :class="{test:isTest}">{{isTest?'ТЕСТ':isCapture?'КАМЕРА':'РЕЖИМ ОЖИДАНИЯ'}}</span></div>
<div class="viewport" :class="{loaded:anyImage}">
<canvas ref="frame" v-show="anyImage" aria-label="Изображение документ-камеры или тестового листа"></canvas>
<template v-if="!anyImage">
<div class="corn c1"></div><div class="corn c2"></div><div class="corn c3"></div><div class="corn c4"></div>
<div class="empty"><div class="empty-port"><Scan :size="39" :stroke-width="1"/><i/></div><h2>{{waiting?'Ожидание первого кадра':'Здесь появится изображение'}}</h2><p>{{waiting?'Если кадра нет, останови захват и проверь режим USB: Application.':'Подключи Epson ELPDC11 по USB или открой тестовый лист, чтобы проверить настройки.'}}</p><div v-if="!waiting" class="empty-actions"><button class="primary" @click="openSource"><Usb :size="15"/>Выбрать камеру</button><button @click="openTest" :disabled="busy">Тестовый лист</button></div></div>
</template>
<div v-if="anyImage && frozen" class="frozen-pill"><Pause :size="13"/>Стоп-кадр</div>
<div v-if="full" class="projection-tools"><button @click="fullscreen" title="Выйти из полного экрана"><Minimize2 :size="19"/> Выйти</button></div>
</div>
<div class="under">
  <div class="signal" :class="{active:anyImage}"><i/><span>{{isTest?'Оптика · лист 04':isCapture?seen:'Нет сигнала'}}</span></div>
  <span class="dat" v-if="anyImage">{{cw}} × {{ch}}<b v-if="isCapture && rate"> / {{round(rate)}} FPS</b></span>
</div>
<div class="toolbar">
 <div class="group"><button :disabled="!anyImage" class="tool with-text" :class="{on:frozen}" @click="freeze" :title="frozen?'Продолжить (пробел)':'Стоп-кадр (пробел)'"><component :is="frozen?Play:Pause" :size="16"/>{{frozen?'Продолжить':'Стоп-кадр'}}</button><span class="vsep"/><button class="tool" aria-label="Повернуть на 90 градусов" title="Поворот на 90°" :disabled="!anyImage" @click="rotation=(rotation+90)%360"><RotateCw :size="17"/></button><button class="tool" :class="{on:mirror}" :aria-pressed="mirror" aria-label="Отразить по горизонтали" title="Зеркально" :disabled="!anyImage" @click="mirror=!mirror"><FlipHorizontal2 :size="17"/></button></div>
 <button class="tool with-text" title="Полный экран (F)" @click="fullscreen" :disabled="!anyImage"><Maximize2 :size="16"/><span>Полный экран</span></button>
</div>
</section>
<aside class="inspector">
<nav class="switcher" aria-label="Панель настроек"><button :class="{current:tab==='image'}" @click="tab='image'"><SlidersHorizontal :size="15"/>Изображение</button><button :class="{current:tab==='source'}" @click="tab='source'"><Usb :size="15"/>Источник</button></nav>
<section v-if="tab==='image'" class="control-body">
 <div class="eyebrow sub"><i/> НАСТРОЙКА КАДРА</div>
 <h2>Свет и тон</h2><p class="muted description">Обработка изображения, без изменения настроек камеры.</p>
 <div class="adjust"><label for="exp"><span><Aperture :size="15"/>Осветление</span><output>{{exposure>0?'+':''}}{{round(exposure)}} EV</output></label><input id="exp" type="range" min="-2" max="3" step=".1" v-model.number="exposure" :style="cssRange(exposure,-2,3)"><div class="scale"><span>−2 EV</span><span>+3 EV</span></div></div>
 <div class="adjust"><label for="br"><span><Sun :size="15"/>Яркость</span><output>{{brightness}}%</output></label><input id="br" type="range" min="50" max="200" v-model.number="brightness" :style="cssRange(brightness,50,200)"></div>
 <div class="adjust"><label for="co"><span><Contrast :size="15"/>Контраст</span><output>{{contrast}}%</output></label><input id="co" type="range" min="50" max="160" v-model.number="contrast" :style="cssRange(contrast,50,160)"></div>
 <div class="lamp"><span class="lampicon"><Sun :size="18"/></span><div><strong>Тёмный кадр?</strong><small>После включения подсветки</small></div><button title="Применить осветление +1 EV" @click="fix">+1 EV</button></div>
 <button class="reset" @click="reset"><Undo2 :size="14"/>Сбросить коррекцию</button>
 <div class="footnote"><div class="hline"></div><span class="mini">АППАРАТНЫЕ ПАРАМЕТРЫ</span><button class="text-btn" @click="openSource">Настройки камеры <ChevronRight :size="15"/></button></div>
</section>
<section v-else class="control-body source-body">
 <div class="eyebrow sub"><i/> ПОДКЛЮЧЕНИЕ</div><h2>Источник видео</h2>
 <p class="muted description">На камере выбери <b>USB Mode → Application</b>. Закрой ArcSoft, если она занимает камеру.</p>
 <label v-if="desktop" class="field">Способ захвата<select :value="engine" :disabled="busy||isCapture" @change="switchEngine(($event.target as HTMLSelectElement).value)"><option value="native">DirectShow · основной</option><option value="web">WebView2 · запасной</option></select></label>
 <div class="field"><label for="device">Камера</label><div class="field-row"><select id="device" v-model="selected" :disabled="busy||isCapture"><option value="">{{cameras.length?'Выбери устройство':'Нет доступных устройств'}}</option><option v-for="d in cameras" :key="d.id" :value="d.id">{{d.label}}</option></select><button title="Обновить список" aria-label="Обновить список камер" @click="refresh" :disabled="busy||isCapture"><RefreshCw :size="15"/></button></div></div>
 <button v-if="engine==='web'&&!isCapture&&!cameras.some(c=>c.isEpson)" class="text-btn permission" :disabled="busy" @click="permission">Разрешить доступ к камерам</button>
 <div class="field-row"><label class="field wide">Разрешение<select v-model="res" :disabled="busy||isCapture"><option v-for="r in outputs" :key="r" :value="r">{{r.replace('x',' × ')}}</option></select></label><label class="field">Частота<select v-model.number="desiredFps" :disabled="busy||isCapture"><option v-for="f in [10,15,24,30]" :value="f">{{f}} FPS</option></select></label></div>
 <button v-if="!isCapture" class="primary connect" :disabled="busy||!selectedCamera" @click="start"><Power :size="15"/>Подключить</button><button v-else class="connect" :disabled="busy" @click="stop"><Square :size="14"/>Остановить камеру</button>
 <div class="hline"></div><span class="mini">АППАРАТНЫЕ ПАРАМЕТРЫ</span>
 <p v-if="!controls.length" class="muted">{{isCapture?'Драйвер не передал регулировки. Используй «Свет и тон».':'Появятся после подключения, если их поддерживает драйвер.'}}</p>
 <div class="adjust hw" v-for="c in controls" :key="c.name"><label :for="'hw-'+c.name"><span>{{labels[c.name]||c.name}}</span><output>{{round(c.value)}}</output></label><input :id="'hw-'+c.name" type="range" :min="c.min" :max="c.max" :step="c.step||1" :value="c.value" @change="applyControl(c,value($event),false)" :disabled="hwBusy||!c.canManual||c.autoMode" :style="cssRange(c.value,c.min,c.max)"><label class="check" v-if="c.canAuto"><input type="checkbox" :checked="c.autoMode" :disabled="hwBusy||(!c.canManual&&c.autoMode)" @change="applyControl(c,c.value,($event.target as HTMLInputElement).checked)"> Автоматически</label></div>
</section>
</aside>
</div>
<div class="msg warning" role="alert" v-if="error"><TriangleAlert :size="16"/><span>{{error}}</span><button @click="error=''" aria-label="Закрыть сообщение"><X :size="14"/></button></div>
<footer><span><span class="microdot"></span>ЛОКАЛЬНЫЙ ПРОСМОТР</span><span>EPSON ELPDC11 <b>/</b> UVC</span></footer>
</main><div v-if="notice" role="status" class="toast"><Check :size="15"/>{{notice}}</div>
</div>
</template>
