import {MontagePlayer} from './montage-player.mjs?v=map-card-20261126';
import {MontageTitlePreview,resolveTitles} from './montage-titles.mjs?v=title-styles-20261211';
import {openSemanticReview} from './semantic-fit-review.mjs?v=mirage-icons';
const key=id=>'frameforge-voice-fit:'+id;
function node(tag,text){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;}
const seconds=ms=>(ms/1000).toFixed(2)+' с';
export function mountVoiceFit(host,{id,api,flush,getState,accept,pause,notice,importedPrompts=false,refreshStale=async()=>0}){
 const heading=node('h3','Подгонка под озвучку'),hint=node('p');
 hint.className='montage-tool-note';
 const actions=node('div');actions.className='montage-tool-actions';
 const panel=node('section');panel.className='montage-fit-preview montage-tool-card';panel.hidden=true;
 let job=null,request=null,timer,disposed=false,previewPlayer,semanticReview,busy=false,generation=0,refreshError='';
 const quick=button('Подогнать озвучку',()=>startJob({
  timing_mode:importedPrompts?'condense':'smooth',short_video_policy:'hold'
 },true));
 quick.className='montage-action-primary';quick.dataset.testid='montage-quick-fit';
 actions.append(quick);
 function button(label,action){const b=node('button',label);b.type='button';b.onclick=()=>Promise.resolve().then(action).catch(e=>notice(e.message,true));return b;}
 const select=node('select');select.setAttribute('aria-label','Если видео короче фразы');
 const mode=node('select');mode.setAttribute('aria-label','Способ подгонки к озвучке');
 for(const [value,label] of [['smooth','Плавно по сценарию'],['phrases','По словам · точные границы'],['auto','Быстро · распределить длительности'],['condense','По смыслу · отобрать кадры'],['semantic','По смыслу · готовые промпты и речь'],['duration_freeze','По длительности · со стоп-кадрами']]){
  const option=node('option',label);option.value=value;mode.append(option);
 }
 mode.value=importedPrompts?'condense':'smooth';
 for(const [value,label] of [['retime','Изменить скорость'],['hold','Удерживать последний кадр'],['speed','Снизить скорость до 0.8×'],['error','Показать конфликт']]){
  const option=node('option',label);option.value=value;select.append(option);
 }
 select.value='hold';
 const start=button('Рассчитать вариант',()=>startJob({short_video_policy:select.value,timing_mode:mode.value},false));
 const modeField=node('label','Способ подгонки'),shortField=node('label','Если видео короче фразы');
 modeField.append(mode);shortField.append(select);
 mode.onchange=()=>{shortField.hidden=!['phrases','smooth'].includes(mode.value);};
 const tools=node('div');tools.className='montage-fit-options';tools.append(modeField,shortField,start);
 const advanced=node('details');advanced.className='montage-tool-card';advanced.append(node('summary','Другие способы подгонки'),tools);
 host.append(heading,hint,actions,panel,advanced);mode.onchange();

 const running=()=>['queued','recognizing'].includes(job?.status);
 function update(){
  const document=getState().doc;
  const missing=!document.clips.some(clip=>!clip.excluded)?'Добавьте клипы на таймлайн.'
   :!document.audio_tracks.some(track=>track.role==='voice'&&track.enabled!==false)?'Добавьте и включите дорожку озвучки.':'';
  quick.disabled=start.disabled=Boolean(missing)||busy||running()||job?.status==='loading';
  hint.textContent=missing||(importedPrompts
   ?'Сопоставит готовые сцены с речью и применит результат.'
   :'Подстроит стыки клипов под фразы и применит результат.');
 }
 function storeRequest(){
  try{localStorage.setItem(key(id),JSON.stringify(request));}catch{}
 }
 async function startJob(options,automatic){
  if(busy||running())return;
  generation++;clearTimeout(timer);
  refreshError='';busy=true;update();
  try{
   await flush();pause();
   if(await refreshStale())await flush();
   const revision=getState().revision;
   const next=await api(`/projects/${id}/edit/voice-fit`,{expected_revision:revision,...options});
   job=next;request={id:next.id,automatic,revision};storeRequest();
  }finally{busy=false;update();}
  if(!disposed){render();await poll();}
 }
 function sameEdit(revision,version){
  const state=getState();
  return state.revision===revision&&state.version===version&&!state.dirty&&!state.promise;
 }
 async function commitFit(action){
  const state=getState(),revision=state.revision,version=state.version;
  const result=await api(`/projects/${id}/edit/voice-fit/${job.id}/${action}`,{expected_revision:revision});
  const applying=action==='apply';
  job={...job,status:applying?'applied':'rolled_back',stage:applying?'Подгонка применена':'Подгонка отменена',
   ...(applying?{applied_revision:result.revision}:{})};
  if(disposed)return;
  if(!sameEdit(revision,version))throw Error('Монтаж в этой вкладке изменился. Текущий черновик сохранён.');
  accept(result);
 }
 function render(){
  let selectionDirty=false;
  update();
  semanticReview?.dispose();semanticReview=null;previewPlayer?.dispose();previewPlayer=null;panel.replaceChildren();panel.hidden=!job;if(!job)return;
  if(refreshError){
   panel.append(node('p',refreshError),button('Обновить статус',()=>{refreshError='';return poll();}));
   return;
  }
  const byDuration=job.timing_mode==='duration_freeze'||job.proposal?.method==='duration_freeze';
  const smooth=job.timing_mode==='smooth'||job.proposal?.method==='smooth';
  const condense=job.timing_mode==='condense'||job.proposal?.method==='condense';
  const semantic=condense||job.timing_mode==='semantic'||job.proposal?.method==='semantic';
  const status=node('p',job.stage);status.setAttribute('role','status');panel.append(status);
  if(job.error)panel.append(node('p',job.error));
  if(running()){
   const progress=node('progress');progress.max=100;progress.value=job.progress||0;progress.setAttribute('aria-label','Готовность подгонки');
   const cancel=button('Отменить расчёт',async()=>{
    const version=++generation;
    clearTimeout(timer);cancel.disabled=true;
    try{
     job=await api(`/projects/${id}/edit/voice-fit/${job.id}/cancel`,{});
     request.automatic=false;storeRequest();
    }finally{
     if(!disposed&&version===generation){render();if(running()||job.status==='applied')await poll();}
    }
   });
   panel.append(progress,cancel);return;
  }
  const proposal=job.proposal;
  if(!proposal)return;
  if(job.status==='applied'){
   panel.append(node('p',`Видео и озвучка · ${seconds(proposal.timeline.duration_ms)}`),button('Отменить подгонку',async()=>{
    if(busy)return;
    busy=true;update();
    try{await flush();await commitFit('rollback');}
    finally{busy=false;if(!disposed)render();}
   }));return;
  }
  if(job.status==='rolled_back')return;
  if(request?.error){panel.append(node('p',request.error));return;}
  if(request?.automatic&&proposal.can_apply){panel.append(node('p','Применяю подгонку к таймлайну…'));return;}
  const invalidQuotes=['words','phrases','smooth'].includes(job.timing_mode)&&proposal.conflicts.some(x=>['unbound_quote','unbound_footage','empty_phrase','source_coverage','manual_order'].includes(x.code));
  if(invalidQuotes){
   const missing=proposal.conflicts.filter(x=>['unbound_quote','unbound_footage'].includes(x.code)).length;
   panel.append(node('p','Подгонка не рассчитана: '+(missing?`у ${missing} клипов нет точных цитат сценария.`:'привязки клипов пропускают или повторяют текст сценария.')),node('p','Для готовых визуальных промптов используйте смысловое сопоставление с озвучкой. Промпты и сохранённый монтаж останутся без изменений до применения проверенного варианта.'),button('Пересчитать по смыслу',()=>{mode.value='semantic';mode.onchange();start.click();}));
   return;
  }
  const issues=proposal.conflicts.filter(x=>!semantic||x.code!=='semantic_review');
  const warnings=proposal.warnings||[];
  const retimedCount=warnings.filter(warning=>warning.code==='camera_retimed').length;
  if(issues.length){
   const p=node('p',issues.length===1?issues[0].message:`Осталось уточнить участков: ${issues.length}.`);
   p.className='montage-warning';panel.append(p);
  }
  if(smooth&&proposal.pacing){
   const removed=proposal.pacing.excluded;
   panel.append(node('p',`Объединено коротких планов: ${removed.length}. Уточнено стыков: ${proposal.pacing.shifted_count}.`));
   if(removed.length){
    const details=node('details'),list=node('ul');
    details.append(node('summary','Какие планы объединены'),list);
    for(const item of removed)list.append(node('li',item.quote));
    panel.append(details);
   }
  }
  if(proposal.motion_count)panel.append(node('p',`Добавлено плавное движение: ${proposal.motion_count} клипов.`));
  if(condense){
   const r=proposal.reduction;panel.append(node('p',`Было ${seconds(r.before_ms)} → станет ${seconds(r.after_ms)} · исключено ${r.excluded_count} · оставлено ${r.kept_count}`));
   const choices=new Map(),table=node('table');
   for(const item of proposal.selection){
    const row=node('tr'),cell=node('td'),check=node('input');check.type='checkbox';check.checked=item.included;check.disabled=item.locked;check.setAttribute('aria-label','Оставить '+item.label);choices.set(item.clip_id,check);check.onchange=()=>{selectionDirty=true;notice('Выбор изменён. Нажмите «Пересчитать с выбранными кадрами».');};
    cell.append(check);row.append(cell,node('td',item.label+(item.animated?' · анимация Flow':'')),node('td',item.text),node('td',item.reason));table.append(row);
   }
   const choicesPanel=node('details');choicesPanel.append(node('summary','Выбор кадров'),table);
   if(issues.some(issue=>issue.code==='short_story_cut'))choicesPanel.open=true;
   panel.append(choicesPanel,button('Пересчитать с выбранными кадрами',async()=>{
    const keep=[...choices].filter(([,check])=>check.checked).map(([id])=>id);
    await startJob({timing_mode:'condense',short_video_policy:'hold',keep_clip_ids:keep},false);
   }));
  }
  if(semantic){
   const rows=proposal.mapping.bindings,waiting=rows.filter(b=>b.needs_review&&!b.reviewed).length;
   panel.append(node('p',`${rows.length} привязок · требуют проверки: ${waiting}`),node('p','Промпты сохранены. Привязки построены по распознанной речи; неоднозначные соответствия нужно подтвердить.'));
   panel.append(button('Проверить смысловые привязки',()=>{semanticReview=openSemanticReview({proposal,pause,notice,onSave:async decisions=>{
    await flush();job=await api(`/projects/${id}/edit/voice-fit/${job.id}/review`,{expected_review_revision:proposal.mapping.review_revision||0,decisions});
    if(request?.automatic&&job.proposal?.can_apply)await autoApply();
    render();
   }});}));
  }
  panel.append(node('p','Предпросмотр не меняет сохранённый монтаж и задания анимации. Речь воспроизводится в исходной скорости.'));
  if(smooth)panel.append(node('p','Короткие фразы объединяются внутри эпизода. Разные события сохраняются отдельными планами.'));
  if(proposal.can_apply){
   const stage=node('div');stage.className='montage-stage';const clock=node('p','0.00 с'),seek=node('input');seek.type='range';seek.min=0;seek.step=1;seek.max=proposal.timeline.duration_ms;seek.setAttribute('aria-label','Предпросмотр подгонки');
   const titles=proposal.document.titles?.length?new MontageTitlePreview(stage,
    title=>api(`/projects/${id}/edit/titles/preview`,title),error=>notice(error.message,true)):null;
   if(titles)titles.setTitles(resolveTitles(proposal.document.titles,proposal.timeline));
   previewPlayer=new MontagePlayer(stage,(time)=>{titles?.draw(time);clock.textContent=seconds(time);seek.value=time;},e=>notice(e.message,true));previewPlayer.setDocument(proposal.document);
   seek.oninput=()=>previewPlayer.seek(Number(seek.value));panel.append(stage,clock,seek,button('Прослушать вариант',()=>{pause();return previewPlayer.playing?previewPlayer.pause():previewPlayer.play();}),button('Применить подгонку',async()=>{
    if(selectionDirty)throw Error('Выбор кадров изменён. Сначала пересчитайте вариант.');
    if(busy)return;
    previewPlayer.pause();busy=true;update();
    try{await flush();await commitFit('apply');}
    finally{busy=false;if(!disposed)render();}
   }));
  }else panel.append(node('p',semantic?'Подтвердите спорные привязки в окне проверки. После сохранения проверки можно будет применить вариант.':'Применение недоступно: устраните указанные конфликты и создайте новый предпросмотр.'));
  const changes=semantic?[]:proposal.changes||[];
  if(warnings.length||issues.length>1||changes.length){
   const details=node('details');
   details.append(node('summary','Технические подробности'));
   details.addEventListener('toggle',()=>{
    if(!details.open||details.children.length>1)return;
    for(const issue of issues)details.append(node('p',issue.message));
    for(const warning of warnings)if(warning.code!=='camera_retimed')details.append(node('p',warning.message));
    if(retimedCount)details.append(node('p',`Движение 2.5D подогнано под озвучку · клипов: ${retimedCount}.`));
    if(changes.length){
     const table=node('table'),head=node('tr');
     for(const label of [byDuration?'Клип':'Фраза','Сейчас','После подгонки','Стоп-кадр'])head.append(node('th',label));
     table.append(head);
     for(const change of changes){
      const row=node('tr');
      row.append(node('td',change.label||change.quote),
       node('td',`${seconds(change.old_start_ms)} — ${seconds(change.old_end_ms)}`),
       node('td',`${seconds(change.new_start_ms)} — ${seconds(change.new_end_ms)}`),
       node('td',seconds(change.hold_last_ms||0)));
      table.append(row);
     }
     details.append(table);
    }
   });
   panel.append(details);
  }
 }
 async function autoApply(){
  busy=true;render();
  try{
   const state=getState();
   if(!sameEdit(request.revision,state.version))throw Error('Монтаж изменился за время расчёта. Запустите подгонку ещё раз.');
   await commitFit('apply');
  }catch(error){
   request.error=error.message;storeRequest();
   if(!disposed)notice(error.message,true);
  }finally{busy=false;}
 }
 async function poll(){
  clearTimeout(timer);
  if(disposed||!request)return;
  const version=++generation;
  try{
   const next=await api(`/projects/${id}/edit/voice-fit/${request.id}`);
   if(disposed||version!==generation)return;
   job=next;refreshError='';
   if(job.status==='ready'&&job.proposal?.can_apply&&request.automatic&&!request.error)await autoApply();
   if(job.status==='applied'&&getState().revision<job.applied_revision){
    const {revision,version:editVersion}=getState();
    const result=await api(`/projects/${id}/edit`);
    if(disposed||version!==generation)return;
    if(sameEdit(revision,editVersion))accept(result);
   }
   if(disposed||version!==generation)return;
   render();
   if(running())timer=setTimeout(poll,1000);
  }catch(error){
   if(disposed||version!==generation)return;
   refreshError=error.message;
   if(!job||job.status==='loading')job={id:request.id,status:'unavailable'};
   render();
  }
 }
 try{
  const saved=localStorage.getItem(key(id));
  if(saved)request=saved.startsWith('{')?JSON.parse(saved):{id:saved};
 }catch{}
 if(request?.id){job={id:request.id,status:'loading'};poll();}
 update();
 return {update,dispose(){disposed=true;clearTimeout(timer);semanticReview?.dispose();previewPlayer?.dispose();}};
}
