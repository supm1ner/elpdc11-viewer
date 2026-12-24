// Locally drawn calibration specimen. Never sourced from the camera.
export function makeChart(width = 1280, height = 960): HTMLCanvasElement {
  const out = document.createElement('canvas'); out.width=width; out.height=height
  const c=out.getContext('2d')!; c.fillStyle='#153a36';c.fillRect(0,0,width,height)
  const k=Math.min(width/1280,height/960); c.translate((width-1280*k)/2,(height-960*k)/2);c.scale(k,k)
  c.fillStyle='#143d38';c.fillRect(0,0,1280,960)
  c.save();c.translate(640,495);c.rotate(-.021);c.translate(-640,-495)
  c.shadowColor='#081f1baa';c.shadowBlur=30;c.shadowOffsetY=14
  c.fillStyle='#f6f1de';c.fillRect(98,44,1084,862);c.shadowBlur=0;c.shadowOffsetY=0
  const l=156,r=1124, ink='#203e38',orange='#c95732'
  function txt(s:string,x:number,y:number,n:number,font='sans-serif',bold=false,color=ink){c.font=(bold?'600 ':'')+n+'px '+font;c.fillStyle=color;c.fillText(s,x,y)}
  function line(a:number,b:number,x:number,y:number,color:string,w=1){c.beginPath();c.moveTo(a,b);c.lineTo(x,y);c.strokeStyle=color;c.lineWidth=w;c.stroke()}
  function arc(x:number,y:number,rad:number,a:number,b:number,color:string,w=2){c.beginPath();c.arc(x,y,rad,a,b);c.lineWidth=w;c.strokeStyle=color;c.stroke()}
  function arrow(x:number,y:number,a:number,b:number,color:string,w=4){line(x,y,a,b,color,w);let angle=Math.atan2(b-y,a-x);for(const d of [-.5,.5])line(a,b,a-15*Math.cos(angle+d),b-15*Math.sin(angle+d),color,w)}
  txt('ФИЗИКА   /   ОПТИКА',l,107,18,'monospace',true);txt('ЛАБОРАТОРНЫЙ ЛИСТ  04',848,107,17,'monospace')
  line(l,134,r,134,'#9baba0',2);txt('Преломление света',l,226,66,'Georgia',false);txt('Ход луча на границе двух сред',l,274,24,'sans-serif',false,'#55665c')
  const x0=l,y0=324,x1=r,y1=711, mid=507, cx=614;
  c.fillStyle='#e7e8d8';c.fillRect(x0,mid,x1-x0,y1-mid);
  for(let x=x0;x<=x1;x+=28)line(x,y0,x,y1,'#b9c9b860',1);for(let y=y0;y<=y1;y+=28)line(x0,y,x1,y,'#b9c9b860',1)
  line(x0,mid,x1,mid,'#64776b',2);c.setLineDash([9,8]);line(cx,y0+10,cx,y1-10,'#6f8577',2);c.setLineDash([])
  for(let i=0;i<36;i++){let lo=i*Math.PI/18;let rad= i%3===0?90:95;line(cx+rad*Math.cos(lo),mid+rad*Math.sin(lo),cx+101*Math.cos(lo),mid+101*Math.sin(lo),'#92a398',1.5)}
  const ax=400,ay=332,bx=725,by=699;arrow(ax,ay,(ax+cx)/2,(ay+mid)/2,orange,5);line((ax+cx)/2,(ay+mid)/2,cx,mid,orange,5);
  arrow(cx,mid,(bx+cx)/2,(by+mid)/2,orange,5);line((bx+cx)/2,(by+mid)/2,bx,by,orange,5)
  arc(cx,mid,61,Math.atan2(ay-mid,ax-cx),-Math.PI/2,ink);arc(cx,mid,72,Math.atan2(by-mid,bx-cx),Math.PI/2,ink)
  txt('α',cx-34,mid-82,29,'Georgia');txt('β',cx+20,mid+102,29,'Georgia')
  txt('I   ВОЗДУХ',x0+15,mid-22,17,'monospace');txt('II  СТЕКЛО',x0+15,mid+38,17,'monospace')
  txt('n₁ ≈ 1,00',x1-146,mid-22,19,'monospace');txt('n₂ ≈ 1,50',x1-146,mid+38,19,'monospace')
  line(l,752,r,752,'#9baba0',2);txt('n₁ sin α = n₂ sin β',l,816,36,'Georgia');txt('ШКАЛА СЕРОГО',849,784,14,'monospace')
  const ramp=['#293532','#515c54','#7c8477','#a8ac9d','#c9ccba','#edf0db'];ramp.forEach((v,i)=>{c.fillStyle=v;c.fillRect(849+i*42,797,42,24)})
  txt('ОБРАЗЕЦ   /   НЕ ИЗОБРАЖЕНИЕ С КАМЕРЫ',l,865,13,'monospace',false,'#68796e')
  c.restore();return out
}
