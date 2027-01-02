import {mountModeShell} from './mode-shell.mjs?v=2';
import {startBell} from './plan-bell.mjs?v=1';
import {mountVoiceStudio} from './voice-studio.mjs?v=voicegen-4';
import {mirageIcon,setIconLabel} from './mirage-ui-icons.mjs?v=1';
import {mountPreparationResizer} from './preparation-resizer.mjs?v=1';
import {createStyleSelectorCard, openStyleGallery} from './style-gallery.mjs?v=mirage-icons';
import {STYLE_PRESETS, MODES, titleFromStory, clampSceneCount, presetForStyle, MAX_SCENES, SECONDS_PER_FRAME, recommendedSceneCount, storyboardTiming, countStoryWords, readingDurationSeconds} from './ui-config.mjs?v=profile-2';
import {mountMontage} from './montage-editor.mjs?v=profile-1';
import {smartMotion} from './smart-motion.mjs?v=profile-1';
import {beginAnimationRun,animationRunProgress} from './animation-completion.mjs';
import {pendingCloudAnimation,animationLaunchPlan} from './animation-launch.mjs';
import {sourceReviewPanel} from './source-review-panel.mjs';
import {catalogControls} from './catalog-controls.mjs';
import {editorialControls} from './editorial-controls.mjs';
import {analysisError,analysisReviewState} from './analysis-error.mjs';
import {openPromptImport,editImportedPrompt,formatImportTime} from './prompt-import.mjs?v=mirage-dialogs';
import {makeProjectActivation} from './project-selection.mjs';
import {openProjectManager} from './project-manager.mjs?v=mirage-icons';
import {watchPaidPassApprovals} from './deepseek-approval.mjs';
const activateProject=makeProjectActivation(api);
let montageView=null,montageProjectId=null,montageRenderId=0,montageReady=null;
let fullScienceStarting=false;
async function buildFullScienceFromStudio(){
 if(fullScienceStarting)return;const pid=current;fullScienceStarting=true;
 try{if(view!=='export'||montageView?.projectId!==pid){view='export';render();await montageReady;}
 if(current!==pid||!montageView)return;await montageView.buildFullScienceVideo();
 }catch(error){showNotice(error.message,true);}finally{fullScienceStarting=false;}
}

const main=document.querySelector('#main'), controls=document.querySelector('#controls');
mountModeShell(document.querySelector('#mode-rail'),main.parentElement,document.querySelector('#mode-content'),api,{
  stories:{title:'Истории',icon:'cinema'},
  niches:{title:'Поиск ниш',icon:'search',load:()=>import('./niche-finder.mjs?v=31')},
  channels:{title:'Мои каналы',icon:'people',load:()=>import('./my-channels.mjs?v=7')},
});
startBell(api);
mountPreparationResizer(document.querySelector('#preparation-resizer'));
// A text written for a profile in «Поиск ниш» opens as an ordinary unsaved draft.
window.addEventListener('mirage-draft',async event=>{
  const {title,story,frames,profile_id}=event.detail;
  // What the user typed is put aside, not lost; a text written by Mirage and left untouched is not worth keeping.
  if(!project&&draftStory.trim()&&draftStory!==writtenStory)setAside=draftState();
  writtenStory=story;resetDraft();replaceProjectURL(null);projectSelect.value='';
  draftTitle=title.slice(0,100);draftStory=story;draftTarget=clampSceneCount(frames);draftTargetAuto=false;
  await refreshChannels();selectedChannelId=profile_id;
  document.querySelector('[data-mode-target=stories]')?.click();render();
});
window.addEventListener('mirage-profiles',()=>void refreshChannels().then(()=>{if(!project)render();}));
const notice=document.querySelector('#notice'), dialog=document.querySelector('#editor');
const projectSelect=document.querySelector('#project-select');
let token='',current=null,project=null,view='studio',refreshing=false,currentSettings=null,sessionRefreshPromise=null,deferredProjectRender=false;
let storyAuditBusy=false,storyAuditStop=false,storyAuditProgress='',storyAuditRegenerating=false,storyAuditExpanded=false;
const storyAuditSelected=new Set();
const STORAGE_KEYS = {
  style: 'frameforge-selected-preset',
  mode: 'frameforge-selected-mode',
  cameraMode: 'frameforge-selected-camera-mode',
  cameraCustom: 'frameforge-selected-camera-custom'
};

function getSavedItem(key, fallback) {
  try {
    const val = localStorage.getItem(key);
    return val !== null && val !== undefined ? val : fallback;
  } catch (e) {
    return fallback;
  }
}

function saveItem(key, val) {
  try {
    if (val === undefined || val === null) {
      localStorage.removeItem(key);
    } else {
      localStorage.setItem(key, String(val));
    }
  } catch (e) {}
}

function getInitialPreset() {
  const saved = getSavedItem(STORAGE_KEYS.style, 'realism');
  if (saved && STYLE_PRESETS.some(p => p.id === saved)) return saved;
  return 'realism';
}

function getInitialMode() {
  const saved = getSavedItem(STORAGE_KEYS.mode, 'characters');
  if (saved && MODES.some(m => m.id === saved)) return saved;
  return 'characters';
}

function getInitialCameraMode() {
  const saved = getSavedItem(STORAGE_KEYS.cameraMode, 'cinema');
  const validCameraIds = ['cinema', 'portrait', 'panorama', 'dynamic', 'custom'];
  if (saved && validCameraIds.includes(saved)) return saved;
  return 'cinema';
}

function getInitialCameraCustom() {
  return getSavedItem(STORAGE_KEYS.cameraCustom, '');
}

let selectedCameraCustom = getInitialCameraCustom();
let selectedPreset = getInitialPreset();
let selectedMode = getInitialMode();
let selectedCameraMode = getInitialCameraMode();
let selectedCameraPacing = 'steady';
let selectedAspectRatio = '16:9';
let draftStory = '';
let draftTitle = '';
let draftTarget = 12;
let draftTargetAuto = true;
let setAside=null,writtenStory='';
const draftState=()=>({title:draftTitle,story:draftStory,target:draftTarget,auto:draftTargetAuto,channel:selectedChannelId});
function swapDraft(){
  const next=setAside;setAside=draftStory.trim()?draftState():null;
  draftTitle=next.title;draftStory=next.story;draftTarget=next.target;draftTargetAuto=next.auto;selectedChannelId=channelsList.some(item=>item.id===next.channel)?next.channel:'';render();
}
// The pace of a profile; a frame shorter than three seconds has no time to be read.
const secondsPerFrame=()=>{
  const kept=JSON.parse(channelsList.find(item=>item.id===selectedChannelId)?.active_version?.techniques||'[]').find(item=>item.kind==='montage');
  return kept?.seconds?Math.min(15,Math.max(3,kept.seconds)):SECONDS_PER_FRAME;
};
const draftSceneCount=story=>recommendedSceneCount(story,true,secondsPerFrame());
let fixedTiming = false;
let selectedSubject = null;
let selectedLocation = null;
let selectedProp = null;
let channelsList=[],selectedChannelId='';
let lastHoveredCard=null;
let flowBridgeStatus=null;
const picked=new Map();
const omniSelections=new Map();
const animationModels=new Map();
const animationModelName=engine=>engine==='veo_lite'?'Veo 3.1 Lite':'Omni';
function selectedAnimationEngine(){
  if(!animationModels.has(current)){
    let saved;try{saved=localStorage.getItem('frameforge-animation-model:'+current);}catch{}
    const engine=saved||project?.animation_settings?.selected_animation_engine;
    animationModels.set(current,engine==='veo_lite'?'veo_lite':'omni_flash');
  }
  return animationModels.get(current);
}
function renderAnimationModelPicker(location){
  const label=el('label',undefined,'flow-model-picker animation-model-picker');label.append(el('span','Модель анимации выбранных кадров'));
  const select=selectOptions([['omni_flash','Omni'],['veo_lite','Veo 3.1 Lite']],selectedAnimationEngine(),'animation-model-'+location,'Модель анимации выбранных кадров');
  select.className='flow-model-select';
  select.disabled=animationRunBusy;
  select.onchange=()=>{const engine=select.value;animationModels.set(current,engine);try{localStorage.setItem('frameforge-animation-model:'+current,engine);}catch{}render();showNotice(`Для отмеченных кадров выбрана ${animationModelName(engine)}. Сохраните выбор или запустите анимацию.`);};
  label.append(select);return label;
}
const animationDisclosures=new Map();
function rememberAnimationDisclosures(){for(const card of main.querySelectorAll('.scene-card')){const d=card.querySelector('.animation-disclosure');if(d)animationDisclosures.set(card.dataset.projectId+':'+card.dataset.sceneId,d.open);}}
function stopScenePreviews(){for(const video of main.querySelectorAll('.scene-video')){video.pause();video.removeAttribute('src');video.load();}}
function olderProjectSnapshot(next,shown){if(!shown||shown.id!==next.id)return false;if(next.version<shown.version)return true;const versions=new Map((next.scenes||[]).map(s=>[s.id,s.current_revision]));return shown.scenes?.some(s=>versions.has(s.id)&&versions.get(s.id)<s.current_revision);}
let animationRunBusy=false;
let localAnimationBatchProject=null,localAnimationStop=false;
// Matches the GPU slots in ken_burns.py: more requests would only wait there.
const LOCAL_ANIMATION_CONCURRENCY=6;
const animationRuns=new Map();
function animationRunFor(pid){
  if(!animationRuns.has(pid)){let saved;try{saved=JSON.parse(localStorage.getItem('frameforge-animation-run:'+pid));}catch{}animationRuns.set(pid,Array.isArray(saved?.targets)&&saved.targets.length?{...saved,failures:saved.failures||{}}:null);}
  return animationRuns.get(pid);
}
function saveAnimationRun(pid,run){animationRuns.set(pid,run);try{localStorage.setItem('frameforge-animation-run:'+pid,JSON.stringify(run));}catch{}}
function watchAnimationRun(pid,scenes,options){
  if(!scenes.length)return;
  saveAnimationRun(pid,beginAnimationRun(animationRunFor(pid),scenes,options));
  document.querySelector('#animation-completion')?.remove();
}
function animationRunFailed(pid,scene,error){const run=animationRunFor(pid);if(run){run.failures[scene.id]=String(error||'Не удалось создать анимацию');saveAnimationRun(pid,run);}}
function updateAnimationCompletion(){
  if(!project||!current)return;
  let run=animationRunFor(current);
  const queued=project.scenes.filter(s=>['queued_omni','generating_omni','queued_veo','generating_veo'].includes(s.data.animation?.status));
  if(!run||run.finished&&queued.length){if(queued.length){watchAnimationRun(current,queued);run=animationRunFor(current);}else if(!run)return;}
  const progress=animationRunProgress(run,project.scenes);
  updateInterruptedAnimation(run,progress);
  if(!progress.finished||animationRunBusy)return;
  const title=progress.failed.length?'Анимация завершена с ошибками':'Анимации готовы';
  if(!run.finished){run.finished=true;run.result={completed:progress.completed.length,total:progress.total,failed:progress.failed.map(s=>s.position)};saveAnimationRun(current,run);}
  if(!run.notified){
    run.notified=true;saveAnimationRun(current,run);
    showNotice(`${title}. Готово ${progress.completed.length} из ${progress.total}.`,progress.failed.length>0);
    document.title=(progress.failed.length?'⚠ ':'✓ ')+title+' — Mirage';
    // Use an existing permission only; opening the app never triggers a prompt.
    if(document.hidden&&typeof Notification!=='undefined'&&Notification.permission==='granted')try{new Notification(title,{body:`Готово ${progress.completed.length} из ${progress.total}.`,tag:'frameforge-animation-'+run.id});}catch{}
  }
  if(run.dismissed||document.querySelector('#animation-completion'))return;
  const box=el('section',undefined,'animation-completion'+(progress.failed.length?' warning':''));box.id='animation-completion';box.dataset.testid='animation-completion';box.setAttribute('role','status');box.setAttribute('aria-live','polite');
  box.append(el('strong',(progress.failed.length?'⚠ ':'✓ ')+title),el('p',progress.failed.length?`Готово ${progress.completed.length} из ${progress.total}. Требуют внимания кадры: ${progress.failed.map(s=>s.position).join(', ')}.`:`Готово ${progress.total} из ${progress.total}. Можно переходить к монтажу.`));
  const actions=el('div');
  actions.append(button(progress.failed.length?'Посмотреть кадры':'Открыть монтаж',()=>{view=progress.failed.length?'studio':'export';render();},'primary','animation-completion-open'),button('Понятно',()=>{run.dismissed=true;saveAnimationRun(current,run);box.remove();document.title='Mirage';},'secondary','animation-completion-dismiss'));
  box.append(actions);document.body.append(box);
}
function updateInterruptedAnimation(run,progress){
  const existing=document.querySelector('#animation-interrupted'),bridge=flowBridgeStatus;
  // Hidden stays hidden until Flow works again: only a new stop deserves a new notice.
  if(run.interruptHidden&&bridge?.connected&&bridge.project_id===current&&bridge.running){run.interruptHidden=false;saveAnimationRun(current,run);}
  const interrupted=!run.interruptHidden&&!progress.finished&&!animationRunBusy&&bridge?.connected&&bridge.project_id===current&&!bridge.running&&/ошиб|не удалось|недоступен|таймаут|ERR_/i.test(bridge.status||'');
  if(!interrupted){existing?.remove();return;}
  if(existing)return;
  const pid=current,box=el('section',undefined,'animation-completion warning');box.id='animation-interrupted';box.dataset.testid='animation-interrupted';box.setAttribute('role','status');box.setAttribute('aria-live','polite');
  box.append(el('strong','⚠ Анимация приостановлена'),el('p',`Готово ${progress.completed.length} из ${progress.total}. ${bridge.status}. Готовые клипы сохранены.`));
  const actions=el('div');actions.append(button('Продолжить в Flow',async()=>{await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:progress.pending.map(s=>s.scene_id),animations_only:true});box.remove();showNotice('Продолжение очереди отправлено в Flow.');},'primary','animation-interrupted-resume'),button('Скрыть',()=>{const live=animationRunFor(pid);if(live){live.interruptHidden=true;saveAnimationRun(pid,live);}box.remove();},'secondary','animation-interrupted-hide'));
  box.append(actions);document.body.append(box);
}
let stillApprovalBusy=false,stillApprovalProgress='';
async function approveAllSelectedStills(){
  if(stillApprovalBusy)return;
  const pid=current;
  const scenes=project.scenes.filter(s=>!sceneStillApproved(s)&&s.active_generation_id&&sceneDisplayGeneration(s)?.asset_id&&!s.stale);
  if(!scenes.length){showNotice('Все готовые выбранные изображения уже утверждены.');return;}
  const items=scenes.map(s=>({scene_id:s.id,revision:s.current_revision,generation_id:s.active_generation_id}));
  stillApprovalBusy=true;
  let approved=0,done=0;const failed=[];
  try{
    for(let start=0;start<items.length;start+=8){
      if(current!==pid)break;
      stillApprovalProgress=`Утверждаю ${done} / ${items.length}…`;render();
      const result=await api(`/projects/${pid}/stills/approve-all`,{scenes:items.slice(start,start+8)});
      approved+=result.approved.length+result.already_approved.length;failed.push(...result.failed);done+=Math.min(8,items.length-start);
    }
    if(current===pid){await refresh(true);showNotice(`Утверждено выбранных кадров: ${approved}.`+(failed.length?` Требуют внимания: ${failed.length}. Кадр ${failed[0].position}: ${failed[0].error}`:''),failed.length>0);}
  }finally{stillApprovalBusy=false;stillApprovalProgress='';if(current===pid){await refresh(true);render();}}
}
let animationParameterSave=Promise.resolve();
function saveCameraParameters(path,data,message){
  const pid=current;
  animationParameterSave=animationParameterSave.catch(()=>{}).then(async()=>{await api(path,data);let next;try{next=await api(`/projects/${pid}`);}catch(error){if(error.status===404&&current===pid){resetDraft();replaceProjectURL(null);await listProjects();showNotice('Проект удалён или недоступен. Его можно восстановить из корзины.');return;}throw error;}if(current===pid&&!olderProjectSnapshot(next,project)){project=next;render();if(message)showNotice(message);}});
  return animationParameterSave;
}
function animationLocked(scene){return Boolean(scene.video_asset_id||['completed','queued_omni','generating_omni','queued_veo','generating_veo'].includes(scene.data?.animation?.status));}
function omniSelection(){
  if(!omniSelections.has(current)){
    let draft;try{draft=JSON.parse(localStorage.getItem('frameforge-omni-selection:'+current));}catch{}
    const ids=draft||project.scenes.filter(s=>['omni_flash','veo_lite'].includes(s.data?.animation?.selected_engine)&&s.data?.animation?.mode==='manual').map(s=>s.id);
    omniSelections.set(current,new Set(ids));
  }
  return omniSelections.get(current);
}
function storeOmniSelection(){try{localStorage.setItem('frameforge-omni-selection:'+current,JSON.stringify([...omniSelection()]));}catch{}updateAnimationSelectionSummary(main.querySelector('.animation-selection-bar'));renderAnimationBudget();}
function updateAnimationSelectionSummary(bar){
  if(!bar)return;
  const selection=omniSelection();
  const selectable=project.scenes.filter(scene=>!animationLocked(scene));
  const selected=selectable.filter(scene=>selection.has(scene.id)).length;
  const queued=project.scenes.filter(scene=>pendingCloudAnimation(scene)&&selection.has(scene.id)).length;
  const count=selected+queued;
  bar.querySelector('[data-testid=animation-selection-summary]').textContent=
    `${animationModelName(selectedAnimationEngine())}: ${count}${project.visual_format==='science_atlas'?'':` · 2.5D: ${selectable.length-selected}`} · готовые / запущенные: ${project.scenes.length-selectable.length}`+(queued?` · продолжить: ${queued}`:'');
  bar.querySelector('[data-testid=animation-select-none]').disabled=animationRunBusy||selected===0;
  bar.querySelector('[data-testid=animation-select-all]').disabled=animationRunBusy||selected===selectable.length;
  const launch=bar.querySelector('[data-testid=btn-animation-generate]');
  launch.disabled=animationRunBusy||count===0;
  launch.title=count===0?'Отметьте кадры, которые хотите анимировать в Flow.':'';
  const localLaunch=bar.querySelector('[data-testid=animation-generate-unselected-local]');
  if(localLaunch){
    const ready=unselectedLocalAnimationScenes(project.scenes,selection).length;
    localLaunch.disabled=animationRunBusy||ready===0;
    setIconLabel(localLaunch,`Остальные в 2.5D · ${ready}`,'cinema');
  }
}
function renderAnimationBudget(){
  let box=document.querySelector('#animation-budget');
  const selected=project?.scenes.filter(s=>(!animationLocked(s)||pendingCloudAnimation(s))&&omniSelection().has(s.id))||[];
  if(!project||view!=='studio'||!selected.length){box?.remove();return;}
  if(!box){
    box=el('aside',undefined,'animation-budget');box.id='animation-budget';box.dataset.testid='animation-budget';box.setAttribute('aria-label','Выбранные анимации');
    const counts=el('div',undefined,'animation-budget-counts');counts.dataset.testid='animation-budget-counts';counts.setAttribute('aria-live','polite');box.append(counts);
    const model=el('strong');model.dataset.testid='animation-budget-model';box.append(model);
    const total=el('div',undefined,'animation-budget-total');total.dataset.testid='animation-budget-total';box.append(total);
    box.append(button('Запустить генерацию',()=>runSelectedAnimations(),'primary','animation-budget-generate'));
    const hint=el('small',undefined,'muted');hint.dataset.testid='animation-budget-hint';box.append(hint);document.body.append(box);
  }
  const count=selected.length,engine=selectedAnimationEngine(),model=animationModelName(engine);
  box.querySelector('[data-testid=animation-budget-counts]').textContent=`Выбрано кадров: ${count}`;
  box.querySelector('[data-testid=animation-budget-model]').textContent=model;
  box.querySelector('[data-testid=animation-budget-total]').textContent=engine==='veo_lite'?`≈ ${(count*(project.animation_settings?.veo_lite_credit_cost||10)).toLocaleString('ru-RU')} кредитов`:'Стоимость — по тарифу Flow';
  const waiting=selected.filter(s=>!pendingCloudAnimation(s)&&(!sceneStillApproved(s)||!sceneDisplayGeneration(s)?.asset_id||s.stale)).length;
  const resuming=selected.filter(pendingCloudAnimation).length;
  const bridgeBusy=Boolean(flowBridgeStatus?.running&&flowBridgeStatus?.project_id===current);
  const launch=box.querySelector('[data-testid=animation-budget-generate]');
  launch.disabled=animationRunBusy||bridgeBusy||waiting===count;
  launch.textContent=animationRunBusy?'Отправляю…':bridgeBusy?'Flow занят…':resuming===count?'Продолжить очередь Flow':`Запустить в ${model}`;
  launch.title='Запустить только отмеченные кадры.';
  const hint=box.querySelector('[data-testid=animation-budget-hint]');
  hint.textContent=bridgeBusy?'Дождитесь завершения текущей очереди Flow.':resuming?`Уже в очереди: ${resuming}. Продолжение сохранит прежние задания.`:waiting?`Не готовы: ${waiting}`:'';hint.hidden=!hint.textContent;
}
async function saveAnimationSelection(){
  const pid=current,selection=[...omniSelection()],engine=selectedAnimationEngine();
  await animationParameterSave;
  const latest=await api(`/projects/${pid}`);
  const result=await api(`/projects/${pid}/animation/selection`,{selected_scene_ids:selection.filter(id=>latest.scenes.some(s=>s.id===id)),animation_engine:engine,expected_revisions:Object.fromEntries(latest.scenes.map(s=>[s.id,s.current_revision]))});
  const updated=await api(`/projects/${pid}`);
  if(current===pid){project=updated;render();showNotice(`Выбор сохранён: ${result.selected_cloud} ${animationModelName(engine)}${project.visual_format==='science_atlas'?'':`, ${result.local_2_5d} кадров 2.5D`}. Генерация ещё не запущена.`);}
  return pid;
}
async function runSelectedAnimations(onlySceneId=null){
  if(onlySceneId)return runSingleAnimation(onlySceneId,omniSelection().has(onlySceneId)?selectedAnimationEngine():'ken_burns');
  if(animationRunBusy)return;
  if(flowBridgeStatus?.running&&flowBridgeStatus?.project_id===current){showNotice('Дождитесь завершения текущей очереди Flow.');return;}
  const pid=current,engine=selectedAnimationEngine(),selection=new Set(omniSelection()),model=animationModelName(engine);
  if(!selection.size){showNotice('Отметьте кадры для анимации.');return;}
  animationRunBusy=true;renderAnimationBudget();
  try{
    await animationParameterSave;
    const latest=await api(`/projects/${pid}`);if(current!==pid)return;
    project=latest;
    const plan=animationLaunchPlan(latest.scenes,selection,s=>sceneStillApproved(s)&&sceneDisplayGeneration(s)?.asset_id&&!s.stale);
    const ready=plan.fresh;
    if(!ready.length&&!plan.resume.length)throw Error('Нет кадров для запуска: проверьте актуальность и утверждение изображений. Готовые видео повторно не запускаются.');
    // Persist only this launch's selected scenes; other frames and running jobs stay untouched.
    // A server that has not been restarted since the update selects frames one by one.
    const together=currentSettings?.flow_video_concurrency!==undefined;
    if(ready.length)showNotice(`Подготовка ${model}: ${ready.length} кадров…`);
    if(!together)for(const scene of ready){
      if(current!==pid)return;
      await api(`/scenes/${scene.id}/animation/select`,{engine});
    }
    if(current!==pid)return;
    watchAnimationRun(pid,[...ready,...plan.resume]);
    const result=ready.length?await api(`/projects/${pid}/animation/generate`,{scene_ids:ready.map(s=>s.id),...(together?{engine}:{})}):{scenes:[]};
    const queued=[...plan.resume],failed=[];
    for(const scene of ready){
      const status=result.scenes?.find(s=>s.scene_id===scene.id);
      if(['queued_omni','generating_omni','queued_veo','generating_veo'].includes(status?.status))queued.push(scene);
      else{failed.push(scene);animationRunFailed(pid,scene,status?.error);}
    }
    let bridgeError='';
    if(queued.length){try{await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:queued.map(s=>s.id),animations_only:true});}catch(error){bridgeError=error.message;}}
    if(current===pid){
      await refresh(true);
      showNotice(`${model}: ${queued.length} кадров ${bridgeError?'в очереди, ожидают подключения':'отправлено в Flow'}.`+(failed.length?` Ошибок: ${failed.length}.`:'')+(bridgeError?` ${bridgeError}`:''),failed.length>0||Boolean(bridgeError));
    }
  }catch(error){if(current===pid)showNotice(error.message||String(error),true);}
  finally{animationRunBusy=false;if(current===pid)render();updateAnimationCompletion();}
}
async function runSingleAnimation(sceneId,engine){
  if(animationRunBusy)return;
  const pid=current;
  animationRunBusy=true;render();
  try{
    await animationParameterSave;
    if(current!==pid)return;
    const latest=await api(`/projects/${pid}`);if(current!==pid)return;
    project=latest;
    const scene=project.scenes.find(s=>s.id===sceneId);
    if(!scene)throw Error('Кадр больше не существует. Обновите проект.');
    if(pendingCloudAnimation(scene)){
      watchAnimationRun(pid,[scene]);
      await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:[sceneId],animations_only:true});
      await refresh(true);showNotice(`Кадр ${scene.position}: продолжаю прежнее задание Flow без создания нового.`);return;
    }
    if(animationLocked(scene))throw Error('Для этого кадра уже есть готовое видео.');
    if(!sceneStillApproved(scene))throw Error('Сначала утвердите текущий вариант изображения кнопкой «Утвердить» под ним.');
    if(!sceneDisplayGeneration(scene)?.asset_id||scene.stale)throw Error('Сначала сохраните актуальное изображение этого кадра.');
    const data={engine};
    if(engine==='ken_burns'){
      data.duration_seconds=6;
      if(scene.data.animation?.ken_burns_mode!=='manual')data.ken_burns_preset='auto';
    }
    // A single-frame trial never saves the bulk draft or changes other scenes.
    await api(`/scenes/${sceneId}/animation/select`,data);
    watchAnimationRun(pid,[scene]);
    const selection=omniSelections.get(pid);
    if(selection){engine==='ken_burns'?selection.delete(sceneId):selection.add(sceneId);try{localStorage.setItem('frameforge-omni-selection:'+pid,JSON.stringify([...selection]));}catch{}}
    const name=engine==='ken_burns'?'2.5D':animationModelName(engine);
    showNotice(`Кадр ${scene.position}: запускаю ${name}. Только этот кадр.`);
    const result=await api(`/projects/${pid}/animation/generate`,{scene_ids:[sceneId]});
    const status=result.scenes?.find(s=>s.scene_id===sceneId);
    if(status?.status==='failed'||status?.status==='waiting_source_image')throw Error(status.error||'Кадр пока не готов к анимации.');
    if(engine!=='ken_burns'){
      if(!['queued_omni','generating_omni','queued_veo','generating_veo'].includes(status?.status))throw Error('Flow не подтвердил постановку кадра в очередь.');
      await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:[sceneId],animations_only:true});
    }else if(status?.status!=='completed')throw Error('2.5D не завершено. Откройте подробности на карточке.');
    if(current===pid){await refresh(true);showNotice(`Кадр ${scene.position}: ${name}${engine==='ken_burns'?' готово — смотрите видео на карточке.':' отправлен в Flow. Остальные кадры не запускались.'}`);}
  }catch(error){const scene=project?.scenes.find(s=>s.id===sceneId);if(scene)animationRunFailed(pid,scene,error.message);if(current===pid)await refresh(true);throw error;}
  finally{animationRunBusy=false;render();updateAnimationCompletion();}
}
async function rebuildScientificScene(sceneId){
  if(animationRunBusy)return;
  const pid=current;animationRunBusy=true;render();
  try{
    const result=await api(`/projects/${pid}/animation/regenerate-local`,{scene_ids:[sceneId]});
    const status=result.scenes?.find(s=>s.scene_id===sceneId);
    if(status?.status!=='completed')throw Error(status?.error||'Не удалось пересобрать научный кадр.');
    if(current===pid){await refresh(true);showNotice('Видео со схемами пересобрано на видеокарте.');}
  }finally{animationRunBusy=false;if(current===pid)render();}
}
async function resumeSceneAnimation(scene){
  const pid=current;
  const jobs=await api(`/projects/${pid}/animation/jobs`);
  if(current!==pid)return;
  if(!jobs.jobs?.some(job=>job.scene_id===scene.id))throw Error('Кадр пока не готов к отправке в Flow. Проверьте изображение и описание сцены.');
  await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:[scene.id],animations_only:true});
  watchAnimationRun(pid,[scene]);
  showNotice(`Кадр ${scene.position}: продолжение анимации отправлено в Flow.`);
  await refresh(true);
}
function unselectedLocalAnimationScenes(scenes,selection){
  return scenes.filter(scene=>!selection.has(scene.id)&&!animationLocked(scene)&&sceneStillApproved(scene)&&sceneDisplayGeneration(scene)?.asset_id&&!scene.stale);
}
async function runUnselectedLocalAnimations(){
  if(animationRunBusy)return;
  const pid=current,selection=new Set(omniSelection());
  animationRunBusy=true;localAnimationBatchProject=pid;localAnimationStop=false;render();
  let completed=0,failed=0,planned=0;
  try{
    await animationParameterSave;
    const latest=await api(`/projects/${pid}`);if(current!==pid)return;
    project=latest;
    const scenes=unselectedLocalAnimationScenes(latest.scenes,selection);planned=scenes.length;
    if(!planned){showNotice('Нет неотмеченных кадров с готовыми изображениями без анимации.');return;}
    const concurrency=Math.min(LOCAL_ANIMATION_CONCURRENCY,scenes.length);
    let next=0;
    async function worker(){
      while(current===pid&&!localAnimationStop&&next<scenes.length){
        const scene=scenes[next++];
        showNotice(`Создаю 2.5D: готово ${completed} из ${planned} · параллельно: ${concurrency}…`);
        try{
          // Already-planned local scenes need no full-project engine selection request.
          if(scene.data.animation?.selected_engine!=='ken_burns'){
            await api(`/scenes/${scene.id}/animation/select`,{engine:'ken_burns'});
          }
          if(current!==pid||localAnimationStop)break;
          watchAnimationRun(pid,[scene]);
          const result=await api(`/projects/${pid}/animation/generate`,{scene_ids:[scene.id]});
          const status=result.scenes?.find(s=>s.scene_id===scene.id);
          if(status?.status!=='completed')throw Error(status?.error||'2.5D не завершено.');
          completed++;
        }catch(error){failed++;animationRunFailed(pid,scene,error.message);}
      }
    }
    await Promise.all(Array.from({length:concurrency},()=>worker()));
    if(current===pid){
      await refresh(true);
      showNotice(`${localAnimationStop?'2.5D остановлено. ':''}Готово новых роликов 2.5D: ${completed} из ${planned}.`+(failed?` Ошибок: ${failed}.`:''),failed>0);
    }
  }catch(error){if(current===pid)showNotice(error.message||String(error),true);}
  finally{animationRunBusy=false;localAnimationBatchProject=null;localAnimationStop=false;if(current===pid)render();updateAnimationCompletion();}
}
async function rebuildLocalAnimations(){
  if(animationRunBusy)return;
  const pid=current,scenes=project.scenes.filter(s=>s.data.animation?.selected_engine==='ken_burns'&&s.video_asset_id&&!s.stale&&sceneStillApproved(s));
  animationRunBusy=true;render();let completed=0,failed=0,next=0;
  try{
    // Each clip joins the run only when its request starts: an interrupted rebuild
    // (reload, project switch) leaves the remaining clips untouched, not "failed".
    const concurrency=Math.min(LOCAL_ANIMATION_CONCURRENCY,scenes.length);
    async function worker(){
      while(current===pid&&next<scenes.length){
        const scene=scenes[next++];
        watchAnimationRun(pid,[scene],{replaceAssets:true});
        showNotice(`Обновляю плавность 2.5D: готово ${completed} из ${scenes.length} · параллельно: ${concurrency}…`);
        try{await api(`/projects/${pid}/animation/regenerate-local`,{scene_ids:[scene.id]});completed++;}catch(error){failed++;animationRunFailed(pid,scene,error.message);}
      }
    }
    await Promise.all(Array.from({length:concurrency},()=>worker()));
    if(current===pid){await refresh(true);showNotice(`Обновлено 2.5D: ${completed}.`+(failed?` Не удалось обновить: ${failed}.`:''),failed>0);}
  }finally{animationRunBusy=false;render();updateAnimationCompletion();}
}
function renderAnimationSelectionBar(){
  const bar=el('section',undefined,'animation-selection-bar');
  if(project.visual_format==='science_atlas')bar.append(el('p','Галочки выбирают кадры для анимации в Flow. «Собрать видео со схемами» создаёт ролик локально.','muted'));
  const model=animationModelName(selectedAnimationEngine());
  const heading=el('h3','Анимация кадров');
  bar.append(heading,renderAnimationModelPicker('toolbar'),el('p',`Отмеченные кадры обрабатываются в Google Flow на модели ${model}.`,'muted'));
  if(selectedAnimationEngine()==='veo_lite')bar.append(el('small','Veo использует кредиты Google Flow.','muted'));
  const summary=el('div',undefined,'animation-selection-summary');summary.dataset.testid='animation-selection-summary';
  const activeRun=animationRunFor(current);
  if(activeRun&&!activeRun.finished){const progress=animationRunProgress(activeRun,project.scenes),status=el('small',`Анимация: готово ${progress.completed.length} из ${progress.total}. По завершении появится уведомление «Анимации готовы».`,'animation-progress');status.dataset.testid='animation-progress';bar.append(status);}
  const selectable=project.scenes.filter(s=>!animationLocked(s));
  const actions=el('div',undefined,'animation-selection-actions');
  const selectionGroup=el('div',undefined,'animation-action-group');
  const launchGroup=el('div',undefined,'animation-action-group animation-launch-group');
  selectionGroup.setAttribute('role','group');
  selectionGroup.setAttribute('aria-label','Выбор кадров');
  launchGroup.setAttribute('role','group');
  launchGroup.setAttribute('aria-label','Запуск анимации');
  const selectNone=button('Снять отметки',()=>{for(const s of selectable)omniSelection().delete(s.id);storeOmniSelection();render();},'secondary','animation-select-none','close');
  const selectAll=button('Отметить все',()=>{for(const s of selectable)omniSelection().add(s.id);storeOmniSelection();render();},'secondary','animation-select-all','check');
  selectionGroup.append(selectNone,selectAll,button('Сохранить выбор',saveAnimationSelection,'secondary','btn-animation-plan','save'));
  const launch=button('Запустить выбранные',()=>runSelectedAnimations(),'primary','btn-animation-generate','play');
  const localLaunch=button('Остальные в 2.5D',runUnselectedLocalAnimations,'secondary','animation-generate-unselected-local','cinema');
  localLaunch.title='Создать 2.5D для неотмеченных кадров с готовыми изображениями. Готовые ролики и задачи Flow пропускаются.';
  launchGroup.append(launch);
  if(project.visual_format!=='science_atlas')launchGroup.append(localLaunch);
  if(project.scenes.some(s=>s.data.animation?.selected_engine==='ken_burns'&&s.video_asset_id))launchGroup.append(button('Обновить плавность 2.5D',rebuildLocalAnimations,'secondary','animation-rebuild-local','refresh'));
  actions.append(selectionGroup,launchGroup);
  if(animationRunBusy){
    for(const control of actions.querySelectorAll('button'))control.disabled=true;
    launch.textContent='Создаю анимации…';
  }
  if(localAnimationBatchProject===current){
    const stop=button(localAnimationStop?'Останавливаю…':'Остановить 2.5D',()=>{localAnimationStop=true;stop.disabled=true;stop.textContent='Останавливаю…';showNotice('2.5D остановится после текущих кадров.');},'secondary','animation-stop-local','stop');
    stop.disabled=localAnimationStop;launchGroup.append(stop);
  }
  const waiting=selectable.filter(s=>!sceneStillApproved(s)||!sceneDisplayGeneration(s)?.asset_id||s.stale).length;
  if(waiting)bar.append(el('small',`При запуске будут пропущены ${waiting} кадров без актуального изображения.`,'muted'));
  bar.append(summary,actions);updateAnimationSelectionSummary(bar);return bar;
}
const labels={queued:'В очереди',waiting_review:'Ожидает проверки плана',waiting_prompt:'Ожидает проверки промпта',blocked_prompt:'Промпт требует внимания',preparing:'Подготовка',submitted:'Отправлено',running:'Генерируется',saving:'Сохранение',reconciling:'Проверка',succeeded:'Готово',failed:'Ошибка',cancelled:'Отменено',paused:'Пауза',completed:'Завершено',completed_with_errors:'Есть ошибки',resource_degraded:'Не хватает ресурсов'};
const legacyStoryImportances=new Set(['','story','story_critical','standard','recurring','key','high','primary']);
const isStoryProp=prop=>!prop?.reference_context&&legacyStoryImportances.has(String(prop?.importance||'story').trim().toLowerCase());

const CAMERA_MODES = [
  {
    id: 'cinema',
    icon: 'cinema',
    name: 'Кино',
    hasNewBadge: false,
    description: 'Стандартный кино-цикл. Полный микс планов по событию кадра — общие, крупные, средние, через плечо. Соседние кадры не повторяют план.',
  },
  {
    id: 'portrait',
    icon: 'portrait',
    name: 'Портрет',
    hasNewBadge: false,
    description: 'Фокус на лицах и эмоциях. Средние крупные планы и кадры через плечо доминируют. Для диалогов, персонажных историй, драм. Образцы мест не нужны.',
  },
  {
    id: 'panorama',
    icon: 'panorama',
    name: 'Панорама',
    hasNewBadge: false,
    description: 'Масштаб и мир. Общие планы чередуются с диалогами, реакциями и деталями по действию и соседним кадрам. Ракурсы подчёркивают пространство; ручная композиция имеет приоритет.',
  },
  {
    id: 'dynamic',
    icon: 'bolt',
    name: 'Динамика',
    hasNewBadge: false,
    description: 'Энергия и быстрая смена. Все 7 типов кадров с драматичными ракурсами — голландский угол как акцент, нижний ракурс для мощи, нарастание к сверхкрупному. Экшн, клипы. Образцы мест не нужны.',
  }
];

CAMERA_MODES.push({id:'custom',name:'Своя',icon:'edit',description:'Задайте собственные планы и ракурсы камеры.'});

const CAMERA_PACINGS = [
  { id: 'slow', label: 'МЕДЛЕННЫЙ' },
  { id: 'steady', label: 'РОВНЫЙ' },
  { id: 'fast', label: 'БЫСТРЫЙ' }
];

const ASPECT_RATIO_OPTIONS = [
  { id: '16:9', label: '16:9' },
  { id: '21:9', label: 'КИНО' },
  { id: '9:16', label: '9:16' }
];

function el(tag,text,cls){const node=document.createElement(tag);if(cls)node.className=cls;if(text!==undefined){if(tag==='button')setIconLabel(node,String(text));else node.textContent=text;}return node;}
function button(text,handler,cls='',testid='',icon){const node=el('button',undefined,cls);setIconLabel(node,text,icon);node.type='button';if(testid)node.dataset.testid=testid;node.addEventListener('click',async()=>{node.disabled=true;try{await handler();}catch(error){showNotice(error.message,true);}finally{node.disabled=false;}});return node;}
// Script text and names may contain < or &: they are shown, never read as markup.
function escapeHtml(value){return String(value??'').replace(/[&<>"']/g,sign=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[sign]);}
function showNotice(text,isError=false){notice.textContent=text;notice.classList.toggle('error',isError);if(text)setTimeout(()=>{if(notice.textContent===text)notice.textContent='';},6000);}
function sectionLabel(text,extra){const h=el('div',undefined,'section-label');h.append(el('span',text));if(extra)h.append(extra);return h;}
function workspace(title,icon='✦'){const box=el('section',undefined,'workspace-section'),head=el('h2',undefined,'workspace-title');head.append(setIconLabel(el('i'),icon==='✦'?'▣':icon),document.createTextNode(title));box.append(head);return box;}
function isActiveGeneration(generation){return generation&&!['succeeded','failed','cancelled','resource_degraded'].includes(generation.state)&&!analysisReviewState(generation);}
function activeBatches(){return (project?.batches||[]).filter(batch=>['running','paused','waiting_review'].includes(batch.state));}
function batchControls(compact=false){const batches=activeBatches();if(!batches.length)return null;const actions=el('div',undefined,'inline-actions'+(compact?' compact-actions':''));for(const batch of batches){if(batch.state==='running'||batch.state==='waiting_review')actions.append(button('Пауза после текущего кадра',()=>action(`/batches/${batch.id}/pause`,{},'Очередь приостановлена после текущих кадров.'),'small-button',`pause-batch-${batch.id}`));else actions.append(button('Продолжить очередь',()=>action(`/batches/${batch.id}/resume`,{},'Очередь продолжена.'),'small-button',`resume-batch-${batch.id}`));actions.append(button('Отменить очередь',()=>action(`/batches/${batch.id}/cancel`,{},'Очередь отменена.'),'small-button',`cancel-batch-${batch.id}`));}return actions;}
function formatDuration(seconds){if(!Number.isFinite(seconds)||seconds<0)return'';const value=Math.round(seconds),minutes=Math.floor(value/60),rest=value%60;return minutes?`${minutes}:${String(rest).padStart(2,'0')}`:`${rest} сек`;}
function progressInfo(generation){if(currentSettings?.image_backend==='flow'&&generation?.purpose==='scene'&&generation?.state==='queued')return{percent:0,stage:flowBridgeStatus?.running?'Генерация в Google Flow':'Ожидает запуска в Google Flow',indeterminate:true};const fallback={queued:5,preparing:10,submitted:28,running:38,saving:96,reconciling:22,succeeded:100,failed:0,cancelled:0,resource_degraded:0};const progress=generation?.progress||{};const completed=Number(progress.analysis_completed_jobs),total=Number(progress.analysis_total_jobs);let timing='';const startedAt=progress.analysis_started_at;const elapsed=typeof startedAt==='number'&&Number.isFinite(startedAt)&&startedAt>0?Math.max(0,Date.now()/1000-startedAt):Number(progress.elapsed_seconds)||0;if(Number.isFinite(total)&&total>0){timing=`Обработано ${Math.min(completed,total)} из ${total} · прошло ${formatDuration(elapsed)}`;}else if(generation?.purpose==='analysis'&&elapsed>0){timing=`Прошло ${formatDuration(elapsed)}`;}const remaining=progress.estimated_remaining_seconds;if(typeof remaining==='number'&&Number.isFinite(remaining)&&remaining>=0)timing+=`${timing?' · ':''}осталось примерно ${formatDuration(remaining)}`;else if(generation?.purpose==='analysis'&&!['succeeded','failed','cancelled'].includes(generation?.state))timing+=`${timing?' · ':''}время до завершения уточняется`;return{percent:Math.max(0,Math.min(100,Number(progress.percent??fallback[generation?.state]??0))),stage:progress.stage||labels[generation?.state]||'Подготовка',timing,indeterminate:Boolean(progress.indeterminate)};}
function progressMeter(generation,compact=false){const info=progressInfo(generation),wrap=el('div',undefined,'progress-meter'+(compact?' compact':'')+(info.indeterminate?' indeterminate':''));wrap.style.margin=compact?'9px 0 3px':'10px 0';const copy=el('div',info.indeterminate?info.stage:`${info.stage} · ${info.percent}%`,'progress-copy');copy.style.cssText='color:#cbd1e0;font-size:12px;margin-bottom:4px';const track=el('div',undefined,'progress-track'),value=el('span');track.style.cssText='height:8px;overflow:hidden;border-radius:999px;background:#252b40;border:1px solid #343b52';value.style.cssText=`display:block;height:100%;min-width:5px;border-radius:inherit;background:linear-gradient(90deg,#6d3dd4,#af7bff);transition:width .5s ease;width:${info.indeterminate?45:info.percent}%`;if(info.indeterminate)value.style.opacity='.82';track.append(value);wrap.append(copy,track);if(info.timing){const timing=el('div',info.timing,'muted');timing.style.cssText='font-size:11px;margin-top:5px';wrap.append(timing);}return wrap;}
function renderOperationProgress(){const active=project?.generations.filter(isActiveGeneration)||[];if(!active.length)return;const latest=active[active.length-1],box=el('section',undefined,'operation-progress');box.dataset.testid='operation-progress';box.style.cssText='margin:0 0 16px;padding:15px 17px;border:1px solid #5b438d;border-radius:14px;background:linear-gradient(120deg,#17142b,#101522);box-shadow:0 8px 28px #0004';const info=progressInfo(latest),hint=el('small',info.indeterminate?'Ожидается ответ внешней модели.':'Процент меняется после фактически завершённого этапа или пакета.');hint.style.cssText='display:block;margin-top:7px;color:#929bb3;font-size:12px';box.append(el('strong',active.length>1?`В работе задач: ${active.length}`:'Выполняется действие'),progressMeter(latest),hint);main.append(box);}
function modal(title,headingClass=''){const body=document.querySelector('#editor-body');body.classList.remove('ff-setup');const heading=el('h2',title,headingClass);heading.id='editor-title';body.replaceChildren(heading);body.scrollTop=0;if(!dialog.open)dialog.showModal();return body;}
function field(label,value='',type='input'){const box=el('label'),input=el(type);box.append(el('span',label),input);input.value=value;return{box,input};}
function image(assetId,alt='Результат генерации'){const img=el('img');img.src='/api/assets/'+assetId;img.alt=alt;img.loading='lazy';return img;}
async function refreshSessionToken(){
  if(!sessionRefreshPromise){
    sessionRefreshPromise=fetch('/api/session').then(async response=>{
      if(!response.ok)throw Error('Не удалось восстановить сессию после перезапуска сервера.');
      const result=await response.json();
      if(!result.token)throw Error('Сервер не вернул новый токен сессии.');
      token=result.token;
    }).finally(()=>{sessionRefreshPromise=null;});
  }
  return sessionRefreshPromise;
}
async function api(path,data,method=data===undefined?'GET':'POST',retried=false){
  const binary=data instanceof Blob;
  const response=await fetch('/api'+path,{
    method,
    headers:data===undefined?{'X-Client':'mirage-page'}:{'Content-Type':binary?'application/octet-stream':'application/json','X-Session-Token':token,...(binary?{'X-File-Name':encodeURIComponent(data.name||'footage.mp4')}:{})},
    body:data===undefined?undefined:binary?data:JSON.stringify(data)
  });
  const text=await response.text();
  let result;
  try{
    result=JSON.parse(text);
  }catch(e){
    if(!response.ok){
      const error=Error('HTTP '+response.status+': Сервер недоступен или перезагружается');
      error.status=response.status;
      throw error;
    }
    throw Error('Некорректный ответ сервера');
  }
  if(!response.ok){
    const message=result.error||`HTTP ${response.status}`;
    // Server restarts rotate the in-memory session token. Recover it once so
    // an animation click does not force the user to reload the whole project.
    if(response.status===403&&!retried&&/недействительная сессия/i.test(message)){
      await refreshSessionToken();
      return api(path,data,method,true);
    }
    const error=Error(message);error.status=response.status;error.code=result.code;throw error;
  }
  return result;
}
function versionParts(value){return String(value||'').split('.').map(part=>Number.parseInt(part,10)||0);}
function bridgeOutdated(bridge){
  if(!bridge?.connected||!bridge.script_version||!bridge.latest_script_version)return false;
  const have=versionParts(bridge.script_version),want=versionParts(bridge.latest_script_version);
  for(let i=0;i<Math.max(have.length,want.length);i++){if((have[i]||0)!==(want[i]||0))return (have[i]||0)<(want[i]||0);}
  return false;
}
function syncBridgeUpdateButton(){
  const update=document.querySelector('#flow-bridge-update');
  if(!update)return;
  const hide=document.querySelector('#flow-bridge-update-hide');
  // The user may close the warning; it returns only for a newer bridge release.
  const dismissed=localStorage.getItem('ff-bridge-update-hidden')===flowBridgeStatus?.latest_script_version;
  const outdated=bridgeOutdated(flowBridgeStatus)&&!dismissed;
  update.hidden=!outdated;
  if(hide)hide.hidden=!outdated;
  // Tampermonkey updates the script file only; the open Flow tab keeps the old
  // code until it is reloaded, so after the click say that instead.
  if(outdated)update.textContent=update.dataset.opened===flowBridgeStatus.latest_script_version
    ?`↻ Обновите вкладку Flow (F5): там ещё мост ${flowBridgeStatus.script_version}`
    :`⬆ Обновить мост ${flowBridgeStatus.script_version} → ${flowBridgeStatus.latest_script_version}`;
}
function flowBridgeConnectionLabel(bridge,status=bridge.status){
  if(!bridge.connected)return '○ Мост не подключён. Откройте инструмент Flow.';
  if(bridge.bound_project_id&&bridge.bound_project_id!==current)return '● Flow делает другой проект. Этот можно поставить в очередь.';
  if(bridge.project_id!==current)return '● Мост открыт для другого проекта ФФ';
  const slots=bridge.image_concurrency||1;
  const reserve=bridge.account?` · ${bridge.account}`:'';
  return `● Flow${reserve} · кадров одновременно ${slots}${bridge.running?' · генерирует':''}${status?' · '+status:''}`;
}
const SHARED_FLOW_TOOL='https://flow.google.com/shared/tool/a990d820-a030-4623-b9d2-e6c76a754511';
const FLOW_TOOL_HINT='Добавьте инструмент в свой аккаунт, затем откройте его в своём проекте Google Flow.';
function openFlowBridge(){
  // Open synchronously so an asynchronous state read never triggers the popup blocker.
  const configured=currentSettings?.flow_project_url?.trim();
  window.open(configured?flowToolURL(configured).href:SHARED_FLOW_TOOL,'_blank','noopener');
  if(!configured)showNotice(FLOW_TOOL_HINT);
}
// Science/documentary formats and the two-layer foreground are paused: new
// projects use the standard storyboard and the choices are not shown.
const EXPERIMENTAL_FORMATS=false;
function draftVisualFormat(){return EXPERIMENTAL_FORMATS?getSavedItem('frameforge-visual-format','standard'):'standard';}
function flowToolURL(value){
  try{
    const url=new URL(value);
    if(url.protocol==='https:'&&!url.username&&!url.password&&
        (url.hostname==='flow.google.com'||(url.hostname==='labs.google'&&url.pathname.startsWith('/fx/'))))return url;
  }catch{}
  throw Error('Укажите действительную HTTPS-ссылку проекта Google Flow.');
}
// The shared MirageBridge page opened in a chosen Google account of this browser.
function sharedToolFor(index){return index?SHARED_FLOW_TOOL.replace('/shared/',`/u/${index}/shared/`):SHARED_FLOW_TOOL;}
function flowAccountNumber(link){return link?Number(link.match(/flow\.google\.com\/u\/(\d+)\//)?.[1]||0):null;}
// Main account first, then the others in the user's order.
function flowAccountLinks(){
  const extra=currentSettings?.flow_extra_project_urls||[],backup=currentSettings?.flow_backup_project_url?.trim();
  return [currentSettings?.flow_project_url?.trim()||'',...(backup||extra.length?[backup||'']:[]),...extra];
}
function openFlowAccount(role){
  const index=role==='primary'?0:role==='backup'?1:Number(role.replace('account',''))-1;
  const link=flowAccountLinks()[index];
  if(index>0&&link)window.open(flowToolURL(link).href,'_blank','noopener');else openFlowBridge();
}
// A window of its own keeps the tab visible: the browser slows hidden tabs down.
function openFlowWindow(link,index=0,count=1){
  const wide=screen.availWidth||1280,width=Math.max(720,Math.floor(wide/Math.max(2,count)));
  const left=(screen.availLeft||0)+Math.min(index*width,Math.max(0,wide-width)),height=Math.floor((screen.availHeight||800)*.8);
  const opened=window.open(flowToolURL(link).href,'_blank',`popup=1,width=${width},height=${height},left=${left},top=${(screen.availTop||0)+index*40}`);
  if(opened)opened.opener=null;
  return Boolean(opened);
}
function configureFlowBridges(){
  const body=modal('Мосты для аккаунтов Google Flow');
  const list=el('div');list.dataset.testid='flow-accounts-list';
  const rows=[],most=8;
  const label=index=>index===0?'Основной аккаунт':index===1?'Резервный аккаунт':`Аккаунт ${index+1}`;
  const redraw=()=>{
    rows.forEach((row,index)=>{
      row.box.firstChild.firstChild.textContent=label(index);
      row.remove.hidden=index===0;
    });
    more.hidden=rows.length>=most;
  };
  const addRow=value=>{
    const row=field(label(rows.length),value||''),line=el('div');
    row.input.placeholder='Ссылка на инструмент внутри проекта Flow этого аккаунта';row.input.dataset.testid='flow-account-link';
    const tools=el('div');tools.style.cssText='display:flex;gap:8px;margin:6px 0 14px';
    row.remove=button('Убрать',()=>{rows.splice(rows.indexOf(row),1);row.box.remove();redraw();},'small-button');
    tools.append(button('↗ Открыть',()=>window.open(flowToolURL(row.input.value.trim()).href,'_blank','noopener'),'small-button'),row.remove);
    line.append(row.box,tools);row.box=line;rows.push(row);list.append(line);redraw();
    return row;
  };
  const more=button('＋ Добавить аккаунт',()=>addRow('').input.focus(),'small-button','flow-account-add');
  const saved=flowAccountLinks();
  for(const link of saved.length>1?saved:[saved[0],''])addRow(link);
  const install=el('section'),numbers=el('div'),arrived=el('div'),asked=new Set();install.dataset.testid='flow-install';
  install.style.cssText='margin:0 0 18px';numbers.style.cssText='display:flex;flex-wrap:wrap;gap:8px;margin:10px 0';
  install.append(el('strong','Добавить MirageBridge в аккаунт Google'),
    el('p','Нажмите номер аккаунта, на открывшейся странице нажмите «Попробовать в проекте». Мираж увидит мост и сам допишет аккаунт в список. Если номер уже отмечен ✓, так ставится новая версия: ссылка в списке заменится. №1 — тот, с которого вы вошли в Chrome первым.','muted'),numbers,arrived);
  const drawNumbers=()=>{
    const listed=new Set(rows.map(row=>flowAccountNumber(row.input.value.trim())));
    numbers.replaceChildren(...Array.from({length:most},(_,index)=>{
      const item=button(`№${index+1}${listed.has(index)?' ✓':asked.has(index)?' …':''}`,()=>{
        asked.add(index);window.open(sharedToolFor(index),'_blank','noopener');drawNumbers();
      },'small-button');
      item.title=listed.has(index)?'Уже в списке. Нажмите, чтобы поставить новую версию MirageBridge':asked.has(index)?'Жду мост из этого аккаунта':`Открыть MirageBridge в аккаунте №${index+1}`;
      return item;
    }));
  };
  const adopt=async url=>{
    const number=flowAccountNumber(url),old=rows.find(row=>flowAccountNumber(row.input.value.trim())===number);
    const state=await api('/flow-link',{role:old?'renew':'add',url});
    Object.assign(currentSettings,{flow_project_url:state.primary,flow_backup_project_url:state.backup,flow_extra_project_urls:state.extra});
    asked.delete(number);
    (old||rows.find(row=>!row.input.value.trim())||addRow('')).input.value=url;
    drawNumbers();showNotice(`MirageBridge в аккаунте №${number+1} ${old?'обновлён':'подключён и добавлен в список'}.`);
  };
  const watch=async()=>{
    if(!install.isConnected||!dialog.open)return;
    try{
      const written=rows.map(row=>row.input.value),fresh=(await api('/flow-link')).found?.filter(url=>!written.includes(url))||[];
      const expected=fresh.find(url=>asked.has(flowAccountNumber(url)));
      if(expected)await adopt(expected);
      arrived.replaceChildren(...fresh.filter(url=>url!==expected).map(url=>{
        const line=el('p',`Найден мост в аккаунте №${flowAccountNumber(url)+1}. `);
        line.append(button('Добавить в список',()=>adopt(url).then(()=>line.remove()),'small-button'));return line;
      }));
    }catch(error){console.warn('Flow accounts:',error);}
    setTimeout(watch,2500);
  };
  const auto=el('input');auto.type='checkbox';auto.checked=currentSettings?.flow_auto_switch!==false;auto.dataset.testid='flow-auto-switch';
  const autoBox=el('label');autoBox.style.cssText='display:flex;align-items:center;gap:10px;margin:16px 0 10px';auto.style.cssText='width:18px;height:18px;min-height:0;flex:none;margin:0';autoBox.append(auto,el('span','Самому переходить на другой аккаунт, если этот перестал отдавать кадры'));
  const state=el('ul',undefined,'muted');state.style.cssText='margin:0 0 12px;padding-left:18px;line-height:1.6';state.dataset.testid='flow-accounts-state';
  const showState=async()=>{
    const accounts=(await api('/bridge/v1/status')).accounts||[];
    state.replaceChildren(...accounts.map(item=>el('li',item.name[0].toUpperCase()+item.name.slice(1)+': '+(
      !item.configured&&!item.open?'ссылка не указана':
      item.active?'работает сейчас':item.open?'вкладка открыта, готов подхватить':'вкладка закрыта, откроется сама при переходе')+
      (item.resting_seconds?` · отдыхает ещё ${Math.ceil(item.resting_seconds/60)} мин. (${item.reason||'не отдавал кадры'})`:'')+
      (item.video_resting_seconds?' · кредиты на видео закончились':''))));
  };
  showState().catch(()=>{});
  body.append(el('p','По одной строке на каждый аккаунт Google. Сколько проектов вести одновременно, выбирается в окне «Очередь проектов»: остальные аккаунты станут запасными.','muted'),install,list,more,autoBox,state,
    el('p','Переход срабатывает, когда у аккаунта закончился лимит или кредиты на видео либо Flow долго не отдаёт картинки. Недостающие кадры доделает другой аккаунт из списка. Если Google просит проверку на подозрительную активность, очередь ждёт вас: такую проверку Мираж не обходит.','muted'),
    button('Сохранить',async()=>{
      const [primary,...others]=rows.map(row=>row.input.value.trim());
      const links=[primary,...others.filter(Boolean)],seen=new Set();
      for(const link of links.filter(Boolean)){
        const url=flowToolURL(link),id=url.pathname.match(/\/project\/([^/]+)/)?.[1]||url.href;
        if(seen.has(id))throw Error('Два аккаунта указывают на один проект Flow. У каждого аккаунта должен быть свой.');
        seen.add(id);
      }
      currentSettings=await api('/settings',{flow_project_url:primary,flow_backup_project_url:links[1]||'',
        flow_extra_project_urls:links.slice(2),flow_auto_switch:auto.checked});
      dialog.close();render();
    },'primary'));
  drawNumbers();void watch();
}
let flowQueuePromise=null;
function flowQueue(){
  return flowQueuePromise??=import('./flow-queue.mjs?v=6').then(({createFlowQueue})=>{
    const queue=createFlowQueue({api,modal,dialog,showNotice,currentProject:()=>project,settings:()=>currentSettings,
      saveSettings:async changes=>{currentSettings=await api('/settings',changes);},configure:configureFlowBridges,
      openFlow:openFlowAccount,openWindow:openFlowWindow});
    queue.onChange(()=>{const line=document.querySelector('#flow-queue-line');if(line)line.textContent=queue.summary();});
    return queue;
  }).catch(error=>{flowQueuePromise=null;throw error;});
}
async function enqueueCurrentProject(){
  if(!project?.id)throw Error('Сначала откройте проект.');
  await (await flowQueue()).enqueue(project.id,project.title);
  await refreshFlowBridgeStatus();
}
async function refreshFlowBridgeStatus(){
  if(document.querySelector('#flow-queue-line'))void flowQueue().then(queue=>queue.load()).catch(()=>{});
  const previous=flowBridgeStatus;
  try{flowBridgeStatus=await api('/bridge/v1/status');}
  catch(error){flowBridgeStatus={connected:false,status:error.message};}
  const label=document.querySelector('#flow-bridge-status');
  if(label){
    const status=String(flowBridgeStatus.status||'').replace(/ФФ: Veo генерация кадра ([\w-]+) \(generating_veo\)\.\.\./g,(_,id)=>{const scene=project?.scenes.find(s=>s.id===id);return scene?`Генерируется ${animationModelName(scene.data.animation?.selected_engine)}: кадр ${scene.position}…`:'Генерируется видео…';});
    label.textContent=flowBridgeConnectionLabel(flowBridgeStatus,status);
  }
  syncBridgeUpdateButton();
  if(flowBridgeStatus?.connected&&flowBridgeStatus.project_id===project?.id&&project?.id===montageView?.projectId
      &&String(flowBridgeStatus.status||'').startsWith('Слои Flow готовы')
      &&(previous?.running||previous?.status!==flowBridgeStatus.status))void montageView.updateProject(project);
  updateAnimationCompletion();renderAnimationBudget();
}
// A huge project takes seconds to assemble; polling it back to back starved 2.5D rendering.
let autoRefreshAfter=0;
// A field that merely keeps the focus after a choice must not stop the page
// from showing new frames; an open list or unsaved text still does.
let touchedAt=0,focusedField=null,focusedValue='';
document.addEventListener('focusin',event=>{focusedField=event.target;focusedValue=event.target.value;});
for(const kind of ['pointerdown','keydown','input'])document.addEventListener(kind,()=>{touchedAt=Date.now();},true);
// A finished choice needs only a moment more.
document.addEventListener('change',()=>{touchedAt=Math.min(touchedAt,Date.now()-7000);},true);
function editingField(){
  const field=document.activeElement;
  if(!['INPUT','TEXTAREA','SELECT'].includes(field?.tagName))return false;
  if(Date.now()-touchedAt<10000)return true;
  const text=field.tagName==='TEXTAREA'||field.tagName==='INPUT'&&!['number','range','checkbox','radio','file'].includes(field.type);
  return text&&(field!==focusedField||field.value!==focusedValue);
}
async function refresh(force=false){
  if(!current||refreshing)return;
  refreshing=true;const pid=current,startedAt=Date.now();let readyAt=0;
  try{
    const next=await api('/projects/'+pid);readyAt=Date.now();
    if(current!==pid||olderProjectSnapshot(next,project))return;
    const editing=editingField()||Boolean(document.querySelector('.editorial-controls[open], .source-passport[open], .queue-recovery[open]'));
    const liveAnalysis=next.generations?.some(g=>g.purpose==='analysis'&&isActiveGeneration(g));
    const changed=force||liveAnalysis||JSON.stringify(next)!==JSON.stringify(project);
    if(changed){
      project=next;
      if(!selectedSubject||!project.characters.some(c=>c.id===selectedSubject))selectedSubject=referenceSubjects()[0]?.id||null;
      if(!selectedLocation||!project.locations?.some(l=>l.id===selectedLocation))selectedLocation=project.locations?.[0]?.id||null;
      if(!selectedProp||!project.props?.some(p=>p.id===selectedProp))selectedProp=project.props?.[0]?.id||null;
      deferredProjectRender=true;
    }
    if(deferredProjectRender&&(force||!editing)){deferredProjectRender=false;render();}
  }finally{refreshing=false;const shownAt=Date.now();autoRefreshAfter=shownAt+Math.max(2000,4*((readyAt||shownAt)-startedAt)+(readyAt?shownAt-readyAt:0));updateAnimationCompletion();}
}
async function action(path,data,message='Готово'){const result=await api(path,data);showNotice(message);await refresh(true);return result;}

function readFileAsBase64(file){
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}

function makeUploadButton(label, uploadEndpoint, successMessage='Изображение успешно загружено!', extra={}, className='small-button'){
  const fileInput = el('input', undefined, 'card-upload-input');
  fileInput.type = 'file';
  fileInput.accept = 'image/*';
  const btn = button(label, () => fileInput.click(), className);
  fileInput.addEventListener('change', async () => {
    if (!fileInput.files || !fileInput.files[0]) return;
    try {
      showNotice('⏳ Загрузка изображения...');
      const base64 = await readFileAsBase64(fileInput.files[0]);
      fileInput.value = '';
      await action(uploadEndpoint, { image: base64, ...extra }, successMessage);
    } catch (e) {
      showNotice(e.message, true);
    }
  });
  const wrap = el('span');
  wrap.append(fileInput, btn);
  return wrap;
}

function attachDragAndDrop(element, uploadEndpoint, successMessage='Изображение успешно загружено!', extra={}){
  element.addEventListener('dragover', (e) => {
    e.preventDefault();
    element.classList.add('drag-over');
  });
  element.addEventListener('dragleave', () => {
    element.classList.remove('drag-over');
  });
  element.addEventListener('drop', async (e) => {
    e.preventDefault();
    element.classList.remove('drag-over');
    const files = e.dataTransfer?.files;
    if (files && files.length && files[0].type.startsWith('image/')) {
      try {
        showNotice('⏳ Загрузка перетащенного изображения...');
        const base64 = await readFileAsBase64(files[0]);
        await action(uploadEndpoint, { image: base64, ...extra }, successMessage);
      } catch (err) {
        showNotice(err.message, true);
      }
    }
  });
}

async function refreshChannels(includeArchived=false){try{channelsList=await api('/channels'+(includeArchived?'?include_archived=true':''));}catch(e){channelsList=[];}return channelsList;}
async function listProjects(){const list=await api('/projects');projectSelect.replaceChildren();const empty=el('option','Открыть проект');empty.value='';projectSelect.append(empty);for(const item of list){const option=el('option',item.title);option.value=item.id;option.selected=item.id===current;projectSelect.append(option);}}
function resetDraft(){current=null;project=null;view='studio';selectedSubject=null;selectedLocation=null;selectedProp=null;selectedChannelId='';draftStory='';draftTitle='';draftTarget=12;draftTargetAuto=true;selectedPreset=getInitialPreset();selectedMode=getInitialMode();selectedCameraMode=getInitialCameraMode();selectedCameraCustom=getInitialCameraCustom();selectedCameraPacing='steady';selectedAspectRatio='16:9';projectSelect.value='';render();}

let voiceStudio=null,voiceProjectId=null;
function render(){
  rememberAnimationDisclosures();
  updateAnimationCompletion();
  renderAnimationBudget();
  document.querySelectorAll('.step').forEach(item=>{
    const active=item.dataset.view===view;
    item.classList.toggle('active',active);
    if(active)item.setAttribute('aria-current','step');else item.removeAttribute('aria-current');
  });
  if(view==='audio'&&project&&voiceProjectId===project.id)return;
  voiceStudio?.dispose();voiceStudio=null;voiceProjectId=null;
  if(view==='export'&&project&&montageProjectId===project.id){montageView?.updateProject(project);return;}
  montageRenderId++;montageView?.dispose();montageView=null;montageProjectId=null;
  const audio=view==='audio'&&Boolean(project);
  main.parentElement.classList.toggle('voice-layout',audio);
  if(!audio)renderControls();
  stopScenePreviews();main.replaceChildren();
  if(!project){renderWelcome();return;}
  if(audio){
    voiceProjectId=project.id;
    voiceStudio=mountVoiceStudio(main,{project,api,notice:showNotice,goMontage:()=>{view='export';render();}});
  }else if(view==='queue'){renderOperationProgress();renderQueue();}
  else if(view==='export')renderExport();
  else renderStudio();
}

const flowComposition=pid=>{
  const saved=pid&&project?.id===pid?project.flow_composition:null;
  if(!EXPERIMENTAL_FORMATS)return saved||'standard';
  return saved||(getSavedItem('frameforge-flow-composition:'+(pid||'draft'),'standard')==='foreground'?'foreground':'standard');
};
const draftLayerSource=()=>getSavedItem('frameforge-flow-layer-source','from_still')==='direct'?'direct':'from_still';
function renderControls(){controls.replaceChildren();const locked=Boolean(project);const textBackendLabel='DeepSeek Flash';
 const backendBox=el('section',undefined,'control-section');backendBox.append(sectionLabel('Движок генерации'));
 const switcher=el('div',undefined,'mode-grid');
 const backend=currentSettings?.image_backend||'flow';
 const btnFlow=button('',async()=>{currentSettings=await api('/settings',{image_backend:'flow'});showNotice('Выбран Google Flow');render();},'mode-card compact'+(backend==='flow'?' selected':''),'backend-flow');
 btnFlow.append(el('span','🌐'),el('strong','Google Flow'));
 switcher.append(btnFlow);
 backendBox.append(switcher);

  if (backend === 'flow') {
    const flowBtnWrap=el('div',undefined,'flow-panel');

    const flowModelLabel=el('label',undefined,'flow-model-picker');
    flowModelLabel.append(el('span','Модель генерации'));
    const flowModelSelect=el('select',undefined,'flow-model-select');
    flowModelSelect.id='flow-image-model';
    flowModelSelect.dataset.testid='flow-image-model';
    const flowModels=['🍌 Nano Banana 2 Lite','🍌 Nano Banana 2','🍌 Nano Banana Pro'];
    for(const model of flowModels){
      const option=el('option',model);
      option.value=model;
      option.selected=model===(currentSettings?.flow_image_model||'🍌 Nano Banana 2');
      flowModelSelect.append(option);
    }
    flowModelSelect.addEventListener('change',async()=>{
      const selected=flowModelSelect.value;
      currentSettings=await api('/settings',{image_backend:'flow',flow_image_model:selected});
      showNotice(`Для новых кадров в Flow выбрана модель: ${selected}.`);
    });
    flowModelLabel.append(flowModelSelect);
    // Pacing for accounts that Flow flags when many frames run at once.
    const pace=el('div','','flow-pace');
    const paceField=(label,input)=>{const box=el('label',undefined,'flow-pace-field');box.append(el('span',label),input);return box;};
    const concurrency=el('select',undefined,'flow-model-select');
    concurrency.dataset.testid='flow-image-concurrency';
    for(let n=1;n<=12;n++){const o=el('option',String(n));o.value=String(n);o.selected=n===(currentSettings?.flow_image_concurrency||12);concurrency.append(o);}
    const videos=el('select',undefined,'flow-model-select');
    videos.dataset.testid='flow-video-concurrency';
    videos.title='Сколько анимаций Flow делает сразу. Нужен инструмент MirageBridge 3.3 или новее; прежний делает по одной.';
    for(let n=1;n<=5;n++){const o=el('option',String(n));o.value=String(n);o.selected=n===(currentSettings?.flow_video_concurrency||5);videos.append(o);}
    videos.addEventListener('change',()=>api('/settings',{flow_video_concurrency:Number(videos.value)}).then(saved=>{
      currentSettings=saved;showNotice(`Flow: до ${videos.value} анимаций одновременно.`);
    }).catch(error=>showNotice(error.message,true)));
    const pause=el('input',undefined,'flow-pace-seconds');
    pause.type='number';pause.min='0';pause.max='3600';pause.step='5';
    pause.value=String(currentSettings?.flow_batch_pause_seconds||0);
    pause.dataset.testid='flow-batch-pause';
    const number=(value,max,step,testid)=>{const input=el('input',undefined,'flow-pace-seconds');input.type='number';input.min='0';input.max=String(max);input.step=String(step);input.value=String(value||0);input.dataset.testid=testid;return input;};
    const longEvery=number(currentSettings?.flow_long_pause_every,5000,10,'flow-long-pause-every');
    const longSeconds=number(currentSettings?.flow_long_pause_seconds,7200,30,'flow-long-pause-seconds');
    const clamp=(input,max)=>{const v=Math.max(0,Math.min(max,Math.round(Number(input.value)||0)));input.value=String(v);return v;};
    const savePace=async()=>{
      const seconds=clamp(pause,3600),every=clamp(longEvery,5000),rest=clamp(longSeconds,7200);
      currentSettings=await api('/settings',{flow_image_concurrency:Number(concurrency.value),flow_batch_pause_seconds:seconds,
        flow_long_pause_every:every,flow_long_pause_seconds:rest});
      const parts=[`по ${concurrency.value} кадров`];
      if(seconds)parts.push(`короткая пауза ${seconds} сек.`);
      if(every&&rest)parts.push(`после каждых ${every} кадров пауза ${Math.round(rest/60*10)/10} мин.`);
      showNotice('Flow: '+parts.join(', ')+(seconds||every&&rest?'':', без пауз')+'.');
    };
    concurrency.addEventListener('change',()=>savePace().catch(error=>showNotice(error.message,true)));
    for(const input of [pause,longEvery,longSeconds])input.addEventListener('change',()=>savePace().catch(error=>showNotice(error.message,true)));
    pace.append(paceField('Кадров одновременно',concurrency),paceField('Анимаций одновременно',videos),paceField('Короткая пауза, сек',pause),
      paceField('Длинная пауза после, кадров',longEvery),paceField('Длинная пауза, сек',longSeconds));
    pause.title='Ждать столько секунд после каждой пачки кадров. 0 — без паузы.';
    longEvery.title='Через сколько отправленных кадров делать длинную паузу. 0 — выключена.';
    longSeconds.title='Длительность длинной паузы в секундах, например 180 — это 3 минуты.';
    pace.title='Если Flow пишет о подозрительной активности, уменьшите число кадров и добавьте паузу.';

    const bridgeStatus=el('div','○ Проверка связи с Flow...','muted');
    bridgeStatus.id='flow-bridge-status';
    bridgeStatus.setAttribute('role','status');
    bridgeStatus.style.cssText='font-size:12px;line-height:1.45';
    if(flowBridgeStatus)bridgeStatus.textContent=flowBridgeConnectionLabel(flowBridgeStatus);
    const checkBridgeBtn=button('Проверить мост',async()=>{
      if(!current)throw Error('Сначала откройте проект ФФ.');
      await refreshFlowBridgeStatus();
      if(!flowBridgeStatus.connected)throw Error('Мост Flow не подключён. Откройте MirageBridge по кнопке ниже и нажмите «Проверить связь» в инструменте Flow.');
      showNotice('Проверяю и перепривязываю мост к выбранному проекту ФФ…');
      const command=await api('/bridge/v1/command',{action:'check',project_id:current});
      let attached=false;
      for(let attempt=0;attempt<30;attempt++){
        await new Promise(resolve=>setTimeout(resolve,500));
        await refreshFlowBridgeStatus();
        attached=flowBridgeStatus.connected&&flowBridgeStatus.project_id===current&&flowBridgeStatus.last_ack_command_id===command.command_id;
        if(attached)break;
      }
      showNotice(attached?'Мост проверен и подключён к выбранному проекту Mirage.':'Flow не подтвердил команду проверки. Откройте MirageBridge и нажмите «Проверить связь» в инструменте Flow.',!attached);
    },'small-button','flow-bridge-check','link');
    const openFlowBtn=button('↗ Открыть MirageBridge',openFlowBridge,'small-button','flow-bridge-open');
    const configureFlowBtn=button('Настроить аккаунты Flow',configureFlowBridges,'small-button','flow-bridge-configure','settings');
    const backupFlowURL=currentSettings?.flow_backup_project_url?.trim();
    const backupFlowBtn=backupFlowURL?button('↗ Открыть резервный мост',()=>{
      window.open(flowToolURL(backupFlowURL).href,'_blank','noopener');
    },'small-button','flow-bridge-backup'):null;
    const startFlowBtn=button('Запустить генерацию в Flow',async()=>{
      if(!current)throw Error('Сначала откройте проект ФФ.');
      const foregroundPairs=flowComposition(current)==='foreground';
      if(foregroundPairs&&montageView?.projectId===current)await montageView.prepareMaintenance();
      const portraits=flowPortraitPlan();
      if(portraits.ready.length||portraits.missing.length)return startAllScenes();
      await api('/bridge/v1/command',{action:'start',project_id:current,...(foregroundPairs?{foreground_pairs:true}:{})});
      showNotice(project?.flow_layer_source==='direct'?'Flow готовит чистый фон и передний слой каждой сцены.'
        :foregroundPairs?'Flow подготовит кадры, затем два изображения на сцену. Передний план будет плавно двигаться целиком.':'Команда отправлена в Flow. Генерация начинается в открытом инструменте.');
      await refreshFlowBridgeStatus();
    },'primary flow-start-button','flow-bridge-start','play');
    const pauseFlowBtn=button('Пауза после кадра',async()=>{
      if(!current)throw Error('Сначала откройте проект ФФ.');
      await api('/bridge/v1/command',{action:'pause',project_id:current});
      showNotice('Пауза запрошена: текущий кадр будет сохранён.');
    },'small-button','flow-bridge-pause','pause');
    const queueAddBtn=button('Поставить в очередь',enqueueCurrentProject,'small-button','flow-queue-enqueue');
    queueAddBtn.title='Кадры этого проекта начнут создаваться сами, когда аккаунт Flow освободится.';
    const queueOpenBtn=button('Очередь проектов',async()=>(await flowQueue()).open(),'small-button','flow-queue-open');
    const queueLine=el('div','','muted');queueLine.id='flow-queue-line';queueLine.setAttribute('role','status');
    const flowButtons=[queueOpenBtn,queueAddBtn,checkBridgeBtn,openFlowBtn,...(backupFlowBtn?[backupFlowBtn]:[]),startFlowBtn,pauseFlowBtn,configureFlowBtn];
    const flowActions=el('div',undefined,'flow-panel-actions');
    flowActions.append(...flowButtons);
    // Tampermonkey checks for updates on its own schedule; offer the new
    // bridge right away when the connected one is older than this server's.
    const bridgeUpdate=button('⬆ Обновить мост',()=>{
      window.open('/frameforge-flow-v1.user.js','_blank','noopener');
      bridgeUpdate.dataset.opened=flowBridgeStatus?.latest_script_version||'';
      syncBridgeUpdateButton();
      showNotice('В Tampermonkey нажмите «Обновить», затем обновите вкладку Flow (F5).');
    },'small-button','flow-bridge-update');
    bridgeUpdate.id='flow-bridge-update';bridgeUpdate.hidden=true;
    bridgeUpdate.classList.add('bridge-update-button');
    const bridgeUpdateHide=button('×',()=>{
      localStorage.setItem('ff-bridge-update-hidden',flowBridgeStatus?.latest_script_version||'');
      syncBridgeUpdateButton();
    },'small-button','flow-bridge-update-hide');
    bridgeUpdateHide.id='flow-bridge-update-hide';bridgeUpdateHide.hidden=true;
    bridgeUpdateHide.title='Скрыть: я уже обновил мост';bridgeUpdateHide.setAttribute('aria-label','Скрыть предупреждение об обновлении моста');
    bridgeUpdateHide.classList.add('bridge-update-hide');
    const bridgeUpdateRow=el('div');bridgeUpdateRow.className='bridge-update-row';
    bridgeUpdateRow.append(bridgeUpdate,bridgeUpdateHide);
    flowBtnWrap.append(flowModelLabel,pace,bridgeStatus,queueLine,bridgeUpdateRow,flowActions);
    syncBridgeUpdateButton();
    void refreshFlowBridgeStatus();
    // The Flow panel can be folded away; the choice is kept in this browser.
    const flowFold=el('details');flowFold.className='flow-fold';
    flowFold.open=localStorage.getItem('ff-flow-panel-folded')!=='1';
    const flowFoldTitle=el('summary','Настройки Google Flow');flowFoldTitle.dataset.testid='flow-panel-toggle';
    flowFold.addEventListener('toggle',()=>localStorage.setItem('ff-flow-panel-folded',flowFold.open?'0':'1'));
    flowFold.append(flowFoldTitle,flowBtnWrap);
    backendBox.append(flowFold);
  }
  controls.append(backendBox);
  if(project){const animationBox=el('section',undefined,'control-section');animationBox.append(renderAnimationModelPicker('sidebar'),el('small','Отметьте кадры и запустите анимацию в появившейся панели.','muted'));controls.append(animationBox);}

  const styleBox = el('section', undefined, 'control-section style-control-section');
  styleBox.append(sectionLabel('Выбрать стиль'));
  const activePresetId = locked ? presetForStyle(project.style).id : selectedPreset;
  const activePreset = STYLE_PRESETS.find(p => p.id === activePresetId) || STYLE_PRESETS[0];

  const styleSelect = el('select', undefined, 'style-dropdown-hidden');
  styleSelect.id = 'style-select';
  styleSelect.dataset.testid = 'style-select';
  styleSelect.style.display = 'none';
  styleSelect.disabled = locked;
  for (const preset of STYLE_PRESETS) {
    const opt = el('option', `${preset.name} (${preset.subtitle})`);
    opt.value = preset.id;
    opt.dataset.testid = `style-${preset.id}`;
    opt.selected = preset.id === activePresetId;
    styleSelect.append(opt);
  }
  styleSelect.addEventListener('change', () => {
    if (!locked) {
      selectedPreset = styleSelect.value;
      try {
        saveItem(STORAGE_KEYS.style, selectedPreset);
      } catch (e) {}
      render();
    }
  });

  const styleCard = createStyleSelectorCard({
    activePreset,
    locked,
    onOpen: (cardEl) => {
      openStyleGallery({
        activePresetId,
        presets: STYLE_PRESETS,
        triggerElement: cardEl,
        onSelect: (presetId) => {
          if (!locked) {
            selectedPreset = presetId;
            try {
              saveItem(STORAGE_KEYS.style, selectedPreset);
            } catch (e) {}
            styleSelect.value = presetId;
            render();
          }
        }
      });
    }
  });

  styleBox.append(styleCard, styleSelect);
  // Profiles made from the study of a channel in «Поиск ниш».
  if(!project){
    const profiles=channelsList.filter(item=>item.profile_type==='custom_story');
    if(profiles.length){
      const choice=selectOptions([['','Без профиля'],...profiles.map(item=>[item.id,item.name])],selectedChannelId,'channel-profile','Мой профиль');
      choice.style.width='100%';choice.onchange=()=>{selectedChannelId=choice.value;if(draftTargetAuto&&draftStory.trim())draftTarget=draftSceneCount(draftStory);render();};
      const mine=profiles.find(item=>item.id===selectedChannelId);styleCard.hidden=Boolean(mine);
      styleBox.append(el('label','Мой профиль'),choice);if(mine){
        styleBox.append(el('p','Стиль из профиля: '+(mine.active_version?.style_prompt??''),'mode-description'));
        const drop=button('Удалить профиль',async()=>{
          if(!drop.dataset.sure){drop.dataset.sure='1';drop.textContent='Точно удалить? Готовые проекты останутся';return;}
          try{await api('/channels/'+mine.id+'/archive',{});selectedChannelId='';await refreshChannels();showNotice('Профиль удалён.');render();}catch(error){showNotice(error.message,true);}
        },'small-button','remove-channel-profile');styleBox.append(drop);
      }
    }
  }
  controls.append(styleBox);
  const modeBox=el('section',undefined,'control-section');modeBox.append(sectionLabel('Режим'));const modes=el('div',undefined,'mode-grid insaga-mode-tabs');const activeMode=locked?(project.mode||'characters'):selectedMode;
  for(const mode of MODES){const card=button('',()=>{if(!locked){selectedMode=mode.id;saveItem(STORAGE_KEYS.mode,selectedMode);render();}},'mode-card'+(mode.id===activeMode?' selected':''),`mode-${mode.id}`);card.disabled=locked;card.setAttribute('aria-pressed',String(mode.id===activeMode));const icon=el('span',undefined,'mode-symbol');setIconLabel(icon,mode.icon);card.append(icon,el('strong',mode.name),el('small',mode.short));modes.append(card);}modeBox.append(modes,el('p',MODES.find(item=>item.id===activeMode).description,'mode-description'));controls.append(modeBox);
  const cameraBox=el('section',undefined,'control-section camera-settings');cameraBox.append(sectionLabel('Камера'));
  const cameraId=locked?(project.camera_mode||'cinema'):selectedCameraMode;
  const camera=CAMERA_MODES.find(x=>x.id===cameraId)||CAMERA_MODES[0];
  const preview=el('div',undefined,'camera-preview');
  preview.append(setIconLabel(el('strong'),camera.name,camera.icon),el('p',camera.description));cameraBox.append(preview);
  const cameraTabs=el('div',undefined,'camera-tabs');cameraTabs.setAttribute('role','radiogroup');cameraTabs.setAttribute('aria-label','Камера');
  for(const item of CAMERA_MODES){const choice=button('',()=>{if(!locked){selectedCameraMode=item.id;saveItem(STORAGE_KEYS.cameraMode,selectedCameraMode);render();}},'camera-tab'+(cameraId===item.id?' selected':''),`camera-${item.id}`);choice.disabled=locked;choice.setAttribute('role','radio');choice.setAttribute('aria-checked',String(cameraId===item.id));choice.append(mirageIcon(item.icon),el('span',item.name));cameraTabs.append(choice);}
  cameraBox.append(cameraTabs);if(cameraId==='custom'){const field=el('textarea');field.maxLength=1000;field.placeholder='Опишите планы и ракурсы камеры…';field.value=locked?(project.camera_custom||''):selectedCameraCustom;field.readOnly=locked;field.setAttribute('aria-label','Своя камера');field.addEventListener('input',()=>{selectedCameraCustom=field.value;if(!locked){saveItem(STORAGE_KEYS.cameraCustom,selectedCameraCustom);}});cameraBox.append(field);}controls.append(cameraBox);
  const visualFormat=project?.science_profile||project?.visual_format||draftVisualFormat();
  const illustrationLibrary=['science_atlas','documentary'].includes(visualFormat);
  if(illustrationLibrary){styleBox.hidden=true;modeBox.hidden=true;cameraBox.hidden=true;}
  const formatBox=el('section',undefined,'control-section');formatBox.append(sectionLabel('Визуальная подача'));
  const formatChoice=selectOptions([['standard','История · обычная раскадровка'],['science_atlas','Научпоп · иллюстрации и схемы'],['documentary','Документальное объяснение']],visualFormat,'visual-format','Визуальная подача');
  formatChoice.disabled=Boolean(project);formatChoice.style.width='100%';formatChoice.onchange=()=>{saveItem('frameforge-visual-format',formatChoice.value);render();};
  const formatHelp=visualFormat==='documentary'?'Разрезы, макеты и крупные планы по смыслу озвучки. Числа и подписи можно менять прямо в кадре.':visualFormat==='science_atlas'?'Flow создаёт библиотеку иллюстраций. Mirage собирает подписи, сравнения и схемы. Раскрытия, крупные планы, детали и схемы автоматически чередуются по смыслу сцен.':'Выберите подачу до разбора сценария.';
  formatBox.append(formatChoice,el('p',formatHelp,'mode-description'));controls.append(formatBox);
  // Hidden while experimental; a project already made in such a format keeps its panel.
  formatBox.hidden=!EXPERIMENTAL_FORMATS&&visualFormat==='standard';
  if(project?.visual_format==='science_atlas')formatBox.append(button('Пересобрать готовые сцены',async()=>{const r=await api(`/projects/${project.id}/science-atlas/assemble`,{});await refresh(true);showNotice(`Собрано: ${r.assembled}; ждут иллюстраций: ${r.waiting}.`);},'secondary','science-assemble'));
  const composition=el('section',undefined,'control-section');
  composition.append(sectionLabel('Движение в сценах'));
  const compositionChoice=selectOptions([['standard','Обычные кадры'],['foreground','Живой передний план · 2 слоя']],
    flowComposition(project?.id),'flow-composition','Движение в сценах');
  compositionChoice.style.width='100%';
  compositionChoice.disabled=Boolean(project?.flow_composition)||illustrationLibrary;
  if(illustrationLibrary)compositionChoice.value='standard';
  const layerOptions=el('div',undefined,'mode-description');
  const layerChoice=selectOptions([['from_still','Разделять готовый кадр'],['direct','Генерировать сразу слоями']],
    project?.flow_layer_source||draftLayerSource(),'flow-layer-source','Как получить два слоя');
  layerChoice.disabled=Boolean(project);
  layerChoice.style.width='100%';
  layerOptions.append(el('label','Как получить два слоя'),layerChoice);
  layerChoice.onchange=()=>{saveItem('frameforge-flow-layer-source',layerChoice.value);updateComposition();};
  const compositionHelp=el('p',undefined,'mode-description');
  const updateComposition=()=>{
    const timing=!project?'Выберите режим до разбора сценария. ':project.flow_composition?'Режим сохранён в проекте. ':'';
    const layered=compositionChoice.value==='foreground';
    layerOptions.hidden=!layered;
    compositionHelp.textContent=timing+(layered
      ?layerChoice.value==='direct'?'Flow создаёт чистый фон, затем передний слой. Mirage собирает их и двигает переднюю сцену целиком.'
      :'Flow готовит слои из кадра. Вся ближняя сцена движется, дальняя остаётся неподвижной.'
      :'Flow генерирует цельные изображения по раскадровке.');
  };
  compositionChoice.onchange=()=>{saveItem('frameforge-flow-composition:'+(project?.id||'draft'),compositionChoice.value);updateComposition();const launch=document.querySelector('[data-testid="generate-scenes"]');if(launch&&['▶ Сгенерировать все сцены во Flow','▶ Сгенерировать сцены с параллаксом'].includes(launch.textContent))launch.textContent=compositionChoice.value==='foreground'?'▶ Сгенерировать сцены с параллаксом':'▶ Сгенерировать все сцены во Flow';};
  updateComposition();composition.append(compositionChoice,layerOptions,compositionHelp);controls.append(composition);
  composition.hidden=!EXPERIMENTAL_FORMATS&&compositionChoice.value==='standard';

  if(project){
    const reviewBox=el('section',undefined,'control-section');
    reviewBox.append(sourceReviewPanel({project,api,button,notice:showNotice,refresh}));
    controls.append(reviewBox);
  }
  const catalogue=catalogControls({project,api,button,refresh,enabled:currentSettings?.source_contract_enabled});if(catalogue)controls.append(catalogue);
  const titleBox=el('section',undefined,'control-section');titleBox.append(sectionLabel('Название проекта'));const titleInput=el('input',undefined,'project-title-input');titleInput.type='text';titleInput.maxLength=100;titleInput.placeholder='По умолчанию — первая строка';titleInput.value=locked?(project.title||''):draftTitle;titleInput.readOnly=locked;titleInput.dataset.testid='project-title-input';titleInput.addEventListener('input',()=>{draftTitle=titleInput.value;});titleBox.append(titleInput);controls.append(titleBox);const storyBox=el('section',undefined,'control-section');storyBox.append(sectionLabel('Сценарий'));const textarea=el('textarea',undefined,'story-input');textarea.placeholder='Вставьте историю или сценарий…';textarea.maxLength=120000;textarea.value=locked?project.story:draftStory;textarea.readOnly=locked;textarea.dataset.testid='story-input';const counter=el('span',`${textarea.value.length.toLocaleString('ru-RU')} / 120 000`,'counter');if(!locked){const scriptFile=el('input');scriptFile.type='file';scriptFile.accept='.txt';scriptFile.setAttribute('aria-label','Загрузить сценарий TXT');scriptFile.onchange=async()=>{const file=scriptFile.files?.[0];if(!file)return;const text=await file.text();if(text.length>120000){showNotice('Сценарий должен быть не больше 120 000 символов.',true);return;}textarea.value=text;textarea.dispatchEvent(new Event('input'));};storyBox.append(scriptFile);}storyBox.append(textarea,counter);if(!locked&&setAside){const swap=button('↩ Вернуть мой прежний текст',swapDraft,'small-button story-import-button','return-draft');swap.title=setAside.story.slice(0,200);storyBox.append(swap);}if(!locked){const importButton=button('↑ Загрузить промпты',startPromptImport,'small-button','import-prompts');importButton.title='Создать проект из готовых промптов TXT или JSON';importButton.classList.add('story-import-button');storyBox.append(importButton);}controls.prepend(titleBox,storyBox,styleBox);
  const previousAnalysis=locked?[...project.generations].reverse().find(g=>g.purpose==='analysis'):null;
  const shownTarget=locked?(project.scenes.length||clampSceneCount(previousAnalysis?.snapshot?.target??draftTarget)):draftTarget;const countBox=el('section',undefined,'control-section');countBox.append(sectionLabel('Количество кадров'));const rangeWrap=el('div',undefined,'range-wrap'),head=el('div',undefined,'range-head'),numInput=el('input');numInput.type='number';numInput.min='1';numInput.max=String(MAX_SCENES);numInput.value=String(shownTarget);numInput.disabled=locked;numInput.setAttribute('aria-label','Количество кадров');numInput.dataset.testid='scene-count-number';head.append(el('span','Кадры (до '+MAX_SCENES+')'),numInput);const range=el('input');range.type='range';range.min='1';range.max=String(MAX_SCENES);range.value=String(shownTarget);range.disabled=locked;range.dataset.testid='scene-count';range.setAttribute('aria-label','Количество кадров, ползунок');const auto=button('Авто',()=>{draftTargetAuto=true;draftTarget=draftSceneCount(draftStory);range.value=String(draftTarget);numInput.value=String(draftTarget);updateFrameInfo();},'small-button','auto-scene-count');auto.disabled=locked;const recommendation=el('small',undefined,'muted'),metrics=el('div',undefined,'timing-copy');const updateFrameInfo=()=>{const story=locked?project.story:textarea.value;const timing=storyboardTiming(story,locked?shownTarget:draftTarget);counter.textContent=`${textarea.value.length.toLocaleString('ru-RU')} / 120 000`;recommendation.textContent=timing.sentences?`Предварительная оценка по тексту: ${locked?recommendedSceneCount(story):draftSceneCount(story)} кадров. Количество можно изменить перед разбором.`:'Раскадровка появится после добавления сценария.';metrics.textContent=`Длительность чтения: ${timing.duration.toFixed(1)} сек · Предложений/кадр ~${(timing.sentences/(locked?shownTarget:draftTarget)).toFixed(1)} · Секунд/кадр ~${(timing.duration/(locked?shownTarget:draftTarget)).toFixed(2)}. В тексте: ${timing.sentences} предложений · ${timing.words.toLocaleString('ru-RU')} слов.`;if(locked&&project.scenes.length){recommendation.textContent=`Разбор по тексту: ${project.scenes.length} кадров.`;metrics.textContent='Основа каждого кадра — его фрагмент сценария и подтверждённый контекст.';}if(locked&&project.analysis_metadata?.prompt_import){const imported=project.analysis_metadata.prompt_import;recommendation.textContent=`Кадры из TXT: ${project.scenes.length}.`;metrics.textContent=`План: ${imported.seconds_per_scene} сек/кадр · ${formatImportTime(imported.duration_seconds)}. Синхронизация с озвучкой — на монтаже.`;}numInput.value=String(locked?shownTarget:draftTarget);};textarea.addEventListener('input',()=>{draftStory=textarea.value;if(draftTargetAuto){draftTarget=draftSceneCount(draftStory);range.value=String(draftTarget);numInput.value=String(draftTarget);}updateFrameInfo();});range.addEventListener('input',()=>{draftTargetAuto=false;draftTarget=clampSceneCount(range.value);numInput.value=String(draftTarget);updateFrameInfo();});numInput.addEventListener('input',()=>{draftTargetAuto=false;const val=clampSceneCount(numInput.value);draftTarget=val;range.value=String(val);updateFrameInfo();});numInput.addEventListener('change',()=>{numInput.value=String(draftTarget);});rangeWrap.append(head,range,auto,recommendation,metrics);countBox.append(rangeWrap);controls.append(countBox);updateFrameInfo();
  if(!locked){
    controls.append(button(`Сгенерировать (${textBackendLabel})`,handleGenerateClick,'primary','generate-project'));
  }
  else if(!project.scenes.length&&!analysisActive()&&!project.generations.some(g=>g.purpose==='analysis'&&g.state==='waiting_review')){
    controls.append(button(`Повторить разбор (${textBackendLabel})`,()=>action(`/projects/${current}/analyse`,{target:shownTarget},'Разбор поставлен в очередь'),'primary','analyse-project'));
  }
  else if(analysisActive()){const generation=[...project.generations].reverse().find(g=>g.purpose==='analysis'&&isActiveGeneration(g));controls.append(progressMeter(generation));}
}
function imagePath(src,alt){const img=el('img');img.src=src;img.alt=alt;return img;}
function analysisActive(){return project?.generations.some(g=>g.purpose==='analysis'&&isActiveGeneration(g));}
async function handleGenerateClick(){await createAndAnalyse();}
async function createAndAnalyse(){if(!draftStory.trim())throw Error('Добавьте текст сценария.');const preset=STYLE_PRESETS.find(item=>item.id===selectedPreset);const composition=flowComposition(null);const created=await api('/projects',{title:draftTitle.trim().slice(0,100)||titleFromStory(draftStory),idea:'',story:draftStory,visual_format:draftVisualFormat(),style:selectedChannelId?'':preset.prompt,mode:selectedMode,camera_mode:selectedCameraMode,camera_pacing:selectedCameraPacing,camera_custom:selectedCameraCustom,aspect_ratio:selectedAspectRatio,flow_composition:composition,flow_layer_source:composition==='foreground'?draftLayerSource():'from_still',channel_profile_id:selectedChannelId||undefined});current=created.id;project=created;await api(`/projects/${current}/analyse`,{target:clampSceneCount(draftTarget)});await listProjects();await refresh(true);showNotice('Проект создан. Обработка выполняется в Mirage.');}

function renderWelcome(){
  const welcome=el('section',undefined,'mirage-welcome');
  const introduction=el('div',undefined,'mirage-introduction');
  const actions=el('div',undefined,'mirage-start-actions');
  const write=button('Добавить сценарий',()=>{
    const field=controls.querySelector('.story-input');
    field?.focus();
    field?.scrollIntoView({block:'nearest'});
  },'primary','start-story','edit');
  const importPrompts=button('Импортировать промпты TXT / JSON',startPromptImport,
    'secondary','import-prompts','upload');
  actions.append(write,importPrompts);
  introduction.append(el('h1','Создайте раскадровку'),
    el('p','Добавьте сценарий, чтобы Mirage разбил его на сцены. Когда кадры будут готовы, соберите ролик в «Монтаже».'),actions);
  welcome.append(introduction);
  main.append(welcome);
}
function renderHead(subtitle){
  const head=el('div',undefined,'main-head'),copy=el('div'),titleWrap=el('div');
  titleWrap.style.cssText='display:flex;align-items:center;gap:10px;flex-wrap:wrap;';
  titleWrap.append(el('h1',project.title));
  if(project.channel_profile){
    const ch=project.channel_profile;
    const badge=el('span',`Канал: ${ch.name} (v${ch.active_version_number})`,'channel-badge'+(ch.profile_type==='stickman'?' stickman':''));
    badge.dataset.testid='project-channel-badge';
    titleWrap.append(badge);
    if(ch.has_update){
      const updateBtn=button(`⚡ Обновить профиль (доступна v${ch.latest_version_number})`,()=>openChannelUpdateModal(project.id),'channel-update-badge','project-channel-update-btn');
      titleWrap.append(updateBtn);
    }
  }
  copy.append(titleWrap,el('div',subtitle,'muted'));
  const photos=project.real_photo_progress;
  if(photos?.running&&photos.total>0){
    // The Wikipedia photo search runs in the background after analysis.
    const box=el('div',undefined,'real-photo-progress');box.dataset.testid='real-photo-progress';
    const bar=el('progress');bar.max=photos.total;bar.value=photos.done;
    bar.setAttribute('aria-label','Поиск фото реальных людей');
    box.append(el('small',`Ищу фото реальных людей в Википедии: ${photos.done} из ${photos.total}${photos.name?' · '+photos.name:''}`),bar);
    copy.append(box);
  }
  head.append(copy);
  head.append(button('Удалить проект',()=>manageProjects('projects',project.id),'project-delete-link'));
  main.append(head);
}
// Эталоны (персонажи, локации, предметы) занимают много места; когда генерация
// кадров уже началась, секция по умолчанию свёрнута. Ручной выбор запоминается.
function foldCasting(from){
  const nodes=[...main.children].slice(from);
  if(!nodes.length)return;
  const key='frameforge-casting-fold:'+project.id,saved=getSavedItem(key,'');
  const started=(project.generations||[]).some(g=>g.purpose==='scene');
  const fold=el('details',undefined,'casting-fold');
  fold.open=saved?saved==='open':!started;
  const summary=el('summary','Эталоны: персонажи, локации, предметы'+(started?' · генерация идёт':''));
  summary.style.cssText='cursor:pointer;font-weight:600;padding:12px 4px;';
  fold.append(summary,...nodes);
  fold.addEventListener('toggle',()=>{if(fold.open!==!started||saved)saveItem(key,fold.open?'open':'closed');});
  main.insertBefore(fold,main.children[from]||null);
}
function renderStudio(){
  renderHead(`${project.scenes.length||'—'} кадров · ${MODES.find(item=>item.id===(project.mode||'characters'))?.name||'Персонажи'} · ${presetForStyle(project.style).name}`);
  if(project.scenes.length&&project.generations.some(g=>g.purpose==='analysis'&&isActiveGeneration(g)))renderAnalysisState();
  renderAnalysisCertificate();
  renderForgottenCitiesWorkspace();
  if(!project.scenes.length){renderAnalysisState();return;}
  renderCastDiff();
  const castingFrom=main.children.length;
  renderSubjects();
  renderLocations();
  renderProps();
  foldCasting(castingFrom);
  renderBatchActionBar();
  renderScenes();
}
function referenceJobs(kind,target){
  const jobs=(project.generations||[]).filter(g=>g.purpose===kind&&g[`${kind}_id`]===target.id&&g[`${kind}_revision`]===target.revision);
  return target.casting?jobs.filter(g=>target.casting.generation_ids.includes(g.id)):jobs.slice(-2);
}
async function pickReference(kind,target,assetId){
  if(target.casting)await api(`/${kind}s/${target.id}/select`,{asset_id:assetId,revision:target.revision});
  const key=`${kind}:${target.id}`,choices=picked.get(key)||{};
  choices[kind==='prop'?'item':'environment']=assetId;picked.set(key,choices);
  if(target.casting)target.casting.selected_asset_id=assetId;
  render();
}
function stagedObjectReferences(){
  return project.mode==='objects'&&project.visual_format!=='science_atlas'&&project.channel_profile?.profile_type!=='forgotten_cities';
}
async function startReferenceCasting(kind,target,promptAddon=''){
  if(referenceJobs(kind,target).some(isActiveGeneration))return;
  const pid=current;
  const staged=stagedObjectReferences();
  const flow=currentSettings?.image_backend==='flow'&&(staged||isForgottenCitiesProject());
  if(flow){
    const status=await api('/bridge/v1/status');
    if(!status.connected||!status.reference_casting||(staged&&!status.reference_batches))
      throw Error('Обновите userscript FrameForge Flow Bridge и перезагрузите вкладку Flow.');
    if(!staged&&(status.running||status.pending_command||status.active_image_requests))throw Error('Flow занят. Дождитесь завершения текущей очереди.');
    if(status.project_id!==pid)throw Error('Подключите мост к открытому проекту.');
  }
  if(pid!==current)return;
  const result=await api(`/${kind}s/${target.id}/cast`,{count:2,prompt_addendum:promptAddon.trim()});
  if(flow&&pid===current)await api('/bridge/v1/command',{
    action:'start',project_id:pid,generation_ids:result.generation_ids,...(staged?{reference_batch:true}:{})
  });
  if(pid===current)await refresh(true);
  showNotice(`«${target.name}»: два варианта эталона поставлены в очередь.`);
}
function referenceCastingReady(kind,target){
  const jobs=referenceJobs(kind,target);
  return !target.casting || (jobs.length>0&&jobs.length===target.casting.generation_ids.length&&jobs.every(g=>g.state==='succeeded'&&g.asset_id));
}
function referenceCastingButton(kind,target){
  const busy=referenceJobs(kind,target).some(isActiveGeneration);
  const create=button(busy?'Создаются 2 варианта…':'Создать 2 варианта',()=>startReferenceCasting(kind,target),'secondary',`regenerate-${kind}-${target.id}`);
  create.disabled=busy;
  return create;
}
function forgottenCitiesStatus(errors,referencesPending){
  const blockingErrors=[...new Map(errors.filter(item=>item.code!=='missing_required_reference')
    .map(item=>[item.message||item.code,item])).values()];
  const blocked=blockingErrors.length>0;
  const planBlocked=blockingErrors.some(item=>['invalid_narrative_sequence','unresolved_source_scene'].includes(item.code));
  return {blockingErrors,blocked,
    title:blocked?(planBlocked?'НУЖНО ИСПРАВИТЬ СМЫСЛОВОЙ ПЛАН':'ТРЕБУЕТСЯ ИСПРАВЛЕНИЕ'):
      referencesPending?'СЛЕДУЮЩИЙ ШАГ · закрепите базовые эталоны':'PASS · профиль готов к следующему этапу',
    tone:blocked?'#9f3f4b':referencesPending?'#9b7a35':'#287c59',
    background:blocked?'#421a2244':referencesPending?'#3e321a44':'#123d2d55'};
}
function renderForgottenCitiesWorkspace(){
  const meta=project?.analysis_metadata?.forgotten_cities;
  if(!meta)return;
  const box=workspace('Забытые города · профильный анализ','🏛');
  box.dataset.testid='forgotten-cities-workspace';
  const preflight=project?.preflight||meta.preflight||{};
  const preflightErrors=preflight.errors||[];
  const anchors=meta.anchors||[];
  const targetFor=(anchor)=>anchor.anchor_type==='artifact'
    ? (project.props||[]).find(item=>item.name===anchor.canonical_name)
    : (project.locations||[]).find(item=>item.name===anchor.canonical_name);
  const requiredAnchors=anchors.filter(anchor=>anchor.reference_required&&!targetFor(anchor)?.locked);
  const referencesPending=requiredAnchors.length>0;
  const {blockingErrors,blocked,title,tone:statusTone,background:statusBackground}=forgottenCitiesStatus(preflightErrors,referencesPending);
  // The analysis is implementation detail once setup is complete. Keep this
  // compact panel only while it offers a real action or reports a real fault.
  if(!anchors.length&&!blockingErrors.length)return;
  const status=el('div',undefined,blocked?'fc-status blocked':'fc-status pass');
  status.style.cssText=`padding:11px 13px;border-radius:10px;margin-bottom:14px;border:1px solid ${statusTone};background:${statusBackground};`;
  status.append(el('strong',title));
  if(blockingErrors.length){
    const list=el('ul');
    for(const item of blockingErrors.slice(0,8))list.append(el('li',item.message||item.code));
    status.append(list);
  }
  if(blocked&&referencesPending)status.append(el('div','Закрепление эталонов не исправит эти ошибки плана. Сначала исправьте описания сцен.','muted'));
  if(preflight.warnings?.length)status.append(el('div',`Предупреждений: ${preflight.warnings.length}`,'muted'));
  if(!referencesPending)status.append(button('Пересобрать анализ',async()=>{
    await action(`/projects/${current}/analyse`,{target:project.scenes.length||12,rebuild:true},'Пересборка запущена. Старый результат останется до успешного завершения нового разбора.');
  },'small-button'));
  box.append(status);

  if(!referencesPending&&!blocked)return;
  if(referencesPending)box.append(el('p','Создайте два варианта и закрепите выбранный эталон в блоках «Локации» и «Реквизит».','muted'));
  main.append(box);
}
function renderAnalysisCertificate(){
  const meta=project?.analysis_metadata||{};
  if(meta.analyzer_version==='deepseek'||meta.deepseek_usage||meta.diagnostics?.usage){
    const usage = meta.deepseek_usage || meta.diagnostics?.usage || {};
    const diag = meta.diagnostics || {};
    const scenesCount = project.scenes.length;
    const tokensIn = usage.tokens_in || 0;
    const tokensOut = usage.tokens_out || 0;
    const cost = usage.cost_usd != null ? `$${usage.cost_usd.toFixed(4)}` : '';
    const cacheHit = diag.result_cache_hit ? 'Кэш попадание' : (usage.prompt_cache_hit_tokens ? `Кэш промпта: ${usage.prompt_cache_hit_tokens} ток.` : '');
    const warnings = diag.warnings || [];

    const box=el('div',undefined,'analysis-certificate');
    box.style.cssText='margin:0 0 14px;padding:12px 16px;border-radius:10px;border:1px solid #2f855a;background:rgba(22,101,52,.14);display:flex;gap:14px;align-items:center;flex-wrap:wrap;';
    box.dataset.testid='analysis-certificate';
    box.append(
      el('strong','✓ Разбор DeepSeek Flash'),
      el('span',`${scenesCount} сцен · ${tokensIn} входных токенов · ${tokensOut} выходных${cost ? ' · ' + cost : ''}`,'muted')
    );
    if(cacheHit) box.append(el('span',`⚡ ${cacheHit}`,'muted'));
    if(warnings.length){const notes=el('details');notes.append(el('summary',`⚠️ Заметок: ${warnings.length}`,'warning-text'));for(const note of warnings)notes.append(el('p',note,'muted'));box.append(notes);}
    main.append(box);
    return;
  }
  if(meta.prompt_import){const p=meta.prompt_import,box=el('div',undefined,'analysis-certificate');box.dataset.testid='imported-prompts-info';box.append(el('strong','Готовые промпты из TXT'),el('p',`${project.scenes.length} кадров · ${p.seconds_per_scene} сек/кадр · план ${formatImportTime(p.duration_seconds)}. Промпты сохранены из файла. Синхронизация с озвучкой — на монтаже.`,'muted'));main.append(box);return;}
  const status=meta.two_layer_status;
  if(!status||status==='not_run')return;
  const certified=status==='certified'||status==='certified_degraded'||status==='adaptive_checked'||status==='adaptive_degraded';
  const box=el('div',undefined,'analysis-certificate');
  box.style.cssText=`margin:0 0 14px;padding:12px 16px;border-radius:10px;border:1px solid ${certified?'#2f855a':'#b45309'};background:${certified?'rgba(22,101,52,.14)':'rgba(180,83,9,.14)'};display:flex;gap:14px;align-items:center;flex-wrap:wrap;`;
  box.dataset.testid='analysis-certificate';
  box.append(
    el('strong',certified?'✓ Сюжет проверен автоматически':'Требуется повторная проверка'),
    el('span',`${meta.audited_events||0} событий · ${meta.audited_pronouns||0} местоимений · ${meta.qwen_audit_calls||0} вызовов Qwen`,'muted')
  );
  if(status==='certified_degraded')box.append(el('span','Groq был недоступен; итог полностью перепроверен локальной Qwen','muted'));
  if(status==='adaptive_degraded')box.append(el('span','Groq не прошёл сертификацию; Qwen выборочно проверила рискованные события, а весь сценарий прошёл структурные проверки','muted'));
  if(status==='adaptive_checked'){
    const recoveryCount=(meta.cloud_recovery_events||[]).length;
    box.append(el('span',recoveryCount
      ?`Groq разобрал сценарий по частям; Qwen дополнительно проверила ${recoveryCount} незавершённых событий`
      :'Groq проверил весь сюжет; Qwen выборочно проверила рискованные события','muted'));
  }
  main.append(box);
}
function renderAnalysisState(){
  const box=workspace('Подготовка проекта','◌');
  const generation=[...project.generations].reverse().find(g=>g.purpose==='analysis');
  if(!generation){
    box.append(el('p','Запустите разбор сценария слева.','muted'));
  } else {
    const stopped=analysisReviewState(generation);
    if(stopped){
      const explanation=el('p',stopped.text,'error');
      box.append(el('strong',stopped.title),explanation,el('p',stopped.help,'muted'));
      const projectId=project.id,jobId=stopped.jobId;
      main.append(box);
      api(`/projects/${projectId}/google-queue/recovery`).then(recovery=>{
        if(!box.isConnected||current!==projectId)return;
        const job=recovery.jobs.find(item=>item.id===jobId);
        if(!job){box.append(el('p','Состояние проверки изменилось. Обновите страницу.','muted'));return;}
        const state=analysisReviewState(generation,job);
        explanation.textContent=state.text;
        if(state.canRetry&&!recovery.paused)box.append(button('Повторить проверку',async()=>{
          if(current!==projectId)throw Error('Открыт другой проект.');
          await api(`/projects/${projectId}/google-queue/recovery`,{job_id:job.id,expected_state:job.state,action:'retry_check',note:'Повтор заключительной проверки после подтверждённого сбоя сервиса'});
          await refresh(true);
          showNotice('Продолжена только проверка сохранённого плана.');
        },'primary','plan-review-retry'));
        else box.append(el('p',recovery.paused?'Проверки проекта приостановлены.':job.retry_blocked_reason||'Повтор сейчас недоступен.','muted'));
      }).catch(()=>{if(box.isConnected)box.append(el('p','Не удалось прочитать причину остановки. Обновите страницу.','muted'));});
      return;
    }
    const line=el('div',undefined,'status-line');
    if(isActiveGeneration(generation))line.append(el('span',undefined,'pulse'));
    const backendUsed=generation.snapshot?.profile?.text_backend||'deepseek';
    const backendLabel=backendUsed==='deepseek'?'DeepSeek V4.1 Flash':(backendUsed==='nvidia'?'NVIDIA Nemotron':backendUsed==='hybrid'?'Гибрид':'Локальная модель Qwen');
    const scienceReview=generation.progress?.science_review;
    const localQwenError=generation.state==='failed'&&/Qwen3-VL|локальн[^ .]* Qwen/i.test(generation.error||'');
    line.append(el('strong',scienceReview?'Есть спорные сцены':`${labels[generation.state]||generation.state} (${localQwenError?'локальная Qwen':backendLabel})`));
    box.append(line);
    if(isActiveGeneration(generation))box.append(progressMeter(generation));
    if(scienceReview){
      if(Number.isInteger(scienceReview.accepted))box.append(el('p',`Принято и сохранено ${scienceReview.accepted} из ${scienceReview.total} сцен.`));
      const details=el('details'),list=el('ul');details.open=true;
      details.append(el('summary',`Замечания (${scienceReview.issues.length})`));
      for(const issue of scienceReview.issues){const row=el('li');row.append(el('strong',issue.n?`Сцена ${issue.n}`:'План иллюстраций'),el('p',issue.reason));if(issue.correction)row.append(el('p',issue.correction,'muted'));list.append(row);}
      details.append(list);box.append(details);
    }else if(generation.error){
      const failure=analysisError(generation.error);
      if(failure){
        box.append(el('p',failure.text,'error'),el('p',failure.help,'muted'));
        const details=el('details');details.append(el('summary','Подробности ошибки'),el('p',failure.details));box.append(details);
      }else box.append(el('p',generation.error,'error'));
    }
    if(generation.state==='failed'&&project.visual_format==='science_atlas'&&!project.scenes.length&&
       (scienceReview||localQwenError||/Научная постановка требует исправления|Восстановление остановлено|Папка данных FrameForge/i.test(generation.error||''))){
      box.append(button('Продолжить сохранённый план',()=>action(`/projects/${current}/analyse`,{target:draftTarget,science_resume:true},'Продолжение поставлено в очередь'),'primary'));
    }
  }
  main.append(box);
}

function referenceSubjects(){const ids=new Set(project.character_reference_ids||[]);return project.characters.filter(c=>ids.has(c.id));}
function renderSubjects(){
 if(project.visual_format==='science_atlas')return;
 const isIllustration=project.mode==='illustration',isObjects=project.mode==='objects';
 const box=workspace(`${isObjects?'Объекты и архитектура':'Персонажи'} · ${project.characters.length}`,isObjects?'◇':'♙');
 if(isIllustration){box.append(el('p','В этом режиме постоянные референсы не используются — каждая сцена иллюстрируется самостоятельно.','muted'));main.append(box);return;}
 const subjects=referenceSubjects(),ids=new Set(subjects.map(c=>c.id));
 const renderList=(items,parent)=>{const tabs=el('div',undefined,'subject-tabs subject-rows');for(const subject of items){const tab=button('',()=>{selectedSubject=subject.id;render();},'subject-pill'+(subject.id===selectedSubject?' selected':'')+(subject.locked?' locked':''),`subject-${subject.id}`),avatar=el('span',undefined,'subject-avatar');const preview=(subject.locked&&subject.references.portrait)||latestSubjectAsset(subject);if(preview)avatar.append(image(preview,subject.name));else avatar.textContent='＋';tab.append(avatar,el('span',subject.name));tabs.append(tab);}parent.append(tabs);};
 if(subjects.length)renderList(subjects,box);else box.append(el('p','В актуальных сценах нет участников для постоянных эталонов.','muted'));
 const other=project.characters.filter(c=>!ids.has(c.id));
 if(other.length){const registry=el('details'),summary=el('summary',`Справочный реестр: ${other.length}`);registry.append(summary,el('p','Эти записи не участвуют в автоматическом отборе эталонов. Здесь доступны сохранённые портреты и ручные операции.','muted'));renderList(other,registry);if(other.some(c=>c.id===selectedSubject))registry.open=true;box.append(registry);}
 const subject=project.characters.find(c=>c.id===selectedSubject)||subjects[0];
 if(subject)box.append(renderSubjectDetail(subject,isObjects));
 if(project.character_selection_issues?.length){
  const issues=el('details'),summary=el('summary',`Замечания к составу участников (${project.character_selection_issues.length})`);
  issues.append(summary);
  for(const issue of project.character_selection_issues)issues.append(el('p',issue.message,'error'));
  box.append(issues);
 }
 main.append(box);
}
function subjectPortraits(subject){
  return project.generations.filter(g=>g.character_id===subject.id&&g.character_revision===subject.revision&&!g.snapshot?.wardrobe_key);
}
function latestSubjectAsset(subject){return subjectPortraits(subject).reverse().find(g=>g.state==='succeeded'&&g.asset_id)?.asset_id;}
function subjectAge(subject){return subjectPortraits(subject).reverse().find(g=>g.snapshot?.age_constraint)?.snapshot.age_constraint?.label||null;}
async function regenerateCharacter(subject,promptAddendum=""){
 const flow=currentSettings?.image_backend==='flow';
 let queuedPortrait=false;
 if(flow){const status=await api('/bridge/v1/status');if(!status.connected||!status.character_casting)throw Error('Обновите FrameForge Flow Bridge до 0.1.76 и перезагрузите Flow.');if(status.project_id!==current)throw Error('Подключите мост к открытому проекту.');queuedPortrait=status.reference_batches&&!subject.locked;if(!queuedPortrait&&(status.running||status.pending_command||status.active_image_requests))throw Error('Мост завершает текущий запрос. Подождите его окончания.');}
 const result=await api(`/characters/${subject.id}/cast`,{count:1,prompt_addendum:promptAddendum.trim()});
 if(flow&&result.state==='queued')await api('/bridge/v1/command',{action:'start',project_id:current,generation_ids:result.generation_ids,...(queuedPortrait?{reference_batch:true}:{})});
 picked.delete(subject.id);await refresh(true);showNotice(result.reused?'Продолжаю задание портрета.':'Новый портрет поставлен в очередь.');
}
function subjectGender(subject){if(subject.visual_gender){const label=subject.visual_gender.label;return {boy:'мальчик',girl:'девочка',man:'мужчина',woman:'женщина'}[label]||label;}return subjectPortraits(subject).reverse().find(g=>g.snapshot?.gender_constraint)?.snapshot.gender_constraint?.label||null;}
const portraitPromptDrafts=new Map();

function referencePhoto(asset,caption){
  const preview=el('button',undefined,'reference-photo');
  preview.type='button';
  preview.setAttribute('aria-label',`Открыть на весь экран: ${caption}`);
  preview.append(image(asset,caption));
  preview.onclick=()=>openFullscreenViewer(asset,caption,preview);
  return preview;
}

function referenceVariant(asset,caption,label,selected,choose,testId,disabled=false){
  const card=el('article',undefined,'candidate'+(selected?' selected':''));
  card.append(referencePhoto(asset,caption));
  const footer=el('footer');
  const choice=button(selected?'✓ Выбран':'Выбрать',choose,'small-button',testId);
  choice.setAttribute('aria-pressed',String(selected));
  choice.disabled=disabled;
  footer.append(el('span',label),choice);
  card.append(footer);
  return card;
}

function renderSubjectDetail(subject,isObjects){
  const detail=el('div',undefined,'subject-detail');
  const age=subjectAge(subject),gender=subjectGender(subject);
  detail.append(el('h3',subject.name),el('p',subject.description,'muted'));
  if(age||gender)detail.append(el('p',`Проверить: ${gender||'персонаж'}${age?`, ${age}`:''}`,'age-hint'));
  const endpoint=`/characters/${subject.id}`;
  attachDragAndDrop(detail,endpoint+'/upload','Изображение загружено и зафиксировано.');
  // Ctrl+V over this card puts the copied picture into this character's portrait.
  detail.addEventListener('mouseenter',()=>{lastHoveredCard={type:'character',id:subject.id};});
  detail.addEventListener('mouseleave',()=>{if(lastHoveredCard?.type==='character'&&lastHoveredCard.id===subject.id)lastHoveredCard=null;});
  const active=project.generations.find(g=>g.character_id===subject.id&&isActiveGeneration(g));
  if(active)detail.append(progressMeter(active,true));

  const lockedAsset=subject.locked?subject.references?.portrait:null;
  // Without a fixed portrait nothing may match: an unfinished job has no picture either.
  const lockedGeneration=lockedAsset?project.generations.find(g=>g.asset_id===lockedAsset):null;
  const variants=project.generations.filter(g=>g.character_id===subject.id&&g.character_revision===subject.revision&&
    g.state==='succeeded'&&g.asset_id&&!g.snapshot?.wardrobe_key&&g.asset_id!==lockedAsset&&
    (!lockedGeneration||Date.parse(g.created_at)>Date.parse(lockedGeneration.created_at))).slice(-1);
  const choices=picked.get(subject.id)||{};
  if(!variants.some(g=>g.asset_id===choices.portrait))choices.portrait=variants[0]?.asset_id;
  picked.set(subject.id,choices);
  if(lockedAsset||variants.length){
    const grid=el('div',undefined,'candidate-grid');
    if(lockedAsset){
      const card=el('article',undefined,'candidate selected'),footer=el('footer');
      footer.append(el('span','Текущий эталон'),el('span','✓ Зафиксировано','success'));
      card.append(referencePhoto(lockedAsset,subject.name),footer);
      grid.append(card);
    }
    for(const [index,generation] of variants.entries()){
      const label=`Вариант ${index+1}`;
      if(lockedAsset){
        // With a fixed reference, one click replaces it: no hidden second step.
        const card=referenceVariant(generation.asset_id,`${subject.name}, ${label.toLowerCase()}`,label,false,
          ()=>lockCharacter(subject,{portrait:generation.asset_id},isObjects),`candidate-${subject.id}-${index}`);
        const choice=card.querySelector('button.small-button');
        if(choice){choice.textContent='Сделать эталоном';choice.classList.add('success-button');}
        grid.append(card);
        continue;
      }
      grid.append(referenceVariant(generation.asset_id,`${subject.name}, ${label.toLowerCase()}`,label,
        choices.portrait===generation.asset_id,()=>{choices.portrait=generation.asset_id;render();},
        `candidate-${subject.id}-${index}`));
    }
    detail.append(grid);
  }
  for(const g of variants){
    const review=g.snapshot?.portrait_review;
    if(review?.status==='unverified'&&review.reason)detail.append(el('p',review.reason,'muted'));
  }

  const controls=el('div',undefined,'reference-card-controls');
  const addition=field('Дополнение к промпту',portraitPromptDrafts.get(subject.id)||'','textarea');
  addition.box.className='reference-prompt-addition';
  addition.input.maxLength=800;
  addition.input.rows=2;
  addition.input.placeholder='Например, добавь очки или убери бороду';
  addition.input.dataset.testid=`portrait-prompt-addition-${subject.id}`;
  addition.input.oninput=()=>portraitPromptDrafts.set(subject.id,addition.input.value);
  controls.append(addition.box);
  const actions=el('div',undefined,'inline-actions reference-card-actions');
  if(variants.length||!subject.locked){
    const lock=button(isObjects?'Зафиксировать объект':'Зафиксировать персонажа',async()=>{
      if(!choices.portrait)throw Error('Выберите вариант или загрузите файл.');
      await lockCharacter(subject,choices,isObjects);
    },'success-button',`lock-${subject.id}`);
    lock.disabled=!choices.portrait;
    actions.append(lock);
  }else{
    actions.append(button('Сменить вариант',()=>action(endpoint+'/unlock',{},'Фиксация снята.'),
      'small-button',`unlock-character-${subject.id}`));
  }
  actions.append(button(lockedAsset||variants.length?'Перегенерировать':'Сгенерировать',
    ()=>regenerateCharacter(subject,addition.input.value),'secondary',`regenerate-${subject.id}`));
  actions.append(makeUploadButton('Загрузить свой вариант',endpoint+'/upload','Изображение загружено и зафиксировано.'));
  const realPhotos=el('div',undefined,'real-photo-picker');
  const realPeople=!isObjects&&currentSettings?.real_people_enabled!==false;
  if(realPeople)actions.append(button('Фото из Википедии',()=>showRealPhotos(subject,realPhotos),'secondary',`real-photos-${subject.id}`));
  if(realPeople&&subject.real_person){
    actions.append(button('Найти фото',()=>{
      const query=`${subject.real_person} фото`;
      window.open('https://www.google.com/search?tbm=isch&q='+encodeURIComponent(query),'_blank','noopener');
    },'secondary',`find-photo-${subject.id}`));
  }
  controls.append(actions,realPhotos);
  if(realPeople&&subject.real_person)controls.append(el('p',
    'Нашли фото? Скопируйте картинку (правой кнопкой → «Копировать изображение»), наведите мышь на эту карточку и нажмите Ctrl+V. Файл с диска можно перетащить сюда.',
    'muted paste-hint'));

  const options=el('details',undefined,'reference-card-options');
  options.append(el('summary','Базовый промпт и описание'));
  const original=el('pre');
  original.hidden=true;
  options.append(button('Показать базовый промпт',async()=>{
    const found=await api(endpoint+'/prompt');
    original.textContent=found.prompt;
    original.hidden=false;
  },'small-button'),original);
  if(!subject.locked)options.append(button('Изменить описание',()=>editCharacter(subject),
    'small-button',`edit-character-${subject.id}`));
  controls.append(options);
  detail.append(controls);
  return detail;
}

async function showRealPhotos(subject,box){
  box.replaceChildren(el('p','Ищу фото в Википедии…','muted'));
  const found=await api(`/characters/${subject.id}/real-photos`);
  box.replaceChildren();
  if(!found.candidates?.length){box.append(el('p',`В Википедии нет фото для «${found.query}». Если это реальный человек, загрузите его фото вручную.`,'muted'));return;}
  box.append(el('p',found.real_person?`Реальный человек: ${found.real_person}. Выберите его фото — оно станет эталоном лица.`:'Если это реальный человек, выберите его фото — оно станет эталоном лица.','muted'));
  const grid=el('div',undefined,'candidate-grid');
  for(const item of found.candidates){
    const card=el('article',undefined,'candidate'),img=el('img');
    img.src=item.thumb;img.alt=item.label;img.loading='lazy';img.referrerPolicy='no-referrer';
    img.style.cssText='width:100%;aspect-ratio:3/4;object-fit:cover;display:block;';
    const footer=el('footer');
    footer.append(el('span',[item.label,item.years].filter(Boolean).join(' · ')),
      button('Взять это фото',()=>action(`/characters/${subject.id}/real-photo`,{file:item.file,label:item.label},`${item.label}: фото из Википедии стало эталоном.`),'small-button',`real-photo-${subject.id}-${item.qid}`));
    card.append(img,footer);
    if(item.description)card.append(el('p',item.description,'muted'));
    grid.append(card);
  }
  box.append(grid);
}

function lockCharacter(subject,choices,isObjects){
 return action(`/characters/${subject.id}/lock`,{revision:subject.revision,references:choices,review:{one_person_confirmed:true}},'Референс зафиксирован');
}
function renderCastDiff(){
  const diff = project.cast_bible?.diff;
  if(!diff) return;
  const hasAdded = diff.added && diff.added.length > 0;
  const hasModified = diff.modified && diff.modified.length > 0;
  const hasRemoved = diff.removed && diff.removed.length > 0;
  if(!hasAdded && !hasModified && !hasRemoved) return;

  const box = workspace('Изменения в персонажах (Cast Bible Diff)', '⚖');
  const alertBox = el('div', undefined, 'diff-alert-box');
  alertBox.style.cssText = 'background:#1a2333;border:1px solid #3b82f6;border-radius:8px;padding:12px 16px;margin-bottom:16px;';
  alertBox.append(el('p', 'Обнаружены изменения персонажей после обновления текста сценария. Подтвердите или настройте сопоставление:', 'muted'));

  const list = el('div');
  list.style.cssText = 'display:flex;flex-direction:column;gap:10px;margin-top:10px;';

  if(hasAdded){
    for(const a of diff.added){
      const row = el('div');
      row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;background:#131b26;padding:8px 12px;border-radius:6px;';
      const info = el('div');
      info.append(el('strong', `+ Добавлен: ${a.name} `), el('span', `(${a.reason || 'новый персонаж'})`, 'muted'));
      row.append(info);
      const actions = el('div', undefined, 'inline-actions');
      actions.append(button('Принять', async () => {
        await api(`/projects/${current}/cast-diff/resolve`, {action: 'accept'});
        await refresh(true);
        showNotice(`Персонаж ${a.name} принят`);
      }, 'small-button'));
      row.append(actions);
      list.append(row);
    }
  }

  if(hasModified){
    for(const m of diff.modified){
      const row = el('div');
      row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;background:#131b26;padding:8px 12px;border-radius:6px;';
      const info = el('div');
      info.append(el('strong', `✎ Изменён: ${m.name} `), el('span', `(${(m.changes || []).join(', ')})`, 'muted'));
      row.append(info);
      const actions = el('div', undefined, 'inline-actions');
      actions.append(button('Принять', async () => {
        await api(`/projects/${current}/cast-diff/resolve`, {action: 'accept'});
        await refresh(true);
        showNotice(`Изменения для ${m.name} приняты`);
      }, 'small-button'));
      actions.append(button('Оставить прежним', async () => {
        await api(`/projects/${current}/cast-diff/resolve`, {action: 'keep_old', cast_id: m.cast_id});
        await refresh(true);
        showNotice(`Прежнее описание ${m.name} сохранено`);
      }, 'small-button'));
      row.append(actions);
      list.append(row);
    }
  }

  if(hasRemoved){
    for(const r of diff.removed){
      const row = el('div');
      row.style.cssText = 'display:flex;align-items:center;justify-content:space-between;background:#131b26;padding:8px 12px;border-radius:6px;';
      const info = el('div');
      info.append(el('strong', `✕ Не найден в новом тексте: ${r.name} `), el('span', `(${r.reason || 'требуется подтверждение удаления'})`, 'muted'));
      row.append(info);
      const actions = el('div', undefined, 'inline-actions');
      actions.append(button('Оставить персонажа', async () => {
        await api(`/projects/${current}/cast-diff/resolve`, {action: 'keep_old', cast_id: r.cast_id});
        await refresh(true);
        showNotice(`Персонаж ${r.name} сохранён`);
      }, 'small-button'));
      actions.append(button('Удалить', async () => {
        await api(`/projects/${current}/cast-diff/resolve`, {action: 'accept'});
        await refresh(true);
        showNotice(`Персонаж ${r.name} удалён`);
      }, 'small-button'));
      row.append(actions);
      list.append(row);
    }
  }

  alertBox.append(list);
  const foot = el('div');
  foot.style.cssText = 'margin-top:14px;display:flex;gap:10px;';
  foot.append(button('Принять все изменения', async () => {
    await api(`/projects/${current}/cast-diff/resolve`, {action: 'accept'});
    await refresh(true);
    showNotice('Все изменения Cast Bible приняты');
  }, 'primary'));
  alertBox.append(foot);
  box.append(alertBox);
  main.append(box);
}

function editCharacter(subject){
  const body=modal('Редактирование персонажа');
  const nameField=field('Имя персонажа',subject.name,'input');
  const description=field('Пол, возраст и внешность',subject.description,'textarea');
  body.append(nameField.box,el('p','Например: Woman, exactly 30 years old, brown hair, calm expression.','muted'),description.box,button('Сохранить',async()=>{
    await action(`/characters/${subject.id}/edit`,{revision:subject.revision,description:description.input.value,name:nameField.input.value},'Персонаж обновлён.');dialog.close();
  },'primary'));
}

function renderLocations(){
  if(project.mode==='illustration')return;
 const unused=new Set((project.analysis_metadata?.voice_editorial?.unused_locations||[]).map(item=>item.id));
 const locations=(project.locations||[]).filter(item=>!unused.has(item.id));if(!locations.length)return;
 const box=workspace('Локации','⌖');box.id='location-editor';
 const forgotten=project.analysis_metadata?.forgotten_cities;
 const anchors=new Map((forgotten?.anchors||[]).map(a=>[a.canonical_name,a]));
 const groups=forgotten?[
  ['Эталоны для кадров',locations.filter(l=>anchors.get(l.name)?.reference_required||l.locked&&l.references.environment)],
  ['Описания сооружений из сценария',locations.filter(l=>anchors.get(l.name)?.source_kind&&!anchors.get(l.name)?.reference_required&&!(l.locked&&l.references.environment))],
  ['Географические упоминания',locations.filter(l=>!anchors.get(l.name))],
  ['Другие описания мест',locations.filter(l=>anchors.has(l.name)&&!anchors.get(l.name)?.source_kind&&!anchors.get(l.name)?.reference_required&&!(l.locked&&l.references.environment))]
 ]:[['',locations]];
 if(forgotten)box.append(el('p','Эталоны прикрепляются только к подходящим сценам. Описания коридоров, залов и шахт уточняют кадр и не означают, что для каждого нужна отдельная картинка.','muted'));
 for(const [label,items] of groups){
  if(!items.length)continue;
  if(label)box.append(el('h3',`${label} · ${items.length}`));
  const tabs=el('div',undefined,'subject-tabs');
  for(const location of items){
   const tab=button('',()=>{selectedLocation=location.id;render();},'subject-pill'+(location.id===selectedLocation?' selected':'')+(location.locked?' locked':''),`location-${location.id}`);
   const avatar=el('span',undefined,'subject-avatar'),preview=location.references.environment||latestLocationAsset(location.id);
   if(preview)avatar.append(image(preview,location.name));else avatar.textContent='⌂';
   tab.append(avatar,el('span',location.name));tabs.append(tab);
  }
  box.append(tabs);
 }
 const location=locations.find(item=>item.id===selectedLocation)||locations.find(l=>anchors.get(l.name)?.reference_required)||locations[0];
 box.append(renderLocationDetail(location));main.append(box);
}
function latestLocationAsset(id){return [...project.generations].reverse().find(g=>g.location_id===id&&g.state==='succeeded'&&g.asset_id)?.asset_id;}
const resourcePromptDrafts=new Map();

function renderResourceReference(kind,target,{lockLabel,uploadNotice}){
  const detail=el('div',undefined,'subject-detail');
  const isProp=kind==='prop',endpoint=`/${kind}s/${target.id}`;
  const option=isProp?'item':'environment',key=`${kind}:${target.id}`;
  const lockedAsset=target.locked&&(isProp?target.references?.prop||target.references?.item:target.references?.environment);
  detail.append(el('h3',target.name),el('p',target.description,'muted'));
  attachDragAndDrop(detail,endpoint+'/upload',uploadNotice);
  const jobs=referenceJobs(kind,target);
  const active=jobs.find(isActiveGeneration);
  if(active)detail.append(progressMeter(active,true));
  const choices={...(picked.get(key)||{}),...(target.casting?{[option]:target.casting.selected_asset_id}:{})};
  picked.set(key,choices);
  const variants=jobs.filter(job=>job.state==='succeeded'&&job.asset_id);
  if(lockedAsset||variants.length){
    const grid=el('div',undefined,'candidate-grid');
    if(lockedAsset){
      const card=el('article',undefined,'candidate selected'),foot=el('footer');
      foot.append(el('span','Текущий эталон'),el('span','✓ Зафиксировано','success'));
      card.append(referencePhoto(lockedAsset,target.name),foot);
      grid.append(card);
    }else{
      for(const [index,job] of variants.entries()){
        const label=`Вариант ${index+1}`;
        grid.append(referenceVariant(job.asset_id,`${target.name}, ${label.toLowerCase()}`,label,
          choices[option]===job.asset_id,()=>pickReference(kind,target,job.asset_id),
          `${kind}-candidate-${target.id}-${index}`,!referenceCastingReady(kind,target)));
      }
    }
    detail.append(grid);
  }
  const controls=el('div',undefined,'reference-card-controls');
  const addition=field('Дополнение к промпту',resourcePromptDrafts.get(key)||'','textarea');
  addition.box.className='reference-prompt-addition';
  addition.input.maxLength=800;
  addition.input.rows=2;
  addition.input.placeholder=isProp?'Например, покажи резьбу крупнее':'Например, покажи фасад при утреннем свете';
  addition.input.oninput=()=>resourcePromptDrafts.set(key,addition.input.value);
  controls.append(addition.box);
  const actions=el('div',undefined,'inline-actions reference-card-actions');
  if(target.locked){
    actions.append(button('Сменить вариант',()=>action(endpoint+'/unlock',{},'Фиксация снята.'),
      'small-button',`unlock-${kind}-${target.id}`));
  }else{
    const lock=button(lockLabel,async()=>{
      if(!choices[option])throw Error('Сначала выберите вариант или загрузите свой.');
      await action(endpoint+'/lock',{revision:target.revision,references:{[option]:choices[option]}},'Эталон зафиксирован.');
    },'success-button',`lock-${kind}-${target.id}`);
    lock.disabled=!referenceCastingReady(kind,target)||!choices[option];
    actions.append(lock);
  }
  const create=button(active?'Создаются варианты…':lockedAsset||variants.length?'Перегенерировать':'Создать 2 варианта',
    async()=>{
      if(target.locked){
        if(!confirm('Снять фиксацию эталона и создать два новых варианта?'))return;
        if(currentSettings?.image_backend==='flow'){
          const bridge=await api('/bridge/v1/status');
          if(!bridge.connected||!bridge.reference_casting||stagedObjectReferences()&&!bridge.reference_batches)
            throw Error('Обновите и подключите FrameForge Flow Bridge.');
          if(!stagedObjectReferences()&&(bridge.running||bridge.pending_command||bridge.active_image_requests))throw Error('Flow занят.');
        }
        await api(endpoint+'/unlock',{});
      }
      await startReferenceCasting(kind,target,addition.input.value);
    },'secondary',`regenerate-${kind}-${target.id}`);
  create.disabled=Boolean(active);
  actions.append(create,makeUploadButton('Загрузить свой вариант',endpoint+'/upload',uploadNotice));
  controls.append(actions);

  const options=el('details',undefined,'reference-card-options');
  options.append(el('summary','Базовый промпт и описание'));
  const original=el('pre');
  original.hidden=true;
  options.append(button('Показать базовый промпт',async()=>{
    const found=await api(endpoint+'/prompt');
    original.textContent=found.prompt;
    original.hidden=false;
  },'small-button'),original);
  if(!target.locked)options.append(button('Изменить описание',()=>isProp?editProp(target):editLocation(target),
    'small-button',`edit-${kind}-${target.id}`));
  controls.append(options);
  detail.append(controls);
  return detail;
}

function renderLocationDetail(location){
  return renderResourceReference('location',location,{
    lockLabel:'Закрепить локацию', uploadNotice:'Локация загружена и зафиксирована.'
  });
}
function editLocation(location){const body=modal('Описание локации'),description=field('Постоянные детали: фасад, окна, двери, планировка',location.description,'textarea');body.append(description.box,button('Сохранить',async()=>{await action(`/locations/${location.id}/edit`,{revision:location.revision,description:description.input.value},'Описание локации обновлено. Создайте новые варианты.');dialog.close();},'primary'));}

function renderProps(){
  if(project.visual_format!=='science_atlas'&&['dynamic','illustration'].includes(project.mode))return;
  // Keep non-story records visible so the user can correct classification in
  // either direction. Only story props are sent to generation and references.
  const props=project.props||[];
  if(!props.length)return;
  const box=workspace(project.visual_format==='science_atlas'?'Библиотека иллюстраций':'Реквизит и классификация','🏺'),tabs=el('div',undefined,'subject-tabs');
  box.id='prop-editor';
  const contextProps=props.filter(prop=>!isStoryProp(prop));
  const contextTabs=el('div',undefined,'subject-tabs');
  for(const prop of props){
    const tab=button('',()=>{selectedProp=prop.id;render();},'subject-pill'+(prop.id===selectedProp?' selected':'')+(prop.locked?' locked':''),`prop-${prop.id}`);
    const avatar=el('span',undefined,'subject-avatar');
    const preview=isStoryProp(prop)&&(prop.references?.prop||prop.references?.item||latestPropAsset(prop.id));
    if(preview)avatar.append(image(preview,prop.name));
    else avatar.textContent='🏺';
    tab.append(avatar,el('span',prop.name));
    (isStoryProp(prop)?tabs:contextTabs).append(tab);
  }
  if(tabs.children.length)box.append(tabs);
  if(contextProps.length){
    const context=el('details');
    context.open=contextProps.some(prop=>prop.id===selectedProp);
    context.append(el('summary','Без отдельного эталона · '+contextProps.length),contextTabs);
    box.append(context);
  }
  const prop=props.find(item=>item.id===selectedProp)||props.find(isStoryProp);
  if(prop)box.append(renderPropDetail(prop));
  main.append(box);
}
function latestPropAsset(id){
  return [...project.generations].reverse().find(g=>g.prop_id===id&&g.state==='succeeded'&&g.asset_id)?.asset_id;
}
function renderPropDetail(prop){
  const detail=el('div',undefined,'subject-detail'),head=el('div',undefined,'detail-head'),copy=el('div');
  const catLabel=prop.category?`Категория: ${prop.category}`:'';
  const story=isStoryProp(prop);
  if(prop.reference_context){
    detail.append(el('h3',prop.name),el('p',prop.description,'muted'),
      el('p','Используется как контекст сцены. Отдельный эталон не требуется.','muted'));
    return detail;
  }
  if(story)return renderResourceReference('prop',prop,{
    lockLabel:'Закрепить эталон', uploadNotice:'Предмет загружен и зафиксирован.'
  });
  const importanceLabels={story:'важный для непрерывности',standard:'важный для непрерывности',recurring:'важный для непрерывности',key:'важный для непрерывности',high:'важный для непрерывности',primary:'важный для непрерывности',incidental:'одноразовый',wardrobe:'гардероб',set_dressing:'часть локации'};
  const continuityBadge=el('span',importanceLabels[prop.importance]||importanceLabels.story,'status-pill active-badge');
  continuityBadge.style.cssText='display:inline-block;margin-left:8px;font-size:11px;background:var(--dialog-control);color:var(--dialog-amber);padding:2px 8px;border-radius:10px;';
  const titleWrap=el('div');
  titleWrap.style.cssText='display:flex;align-items:center;';
  titleWrap.append(el('h3',prop.name), continuityBadge);
  copy.append(titleWrap,el('p',prop.description,'muted'));
  if(catLabel)copy.append(el('p',catLabel,'age-hint'));
  head.append(copy);
  if(!prop.locked)head.append(button('Изменить описание',()=>editProp(prop),'small-button',`edit-prop-${prop.id}`));
  detail.append(head,el('p','Этот предмет не участвует в очереди эталонов. Выберите классификацию «Сюжетный», чтобы использовать его в сценах.','muted'));
  return detail;
}
function editProp(prop){
  const body=modal('Свойства сюжетного реквизита'),description=field('Форма, цвет, материал, отличительные признаки',prop.description,'textarea');
  const impBox=el('div');
  impBox.style.cssText='margin-top:10px;margin-bottom:14px;';
  impBox.append(el('label','Важность реквизита:','field-label'));
  const impSel=el('select');
  impSel.style.cssText='display:block;width:100%;margin-top:4px;padding:6px 8px;background:var(--dialog-control);border:1px solid var(--dialog-line);border-radius:6px;color:var(--dialog-text);font-size:12px;';
  const options=[
    {val:'story', label:'Сюжетный (story) — постоянный реквизит с референсом'},
    {val:'incidental', label:'Одноразовый (incidental) — текст сцены без референса'},
    {val:'wardrobe', label:'Гардероб (wardrobe) — элемент одежды персонажа'},
    {val:'set_dressing', label:'Декор / Мебель (set_dressing) — часть локации'}
  ];
  for(const opt of options){
    const o=el('option',opt.label);
    o.value=opt.val;
    o.selected=(prop.importance||'story')===opt.val;
    impSel.append(o);
  }
  impBox.append(impSel);
  body.append(description.box,impBox,button('Сохранить',async()=>{
    await action(`/props/${prop.id}/edit`,{revision:prop.revision,description:description.input.value,importance:impSel.value},'Реквизит обновлен.');dialog.close();
  },'primary'));
}

function getCandidateReferenceAsset(kind, item){
  if(!item) return null;
  if(kind === 'character'){
    if(item.locked&&item.references?.portrait)return item.references.portrait;
    const selected=picked.get(item.id)?.portrait;
    if(selected&&subjectPortraits(item).some(g=>g.asset_id===selected&&g.state==='succeeded'))return selected;
    return latestSubjectAsset(item);
  }
  if(kind === 'location'){
    return picked.get('location:'+item.id)?.environment || (item.references?.environment) || (item.casting ? item.casting.selected_asset_id : null) || referenceJobs('location', item).filter(g=>g.state==='succeeded'&&g.asset_id)[0]?.asset_id;
  }
  if(kind === 'prop'){
    return picked.get('prop:'+item.id)?.item || (item.references?.item || item.references?.prop) || (item.casting ? item.casting.selected_asset_id : null) || referenceJobs('prop', item).filter(g=>g.state==='succeeded'&&g.asset_id)[0]?.asset_id;
  }
  return null;
}

function unconfirmedReadyReferences(){
  if(!project) return [];
  const result = [];
  const subjects = referenceSubjects();
  for(const c of subjects){
    if(!c.locked){
      const asset = getCandidateReferenceAsset('character', c);
      if(asset) result.push({kind: 'character', item: c, asset});
    }
  }
  for(const l of (project.locations||[])){
    if(!l.locked){
      const asset = getCandidateReferenceAsset('location', l);
      if(asset) result.push({kind: 'location', item: l, asset});
    }
  }
  for(const p of (project.props||[])){
    if(!p.locked){
      const asset = getCandidateReferenceAsset('prop', p);
      if(asset) result.push({kind: 'prop', item: p, asset});
    }
  }
  return result;
}

async function autoAcceptReadyReferences(){
  if(!current || !project) return;
  try {
    const res = await api(`/projects/${current}/accept-references`, {});
    if(res?.total_accepted){
      showNotice(`Автопринятие: эталоны зафиксированы (${res.total_accepted})`);
      await refresh(true);
      return res;
    }
  } catch (err) {
    console.warn('Backend accept-references error, falling back:', err);
  }

  const ready = unconfirmedReadyReferences();
  if(!ready.length) return;
  for(const ref of ready){
    try {
      if(ref.kind === 'character'){
        await api(`/characters/${ref.item.id}/lock`, {
          revision: ref.item.revision,
          references: {portrait: ref.asset},
          review: {one_person_confirmed: true}
        });
      } else if(ref.kind === 'location'){
        await api(`/locations/${ref.item.id}/lock`, {
          revision: ref.item.revision,
          references: {environment: ref.asset}
        });
      } else if(ref.kind === 'prop'){
        await api(`/props/${ref.item.id}/lock`, {
          revision: ref.item.revision,
          references: {item: ref.asset, prop: ref.asset}
        });
      }
    } catch (e) {
      console.warn(`Failed to auto-lock ${ref.kind} ${ref.item.name}:`, e);
    }
  }
  showNotice(`Автопринятие: эталоны зафиксированы (${ready.length})`);
  await refresh(true);
}

function sceneBatchBlockReason({allowMissingReferences=false}={}){
  const errors=project.preflight?.errors||[];
  const analysisErrors=[...new Map(errors.filter(item=>item.code!=='missing_required_reference').map(item=>[item.message||item.code,item])).values()];
  if(project.preflight?.ok===false&&analysisErrors.length)
    return 'Генерация заблокирована: '+analysisErrors.slice(0,3).map(item=>item.message||item.code).join('; ');

  if(allowMissingReferences)return null;
  const resources=project.reference_requirements||[];
  const missing=[];

  for(const req of resources){
    if(req.ready) continue;
    let hasCandidate = false;
    let isActive = false;
    if(req.kind === 'character'){
      const c = project.characters?.find(x=>x.id===req.id);
      if(c){
        hasCandidate = Boolean(getCandidateReferenceAsset('character', c));
        isActive = project.generations?.some(g=>g.character_id===c.id && isActiveGeneration(g));
      }
    } else if(req.kind === 'location'){
      const l = project.locations?.find(x=>x.id===req.id);
      if(l){
        hasCandidate = Boolean(getCandidateReferenceAsset('location', l));
        isActive = project.generations?.some(g=>g.location_id===l.id && isActiveGeneration(g));
      }
    } else if(req.kind === 'prop'){
      const p = project.props?.find(x=>x.id===req.id);
      if(p){
        hasCandidate = Boolean(getCandidateReferenceAsset('prop', p));
        isActive = project.generations?.some(g=>g.prop_id===p.id && isActiveGeneration(g));
      }
    }

    if(isActive){
      return `Идёт создание эталона «${req.name}». Дождитесь завершения генерации.`;
    }
    if(!hasCandidate){
      missing.push(req.name);
    }
  }

  for(const err of errors){
    if(err.code === 'missing_required_reference' && err.details?.anchor_name){
      const anchorName = err.details.anchor_name;
      const c = project.characters?.find(x=>x.name===anchorName || x.canonical_name===anchorName);
      const l = project.locations?.find(x=>x.name===anchorName);
      const p = project.props?.find(x=>x.name===anchorName);
      const hasCandidate = (c && getCandidateReferenceAsset('character', c)) ||
                           (l && getCandidateReferenceAsset('location', l)) ||
                           (p && getCandidateReferenceAsset('prop', p));
      if(!hasCandidate && !missing.includes(anchorName)){
        missing.push(anchorName);
      }
    }
  }

  if(missing.length)
    return 'Сначала сгенерируйте или загрузите эталоны для: '+missing.map(name=>`«${name}»`).join(', ');

  if(project.preflight?.ok===false)
    return errors.map(item=>item.message||item.code).join('; ')||'Проект не прошёл проверку перед генерацией.';

  return '';
}

let sceneBatchStarting=false;

// Mirrors imagegen/place_refs.py: the bridge draws these places before the frames.
function placesToDraw(){
  if(project.mode!=='dynamic'||['portrait','dynamic'].includes(project.camera_mode))return [];
  const names=new Map((project.locations||[]).map(l=>[l.name,l])),ids=new Map((project.locations||[]).map(l=>[l.id,l])),rows=new Map();
  for(const scene of project.scenes||[]){
    const place=names.get(scene.data?.location_ref)||ids.get(scene.data?.location_id);if(!place)continue;
    const row=rows.get(place)||{total:0,waiting:false};row.total++;row.waiting=row.waiting||!scene.active_generation_id;rows.set(place,row);
  }
  return [...rows].filter(([,row])=>row.total>=3).sort((a,b)=>b[1].total-a[1].total).slice(0,12)
    .filter(([place,row])=>row.waiting&&!place.locked).map(([place])=>place);
}
function flowPortraitPlan(){
  const missing=[],ready=[];
  if(project.mode==='objects'||project.channel_profile?.profile_type==='forgotten_cities')return {missing,ready};
  for(const subject of referenceSubjects()){
    const saved=subject.references?.portrait;
    if(subject.locked&&saved)continue;
    const variants=(project.generations||[]).filter(g=>
      g.character_id===subject.id&&g.character_revision===subject.revision&&
      g.state==='succeeded'&&g.asset_id&&!g.snapshot?.wardrobe_key);
    const selected=picked.get(subject.id)?.portrait;
    const asset=variants.find(g=>g.asset_id===selected)?.asset_id||variants.at(-1)?.asset_id||saved;
    if(asset)ready.push({subject,asset});
    else missing.push(subject);
  }
  return {missing,ready};
}

function objectReferencePreparation(){
  const resources={character:project.characters||[],location:project.locations||[],prop:project.props||[]};
  const missing=[], review=[];
  for(const req of project.flow_reference_requirements||[]){
    if(req.ready)continue;
    const target=resources[req.kind]?.find(item=>item.id===req.id);
    if(!target)continue;
    const jobs=req.kind==='character'
      ? (project.generations||[]).filter(g=>g.character_id===req.id&&g.character_revision===target.revision&&g.purpose==='casting')
      : referenceJobs(req.kind,target);
    const active=jobs.filter(isActiveGeneration);
    const variants=jobs.filter(g=>g.state==='succeeded'&&g.asset_id&&!g.snapshot?.wardrobe_key);
    const portrait=req.kind==='character';
    const key=portrait?'portrait':req.kind==='location'?'environment':'item';
    const choice=picked.get(portrait?req.id:`${req.kind}:${req.id}`)?.[key];
    // A portrait regeneration replaces the single variant shown on its card.
    // Location and prop variants retain their order within the current casting.
    const candidate=variants.find(g=>g.asset_id===choice)||(portrait?variants.at(-1):variants[0]);
    const asset=candidate?.asset_id||target.references?.[key]||(req.kind==='prop'?target.references?.prop:null);
    if(asset&&!active.length&&(portrait||referenceCastingReady(req.kind,target)))
      review.push({...req,target,key,asset});
    else missing.push({...req,target,active});
  }
  return {missing,review};
}

async function prepareObjectReferences(pid,bridge,sameProject){
  const {missing}=objectReferencePreparation();
  if(!missing.length)return false;
  if(!bridge.reference_batches)throw Error('Обновите FrameForge Flow Bridge до 0.1.121 и перезагрузите вкладку Flow.');
  const ids=new Set();
  for(const req of missing){
    sameProject();
    if(req.active.length){
      for(const job of req.active)if(job.state==='queued')ids.add(job.id);
      continue;
    }
    const result=await api(`/${req.kind}s/${req.id}/cast`,{count:req.kind==='character'?1:2});
    for(const id of result.generation_ids||[])ids.add(id);
  }
  sameProject();
  if(ids.size){
    const command=await api('/bridge/v1/command',{action:'start',project_id:pid,
      generation_ids:[...ids],reference_batch:true});
    const status=await waitForFlowSceneCommand(pid,command.command_id);
    if(!status.running&&status.status)showNotice(status.status);
    else showNotice('Flow начал создавать эталоны. Когда они будут готовы, нажмите эту кнопку снова для запуска сцен.');
  }else{
    showNotice('Эталоны ещё создаются. Дождитесь результатов и нажмите эту кнопку снова.');
  }
  return true;
}

async function lockObjectReferencesForFlow(pid,sameProject){
  const {review}=objectReferencePreparation();
  if(!review.length)return;
  try {
    for(const {kind,id,target,key,asset,name} of review){
      sameProject();
      const path=`/${kind}s/${id}`;
      const revision=target.revision;
      try {
        const selected=kind!=='character'&&target.casting
          ? (await api(path+'/select',{revision,use_default:true})).selected_asset_id : asset;
        sameProject();
        await api(path+'/lock',{revision,references:{[key]:selected},
          ...(kind==='character'?{only_if_unlocked:true}:{})});
      } catch(error){
        throw Error(`Не удалось закрепить «${name}»: ${error.message}`);
      }
    }
  } finally {
    if(current===pid)await refresh(true);
  }
  sameProject();
  const remaining=(project.flow_reference_requirements||[]).filter(req=>!req.ready);
  if(remaining.length)throw Error('Остались эталоны для закрепления: '+remaining.map(req=>req.name).join(', '));
}

async function waitForFlowSceneCommand(pid,commandId){
  let last=null;
  for(let attempt=0;attempt<30;attempt++){
    await new Promise(resolve=>setTimeout(resolve,500));
    if(current!==pid)throw Error('Открытый проект изменился. Проверьте запуск в Flow.');
    last=await api('/bridge/v1/status');
    flowBridgeStatus=last;
    if(last.connected&&last.project_id===pid&&last.last_ack_command_id===commandId)return last;
  }
  throw Error('Flow пока не подтвердил команду. Откройте вкладку MirageBridge и проверьте её состояние.');
}

async function startAllScenes(){
  if(sceneBatchStarting)return;
  const pid=current,isFlow=currentSettings?.image_backend==='flow';
  if(!pid||!project?.scenes?.length)throw Error('Сначала откройте проект с кадрами.');
  if(project.visual_format==='science_atlas'&&!isFlow)throw Error('Для генерации иллюстраций научпопа выберите Google Flow в настройках.');
  const count=project.scenes.length;
  const sameProject=()=>{
    if(current!==pid||project?.id!==pid||(currentSettings?.image_backend==='flow')!==isFlow)
      throw Error('Открытый проект или способ генерации изменился. Запуск остановлен.');
  };
  sceneBatchStarting=true;
  try{
    if(isFlow){
      const bridge=await api('/bridge/v1/status');sameProject();
      if(!bridge.connected)throw Error('Мост Flow не подключён. Откройте MirageBridge и нажмите «Проверить связь», затем повторите запуск.');
      if(!bridge.staged_image_batch)throw Error('Обновите FrameForge Flow Bridge до 0.1.82 и перезагрузите вкладку Flow.');
      const busy=Boolean(bridge.running||bridge.active_image_requests);
      if(bridge.bound_project_id&&bridge.bound_project_id!==pid){
        const lanes=await api('/flow-queue').catch(()=>null);sameProject();
        const together=lanes?.configured>1&&lanes.parallel<lanes.configured
          ?`\n\nЧтобы проекты шли сразу, а не по очереди, в окне очереди поставьте «Проектов одновременно»: ${lanes.parallel+1}. Аккаунтов в списке: ${lanes.configured}.`:'';
        if(confirm('Flow сейчас делает другой проект. Поставить этот в очередь? Он начнётся сам, когда аккаунт освободится.'+together))await enqueueCurrentProject();
        return;
      }
      if(busy&&bridge.project_id!==pid)throw Error('Flow занят другим проектом. Дождитесь завершения или поставьте его на паузу.');
      if(bridge.pending_command)throw Error('Flow ещё обрабатывает предыдущую команду. Дождитесь ответа моста.');
      if(bridge.project_id!==pid){
        showNotice('Подключаю Flow к открытому проекту…');
        const check=await api('/bridge/v1/command',{action:'check',project_id:pid});
        await waitForFlowSceneCommand(pid,check.command_id);sameProject();
      }
      await refresh(true);sameProject();
      if(busy){
        const portraits=flowPortraitPlan();
        if(!portraits.ready.length||portraits.missing.length){
          showNotice('Генерация этого проекта уже запущена в Flow.');return;
        }
      }
      if(currentSettings?.real_people_enabled!==false&&project.mode!=='objects'){
        // Real people take their dated Wikipedia photo first; Flow then casts only the rest.
        const auto=await api(`/projects/${pid}/real-photos/auto`,{});
        sameProject();
        if((auto.results||[]).some(r=>r.photo)){await refresh(true);sameProject();}
      }
      if(stagedObjectReferences()&&await prepareObjectReferences(pid,bridge,sameProject))return;
      const {missing,ready}=flowPortraitPlan();
      const stage=missing.length?'portraits':'scenes';
      const foregroundPairs=stage==='scenes'&&flowComposition(pid)==='foreground';
      if(foregroundPairs&&project.flow_layer_source==='direct'&&!bridge.foreground_direct)
        throw Error('Обновите FrameForge Flow Bridge до 0.1.93 и перезагрузите вкладку Flow.');
      if(foregroundPairs&&!bridge.foreground_pairs)throw Error('Обновите FrameForge Flow Bridge до 0.1.92 и перезагрузите вкладку Flow.');
      if(stage==='scenes'){
        const reason=sceneBatchBlockReason({allowMissingReferences:true});if(reason)throw Error(reason);
        if(stagedObjectReferences())await lockObjectReferencesForFlow(pid,sameProject);
        if(ready.length){
          if(!confirm(`Портреты проверены и подходят? Закрепить ${ready.length} и запустить сцены во Flow?`))return;
          for(const {subject,asset} of ready){
            sameProject();
            await api(`/characters/${subject.id}/lock`,{
              revision:subject.revision,references:{portrait:asset},review:{one_person_confirmed:true},only_if_unlocked:true
            });
          }
          await refresh(true);sameProject();
          if(busy){
            const live=await api('/bridge/v1/status');sameProject();
            if(live.project_id!==pid||!live.connected||live.pending_command||live.provider_hold)
              throw Error('Портреты закреплены. Проверьте состояние моста перед продолжением.');
            if(live.running||live.active_image_requests){
              const pause=await api('/bridge/v1/command',{action:'pause',project_id:pid});
              showNotice('Портреты закреплены. Сохраняю отправленные кадры перед продолжением.');
              const deadline=Date.now()+10*60*1000;
              for(;;){
                await new Promise(resolve=>setTimeout(resolve,2000));sameProject();
                const state=await api('/bridge/v1/status');sameProject();
                if(state.project_id!==pid||state.provider_hold||state.pending_command&&state.pending_command!=='pause')
                  throw Error('Состояние моста изменилось. Портреты закреплены.');
                if(state.connected&&state.last_ack_command_id===pause.command_id&&!state.pending_command&&!state.running&&!state.active_image_requests)break;
                if(Date.now()>=deadline)throw Error('Портреты закреплены. Мост ещё не подтвердил завершение прохода. Проверьте его состояние перед продолжением.');
              }
            }
          }
        }
      }
      const command=await api('/bridge/v1/command',{action:'start',project_id:pid,images_only:true,batch_stage:stage,...(foregroundPairs?{foreground_pairs:true}:{})});
      showNotice(stage==='portraits'?'Flow: запускаю недостающие портреты…':placesToDraw().length?'Flow: сначала рисую места, затем сцены…':'Flow: запускаю сцены…');
      const status=await waitForFlowSceneCommand(pid,command.command_id);
      if(status.running||status.active_image_requests>0)
        showNotice(stage==='portraits'
          ? `Flow начал подготовку портретов: ${missing.length}. После проверки нажмите эту кнопку снова.`
          : `Flow подтвердил запуск изображений: ${count} кадров в плане.`);
      else if(stage==='portraits'&&status.status?.startsWith('Портреты готовы к проверке'))
        showNotice(status.status);
      else if(foregroundPairs&&status.status?.startsWith('Слои Flow готовы'))
        showNotice(status.status);
      else if(status.status)
        throw Error(`Flow принял команду и остановился: ${status.status}`);
      else showNotice('Flow принял команду. Состояние появится в панели моста.');
    }else{
      await autoAcceptReadyReferences();sameProject();
      await refresh(true);sameProject();
      const reason=sceneBatchBlockReason();if(reason)throw Error(reason);
      await action(`/projects/${pid}/batch`,{idempotency_key:crypto.randomUUID()},'Все сцены истории поставлены в очередь');
    }
  }finally{
    sceneBatchStarting=false;
    if(current===pid){
      try{await refresh(true);}catch(error){console.warn('Не удалось обновить состояние генерации:',error);}
      render();
    }
  }
}

function renderBatchActionBar(){
  if(!project.scenes?.length) return;

  const bar = el('section', undefined, 'batch-action-bridge');
  const inner = el('div', undefined, 'batch-action-inner');

  const left = el('div', undefined, 'batch-action-info');
  const count = project.scenes.length;
  const completed = project.scenes.filter(s => sceneDisplayGeneration(s)?.asset_id).length;

  const isFlow = currentSettings?.image_backend === 'flow';
  const portraits = isFlow ? flowPortraitPlan() : null;
  const readyCount = portraits ? portraits.ready.length : unconfirmedReadyReferences().length;
  const preparation=isFlow&&stagedObjectReferences()?objectReferencePreparation():null;

  const title = el('div', undefined, 'batch-action-title');
  const badge = el('span', isFlow ? 'FLOW' : 'КАДРЫ', 'batch-action-badge' + (isFlow ? ' flow-badge' : ''));
  title.append(badge, el('strong', isFlow ? 'Генерация всей истории в Google Flow' : 'Генерация кадров истории'));
  left.append(title);

  const sub = el('div', undefined, 'batch-action-subtitle muted');
  if(preparation?.missing.length){
    sub.textContent=`Этап 1 из 2 · Нужны эталоны: ${preparation.missing.map(req=>req.name).join(', ')}.`;
  }else if(preparation?.review.length){
    sub.textContent='При запуске закрепятся выбранные эталоны. Для карточек без выбора закрепится первый вариант.';
  }else if(portraits?.missing.length){
    sub.textContent = `Шаг 1 из 2 · Нужно создать портреты: ${portraits.missing.length}. Сцены запускаются после проверки.`;
  } else if(portraits?.ready.length){
    sub.textContent = `Шаг 2 из 2 · Проверьте портреты (${readyCount}) в разделе «Персонажи». Затем подтвердите их и запустите сцены.`;
  } else if(!isFlow&&readyCount>0){
    sub.textContent = `Вся история: ${count} сцен (100% сюжета) · Готовые эталоны (${readyCount}) будут приняты автоматически`;
  } else {
    sub.textContent = `Вся история: ${count} сцен (100% сюжета) · Готово ${completed} из ${count}`;
  }
  const places=isFlow&&!preparation?placesToDraw():[];
  if(places.length)sub.textContent+=` Перед кадрами мост сам нарисует места: ${places.map(place=>place.name).join(', ')}.`;
  left.append(sub);

  const right = el('div', undefined, 'batch-action-buttons');

  if(!isFlow&&readyCount>0){
    const acceptBtn = button(`✓ Принять эталоны (${readyCount})`, async () => {
      await autoAcceptReadyReferences();
      showNotice(`Все готовые эталоны (${readyCount}) успешно зафиксированы!`);
      await refresh(true);
    }, 'secondary batch-accept-btn', 'auto-accept-references');
    right.append(acceptBtn);
  }

  let generateBtnText = 'Сгенерировать все кадры';
  if(preparation?.missing.length)generateBtnText='▶ Подготовить эталоны во Flow';
  else if(preparation?.review.length)generateBtnText='▶ Закрепить эталоны и запустить сцены';
  else if(portraits?.missing.length)generateBtnText='▶ Сгенерировать портреты во Flow';
  else if(portraits?.ready.length)generateBtnText='✓ Подтвердить портреты и запустить сцены';
  else if(isFlow)generateBtnText=flowComposition(project.id)==='foreground'?'▶ Сгенерировать сцены с параллаксом':'▶ Сгенерировать все сцены во Flow';
  if(project.visual_format==='science_atlas')generateBtnText='▶ Сгенерировать иллюстрации научпопа';
  const generateBtn = button(generateBtnText, startAllScenes, 'primary batch-generate-btn', 'generate-scenes','play');
  generateBtn.disabled=sceneBatchStarting;
  right.append(generateBtn);

  if(project.visual_format==='science_atlas')right.append(button('Собрать весь ролик',buildFullScienceFromStudio,'primary','science-build-full-studio'));
  const animatedCount = project.scenes.filter(s => s.video_asset_id).length;
  const chooseAnimations = button(`Выбрать анимацию · ${animatedCount} / ${project.scenes.length}`, () => {
    const picker = main.querySelector('[data-testid="animation-model-toolbar"]');
    picker?.scrollIntoView({behavior: 'smooth', block: 'center'});
    picker?.focus({preventScroll: true});
  }, 'secondary batch-accept-btn', 'animation-open-selection');
  right.append(chooseAnimations);

  inner.append(left, right);
  bar.append(inner);
  main.append(bar);
}
async function runStoryAudit(){
  if(storyAuditBusy)return;
  const pid=current,ids=project.scenes.filter(s=>sceneDisplayGeneration(s)?.asset_id).map(s=>s.id);
  if(!ids.length)throw Error('Сначала дождитесь готовых кадров.');
  storyAuditBusy=true;storyAuditStop=false;
  try{
    for(let i=0;i<ids.length&&!storyAuditStop&&current===pid;i+=4){
      storyAuditProgress=`Обработано ${i} / ${ids.length}`;render();
      const result=await api(`/projects/${pid}/story-audit`,{scene_ids:ids.slice(i,i+4)});
      await refresh(true);
      if(result.stop_audit??result.items.some(x=>x.status==='unverified')){
        showNotice('Gemini не завершил проверку пакета. Результат сохранён; аудит можно повторить.');
        break;
      }
      storyAuditProgress=`Обработано ${Math.min(i+4,ids.length)} / ${ids.length}`;
    }
  }finally{storyAuditBusy=false;if(current===pid){await refresh(true);render();}}
}

function renderStoryAudit(box){
  if(!isForgottenCitiesProject())return;
  const panel=el('details'),heading=el('summary','Аудит кадров · Gemini');panel.append(heading);
  panel.open=storyAuditBusy||storyAuditExpanded;
  panel.addEventListener('toggle',()=>{storyAuditExpanded=panel.open;});
  const controls=el('div',undefined,'scene-toolbar');
  const start=button(storyAuditBusy?'Остановить аудит':'Проверить готовые кадры',async()=>{
    if(storyAuditBusy){storyAuditStop=true;return;}await runStoryAudit();
  },'secondary');controls.append(start);
  controls.append(button('Добавить недостающие эталоны',async()=>{
    await action(`/projects/${current}/upgrade-artifact-references`,{},'Эталоны находок обновлены. Выберите варианты в реквизите.');
  },'secondary'));
  if(storyAuditProgress)controls.append(el('span',storyAuditProgress,'muted'));
  panel.append(controls,el('p','Проверка сохраняет замечания и промпты. Замена изображения запускается только для выбранных рекомендаций.','muted'));
  const items=project.story_audit||[],labels={keep:'Соответствует',meaning:'Смысловая ошибка',variety:'Разнообразить монтаж',uncertain:'Нужна оценка',unverified:'Не проверено'};
  panel.append(el('p',`Сохранено проверок: ${items.length}. Соответствуют: ${items.filter(x=>x.status==='keep'&&!x.stale).length}. Смысловые замечания: ${items.filter(x=>x.status==='meaning'&&!x.stale).length}. Для разнообразия: ${items.filter(x=>x.status==='variety'&&!x.stale).length}.`,'muted'));
  const selectableItems=items.filter(x=>!x.stale&&!x.batch_id&&['meaning','variety'].includes(x.status));
  const selectionInputs=new Map(),selectionCount=el('span',undefined,'muted');
  function syncSelection(){
    for(const [id,input] of selectionInputs)input.checked=storyAuditSelected.has(id);
    selectionCount.textContent=`Выбрано: ${selectableItems.filter(x=>storyAuditSelected.has(x.id)).length} / ${selectableItems.length}`;
  }
  const selectionControls=el('div',undefined,'scene-toolbar');
  const selectAll=button('Выбрать все',()=>{for(const item of selectableItems)storyAuditSelected.add(item.id);syncSelection();},'secondary','audit-select-all');
  const clearSelection=button('Снять выбор',()=>{for(const item of items)storyAuditSelected.delete(item.id);syncSelection();},'secondary','audit-clear-selection');
  selectAll.disabled=storyAuditRegenerating||!selectableItems.length;
  clearSelection.disabled=storyAuditRegenerating;
  selectionControls.append(selectAll,clearSelection,selectionCount);panel.append(selectionControls);
  for(const item of items){
    if(item.status==='keep'&&!item.stale)continue;
    const row=el('div',undefined,'reference-row'),line=el('div');
    const selectable=!item.stale&&!item.batch_id&&['meaning','variety'].includes(item.status);
    if(selectable){const check=el('input');check.type='checkbox';check.checked=storyAuditSelected.has(item.id);
      selectionInputs.set(item.id,check);
      check.onchange=()=>{if(check.checked)storyAuditSelected.add(item.id);else storyAuditSelected.delete(item.id);syncSelection();};line.append(check);}
    line.append(el('strong',`Кадр ${item.position}: ${labels[item.status]||item.status}${item.batch_id?' · замена запущена':item.stale?' · кадр изменён':''}`));
    row.append(line,el('p',item.reason),el('p',item.observed,'muted'));
    if(item.corrected_prompt){const prompt=el('details');prompt.append(el('summary','Исправленный промпт'),el('p',item.corrected_prompt));row.append(prompt);}
    panel.append(row);
  }
  syncSelection();
  const regenerate=button('Перегенерировать выбранные',async()=>{
    if(storyAuditRegenerating)return;
    const pid=current,selected=items.filter(x=>storyAuditSelected.has(x.id)&&!x.stale&&!x.batch_id&&['meaning','variety'].includes(x.status));
    if(!selected.length)throw Error('Выберите рекомендации для замены.');
    storyAuditRegenerating=true;regenerate.disabled=true;
    try{for(const item of selected){await api(`/projects/${pid}/story-audit-regenerate`,{audit_id:item.id});storyAuditSelected.delete(item.id);}
      showNotice('Выбранные кадры поставлены в очередь с исправленными промптами.');
    }finally{storyAuditRegenerating=false;await refresh(true);}
  },'secondary');regenerate.disabled=storyAuditRegenerating;
  panel.append(regenerate);box.append(panel);
}

function renderScenes(){
  const box=workspace('Сгенерированные кадры','▣'),toolbar=el('div',undefined,'scene-toolbar'),info=el('div');
  const completed=project.scenes.filter(scene=>sceneDisplayGeneration(scene)?.asset_id).length;
  info.append(el('strong',`${completed} из ${project.scenes.length}`),el('div','Готовые изображения появляются здесь автоматически.','muted'));
  toolbar.append(info);
  const blockReason=sceneBatchBlockReason();
  if(stillApprovalRequired()){
    const pending=project.scenes.filter(s=>!sceneStillApproved(s)&&s.active_generation_id&&sceneDisplayGeneration(s)?.asset_id&&!s.stale).length;
    const approve=button(stillApprovalBusy?stillApprovalProgress:'Утвердить все',approveAllSelectedStills,'success-button','approve-all-stills');
    approve.disabled=stillApprovalBusy||!pending;approve.title=pending?'Утвердить текущий выбранный вариант каждого готового кадра.':'Все актуальные выбранные изображения уже утверждены; единственный вариант утверждается автоматически.';toolbar.append(approve);
  }

  const controls=batchControls();if(controls)toolbar.append(controls);box.append(toolbar);
  renderStoryAudit(box);
  if(blockReason)box.append(el('p',blockReason,'error'));
  
  box.append(renderAnimationSelectionBar());

  const grid=el('div',undefined,'scene-grid');for(const scene of project.scenes)grid.append(renderSceneCard(scene));box.append(grid);main.append(box);
}
async function assembleProjectMp4(projectId, control){
  const original=control.textContent;
  control.textContent='Собираю MP4…';
  showNotice('Сборка MP4 выполняется. Дождитесь ссылки на файл.');
  try{
    const result=await api(`/projects/${projectId}/animation/assemble`,{});
    if(!result?.url)throw Error('Сервер не вернул ссылку на собранный MP4.');
    await refresh(true);
    showNotice('MP4 собран. Нажмите «Скачать MP4» рядом с кнопкой сборки.');
    return result;
  }finally{control.textContent=original;}
}
function sceneGenerations(scene){return project.generations.filter(g=>g.purpose==='scene'&&g.scene_id===scene.id&&(g.scene_revision===scene.current_revision||g.current_scene_compatible));}
function sceneVariants(scene){
  const images=new Map();
  for(const generation of sceneGenerations(scene)){
    if(generation.state!=='succeeded'||!generation.asset_id)continue;
    const previous=images.get(generation.asset_id);
    // Legacy duplicate queues can share one upload. Keep its selected row so
    // selection and approval actions still refer to the persisted generation.
    if(!previous||generation.id===scene.active_generation_id)images.set(generation.asset_id,generation);
  }
  return [...images.values()];
}
function sceneDisplayGeneration(scene){
 const active=project.generations.find(g=>g.id===scene.active_generation_id);
 if(scene.data?.science_atlas?.presentation==='visual_first'){
   if(scene.stale)return null;
   return active?.current_scene_compatible===false?null:active||[...sceneGenerations(scene)].reverse().find(g=>g.current_scene_compatible!==false&&g.state==='succeeded'&&g.asset_id);
 }
 return active||[...sceneGenerations(scene)].reverse().find(g=>g.state==='succeeded'&&g.asset_id);
}
function isForgottenCitiesProject(){return project?.channel_profile?.profile_type==='forgotten_cities';}
function stillApprovalRequired(){return project?.still_approval_required===true;}
function sceneStillApproved(scene){return !stillApprovalRequired()||scene?.still_approval?.status==='approved';}

let returnFocusElement = null;
function openFullscreenViewer(assetId, caption = '', sourceEl = null) {
  let viewer = document.querySelector('#fullscreen-viewer');
  if (!viewer) {
    viewer = el('div', undefined, 'fullscreen-viewer');
    viewer.id = 'fullscreen-viewer';
    viewer.setAttribute('role', 'dialog');
    viewer.setAttribute('aria-modal', 'true');
    viewer.setAttribute('aria-label', 'Полноэкранный просмотр');
    viewer.tabIndex = -1;

    const closeBtn = el('button', '✕', 'fullscreen-close');
    closeBtn.type = 'button';
    closeBtn.setAttribute('aria-label', 'Закрыть просмотр');
    closeBtn.onclick = (e) => { e.stopPropagation(); closeFullscreenViewer(); };

    const content = el('div', undefined, 'fullscreen-content');
    const img = el('img', undefined, 'fullscreen-img');
    img.onclick = (e) => { e.stopPropagation(); closeFullscreenViewer(); };
    const cap = el('div', undefined, 'fullscreen-caption');

    content.append(img, cap);
    viewer.append(closeBtn, content);
    viewer.onclick = (e) => {
      if (e.target === viewer || e.target === content) closeFullscreenViewer();
    };
    document.body.append(viewer);
  }
  returnFocusElement = sourceEl || document.activeElement;
  const img = viewer.querySelector('.fullscreen-img');
  const cap = viewer.querySelector('.fullscreen-caption');
  img.src = '/api/assets/' + assetId;
  img.alt = caption || 'Просмотр кадра';
  cap.textContent = caption;
  viewer.classList.add('open');
  const closeBtn = viewer.querySelector('.fullscreen-close');
  closeBtn?.focus();
}

function closeFullscreenViewer() {
  const viewer = document.querySelector('#fullscreen-viewer');
  if (viewer && viewer.classList.contains('open')) {
    viewer.classList.remove('open');
    if (returnFocusElement && typeof returnFocusElement.focus === 'function') {
      returnFocusElement.focus();
    }
    returnFocusElement = null;
  }
}

window.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const viewer = document.querySelector('#fullscreen-viewer');
    if (viewer && viewer.classList.contains('open')) {
      e.stopPropagation();
      closeFullscreenViewer();
    }
  }
});

const KB_MOTION_OPTIONS=[
  ['gentle_push_in','Мягкий наезд (12%)'],['gentle_pull_back','Мягкое отдаление (12%)'],['gentle_pan_left','Спокойный проход влево'],['gentle_pan_right','Спокойный проход вправо'],
  ['slow_zoom_in','Плавное приближение'],['slow_pull_back','Плавное отдаление'],['slow_panorama','Панорама слева направо'],
  ['subject_parallax','Мягкий параллакс'],['portrait_push_in','Портретный наезд'],['object_reveal','Раскрытие детали'],['balanced_two_shot','Движение для двух персонажей']
];
const VEO_MOTION_OPTIONS=[['subtle','Плавное движение'],['dynamic','Динамичное действие'],['reaction','Эмоция / реакция'],['pan','Кинонаезд / панорама']];
function selectOptions(options,value,testid,ariaLabel){
  const control=el('select',undefined,'scene-motion-select'); control.dataset.testid=testid; control.setAttribute('aria-label',ariaLabel);
  for(const [id,label] of options){const opt=el('option',label);opt.value=id;opt.selected=id===value;control.append(opt);} return control;
}
function animationBadge(scene,anim){
  const kb=Object.fromEntries(KB_MOTION_OPTIONS), veo=Object.fromEntries(VEO_MOTION_OPTIONS);
  const completed=Boolean(scene.video_asset_id||anim.status==='completed');
  if(!completed&&['generating_omni','generating_veo'].includes(anim.status)&&anim.error)return ['Flow задержал ответ · мост проверит сам','badge-veo'];
  if(completed){
    if(anim.source==='ken_burns'||anim.selected_engine==='ken_burns')return ['🎬 Видео: 2.5D · '+(kb[anim.ken_burns_preset]||'Ken Burns'),'badge-kb'];
    if(anim.selected_engine==='omni_flash')return [`⚡ Видео: Omni · ${(anim.omni||{}).resolution||'720p'} · ${scene.video_metadata?.duration_seconds||anim.actual_duration_seconds||'—'} сек.`,'badge-omni'];
    if(anim.source==='flow_manual')return ['🎬 Видео: Flow · ручной импорт','badge-veo-manual'];
    return ['✨ Видео: Veo · '+(veo[(anim.veo||{}).camera_motion||anim.camera_motion]||'камера'),'badge-veo'];
  }
  const labels={
    planned_omni:`⚡ Omni · ${(anim.omni||{}).resolution||'720p'} · ${(anim.omni||{}).duration_seconds||anim.duration_seconds||6} сек.`,
    queued_omni:'⚡ Omni ожидает Flow Bridge',generating_omni:'⚡ Omni генерируется…',
    planned_veo:'✨ Veo запланирован',queued_veo:'✨ Veo ожидает Flow Bridge',generating_veo:'✨ Veo генерируется…',
    planned_ken_burns:'🎬 2.5D запланирован',waiting_source_image:'📷 Ожидает статичный кадр'
  };
  return [labels[anim.status]||'Анимация не выбрана',anim.selected_engine==='omni_flash'?'badge-omni':anim.selected_engine==='veo_lite'?'badge-veo':'badge-kb'];
}
function renderCompactAnimationControl(scene,display,anim){
  const box=el('section',undefined,'scene-animation-control');
  const approvalRequired=stillApprovalRequired();
  const approved=sceneStillApproved(scene);
  if(approvalRequired){
    const review=scene.still_approval||{};
    const text=approved?(review.automatic?'✓ Единственный вариант — можно анимировать':'✓ Изображение утверждено для анимации'):review.status==='rejected'?'✕ Изображение отклонено. Выберите или создайте другой вариант.':'Ожидает утверждения изображения';
    box.append(el('div',text,'still-review-banner '+(approved?'approved':review.status==='rejected'?'rejected':'pending')));
  }
  const row=el('div',undefined,'animation-control-row');
  const [badgeText,badgeClass]=animationBadge(scene,anim);
  const badge=setIconLabel(el('span',undefined,'scene-anim-badge '+badgeClass),badgeText); badge.dataset.testid=`scene-anim-badge-${scene.position}`;
  const locked=animationLocked(scene),chosen=omniSelection().has(scene.id);
  const effectiveEngine=locked?(anim.selected_engine||'ken_burns'):selectedAnimationEngine();
  const model=animationModelName(locked?anim.selected_engine:selectedAnimationEngine());
  const chooseLabel=el('label',undefined,'omni-choice'),choose=el('input');choose.type='checkbox';choose.checked=locked?['omni_flash','veo_lite'].includes(effectiveEngine):chosen;const running=!scene.video_asset_id&&['queued_omni','generating_omni','queued_veo','generating_veo'].includes(anim.status);choose.disabled=(locked&&!running)||(animationRunBusy&&!running);choose.dataset.testid=`omni-select-${scene.position}`;choose.setAttribute('aria-label',`Анимировать кадр ${scene.position} в ${model}`);
  chooseLabel.append(choose,el('strong',locked&&effectiveEngine==='ken_burns'?'Видео':model),el('small',locked?(scene.video_asset_id?'Видео готово':['queued_omni','queued_veo'].includes(anim.status)?'Ожидает запуска в Flow':'Генерируется в Flow'):'Отметьте для Google Flow'));
  choose.onchange=async()=>{
    if(running&&!choose.checked){
      // Unticking a frame already sent to Flow withdraws its animation.
      try{await api(`/scenes/${scene.id}/animation/cancel`,{});}catch(error){choose.checked=true;showNotice(error.message,true);return;}
      omniSelection().delete(scene.id);storeOmniSelection();
      showNotice(`Анимация кадра ${scene.position} отменена.`);
      await refresh(true);
      return;
    }
    choose.checked?omniSelection().add(scene.id):omniSelection().delete(scene.id);
    const disclosure=box.querySelector('.animation-disclosure');
    if(disclosure)animationDisclosures.set(project.id+':'+scene.id,disclosure.open);
    storeOmniSelection();
    // Keep the gallery, previews and scroll containers mounted while choosing frames.
    const replacement=renderCompactAnimationControl(scene,display,anim);
    box.replaceWith(replacement);
    replacement.querySelector('input[type="checkbox"]')?.focus({preventScroll:true});
  };

  row.append(chooseLabel);
  if(!locked){
    const launch=button('Анимировать в Flow',()=>runSingleAnimation(scene.id,selectedAnimationEngine()),'success-button',`animation-test-cloud-${scene.position}`);
    launch.disabled=animationRunBusy||!approved||!display?.asset_id||scene.stale;
    launch.title=!approved?'Сначала утвердите выбранное изображение.':`Отправить только кадр ${scene.position} в ${model}`;
    row.append(launch);
  }else if(effectiveEngine!=='ken_burns')row.append(badge);
  if(scene.video_asset_id||anim.status==='completed'){
    const remove=el('button','Удалить видео','btn-delete-scene-video'); remove.type='button';remove.dataset.testid=`delete-video-btn-${scene.position}`;remove.setAttribute('aria-label',`Удалить видео кадра ${scene.position} и вернуть статичное изображение`);
    remove.onclick=async e=>{e.stopPropagation();try{await api(`/scenes/${scene.id}/animation/delete`,{});showNotice(`Видео кадра ${scene.position} удалено.`);await refresh(true);}catch(error){showNotice(`Ошибка удаления: ${error.message||error}`,true);}}; row.append(remove);
  }
  box.append(row);
  if(scene.data?.science_atlas?.science_profile==='documentary'){
    const atlas=scene.data.science_atlas,fields={};
    for(const [key,title,limit] of [['card_value','Значение на плашке',40],['card_caption','Подпись на плашке',70]]){
      const label=el('label',title),input=el('input');
      input.value=atlas[key]||'';input.maxLength=limit;fields[key]=input;label.append(input);box.append(label);
    }
    box.append(button('Сохранить плашку',async()=>{
      await api(`/scenes/${scene.id}/edit`,{revision:scene.current_revision,data:{documentary_card:{card_value:fields.card_value.value.trim(),card_caption:fields.card_caption.value.trim()}}});
      const result=await api(`/projects/${scene.project_id}/science-atlas/assemble`,{scene_id:scene.id});
      await refresh(true);showNotice(result.waiting?'Плашка сохранена. Кадр ждёт иллюстрацию.':'Плашка сохранена, изображение кадра обновлено.');
    },'secondary','documentary-card-'+scene.position));
  }else if(scene.data?.science_atlas&&(scene.data.science_atlas.asset_keys||[]).length===1){
    const atlas=scene.data.science_atlas,motion=selectOptions([['','Прежняя постановка'],['slide_explain','Раскрытие со смещением'],['staged_explain','Пояснения без смещения'],['focus_explain','Спокойный крупный план'],['detail_explain','Общий вид и деталь']],atlas.presentation_motion||'','science-motion-'+scene.position,'Постановка научпопа');
    const direction=selectOptions([['left','Иллюстрация влево'],['right','Иллюстрация вправо']],atlas.slide_direction||'left','science-direction-'+scene.position,'Направление');
    const save=button('Сохранить постановку',async()=>{await api(`/scenes/${scene.id}/edit`,{revision:scene.current_revision,data:{science_atlas:{...atlas,presentation_motion:motion.value,slide_direction:direction.value,frame_density:motion.value?'filled':'legacy',presentation_locked:true}}});await refresh(true);showNotice('Постановка сохранена. Нажмите «Пересобрать» у кадра, затем соберите его видео.');},'secondary');
    box.append(motion,direction,save);
  }
  if(scene.data?.science_atlas&&(!scene.video_asset_id||anim.selected_engine==='ken_burns')){
    const local=button(scene.video_asset_id?'Пересобрать видео со схемами':'Собрать видео со схемами',()=>scene.video_asset_id?rebuildScientificScene(scene.id):runSingleAnimation(scene.id,'ken_burns'),'secondary',`science-video-${scene.position}`);
    local.disabled=animationRunBusy||pendingCloudAnimation(scene)||!approved||!display?.asset_id||scene.stale;
    local.title='Локальная сборка на видеокарте: иллюстрации, подписи и схемы по таймингам. Без генерации в Flow.';box.append(local);
    const atlas=scene.data.science_atlas;
    const rendererVersion=atlas.science_profile==='documentary'?4:atlas.presentation_motion==='slide_explain'?6:atlas.frame_density==='filled'?7:4;
    if(scene.video_asset_id&&(anim.science_renderer_version||0)<rendererVersion)box.append(el('small','Обновлена анимация схем и текста — пересоберите этот ролик.','muted'));
  }
  const staging=scene.data.compact_staging||{};
  const action=scene.data.science_atlas?.focus||staging.action||scene.data.audit_visual_direction||scene.data.composition||scene.data.beat;
  if(action){
    const description=el('div',undefined,'scene-action-description');
    description.append(el('strong','В кадре'),el('p',action));
    box.append(description);
  }
  const source=scene.data.source_quote;
  if(source){
    const binding=el('details',undefined,'scene-narration-binding');
    binding.append(el('summary','Текст сценария'),el('p',source));
    box.append(binding);
  }
  if(!scene.video_asset_id&&['generating_omni','generating_veo'].includes(anim.status)&&anim.error){
    // The bridge settles this attempt itself: it waits for a late result,
    // then retries once; a second loss leaves the scene a still frame.
    const note=el('small','Flow не подтвердил результат. Мост дождётся позднего ответа и при необходимости один раз повторит запрос.','animation-single-hint');
    note.dataset.testid=`animation-auto-recovery-${scene.position}`;box.append(note);
  }
  const actual=scene.video_metadata?.duration_seconds||anim.actual_duration_seconds;
  const requested=(anim[anim.selected_engine==='omni_flash'?'omni':'veo']||{}).duration_seconds||anim.duration_seconds;
  if(['omni_flash','veo_lite'].includes(anim.selected_engine)&&scene.video_asset_id&&actual&&requested&&Math.abs(actual-requested)>0.15){
    const hint=el('small',`Запрошено ${requested} сек. · Flow вернул ${actual} сек.`,'animation-single-hint');hint.dataset.testid=`animation-duration-hint-${scene.position}`;box.append(hint);
  }
  if(['queued_omni','queued_veo'].includes(anim.status)){
    const resume=button('Продолжить в Flow',()=>resumeSceneAnimation(scene),'success-button',`animation-resume-${scene.position}`);
    const pending=el('div',undefined,'animation-single-actions');pending.append(resume);box.append(pending,el('small','Видео ещё не создано. Откройте вкладку Flow с подключённым мостом и продолжите запуск.','animation-single-hint'));
  }
  if(effectiveEngine==='ken_burns')return box;
  const disclosure=document.createElement('details'); disclosure.className='animation-disclosure'; disclosure.dataset.testid=`scene-animation-disclosure-${scene.position}`;
  disclosure.open=animationDisclosures.get(project.id+':'+scene.id)||false;
  const summary=el('summary',effectiveEngine==='omni_flash'?'Качество и длительность Omni':'Настроить движение камеры');summary.setAttribute('aria-label',`Настроить анимацию кадра ${scene.position}`); disclosure.append(summary);
  const params=el('div',undefined,'animation-parameters');
  const engine=effectiveEngine;
  if(engine==='ken_burns'){
    const preset=selectOptions([['auto','Авто — по сцене'],...KB_MOTION_OPTIONS],anim.ken_burns_mode==='manual'?anim.ken_burns_preset:'auto',`ken-burns-motion-${scene.position}`,'Движение 2.5D Ken Burns');
    preset.disabled=locked||animationRunBusy;
    preset.onchange=()=>saveCameraParameters(`/scenes/${scene.id}/animation/select`,{engine:'ken_burns',ken_burns_preset:preset.value},`Кадр ${scene.position}: движение 2.5D сохранено.`).catch(e=>showNotice(e.message,true));
    const run=el('button','Анимировать 2.5D','btn-animate-kb');run.type='button';run.dataset.testid=`btn-animate-kb-${scene.position}`;
    run.disabled=!approved||locked||animationRunBusy; if(!approved)run.title='Сначала утвердите текущий вариант изображения.';
    run.onclick=async()=>{run.disabled=true;try{await runSelectedAnimations(scene.id);}catch(error){showNotice(`Ошибка 2.5D: ${error.message||error}`,true);run.disabled=false;}};
    params.append(preset,el('small',anim.ken_burns_mode==='manual'?'Движение выбрано вручную.':smartMotion(scene.data,scene.position).reason,'camera-reason'),run);
  }else if(engine==='omni_flash'){
    const omni=anim.omni||{};const resolution=selectOptions([['360p','360p'],['720p','720p']],omni.resolution||'720p',`omni-resolution-${scene.position}`,'Качество Omni');
    const duration=selectOptions([[4,'4 сек.'],[6,'6 сек.'],[8,'8 сек.'],[10,'10 сек.']].map(([a,b])=>[String(a),b]),String(omni.duration_seconds||6),`omni-duration-${scene.position}`,'Длительность Omni');
    resolution.disabled=duration.disabled=locked||animationRunBusy;
    const persist=()=>saveCameraParameters(`/scenes/${scene.id}/animation/select`,{engine:'omni_flash',omni_resolution:resolution.value,duration_seconds:Number(duration.value)});
    resolution.onchange=async()=>{try{await persist();showNotice('Параметры Omni сохранены.');}catch(error){showNotice(error.message||String(error),true);}}; duration.onchange=resolution.onchange;
    const run=el('button','Анимировать Omni','btn-animate-omni');run.type='button';run.dataset.testid=`btn-animate-omni-${scene.position}`;
    run.disabled=!approved||locked||animationRunBusy; if(!approved)run.title='Сначала утвердите текущий вариант изображения.';
    run.onclick=async()=>{run.disabled=true;try{await persist();await refresh(true);await runSelectedAnimations(scene.id);}catch(error){showNotice(`Omni не запущен: ${error.message||error}`,true);run.disabled=false;}};
    params.append(el('strong','Omni через Google Flow'),resolution,duration,run,el('small','Промпт создаётся автоматически из действия сцены и движения камеры.','muted'),el('small','Использует подключённый MirageBridge. Отдельный ключ не нужен.','muted'));
  }else if(engine==='veo_lite'){
    const camera=(anim.veo||{}).camera_motion||anim.camera_motion||'subtle';
    const motions=VEO_MOTION_OPTIONS.some(([id])=>id===camera)?VEO_MOTION_OPTIONS:[[camera,'Авто — по сцене'],...VEO_MOTION_OPTIONS];
    const motion=selectOptions(motions,camera,`veo-motion-${scene.position}`,'Движение камеры Veo');motion.disabled=locked||animationRunBusy;
    const persist=()=>saveCameraParameters(`/scenes/${scene.id}/animation/select`,{engine:'veo_lite',camera_motion:motion.value},`Кадр ${scene.position}: движение Veo сохранено.`);
    motion.onchange=()=>persist().catch(error=>showNotice(error.message,true));
    const run=el('button','Анимировать Veo','btn-animate-veo');run.type='button';run.dataset.testid=`btn-animate-veo-${scene.position}`;
    run.disabled=!approved||locked||animationRunBusy; if(!approved)run.title='Сначала утвердите текущий вариант изображения.';
    run.onclick=async()=>{run.disabled=true;try{await persist();await runSelectedAnimations(scene.id);}catch(error){showNotice(`Veo не запущен: ${error.message||error}`,true);run.disabled=false;}};
    params.append(el('strong','Veo 3.1 Lite через Google Flow'),motion,run,el('small','Промпт создаётся автоматически из действия сцены и движения камеры.','muted'),el('small','Использует кредиты Google Flow.','muted'));
  }else params.append(el('p','Выберите движок, чтобы настроить анимацию этого кадра.','muted'));
  if(['omni_flash','veo_lite'].includes(engine)){
    const scope=selectOptions([['story_action','Действие сцены'],['camera_only','Только движение камеры']],anim.motion_scope||'story_action',`animation-motion-scope-${scene.position}`,'Что анимировать');
    scope.disabled=locked||animationRunBusy;
    scope.onchange=()=>saveCameraParameters(`/scenes/${scene.id}/animation/select`,{engine,motion_scope:scope.value},`Кадр ${scene.position}: способ движения сохранён.`).catch(error=>showNotice(error.message,true));
    params.append(scope,el('small','В режиме камеры люди и предметы сохраняют позы исходного кадра.','muted'));
  }
  if(anim.error){const err=document.createElement('details');err.className='animation-error-details';err.append(el('summary','Ошибка — подробнее'),el('pre',anim.error,'error'));params.append(err);}
  const more=document.createElement('details');more.className='animation-more';more.append(el('summary','Дополнительно'));
  if(locked)params.append(el('small','Чтобы выбрать новую анимацию, сначала завершите задачу или удалите текущее видео.','muted'));
  more.append(button('Другие способы анимации',()=>animateSceneModal(scene),'small-button'));
  const upload=el('button','Загрузить MP4 вручную','small-button');upload.type='button';upload.onclick=e=>{e.preventDefault();triggerFlowMp4Upload(scene);};more.append(upload);params.append(more);
  upload.disabled=!approved; if(!approved)upload.title='Сначала утвердите текущий вариант изображения.';
  disclosure.append(params);box.append(disclosure);return box;
}

function sceneWarningDetails(scene,display,locations,requiresApproval){
  const data=scene.data;
  const missingLocation=!data.prompt_import&&!data.science_atlas&&
    !(data.location_ref?.trim()||data.location?.trim())&&
    locations.some(location=>location.locked&&location.references?.environment);
  const snapshot=display?.snapshot;
  const review=[snapshot?.identity_review,snapshot?.composition_review]
    .filter(item=>item?.status==='needs_review'||item?.status==='unverified')
    .map(item=>item.reason||'Просмотрите изображение перед утверждением.');
  if(data.frame_cast?.check)review.push('Проверьте, кто виден в кадре: разбор и текст расходятся.');
  if(requiresApproval&&(snapshot?.source_fidelity_review?.status==='unverified'||
     snapshot?.quality_review?.status==='unverified')){
    review.push('Просмотрите изображение перед ручным утверждением.');
  }
  if(missingLocation)review.push('Локация не привязана к кадру.');
  if(scene.stale)review.push('Кадр устарел. '+(scene.stale_reason||'Изменился исходный кадр или сценарий.'));
  if(display?.error)review.push(display.error);
  return {missingLocation,messages:[...new Set(review)]};
}

function renderSceneCard(scene){
  const card=el('article',undefined,'scene-card');
  let animationControl;
  card.dataset.sceneId=scene.id;
  card.dataset.projectId=project.id;
  card.addEventListener('mouseenter',()=>{lastHoveredCard={type:'scene',id:scene.id};});
  const visual=el('div',String(scene.position),'scene-visual'),generation=sceneDisplayGeneration(scene),latest=[...sceneGenerations(scene)].reverse()[0],display=generation||latest;
  if(display?.snapshot?.flow_recovery)card.append(el('p','Резервный кадр · исход первой попытки Flow неизвестен','muted'));
  
  if(scene.video_asset_id){
    const video=el('video',undefined,'scene-video');
    video.src=`/api/assets/${scene.video_asset_id}`;
    video.autoplay=false;
    video.preload='none';
    video.controls=true;
    if(display?.asset_id)video.poster=`/api/assets/${display.asset_id}`;
    video.loop=true;
    video.muted=true;
    video.playsInline=true;
    video.addEventListener('loadedmetadata',()=>{
      if(!Number.isFinite(video.duration)||video.duration<=0)return;
      scene.video_metadata={...scene.video_metadata,duration_seconds:Math.round(video.duration*1000)/1000};
      const anim=scene.data.animation||{},badge=card.querySelector(`[data-testid="scene-anim-badge-${scene.position}"]`);
      if(badge)badge.textContent=animationBadge(scene,anim)[0];
      const requested=(anim[anim.selected_engine==='omni_flash'?'omni':'veo']||{}).duration_seconds||anim.duration_seconds;
      const control=card.querySelector('.scene-animation-control');
      if(['omni_flash','veo_lite'].includes(anim.selected_engine)&&control&&requested&&Math.abs(video.duration-requested)>0.15){
        let hint=card.querySelector(`[data-testid="animation-duration-hint-${scene.position}"]`);
        if(!hint){hint=el('small',undefined,'animation-single-hint');hint.dataset.testid=`animation-duration-hint-${scene.position}`;control.append(hint);}
        hint.textContent=`Запрошено ${requested} сек. · Flow вернул ${scene.video_metadata.duration_seconds} сек.`;
      }
    });
    video.addEventListener('play',()=>{for(const other of main.querySelectorAll('.scene-video'))if(other!==video)other.pause();});
    visual.replaceChildren(video);
  } else if(display?.asset_id){
    const imgNode = image(display.asset_id, `Сцена ${scene.position}`);
    imgNode.classList.add('scene-visual-clickable');
    imgNode.title = `Нажмите для полноэкранного просмотра кадра ${scene.position}`;
    imgNode.onclick = (e) => {
      e.stopPropagation();
      openFullscreenViewer(display.asset_id, `Кадр ${scene.position}`, imgNode);
    };
    visual.replaceChildren(imgNode);
  }
  const state=display?.state;visual.append(el('span',state?labels[state]||state:'Ожидает кадра','scene-status'));

  // Reference avatar badges (Bottom-Left)
  const badges=el('div',undefined,'scene-ref-badges');
  const locName=scene.data.location_ref||scene.data.location;
  if(locName){
    const loc=(project.locations||[]).find(l=>l.name.toLowerCase()===locName.toLowerCase()||l.name.toLowerCase().includes(locName.toLowerCase())||locName.toLowerCase().includes(l.name.toLowerCase()));
    const locAsset=loc?.references?.environment||(loc?latestLocationAsset(loc.id):null);
    if(locAsset){
      const locBadge=el('div',undefined,'scene-ref-badge scene-ref-loc');
      locBadge.title=`Локация: ${loc.name}`;
      locBadge.append(image(locAsset,loc.name));
      locBadge.addEventListener('click',(e)=>{e.stopPropagation();selectedLocation=loc.id;render();});
      badges.append(locBadge);
    }
  }
  const charNames=scene.data.characters||[];
  for(const charName of charNames){
    const char=(project.characters||[]).find(c=>c.name.toLowerCase()===charName.toLowerCase()||c.name.toLowerCase().includes(charName.toLowerCase())||charName.toLowerCase().includes(c.name.toLowerCase()));
    const charAsset=char?(char.locked&&char.references?.portrait)||latestSubjectAsset(char):null;
    if(charAsset){
      const charBadge=el('div',undefined,'scene-ref-badge scene-ref-char');
      charBadge.title=`Персонаж: ${char.name}`;
      charBadge.append(image(charAsset,char.name));
      charBadge.addEventListener('click',(e)=>{e.stopPropagation();selectedSubject=char.id;render();});
      badges.append(charBadge);
    }
  }
  const sceneProps=scene.data.props||[];
  for(const sp of sceneProps){
    if(sp.visible === false || sp.state === 'absent') continue;
    const prop=(project.props||[]).find(p=>p.name.toLowerCase()===sp.name.toLowerCase()||p.name.toLowerCase().includes(sp.name.toLowerCase())||sp.name.toLowerCase().includes(p.name.toLowerCase()));
    const propAsset=prop?.references?.item||(prop?latestPropAsset(prop.id):null);
    if(propAsset){
      const propBadge=el('div',undefined,'scene-ref-badge scene-ref-prop');
      propBadge.title=`Реквизит: ${prop.name} (${sp.state||'present'})`;
      propBadge.append(image(propAsset,prop.name));
      propBadge.addEventListener('click',(e)=>{e.stopPropagation();selectedProp=prop.id;render();});
      badges.append(propBadge);
    }
  }
  if(badges.children.length>0)visual.append(badges);

  // Only the two useful per-frame actions stay on the image.
  const topActions=el('div',undefined,'scene-top-actions');
  const animBtn=el('button',undefined,'scene-animate-btn'+(scene.video_asset_id?' animated':''));
  animBtn.type='button';
  animBtn.dataset.testid=`animate-scene-${scene.position}`;
  if(scene.video_asset_id){
    setIconLabel(animBtn,'Анимировано','play');
  } else {
    setIconLabel(animBtn,'Анимировать','play');
  }
  if(!sceneStillApproved(scene)){animBtn.disabled=true;animBtn.title='Сначала утвердите текущий вариант изображения.';}
  animBtn.addEventListener('click',(e)=>{e.stopPropagation();if(scene.data?.science_atlas){card.querySelector('.scene-animation-control')?.scrollIntoView({behavior:'smooth',block:'nearest'});return;}const control=card.querySelector('.scene-animation-control'),disclosure=control?.querySelector('.animation-disclosure');if(disclosure){disclosure.open=true;control.scrollIntoView({behavior:'smooth',block:'nearest'});}else animateSceneModal(scene);});
  const regenerateBtn=el('button',scene.data?.science_atlas?'↻ Пересобрать':'↻ Перегенерировать','scene-regenerate-btn');
  regenerateBtn.type='button';
  regenerateBtn.dataset.testid=`regenerate-scene-${scene.position}`;
  regenerateBtn.addEventListener('click',async(e)=>{
    e.stopPropagation();
    if(regenerateBtn.disabled)return;
    regenerateBtn.disabled=true;
    const pid=current;
    const originalLabel=regenerateBtn.textContent;
    try{
      if(scene.data?.science_atlas){
        const result=await api(`/projects/${pid}/science-atlas/assemble`,{scene_id:scene.id});showNotice(`Пересборка: ${result.assembled}; ждут иллюстраций: ${result.waiting}.`);await refresh(true);
      }else if(currentSettings?.image_backend==='flow'){
        let lastReason='';
        if(!scene.active_generation_id){
          regenerateBtn.textContent='Проверка варианта…';
          regenerateBtn.setAttribute('aria-busy','true');
          const recovered=await api(`/scenes/${scene.id}/recover-composition`,{revision:scene.current_revision});
          if(recovered.recovered||recovered.already_ready){
            await refresh(true);
            showNotice(recovered.recovered?`Кадр ${scene.position} восстановлен из сохранённого варианта.`:`Кадр ${scene.position} уже готов.`);
            return;
          }
          lastReason=recovered.reason||'';
        }
        regenerateBtn.textContent='Отправка в Flow…';
        const bridge=await api('/bridge/v1/status');
        if(!bridge.connected)throw Error([lastReason,'Мост Google Flow не подключён. Откройте MirageBridge.'].filter(Boolean).join(' '));
        if(bridge.scoped_scene_start!==true)throw Error('Обновите userscript FrameForge Flow Bridge и перезагрузите вкладку Flow: запуск отдельного кадра недоступен.');
        if(current!==pid)return;
        await api(`/projects/${pid}/batch`,{idempotency_key:crypto.randomUUID(),scene_ids:[scene.id]});
        await api('/bridge/v1/command',{action:'start',project_id:pid,scene_ids:[scene.id],images_only:true});
        showNotice(`Кадр ${scene.position}: повторная генерация отправлена в Google Flow.`);
        await refresh(true);
      }else{
        await action(`/projects/${current}/batch`,{idempotency_key:crypto.randomUUID(),scene_ids:[scene.id]},`Кадр ${scene.position} поставлен на перегенерацию`);
      }
    }catch(error){
      showNotice(error.message||String(error),true);
    }finally{
      regenerateBtn.textContent=originalLabel;
      regenerateBtn.removeAttribute('aria-busy');
      regenerateBtn.disabled=false;
    }
  });
  topActions.append(regenerateBtn);
  // Science frames are assembled locally from their plan, so a picture cannot replace them.
  if(!scene.data?.science_atlas){
    const own=makeUploadButton('Свой кадр',`/scenes/${scene.id}/upload`,`Кадр ${scene.position}: ваш кадр загружен и выбран.`,{own:true},'scene-regenerate-btn');
    own.querySelector('button').dataset.testid=`own-frame-${scene.position}`;
    own.querySelector('button').title='Загрузить свою картинку для этого кадра. Она принимается без проверок.';
    own.addEventListener('click',e=>e.stopPropagation());
    topActions.append(own);
  }
  topActions.append(animBtn);
  visual.append(topActions);

  const body=el('div',undefined,'scene-body');
  const heading=el('header',undefined,'scene-card-heading');
  heading.append(el('h3',`Кадр ${scene.position}`));
  const warnings=sceneWarningDetails(scene,display,project.locations||[],stillApprovalRequired());
  if(warnings.messages.length){
    const warning=el('button','!','scene-review-indicator');
    warning.type='button';
    warning.title='Проверить кадр';
    warning.setAttribute('aria-label',`Проверить кадр ${scene.position}`);
    warning.setAttribute('aria-haspopup','dialog');
    warning.onclick=()=>{
      const content=modal(`Проверка кадра ${scene.position}`);
      const list=el('ul',undefined,'scene-review-messages');
      for(const message of warnings.messages)list.append(el('li',message));
      content.append(list);
      if(warnings.missingLocation)content.append(button('Настроить локацию',()=>editScene(scene),'small-button'));
    };
    heading.append(warning);
  }
  body.append(heading);
  if(scene.data.prompt_import){const t=scene.data.prompt_timing,details=el('details');details.append(el('summary',`Промпт · ${formatImportTime(t.start_seconds)}–${formatImportTime(t.end_seconds)}`),el('p',scene.data.manual_prompt),button('Изменить промпт',()=>editScene(scene),'small-button'));body.append(details);}
  const episodeReference=scene.data?.scene_continuity_reference;
  if(episodeReference){
    body.append(button('Эталон эпизода · кадр '+episodeReference.origin_position,
      ()=>openFullscreenViewer(episodeReference.asset_id,episodeReference.subject),'small-button'));
  }
  if(project.scene_continuity_supported&&display?.asset_id&&display.id===scene.active_generation_id){
    body.append(button('Эталон для других кадров',()=>pinEpisodeModal(scene,display),'small-button'));
  }
  const pinnedHero=scene.data?.participant_identity;
  const originHero=Boolean(display?.asset_id)&&project.scenes.some(s=>s.data?.participant_identity?.asset_id===display.asset_id);
  if(pinnedHero||originHero){
    const hero=el('button',pinnedHero?`Эталон героя: кадр ${pinnedHero.reference_position}`:'Закреплён как эталон героя','muted');
    hero.type='button';hero.onclick=()=>openFullscreenViewer(pinnedHero?.asset_id||display.asset_id,'Эталон героя');body.append(hero);
  }
  if(display?.asset_id&&display?.snapshot?.expected_people===1){
    body.append(button('Закрепить героя',()=>pinParticipantModal(scene,display)));
  }
  const animData = scene.data?.animation || {};
  const animInfo = renderCompactAnimationControl(scene, display, animData);
  animationControl = animInfo;
  body.append(animInfo);

  // Variants row for current revision
  const variants = sceneVariants(scene);
  if (variants.length > 0) {
    const variantsBox = el('div', undefined, 'scene-variants');
    variantsBox.dataset.testid = `scene-variants-${scene.position}`;
    variants.forEach((v, idx) => {
      const isActive = v.id === scene.active_generation_id;
      const vItem = el('div', undefined, 'scene-variant-item' + (isActive ? ' is-active' : ''));
      vItem.dataset.generationId = v.id;
      vItem.dataset.testid = `variant-item-${scene.position}-${idx + 1}`;

      const vImg = el('img', undefined, 'scene-variant-thumb');
      vImg.src = `/api/assets/${v.asset_id}`;
      vImg.alt = `Вариант ${idx + 1}`;
      vImg.title = `Вариант ${idx + 1} (нажмите для полноэкранного просмотра)`;
      vImg.onclick = (e) => {
        e.stopPropagation();
        openFullscreenViewer(v.asset_id, `Кадр ${scene.position} — Вариант ${idx + 1}`, vImg);
      };

      const vFooter = el('div', undefined, 'scene-variant-footer');
      const vLabel = el('span', `№${idx + 1}`, 'scene-variant-label');
      vFooter.append(vLabel);

      if(stillApprovalRequired()){
        vFooter.classList.add('still-review-footer');
        const reviewStatus=v.review?.status||'pending_review';
        const reviewLabels={pending_review:'Ожидает проверки',approved:'✓ Утверждён',rejected:'✕ Отклонён'};
        const reviewBadge=el('span',v.review?.automatic?'✓ Единственный вариант':reviewLabels[reviewStatus]||reviewStatus,`still-review-status ${reviewStatus}`);
        if(v.review?.continuity?.visual_status==='unavailable')reviewBadge.title='Структурные проверки пройдены; архитектура, стиль и эпоха подтверждаются человеком.';
        vFooter.append(reviewBadge);
      }

      if (isActive) {
        const activeBadge = el('span', '✓ Выбран', 'scene-variant-badge');
        vFooter.append(activeBadge);
      } else {
        const selectBtn = el('button', 'Выбрать', 'scene-variant-select-btn');
        selectBtn.type = 'button';
        selectBtn.dataset.testid = `select-variant-${v.id}`;
        selectBtn.onclick = async (e) => {
          e.stopPropagation();
          await action(`/generations/${v.id}/select`, {}, `Кадр ${scene.position}: выбран вариант №${idx + 1}`);
        };
        vFooter.append(selectBtn);
      }

      vItem.append(vImg, vFooter);
      if(stillApprovalRequired()){
        const reviewStatus=v.review?.status||'pending_review';
        const reviewActions=el('div',undefined,'still-review-actions');
        if(reviewStatus!=='approved'){
          const approve=el('button','Утвердить','still-approve-btn');approve.type='button';approve.dataset.testid=`approve-generation-${v.id}`;
          approve.onclick=async e=>{e.stopPropagation();await action(`/generations/${v.id}/review`,{decision:'approved'},`Кадр ${scene.position}: вариант утверждён для анимации`);};
          reviewActions.append(approve);
        }
        if(reviewStatus!=='rejected'){
          const reject=el('button','Отклонить','still-reject-btn');reject.type='button';reject.dataset.testid=`reject-generation-${v.id}`;
          reject.onclick=async e=>{e.stopPropagation();await action(`/generations/${v.id}/review`,{decision:'rejected',reason_code:'manual_visual_rejection'},`Кадр ${scene.position}: вариант отклонён`);};
          reviewActions.append(reject);
        }
        vItem.append(reviewActions);
      }
      variantsBox.append(vItem);
    });
    body.append(variantsBox);
  }

  const editorial=editorialControls({scene,enabled:isForgottenCitiesProject()&&currentSettings?.source_contract_enabled,api,button,refresh});if(editorial)body.append(editorial);
  if(isActiveGeneration(display)){
    if(display.progress?.last_composition_error)body.append(el('p',display.progress.last_composition_error,'error'));
    body.append(progressMeter(display,true));
  }
  card.append(visual,body);
  if(!scene.data?.science_atlas)attachDragAndDrop(card, `/scenes/${scene.id}/upload`, `Кадр ${scene.position}: ваш кадр загружен и выбран.`, {own:true});
  return card;
}

function pinParticipantModal(scene,display){
  const body=modal(`Эталон героя из кадра ${scene.position}`);
  body.append(el('p','Укажи кадры, в которых появляется этот же человек. Его внешность сохранится, а действие и место будут определяться сценарием.'));
  const existing=scene.data?.participant_identity||project.scenes.find(s=>s.data?.participant_identity?.asset_id===display.asset_id)?.data.participant_identity;
  const name=field('Имя или роль героя',existing?.name||'Герой','input');
  const linked=project.scenes.filter(s=>s.data?.participant_identity?.asset_id===display.asset_id).map(s=>s.position);
  const numbers=field('Номера кадров через запятую',linked.join(', '),'input');
  body.append(name.box,numbers.box,button('Закрепить эталон',async()=>{
    const positions=numbers.input.value.split(/[\s,;]+/).filter(Boolean).map(Number);
    if(!positions.length||positions.some(p=>!Number.isInteger(p)||!project.scenes.some(s=>s.position===p))){showNotice('Укажи существующие номера кадров.',true);return;}
    const targets=project.scenes.filter(s=>positions.includes(s.position));
    try{
      await api(`/projects/${current}/pin-participant`,{generation_id:display.id,name:name.input.value,appearance:existing?.appearance||'',scene_ids:targets.map(s=>s.id),revisions:Object.fromEntries(targets.map(s=>[s.id,s.current_revision]))});
      body.closest('dialog').close();await refresh(true);showNotice('Эталон героя закреплён. Обнови изображения выбранных кадров.');
    }catch(e){showNotice(e.message,true);}
  }));
}

function pinEpisodeModal(scene,display){
  const projectId=current, scenes=project.scenes;
  const body=modal('Эталон эпизода из кадра '+scene.position);
  const linked=scenes.filter(s=>s.data?.scene_continuity_reference?.asset_id===display.asset_id);
  const subject=field('Что сохранить между кадрами',linked[0]?.data.scene_continuity_reference.subject||'','input');
  subject.input.maxLength=180;
  const numbers=field('Номера кадров или диапазон',linked.map(s=>s.position).join(', '),'input');
  numbers.input.placeholder='Например 143–146';
  const save=button('Закрепить для эпизода',async()=>{
    try{
      const wanted=new Set();
      for(const part of numbers.input.value.trim().split(/\s*[,;]\s*/)){
        const match=part.trim().match(/^(\d+)(?:\s*[-–—]\s*(\d+))?$/);
        if(!match)throw Error('Укажите номера кадров через запятую или диапазон.');
        const from=Number(match[1]), to=Number(match[2]||from);
        if(from<1||to<from||to-from>=100)throw Error('Укажите диапазон до 100 кадров.');
        for(let pos=from;pos<=to;pos++)wanted.add(pos);
      }
      const targets=scenes.filter(s=>wanted.has(s.position)&&s.id!==scene.id);
      if(!targets.length||targets.length!==wanted.size-Number(wanted.has(scene.position))||targets.length>100)
        throw Error('Выберите существующие кадры эпизода.');
      save.disabled=true;
      await api('/projects/'+projectId+'/pin-scene-continuity',{
        generation_id:display.id,subject:subject.input.value,
        scene_ids:targets.map(s=>s.id),revisions:Object.fromEntries(targets.map(s=>[s.id,s.current_revision])),
        directions:Object.fromEntries(targets.filter(s=>s.data.scene_continuity_reference?.asset_id===display.asset_id)
          .map(s=>[s.id,s.data.scene_continuity_reference.direction||'']))
      });
      body.closest('dialog').close();await refresh(true);
      showNotice('Общий эталон закреплён. Он попадёт в следующую генерацию выбранных кадров.');
    }catch(e){showNotice(e.message,true);}finally{save.disabled=false;}
  },'small-button');
  body.append(subject.box,numbers.box,save);
}

function editScene(scene){
  if(scene.data.prompt_import){editImportedPrompt({scene,dialog,notice:showNotice,save:data=>action(`/scenes/${scene.id}/edit`,{revision:scene.current_revision,data},'Промпт сохранён.')});return;}
  const body=modal(`Детали и настройки кадра ${scene.position}`);
  const data=scene.data||{};
  
  const beatField=field('Сюжетное действие (beat)', data.beat||'', 'textarea');
  beatField.box.style.marginBottom='10px';
  
  const shotField=field('Ракурс и тип кадра (shot)', data.shot||'', 'input');
  shotField.box.style.marginBottom='10px';

  const layered=project.flow_composition==='foreground';
  const promptField=field(layered?'Дополнительный промпт для двух слоёв':'Ручной промпт (переопределяет автосоставление, если не пусто)', data.manual_prompt||'', 'textarea');
  if(layered)promptField.input.placeholder='Например: ближний слой — герой, рука и меч целиком; дальний слой — арка и горы. Контур меча на фоне светлого неба.';
  promptField.box.style.marginBottom='14px';

  // Characters selector
  const charSection=el('div',undefined,'edit-scene-section');
  charSection.style.marginBottom='12px';
  charSection.append(el('strong','Персонажи в кадре:'));
  const charGrid=el('div');
  charGrid.style.cssText='display:flex;flex-wrap:wrap;gap:8px;margin-top:4px;';
  const selectedChars=new Set(data.characters||[]);
  for(const c of (project.characters||[])){
    const lbl=el('label');
    lbl.style.cssText='display:inline-flex;align-items:center;gap:4px;background:var(--dialog-control);padding:4px 8px;border-radius:6px;font-size:12px;cursor:pointer;';
    const chk=el('input');
    chk.type='checkbox';
    chk.checked=selectedChars.has(c.name);
    chk.addEventListener('change',()=>{
      if(chk.checked)selectedChars.add(c.name);
      else selectedChars.delete(c.name);
    });
    lbl.append(chk,document.createTextNode(c.name));
    charGrid.append(lbl);
  }
  charSection.append(charGrid);

  // Location selector
  const locSection=el('div',undefined,'edit-scene-section');
  locSection.style.marginBottom='14px';
  locSection.append(el('strong','Локация:'));
  const locSelect=el('select');
  locSelect.style.cssText='display:block;width:100%;margin-top:4px;padding:6px 8px;background:var(--dialog-control);border:1px solid var(--dialog-line);border-radius:6px;color:var(--dialog-text);font-size:12px;';
  const emptyLoc=el('option','(Без фиксированной локации)');
  emptyLoc.value='';
  locSelect.append(emptyLoc);
  const currentLoc=data.location_ref||data.location||'';
  for(const l of (project.locations||[])){
    const opt=el('option',l.name);
    opt.value=l.name;
    opt.selected=(l.name.toLowerCase()===currentLoc.toLowerCase());
    locSelect.append(opt);
  }
  locSection.append(locSelect);

  // Props and continuity state selector
  const propSection=el('div',undefined,'edit-scene-section');
  propSection.style.marginBottom='16px';
  propSection.append(el('strong','Реквизит и предметы в кадре:'));
  
  const scenePropsMap=new Map((data.props||[]).map(p=>[p.name, p]));
  const propStateInputs=[];

  const propStates = [
    {id:'worn_on_head', label:'На голове (worn on head)'},
    {id:'worn', label:'Надето (worn)'},
    {id:'held', label:'В руках (held)'},
    {id:'placed', label:'Лежит / установлен (placed)'},
    {id:'carried', label:'Несёт с собой (carried)'},
    {id:'present', label:'В кадре (present)'},
    {id:'absent', label:'Отсутствует (absent)'},
    {id:'given', label:'Передано (given)'},
    {id:'lost', label:'Потеряно (lost)'},
    {id:'destroyed', label:'Уничтожено (destroyed)'}
  ];

  const propList=(project.props||[]).filter(isStoryProp);
  if(!propList.length){
    propSection.append(el('p','В проекте нет постоянного реквизита.','muted'));
  }else{
    const propGrid=el('div');
    propGrid.style.cssText='display:flex;flex-direction:column;gap:8px;margin-top:6px;';
    for(const p of propList){
      const sp=scenePropsMap.get(p.name);
      const row=el('div');
      row.style.cssText='display:flex;flex-wrap:wrap;align-items:center;gap:8px;background:var(--dialog-panel);padding:8px;border-radius:8px;border:1px solid var(--dialog-line);';
      
      const chk=el('input');
      chk.type='checkbox';
      chk.checked=sp ? (sp.state !== 'absent' && sp.visible !== false) : false;
      chk.dataset.testid=`edit-scene-prop-${p.id}`;

      const nameEl=el('strong',`🏺 ${p.name}`);
      nameEl.style.cssText='font-size:12px;min-width:110px;';

      const stateSel=el('select');
      stateSel.dataset.testid=`edit-scene-prop-state-${p.id}`;
      stateSel.style.cssText='padding:4px 6px;background:var(--dialog-base);border:1px solid var(--dialog-line);border-radius:6px;color:var(--dialog-text);font-size:12px;';
      for(const st of propStates){
        const opt=el('option',st.label);
        opt.value=st.id;
        opt.selected=sp ? (sp.state===st.id) : (st.id==='present');
        stateSel.append(opt);
      }

      const holderSel=el('select');
      holderSel.dataset.testid=`edit-scene-prop-holder-${p.id}`;
      holderSel.style.cssText='padding:4px 6px;background:var(--dialog-base);border:1px solid var(--dialog-line);border-radius:6px;color:var(--dialog-text);font-size:12px;';
      const noHolder=el('option','(Владелец: авто/нет)');
      noHolder.value='';
      holderSel.append(noHolder);
      for(const c of (project.characters||[])){
        const opt=el('option',`У: ${c.name}`);
        opt.value=c.name;
        opt.selected=sp ? (sp.holder===c.name) : (p.owner===c.name);
        holderSel.append(opt);
      }

      row.append(chk, nameEl, stateSel, holderSel);
      propGrid.append(row);

      propStateInputs.push({
        name: p.name,
        chk,
        stateSel,
        holderSel
      });
    }
    propSection.append(propGrid);
  }

  const actions=el('div',undefined,'inline-actions');
  actions.style.marginTop='16px';
  const saveBtn=button('Сохранить изменения',async()=>{
    const updatedProps = [];
    for(const item of propStateInputs){
      if(item.chk.checked){
        updatedProps.push({
          name: item.name,
          state: item.stateSel.value,
          holder: item.holderSel.value,
          visible: true,
          continuity: 'user_edited'
        });
      } else {
        updatedProps.push({
          name: item.name,
          state: 'absent',
          holder: '',
          visible: false,
          continuity: 'absent'
        });
      }
    }
    const updatedData = {
      ...scene.data,
      beat: beatField.input.value,
      shot: shotField.input.value,
      manual_prompt: promptField.input.value,
      characters: Array.from(selectedChars),
      location_ref: locSelect.value,
      location: locSelect.value || scene.data.location || '',
      props: updatedProps
    };
    await action(`/scenes/${scene.id}/edit`,{revision:scene.current_revision, data:updatedData},'Кадр обновлён');
    dialog.close();
  },'primary','save-scene-details');
  actions.append(saveBtn);

  body.append(beatField.box, shotField.box, promptField.box, charSection, locSection, propSection, actions);
}

async function renderKenBurnsVideoBlob(imgSrc,durationSec=5,fps=30,shotType='',sceneIndex=0,preset=null){
  return new Promise((resolve,reject)=>{
    const canvas=document.createElement('canvas');
    canvas.width=1024;canvas.height=576;
    const ctx=canvas.getContext('2d');
    const img=new Image();
    img.crossOrigin='anonymous';
    img.onload=()=>{
      try{
        const stream=canvas.captureStream(fps);
        let mimeType='video/webm;codecs=vp9';
        if(!MediaRecorder.isTypeSupported(mimeType)){
          mimeType=MediaRecorder.isTypeSupported('video/webm')?'video/webm':'video/mp4';
        }
        const recorder=new MediaRecorder(stream,{mimeType,videoBitsPerSecond:5000000});
        const chunks=[];
        recorder.ondataavailable=e=>{if(e.data.size>0)chunks.push(e.data);};
        recorder.onstop=()=>resolve({blob:new Blob(chunks,{type:mimeType}),mimeType});
        recorder.start();

        const totalFrames=durationSec*fps;
        const kbConfigs = {
          gentle_push_in: {scale_start:1,scale_end:1.12,pan_x_start:0,pan_x_end:0,pan_y_start:0,pan_y_end:0},
          gentle_pull_back: {scale_start:1.12,scale_end:1,pan_x_start:0,pan_x_end:0,pan_y_start:0,pan_y_end:0},
          slow_zoom_in: { scale_start: 1.02, scale_end: 1.14, pan_x_start: 0.0, pan_x_end: 0.0, pan_y_start: 0.0, pan_y_end: 0.0 },
          slow_pull_back: { scale_start: 1.14, scale_end: 1.04, pan_x_start: 0.0, pan_x_end: 0.0, pan_y_start: 0.0, pan_y_end: 0.0 },
          slow_zoom_out: { scale_start: 1.14, scale_end: 1.02, pan_x_start: 0.0, pan_x_end: 0.0, pan_y_start: 0.0, pan_y_end: 0.0 },
          slow_panorama: { scale_start: 1.10, scale_end: 1.10, pan_x_start: -0.05, pan_x_end: 0.05, pan_y_start: 0.0, pan_y_end: 0.0 },
          subject_parallax: { scale_start: 1.06, scale_end: 1.14, pan_x_start: -0.03, pan_x_end: 0.03, pan_y_start: 0.0, pan_y_end: -0.01 },
          portrait_push_in: { scale_start: 1.05, scale_end: 1.15, pan_x_start: 0.0, pan_x_end: 0.0, pan_y_start: -0.02, pan_y_end: -0.04 },
          object_reveal: { scale_start: 1.04, scale_end: 1.14, pan_x_start: 0.0, pan_x_end: 0.0, pan_y_start: 0.02, pan_y_end: 0.0 },
          balanced_two_shot: { scale_start: 1.08, scale_end: 1.14, pan_x_start: 0.02, pan_x_end: -0.02, pan_y_start: 0.0, pan_y_end: 0.0 }
        };

        const shotText=(shotType||'').toLowerCase();
        let motionKind='preset';
        let activeCfg = preset && kbConfigs[preset] ? kbConfigs[preset] : null;

        if(!activeCfg){
          if(shotText.includes('wide')||shotText.includes('panorama')||shotText.includes('landscape')||shotText.includes('establishing')){
            motionKind=sceneIndex%2===0?'pan_right':'pan_left';
          }else if(shotText.includes('close')||shotText.includes('portrait')||shotText.includes('face')||shotText.includes('intimate')||shotText.includes('detail')){
            motionKind='face_push';
          }else if(shotText.includes('dutch')||shotText.includes('dynamic')||shotText.includes('low')||shotText.includes('action')||shotText.includes('tension')){
            motionKind='dynamic_drift';
          }else{
            motionKind=sceneIndex%2===0?'push_center':'pull_center';
          }
        }

        let frame=0;

        function drawNextFrame(){
          if(frame>totalFrames){
            recorder.stop();
            return;
          }
          const p=frame/totalFrames;
          const t=0.5-0.5*Math.cos(p*Math.PI);
          let scale=1.0,dx=0,dy=0,rotate=0;

          if(activeCfg){
            scale=activeCfg.scale_start+t*(activeCfg.scale_end-activeCfg.scale_start);
            const panX=activeCfg.pan_x_start+t*(activeCfg.pan_x_end-activeCfg.pan_x_start);
            const panY=activeCfg.pan_y_start+t*(activeCfg.pan_y_end-activeCfg.pan_y_start);
            dx=(canvas.width*(1-scale))/2+panX*canvas.width;
            dy=(canvas.height*(1-scale))/2+panY*canvas.height;
          }else if(motionKind==='pan_right'){
            scale=1.08;
            const pan=canvas.width*0.06;
            dx=-pan+2*pan*t;
            dy=(canvas.height*(1-scale))/2;
          }else if(motionKind==='pan_left'){
            scale=1.08;
            const pan=canvas.width*0.06;
            dx=pan-2*pan*t;
            dy=(canvas.height*(1-scale))/2;
          }else if(motionKind==='face_push'){
            scale=1.00+0.15*t;
            dx=(canvas.width*(1-scale))/2;
            dy=(canvas.height*(1-scale))*0.35;
          }else if(motionKind==='dynamic_drift'){
            scale=1.03+0.14*t;
            dx=-(canvas.width*0.05*t);
            dy=-(canvas.height*0.04*t);
            rotate=(Math.PI/180)*(-0.8+1.6*t);
          }else if(motionKind==='pull_center'){
            scale=1.12-0.10*t;
            dx=(canvas.width*(1-scale))/2;
            dy=(canvas.height*(1-scale))/2;
          }else{
            scale=1.00+0.12*t;
            dx=(canvas.width*(1-scale))/2;
            dy=(canvas.height*(1-scale))/2;
          }

          ctx.clearRect(0,0,canvas.width,canvas.height);
          ctx.save();
          if(rotate){
            ctx.translate(canvas.width/2,canvas.height/2);
            ctx.rotate(rotate);
            ctx.translate(-canvas.width/2,-canvas.height/2);
          }
          ctx.translate(dx,dy);
          ctx.scale(scale,scale);
          ctx.drawImage(img,0,0,canvas.width,canvas.height);
          ctx.restore();

          const grad=ctx.createRadialGradient(
            canvas.width/2,canvas.height/2,canvas.width*0.35,
            canvas.width/2,canvas.height/2,canvas.width*0.72
          );
          grad.addColorStop(0,'rgba(0,0,0,0)');
          grad.addColorStop(1,'rgba(0,0,0,0.3)');
          ctx.fillStyle=grad;
          ctx.fillRect(0,0,canvas.width,canvas.height);

          frame++;
          setTimeout(drawNextFrame,1000/(fps*2));
        }
        drawNextFrame();
      }catch(err){reject(err);}
    };
    img.onerror=()=>reject(new Error('Не удалось загрузить изображение кадра для анимации.'));
    img.src=imgSrc;
  });
}

async function uploadSceneVideoBlob(sceneId,blob,mimeType,options={}){
  const ext=(mimeType&&mimeType.includes('mp4'))||(blob.name&&blob.name.endsWith('.mp4'))?'video.mp4':'video.webm';
  const base64=await readFileAsBase64(blob);
  const payload={
    video:base64,
    filename:ext,
    source:options.source||'flow_manual',
    expected_scene_revision:options.expected_scene_revision,
    source_image_asset_id:options.source_image_asset_id,
    idempotency_key:options.idempotency_key
  };
  return await api(`/scenes/${sceneId}/video/import`,payload);
}

function showFlowInstructionsModal(scene){
  const container=modal(`Кадр ${scene.position}: Сюжетный контракт и инструкция Flow`);
  const loadingEl=el('p','Загрузка паспорта кадра...','loading-notice');
  container.append(loadingEl);

  api(`/scenes/${scene.id}/animation/passport`).then(passport=>{
    loadingEl.remove();
    const box=el('div',undefined,'flow-modal-box');

    if(passport.stale){
      const alertBox=el('div',undefined,'flow-alert-stale');
      alertBox.innerHTML=`⚠️ <b>Паспорт кадра устарел:</b> ${escapeHtml(passport.stale_reason)}<br><small>Рекомендуется сначала сгенерировать или обновить статичный кадр перед экспортом в Flow.</small>`;
      box.append(alertBox);
    }

    const secPassport=el('div',undefined,'flow-modal-section');
    secPassport.append(setIconLabel(el('h4'),'Паспорт анимации (Сюжетный контракт)','document'));
    const charsText=(passport.characters||[]).map(c=>`${c.name}${c.locked?' (портрет зафиксирован)':' (НЕТ ПОРТРЕТА)'}`).join(', ')||'Без персонажей';
    const propsText=(passport.active_props||[]).map(p=>`${p.name} (${p.state})`).join(', ')||'Без активного реквизита';

    secPassport.innerHTML+=`
      <div style="font-size:12px;display:flex;flex-direction:column;gap:6px;color:#cbd5e1;">
        <div><b>Цитата сценария:</b> <i>«${escapeHtml(passport.source_quote||'—')}»</i></div>
        <div><b>Драматическое действие (beat):</b> ${escapeHtml(passport.beat||'—')}</div>
        <div><b>Персонажи:</b> ${escapeHtml(charsText)}</div>
        <div><b>Локация и время:</b> ${escapeHtml(passport.location?.name||'—')} (${escapeHtml(passport.location?.time||'Day')})</div>
        <div><b>Реквизит:</b> ${escapeHtml(propsText)}</div>
        <div><b>Движение камеры:</b> <code>${escapeHtml(passport.camera_motion)}</code></div>
        <div style="background:rgba(0,0,0,0.25);padding:6px;border-radius:4px;margin-top:4px;">
          <b>Хронометраж микро-действий:</b><br>
          &bull; <b>0–2 с:</b> ${escapeHtml(passport.micro_actions['0_2s'])}<br>
          &bull; <b>2–5 с:</b> ${escapeHtml(passport.micro_actions['2_5s'])}<br>
          &bull; <b>5–8 с:</b> ${escapeHtml(passport.micro_actions['5_8s'])}
        </div>
      </div>
    `;
    box.append(secPassport);

    const secPrompt=el('div',undefined,'flow-modal-section');
    secPrompt.append(el('h4','✍ Готовый сюжетный промпт для Veo 3.1 Lite'));
    const txtArea=el('textarea',passport.prompt,'flow-prompt-textarea');
    secPrompt.append(txtArea);

    const copyRow=el('div',undefined,'flow-copy-row');
    const copyBtn=el('button','📋 Скопировать сюжетный промпт','btn primary flow-copy-btn');
    copyBtn.type='button';
    copyBtn.onclick=()=>{
      navigator.clipboard.writeText(txtArea.value).then(()=>{
        copyBtn.textContent='✅ Промпт скопирован!';
        setTimeout(()=>setIconLabel(copyBtn,'Скопировать сюжетный промпт','copy'),2500);
      });
    };
    const flowParamsInfo=el('span','Veo 3.1 Lite · Frames to Video: First · 16:9 · 5s · 10 кр.','flow-params-badge');
    flowParamsInfo.style.fontSize='11px';
    flowParamsInfo.style.color='#94a3b8';
    copyRow.append(copyBtn,flowParamsInfo);
    secPrompt.append(copyRow);
    box.append(secPrompt);

    const secFlow=el('div',undefined,'flow-modal-section');
    secFlow.append(el('h4','🚀 Инструкция по генерации в Google Flow'));

    const stepsList=el('ol',undefined,'flow-steps-list');
    for(const step of (passport.flow_instructions||[])){
      stepsList.append(el('li',step));
    }
    secFlow.append(stepsList);

    const flowBtnsRow=el('div',undefined,'flow-copy-row');
    flowBtnsRow.style.marginTop='12px';

    if(passport.source_image_asset_id){
      const dlLink=el('a',`⬇ Скачать кадр ${scene.position} (PNG)`,'btn secondary');
      dlLink.href=`/api/assets/${passport.source_image_asset_id}`;
      dlLink.download=`frame_${scene.position}_first_frame.png`;
      flowBtnsRow.append(dlLink);
    }

    const openFlowLink=setIconLabel(el('a',undefined,'btn secondary'),'Открыть Google Flow ↗');
    openFlowLink.href='https://flow.google.com';
    openFlowLink.target='_blank';
    openFlowLink.rel='noopener';
    flowBtnsRow.append(openFlowLink);

    const uploadMp4Btn=el('button','⬆ Загрузить готовый MP4','btn primary');
    uploadMp4Btn.type='button';
    uploadMp4Btn.onclick=()=>{
      dialog.close();
      triggerFlowMp4Upload(scene);
    };
    flowBtnsRow.append(uploadMp4Btn);

    secFlow.append(flowBtnsRow);
    box.append(secFlow);

    container.append(box);
  }).catch(err=>{
    loadingEl.textContent='Ошибка загрузки паспорта: '+err.message;
    loadingEl.className='error';
  });
}

function triggerFlowMp4Upload(scene){
  const input=document.createElement('input');
  input.type='file';
  input.accept='video/mp4,video/webm';
  input.onchange=()=>{
    if(input.files&&input.files[0]){
      showVideoConfirmModal(scene,input.files[0]);
    }
  };
  input.click();
}

function showVideoConfirmModal(scene,file){
  const container=modal(`Подтверждение импорта видео: Кадр ${scene.position}`);
  const box=el('div',undefined,'flow-modal-box');

  const question=el('p',undefined,'flow-confirm-question');
  question.style.fontSize='14px';
  question.style.fontWeight='bold';
  question.innerHTML=`Это видео для кадра ${escapeHtml(scene.position)}?`;

  const details=el('div');
  details.style.fontSize='12px';
  details.style.color='#cbd5e1';
  details.innerHTML=`
    <div><b>Сюжетное действие:</b> ${escapeHtml(scene.data?.beat||scene.data?.source_quote||'—')}</div>
    <div><b>Файл:</b> ${escapeHtml(file.name)} (${(file.size/(1024*1024)).toFixed(2)} МБ)</div>
  `;

  const video=document.createElement('video');
  video.controls=true;
  video.autoplay=true;
  video.loop=true;
  video.style.cssText='width:100%;max-height:320px;border-radius:8px;background:#000;margin:8px 0;';
  video.src=URL.createObjectURL(file);

  const warnExisting=scene.video_asset_id?el('p','⚠️ Этот кадр уже содержит видео. Импорт осознанно заменит текущий видеофайл.','flow-alert-stale'):null;

  const btnRow=el('div',undefined,'flow-copy-row');
  btnRow.style.marginTop='12px';

  const cancelBtn=el('button','Отмена','btn secondary');
  cancelBtn.type='button';
  cancelBtn.onclick=()=>dialog.close();

  const confirmBtn=el('button',`Подтвердить импорт в кадр ${scene.position}`,'btn primary');
  confirmBtn.type='button';
  confirmBtn.onclick=async()=>{
    confirmBtn.disabled=true;
    confirmBtn.textContent='Импорт и валидация видео...';
    try{
      await uploadSceneVideoBlob(scene.id,file,file.type,{
        source:'flow_manual',
        expected_scene_revision:scene.current_revision,
        source_image_asset_id:scene.active_generation_id||scene.asset_id
      });
      showNotice(`✅ Видео для кадра ${scene.position} успешно импортировано!`);
      dialog.close();
      await refresh(true);
    }catch(e){
      confirmBtn.disabled=false;
      confirmBtn.textContent=`Подтвердить импорт в кадр ${scene.position}`;
      alert('Ошибка импорта видео: '+(e.message||e));
    }
  };

  btnRow.append(cancelBtn,confirmBtn);

  box.append(question,details,video);
  if(warnExisting)box.append(warnExisting);
  box.append(btnRow);
  container.append(box);
}

async function runBatchKenBurns(scenes){
  showNotice(`🎬 Запуск 2.5D анимации ${scenes.length} кадров...`);
  for(let i=0;i<scenes.length;i++){
    const sc=scenes[i];
    const disp=sceneDisplayGeneration(sc);
    if(!disp?.asset_id)continue;
    showNotice(`🎬 Анимация кадра ${sc.position} (${i+1} из ${scenes.length})...`);
    try{
      const chosenPreset=sc.data?.animation?.ken_burns_preset||sc.data?.animation?.safe_crop?.actual_preset||'slow_zoom_in';
      const {blob,mimeType}=await renderKenBurnsVideoBlob(
        `/api/assets/${disp.asset_id}`,
        5,
        30,
        sc.data?.shot||sc.data?.beat||'',
        i,
        chosenPreset
      );
      await uploadSceneVideoBlob(sc.id,blob,mimeType,{
        source:'ken_burns',
        expected_scene_revision:sc.current_revision,
        source_image_asset_id:disp.asset_id
      });
    }catch(e){
      console.error('Animation error for scene',sc.position,e);
    }
  }
  showNotice(`✅ Анимация ${scenes.length} кадров успешно создана!`);
  await refresh(true);
}

async function handleBatchAnimate(strategy){
  let targetScenes=[];
  if(strategy==='all'||strategy==='smart_hybrid'){
    targetScenes=[...project.scenes];
  }else if(strategy==='every_2nd'){
    targetScenes=project.scenes.filter((_,idx)=>idx%2===0);
  }else if(strategy==='every_3rd'){
    targetScenes=project.scenes.filter((_,idx)=>idx%3===0);
  }else if(strategy==='first_40'){
    targetScenes=project.scenes.slice(0,40);
  }else if(strategy==='first_80'){
    targetScenes=project.scenes.slice(0,80);
  }
  const readyScenes=targetScenes.filter(s=>sceneDisplayGeneration(s)?.asset_id);
  if(!readyScenes.length){
    showNotice('Сначала сгенерируйте изображения для выбранных кадров.',true);
    return;
  }
  const bModal=modal('Пакетная 2.5D Ken Burns анимация');
  bModal.append(
    el('p',`Выбрано кадров для анимации: ${readyScenes.length} из ${targetScenes.length} доступных.`),
    el('p','Анимация создается прямо в браузере (Ken Burns Motion) мгновенно и без затрат GPU.','muted')
  );
  const actions=el('div',undefined,'inline-actions');
  actions.style.cssText='margin-top:16px;display:flex;flex-direction:column;gap:10px;';
  const btnKenBurns=button('Запустить 2.5D',async()=>{
    dialog.close();
    await runBatchKenBurns(readyScenes);
  },'primary');
  actions.append(btnKenBurns);
  bModal.append(actions);
}

async function animateSceneModal(scene){
  const disp=sceneDisplayGeneration(scene);
  if(!disp?.asset_id){
    showNotice('Сначала сгенерируйте изображение для этого кадра.',true);
    return;
  }
  const body=modal(`Анимация кадра ${scene.position}`);
  const animData=scene.data?.animation||{};
  const hasVideo=Boolean(scene.video_asset_id||animData.status==='completed');

  body.append(
    el('p',scene.data.beat||'Анимация выбранного кадра.')
  );

  if(hasVideo){
    const alertBox=el('div',undefined,'flow-modal-section');
    alertBox.style.cssText='display:flex;justify-content:space-between;align-items:center;background:rgba(16,185,129,0.12);border:1px solid rgba(16,185,129,0.4);border-radius:8px;padding:10px 12px;margin-bottom:12px;';
    const alertText=el('span',`🎬 Видео для кадра ${scene.position} уже создано (${animData.selected_engine==='ken_burns'?'2.5D':'Veo / Flow'}).`);
    alertText.style.fontSize='12.5px';
    alertText.style.color='#a7f3d0';
    const delBtn=button('🗑 Удалить анимацию',async()=>{
      dialog.close();
      try{
        await api(`/scenes/${scene.id}/delete_video`,{});
        showNotice(`Анимация кадра ${scene.position} удалена.`);
        await refresh(true);
      }catch(err){
        showNotice(`Ошибка удаления: ${err.message}`,true);
      }
    },'small-button');
    delBtn.dataset.testid=`modal-delete-video-${scene.position}`;
    alertBox.append(alertText,delBtn);
    body.append(alertBox);
  }

  // Section 1: 2.5D Ken Burns
  const kbSec=el('div',undefined,'flow-modal-section');
  kbSec.append(el('h4','2.5D Ken Burns · без кредитов'));
  const kbPresetSelect=el('select',undefined,'scene-motion-select');
  kbPresetSelect.dataset.testid=`modal-kb-preset-${scene.position}`;
  const presets=[
    {id:'gentle_push_in',label:'Мягкий наезд (12%)'},
    {id:'gentle_pull_back',label:'Мягкое отдаление (12%)'},
    {id:'slow_zoom_in',label:'Плавное приближение'},
    {id:'slow_pull_back',label:'Плавное отдаление'},
    {id:'slow_panorama',label:'Панорама слева направо'},
    {id:'subject_parallax',label:'Мягкий параллакс'},
    {id:'portrait_push_in',label:'Портретный наезд'},
    {id:'object_reveal',label:'Раскрытие детали'},
    {id:'balanced_two_shot',label:'Движение для двух персонажей'}
  ];
  const curKb=animData.ken_burns_preset||animData.safe_crop?.actual_preset||'slow_zoom_in';
  for(const p of presets){
    const opt=el('option',p.label);
    opt.value=p.id;
    opt.selected=curKb===p.id;
    kbPresetSelect.append(opt);
  }
  const kbLabel=el('label','Движение 2.5D: ','scene-motion-label');
  kbLabel.style.display='block';
  kbLabel.style.marginBottom='4px';
  kbSec.append(kbLabel,kbPresetSelect);

  const kbRunBtn=button('Запустить 2.5D',async()=>{
    dialog.close();
    showNotice(`🎬 Создаю 2.5D видео для кадра ${scene.position}...`);
    try{
      const {blob,mimeType}=await renderKenBurnsVideoBlob(
        `/api/assets/${disp.asset_id}`,
        5,
        30,
        scene.data?.shot||scene.data?.beat||'',
        scene.position,
        kbPresetSelect.value
      );
      await uploadSceneVideoBlob(scene.id,blob,mimeType,{
        source:'ken_burns',
        expected_scene_revision:scene.current_revision,
        source_image_asset_id:disp.asset_id
      });
      showNotice(`✅ Кадр ${scene.position} успешно анимирован в 2.5D!`);
      await refresh(true);
    }catch(err){
      showNotice(`Ошибка анимации: ${err.message}`,true);
    }
  },'primary');
  kbRunBtn.style.marginTop='10px';
  kbRunBtn.dataset.testid=`modal-run-kb-${scene.position}`;
  kbSec.append(kbRunBtn);
  body.append(kbSec);

  // Section 2: Veo 3.1 Lite
  const veoSec=el('div',undefined,'flow-modal-section');
  veoSec.style.marginTop='12px';
  veoSec.append(el('h4','Veo 3.1 Lite · Google Flow'));
  const veoMotionSelect=el('select',undefined,'scene-motion-select');
  veoMotionSelect.dataset.testid=`modal-veo-motion-${scene.position}`;
  const motions=[
    {id:'subtle',label:'Плавное движение (subtle)'},
    {id:'dynamic',label:'Динамичное действие (dynamic)'},
    {id:'reaction',label:'Эмоция / реакция (reaction)'},
    {id:'pan',label:'Кинонаезд / панорама (pan)'}
  ];
  const curVeo=animData.camera_motion||'subtle';
  for(const m of motions){
    const opt=el('option',m.label);
    opt.value=m.id;
    opt.selected=curVeo===m.id;
    veoMotionSelect.append(opt);
  }
  const veoLabel=el('label','Камера Veo: ','scene-motion-label');
  veoLabel.style.display='block';
  veoLabel.style.marginBottom='4px';
  veoSec.append(veoLabel,veoMotionSelect);

  const veoBtnRow=el('div',undefined,'inline-actions');
  veoBtnRow.style.cssText='margin-top:10px;display:flex;gap:8px;flex-wrap:wrap;';
  const btnAnimateVeoModal=button('Запустить Veo · 10 кредитов',async()=>{
    dialog.close();
    const disp=sceneDisplayGeneration(scene);
    if(!disp?.asset_id){
      showNotice('Сначала сгенерируйте изображение для этого кадра.',true);
      return;
    }
    showNotice(`✨ Отправляю кадр ${scene.position} в Veo 3.1 Lite...`);
    try{
      await api(`/scenes/${scene.id}/animation/queue_veo`,{
        camera_motion:veoMotionSelect.value
      });
      let bridgeConnected=false;
      try{
        const flowStatus=await api('/flow/status');
        if(flowStatus&&flowStatus.connected){
          bridgeConnected=true;
          await api('/flow/command',{
            command:'animate_scene',
            scene_id:scene.id
          });
        }
      }catch(_){}
      if(bridgeConnected){
        showNotice(`✨ Кадр ${scene.position}: анимация отправлена в Google Flow (Veo 3.1 Lite)!`);
      }else{
        showNotice(`✨ Кадр ${scene.position}: поставлен в очередь Veo (10 кр.)!`);
      }
      await refresh(true);
    }catch(err){
      showNotice(`Ошибка запуска Veo: ${err.message}`,true);
    }
  },'primary');
  btnAnimateVeoModal.dataset.testid=`modal-btn-animate-veo-${scene.position}`;

  const openPassportBtn=button('Сюжетный паспорт',()=>{
    dialog.close();
    showFlowInstructionsModal(scene);
  },'secondary');
  openPassportBtn.dataset.testid=`modal-open-veo-passport-${scene.position}`;

  const uploadFlowBtn=button('⬆ Загрузить MP4',()=>{
    dialog.close();
    triggerFlowMp4Upload(scene);
  },'secondary');
  uploadFlowBtn.dataset.testid=`modal-upload-veo-mp4-${scene.position}`;

  veoBtnRow.append(btnAnimateVeoModal,openPassportBtn,uploadFlowBtn);
  veoSec.append(veoBtnRow);
  body.append(veoSec);
}
function renderQueue(){const queueGenerations=project.generations.filter(g=>!g.purpose.startsWith('edit_'));renderHead('Состояние генерации');const box=workspace('Очередь задач','◌'),controls=batchControls(true),list=el('div',undefined,'queue-list');if(controls){box.append(controls,el('p','Пауза завершит сохранение текущего кадра и остановит следующие задачи.','muted'));}if(!queueGenerations.length)list.append(el('p','Задач пока нет.','muted'));for(const generation of [...queueGenerations].reverse()){const item=el('div',undefined,'queue-item'),scene=project.scenes.find(s=>s.id===generation.scene_id),subject=project.characters.find(c=>c.id===generation.character_id),location=project.locations?.find(item=>item.id===generation.location_id),prop=project.props?.find(item=>item.id===generation.prop_id),title=scene?`Кадр ${scene.position}`:subject?subject.name:location?`Эталон: ${location.name}`:prop?`Эталон: ${prop.name}`:'Разбор сценария',copy=el('div'),failed=Boolean(generation.error);copy.append(el('strong',title),el('div',failed?generation.error:(generation.progress.stage||generation.purpose),failed?'error':'muted'));if(isActiveGeneration(generation))copy.append(progressMeter(generation,true));item.append(copy,el('span',labels[generation.state]||generation.state,generation.state==='failed'?'error':''));list.append(item);}box.append(list);main.append(box);}
function renderExport(){
  renderHead('Монтаж и сохранение ролика');
  const holder=el('div'),epoch=montageRenderId,projectId=project.id;
  main.append(holder);montageProjectId=projectId;
  montageReady=mountMontage(holder,{project,api,downloadZip:downloadExport,notice:showNotice}).then(async editor=>{
    if(epoch!==montageRenderId){editor.dispose();return;}
    montageView=editor;
    try{
      const voice=await api(`/projects/${projectId}/voice`);
      if(epoch!==montageRenderId||montageView!==editor)return;
      const chosen=voice.tracks.find(track=>track.id===voice.selected_asset_id);
      if(chosen)void editor.applyVoiceTrack({asset_id:chosen.id,duration_ms:chosen.duration_ms,name:chosen.name},undefined,{addScenes:true}).catch(error=>{if(epoch===montageRenderId)showNotice(error.message,true);});
    }catch(error){if(epoch===montageRenderId)showNotice(error.message,true);}
  }).catch(error=>{
    if(epoch===montageRenderId){montageProjectId=null;holder.textContent=error.message;showNotice(error.message,true);}
  });
}
// Check first (errors become a notice), then let the browser's own download
// manager save the archive straight to disk: large projects no longer break.
async function downloadExport(){const checked=await api('/export/'+current+'?check=1');const link=el('a');link.href='/api/export/'+current;link.download='';document.body.append(link);link.click();link.remove();showNotice(`Архив из ${checked.scenes} кадров собирается. Скачивание начнётся само, на большом проекте через минуту-другую.`);}



let flowLinkSection;
let flowLinkSignature;
async function refreshFlowLink(){
  const state=await api('/flow-link');
  if(currentSettings)Object.assign(currentSettings,{flow_project_url:state.primary,flow_backup_project_url:state.backup,flow_extra_project_urls:state.extra});
  if(!flowLinkSection?.isConnected)return;
  const signature=JSON.stringify(state);
  if(signature===flowLinkSignature)return;
  flowLinkSignature=signature;
  const section=flowLinkSection;
  section.replaceChildren(el('h3','Мост Google Flow','settings-subtitle'),
    el('p','1. Откройте инструмент и добавьте его в свой аккаунт Flow.'),
    button('↗ Открыть инструмент MirageBridge',()=>window.open(SHARED_FLOW_TOOL,'_blank','noopener'),'small-button'),
    el('p','2. Откройте добавленный инструмент в своём проекте Flow.'),
    el('p','3. Mirage запомнит этот проект.'),
    el('p',state.primary
      ? (state.automatic?'Мост связан автоматически: ':'Мост связан: ')+
        (state.primary.match(/\/project\/([^/]+)/)?.[1]??state.primary)
      : 'Ещё не связан.'));
  if(state.candidate){
    const projectOf=url=>String(url||'').match(/\/project\/([^/]+)/)?.[1];
    const sameProject=projectOf(state.candidate)&&projectOf(state.candidate)===projectOf(state.primary);
    section.append(el('p',(sameProject?'Открыт другой инструмент в этом же проекте Flow: ':'Обнаружен мост в другом проекте Flow: ')+state.candidate));
    section.append(el('p','Для одного аккаунта держите открытой одну вкладку с мостом. Вкладки других аккаунтов не мешают.','muted'));
    const places=[['primary','Сделать основным'],['backup',state.backup?'Заменить резервный':'Сделать резервным']];
    if(state.backup&&!state.full)places.push(['add',`Добавить аккаунтом ${state.extra.length+3}`]);
    for(const [role,label] of places){
      section.append(button(label,async()=>{await api('/flow-link',{role,url:state.candidate});await refreshFlowLink();},'small-button'));
    }
  }
  section.append(button('Настроить аккаунты Flow',configureFlowBridges,'small-button'));
}
function mountFlowLinkSettings(body){
  flowLinkSection=el('section',undefined,'text-settings ff-settings-card');
  flowLinkSection.append(el('h3','Мост Google Flow'),el('p','Проверяется связь…'));
  body.append(flowLinkSection);
  flowLinkSignature=null;
  refreshFlowLink().catch(error=>showNotice(error.message,true));
}
const gitInstallCommand='winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements';
const gitDownload='https://git-scm.com/download/win';
const updateBanner=el('section',undefined,'notice frameforge-update');
updateBanner.hidden=true;
updateBanner.setAttribute('role','status');
const updateAction=async control=>{
  control.disabled=true;
  try{
    await montageView?.prepareMaintenance?.();
    const result=await api('/updates/apply',{});
    updateBanner.replaceChildren(el('span',result.message));
    updateBanner.hidden=false;
    showNotice(result.message);
    return result;
  }finally{control.disabled=false;}
};
function showUpdateBanner(state){
  updateBanner.replaceChildren();
  if(state.restart_required){
    updateBanner.hidden=false;
    updateBanner.append(el('span','Обновление установлено. Перезапустите Mirage.'));
    return;
  }
  updateBanner.hidden=!state.available||state.mode!=='clone'||localStorage.getItem('frameforge.update.later')===state.latest;
  if(updateBanner.hidden)return;
  const update=button('Обновить',()=>updateAction(update),'primary');
  updateBanner.append(el('strong','Доступна версия '+state.latest+'. '),
    el('span',state.notes?'Что нового: '+state.notes:''),
    update,button('Позже',()=>{
      localStorage.setItem('frameforge.update.later',state.latest);
      updateBanner.hidden=true;
    },'small-button'));
}
async function checkUpdateBanner(){
  showUpdateBanner(await api('/updates/status'));
}
function mountUpdateSettings(body){
  const section=el('section',undefined,'text-settings ff-settings-card');
  section.append(el('h3','Обновления','settings-subtitle'),el('p','Проверка версии…'));
  body.append(section);
  function renderUpdate(state){
    if(!section.isConnected||!dialog.open)return;
    showUpdateBanner(state);
    const changelog=el('a','Что нового');
    Object.assign(changelog,{href:state.changelog,target:'_blank',rel:'noopener'});
    const check=button('Проверить сейчас',async()=>{
      check.disabled=true;
      try{renderUpdate(await api('/updates/check',{}));}finally{check.disabled=false;}
    },'small-button');
    section.replaceChildren(el('h3','Обновления','settings-subtitle'),
      el('p','Текущая версия: '+state.current),
      el('p','Версия на GitHub: '+(state.latest||'не определена')),
      el('p','Последняя проверка: '+(state.checked_at?new Date(state.checked_at).toLocaleString():'ещё не выполнялась')),
      el('p',state.git?'Git установлен ('+state.git.replace('git version ','')+')':'Для обновлений нужен Git'),
      check,changelog);
    if(state.check_error)section.append(el('p',state.check_error));
    if(state.mode==='zip')section.append(el('p','Обновления работают для установки через Git. Выполните git clone https://github.com/akudmaxgod/FrameForge.git и запустите Install.ps1.'));
    if(state.mode==='developer')section.append(el('p','Режим разработчика: обновления выпускаются командой Publish.ps1.'));
    if(state.restart_required)section.append(el('p','Обновление установлено. Перезапустите Mirage.'));
    else if(state.mode==='clone'&&state.available){
      const update=button('Обновить',async()=>{await updateAction(update);renderUpdate(await api('/updates/status'));},'primary');
      section.append(update);
    }
    if(!state.git){
      const installer=el('a','Скачать установщик Git');
      Object.assign(installer,{href:gitDownload,target:'_blank',rel:'noopener'});
      const install=button('Установить Git',async()=>{await api('/updates/install-git',{});renderUpdate(await api('/updates/status'));},'small-button');
      install.disabled=!state.winget||state.install_status==='running';
      section.append(install,installer,el('p','Установите Git с настройками по умолчанию и перезапустите Mirage.'),
        el('code',gitInstallCommand),button('Скопировать',()=>navigator.clipboard.writeText(gitInstallCommand),'small-button'));
      if(!state.winget)section.append(el('p','winget недоступен.'));
    }
    if(state.install_status==='running'){
      section.append(el('p','Идёт установка Git…'));
      setTimeout(()=>{if(section.isConnected&&dialog.open)api('/updates/status').then(renderUpdate).catch(error=>showNotice(error.message,true));},2000);
    }
    if(state.install_status==='failed')section.append(el('p','Установка завершилась с ошибкой. Проверьте окно winget или установите Git вручную.'));
    if(state.install_status==='completed')section.append(el('p',state.git?'Git установлен.':'Установщик завершён. Перезапустите FrameForge, чтобы проверить Git.'));
  }
  api('/updates/status').then(renderUpdate).catch(error=>showNotice(error.message,true));
}

function mountComponents(body){
  const section=el('section',undefined,'text-settings ff-settings-card');
  section.append(el('h3','Компоненты'),el('p','Проверяю файлы…'));
  body.append(section);
  const format=bytes=>new Intl.NumberFormat('ru',{maximumFractionDigits:1}).format(bytes/1048576)+' МиБ';
  async function draw(verify=false){
    const state=await api('/components/status'+(verify?'?verify=1':''));
    if(!section.isConnected)return;
    const {profile}=state, running=state.install==='running';
    const devices={cuda:'CUDA',cpu:'процессор'};
    section.replaceChildren(el('h3','Компоненты'),
      el('p',profile.gpu+(profile.memory_mib?' · '+profile.memory_mib+' МиБ':'')+
        (profile.driver?' · драйвер '+profile.driver:'')),
      el('p','Экспорт: '+devices[profile.export]+(profile.export==='cpu'?' (медленнее)':' / NVENC')+
        '. Голос и смысловая подгонка: '+devices[profile.voice]+'.'));
    const cloud=el('input');cloud.type='checkbox';cloud.checked=state.gemini_visual_review;
    cloud.addEventListener('change',()=>api('/settings',{gemini_visual_review:cloud.checked})
      .catch(error=>{cloud.checked=!cloud.checked;showNotice(error.message,true);}));
    const optIn=el('label',undefined,'ff-check');optIn.append(cloud,el('span','Проверять сохранённые превью стока через Gemini (нужен ключ Google)'));
    section.append(optIn);
    if(profile.driver_update){
      const link=el('a','Обновить драйвер NVIDIA до '+profile.min_driver+' или новее');
      Object.assign(link,{href:'https://www.nvidia.com/Download/index.aspx',target:'_blank',rel:'noopener'});
      section.append(link);
    }
    const labels={installed:'установлен',not_installed:'не установлен',broken:'нужна переустановка'};
    const components=el('div',undefined,'settings-components');
    for(const [id,name] of [['voice','Голос'],['faces','Проверка лиц персонажей']]){
      const part=state[id];
      const install=button(part.status==='not_installed'?'Установить':'Переустановить',async()=>{
        const confirm=id!=='faces'||window.confirm('Веса InsightFace buffalo_l предназначены для некоммерческих исследований. Установить?');
        if(confirm){await api('/components/install',{component:id,confirm});await draw();}
      },'small-button');
      const remove=button('Удалить',async()=>{
        if(window.confirm('Удалить файлы компонента «'+name+'» из папки установки?')){
          await api('/components/remove',{component:id,confirm:true});await draw();
        }
      },'small-button');
      install.disabled=running;
      remove.disabled=running||part.status==='not_installed';
      remove.classList.add('settings-danger');
      const component=el('div',undefined,'settings-component');
      component.append(el('h4',name),el('p',labels[part.status]+' · '+format(part.bytes)),install,remove);
      components.append(component);
    }
    section.append(components);
    if(state.legacy.length){
      const list=el('ul');
      for(const item of state.legacy)list.append(el('li',item.path+' · '+format(item.bytes)));
      const remove=button('Удалить неиспользуемые модели',async()=>{
        const summary=state.legacy.map(item=>item.path+' · '+format(item.bytes)).join('\n');
        if(window.confirm('Удалить следующие каталоги?\n'+summary)){
          await api('/components/remove',{component:'legacy',paths:state.legacy.map(item=>item.path),confirm:true});
          await draw();
        }
      },'small-button');
      remove.disabled=running;
      remove.classList.add('settings-danger');
      section.append(list,remove);
    }
    section.append(button('Проверить контрольные суммы',()=>draw(true),'small-button'));
    if(running){
      section.append(el('p','Устанавливаю компонент… Ход установки записывается в logs.'));
      setTimeout(()=>{if(dialog.open&&section.isConnected)draw().catch(error=>showNotice(error.message,true));},2500);
    }else if(state.install==='failed')section.append(el('p','Установка завершилась с ошибкой. Журнал находится в logs.'));
    else if(state.install==='completed')section.append(el('p','Установка завершена. Перезапустите Mirage.'));
  }
  draw().catch(error=>showNotice(error.message,true));
}
function openSetup(){
  const body=modal('Первый запуск Mirage');body.classList.add('ff-setup');
  const key=field('Ключ DeepSeek','');
  key.input.type='password';
  const link=(label,url)=>{const anchor=el('a',label);Object.assign(anchor,{href:url,target:'_blank',rel:'noopener'});return anchor;};
  body.append(el('h3','1. Подключите DeepSeek'),link('Получить ключ DeepSeek','https://platform.deepseek.com/api_keys'),
    key.box,button('Проверить и сохранить ключ',async()=>{
      await api('/setup/deepseek',{key:key.input.value.trim()});key.input.value='';showNotice('Ключ DeepSeek проверен.');
    },'small-button'),el('h3','2. Установите расширение и мост'),
    link('Tampermonkey для Chrome и Edge','https://www.tampermonkey.net/'),link('Установить мост FrameForge','/frameforge-flow-v1.user.js'),
    el('h3','3. Откройте инструмент Google Flow'),link('↗ Открыть инструмент MirageBridge',SHARED_FLOW_TOOL),
    el('p',FLOW_TOOL_HINT),el('h3','4. Проверьте компоненты'));
  mountComponents(body);
}
async function settings(){
  const body=modal('Настройки Mirage','mirage-settings-title'),heading=body.firstElementChild;
  const config=await api('/settings'),fields={};
  if(!dialog.open||body.firstElementChild!==heading)return;
  mountUpdateSettings(body);
  mountComponents(body);
  mountFlowLinkSettings(body);
  fields.google_api_key=field('Ключ Google для Gemini (необязательно)','');
  fields.google_api_key.input.type='password';
  body.append(fields.google_api_key.box);
  body.append(button('Мастер первого запуска',openSetup,'small-button'));
  
  const textSection=el('div',undefined,'text-settings');
  textSection.append(el('h3','Анализ сценария (DeepSeek Flash)','settings-subtitle'));

  fields['deepseek_api_key']=field('DeepSeek API Key', '');
  fields['deepseek_api_key'].input.type='password';
  fields['deepseek_api_key'].input.autocomplete='new-password';
  fields['deepseek_api_key'].input.placeholder=config.deepseek_key_configured?'Ключ сохранён (из .env или настроек); оставьте пустым, чтобы сохранить':'sk-...';

  const dsHint=el('p','Используется модель deepseek-flash: 2 логических прохода (реестр сущностей и сцены), кэширование по SHA-256 текста. Ключ также считывается из .env.','muted');
  textSection.append(fields['deepseek_api_key'].box, dsHint);
  const voiceSection=el('section',undefined,'text-settings ff-settings-card');
  const voiceKey=field('VoiceGen API Key','');
  fields.voicegen_api_key=voiceKey;
  voiceKey.input.type='password';
  voiceKey.input.autocomplete='new-password';
  voiceKey.input.placeholder=config.voicegen_key_configured?'Ключ сохранён…':'Введите ключ VoiceGen';
  voiceSection.append(el('h3','Озвучка VoiceGen'),voiceKey.box);
  body.append(voiceSection);
  const nicheSection=el('section',undefined,'text-settings ff-settings-card');
  const nicheKey=field('Ключ YouTube Data API','');
  fields.niche_api_key=nicheKey;
  nicheKey.input.type='password';
  nicheKey.input.autocomplete='new-password';
  nicheKey.input.placeholder=config.niche_key_configured?'Ключ сохранён. Оставьте поле пустым, чтобы сохранить его.':'Введите ключ YouTube Data API';
  nicheSection.append(el('h3','Поиск ниш'),nicheKey.box);
  body.append(nicheSection);
  body.append(textSection);

  const reviewSection=el('div',undefined,'text-settings');
  reviewSection.append(el('h3','Проверка сцен и бесплатная очередь','settings-subtitle'));
  const queueEnabled=el('input');queueEnabled.type='checkbox';queueEnabled.checked=config.google_queue_enabled===true;
  const queueLabel=el('label',undefined,'ff-check');queueLabel.append(queueEnabled,el('span','Сохранять проверки Gemini в бесплатной очереди'));
  const contractEnabled=el('input');contractEnabled.type='checkbox';contractEnabled.checked=config.source_contract_enabled===true;
  const contractLabel=el('label',undefined,'ff-check');contractLabel.append(contractEnabled,el('span','Использовать точные цитаты и единое задание сцены'));
  const castSection=el('div',undefined,'text-settings');
  castSection.append(el('h3','Люди в кадрах','settings-subtitle'));
  const realPeople=el('input');realPeople.type='checkbox';realPeople.checked=config.real_people_enabled!==false;realPeople.dataset.testid='real-people-enabled';
  const realPeopleLabel=el('label',undefined,'ff-check');realPeopleLabel.append(realPeople,el('span','Рисовать реальных людей с их настоящими лицами'));
  const frameCast=el('input');frameCast.type='checkbox';frameCast.checked=config.analysis_frame_cast!==false;frameCast.dataset.testid='analysis-frame-cast';
  const frameCastLabel=el('label',undefined,'ff-check');frameCastLabel.append(frameCast,el('span','Определять людей в каждом кадре через DeepSeek'));
  castSection.append(frameCastLabel,el('p','Включено: при разборе DeepSeek отдельно отмечает, где в истории меняются люди и место, а Мираж ведёт их от кадра к кадру и перепроверяет спорные места. Если с этим шагом разбор стоил бы больше 4 центов, шаг сокращается: кадры, на которые денег не хватило, определяются по словам текста. Выключено: это определяется бесплатно по словам текста, с ошибками.','muted'));
  castSection.append(realPeopleLabel,el('p','Включено: исторические личности из сценария (писатели, политики, учёные) получают свою настоящую внешность, фото можно взять из Википедии. Выключено: все персонажи — вымышленные лица, без сходства с известными людьми.','muted'));
  body.append(castSection);
  reviewSection.append(queueLabel,contractLabel,el('p','Очередь использует подтверждённые бесплатные квоты. Точные цитаты и задание сцены работают отдельно. Автоматическая оценка изображений, эталонов и конечных промптов отменена. Для анимации используется выбранное готовое изображение; отдельное утверждение не требуется.','muted'));
  body.append(reviewSection);



  const flowSection=el('div',undefined,'google-settings');
  flowSection.append(
    el('h3','Google Flow (Браузерная генерация)','settings-subtitle'),
    el('p','Для генерации изображений через Google Flow используется ваша подписка на flow.google.com.','muted')
  );
  const flowModelBox=el('label');
  flowModelBox.append(el('span','Модель изображений Flow'));
  const flowModelSelect=el('select');
  for(const model of ['🍌 Nano Banana 2 Lite','🍌 Nano Banana 2','🍌 Nano Banana Pro']){
    const option=el('option',model);option.value=model;flowModelSelect.append(option);
  }
  flowModelSelect.value=config.flow_image_model || '🍌 Nano Banana 2';
  flowModelBox.append(flowModelSelect);

  flowSection.append(flowModelBox, el('p','Генерация через Flow работает через подключённый MirageBridge; отдельный API key не требуется.','muted'));
  body.append(flowSection);

  const stockSection=el('div',undefined,'stock-settings');
  stockSection.append(el('h3','Источники материалов (Pixabay)','settings-subtitle'));

  fields['pixabay_api_key']=field('Pixabay API Key', '');
  fields['pixabay_api_key'].input.type='password';
  fields['pixabay_api_key'].input.autocomplete='new-password';
  fields['pixabay_api_key'].input.placeholder=config.pixabay_key_configured?'Ключ сохранён в защищённом хранилище (DPAPI); введите новый для замены':'Введите ключ из pixabay.com/api/docs/';

  const stockStatusBox=el('div');
  stockStatusBox.style.cssText='margin:8px 0;font-size:12px;line-height:1.4;';

  const stockBtns=el('div');
  stockBtns.style.cssText='display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;align-items:center;';

  const checkBtn=button('Проверить подключение',async()=>{
    checkBtn.disabled=true;
    stockStatusBox.textContent='Проверка подключения к Pixabay...';
    stockStatusBox.style.color='#94a3b8';
    try{
      const enteredKey=fields['pixabay_api_key'].input.value.trim();
      const res=await api('/stock/pixabay/check',enteredKey?{key:enteredKey}:{});
      if(res.ok){
        stockStatusBox.style.color='#4ade80';
        stockStatusBox.textContent='✓ ' + (res.message || 'Подключение успешно!') + ' (Лимит: ' + (res.remaining !== undefined ? res.remaining : '?') + '/' + (res.limit !== undefined ? res.limit : '?') + ' в минуту)';
      }else{
        stockStatusBox.style.color='#f87171';
        stockStatusBox.textContent='✗ ' + (res.error || 'Ошибка проверки ключа');
      }
    }catch(e){
      stockStatusBox.style.color='#f87171';
      stockStatusBox.textContent='✗ Ошибка: ' + e.message;
    }finally{
      checkBtn.disabled=false;
    }
  });

  const deleteKeyBtn=button('Удалить ключ',async()=>{
    if(!confirm('Удалить сохранённый ключ Pixabay?'))return;
    deleteKeyBtn.disabled=true;
    try{
      await api('/stock/pixabay/key/delete',{});
      config.pixabay_key_configured=false;
      fields['pixabay_api_key'].input.value='';
      fields['pixabay_api_key'].input.placeholder='Введите ключ из pixabay.com/api/docs/';
      stockStatusBox.style.color='#fbbf24';
      stockStatusBox.textContent='Ключ Pixabay удалён.';
      deleteKeyBtn.remove();
    }catch(e){
      stockStatusBox.style.color='#f87171';
      stockStatusBox.textContent='Ошибка удаления: ' + e.message;
      deleteKeyBtn.disabled=false;
    }
  });

  deleteKeyBtn.classList.add('settings-danger');
  stockBtns.append(checkBtn);
  if(config.pixabay_key_configured){
    stockBtns.append(deleteKeyBtn);
  }

  const stockHint=el('p','Бесплатный ключ Pixabay позволяет искать и импортировать стоковые фото и видео без внешних платных подписок. Лимит: 100 запросов в минуту.','muted');

  stockSection.append(fields['pixabay_api_key'].box, stockStatusBox, stockBtns, stockHint);
  body.append(stockSection);

  body.append(button('Сохранить настройки',async()=>{
    const data={
      image_backend: currentSettings?.image_backend || 'flow',
      text_backend: 'deepseek',
      google_queue_enabled:queueEnabled.checked,
      source_contract_enabled:contractEnabled.checked,
      real_people_enabled:realPeople.checked,
      analysis_frame_cast:frameCast.checked,
      flow_image_model: flowModelSelect.value
    };
    for(const[key,item]of Object.entries(fields)){
      if(key==='job_timeout_seconds') data[key]=Number(item.input.value);
      else if(key==='deepseek_api_key'||key==='google_api_key'||key==='voicegen_api_key'||key==='niche_api_key'){
        if(item.input.value.trim()) data[key]=item.input.value.trim();
      }
      else if(key==='pixabay_api_key'){
        if(item.input.value.trim()) data[key]=item.input.value.trim();
      }
      else data[key]=item.input.value;
    }
    currentSettings=await api('/settings',data);
    showNotice('Настройки успешно сохранены.');
    dialog.close();
    render();
  },'primary'));
}

async function openChannelsModal(includeArchived=false){
  const body=modal('Каналы и стили');
  const chList=await refreshChannels(includeArchived);
  const headWrap=el('div');
  headWrap.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:16px;flex-wrap:wrap;gap:10px;';
  
  const createBtn=button('＋ Создать новый канал',()=>openChannelEditorModal(null),'primary','create-channel-btn');
  createBtn.style.cssText='width:auto;padding:8px 16px;';
  
  const filterLabel=el('label');
  filterLabel.style.cssText='display:inline-flex;align-items:center;gap:8px;font-size:13px;color:var(--dialog-secondary);cursor:pointer;margin:0;';
  const filterCheck=el('input');
  filterCheck.type='checkbox';
  filterCheck.checked=includeArchived;
  filterCheck.addEventListener('change',()=>openChannelsModal(filterCheck.checked));
  filterLabel.append(filterCheck,el('span','Показать архивные каналы'));
  headWrap.append(createBtn,filterLabel);
  body.append(headWrap);

  if(!chList.length){
    body.append(el('p','Каналы пока не созданы. Нажмите «Создать новый канал», чтобы настроить профиль стиля.','muted'));
    return;
  }

  const grid=el('div',undefined,'channel-grid');
  for(const ch of chList){
    const card=el('div',undefined,'channel-card'+(ch.is_archived?' archived':''));
    card.dataset.testid=`channel-card-${ch.slug||ch.id}`;
    const cardHead=el('div',undefined,'channel-card-head');
    const info=el('div');
    info.append(el('h3',ch.name,'channel-card-title'),el('div',ch.slug||ch.id,'channel-card-slug'));
    cardHead.append(info);
    if(ch.is_archived)cardHead.append(el('span','В архиве','channel-card-tag danger'));
    
    const meta=el('div',undefined,'channel-card-meta');
    const typeNames={stickman:'Стикмен',forgotten_cities:'Забытые города',realism:'Реализм',anime:'Аниме',comic:'Комикс','3d_render':'3D',cinematic:'Кино',illustration:'Иллюстрация'};
    meta.append(
      el('span',`Тип: ${typeNames[ch.profile_type]||ch.profile_type}`,'channel-card-tag'),
      el('span',`Версия: v${ch.active_version?.version_number||1}`,'channel-card-tag'),
      el('span',`Персонажей: ${ch.characters_count||ch.characters?.length||0}`,'channel-card-tag'),
      el('span',`Референсов: ${ch.references_count||ch.reference_assets?.length||0}`,'channel-card-tag')
    );
    
    if(ch.description){
      const desc=el('p',ch.description,'muted');
      desc.style.cssText='font-size:12px;margin:4px 0;';
      card.append(cardHead,meta,desc);
    }else{
      card.append(cardHead,meta);
    }

    const actions=el('div',undefined,'inline-actions');
    actions.style.cssText='margin-top:auto;padding-top:8px;border-top:1px solid var(--dialog-line);';
    actions.append(button('Настроить',()=>openChannelEditorModal(ch.id),'small-button',`edit-channel-${ch.id}`));
    actions.append(button('Дублировать',async()=>{
      await action(`/channels/${ch.id}/duplicate`,{name:`${ch.name} (Копия)`},'Канал дублирован');
      await refreshChannels();
      openChannelsModal(includeArchived);
    },'small-button',`dup-channel-${ch.id}`));
    
    if(!ch.is_archived){
      actions.append(button('В архив',async()=>{
        await action(`/channels/${ch.id}/archive`,{},'Канал отправлен в архив');
        await refreshChannels();
        openChannelsModal(includeArchived);
      },'small-button danger',`archive-channel-${ch.id}`));
    }else{
      actions.append(button('Восстановить',async()=>{
        await action(`/channels/${ch.id}/unarchive`,{},'Канал восстановлен');
        await refreshChannels();
        openChannelsModal(includeArchived);
      },'small-button',`unarchive-channel-${ch.id}`));
    }
    
    card.append(actions);
    grid.append(card);
  }
  body.append(grid);
}

async function openChannelEditorModal(channelId){
  if(!channelId){
    const body=modal('Создание нового канала');
    const nameF=field('Название канала','','input');
    const slugF=field('Slug (идентификатор)','','input');
    
    const typeLabel=el('label');
    typeLabel.append(el('span','Тип профиля'));
    const typeSelect=el('select');
    const typeOpts=[
      {id:'stickman',name:'Стикмен (2D Stickman)'},
      {id:'realism',name:'Фотореализм'},
      {id:'anime',name:'Аниме / Манга'},
      {id:'comic',name:'Комикс'},
      {id:'3d_render',name:'3D Рендер'},
      {id:'cinematic',name:'Кинематографичный'},
      {id:'illustration',name:'Иллюстрация'}
    ];
    for(const t of typeOpts){
      const o=el('option',t.name);o.value=t.id;typeSelect.append(o);
    }
    typeLabel.append(typeSelect);

    const descF=field('Описание канала','','textarea');
    const stylePromptF=field('Стилевой промпт (Style Prompt)','','textarea');
    const lineStyleF=field('Стиль линий контура (Line Style)','','input');
    const bgStyleF=field('Стиль фона (Background Style)','','input');

    const stickmanCheckLabel=el('label');
    stickmanCheckLabel.style.cssText='display:inline-flex;align-items:center;gap:8px;font-size:13px;margin:8px 0;';
    const stickmanCheck=el('input');
    stickmanCheck.type='checkbox';
    stickmanCheck.checked=true;
    stickmanCheckLabel.append(stickmanCheck,el('span','Создать стандартного персонажа Стикмен (канонический образ)'));

    typeSelect.addEventListener('change',()=>{
      if(typeSelect.value==='stickman'){
        stickmanCheck.checked=true;
        if(!lineStyleF.input.value)lineStyleF.input.value='Черные четкие линии контура 3-4px, минималистичная геометрия';
        if(!bgStyleF.input.value)bgStyleF.input.value='Упрощенный векторный градиентный фон';
      }
    });

    body.append(nameF.box,slugF.box,typeLabel,descF.box,stylePromptF.box,lineStyleF.box,bgStyleF.box,stickmanCheckLabel,button('Создать канал',async()=>{
      if(!nameF.input.value.trim())throw Error('Укажите название канала.');
      const res=await api('/channels',{
        name:nameF.input.value.trim(),
        slug:slugF.input.value.trim()||undefined,
        profile_type:typeSelect.value,
        description:descF.input.value,
        style_prompt:stylePromptF.input.value,
        line_style:lineStyleF.input.value,
        background_style:bgStyleF.input.value,
        init_stickman:stickmanCheck.checked
      });
      showNotice(`Канал «${res.name}» создан!`);
      await refreshChannels();
      openChannelEditorModal(res.id);
    },'primary'));
    return;
  }

  const ch=await api(`/channels/${channelId}`);
  const body=modal(`Настройка канала: ${ch.name}`);
  
  const backBtn=button('← Назад к списку каналов',()=>openChannelsModal(),'small-button');
  backBtn.style.cssText='margin-bottom:14px;';
  body.append(backBtn);

  // Section 1: Metadata
  const metaSec=el('div',undefined,'workspace-section');
  metaSec.append(el('h3','1. Основные параметры канала','workspace-title'));
  const nameF=field('Название канала',ch.name,'input');
  const slugF=field('Slug (идентификатор)',ch.slug||'','input');
  const descF=field('Описание',ch.description||'','textarea');
  metaSec.append(nameF.box,slugF.box,descF.box,button('Сохранить параметры канала',async()=>{
    await action(`/channels/${ch.id}/update`,{
      name:nameF.input.value.trim(),
      slug:slugF.input.value.trim()||undefined,
      description:descF.input.value
    },'Параметры канала сохранены');
    await refreshChannels();
    openChannelEditorModal(ch.id);
  },'small-button'));
  body.append(metaSec);

  // Section 2: Style Version
  const activeVer=ch.active_version||{};
  const verSec=el('div',undefined,'workspace-section');
  verSec.append(
    el('h3',`2. Стиль и правила (Текущая версия: v${activeVer.version_number||1})`,'workspace-title'),
    el('p','Сохранение изменений стиля создаёт новую неизменяемую версию (v'+((activeVer.version_number||1)+1)+'). Ранее созданные проекты останутся на своей версии, пока не будут обновлены.','muted')
  );
  
  const stylePromptF=field('Стилевой промпт (Style Prompt)',activeVer.style_prompt||'','textarea');
  const negPromptF=field('Отрицательный промпт (Negative Prompt)',activeVer.negative_prompt||'','textarea');
  const lineStyleF=field('Стиль линий контура (Line Style)',activeVer.line_style||'','textarea');
  const bgStyleF=field('Стиль фона (Background Style)',activeVer.background_style||'','textarea');
  const compRulesF=field('Правила композиции и ракурсов',activeVer.composition_rules||'','textarea');
  const colorPalF=field('Цветовая палитра',activeVer.color_palette||'','input');
  const animRulesF=field('Правила анимации (Veo / Video)',activeVer.animation_rules||'','textarea');
  
  verSec.append(
    stylePromptF.box,negPromptF.box,lineStyleF.box,bgStyleF.box,compRulesF.box,colorPalF.box,animRulesF.box,
    button('💾 Сохранить новую версию стиля',async()=>{
      await action(`/channels/${ch.id}/versions`,{
        style_prompt:stylePromptF.input.value,
        negative_prompt:negPromptF.input.value,
        line_style:lineStyleF.input.value,
        background_style:bgStyleF.input.value,
        composition_rules:compRulesF.input.value,
        color_palette:colorPalF.input.value,
        animation_rules:animRulesF.input.value
      },'Новая версия стиля успешно сохранена!');
      await refreshChannels();
      openChannelEditorModal(ch.id);
    },'primary')
  );
  body.append(verSec);

  // Section 3: Characters
  const charSec=el('div',undefined,'workspace-section');
  const charHead=el('div');
  charHead.style.cssText='display:flex;justify-content:space-between;align-items:center;margin-bottom:12px;';
  charHead.append(el('h3','3. Канонические персонажи канала','workspace-title'));
  const addCharBtn=button('＋ Добавить персонажа',()=>openChannelCharacterModal(ch.id,null),'small-button');
  charHead.append(addCharBtn);
  charSec.append(charHead);

  if(!ch.characters||!ch.characters.length){
    charSec.append(el('p','Канонические персонажи пока не добавлены.','muted'));
  }else{
    const charListWrap=el('div');
    charListWrap.style.cssText='display:flex;flex-direction:column;gap:8px;';
    for(const c of ch.characters){
      const cRow=el('div');
      cRow.style.cssText='display:flex;align-items:center;justify-content:space-between;padding:10px 14px;background:var(--dialog-panel);border:1px solid var(--dialog-line);border-radius:8px;';
      const cInfo=el('div');
      cInfo.append(
        el('strong',c.canonical_name),
        el('span',` · ${c.role==='main'?'Главный':'Второстепенный'} · v${c.active_version?.version_number||1}`, 'muted')
      );
      if(c.description){
        const cd=el('div',c.description,'muted');
        cd.style.cssText='font-size:12px;margin-top:2px;';
        cInfo.append(cd);
      }
      const cActions=el('div',undefined,'inline-actions');
      cActions.append(button('Редактировать',()=>openChannelCharacterModal(ch.id,c),'small-button'));
      cRow.append(cInfo,cActions);
      charListWrap.append(cRow);
    }
    charSec.append(charListWrap);
  }
  body.append(charSec);

  // Section 4: Reference Assets
  const refSec=el('div',undefined,'workspace-section');
  refSec.append(
    el('h3','4. Референсные ассеты канала','workspace-title'),
    el('p','Изображения-образцы для фиксации стиля персонажей и фонов.','muted')
  );

  const uploadWrap=el('div');
  uploadWrap.style.cssText='display:flex;align-items:center;gap:10px;margin-bottom:14px;flex-wrap:wrap;background:var(--dialog-panel);padding:12px;border-radius:8px;border:1px solid var(--dialog-line);';
  
  const charSelect=el('select');
  const allCharOpt=el('option','Общий стиль канала');
  allCharOpt.value='';
  charSelect.append(allCharOpt);
  for(const c of (ch.characters||[])){
    const opt=el('option',`Персонаж: ${c.canonical_name}`);
    opt.value=c.id;
    charSelect.append(opt);
  }

  const assetTypeSelect=el('select');
  const assetTypes=[
    {id:'character_front',name:'Вид спереди (Front)'},
    {id:'character_side',name:'Вид сбоку (Side)'},
    {id:'expression_sheet',name:'Эмоции / Мимика'},
    {id:'style_reference',name:'Референс стиля'},
    {id:'prop_reference',name:'Референс предмета'},
    {id:'location_reference',name:'Референс фона'}
  ];
  for(const at of assetTypes){
    const opt=el('option',at.name);opt.value=at.id;assetTypeSelect.append(opt);
  }

  const primaryCheckLabel=el('label');
  primaryCheckLabel.style.cssText='display:inline-flex;align-items:center;gap:6px;font-size:12px;margin:0;';
  const primaryCheck=el('input');
  primaryCheck.type='checkbox';
  primaryCheckLabel.append(primaryCheck,el('span','Основной (Primary)'));

  const fileInput=el('input');
  fileInput.type='file';
  fileInput.accept='image/*';
  fileInput.style.display='none';

  const uploadBtn=button('📁 Загрузить референс',()=>fileInput.click(),'small-button');
  fileInput.addEventListener('change',async()=>{
    if(!fileInput.files||!fileInput.files[0])return;
    try{
      showNotice('⏳ Загрузка референса канала...');
      const file=fileInput.files[0];
      const base64=await readFileAsBase64(file);
      await action(`/channels/${ch.id}/references`,{
        character_id:charSelect.value||null,
        asset_type:assetTypeSelect.value,
        image:base64,
        filename:file.name,
        is_primary:primaryCheck.checked
      },'Референс канала успешно загружен!');
      await refreshChannels();
      openChannelEditorModal(ch.id);
    }catch(err){
      showNotice(err.message,true);
    }
  });

  uploadWrap.append(charSelect,assetTypeSelect,primaryCheckLabel,fileInput,uploadBtn);
  refSec.append(uploadWrap);

  const refs=ch.reference_assets||[];
  if(!refs.length){
    refSec.append(el('p','Референсные изображения пока не загружены.','muted'));
  }else{
    const refGrid=el('div',undefined,'channel-ref-grid');
    for(const r of refs){
      const item=el('div',undefined,'channel-ref-item');
      const img=el('img',undefined,'channel-ref-thumb');
      img.src=`/api/channel_references/${r.id}`;
      img.alt=r.asset_type;
      img.loading='lazy';
      item.append(img);
      if(r.is_primary){
        item.append(el('span','★ Основной','channel-ref-primary'));
      }
      const foot=el('div',undefined,'channel-ref-footer');
      const typeShort=r.asset_type.replace('character_','');
      foot.append(el('span',typeShort,'muted'));
      const delBtn=button('✕',async()=>{
        await action(`/channels/${ch.id}/references/${r.id}`,undefined,'Референс удален');
        await refreshChannels();
        openChannelEditorModal(ch.id);
      },'small-button danger');
      delBtn.style.cssText='padding:1px 5px;font-size:10px;';
      foot.append(delBtn);
      item.append(foot);
      refGrid.append(item);
    }
    refSec.append(refGrid);
  }
  body.append(refSec);
}

function openChannelCharacterModal(channelId,char){
  const body=modal(char?`Редактирование: ${char.canonical_name}`:'Новый персонаж канала');
  const nameF=field('Имя персонажа (Canonical Name)',char?.canonical_name||'','input');
  
  const roleLabel=el('label');
  roleLabel.append(el('span','Роль персонажа'));
  const roleSelect=el('select');
  const roles=[
    {id:'main',name:'Главный герой (Main)'},
    {id:'supporting',name:'Второстепенный (Supporting)'},
    {id:'episodic',name:'Эпизодический (Episodic)'},
    {id:'antagonist',name:'Антагонист (Antagonist)'},
    {id:'narrator',name:'Рассказчик (Narrator)'}
  ];
  for(const r of roles){
    const opt=el('option',r.name);opt.value=r.id;opt.selected=char?.role===r.id;roleSelect.append(opt);
  }
  roleLabel.append(roleSelect);

  const descF=field('Описание роли и характера',char?.description||'','textarea');
  const appPromptF=field('Промпт внешности (Appearance Prompt)',char?.active_version?.appearance_prompt||char?.appearance_prompt||'','textarea');
  const negPromptF=field('Отрицательный промпт (Negative Prompt)',char?.negative_prompt||'','textarea');
  const wardrobeF=field('Правила одежды (Wardrobe Rules)',char?.active_version?.wardrobe_rules||'','textarea');
  const propF=field('Правила пропорций (Proportion Rules)',char?.active_version?.proportion_rules||'','textarea');
  const faceF=field('Правила лица и мимики (Face Rules)',char?.active_version?.face_rules||'','textarea');
  const colorF=field('Правила цветов (Color Rules)',char?.active_version?.color_rules||'','input');

  const backBtn=button('← Назад к каналу',()=>openChannelEditorModal(channelId),'small-button');
  backBtn.style.cssText='margin-bottom:12px;';

  body.append(
    backBtn,nameF.box,roleLabel,descF.box,appPromptF.box,negPromptF.box,wardrobeF.box,propF.box,faceF.box,colorF.box,
    button('Сохранить персонажа',async()=>{
      if(!nameF.input.value.trim())throw Error('Укажите имя персонажа.');
      await action(`/channels/${channelId}/characters`,{
        id:char?.id||undefined,
        canonical_name:nameF.input.value.trim(),
        role:roleSelect.value,
        description:descF.input.value,
        appearance_prompt:appPromptF.input.value,
        negative_prompt:negPromptF.input.value,
        wardrobe_rules:wardrobeF.input.value,
        proportion_rules:propF.input.value,
        face_rules:faceF.input.value,
        color_rules:colorF.input.value
      },'Персонаж канала сохранен');
      await refreshChannels();
      openChannelEditorModal(channelId);
    },'primary')
  );
}

async function openChannelUpdateModal(projectId){
  const diff=await api(`/projects/${projectId}/channel-update-preview`);
  const body=modal(`Обновление профиля канала: ${diff.channel_name}`);
  
  const info=el('p',`В канале «${diff.channel_name}» доступна новая версия стиля (v${diff.style_diff.new_version_number}). Вы можете обновить снимок профиля для этого проекта.`,'muted');
  
  const table=el('table',undefined,'diff-table');
  table.innerHTML=`
    <thead>
      <tr>
        <th>Параметр</th>
        <th>Текущая версия проекта (v${escapeHtml(diff.style_diff.old_version_number||'—')})</th>
        <th>Новая версия канала (v${escapeHtml(diff.style_diff.new_version_number)})</th>
      </tr>
    </thead>
    <tbody>
      <tr>
        <td><strong>Стилевой промпт</strong></td>
        <td class="diff-old">${escapeHtml(diff.style_diff.old_style_prompt||'—')}</td>
        <td class="diff-new">${escapeHtml(diff.style_diff.new_style_prompt||'—')}</td>
      </tr>
      <tr>
        <td><strong>Стиль линий</strong></td>
        <td class="diff-old">${escapeHtml(diff.style_diff.old_line_style||'—')}</td>
        <td class="diff-new">${escapeHtml(diff.style_diff.new_line_style||'—')}</td>
      </tr>
      <tr>
        <td><strong>Стиль фона</strong></td>
        <td class="diff-old">${escapeHtml(diff.style_diff.old_background_style||'—')}</td>
        <td class="diff-new">${escapeHtml(diff.style_diff.new_background_style||'—')}</td>
      </tr>
    </tbody>
  `;

  const affectedInfo=el('div');
  affectedInfo.style.cssText='margin:14px 0;padding:10px;background:var(--dialog-panel);border-radius:8px;border:1px solid var(--dialog-line);font-size:13px;';
  affectedInfo.append(el('strong',`Затронуто кадров в проекте: ${diff.affected_scenes_count}`));
  if(diff.affected_scenes_count>0){
    const sList=el('div',`Кадры: ${diff.affected_scenes.map(s=>`#${s.position}`).join(', ')}`,'muted');
    sList.style.cssText='margin-top:4px;font-size:12px;';
    affectedInfo.append(sList);
  }

  body.append(info,table,affectedInfo);

  if(diff.can_apply){
    body.append(button(`⚡ Применить новую версию (v${diff.style_diff.new_version_number})`,async()=>{
      await action(`/projects/${projectId}/channel-update-apply`,{target_version_id:diff.target_version_id},'Профиль канала успешно обновлен!');
      dialog.close();
      await refresh(true);
    },'primary','apply-channel-update-btn'));
  }else{
    body.append(el('p','Проект уже использует актуальную версию профиля канала.','success'));
  }
}

// Global Paste Event Listener (Ctrl + V)
window.addEventListener('paste', async (e) => {
  const items = e.clipboardData?.items;
  if (!items) return;
  for (const item of items) {
    if (item.type.indexOf('image') !== -1) {
      const blob = item.getAsFile();
      if (!blob) continue;
      showNotice('⏳ Загрузка изображения из буфера обмена...');
      try {
        const base64 = await readFileAsBase64(blob);
        if (lastHoveredCard && lastHoveredCard.type === 'character') {
          await action(`/characters/${lastHoveredCard.id}/upload`, { image: base64 }, 'Фото вставлено и зафиксировано как эталон персонажа.');
          return;
        }
        if (lastHoveredCard && lastHoveredCard.type === 'scene') {
          await action(`/scenes/${lastHoveredCard.id}/upload`, { image: base64 }, 'Кадр вставлен из буфера!');
          return;
        }
        // Fallback to first scene without image or selected subject
        const targetScene = project?.scenes.find(s => !sceneDisplayGeneration(s)?.asset_id) || project?.scenes[0];
        if (targetScene) {
          await action(`/scenes/${targetScene.id}/upload`, { image: base64 }, `Кадр ${targetScene.position} вставлен из буфера!`);
        } else if (selectedSubject) {
          await action(`/characters/${selectedSubject}/upload`, { image: base64 }, 'Портрет персонажа вставлен из буфера!');
        }
      } catch (err) {
        showNotice('Ошибка вставки: ' + err.message, true);
      }
      break;
    }
  }
});

projectSelect.addEventListener('change',async()=>{notice.textContent='';document.querySelector('#animation-completion')?.remove();document.querySelector('#animation-interrupted')?.remove();document.title='Mirage';window.scrollTo({top:0});replaceProjectURL(projectSelect.value||null);if(!projectSelect.value){resetDraft();return;}const pid=projectSelect.value;current=pid;project=null;view='studio';try{await activateProject(pid);if(current===pid)await refresh(true);}catch(error){showNotice(error.message,true);}});
document.querySelector('#new-button').addEventListener('click',resetDraft);
// A click in the progress window opens the project the same way as the list above does.
window.addEventListener('mirage-open-project',async event=>{
  const pid=event.detail;
  try{
    document.querySelector('[data-mode-target=stories]')?.click();
    if(pid===current)return;
    if(![...projectSelect.options].some(item=>item.value===pid))await listProjects();
    if(![...projectSelect.options].some(item=>item.value===pid))throw Error('Проект не найден. Возможно, он в корзине.');
    projectSelect.value=pid;projectSelect.dispatchEvent(new Event('change'));
  }catch(error){showNotice(error.message,true);}
});
function promptImportSettings(){const preset=STYLE_PRESETS.find(item=>item.id===selectedPreset);return {style:preset?.prompt||'',mode:selectedMode,aspect_ratio:selectedAspectRatio};}
function replaceProjectURL(pid){
  const url=new URL(location.href);
  if(pid)url.searchParams.set('project',pid);else url.searchParams.delete('project');
  history.replaceState(null,'',url);
}
function startPromptImport(){return openPromptImport({dialog,api,notice:showNotice,settings:promptImportSettings,onCreated:async created=>{current=created.id;project=created;view='studio';replaceProjectURL(created.id);await listProjects();render();}});}
function manageProjects(initial='projects',confirmId=null){return openProjectManager({api,currentId:current,initial,confirmId,notice:showNotice,
 prepareDelete:async pid=>{if(montageView&&montageProjectId===pid)await montageView.prepareMaintenance();},
 onChange:async change=>{if(change.deleted_id===current){resetDraft();replaceProjectURL(null);}await listProjects();},
 onOpen:async pid=>{current=pid;project=null;view='studio';await activateProject(pid);await listProjects();replaceProjectURL(pid);await refresh(true);}
});}
document.querySelector('#projects-button')?.addEventListener('click',()=>manageProjects());
const channelsBtn=document.querySelector('#channels-button');
if(channelsBtn)channelsBtn.addEventListener('click',()=>openChannelsModal().catch(error=>showNotice(error.message,true)));
document.querySelector('#finished-video-button').addEventListener('click', async ()=>{
  try {
    const {openFinishedVideo}=await import('/finished-video.mjs?v=c2pa-clear-1');
    openFinishedVideo(modal('Очистка готового MP4','existing-tool-title'),api);
  } catch(error) {showNotice(error.message,true);}
});
Promise.all([api('/settings'),api('/components/status')]).then(([config,components])=>{
  if(components.setup_configured&&!config.deepseek_key_configured&&!localStorage.getItem('frameforge.setup.shown')&&
      !dialog.open){
    localStorage.setItem('frameforge.setup.shown','1');
    openSetup();
  }
}).catch(()=>{});
document.querySelector('#settings-button').addEventListener('click',()=>settings().catch(error=>showNotice(error.message,true)));
document.querySelectorAll('.step').forEach(item=>item.addEventListener('click',()=>{view=item.dataset.view;render();}));
try{
  token=(await api('/session')).token;
  currentSettings=await api('/settings');
  await refreshChannels();
  await listProjects();
  if(currentSettings.settings_problem)modal('Настройки сброшены').append(el('p',currentSettings.settings_problem));
  const opening=new URLSearchParams(location.search),openingProject=opening.get('project');
  if(openingProject&&[...projectSelect.options].some(option=>option.value===openingProject)){
    current=openingProject;projectSelect.value=current;view=opening.get('view')==='export'?'export':'studio';await activateProject(current);await refresh(true);
  }
  render();
}catch(error){showNotice(error.message,true);}
document.querySelector('header')?.after(updateBanner);
checkUpdateBanner().catch(()=>{});
setInterval(()=>checkUpdateBanner().catch(()=>{}),60*60*1000);
let flowLinkPollRunning=false;
const flowStatusTimer=setInterval(()=>{
  if(currentSettings?.image_backend==='flow')void refreshFlowBridgeStatus();
  if(flowLinkPollRunning)return;
  flowLinkPollRunning=true;
  refreshFlowLink().catch(()=>{}).finally(()=>{flowLinkPollRunning=false;});
},3500);
const stopPaidPassWatch=watchPaidPassApprovals(api);
const projectRefreshTimer=setInterval(()=>{const watching=current&&animationRunFor(current)&&!animationRunFor(current).finished;if(current&&Date.now()>=autoRefreshAfter&&!dialog.open&&(watching||!editingField()))refresh().catch(error=>{if(!studioClosing)showNotice('Не удалось обновить: '+error.message,true);});},1000);

let studioClosing=false;
const closeStudioButton=document.querySelector('#close-studio-button');
closeStudioButton?.addEventListener('click',async()=>{
  if(studioClosing||!confirm('Закрыть Mirage? Текущая локальная генерация и экспорт будут прерваны.'))return;
  studioClosing=true;
  closeStudioButton.disabled=true;
  try{
    await montageView?.prepareMaintenance();
    const response=await api('/shutdown',{});
    if(response.status!=='shutting_down')throw Error('Сервер не подтвердил закрытие студии.');
  }catch(error){
    studioClosing=false;
    closeStudioButton.disabled=false;
    showNotice(error.message,true);
    return;
  }
  clearInterval(flowStatusTimer);
  clearInterval(projectRefreshTimer);
  stopPaidPassWatch();
  voiceStudio?.dispose();voiceStudio=null;voiceProjectId=null;
  montageRenderId++;
  montageView?.dispose();
  montageView=null;
  stopScenePreviews();
  current=null;
  project=null;
  if(dialog.open)dialog.close();
  document.querySelector('.topbar').inert=true;
  controls.hidden=true;
  notice.textContent='';
  const closed=el('section',undefined,'studio-closed');
  closed.setAttribute('role','status');
  closed.append(el('h1','Студия закрыта'),el('p','Чтобы продолжить работу, снова запустите Mirage.','muted'));
  main.replaceChildren(closed);
});

