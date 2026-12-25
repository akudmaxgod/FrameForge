import {timelineTime} from './montage-lanes.mjs?v=beats-1';

const FRAME = 1000 / 24;
export const MAX_TITLES = 80;
const WIDTH = 1280;
const HEIGHT = 720;
const TITLE_TYPES = [['place','Место'],['person','Персонаж'],['documentary','Титр главы'],['measurement','Число'],['date','Дата']];
const TYPE_LABEL = new Map(TITLE_TYPES);
// Painted by the server (montage_title_styles.py); the same artwork serves preview and export.
export const TITLE_STYLES = [['motion','Моушн'],['ribbon','Лента'],['minimal','Минимал'],['gold','Золото'],['glass','Стекло'],['classic','Классика']];
const STYLE_KEY = 'frameforge.titleStyle';
function savedStyle() {
  try {
    const value = localStorage.getItem(STYLE_KEY);
    return TITLE_STYLES.some(([style]) => style === value) ? value : 'motion';
  } catch { return 'motion'; }
}

export function resolveTitles(items, timeline, includeAutomatic=false) {
  const clips = new Map(timeline.clips.map(clip => [clip.edit_clip_id, clip]));
  const resolved=items.flatMap(item => {
    const clip = item.clip_id ? clips.get(item.clip_id) : null;
    if (item.clip_id && !clip) return [];
    const start_ms = clip ? clip.start_ms + (item.offset_ms ?? 0) : item.start_ms;
    const limit = clip ? (clip.base_end_ms ?? clip.start_ms + clip.base_duration_ms) : timeline.duration_ms;
    const end_ms = Math.min(timeline.duration_ms, limit, start_ms + item.duration_ms);
    return end_ms - start_ms >= FRAME ? [{...item, start_ms, end_ms}] : [];
  });
  for(const clip of includeAutomatic?clips.values():[]){
    const card=clip.documentary_title;
    if(!card)continue;
    const length=clip.base_duration_ms;
    const offset=Math.min(Math.max(0,length-500),card.at_ms??length*(card.at_fraction??0));
    const start_ms=clip.start_ms+offset,end_ms=Math.min(clip.start_ms+length,start_ms+5200,timeline.duration_ms);
    if(end_ms-start_ms>=FRAME)resolved.push({...card,id:'documentary-'+clip.edit_clip_id,start_ms,end_ms});
  }
  return resolved.sort((a,b)=>a.start_ms-b.start_ms);
}

function titleAt(titles, time) {
  for (let i = titles.length - 1; i >= 0; i--) {
    if (titles[i].start_ms <= time && time < titles[i].end_ms) return titles[i];
  }
  return null;
}

export function titleMotion(title,time,animation) {
  const [durationIn,durationOut,tracks]=animation;
  const length=title.end_ms-title.start_ms;
  const clamp=value=>Math.max(0,Math.min(1,value));
  const enter=clamp((time-title.start_ms)/Math.min(durationIn,length*.4));
  const leave=clamp((title.end_ms-time)/Math.min(durationOut,length*.25));
  const clocks={enter,leave,phase:Math.min(enter,leave)};
  const pose={opacity:1,x:0,y:0,width:1,height:1,ink_width:1,ink_opacity:1,frame_x:0};
  for(const [property,[clock,easing,first,last,delay]] of Object.entries(tracks)){
    let t=clamp((clocks[clock]-delay)/(1-delay));
    if(easing==='out')t=1-(1-t)**2;
    else if(easing==='in')t*=t;
    else if(easing==='smooth')t=t*t*(3-2*t);
    pose[property]=first+(last-first)*t;
  }
  return pose;
}

async function decodeArtwork(source) {
  if (!source) return null;
  const image=new Image();
  image.src=source;
  await image.decode();
  return image;
}

function paintCrop(ctx,image,x,y,opacity,width=1,height=1) {
  const w=Math.floor(image.width*width),h=Math.floor(image.height*height);
  if (opacity && w && h) {
    ctx.globalAlpha=opacity;
    ctx.drawImage(image,0,0,w,h,x,y,w,h);
  }
}

// A dragged plaque stores its place as a share of the free space, so it stays
// in the same spot at any export size (same rule as montage_titles.py).
export function titleOrigin(art,title,width,height,position=title.position) {
  const valid=position&&Number.isFinite(position.x)&&Number.isFinite(position.y);
  if(!valid)return {x:art.x,y:art.y};
  const clamp=value=>Math.max(0,Math.min(1,value));
  return {x:Math.round(clamp(position.x)*Math.max(0,width-art.image.width)),
    y:Math.round(clamp(position.y)*Math.max(0,height-art.image.height))};
}

export function paintTitle(canvas,art,title,time,backdrop,position) {
  const {width,height}=canvas;
  const scale=Math.min(width/1280,height/720);
  const pose=titleMotion(title,time,art.animation);
  const origin=titleOrigin(art,title,width,height,position??title.position);
  const x=origin.x+Math.round(pose.x*scale+pose.frame_x*width);
  const y=Math.min(origin.y+Math.round(pose.y*scale),height-art.image.height);
  const ctx=canvas.getContext('2d');
  ctx.clearRect(0,0,width,height);
  if (pose.opacity && title.style==='glass' && title.kind!=='documentary' && backdrop) {
    const source=backdrop();
    ctx.save();
    ctx.beginPath();
    ctx.roundRect(x,y,art.image.width,art.image.height,Math.round(23*scale));
    ctx.clip();
    ctx.globalAlpha=pose.opacity;
    ctx.filter=`blur(${6*scale}px)`;
    ctx.drawImage(source,0,0,width,height);
    ctx.restore();
  }
  paintCrop(ctx,art.image,x,y,pose.opacity,pose.width,pose.height);
  if (art.ink) paintCrop(ctx,art.ink,x,y,pose.opacity*pose.ink_opacity,pose.ink_width);
  ctx.globalAlpha=1;
  return pose.opacity>0;
}

export class MontageTitlePreview {
  constructor(stage, load, onError, backdrop, onMove) {
    this.load = load;
    this.onMove = onMove;
    this.playing = false;
    this.onError = onError;
    this.backdrop = backdrop;
    this.sprites = new Map();
    this.titles = [];
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'montage-title-preview';
    this.canvas.width = WIDTH;
    this.canvas.height = HEIGHT;
    this.canvas.style.visibility = 'hidden';
    this.canvas.dataset.testid = 'montage-title-preview';
    stage.append(this.canvas);
    if (onMove) this.mountHandle(stage);
  }
  mountHandle(stage) {
    const handle=document.createElement('button');
    handle.type='button';
    handle.className='montage-title-position';
    handle.setAttribute('aria-label','Переместить текстовую плашку');
    handle.title='Перетащите текстовую плашку. Home — вернуть на место по умолчанию';
    handle.hidden=true;
    stage.append(handle);
    this.handle=handle;
    const frame=()=>{
      const {canvas}=this;
      const scale=Math.min(canvas.clientWidth/canvas.width,canvas.clientHeight/canvas.height);
      return {scale,left:canvas.offsetLeft+(canvas.clientWidth-canvas.width*scale)/2,
        top:canvas.offsetTop+(canvas.clientHeight-canvas.height*scale)/2};
    };
    this.frame=frame;
    const toPosition=(x,y,art)=>{
      const {width,height}=this.canvas,clamp=v=>Math.max(0,Math.min(1,v));
      return {x:clamp(x/Math.max(1,width-art.image.width)),y:clamp(y/Math.max(1,height-art.image.height))};
    };
    handle.onpointerdown=event=>{
      const shown=this.shown;
      if(!shown||this.playing||event.button!==0)return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      const origin=titleOrigin(shown.art,shown.title,this.canvas.width,this.canvas.height);
      this.drag={id:event.pointerId,clientX:event.clientX,clientY:event.clientY,origin,shown};
    };
    handle.onpointermove=event=>{
      const drag=this.drag;
      if(!drag||drag.id!==event.pointerId)return;
      const dx=event.clientX-drag.clientX,dy=event.clientY-drag.clientY;
      if(!drag.position&&Math.hypot(dx,dy)<3)return;
      const {scale}=frame();
      drag.position=toPosition(drag.origin.x+dx/scale,drag.origin.y+dy/scale,drag.shown.art);
      this.draw(this.time);
    };
    handle.onpointerup=event=>{
      const drag=this.drag;
      if(!drag||drag.id!==event.pointerId)return;
      this.drag=null;
      if(drag.position){
        drag.shown.title.position=drag.position;
        this.onMove(drag.shown.title.id,drag.position);
      }
      this.draw(this.time);
    };
    handle.onlostpointercapture=()=>{if(this.drag){this.drag=null;this.draw(this.time);}};
    handle.onkeydown=event=>{
      const shown=this.shown;
      if(!shown||this.playing||this.drag)return;
      const vectors={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
      if(event.key==='Home'&&shown.title.position){
        event.preventDefault();
        delete shown.title.position;
        this.onMove(shown.title.id,null);
        this.draw(this.time);
        return;
      }
      const vector=vectors[event.key];
      if(!vector)return;
      event.preventDefault();
      const step=event.shiftKey?40:10;
      const origin=titleOrigin(shown.art,shown.title,this.canvas.width,this.canvas.height);
      const position=toPosition(origin.x+step*vector[0],origin.y+step*vector[1],shown.art);
      shown.title.position=position;
      this.onMove(shown.title.id,position);
      this.draw(this.time);
    };
    new ResizeObserver(()=>this.placeHandle()).observe(stage);
  }
  setPlaying(playing) {
    if(this.playing===playing)return;
    this.playing=playing;
    this.placeHandle();
  }
  placeHandle() {
    const handle=this.handle;
    if(!handle)return;
    const shown=this.shown;
    // Only plaques the user placed can move; automatic chapter cards cannot.
    handle.hidden=!shown||this.playing||this.override||String(shown.title.id||'').startsWith('documentary-');
    if(handle.hidden)return;
    const {scale,left,top}=this.frame();
    const origin=titleOrigin(shown.art,shown.title,this.canvas.width,this.canvas.height,this.drag?.position);
    Object.assign(handle.style,{left:`${left+origin.x*scale}px`,top:`${top+origin.y*scale}px`,
      width:`${shown.art.image.width*scale}px`,height:`${shown.art.image.height*scale}px`});
  }
  setSize(width,height) {
    if (width===this.canvas.width && height===this.canvas.height) return;
    this.canvas.width=width;
    this.canvas.height=height;
    this.canvas.style.visibility='hidden';
  }
  setTitles(titles) {
    this.titles = titles;
    this.override = null;
  }
  preview(title) {
    const override = {title,startedAt:null};
    this.override = override;
    const drawFrame = now => {
      if (this.override !== override) return;
      const art = this.getSprite(title);
      if (art?.failed) { this.override=null; this.draw(this.time); return; }
      if (art) override.startedAt ??= now;
      this.draw(this.time);
      if (override.startedAt === null || now-override.startedAt < title.end_ms-title.start_ms) {
        requestAnimationFrame(drawFrame);
      } else {
        this.override = null;
        this.draw(this.time);
      }
    };
    requestAnimationFrame(drawFrame);
  }
  getSprite(title) {
    const {kind,text,subtitle='',style='classic'} = title;
    const {width,height}=this.canvas;
    const key = JSON.stringify([kind,text,subtitle,style,width,height]);
    if (!this.sprites.has(key)) {
      if (this.sprites.size >= 36) this.sprites.delete(this.sprites.keys().next().value);
      const entry = {};
      this.sprites.set(key, entry);
      entry.pending = this.load({kind,text,subtitle,style,width,height}).then(async artwork => {
        const [image,ink]=await Promise.all([decodeArtwork(artwork.base??artwork.image),decodeArtwork(artwork.ink)]);
        entry.art = {...artwork,image,ink};
        this.draw(this.time);
        this.onArt?.();
      }).catch(error => {
        entry.failed = true;
        this.onError(error);
      });
    }
    const entry = this.sprites.get(key);
    return entry.failed ? entry : entry.art;
  }
  draw(time) {
    this.time = time;
    const title = this.override?.title ?? titleAt(this.titles,time);
    if (this.override) time = title.start_ms +
      (this.override.startedAt === null ? 0 : Math.max(0,performance.now()-this.override.startedAt));
    this.shown = null;
    if (!title) {
      this.placeHandle();
      this.canvas.style.visibility = 'hidden';
      const next = this.titles.find(item => item.start_ms > time && item.start_ms-time < 1500);
      if (next) this.getSprite(next);
      return;
    }
    const art = this.getSprite(title);
    if (!art || art.failed) {
      this.placeHandle();
      this.canvas.style.visibility = 'hidden';
      return;
    }
    const dragged=this.drag&&this.drag.shown.title.id===title.id?this.drag.position:undefined;
    const visible=paintTitle(this.canvas,art,title,time,this.backdrop,dragged);
    this.canvas.style.visibility=visible?'visible':'hidden';
    this.shown=visible?{title,art}:null;
    this.placeHandle();
  }
}

function node(tag, text, cls) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (cls) item.className = cls;
  return item;
}

function button(label, click) {
  const item = node('button',label);
  item.type = 'button';
  item.onclick = click;
  return item;
}

function titledField(form, label, input) {
  const field = node('label', label, 'montage-field');
  field.append(input);
  form.append(field);
  return input;
}

function textField(form, label, value, maxLength, required=false) {
  const input = node('input');
  input.type = 'text';
  input.value = value;
  input.maxLength = maxLength;
  input.required = required;
  return titledField(form,label,input);
}

function timeField(form, label, milliseconds, min, max) {
  const input = node('input');
  input.type = 'number';
  input.min = min / 1000;
  input.max = max / 1000;
  input.step = 'any';
  input.required = true;
  input.value = String(Math.round(milliseconds) / 1000);
  return titledField(form,label,input);
}

export function mountTitleControls(host,{getDocument,getTimeline,getTime,find,onCommit,onDelete,onPreview,onStopPreview,onSeek,onError,loadSample}) {
  const titleBar = node('div',undefined,'montage-tool-actions montage-title-actions');
  const heading = node('h3','Подписи в кадре');
  const status = node('p',undefined,'montage-title-status');
  status.setAttribute('role','status');
  const savedHost = node('div',undefined,'montage-title-list');
  const editor = node('div');
  editor.hidden = true;
  let busy = false, searching = false, savedSignature;
  const styleField=node('fieldset',undefined,'montage-title-style');
  styleField.append(node('legend','Стиль плашек'));
  const group=node('div',undefined,'montage-title-choices');
  styleField.append(group);
  group.onkeydown=event=>{
    if(event.code==='Space'||event.key.startsWith('Arrow'))event.stopPropagation();
  };
  let selectedStyle=savedStyle();
  let sampled=false;
  const samples=TITLE_STYLES.map(([style,label])=>{
    const item=node('label',undefined,'montage-title-choice');
    const input=node('input');
    input.type='radio';
    input.name='montage-title-style';
    input.value=style;
    input.checked=style===selectedStyle;
    input.onchange=()=>{
      if(!input.checked)return;
      selectedStyle=style;
      try { localStorage.setItem(STYLE_KEY,style); } catch {}
      updateActions();
    };
    const sample=node('span',undefined,'montage-title-sample');
    sample.setAttribute('aria-hidden','true');
    item.append(input,sample,node('span',label));
    group.append(item);
    return [style,sample];
  });
  function showSamples(){
    if(sampled||!loadSample)return;
    sampled=true;
    for (const [style,sample] of samples) {
      loadSample({kind:'place',text:'Северный порт',subtitle:'Побережье',style,width:640,height:360,sample:true})
        .then(async art=>{
          const image=await decodeArtwork(art.image);
          image.alt='';
          image.style.cssText=`left:${art.x/6.4}%;top:${art.y/3.6}%;width:${image.width/6.4}%`;
          sample.append(image);
        }).catch(()=>{});
    }
  }
  const search = button('Подобрать по сценарию',async() => {
    if (busy) return;
    busy = searching = true;
    updateActions();
    status.textContent = 'Подбираю и расставляю подписи…';
    try {
      const suggestions = await find();
      const remaining = MAX_TITLES-(getDocument().titles||[]).length;
      // Chapter cards keep their own look; every other plate takes the chosen style.
      const cards = suggestions.slice(0,Math.max(0,remaining)).map(item=>item.title.kind==='documentary'
        ?item.title:{...item.title,style:selectedStyle});
      if (!cards.length) {
        status.textContent = remaining<=0 ? 'Достигнут лимит подписей.' : 'Новых подписей по сценарию не найдено.';
        return;
      }
      await onCommit(cards);
      status.textContent = 'Добавлено на таймлайн: ' + cards.length + '.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = searching = false;
      updateActions();
    }
  });
  search.className='montage-action-primary';
  const manual = button('Вручную',() => {
    const timeline = getTimeline();
    openEditor({id:crypto.randomUUID(),kind:'place',style:selectedStyle,text:'',subtitle:'',
      start_ms:Math.min(getTime(),timeline.duration_ms-500),duration_ms:3000},false);
  });
  manual.setAttribute('aria-label','Добавить вручную');
  const needsRestyle = title => title.kind!=='documentary' && (title.style||'classic')!==selectedStyle;
  const restyle = button('Применить стиль ко всем подписям',async() => {
    const timeline = getTimeline();
    const cards = resolveTitles(getDocument().titles||[],timeline).filter(needsRestyle);
    if (!cards.length || busy) return;
    busy = true;
    updateActions();
    try {
      const ids = new Set(cards.map(title=>title.id));
      await onCommit((getDocument().titles||[]).filter(title=>ids.has(title.id))
        .map(title=>({...title,style:selectedStyle})));
      status.textContent = 'Обновлено подписей: ' + cards.length + '.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      updateActions();
    }
  });
  titleBar.append(search,manual,restyle);
  host.append(heading,styleField,titleBar,status,editor,savedHost);
  function updateActions(duration=getTimeline().duration_ms) {
    const remaining=MAX_TITLES-(getDocument().titles||[]).length;
    search.textContent=searching?'Расставляю подписи…':'Подобрать по сценарию';
    search.disabled=busy||duration<500||remaining<=0;
    manual.disabled=busy||duration<500||remaining<=0;
    restyle.hidden=!resolveTitles(getDocument().titles||[],getTimeline()).some(needsRestyle);
    restyle.disabled=busy;
  }

  function openEditor(title, existing) {
    if (!title) return;
    const timeline = getTimeline();
    const placement = resolveTitles([title],timeline)[0];
    const initialStart = placement?.start_ms ?? Math.min(getTime(),Math.max(0,timeline.duration_ms-500));
    const form = node('form',undefined,'montage-title-form');
    const kind = node('select');
    kind.setAttribute('aria-label','Тип');
    for (const [value,label] of TITLE_TYPES) {
      const option = node('option',label);option.value=value;kind.append(option);
    }
    kind.value=title.kind;
    titledField(form,'Тип',kind);
    const text = textField(form,'Текст',title.text,84,true);
    const subtitle = textField(form,'Дополнительная строка',title.subtitle||'',78);
    const style = node('select');
    style.setAttribute('aria-label','Оформление');
    for (const [value,label] of TITLE_STYLES) {
      const option = node('option',label);option.value=value;style.append(option);
    }
    style.value=title.style||'classic';
    titledField(form,'Оформление',style);
    const start = timeField(form,'Начало, с',initialStart,0,Math.max(0,timeline.duration_ms-FRAME));
    const duration = timeField(form,'Длительность, с',title.duration_ms,500,12000);
    const read = () => {
      const name = text.value.trim();
      text.setCustomValidity(name ? '' : 'Введите текст подписи.');
      if (!form.reportValidity()) return null;
      const data = {id:title.id,kind:kind.value,style:style.value,text:name,subtitle:subtitle.value.trim(),duration_ms:Number(duration.value)*1000};
      const time = Number(start.value) * 1000;
      if (title.clip_id && placement && Math.abs(time-initialStart) < 1) {
        return {...data,clip_id:title.clip_id,offset_ms:title.offset_ms};
      }
      return {...data,start_ms:time};
    };
    const save = node('button',existing?'Сохранить подпись':'Поставить подпись');
    save.type='submit';save.className='montage-action-primary';
    const close = () => {editor.replaceChildren();editor.hidden=true;onStopPreview();};
    const actions=node('div',undefined,'montage-tool-actions');
    actions.append(save,button('Предпросмотр',() => {const data=read();if(data)onPreview(data);}),button('Закрыть',close));
    if (existing) actions.append(button('Удалить',async() => {try{await onDelete(title.id);close();}catch(error){onError(error);}}));
    form.append(actions);
    form.onsubmit = async event => {
      event.preventDefault();
      const data = read();
      if (!data||save.disabled) return;
      save.disabled=true;
      try {
        await onCommit([data]);
        close();
      } catch (error) {onError(error);}
      finally {save.disabled=false;}
    };
    editor.hidden=false;
    editor.replaceChildren(form);
    text.focus();
  }

  function render() {
    const timeline=getTimeline();
    const titles = getDocument().titles || [];
    updateActions(timeline.duration_ms);
    const effective = resolveTitles(titles,timeline);
    const placements = new Map(effective.map(item=>[item.id,item]));
    const signature = JSON.stringify([timeline.duration_ms>0,titles,effective.map(item=>[item.id,item.start_ms])]);
    if (signature === savedSignature) return;
    savedSignature = signature;
    savedHost.replaceChildren();
    const listHeading=node('h4',titles.length?'На таймлайне · '+effective.length:'На таймлайне');
    savedHost.append(listHeading);
    if (!titles.length) {
      savedHost.append(node('p',timeline.duration_ms<500
        ?'Добавьте клипы на таймлайн.':'Здесь появятся подписи, добавленные в ролик.','montage-tool-note'));
      return;
    }
    const ordered=[...titles].sort((a,b)=>(placements.get(a.id)?.start_ms??Infinity)-(placements.get(b.id)?.start_ms??Infinity));
    for (const title of ordered) {
      const placement = placements.get(title.id);
      const when = placement ? timelineTime(placement.start_ms) : 'Вне видеоряда';
      const row = node('article',undefined,'montage-title-row');
      row.dataset.kind=title.kind;
      row.dataset.style=title.style||'classic';
      const detail=node('div',undefined,'montage-title-detail');
      const label=node('strong',title.text);label.title=title.text;
      detail.append(label,node('small',TYPE_LABEL.get(title.kind)));
      const timestamp=button(when,()=>onSeek(placement.start_ms+Math.min(600,(placement.end_ms-placement.start_ms)/2)));
      timestamp.className='montage-title-time';
      timestamp.disabled=!placement;
      timestamp.setAttribute('aria-label','Перейти к подписи '+title.text+' · '+when);
      row.append(timestamp,detail,button('Изменить',()=>openEditor(title,true)));
      savedHost.append(row);
    }
  }

  return {render,showSamples, select(id){openEditor((getDocument().titles||[]).find(t=>t.id===id),true);}};
}
