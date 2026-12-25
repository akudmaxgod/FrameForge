// Arrow, outline and route over a frame. The geometry comes from montage_marks.py; here it is only stroked.
export const MARKS=['arrow','outline','route'];
export const MARK_LOOKS=[['gold','Жёлтая'],['red','Красная'],['white','Белая'],['blue','Голубая']];
export const START_POINTS={arrow:[{x:.3,y:.3},{x:.5,y:.5}],outline:[{x:.38,y:.32},{x:.62,y:.68}],route:[{x:.25,y:.65,label:''},{x:.7,y:.35,label:''}]};
const HINTS={arrow:'Перетащите на кадре точки: 1 — откуда идёт стрелка, 2 — куда показывает.',
  outline:'Перетащите на кадре точки 1 и 2: это углы области, которую надо обвести.',
  route:'Расставьте остановки на кадре. Щелчок по пустому месту добавляет следующую.'};
export const markHint=kind=>HINTS[kind];
const clamp=v=>Math.max(0,Math.min(1,v));

// Same rules as montage_marks.reach and partial.
export function markReach(row,time){
  const length=row.end_ms-row.start_ms,draw={arrow:450,outline:650}[row.kind]??Math.max(900,Math.min(4000,length*.6));
  const t=clamp((time-row.start_ms)/Math.min(draw,length*.6));
  return {share:t*t*(3-2*t),opacity:clamp((row.end_ms-time)/Math.min(280,length/4))};
}
export function partialLine(line,share){
  if(share>=1)return line;
  const run=[0];for(let n=1;n<line.length;n++)run.push(run[n-1]+Math.hypot(line[n][0]-line[n-1][0],line[n][1]-line[n-1][1]));
  const total=Math.max(run.at(-1),1e-6),result=[line[0]];
  for(let n=1;n<line.length;n++){
    const [a,b]=[run[n-1]/total,run[n]/total];
    if(b<share){result.push(line[n]);continue;}
    const t=(share-a)/Math.max(1e-9,b-a);result.push([0,1].map(k=>line[n-1][k]+(line[n][k]-line[n-1][k])*t));break;
  }
  return result;
}
function tipOf(line,head){
  const tip=line.at(-1),back=line.slice(0,-1).findLast(p=>Math.hypot(p[0]-tip[0],p[1]-tip[1])>=head*.8)??line[0];
  const length=Math.max(1e-6,Math.hypot(tip[0]-back[0],tip[1]-back[1])),ux=(tip[0]-back[0])/length,uy=(tip[1]-back[1])/length;
  const base=[tip[0]-ux*head,tip[1]-uy*head],wing=head*.56,body=line.filter(p=>(tip[0]-p[0])*ux+(tip[1]-p[1])*uy>head*.8);
  return [[...(body.length?body:[line[0]]),base],[tip,[base[0]-uy*wing,base[1]+ux*wing],[base[0]+uy*wing,base[1]-ux*wing]]];
}
export function drawMark(ctx,art,share,opacity){
  const {width,height}=ctx.canvas,line=partialLine(art.line,share),{stroke}=art;
  const [body,triangle]=art.head&&line.length>2?tipOf(line,art.head):[line,null];
  const stops=art.stops.filter(stop=>stop.at<=share+1e-6),dots=[...stops];
  if(art.dash&&share<1)dots.push({x:line.at(-1)[0],y:line.at(-1)[1],r:stroke*1.1});
  // Drawn apart at full strength: half-transparent strokes would show where they cross.
  const layer=(colour,extra,alpha)=>{
    const sheet=new OffscreenCanvas(width,height),pen=sheet.getContext('2d');
    pen.strokeStyle=pen.fillStyle=colour;pen.lineCap=pen.lineJoin='round';pen.lineWidth=stroke+2*extra;
    if(art.dash)pen.setLineDash(art.dash);
    pen.beginPath();body.forEach(([x,y],n)=>n?pen.lineTo(x,y):pen.moveTo(x,y));pen.stroke();pen.setLineDash([]);
    if(triangle){pen.beginPath();triangle.forEach(([x,y],n)=>n?pen.lineTo(x,y):pen.moveTo(x,y));pen.closePath();pen.fill();if(extra){pen.lineWidth=2*extra;pen.stroke();}}
    for(const dot of dots){pen.beginPath();pen.arc(dot.x,dot.y,dot.r+extra,0,7);pen.fill();}
    ctx.globalAlpha=opacity*alpha;ctx.drawImage(sheet,0,0);
  };
  layer('rgb(8,12,20)',stroke*.45,150/255);layer(art.colour,0,1);
  ctx.globalAlpha=opacity;ctx.fillStyle='#0b0f16';
  for(const stop of stops){ctx.beginPath();ctx.arc(stop.x,stop.y,stop.r*.45,0,7);ctx.fill();}
  ctx.font=`700 ${art.font}px "FrameForge Golos"`;ctx.textAlign='center';ctx.textBaseline='alphabetic';ctx.lineJoin='round';
  ctx.strokeStyle='#0b0f16';ctx.lineWidth=art.font*.22;
  for(const label of art.labels)if(label.at<=share+1e-6){const at=[label.text,label.x,label.y+art.font*.35];ctx.strokeText(...at);ctx.fillStyle='#ffffff';ctx.fillText(...at);}
  ctx.globalAlpha=1;
}

// Handles over the picture: drag, arrow keys, and a click on an empty place for one more stop.
export class PointEditor{
  constructor(stage,canvas){
    this.canvas=canvas;this.layer=document.createElement('div');this.layer.className='montage-mark-layer';this.layer.hidden=true;stage.append(this.layer);
    this.layer.onpointerdown=event=>{
      if(event.target!==this.layer||!this.many||this.points.length>=8)return;
      const box=this.box();this.points.push({x:clamp((event.clientX-box.left)/box.width),y:clamp((event.clientY-box.top)/box.height),label:''});
      this.draw();this.changed(true);
    };
    new ResizeObserver(()=>{if(!this.layer.hidden)this.place();}).observe(stage);
  }
  box(){return this.canvas.getBoundingClientRect();}
  open(points,many,changed){this.points=points;this.many=many;this.changed=changed;this.layer.hidden=false;this.layer.classList.toggle('is-many',many);this.draw();}
  close(){this.layer.hidden=true;this.layer.replaceChildren();this.changed=null;}
  place(){
    const box=this.box(),host=this.layer.parentElement.getBoundingClientRect();
    [...this.layer.children].forEach((handle,n)=>{
      handle.style.left=`${box.left-host.left+this.points[n].x*box.width}px`;handle.style.top=`${box.top-host.top+this.points[n].y*box.height}px`;
    });
  }
  draw(){
    this.layer.replaceChildren(...this.points.map((point,n)=>{
      const handle=document.createElement('button');handle.type='button';handle.dataset.n=n+1;handle.setAttribute('aria-label',`Точка ${n+1}: сдвиг стрелками`);
      handle.onpointerdown=event=>{event.preventDefault();handle.setPointerCapture(event.pointerId);handle.focus();};
      handle.onpointermove=event=>{
        if(!handle.hasPointerCapture(event.pointerId))return;
        const box=this.box();point.x=clamp((event.clientX-box.left)/box.width);point.y=clamp((event.clientY-box.top)/box.height);this.place();this.changed(false);
      };
      handle.onkeydown=event=>{
        const move={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]}[event.key];if(!move)return;
        event.preventDefault();event.stopPropagation();const step=event.shiftKey?.05:.01;
        point.x=clamp(point.x+move[0]*step);point.y=clamp(point.y+move[1]*step);this.place();this.changed(false);
      };
      return handle;
    }));
    this.place();
  }
}
