import {timelineTime} from './montage-lanes.mjs?v=beats-1';
import {titleOrigin} from './montage-titles.mjs?v=title-drag-20261215';

const STYLES=[['outline','Белые с обводкой'],['plate','На тёмной плашке'],['accent','Слово диктора цветом'],['words','По 1–3 слова, крупно']];
const LETTERS=[['small','Мелкие'],['medium','Средние'],['large','Крупные']];
const PLACES=[['bottom','Внизу'],['middle','По центру'],['top','Вверху']];
const SIZES={small:28,medium:34,large:42},PAUSE=700,LINGER=400,BLINK=300,STEP=1000/24,PAGE=60;
const END=/[.!?…]+[»”")]*$/,SOFT=/(?:[,;:]|[—–-])[»”")]*$/;
const letters=text=>[...text].length;

// The rules of montage_captions.py: group, _cut, _rows, resolve and origin.
export function groupCaptions(words,style,portrait){
  const [rowLimit,rowCount,wordLimit]=style==='words'?[portrait?12:18,1,3]:[portrait?22:42,2,99],room=rowLimit*rowCount,cues=[];
  const add=(first,stop)=>cues.push({start:words[first][0],end:words[stop-1][1],first,stop});
  const cut=(first,stop)=>{
    const sizes=words.slice(first,stop).map(word=>letters(word[2])),total=sizes.reduce((sum,n)=>sum+n,0)+sizes.length-1;
    const parts=Math.max(Math.ceil(total/room),Math.ceil(sizes.length/wordLimit)),target=total/parts;
    let begin=0,length=0,made=1;
    sizes.forEach((size,n)=>{
      let grown=length+size+(n>begin?1:0);
      const soft=parts>1&&length>=target*.6&&n>begin&&SOFT.test(words[first+n-1][2]);
      if(n>begin&&(grown>room||n-begin>=wordLimit||soft||made<parts&&2*length+size>=2*target)){add(first+begin,first+n);begin=n;grown=size;made++;}
      length=grown;
    });
    add(first+begin,stop);
  };
  let first=0;
  words.forEach((word,index)=>{
    if(index+1===words.length||END.test(word[2])||words[index+1][0]-word[1]>PAUSE){cut(first,index+1);first=index+1;}
  });
  const until=(end,after)=>after-end<BLINK?after:end;
  return cues.map((cue,index)=>({start:cue.start,first:cue.first,
    end:Math.max(cue.start+1,until(cue.end+LINGER,cues[index+1]?.start??Infinity)),
    rows:splitRows(words.slice(cue.first,cue.stop).map(word=>word[2]),rowLimit,rowCount)}));
}
function splitRows(texts,rowLimit,rowCount){
  const total=texts.reduce((sum,text)=>sum+letters(text),0)+texts.length-1;
  if(rowCount===1||total<=rowLimit||texts.length<2)return [texts];
  let best=Infinity,at=1,top=-1;
  for(let n=1;n<texts.length;n++){
    top+=letters(texts[n-1])+1;const widest=Math.max(top,total-top-1);
    if(widest<best){best=widest;at=n;}
  }
  return [texts.slice(0,at),texts.slice(at)];
}
const voiceOf=doc=>(doc.audio_tracks||[]).find(track=>track.role==='voice'&&track.enabled!==false);
export function resolveCaptions(doc,duration){
  const captions=doc.captions,voice=voiceOf(doc);
  if(!captions||captions.enabled===false||voice?.asset_id!==captions.asset_id)return [];
  const {width=1920,height=1080}=doc.export_settings||{},offset=voice.offset_ms||0,shift=offset-voice.trim_in_ms;
  const high=Math.min(duration,voice.trim_out_ms+shift);
  return groupCaptions(captions.words,captions.style,height>width).flatMap(cue=>{
    const start_ms=Math.max(offset,cue.start+shift),end_ms=Math.min(high,cue.end+shift),count=cue.rows.flat().length;
    return end_ms-start_ms>=STEP?[{start_ms,end_ms,first:cue.first,rows:cue.rows,
      times:captions.words.slice(cue.first,cue.first+count).map(word=>word[0]+shift)}]:[];
  });
}
export function captionAt(cues,time){
  let low=0,high=cues.length;
  while(low<high){const middle=(low+high)>>1;if(cues[middle].start_ms<=time)low=middle+1;else high=middle;}
  const cue=cues[low-1];return cue&&time<cue.end_ms?cue:null;
}

export class MontageCaptionPreview{
  // plaques(start,end) -> [[left,top,right,bottom]] of the captions standing on the screen meanwhile
  constructor(stage,plaques){
    this.plaques=plaques;this.cues=[];this.time=0;this.key='';
    this.canvas=document.createElement('canvas');this.canvas.className='montage-title-preview montage-caption-preview';
    this.canvas.width=1280;this.canvas.height=720;this.canvas.style.visibility='hidden';this.canvas.dataset.testid='montage-caption-preview';
    stage.append(this.canvas);
    // The picture is drawn with the font of the export, so it waits for the font.
    void Promise.all(['700','900'].map(weight=>document.fonts.load(`${weight} 40px "FrameForge Golos"`,'Аа'))).then(()=>{this.key='';this.draw(this.time);});
  }
  set(doc,duration){
    const {width=1920,height=1080}=doc.export_settings||{};
    if(width!==this.canvas.width||height!==this.canvas.height)Object.assign(this.canvas,{width,height});
    const sign=JSON.stringify([doc.audio_tracks,duration,width,height]);
    if(this.words!==doc.captions?.words||this.sign!==sign||JSON.stringify([doc.captions?.style,doc.captions?.enabled])!==this.look){
      this.cues=resolveCaptions(doc,duration);this.words=doc.captions?.words;this.sign=sign;
      this.look=JSON.stringify([doc.captions?.style,doc.captions?.enabled]);
    }
    this.captions=doc.captions;this.key='';this.draw(this.time);
  }
  draw(time){
    this.time=time;
    const cue=captionAt(this.cues,time),{canvas}=this;
    if(!cue){canvas.style.visibility='hidden';this.key='';return;}
    const {style,size,place}=this.captions,active=style==='accent'?Math.max(0,cue.times.findLastIndex(at=>at<=time)):-1;
    const boxes=place==='bottom'?this.plaques(cue.start_ms,cue.end_ms):[],key=JSON.stringify([cue.first,active,boxes]);
    canvas.style.visibility='visible';
    if(key===this.key)return;
    this.key=key;
    const {width,height}=canvas,ctx=canvas.getContext('2d'),portrait=height>width;
    const weight=style==='words'?900:700,lines=cue.rows.map(row=>row.join(' ')),space=text=>ctx.measureText(text).width;
    let font=SIZES[size]*(portrait?width/590:Math.min(width/1280,height/720))*(style==='words'?1.5:1);
    const setFont=()=>{ctx.font=`${weight} ${font}px "FrameForge Golos"`;return Math.max(...lines.map(space));};
    ctx.clearRect(0,0,width,height);
    let widest=setFont();
    if(widest>width*.92){font*=width*.92/widest;widest=setFont();}
    const stroke=style==='plate'?0:Math.max(.5,font*.09),padX=style==='plate'?font*.5:stroke+1,padY=style==='plate'?font*.28:stroke+1,line=font*1.26;
    const w=widest+2*padX,h=line*lines.length+2*padY,x=(width-w)/2;
    let y=Math.round(height*(portrait?.8:.94))-h;
    if(place==='middle')y=(height-h)/2;
    else if(place==='top')y=Math.round(height*(portrait?.12:.06));
    else{
      const gap=Math.round(height*.012);
      for(const [left,top,right,bottom] of [...boxes].sort((a,b)=>b[1]-a[1]))
        if(left<x+w&&x<right&&top<y+h+gap&&y-gap<bottom&&top-gap-h>=0)y=top-gap-h;
    }
    if(style==='plate'){ctx.fillStyle='rgba(11,15,22,.78)';ctx.beginPath();ctx.roundRect(x,y,w,h,font*.3);ctx.fill();}
    ctx.textBaseline='alphabetic';ctx.textAlign='left';ctx.lineJoin='round';ctx.lineWidth=stroke*2;ctx.strokeStyle='#0b0f16';
    const words=[];
    cue.rows.forEach((row,index)=>{
      const left=(width-space(lines[index]))/2,base=y+padY+line*index+font*.98;
      row.forEach((text,n)=>words.push([text,left+(n?space(row.slice(0,n).join(' ')+' '):0),base]));
    });
    if(stroke)for(const word of words)ctx.strokeText(...word);
    words.forEach((word,n)=>{ctx.fillStyle=n===active?'#ffd44d':'#ffffff';ctx.fillText(...word);});
  }
}

const node=(tag,text,cls)=>{const item=document.createElement(tag);if(text!==undefined)item.textContent=text;if(cls)item.className=cls;return item;};
const button=(label,click,cls)=>{const item=node('button',label,cls);item.type='button';item.onclick=click;return item;};

// New text takes the time of the old one: unchanged number of words keeps every word in place.
export function retext(words,first,count,text){
  const old=words.slice(first,first+count),fresh=text.trim().split(/\s+/).filter(Boolean).map(word=>word.slice(0,60));
  const start=old[0][0],end=old.at(-1)[1],step=(end-start)/Math.max(1,fresh.length);
  return [...words.slice(0,first),...fresh.map((word,n)=>fresh.length===old.length?[old[n][0],old[n][1],word]:[start+step*n,start+step*(n+1),word]),...words.slice(first+count)];
}

export function mountCaptionControls(host,{getDocument,getDuration,getTime,make,onEdit,onSeek,isDisposed}){
  const actions=node('div',undefined,'montage-tool-actions'),status=node('p',undefined,'montage-tool-note'),form=node('div',undefined,'montage-title-form');
  status.setAttribute('role','status');
  const list=node('div',undefined,'montage-title-list'),head=node('div',undefined,'montage-caption-head');
  let busy=false,page=0,drawn;
  const create=button('Сделать субтитры',async()=>{
    if(busy)return;
    busy=true;render();
    try{
      const {asset_id,words}=await make((stage,progress)=>{status.textContent=stage+(progress?` · ${progress}%`:'');});
      if(isDisposed())return;
      onEdit(doc=>{const {enabled,...look}=doc.captions||{style:'outline',size:'medium',place:'bottom'};doc.captions={...look,enabled:true,asset_id,words};});
      page=0;status.textContent='Субтитры готовы. Они видны в плеере и попадут в готовое видео.';
    }catch(error){status.textContent=error.message;}
    finally{busy=false;if(!isDisposed())render();}
  },'montage-action-primary');
  const remove=button('Удалить субтитры',()=>{onEdit(doc=>{delete doc.captions;});status.textContent='';});
  actions.append(create,remove);
  const wrap=node('label','Показывать в видео','montage-field montage-caption-switch'),shown=node('input');shown.type='checkbox';wrap.append(shown);
  shown.onchange=()=>onEdit(doc=>{doc.captions.enabled=shown.checked;});
  const selects=[['style','Вид',STYLES],['size','Размер',LETTERS],['place','Место',PLACES]].map(([name,label,options])=>{
    const box=node('label',label,'montage-field'),select=node('select');select.setAttribute('aria-label',label);
    for(const [value,title] of options){const option=node('option',title);option.value=value;select.append(option);}
    select.onchange=()=>onEdit(doc=>{doc.captions[name]=select.value;});box.append(select);form.append(box);return [name,select];
  });
  form.prepend(wrap);
  host.append(node('h3','Субтитры'),node('p','Слова диктора в кадре. Время берётся из озвучки, поэтому правка клипов их не сдвигает.','montage-tool-note'),actions,status,form,head,list);

  function render(){
    const doc=getDocument(),captions=doc.captions,voice=voiceOf(doc),stale=captions&&voice&&voice.asset_id!==captions.asset_id;
    create.disabled=busy||!voice;create.textContent=busy?'Слушаю озвучку…':captions?'Сделать заново':'Сделать субтитры';
    remove.hidden=!captions;remove.disabled=busy;form.hidden=head.hidden=list.hidden=!captions;
    if(!busy){
      if(!voice)status.textContent='Сначала добавьте озвучку на вкладке «Звук».';
      else if(stale)status.textContent='Озвучка заменена: старые субтитры в видео не попадут. Сделайте их заново.';
      else if(/^(Сначала добавьте|Озвучка заменена)/.test(status.textContent))status.textContent='';
    }
    if(!captions){drawn=null;list.replaceChildren();return;}
    shown.checked=captions.enabled!==false;for(const [name,select] of selects)select.value=captions[name];
    const cues=resolveCaptions({...doc,captions:{...captions,enabled:true}},getDuration()),pages=Math.max(1,Math.ceil(cues.length/PAGE));
    page=Math.min(page,pages-1);
    const sign=JSON.stringify([page,cues.map(cue=>[cue.start_ms,cue.rows])]);
    if(sign===drawn)return;
    drawn=sign;
    const turn=step=>{page+=step;render();},before=button('‹',()=>turn(-1)),after=button('›',()=>turn(1));
    before.setAttribute('aria-label','Предыдущие строки');after.setAttribute('aria-label','Следующие строки');before.disabled=!page;after.disabled=page===pages-1;
    head.replaceChildren(node('h4','Строк: '+cues.length));if(pages>1)head.append(before,node('span',`${page+1} из ${pages}`),after);
    list.replaceChildren(...cues.slice(page*PAGE,(page+1)*PAGE).map(cue=>{
      const line=node('div',undefined,'montage-title-row montage-caption-row'),input=node('input'),value=cue.rows.flat().join(' '),at=timelineTime(cue.start_ms);
      input.type='text';input.value=value;input.setAttribute('aria-label','Субтитр '+at);input.title='Сотрите текст, чтобы убрать строку';
      input.onchange=()=>{if(input.value.trim()!==value)onEdit(doc=>{doc.captions.words=retext(doc.captions.words,cue.first,cue.rows.flat().length,input.value);});};
      input.onkeydown=event=>{if(event.key==='Enter')input.blur();};
      line.append(button(at,()=>onSeek(cue.start_ms+30),'montage-title-time'),input);return line;
    }));
  }
  return {render};
}

export function plaqueBoxes(preview,start,end){
  return preview.titles.filter(title=>title.start_ms<end&&title.end_ms>start).flatMap(title=>{
    const art=preview.getSprite(title);if(!art?.image)return [];
    const {x,y}=titleOrigin(art,title,preview.canvas.width,preview.canvas.height);
    return [[x,y,x+art.image.width,y+art.image.height]];
  });
}
