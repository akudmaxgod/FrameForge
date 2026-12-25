import {timelineTime} from './montage-lanes.mjs?v=beats-1';
import {ACCENT_KINDS,ACCENT_SOUND,MAX_ACCENTS,SOUND_KINDS,resolveAccents} from './montage-motion.mjs?v=1';

const LEVELS=[
  ['calm','Спокойно','Редкие мягкие переходы. Для документального рассказа.'],
  ['lively','Живо','Движение на смене места и мысли, наезды на важных словах.'],
  ['punchy','Ударно','Частые переходы, тряска и вспышки. Для динамичных роликов.'],
];
const node=(tag,text,cls)=>{const item=document.createElement(tag);if(text!==undefined)item.textContent=text;if(cls)item.className=cls;return item;};
const button=(label,click,cls)=>{const item=node('button',label,cls);item.type='button';item.onclick=click;return item;};

export function applyDynamics(doc,level,{transitions,accents}){
  doc.transitions=[...(doc.transitions||[]).filter(row=>!row.automatic),...transitions];
  doc.accents=[...(doc.accents||[]).filter(row=>!row.automatic),...accents];
  delete doc.auto_transitions;
  doc.dynamics={level};
  // The first placement turns the sounds on and lowers the music; later the user's own choice stays.
  doc.sound_design??={enabled:true,volume:.45};
  if(doc.audio_tracks.some(track=>track.role==='music'))doc.music_ducking??=60;
}
export function clearDynamics(doc){
  doc.transitions=(doc.transitions||[]).filter(row=>!row.automatic);
  doc.accents=(doc.accents||[]).filter(row=>!row.automatic);
  delete doc.dynamics;
}

// Makes a clip longer or shorter by a fraction of a second without touching the order of the shots.
function stretch(clip,delta){
  const layer=clip.footage_overlay,covered=layer&&layer.enabled!==false&&!('overlay_start_ms' in layer);
  if(clip.timing_locked||clip.science_atlas||covered&&layer.science_atlas)return false;
  const rate=clip.playback_rate??1,hold=clip.hold_last_ms||0,length=(clip.trim_out_ms-clip.trim_in_ms)/rate+hold+delta;
  if(length<700)return false;
  if(covered&&layer.media_type!=='image'&&layer.trim_in_ms+(length-(layer.hold_last_ms||0))*(layer.playback_rate??1)>layer.source_duration_ms)return false;
  if(clip.media_type==='image'){clip.trim_out_ms+=delta*rate;return true;}
  if(hold){
    if(hold+delta>=0)clip.hold_last_ms=hold+delta;
    else{clip.hold_last_ms=0;clip.trim_out_ms+=(hold+delta)*rate;}
    return true;
  }
  const more=delta*rate;
  if(clip.trim_out_ms+more<=clip.source_duration_ms){clip.trim_out_ms+=more;return true;}
  if(clip.trim_in_ms>=more){clip.trim_in_ms-=more;return true;}
  if(clip.muted===false)return false;
  clip.hold_last_ms=delta;return true;
}
// Moves every cut to the nearest beat; the end of the pair, and so the whole video, stays in place.
export function cutOnBeats(doc,timeline,beats,limit=260){
  const byId=new Map(doc.clips.map(clip=>[clip.edit_clip_id,clip])),result={moved:0,already:0,total:Math.max(0,timeline.clips.length-1)};
  for(let n=1;n<timeline.clips.length;n++){
    const right=timeline.clips[n],at=right.start_ms+(right.in_ms||0)/2;
    const beat=beats.reduce((best,time)=>Math.abs(time-at)<Math.abs(best-at)?time:best,Infinity),delta=beat-at;
    if(!(Math.abs(delta)<=limit))continue;
    if(Math.abs(delta)<21){result.already++;continue;}
    const pair=[timeline.clips[n-1],right].map(clip=>byId.get(clip.edit_clip_id)),saved=pair.map(clip=>({...clip}));
    if(stretch(pair[0],delta)&&stretch(pair[1],-delta))result.moved++;
    else pair.forEach((clip,k)=>Object.assign(clip,saved[k]));
  }
  return result;
}

export function mountDynamicsControls(host,{getDocument,getTimeline,getTime,find,findBeats,onEdit,onPause,onSeek,onError}){
  const levels=node('fieldset',undefined,'montage-dynamics-levels');
  levels.append(node('legend','Насколько динамичным сделать ролик'));
  const inputs=LEVELS.map(([value,label,hint])=>{
    const card=node('label',undefined,'montage-dynamics-level'),input=node('input'),copy=node('span');
    Object.assign(input,{type:'radio',name:'montage-dynamics',value,checked:value==='lively'});
    copy.append(node('strong',label),node('small',hint));card.append(input,copy);levels.append(card);
    return input;
  });
  levels.onkeydown=event=>{if(event.code==='Space'||event.key.startsWith('Arrow'))event.stopPropagation();};
  const actions=node('div',undefined,'montage-tool-actions'),status=node('p',undefined,'montage-tool-note');
  status.setAttribute('role','status');
  let busy=false,signature,level;
  const apply=button('Расставить по сценарию',async()=>{
    if(busy)return;
    const chosen=inputs.find(input=>input.checked).value;
    busy=true;render();status.textContent='Расставляю переходы и акценты…';
    try{
      onPause();
      const found=await find(chosen);
      onEdit(doc=>applyDynamics(doc,chosen,found));
      status.textContent=`Переходов: ${found.transitions.length}, акцентов: ${found.accents.length}${found.by_profile?', по приёмам вашего профиля':''}. Отмена — Ctrl+Z.`;
    }catch(error){status.textContent=error.message;}
    finally{busy=false;render();}
  },'montage-action-primary');
  const remove=button('Убрать расставленное',()=>{onPause();onEdit(clearDynamics);status.textContent='Поставленное вручную сохранено.';});
  actions.append(apply,remove);

  const sounds=node('section',undefined,'montage-tool-card montage-dynamics-sound');
  const slider=(label,max,get,set)=>{
    const box=node('label',label,'montage-field'),input=node('input'),value=node('output');
    Object.assign(input,{type:'range',min:0,max,step:5});input.setAttribute('aria-label',label);
    input.oninput=()=>{value.value=input.value+'%';};
    input.onchange=()=>onEdit(doc=>set(doc,Number(input.value)));
    box.append(value,input);sounds.append(box);
    return ()=>{input.value=get(getDocument());input.oninput();return input;};
  };
  const switchBox=node('label',undefined,'montage-dynamics-switch'),enabled=node('input');
  enabled.type='checkbox';
  enabled.onchange=()=>onEdit(doc=>{doc.sound_design={volume:.45,...doc.sound_design,enabled:enabled.checked};});
  switchBox.append(enabled,node('span','Звуки переходов и акцентов'));
  sounds.append(node('h4','Звук монтажа'),switchBox);
  const soundVolume=slider('Громкость звуков',100,doc=>Math.round((doc.sound_design?.volume??.45)*100),
    (doc,value)=>{doc.sound_design={enabled:true,...doc.sound_design,volume:value/100};});
  const ducking=slider('Музыка тише под голосом',90,doc=>doc.music_ducking||0,(doc,value)=>{doc.music_ducking=value;});
  const duckNote=node('p','Чтобы музыка стихала под голосом, добавьте и озвучку, и музыку.','montage-tool-note');sounds.append(duckNote);

  const rhythm=node('section',undefined,'montage-tool-card montage-dynamics-sound'),rhythmNote=node('p',undefined,'montage-tool-note');
  rhythmNote.setAttribute('role','status');
  const music=()=>getDocument().audio_tracks.find(track=>track.role==='music'&&track.enabled!==false);
  const snap=button('Сдвинуть склейки в такт',async()=>{
    if(busy)return;
    busy=true;render();rhythmNote.textContent='Слушаю музыку…';
    try{
      onPause();
      const track=music(),{beats,tempo}=await findBeats(track.asset_id);
      if(!beats.length)rhythmNote.textContent='У этой музыки нет чёткого ритма, склейки не тронуты.';
      else{
        const inside=beats.filter(time=>time>=track.trim_in_ms&&time<=track.trim_out_ms).map(time=>time-track.trim_in_ms+(track.offset_ms||0));
        let found;onEdit(doc=>{found=cutOnBeats(doc,getTimeline(),inside);});
        rhythmNote.textContent=`Ритм: ${tempo} ударов в минуту. Сдвинуто склеек: ${found.moved} из ${found.total}`+(found.already?`, уже в такт: ${found.already}`:'')+'. Отмена — Ctrl+Z.';
      }
    }catch(error){rhythmNote.textContent=error.message;}
    finally{busy=false;render();}
  });
  rhythm.append(node('h4','Склейки в такт'),node('p','Каждая склейка сдвигается к ближайшему удару музыки не больше чем на четверть секунды. Длина ролика и озвучка не меняются.','montage-tool-note'),snap,rhythmNote);

  const accents=node('section',undefined,'montage-dynamics-accents');
  const add=button('Поставить акцент здесь',()=>{
    const time=getTime(),clip=getTimeline().clips.findLast(item=>item.start_ms<=time&&time<(item.base_end_ms??item.end_ms));
    if(!clip){onError(Error('Поставьте курсор на клип.'));return;}
    onPause();
    onEdit(doc=>{(doc.accents??=[]).push({id:crypto.randomUUID(),clip_id:clip.edit_clip_id,offset_ms:Math.round(time-clip.start_ms),
      kind:'punch',strength:70,sound:ACCENT_SOUND.punch});});
  });
  const list=node('div',undefined,'montage-title-list');
  accents.append(node('h3','Акценты'),node('p','Короткий приём на важном слове: наезд, тряска, вспышка, стоп-кадр.','montage-tool-note'),add,list);
  host.append(node('h3','Динамика'),levels,actions,status,sounds,rhythm,accents);

  const change=(id,edit)=>onEdit(doc=>{
    const row=doc.accents.find(item=>item.id===id);
    if(row){edit(row);delete row.automatic;}
  });
  const select=(label,options,value,onchange)=>{
    const input=node('select');input.setAttribute('aria-label',label);
    for(const [key,name] of options){const option=node('option',name);option.value=key;input.append(option);}
    input.value=value;input.onchange=()=>onchange(input.value);return input;
  };
  function drawList(rows,timeline){
    const placed=resolveAccents(rows,timeline),current=JSON.stringify(placed);
    if(current===signature)return;
    signature=current;list.replaceChildren();
    if(!placed.length){list.append(node('p','Акцентов пока нет.','montage-tool-note'));return;}
    list.append(node('h4','На таймлайне · '+placed.length));
    for(const row of placed){
      const line=node('article',undefined,'montage-accent-row'),when=timelineTime(row.start_ms);
      const seek=button(when,()=>onSeek(Math.max(0,row.start_ms-600)),'montage-title-time');
      seek.setAttribute('aria-label','Перейти к акценту · '+when);
      const power=node('input');Object.assign(power,{type:'range',min:10,max:100,step:5,value:row.strength});
      power.setAttribute('aria-label','Сила акцента · '+when);power.title='Сила';
      power.onchange=()=>change(row.id,item=>{item.strength=Number(power.value);});
      const erase=button('✕',()=>onEdit(doc=>{doc.accents=doc.accents.filter(item=>item.id!==row.id);}));
      erase.setAttribute('aria-label','Удалить акцент · '+when);
      line.append(seek,
        select('Приём · '+when,ACCENT_KINDS,row.kind,kind=>change(row.id,item=>{
          // Keep a sound the user picked, swap only the default one.
          if(item.sound===ACCENT_SOUND[item.kind])item.sound=ACCENT_SOUND[kind];
          item.kind=kind;
        })),
        select('Звук · '+when,SOUND_KINDS,row.sound||'',sound=>change(row.id,item=>{if(sound)item.sound=sound;else delete item.sound;})),
        power,erase);
      list.append(line);
    }
  }
  function render(){
    const doc=getDocument(),timeline=getTimeline(),rows=doc.accents||[];
    if(doc.dynamics?.level!==level){
      level=doc.dynamics?.level;
      const input=inputs.find(item=>item.value===level);if(input)input.checked=true;
    }
    apply.disabled=busy||timeline.clips.length<2;
    remove.hidden=!rows.some(row=>row.automatic)&&!(doc.transitions||[]).some(row=>row.automatic);
    remove.disabled=busy;
    snap.disabled=busy||timeline.clips.length<2||!music();if(!music()&&!busy)rhythmNote.textContent='Сначала добавьте музыку на вкладке «Звук».';
    else if(rhythmNote.textContent.startsWith('Сначала добавьте'))rhythmNote.textContent='';
    if(timeline.clips.length<2&&!busy)status.textContent='Добавьте в монтаж хотя бы два клипа.';
    else if(status.textContent==='Добавьте в монтаж хотя бы два клипа.')status.textContent='';
    enabled.checked=Boolean(doc.sound_design?.enabled);
    soundVolume().parentElement.hidden=!enabled.checked;
    const roles=new Set(doc.audio_tracks.filter(track=>track.enabled!==false).map(track=>track.role));
    const both=roles.has('voice')&&roles.has('music');
    ducking().parentElement.hidden=!both;duckNote.hidden=both;
    add.disabled=!timeline.clips.length||rows.length>=MAX_ACCENTS;
    drawList(rows,timeline);
  }
  render();
  return {render};
}
