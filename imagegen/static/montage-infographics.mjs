import {timelineTime} from './montage-lanes.mjs?v=beats-1';
import {SOUND_KINDS} from './montage-motion.mjs?v=1';
import {MARKS,MARK_LOOKS,PointEditor,START_POINTS,drawMark,markHint,markReach} from './montage-marks.mjs?v=1';
import {COLLAGE_LOOKS,CollagePainter} from './montage-collage.mjs?v=1';

export const MAX_GRAPHICS=60;
export const GRAPHIC_KINDS=[['number','Число'],['share','Доля'],['compare','Сравнение'],['timeline','Лента дат'],['arrow','Стрелка'],['outline','Обводка'],['route','Маршрут'],['collage','Коллаж']];
const LOOKS=[['night','Тёмная плашка'],['paper','Светлая плашка'],['clear','Без плашки']];
const PLACES=[['','Как обычно'],['.06|.16','Слева сверху'],['.94|.16','Справа сверху'],['.5|.5','По центру'],
  ['.06|.78','Слева снизу'],['.94|.78','Справа снизу']];
const SOUND={number:'count',share:'count',compare:'sweep',timeline:'pop',arrow:'pop',outline:'pop',route:'sweep',collage:'sweep'};
const LENGTH={number:3800,share:4200,compare:5200,timeline:5800,arrow:3000,outline:3000,route:5000,collage:4500};
const isMark=row=>MARKS.includes(row.kind);
const STEP=1000/24,LEAVE=280;
const clamp=v=>Math.max(0,Math.min(1,v));

// Same rules as montage_infographics.resolve and pose.
export function resolveGraphics(rows,timeline){
  const clips=new Map(timeline.clips.map(clip=>[clip.edit_clip_id,clip]));
  return (rows||[]).flatMap(row=>{
    const clip=row.clip_id?clips.get(row.clip_id):null;
    if(row.clip_id&&!clip)return [];
    const start_ms=clip?clip.start_ms+(row.offset_ms||0):row.start_ms;
    const limit=clip&&isMark(row)?clip.base_end_ms??clip.start_ms+clip.base_duration_ms:timeline.duration_ms;
    const end_ms=Math.min(timeline.duration_ms,limit,start_ms+row.duration_ms);
    return end_ms-start_ms>=STEP?[{...row,start_ms,end_ms}]:[];
  }).sort((a,b)=>a.start_ms-b.start_ms);
}
export function graphicPose(row,time,frames=30){
  const entered=time-row.start_ms,left=row.end_ms-time,settle=Math.max(0,1-entered/360);
  return {step:Math.max(0,Math.min(frames-1,Math.floor(entered/STEP+1e-6))),
    opacity:clamp(Math.min(entered/200,left/Math.min(LEAVE,(row.end_ms-row.start_ms)/4))),shift:26*settle*settle};
}

export class MontageGraphicPreview{
  constructor(stage,load,onError){
    this.load=load;this.onError=onError;this.items=[];this.sheets=new Map();this.time=0;
    this.canvas=document.createElement('canvas');
    this.canvas.className='montage-title-preview montage-graphic-preview';
    this.canvas.width=1280;this.canvas.height=720;
    this.canvas.style.visibility='hidden';this.canvas.dataset.testid='montage-graphic-preview';
    stage.append(this.canvas);this.editor=new PointEditor(stage,this.canvas);
    this.collage=new CollagePainter(()=>this.draw(this.time));
    void document.fonts.load('700 30px "FrameForge Golos"','Аа').then(()=>this.draw(this.time));
  }
  setSize(width,height){
    if(width===this.canvas.width&&height===this.canvas.height)return;
    this.canvas.width=width;this.canvas.height=height;this.canvas.style.visibility='hidden';
  }
  sheet({kind,look='night',title='',unit='',values,points}){
    const {width,height}=this.canvas,data={kind,look,title,unit,values,points,width,height},key=JSON.stringify(data);
    if(!this.sheets.has(key)){
      if(this.sheets.size>=12)this.sheets.delete(this.sheets.keys().next().value);
      const entry={};this.sheets.set(key,entry);
      this.load(data).then(async art=>{
        if(art.mark){entry.art=art;this.draw(this.time);return;}
        const image=new Image();image.src=art.sheet;await image.decode();
        entry.art={...art,image};this.draw(this.time);
      }).catch(error=>{entry.failed=true;this.onError(error);});
    }
    return this.sheets.get(key).art;
  }
  draw(time){
    this.time=time;
    const {canvas}=this;
    if(this.override)time=this.override.start_ms+Math.max(0,performance.now()-this.startedAt);
    const all=this.override?[this.override]:this.draft?[...this.items.filter(item=>item.id!==this.draft.id),this.draft]:this.items;
    const row=all.findLast(item=>!isMark(item)&&item.kind!=='collage'&&item.start_ms<=time);
    const marks=all.filter(item=>isMark(item)&&(item===this.draft||item.start_ms<=time&&time<item.end_ms));
    const whole=all.findLast(item=>item.kind==='collage'&&item.start_ms<=time&&time<item.end_ms);
    const next=this.items.find(item=>item.start_ms>time&&item.start_ms-time<2500);
    if(next?.kind==='collage')for(const {asset_id} of next.images)this.collage.image(asset_id);
    else if(next)this.sheet(next);
    const art=row&&time<row.end_ms?this.sheet(row):null;
    const pose=art&&graphicPose(row,time,art.frames);
    const {width,height}=canvas,ctx=canvas.getContext('2d');
    ctx.clearRect(0,0,width,height);
    if(whole)this.collage.draw(ctx,whole,time);
    for(const item of marks){
      const ready=this.sheet(item)?.mark??(item===this.draft?this.draftArt:null);if(!ready)continue;
      if(item===this.draft)this.draftArt=ready;
      const {share,opacity}=item===this.draft?{share:1,opacity:1}:markReach(item,time);
      if(opacity)drawMark(ctx,ready,share,opacity);
    }
    canvas.style.visibility=whole||marks.length||pose?.opacity?'visible':'hidden';
    if(!pose?.opacity)return;
    const scale=Math.min(width/1280,height/720);
    const x=row.position?Math.round(row.position.x*Math.max(0,width-art.width)):art.x;
    const y=(row.position?Math.round(row.position.y*Math.max(0,height-art.height)):art.y)+Math.floor(pose.shift*scale+.5);
    ctx.globalAlpha=pose.opacity;
    ctx.drawImage(art.image,pose.step%art.columns*art.width,Math.floor(pose.step/art.columns)*art.height,art.width,art.height,
      x,y,art.width,art.height);
    ctx.globalAlpha=1;
  }
  // Plays one infographic over the paused picture, before it is placed.
  preview(row,done){
    const show={...row,start_ms:0,end_ms:row.duration_ms};
    this.override=show;this.startedAt=performance.now();
    const tick=()=>{
      if(this.override!==show)return;
      const art=show.kind==='collage'?show.images.every(({asset_id})=>this.collage.image(asset_id)):this.sheet(show);
      if(!art){
        if([...this.sheets.values()].at(-1)?.failed){this.stop();return;}
        this.startedAt=performance.now();
      }
      this.draw(this.time);
      if(performance.now()-this.startedAt<show.duration_ms)requestAnimationFrame(tick);else{this.stop();done?.();}
    };
    requestAnimationFrame(tick);
  }
  // The mark being placed is shown whole, whatever the time.
  edit(row,changed){
    this.draft=row;this.draftArt=null;this.draw(this.time);
    this.editor.open(row.points,row.kind==='route',changed);
  }
  finish(){if(this.draft){this.draft=null;this.editor.close();this.draw(this.time);}}
  stop(){if(this.override){this.override=null;this.draw(this.time);}}
}

const node=(tag,text,cls)=>{const item=document.createElement(tag);if(text!==undefined)item.textContent=text;if(cls)item.className=cls;return item;};
const button=(label,click,cls)=>{const item=node('button',label,cls);item.type='button';item.onclick=click;return item;};
const field=(host,label,input)=>{const box=node('label',label,'montage-field');box.append(input);host.append(box);return input;};
const choice=(host,label,options,value)=>{
  const select=node('select');select.setAttribute('aria-label',label);
  for(const [key,name] of options){const option=node('option',name);option.value=key;select.append(option);}
  select.value=value;return field(host,label,select);
};
const text=(host,label,value,limit)=>{const input=node('input');input.type='text';input.value=value;input.maxLength=limit;return field(host,label,input);};
const figure=(host,label,value,max=1e12)=>{
  const input=node('input');Object.assign(input,{type:'number',min:0,max,step:'any',required:true,value});return field(host,label,input);
};

export function graphicCaption(row){
  if(row.title)return row.title;
  if(row.kind==='collage')return row.images.map(image=>image.label).filter(Boolean).join(' · ')||`Коллаж: ${row.images.length} картинки`;
  if(isMark(row))return row.points.map(point=>point.label).filter(Boolean).join(' → ')||GRAPHIC_KINDS.find(([key])=>key===row.kind)[1];
  if(row.kind==='timeline')return row.values.map(item=>item.label).join(' · ');
  return row.values.map(item=>String(item.value).replace('.',',')+(row.kind==='share'?'%':row.unit?' '+row.unit:'')).join(' · ');
}

export function mountGraphicControls(host,{getDocument,getTimeline,getTime,getPictures,find,onCommit,onDelete,onDeleteAutomatic,onPreview,onStopPreview,onPlace,onSeek,onError}){
  const actions=node('div',undefined,'montage-tool-actions'),status=node('p',undefined,'montage-tool-note');
  status.setAttribute('role','status');
  const editor=node('div'),list=node('div',undefined,'montage-title-list');editor.hidden=true;
  let busy=false,marking=false,signature;
  const search=button('Подобрать по сценарию',async()=>{
    if(busy)return;
    busy=true;render();status.textContent='Ищу в сценарии числа, которые стоит показать…';
    try{
      const found=await find();
      status.textContent=found.count
        ?`Добавлено: ${found.count}. Числа взяты из сценария — проверьте подписи.`
        :'В сценарии не нашлось чисел, которым нужна инфографика.';
      if(!found.by_meaning)status.textContent+=' Без ключа DeepSeek ищу только проценты.';
    }catch(error){status.textContent=error.message;}
    finally{busy=false;render();}
  },'montage-action-primary');
  const manual=button('Вручную',()=>open({id:crypto.randomUUID(),kind:'number',look:'night',title:'',unit:'',values:[{value:100}],
    start_ms:Math.min(getTime(),Math.max(0,getTimeline().duration_ms-1500)),duration_ms:LENGTH.number,sound:SOUND.number},false));
  const marks=MARKS.map(kind=>button(GRAPHIC_KINDS.find(([key])=>key===kind)[1],()=>open({id:crypto.randomUUID(),kind,look:'gold',title:'',unit:'',values:[],
    points:structuredClone(START_POINTS[kind]),start_ms:Math.min(getTime(),Math.max(0,getTimeline().duration_ms-1500)),duration_ms:LENGTH[kind],sound:SOUND[kind]},false)));
  marks.push(button('Коллаж',()=>{
    const at=getTime(),pictures=getPictures(),first=Math.max(0,pictures.findLastIndex(item=>item.start_ms<=at));
    if(pictures.length<2){onError(Error('Для коллажа нужны хотя бы две картинки в монтаже.'));return;}
    const from=Math.min(first,Math.max(0,pictures.length-3));
    open({id:crypto.randomUUID(),kind:'collage',look:'dark',title:'',unit:'',values:[],images:pictures.slice(from,from+3).map(({asset_id})=>({asset_id})),
      start_ms:Math.min(at,Math.max(0,getTimeline().duration_ms-1500)),duration_ms:LENGTH.collage,sound:SOUND.collage},false);
  }));
  const clean=button('Убрать подобранное',()=>onDeleteAutomatic());
  actions.append(search,manual,...marks,clean);
  host.append(node('h3','Инфографика'),node('p','Числа, доли, сравнения, ленты дат, а также стрелки, обводки и маршруты поверх кадра.','montage-tool-note'),
    actions,status,editor,list);

  function close(){marking=false;editor.hidden=true;editor.replaceChildren();onStopPreview();onPlace(null);}
  function open(row,existing){
    if(!row)return;
    if(isMark(row)){openMark(row,existing);return;}
    if(row.kind==='collage'){marking=false;onPlace(null);openCollage(row,existing);return;}
    marking=false;onPlace(null);
    const timeline=getTimeline(),placed=resolveGraphics([row],timeline)[0],begins=placed?.start_ms??0;
    const form=node('form',undefined,'montage-title-form montage-graphic-form'),rows=node('div',undefined,'montage-graphic-values');
    const kind=choice(form,'Вид',GRAPHIC_KINDS.filter(([key])=>!MARKS.includes(key)&&key!=='collage'),row.kind),look=choice(form,'Оформление',LOOKS,row.look||'night');
    const title=text(form,'Заголовок',row.title||'',70),unit=text(form,'Единица (м, человек, лет)',row.unit||'',24);
    for(const input of [title,unit])input.parentElement.classList.add('is-wide');
    form.append(rows);
    let values=structuredClone(row.values);
    const inputs=[];
    const readRows=()=>inputs.map(item=>Object.fromEntries(Object.entries(item).map(([key,input])=>[key,key==='value'?input.valueAsNumber:input.value.trim()])));
    function drawRows(){
      rows.replaceChildren();inputs.length=0;
      const many=['compare','timeline'].includes(kind.value);
      unit.parentElement.hidden=['share','timeline'].includes(kind.value);
      if(!many)values=[{value:values[0]?.value??100}];
      while(many&&values.length<2)values.push({label:'',value:0,text:''});
      values.forEach((value,index)=>{
        const line=node('div',undefined,'montage-graphic-value'),item={};
        if(many){item.label=text(line,kind.value==='timeline'?'Дата':'Название',value.label||'',kind.value==='timeline'?18:40);item.label.required=true;}
        if(kind.value==='timeline')item.text=text(line,'Событие',value.text||'',60);
        else item.value=figure(line,kind.value==='share'?'Процент':'Число',value.value??0,kind.value==='share'?100:1e12);
        if(many&&values.length>2){
          const remove=button('✕',()=>{values=readRows();values.splice(index,1);drawRows();});
          remove.setAttribute('aria-label','Убрать строку '+(index+1));line.append(remove);
        }
        inputs.push(item);rows.append(line);
      });
      if(many&&values.length<5)rows.append(button('Добавить строку',()=>{values=[...readRows(),{label:'',value:0,text:''}];drawRows();}));
    }
    drawRows();
    const seconds=(label,value,min,max)=>{
      const input=node('input');Object.assign(input,{type:'number',step:'any',min,max,required:true,value:Math.round(value)/1000});return field(form,label,input);
    };
    const start=seconds('Начало, с',begins,0,Math.max(0,timeline.duration_ms-STEP)/1000);
    const duration=seconds('Длительность, с',row.duration_ms,1.5,15);
    const spot=row.position?`${row.position.x}|${row.position.y}`:'';
    const places=PLACES.some(([key])=>key===spot)?PLACES:[...PLACES,[spot,'Своё место']];
    const place=choice(form,'Место в кадре',places,spot),sound=choice(form,'Звук',SOUND_KINDS,row.sound||'');
    kind.onchange=()=>{
      values=readRows();sound.value=SOUND[kind.value];duration.value=LENGTH[kind.value]/1000;drawRows();
    };
    const read=()=>{
      if(!form.reportValidity())return null;
      const result={id:row.id,kind:kind.value,look:look.value,title:title.value.trim(),unit:unit.parentElement.hidden?'':unit.value.trim(),
        values:readRows(),duration_ms:duration.valueAsNumber*1000};
      if(sound.value)result.sound=sound.value;
      if(place.value){const [x,y]=place.value.split('|').map(Number);result.position={x,y};}
      const at=start.valueAsNumber*1000;
      if(row.clip_id&&placed&&Math.abs(at-begins)<1)Object.assign(result,{clip_id:row.clip_id,offset_ms:row.offset_ms||0});
      else result.start_ms=at;
      return result;
    };
    const tools=node('div',undefined,'montage-tool-actions'),save=node('button',existing?'Сохранить':'Поставить','montage-action-primary');
    save.type='submit';
    tools.append(save,button('Предпросмотр',()=>{const data=read();if(data)onPreview(data);}),button('Закрыть',close));
    if(existing)tools.append(button('Удалить',async()=>{try{await onDelete(row.id);close();}catch(error){onError(error);}}));
    form.append(tools);
    form.onsubmit=async event=>{
      event.preventDefault();
      const data=read();if(!data||save.disabled)return;
      save.disabled=true;
      try{await onCommit(data);close();}catch(error){onError(error);}finally{save.disabled=false;}
    };
    editor.replaceChildren(form);editor.hidden=false;title.focus();
  }
  // What a mark and a collage have in common: time, sound, the buttons and saving.
  function finishForm(form,row,existing,own,preview){
    const timeline=getTimeline(),placed=resolveGraphics([row],timeline)[0],begins=placed?.start_ms??0;
    const seconds=(label,value,min,max)=>{const input=node('input');Object.assign(input,{type:'number',step:'any',min,max,required:true,value:Math.round(value)/1000});return field(form,label,input);};
    const start=seconds('Начало, с',begins,0,Math.max(0,timeline.duration_ms-STEP)/1000),duration=seconds('Длительность, с',row.duration_ms,1.5,15);
    const sound=choice(form,'Звук',SOUND_KINDS,row.sound||'');
    const read=()=>{
      if(!form.reportValidity())return null;
      const result={id:row.id,kind:row.kind,title:'',unit:'',values:[],...own(),duration_ms:duration.valueAsNumber*1000};
      if(sound.value)result.sound=sound.value;
      const at=start.valueAsNumber*1000;
      if(row.clip_id&&placed&&Math.abs(at-begins)<1)Object.assign(result,{clip_id:row.clip_id,offset_ms:row.offset_ms||0});
      else{
        // Bound to the clip under it, so it moves together with this picture.
        const clip=timeline.clips.findLast(item=>item.start_ms<=at);
        if(clip)Object.assign(result,{clip_id:clip.edit_clip_id,offset_ms:Math.max(0,at-clip.start_ms)});else result.start_ms=at;
      }
      return result;
    };
    const tools=node('div',undefined,'montage-tool-actions'),save=node('button',existing?'Сохранить':'Поставить','montage-action-primary');save.type='submit';
    tools.append(save,button('Предпросмотр',()=>{const data=read();if(data)preview(data);}),button('Закрыть',close));
    if(existing)tools.append(button('Удалить',async()=>{try{await onDelete(row.id);close();}catch(error){onError(error);}}));
    form.append(tools);
    form.onsubmit=async event=>{
      event.preventDefault();const data=read();if(!data||save.disabled)return;
      save.disabled=true;try{await onCommit(data);close();}catch(error){onError(error);}finally{save.disabled=false;}
    };
    editor.replaceChildren(form);editor.hidden=false;
    if(existing&&placed)onSeek(placed.start_ms+Math.min(1400,(placed.end_ms-placed.start_ms)/2));
  }
  function openCollage(row,existing){
    onStopPreview();
    const form=node('form',undefined,'montage-title-form montage-graphic-form'),chosen=node('div',undefined,'montage-graphic-values'),shelf=node('div',undefined,'montage-collage-shelf');
    const images=structuredClone(row.images),look=choice(form,'Фон',COLLAGE_LOOKS,row.look);
    const known=getPictures(),all=[...images.filter(image=>!known.some(item=>item.asset_id===image.asset_id)).map(({asset_id})=>({asset_id,name:'Картинка'})),...known];
    const drawImages=()=>{
      shelf.replaceChildren(...all.map(({asset_id,name})=>{
        const n=images.findIndex(image=>image.asset_id===asset_id),pick=button('',()=>{
          if(n<0){if(images.length>=4){onError(Error('В коллаже может быть до четырёх картинок.'));return;}images.push({asset_id});}
          else if(images.length>2)images.splice(n,1);else{onError(Error('В коллаже должно остаться хотя бы две картинки.'));return;}
          drawImages();
        }),picture=node('img');
        picture.src='/api/assets/'+asset_id;picture.alt='';picture.loading='lazy';pick.append(picture);if(n>=0)pick.append(node('b',String(n+1)));
        pick.setAttribute('aria-pressed',String(n>=0));pick.setAttribute('aria-label',name);pick.title=name;return pick;
      }));
      chosen.replaceChildren(...images.map((image,n)=>{const input=text(chosen,`Подпись ${n+1} (можно без неё)`,image.label||'',40);input.oninput=()=>{image.label=input.value.trim();};return input.parentElement;}));
    };
    drawImages();form.append(node('p','Выберите от 2 до 4 картинок. Номер показывает порядок появления.','montage-tool-note'),shelf,chosen);
    finishForm(form,row,existing,()=>({look:look.value,images:images.map(({asset_id,label})=>({asset_id,...(label?{label}:{})}))}),onPreview);
  }
  function openMark(row,existing){
    marking=true;    onStopPreview();
    const form=node('form',undefined,'montage-title-form montage-graphic-form'),stops=node('div',undefined,'montage-graphic-values'),many=row.kind==='route';
    const draft={...row,points:structuredClone(row.points)};
    const look=choice(form,'Цвет',MARK_LOOKS,row.look),title=many?null:text(form,'Подпись (можно без неё)',row.title||'',40);
    title?.parentElement.classList.add('is-wide');
    const show=()=>{draft.look=look.value;if(title)draft.title=title.value.trim();onPlace(draft,changed);};
    let timer;const changed=added=>{if(added){drawStops();show();return;}clearTimeout(timer);timer=setTimeout(()=>{if(form.isConnected)onPlace(draft,changed,true);},40);};
    function drawStops(){
      if(!many)return;
      stops.replaceChildren(...draft.points.map((point,n)=>{
        const line=node('div',undefined,'montage-graphic-value'),name=text(line,'Остановка '+(n+1),point.label||'',40);
        name.oninput=()=>{point.label=name.value.trim();changed(false);};
        if(draft.points.length>2){const remove=button('✕',()=>{draft.points.splice(n,1);drawStops();show();});remove.setAttribute('aria-label','Убрать остановку '+(n+1));line.append(remove);}
        return line;
      }));
    }
    drawStops();form.append(node('p',markHint(row.kind),'montage-tool-note'),stops);
    look.onchange=show;if(title)title.oninput=()=>{draft.title=title.value.trim();changed(false);};
    finishForm(form,row,existing,()=>({look:look.value,title:title?.value.trim()||'',
      points:draft.points.map(({x,y,label})=>({x:+x.toFixed(4),y:+y.toFixed(4),...(label?{label}:{})}))}),data=>{onPlace(null);onPreview(data,show);});
    show();
  }
  function render(){
    const rows=getDocument().infographics||[],timeline=getTimeline(),empty=timeline.duration_ms<1500;
    search.disabled=busy||empty||rows.length>=MAX_GRAPHICS;for(const item of [manual,...marks])item.disabled=busy||empty||rows.length>=MAX_GRAPHICS;
    clean.hidden=!rows.some(row=>row.automatic);clean.disabled=busy;
    const placed=new Map(resolveGraphics(rows,timeline).map(row=>[row.id,row]));
    const current=JSON.stringify([rows,[...placed.values()].map(row=>row.start_ms)]);
    if(current===signature)return;
    signature=current;list.replaceChildren();
    if(!rows.length)return;
    list.append(node('h4','На таймлайне · '+placed.size));
    for(const row of [...rows].sort((a,b)=>(placed.get(a.id)?.start_ms??Infinity)-(placed.get(b.id)?.start_ms??Infinity))){
      const at=placed.get(row.id),line=node('article',undefined,'montage-title-row'),detail=node('div',undefined,'montage-title-detail');
      const caption=node('strong',graphicCaption(row));caption.title=caption.textContent;
      detail.append(caption,node('small',GRAPHIC_KINDS.find(([key])=>key===row.kind)[1]));
      const when=button(at?timelineTime(at.start_ms):'Вне видеоряда',()=>onSeek(at.start_ms+1400),'montage-title-time');
      when.disabled=!at;
      line.append(when,detail,button('Изменить',()=>open(row,true)));list.append(line);
    }
  }
  // Points must not stay on the picture when another tab is opened.
  return {render,leave(){if(marking)close();},select(id){open((getDocument().infographics||[]).find(row=>row.id===id),true);}};
}
