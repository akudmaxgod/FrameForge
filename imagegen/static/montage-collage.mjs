// Several pictures on the screen at once: the same places and motion as montage_collage.py.
const LOOKS={dark:'#0E1118',light:'#F2EDE2'},DELAY=160,ENTER=380,LEAVE=280,GROW=.06;
export const COLLAGE_LOOKS=[['dark','Тёмный'],['light','Светлый']];
const clamp=v=>Math.max(0,Math.min(1,v));
export function collageCells(count,width,height){
  const gap=Math.max(4,Math.round(Math.min(width,height)*.02)),columns=count===4?2:height>width?1:count,rows=Math.ceil(count/columns);
  const w=(width-gap*(columns+1))/columns,h=(height-gap*(rows+1))/rows;
  return Array.from({length:count},(_,n)=>[gap+n%columns*(w+gap),gap+Math.floor(n/columns)*(h+gap),w,h]);
}
export function collagePose(row,n,time){
  const t=time-row.start_ms,enter=clamp((t-DELAY*n)/ENTER);
  return [1-(1-enter)**3,1+GROW*clamp(t/(row.end_ms-row.start_ms))];
}
export const collageFade=(row,time)=>clamp(Math.min((time-row.start_ms)/200,(row.end_ms-time)/LEAVE));

export class CollagePainter{
  constructor(ready){this.ready=ready;this.images=new Map();}
  image(asset){
    let entry=this.images.get(asset);
    if(!entry){
      if(this.images.size>=16)this.images.delete(this.images.keys().next().value);
      const image=new Image();entry={};this.images.set(asset,entry);image.src='/api/assets/'+asset;
      image.decode().then(()=>{entry.image=image;this.ready();}).catch(()=>{});
    }
    return entry.image;
  }
  draw(screen,row,time){
    const {width,height}=screen.canvas,scale=Math.min(width/1280,height/720),sheet=new OffscreenCanvas(width,height),ctx=sheet.getContext('2d');
    ctx.fillStyle=LOOKS[row.look];ctx.fillRect(0,0,width,height);
    collageCells(row.images.length,width,height).forEach(([left,top,w,h],n)=>{
      const image=this.image(row.images[n].asset_id),[shown,zoom]=collagePose(row,n,time);
      if(!image||!shown)return;
      const ratio=Math.max(w/image.naturalWidth,h/image.naturalHeight)*zoom,sw=w/ratio,sh=h/ratio,y=Math.round(top+(1-shown)*60*scale);
      ctx.globalAlpha=shown;
      ctx.drawImage(image,(image.naturalWidth-sw)/2,(image.naturalHeight-sh)/2,sw,sh,Math.round(left),y,Math.round(w),Math.round(h));
      const label=row.images[n].label;if(!label)return;
      let size=Math.round(28*scale);const font=()=>{ctx.font=`700 ${size}px "FrameForge Golos"`;return ctx.measureText(label).width;};
      while(font()>w*.92&&size>8)size--;
      ctx.textAlign='center';ctx.textBaseline='alphabetic';ctx.lineJoin='round';ctx.lineWidth=2*Math.round(size*.1);ctx.strokeStyle='#0b0f16';ctx.fillStyle='#ffffff';
      const at=[label,Math.round(left)+w/2,y+h-22*scale];ctx.strokeText(...at);ctx.fillText(...at);
    });
    screen.globalAlpha=collageFade(row,time);screen.drawImage(sheet,0,0);screen.globalAlpha=1;
  }
}
