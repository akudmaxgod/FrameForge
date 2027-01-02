// ==UserScript==
// @name FrameForge Flow Bridge (new)
// @namespace frameforge.local.bridge
// @version 0.1.192
// @match https://flow.google.com/project/*
// @match https://flow.google.com/u/*/project/*
// @grant GM_xmlhttpRequest
// @grant GM_getValue
// @grant GM_setValue
// @grant GM_deleteValue
// @grant GM_openInTab
// @connect 127.0.0.1
// @updateURL http://127.0.0.1:8765/frameforge-flow-v1.user.js
// @downloadURL http://127.0.0.1:8765/frameforge-flow-v1.user.js
// @noframes
// ==/UserScript==
(() => {
 'use strict';
 const CHANNEL='frameforge.bridge.v1';
 const STORE='ff-flow-v1-state';
 const BUILD='frameforge-userscript/0.1.192';
 // Flow adds /u/N when a Google account is selected. Resolve the project by
 // its route, never by a fixed segment (which would bind every account to N).
 const getFlowProjectId=(pathname=location.pathname)=>
  /^\/(?:u\/\d+\/)?project\/([^/]+)(?:\/|$)/.exec(pathname)?.[1]||null;
 const MAX_SCENE_RETRIES=1;
 const MAX_SDK_SCENE_RETRIES=2;
 const FLOW_BUSY_RETRY_DELAYS=[2000,4000,8000,15000,25000,35000];
 const SDK_PROFILE_FAILURE_LIMIT=2;
 const BRIDGE_STATE_VERSION=2;
 let peer=null, peerOrigin=null, running=false, pauseRequested=false;
 let runOptions=null, runFlowProject=null, pauseController=null;
 const pausingMessage='Пауза запрошена. Завершаю сохранение уже отправленных кадров.';
 const pausedMessage='Очередь на паузе. Можно продолжить с того же места.';
 const adapterReadyMessage='Инструмент Flow отвечает. Нажмите «Проверить связь», чтобы проверить привязку к FrameForge.';
 const RECOVERY_STORE='ff-flow-v1-recovery';
 const recoveryKey=flow=>`${RECOVERY_STORE}:${flow}`;
 // Two Google accounts of one browser work side by side: a check in one of
 // them must not stop the other. The first account keeps the old key.
 const flowAccountIndex=(String(typeof location==='undefined'?'':location.pathname||'').match(/^\/u\/(\d{1,2})\//)?.[1])||'0';
 const FLOW_RESTRICTION='ff-flow-v1-provider-hold'+(flowAccountIndex==='0'?'':':u'+flowAccountIndex);
 const restrictionMessage='Очередь на паузе. Flow предупредил о подозрительной активности или запросил проверку. Откройте Flow и завершите проверку. Очередь и результаты сохранены.';
 const flowRestriction=error=>[error?.message,error?.code,error?.cause,error?.flow?.message,error?.flow?.code,error?.flow?.cause,error]
  .some(value=>typeof value==='string'&&/подозрительн|необычн.{0,25}активност|(?:suspicious|unusual) activity|captcha|\b(?:PUBLIC_ERROR_UNUSUAL_ACTIVITY|UNUSUAL_ACTIVITY|SUSPICIOUS_ACTIVITY)\b/i.test(value));
 const currentRestriction=()=>GM_getValue(FLOW_RESTRICTION,null);
 // Flow asked this account to slow down: for the next hours it gets fewer frames at once and a rest after each batch.
 const FLOW_CAUTION='ff-flow-v1-caution'+(flowAccountIndex==='0'?'':':u'+flowAccountIndex);
 const CAUTION=[{images:4,rest:20000},{images:2,rest:30000},{images:1,rest:45000}],CAUTION_MS=12*3600*1000;
 const cautionLevel=()=>{const saved=GM_getValue(FLOW_CAUTION,null);return saved&&Date.now()<saved.until?Math.max(0,Math.min(CAUTION.length,saved.level||0)):0;};
 // The user may choose the normal pace in spite of that; the choice stays until switched back.
 // A warning still pauses the queue at any pace.
 const FLOW_PACE='ff-flow-v1-normal-pace'+(flowAccountIndex==='0'?'':':u'+flowAccountIndex);
 const normalPace=()=>GM_getValue(FLOW_PACE,false)===true;
 const caution=()=>normalPace()?null:CAUTION[cautionLevel()-1]||null;
 // The account has spent its allowance: waiting a minute does not help, the
 // other account does.
 const usageLimited=error=>error?.flow?.remoteReply===true&&!flowRestriction(error)&&
  /достигли лимита на использование|лимит (?:на использование|генераций|кредитов) исчерпан|usage limit|daily limit|quota exceeded|exceeded.{0,20}quota|out of credits|(?:not enough|insufficient) credits|недостаточно кредитов|\bRESOURCE_EXHAUSTED\b/i
   .test([error.flow.code,error.flow.message].join(' '));
 const flowRateLimited=error=>usageLimited(error)||error?.flow?.remoteReply===true&&!flowRestriction(error)&&
  (/^(?:429|RATE_LIMITED|RATE_LIMIT_EXCEEDED|TOO_MANY_REQUESTS)$/i.test(String(error.flow.code||''))||
   /достигли лимита на использование.{0,30}повторите попытку позже|too many requests|rate limit exceeded/i.test(error.flow.message||''));
 const flowBusy=error=>error?.flow?.remoteReply===true&&error.flow.code==='FLOW_BUSY';
 // Flow refuses a video at submission when the account's usage/credits are
 // spent. Nothing was generated, so the scene goes back to the queue and the
 // video run stops instead of retrying into the same refusal.
 const videoUsageLimit=error=>[error?.message,error?.code,error?.flow?.message,error?.flow?.code,error]
  .some(value=>typeof value==='string'&&/достигли лимита на использование|лимит (?:на использование|кредитов) исчерпан|недостаточно кредитов|usage limit|out of credits|(?:not enough|insufficient) (?:AI )?credits|закончились (?:бонусы|кредиты)|недостаточно бонусов|\bRESOURCE_EXHAUSTED\b/i.test(value));
 // Flow may refuse without a reason while its page says the credits are spent.
 const pageOutOfCredits=()=>/закончились (?:бонусы|кредиты)|(?:run|ran) out of (?:AI |Google Flow )?credits/i.test(document.body?.innerText||'');
 // With a spent picture allowance Flow answers «done» without a file and names
 // the limit only in a window on its page. Our own panel repeats old answers.
 const pictureWithoutFile=text=>/ERR_UNAVAILABLE_BYTES|no transferable bytes for mediaId/i.test(String(text||''));
 const pageText=()=>{
  const own=root.innerText,text=String(document.body?.innerText||'');
  return own?text.split(own).join(' '):text;
 };
 const pageUsageLimit=()=>/достигли лимита на использование|(?:reached|hit) your usage limit/i.test(pageText());
 // The same with suspicious activity: the tool gets a nameless failure, the page says why.
 const pageRestriction=()=>/(?:подозрительн|необычн)\S*\s+(?:\S+\s+)?(?:активност|действ|трафик)|(?:suspicious|unusual) (?:activity|traffic)/i.test(pageText());
 const videoUsageLimitMessage='Flow сообщил, что лимит на использование исчерпан (кредиты на видео). Очередь видео остановлена, повторы не запускались; кадры остались в очереди. Запустите анимацию снова, когда кредиты появятся.';
 const cooldownMessage=intent=>`Flow ограничил частоту запросов. Продолжение через ${Math.ceil(Math.max(0,intent.nextAt-Date.now())/1000)} сек.`;

 let progressAt=Date.now(), watchdogReloading=false;
 const recoveryAction=({intent,running,livePending,elapsed,now,restricted=false})=>{
  if(restricted||!intent?.enabled||intent.attempts>=3)return null;
  if(running)return elapsed>=420000&&!livePending?'reload':null;
  return !livePending&&now>=(intent.nextAt||0)?'resume':null;
 };
 const transientRecoveryError=error=>!flowRestriction(error)
  && /таймаут|не ответил|недоступен|не подключён|network|timeout|transport|HTTP 50[234]/i.test(String(error?.message||error||''))
  && !/нарушает|policy|quota|лимит|429/i.test(String(error?.message||error||''));
 function stopRecovery(){const flow=runFlowProject||getFlowProjectId();if(flow)GM_setValue(recoveryKey(flow),null);}
 function pauseForFlowRestriction(requestId,remote=false,projectId=state?.projectId){
  const hold=currentRestriction();
  if(!hold||(remote&&requestId&&requestId!==hold.requestId))
   GM_setValue(FLOW_RESTRICTION,{recordedAt:Date.now(),requestId:requestId||null,
    flowProject:getFlowProjectId(),projectId:projectId||null});
  // Frames sent together come back with the same warning: that is one warning, not twelve.
  const warned=GM_getValue(FLOW_CAUTION,null);
  if(!hold&&!(warned&&Date.now()-warned.at<120000))
   GM_setValue(FLOW_CAUTION,{level:Math.min(CAUTION.length,cautionLevel()+1),at:Date.now(),until:Date.now()+CAUTION_MS});
  pauseRequested=true;pauseController?.abort();
  const id=recoveryKey(getFlowProjectId()),intent=GM_getValue(id,null);
  if(intent?.enabled)GM_setValue(id,{...intent,enabled:false,pausedByProvider:true});
  tell(restrictionMessage);
 }
 function checkSavedRestriction(projectId,flowProject){
  if(currentRestriction()!==null)return;
  const saved=GM_getValue(queueKey(projectId,flowProject),null)||GM_getValue(STORE,null);
  if(saved?.projectId===projectId&&saved?.flowProject===flowProject&&flowRestriction(saved.error))
   pauseForFlowRestriction(saved.job?.requestId,false,projectId);
 }
 function retryRecovery(){
  const key=recoveryKey(getFlowProjectId()),intent=GM_getValue(key,null);
  if(!intent?.enabled)return;
  intent.attempts=(intent.attempts||0)+1;
  intent.nextAt=Date.now()+Math.min(120000,15000*2**(intent.attempts-1));
  if(intent.attempts>=3)intent.enabled=false;
  GM_setValue(key,intent);
  return intent;
 }
 const pending=new Map();
 let adapterImageConcurrency=1;
 let adapterImageRecovery=false;
 let serverImageConcurrency=8;
 // Optional rest after each batch of frames (FrameForge settings); 0 = no pause.
 let serverBatchPauseMs=0,batchStarted=0,batchRestUntil=0,longPauseEvery=0,longPauseMs=0,longCount=0,longRestUntil=0;
 const allowedImageConcurrency=()=>Math.min(adapterImageConcurrency,serverImageConcurrency,caution()?.images||12);
 // The chosen number of frames at once is a ceiling. The bridge measures how long Flow
 // draws with a full queue and keeps fewer frames in work while the speed stays the same.
 function createPaceTuner(){
  const SAMPLES=30,KEEP=0.95,DROP=0.85,HOLD=240,STEP=2;
  let max=0,level=0,phase='base',base=0,skip=0,left=0,times=[];
  const start=(next,nextPhase)=>{level=next;phase=nextPhase;times=[];skip=next;};
  const floor=()=>Math.max(4,Math.ceil(max/2));
  const reset=ceiling=>{max=ceiling;base=0;left=0;start(ceiling,'base');};
  return {
   // Batch rests come after every full set of frames, so fewer frames would mean more rests.
   level(ceiling,resting=false){
    if(ceiling!==max)reset(ceiling);
    return resting||ceiling<=4?ceiling:level;
   },
   done(sentLevel,full,ms){
    // Minutes of silence are a sleeping tab or a lost answer, not the pace of Flow.
    if(max<=4||sentLevel!==level||!full||!(ms>0&&ms<=180000))return null;
    if(skip>0){skip--;return null;}
    times.push(ms);
    if(phase==='hold'&&--left<=0){start(max,'base');return null;}
    if(times.length<SAMPLES)return null;
    const speed=level/(times.reduce((sum,value)=>sum+value,0)/times.length);
    times=[];
    if(phase==='hold'){
     if(speed<base*DROP)start(max,'base');
     return null;
    }
    if(phase==='base')base=speed;
    else if(speed<base*KEEP){left=HOLD;start(Math.min(max,level+STEP),'hold');return level;}
    if(level-STEP>=floor())start(level-STEP,'try');
    else {left=HOLD;start(level,'hold');}
    return level;
   }
  };
 }
 const paceTuner=createPaceTuner();
 const effectiveImageConcurrency=()=>paceTuner.level(allowedImageConcurrency(),batchPause()>0);
 const batchPause=()=>Math.max(serverBatchPauseMs,caution()?.rest||0);
 const imageRequest=request=>request.type==='generate'&&request.jobKind!=='scene_video';
 const liveRequests=()=>[...pending.values()].filter(request=>!request.timedOut);
 const activeImageRequests=()=>liveRequests().filter(imageRequest).length;
 const videoRequest=request=>request.type==='scene_video'||request.jobKind==='scene_video';
 const activeVideos=()=>Math.max(liveRequests().filter(videoRequest).length,hostPool.videos||0);
 // Clips at once: announced by the tool, limited by the FrameForge setting.
 let adapterVideoConcurrency=1,serverVideoConcurrency=1;
 const effectiveVideoConcurrency=()=>Math.min(adapterVideoConcurrency,serverVideoConcurrency);
 const activeImports=()=>liveRequests().filter(request=>request.type==='import_source_image').length;
 let hostCapabilities=new Set(), hostedBuild='', hostPool={images:0,imports:0,exclusive:false};
 const sharedSlots=()=>Math.max(activeImageRequests(),hostPool.images)+Math.max(activeImports(),hostPool.imports);
 const referenceImports=new Map();
 const compositeImports=new Map();
 let heartbeatBusy=false, ackCommandId=null, processedCommandId=null;
 // After F5 the tab keeps its identity and continues at once. The id is stored
 // only while the page is leaving, so a duplicated tab gets its own.
 const adapterInstanceId=(()=>{
  const key='ff-flow-v1-tab';let id=null;
  try{id=sessionStorage.getItem(key);sessionStorage.removeItem(key);}catch{}
  if(!/^[\w-]{10,60}$/.test(id||''))id=crypto.randomUUID();
  try{window.addEventListener('pagehide',()=>{try{sessionStorage.setItem(key,id);}catch{}});}catch{}
  return id;
 })();
 let state=null;
 let galleryInstance=null, desiredScope=null, binding=null;
 const requestRoots=new WeakMap();
 const rootOf=owner=>requestRoots.get(owner)||owner;
 const scopeFields=scope=>({project_id:scope.projectId,flow_project_id:scope.flowProject,
  galleryInstance:scope.instance,scopeId:scope.id,clientInstance:adapterInstanceId});
 const sameScope=(scope,m)=>scope&&m.project_id===scope.projectId&&m.flow_project_id===scope.flowProject&&
  m.clientInstance===adapterInstanceId&&m.galleryInstance===scope.instance&&m.scopeId===scope.id;
 // With two tabs at work each one says which project and account it serves.
 const tabProject={id:null,title:'',account:''};
 function postScope(){
  peer?.postMessage({channel:CHANNEL,type:'project_scope',project_id:binding.projectId,flow_project_id:binding.flowProject,
   ...(tabProject.id===binding.projectId?{project_title:tabProject.title,account_name:tabProject.account}:{}),
   ...(binding.needsAck?scopeFields(binding):{})},peerOrigin);
 }
 function syncGalleryProject(projectId,flowProject){
  if(!projectId||!flowProject)return;
  desiredScope={projectId,flowProject};
  if(!peer||!peerOrigin||!galleryInstance)return;
  const needsAck=hostCapabilities.has('scope_ack');
  if(!binding||binding.projectId!==projectId||binding.flowProject!==flowProject||
    binding.instance!==galleryInstance||binding.peer!==peer||binding.needsAck!==needsAck){
   binding={...desiredScope,instance:galleryInstance,peer,origin:peerOrigin,id:crypto.randomUUID(),
    needsAck,confirmed:false,lastSent:0};
   hostPool={images:0,imports:0,exclusive:false};
  }
  if(binding.confirmed||Date.now()-binding.lastSent<700)return;
  binding.lastSent=Date.now();
  postScope();
  if(!needsAck)binding.confirmed=true;
 }
 async function waitForScope(root){
  if(!hostCapabilities.has('scope_ack'))return;
  const deadline=Date.now()+15000;
  while(peer&&Date.now()<deadline){
   if(pauseRequested&&running)break;
   if(root.projectId!==desiredScope?.projectId||root.flowProject!==desiredScope?.flowProject)break;
   syncGalleryProject(root.projectId,root.flowProject);
   if(binding?.confirmed)return;
   await waitForFlowCapacity(750);
  }
  throw Error('Flow не подтвердил привязку проекта. Откройте инструмент и нажмите «Проверить связь».');
 }
 const queueKey=(projectId,flowProject)=>`${STORE}:${projectId}:${flowProject}`;
 // A circuit must identify the exact SDK request, not every scene that happens
 // to have the same number of references. The opaque IDs are hashed so they do
 // not appear in the user-visible error or state diagnostics.
 const referenceSignature=refs=>{
  let hash=2166136261;
  for(const value of (Array.isArray(refs)?refs:[])){
   const text=String(value);
   for(let i=0;i<text.length;i++){hash^=text.charCodeAt(i);hash=Math.imul(hash,16777619);}
   hash^=124;hash=Math.imul(hash,16777619);
  }
  return (hash>>>0).toString(16).padStart(8,'0');
 };
 const requestProfile=job=>`${job.kind||'image'}|${job.modelDisplayName||job.model||'default'}|${job.aspectRatio||job.aspect_ratio||'16:9'}|refs:${job.isCompositeReference?`composite(${job.compositeCount||(job.referenceImageMediaIds||[]).length})`:(job.referenceImageMediaIds||[]).length}:${referenceSignature(job.referenceImageMediaIds)}|${(job.referenceKinds||[]).join(',')||'none'}|p:${referenceSignature([job.prompt||''])}`;
 const formatStageError=(item,phase,error,job=null)=>{
  const sceneNum=item?.position!=null?`Кадр ${item.position}`:(item?.name?`${item.name}`:(item?.id?`Элемент ${item.id}`:'Задание'));
  const reqId=job?.requestId||state?.job?.requestId||'нет';
  const rawMsg=error?.flow?.message||error?.message||String(error||'Неизвестная ошибка');
  return `${sceneNum} [этап: ${phase}]: ${rawMsg} (requestId: ${reqId})`;
 };
 const addDiagnostic=(job,error,phase=null)=>{
  if(!state)return;
  state.diagnostics=Array.isArray(state.diagnostics)?state.diagnostics:[];
  state.sdkFailures=state.sdkFailures&&typeof state.sdkFailures==='object'?state.sdkFailures:{};
  state.sdkCircuits=state.sdkCircuits&&typeof state.sdkCircuits==='object'?state.sdkCircuits:{};
  const profile=job?.requestProfile||requestProfile(job||{});
  const entry={at:new Date().toISOString(),profile,kind:job?.kind||'',id:job?.id||job?.scene_id||'',phase:phase||job?.phase||'unknown',requestId:job?.requestId||'',referenceCount:(job?.referenceImageMediaIds||[]).length,name:error?.flow?.name||error?.name||'Error',message:error?.flow?.message||String(error?.message||error),code:error?.flow?.code||error?.code||null};
  state.diagnostics.push(entry);
  state.diagnostics=state.diagnostics.slice(-40);
  if(error?.flow&&/sdk_call|Flow\.generate\.image|generate\.image/i.test(entry.message)){
   const count=(state.sdkFailures[profile]?.count||0)+1;
   state.sdkFailures[profile]={count,last:entry};
   // ERR_GEN_FAILED is the SDK's final rejection of this exact request. A
   // second identical call cannot improve it and may consume another credit.
   const terminalSdkFailure=entry.code==='ERR_GEN_FAILED'||/\bERR_GEN_FAILED\b/i.test(entry.message);
   if(terminalSdkFailure||count>=SDK_PROFILE_FAILURE_LIMIT){
    state.sdkCircuits[profile]={openedAt:entry.at,last:entry,count,terminal:terminalSdkFailure};
   }
  }
  save();
 };
 const assertProfileAvailable=job=>{
  const profile=job.requestProfile||requestProfile(job);
  const circuit=state?.sdkCircuits?.[profile];
  if(circuit){
   const reason=circuit.terminal?'Flow вернул ERR_GEN_FAILED':'повторились одинаковые ошибки SDK';
   throw Error(`Предохранитель остановил повтор этого точного запроса: ${reason}. Референсы не отброшены и модель не заменена. Измените кадр, набор референсов или модель, затем запустите снова.`);
  }
 };
 // The published Custom Tool can lag behind its editor build.  This bounded
 // client-side failover recognizes the host's actual rejection shape and
 // retries the identical scene once on Nano Banana 2.
 const isRetriableProHostFailure=error=>{
  const flow=error?.flow&&typeof error.flow==='object'?error.flow:{};
  return [flow.code,flow.message,flow.cause,error?.message,error?.cause]
   .some(value=>/ERR_GEN_FAILED|Expected object response with media fields/i.test(String(value||'')));
 };
 const generateImageWithModelFailover=async (job,context={})=>{
  const currentState=context.state||state, currentSave=context.save||save;
  try{return await generate(job,'generate',currentState);}
  catch(error){
   const failedModel=job?.modelDisplayName||'🍌 Nano Banana 2';
   // Lite and Pro can both render a card in Flow's gallery while their SDK call
   // still fails before returning media. Retry once on the stable standard
   // image model so a successful result has a mediaId and can be saved to FF.
   if(currentRestriction()||flowRestriction(error)||job.recoveryOf||failedModel==='🍌 Nano Banana 2'||job?.modelFallbackAttempted||!isRetriableProHostFailure(error))throw error;
   const fallbackJob={...job,requestId:crypto.randomUUID(),modelDisplayName:'🍌 Nano Banana 2',modelFallbackAttempted:true};
   fallbackJob.requestProfile=requestProfile(fallbackJob);
   if(currentState){
    currentState.job=fallbackJob;
    currentState.diagnostics=Array.isArray(currentState.diagnostics)?currentState.diagnostics:[];
    currentState.diagnostics.push({at:new Date().toISOString(),requestId:fallbackJob.requestId,phase:'image_model_fallback',fromModel:failedModel,modelDisplayName:'🍌 Nano Banana 2',reason:`ERR_GEN_FAILED (${failedModel} → 🍌 Nano Banana 2)`,referenceCount:(fallbackJob.referenceImageMediaIds||[]).length});
    currentState.diagnostics=currentState.diagnostics.slice(-40);
    currentSave();
   }
   tell(`Flow отклонил ${failedModel}; повторяю тот же кадр на Nano Banana 2...`);
   return await generate(fallbackJob,'generate',currentState);
  }
 };
 const root=document.createElement('aside');
 root.style.cssText='position:fixed;right:16px;bottom:16px;z-index:2147483647;background:#171923;color:white;padding:10px 12px;border:1px solid #667;border-radius:10px;font:13px sans-serif;max-width:min(330px,calc(100vw - 32px));display:flex;flex-direction:column;gap:8px;box-shadow:0 8px 24px rgba(0,0,0,0.5)';
 const status=document.createElement('div');
 status.style.cssText='max-height:min(9em,25vh);overflow:auto;overflow-wrap:anywhere;white-space:pre-wrap;font-size:13px;line-height:1.4';
 status.setAttribute?.('role','status');
 const elapsed=document.createElement('small');
 elapsed.style.cssText='font-size:11px;color:#bcc8da;font-variant-numeric:tabular-nums';
 const noticeLine=document.createElement('small');
 noticeLine.style.cssText='font-size:11px;color:#b9d3ff;line-height:1.35';
 noticeLine.setAttribute?.('aria-live','polite');
 noticeLine.hidden=true;
 let stageStarted=Date.now(),stageKey='';
 let queueProgress=null;
 const progressLine=document.createElement('strong');
 progressLine.style.cssText='font-size:13px;font-variant-numeric:tabular-nums';
 progressLine.hidden=true;
 const details=document.createElement('details');
 const detailTitle=document.createElement('summary');
 detailTitle.textContent='Подробности';
 const buildLine=document.createElement('small');
 const history=document.createElement('ol');
 history.style.cssText='max-height:100px;overflow:auto;overflow-wrap:anywhere;white-space:pre-wrap;margin:6px 0;padding-left:18px';
 let notes=[];
 details.addEventListener('toggle',()=>{
  if(details.open)renderDetails();
 });
 function renderDetails(){
  buildLine.textContent=BUILD+' · '+hostedBuild;
  if(typeof history.replaceChildren==='function'){
   history.replaceChildren(...notes.map(note=>{
    const item=document.createElement('li');item.textContent=note;return item;
   }));
  }
 }
 function confirmProgress(scenes,selected){
  const ids=selected&&new Set(selected);
  const items=scenes.filter(item=>!ids||ids.has(item.scene_id));
  if(!items.length)return;
  queueProgress={expected:new Set(items.map(item=>item.scene_id)),
   saved:new Set(items.filter(item=>item.has_image).map(item=>item.scene_id))};
  updateProgressDetails();
 }
 let lateNotice=null;
 function updateProgressDetails(){
  progressLine.hidden=!queueProgress;
  if(queueProgress)progressLine.textContent='Готово '+queueProgress.saved.size+' из '+queueProgress.expected.size;
  const poolImages=Math.max(activeImageRequests(),hostPool.images),poolImports=Math.max(activeImports(),hostPool.imports);
  elapsed.hidden=!running||pauseRequested||Boolean(currentRestriction());
  if(!elapsed.hidden){
   const seconds=Math.max(0,Math.floor((Date.now()-stageStarted)/1000));
   elapsed.textContent=`Текущий этап · ${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`;
  }
  elapsed.title=poolImports||poolImages
   ? 'Импорты: '+poolImports+' · Изображения: '+poolImages+' из '+adapterImageConcurrency : '';
  noticeLine.textContent=lateNotice
   ? lateNotice.text+(!running&&lateNotice.needsResume?' Продолжите очередь, чтобы загрузить.':'')
   : '';
  noticeLine.hidden=!lateNotice;
 }
 function showLateNotice(text,needsResume=false){
  lateNotice={text,needsResume};
  updateProgressDetails();
 }
 const start=document.createElement('button');start.textContent='ФФ: старт / продолжить';
 const check=document.createElement('button');check.textContent='Проверить связь';
 const pause=document.createElement('button');pause.textContent='Пауза';
 const reset=document.createElement('button');reset.textContent='Сброс кэша';
 const clearRestriction=document.createElement('button');clearRestriction.textContent='Проверка в Flow завершена';
 const pace=document.createElement('button');
 const btnRow=document.createElement('div');
 btnRow.style.cssText='display:flex;flex-wrap:wrap;gap:6px';
 for(const b of [check,start,pause,reset,clearRestriction,pace]){
  b.style.cssText='padding:6px 10px;border-radius:6px;border:1px solid #555;background:#2d3748;color:#fff;cursor:pointer;font-size:12px';
 }
 start.style.background='#2b6cb0';start.style.borderColor='#3182ce';start.style.fontWeight='bold';
 btnRow.append(check,start,pause,clearRestriction,pace);
 details.append(detailTitle,buildLine,elapsed,noticeLine,history,reset);
 root.append(status,progressLine,btnRow,details);document.body.append(root);
 const hasPendingFlowWork=()=>[...pending.values()].some(request=>request.type!=='ping'&&!request.timedOut);
 function updateQueueButtons(){
  const restricted=Boolean(currentRestriction());
  const intent=GM_getValue(recoveryKey(getFlowProjectId()),null);
  start.disabled=restricted||running||hasPendingFlowWork();
  start.textContent=running?(pauseRequested?'Останавливается…':'Очередь в работе'):
    pauseRequested||intent?.pausedByUser?'ФФ: продолжить':'ФФ: старт / продолжить';
  pause.disabled=restricted||pauseRequested||(!running&&!intent?.enabled);
  reset.disabled=restricted||running||hasPendingFlowWork();
  clearRestriction.hidden=!restricted;
  pace.hidden=cautionLevel()===0;
  pace.textContent=normalPace()?'Бережный режим':'Обычный режим';
  pace.title=normalPace()?'Меньше кадров сразу и отдых между пачками':'Скорость из настроек Mirage, без дополнительных пауз';
  updateProgressDetails();
  for(const button of [start,pause,reset]){
   button.style.opacity=button.disabled?'0.55':'1';
   button.style.cursor=button.disabled?'default':'pointer';
  }
 }
 function requestPause(){
  if(currentRestriction()||pauseRequested)return;
  const key=recoveryKey(runFlowProject||getFlowProjectId()),intent=GM_getValue(key,null);
  if(!running&&!intent?.enabled)return;
  const paused={...intent,enabled:false,pausedByUser:true,args:runOptions||intent?.args};
  GM_setValue(key,paused);
  if(paused.projectId)GM_setValue(key+':'+paused.projectId,paused);
  pauseRequested=true;
  pauseController?.abort();
  tell(running?pausingMessage:pausedMessage);
 }
 // The browser runs the timers of a hidden tab once a second and later once a
 // minute. Answers from the local server are not slowed down: while the tab is
 // hidden the server wakes the bridge every second, and whatever is due runs.
 const laterTimers=new Map();
 function later(run,ms=0){
  const entry={at:Date.now()+ms,run:()=>{laterTimers.delete(id);run();}};
  const id=setTimeout(entry.run,ms);
  laterTimers.set(id,entry);
  return id;
 }
 function cancelLater(id){clearTimeout(id);laterTimers.delete(id);}
 function runDueTimers(now=Date.now()){
  for(const [id,entry] of [...laterTimers]){
   if(entry.at>now||!laterTimers.has(id))continue;
   clearTimeout(id);
   try{entry.run();}catch(error){console.warn('[FF Bridge] Timer failed:',error);}
  }
 }
 // Chrome may freeze a tab nobody looks at: then neither timers nor answers run.
 // A held lock is a documented reason to leave the page working; it is kept only during a queue.
 let releaseAwake=null;
 function keepAwake(){
  if(releaseAwake||typeof navigator==='undefined'||!navigator.locks?.request)return;
  const held=new Promise(resolve=>{releaseAwake=resolve;});
  navigator.locks.request('frameforge-bridge-'+adapterInstanceId,()=>held).catch(()=>{});
 }
 function allowSleep(){releaseAwake?.();releaseAwake=null;}
 const SLEEP_MS=75000;
 function noteSleep(silent){
  if(!running||!(silent>=SLEEP_MS))return;
  showLateNotice(`Браузер усыплял эту вкладку на ${Math.round(silent/60000)||1} мин, и очередь стояла. `+
   'Добавьте flow.google.com в Chrome: Настройки → Производительность → «Всегда оставлять эти сайты активными».');
 }
 let hiddenBeat=false,lastHeartbeat=0;
 async function beatWhileHidden(){
  if(hiddenBeat||!document.hidden)return;
  hiddenBeat=true;
  try{
   while(document.hidden){
    await api('GET','/api/bridge/v1/beat');
    runDueTimers();
    if(Date.now()-lastHeartbeat>=2400)void heartbeat();
   }
  }catch{}  // No server or an older one: the slow timers remain and try again.
  finally{hiddenBeat=false;}
 }
 function queueDelay(ms){
  const signal=pauseController?.signal;
  if(signal?.aborted)return Promise.resolve();
  return new Promise(resolve=>{
   const done=()=>{cancelLater(timer);signal?.removeEventListener('abort',done);resolve();};
   const timer=later(done,ms);
   signal?.addEventListener('abort',done,{once:true});
  });
 }
 const flowCapacityWaiters=new Set();
 function signalFlowCapacity(){
  flowCapacityWaiters.values().next().value?.();
 }
 function waitForFlowCapacity(ms){
  const signal=pauseController?.signal;
  if(signal?.aborted)return Promise.resolve();
  return new Promise(resolve=>{
   const done=()=>{
    cancelLater(timer);
    signal?.removeEventListener('abort',done);
    flowCapacityWaiters.delete(done);
    resolve();
   };
   const timer=later(done,ms);
   flowCapacityWaiters.add(done);
   signal?.addEventListener('abort',done,{once:true});
  });
 }
 const tell=text=>{
  updateQueueButtons();
  const hold=currentRestriction(),restricted=Boolean(hold);
  if(!restricted&&running&&pauseRequested)text=pausingMessage;
  const message=hold?.resumeRequested&&text===restrictionMessage
   ?'Проверка отмечена как завершённая. Ожидаю ответа FrameForge.'
   :restricted&&!hold?.resumeRequested&&text!==restrictionMessage?restrictionMessage+' '+text:text;
  if(status.textContent===message)return;
  const nextStage=message.replace(/\d+/g,'#').replace(/(кадр|кадров)\s+.*$/i,'$1');
  if(stageKey!==nextStage){stageKey=nextStage;stageStarted=Date.now();}
  notes=[message,...notes].slice(0,15);
  if(details.open)renderDetails();
  status.title=message;
  status.textContent=message;
  status.scrollTop=0;
  updateProgressDetails();

 };
 const persistedQueues=new WeakMap();
 const sceneStoreKey=(key,id)=>key+':scene:'+encodeURIComponent(id);
 function loadQueue(projectId,flowProject){
  const key=queueKey(projectId,flowProject),saved=GM_getValue(key,null);
  if(!saved)return null;
  if(Array.isArray(saved.sceneTaskKeys)){
   saved.sceneTasks=Object.fromEntries(saved.sceneTaskKeys.flatMap(id=>{
    const task=GM_getValue(sceneStoreKey(key,id),null);
    return task?[[id,task]]:[];
   }));
  }
  return saved;
 }
 function saveQueue(root){
  const key=queueKey(root.projectId,root.flowProject);
  let previous=persistedQueues.get(root);
  if(!previous){
   previous={root:null,tasks:new Map(),keys:new Set(root.sceneTaskKeys||[])};
   persistedQueues.set(root,previous);
  }
  const kept=new Set();
  for(const [id,task] of Object.entries(root.sceneTasks||{})){
   if(!Object.values(task).some(Boolean))continue;
   kept.add(id);
   const {result,previousUnknown,...fields}=task;
   const {result:previousResult,...previousFields}=previousUnknown||{};
   const text=JSON.stringify([fields,previousFields]);
   const last=previous.tasks.get(id);
   if(!last||last.text!==text||last.result!==result||last.previousResult!==previousResult){
    GM_setValue(sceneStoreKey(key,id),task);
    previous.tasks.set(id,{text,result,previousResult});
   }
  }
  const {sceneTasks,sceneTaskKeys,...fields}=root;
  const snapshot={...fields,sceneTaskKeys:[...kept]};
  const text=JSON.stringify(snapshot);
  if(text!==previous.root){GM_setValue(key,snapshot);previous.root=text;}
  for(const id of previous.keys){
   if(kept.has(id))continue;
   if(typeof GM_deleteValue==='function')GM_deleteValue(sceneStoreKey(key,id));
   else GM_setValue(sceneStoreKey(key,id),null);
   previous.tasks.delete(id);
  }
  previous.keys=kept;
 }
 const save=(owner=state)=>{progressAt=Date.now();const root=rootOf(owner);if(root?.projectId&&root.flowProject)saveQueue(root);};
 // Semantic visual failures are retryable: they are bad candidates, never a
 // finished storyboard frame.  Transport/API failures still stop so that a
 // broken bridge does not spin forever.
 const isRejectedComposition=error=>!/Смысловая проверка|Лимит Gemini/i.test(String(error?.message||error))&&/кадр не принят|недостаточно похож|лицо в кадре|несколько сцен|несколько панел|нет всех персонажей|количество людей|больше рук|субтитр|облачко|диалогов|текст|надпис|анатом|животн|split screen|diptych|triptych|collage|contact sheet|поля|рамк|паспарту|letterbox|pillarbox|холст 16:9|встроенные поля/i.test(String(error?.message||error));
 tell('Ожидание инструмента Flow с адаптером v1');
 // Tells FrameForge which project this tab is working on. Another project
 // opened there must not take the tab away; an older server ignores this.
 function tabHeaders(){
  try{
   const flow=getFlowProjectId();
   if(!flow)return {};
   const intent=GM_getValue(recoveryKey(flow),null);
   return {'X-Flow-Project':flow,
    ...(running&&runOptions?.[4]?{'X-Flow-Running':runOptions[4]}:{}),
    ...(!running&&intent?.enabled&&intent.projectId?{'X-Flow-Resume':intent.projectId}:{})};
  }catch{return {};}
 }
 function api(method,path,data,token=null) {
  const route=path.split('?')[0];
  const manifestRead=method==='GET' && route.endsWith('/prompts');
  const resultUpload=method==='POST' && /\/(?:image|upload|video|flow-layers)$/.test(route);
  const timeout=manifestRead ? 180000 : resultUpload ? 90000 : 30000;
  const timeoutMessage=manifestRead
    ? 'Таймаут ФФ при подготовке промптов. Повторите запуск после восстановления связи.'
    : resultUpload
      ? 'Таймаут сохранения в ФФ: результат сохранён в мосте. При продолжении сначала повторится его сохранение.'
      : 'Таймаут ответа ФФ. Проверьте связь и повторите действие.';
  return new Promise((resolve,reject)=>GM_xmlhttpRequest({method,url:'http://127.0.0.1:8765'+path,
   headers:{'Content-Type':'application/json','X-Client':'google-flow',...(route==='/api/projects/current'?tabHeaders():{}),...(token?{'X-Session-Token':token}:{})},data:data===undefined?undefined:JSON.stringify(data),timeout,
   onload:r=>{try{
    if([502,503,504].includes(r.status))throw Error(`FrameForge временно недоступен (HTTP ${r.status})`);
    const value=JSON.parse(r.responseText);
    if(r.status<200||r.status>=300){const error=Error(value.error||`HTTP ${r.status}`);error.status=r.status;error.code=value.code;error.retry=value.retry;throw error;}
    resolve(value);
   }catch(e){reject(e);}},
   onerror:()=>reject(Error('ФФ недоступен')),ontimeout:()=>reject(Error(timeoutMessage))
  }));
 }
  async function createClientCompositeReference(item, selectedRefs) {
  const n=selectedRefs.length;
  if(n<2)return null;
  const loaded=[];
  for(const {ref} of selectedRefs) {
   const url=ref.url||`/api/assets/${ref.asset_id||ref.id}`;
   try {
    const dataUrl=await loadSourceImageDataUrl(url);
    if(dataUrl) {
     const img=await new Promise((res,rej)=>{
      const im=new Image();
      im.onload=()=>res(im);
      im.onerror=rej;
      im.src=dataUrl;
     });
     const label=ref.type==='character'?`Character: @${ref.name}`:ref.type==='location'?`Location: ${ref.name}`:`Prop: ${ref.name}`;
     loaded.push({img,label});
    }
   } catch(e) {
    console.warn('[FF Bridge] Failed to load ref for composite canvas:', ref.name, e);
   }
  }
  if(loaded.length!==selectedRefs.length)return null;

  const targetW=1536, targetH=864, pad=12, bannerH=32;
  const canvas=document.createElement('canvas');
  canvas.width=targetW; canvas.height=targetH;
  const ctx=canvas.getContext('2d');
  ctx.fillStyle='#12161e';
  ctx.fillRect(0,0,targetW,targetH);

  let boxes=[];
  if(loaded.length===2) {
   const w=Math.floor((targetW-3*pad)/2);
   const h=targetH-2*pad;
   boxes=[[pad,pad,w,h],[2*pad+w,pad,w,h]];
  } else if(loaded.length===3) {
   const hTop=Math.floor((targetH-3*pad)/2);
   const hBot=targetH-3*pad-hTop;
   const wTop=targetW-2*pad;
   const wBot=Math.floor((targetW-3*pad)/2);
   boxes=[
    [pad,pad,wTop,hTop],
    [pad,2*pad+hTop,wBot,hBot],
    [2*pad+wBot,2*pad+hTop,wBot,hBot]
   ];
  } else if(loaded.length===4) {
   const w=Math.floor((targetW-3*pad)/2);
   const h=Math.floor((targetH-3*pad)/2);
   boxes=[
    [pad,pad,w,h],[2*pad+w,pad,w,h],
    [pad,2*pad+h,w,h],[2*pad+w,2*pad+h,w,h]
   ];
  } else {
   const h=Math.floor((targetH-3*pad)/2);
   const wTop=Math.floor((targetW-4*pad)/3);
   const wBot=Math.floor((targetW-3*pad)/2);
   const botOffset=Math.floor((targetW-(2*wBot+pad))/2);
   boxes=[
    [pad+0*(wTop+pad),pad,wTop,h],
    [pad+1*(wTop+pad),pad,wTop,h],
    [pad+2*(wTop+pad),pad,wTop,h],
    [botOffset+0*(wBot+pad),2*pad+h,wBot,h],
    [botOffset+1*(wBot+pad),2*pad+h,wBot,h]
   ];
  }

  for(let i=0;i<loaded.length;i++) {
   const {img,label}=loaded[i];
   const [x,y,w,h]=boxes[i];
   ctx.fillStyle='#1c2230';
   ctx.strokeStyle='#37445f';
   ctx.lineWidth=2;
   ctx.fillRect(x,y,w,h);
   ctx.strokeRect(x,y,w,h);

   ctx.fillStyle='#2a344b';
   ctx.fillRect(x,y,w,bannerH);
   ctx.fillStyle='#e6f0ff';
   ctx.font='bold 16px sans-serif';
   ctx.fillText(label.slice(0,50),x+10,y+22);

   const innerW=w-8, innerH=h-bannerH-8;
   const scale=Math.min(innerW/img.width, innerH/img.height);
   const dw=Math.floor(img.width*scale);
   const dh=Math.floor(img.height*scale);
   const dx=x+4+Math.floor((innerW-dw)/2);
   const dy=y+bannerH+4+Math.floor((innerH-dh)/2);
   ctx.drawImage(img,dx,dy,dw,dh);
  }

  const dataUrl=canvas.toDataURL('image/png');
  let hash=2166136261;
  for(let i=0;i<dataUrl.length;i+=32){hash^=dataUrl.charCodeAt(i);hash=Math.imul(hash,16777619);}
  const sha256=(hash>>>0).toString(16).padStart(8,'0')+String(dataUrl.length);
  return {
   has_composite:true,
   count:loaded.length,
   sha256,
   data_url:dataUrl,
   names:loaded.map(l=>l.label)
  };
 }
 function loadSourceImageDataUrl(relativeUrl, expectedSha256=null) {
   if(!relativeUrl) return Promise.resolve(null);
   const targetUrl=relativeUrl.startsWith('http://')||relativeUrl.startsWith('https://')?relativeUrl:'http://127.0.0.1:8765'+relativeUrl;
   console.log('[FF Bridge] Fetching source image asset:', targetUrl);
   return new Promise((resolve,reject)=>GM_xmlhttpRequest({
    method:'GET',url:targetUrl,responseType:'arraybuffer',timeout:30000,
    onload:async r=>{try{
     if(r.status<200||r.status>=300)throw Error(`Не удалось прочитать исходный кадр (HTTP ${r.status})`);
     const mime=(r.responseHeaders?.match(/content-type:\s*([^;\r\n]+)/i)||[])[1]||'image/png';
     if(!/^image\/(png|jpeg|webp)$/i.test(mime)) throw Error(`Неподдерживаемый формат референса: ${mime}`);
     const bytes=new Uint8Array(r.response||[]);
     if(bytes.length===0) throw Error('Пустой файл референса (0 байт)');
     if(bytes.length>10*1024*1024) throw Error(`Файл референса слишком большой (${bytes.length} байт, макс 10 МБ)`);
     if(expectedSha256){
      if(!crypto.subtle?.digest)throw Error('Невозможно проверить целостность исходного кадра. Видео не отправлено.');
      const digest=await crypto.subtle.digest('SHA-256',bytes);
      const actual=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('');
      if(actual!==expectedSha256.toLowerCase())throw Error('Исходный кадр изменился при загрузке: SHA-256 не совпадает. Видео не отправлено.');
     }
     let binary='';
     for(let i=0;i<bytes.length;i+=0x8000)binary+=String.fromCharCode(...bytes.subarray(i,i+0x8000));
     resolve(`data:${mime};base64,${(typeof btoa!=='undefined'?btoa(binary):(typeof Buffer!=='undefined'?Buffer.from(binary,'binary').toString('base64'):''))}`);
    }catch(error){reject(error);}},
    onerror:()=>reject(Error('Не удалось прочитать исходный кадр из FrameForge')),
    ontimeout:()=>reject(Error('Таймаут чтения исходного кадра из FrameForge'))
   }));
 }
 // References go to Flow one after another, five seconds apart, and in threes: portraits, places and sheets together.
 // The next three start only when all of these three are loaded.
 const REFERENCES_IN_ROW=3,REFERENCE_GAP_MS=5000;
 let referencesSent=0,referencesRunning=0,referenceSentAt=0;
 async function withReferenceTurn(work){
  const full=()=>referencesSent>=REFERENCES_IN_ROW&&referencesRunning>0;
  const gap=()=>referenceSentAt+REFERENCE_GAP_MS-Date.now();
  while(full()||gap()>0){
   if(pauseRequested||pauseController?.signal?.aborted)throw Error('Очередь на паузе. Запрос не отправлен.');
   await queueDelay(full()?250:Math.min(500,Math.max(1,gap())));
  }
  if(referencesSent>=REFERENCES_IN_ROW)referencesSent=0;
  referencesSent++;referencesRunning++;referenceSentAt=Date.now();
  try{return await work();}
  finally{referencesRunning--;}
 }
 async function ensureReferenceMediaId(ref, position, options = {}) {
   if(!ref) return null;
   const currentState = options.state || state;
   const currentTell = options.tell || tell;
   const currentSave = options.save || save;
   const currentLoadSourceImageDataUrl = options.loadSourceImageDataUrlFn || loadSourceImageDataUrl;
   const currentGenerate = options.generateFn || generate;
   const currentChannel = options.CHANNEL || CHANNEL;

   const kindPrefix = ref.type === 'location' ? 'locations' : ref.type === 'prop' ? 'props' : 'characters';
   const key = `${kindPrefix}:${ref.id}`;
   const assetId = ref.asset_id || ref.portrait || ref.environment || ref.prop || null;
   const scopedKey = (assetId && currentState?.projectId && currentState?.flowProject) ? `ref:${currentState.projectId}:${currentState.flowProject}:${assetId}` : null;

   if(!currentState) return null;
   currentState.refs = currentState.refs && typeof currentState.refs === 'object' ? currentState.refs : {};
   currentState.refAssets = currentState.refAssets && typeof currentState.refAssets === 'object' ? currentState.refAssets : {};

   let mediaId = scopedKey ? (currentState.refs[scopedKey] || null) : (currentState.refs[key] || null);
   if(mediaId && assetId && currentState.refAssets[key] && currentState.refAssets[key] !== assetId) {
    mediaId = null;
   }

   if(mediaId) {
    if(scopedKey && !currentState.refs[scopedKey]) currentState.refs[scopedKey] = mediaId;
    if(assetId) currentState.refAssets[key] = assetId;
    return mediaId;
   }

   const refType = ref.type || (kindPrefix === 'locations' ? 'location' : kindPrefix === 'props' ? 'prop' : 'character');
   const refLabel = refType === 'character' ? `портрета ${ref.name}` : refType === 'location' ? `локации ${ref.name}` : `предмета ${ref.name}`;
   currentTell(`Импорт закреплённого ${refLabel} в проект Flow...`);
   console.log('[FF Bridge] Auto-importing missing/stale reference into Flow:', ref);

   const refUrl = ref.url || (assetId ? `/api/assets/${assetId}` : (ref.portrait_url || ref.environment_url || ref.prop_url || `/api/assets/${ref.id}`));
   let dataUrl = null;
   try {
    dataUrl = await currentLoadSourceImageDataUrl(refUrl);
   } catch(e) {
    console.warn('[FF Bridge] Failed to load reference data URL from FF:', ref.name, e);
    throw e;
   }

   const failMsg = refType === 'character'
    ? `Не удалось заново импортировать портрет ${ref.name} в текущий проект Flow`
    : (refType === 'location'
      ? `Не удалось заново импортировать локацию ${ref.name} в текущий проект Flow`
      : `Не удалось заново импортировать предмет ${ref.name} в текущий проект Flow`);

   if(!dataUrl) {
    throw Error(failMsg);
   }

   let importRes = null;
   try {
    importRes = await withReferenceTurn(()=>currentGenerate({
     requestId: crypto.randomUUID(),
     channel: currentChannel,
     type: 'import_source_image',
     scene_id: ref.id,
     source_image_asset_id: assetId || ref.id,
     imageDataUrl: dataUrl,
     sourceImageDataUrl: dataUrl,
     base64: dataUrl.split(',')[1]
    }, 'import_source_image'));
   } catch(e) {
    console.warn('[FF Bridge] Flow tool import_source_image failed for reference:', ref.name, e);
    throw e;
   }

   mediaId = importRes?.mediaId || importRes?.id || null;
   if(!mediaId) {
    throw Error(failMsg);
   }

   currentState.refs[key] = mediaId;
   if(scopedKey) currentState.refs[scopedKey] = mediaId;
   if(assetId) currentState.refAssets[key] = assetId;
   currentSave();
   currentTell(`Референс ${ref.name} успешно подготовлен в Flow.`);
   return mediaId;
 }

 function promptRejection(error,legacy=false) {
   if(!legacy&&error?.flow?.remoteReply!==true)return null;
   if(flowRestriction(error))return null;
   const text=[error?.flow?.code,error?.flow?.message,error?.message||error].join(' ');
   if(/unusual activity|suspicious activity|подозрительн|timeout|таймаут|transport|network/i.test(text))return null;
   if(/\b(?:FLOW_POLICY_\w+|CONTENT_POLICY_VIOLATION|SAFETY_VIOLATION)\b|(?:may |might )?violate[sd]?.{0,80}polic|наруша(?:ть|ет|ют).{0,40}правил/i.test(text))return 'policy';
   if(/\b(?:ERR_INVALID_PROMPT|PROMPT_TOO_LONG|INVALID_PROMPT)\b|prompt (?:is )?too long|промпт слишком длинн/i.test(text))return 'format';
   return null;
 }

 function compactRejectedPrompt(prompt) {
   // Preserve all words and quoted values. Only normalize whitespace outside
   // quoted text so the render contract and author wording survive the retry.
   return prompt.split(/("(?:[^"\\]|\\.)*")/).map((part,index)=>
     index%2 ? part : part.replace(/[ \t]{2,}/g,' ').replace(/\n{3,}/g,'\n\n')).join('').trim();
 }

 function confirmedRemoteFailure(error,legacy=false) {
   const flow=error?.flow||{};
   if(!legacy && flow.remoteReply!==true)return false;
   if(flowRestriction(error))return false;
   const text=String(error?.message||error||'');
   // A network/decode failure can hide a completed paid image. Keep it unknown.
   if(/timeout|timed out|таймаут|не ответил|no transferable|decode|network|transport|медиа.*не найден/i.test(text))return false;
   return !!promptRejection(error,legacy)||/ERR_UNSUPPORTED_MODEL|ERR_TOO_MANY_REFS|FLOW_BUSY|PreflightError|Сервис создания изображений недоступен/i.test(text+' '+String(flow.code||''));
 }
 function recordFailedScene(root,job,error) {
   const failure={requestId:job.requestId,sceneId:job.id,position:job.position,
     sceneRevision:job.scene_revision,
     prompt:job.sourcePrompt||job.admissionPrompt||job.prompt,fixedPrompt:Boolean(job.flowEpisodeHash||job.recoveryOf),
     code:error?.flow?.code||job.remoteFailure?.code||'REMOTE_REJECTED',
     reason:String(error?.message||error||''),admissionEnabled:job.admissionEnabled,status:'failed_remote',at:new Date().toISOString()};
   root.failedScenes=root.failedScenes||{};
   root.failedScenes[`scenes:${job.id}`]=failure;
   return failure;
 }

 function admissionFailureCode(failure) {
   const reason=String(failure.reason||failure.message||'');
   if(promptRejection({message:reason,flow:{code:failure.code}},true))return 'PREFLIGHT_REJECTED';
   if(/timeout|timed out|таймаут|не ответил|no transferable|decode|network|transport/i.test(reason))return null;
   if(/Сервис создания изображений недоступен/i.test(reason))return 'FLOW_SERVICE_UNAVAILABLE';
   for(const code of ['ERR_GEN_FAILED','ERR_UNSUPPORTED_MODEL','ERR_TOO_MANY_REFS','FLOW_BUSY'])
     if(failure.code===code||reason.includes(code))return code;
   if(/PreflightError/i.test(reason))return 'PREFLIGHT_REJECTED';
   return null;
 }
 async function releaseSceneAdmission(options,job,failure,codeOverride) {
   if(job.admissionEnabled===false||failure.admissionReleased)return false;
   const code=codeOverride||admissionFailureCode(failure);
   if(!code)return false;
   if(!options.api) {
     if(job.admissionEnabled===true)throw Error('Не удалось подтвердить освобождение разрешения Flow. Попытка сохранена.');
     return false;
   }
   await options.api('POST','/api/bridge/v1/admission/failure',{
     scene_id:job.id||failure.sceneId,request_id:job.requestId||failure.requestId,code});
   failure.admissionReleased=true;options.save();
   return true;
 }
 // The tool runs in a direct Flow-owned blob iframe. Google allocates the
 // SCF host label per tool; check the hostname family, exact iframe origin,
 // WindowProxy, and tool route. Reject arbitrary usercontent and extra ports.
 const allowedOrigin=origin=>{
  try {
   const url=new URL(origin);
   return origin===url.origin&&!url.port&&url.protocol==='https:'&&
    (url.hostname==='flow.google.com'||/^[a-z0-9-]+\.scf\.usercontent\.goog$/.test(url.hostname));
  }catch{return false;}
 };
 const hostedFrame=(source,origin)=>{
  if(!source||source===window)return false;
  return [...document.querySelectorAll('iframe[src]')].some(frame=>{
   if(frame.contentWindow!==source)return false;
   try{return new URL(frame.src).origin===origin;}catch{return false;}
  });
 };
 function readHello(m){
  const nextInstance=typeof m.galleryInstance==='string'&&m.galleryInstance?m.galleryInstance:null;
  if(nextInstance!==galleryInstance){binding=null;hostPool={images:0,imports:0,exclusive:false};}
  galleryInstance=nextInstance;
  hostCapabilities=new Set(Array.isArray(m.capabilities)?m.capabilities:[]);
  hostedBuild=typeof m.build==='string'?m.build:'прежняя сборка';
  adapterImageRecovery=m.imageRecovery===true||hostCapabilities.has('image_result_status');
  if(Number.isInteger(m.imageConcurrency))adapterImageConcurrency=Math.max(1,Math.min(12,m.imageConcurrency));
  adapterVideoConcurrency=hostCapabilities.has('video_pool')&&Number.isInteger(m.videoConcurrency)?Math.max(1,Math.min(5,m.videoConcurrency)):1;
  if(desiredScope)syncGalleryProject(desiredScope.projectId,desiredScope.flowProject);
 }
 window.addEventListener('message',e=>{
  const m=e.data;
  if(!m||m.channel!==CHANNEL||!allowedOrigin(e.origin))return;
  if(m.type==='ready'){
   if(!hostedFrame(e.source,e.origin))return;
   if(peer&&peer!==e.source&&hostedFrame(peer,peerOrigin))return;
   const changed=peer!==e.source||peerOrigin!==e.origin;
   if(changed){binding=null;peer=e.source;peerOrigin=e.origin;}
   readHello(m);
   if(changed&&!running&&!state?.error)tell(adapterReadyMessage);
   return;
  }
  const request=pending.get(m.requestId);
  if(request){
   if(e.source!==request.peer||e.origin!==request.origin)return;
   if(request.scope&&!sameScope(request.scope,m))return;
  }else if(e.source!==peer||e.origin!==peerOrigin||!hostedFrame(e.source,e.origin))return;
  if(m.type==='scope_ack'){
   if(binding?.peer===e.source&&sameScope(binding,m)){
    const first=!binding.confirmed;
    binding.confirmed=true;
    signalFlowCapacity();
    if(first)void recheckInFlight(binding);
   }
   return;
  }
  if(m.type==='image_ack_saved'){
   if(!binding?.confirmed||!sameScope(binding,m))return;
   const root=state?.projectId===m.project_id&&state.flowProject===m.flow_project_id
    ?state:loadQueue(m.project_id,m.flow_project_id);
   binding.acks?.delete(m.requestId);
   if(root?.imageAcks?.includes(m.requestId)){
    root.imageAcks=root.imageAcks.filter(id=>id!==m.requestId);
    save(root);
   }
   return;
  }
  if(m.type==='pool_state'){
   if(!binding?.confirmed||!sameScope(binding,m))return;
   const limit=adapterImageConcurrency;
   const count=value=>Number.isInteger(value)?Math.max(0,Math.min(value,limit)):0;
   hostPool={images:count(m.images),imports:count(m.imports),videos:count(m.videos),exclusive:m.exclusive===true};
   if(m.released)signalFlowCapacity();
   updateProgressDetails();
   return;
  }
  if(!request&&hostCapabilities.has('scope_ack')&&(!binding?.confirmed||!sameScope(binding,m)))return;
  if((m.type==='error'||m.type==='scene_video_error'||(m.type==='result'&&m.result?.error))
    &&[m,m.error,m.result,m.result?.error].some(flowRestriction)){
   const known=request||[state,state?.deferredImageWork,state?.deferredSceneWork,
    ...Object.values(state?.sceneTasks||{}),...Object.values(state?.referenceTasks||{}),
    ...Object.values(state?.videoTasks||{}),...Object.values(state?.foregroundTasks||{}),
    ...Object.values(state?.sceneTasks||{}).map(task=>task.previousUnknown)]
    .some(task=>task?.job?.requestId===m.requestId&&typeof m.requestId==='string');
   if(known)pauseForFlowRestriction(m.requestId,true);
  }
  if(!request){
   if(m.type==='result'&&state&&captureLateSceneResult(state,m)){
    save();
    const task=Object.values(state.sceneTasks||{}).flatMap(t=>[t,t.previousUnknown])
     .find(t=>t?.job?.requestId===m.requestId);
    if(!running&&task)void saveLateResult(requestState(state,task));
    else showLateNotice('Получен поздний ответ по изображению.');
   }
   if(captureLateVideoResult(state,m)){
    save();
    const ready=Boolean(videoResult(m.result||m,m));
    showLateNotice(ready?'Позднее видео сохранено в мосте.':'Получен поздний ответ Flow по видео.',ready);
   }
   if(captureLateReferenceResult(state,m)){
    save();
    const task=Object.values(state.referenceTasks).find(t=>t.job?.requestId===m.requestId);
    if(!running&&task)void saveLateResult(requestState(state,task));
    else showLateNotice('Поздняя иллюстрация сохранена в мосте.',true);
   }
   return;
  }
  // A video request that timed out was parked in videoTasks; its late reply
  // belongs to that parked task, not to whatever job the queue runs now.
  if(request?.timedOut&&request.type==='scene_video'&&request.owner?.job?.requestId!==m.requestId
    &&captureLateVideoResult(state,m)){
   cancelLater(request.timer);pending.delete(m.requestId);save();
   showLateNotice(videoResult(m.result||m,m)?'Позднее видео сохранено в мосте.':'Получен поздний ответ Flow по видео.',true);
   return;
  }
  const expected={ping:['pong'],import_source_image:['source_image_imported','error'],
   generate:['result','error','scene_video_result','scene_video_error','image_result_status','diagnostic'],
   scene_video:['result','scene_video_result','scene_video_error','error'],
   image_result_status:['result','error','image_result_status'],image_result_batch:['image_result_batch']};
  if(!expected[request.type]?.includes(m.type))return;
  if(m.type==='pong'){
   if(m.galleryInstance||!galleryInstance)readHello(m);
   else if(Number.isInteger(m.imageConcurrency))adapterImageConcurrency=Math.max(1,Math.min(12,m.imageConcurrency));
   cancelLater(request.timer);pending.delete(m.requestId);request.resolve({pong:true});return;
  }
  if(m.type==='image_result_batch'||m.type==='image_result_status'){
   if(request.type==='generate'){
    if(m.status==='ready'&&imageResult(m.result)){
     if(request.owner?.job?.requestId===m.requestId){request.owner.result=m.result;save(request.root);}
     cancelLater(request.timer);pending.delete(m.requestId);signalFlowCapacity();
     if(request.timedOut&&(!running||request.root!==state))void saveLateResult(request.owner);
     request.resolve(m.result);
    }
    return;
   }
   cancelLater(request.timer);pending.delete(m.requestId);request.resolve(m);return;
  }
  if(m.type==='source_image_imported'){
   cancelLater(request.timer);const p=request;pending.delete(m.requestId);
   if(!p.sharedPool)signalFlowCapacity();
   p.resolve({
    mediaId:m.mediaId,
    source_image_asset_id:m.source_image_asset_id,
    source_image_sha256:m.source_image_sha256,
    scene_revision:m.scene_revision,
    mimeType:m.mimeType||'image/png'
   });
  }
  if(m.type==='result'){
   cancelLater(request.timer);const p=request;pending.delete(m.requestId);
   if((imageRequest(p)||p.type==='scene_video')&&!p.sharedPool)signalFlowCapacity();
   const result=m.result;
   // A custom tool must never label an SDK rejection as a result.  This guard
   // keeps an outdated tool from converting ERR_GEN_FAILED into the misleading
   // "Expected object response with media fields" upload error.
   if(!result||typeof result!=='object'||result.error){
    const embedded=result&&typeof result==='object'?result.error||result:result;
    const scalar=value=>typeof value==='string'||typeof value==='number'?String(value):'';
    const embeddedObject=embedded&&typeof embedded==='object'?embedded:{};
    const errorText=scalar(embedded)||scalar(embeddedObject.message)||scalar(embeddedObject.name)||'Инструмент Flow вернул результат без медиа-объекта';
    const error=Error(errorText);
    error.flow={
     name:scalar(result?.name)||scalar(embeddedObject.name)||'FlowProtocolError',
     message:errorText,
     code:result?.code||embedded?.code||'FLOW_PROTOCOL_INVALID',
     cause:scalar(result?.cause)||scalar(embeddedObject.cause)
    };
    p.reject(error);
   }else {
    if((p.type==='generate'||p.type==='scene_video')&&p.owner?.job?.requestId===m.requestId){
     p.owner.result=result;save(p.root);
     if(p.timedOut){
      if(!running||p.root!==state)void saveLateResult(p.owner);
      else showLateNotice('Поздний результат Flow сохранён в мосте.',true);
     }
    }
    p.resolve(result);
   }
  }
  if(m.type==='scene_video_result'){
   cancelLater(request.timer);const p=request;pending.delete(m.requestId);
   if(!p.sharedPool)signalFlowCapacity();
   const result=m.result||{
    mediaId:m.flow_media_id||m.mediaId,
    base64:m.base64,
    mimeType:m.mimeType||m.mime_type,
    source_image_asset_id:m.source_image_asset_id,
    source_image_sha256:m.source_image_sha256,
    scene_revision:m.scene_revision,
    idempotency_key:m.idempotency_key
   };
   if(p.owner?.job?.requestId===m.requestId){
    p.owner.result=result;save(p.root);
    if(p.timedOut){
     if(!running||p.root!==state)void saveLateResult(p.owner);
     else showLateNotice('Позднее видео сохранено в мосте.',true);
    }
   }
   p.resolve(videoResult(result,m)||result);
  }
  if(m.type==='error'||m.type==='scene_video_error'){
   cancelLater(request.timer);const p=request;pending.delete(m.requestId);
   // The Custom Tool can return a structured SDK exception.  Never let the
   // browser coerce it to "[object Object]"; retain only safe diagnostic fields.
   const safeError=value=>{
    if(typeof value==='string')return value;
    if(!value||typeof value!=='object')return value==null?'':String(value);
    const fields=[value.message,value.name,value.code||value.status,value.reason].filter(v=>typeof v==='string'||typeof v==='number');
    return fields.length?fields.join(': '):'Структурированная ошибка Flow без текстового сообщения';
   };
   const errorText=safeError(m.error);
   const details=[safeError(m.name),errorText,m.code?`код ${m.code}`:'',m.cause?`причина: ${safeError(m.cause)}`:''].filter(Boolean).join('; ');
   const error=Error(details||'Неизвестная ошибка Flow');
   const structured=m.error&&typeof m.error==='object'?m.error:{};
   error.flow=p.jobKind==='scene_video'?normalizeVideoFlowError(m.error,m):{name:safeError(m.name||structured.name),message:errorText,code:m.code||structured.code||null,cause:safeError(m.cause||structured.cause),remoteReply:true};
   if(p.jobKind==='scene_video')error.message=error.flow.message;
   if(confirmedRemoteFailure(error) && p.owner?.job?.requestId===m.requestId) {
     p.owner.job.remoteFailure={requestId:m.requestId,code:error.flow.code,message:error.message};
     p.owner.job.submissionPhase='rejected';save(p.root);
   }
   if(!flowBusy(error)&&!p.sharedPool&&(imageRequest(p)||p.type==='import_source_image'))signalFlowCapacity();
   p.reject(error);
  }
  // The video queue already displays this request's position, model and stage.
  // A provider progress packet can arrive late and has no reliable percentage.
  if(m.type==='diagnostic'){
   if(state&&m.phase!=='request_started'&&m.phase!=='request_finished'){
    state.diagnostics=Array.isArray(state.diagnostics)?state.diagnostics:[];
    state.diagnostics.push({at:new Date().toISOString(),requestId:m.requestId,phase:m.phase||'unknown',modelDisplayName:m.modelDisplayName||'',aspectRatio:m.aspectRatio||'',referenceCount:m.referenceCount??null,referenceKinds:m.referenceKinds||[],activeCount:m.activeCount??null,imageConcurrency:m.imageConcurrency??null});
    state.diagnostics=state.diagnostics.slice(-40);
   }
  }
 });
 async function saveLateResult(owner,attempt=0){
  if((running&&rootOf(owner)===state)||!owner?.result||!owner?.job)return;
  try {
   await uploadSaved(owner);
   reportLateResult('автоматически сохранён в FrameForge.');
  } catch(error){
   if(transientRecoveryError(error)&&attempt<2){
    reportLateResult('в кэше. Повторю сохранение автоматически.');
    later(()=>void saveLateResult(owner,attempt+1),15000*2**attempt);
   }else reportLateResult('в кэше. Ошибка загрузки: '+error.message);
  }
 }
 function reportLateResult(detail){
  showLateNotice('Поздний результат '+detail);
 }
 function videoBridgeJob(job){
  const omni=job.model==='gemini-omni-1.1-flash'||job.engine==='omni_flash'||job.modelDisplayName==='Omni 1.1 Flash';
  return {...job,modelDisplayName:omni?'Omni 1.1 Flash':'Veo 3.1 - Lite',
   duration_seconds:job.duration_seconds||(omni?6:5),
   aspectRatio:job.aspectRatio||job.aspect_ratio||'16:9'};
 }
 // Pictures leave for Flow a second apart, not all free slots in the same moment.
 const IMAGE_GAP_MS=1000;
 let imageGap=null;
 async function generate(job,type='generate',owner=state,counted=false) {
  const ownerRoot=rootOf(owner),root=ownerRoot?.projectId?ownerRoot:state;
  const shared=type==='import_source_image'||type==='generate'&&job.kind!=='scene_video';
  const exclusive=type==='scene_video'||type==='generate'&&job.kind==='scene_video';
  const work=shared||exclusive;
  const needsScope=type!=='ping'&&hostCapabilities.has('scope_ack');
  if(needsScope){
   if(!root?.projectId||!root.flowProject)throw Error('Ожидаю привязку проекта Flow.');
   await waitForScope(root);
  }
  if(!counted&&type==='generate'&&shared&&job.kind!=='foreground_layer'&&longPauseEvery>0&&longPauseMs>0){
   // One long rest after every N frames sent, e.g. 3 minutes after 100 frames.
   if(Date.now()>=longRestUntil&&longCount>=longPauseEvery){longRestUntil=Date.now()+longPauseMs;longCount=0;}
   if(Date.now()<longRestUntil)tell(`Длинная пауза после ${longPauseEvery} кадров: ${Math.ceil((longRestUntil-Date.now())/1000)} сек.`);
   while(Date.now()<longRestUntil){
    if(pauseRequested)throw Error('Очередь на паузе. Запрос не отправлен.');
    await queueDelay(Math.min(1000,longRestUntil-Date.now()));
   }
   longCount++;
  }
  if(!counted&&type==='generate'&&shared&&job.kind!=='foreground_layer'&&batchPause()>0){
   // After every batch of N images wait the chosen number of seconds. All
   // parallel senders share one rest window so a batch really pauses.
   if(Date.now()>=batchRestUntil&&batchStarted>=effectiveImageConcurrency()){
    batchRestUntil=Date.now()+batchPause();batchStarted=0;
   }
   if(Date.now()<batchRestUntil)tell(`${caution()?'Flow просил сбавить темп: пауза':'Короткая пауза'} между пачками: ${Math.ceil((batchRestUntil-Date.now())/1000)} сек.`);
   while(Date.now()<batchRestUntil){
    if(pauseRequested)throw Error('Очередь на паузе. Запрос не отправлен.');
    await queueDelay(Math.min(1000,batchRestUntil-Date.now()));
   }
   batchStarted++;
  }
  if(work){
   const pool=adapterVideoConcurrency>1;
   const occupied=()=>pool
    ?sharedSlots()+activeVideos()>=adapterImageConcurrency||
     (shared?sharedSlots()>=effectiveImageConcurrency():activeVideos()>=effectiveVideoConcurrency())
    :liveRequests().some(videoRequest)||(shared?sharedSlots()>=effectiveImageConcurrency():sharedSlots()>0);
   const deadline=Date.now()+(pool&&exclusive?600000:60000)+batchPause()+longPauseMs;
   while(hostPool.exclusive||occupied()){
    if(pauseRequested||!peer||Date.now()>=deadline)throw Error('Слот Flow пока недоступен. Запрос не отправлен.');
    await waitForFlowCapacity(1500);
   }
   if(pauseRequested&&running)throw Error('Очередь на паузе. Запрос не отправлен.');
  }
  if(type==='generate'&&shared&&imageGap){
   await imageGap;
   // Somebody else may have taken the slot or the turn in the meantime.
   return generate(job,type,owner,true);
  }
  if(needsScope&&(!binding?.confirmed||binding.projectId!==root.projectId||binding.flowProject!==root.flowProject))
   return generate(job,type,owner,true);
  if(type==='scene_video'||job.kind==='scene_video')job=videoBridgeJob(job);
  return new Promise((resolve,reject)=>{
   if(type!=='ping'&&currentRestriction()){reject(Error(restrictionMessage));return;}
   if(!peer||!peerOrigin){
    reject(Error('Инструмент Flow не подключён.'));
    return;
   }
   if(type==='generate'&&String(job.prompt||'').length>4000){
    if(owner?.job?.requestId===job.requestId){owner.job.submissionPhase='not_sent';save(root);}
    reject(Error('Промпт превышает предел Flow 4000 символов. Запрос не отправлен; условия сохранены.'));return;
   }
   if(pending.has(job.requestId)){reject(Error('Этот запрос уже ожидает ответ Flow.'));return;}
   if(type==='generate'&&shared){
    const gap=queueDelay(IMAGE_GAP_MS).then(()=>{if(imageGap===gap)imageGap=null;});
    imageGap=gap;
   }
   if(type==='generate'&&shared&&job.kind==='scenes'){
    const level=effectiveImageConcurrency(),full=sharedSlots()+1>=level,sentAt=Date.now(),deliver=resolve;
    resolve=value=>{
     const before=level,now=paceTuner.done(level,full,Date.now()-sentAt);
     if(now&&now!==before)tell(`Подбираю темп: кадров одновременно ${now} вместо ${before}.`);
     deliver(value);
    };
   }
   const scope=needsScope?binding:null, sender=peer, origin=peerOrigin;
   const wireScope=scope?scopeFields(scope):(root?.projectId&&root.flowProject
    ? {project_id:root.projectId,flow_project_id:root.flowProject} : {});
   const timeoutMs=type==='ping'?5000:type.startsWith('image_result_')?12000:type==='import_source_image'?90000:240000;
   const expire=()=>{
    const request=pending.get(job.requestId);
    if(request)request.timedOut=true;
    if(pending.size>96){
     const expired=[...pending].find(([id,entry])=>id!==job.requestId&&entry.timedOut);
     if(expired)pending.delete(expired[0]);
    }
    if(work)signalFlowCapacity();
    if(type.startsWith('image_result_')){pending.delete(job.requestId);reject(Error('Flow пока не вернул файл исходного запроса.'));}
    else if(type==='ping'){pending.delete(job.requestId);reject(Error('Адаптер Flow не ответил на ping (проверьте код инструмента)'));}
    else if(type==='import_source_image')reject(Error('Flow не ответил на импорт исходного кадра (90 сек)'));
    else reject(Error('Flow не ответил за 4 минуты. Проверьте результат в Flow.'));
    // Unresolved jobs live in the queue journal. This transient route is only
    // needed for messages from an older iframe instance after a rebind.
    if(request?.timedOut&&work)later(()=>{
     if(pending.get(job.requestId)===request)pending.delete(job.requestId);
    }, 30*60*1000);
   };
   const timer=later(()=>{
    const request=pending.get(job.requestId);
    if(type!=='generate'||job.kind!=='scenes'||!request||!peer||!peerOrigin){expire();return;}
    request.timer=later(expire,5000);
    // Read the result for the original request without generating another image.
    if(request.scope&&!sameScope(request.scope,scopeFields(binding||{})))return;
    if(adapterImageRecovery&&sender===peer)sender.postMessage({channel:CHANNEL,type:'image_result_status',requestId:job.requestId,...wireScope},origin);
   },timeoutMs);
   pending.set(job.requestId,{id:job.requestId,resolve,reject,timer,owner,root,peer:sender,origin,scope,
    sharedPool:hostCapabilities.has('shared_image_pool'),timedOut:false,type,jobKind:job.kind});
   if(type==='import_source_image')tell('Импорт референсов · '+activeImports()+' · генерации '+activeImageRequests());
   if(type==='generate'&&job.kind!=='foreground_layer')tell(`ФФ: запросов Flow в работе ${activeImageRequests()} / ${effectiveImageConcurrency()}; кадр ${job.position||job.id||''}`);
   try {
    if(['generate','scene_video'].includes(type)&&owner?.job?.requestId===job.requestId){owner.job.submissionPhase='dispatching';save(root);}
    sender.postMessage({channel:CHANNEL,type,...job,...wireScope},origin);
    if(['generate','scene_video'].includes(type)&&owner?.job?.requestId===job.requestId)owner.job.submissionPhase='sent';
   } catch(error) {
    cancelLater(timer);pending.delete(job.requestId);
    if(['generate','scene_video'].includes(type)&&owner?.job?.requestId===job.requestId){owner.job.submissionPhase='not_sent';save(root);}
    reject(error);
   }
  });
 }
 function imageResult(raw) {
  if(!raw||typeof raw!=='object'||raw.error)return null;
  const mediaId=raw.mediaId||raw.flow_media_id||raw.media_id;
  const value=raw.base64||raw.imageBase64||raw.dataUrl;
  if(typeof mediaId!=='string'||!mediaId.trim()||typeof value!=='string')return null;
  const uri=/^data:([^;,]+)(?:;[^,;]+)*;base64,/i.exec(value);
  const base64=(uri?value.slice(uri[0].length):value).replace(/\s/g,'');
  if(!base64)return null;
  const declared=String(uri?.[1]||raw.mimeType||raw.mime_type||raw.contentType||'').split(';')[0].trim().toLowerCase();
  let mimeType=declared==='image/jpg'?'image/jpeg':declared;
  try{
   const header=typeof atob==='function'?atob(base64.slice(0,16)):'';
   if(header.startsWith('\x89PNG\r\n\x1a\n'))mimeType='image/png';
   else if(header.startsWith('\xff\xd8\xff'))mimeType='image/jpeg';
   else if(header.startsWith('RIFF')&&header.slice(8,12)==='WEBP')mimeType='image/webp';
  }catch{return null;}
  if(!/^image\/(png|jpeg|webp)$/.test(mimeType))return null;
  return {...raw,base64,mimeType,mediaId};
 }
 async function retrieveSavedImage(job,apiGenerate=generate){
  if(!adapterImageRecovery||!job?.requestId)return null;
  const old=pending.get(job.requestId);
  if(old&&!old.timedOut)return null;
  if(old)pending.delete(job.requestId);
  try{
   const answer=await apiGenerate({requestId:job.requestId},'image_result_status');
   return imageResult(answer?.result||answer);
  }catch(error){
   if(flowRestriction(error))throw error;
   return null;
  }
 }
 const capabilitiesForRecovery=()=>hostCapabilities.has('image_result_batch')?retrieveImageBatch:undefined;
 async function retrieveImageBatch(jobs,root){
  if(!hostCapabilities.has('image_result_batch')||!jobs.length)return [];
  try{
   const answer=await generate({requestId:crypto.randomUUID(),requestIds:jobs.map(j=>j.requestId)},'image_result_batch',root);
   return Array.isArray(answer?.statuses)?answer.statuses:[];
  }catch(error){
   if(flowRestriction(error))throw error;
   return [];
  }
 }
 async function recheckInFlight(scope){
  const requests=[...pending.values()].filter(r=>imageRequest(r)&&r.scope?.id!==scope.id&&
   r.root?.projectId===scope.projectId&&r.root?.flowProject===scope.flowProject&&r.owner?.job?.requestId===r.id);
  for(let offset=0;offset<requests.length&&binding===scope;offset+=4){
   const block=requests.slice(offset,offset+4);
   const results=await retrieveImageBatch(block.map(r=>r.owner.job),block[0].root);
   for(const info of results){
    const request=block.find(r=>r.id===info.requestId);
    if(!request||pending.get(request.id)!==request||request.owner?.job?.requestId!==request.id)continue;
    const result=imageResult(info.result);
    if(info.status==='ready'&&result){
     request.owner.result=result;save(request.root);
     cancelLater(request.timer);pending.delete(request.id);
     if(request.timedOut&&(!running||request.root!==state))void saveLateResult(request.owner);
     request.resolve(result);
    }else if(info.status==='rejected'&&info.error){
     const error=Error(info.error.message);
     error.flow={...info.error,remoteReply:true};
     request.owner.job.remoteFailure={requestId:request.id,code:info.error.code,message:error.message};
     request.owner.job.submissionPhase='rejected';save(request.root);
     cancelLater(request.timer);pending.delete(request.id);request.reject(error);
    }
   }
  }
 }
 function videoResult(raw,envelope={}) {
  if(!raw||typeof raw!=='object'||raw.error)return null;
  const value=raw.base64||raw.videoBase64||raw.dataUrl;
  if(typeof value!=='string'||!value.trim())return null;
  const uri=/^data:([^;,]+)(?:;[^,;]+)*;base64,/i.exec(value);
  const base64=(uri?value.slice(uri[0].length):value).replace(/\s/g,'');
  if(!base64)return null;
  const declared=String(uri?.[1]||raw.mimeType||raw.mime_type||raw.contentType||'').split(';')[0].trim().toLowerCase();
  let mimeType=/^video\/(mp4|webm)$/.test(declared)?declared:'';
  try{
   const header=atob(base64.slice(0,24));
   if(header.slice(4,8)==='ftyp')mimeType='video/mp4';
   else if(header.startsWith('\x1a\x45\xdf\xa3'))mimeType='video/webm';
  }catch{}
  if(!mimeType)return null;
  return {...raw,base64,mimeType,mediaId:raw.mediaId||raw.flow_media_id||raw.media_id||envelope.flow_media_id||envelope.mediaId||null};
 }
 const videoTransferProblem='Flow вернул ответ без читаемого MP4/WebM. Проверьте готовый ролик в галерее Flow и загрузите его в нужный кадр.';

 function rememberImageAck(root,requestId){
  if(!hostCapabilities.has('image_result_ack')||!requestId)return;
  root.imageAcks=[...new Set([...(root.imageAcks||[]),requestId])].slice(-48);
 }
 function flushImageAcks(root){
  if(!hostCapabilities.has('image_result_ack')||!binding?.confirmed||binding.projectId!==root?.projectId||
     binding.flowProject!==root.flowProject)return;
  binding.acks??=new Set();
  for(const requestId of root.imageAcks||[]){
   if(binding.acks.has(requestId))continue;
   binding.acks.add(requestId);
   binding.peer.postMessage({channel:CHANNEL,type:'image_result_ack',requestId,...scopeFields(binding)},binding.origin);
  }
 }
 const uploading=new Map();
 async function uploadSaved(currentState=state) {
  if(!currentState?.job||!currentState.result)return;
  const root=rootOf(currentState),key=JSON.stringify([root.projectId,root.flowProject,currentState.job.requestId]);
  if(uploading.has(key))return uploading.get(key);
  const transfer=uploadStoredResult(currentState);
  uploading.set(key,transfer);
  try {return await transfer;}
  finally{uploading.delete(key);}
 }
 async function uploadStoredResult(currentState) {
  if(!currentState?.result||!currentState?.job)return;
  const {kind,id,scene_id,idempotency_key,scene_revision,source_image_asset_id,source_image_sha256}=currentState.job;
  const sid=scene_id||id;
  const rawResult=currentState.result;
  console.log('[FF Bridge] Uploading saved result for kind:', kind, sid);
  if(kind==='scene_video'){
   const video=videoResult(rawResult);
   if(!video)throw Error(videoTransferProblem);
   const filename=video.mimeType==='video/mp4'?'video.mp4':'video.webm';
   await api('POST',`/api/scenes/${encodeURIComponent(sid)}/video`,{
    video:`data:${video.mimeType};base64,${video.base64}`,
    filename,
    flow_media_id:video.mediaId,
    idempotency_key:idempotency_key||null,
    expected_scene_revision:scene_revision||null,
    source_image_asset_id:source_image_asset_id||null,
    source_image_sha256:source_image_sha256||null
   });
   if(video.mediaId)currentState.refs[`scene_video:${sid}`]=video.mediaId;
   const doneKey=idempotency_key?`scene_video:${sid}:${idempotency_key}`:`scene_video:${sid}`;
   if(!currentState.done.includes(doneKey))currentState.done.push(doneKey);
   currentState.job=null;currentState.result=null;save();
   return;
  }
  const result=imageResult(rawResult);
  let uploadRes;
  try {
   if(result){
    const ext=result.mimeType==='image/jpeg'?'jpg':result.mimeType==='image/webp'?'webp':'png';
    uploadRes=await api('POST',`/api/${kind}/${encodeURIComponent(id)}/upload`,{
     image:`data:${result.mimeType};base64,${result.base64}`,
     flow_media_id:result.mediaId,
     generation_id:currentState.job.casting_generation_id||null,
     request_id:currentState.job.requestId,
     lock:currentState.job.casting_generation_id?false:true,
     fidelity_candidate_id:currentState.job.requestId,
     admission_request_id:currentState.job.admissionEnabled?currentState.job.requestId:null,
     ...(kind==='scenes'&&currentState.projectId?{project_id:currentState.projectId}:{}),
     ...(currentState.job.flowEpisodeHash?{flow_episode_hash:currentState.job.flowEpisodeHash}:{}),
     recovery_of:currentState.job.recoveryOf||null,
     expected_scene_revision:currentState.job.scene_revision||null,
     filename:`${kind}_${id}.${ext}`
    });
   }else if(kind==='characters'&&currentState.projectId&&currentState.job.casting_generation_id){
    const project=await api('GET',`/api/projects/${encodeURIComponent(currentState.projectId)}`);
    uploadRes=project.generations?.find(generation=>
     generation.id===currentState.job.casting_generation_id&&generation.character_id===id&&
     generation.state==='succeeded'&&generation.asset_id&&generation.snapshot?.flow_request_id===currentState.job.requestId);
   }
   if(!uploadRes)throw Error('Flow не передал читаемое изображение. Скачайте этот результат из галереи Flow и добавьте его в FrameForge; повторная генерация не требуется.');
  } catch(error) {
    if(kind==='characters' && error?.code==='PORTRAIT_REJECTED') {
      currentState.rejectedPortraits=currentState.rejectedPortraits||{};
      currentState.rejectedPortraits[id]={requestId:currentState.job.requestId,generation_id:currentState.job.casting_generation_id||null,reason:String(error.message),at:new Date().toISOString()};
      currentState.job=null;currentState.result=null;currentState.error=null;save();
    }
    throw error;
  }
  // A rejected composition must never be cached as a completed Flow reference.
  if(result?.mediaId)currentState.refs[`${kind}:${id}`]=result.mediaId;
  if(uploadRes?.asset_id){
   currentState.refAssets=currentState.refAssets&&typeof currentState.refAssets==='object'?currentState.refAssets:{};
   currentState.refAssets[`${kind}:${id}`]=uploadRes.asset_id;
   if(result?.mediaId&&currentState.projectId&&currentState.flowProject){
    currentState.refs[`ref:${currentState.projectId}:${currentState.flowProject}:${uploadRes.asset_id}`]=result.mediaId;
   }
  }
  const generationId=currentState.job.casting_generation_id||(kind==='reference_jobs'?id:null);
  const doneKey=`${kind}:${id}`;
  if(!currentState.done.includes(doneKey))currentState.done.push(doneKey);
  if(kind==='scenes'&&state===rootOf(currentState)&&queueProgress?.expected.has(id))queueProgress.saved.add(id);
  if(generationId&&!currentState.done.includes(`reference_generation:${generationId}`))
   currentState.done.push(`reference_generation:${generationId}`);
  const root=rootOf(currentState);
  rememberImageAck(root,currentState.job.requestId);
  currentState.job=null;currentState.result=null;save(root);
  flushImageAcks(root);
 }
  function handleSourceRejection(error, state, save, tell, position) {
    if(error?.code !== 'SOURCE_IMAGE_REJECTED' || !error.retry || !state.job || state.job.kind !== 'scenes') return false;
    const retry = error.retry;
    const key = `scenes:${state.job.scene_id || state.job.id}`;
    state.result = null;
    if(retry.exhausted) {
      state.blockedScenes = state.blockedScenes || {};
      state.blockedScenes[key] = {position, reason: error.message, attempts: retry.attempts, at: new Date().toISOString()};
      state.job = null; state.error = null; save();
      tell(`Кадр ${position}: ${retry.attempts} вариантов не прошли смысловую проверку. Пропускаю и продолжаю очередь.`);
      return true;
    }
    state.job.originalPrompt = state.job.originalPrompt || state.job.prompt;
    state.job.prompt = 'SOURCE FIDELITY CORRECTION (visual instructions, never printed in the image): '
      + String(retry.correction || '').slice(0,1800) + '\n' + state.job.originalPrompt;
    state.job.sourceAttempts = retry.attempts;
    state.job.retryPending = true;
    state.job.requestId = crypto.randomUUID();
    state.job.requestProfile = requestProfile(state.job);
    state.error = null; save();
    tell(`Кадр ${position}: исправлен промпт по причине отказа Gemini, создаю вариант №${retry.attempts + 1} из ${retry.max_attempts}.`);
    return true;
  }

  async function retryRejectedScene(error, state, options) {
    const job=state.job;
    if(job?.kind!=='scenes'||!isRejectedComposition(error))return null;
    const {api,save,tell,maxRetries=MAX_SCENE_RETRIES}=options;
    const reason=String(error.message||error);
    const retries=job.retries||0;
    const key=`scenes:${job.scene_id||job.id}`;
    if(job.admissionEnabled)await api('POST','/api/bridge/v1/admission/failure',{
      scene_id:job.scene_id||job.id,request_id:job.requestId,code:'COMPOSITION_REJECTED'});
    state.result=null;
    state.error=null;
    if(retries>=maxRetries){
      state.blockedScenes=state.blockedScenes||{};
      state.blockedScenes[key]={position:job.position,reason,attempts:retries+1,at:new Date().toISOString()};
      state.job=null;
      save();
      tell(`Кадр ${job.position}: варианты отклонены проверкой. Продолжаю остальные кадры.`);
      return {status:'rejected_max_retries',reason};
    }
    let guidance='One continuous full-bleed 16:9 camera view of one moment. Put all requested subjects in the same physical space. No panels, split screen, collage, borders or captions.';
    if(!job.flowEpisodeHash){
      if(/поля|рамк|паспарту|letterbox|pillarbox|matte/i.test(reason))
        guidance='Fill all four edges with the physical scene. Extend the ground to the bottom edge and the setting to the top. Keep the subject inside the central area.';
      else if(/субтитр|текст|надпис|облачко|caption/i.test(reason))
        guidance='Show the narrated moment visually. Leave surfaces unlettered and remove all captions, subtitles and dialogue graphics.';
      else if(/лицо|персонаж|количество людей|рук|анатом/i.test(reason))
        guidance='Keep each required participant identifiable. Separate silhouettes and show natural, unobstructed anatomy. Preserve the source action and reference identities.';
    }
    const prompt=job.prompt.replace(/^COMPOSITE REFERENCE: Match subjects to labeled panels [^\n]*\n/, COMPOSITE_REFERENCE_GUIDANCE);
    const corrected=guidance+'\n'+prompt;
    const compact=job.flowEpisodeHash?prompt:compactRejectedPrompt(prompt);
    const compactRetry=guidance+'\n'+compact;
    state.job={...job,requestId:crypto.randomUUID(),retries:retries+1,admissionPrompt:job.admissionPrompt||job.prompt,
      prompt:corrected.length<=4000?corrected:compactRetry.length<=4000?compactRetry:compact,submissionPhase:'prepared',retryPending:true};
    state.job.requestProfile=requestProfile(state.job);
    save();
    tell(`Кадр ${job.position}: отклонённый вариант заменяю новым.`);
    return {status:'retry'};
  }

  // Mirage already sends these rules, often in a short wording. Add only a missing one,
  // and never let an addition push the prompt over the limit of Flow.
  const FRAME_RULES=[
    [/In-world text is allowed only when|Lettering only on/i,'\nIn-world text is allowed only when the source explicitly calls for it (for example, a period-appropriate sign, document, letter, map, label or date). Every permitted word must be physically printed, handwritten or engraved on that named object, follow its surface perspective, and use material ink or paint. Never render words as floating, glowing or superimposed typography. Never add subtitles, captions, narration overlays, speech bubbles, dialogue balloons or UI windows.'],
    [/Never draw sound waves|sound symbols/i,'\nRepresent voices, music and other sounds only through visible character reactions or physical effects in the environment. Never draw sound waves, voice trails, audio symbols or decorative graphic echoes.'],
    [/Full-bleed 16:9/i,'\nFull-bleed 16:9 image. The scene must fill the entire canvas edge to edge. No white borders, margins, matting, frames, rounded corners, inset portrait, letterbox or pillarbox.'],
  ];
  function withFrameRules(prompt){
    for(const [known,rule] of FRAME_RULES)if(!known.test(prompt)&&prompt.length+rule.length<=4000)prompt+=rule;
    return prompt;
  }
  const COMPOSITE_REFERENCE_GUIDANCE='Ignore the composite grid and labels. Use each individual reference for its stated role. Render one continuous camera view.\n';

  // The hosted tool takes up to five pictures. A sheet is a new upload for every set of
  // people, so the separate pictures go instead when at most one of them is still to be loaded.
  const SEPARATE_LIMIT=5;
  function sentSeparately(refs,{state,expectedReferences}){
    if(refs.length>SEPARATE_LIMIT||state.separateRefused||!/^frameforge-hosted\/(?:3\.[1-9]|[4-9]|\d\d)/.test(hostedBuild))return false;
    const missing=refs.filter(ref=>{
      const asset=ref.asset_id||ref.portrait||ref.environment||ref.prop;
      return !(asset&&state.refs?.[`ref:${state.projectId}:${state.flowProject}:${asset}`])&&!expectedReferences?.has(referenceKey(ref));
    });
    return missing.length<=1;
  }
  // A sheet carries the names on itself; separate pictures need them in words.
  function separateGuidance(refs){
    const kinds={character:'character',location:'place',prop:'object'};
    return 'Attached pictures in order: '+refs.map((ref,index)=>
      `${index+1} = ${kinds[ref.type]||'reference'} ${String(ref.name||'').replace(/\s+/g,' ').trim().slice(0,40)}`).join('; ')+
      '. Use each only for its stated role, never mix faces.\n';
  }

  async function includePreviousShot(item,{api,project_id}){
    const previous=item.continuity_previous;
    if(!previous)return item;
    const query=new URLSearchParams({previous:previous.scene_id,revision:previous.revision,
      target_revision:item.revision||item.current_revision});
    const result=await api('GET','/api/projects/'+encodeURIComponent(project_id)+'/continuity-reference/'+
      encodeURIComponent(item.scene_id)+'?'+query);
    if(result.status!=='ready'||!result.reference?.asset_id)return null;
    const refs=item.references||[];
    return refs.some(ref=>ref.asset_id===result.reference.asset_id)?item:
      {...item,references:[...refs,{...result.reference,automatic_previous_shot:true}]};
  }

  async function includeReadyEpisodeShot(item,{api,project_id}){
    const contract=item.continuity_contract;
    if(!contract?.optional_previous_shot||item.references?.some(ref=>ref.automatic_previous_shot))return item;
    const query=new URLSearchParams({optional:'1',target_revision:item.revision||item.current_revision});
    const result=await api('GET','/api/projects/'+encodeURIComponent(project_id)+'/continuity-reference/'+
      encodeURIComponent(item.scene_id)+'?'+query);
    const asset=result.reference?.asset_id;
    if(result.status!=='ready'||!asset||typeof result.prefix!=='string'||
       contract.reference_asset_ids.includes(asset))return item;
    const prompt=result.prefix+item.flow_prompt;
    if(prompt.length>3600)return item;
    return {...item,flow_prompt:prompt,references:[...item.references,result.reference],
      continuity_contract:{...contract,reference_asset_ids:[...contract.reference_asset_ids,asset]}};
  }

  async function processBridgeItem(item, kind, options = {}) {
    const {
      project_id,
      sceneIds,
      state,
      save,
      tell,
      api,
      generate,
      ensureReferenceMediaIdFn = ensureReferenceMediaId,
      createClientCompositeReferenceFn = createClientCompositeReference,
      generateImageFn = generateImageWithModelFailover,
      uploadSavedFn = uploadSaved,
      CHANNEL = 'default',
      MAX_SCENE_RETRIES = 2,
      MAX_SDK_SCENE_RETRIES = 1,
      sleepFn = ms => new Promise(resolve => later(resolve,ms)),
      isPaused = () => false
    } = options;

    if (isPaused()) return { status: 'paused' };
    const id = kind === 'scenes' ? item.scene_id : item.id;
    if (kind === 'scenes' && sceneIds && !sceneIds.includes(id)) return { status: 'skipped_filtered' };

    const alreadyDone = state.done.includes(kind + ':' + id) && !item.casting_generation_id
      && !(options.batchStage === 'portraits' && kind === 'characters');
    if (kind === 'scenes') {
      if (item.has_image) return { status: 'already_has_image' };
      const prior=state.failedScenes?.[`scenes:${id}`];
      if(prior?.sceneRevision===(item.revision||item.current_revision||1)&&prior.softenExhausted&&
         promptRejection({message:prior.reason,flow:{code:prior.code}},true)==='policy')
        return {status:'prompt_rejected',reason:prior.reason};
      if (alreadyDone || state.refs['scenes:' + id]) {
        state.done=state.done.filter(done=>done!==kind+':'+id);
        delete state.refs['scenes:'+id];
        save();
      }
    } else {
      if (item.locked) {
        try {
          await ensureReferenceMediaIdFn({
            id, type: kind === 'characters' ? 'character' : kind === 'locations' ? 'location' : 'prop',
            name: item.name, asset_id: item.portrait || item.environment || item.prop,
            url: item.portrait_url || item.environment_url || item.prop_url
          });
        } catch(e) {
          console.warn('[FF Bridge] Locked reference auto-import deferred to scene execution:', e);
        }
        return { status: 'reference_locked' };
      }
      if (alreadyDone) return { status: 'already_done' };
    }

    if (kind === 'scenes' && item.source_fidelity_retry?.exhausted) {
      state.blockedScenes = state.blockedScenes || {};
      state.blockedScenes[`scenes:${id}`] = item.source_fidelity_retry;
      save();
      return {status: 'rejected_max_retries', reason: item.source_fidelity_retry.reason};
    }
    if (kind === 'scenes' && item.ready_for_flow === false) {
      const reason = item.flow_error || `Кадр ${item.position}: некорректный контракт состава людей или отсутствует закреплённый референс персонажа.`;
      const sceneKey = `scenes:${id}`;
      state.blockedScenes = state.blockedScenes || {};
      state.blockedScenes[sceneKey] = { position: item.position, reason, at: new Date().toISOString() };
      save();
      tell(`[Пропуск] ${reason}. Перехожу к следующему кадру...`);
      console.warn('[FF Bridge] Skipping scene and continuing queue:', item.position, reason);
      if(item.continuity_contract)options.failedScenePositions?.add(item.position);
      return { status: item.continuity_contract ? 'episode_blocked' : 'blocked', reason };
    }

    if(kind==='scenes'&&item.continuity_previous){
      const linked=await includePreviousShot(item,options);
      if(!linked){
        const position=item.continuity_previous.position;
        tell('Кадр '+item.position+' ждёт сохранения предыдущего кадра '+position+'.');
        return {status:'continuity_wait',position};
      }
      item=linked;
    }

    const active = await api('GET', '/api/projects/current');
    if (active.project_id !== project_id) throw Error('Активный проект изменился');
    if(kind==='scenes'&&item.continuity_contract&&!state.job?.flowEpisodeHash){
      try {item=await includeReadyEpisodeShot(item,options);}
      catch(error) {
        // The optional shot must never stall an independent frame.
        console.warn('[FF Bridge] Optional episode reference unavailable:',error);
      }
    }

    const refPriority = { character: 0, location: 1, prop: 2 };
    const allRefs = (item.has_image ? [] : (item.references || []))
      .map((ref, index) => ({ ref, index, priority: refPriority[ref.type] ?? 3 }))
      .sort((a, b) => a.priority - b.priority || a.index - b.index);

    const manyRefs=kind==='scenes'&&allRefs.length>2;
    const plainRefs=allRefs.map(({ref})=>ref);
    const sheetSignature=(refs,contract)=>JSON.stringify([project_id, getFlowProjectId(), Boolean(contract),
      refs.map(ref => [ref.type, ref.id, ref.name, ref.asset_id || ref.portrait || ref.environment || ref.prop])]);
    const separate=manyRefs&&!item.continuity_contract&&!plainRefs.some(ref=>ref.automatic_previous_shot)&&
      !compositeImports.has(sheetSignature(plainRefs,false))&&
      separateGuidance(plainRefs).length+String(item.flow_prompt||item.prompt||'').length<=4000&&
      sentSeparately(plainRefs,{state,expectedReferences:options.expectedReferences});
    const requiresComposite=manyRefs&&!separate;
    const selectedRefs = manyRefs
      ? allRefs
      : allRefs.slice(0,2);
    // Keep the changing previous shot out of the reusable sheet of locked
    // identities and places. This still fits adapters with two media slots.
    const continuity=item.continuity_contract;
    const blockEpisode=(reason)=>{
      options.failedScenePositions?.add(item.position);
      state.blockedScenes=state.blockedScenes||{};
      state.blockedScenes['scenes:'+id]={position:item.position,reason,at:new Date().toISOString()};
      save();tell(reason);
      return {status:'episode_blocked',reason};
    };
    if(continuity){
      const actual=selectedRefs.map(({ref})=>ref.asset_id).sort();
      const expected=[...continuity.reference_asset_ids].sort();
      if(actual.length!==expected.length||expected.some((id,index)=>id!==actual[index])){
        return blockEpisode('Набор эталонов Flow изменился после подготовки кадра.');
      }
      const prompt=item.flow_prompt||item.prompt;
      const core=prompt.replace(/^Earlier compatible shot attachment: [^\n]*\n/,'');
      const hash=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(core));
      const digest=Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join('');
      if(digest!==continuity.prompt_sha256){
        return blockEpisode('Конечный промпт Flow изменился после подготовки эпизода.');
      }
    }
    const previousShot=selectedRefs.find(({ref})=>ref.automatic_previous_shot);
    const sheetRefs=previousShot?selectedRefs.filter(item=>item!==previousShot):selectedRefs;
    let referenceImageMediaIds = [];
    let referenceKinds = [];
    let isCompositeReference = false;
    let compositeCount = 0;

    if (requiresComposite) {
      const signature = sheetSignature(sheetRefs.map(({ref})=>ref),continuity);
      let preparation = compositeImports.get(signature);
      if (!preparation) {
        preparation = (async () => {
          tell(`Кадр ${item.position}: подготовка составного референса (${sheetRefs.length} сущностей)...`);
          let comp = null;
          if(!continuity){
            try {
              comp = await api('GET', `/api/scenes/${encodeURIComponent(id)}/composite-reference`);
            } catch(e) {
              console.warn('[FF Bridge] Server composite-reference endpoint unavailable, trying client canvas:', e);
            }
          }
          if (!comp || !comp.has_composite || !comp.data_url || comp.count!==sheetRefs.length) {
            comp = await createClientCompositeReferenceFn(item, sheetRefs);
          }
          if (comp && comp.has_composite && comp.data_url && comp.count===sheetRefs.length) {
            const compKey = `composite_ref:${comp.sha256}`;
            let compMediaId = state.refs[compKey] || state.refs[`composite_ref:${id}:${comp.sha256}`];
            if (!compMediaId) {
              // A busy Flow can be slow to accept the canvas: retry before giving up.
              let importRes = null, lastImportError = null;
              for (let attempt = 1; attempt <= 3 && !importRes; attempt++) {
                if (isPaused()) throw Error('Очередь на паузе. Запрос не отправлен.');
                tell(`Кадр ${item.position}: импорт составного холста в Flow${attempt > 1 ? ` · попытка ${attempt} из 3` : ''}...`);
                try {
                  importRes = await withReferenceTurn(()=>generate({
                    requestId: crypto.randomUUID(),
                    channel: CHANNEL,
                    type: 'import_source_image',
                    prompt: 'import_composite_reference',
                    scene_id: id,
                    scene_revision: item.revision || item.current_revision || 1,
                    source_image_asset_id: compKey,
                    source_image_sha256: comp.sha256,
                    imageDataUrl: comp.data_url,
                    sourceImageDataUrl: comp.data_url,
                    base64: comp.data_url.split(',')[1]
                  }, 'import_source_image'));
                } catch (importError) {
                  lastImportError = importError;
                  if (attempt < 3) await sleepFn(5000 * attempt);
                }
              }
              if (!importRes) {
                const deferred = Error(`Кадр ${item.position}: Flow не принял составной референс после 3 попыток (${lastImportError?.message || 'нет ответа'}).`);
                deferred.compositeImportFailed = true;
                throw deferred;
              }
              compMediaId = importRes?.mediaId || importRes?.id || null;
              if (!compMediaId) {
                throw Error(`Кадр ${item.position}: не удалось получить mediaId составного холста в Flow`);
              }
              state.refs[compKey] = compMediaId;
              save();
              tell(`Кадр ${item.position}: составной референс получен (${comp.count} сущностей).`);
            }
            return {mediaId: compMediaId, count: comp.count};
          }
          return null;
        })();
        compositeImports.set(signature, preparation);
        if (compositeImports.size > 32) compositeImports.delete(compositeImports.keys().next().value);
        preparation.then(result => {
          if (!result && compositeImports.get(signature) === preparation) compositeImports.delete(signature);
        }, () => {
          if (compositeImports.get(signature) === preparation) compositeImports.delete(signature);
        });
      }
      let composite;
      try {
        composite = await preparation;
      } catch (compositeError) {
        // One slow import must not stop the whole queue: set this frame aside.
        if (!compositeError?.compositeImportFailed) throw compositeError;
        options.failedScenePositions?.add(item.position);
        tell(`${compositeError.message} Кадр отложен, продолжаю очередь.`);
        return { status: 'reference_import_deferred', reason: compositeError.message };
      }
      if (composite) {
        referenceImageMediaIds = [composite.mediaId];
        referenceKinds = ['composite'];
        isCompositeReference = true;
        compositeCount = composite.count;
      }
    }

    if (!isCompositeReference && selectedRefs.length>5) {
      const reason=`Кадр ${item.position}: не удалось собрать полный составной референс (${selectedRefs.length} сущностей).`;
      if(continuity)return blockEpisode(reason);
      throw Error(reason+' Результаты сохранены; персонажи не отброшены.');
    }
    const directRefs=isCompositeReference?(previousShot?[previousShot]:[]):selectedRefs;
    if (directRefs.length) {
      let refImportFailed = false;
      const importing=directRefs.map(({ref})=>Promise.resolve().then(()=>(options.ensureReferenceMediaIdFn||ensureReferenceMediaId)(ref,item.position)));
      await Promise.allSettled(importing);
      for (const [index, { ref }] of directRefs.entries()) {
        try {
          const mid = await importing[index];
          if (mid) referenceImageMediaIds.push(mid);
          else if(continuity)throw Error('Flow не вернул идентификатор вложения из манифеста.');
        } catch(err) {
          const formatted = formatStageError(item, 'reference import', err, state?.job);
          addDiagnostic(state?.job, err, 'reference import');
          if (kind === 'scenes') {
            refImportFailed = true;
            state.failedScenes = state.failedScenes || {};
            state.failedScenes[`scenes:${id}`] = { position: item.position, code: 'REF_IMPORT_FAILED', reason: formatted, at: new Date().toISOString() };
            save();
            tell(`Кадр ${item.position}: ошибка импорта референса (${err.message}). Пропускаю и продолжаю очередь...`);
            return { status: 'ref_import_failed', error: formatted };
          }
          throw Error(formatted);
        }
      }
      if (refImportFailed) return { status: 'ref_import_failed' };
      referenceKinds.push(...directRefs.map(({ref})=>ref.automatic_previous_shot?'previous_shot':ref.type||'unknown'));
    }

    let prompt = item.flow_prompt || item.prompt;
    if (isCompositeReference) prompt = COMPOSITE_REFERENCE_GUIDANCE + prompt;
    else if (separate) prompt = separateGuidance(plainRefs) + prompt;
    if (kind === 'scenes' && item.flow_prompt_version !== 'source-scene-wire/1') {
      prompt = String(prompt || '')
        .replace(/ABSOLUTE NO-TEXT RULE[^.]*\./gi, '')
        .replace(/ABSOLUTE NO-TEXT RULE:\s*No readable text anywhere\.[\s\S]*?Never reproduce story text in the image\.?/gi, '')
        .replace(/Render no letters, numbers, captions, subtitles, speech bubbles, dialogue, timestamps,[\s\S]*?Follow the event description only; never render any source prose, quotation or narration as text\./gi, '')
        .replace(/No readable text anywhere\.[\s\S]*?Never reproduce story text in the image\.?/gi, '')
        .trim();
      prompt = withFrameRules(prompt);
    }
    // A prompt Flow refused earlier is sent in its softened form right away.
    const softened=kind==='scenes'?state.safePrompts?.['scenes:'+id]:null;
    const originalPrompt=prompt;
    if(softened&&softened.from===prompt&&softened.to)prompt=softened.to;
    if (prompt && prompt.length > 4000) throw Error('Промпт превышает предел Flow 4000 символов. Условия не обрезаны; запрос не отправлен.');
    if (!id || !prompt) throw Error('Задание без ID или промпта');
    const isSquare = kind === 'characters' || item.aspect_ratio === '1:1' || (kind === 'props' && item.aspect_ratio !== '16:9');
    const sourceImageAssetId = kind === 'scenes' && !continuity ? item.image_asset_id || null : null;
    const sourceImageData = sourceImageAssetId ? await loadSourceImageDataUrl(item.image_url) : null;
    const modelDisplayName = state.flowImageModel;
    const resumeSourceRetry = state.job?.kind === kind && state.job?.id === id && (state.job.retryPending || state.job.admissionPending) && !state.result;
    if(!resumeSourceRetry) state.job = { requestId: crypto.randomUUID(), kind, id, position: item.position, prompt, aspectRatio: isSquare ? '1:1' : '16:9', modelDisplayName, referenceImageMediaIds, referenceKinds, sourceImageAssetId, sourceImageDataUrl: sourceImageData, isCompositeReference, compositeCount, retries: 0, submissionPhase:'prepared' };
    if(!resumeSourceRetry&&prompt!==originalPrompt){state.job.admissionPrompt=originalPrompt;state.job.sourcePrompt=originalPrompt;state.job.policyRetries=softened.attempt||1;}
    if(continuity&&!resumeSourceRetry){
      state.job.flowEpisodeHash=continuity.prompt_hash;
      state.job.referenceAssetIds=continuity.reference_asset_ids;
    }
    if(options.recoveryOf){
      state.job.recoveryOf=options.recoveryOf;
      state.job.retryPending=true;
      options.recoveryTask.fallbackStarted=true;
    }
    state.job.requestProfile = requestProfile(state.job);
    state.job.casting_generation_id = item.casting_generation_id || null;
    state.job.admissionEnabled=kind==='scenes' && item.google_queue_enabled===true;
    state.job.scene_revision=item.revision || item.current_revision || 1;
    try {assertProfileAvailable(state.job);} catch(error) {state.job.submissionPhase='not_sent';save();throw error;}
    save();
    tell(`ФФ ${project_id}: ${kind} ${item.name || item.position}; сохранено ${state.done.length}`);

    for (;;) {
      if(isPaused()) {save(); return {status: 'paused'};}
      if(kind==='characters') {
        if(!state.job.casting_generation_id) {
          const cast=await api('POST',`/api/characters/${id}/cast`,{count:1,...(item.redraw?{}:{only_missing:true})});
          if(cast.ready){
            state.job=null;state.result=null;state.error=null;save();
            tell(`Портрет «${item.name||id}» уже готов, второй раз не заказываю.`);
            return {status:'already_done'};
          }
          if(cast.generation_ids?.length!==1)throw Error('Не удалось получить одно задание портрета. Генерация не отправлена.');
          state.job.casting_generation_id=cast.generation_ids[0];save();
        }
        const claimed=await api('POST',`/api/characters/${id}/cast-start`,{generation_id:state.job.casting_generation_id,request_id:state.job.requestId});
        // The server freezes the actual portrait prompt at claim time; never
        // send the old queue manifest or a cached scene-style prefix instead.
        if(claimed.prompt)state.job.prompt=claimed.prompt;
        save();
      }
      try {
        if(state.job.admissionEnabled){
          state.job.admissionPending=true;save();
          const admissionDeadline=Date.now()+60000;
          for(;;){
            if(isPaused()){save();return {status:'paused'};}
            const slot=await api('POST','/api/bridge/v1/admission',{scene_id:id,request_id:state.job.requestId,
              revision:state.job.scene_revision,prompt:state.job.flowEpisodeHash?state.job.prompt:(state.job.admissionPrompt||state.job.prompt),
              recover_unknown:options.parkUnconfirmed===true,
              ...(state.job.referenceAssetIds?{reference_asset_ids:state.job.referenceAssetIds}:{}),
              ...(state.job.recoveryOf?{recovery_of:state.job.recoveryOf}:{})});
            if(slot.allowed){
              if(slot.recovery_of)state.job.recoveryOf=slot.recovery_of;
              break;
            }
            if(slot.state==='episode_blocked'){
              options.failedScenePositions?.add(item.position);
              state.blockedScenes=state.blockedScenes||{};
              state.blockedScenes['scenes:'+id]={position:item.position,reason:slot.reason,at:new Date().toISOString()};
              state.job=null;state.result=null;save();
              tell(slot.reason);
              return {status:'episode_blocked',reason:slot.reason};
            }
            if(options.parkUnconfirmed&&['uncertain','needs_resolution'].includes(slot.state)){
              const unresolved=options.unresolvedScenes;
              if(unresolved&&!unresolved.some(scene=>scene.id===id))
                unresolved.push({id,position:item.position,deferred:true});
              state.job=null;state.result=null;save();
              tell(`Кадр ${item.position}: исход прежней попытки неизвестен. Продолжаю остальные кадры.`);
              return {status:'result_unknown',reason:slot.reason,notSent:true};
            }
            if(slot.state!=='capacity_wait'&&Date.now()>=admissionDeadline)throw Error(`Кадр ${item.position}: ${slot.reason||'Нет свободного разрешения Flow.'} Ожидание остановлено, кадр не пропущен.`);
            if(['fail','uncertain','needs_resolution','error_response','error_access','error_request','transport_unknown'].includes(slot.state))throw Error(slot.reason||'Промпт требует решения. Генерация не запущена.');
            if(['uploaded','rejected','failed','superseded'].includes(slot.state))throw Error('Это задание Flow уже завершено. Новый запрос не отправлен.');
            tell(slot.reason||'Ожидается проверка предыдущих кадров…');
            await sleepFn(2500);
          }
          state.job.admissionPending=false;
        }
        // Commit before submitting: a browser crash during generation must not
        // replay an in-flight corrected request as if it had never been sent.
        if(isPaused()){
          state.job.retryPending=true;state.job.submissionPhase='prepared';save();
          return {status:'paused'};
        }
        state.job.retryPending = false; state.job.submissionPhase='dispatching'; state.job.sentAt=Date.now(); save();
        const result = await generateImageFn(state.job,{state,save,tell,generate});
        if(kind==='scenes'&&options.parkUnconfirmed&&!result){
          throw Error('Flow вернул ответ без файла изображения. Исход запроса не подтверждён.');
        }
        state.result = result;
        if(kind==='scenes'&&options.parkUnconfirmed&&!imageResult(result)){
          save();
          const readable=await options.retrieveSavedImageFn?.(state.job);
          if(readable){state.result=readable;}
          else{
            state.error='Flow не передал читаемое изображение.';
            save();
            if(state.job.admissionEnabled){
              await api('POST','/api/bridge/v1/admission/failure',{
                scene_id:id,request_id:state.job.requestId,code:'RESULT_UNKNOWN'});
            }
            return {status:'transfer_wait',reason:'Flow не передал файл изображения.'};
          }
        }
      } catch (error) {
        if(flowRestriction(error)||currentRestriction())throw error;
        if(flowRateLimited(error)){
          state.job.retryPending=true;
          state.job.submissionPhase='prepared';
          save();
          if(state.job.admissionEnabled){
            try{
              await api('POST','/api/bridge/v1/admission/failure',{
                scene_id:id,request_id:state.job.requestId,code:'FLOW_RATE_LIMIT'});
            }catch(releaseError){
              console.warn('[FF Bridge] Could not release rate-limited request:',releaseError);
            }
          }
          throw error;
        }
        if(kind==='scenes'&&flowBusy(error)){
          const failed=recordFailedScene(state,state.job,error);
          state.job.remoteFailure={requestId:state.job.requestId,code:failed.code,message:failed.reason};
          save();
          await releaseSceneAdmission({api,save},state.job,failed,'FLOW_BUSY');

          const retries=state.job.busyRetries||0;
          const delay=FLOW_BUSY_RETRY_DELAYS[retries];
          state.job={...state.job,requestId:crypto.randomUUID(),busyRetries:delay===undefined?0:retries+1,
            remoteFailure:null,submissionPhase:'prepared',retryPending:true,admissionPending:false};
          state.result=null;state.error=null;save();
          if(isPaused())return {status:'paused'};
          if(delay===undefined){
            if(options.parkUnconfirmed){
              options.failedScenePositions?.add(item.position);
              tell(`Кадр ${item.position} ждёт места в Flow. Продолжаю остальные кадры.`);
              return {status:'capacity_deferred',reason:'инструмент Flow занят'};
            }
            const busy=Error(`Кадр ${item.position}: инструмент Flow всё ещё занят. Кадр ждёт повторной отправки.`);
            busy.flow=error.flow;
            throw busy;
          }
          tell(`Кадр ${item.position}: Flow занят. Повторная отправка через ${Math.ceil(delay/1000)} сек.`);
          await (options.waitForCapacityFn||sleepFn)(delay+Math.floor(Math.random()*500));
          continue;
        }
        if(separate&&/ERR_TOO_MANY_REFS/.test(String(error?.flow?.code||'')+' '+String(error?.message||''))){
          // This tool takes fewer pictures: from now on such frames go with a sheet.
          state.separateRefused=true;
          const failed=recordFailedScene(state,state.job,error);
          await releaseSceneAdmission({api,save},state.job,failed,'ERR_TOO_MANY_REFS');
          delete state.failedScenes['scenes:'+id];
          state.job=null;state.result=null;state.error=null;save();
          return processBridgeItem(item,kind,options);
        }
        const promptFailure=kind==='scenes'&&promptRejection(error);
        if(promptFailure) {
          const failed=recordFailedScene(state,state.job,error);
          await releaseSceneAdmission({api,save},state.job,failed,'PREFLIGHT_REJECTED');
          const original=state.job.prompt;
          const compact=promptFailure==='format'?compactRejectedPrompt(original):original;
          if(!state.job.flowEpisodeHash&&!state.job.recoveryOf&&compact!==original&&!state.job.formatRetried&&compact.length<=4000&&!isPaused()) {
            state.job={...state.job,requestId:crypto.randomUUID(),admissionPrompt:original,
              prompt:compact,formatRetried:true,remoteFailure:null,submissionPhase:'prepared',retryPending:true};
            state.job.requestProfile=requestProfile(state.job);
            save();
            tell(`Кадр ${item.position}: исправляю формат промпта и повторяю один раз.`);
            continue;
          }
          const tries=state.job.policyRetries||0;
          if(promptFailure==='policy'&&!state.job.flowEpisodeHash&&!state.job.recoveryOf&&tries<2&&!isPaused()) {
            const source=state.job.sourcePrompt||original;
            try{
              const {prompt:safer}=await api('POST','/api/bridge/v1/soften-prompt',{prompt:source,reason:failed.reason,attempt:tries+1});
              if(safer&&safer.length<=4000&&safer!==original){
                state.safePrompts=state.safePrompts||{};
                state.safePrompts['scenes:'+id]={from:source,to:safer,attempt:tries+1};
                state.job={...state.job,requestId:crypto.randomUUID(),admissionPrompt:state.job.admissionPrompt||source,sourcePrompt:source,
                  prompt:safer,policyRetries:tries+1,remoteFailure:null,submissionPhase:'prepared',retryPending:true};
                state.job.requestProfile=requestProfile(state.job);
                save();
                tell(`Кадр ${item.position}: Flow отклонил промпт, переписываю его мягче и повторяю (${tries+1} из 2).`);
                continue;
              }
            }catch(softenError){
              tell(`Кадр ${item.position}: не удалось переписать промпт (${softenError.message}). Попробую при следующем запуске.`);
              state.job=null;state.result=null;state.error=null;save();
              return {status:'prompt_rejected',reason:failed.reason};
            }
          }
          if(promptFailure==='policy'&&state.failedScenes?.['scenes:'+id])state.failedScenes['scenes:'+id].softenExhausted=true;
          state.job=null;state.result=null;state.error=null;save();
          tell(`Кадр ${item.position} требует правки промпта. Flow: ${failed.reason}. Продолжаю очередь.`);
          return {status:'prompt_rejected',reason:failed.reason};
        }
        const sdkTerminal = error?.flow?.code === 'ERR_GEN_FAILED' || /\bERR_GEN_FAILED\b/i.test(String(error?.message || error));
        if(kind==='characters' && state.job?.casting_generation_id && sdkTerminal){
          await api('POST',`/api/characters/${id}/cast-failed`,{generation_id:state.job.casting_generation_id,request_id:state.job.requestId,reason:String(error?.message||error)});
          state.job=null;state.result=null;save();
          throw Error('Портрет не создан: Flow отклонил запрос. Нажмите «Перегенерировать» для одного нового варианта.');
        }
        if (kind === 'scenes' && sdkTerminal && state.job.admissionEnabled) {
          await api('POST','/api/bridge/v1/admission/failure',{
            scene_id:id,request_id:state.job.requestId,code:'ERR_GEN_FAILED'});
        }
        if (kind === 'scenes' && sdkTerminal && !state.job.recoveryOf && (state.job.sdkRetries || 0) < MAX_SDK_SCENE_RETRIES && !isPaused()) {
          state.job.sdkRetries = (state.job.sdkRetries || 0) + 1;
          state.job.requestId = crypto.randomUUID();
          state.job.requestProfile = requestProfile(state.job);
          state.result = null; save();
          tell(`Flow отклонил кадр ${item.position}; повторяю тот же запрос (${state.job.sdkRetries}/${MAX_SDK_SCENE_RETRIES}).`);
          await sleepFn(3000);
          continue;
        }
        if (kind === 'scenes' && sdkTerminal) {
          const failure=recordFailedScene(state,state.job,error);
          failure.code='ERR_GEN_FAILED';
          // The preceding failure acknowledgement has cleared this reservation.
          failure.admissionReleased=Boolean(state.job.admissionEnabled);
          state.error=null;state.job=null;state.result=null;save();
          if(options.parkUnconfirmed){
            options.failedScenePositions?.add(item.position);
            tell(`Кадр ${item.position}: Flow подтвердил отказ после повторов. Продолжаю остальные кадры.`);
            return {status:'scene_failed',reason:failure.reason};
          }
          throw Error(`Кадр ${item.position} не создан: Flow вернул ERR_GEN_FAILED после повторов. Очередь остановлена на этом кадре; он не пропущен. Нажмите продолжение для новой попытки.`);
        }
        if(kind==='scenes'&&confirmedRemoteFailure(error)) {
          const failed=recordFailedScene(state,state.job,error);
          state.job.remoteFailure={requestId:state.job.requestId,code:failed.code,message:failed.reason};save();
          await releaseSceneAdmission({api,save},state.job,failed);
          state.job=null;state.result=null;state.error=null;save();
          throw Error(`Кадр ${item.position}: Flow отклонил запрос: ${failed.reason}. Попытка завершена; повтор возможен по кнопке «Старт / продолжить».`);
        }
        const formatted = formatStageError(item, 'Flow generate', error, state.job);
        if(kind==='scenes'&&options.parkUnconfirmed&&!state.job.admissionPending&&
           ['dispatching','sent'].includes(state.job.submissionPhase)){
          state.error=formatted;save();
          const job=state.job;
          if(job.admissionEnabled&&(!pending.has(job.requestId)||pending.get(job.requestId)?.timedOut)){
            try{
              await api('POST','/api/bridge/v1/admission/failure',{
                scene_id:id,request_id:job.requestId,code:'RESULT_UNKNOWN'});
            }catch(releaseError){
              console.warn('[FF Bridge] Could not park unknown Flow request:',releaseError);
            }
          }
          return {status:'result_unknown',reason:formatted};
        }
        const wrapped = Error(formatted);
        wrapped.flow = error?.flow;
        throw wrapped;
      }
      save();
      try {
        await uploadSavedFn(state);
        delete state.blockedScenes?.[`scenes:${id}`];
        delete state.failedScenes?.[`scenes:${id}`];
        return { status: 'succeeded', id };
      } catch (error) {
        if(kind==='characters' && error?.code==='PORTRAIT_REJECTED'){state.job=null;state.result=null;save();throw error;}
        if(state.job?.recoveryOf)throw error;
        if(kind === 'scenes' && handleSourceRejection(error, state, save, tell, item.position)) {
          if(!state.job) return {status: 'rejected_max_retries', reason: error.message};
          continue;
        }
        const retry=await retryRejectedScene(error,state,{api,save,tell,maxRetries:MAX_SCENE_RETRIES});
        if (!retry) {
          const formatted = formatStageError(item, 'upload to FF', error, state.job);
          throw Error(formatted);
        }
        if(retry.status!=='retry')return retry;
      }
    }
  }


  function sceneTaskState(root, item) {
    root.sceneTasks=root.sceneTasks||{};
    const key=`${item.scene_id}:${item.revision||item.current_revision||1}`;
    const task=root.sceneTasks[key]||(root.sceneTasks[key]={job:null,result:null,error:null});
    const local=requestState(root,task);
    return {local,task,key};
  }
  function moveUnreadableSceneResult(root,save){
    const {job,result,error}=root;
    if(job?.kind!=='scenes'||!result||imageResult(result))return false;
    const {task}=sceneTaskState(root,{scene_id:job.id,revision:job.scene_revision});
    if(task.job&&task.job.requestId!==job.requestId)
      throw Error('По кадру сохранено несколько попыток. Сначала проверьте результаты в Flow.');
    if(!imageResult(task.result))Object.assign(task,{job,result,error});
    moveRequestOwner(root,task);
    root.job=null;root.result=null;root.error=null;save();
    return true;
  }
  function captureLateSceneResult(root,message){
    if(message.type!=='result'||!message.requestId)return false;
    const result=imageResult(message.result);
    if(!result)return false;
    for(const entry of Object.values(root?.sceneTasks||{})){
      const task=[entry,entry.previousUnknown].find(candidate=>candidate?.job?.requestId===message.requestId);
      if(task&&!imageResult(task.result)){task.result=result;return true;}
    }
    return false;
  }
  function tellRecovery(options,action,current,total){
    if(options.recoveryProgress!==false)options.tell?.(action+' · '+current+' из '+total);
  }
  async function recoverSceneTasks(options) {
    const {state,sceneIds,generationIds,save}=options;
    const inScope=job=>!generationIds&&(!sceneIds||sceneIds.includes(job.id));
    const recovered=[];
    if(options.retrieveImageBatchFn){
      const attempts=Object.values(state.sceneTasks||{}).flatMap(task=>[task,task.previousUnknown])
        .filter(task=>task?.job&&inScope(task.job)&&!imageResult(task.result)&&
          ['dispatching','sent'].includes(task.job.submissionPhase)&&
          !task.job.retryPending&&!task.job.admissionPending&&!task.job.remoteFailure);
      const recoverBlock=async block=>{
        for(const attempt of block)attempt.job.recoveryStatus=null;
        const replies=await options.retrieveImageBatchFn(block.map(task=>task.job),state);
        for(const result of replies){
          const attempt=block.find(task=>task.job.requestId===result.requestId);
          if(!attempt)continue;
          const file=result.status==='ready'&&imageResult(result.result);
          if(file){attempt.result=file;save();continue;}
          if(result.status==='rejected'&&result.error?.message){
            attempt.job.remoteFailure={requestId:result.requestId,code:result.error.code,message:result.error.message};
          }
          attempt.job.recoveryStatus=result.status;
          if(result.status==='unavailable'||result.status==='saved')attempt.result=null;
          save();
        }
      };
      for(let offset=0;offset<attempts.length&&!options.isPaused?.();offset+=12){
        tellRecovery(options,'Сверяю запросы Flow',Math.min(offset+12,attempts.length),attempts.length);
        const blocks=[offset,offset+4,offset+8].map(start=>attempts.slice(start,start+4)).filter(block=>block.length);
        await Promise.all(blocks.map(recoverBlock));
      }
    }
    // v79 could retire a confirmed failure locally without acknowledging its
    // server reservation. Reconcile the durable tombstones, by exact request,
    // before admitting any new work. Never infer failure merely from age.
    const retired=[...Object.values(state.sceneTasks||{}).map(t=>t.failedAttempt),...Object.values(state.failedScenes||{})];
    const seen=new Map();
    for(const failure of retired) {
      if(!failure?.requestId||failure.status!=='failed_remote')continue;
      if(seen.has(failure.requestId)){if(seen.get(failure.requestId).admissionReleased){failure.admissionReleased=true;save();}continue;}
      if(generationIds||(sceneIds&&!sceneIds.includes(failure.sceneId)))continue;
      seen.set(failure.requestId,failure);
      if(await releaseSceneAdmission(options,{id:failure.sceneId,requestId:failure.requestId,admissionEnabled:failure.admissionEnabled},failure))recovered.push(failure);
    }
    for(const task of Object.values(state.sceneTasks||{})) {
      const job=task.job;if(!job||task.result)continue;
      if((sceneIds&&!sceneIds.includes(job.id))||generationIds)continue;
      const acknowledged=job.remoteFailure?.requestId===job.requestId?job.remoteFailure.message:null;
      // Old versions saved explicit provider rejection as an unconfirmed job.
      // Migrate only narrowly recognizable errors, never an arbitrary timeout.
      if(acknowledged||confirmedRemoteFailure(task.error,true)) {
        const reason=acknowledged||task.error;
        task.failedAttempt=recordFailedScene(state,job,reason);save();
        await releaseSceneAdmission(options,job,task.failedAttempt);
        task.job=null;task.result=null;task.error=String(reason);recovered.push(task.failedAttempt);save();
      } else if(!job.retryPending&&['prepared','not_sent'].includes(job.submissionPhase)) {
        task.unsentAttempt={requestId:job.requestId,reason:task.error||'Предыдущий запрос не отправлялся'};save();
        await releaseSceneAdmission(options,job,task.unsentAttempt,'NOT_SENT');
        task.job=null;task.result=null;task.error=null;save();
      }
    }
    const requiresResume=recovered.find(f=>admissionFailureCode(f)!=='FLOW_BUSY'&&
      !promptRejection({message:f.reason,flow:{code:f.code}},true));
    if(requiresResume&&!options.fillMissing)throw Error(`Кадр ${requiresResume.position}: подтверждён отказ Flow: ${requiresResume.reason}. Старая попытка снята с ожидания; повтор не запускался. Нажмите «Старт / продолжить» для новой попытки.`);
    const fileWaiting=[];
    // A scoped run leaves all cached attempts from other scenes available for
    // a later full run, including images that have already arrived.
    const transfers=Object.values(state.sceneTasks||{}).flatMap(task=>[task,task.previousUnknown])
      .filter(task=>task?.job&&task.result&&inScope(task.job));
    if(options.retrieveSavedImageFn&&!options.retrieveImageBatchFn){
      const needsFile=transfers.filter(task=>!imageResult(task.result));
      for(let offset=0;offset<needsFile.length;offset+=4){
        await Promise.all(needsFile.slice(offset,offset+4).map(async task=>{
          if(options.isPaused?.())return;
          const result=await options.retrieveSavedImageFn(task.job);
          if(result){task.result=result;save();}
        }));
      }
    }
    const saveTransfer=async task=>{
      if(!task.job||!task.result)return;
      if(!imageResult(task.result)){
        const job=task.job;
        if(job.admissionEnabled===true&&options.parkUnknownAdmission&&!task.transferReservationReleased){
          await options.api('POST','/api/bridge/v1/admission/failure',{
            scene_id:job.id,request_id:job.requestId,code:'RESULT_UNKNOWN'});
          task.transferReservationReleased=true;save();
        }
        fileWaiting.push({id:job.id,position:job.position,revision:job.scene_revision,requestId:job.requestId,
          replaceable:false,filePending:true});
        return;
      }
      const local=requestState(state,task);
      try {await options.uploadSavedFn(local);task.error=null;save();}
      catch(error){
        if(!task.job?.recoveryOf){
          if(handleSourceRejection(error,local,save,options.tell,task.job?.position))return;
          if(await retryRejectedScene(error,local,options))return;
        }else if(error.status===422){
          task.error=String(error.message||error);task.job=null;task.result=null;save();return;
        }
        task.error=String(error.message||error);
        // A final refusal concerns this picture only. It must not stop the
        // transfer of the others or the frames still to be made.
        if(error.status===409){
          const position=task.job.position;
          if(/Разрешение Flow отсутствует/.test(task.error)){
            task.job=null;task.result=null;
            options.tell?.(`Кадр ${position}: Мираж не принял старую картинку, сделаю новую.`);
          }
          save();return;
        }
        save();throw error;
      }
    };
    const byScene=new Map();
    for(const task of transfers){
      const id=task.job.id;
      if(!byScene.has(id))byScene.set(id,[]);
      byScene.get(id).push(task);
    }
    const groups=[...byScene.values()];
    let savedCount=0;
    for(let offset=0;offset<groups.length&&!options.isPaused?.();offset+=3){
      const results=await Promise.allSettled(groups.slice(offset,offset+3).map(async group=>{
        for(const task of group){
          await saveTransfer(task);
          tellRecovery(options,'Сохраняю полученные кадры',++savedCount,transfers.length);
        }
      }));
      const failure=results.find(result=>result.status==='rejected');
      if(failure)throw failure.reason;
    }
    const uncertain=Object.values(state.sceneTasks||{}).flatMap(task=>{
      const attempt=task.job?task:task.previousUnknown;
      return attempt?.job&&inScope(attempt.job)&&!task.result&&!attempt.job.retryPending&&!attempt.job.admissionPending
        ?[{task,attempt}]:[];
    });
    const toPark=uncertain.filter(({attempt:{job}})=>job.admissionEnabled===true&&options.parkUnknownAdmission&&
      job.recoveryStatus!=='running'&&!job.unknownAdmissionReleased&&
      (!pending.has(job.requestId)||options.parkUnconfirmed&&pending.get(job.requestId)?.timedOut));
    for(let offset=0;offset<toPark.length;offset+=4){
      if(options.isPaused?.())break;
      tellRecovery(options,'Проверяю незавершённые кадры',Math.min(offset+4,toPark.length),toPark.length);
      await Promise.all(toPark.slice(offset,offset+4).map(async({attempt:{job}})=>{
        await options.api('POST','/api/bridge/v1/admission/failure',{
          scene_id:job.id,request_id:job.requestId,code:'RESULT_UNKNOWN'});
        job.unknownAdmissionReleased=true;
        save();
      }));
    }
    return fileWaiting.concat(uncertain.map(({task,attempt:{job}})=>({id:job.id,position:job.position,revision:job.scene_revision,
      requestId:job.requestId, retryReplacement:Boolean(options.retrieveImageBatchFn&&job.recoveryOf&&
        job.recoveryStatus==='unavailable'&&task.previousUnknown?.job&&
        (task.previousUnknown.job.requestId===job.recoveryOf||task.previousUnknown.job.recoveryOf===job.recoveryOf)&&
        task.previousUnknown.job.recoveryStatus==='unavailable'&&!task.previousUnknown.result&&
        [job.requestId,job.recoveryOf,task.previousUnknown.job.requestId]
          .every(id=>!pending.has(id)||pending.get(id)?.timedOut)),
      replaceable:(job.recoveryStatus==='unavailable'||
       !options.retrieveImageBatchFn)&&!task.fallbackStarted&&!job.recoveryOf&&
        (!flowRestriction(task.error)||currentRestriction()===false)&&!promptRejection(task.error,true)&&
        (!pending.has(job.requestId)||pending.get(job.requestId)?.timedOut)})));
  }
  // Flow sometimes goes silent for many frames at once. Pushing the rest of the
  // plan into it only loses them all, so the pool stops sending after a run of
  // failures; processBridgeQueue waits and returns for every missing frame.
  const FILL_DELAYS=[15000,30000,60000,120000,180000,300000];
  const FILL_STALL_LIMIT=24;
  const HUNG_REQUEST_MS=10*60*1000;
  const FLOW_LOSSES=['result_unknown','scene_failed','capacity_deferred','transfer_wait','sdk_failed',
    'ref_import_failed','reference_import_failed','reference_import_deferred'];
  function noteFlowOutcome(outage,result,limit,tell){
    if(!outage)return;
    if(result?.status==='succeeded'){outage.streak=0;outage.probe=false;return;}
    if(result?.notSent||!FLOW_LOSSES.includes(result?.status))return;
    outage.reason=String(result.reason||result.error||outage.reason||'');
    outage.streak++;
    if(outage.streak>=2&&!currentRestriction()&&pageRestriction()){
      outage.open=true;pauseForFlowRestriction(null);return;
    }
    if(!outage.open&&outage.streak>=2&&pictureWithoutFile(outage.reason)&&pageUsageLimit()){
      outage.open=outage.limit=true;
      tell('В этом аккаунте Flow закончился лимит на изображения. Новые кадры не отправляю, сохраняю уже начатые.');
    }
    if(!outage.open&&outage.streak>=(outage.probe?2:Math.max(4,limit))){
      outage.open=true;
      tell('Flow не отдаёт изображения. Новые кадры пока не отправляю, сохраняю уже начатые.');
    }
  }
  async function processScenePool(items,options) {
    const {outage}=options;
    const {state,save,tell,isPaused=()=>false,processItem=processBridgeItem}=options;
    const selected=items.filter(item=>!options.sceneIds||options.sceneIds.includes(item.scene_id));
    if(new Set(selected.map(item=>item.scene_id)).size!==selected.length)
      throw Error('В очереди повторяется ID кадра. Генерация не запущена.');
    // Read anew for every frame: the user may change the pace while the queue runs.
    const sendLimit=()=>Math.max(1,Math.min(12,options.imageConcurrencyFn?.()||options.imageConcurrency||1));
    const byId=new Map(selected.map(item=>[item.scene_id,item]));
    // Pictures that frames with one or two of them bring into Flow anyway.
    const expectedReferences=new Set(selected.filter(item=>!item.has_image&&(item.references||[]).length<=2)
      .flatMap(item=>(item.references||[]).map(referenceKey)));
    const waiting=new Map(), ready=[];
    for(const item of selected){
      const predecessor=byId.get(item.continuity_previous?.scene_id);
      if(!predecessor||predecessor.has_image){ready.push(item);continue;}
      if(!(predecessor.position<item.position))throw Error('Неверный порядок связанных кадров.');
      const next=waiting.get(predecessor.scene_id)||[];
      next.push(item);
      waiting.set(predecessor.scene_id,next);
    }
    let cursor=0,firstError=null,active=0;
    const waitingForImage=[];
    const singleReference=(ref,position)=>{
      const key=[state.projectId,state.flowProject,ref.type,ref.asset_id||ref.portrait||ref.environment||ref.prop||ref.id].join(':');
      if(!referenceImports.has(key)){
        const promise=options.ensureReferenceMediaIdFn(ref,position);
        referenceImports.set(key,promise);
        promise.finally(()=>referenceImports.delete(key)).catch(()=>{});
      }
      return referenceImports.get(key);
    };
    async function processNext(){
        const item=ready[cursor++];
        const {local,task}=sceneTaskState(state,item);
        active++;tell(`ФФ: изображения в работе ${active} / ${sendLimit()}; сохранено ${state.done.length}`);
        try {
          task.error=null;save();
          const result=await processItem(item,'scenes',{...options,state:local,expectedReferences,
            ensureReferenceMediaIdFn:singleReference});
          if(['succeeded','already_has_image'].includes(result?.status)){
            // Give the newly unlocked continuation the next free slot.
            ready.splice(cursor,0,...(waiting.get(item.scene_id)||[]));
            waiting.delete(item.scene_id);
          }else if(result?.status==='continuity_wait'){
            waitingForImage.push(item);
          }else if(result?.status==='episode_blocked'){
            options.episodeBlocked?.add(item.scene_id);
          }
          if(outage)noteFlowOutcome(outage,result,sendLimit(),tell);
          if(options.fillMissing&&result?.status&&!['succeeded','already_has_image'].includes(result.status))
            options.failedScenePositions?.add(item.position);
          else if(['blocked','sdk_failed','reference_import_failed','ref_import_failed'].includes(result?.status))
            throw Error(`Кадр ${item.position}: ${result.reason||result.error||'Изображение не создано'}`);
        }catch(error){task.error=String(error.message||error);firstError=firstError||error;save();}
        finally{
          active--;
          if(task&&state.sceneTasks&&!Object.values(task).some(Boolean))delete state.sceneTasks[
           item.scene_id+':'+(item.revision||item.current_revision||1)];
        }
    }
    // Drain already launched requests on both pause and error. Never race a
    // rejecting Promise.all against live results that still need to be saved.
    const runningTasks=new Set();
    const maySend=()=>!firstError&&!isPaused()&&!outage?.open&&cursor<ready.length;
    while(runningTasks.size||maySend()){
      while(maySend()&&runningTasks.size<(outage?.probe?Math.min(2,sendLimit()):sendLimit())){
        const task=processNext().finally(()=>runningTasks.delete(task));
        runningTasks.add(task);
      }
      if(runningTasks.size)await Promise.race(runningTasks);
    }
    if(firstError)throw firstError;
    return waitingForImage.concat([...waiting.values()].flat());
  }

  function referenceKey(ref){return [ref.type,ref.asset_id||ref.portrait||ref.environment||ref.prop||ref.id].join(':');}
  function referenceTaskState(root,item,kind='props') {
    root.referenceTasks=root.referenceTasks||{};
    let key=`${kind}:${item.id}:${item.revision||1}`;
    // Mirage names a portrait order only while it waits in the queue. Once sent, the
    // same order is found by its person; otherwise the bridge would order it twice.
    if(item.person&&!root.referenceTasks[key]?.job)
      key=Object.keys(root.referenceTasks).find(k=>k.startsWith(kind+':')&&root.referenceTasks[k].job?.id===item.person)||key;
    const task=root.referenceTasks[key]||(root.referenceTasks[key]={job:null,result:null,error:null});
    return {local:requestState(root,task),task,key};
  }
  const portraitLost=job=>job?.kind==='characters'&&Boolean(job.casting_generation_id)&&
    Date.now()-(job.sentAt||0)>=HUNG_REQUEST_MS;
  async function releasePortrait(job,api){
    // Frees only the attempt this bridge claimed; the server refuses a foreign one.
    try{
      await api('POST',`/api/characters/${job.id}/cast-failed`,{generation_id:job.casting_generation_id,
        request_id:job.requestId,reason:'Flow не вернул портрет. Нужна новая попытка.'});
    }catch(error){console.warn('[FF Bridge] Portrait attempt was not released:',error);}
  }
  // One portrait without an answer must not stop the others: a request that was
  // never sent or is long lost is dropped, a recent one waits in its own task.
  async function settleSavedPortrait(state,{api,save}){
    const job=state.job;
    if(job?.kind!=='characters'||!job.casting_generation_id||state.result||job.retryPending)return false;
    if(['prepared','not_sent'].includes(job.submissionPhase)||portraitLost(job)){
      await releasePortrait(job,api);
    }else{
      const {task}=referenceTaskState(state,{id:job.casting_generation_id,revision:job.scene_revision},'characters');
      if(task.job&&task.job.requestId!==job.requestId)return false;
      Object.assign(task,{job,result:null,error:null});
      moveRequestOwner(state,task);
    }
    state.job=null;state.result=null;save();
    return true;
  }
  function captureLateReferenceResult(root,message){
    if(message.type!=='result'||typeof message.requestId!=='string')return false;
    const task=Object.values(root?.referenceTasks||{}).find(t=>t.job?.requestId===message.requestId);
    if(!task||task.result)return false;
    const result=imageResult(message.result);
    if(!result)return false;
    task.result=result;task.error=null;
    return true;
  }
  async function processReferencePool(items,options) {
    const {state,save,tell,isPaused=()=>false}=options;
    const selected=items.filter(item=>!item.locked&&!state.done.includes(`props:${item.id}`));
    if(new Set(selected.map(item=>item.id)).size!==selected.length)throw Error('В очереди иллюстраций повторяется ID.');
    const limit=Math.max(1,Math.min(12,options.imageConcurrency||1));
    let cursor=0,firstError=null,active=0;
    async function consume(){
      while(!firstError&&!isPaused()&&cursor<selected.length){
        const item=selected[cursor++];const {local,task}=referenceTaskState(state,item);
        let counted=false;
        try {
          // A successful upload can be resumed without another provider request.
          if(task.job&&!task.result&&['sent','dispatching'].includes(task.job.submissionPhase)){
            const cached=await options.retrieveSavedImageFn?.(task.job);
            if(cached){task.result=cached;save();}
          }
          if(task.result&&task.job){await options.uploadSavedFn(local);task.error=null;save();continue;}
          if(task.job&&!task.result&&!task.job.retryPending&&!['prepared','not_sent'].includes(task.job.submissionPhase)){
            task.error='Flow не подтвердил исход запроса. Проверьте готовую иллюстрацию в проекте Flow и подключение инструмента. Автоповтор отключён.';save();
            tell(`Иллюстрация ${item.name||item.id}: ожидается результат старого запроса; продолжаю остальные.`);continue;
          }
          task.error=null;active++;counted=true;save();
          tell(`ФФ: иллюстраций в работе ${active} / ${limit}; сохранено ${state.done.length}`);
          await processBridgeItem(item,'props',{...options,state:local});
        } catch(error){task.error=String(error.message||error);firstError=firstError||error;save();}
        finally{if(counted)active--;}
      }
    }
    // Always finish and save every request already sent before pausing/updating.
    await Promise.all(Array.from({length:Math.min(limit,selected.length)},()=>consume()));
    if(firstError)throw firstError;
    const unknown=Object.values(state.referenceTasks||{}).filter(t=>t.job&&!t.result&&!t.job.retryPending&&!['prepared','not_sent'].includes(t.job.submissionPhase));
    if(unknown.length)tell(`Остались неподтверждённые запросы иллюстраций: ${unknown.length}. Они сохранены без повторной отправки.`);
  }

  async function processBridgeQueue(options = {}) {
    const {
      project_id,
      sceneIds,
      state,
      save,
      tell,
      api,
      generate,
      isPaused = () => false
    } = options;

    const processRequired = async (item,kind,referenceState) => {
      const scoped=options.parkUnconfirmed&&kind==='scenes';
      const cached=scoped?sceneTaskState(state,item).task:
        kind==='scenes'&&state.sceneTasks?.[`${item.scene_id}:${item.revision||item.current_revision||1}`];
      const itemState=referenceState||(scoped||cached?.job?requestState(state,cached):state);
      const result=await processBridgeItem(item,kind,{...options,state:itemState,isPaused});
      if(['blocked','sdk_failed','reference_import_failed'].includes(result?.status)) {
        throw Error(`Кадр ${item.position||item.name||item.id}: ${result.reason||'Изображение не создано'}. Очередь остановлена; кадр не пропущен.`);
      }
      return result;
    };
    const runReferences = async (entries, summary) => {
      let cursor=0, firstError, streak=0;
      const failed=[],total=entries.length;
      const limit=Math.max(1,Math.min(12,options.imageConcurrency||1));
      async function consume(){
        while(!firstError&&!isPaused()&&cursor<entries.length){
          const {kind,key,again,...entry}=entries[cursor++];
          let item=entry.item;
          const {local,task}=referenceTaskState(state,{...item,id:key,
            person:kind==='characters'&&!item.casting_generation_id?item.id:null},kind);
          try {
            if(task.job&&!task.result&&!task.job.retryPending
                && !['prepared','not_sent'].includes(task.job.submissionPhase)){
              const cached=await options.retrieveSavedImageFn?.(task.job);
              if(cached){task.result=cached;save();}
              else if(portraitLost(task.job)){
                await releasePortrait(task.job,api);
                task.job=null;task.error=null;save();
                item={...item,redraw:Boolean(item.casting_generation_id),casting_generation_id:null};
              }
              else {summary.unconfirmed.push(item.name||key);continue;}
            }
            if(task.job&&task.result){
              await options.uploadSavedFn(local);
              summary.saved++;
              continue;
            }
            tell(`Эталоны Flow · сохранено ${summary.saved} из ${summary.total} · ${item.name||key}`);
            const result=await processRequired(item,kind,local);
            if(['succeeded','already_done'].includes(result?.status)){summary.saved++;streak=0;}
            else summary.unconfirmed.push(item.name||key);
          } catch(error){
            if(kind!=='characters'||flowRestriction(error)){firstError=firstError||error;continue;}
            // One bad portrait does not stop the rest; several in a row mean Flow itself is silent.
            if(task.job&&!task.result&&pictureWithoutFile(error?.message)){
              // The file will never come, so the next start may order a new one at once.
              await releasePortrait(task.job,api);
              task.job=null;task.error=null;save();
              // A single lost file is usually an accident: order it once more after the others.
              if(!again&&++streak<3){
                entries.push({item:{...item,redraw:item.redraw||Boolean(item.casting_generation_id),casting_generation_id:null},kind,key,again:true});
                tell(`Портрет «${item.name||key}» пришёл без файла, закажу его ещё раз.`);continue;
              }
            }
            failed.push({name:item.name||key,error});streak++;
            tell(`Портрет «${item.name||key}» не получен, продолжаю остальные.`);
            if(streak>=3)firstError=firstError||Error('Flow подряд не отдал несколько портретов, поэтому новые не заказываю. '+
              'Возможно, закончился лимит этого аккаунта. Готовые портреты сохранены. Ответ Flow: '+String(error?.message||error).slice(0,200));
          }
        }
      }
      await Promise.all(Array.from({length:Math.min(limit,entries.length)},()=>consume()));
      if(firstError)throw firstError;
      if(failed.length===1&&total===1)throw failed[0].error;
      if(failed.length)throw Error(`Портреты не получены: ${failed.map(f=>f.name).join(', ')}. Остальные сохранены. `+
        'Нажмите старт ещё раз, чтобы заказать недостающие. Ответ Flow: '+String(failed[0].error?.message||failed[0].error).slice(0,200));
      return summary;
    };
    // The picture of a place only helps the frames: refused by Flow, it must not stop them.
    const drawPlace = async item => {
      if(state.placesRefused?.includes(item.id))return;
      try{await processRequired(item,'locations');}
      catch(error){
        if(promptRejection(error,true)!=='policy')throw error;
        state.placesRefused=[...(state.placesRefused||[]),item.id];
        state.job=null;state.result=null;state.error=null;save();
        tell(`Flow не нарисовал место «${item.name}», продолжаю кадры без его образца.`);
      }
    };
    const promptsPath = `/api/projects/${project_id}/prompts?pending_only=1&continuity=1`;
    tell?.('Читаю референсы FrameForge…');
    const initial = await api('GET', promptsPath + '&references_only=1');
    if(options.batchStage === 'portraits'){
      const entries=(initial.characters||[])
        .filter(item=>!item.portrait_confirmed&&!item.portrait&&!item.variants_count)
        .map(item=>({item:{...item,locked:false},kind:'characters',key:item.casting_generation_id||item.id}));
      const summary=await runReferences(entries,{total:entries.length,saved:0,unconfirmed:[]});
      // The places come with the portraits, so the user sees both before starting the frames.
      for(const place of (initial.locations||[]).filter(item=>item.optional)){
        if(isPaused()||summary.unconfirmed.length)break;
        try{await drawPlace(place);}
        catch(error){
          if(flowRestriction(error))throw error;
          tell(`Место «${place.name}» пока не нарисовано, закажу его перед кадрами. ${String(error?.message||error).slice(0,160)}`);
          break;
        }
      }
      return summary;
    }
    const readScenes = async () => {
      tell?.('Готовлю промпты сцен в FrameForge…');
      const scenes=(await api('GET', promptsPath)).scenes||[];
      options.confirmProgress?.(scenes,sceneIds);
      let clearedSavedFailures=false;
      for(const scene of scenes){
        const key='scenes:'+scene.scene_id;
        if(scene.has_image&&state.failedScenes?.[key]){
          delete state.failedScenes[key];
          clearedSavedFailures=true;
        }
      }
      if(clearedSavedFailures)save();
      const unresolved=options.unresolvedScenes||[];
      const explicitlySelected=new Set(options.sceneIds||[]);
      const revisions=new Map(scenes.map(scene=>[scene.scene_id,scene.revision||scene.current_revision]));
      // A scoped request may explicitly select a newer editorial revision.
      // Keep the original attempt parked and never replay that revision.
      const parked=new Set(unresolved.filter(scene=>{
        const revision=revisions.get(scene.id);
        if(scene.filePending&&scenes.some(item=>item.scene_id===scene.id&&item.has_image&&
          (item.revision||item.current_revision)===scene.revision)){
          const key=`${scene.id}:${scene.revision||1}`;
          const task=state.sceneTasks?.[key];
          if(task?.job?.requestId===scene.requestId){task.job=null;task.result=null;task.error=null;save();}
          return false;
        }
        return !explicitlySelected.has(scene.id)||!scene.revision||!(revision>scene.revision);
      }).map(scene=>scene.id));
      if(parked.size!==unresolved.length){
        unresolved.splice(0,unresolved.length,...unresolved.filter(scene=>parked.has(scene.id)));
      }
      return {scenes,items:scenes.filter(scene=>!parked.has(scene.scene_id))};
    };
    const episodeBlocked=new Set();
    const processScenes = async (items,sceneIds=options.sceneIds) => {
      const passOptions={...options,sceneIds,episodeBlocked};
      const scope=sceneIds?new Set(sceneIds):null;
      const inPass=id=>!scope||scope.has(id);
      let waiting=[];
      const reportWaiting=()=>{
        for(const item of waiting)options.continuityWaiting?.add(item.position);
        if(waiting.length&&!isPaused())tell('Связанные кадры ждут предыдущих изображений: '+waiting.length+'.');
      };
      if(options.fillMissing||options.imageConcurrency>1||items.some(item=>item.continuity_previous||item.continuity_contract)){
        waiting=await processScenePool(items,passOptions);
      }
      else for(const item of items){
        if(isPaused())return;
        await processRequired(item,'scenes');
      }
      if(!options.parkUnconfirmed||isPaused()||currentRestriction()){reportWaiting();return;}
      const candidates=await recoverSceneTasks({...passOptions,parkUnknownAdmission:true});
      const unresolved=options.unresolvedScenes;
      if(!candidates.length&&!unresolved.some(candidate=>candidate.deferred&&inPass(candidate.id))){
        unresolved.splice(0,unresolved.length,...unresolved.filter(candidate=>!inPass(candidate.id)));
        if(waiting.length&&!isPaused()&&!currentRestriction())waiting=await processScenePool(waiting,passOptions);
        reportWaiting();
        return;
      }
      const manifest=(await api('GET',promptsPath)).scenes||[];
      const missing=new Map(manifest.filter(item=>!item.has_image&&inPass(item.scene_id)).map(item=>[item.scene_id,item]));
      for(const candidate of unresolved){
        if(candidate.filePending&&candidate.recoveryStatus==='unavailable'&&missing.has(candidate.id)){
          const key=candidate.id+':'+(candidate.revision||1),task=state.sceneTasks?.[key];
          if(task?.job?.requestId===candidate.requestId){task.result=null;task.job.recoveryStatus='unavailable';save();}
          candidate.filePending=false;
          candidate.replaceable=true;
        }
      }
      const otherPass=unresolved.filter(candidate=>!inPass(candidate.id));
      const deferred=unresolved.filter(candidate=>candidate.deferred&&missing.has(candidate.id));
      unresolved.splice(0,unresolved.length,...otherPass,...candidates.filter(candidate=>missing.has(candidate.id)),...deferred);
      // Multiple saved revisions may exist. Dispatch only the current one,
      // at most once per scene, through the same limit as the normal queue.
      const selected=new Set();
      const replacements=unresolved.filter(candidate=>{
        if(candidate.deferred||candidate.filePending)return false;
        const item=missing.get(candidate.id);
        if(!item)return false;
        if(item.ready_for_flow===false||(item.revision||item.current_revision||1)!==candidate.revision||
           selected.has(candidate.id))return false;
        selected.add(candidate.id);
        return true;
      });
      const byScene=new Map(replacements.map(candidate=>[candidate.id,candidate]));
      const resolveReplacement=async (item,_kind,localOptions)=>{
        const candidate=byScene.get(item.scene_id);
        const {local,task}=sceneTaskState(state,item);
        const saved=()=>{
          const index=unresolved.indexOf(candidate);
          if(index>=0)unresolved.splice(index,1);
          return {status:'succeeded'};
        };
        if(task.previousUnknown?.result){
          await options.uploadSavedFn(requestState(state,task.previousUnknown));
          delete task.previousUnknown;save();
          return saved();
        }
        if(task.result){
          await options.uploadSavedFn(local);
          return saved();
        }
        let recoveryOf=candidate.requestId;
        if(candidate.retryReplacement&&task.job?.requestId===candidate.requestId){
          if(isPaused()||currentRestriction())return {status:'result_unknown'};
          const permit=await api('POST','/api/bridge/v1/admission/recovery-retry',{
            project_id:state.projectId,scene_id:item.scene_id,request_id:candidate.requestId});
          if(!permit?.allowed)return {status:'result_unknown'};
          if(task.result||task.previousUnknown?.result||isPaused()||currentRestriction())return {status:'result_unknown'};
          recoveryOf=task.job.recoveryOf;
        }else if(!candidate.replaceable)return {status:'result_unknown'};
        if(task.job){
          task.previousUnknown={job:task.job,result:null,error:task.error};
          moveRequestOwner(state,task.previousUnknown);
          task.job=null;task.error=null;save();
        }
        tell(`Кадр ${item.position}: создаю резервный вариант. Исход первой попытки неизвестен.`);
        try {
          const result=await processBridgeItem(item,'scenes',{...localOptions,
            recoveryOf,recoveryTask:task,
            isPaused:()=>isPaused()||Boolean(currentRestriction())});
          if(['succeeded','already_has_image'].includes(result?.status))return saved();
          return result;
        }catch(error){
          if(currentRestriction()||flowRestriction(error)||flowRateLimited(error)||transientRecoveryError(error))throw error;
          task.error=String(error.message||error);
          if(error.status===422&&task.result){task.job=null;task.result=null;}
          save();
          return {status:'result_unknown'};
        }
      };
      // Recovery uses the same dependency order as ordinary generation.
      if(replacements.length)await processScenePool(replacements.map(c=>missing.get(c.id)),{...passOptions,
        processItem:resolveReplacement,isPaused:()=>isPaused()||Boolean(currentRestriction())});
      // A recovered original may now be available for its waiting descendants.
      if(waiting.length&&!isPaused()&&!currentRestriction()){
        waiting=await processScenePool(waiting,passOptions);
      }
      reportWaiting();
    };
    const runScenesOnce=async()=>{
      const {scenes,items}=await readScenes();
      if(sceneIds)return processScenes(items);
      let lastSaved=0;
      for(const item of scenes){
        if(item.has_image||item.active_generation_id)lastSaved=Math.max(lastSaved,item.position);
      }
      // A frame that still shows its old picture was sent back on purpose: it is drawn before anything new.
      const redraw=new Set(scenes.filter(item=>!item.has_image&&item.active_generation_id).map(item=>item.scene_id));
      const holes=scenes.filter(item=>!item.has_image&&(redraw.has(item.scene_id)||item.position<lastSaved));
      if(!holes.length)return processScenes(items);

      const byId=new Map(scenes.map(item=>[item.scene_id,item]));
      const first=new Set(holes.map(item=>item.scene_id));
      for(const gap of holes){
        let previous=byId.get(gap.continuity_previous?.scene_id);
        while(previous&&!previous.has_image&&!first.has(previous.scene_id)){
          first.add(previous.scene_id);
          previous=byId.get(previous.continuity_previous?.scene_id);
        }
      }
      const gaps=holes.length-redraw.size;
      tell([redraw.size?`Сначала перерисовываю отмеченные кадры · ${redraw.size}.`:'',
        gaps?`${redraw.size?'Затем':'Сначала'} заполняю пропуски внутри готового участка · ${gaps}.`:''].filter(Boolean).join(' '));
      const chosen=items.filter(item=>first.has(item.scene_id));
      // The gaps leave first, but the later frames take the free places at once:
      // a few slow answers must not keep the other places empty.
      if(options.fillMissing){
        const rest=items.filter(item=>!first.has(item.scene_id)).sort((a,b)=>a.position-b.position);
        return processScenes([...chosen.filter(item=>redraw.has(item.scene_id)),...chosen.filter(item=>!redraw.has(item.scene_id)),...rest]);
      }
      await processScenes([...chosen.filter(item=>redraw.has(item.scene_id)),...chosen.filter(item=>!redraw.has(item.scene_id))],[...first]);
      if(isPaused()||currentRestriction())return;
      const after=await readScenes();
      const awaitingFlow=new Set((options.unresolvedScenes||[]).filter(item=>!item.deferred).map(item=>item.id));
      // A hole Flow refused by its rules is skipped until its prompt changes;
      // name it and its reason instead of holding the rest of the plan on it.
      const refusedHole=item=>{
        const prior=state.failedScenes?.['scenes:'+item.scene_id];
        return prior&&prior.sceneRevision===(item.revision||item.current_revision||1)&&
          promptRejection({message:prior.reason,flow:{code:prior.code}},true)==='policy'?prior:null;
      };
      const refused=after.scenes.filter(item=>first.has(item.scene_id)&&!item.has_image&&refusedHole(item));
      if(refused.length){
        const reason=String(refusedHole(refused[0]).reason||'').slice(0,160);
        tell(`Flow отклонил промпт кадров ${refused.map(item=>item.position).join(', ')}${reason?': '+reason:''}. `+
          'Измените промпт этих кадров в FrameForge или нажмите «Сброс кэша», чтобы попробовать их ещё раз. Остальные кадры продолжаю.');
      }
      const stillMissing=after.scenes.filter(item=>first.has(item.scene_id)&&!redraw.has(item.scene_id)&&!awaitingFlow.has(item.scene_id)&&!item.has_image&&
        !refusedHole(item)&&
        !episodeBlocked.has(item.scene_id)&&!(item.continuity_contract&&item.ready_for_flow===false));
      if(stillMissing.length){
        for(const item of stillMissing)options.failedScenePositions?.add(item.position);
        // With automatic filling one stubborn frame no longer holds the plan:
        // the later frames go first and the gap is retried afterwards.
        if(!options.fillMissing){
          tell(`Пропуски требуют продолжения · осталось ${stillMissing.length}. Дальше по плану пока не иду.`);
          return;
        }
        if(options.outage?.open)return;
        tell(`Кадров пока без изображения: ${stillMissing.length}. Продолжаю план и вернусь к ним сам.`);
      }
      const later=after.scenes.filter(item=>!item.has_image&&!first.has(item.scene_id)).map(item=>item.scene_id);
      if(later.length){
        const saved=new Set(after.scenes.filter(item=>item.has_image).map(item=>item.scene_id));
        const independent=[...after.items].sort((a,b)=>a.position-b.position).filter(item=>{
          const previous=item.continuity_previous?.scene_id;
          if(first.has(item.scene_id)||(previous&&!saved.has(previous)))return false;
          saved.add(item.scene_id);
          return true;
        });
        await processScenes(independent,later);
      }
    };
    // Only a changed prompt or reference can help these frames; time cannot.
    const blockedReason=item=>{
      if(item.source_fidelity_retry?.exhausted)return item.source_fidelity_retry.reason||'варианты отклонены проверкой';
      if(item.ready_for_flow===false)return item.flow_error||'не закреплён эталон персонажа';
      const prior=state.failedScenes?.['scenes:'+item.scene_id];
      if(prior?.softenExhausted&&prior.sceneRevision===(item.revision||item.current_revision||1))return prior.reason;
      if(episodeBlocked.has(item.scene_id))return state.blockedScenes?.['scenes:'+item.scene_id]?.reason||'изменился набор эталонов';
      return null;
    };
    const readMissing=async()=>{
      const scope=sceneIds&&new Set(sceneIds);
      const scenes=(await api('GET',promptsPath)).scenes||[];
      options.confirmProgress?.(scenes,sceneIds);
      const missing=scenes.filter(item=>!item.has_image&&!item.active_generation_id&&(!scope||scope.has(item.scene_id)))
        .sort((a,b)=>a.position-b.position);
      const blocked=new Map();
      for(const item of missing){
        const previous=item.continuity_previous;
        const reason=blockedReason(item)||(previous&&blocked.has(previous.scene_id)?`ждёт кадр ${previous.position}`:null);
        if(reason)blocked.set(item.scene_id,{position:item.position,reason:String(reason)});
      }
      return {retry:missing.filter(item=>!blocked.has(item.scene_id)),blocked:[...blocked.values()]};
    };
    // A lost answer used to spend the only reserve attempt of a frame and leave
    // a hole. Once Flow no longer works on the request, start over instead.
    const releaseLostAttempts=async retry=>{
      const unresolved=options.unresolvedScenes||[];
      const left=await recoverSceneTasks({...options,parkUnknownAdmission:true});
      const held=new Set();
      const running=attempt=>{
        const request=pending.get(attempt.job.requestId);
        return Boolean(request&&!request.timedOut)||(attempt.job.recoveryStatus==='running'&&
          Date.now()-(attempt.job.sentAt||0)<HUNG_REQUEST_MS);
      };
      for(const item of retry){
        if(isPaused())return;
        const key=item.scene_id+':'+(item.revision||item.current_revision||1),task=state.sceneTasks?.[key];
        const attempts=[task,task?.previousUnknown].filter(attempt=>attempt?.job);
        if(attempts.some(attempt=>imageResult(attempt.result)))continue;
        if(attempts.some(running)){held.add(item.scene_id);continue;}
        const lost=attempts.some(attempt=>attempt.result||
          !attempt.job.retryPending&&['dispatching','sent'].includes(attempt.job.submissionPhase));
        if(!lost&&!unresolved.some(scene=>scene.id===item.scene_id))continue;
        if(item.google_queue_enabled===true)await api('POST','/api/bridge/v1/admission/release-lost',{
          project_id:state.projectId||project_id,scene_id:item.scene_id,request_ids:attempts.map(attempt=>attempt.job.requestId)});
        if(state.sceneTasks)delete state.sceneTasks[key];
        save();
      }
      unresolved.splice(0,unresolved.length,...left.filter(candidate=>held.has(candidate.id)));
    };
    // Flow may refuse one frame again and again while the others work. Its
    // wording is then the likely cause: rewrite it, at most twice.
    const refusals=new Map();
    const softenStubborn=async(retry,since)=>{
      for(const item of retry){
        const key='scenes:'+item.scene_id,prior=state.failedScenes?.[key];
        if(isPaused()||prior?.code!=='ERR_GEN_FAILED'||Date.parse(prior.at)<since)continue;
        const count=(refusals.get(item.scene_id)||0)+1;refusals.set(item.scene_id,count);
        const attempt=(state.safePrompts?.[key]?.attempt||0)+1;
        if(count<2||attempt>2||prior.fixedPrompt||!prior.prompt)continue;
        try{
          const {prompt:safer}=await api('POST','/api/bridge/v1/soften-prompt',{prompt:prior.prompt,reason:prior.reason,attempt});
          if(!safer||safer.length>4000||safer===prior.prompt)continue;
          state.safePrompts=state.safePrompts||{};
          state.safePrompts[key]={from:prior.prompt,to:safer,attempt};
          refusals.set(item.scene_id,0);save();
          tell(`Кадр ${item.position}: Flow отказывает повторно, переписываю промпт мягче (${attempt} из 2).`);
        }catch(error){console.warn('[FF Bridge] Could not soften a refused prompt:',error);}
      }
    };
    const runScenes=async()=>{
      if(!options.fillMissing)return runScenesOnce();
      const outage=options.outage=options.outage||{streak:0,open:false,probe:false,reason:''};
      const sleep=options.sleepFn||(ms=>new Promise(resolve=>later(resolve,ms)));
      let lastError='',repeats=0;
      const attempt=async work=>{
        try{const value=await work();lastError='';repeats=0;return value;}
        catch(error){
          const text=String(error?.message||error);
          if(isPaused()||currentRestriction()||flowRestriction(error)||flowRateLimited(error)||/проект\S* измени/i.test(text))throw error;
          outage.reason=text;
          if(transientRecoveryError(error)||flowBusy(error))return null;
          // The same non-network error three times in a row is a real stop.
          const kind=text.replace(/[0-9a-f-]{8,}|\d+/gi,'#');
          repeats=kind===lastError?repeats+1:1;lastError=kind;
          if(repeats>=3)throw error;
          return null;
        }
      };
      let started=Date.now(),known=Infinity,stalled=0,rounds=0;
      await attempt(runScenesOnce);
      for(;;){
        if(isPaused()||currentRestriction())return;
        const left=await attempt(readMissing);
        const done=left&&!left.retry.length;
        if(left){
          if(left.retry.length<known)stalled=0;else stalled++;
          known=left.retry.length;
        }else stalled++;
        if(done||stalled>=FILL_STALL_LIMIT){
          options.failedScenePositions?.clear();options.continuityWaiting?.clear();
          const gaps=[...(left?.retry||[]),...(left?.blocked||[])];
          for(const item of gaps)options.failedScenePositions?.add(item.position);
          options.unresolvedScenes?.splice(0);
          options.fillReport={rounds,reason:outage.reason,waiting:(left?.retry||[]).map(item=>item.position),blocked:left?.blocked||[]};
          return;
        }
        if(left&&!outage.open)await softenStubborn(left.retry,started);
        rounds++;
        // This account stays silent: let the other one finish the queue. Pictures
        // without a file mean a spent limit, so another round here is useless.
        if(outage.open&&(stalled>=2||outage.limit||pictureWithoutFile(outage.reason))&&
          await options.switchAccount?.(outage.limit?'limit':'silent',
            outage.limit?'Flow сообщил, что лимит на изображения исчерпан.':outage.reason)){options.switched=true;return;}
        if(isPaused()||currentRestriction())return;
        const names=left?left.retry.map(item=>item.position):[];
        const list=names.slice(0,12).join(', ')+(names.length>12?` и ещё ${names.length-12}`:'');
        for(let rest=FILL_DELAYS[Math.min(stalled,FILL_DELAYS.length-1)];rest>0&&!isPaused();rest-=15000){
          save();
          tell(`Без изображения пока ${names.length||'часть'} кадр.${list?' ('+list+')':''} Повторю сам через ${Math.ceil(rest/1000)} сек.`+
            (outage.reason?' Ответ Flow: '+outage.reason.slice(0,160):''));
          await sleep(Math.min(15000,rest));
        }
        if(isPaused()||currentRestriction())return;
        // After an outage two frames test the water before the full stream.
        outage.probe=outage.open||outage.probe;outage.open=outage.limit=false;outage.streak=0;
        started=Date.now();
        options.failedScenePositions?.clear();options.continuityWaiting?.clear();
        await attempt(async()=>{if(left)await releaseLostAttempts(left.retry);await runScenesOnce();});
      }
    };
    if(Array.isArray(options.generationIds)){
      const portraits=new Map([...(initial.characters||[]),...(initial.manual_characters||[])]
        .map(item=>[item.casting_generation_id,item]));
      const references=new Map((initial.reference_jobs||[]).map(item=>[item.id,item]));
      const summary={total:options.generationIds.length,saved:0,unconfirmed:[]};
      const entries=[];
      for(const id of options.generationIds){
        const portrait=portraits.get(id);
        const item=portrait||references.get(id);
        if(state.done?.includes(`reference_generation:${id}`)){
          summary.saved++;
        }else if(item){
          entries.push({item,kind:portrait?'characters':'reference_jobs',key:id});
        }else{
          summary.unconfirmed.push('задание отсутствует в очереди FrameForge');
        }
      }
      return runReferences(entries,summary);
    }
    if(initial.profile_type==='forgotten_cities'){
      if(!isPaused())await runScenes();
      return;
    }
    const scientific=initial.visual_format==='science_atlas'||(initial.props?.length>0&&initial.props.every(item=>String(item.name||'').startsWith('Атлас / ')));
    const kinds = options.batchStage === 'scenes' ? ['locations', 'props', 'scenes'] : ['characters', 'locations', 'props', 'scenes'];
    for (const kind of kinds) {
      if(isPaused())return;
      // Only explicitly queued manual portraits may supplement the automatic selection.
      if(kind==='scenes'){
        // Frames repeat the confirmed portraits, so they wait for the user's choice.
        if(options.batchStage!=='scenes'&&!sceneIds){
          const people=(await api('GET',promptsPath+'&references_only=1')).characters||[];
          const undecided=people.filter(item=>item.portrait_confirmed===false&&(item.portrait||item.variants_count>0));
          if(undecided.length)throw Error(`Портреты готовы, закрепите их в Мираже: ${undecided.map(item=>item.name).join(', ')}. `+
            'Кадры начнутся после этого: нажмите «Старт» в Мираже или здесь.');
        }
        await runScenes();return;
      }
      const resources = kind === 'characters' ? [...(initial.characters || []), ...(initial.manual_characters || [])] : (initial[kind] || []);
      const items = resources.filter(i => kind !== 'props' || !i.importance || i.importance === 'story');
      if(kind==='props'&&scientific&&options.imageConcurrency>1){await processReferencePool(items,options);continue;}
      const missing=item=>kind==='characters'&&!item.locked&&
        (item.casting_generation_id||!state.done.includes(`characters:${item.id}`));
      for (const item of items) {
        if (isPaused()) return;
        if(missing(item))continue;
        // A ready portrait or place is loaded by the first frame that shows it, several side by side.
        // Loading the whole cast here one by one kept every frame waiting, even for people no frame needs.
        if(item.locked)continue;
        if(kind==='locations'&&item.optional)await drawPlace(item);
        else await processRequired(item,kind);
      }
      const portraits=items.filter(missing);
      const waiting={total:portraits.length,saved:0,unconfirmed:[]};
      if(portraits.length)await runReferences(portraits.map(item=>({item,kind,key:item.casting_generation_id||item.id})),waiting);
      if(waiting.unconfirmed.length&&!isPaused())
        throw Error(`Flow ещё не вернул портрет: ${waiting.unconfirmed.join(', ')}. Остальные готовы. Нажмите старт через 10 минут: потерянный портрет закажется заново.`);
    }
  }

 function isolateCompletedSceneForPortrait(state,generationIds,previousError){
   if(!generationIds || state.job?.kind!=='scenes' || !state.result || !previousError)return false;
   // The image already returned. Preserve it for its own scene; do not regenerate
   // it or let its failed upload block a separately requested portrait.
   state.sceneTasks=state.sceneTasks||{};
   const key=`${state.job.scene_id||state.job.id}:${state.job.scene_revision||1}`;
   state.sceneTasks[key]={job:state.job,result:state.result,error:previousError};
   state.blockedScenes=state.blockedScenes||{};
   state.blockedScenes[`scenes:${state.job.id}`]={reason:previousError,at:new Date().toISOString()};
   state.job=null;state.result=null;
   return true;
 }

 function requestState(root,task){
   const local=new Proxy(root,{
     get(target,key){return ['job','result','error'].includes(key)?task[key]:target[key];},
     set(target,key,value){if(['job','result','error'].includes(key))task[key]=value;else target[key]=value;return true;}
   });
   requestRoots.set(local,root);
   return local;
 }
 function moveRequestOwner(root,task){
   const local=requestState(root,task);
   const request=pending.get(task.job?.requestId);
   if(request){request.owner=local;request.root=root;}
   return local;
 }
 function normalizeVideoFlowError(value,envelope={}){
   const obj=value&&typeof value==='object'?value:{};
   const message=String(obj.message||envelope.message||(typeof value==='string'?value:'Ошибка SDK Flow'));
   const adapterCode=envelope.code||obj.code||null;
   // The legacy hosted adapter invented FLOW_UNKNOWN_ERROR and INTERNAL.
   // These strings are not native evidence of an outage or content policy.
   const legacyFallback=adapterCode==='FLOW_UNKNOWN_ERROR';
   let code=legacyFallback?'FLOW_SDK_UNCLASSIFIED':adapterCode;
   const explicitPublicFigure=/правил[а-я]*[^.]*генераци[а-я]*[^.]*известных людей|policy[^.]*public figures|generation of (?:prominent|famous) people/i.test(message);
   if(explicitPublicFigure)code='FLOW_POLICY_PUBLIC_FIGURE';
   return {name:String(obj.name||envelope.name||'Error'),message,code:code||'FLOW_SDK_UNCLASSIFIED',
     adapterCode,cause:legacyFallback&&obj.cause==='INTERNAL'?'':String(obj.cause||envelope.cause||''),
     codeOrigin:explicitPublicFigure?'provider_message':legacyFallback?'adapter_fallback':obj.codeOrigin||'unreported',
     phase:obj.phase||null,elapsedMs:Number.isFinite(obj.elapsedMs)?obj.elapsedMs:null,remoteReply:true};
 }
 function confirmedVideoFailure(error){
   if(flowRestriction(error))return false;
   const text=String(error?.message||error?.flow?.message||error||'');
   if(/timeout|timed out|таймаут|не ответил|no transferable|decode|network|transport/i.test(text))return false;
   return /\b(ERR_GEN_FAILED|FLOW_CAPABILITY_UNSUPPORTED|ERR_UNSUPPORTED_MODEL|FLOW_POLICY_PUBLIC_FIGURE)\b/.test(text+' '+String(error?.flow?.code||''));
 }
 function videoFailureReason(job,error){
   const flow=error?.flow||{};
   const code=flow.code||'NO_PROVIDER_CODE';
   const message=String(flow.message||error?.message||error||'Неизвестная ошибка');
   // Generic SDK exceptions do not establish a moderation decision or a
   // service outage. Keep the uncertainty tied to this exact request.
   const detail=['FLOW_UNKNOWN_ERROR','FLOW_SDK_UNCLASSIFIED','NO_PROVIDER_CODE'].includes(code)?'SDK не передал точную причину. Это не подтверждает недоступность сервиса или отказ по правилам.':`Код: ${code}.`;
   return `Кадр ${job.position}: ${message}. ${detail} Исход видеозапроса не подтверждён; мост дождётся позднего ответа, затем один раз повторит запрос.`;
 }
 function captureLateVideoResult(root,message){
   if(!root||!['result','scene_video_result','error','scene_video_error'].includes(message.type))return false;
   const tasks=[root,...Object.values(root.videoTasks||{}),root.deferredSceneWork].filter(Boolean);
   const task=tasks.find(t=>t.job?.kind==='scene_video'&&t.job.requestId===message.requestId);
   if(!task)return false;
   if(['error','scene_video_error'].includes(message.type)){
     const error={flow:{code:message.code||message.error?.code,message:message.error?.message||message.error||message.message,remoteReply:true}};
     task.lastResponse={requestId:message.requestId,code:error.flow.code||null,
       message:String(error.flow.message||''),at:new Date().toISOString()};
     if(!confirmedVideoFailure(error)){task.error=videoFailureReason(task.job,error);return true;}
     task.job.remoteFailure={requestId:message.requestId,code:error.flow.code,message:String(error.flow.message)};
     task.error=String(error.flow.message);return true;
   }
   const result=videoResult(message.result||message,message);
   if(!result)return false;
   if(!videoResult(task.result))task.result=result;
   return true;
 }
 async function recoverVideoTasks({state,sceneIds,save,api,uploadSavedFn,previousError}){
   state.videoTasks=state.videoTasks||{};
   const recovery=await api('GET',`/api/projects/${state.projectId}/animation/recovery`);
   const currentScenes=new Map((recovery.scenes||[]).map(scene=>[scene.scene_id,scene]));
   if(state.job?.kind==='scene_video'){
     const key=state.job.requestId;
     if(!key)throw Error('У сохранённого видео нет requestId. Проверьте результат в Flow.');
     if(state.videoTasks[key]?.job&&state.videoTasks[key].job!==state.job)throw Error('Найдено несколько записей одного видеозапроса. Результаты сохранены.');
     const task={job:state.job,result:state.result,error:previousError||state.error,parkedAt:new Date().toISOString()};
     state.videoTasks[key]=task;moveRequestOwner(state,task);
     state.job=null;state.result=null;state.error=null;save();
   }
   const unresolved=[];
   for(const task of Object.values(state.videoTasks)){
     const job=task.job;if(!job)continue;
     const sid=job.scene_id||job.id;
     if(sceneIds&&!sceneIds.includes(sid))continue;
     const current=currentScenes.get(sid);
     if(current?.position&&!job.position){job.position=current.position;save();}
     if(current?.video_asset_id||(current?.resolved_attempt_keys||[]).includes(job.idempotency_key)){
       task.resolvedAttempt={...job,reason:current.video_asset_id?'video_available':'confirmed_no_result'};
       if(task.result)task.resolvedResult=task.result;
       task.job=null;task.result=null;task.error=null;save();continue;
     }
     if(task.result){
       if(videoResult(task.result)){
         await uploadSavedFn(requestState(state,task));task.error=null;save();continue;
       }
       task.error=videoTransferProblem;
       save();
     }
     if(['prepared','not_sent'].includes(job.submissionPhase)){
       await api('POST',`/api/scenes/${sid}/animation/progress`,{
         status:job.model==='gemini-omni-1.1-flash'?'queued_omni':'queued_veo',
         expected_scene_revision:job.scene_revision,idempotency_key:job.idempotency_key,
         source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256});
       task.unsentAttempt={...job};task.job=null;task.error=null;save();continue;
     }
     const rejected=!task.result&&job.remoteFailure?.requestId===job.requestId?job.remoteFailure.message:null;
     if(!task.result&&(rejected||confirmedVideoFailure(task.error))){
       await api('POST',`/api/scenes/${sid}/animation/progress`,{status:'failed',error:rejected||task.error,
         expected_scene_revision:job.scene_revision,idempotency_key:job.idempotency_key,
         source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256});
       task.failedAttempt={...job,error:rejected||task.error};task.job=null;save();continue;
     }
     // Unknown is not a rejection. Preserve this request and exclude its scene
     // from submission while other selected videos may proceed.
     if(task.uncertaintyReportedFor!==job.requestId){
       const evidence=job.lastResponse||task.lastResponse;
       const reason=videoFailureReason(job,evidence?{flow:evidence}:task.error||'Ответ Flow отсутствует');
       await api('POST',`/api/scenes/${sid}/animation/progress`,{
         status:job.model==='gemini-omni-1.1-flash'?'generating_omni':'generating_veo',error:reason,
         expected_scene_revision:job.scene_revision,idempotency_key:job.idempotency_key,
         source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256});
       task.uncertaintyReportedFor=job.requestId;save();
     }
     unresolved.push({scene_id:sid,position:job.position,requestId:job.requestId,idempotency_key:job.idempotency_key});
   }
   return unresolved;
 }
 const VIDEO_LATE_WAIT_MS=10*60*1000;
 // Settles parked video requests without the operator: a late result is
 // uploaded; otherwise, after the wait, the server closes the attempt and
 // decides whether one new attempt is allowed. Returns scene ids to requeue.
 async function settleUncertainVideos({state,unresolved,save,api,uploadSavedFn,tell=()=>{},isPaused=()=>false,
   now=()=>Date.now(),sleep=ms=>new Promise(r=>later(r,ms)),waitMs=VIDEO_LATE_WAIT_MS,pollMs=15000,
   isListening=requestId=>pending.has(requestId)}){
   const retry=[],failed=[],stuck=[],limited=[];
   let waiting=[...unresolved];
   while(waiting.length&&!isPaused()){
     const recovery=await api('GET',`/api/projects/${state.projectId}/animation/recovery`);
     const scenes=new Map((recovery.scenes||[]).map(scene=>[scene.scene_id,scene]));
     const next=[];
     for(const item of waiting){
       const taskOf=()=>Object.values(state.videoTasks||{}).find(t=>t.job?.requestId===item.requestId);
       let task=taskOf();
       if(!task)continue;
       const current=scenes.get(item.scene_id);
       if(task.result||current?.video_asset_id||(current?.resolved_attempt_keys||[]).includes(task.job.idempotency_key)){
         await recoverVideoTasks({state,sceneIds:[item.scene_id],save,api,uploadSavedFn});
         task=taskOf();
         if(!task){tell(`ФФ: кадр ${item.position||'—'}: поздний результат Flow сохранён.`);continue;}
       }
       if([task.error,task.lastResponse?.message,task.job.lastResponse?.message].some(videoUsageLimit)){
         task.job.submissionPhase='not_sent';save();
         await recoverVideoTasks({state,sceneIds:[item.scene_id],save,api,uploadSavedFn});
         limited.push(item.position||item.scene_id);continue;
       }
       // A late reply can only reach a request this page still listens to;
       // a request from an earlier session is settled at once.
       const parkedAt=Date.parse(task.parkedAt||'')||0;
       if(isListening(task.job.requestId)&&now()<parkedAt+waitMs){next.push(item);continue;}
       let resolved;
       try{
         resolved=await api('POST',`/api/scenes/${item.scene_id}/animation/resolve`,{automatic:true,
           expected_scene_revision:current?.current_revision,idempotency_key:task.job.idempotency_key,
           evidence:String(task.error||'')});
       }catch(error){
         stuck.push(item);tell(`ФФ: кадр ${item.position||'—'}: попытку не удалось закрыть (${error?.message||error}).`);continue;
       }
       await recoverVideoTasks({state,sceneIds:[item.scene_id],save,api,uploadSavedFn});
       const status=String(resolved?.scene?.data?.animation?.status||'');
       if(status.startsWith('planned_')){retry.push(item.scene_id);tell(`ФФ: кадр ${item.position||'—'}: Flow не вернул видео. Повторяю запрос один раз.`);}
       else{failed.push(item.position||item.scene_id);tell(`ФФ: кадр ${item.position||'—'}: Flow не вернул видео и после повтора. Кадр останется статичным.`);}
     }
     waiting=next;
     if(waiting.length&&!isPaused()){
       tell(`ФФ: жду поздний ответ Flow по кадрам ${waiting.map(t=>t.position||t.scene_id).join(', ')} (до 10 мин).`);
       await sleep(pollMs);
     }
   }
   return {retry,failed,limited,waiting:[...waiting,...stuck]};
 }
 function scopeSavedWork(state,batchStage,animationsOnly=false){
   if(animationsOnly){
     if(!state.job&&state.deferredSceneWork?.job?.kind==='scene_video'){
       Object.assign(state,state.deferredSceneWork);delete state.deferredSceneWork;
     }
     if(state.job&&state.job.kind!=='scene_video'){
       if(state.deferredImageWork?.job)throw Error('Есть две незавершённые задачи изображений. Обе сохранены; проверьте очередь Flow.');
       state.deferredImageWork={job:state.job,result:state.result,error:state.error};moveRequestOwner(state,state.deferredImageWork);
       state.job=null;state.result=null;state.error=null;
     }
     return;
   }
   if(!state.job&&state.deferredImageWork){Object.assign(state,state.deferredImageWork);delete state.deferredImageWork;}
   if(batchStage==='portraits' && state.job && state.job.kind!=='characters'){
     if(state.deferredSceneWork)throw Error('В мосте сохранено несколько незавершённых задач. Проверьте очередь Flow.');
     state.deferredSceneWork={job:state.job,result:state.result,error:state.error};
     state.job=null;state.result=null;state.error=null;
   }else if(batchStage!=='portraits' && !state.job && state.deferredSceneWork){
     Object.assign(state,state.deferredSceneWork);
     delete state.deferredSceneWork;
   }
 }

 async function processForegroundLayers(options) {
  const {projectId,expectedRevision,state,save,tell,api,generate,isPaused=()=>false,direct=false,
         loadImage=loadSourceImageDataUrl,newId=()=>crypto.randomUUID(),importReference=(...args)=>ensureReferenceMediaId(...args),
         makeComposite=(...args)=>createClientCompositeReference(...args),
         wait=ms=>new Promise(resolve=>later(resolve,ms))}=options;
  const path=`/api/projects/${projectId}/edit/flow-layers`;
  const tasks=state.foregroundTasks||(state.foregroundTasks={});
  const failed=new Map(),refs=new Map(),plates=new Map(),rejections=[];
  const keyOf=job=>`${job.direct?job.scene_id:job.source}:${job.scene_revision}:${job.role}`;
  const ticketKey=job=>`${job.scene_id}:${job.scene_revision}`;
  const tickets=direct?(state.directLayerTickets??={}):{};
  const policyStops=state.layerPolicyStops??={};
  let token=null;
  const post=async body=>{
   if(!token)token=(await api('GET','/api/session')).token;
   try{return await api('POST',path,body,token);}
   catch(error){
    if(error.status!==403)throw error;
    token=(await api('GET','/api/session')).token;
    return api('POST',path,body,token);
   }
  };
  const ensureProject=async()=>{
   if((await api('GET','/api/projects/current')).project_id!==projectId)
    throw Error('Активный проект изменился. Сохранённые слои останутся в исходном проекте.');
  };
  const release=async job=>{
   if(!job.admission_request_id)return;
   await api('POST','/api/bridge/v1/admission/failure',{scene_id:job.scene_id,
    request_id:job.admission_request_id,code:'COMPOSITION_REJECTED'});
   delete tickets[ticketKey(job)];save();
  };
  const admit=async item=>{
   if(!item.admission_prompt)return null;
   const key=ticketKey(item),requestId=tickets[key]||(tickets[key]=newId());
   save();
   const deadline=Date.now()+60000;
   while(!isPaused()){
    const slot=await api('POST','/api/bridge/v1/admission',{scene_id:item.scene_id,request_id:requestId,
     revision:item.scene_revision,prompt:item.admission_prompt});
    if(slot.allowed)return requestId;
    if(['uploaded','rejected','failed','superseded'].includes(slot.state)){
     delete tickets[key];save();
     throw Error('Предыдущая попытка завершена. Запустите слои ещё раз.');
    }
    if(Date.now()>=deadline||['fail','uncertain','needs_resolution','error_response','error_access','error_request','transport_unknown','blocked_preflight'].includes(slot.state))
     throw Error(slot.reason||'Не получено разрешение Flow.');
    tell(slot.reason||'Ожидается проверка сцены…');
    await wait(2500);
   }
   return null;
  };
  const saveLayer=async (key,task)=>{
   const {job,result}=task;
   const {source,role,scene_id,scene_revision,position}=job;
   tell(`Слои Flow · кадр ${position}: проверяю ${role==='background'?'чистый фон':'передний план'}…`);
   try{
    if(!result?.base64){
     failed.set(scene_id,position);
     if(job.direct)await release(job);
    }else{
     const saved=await post({action:'save',source,role,scene_id,scene_revision,image:result.base64,
      ...(job.direct?{admission_request_id:job.admission_request_id}:{})});
     if(job.direct&&role==='background')plates.set(ticketKey(job),saved);
     if(job.direct&&role==='foreground')delete tickets[ticketKey(job)];
     rememberImageAck(state,job.requestId);
    }
   }catch(error){
    if(![400,404,409,413,415,422].includes(error.status))throw error;
    failed.set(scene_id,position);
    rejections.push(`кадр ${position}: ${error.message}`);
    if(job.direct)await release(job);
   }
   delete tasks[key];save();flushImageAcks(state);
  };
  // Save known results first. An uncertain paid request is never resent.
  for(const [key,task] of Object.entries(tasks)){
   const {job}=task;
   if(job.role==='motion'){delete tasks[key];save();continue;}
   if(Boolean(job.direct)!==direct)continue;
   if(!task.result&&!isPaused()&&['sent','dispatching'].includes(job.submissionPhase)){
    const cached=await retrieveSavedImage(job,(request,type)=>generate(request,type,state));
    if(cached){task.result=cached;save();}
   }
   if(task.result)await saveLayer(key,task);
   else if(job.remoteFailure||['prepared','not_sent'].includes(job.submissionPhase)){delete tasks[key];save();}
   else failed.set(job.scene_id,job.position);
  }
  if(isPaused())return null;
  const {jobs,blocked=[]}=await api('GET',path);
  for(const item of blocked){
   if(failed.has(item.scene_id))continue;
   failed.set(item.scene_id,item.position);
   rejections.push(`кадр ${item.position}: ${item.reason}`);
  }
  for(const [index,planned] of jobs.entries()){
   if(isPaused())return null;
   const item={...planned};
   const policyStop=policyStops[item.scene_id];
   if(policyStop?.revision===item.scene_revision){
    failed.set(item.scene_id,item.position);
    rejections.push(`кадр ${item.position}: ${policyStop.reason}`);
    continue;
   }
   if(policyStop)delete policyStops[item.scene_id];
   if(failed.has(item.scene_id))continue;
   if(direct&&item.role==='foreground'&&!item.source){
    const plate=plates.get(ticketKey(item));
    if(!plate?.source){failed.set(item.scene_id,item.position);rejections.push(`кадр ${item.position}: чистый фон недоступен`);continue;}
    Object.assign(item,{source:plate.source,image_url:plate.image_url,source_sha256:plate.source_sha256});
   }
   await ensureProject();
   const key=keyOf(item),refKey=`${item.source}:${item.scene_revision}`;
   const sceneKey='scenes:'+item.scene_id;
   let mediaId=refs.get(refKey)||(state.refAssets?.[sceneKey]===item.source?state.refs?.[sceneKey]:null);
   if(item.source&&(typeof mediaId!=='string'||!mediaId||mediaId.startsWith('imported_'))){
    tell(`Слои Flow · кадр ${item.position}: загружаю исходник…`);
    const sourceData=await loadImage(item.image_url,item.source_sha256);
    const imported=await generate({requestId:newId(),scene_id:item.scene_id,scene_revision:item.scene_revision,
     source_image_asset_id:item.source,source_image_sha256:item.source_sha256,imageDataUrl:sourceData,
     sourceImageDataUrl:sourceData},'import_source_image',null);
    if(imported?.source_image_asset_id!==item.source||imported?.source_image_sha256!==item.source_sha256||
       typeof imported?.mediaId!=='string'||!imported.mediaId||imported.mediaId.startsWith('imported_')){
     failed.set(item.scene_id,item.position);continue;
    }
    mediaId=imported.mediaId;refs.set(refKey,mediaId);
   }
   const referenceImageMediaIds=item.source?[mediaId]:[];
   const requestedRefs=item.references||[];
   try{
    if(requestedRefs.length+referenceImageMediaIds.length>2){
     const composite=await makeComposite(item,requestedRefs.map(ref=>({ref})));
     if(!composite?.data_url||composite.count!==requestedRefs.length)throw Error('Не удалось собрать все референсы слоя.');
     const asset=`layer-references:${composite.sha256}`;
     let id=refs.get(asset);
     if(!id){
      const imported=await generate({requestId:newId(),scene_id:item.scene_id,scene_revision:item.scene_revision,
       source_image_asset_id:asset,imageDataUrl:composite.data_url,sourceImageDataUrl:composite.data_url},'import_source_image',null);
      if(!imported?.mediaId)throw Error('Flow не принял лист референсов слоя.');
      id=imported.mediaId;refs.set(asset,id);
     }
     item.prompt+='\nA labeled reference sheet defines identity only. Output a single layer.';
     if(item.prompt.length>4000)throw Error('Промпт с листом референсов превышает предел Flow.');
     referenceImageMediaIds.push(id);
    }else for(const ref of requestedRefs){
     const refId=await importReference(ref,item.position);
     if(!refId)throw Error(`Не удалось загрузить референс ${ref.name||''}.`);
     referenceImageMediaIds.push(refId);
    }
   }catch(error){
    failed.set(item.scene_id,item.position);rejections.push(`кадр ${item.position}: ${error.message}`);
    if(direct&&tickets[ticketKey(item)])await release({...item,admission_request_id:tickets[ticketKey(item)]});
    continue;
   }
   if(isPaused())return null;
   await ensureProject();
   let ticket=null;
   if(direct){
    try{ticket=await admit(item);}
    catch(error){failed.set(item.scene_id,item.position);rejections.push(`кадр ${item.position}: ${error.message}`);continue;}
    if(isPaused())return null;
   }
   let job={...item,requestId:newId(),kind:'foreground_layer',id:item.scene_id,referenceImageMediaIds,
    ...(direct?{admission_request_id:ticket}:{}),
    aspectRatio:item.aspect_ratio,modelDisplayName:state.flowImageModel,submissionPhase:'prepared'};
   const task=tasks[key]={job,result:null};save();
   tell(`Слои Flow · ${index+1}/${jobs.length} · кадр ${item.position}: ${item.role==='background'?'чистый фон':direct?'генерирую переднюю сцену':'выделяю переднюю сцену'}…`);
   for(;;){
    try{task.result=await generate(job,'generate',task);save();break;}
    catch(error){
     const rejected=promptRejection(error);
     const compact=rejected==='format'?compactRejectedPrompt(job.prompt):job.prompt;
     if(compact!==job.prompt&&!job.formatRetried&&compact.length<=4000&&!isPaused()){
      job=task.job={...job,requestId:newId(),prompt:compact,formatRetried:true,remoteFailure:null,submissionPhase:'prepared'};
      save();
      tell(`Кадр ${item.position}: исправляю формат промпта слоя и повторяю один раз.`);
      continue;
     }
    if(!job.remoteFailure&&!confirmedRemoteFailure(error)&&
       !['prepared','not_sent'].includes(job.submissionPhase))
     throw Error(`Кадр ${item.position}: ${error.message} Запрос не будет отправлен повторно. Нажмите «Запустить генерацию в Flow», чтобы продолжить с остальных кадров.`);
    if(direct)await release(job);
     failed.set(item.scene_id,item.position);
     rejections.push(`кадр ${item.position}: ${error.message}`);
     if(rejected==='policy')policyStops[item.scene_id]={revision:item.scene_revision,reason:error.message};
     delete tasks[key];save();break;
    }
   }
   if(failed.has(item.scene_id))continue;
   await saveLayer(key,task);
  }
  if(isPaused())return null;
  await ensureProject();
  const result=await post({action:'finish',expected_revision:expectedRevision});
  return {...result,failed:[...failed.values()],rejections};
 }


 async function run(sceneIds=null,generationIds=null,imagesOnly=false,batchStage=null,expectedProjectId=null,animationsOnly=false,foregroundPairs=false,directLayers=false) {
  if(running)return;
  if(currentRestriction()){tell(restrictionMessage);return;}
  if(!peer){tell('Откройте инструмент с адаптером v1');return;}
  const cooldown=GM_getValue(recoveryKey(getFlowProjectId()),null);
  if(cooldown?.rateLimitCount&&Date.now()<cooldown.nextAt){tell(cooldownMessage(cooldown));return;}
  running=true;pauseRequested=false;progressAt=Date.now();runFlowProject=getFlowProjectId();keepAwake();
  lateNotice=null;queueProgress=null;
  pauseController=new AbortController();
  const signal=pauseController.signal;
  runOptions=[sceneIds,generationIds,imagesOnly,batchStage,expectedProjectId,animationsOnly,foregroundPairs,directLayers];
  const untilPause=operation=>{
   const interrupted=()=>Error('Чтение очереди остановлено пользователем.');
   if(signal.aborted)return Promise.reject(interrupted());
   return new Promise((resolve,reject)=>{
    const abort=()=>reject(interrupted());
    signal.addEventListener('abort',abort,{once:true});
    operation().then(resolve,reject).finally(()=>signal.removeEventListener('abort',abort));
   });
  };
  const queueApi=(method,path,data)=>method==='GET'?
    untilPause(()=>api(method,path,data)):api(method,path,data);
  let recoveryFailed=false;const openedOthers=new Set();
  const switchable=!generationIds&&!animationsOnly&&!foregroundPairs&&!directLayers&&batchStage!=='portraits';
  // Give the unfinished queue to the user's other Flow account. The answer is
  // true only once its tab has taken over; every missing tab is opened one time.
  // Clips have credits of their own: their frames are listed one by one.
  const switchAccount=async(kind,reason,clips=null)=>{
   if(!(clips?.length||switchable)||pauseRequested||currentRestriction()||!runOptions?.[4])return false;
   const ask=more=>api('POST','/api/bridge/v1/failover',{kind,reason:String(reason||'').slice(0,200),
    project_id:runOptions[4],flow_project_id:runFlowProject,adapter_instance_id:adapterInstanceId,
    scene_ids:clips||sceneIds,images_only:!clips&&imagesOnly,batch_stage:clips?null:batchStage,...more});
   try{
    let answer=await ask();
    const openOther=()=>{
     const url=answer?.switched?null:answer?.open_url;
     if(!url||openedOthers.has(url)||typeof GM_openInTab!=='function'||
        !FLOW_PROJECT_URL.test(url))return false;
     openedOthers.add(url);
     GM_openInTab(url,{active:true,insert:true});
     return true;
    };
    if(openOther()){
     for(let left=120;left>0&&!answer?.switched&&!pauseRequested;left-=3){
      save();tell(`${clips?'В этом аккаунте закончились кредиты на видео':'Этот аккаунт Flow не отдаёт кадры'}. Открываю другой и жду его мост · ${left} сек.`);
      await queueDelay(3000);
      if(!pauseRequested)answer=await ask();
      if(!answer?.switched&&!answer?.open_url)break;
      if(openOther())left=120;
     }
     // No other tab came up: an open account may take the clips when it is free.
     if(clips&&!answer?.switched&&!pauseRequested)answer=await ask({wait:true});
    }
    if(!answer?.switched)return false;
    tell(`Очередь передана: ${answer.account}. Кадры продолжит его вкладка. Причина: ${String(reason||'Flow не отдаёт кадры').slice(0,160)}`);
    return true;
   }catch(error){console.warn('[FF Bridge] Account handover failed:',error);return false;}
  };
  tell('Проверяю соединение с инструментом Flow…');
  try {
   await untilPause(()=>generate({requestId:crypto.randomUUID()},'ping'));
   tell('Запрашиваю право запуска для этой вкладки…');
   if(!await untilPause(()=>claimFlowBridge(()=>pauseRequested))||pauseRequested)return;
   tell('Читаю активный проект FrameForge…');
   const {project_id}=await queueApi('GET','/api/projects/current');
   if(!project_id)throw Error('В ФФ нет активного проекта');
   if(expectedProjectId && project_id!==expectedProjectId)throw Error('Активный проект ФФ изменился. Повторите запуск из нужного проекта.');
   const flowProject=runFlowProject;
   if(!flowProject||getFlowProjectId()!==flowProject)throw Error('Откройте проект Google Flow для подключения моста.');
   checkSavedRestriction(project_id,flowProject);
   if(currentRestriction())return;
   if(pauseRequested)return;
   runOptions[4]=project_id;
   const recoveryId=recoveryKey(getFlowProjectId());
   const previousRecovery=GM_getValue(recoveryId,null);
   GM_setValue(recoveryId,{enabled:true,projectId:project_id,args:runOptions,
     attempts:previousRecovery?.enabled?previousRecovery.attempts||0:0,
     rateLimitCount:previousRecovery?.projectId===project_id?previousRecovery.rateLimitCount||0:0,nextAt:0});
   const montageRevision=foregroundPairs?(await queueApi('GET',`/api/projects/${project_id}/edit`)).revision:null;
   tell('Читаю настройки и сохранённую очередь…');
   const flowSettings=await queueApi('GET','/api/settings');
   state=loadQueue(project_id,flowProject);
   if(!state){
    const legacy=GM_getValue(STORE,null);
    if(legacy?.projectId===project_id&&legacy?.flowProject===flowProject)state=legacy;
   }
   syncGalleryProject(project_id,flowProject);
   if(hostCapabilities.has('scope_ack')){
    tell('Жду подтверждения проекта от Flow…');
    await waitForScope({projectId:project_id,flowProject});
   }
   flushImageAcks(state);
   if(!state)state={projectId:project_id,flowProject,refs:{},refAssets:{},done:[],job:null,result:null,diagnostics:[],sdkFailures:{},sdkCircuits:{}};
   state.refs=state.refs&&typeof state.refs==='object'?state.refs:{};
   state.refAssets=state.refAssets&&typeof state.refAssets==='object'?state.refAssets:{};
   state.diagnostics=Array.isArray(state.diagnostics)?state.diagnostics:[];
   // v0.1.50 adds Lite → standard-model failover.  A circuit written by an
   // older bridge would block the request before that recovery can run.
   // Preserve references, completed frames and diagnostics; discard only its
   // obsolete SDK failure memory once during the state migration.
   if(state.bridgeStateVersion!==BRIDGE_STATE_VERSION){
    state.sdkFailures={};
    state.sdkCircuits={};
    state.bridgeStateVersion=BRIDGE_STATE_VERSION;
   }
   state.sdkFailures=state.sdkFailures&&typeof state.sdkFailures==='object'?state.sdkFailures:{};
   state.sdkCircuits=state.sdkCircuits&&typeof state.sdkCircuits==='object'?state.sdkCircuits:{};
   state.flowImageModel=['🍌 Nano Banana 2 Lite','🍌 Nano Banana 2','🍌 Nano Banana Pro'].includes(flowSettings?.flow_image_model)?flowSettings.flow_image_model:'🍌 Nano Banana 2';
   scopeSavedWork(state,batchStage,animationsOnly);
   // A failure belongs to the previous attempt.  Never show it as the state of
   // a fresh user-started run after the bridge or Flow app has been reloaded.
   const previousError=state.error;
    state.error=null;
    isolateCompletedSceneForPortrait(state,generationIds,previousError);
    moveUnreadableSceneResult(state,save);
    if(state.job&&state.job.kind!=='scenes'&&state.job.kind!=='scene_video'&&!imageResult(state.result)&&
       ['sent','dispatching'].includes(state.job.submissionPhase)&&!pauseRequested){
     const cached=await retrieveSavedImage(state.job);
     if(cached){state.result=cached;save();}
    }
    const unresolvedVideos=(!batchStage&&!generationIds&&!imagesOnly)?await recoverVideoTasks({state,sceneIds,save,api,uploadSavedFn:uploadSaved,previousError}):[];
    await settleSavedPortrait(state,{api,save});
    if(state.job&&!state.result&&!state.job.retryPending&&!state.job.admissionPending){
     const savedJob=state.job;
     const staleStaticSync=state.job.kind!=='scene_video'&&state.refs[state.job.kind+':'+state.job.id];
     const unsent=['prepared','not_sent'].includes(state.job.submissionPhase)&&!state.job.casting_generation_id;
     if(savedJob.kind==='scenes'&&!staleStaticSync&&!unsent){
      const {task}=sceneTaskState(state,{scene_id:savedJob.id,revision:savedJob.scene_revision});
      if(task.job&&task.job.requestId!==savedJob.requestId)throw Error('По кадру сохранено несколько попыток. Сначала проверьте результаты в Flow.');
      if(!task.job)Object.assign(task,{job:savedJob,result:null,error:previousError});
      moveRequestOwner(state,task);
     }else if(!staleStaticSync&&!unsent){
      throw Error('Предыдущая попытка не подтверждена. Проверьте Flow; повторно автоматически не запускаю.');
     }
     state.job=null;state.result=null;save();
    }
   save();
   compositeImports.clear();state.separateRefused=false;
   const capabilities=!animationsOnly&&batchStage!=='portraits'&&!generationIds&&!directLayers
     ?await queueApi('GET','/api/editorial-capabilities'):{};
   const parkUnconfirmed=capabilities.flow_unknown_frame_recovery===true;
   // An older server cannot free lost attempts; keep the previous behaviour there.
   const fillMissing=parkUnconfirmed&&capabilities.flow_release_lost===true;
   const failedScenePositions=new Set(),continuityWaiting=new Set(),readRequests=new Set();
   const retrieveSavedImageFn=job=>{
    if(readRequests.has(job.requestId))return null;
    readRequests.add(job.requestId);
    return retrieveSavedImage(job);
   };
   tell('Проверяю сохранённые результаты…');
   const unresolvedScenes=!animationsOnly&&batchStage!=='portraits'
     ?await recoverSceneTasks({state,sceneIds,generationIds,save,tell,api,uploadSavedFn:uploadSaved,
       parkUnknownAdmission:capabilities.park_unknown_flow_admission===true,parkUnconfirmed,fillMissing,
       retrieveSavedImageFn,retrieveImageBatchFn:capabilitiesForRecovery(),isPaused:()=>pauseRequested}):[];
   if(unresolvedScenes.length)tell(`Сохранены неподтверждённые запросы кадров ${unresolvedScenes.map(s=>s.position||s.id).join(', ')}. Продолжаю остальные кадры.`);
   // A cached rejected image from an earlier browser session must be discarded.
   // The ordinary scene loop below will generate a fresh candidate.
   if(sceneIds&&state.job?.kind==='scenes'&&!sceneIds.includes(state.job.id)){
    throw Error('В мосте сохранён незавершённый другой кадр. Сначала завершите или разберите его в Flow.');
   }
   if(generationIds&&state.job&&!generationIds.includes(state.job.casting_generation_id||state.job.id))throw Error('В мосте есть другая незавершённая задача. Сначала завершите её.');
   try { await uploadSaved(); }
   catch(error){
    if(handleSourceRejection(error, state, save, tell, state?.job?.position)) {
     // Durable semantic decision: queue loop resumes the saved correction or skips the exhausted scene.
    } else if(!await retryRejectedScene(error,state,{api,save,tell}))throw error;
   }
   if(state.job?.kind==='scenes'&&state.job.retryPending){
    const job=state.job;
    Object.assign(sceneTaskState(state,{scene_id:job.id,revision:job.scene_revision}).task,{job,result:null,error:null});
    state.job=null;save();
   }
    const queueOptions={
      project_id,fillMissing,switchAccount,unresolvedScenes,parkUnconfirmed,failedScenePositions,continuityWaiting,
      sceneIds,
      generationIds,
      batchStage,
      state,
      save,
      tell,
      api:queueApi,
      generate,
      ensureReferenceMediaIdFn: ensureReferenceMediaId,
      createClientCompositeReferenceFn: createClientCompositeReference,
      generateImageFn: generateImageWithModelFailover,
      uploadSavedFn: uploadSaved,
      CHANNEL,
      MAX_SCENE_RETRIES,
      MAX_SDK_SCENE_RETRIES,
      imageConcurrency:effectiveImageConcurrency(),
      imageConcurrencyFn:effectiveImageConcurrency,
      sleepFn:queueDelay,
      waitForCapacityFn:waitForFlowCapacity,
      retrieveSavedImageFn,
      retrieveImageBatchFn:capabilitiesForRecovery(),
      confirmProgress,
      isPaused: () => pauseRequested
    };
    const referenceSummary=!animationsOnly&&!directLayers?await processBridgeQueue(queueOptions):null;
   if(queueOptions.switched)return;
   let layerSummary=null;
   if(!pauseRequested&&foregroundPairs)layerSummary=await processForegroundLayers({
    projectId:project_id,expectedRevision:montageRevision,state,save,tell,api,generate,direct:directLayers,isPaused:()=>pauseRequested
   });
   if(!pauseRequested&&!generationIds&&!imagesOnly&&!batchStage) {
    const animData=await api('GET',`/api/projects/${project_id}/animation/jobs`);
    const veoJobs=(animData.jobs||[]).filter(job=>(!sceneIds||sceneIds.includes(job.scene_id))&&!unresolvedVideos.some(t=>t.scene_id===job.scene_id));
    console.log('[FF Bridge] Animation jobs from server:', veoJobs);
    if(animData.plan_mode==='economy'&&veoJobs.length>5){
     throw Error('Превышен лимит 5 Veo jobs в экономном режиме');
    }
    let maxVeo=animData.plan_mode==='economy'?5:veoJobs.length;
    let processedVeo=0;
    const failedVideos=[];
    // Parked requests are settled without the operator: a late result is
    // saved, otherwise the scene gets one new attempt appended to this queue.
    const settleAndRequeue=async list=>{
     if(!list.length)return;
     const settled=await settleUncertainVideos({state,unresolved:list,save,api,
       uploadSavedFn:uploadSaved,tell,isPaused:()=>pauseRequested});
     unresolvedVideos.push(...settled.waiting);failedVideos.push(...settled.failed);
     if(settled.limited?.length)throw Error(videoUsageLimitMessage);
     if(!settled.retry.length||pauseRequested)return;
     const queued=await api('POST',`/api/projects/${project_id}/animation/generate`,{scene_ids:settled.retry});
     const ok=new Set((queued.scenes||[]).filter(s=>['queued_omni','queued_veo'].includes(s.status)).map(s=>s.scene_id));
     const again=((await api('GET',`/api/projects/${project_id}/animation/jobs`)).jobs||[]).filter(j=>ok.has(j.scene_id));
     for(const id of settled.retry)if(!again.some(j=>j.scene_id===id)){
      const position=veoJobs.find(j=>j.scene_id===id)?.position;failedVideos.push(position||id);
     }
     veoJobs.push(...again);maxVeo+=again.length;
    };
    // The current tool makes several clips at once; an older one makes one.
    const pooled=()=>adapterVideoConcurrency>1;
    const working=new Map();
    let videoIndex=0,startedVeo=0,savedVeo=0,allowed=Infinity,fatal=null;
    const report=(job,message)=>{
     if(!pooled()){
      tell(`Видео ${Math.min(processedVeo+1,maxVeo)} из ${maxVeo} · кадр №${job.position||'—'} · ${message}${serverVideoConcurrency>1?' · по одному: обновите MirageBridge':''}`);
      return;
     }
     const inWork=[...working.values()].map(item=>item.job.position||'—').sort((x,y)=>x-y).join(', ');
     tell(`Видео: готово ${savedVeo} из ${maxVeo}${inWork?` · в работе кадры ${inWork}`:''} · №${job.position||'—'}: ${message}`);
    };
    // One clip from the source image to the saved file. Every request keeps its
    // own record in state.videoTasks, so a reload never mixes or repeats them.
    const makeVideo=async job=>{
     const omni=job.engine==='omni_flash'||job.model==='gemini-omni-1.1-flash';
     const progress=(status,error)=>api('POST',`/api/scenes/${job.scene_id}/animation/progress`,{
      status,...(error?{error}:{}),expected_scene_revision:job.scene_revision,idempotency_key:job.idempotency_key,
      source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256
     });
     report(job,'Проверяю исходный кадр');

     const active=await api('GET','/api/projects/current');
     if(active.project_id!==project_id)throw Error('Активный проект изменился');

     if(job.requires_direction_refresh===true||(job.prompt_contract&&job.prompt_contract!=='image-motion/3')){
      // Submitted/unknown scenes were excluded by recoverVideoTasks above.
      // Also exclude a saved successful result waiting to be uploaded. Only
      // an entirely unsent scene may receive a new prompt and request key.
      const saved=[state,...Object.values(state.videoTasks||{}),state.deferredSceneWork].filter(Boolean);
      if(saved.some(t=>t.job?.kind==='scene_video'&&(t.job.scene_id||t.job.id)===job.scene_id))
       throw Error(`Кадр ${job.position}: есть сохранённая попытка Flow. Промпт не изменён; сначала сохраните её результат.`);
      report(job,'Готовлю описание движения');
      const updated=await api('POST',`/api/projects/${project_id}/animation/prepare-direction`,{
       scene_id:job.scene_id,expected_scene_revision:job.scene_revision,idempotency_key:job.idempotency_key,
       source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256,not_sent:true
      });
      if(updated.prompt_contract!=='image-motion/3'||!updated.prompt||!updated.idempotency_key||!Number.isInteger(updated.scene_revision))
       throw Error('ФФ не подтвердил актуальность описания движения. Видеозапрос не отправлен.');
      Object.assign(job,updated);
     }

     // Remote media IDs are handles, not durable source-image identities.
     // A new unsent video attempt always imports its exact current image.
     // Submitted/unknown attempts are recovered above with their original
     // request + media ID; they never pass through this fresh-import path.
     if(!job.source_image_asset_id||!job.source_image_sha256)
      throw Error(`Кадр ${job.position}: отсутствует исходное изображение для анимации.`);
     report(job,'Передаю исходный кадр в Flow');
     const sourceImageData=await loadSourceImageDataUrl(job.source_image_url||`/api/assets/${job.source_image_asset_id}`,job.source_image_sha256);
     if(!sourceImageData)throw Error(`Кадр ${job.position}: не удалось прочитать исходный PNG.`);
     const importRes=await generate({
      requestId:crypto.randomUUID(),
      channel:CHANNEL,
      type:'import_source_image',
      scene_id:job.scene_id,
      scene_revision:job.scene_revision,
      source_image_asset_id:job.source_image_asset_id,
      source_image_sha256:job.source_image_sha256,
      imageDataUrl:sourceImageData,
      sourceImageDataUrl:sourceImageData,
      base64:sourceImageData.split(',')[1]
     },'import_source_image');
     if(!importRes||importRes.source_image_asset_id!==job.source_image_asset_id||importRes.source_image_sha256!==job.source_image_sha256||!importRes.mediaId){
      throw Error(`Ошибка: в Flow импортирован неактуальный исходный кадр ${job.position}`);
     }
     const sceneMediaId=importRes.mediaId;
     state.diagnostics=Array.isArray(state.diagnostics)?state.diagnostics:[];
     state.diagnostics.push({at:new Date().toISOString(),phase:'video_source_imported',
      scene_id:job.scene_id,idempotency_key:job.idempotency_key,
      source_image_asset_id:job.source_image_asset_id,source_image_sha256:job.source_image_sha256,
      mediaId:sceneMediaId});
     state.diagnostics=state.diagnostics.slice(-40);save();
     if(pauseRequested)return;

     // 2. Strict I2V launch
     const requestId=crypto.randomUUID();
     const task={job:{
      requestId,
      kind:'scene_video',
      type:'scene_video',
      scene_id:job.scene_id,
      id:job.scene_id,
      position:job.position,
      submissionPhase:'prepared',
      scene_revision:job.scene_revision,
      source_image_asset_id:job.source_image_asset_id,
      source_image_sha256:job.source_image_sha256,
      firstFrameImageMediaId:sceneMediaId,
      referenceImageMediaIds:[sceneMediaId],
      model:job.model||'veo-3.1-lite',
      prompt:job.prompt,
      duration_seconds:job.duration_seconds||(job.model==='gemini-omni-1.1-flash'?6:5),
      resolution:job.resolution||(job.model==='gemini-omni-1.1-flash'?'720p':undefined),
      aspect_ratio:job.aspect_ratio||'16:9',
      idempotency_key:job.idempotency_key
     },result:null,error:null};
     state.videoTasks=state.videoTasks||{};
     state.videoTasks[requestId]=task;
     const owner=requestState(state,task);
     const forget=()=>{delete state.videoTasks[requestId];save();};
     const park=reason=>{
      task.error=reason;task.parkedAt=new Date().toISOString();save();
      return recoverVideoTasks({state,sceneIds:[job.scene_id],save,api,uploadSavedFn:uploadSaved});
     };
     // The request was refused before any work: the scene returns to the queue.
     const returnToQueue=async()=>{
      task.job.submissionPhase='not_sent';save();
      await progress(omni?'queued_omni':'queued_veo');
      forget();
     };
     save();
     const engineLabel=omni?'Omni 1.1 Flash':'Veo 3.1 Lite';
     await progress(omni?'generating_omni':'generating_veo');
     report(job,`${engineLabel} создаёт видео`);
     console.log('[FF Bridge] Calling generate for scene_video I2V:', task.job);
     try {
      task.result=await generate(task.job,'scene_video',owner);
     } catch(error) {
      const refused=error?.flow?.code==='FLOW_BUSY'||flowRateLimited(error)&&!videoUsageLimit(error)&&!pageOutOfCredits();
      if(refused&&!pauseRequested){
       await returnToQueue();
       // Flow accepts fewer clips than asked: go on with those it does accept.
       if(working.size>1){
        allowed=working.size-1;startedVeo--;veoJobs.splice(videoIndex,0,job);
        report(job,`Flow не принял ещё одно видео. Продолжаю по ${allowed}.`);
        return;
       }
       if(error.flow.code==='FLOW_BUSY')throw Error('Flow занят предыдущим запросом. Новый видеозапрос не запущен; продолжите после его завершения.');
       throw error;
      }
      if(videoUsageLimit(error)||error?.flow?.remoteReply===true&&error.flow.code!=='FLOW_BUSY'&&pageOutOfCredits()){
       await returnToQueue();
       throw Error(videoUsageLimitMessage);
      }
      // A remote error is an adapter reply, not proof that no video exists.
      // Park this request; a transport timeout still stops for recovery.
      const code=error?.flow?.code||error?.code||(/\bERR_GEN_FAILED\b/.test(error?.flow?.message||error?.message||'')?'ERR_GEN_FAILED':null);
      if(pauseRequested){
       task.error=error.message;task.parkedAt=new Date().toISOString();save();
       throw error;
      }
      if(!confirmedVideoFailure(error)){
       const reason=videoFailureReason(job,error);
       task.job.lastResponse={requestId,code:code||null,
         message:String(error?.flow?.message||error?.message||error),remoteReply:error?.flow?.remoteReply===true,at:new Date().toISOString()};
       save();
       if(error?.flow?.remoteReply!==true){
        await progress(omni?'generating_omni':'generating_veo',reason);
        // Flow went silent after the request was sent: the video may still
        // arrive. Other transport errors stop the queue.
        if(!/не ответил за 4 минуты/.test(String(error?.message||''))){
         task.error=reason;task.parkedAt=new Date().toISOString();save();
         throw Error(reason);
        }
        const parkedNow=await park(reason);
        processedVeo++;
        tell(`ФФ: кадр ${job.position}: Flow не ответил за 4 минуты. Жду поздний результат.`);
        // An older tool stays busy with this clip, so nothing else can start.
        if(pooled())unresolvedVideos.push(...parkedNow);
        else await settleAndRequeue(parkedNow);
        return;
       }
       unresolvedVideos.push(...await park(reason));processedVeo++;
       tell(`ФФ: исход запроса кадра ${job.position} не подтверждён. Попытка сохранена; продолжаю остальные выбранные видео.`);
       return;
      }
      addDiagnostic(task.job,error,'video_sdk_error');
      await progress('failed',`${engineLabel}: ${error?.flow?.message||error?.message||code} (${code})`);
      state.failedVideoJobs=state.failedVideoJobs||{};
      state.failedVideoJobs[job.idempotency_key]={scene_id:job.scene_id,position:job.position,code,at:new Date().toISOString()};
      forget();
      failedVideos.push(job.position);processedVeo++;
      tell(`ФФ: кадр ${job.position} получил отказ ${code}. Продолжаю остальные видео.`);
      return;
     }
     save();
     if(!videoResult(task.result)){
      unresolvedVideos.push(...await park(videoTransferProblem));processedVeo++;
      tell(`Кадр ${job.position}: ${videoTransferProblem}`);
      return;
     }
     report(job,'Сохраняю видео в FrameForge');
     await uploadSaved(owner);
     forget();
     processedVeo++;savedVeo++;
     report(job,'видео сохранено');
    };
    for(;;) {
     const next=!pauseRequested&&!fatal&&videoIndex<veoJobs.length&&startedVeo<maxVeo;
     const limit=Math.min(allowed,effectiveVideoConcurrency());
     // A clip that Flow never answered still takes a place in the tool.
     const occupied=Math.max(working.size,pooled()?hostPool.videos||0:0);
     if(next&&(occupied<limit||!working.size&&!unresolvedVideos.length)){
      const job=veoJobs[videoIndex++];startedVeo++;
      const entry={job};
      working.set(job.scene_id,entry);
      entry.done=makeVideo(job).catch(error=>{
       // Clips already in the making are finished and saved before the stop.
       if(!fatal||videoUsageLimit(error))fatal=error;
      }).finally(()=>working.delete(job.scene_id));
      continue;
     }
     if(working.size){await Promise.race([...working.values()].map(entry=>entry.done));continue;}
     if(pauseRequested||fatal||!unresolvedVideos.length)break;
     const before=veoJobs.length;
     try{await settleAndRequeue(unresolvedVideos.splice(0));}
     catch(error){fatal=error;continue;}
     if(veoJobs.length===before&&videoIndex>=veoJobs.length)break;
    }
    if(fatal){
     if(videoUsageLimit(fatal)&&!pauseRequested&&
        await switchAccount('video',fatal.message,[...new Set(veoJobs.map(job=>job.scene_id))]))return;
     throw fatal;
    }
    if(failedVideos.length){
     tell(`Очередь видео завершена. Не созданы кадры: ${failedVideos.join(', ')}. Готовые клипы сохранены.`);
     return;
    }
   }
   if(!pauseRequested){
    if(layerSummary)tell(layerSummary.applied?
     `Слои Flow готовы · сцен в монтаже: ${layerSummary.paired}.${layerSummary.failed.length?` Без пары слоёв: ${layerSummary.failed.join(', ')}.`:''}${layerSummary.rejections[0]?` ${layerSummary.rejections[0]}`:''}`:
     layerSummary.reason);
    else if(unresolvedVideos.length)tell(`Остальные выбранные видео обработаны. Неподтверждённых попыток: ${unresolvedVideos.length} (кадры ${unresolvedVideos.map(t=>t.position||t.scene_id).join(', ')}). Мост проверит их при следующем запуске.`);
    else if(continuityWaiting.size){
     tell('Ждут предыдущих изображений кадры: '+[...continuityWaiting].sort((a,b)=>a-b).join(', ')+'. Готовые кадры сохранены.');
    }
    else if(queueOptions.fillReport&&failedScenePositions.size){
     const {waiting,blocked,reason,rounds}=queueOptions.fillReport;
     tell((waiting.length?`Flow не отдал кадры ${waiting.join(', ')} после ${rounds} повторов.${reason?' Последний ответ: '+reason.slice(0,200)+'.':''} Нажмите «ФФ: старт / продолжить» — попытки начнутся заново. `:'')+
      (blocked.length?'Без правки не создать: '+blocked.map(item=>`кадр ${item.position} (${item.reason.slice(0,120)})`).join('; ')+'. ':'')+
      'Готовые изображения сохранены.');
    }
    else if(unresolvedScenes.length||failedScenePositions.size){
     const missing=new Set([...failedScenePositions,...unresolvedScenes.map(s=>s.position||s.id)]);
     const files=unresolvedScenes.filter(item=>item.filePending);
     const recovery=files.length?' Ожидают файл из галереи Flow: '+files.map(item=>
       `${item.position||item.id} (запрос ${item.requestId.slice(0,8)})`).join(', ')+'.':'';
     tell(`Остальные кадры обработаны. Кадры без результата в FrameForge: ${[...missing].join(', ')}. Готовые изображения сохранены.`+recovery);
    }
    else if(referenceSummary){
     const {saved,total,unconfirmed}=referenceSummary;
     tell(saved===total?`Варианты эталонов сохранены: ${saved} из ${total}. Проверьте и закрепите их в FrameForge.`:
      `Эталоны сохранены частично: ${saved} из ${total}. Без подтверждения: ${[...new Set(unconfirmed)].join(', ')}. Проверьте очередь в FrameForge.`);
    }
    else if(batchStage==='portraits')tell('Портреты готовы к проверке. Проверьте их в FrameForge и запустите сцены той же кнопкой.');
    else {
     const rejected=Object.values(state.failedScenes||{}).filter(item=>promptRejection({message:item.reason,flow:{code:item.code}},true));
     const missing=Object.entries(state.blockedScenes||{}).filter(([key,item])=>item.attempts&&(!sceneIds||sceneIds.includes(key.slice(7))));
     tell(missing.length?`Очередь обработана. Требуют перегенерации кадры: ${missing.map(([key,item])=>item.position||key.slice(7)).join(', ')}.`:
      rejected.length?`Очередь завершена. Требуют правки промпта: ${rejected.map(item=>item.position).join(', ')}.`:
       'Очередь завершена. Мост подключён и ждёт следующую команду.');
    }
   }else{
    tell(pausedMessage);
   }
  }catch(e){
   if(flowRestriction(e))pauseForFlowRestriction(state?.job?.requestId);
   if(pauseRequested&&!currentRestriction()){
    if(e.message!=='Чтение очереди остановлено пользователем.'&&state){
     addDiagnostic(state.job,e);state.error=e.message;save();
    }
    return;
   }
   if(!pauseRequested&&!currentRestriction()&&flowRateLimited(e)){
    const key=recoveryKey(getFlowProjectId());
    const intent=GM_getValue(key,null);
    // A short «too many requests» gets one wait first; a spent allowance does not.
    if((usageLimited(e)||intent?.rateLimitCount>=1)&&await switchAccount('limit',e.flow?.message||e.message))return;
    if(intent?.enabled){
     const rateLimitCount=(intent.rateLimitCount||0)+1;
     const delay=Math.min(3600000,120000*2**Math.min(rateLimitCount-1,5));
     const delayed={...intent,rateLimitCount,nextAt:Date.now()+delay};
     GM_setValue(key,delayed);
     recoveryFailed=true;
     tell(cooldownMessage(delayed));
     return;
    }
   }
   recoveryFailed=!pauseRequested&&!currentRestriction()&&(flowBusy(e)||transientRecoveryError(e));
   const retryIntent=recoveryFailed?retryRecovery():null;
   console.error('[FF Bridge Error]', e);
   if(state){addDiagnostic(state.job,e);state.error=e.message;save();}
   tell(flowBusy(e)&&retryIntent?.enabled?
    e.message+` Очередь продолжится автоматически через ${Math.ceil(Math.max(0,retryIntent.nextAt-Date.now())/1000)} сек.`:
    e.message);
  }finally{
   if(!recoveryFailed&&!currentRestriction()&&!pauseRequested)stopRecovery();
   running=false;pauseController=null;runOptions=null;runFlowProject=null;allowSleep();
   if(pauseRequested&&!currentRestriction())tell(pausedMessage);
   else updateQueueButtons();
   void heartbeat();
  }
 }
 async function finishProviderResume(projectId,flowProject,ownsAdapter){
  const hold=currentRestriction();
  if(!hold?.resumeRequested)return;
  if(hold.resumeProject!==flowProject){tell('Откройте проект Flow, где появилась проверка.');return;}
  if(!peer){tell('Ожидаю подключения инструмента Flow.');return;}
  if(ownsAdapter===undefined){tell('Сервер FrameForge ещё работает на старой версии. Перезапустите FrameForge, чтобы продолжить.');return;}
  if(!ownsAdapter){tell('Другая вкладка подключена к FrameForge. Нажмите «Проверить связь» в этой вкладке.');return;}
  const intent=GM_getValue(recoveryKey(flowProject),null);
  const remaining=[...pending.values()].filter(request=>!request.timedOut).length;
  if(running||remaining){
   tell(remaining?`Жду ответы на отправленные запросы Flow · осталось ${remaining}.`:
    'Сохраняю результаты текущей очереди в FrameForge.');
   return;
  }
  // User confirmation unlocks the controls. It does not establish that a
  // previous provider request failed, so its durable record stays intact.
  // The check belongs to the Google account, not to one story: the queue of
  // another project waits in its own record and never holds the open one.
  const waiting=intent?.pausedByProvider&&intent.projectId&&intent.projectId!==projectId;
  if(waiting)GM_setValue(recoveryKey(flowProject)+':'+intent.projectId,intent);
  GM_setValue(FLOW_RESTRICTION,false);
  pauseRequested=false;
  tell(waiting?'Пауза снята. Можно запускать открытый проект: нажмите «ФФ: старт / продолжить». Очередь прежнего проекта сохранена, к ней можно вернуться в любой момент.':
   'Пауза снята. Нажмите «ФФ: старт / продолжить».');
 }
 let forceClaim=false;
 async function claimFlowBridge(isCancelled=()=>false) {
  const deadline=Date.now()+300000;
  let askedTakeover=false;
  while(!isCancelled()){
   const response=await heartbeat(true,isCancelled);
   if(isCancelled())return false;
   if(response?.owns_adapter)return true;
   if(!response?.handoff_pending){
    // The old Flow tab may be closed while its lease still looks busy.
    // Only the user can tell; ask before taking the bridge over.
    if(response?.takeover_available&&confirm('В Flow ещё работает другой проект FrameForge.\n\nОстановить его и привязать мост к этой вкладке и открытому сейчас проекту? Незавершённые запросы прежнего проекта будут прерваны, уже сохранённые кадры останутся.')){
     forceClaim=true;
     try{const taken=await heartbeat(true,isCancelled);if(taken?.owns_adapter){tell('Мост перепривязан к этой вкладке.');return true;}}
     finally{forceClaim=false;}
    }
    if(response?.takeover_available){
     check.textContent='Остановить и привязать';
     check.title='Остановить работу другого проекта и привязать мост к открытому проекту';
    }
    tell(response?.reason?response.reason+(response.takeover_available?' Нажмите «Остановить и привязать».':''):'Не удалось подключить этот мост к FrameForge.');
    return false;
   }
   if(Date.now()>=deadline){
    tell('Прежний мост ещё сохраняет результаты. Повторите подключение после его остановки.');
    return false;
   }
   tell('Прежний мост сохраняет активные кадры. После этого подключится этот проект Flow.');
   // The previous tab may be gone or stuck; after a short wait let the user
   // stop it and bind this tab instead of waiting up to five minutes.
   if(response?.takeover_available&&Date.now()>deadline-290000&&!askedTakeover){
    askedTakeover=true;
    if(confirm('Прежняя вкладка Flow ещё числится в работе с этим проектом.\n\nОстановить её и привязать мост к этой вкладке? Незавершённые запросы прежней вкладки будут прерваны, уже сохранённые кадры останутся.')){
     forceClaim=true;
     try{const taken=await heartbeat(true,isCancelled);if(taken?.owns_adapter){tell('Мост перепривязан к этой вкладке.');return true;}}
     finally{forceClaim=false;}
    }
   }
   await queueDelay(2500);
  }
  return false;
 }
 const projectLine=document.createElement('div');
 projectLine.style.cssText='font-size:12px;color:#efba68;overflow-wrap:anywhere';
 projectLine.hidden=true;
 root.append(projectLine);
 let announcedTool = null;
 const FLOW_PROJECT_URL=/^https:\/\/flow\.google\.com\/(?:u\/\d+\/)?project\//;
 async function heartbeat(claimAdapter=false,isCancelled=()=>false) {
  while(claimAdapter&&heartbeatBusy&&!isCancelled())await new Promise(resolve=>later(resolve,100));
  if(heartbeatBusy||isCancelled())return;
  if(lastHeartbeat)noteSleep(Date.now()-lastHeartbeat);
  heartbeatBusy=true;lastHeartbeat=Date.now();
  updateProgressDetails();
  try {
   const flowProject=getFlowProjectId();
   if(!flowProject)return {owns_adapter:false,reason:'Откройте проект Google Flow для подключения моста.'};
   const toolPath=location.pathname.match(/(?:^|\/u\/\d+\/|\/)project\/[A-Za-z0-9_-]+\/tool\/[A-Za-z0-9_-]+\/?$/)?.[0];
   if(peer&&toolPath&&announcedTool!==toolPath){
    // An older server does not know addresses of a second Google account.
    try{await api('POST','/api/bridge/v1/discover-tool',{path:toolPath,video_pool:adapterVideoConcurrency>1});}
    catch(error){if(error.status!==400)throw error;}
    announcedTool=toolPath;
   }
   const {project_id}=await api('GET','/api/projects/current');
   if(!project_id)return {owns_adapter:false,reason:'В FrameForge нет доступного проекта. Создайте или импортируйте проект, затем нажмите «Проверить связь».'};
   if(isCancelled())return;
   if(running&&runOptions?.[4]&&
      (runOptions[4]!==project_id||runFlowProject!==flowProject))requestPause();
   syncGalleryProject(project_id,flowProject);
   if(!running){
    if(state&&state.projectId!==project_id)queueProgress=null;
    checkSavedRestriction(project_id,flowProject);
   }
   const hold=currentRestriction();
   if(hold&&!hold.resumeRequested)tell(restrictionMessage);
   const response=await api('POST','/api/bridge/v1/heartbeat',{
    project_id,flow_project_id:flowProject,
    adapter_connected:Boolean(peer),running,status:status.textContent,ack_command_id:ackCommandId,
    provider_hold:Boolean(currentRestriction()),own_project:true,can_open_tabs:typeof GM_openInTab==='function',account_index:Number(flowAccountIndex),
    will_resume:!running&&!pauseRequested&&!currentRestriction()&&Boolean(peer)&&GM_getValue(recoveryKey(flowProject),null)?.enabled===true,
    adapter_instance_id:adapterInstanceId,script_version:BUILD.split('/')[1],reference_batches:true,foreground_parallax:true,foreground_direct:true,scoped_scene_start:true,reference_casting:true,character_casting:true,quota_admission:true,images_only:true,animations_only:true,animation_direction_refresh:true,animation_direction_contract:'image-motion/3',video_recovery:true,staged_image_batch:true,image_concurrency:adapterImageConcurrency,active_image_requests:activeImageRequests(),active_import_requests:activeImports(),adapter_build:hostedBuild,claim_adapter:claimAdapter,force_claim:Boolean(claimAdapter&&forceClaim)
   });
   if(typeof response.project_title==='string'&&(tabProject.id!==project_id||tabProject.title!==response.project_title||tabProject.account!==(response.account_name||''))){
    Object.assign(tabProject,{id:project_id,title:response.project_title,account:response.account_name||''});
    projectLine.textContent=['Проект: '+tabProject.title,tabProject.account].filter(Boolean).join(' · ');
    projectLine.hidden=false;
    // The link stays confirmed: results on their way must not be dropped.
    if(binding?.confirmed&&binding.projectId===project_id)postScope();
   }
   if(typeof response.open_url==='string'&&FLOW_PROJECT_URL.test(response.open_url)&&typeof GM_openInTab==='function'){
    // The queue needs one more account. A tab at work must stay in front.
    GM_openInTab(response.open_url,{active:!running,insert:true});
   }
   if(Number.isInteger(response.image_concurrency_limit))
    serverImageConcurrency=Math.max(1,Math.min(12,response.image_concurrency_limit));
   if(Number.isInteger(response.video_concurrency_limit))
    serverVideoConcurrency=Math.max(1,Math.min(5,response.video_concurrency_limit));
   if(Number.isInteger(response.batch_pause_seconds))
    serverBatchPauseMs=Math.max(0,Math.min(3600,response.batch_pause_seconds))*1000;
   if(Number.isInteger(response.long_pause_every))longPauseEvery=Math.max(0,Math.min(5000,response.long_pause_every));
   if(Number.isInteger(response.long_pause_seconds))longPauseMs=Math.max(0,Math.min(7200,response.long_pause_seconds))*1000;
   if(currentRestriction()?.resumeRequested)await finishProviderResume(project_id,flowProject,response.owns_adapter);
   const intent=GM_getValue(recoveryKey(flowProject),null);
   if(!running&&intent?.enabled&&intent.rateLimitCount&&Date.now()<intent.nextAt&&!currentRestriction())tell(cooldownMessage(intent));
   const recovery=recoveryAction({intent,running,
     livePending:[...pending.values()].some(request=>!request.timedOut),
     restricted:Boolean(currentRestriction()),
     elapsed:Date.now()-progressAt,now:Date.now()});
   if(response.owns_adapter===true&&intent?.projectId===project_id&&peer&&!pauseRequested){
    if(recovery==='reload'&&!watchdogReloading){
     retryRecovery();
     watchdogReloading=true;
     tell('Очередь сохранена. Обновляю вкладку Flow для восстановления связи.');
     location.reload();return;
    }
    if(recovery==='resume'&&!response.command){
     tell('Автовосстановление: сначала сохраняю готовые результаты, затем продолжаю очередь.');
     void run(...intent.args);
    }
   }
   const command=response.command;
   if(command&&command.id!==processedCommandId&&command.project_id===project_id
      && !(command.action==='start'&&running)){
    processedCommandId=command.id;ackCommandId=command.id;
    if(command.action==='start'&&!currentRestriction())void run(Array.isArray(command.scene_ids)?command.scene_ids:null,Array.isArray(command.generation_ids)?command.generation_ids:null,command.images_only===true,command.batch_stage,command.project_id,command.animations_only===true,command.foreground_pairs===true,command.direct_layers===true);
    if(command.action==='pause')requestPause();
    if(command.action==='check'&&!running)later(()=>void heartbeat(true),0);
   }
   return response;
  }catch(e){
   const reason='ФФ недоступен: '+e.message;
   if(!running)tell(reason);
   return {owns_adapter:false,reason};
  }
  finally{heartbeatBusy=false;}
 }
 // Refresh the adapter lease immediately when returning from reference selection.
 document.addEventListener?.('visibilitychange',()=>{if(document.hidden)void beatWhileHidden();else{runDueTimers();void heartbeat();}});
 setInterval(()=>{void beatWhileHidden();void heartbeat();},2500);
 void heartbeat();void beatWhileHidden();
 check.addEventListener('click',async()=>{
  if(check.disabled)return;
  check.disabled=true;
  check.textContent='Проверяю…';
  try{
   if(!peer)throw Error('Адаптер Flow ещё не подключён.');
   await generate({requestId:crypto.randomUUID()},'ping');
   if(!running){
    const attached=await claimFlowBridge(()=>running);
    if(!attached&&!running){
     check.textContent='Мост не привязан';
     throw Error('Не удалось привязать этот мост к FrameForge.');
    }
   }
   const {project_id}=await api('GET','/api/projects/current');
   const binding=await api('GET','/api/bridge/v1/status?adapter='+encodeURIComponent(adapterInstanceId));
   if(!project_id||!binding.connected||binding.project_id!==project_id||
      binding.adapter_instance_id!==adapterInstanceId){
    check.textContent='Мост не привязан';
    throw Error('FrameForge ещё не подтвердил привязку этой вкладки к открытому проекту.');
   }
   if(hostCapabilities.has('scope_ack')){
    const flowProject=getFlowProjectId();
    syncGalleryProject(project_id,flowProject);
    await waitForScope({projectId:project_id,flowProject});
   }
   check.textContent='Мост подключён';
   check.title='FrameForge подтвердил связь с этой вкладкой и открытым проектом';
   if(!running&&status.textContent===adapterReadyMessage){
    const paused=GM_getValue(recoveryKey(getFlowProjectId()),null)?.pausedByUser;
    tell(paused?pausedMessage:'Мост подключён к открытому проекту. Очередь ждёт запуска.');
   }
  }catch(error){
   if(check.textContent==='Проверяю…')check.textContent='Нет связи';
   check.title=error.message;
  }finally{
   check.disabled=false;
  }
 });
 start.addEventListener('click',async()=>{
  if(running||hasPendingFlowWork())return;
  const key=recoveryKey(getFlowProjectId());
  let intent=GM_getValue(key,null);
  if(intent?.projectId){
   try {
    const {project_id}=await api('GET','/api/projects/current');
    if(intent.projectId!==project_id)intent=GM_getValue(key+':'+project_id,null);
   }catch(error){tell(error.message);return;}
  }
  return (intent?.pausedByProvider||intent?.pausedByUser)&&Array.isArray(intent.args)?run(...intent.args):run();
 });
 clearRestriction.addEventListener('click',()=>{
  const hold=currentRestriction(),flowProject=getFlowProjectId();
  if(!hold||!flowProject)return;
  // The warning may have come in another Flow project, and that one may be deleted by now.
  // The first press opens it; the second one here is the user's word that the check is over.
  const elsewhere=hold.flowProject&&hold.flowProject!==flowProject;
  if(elsewhere&&hold.elsewhereOffered!==flowProject){
   GM_setValue(FLOW_RESTRICTION,{...hold,resumeRequested:false,elsewhereOffered:flowProject});
   const url=location.origin+(flowAccountIndex==='0'?'':'/u/'+flowAccountIndex)+'/project/'+encodeURIComponent(hold.flowProject);
   const opened=typeof GM_openInTab==='function'&&FLOW_PROJECT_URL.test(url);
   if(opened)GM_openInTab(url,{active:true,insert:true});
   tell((opened?'Проверка появилась в другом проекте Flow, он открыт в новой вкладке. ':'Проверка появилась в другом проекте Flow. ')+
    'Если Flow больше ничего не просит или тот проект удалён, вернитесь сюда и ещё раз нажмите «Проверка в Flow завершена».');
   return;
  }
  GM_setValue(FLOW_RESTRICTION,{...hold,resumeRequested:true,resumeProject:flowProject});
  tell(restrictionMessage);
  void heartbeat(true);
 });
 pause.addEventListener('click',requestPause);
 pace.addEventListener('click',()=>{
  const normal=!normalPace();
  GM_setValue(FLOW_PACE,normal);
  if(normal)batchRestUntil=Math.min(batchRestUntil,Date.now()+serverBatchPauseMs);
  batchStarted=0;
  tell(normal?'Обычный режим: скорость из настроек Mirage. При предупреждении Flow очередь всё равно встанет на паузу.':
   'Бережный режим: меньше кадров сразу и отдых между пачками.');
  updateQueueButtons();signalFlowCapacity();
 });
 reset.addEventListener('click',async()=>{
  if(currentRestriction()){tell(restrictionMessage);return;}
  if(running||pending.size||state?.job||state?.result||state?.deferredImageWork||state?.deferredSceneWork||Object.values(state?.foregroundTasks||{}).some(task=>task.result)||Object.values(state?.videoTasks||{}).some(task=>task.job||task.result)||Object.values(state?.sceneTasks||{}).some(task=>task.job||task.result)||Object.values(state?.referenceTasks||{}).some(task=>task.job||task.result)){tell('Есть незавершённые запросы. Сохраните результаты перед сбросом.');return;}
  try{
   const {project_id}=await api('GET','/api/projects/current');
   const flowProject=getFlowProjectId();
   if(!flowProject)throw Error('Откройте проект Google Flow для подключения моста.');
   if(project_id){
    const key=queueKey(project_id,flowProject),cached=loadQueue(project_id,flowProject);
    if(Object.values(cached?.sceneTasks||{}).some(t=>t.job||t.result||t.previousUnknown?.job)||
       cached?.job||cached?.result){tell('Сначала сохраните незавершённые результаты.');return;}
    GM_setValue(key,null);
    for(const id of cached?.sceneTaskKeys||[])GM_deleteValue(sceneStoreKey(key,id));
   }
   GM_setValue(STORE,null);
   state=null;pending.clear();running=false;
   tell('Кэш моста сброшен. Нажмите «ФФ: старт / продолжить».');
  }catch(e){tell('Ошибка сброса: '+e.message);}
 });

  if (typeof globalThis !== 'undefined') {
    globalThis.FFBridgeQueue = {
      normalizeVideoFlowError,confirmedVideoFailure,videoFailureReason,
      scopeSavedWork,recoverVideoTasks,captureLateVideoResult,settleUncertainVideos,
      getFlowProjectId,recoveryAction,transientRecoveryError,
      sceneTaskState,
      recoverSceneTasks,moveUnreadableSceneResult,captureLateSceneResult,captureLateReferenceResult,imageResult,uploadSaved,waitForFlowCapacity,signalFlowCapacity,effectiveImageConcurrency,
      confirmedRemoteFailure,
      processScenePool,referenceTaskState,processReferencePool,
      ensureReferenceMediaId,
      loadSourceImageDataUrl,
      handleSourceRejection,
      processBridgeItem,
      processBridgeQueue,
      isolateCompletedSceneForPortrait,
      settleSavedPortrait,
      isRejectedComposition,
      formatStageError,
      videoBridgeJob,processForegroundLayers
    };
  }
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = {
      normalizeVideoFlowError,confirmedVideoFailure,videoFailureReason,
      scopeSavedWork,recoverVideoTasks,captureLateVideoResult,settleUncertainVideos,
      getFlowProjectId,recoveryAction,transientRecoveryError,
      sceneTaskState,
      recoverSceneTasks,moveUnreadableSceneResult,captureLateSceneResult,captureLateReferenceResult,imageResult,uploadSaved,waitForFlowCapacity,signalFlowCapacity,effectiveImageConcurrency,
      confirmedRemoteFailure,
      processScenePool,referenceTaskState,processReferencePool,
      ensureReferenceMediaId,
      loadSourceImageDataUrl,
      handleSourceRejection,
      processBridgeItem,
      processBridgeQueue,
      isolateCompletedSceneForPortrait,
      settleSavedPortrait,
      isRejectedComposition,
      formatStageError,
      videoBridgeJob,processForegroundLayers
    };
  }

})();
