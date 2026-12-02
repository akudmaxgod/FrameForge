import {timelineTime} from './montage-lanes.mjs?v=titles-20261126';

const FRAME = 1000 / 24;
export const MAX_TITLES = 80;
const WIDTH = 1280;
const HEIGHT = 720;

export function resolveTitles(items, timeline) {
  const clips = new Map(timeline.clips.map(clip => [clip.edit_clip_id, clip]));
  return items.flatMap(item => {
    const clip = item.clip_id ? clips.get(item.clip_id) : null;
    if (item.clip_id && !clip) return [];
    const start_ms = clip ? clip.start_ms + (item.offset_ms ?? 0) : item.start_ms;
    const limit = clip ? (clip.base_end_ms ?? clip.start_ms + clip.base_duration_ms) : timeline.duration_ms;
    const end_ms = Math.min(timeline.duration_ms, limit, start_ms + item.duration_ms);
    return end_ms - start_ms >= FRAME ? [{...item, start_ms, end_ms}] : [];
  }).sort((a, b) => a.start_ms - b.start_ms);
}

function titleAt(titles, time) {
  for (let i = titles.length - 1; i >= 0; i--) {
    if (titles[i].start_ms <= time) return time < titles[i].end_ms ? titles[i] : null;
  }
  return null;
}

export function titleMotion(title, time) {
  const phase = Math.max(0, Math.min(1, (time-title.start_ms)/240, (title.end_ms-time)/210));
  return {opacity:phase, offset:Math.round(8 * (1 - phase * (2 - phase)))};
}

export class MontageTitlePreview {
  constructor(stage, load, onError) {
    this.load = load;
    this.onError = onError;
    this.sprites = new Map();
    this.titles = [];
    this.canvas = document.createElement('canvas');
    this.canvas.className = 'montage-title-preview';
    this.canvas.width = WIDTH;
    this.canvas.height = HEIGHT;
    this.canvas.style.visibility = 'hidden';
    this.canvas.dataset.testid = 'montage-title-preview';
    stage.append(this.canvas);
  }
  setTitles(titles) {
    this.titles = titles;
    this.override = null;
  }
  getSprite(title) {
    const {kind,text,subtitle=''} = title;
    const key = JSON.stringify([kind,text,subtitle]);
    if (!this.sprites.has(key)) {
      if (this.sprites.size >= 36) this.sprites.delete(this.sprites.keys().next().value);
      const entry = {};
      this.sprites.set(key, entry);
      entry.pending = this.load({kind,text,subtitle}).then(async artwork => {
        const image = new Image();
        image.src = artwork.image;
        await image.decode();
        entry.art = {image, x:artwork.x, y:artwork.y};
        this.draw(this.time);
      }).catch(error => {
        entry.failed = true;
        this.onError(error);
      });
    }
    return this.sprites.get(key).art;
  }
  draw(time) {
    this.time = time;
    const fallback = titleAt(this.titles,time);
    const title = this.override && this.override.start_ms <= time && time < this.override.end_ms
      ? this.override : fallback;
    if (!title) {
      this.canvas.style.visibility = 'hidden';
      const next = this.titles.find(item => item.start_ms > time && item.start_ms-time < 1500);
      if (next) this.getSprite(next);
      return;
    }
    const art = this.getSprite(title);
    if (!art) {
      this.canvas.style.visibility = 'hidden';
      return;
    }
    const {opacity,offset} = titleMotion(title,time);
    const ctx = this.canvas.getContext('2d');
    ctx.clearRect(0,0,WIDTH,HEIGHT);
    ctx.globalAlpha = opacity;
    ctx.drawImage(art.image,art.x,art.y+offset);
    this.canvas.style.visibility = opacity ? 'visible' : 'hidden';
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

export function mountTitleControls(host,{getDocument,getTimeline,getTime,find,onCommit,onDelete,onPreview,onStopPreview,onError}) {
  const titleBar = node('div',undefined,'montage-tool-actions montage-title-actions');
  const heading = node('h3','Подписи в кадре');
  const status = node('p',undefined,'montage-title-status');
  status.setAttribute('role','status');
  const savedHost = node('div',undefined,'montage-title-list');
  const editor = node('div');
  editor.hidden = true;
  let busy = false, savedSignature;
  const search = button('Подобрать по сценарию',async() => {
    if (busy) return;
    busy = true;
    updateActions();
    status.textContent = 'Подбираю и расставляю подписи…';
    try {
      const suggestions = await find();
      const remaining = MAX_TITLES-(getDocument().titles||[]).length;
      const cards = suggestions.slice(0,Math.max(0,remaining)).map(item=>item.title);
      if (!cards.length) {
        status.textContent = remaining<=0 ? 'Достигнут лимит подписей.' : 'Новых подписей по сценарию не найдено.';
        return;
      }
      await onCommit(cards);
      status.textContent = 'Добавлено на таймлайн: ' + cards.length + '.';
    } catch (error) {
      status.textContent = error.message;
    } finally {
      busy = false;
      updateActions();
    }
  });
  search.className='montage-action-primary';
  const manual = button('Вручную',() => {
    const timeline = getTimeline();
    openEditor({id:crypto.randomUUID(),kind:'place',text:'',subtitle:'',
      start_ms:Math.min(getTime(),timeline.duration_ms-500),duration_ms:3000},false);
  });
  manual.setAttribute('aria-label','Добавить вручную');
  titleBar.append(search,manual);
  host.append(heading,titleBar,status,editor,savedHost);
  function updateActions(duration=getTimeline().duration_ms) {
    const remaining=MAX_TITLES-(getDocument().titles||[]).length;
    search.textContent=busy?'Расставляю подписи…':'Подобрать по сценарию';
    search.disabled=busy||duration<500||remaining<=0;
    manual.disabled=duration<500||remaining<=0;
  }

  function openEditor(title, existing) {
    if (!title) return;
    const timeline = getTimeline();
    const placement = resolveTitles([title],timeline)[0];
    const initialStart = placement?.start_ms ?? Math.min(getTime(),Math.max(0,timeline.duration_ms-500));
    const form = node('form',undefined,'montage-title-form');
    const kind = node('select');
    kind.setAttribute('aria-label','Тип');
    for (const [value,label] of [['place','Место'],['person','Человек']]) {
      const option = node('option',label);option.value=value;kind.append(option);
    }
    kind.value=title.kind;
    titledField(form,'Тип',kind);
    const text = textField(form,'Текст',title.text,84,true);
    const subtitle = textField(form,'Дополнительная строка',title.subtitle||'',78);
    const start = timeField(form,'Начало, с',initialStart,0,Math.max(0,timeline.duration_ms-FRAME));
    const duration = timeField(form,'Длительность, с',title.duration_ms,500,12000);
    const read = () => {
      const name = text.value.trim();
      text.setCustomValidity(name ? '' : 'Введите текст подписи.');
      if (!form.reportValidity()) return null;
      const data = {id:title.id,kind:kind.value,text:name,subtitle:subtitle.value.trim(),duration_ms:Number(duration.value)*1000};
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
    const positions = new Map(effective.map(item=>[item.id,item.start_ms]));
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
    const ordered=[...titles].sort((a,b)=>(positions.get(a.id)??Infinity)-(positions.get(b.id)??Infinity));
    for (const title of ordered) {
      const when = positions.has(title.id) ? timelineTime(positions.get(title.id)) : 'Вне видеоряда';
      const row = node('article',undefined,'montage-title-row');
      const label=node('strong',title.text);label.title=title.text;
      row.append(node('small',when),label,button('Изменить',()=>openEditor(title,true)));
      savedHost.append(row);
    }
  }

  return {render, select(id){openEditor((getDocument().titles||[]).find(t=>t.id===id),true);}};
}
