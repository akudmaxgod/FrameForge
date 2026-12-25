import {setIconLabel} from './mirage-ui-icons.mjs?v=1';
import {uploadAudio} from './audio-upload.mjs';
import {buildScienceMovie} from './science-build.mjs';
import {foregroundPairDialog} from './montage-foreground.mjs';
import {overlayFootage,segmentDuration,setClipSpeed} from './montage-layers.mjs?v=map-card-20261126';
import {RAMPS,normalize} from './montage-timeline.mjs?v=beats-1';
import {MontagePlayer} from './montage-player.mjs?v=beats-1';
import {JOIN_SOUND,SOUND_KINDS,TRANSITION_KINDS,makeTransition} from './montage-motion.mjs?v=1';
import {MontageSounds} from './montage-sounds.mjs?v=2';
import {mountDynamicsControls} from './montage-dynamics.mjs?v=profile-1';
import {MAX_GRAPHICS,MontageGraphicPreview,graphicCaption,mountGraphicControls,resolveGraphics} from './montage-infographics.mjs?v=marks-2';
import {MontageCaptionPreview,mountCaptionControls,plaqueBoxes} from './montage-captions.mjs?v=1';
import {MontageLanes,timelineExtent,timelineTime,detachOverlay,moveOverlay,trimTimelineItem} from './montage-lanes.mjs?v=beats-1';
import {mountVoiceFit} from './montage-fit-controls.mjs?v=mirage-icons';
import {mountTransitionControls} from './montage-transitions.mjs?v=dynamics-2';
import {mountMediaLibraryButton} from './media-library-panel.mjs?v=mirage-icons';
import {mountMaterialSearchButton} from './material-search.mjs?v=envato-1';
import {MAX_TITLES, MontageTitlePreview, mountTitleControls, resolveTitles} from './montage-titles.mjs?v=title-drag-20261215';
import {EFFECTS,effectLevel,effectThumbnails} from './montage-effects.mjs?v=montage-effects-20261214';
const sessions=new Map();
const loadingSessions=new Map();
const copy=x=>structuredClone(x),key=id=>'frameforge-edit:'+id;
const time=x=>(x/1000).toFixed(2)+' с';
function node(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n;}
function button(text,fn,icon){const b=node('button');setIconLabel(b,text,icon,{preserveName:true});b.type='button';b.onclick=()=>Promise.resolve().then(fn).catch(e=>b.closest('.montage')?.dispatchEvent(new CustomEvent('montage-error',{detail:e})));return b;}
function field(parent,label,value,change,{min=0,max=86400,step=.1,type='number'}={}){
  const wrap=node('label',label,'montage-field'),input=node('input');input.type=type;
  if(type==='checkbox')input.checked=Boolean(value);else{input.value=value;input.min=min;input.max=max;input.step=step;}
  input.onchange=()=>{if(!input.checkValidity()){input.reportValidity();return;}try{change(type==='checkbox'?input.checked:Number(input.value));}catch(e){parent.closest('.montage')?.dispatchEvent(new CustomEvent('montage-error',{detail:e}));}};wrap.append(input);parent.append(wrap);return input;
}
function persist(s){try{localStorage.setItem(key(s.id),JSON.stringify({revision:s.revision,document:s.doc}));}catch{ s.error='Не удалось сохранить резервный черновик в браузере.';}}
async function flush(s){
  clearTimeout(s.timer);
  if(s.promise){await s.promise;return flush(s);}
  if(s.conflict)throw Error(s.error||'Перечитайте монтаж после конфликта.');
  if(!s.dirty)return;
  const version=s.version,document=copy(s.doc);s.saving=true;s.notify?.();
  s.promise=s.api(`/projects/${s.id}/edit`,{expected_revision:s.revision,document});
  try{
    const result=await s.promise;s.revision=result.revision;s.sources=result.sources;
    if(version===s.version){s.dirty=false;s.error='';try{localStorage.removeItem(key(s.id));}catch{}}
    else persist(s);
  }catch(e){s.error=e.message;s.conflict=e.status===409;persist(s);throw e;}
  finally{s.promise=null;s.saving=false;s.notify?.();}
  if(s.dirty)return flush(s);
}

export async function mountMontage(host,{project,api,downloadZip,notice}){
  const id=project.id;
  let s=sessions.get(id);
  if(!s){
    if(!loadingSessions.has(id))loadingSessions.set(id,(async()=>{
      const result=await api(`/projects/${id}/edit`);const state={id,api,doc:result.document,revision:result.revision,sources:result.sources,lastExport:result.last_export_id,effectsSupported:result.visual_effects_supported,history:[],future:[],version:0,dirty:false,error:'',conflict:false};
      try{const draft=JSON.parse(localStorage.getItem(key(id)));if(draft){state.doc=draft.document;state.dirty=true;state.conflict=draft.revision!==state.revision;state.error=state.conflict?'Серверная версия изменилась. Локальный черновик сохранён. Перечитайте монтаж.':'';}}catch{}
      sessions.set(id,state);return state;
    })());
    try{s=await loadingSessions.get(id);}finally{loadingSessions.delete(id);}
  }else if(!s.dirty&&!s.promise){
    const result=await api(`/projects/${id}/edit`);
    s.effectsSupported=result.visual_effects_supported;
    if(!s.dirty&&!s.promise&&result.revision>s.revision){
      s.doc=result.document;s.revision=result.revision;s.sources=result.sources;s.lastExport=result.last_export_id;
      s.history=[];s.future=[];
    }
  }
  const root=node('section',undefined,'workspace montage');host.append(root);
  root.addEventListener('montage-error',e=>notice(e.detail.message,true));
  const toolbar=node('div',undefined,'montage-toolbar montage-command-bar');
  toolbar.setAttribute('role','group');toolbar.setAttribute('aria-label','Действия монтажа');
  const mediaTools=node('div',undefined,'montage-command-group');
  const searchTools=node('div',undefined,'montage-command-group');
  const historyTools=node('div',undefined,'montage-command-group');
  const outputTools=node('div',undefined,'montage-command-group montage-command-output');
  const status=node('span',undefined,'montage-save');status.setAttribute('role','status');
  toolbar.append(mediaTools,searchTools,historyTools,outputTools);
  root.append(toolbar);
  const disclosure=(title,content,cls='')=>{const d=node('details',undefined,'montage-disclosure '+cls);d.append(node('summary',title),content);return d;};
  const more=node('div',undefined,'montage-more-actions'),morePanel=disclosure('Ещё',more,'montage-more');
  let scienceBuildBusy=false,scienceBuildStop=false,scienceBuildStage='';
  const scienceBuildKey=key(id)+':science-build';
  let selected=null,selectedKind='video',selectedLayer='footage',page=0,disposed=false,job,timer,lanes;
  const stage=node('div',undefined,'montage-stage'),top=node('div',undefined,'montage-top'),inspector=node('aside',undefined,'montage-inspector'),preview=node('div');
  const controls=node('div',undefined,'montage-toolbar'),clock=node('span','0.00 с'),seek=node('input');seek.type='range';seek.min=0;seek.step=1;seek.setAttribute('aria-label','Время монтажа');
  const play=button('▶ Воспроизвести',()=>player.playing?player.pause():player.play());
  stage.tabIndex=0;stage.setAttribute('role','region');stage.setAttribute('aria-label','Предпросмотр видео');
  const loadTitle=title=>api(`/projects/${id}/edit/titles/preview`,title);
  const graphicPreview=new MontageGraphicPreview(stage,data=>api(`/projects/${id}/edit/infographics/preview`,data),
    error=>{if(!disposed)notice(error.message,true);});
  const titlePreview=new MontageTitlePreview(stage,loadTitle,
    error=>{if(!disposed)notice(error.message,true);},()=>player.backdrop(),
    (titleId,position)=>edit(doc=>{
      const title=(doc.titles||[]).find(item=>item.id===titleId);
      if(!title)return;
      if(position)title.position={x:+position.x.toFixed(4),y:+position.y.toFixed(4)};
      else delete title.position;
    }));
  const captionPreview=new MontageCaptionPreview(stage,(start,end)=>plaqueBoxes(titlePreview,start,end));
  titlePreview.onArt=()=>captionPreview.draw(captionPreview.time);
  const player=new MontagePlayer(stage,(t,playing)=>{titlePreview.setPlaying(playing);titlePreview.draw(t);graphicPreview.draw(t);captionPreview.draw(t);seek.value=t;clock.textContent=`${timelineTime(t)} / ${timelineTime(player.duration||0)}`;setIconLabel(play,playing?'Ⅱ Пауза':'▶ Воспроизвести',undefined,{preserveName:true});lanes?.setTime(t,playing);},e=>notice(e.message,true),(clip,changes)=>{
    const base=s.doc.clips.find(c=>c.edit_clip_id===clip.owner_clip_id);
    const layer=base?.footage_overlay;
    if(layer?.overlay_mode!=='card'||layer.source_image_asset_id!==clip.source_image_asset_id)return;
    selected=base.edit_clip_id;selectedKind='video';selectedLayer='footage';
    edit(()=>{
      for(const [field,value] of Object.entries(changes)){
        if(value===null)delete layer[field];
        else layer[field]=value;
      }
    });
  });
  player.sounds=new MontageSounds(()=>api(`/projects/${id}/edit/sounds`),assetId=>api(`/projects/${id}/edit/speech/${assetId}`),
    error=>{if(!disposed)notice(error.message,true);});
  seek.oninput=()=>player.seek(Number(seek.value));
  const jump=direction=>{const clips=player.timeline.clips;const index=clips.findIndex(c=>c.start_ms<=player.time&&player.time<c.end_ms);player.seek(clips[Math.max(0,Math.min(clips.length-1,index+direction))]?.start_ms||0);};
  const fullscreen=button('⛶',()=>stage.requestFullscreen());
  fullscreen.classList.add('montage-fullscreen');fullscreen.title='Полный экран';fullscreen.setAttribute('aria-label','Полный экран');
  controls.append(button('‹ Клип',()=>jump(-1)),play,button('Клип ›',()=>jump(1)),clock,seek,fullscreen);
  field(controls,'Громкость плеера',1,v=>player.masterVolume=v,{min:0,max:1,step:.05});
  preview.className='montage-preview';preview.append(stage,controls);top.append(preview);root.append(top);
  const strip=node('div',undefined,'montage-strip'),pagination=node('div',undefined,'montage-toolbar'),audio=node('div',undefined,'montage-audio'),exports=node('section',undefined,'montage-exports');
  const timelineHost=node('div',undefined,'montage-timeline-host');root.append(timelineHost);
  timelineHost.id='montage-timeline-panel';
  const splitter=node('div',undefined,'montage-preview-splitter');
  splitter.tabIndex=0;splitter.setAttribute('role','separator');
  splitter.setAttribute('aria-label','Высота таймлайна');splitter.setAttribute('aria-orientation','horizontal');
  splitter.setAttribute('aria-controls',timelineHost.id);
  splitter.title='Перетащите для изменения высоты. Двойной щелчок — сброс.';
  const heightKey='frameforge-timeline-height';
  const timelineHeight=()=>timelineHost.getBoundingClientRect().height;
  const minTimelineHeight=140;
  const maxTimelineHeight=()=>Math.max(minTimelineHeight,Math.floor(root.clientHeight*.58));
  const refreshSplitter=()=>{
    splitter.setAttribute('aria-valuemin',String(minTimelineHeight));
    splitter.setAttribute('aria-valuemax',String(maxTimelineHeight()));
    splitter.setAttribute('aria-valuenow',String(Math.round(timelineHeight())));
  };
  const resizeTimeline=height=>{
    const value=Math.round(Math.max(minTimelineHeight,Math.min(maxTimelineHeight(),height)));
    root.style.setProperty('--montage-timeline-height',value+'px');
    refreshSplitter();
  };
  const saveTimelineHeight=()=>{try{localStorage.setItem(heightKey,root.style.getPropertyValue('--montage-timeline-height'));}catch{}};
  try{
    const saved=parseInt(localStorage.getItem(heightKey),10);
    if(saved>=minTimelineHeight)root.style.setProperty('--montage-timeline-height',saved+'px');
  }catch{}
  const resetTimeline=()=>{
    root.style.removeProperty('--montage-timeline-height');
    refreshSplitter();saveTimelineHeight();
  };
  splitter.onpointerdown=e=>{
    if(e.button!==0)return;
    e.preventDefault();splitter.focus({preventScroll:true});player.pause();splitter.setPointerCapture(e.pointerId);
    const y=e.clientY,height=timelineHeight();
    splitter.onpointermove=event=>resizeTimeline(height+y-event.clientY);
    splitter.onlostpointercapture=()=>{splitter.onpointermove=null;saveTimelineHeight();};
  };
  splitter.onkeydown=e=>{
    if(e.key==='Home'){e.preventDefault();resetTimeline();return;}
    if(e.key!=='ArrowUp'&&e.key!=='ArrowDown')return;
    e.preventDefault();player.pause();
    resizeTimeline(timelineHeight()+(e.key==='ArrowUp'?24:-24));saveTimelineHeight();
  };
  splitter.ondblclick=resetTimeline;
  const observeTimelineHeight=new ResizeObserver(refreshSplitter);
  observeTimelineHeight.observe(timelineHost);observeTimelineHeight.observe(root);
  const inspectorPanel=disclosure('Настройки выбранного клипа',inspector,'montage-clip-settings');root.append(inspectorPanel);
  const audioPanel=disclosure('Озвучка и музыка',audio,'montage-audio-settings');
  const sceneList=node('details',undefined,'montage-scene-list');sceneList.append(node('summary','Список сцен'),pagination,strip);root.append(audioPanel,sceneList,exports);root.insertBefore(exports,inspectorPanel);
  const saveStatus=()=>{if(disposed)return;status.textContent=s.saving?'Сохраняю…':s.error?`Не сохранено: ${s.error}`:s.dirty?'Не сохранено':'Сохранено · версия '+s.revision;status.title=status.textContent;status.dataset.dirty=String(s.dirty);status.dataset.error=String(Boolean(s.error));};
  s.notify=saveStatus;
  const changed=()=>{s.version++;s.dirty=true;if(!s.conflict)s.error='';persist(s);clearTimeout(s.timer);s.timer=setTimeout(()=>flush(s).catch(e=>notice(e.message,true)),650);render();};
  const edit=fn=>{const before=copy(s.doc);fn(s.doc);if(JSON.stringify(before)===JSON.stringify(s.doc))return;s.history.push(before);if(s.history.length>60)s.history.shift();s.future=[];changed();};
  const sync=async(addOnly,clipIds)=>{
    await flush(s);
    const result=await api(`/projects/${id}/edit/sync`,{expected_revision:s.revision,document:s.doc,add_only:addOnly,clip_ids:clipIds});
    if(JSON.stringify(s.doc)!==JSON.stringify(result.document))edit(()=>s.doc=result.document);
    if(result.adjusted_clips.length)notice('Обрезки сокращены до длительности новых источников. Изменение можно отменить.');
  };
  const undo=()=>{if(!s.history.length)return;s.future.push(copy(s.doc));s.doc=s.history.pop();changed();};
  const redo=()=>{if(!s.future.length)return;s.history.push(copy(s.doc));s.doc=s.future.pop();changed();};
  const deleteTitle=id=>edit(doc=>{doc.titles=(doc.titles||[]).filter(title=>title.id!==id);});
  const GRAPHIC='graphic:',selectedGraphic=()=>selectedKind==='title'&&selected?.startsWith(GRAPHIC)?selected.slice(GRAPHIC.length):null;
  const deleteGraphic=graphicId=>edit(doc=>{doc.infographics=(doc.infographics||[]).filter(row=>row.id!==graphicId);});
  const deleteSelected=()=>{
    if(selectedGraphic()){deleteGraphic(selectedGraphic());return;}
    if(selectedKind==='title'){
      deleteTitle(selected);
      return;
    }
    if(selectedKind==='video'){
      if(!selected)return;
      const index=s.doc.clips.findIndex(x=>x.edit_clip_id===selected);
      if(index<0)return;
      const toRemove=s.doc.clips[index];
      if(toRemove.footage_overlay&&selectedLayer==='footage'){
        player.pause();selectedLayer='base';edit(()=>{delete toRemove.footage_overlay;toRemove.media_replacement_locked=true;});
        notice('Футаж удалён. Исходный кадр возвращён; длительность и озвучка сохранены. Отмена — Ctrl+Z.');return;
      }
      const name=toRemove.source_kind==='footage'?(toRemove.title||'Футаж'):`Сцена ${sceneMap.get(toRemove.scene_id)?.position||'?'}`;
      edit(doc=>{
        const i=doc.clips.findIndex(x=>x.edit_clip_id===selected);
        if(i>=0){
          doc.clips.splice(i,1);
          if(doc.titles)doc.titles=doc.titles.filter(title=>title.clip_id!==selected);
          for(const list of ['accents','infographics'])if(doc[list])doc[list]=doc[list].filter(row=>row.clip_id!==selected);
          doc.transitions=(doc.transitions||[]).filter(t=>t.left!==selected&&t.right!==selected);
        }
      });
      selected=s.doc.clips[Math.min(index,s.doc.clips.length-1)]?.edit_clip_id||null;
      if(lanes)lanes.selection=selected?{kind:'video',id:selected}:null;
      render();
      notice(`Удалено: ${name}. Отмена — Ctrl+Z.`);
    }else if(selectedKind==='voice'||selectedKind==='music'){
      const a=s.doc.audio_tracks.find(t=>t.role===selectedKind);
      if(!a)return;
      const label=selectedKind==='voice'?'Озвучка':'Музыка';
      edit(doc=>{
        doc.audio_tracks=doc.audio_tracks.filter(t=>t.role!==selectedKind);
      });
      render();
      notice(`Удалена дорожка: ${label}. Отмена — Ctrl+Z.`);
    }
  };
  async function addLibraryItem(item){
    player.pause();
    const target=selected;
    if(selectedKind!=='video'||!s.doc.clips.some(c=>c.edit_clip_id===target&&!c.excluded&&c.source_kind!=='footage'))throw Error('Выберите кадр на таймлайне для ручной вставки.');
    const result=await api(`/projects/${id}/edit/media-library/${item.id}/clip`,{});
    edit(doc=>{if(!overlayFootage(doc,target,result.clip,normalize(doc).clips.find(c=>c.edit_clip_id===target)?.start_ms??0))throw Error('Выбранный кадр изменился. Выберите место вставки снова.');selectedKind='video';selectedLayer='footage';});
    await flush(s);notice('Материал добавлен вручную. Изменение можно отменить.');
  }
  const footageInput=node('input');footageInput.type='file';footageInput.accept='.png,.jpg,.jpeg,.webp,.bmp,.mp4,.mov,.m4v,.mkv,.webm';footageInput.hidden=true;
  const manualTarget=()=>selectedKind==='video'&&s.doc.clips.find(c=>c.edit_clip_id===selected&&!c.excluded&&c.source_kind!=='footage');
  const addFootage=button('Добавить фото / видео',()=>{if(!manualTarget())throw Error('Выберите кадр на таймлайне для ручной вставки.');footageInput.click();});
  footageInput.onchange=async()=>{
    const file=footageInput.files[0];if(!file)return;
    addFootage.disabled=true;player.pause();
    try{
      const target=manualTarget()?.edit_clip_id;
      if(!target)throw Error('Выберите кадр на таймлайне для ручной вставки.');
      if(file.size>512000000)throw Error(`${file.name}: файл должен быть не больше 512 МБ.`);
      const result=await api(`/projects/${id}/edit/video`,file);
      edit(doc=>{if(!overlayFootage(doc,target,result.clip,normalize(doc).clips.find(c=>c.edit_clip_id===target)?.start_ms??0))throw Error('Выбранный кадр изменился. Выберите место вставки снова.');selectedKind='video';selectedLayer='footage';});
      await flush(s);notice('Футаж наложен на выбранный кадр. Изменение можно отменить.');
    }catch(e){notice(e.message,true);}finally{addFootage.disabled=false;footageInput.value='';}
  };
  // Adding hundreds of finished scenes first measures every new video; that
  // work is done in batches here so the overlay shows real progress.
  const addReadyScenes=async()=>{
    if(root.querySelector('.montage-progress-overlay'))return;
    const present=new Set(s.doc.clips.map(c=>c.scene_id));
    const videos=project.scenes.filter(x=>x.video_asset_id&&!x.video_stale&&!present.has(x.id)).map(x=>x.video_asset_id);
    const overlay=node('div',undefined,'montage-progress-overlay');overlay.dataset.testid='montage-add-progress';
    overlay.setAttribute('role','status');overlay.setAttribute('aria-live','polite');
    const card=node('div',undefined,'montage-progress-card'),bar=node('div',undefined,'montage-progress-bar'),fill=node('div',undefined,'montage-progress-fill');
    const detail=node('p','Готовлю список сцен…','montage-progress-detail'),percent=node('strong','0%','montage-progress-percent');
    bar.append(fill);card.append(node('h3','Идёт добавление сцен'),detail,bar,percent);overlay.append(card);root.append(overlay);
    const show=(share,text)=>{const value=Math.round(Math.max(0,Math.min(1,share))*100);fill.style.width=value+'%';percent.textContent=value+'%';detail.textContent=text;bar.setAttribute('aria-valuenow',String(value));};
    bar.setAttribute('role','progressbar');bar.setAttribute('aria-valuemin','0');bar.setAttribute('aria-valuemax','100');
    try{
      for(let i=0;i<videos.length;i+=25){
        show(i/videos.length*.9,`Проверяю видео: ${i} из ${videos.length}`);
        await api(`/projects/${id}/edit/probe`,{asset_ids:videos.slice(i,i+25)});
      }
      show(.92,'Добавляю сцены на таймлайн…');
      await sync(true);
      show(1,'Готово');
      await new Promise(r=>requestAnimationFrame(()=>setTimeout(r,250)));
    }finally{overlay.remove();}
  };
  mediaTools.append(addFootage,footageInput,button('Добавить готовые сцены',async()=>{await addReadyScenes();if(voiceAskPending&&hasActiveClips())await askVoiceFit(voiceAskPending.name);},'plus'));
  function onDocumentChanged(newDoc,newRev,sources,expectedRevision){
      if(newRev===s.revision)return;
      if(s.dirty||s.promise||(expectedRevision!==undefined&&expectedRevision!==s.revision)){
        notice('Монтаж изменился в этой вкладке. Черновик сохранён.',true);return;
      }
      s.history.push(copy(s.doc));s.future=[];
      if(sources)s.sources=sources;
      s.doc = newDoc;
      s.revision = newRev;
      s.dirty = false;
      render();
    }
  mountMediaLibraryButton(searchTools, { projectId: id, api, notice, onManualAdd:addLibraryItem, onDocumentChanged, beforeOpen: async()=>{player.pause();await flush(s);} });
  mountMaterialSearchButton(searchTools, {
    projectId: id,
    api,
    notice,
    beforeOpen: async () => { player.pause(); await flush(s); },
    prepareTimeline: async ({progress,closed}) => {
      await flush(s);
      if(!s.doc.clips.some(c=>!c.excluded))await sync(true);
      await flush(s);
      const hasVoice=s.doc.audio_tracks.some(a=>a.role==='voice'&&a.enabled!==false);
      const hasTiming=s.doc.timing_mode==='voice_fit'&&s.doc.voice_fit?.cues?.length&&!s.doc.voice_fit.stale;
      if(!hasVoice||hasTiming||closed())return;
      const base=`/projects/${id}/edit/voice-fit`,revision=s.revision;
      let fit=await api(base,{expected_revision:revision,timing_mode:'phrases',short_video_policy:'hold'});
      while(['queued','recognizing'].includes(fit.status)){
        if(closed())return;
        progress(fit.stage||'Сопоставляю сцены со словами озвучки');
        await new Promise(resolve=>setTimeout(resolve,900));
        fit=await api(`${base}/${fit.id}`);
      }
      if(closed())return;
      if(fit.status!=='ready'||!fit.proposal?.can_apply)
        throw Error(fit.error||fit.proposal?.conflicts?.[0]?.message||'Не удалось привязать сцены к озвучке.');
      const edit=await api(`${base}/${fit.id}/apply`,{expected_revision:revision});
      onDocumentChanged(edit.document,edit.revision,edit.sources,revision);
    },
    getSelectedClip: () => {
      const clip = s.doc.clips.find(c => c.edit_clip_id === selected);
      const scene = sceneMap.get(clip?.scene_id)?.data;
      return {
        clip_id: manualTarget()?.edit_clip_id || null,
        expected_revision: s.revision,
        quote: scene?.source_quote || '',
        search_text: scene?.source_quote || scene?.beat || '',
      };
    },
    onManualAdd: addLibraryItem,
    onDocumentChanged
  });
  historyTools.append(button('↶ Отменить',()=>undo()),button('↷ Повторить',()=>redo()));
  outputTools.append(status,button('Сохранить',()=>flush(s),'save'),morePanel);
  more.append(button('Обновить все источники',()=>sync(false)));
  more.append(button('Перечитать с сервера',async()=>{if(s.dirty){try{localStorage.setItem(key(id)+':recovery',JSON.stringify(s.doc));}catch{}}const result=await api(`/projects/${id}/edit`);s.doc=result.document;s.revision=result.revision;s.sources=result.sources;s.lastExport=result.last_export_id;s.conflict=false;s.dirty=false;s.error='';s.history=[];s.future=[];localStorage.removeItem(key(id));render();showJob();notice('Монтаж перечитан. Предыдущий несохранённый черновик оставлен в резервной копии браузера.');}));
  more.append(button('Скачать черновик',()=>{const data=localStorage.getItem(key(id)+':recovery');const url=URL.createObjectURL(new Blob([s.dirty?JSON.stringify(s.doc,null,2):data||JSON.stringify(s.doc,null,2)],{type:'application/json'}));const link=node('a');link.href=url;link.download='frameforge-montage-draft.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),5000);}));
  const sceneMap=new Map(project.scenes.map(scene=>[scene.id,scene]));
  const fitHost=node('div',undefined,'montage-tool-pane montage-fit-settings');
  const editorBody=node('div',undefined,'montage-editor-body'),library=node('aside',undefined,'montage-library'),libraryTabs=node('div',undefined,'montage-library-tabs');
  library.setAttribute('aria-label','Материалы проекта');libraryTabs.setAttribute('role','tablist');libraryTabs.setAttribute('aria-label','Инструменты монтажа');
  const transitionPane=node('div',undefined,'montage-tool-pane');
  const transitionControls=mountTransitionControls(transitionPane,{
    getDocument:()=>s.doc,onEdit:edit,onPause:()=>player.pause(),onError:error=>notice(error.message,true),
  });
  const effectsPane=node('div',undefined,'montage-tool-pane');
  effectsPane.append(node('h3','Визуальные эффекты'),node('p','Интенсивность применяется ко всему ролику.','montage-tool-note'));
  const effectControls=new Map(),effectSamples=new Map();
  const effectGrid=node('div',undefined,'montage-effect-grid');
  for(const [key,name] of EFFECTS){
    const label=node('label',undefined,'montage-tool-card montage-effect'),value=node('output'),slider=node('input');
    const sample=node('canvas',undefined,'montage-effect-sample');
    sample.width=256;sample.height=144;sample.setAttribute('aria-hidden','true');
    const effectHeading=node('span',undefined,'montage-tool-card-head');
    slider.type='range';slider.min='0';slider.max='100';slider.step='1';
    slider.setAttribute('aria-label',name);
    const update=()=>{
      value.value=slider.value+'%';
      label.classList.toggle('active',Number(slider.value)>0);
    };
    slider.oninput=()=>{
      update();
      player.previewEffects={...s.doc.visual_effects,[key]:Number(slider.value)};
      player.showEffects(player.previewEffects);
      titlePreview.draw(player.time);
    };
    slider.onchange=()=>{
      player.previewEffects=null;
      edit(doc=>{(doc.visual_effects??={})[key]=Number(slider.value);});
    };
    effectHeading.append(node('strong',name),value);
    label.append(sample,effectHeading,slider);effectGrid.append(label);
    effectControls.set(key,{slider,update});
    effectSamples.set(key,sample);
  }
  let sampledEffects=false;
  const resetEffects=button('Сбросить эффекты',()=>{
    player.previewEffects=null;
    edit(doc=>{doc.visual_effects=Object.fromEntries(EFFECTS.map(([key])=>[key,0]));});
  });
  effectsPane.append(effectGrid,resetEffects);
  const titlesPane=node('div',undefined,'montage-tool-pane montage-titles-pane');
  const titleControls=mountTitleControls(titlesPane,{
    getDocument:()=>s.doc,getTimeline:()=>normalize(s.doc),getTime:()=>player.time,loadSample:loadTitle,
    find:async()=>{
      await flush(s);
      const version=s.version,revision=s.revision;
      const result=await api(`/projects/${id}/edit/titles/suggest`);
      if(version!==s.version||revision!==s.revision||result.revision!==revision)throw Error('Монтаж изменился. Запустите подбор ещё раз.');
      return result.suggestions;
    },
    onCommit:async titles=>{
      const timeline=normalize(s.doc);
      if(resolveTitles(titles,timeline).length!==titles.length)throw Error('Подпись должна находиться в пределах видеоряда.');
      const merged=new Map((s.doc.titles||[]).map(title=>[title.id,title]));
      for(const title of titles)merged.set(title.id,title);
      if(merged.size>MAX_TITLES)throw Error('Достигнут лимит подписей.');
      edit(doc=>{doc.titles=[...merged.values()];});
      await flush(s);
    },
    onDelete:async titleId=>{deleteTitle(titleId);await flush(s);},
    onPreview:title=>{
      const preview=resolveTitles([title],normalize(s.doc))[0];
      if(!preview){notice('Подпись находится за пределами видеоряда.',true);return;}
      player.pause();
      player.seek(preview.start_ms+Math.min(300,(preview.end_ms-preview.start_ms)/2));
      titlePreview.preview(preview);
    },
    onStopPreview:()=>{titlePreview.override=null;titlePreview.draw(player.time);},
    onSeek:time=>{titlePreview.override=null;player.seek(time);},
    onError:error=>notice(error.message,true),
  });
  // Both tools read the saved montage on the server and return only their own rows.
  const silenced=new Set();       // clips whose sound was switched off by «Ход видео»
  const suggestion=async(path,data)=>{
    await flush(s);
    const version=s.version,revision=s.revision;
    const result=await api(`/projects/${id}/edit/${path}`,data&&{...data,expected_revision:revision});
    if(disposed||version!==s.version||revision!==s.revision||result.revision!==revision)throw Error('Монтаж изменился. Запустите подбор ещё раз.');
    return result;
  };
  const dynamicsPane=node('div',undefined,'montage-tool-pane montage-dynamics-pane');
  const dynamicsControls=mountDynamicsControls(dynamicsPane,{
    getDocument:()=>s.doc,getTimeline:()=>normalize(s.doc),getTime:()=>player.time,onEdit:edit,onPause:()=>player.pause(),
    onSeek:time=>player.seek(time),onError:error=>notice(error.message,true),find:level=>suggestion('dynamics',{level}),findBeats:assetId=>api(`/projects/${id}/edit/beats/${assetId}`),
  });
  const graphicsPane=node('div',undefined,'montage-tool-pane montage-graphics-pane');
  const graphicControls=mountGraphicControls(graphicsPane,{
    getDocument:()=>s.doc,getTimeline:()=>normalize(s.doc),getTime:()=>player.time,
    getPictures:()=>{
      const seen=new Set();
      return normalize(s.doc).clips.flatMap(clip=>{
        const asset_id=clip.source_image_asset_id;if(!asset_id||seen.has(asset_id))return [];
        seen.add(asset_id);return [{asset_id,start_ms:clip.start_ms,name:clip.source_kind==='footage'?clip.title||'Футаж':'Сцена '+(sceneMap.get(clip.scene_id)?.position||'?')}];
      });
    },
    find:async()=>{
      const result=await suggestion('infographics/suggest');
      edit(doc=>{doc.infographics=[...(doc.infographics||[]).filter(row=>!row.automatic),...result.suggestions].slice(0,MAX_GRAPHICS);});
      return {count:result.suggestions.length,by_meaning:result.by_meaning};
    },
    onCommit:async row=>{
      if(!resolveGraphics([row],normalize(s.doc)).length)throw Error('Инфографика должна находиться в пределах видеоряда.');
      edit(doc=>{const rows=doc.infographics??=[],index=rows.findIndex(item=>item.id===row.id);if(index<0)rows.push(row);else rows[index]=row;});
      await flush(s);
    },
    onDelete:async graphicId=>{deleteGraphic(graphicId);await flush(s);},
    onDeleteAutomatic:()=>edit(doc=>{doc.infographics=(doc.infographics||[]).filter(row=>!row.automatic);}),
    onPreview:(row,done)=>{player.pause();graphicPreview.preview(row,done);},
    onPlace:(row,changed,moved)=>{if(!row){graphicPreview.finish();return;}if(moved){graphicPreview.draw(player.time);return;}player.pause();graphicPreview.edit(row,changed);},onStopPreview:()=>graphicPreview.stop(),
    onSeek:time=>{graphicPreview.stop();player.seek(time);},onError:error=>notice(error.message,true),
  });
  const captionsPane=node('div',undefined,'montage-tool-pane montage-captions-pane');
  const captionControls=mountCaptionControls(captionsPane,{
    getDocument:()=>s.doc,getDuration:()=>normalize(s.doc).duration_ms,getTime:()=>player.time,onEdit:edit,isDisposed:()=>disposed,
    onSeek:time=>{player.pause();player.seek(time);},
    make:async report=>{
      await flush(s);
      const path=`/projects/${id}/edit/voice-fit`;
      let work=await api(path,{expected_revision:s.revision,timing_mode:'captions'});
      while(['queued','recognizing'].includes(work.status)){
        report('Слушаю озвучку',work.progress);
        await new Promise(resolve=>setTimeout(resolve,700));
        if(disposed)throw Error('Монтаж закрыт.');
        work=await api(path+'/'+work.id);
      }
      if(work.status!=='ready')throw Error(work.error||work.stage);
      return work;
    },
  });
  const panels={media:sceneList,dynamics:dynamicsPane,infographics:graphicsPane,audio:audioPanel,transitions:transitionPane,fit:fitHost,titles:titlesPane,captions:captionsPane},tabButtons={};
  if(s.effectsSupported)panels.effects=effectsPane;
  const activateLibrary=name=>{
    if(name==='titles')titleControls.showSamples();
    if(name==='effects'&&!sampledEffects){sampledEffects=true;effectThumbnails(effectSamples);}
    if(name!=='titles'){titlePreview.override=null;titlePreview.draw(player.time);}
    if(name!=='infographics'){graphicPreview.stop();graphicControls.leave();}
    for(const [key,panel] of Object.entries(panels)){
      const current=key===name;
      panel.hidden=!current;tabButtons[key].setAttribute('aria-selected',String(current));tabButtons[key].tabIndex=current?0:-1;
    }
  };
  for(const [name,label] of [['media','Медиа'],['audio','Звук'],['fit','Подгонка'],['dynamics','Динамика'],['transitions','Переходы'],['effects','Эффекты'],['titles','Подписи'],['captions','Субтитры'],['infographics','Инфографика']]){
   if(!panels[name])continue;
   const tab=button(label,()=>activateLibrary(name));tab.setAttribute('role','tab');tab.id='montage-tab-'+name;tab.setAttribute('aria-controls','montage-panel-'+name);tabButtons[name]=tab;libraryTabs.append(tab);
   const panel=panels[name];panel.id='montage-panel-'+name;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby',tab.id);if(panel.tagName==='DETAILS')panel.open=true;
  }
  if(s.effectsSupported)libraryTabs.classList.add('with-effects');
  libraryTabs.classList.add('with-titles');
  libraryTabs.onkeydown=event=>{
    const tabs=Object.entries(tabButtons),index=tabs.findIndex(([,tab])=>tab===event.target);
    if(index<0)return;
    const offset={ArrowLeft:-1,ArrowRight:1,ArrowUp:-3,ArrowDown:3}[event.key];
    const next=event.key==='Home'?0:event.key==='End'?tabs.length-1:offset?(index+offset+tabs.length)%tabs.length:null;
    if(next===null)return;
    event.preventDefault();const [name,tab]=tabs[next];activateLibrary(name);tab.focus();
  };
  library.append(libraryTabs,...Object.values(panels));activateLibrary('media');
  inspectorPanel.open=true;inspectorPanel.setAttribute('aria-label','Свойства выбранного клипа');
  const resizerLeft=node('div',undefined,'montage-resizer montage-resizer-left');
  resizerLeft.setAttribute('role','separator');resizerLeft.setAttribute('aria-label','Изменить ширину левой панели');resizerLeft.title='Потяните для изменения ширины (двойной клик — сброс)';
  const resizerRight=node('div',undefined,'montage-resizer montage-resizer-right');
  resizerRight.setAttribute('role','separator');resizerRight.setAttribute('aria-label','Изменить ширину правой панели');resizerRight.title='Потяните для изменения ширины (двойной клик — сброс)';
  editorBody.append(library,resizerLeft,top,resizerRight,inspectorPanel);root.insertBefore(editorBody,timelineHost);
  root.insertBefore(splitter,timelineHost);
  const storageKeyLayout='frameforge-montage-panel-widths';
  let leftWidth=280,rightWidth=300;
  try{const saved=JSON.parse(localStorage.getItem(storageKeyLayout));if(saved&&typeof saved.left==='number')leftWidth=saved.left;if(saved&&typeof saved.right==='number')rightWidth=saved.right;}catch{}
  const applyPanelWidths=()=>{editorBody.style.setProperty('--montage-left-width',`${leftWidth}px`);editorBody.style.setProperty('--montage-right-width',`${rightWidth}px`);};
  applyPanelWidths();
  const bindResizer=(resizer,side)=>{
    resizer.onpointerdown=e=>{
      if(e.button!==0)return;e.preventDefault();try{resizer.setPointerCapture(e.pointerId);}catch{}resizer.classList.add('is-dragging');document.body.classList.add('montage-resizing');
      const startX=e.clientX,startLeft=leftWidth,startRight=rightWidth;
      const onMove=event=>{
        const bodyBox=editorBody.getBoundingClientRect(),delta=event.clientX-startX;
        if(side==='left'){
          const minW=180,maxW=Math.max(minW,bodyBox.width-rightWidth-280);
          leftWidth=Math.max(minW,Math.min(maxW,startLeft+delta));
        }else{
          const minW=200,maxW=Math.max(minW,bodyBox.width-leftWidth-280);
          rightWidth=Math.max(minW,Math.min(maxW,startRight-delta));
        }
        applyPanelWidths();
      };
      const onStop=()=>{
        window.removeEventListener('pointermove',onMove);window.removeEventListener('pointerup',onStop);window.removeEventListener('pointercancel',onStop);
        resizer.removeEventListener('pointermove',onMove);resizer.removeEventListener('pointerup',onStop);resizer.removeEventListener('pointercancel',onStop);
        try{resizer.releasePointerCapture(e.pointerId);}catch{}
        resizer.classList.remove('is-dragging');document.body.classList.remove('montage-resizing');
        try{localStorage.setItem(storageKeyLayout,JSON.stringify({left:Math.round(leftWidth),right:Math.round(rightWidth)}));}catch{}
        window.dispatchEvent(new Event('resize'));
      };
      window.addEventListener('pointermove',onMove);window.addEventListener('pointerup',onStop);window.addEventListener('pointercancel',onStop);
      resizer.addEventListener('pointermove',onMove);resizer.addEventListener('pointerup',onStop);resizer.addEventListener('pointercancel',onStop);
    };
    resizer.ondblclick=()=>{
      if(side==='left')leftWidth=280;else rightWidth=300;
      applyPanelWidths();try{localStorage.setItem(storageKeyLayout,JSON.stringify({left:leftWidth,right:rightWidth}));}catch{}
      window.dispatchEvent(new Event('resize'));
    };
  };
  bindResizer(resizerLeft,'left');bindResizer(resizerRight,'right');
  const exportPanel=disclosure('Экспорт',exports,'montage-export-menu');outputTools.append(exportPanel);
  const fullMovieButton=project.visual_format==='science_atlas'?button('Собрать весь ролик',buildFullScienceVideo):null;
  if(fullMovieButton){fullMovieButton.dataset.testid='science-build-full';toolbar.append(fullMovieButton);}
  // Before a fit, clips whose picture changed after they were added take the
  // current source (animation bookkeeping alone does not count as a change).
  const refreshStaleClips=async()=>{
    const {sources}=await api(`/projects/${id}/edit`);
    const stale=s.doc.clips.filter(c=>c.source_kind!=='footage'&&!c.excluded&&sources?.[c.edit_clip_id]?.stale).map(c=>c.edit_clip_id);
    if(stale.length)await sync(false,stale);
    return stale.length;
  };
  const fit=mountVoiceFit(fitHost,{id,api,importedPrompts:Boolean(project.analysis_metadata?.prompt_import),flush:()=>flush(s),refreshStale:refreshStaleClips,getState:()=>s,pause:()=>player.pause(),notice,accept:result=>{
   s.history.push(copy(s.doc));s.future=[];s.doc=result.document;s.revision=result.revision;s.sources=result.sources;s.version++;s.dirty=false;s.error='';s.conflict=false;localStorage.removeItem(key(id));render();showJob();
  }});
  lanes=new MontageLanes(timelineHost,{projectId:id,getDocument:()=>s.doc,
    getTitles:timeline=>[...resolveTitles(s.doc.titles||[],timeline),
      ...resolveGraphics(s.doc.infographics,timeline).map(row=>({...row,id:GRAPHIC+row.id,text:graphicCaption(row)}))],sceneLabel:sid=>sceneMap.get(sid)?.position||'?',onEdit:edit,onPause:()=>player.pause(),onSeek:ms=>player.seek(ms),onError:e=>notice(e.message,true),onUpload:role=>audio.querySelector(`[data-upload-role="${role}"]`)?.click(),onDelete:deleteSelected,onSelect:(kind,cid)=>{
    selectedLayer=kind==='overlay'?'footage':'base';selectedKind=kind==='overlay'?'video':kind;
    if(selectedKind==='video'){selected=cid;inspectorPanel.open=true;}
    else if(kind==='title'){
      selected=cid;
      if(selectedGraphic()){activateLibrary('infographics');graphicControls.select(selectedGraphic());}
      else{activateLibrary('titles');titleControls.select(cid);}
    }
    else{activateLibrary('audio');audioPanel.open=true;}
    renderInspector(normalize(s.doc));for(const n of strip.children)n.classList.toggle('selected',kind==='video'&&n.dataset.clip===selected);
    for(const n of audio.children)n.classList.toggle('selected',n.dataset.audioRole===kind);
  }});
  function renderInspector(timeline){
    if(selectedKind==='title'){
      inspector.replaceChildren();
      const graphic=(s.doc.infographics||[]).find(row=>row.id===selectedGraphic());
      if(graphic)inspector.append(node('h3',graphicCaption(graphic)),button('Настроить инфографику',()=>{activateLibrary('infographics');graphicControls.select(graphic.id);}));
      const title=(s.doc.titles||[]).find(item=>item.id===selected);
      if(title)inspector.append(node('h3',title.text),button('Настроить подпись',()=>{activateLibrary('titles');titleControls.select(title.id);}));
      return;
    }
    if(selectedKind!=='video'){
      inspector.replaceChildren();const a=s.doc.audio_tracks.find(t=>t.role===selectedKind),label=selectedKind==='voice'?'Озвучка':'Музыка';inspector.append(node('h3',label));
      if(a)inspector.append(node('p',`На шкале: ${timelineTime(a.offset_ms||0)} — ${timelineTime((a.offset_ms||0)+a.trim_out_ms-a.trim_in_ms)}`),node('p','Перетащите блок для изменения старта. Потяните край для обрезки.'),button('Настройки '+(selectedKind==='voice'?'озвучки':'музыки'),()=>audio.querySelector(`[data-audio-role="${selectedKind}"]`)?.scrollIntoView({behavior:'smooth',block:'center'})));
      return;
    }
    inspector.replaceChildren();const base=s.doc.clips.find(c=>c.edit_clip_id===selected);const c=selectedLayer==='footage'&&base?.footage_overlay?base.footage_overlay:base;
    if(!c){
      inspectorPanel.querySelector('summary').textContent='Настройки клипа';
      inspector.append(node('p',timeline.clips.length
        ?'Выберите клип на таймлайне.'
        :'Добавьте готовые сцены, чтобы начать монтаж.','montage-inspector-hint'));
      return;
    }
    const isOverlay=c!==base;
    const scene=sceneMap.get(c.scene_id),advanced=node('div'),advancedPanel=disclosure('Дополнительно',advanced,'montage-property-advanced');inspectorPanel.querySelector('summary').textContent=c.source_kind==='footage'?'Настройки футажа':'Настройки сцены '+(scene?.position||'?');inspector.append(node('h3',c.source_kind==='footage'?(c.title||'Футаж'):'Исходная сцена '+(scene?.position||'?')),node('p',c.source_kind==='footage'?'Отдельный клип: обрезайте и перемещайте на видеодорожке.':scene?.data?.beat||''));
    if(base.footage_overlay){
      const layerTools=node('div',undefined,'montage-layer-actions');
      if(isOverlay){
        layerTools.append(node('p','Перетащите вставку или потяните за её край на верхней дорожке.'));
        const start=c.overlay_start_ms??timeline.clips.find(clip=>clip.edit_clip_id===base.edit_clip_id)?.start_ms??0;
        field(layerTools,'Начало вставки, с',Number((start/1000).toFixed(2)),
          v=>edit(doc=>moveOverlay(doc,base.edit_clip_id,v*1000-start)),{max:timeline.duration_ms/1000,step:.01});
        field(layerTools,'Длительность вставки, с',Number((segmentDuration(c)/1000).toFixed(2)),
          v=>edit(doc=>trimTimelineItem(doc,{kind:'overlay',id:base.edit_clip_id,edge:'end'},v*1000-segmentDuration(c))),
          {min:1/24,max:timeline.duration_ms/1000,step:.01});
        if(c.media_type==='image'){
          const layout=node('select');layout.setAttribute('aria-label','Отображение вставки');
          for(const [value,label] of [['card','Плашка поверх кадра'],['full','Во весь кадр']]){
            const option=node('option',label);option.value=value;layout.append(option);
          }
          if(c.overlay_mode==='card'){
            layerTools.append(node('p','На паузе перетащите плашку за середину или потяните за её угол, чтобы изменить размер.'));
            field(layerTools,'Размер плашки, %',Math.round((c.card_scale??1)*100),
              value=>edit(()=>{c.card_scale=value/100;}),{min:50,max:200,step:1});
            if(c.card_scale!==undefined&&c.card_scale!==1)
              layerTools.append(button('Сбросить размер',()=>edit(()=>{delete c.card_scale;})));
            if(c.card_position)layerTools.append(button('Вернуть в правый верхний угол',()=>edit(()=>{
              delete c.card_position;
            })));
          }
          layout.value=c.overlay_mode||'full';
          layout.onchange=()=>edit(doc=>{detachOverlay(doc,base.edit_clip_id).overlay_mode=layout.value;});
          const label=node('label','Отображение вставки','montage-field');label.append(layout);layerTools.append(label);
        }
      }
      layerTools.append(button(base.footage_overlay.enabled===false?'Показать футаж':'Показать исходный кадр',()=>{player.pause();edit(()=>{base.footage_overlay.enabled=base.footage_overlay.enabled===false;});}));
      layerTools.append(button('Удалить футаж и вернуть кадр',()=>{player.pause();selectedLayer='base';edit(()=>{delete base.footage_overlay;base.media_replacement_locked=true;});notice('Исходный кадр возвращён. Отмена — Ctrl+Z.');}));inspector.append(layerTools);
    }
    const set=(name,value)=>edit(()=>{
      if(c!==base&&name==='excluded'){c.enabled=!value;return;}
      if(isOverlay&&['trim_in_ms','trim_out_ms','hold_last_ms'].includes(name))detachOverlay(s.doc,base.edit_clip_id);
      if(name==='muted'&&!value)delete c.speed_ramp;       // the sound of a clip cannot follow a changing speed
      c[name]=value;if(['trim_in_ms','trim_out_ms','hold_last_ms'].includes(name)){c.manual_timing=true;c.timing_locked=true;}
    });
    if(c.science_atlas&&(c.science_atlas.illustrations||[]).length===1){
      const atlas=c.science_atlas;
      const prepareAtlas=async patch=>{
        const version=s.version,next=await api(`/projects/${id}/science-atlas/preview`,{plan:{...atlas,...patch,presentation_locked:true}});
        if(version!==s.version){notice('Клип изменён во время подготовки. Повторите выбор.',true);return;}
        edit(()=>{c.science_atlas=next;});
      };
      const mode=node('select');mode.setAttribute('aria-label','Раскрытие научпоп-кадра');
      for(const [value,label] of [['','Прежняя постановка'],['slide_explain','Раскрытие со смещением'],['staged_explain','Пояснения без смещения'],['focus_explain','Спокойный крупный план'],['detail_explain','Общий вид и деталь'],['single_subject','Один рисунок · по смыслу сцены']]){const o=node('option',label);o.value=value;mode.append(o);}mode.value=atlas.frame_density==='single_subject'?'single_subject':['slide_explain','staged_explain','focus_explain','detail_explain'].includes(atlas.presentation_motion)?atlas.presentation_motion:'';
      const solo=node('label','Почему сцене нужен один рисунок'),reason=node('textarea');reason.rows=3;reason.setAttribute('aria-label','Обоснование одиночного рисунка');reason.value=atlas.single_subject_reason||'';solo.append(reason);solo.hidden=mode.value!=='single_subject';
      reason.onchange=()=>prepareAtlas({presentation_motion:'none',frame_density:'single_subject',single_subject_reason:reason.value}).catch(e=>notice(e.message,true));
      mode.onchange=()=>{solo.hidden=mode.value!=='single_subject';if(mode.value==='single_subject'){reason.focus();return;}prepareAtlas({presentation_motion:mode.value,frame_density:mode.value?'filled':'legacy'}).catch(e=>notice(e.message,true));};inspector.append(node('label','Раскрытие научпоп-кадра'),mode,solo);
      if(['slide_explain','staged_explain','focus_explain','detail_explain'].includes(atlas.presentation_motion)){
        const direction=node('select');direction.setAttribute('aria-label','Направление иллюстрации');for(const [value,label] of [['left','Иллюстрация слева · пояснения справа'],['right','Иллюстрация справа · пояснения слева']]){const o=node('option',label);o.value=value;direction.append(o);}direction.value=atlas.slide_direction||'left';direction.onchange=()=>prepareAtlas({slide_direction:direction.value}).catch(e=>notice(e.message,true));inspector.append(direction);
      }
      {
        const notes=node('textarea');notes.setAttribute('aria-label','Короткие пояснения');notes.rows=5;notes.value=(atlas.explanatory_labels||atlas.labels||[]).join('\n');
        notes.onchange=()=>{const values=notes.value.split('\n').map(x=>x.trim()).filter(Boolean);if(values.length>4||values.some(x=>x.length>110||x.split(/\s+/).length>8)){notice('До четырёх пояснений, каждое — до 8 слов и 110 знаков.',true);return;}prepareAtlas({explanatory_labels:values}).catch(e=>notice(e.message,true));};
        inspector.append(node('label','Пояснения · одно на строку'),notes,node('p','Пишите названия частей, величины и причинные связи по исходному материалу. Схема берётся из проверенного плана.','muted'));
      }
    }
    field(advanced,'Сохранить выбор исходного кадра при подборе',base.media_replacement_locked,v=>edit(()=>base.media_replacement_locked=v),{type:'checkbox'});
    field(advanced,'Сохранить ручные границы при подгонке',c.timing_locked||c.manual_timing,v=>edit(()=>{c.timing_locked=v;c.manual_timing=v;c.allow_voice_retime=!v;}),{type:'checkbox'});
    if(c.media_type==='image'&&c.overlay_mode!=='card'){
      const layer = c === base ? 'base' : 'footage';
      const prepare = endpoint => async settings => {
          await flush(s);
          const version = s.version, expected_revision = s.revision;
          const result = await api(`/projects/${id}/edit/${endpoint}`,{
            ...settings, layer, clip_id:base.edit_clip_id, expected_revision
          });
          const commit = ()=>{
            const current = s.doc.clips.find(item=>item.edit_clip_id===base.edit_clip_id);
            const target = layer==='footage' ? current?.footage_overlay : current;
            if(disposed || s.version!==version || s.revision!==expected_revision || target!==c)
              throw Error('Монтаж изменился. Откройте эффект заново.');
            edit(()=>{target.foreground_effect=result.effect;});
            const active = normalize(s.doc).clips.find(item=>item.edit_clip_id===base.edit_clip_id);
            if(active){
              const peak = result.effect.mode === 'glint' ? result.effect.peak : .5;
              const span = Math.max(0, active.base_duration_ms - 1000/24);
              player.seek(active.start_ms + span * peak);
            }
            notice('Передний план оживлён. Эффект можно отключить в свойствах клипа.');
          };
          return Object.assign(commit,{effect:result.effect});
      };
      inspector.append(button('Параллакс из двух изображений',()=>{
        player.pause();
        foregroundPairDialog(c,{beat:scene?.data?.beat},prepare('foreground-pair'));
      }));
      if(c.foreground_effect?.mode==='parallax'){
        field(inspector,'Смещение по горизонтали, %',Number((c.foreground_effect.shift_x*100).toFixed(2)),
          value=>edit(()=>{c.foreground_effect.shift_x=value/100;}),{min:-6,max:6,step:.2});
        field(inspector,'Смещение по вертикали, %',Number((c.foreground_effect.shift_y*100).toFixed(2)),
          value=>edit(()=>{c.foreground_effect.shift_y=value/100;}),{min:-6,max:6,step:.2});
      }
      if(c.foreground_effect)inspector.append(button('Отключить эффект переднего плана',()=>{
        player.pause();edit(()=>{if(c.foreground_effect.flow_pair)c.foreground_pair_disabled=c.source_image_asset_id;delete c.foreground_effect;});
      }));
    }
    if(c.media_type==='image')inspector.append(node('p',c.foreground_effect?.mode==='parallax'?'Передний план движется целиком, задник неподвижен.':c.foreground_effect?.motion?'Видео передней сцены поверх неподвижного фона.':c.foreground_effect?.flow_pair?'Для этого кадра ещё нет видео переднего плана. Запустите генерацию в Flow.':c.foreground_effect?'Фон неподвижен. Эффект действует только на переднем плане.':c.camera_motion?'2.5D из исходного изображения: движение рассчитано на длительность клипа.':'Неподвижное изображение удерживается весь интервал.'));
    if(c.hold_last_ms)field(inspector,'Стоп-кадр в конце, с',Number((c.hold_last_ms/1000).toFixed(2)),v=>set('hold_last_ms',v*1000),{max:86400,step:.01});
    if(c.media_type==='image'){
      if(!isOverlay)field(inspector,'Длительность изображения, с',(c.trim_out_ms-c.trim_in_ms)/1000,v=>set('trim_out_ms',c.trim_in_ms+v*1000),{min:1/24,max:86400,step:.01});
    }else{
     field(inspector,'Начало в исходнике, с',c.trim_in_ms/1000,v=>{if(v*1000>=c.trim_out_ms)throw Error('Начало должно быть раньше конца.');set('trim_in_ms',v*1000);},{max:(c.trim_out_ms-1000/24)/1000,step:.01});
     field(inspector,'Конец в исходнике, с',c.trim_out_ms/1000,v=>{if(v*1000<=c.trim_in_ms)throw Error('Конец должен быть позже начала.');set('trim_out_ms',v*1000);},{min:(c.trim_in_ms+1000/24)/1000,max:c.source_duration_ms/1000,step:.01});
    }
    if(c.media_type!=='image'){
      field(inspector,'Скорость клипа, ×',c.playback_rate??1,v=>edit(doc=>{if(isOverlay)detachOverlay(doc,base.edit_clip_id);setClipSpeed(doc,base.edit_clip_id,isOverlay,v);}),{min:.05,max:4,step:.05});
      const course=node('label','Ход видео','montage-field'),ramp=node('select');ramp.setAttribute('aria-label','Ход видео');
      for(const [value,label] of RAMPS){const option=node('option',label);option.value=value;ramp.append(option);}
      ramp.value=c.speed_ramp||'';ramp.onchange=()=>edit(()=>{
        if(ramp.value){if(!c.muted)silenced.add(c.edit_clip_id);c.speed_ramp=ramp.value;c.muted=true;}
        else{delete c.speed_ramp;if(silenced.delete(c.edit_clip_id))c.muted=false;}
      });course.append(ramp);inspector.append(course);
      if(c.speed_ramp)inspector.append(node('p','Пока ход видео меняется, звук самого клипа выключен. Озвучка и музыка звучат как обычно.','muted'));
      inspector.append(node('p',isOverlay?'Скорость и границы относятся к выбранной вставке.':'Изменение скорости меняет длительность выбранной сцены.','muted'));
    }
    field(inspector,c!==base?'Скрыть футаж, показать исходный кадр':'Исключён из монтажа',c!==base?c.enabled===false:c.excluded,v=>set('excluded',v),{type:'checkbox'});
    field(inspector,'Выключить звук клипа',c.muted,v=>set('muted',v),{type:'checkbox'});
    field(advanced,'Громкость клипа',c.volume??1,v=>set('volume',v),{max:1,step:.05});
    if(c.source_kind==='footage')field(inspector,'Пометка «Иллюстративный план» в экспорте',c.illustrative,v=>set('illustrative',v),{type:'checkbox'});
    if(c.source_kind==='footage'&&c.overlay_mode!=='card')field(inspector,'Заполнить кадр без чёрных полос',c.framing==='fill',v=>set('framing',v?'fill':'fit'),{type:'checkbox'});
    const actions=node('div',undefined,'montage-toolbar');
    if(!isOverlay)for(const [label,delta] of [['←',-1],['→',1]])actions.append(button(label,()=>{const index=s.doc.clips.findIndex(x=>x.edit_clip_id===c.edit_clip_id),to=index+delta;if(to<0||to>=s.doc.clips.length)return;edit(doc=>{doc.clips.splice(index,1);doc.clips.splice(to,0,base);});}));
    if(c.source_kind!=='footage')actions.append(button('Обновить источник клипа',()=>sync(false,[c.edit_clip_id])));const delBtn=button('🗑️ Удалить клип',()=>deleteSelected());delBtn.className='montage-btn-danger';actions.append(delBtn);advanced.append(actions);inspector.append(advancedPanel);
    const state=s.sources[c.edit_clip_id];if(state?.stale||state?.new_version||state?.missing)inspector.append(node('p',state.missing?'Источник отсутствует':state.stale?'Анимация устарела':'Есть новая версия','montage-warning'));
    if(isOverlay)return;
    const active=timeline.clips,index=active.findIndex(x=>x.edit_clip_id===c.edit_clip_id),next=active[index+1];
    if(index<0||!next)return;
    const existing=s.doc.transitions.find(t=>t.left===c.edit_clip_id&&t.right===next.edit_clip_id)||{kind:'cut',duration_ms:s.doc.auto_transitions?.duration_ms||500};
    const transition=(kind,sound=kind===existing.kind?existing.sound:JOIN_SOUND[kind])=>edit(doc=>{
      doc.transitions=doc.transitions.filter(t=>!(t.left===c.edit_clip_id&&t.right===next.edit_clip_id));
      doc.transitions.push({left:c.edit_clip_id,right:next.edit_clip_id,kind,duration_ms:existing.duration_ms,...(sound?{sound}:{})});
    });
    const select=node('select');select.setAttribute('aria-label','Переход к следующему клипу');for(const [value,label] of [['cut','Склейка'],...TRANSITION_KINDS]){const option=node('option',label);option.value=value;option.selected=value===existing.kind;select.append(option);}select.onchange=()=>transition(select.value);
    inspector.append(node('h4','Переход к следующему клипу'),select);
    field(inspector,'Длительность стыка, с',existing.duration_ms/1000,v=>{existing.duration_ms=v*1000;transition(existing.kind);},{max:5,step:.05});
    if(existing.kind!=='cut'){
      const sound=node('select');sound.setAttribute('aria-label','Звук перехода');
      for(const [value,label] of SOUND_KINDS){const option=node('option',label);option.value=value;sound.append(option);}
      sound.value=existing.sound||'';sound.onchange=()=>transition(existing.kind,sound.value);
      const label=node('label','Звук перехода','montage-field');label.append(sound);inspector.append(label);
      if(existing.sound&&s.doc.sound_design?.enabled&&s.doc.sound_design.transitions===false)inspector.append(node('p','Звуки на переходах выключены. Включить их можно на вкладке «Переходы».','muted'));
      else if(existing.sound&&!s.doc.sound_design?.enabled)inspector.append(node('p','Звуки монтажа выключены. Включить их можно на вкладке «Динамика».','muted'));
    }
    inspector.append(node('p',`Фактический стык: ${time(active[index].out_ms)}. Длина ограничена соседними клипами.`,'muted'),button('Применить ко всем стыкам',()=>edit(doc=>{doc.transitions=active.slice(0,-1).map((clip,i)=>{
      const row=makeTransition(clip.edit_clip_id,active[i+1].edit_clip_id,existing.kind,existing.duration_ms);
      if(existing.sound)row.sound=existing.sound;else delete row.sound;
      return row;
    });})));
  }
  const sourceAudio=field(audio,'Включить звуки исходных клипов',s.doc.source_audio,
    value=>edit(doc=>{doc.source_audio=value;}),{type:'checkbox'});
  sourceAudio.parentElement.classList.add('montage-tool-card','montage-source-audio');
  const audioControls=[mountAudioTrack('voice','Озвучка','озвучку'),mountAudioTrack('music','Музыка','музыку')];
  // Centered plaque in the style of «Идёт добавление сцен»: shows the upload,
  // then for the voice asks whether to fit it to the frames now.
  let pendingVoicePlaque=null;
  function audioPlaque(objectName,file){
    const overlay=node('div',undefined,'montage-progress-overlay');overlay.dataset.testid='montage-audio-progress';
    overlay.setAttribute('role','status');overlay.setAttribute('aria-live','polite');
    const card=node('div',undefined,'montage-progress-card'),bar=node('div',undefined,'montage-progress-bar montage-progress-indeterminate'),fill=node('div',undefined,'montage-progress-fill');
    const mb=file.size===undefined?'':` · ${(file.size/1048576).toFixed(file.size<10485760?1:0)} МБ`;
    const heading=node('h3','Загружаю '+objectName),detail=node('p',`${file.name||'Озвучка'}${mb}`,'montage-progress-detail');
    bar.append(fill);card.append(heading,detail,bar);overlay.append(card);root.append(overlay);
    let closed=false,complete;
    return {
      close(){if(!closed){closed=true;overlay.remove();complete?.();}},
      ask(){
        return new Promise(resolve=>{
          complete=resolve;
          heading.textContent='Озвучка загружена';
          detail.textContent='Применить подгонку звука к кадрам сейчас? Это можно сделать и позже кнопкой «Подогнать озвучку».';
          const actions=node('div',undefined,'montage-progress-actions');
          const later=button('Позже',()=>resolve());
          const now=button('Подогнать сейчас',()=>{
            const fit=root.querySelector('[data-testid="montage-quick-fit"]');
            if(fit&&!fit.disabled){fit.scrollIntoView({behavior:'smooth',block:'center'});fit.click();}
            else notice('Подгонка сейчас недоступна. Запустите её кнопкой «Подогнать озвучку».',true);
            resolve();
          });
          now.classList.add('montage-action-primary');
          bar.replaceWith(actions);actions.append(now,later);now.focus();
        });
      }
    };
  }
  function assignAudioTrack(role,result){
    if(disposed||!result.asset_id||!Number.isFinite(result.duration_ms)||result.duration_ms<=0)return false;
    if(s.doc.audio_tracks.some(track=>track.role===role&&track.asset_id===result.asset_id))return false;
    edit(doc=>{
      doc.audio_tracks=doc.audio_tracks.filter(track=>track.role!==role);
      doc.audio_tracks.push({role,asset_id:result.asset_id,source_duration_ms:result.duration_ms,
        trim_in_ms:0,trim_out_ms:result.duration_ms,offset_ms:0,volume:role==='music'?.25:1,
        fade_in_ms:0,fade_out_ms:0,enabled:true});
    });
    return true;
  }
  // The fit question only makes sense once there are clips to fit the voice to.
  // Without clips it waits until scenes are added to the timeline.
  let voiceAskPending=null;
  const hasActiveClips=()=>s.doc.clips.some(c=>!c.excluded);
  const missingReadyScenes=()=>{
    const present=new Set(s.doc.clips.map(c=>c.scene_id));
    return project.scenes.some(x=>!present.has(x.id)&&!x.stale&&((x.video_asset_id&&!x.video_stale)||x.active_generation_id));
  };
  async function askVoiceFit(name,plaque){
    if(disposed){plaque?.close();return;}
    if(!hasActiveClips()){plaque?.close();voiceAskPending={name};return;}
    voiceAskPending=null;
    pendingVoicePlaque?.close();
    const prompt=plaque||audioPlaque('озвучки',{name});
    pendingVoicePlaque=prompt;
    try{await prompt.ask();}
    finally{prompt.close();if(pendingVoicePlaque===prompt)pendingVoicePlaque=null;}
  }
  // addScenes: entering the montage with a chosen voice first puts the ready
  // scenes on the timeline, then asks about fitting.
  async function applyVoiceTrack(result,plaque,{addScenes=false}={}){
    if(!assignAudioTrack('voice',result))return;
    if(addScenes&&missingReadyScenes())await addReadyScenes();
    await askVoiceFit(result.name,plaque);
  }
  function mountAudioTrack(role,title,objectName){
    const row=node('section',undefined,'montage-track montage-tool-card');row.dataset.audioRole=role;
    const heading=node('div',undefined,'montage-tool-card-head');heading.append(node('h3',title));
    const set=(name,value)=>edit(doc=>{
      const track=doc.audio_tracks.find(item=>item.role===role);
      if(track)track[name]=value;
    });
    const enabled=field(heading,'Включена',false,value=>set('enabled',value),{type:'checkbox'});
    const picker=node('input');picker.type='file';picker.hidden=true;picker.dataset.uploadRole=role;
    picker.accept='.wav,.mp3,.m4a,.aac,.mp4,.ogg,.flac';picker.setAttribute('aria-label','Загрузить '+objectName);
    const load=button('Загрузить '+objectName,()=>picker.click());
    const meta=node('p',undefined,'montage-tool-note');
    const status=node('p',undefined,'montage-tool-note');status.setAttribute('role','status');status.hidden=true;
    const volumeBox=node('div',undefined,'montage-audio-volume');
    const slider=field(volumeBox,'Громкость',1,value=>set('volume',value),{type:'range',min:0,max:1,step:.01});
    const percent=node('output');
    slider.parentElement.before(percent);
    slider.oninput=()=>{percent.value=Math.round(Number(slider.value)*100)+'%';};
    const details=node('details',undefined,'montage-audio-details');
    const timing=node('div',undefined,'montage-audio-timing');
    details.append(node('summary','Время и затухание'),timing);
    const timingFields={};
    for(const [name,label] of [['offset_ms','Старт на шкале, с'],['trim_in_ms','Начало в файле, с'],['trim_out_ms','Конец в файле, с'],['fade_in_ms','Появление, с'],['fade_out_ms','Затухание, с']]){
      timingFields[name]=field(timing,label,0,value=>set(name,Math.round(value*1000)),{step:'any'});
    }
    const actions=node('div',undefined,'montage-tool-actions');
    const remove=button('Убрать дорожку',()=>edit(doc=>{doc.audio_tracks=doc.audio_tracks.filter(track=>track.role!==role);}));
    actions.append(load,remove);
    row.append(heading,meta,volumeBox,details,status,actions,picker);audio.append(row);
    let uploading=false;
    picker.onchange=async()=>{
      const file=picker.files[0];
      if(!file||uploading)return;
      uploading=true;refresh();status.textContent='Загружаю '+file.name+'…';
      const plaque=audioPlaque(objectName,file);
      try{
        const result=await uploadAudio(api,id,file);
        status.textContent='';
        if(role==='voice')await applyVoiceTrack(result,plaque);
        else assignAudioTrack(role,result);
      }catch(error){status.textContent=error.message;notice(error.message,true);}
      finally{plaque.close();uploading=false;picker.value='';refresh();}
    };
    function refresh(){
      const track=s.doc.audio_tracks.find(item=>item.role===role);
      row.classList.toggle('selected',selectedKind===role);
      enabled.parentElement.hidden=volumeBox.hidden=details.hidden=remove.hidden=!track;
      picker.disabled=load.disabled=remove.disabled=uploading;
      status.hidden=!uploading&&!status.textContent;
      load.textContent=track?'Заменить файл':'Загрузить '+objectName;
      load.classList.toggle('montage-action-primary',!track);
      if(!track){meta.textContent='Файл не загружен';return;}
      const offset=track.offset_ms||0;
      meta.textContent='Длительность файла: '+timelineTime(track.source_duration_ms)+' · На шкале '+timelineTime(offset)+' – '+timelineTime(offset+track.trim_out_ms-track.trim_in_ms);
      enabled.checked=track.enabled!==false;
      slider.value=track.volume;slider.oninput();
      timingFields.trim_in_ms.max=(track.trim_out_ms-1)/1000;
      timingFields.trim_out_ms.min=(track.trim_in_ms+1)/1000;
      timingFields.trim_out_ms.max=track.source_duration_ms/1000;
      for(const [name,control] of Object.entries(timingFields))control.value=(track[name]||0)/1000;
    }
    return refresh;
  }
  function renderAudio(){
    sourceAudio.checked=Boolean(s.doc.source_audio);
    for(const refresh of audioControls)refresh();
  }
  function render(){
    if(disposed)return;
    fit.update();transitionControls.render();
    for(const [key,{slider,update}] of effectControls){
      slider.value=String(effectLevel(s.doc.visual_effects,key));update();
    }
    resetEffects.disabled=!Object.values(s.doc.visual_effects||{}).some(Number);
    const timeline=normalize(s.doc);
    const {width=1920,height=1080}=s.doc.export_settings||{};
    titlePreview.setSize(width,height);
    graphicPreview.setSize(width,height);graphicPreview.items=resolveGraphics(s.doc.infographics,timeline);
    titlePreview.setTitles(resolveTitles(s.doc.titles||[],timeline,true));
    player.setDocument(s.doc);titleControls.render();captionPreview.set(s.doc,timeline.duration_ms);captionControls.render();dynamicsControls.render();graphicControls.render();seek.max=timelineExtent(s.doc);
    saveStatus();renderInspector(timeline);renderAudio();lanes.selection={kind:selectedKind==='video'&&selectedLayer==='footage'&&s.doc.clips.find(c=>c.edit_clip_id===selected)?.footage_overlay?'overlay':selectedKind,id:['video','title'].includes(selectedKind)?selected:selectedKind};lanes.render();strip.replaceChildren();pagination.replaceChildren();
    page=Math.min(page,Math.max(0,Math.ceil(s.doc.clips.length/32)-1));
    pagination.append(node('span',`${timeline.clips.length} клипов · ${timelineTime(timeline.duration_ms)}`),button('‹ Лента',()=>{page=Math.max(0,page-1);render();}),node('span',`Страница ${page+1} / ${Math.max(1,Math.ceil(s.doc.clips.length/32))}`),button('Лента ›',()=>{page=Math.min(Math.max(0,Math.ceil(s.doc.clips.length/32)-1),page+1);render();}));
    if(!s.doc.clips.length){
      const emptyBox=node('div',undefined,'montage-empty-box');
      emptyBox.append(
        node('div','🎬','montage-empty-icon'),
        node('strong','В монтаже пока нет сцен'),
        node('p',`Готовых видео в проекте: ${project.scenes.filter(x=>x.video_asset_id&&!x.video_stale).length}. Нажмите «Добавить готовые сцены» на панели выше, чтобы начать монтаж.`)
      );
      strip.append(emptyBox);
    }
    for(const c of s.doc.clips.slice(page*32,page*32+32)){
      const scene=sceneMap.get(c.scene_id),card=button('',()=>{selectedKind='video';selected=c.edit_clip_id;lanes.select('video',selected);renderInspector(timeline);for(const n of strip.children)n.classList.toggle('selected',n.dataset.clip===selected);const active=timeline.clips.find(x=>x.edit_clip_id===selected);if(active){player.seek(active.start_ms);lanes.setTime(active.start_ms,true);}});
      card.className='montage-clip'+(c.excluded?' excluded':'')+(selected===c.edit_clip_id?' selected':'');card.dataset.clip=c.edit_clip_id;
      const label=c.source_kind==='footage'?(c.title||'Футаж'):`Сцена ${scene?.position||'?'}`;
      const durText=time((c.trim_out_ms-c.trim_in_ms)/(c.playback_rate??1)+(c.hold_last_ms||0));
      card.title=`${label}${c.excluded?' · исключена':''} · ${durText}`;
      if(c.source_image_asset_id){const image=node('img');image.loading='lazy';image.src='/api/assets/'+c.source_image_asset_id;image.alt=label;card.append(image);}
      else{const placeholder=node('div',c.source_kind==='footage'?'🎞️':'🎬','montage-clip-placeholder');placeholder.setAttribute('aria-hidden','true');card.append(placeholder);}
      card.append(node('strong',label+(c.excluded?' · исключена':'')),node('span',durText));strip.append(card);
    }
  }
  function showJob(){
    exports.replaceChildren(node('h3','Экспорт'));
    if(fullMovieButton){fullMovieButton.disabled=scienceBuildBusy||['queued','running'].includes(job?.status);fullMovieButton.textContent=scienceBuildBusy?'Собираю весь ролик…':'Собрать весь ролик';}
    if(project.visual_format==='science_atlas'){
      const full=button(scienceBuildBusy?'Собираю весь ролик…':'Собрать весь ролик',buildFullScienceVideo);full.dataset.testid='science-build-full-menu';full.disabled=scienceBuildBusy||['queued','running'].includes(job?.status);exports.append(full,node('p','Сцены → подгонка по словам озвучки → итоговый MP4 на видеокарте.'));
      if(scienceBuildBusy)exports.append(node('p',scienceBuildStage),button('Остановить сборку',()=>{scienceBuildStop=true;}));
    }
    const quality=node('label','Формат кадра '),select=node('select');
    const formats=[[1920,1080,'Full HD · 1920 × 1080'],[1280,720,'HD · 1280 × 720'],[1080,1920,'Вертикальный Full HD · 1080 × 1920']];
    for(const [width,height,title] of formats){
      const option=node('option',title);
      option.value=String(height);
      option.selected=height===(s.doc.export_settings?.height||1080);
      select.append(option);
    }
    select.onchange=()=>{
      const [width,height]=formats.find(format=>format[1]===Number(select.value));
      edit(doc=>doc.export_settings={width,height,fps:24});
      showJob();
    };
    quality.append(select);exports.append(quality);
    more.replaceChildren(...[...more.children].filter(n=>n.dataset.exportExtra!=='true'));const zip=button('Скачать кадры (.zip)',downloadZip);zip.dataset.exportExtra='true';more.append(zip);exports.append(button('Экспортировать MP4',async()=>{await flush(s);job=await api(`/projects/${id}/edit/export`,{expected_revision:s.revision});s.lastExport=job.id;localStorage.setItem(key(id)+':job',job.id);showJob();poll();}));
    if(s.doc.captions||s.doc.voice_fit?.cues?.length)exports.append(button('Скачать субтитры (.srt)',async()=>{await flush(s);const result=await api(`/projects/${id}/edit/subtitles`);const url=URL.createObjectURL(new Blob([result.srt],{type:'text/plain;charset=utf-8'}));const a=node('a');a.href=url;a.download='frameforge.srt';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);}));
    if(!job)return;
    if(['queued','running'].includes(job.status)){const progress=node('progress');progress.max=100;progress.value=job.progress;exports.append(node('p',`${job.stage} · ${Math.round(job.progress)}%`),progress);}
    if(job.error){exports.append(node('p',job.error,'montage-warning'));localStorage.removeItem(scienceBuildKey);}
    if(job.url){const link=node('a',job.edit_revision===s.revision?'Скачать готовое видео':'Скачать предыдущий экспорт');link.href=job.url;link.download='';exports.append(link);}
    if(['queued','running'].includes(job.status))exports.append(button('Отменить экспорт',async()=>{job=await api(`/projects/${id}/edit/exports/${job.id}/cancel`,{});showJob();}));
  }
  async function buildFullScienceVideo(){
    if(project.visual_format!=='science_atlas'||scienceBuildBusy||['queued','running'].includes(job?.status))return;
    scienceBuildBusy=true;scienceBuildStop=false;exportPanel.open=true;player.pause();showJob();
    try{
      let checkpoint={};try{checkpoint=JSON.parse(localStorage.getItem(scienceBuildKey))||{};}catch{}
      job=await buildScienceMovie({id,api,getState:()=>s,flush:()=>flush(s),synchronize:()=>sync(false),checkpoint,
        allowSilent:project.science_profile==='documentary',
        cancelled:()=>scienceBuildStop||disposed,
        saveCheckpoint:value=>{if(value)localStorage.setItem(scienceBuildKey,JSON.stringify(value));else localStorage.removeItem(scienceBuildKey);},
        progress:value=>{scienceBuildStage=value;showJob();},accept:result=>{s.history.push(copy(s.doc));s.future=[];s.doc=result.document;s.revision=result.revision;s.sources=result.sources;s.version++;s.dirty=false;s.error='';s.conflict=false;localStorage.removeItem(key(id));render();}});
      s.lastExport=job.id;localStorage.setItem(key(id)+':job',job.id);showJob();poll();
    }catch(error){notice(error.message,true);audioPanel.open=!(s.doc.audio_tracks||[]).some(a=>a.role==='voice'&&a.enabled!==false);throw error;}
    finally{scienceBuildBusy=false;scienceBuildStage='';showJob();}
  }
  async function poll(){clearTimeout(timer);if(disposed||!job)return;try{const announce=job.announce,previous=job.status;job=await api(`/projects/${id}/edit/exports/${job.id}`);if(disposed)return;showJob();if(job.status==='completed'&&(announce||['queued','running'].includes(previous)))notice(`Видео готово · ${job.width} × ${job.height}. Можно скачать MP4.`);if(['queued','running'].includes(job.status))timer=setTimeout(poll,1000);}catch(e){notice(e.message,true);}}
  const keyboard=e=>{
    if(disposed)return;
    const isTyping=Boolean(e.target?.closest?.('input:not([type="checkbox"]):not([type="radio"]), textarea, select, [contenteditable="true"]'));
    if(isTyping)return;
    if(e.defaultPrevented||e.altKey)return;
    if(e.ctrlKey||e.metaKey){
      if((e.key==='z'||e.key==='Z'||e.code==='KeyZ')&&!e.shiftKey){if(s.history.length){e.preventDefault();undo();}}
      else if(((e.key==='z'||e.key==='Z'||e.code==='KeyZ')&&e.shiftKey)||(e.key==='y'||e.key==='Y'||e.code==='KeyY')){if(s.future.length){e.preventDefault();redo();}}
      return;
    }
    if(e.code==='Space'){e.preventDefault();player.playing?player.pause():player.play();}
    else if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();player.seek(Math.max(0,Math.min(player.duration,player.time+(e.key==='ArrowLeft'?-5000:5000))));}
    else if(e.key==='Delete'||e.key==='Backspace'){e.preventDefault();deleteSelected();}
  };document.addEventListener('keydown',keyboard);
  const unload=()=>{if(s.dirty)persist(s);};window.addEventListener('beforeunload',unload);
  render();showJob();if(s.dirty&&!s.conflict)s.timer=setTimeout(()=>flush(s).catch(e=>notice(e.message,true)),650);
  if(project.science_profile==='documentary'&&!s.dirty&&!s.conflict){
    const outdated=s.doc.clips.filter(c=>c.science_atlas?.science_profile==='documentary'
      && (c.science_atlas.documentary_renderer_version||0)<3).map(c=>c.edit_clip_id);
    try{
      if(s.revision===0&&project.scenes.some(scene=>scene.active_generation_id&&!scene.stale))await sync(true);
      else if(outdated.length)await sync(false,outdated);
      if(s.dirty&&!disposed)await flush(s);
    }catch(error){notice(error.message,true);}
  }
  const last=s.lastExport||localStorage.getItem(key(id)+':job');if(last){job={id:last};poll();}
  let updating=false;
  return {projectId:id,buildFullScienceVideo,applyVoiceTrack,async prepareMaintenance(){player.pause();await flush(s);},async updateProject(next){if(updating||disposed)return;updating=true;project=next;sceneMap.clear();for(const scene of next.scenes)sceneMap.set(scene.id,scene);try{const result=await api(`/projects/${id}/edit`);if(!disposed){s.sources=result.sources;if(!s.dirty&&!s.promise&&!player.playing&&result.revision!==s.revision){s.history=[...s.history,copy(s.doc)].slice(-60);s.doc=result.document;s.revision=result.revision;s.future=[];render();showJob();}else renderInspector(normalize(s.doc));if(result.last_export_id&&result.last_export_id!==s.lastExport&&!['queued','running'].includes(job?.status)){s.lastExport=result.last_export_id;job={id:s.lastExport,announce:true};poll();}}}catch{}finally{updating=false;}},dispose(){disposed=true;pendingVoicePlaque?.close();document.removeEventListener('keydown',keyboard);fit.dispose();if(s.notify===saveStatus)s.notify=null;clearTimeout(timer);observeTimelineHeight.disconnect();lanes.dispose();player.dispose();window.removeEventListener('beforeunload',unload);if(s.dirty)flush(s).catch(()=>{});}};
}

