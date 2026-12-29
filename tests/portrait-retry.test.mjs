import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {lab,PNG} from './flow_lab.mjs';
const code=fs.readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
const ui=fs.readFileSync(new URL('../imagegen/static/app.js',import.meta.url),'utf8');
function bridge(){
 const context={URL,console,setTimeout,clearTimeout,setInterval:()=>0,crypto:{randomUUID:()=> 'request-1'},location:{pathname:'/project/flow/tool/tool'},
  GM_getValue:(_,fallback)=>fallback,GM_setValue:()=>{},GM_xmlhttpRequest:o=>o.onload({status:200,responseText:JSON.stringify(o.url.endsWith('/current')?{project_id:'p'}:{})}),
  window:{addEventListener:()=>{}},document:{body:{append:()=>{}},createElement:()=>({style:{},append:()=>{},addEventListener:()=>{}})}};
 vm.runInNewContext(code,context);return context.FFBridgeQueue;
}
test('scoped portrait ignores old done cache, claims exact job and generates once',async()=>{
 const b=bridge(),calls=[],state={done:['characters:c'],refs:{'characters:c':'old-media'},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 await b.processBridgeItem({id:'c',name:'Doctor',prompt:'One solo marker portrait',locked:false,casting_generation_id:'g-new'},'characters',{
  project_id:'p',state,save:()=>{},tell:()=>{},api:async(method,path,data)=>{calls.push({method,path,data});return {project_id:'p',ok:true};},
  generateImageFn:async job=>{calls.push({generate:job.casting_generation_id});return {base64:'AA==',mediaId:'new',mimeType:'image/png'};},
  uploadSavedFn:async current=>{calls.push({upload:current.job.casting_generation_id});current.job=null;current.result=null;}
 });
 assert.equal(calls.filter(c=>c.generate).length,1);assert.equal(calls.find(c=>c.generate).generate,'g-new');
 assert.equal(calls.find(c=>c.path?.endsWith('/cast-start')).data.generation_id,'g-new');
 assert.equal(calls.find(c=>c.upload).upload,'g-new');
});
test('scoped queue never generates other characters or scenes',async()=>{
 const flow=lab({manifest:{characters:[{id:'c',name:'C',prompt:'C',casting_generation_id:'g'},{id:'other',name:'O',prompt:'O'}],
  scenes:[{scene_id:'s',position:1,prompt:'S',flow_prompt:'S',revision:1,current_revision:1,references:[]}]}});
 flow.send({type:'ready'});
 await flow.command({id:'cast',action:'start',project_id:'p',scene_ids:null,generation_ids:['g'],images_only:false});
 await flow.until(()=>flow.uploads().length,'the portrait');await new Promise(done=>setTimeout(done,100));
 assert.deepEqual(flow.sent.map(m=>[m.kind,m.id]),[['characters','c']]);
});
test('UI creates one request and dispatches only returned generation ID',async()=>{
 const calls=[],context=vm.createContext({current:'p',currentSettings:{image_backend:'flow'},picked:new Map(),refresh:async()=>{},showNotice:()=>{},
 api:async(path,body)=>{calls.push({path,body});return path==='/bridge/v1/status'?{connected:true,project_id:'p',character_casting:true,running:false}:{generation_ids:['g'],state:'queued'};}});
 vm.runInContext(ui.slice(ui.indexOf('async function regenerateCharacter('),ui.indexOf('function subjectGender(')),context);
 await context.regenerateCharacter({id:'c'});
 assert.equal(calls.find(c=>c.path.endsWith('/cast')).body.count,1);
 assert.deepEqual(Array.from(calls.find(c=>c.path==='/bridge/v1/command').body.generation_ids),['g']);
});
test('old bridge or busy bridge cannot add a fresh waiting job',async()=>{
 for(const status of [{connected:true,character_casting:false},{connected:true,character_casting:true,running:true}]){
  const calls=[],context=vm.createContext({currentSettings:{image_backend:'flow'},api:async path=>{calls.push(path);return status;}});
  vm.runInContext(ui.slice(ui.indexOf('async function regenerateCharacter('),ui.indexOf('function subjectGender(')),context);
  await assert.rejects(context.regenerateCharacter({id:'c'}));assert.equal(calls.length,1);
 }
});
test('two-person portrait rejection clears failed cached result for the next explicit retry',async()=>{
 const b=bridge(),state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 await assert.rejects(b.processBridgeItem({id:'c',prompt:'One portrait',casting_generation_id:'g'},'characters',{
  project_id:'p',state,save:()=>{},tell:()=>{},api:async()=>({project_id:'p',ok:true}),generateImageFn:async()=>({base64:'AA==',mediaId:'new',mimeType:'image/png'}),
  uploadSavedFn:async()=>{throw Object.assign(new Error('Two people'),{code:'PORTRAIT_REJECTED'});}}));
 assert.equal(state.job,null);assert.equal(state.result,null);
});
test('completed scene upload failure cannot block a separate portrait, and its image is retained',()=>{
 const b=bridge(),job={kind:'scenes',id:'old-scene',scene_revision:2},result={base64:'kept',mediaId:'old'};
 const state={job,result};
 assert.equal(b.isolateCompletedSceneForPortrait(state,['new-portrait'],'Face check rejected'),true);
 assert.equal(state.job,null);assert.equal(state.result,null);
 assert.equal(state.sceneTasks['old-scene:2'].result,result);
 assert.equal(state.sceneTasks['old-scene:2'].job,job);
});
test('an unresolved request with no result is never discarded for a portrait',()=>{
 const b=bridge(),job={kind:'scenes',id:'in-flight'},state={job,result:null};
 assert.equal(b.isolateCompletedSceneForPortrait(state,['new'],'Timeout'),false);assert.equal(state.job,job);
});

test('long portrait prompt reaches SDK intact, including final identity constraint',async()=>{
 const b=bridge(),prompt='One portrait. '+ 'x'.repeat(3500)+' EXACTLY ONE PERSON END',sent=[];
 const state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 await b.processBridgeItem({id:'c',prompt,casting_generation_id:'g'},'characters',{project_id:'p',state,save:()=>{},tell:()=>{},api:async()=>({project_id:'p'}),
 generateImageFn:async job=>{sent.push(job.prompt);return {base64:'AA==',mediaId:'m',mimeType:'image/png'};},uploadSavedFn:async current=>{current.job=null;current.result=null;}});
 assert.equal(sent[0],prompt);
});
test('oversized prompt fails before SDK instead of losing its tail',async()=>{
 const b=bridge(),state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};let generated=false;
 await assert.rejects(b.processBridgeItem({id:'c',prompt:'x'.repeat(4001)},'characters',{project_id:'p',state,save:()=>{},tell:()=>{},api:async()=>({project_id:'p'}),
 generateImageFn:async()=>{generated=true;}}),/4000/);
 assert.equal(generated,false);
});

test('ordinary character queue uses one tracked cast and server canonical portrait prompt',async()=>{
 const b=bridge(),calls=[],sent=[],state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 await b.processBridgeItem({id:'c',prompt:'Stale classroom scene'},'characters',{project_id:'p',state,save:()=>{},tell:()=>{},
 api:async(method,path,body)=>{calls.push({path,body});return path.endsWith('/cast')?{generation_ids:['g']}:path.endsWith('/cast-start')?{prompt:'SOLO fresh portrait exactly one person'}:{project_id:'p'};},
 generateImageFn:async job=>{sent.push({prompt:job.prompt,generation:job.casting_generation_id});return {base64:'AA==',mediaId:'m',mimeType:'image/png'};},
 uploadSavedFn:async current=>{current.job=null;current.result=null;}});
 assert.equal(calls.find(c=>c.path.endsWith('/cast')).body.count,1);
 assert.equal(sent.length,1);assert.equal(sent[0].generation,'g');assert.equal(sent[0].prompt,'SOLO fresh portrait exactly one person');
});
test('a portrait FrameForge rejects is dropped and remembered, not uploaded again after a restart',async()=>{
 const flow=lab({manifest:{characters:[{id:'c',name:'C',prompt:'C'}]},refuse:(method,path)=>path.endsWith('/characters/c/upload')&&{status:422,code:'PORTRAIT_REJECTED',error:'Multiple people'}});
 flow.send({type:'ready'});await flow.start();
 const state=flow.state();
 assert.equal(state.job,null);assert.equal(state.result,null);assert.equal(state.rejectedPortraits.c.generation_id,'g-c');assert.equal(state.done.length,0);
 assert.match(flow.text(),/Multiple people/);
});

test('confirmed service rejection ends the scene attempt without automatic generation retry',async()=>{
 const b=bridge(),state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};let calls=0;
 await assert.rejects(b.processBridgeItem({scene_id:'s',position:2,prompt:'One scene'},'scenes',{
 project_id:'p',state,save:()=>{},tell:()=>{},api:async()=>({project_id:'p'}),
 generateImageFn:async()=>{calls++;throw Object.assign(new Error('Сервис создания изображений недоступен. Повторите попытку.'),{flow:{code:'FLOW_UNKNOWN_ERROR',remoteReply:true}});}}),/Flow отклонил/);
 assert.equal(calls,1);assert.equal(state.job,null);assert.equal(state.result,null);assert.equal(state.failedScenes['scenes:s'].status,'failed_remote');
});
test('legacy known provider rejection is reconciled once without submitting a new request',async()=>{
 const b=bridge(),task={job:{id:'s',position:2,requestId:'old-r'},result:null,error:'Flow generate: Сервис создания изображений недоступен. FLOW_UNKNOWN_ERROR'};
 const state={sceneTasks:{'s:1':task}};let uploads=0;
 await assert.rejects(b.recoverSceneTasks({state,save:()=>{},uploadSavedFn:async()=>uploads++}),/Старая попытка снята/);
 assert.equal(task.job,null);assert.equal(task.failedAttempt.requestId,'old-r');assert.equal(uploads,0);
 await b.recoverSceneTasks({state,save:()=>{},uploadSavedFn:async()=>uploads++});assert.equal(uploads,0);
});
test('genuine timeout and decode-unknown are retained rather than retried or cleared',async()=>{
 for(const reason of ['Flow не ответил за 4 минуты.','Flow image response has no transferable bytes; keys: result','NETWORK_ERROR']){
  const b=bridge(),job={id:'s',position:2,requestId:'r',submissionPhase:'sent'},task={job,result:null,error:reason};
  const left=await b.recoverSceneTasks({state:{sceneTasks:{'s:1':task}},save:()=>{},uploadSavedFn:async()=>assert.fail('Nothing to save')});
  assert.deepEqual(Array.from(left,item=>[item.id,item.requestId]),[['s','r']]);
  assert.equal(task.job,job);
 }
});
test('definitely unsent preflight task does not become an unknown paid request',async()=>{
 const b=bridge(),task={job:{id:'s',position:2,requestId:'r',submissionPhase:'not_sent'},result:null,error:'unsupported profile'};
 await b.recoverSceneTasks({state:{sceneTasks:{'s:1':task}},save:()=>{},uploadSavedFn:async()=>{}});
 assert.equal(task.job,null);assert.equal(task.unsentAttempt.requestId,'r');
});
test('a saved image is uploaded first even if an old error message exists',async()=>{
 const b=bridge(),image={base64:PNG,mimeType:'image/png',mediaId:'keep'},task={job:{id:'s',position:2,scene_revision:1,requestId:'r'},result:image,error:'Сервис создания изображений недоступен.'};
 let received=null;await b.recoverSceneTasks({state:{sceneTasks:{'s:1':task},done:[],refs:{}},save:()=>{},uploadSavedFn:async local=>{received=local.result;local.job=null;local.result=null;}});
 assert.equal(received,image);
});


test('real nested adapter error reply preserves provider code and closes only the rejected request',async()=>{
 const events={},sent=[],peer={postMessage:m=>sent.push(m)},state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 const context={URL,console,setTimeout,clearTimeout,setInterval:()=>0,crypto:{randomUUID:()=> 'nested-request'},location:{pathname:'/project/flow/tool/tool'},
 GM_getValue:(_,fallback)=>fallback,GM_setValue:()=>{},GM_xmlhttpRequest:o=>o.onload({status:200,responseText:JSON.stringify(o.url.endsWith('/current')?{project_id:'p'}:{})}),
 window:{addEventListener:(name,fn)=>events[name]=fn},document:{querySelectorAll:()=>[{src:'https://app.scf.usercontent.goog',contentWindow:peer}],body:{append:()=>{}},createElement:()=>({style:{},append:()=>{},addEventListener:()=>{}})}};
 vm.runInNewContext(code,context);
 const reply=data=>events.message({origin:'https://app.scf.usercontent.goog',source:peer,data:{channel:'frameforge.bridge.v1',...data}});
 reply({type:'ready'});
 const result=context.FFBridgeQueue.processBridgeItem({scene_id:'s',position:2,prompt:'Single scene'},'scenes',{project_id:'p',state,save:()=>{},tell:()=>{},api:async()=>({project_id:'p'})});
 const rejected=assert.rejects(result,/Flow отклонил/);
 await new Promise(r=>setImmediate(r));
 assert.equal(sent.length,1);
 reply({type:'error',requestId:'nested-request',error:{name:'Error',message:'Сервис создания изображений недоступен. Повторите попытку.',code:'FLOW_UNKNOWN_ERROR',cause:'INTERNAL'}});
 await rejected;
 assert.equal(state.failedScenes['scenes:s'].code,'FLOW_UNKNOWN_ERROR');assert.equal(state.job,null);assert.equal(sent.length,1);
});


test('service rejection releases its exact server reservation before clearing the local job',async()=>{
 const b=bridge(),state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'},calls=[];
 await assert.rejects(b.processBridgeItem({scene_id:'s',position:2,prompt:'scene',google_queue_enabled:true},'scenes',{
  project_id:'p',state,save:()=>{},tell:()=>{},api:async(m,path,data)=>{calls.push({path,data});if(path.endsWith('/failure'))assert.equal(state.job.requestId,data.request_id);return {allowed:true,project_id:'p'};},
  generateImageFn:async()=>{throw Object.assign(Error('Сервис создания изображений недоступен.'),{flow:{code:'FLOW_UNKNOWN_ERROR',remoteReply:true}});}
 }),/Flow отклонил/);
 const releases=calls.filter(c=>c.path.endsWith('/failure'));assert.equal(releases.length,1);assert.equal(releases[0].data.code,'FLOW_SERVICE_UNAVAILABLE');assert.equal(state.job,null);
 assert.equal(state.failedScenes['scenes:s'].admissionReleased,true);
});

test('failed server acknowledgment preserves rejected job and retries cleanup without generation',async()=>{
 const b=bridge(),state={done:[],refs:{},sdkFailures:{},sdkCircuits:{},flowImageModel:'🍌 Nano Banana 2'};
 await assert.rejects(b.processBridgeItem({scene_id:'s',position:2,prompt:'scene',google_queue_enabled:true},'scenes',{
  project_id:'p',state,save:()=>{},tell:()=>{},api:async(m,path)=>{if(path.endsWith('/failure'))throw Error('offline');return {allowed:true,project_id:'p'};},
  generateImageFn:async()=>{throw Object.assign(Error('Сервис создания изображений недоступен.'),{flow:{code:'FLOW_UNKNOWN_ERROR',remoteReply:true}});}
 }),/offline/);
 assert.ok(state.job);assert.ok(state.job.remoteFailure);
 const task={job:state.job,result:null,error:'offline'},root={sceneTasks:{'s:1':task}};let releases=0;
 await assert.rejects(b.recoverSceneTasks({state:root,save:()=>{},api:async()=>{releases++;return {ok:true};}}),/Старая попытка снята/);
 assert.equal(releases,1);assert.equal(task.job,null);assert.equal(task.failedAttempt.admissionReleased,true);
});

test('v79 retired failure is acknowledged once and migration never submits a replacement',async()=>{
 const b=bridge(),failure={requestId:'old',sceneId:'s',position:2,status:'failed_remote',reason:'Сервис создания изображений недоступен.'};
 // JSON persistence creates two distinct objects for the same request.
 const state={sceneTasks:{'s:1':{job:null,result:null,failedAttempt:{...failure}}},failedScenes:{'scenes:s':{...failure}}};let calls=0;
 const options={state,save:()=>{},api:async(m,path,data)=>{calls++;assert.equal(data.request_id,'old');assert.equal(path,'/api/bridge/v1/admission/failure');return {ok:true};}};
 await assert.rejects(b.recoverSceneTasks(options),/Старая попытка снята/);
 await b.recoverSceneTasks({...options,state:JSON.parse(JSON.stringify(state))});assert.equal(calls,1);
});

test('old failure acknowledgment is retried after connection failure and survives another reload',async()=>{
 const b=bridge(),failure={requestId:'old',sceneId:'s',position:2,status:'failed_remote',reason:'Сервис создания изображений недоступен.'},state={failedScenes:{s:failure}};
 await assert.rejects(b.recoverSceneTasks({state,save:()=>{},api:async()=>{throw Error('offline');}}),/offline/);
 assert.notEqual(failure.admissionReleased,true);
 const reloaded=JSON.parse(JSON.stringify(state));let calls=0;
 await assert.rejects(b.recoverSceneTasks({state:reloaded,save:()=>{},api:async()=>{calls++;}}),/Старая попытка снята/);
 assert.equal(calls,1);assert.equal(reloaded.failedScenes.s.admissionReleased,true);
});

test('recovery closes confirmed tasks and definitely unsent slots but retains all unknown requests',async()=>{
 const b=bridge(),state={sceneTasks:{
  'bad:1':{job:{id:'bad',requestId:'bad-r',position:2,admissionEnabled:true,submissionPhase:'sent'},error:'Сервис создания изображений недоступен.'},
  'unsent:1':{job:{id:'unsent',requestId:'unsent-r',admissionEnabled:true,submissionPhase:'not_sent'}},
  'unknown:1':{job:{id:'unknown',requestId:'unknown-r',admissionEnabled:true,submissionPhase:'sent'},error:'Timeout'}
 }},calls=[];
 await assert.rejects(b.recoverSceneTasks({state,save:()=>{},api:async(m,path,data)=>{calls.push(data);}}),/Старая попытка снята/);
 assert.deepEqual(calls.map(c=>c.code),['FLOW_SERVICE_UNAVAILABLE','NOT_SENT']);
 assert.equal(state.sceneTasks['unknown:1'].job.requestId,'unknown-r');
 const left=await b.recoverSceneTasks({state,save:()=>{},api:async()=>assert.fail('Must not close unknown request')});
 assert.deepEqual(Array.from(left,item=>item.requestId),['unknown-r']);
});

test('scoped recovery does not release another scene and saved images are never discarded',async()=>{
 const b=bridge(),state={failedScenes:{other:{requestId:'r',sceneId:'other',status:'failed_remote',reason:'Сервис создания изображений недоступен.'}}};
 await b.recoverSceneTasks({state,sceneIds:['wanted'],save:()=>{},api:async()=>assert.fail('Wrong scope')});
 const image={base64:PNG,mimeType:'image/png',mediaId:'saved'},task={job:{id:'s',requestId:'r',scene_revision:1,admissionEnabled:true},result:image,error:'Сервис создания изображений недоступен.'};
 let uploaded=false;await b.recoverSceneTasks({state:{sceneTasks:{'s:1':task}},save:()=>{},api:async()=>assert.fail('Must upload saved image'),uploadSavedFn:async local=>{assert.equal(local.result,image);uploaded=true;local.job=null;local.result=null;}});
 assert.equal(uploaded,true);
});

const cast=(id,generation)=>({id,name:id,prompt:id,revision:1,casting_generation_id:generation});
const saved=(phase,ago,extra={})=>({'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',bridgeStateVersion:2,refs:{},done:[],result:null,
 job:{requestId:'old',kind:'characters',id:'lost',casting_generation_id:'g-lost',scene_revision:1,submissionPhase:phase,...(ago===null?{}:{sentAt:Date.now()-ago})},...extra}});
const run=async(states,manifest={characters:[cast('lost','g-lost'),cast('b','g-b'),cast('c','g-c')]})=>{
 const flow=lab({manifest,states});flow.send({type:'ready'});
 await flow.command({id:'x',action:'start',project_id:'p',scene_ids:null,batch_stage:'portraits',images_only:true});return flow;};
const made=flow=>flow.sent.filter(m=>m.kind==='characters').map(m=>m.id).sort();
const freed=flow=>flow.calls.filter(c=>c.path.endsWith('/cast-failed')).map(c=>c.data.request_id);

test('a portrait that was never sent does not block the others',async()=>{
 const flow=await run(saved('prepared',null));
 await flow.until(()=>flow.uploads().length===3,'all portraits');
 assert.deepEqual(freed(flow),['old']);assert.deepEqual(made(flow),['b','c','lost']);
});
test('a portrait lost in Flow is freed and ordered once more',async()=>{
 const flow=await run(saved('sent',11*60*1000));
 await flow.until(()=>flow.uploads().length===3,'all portraits');
 assert.deepEqual(freed(flow),['old']);assert.deepEqual(made(flow),['b','c','lost']);
});
test('a recent portrait request is kept while the others are made',async()=>{
 const flow=await run(saved('sent',60*1000));
 await flow.until(()=>flow.uploads().length===2,'the other portraits');await new Promise(done=>setTimeout(done,100));
 assert.deepEqual(freed(flow),[]);assert.deepEqual(made(flow),['b','c']);
 assert.equal(flow.state().referenceTasks['characters:g-lost:1'].job.requestId,'old');
});
// Mirage names the order only while it is queued: after sending, casting_generation_id is null.
for(const [name,ago,orders,releases] of [['recent',60*1000,['b'],[]],['lost',11*60*1000,['b','lost'],['t']]]){
 test(`a sent portrait without its order number is still recognised: ${name}`,async()=>{
  const task={job:{requestId:'t',kind:'characters',id:'lost',casting_generation_id:'g-lost',scene_revision:1,submissionPhase:'sent',sentAt:Date.now()-ago},result:null,error:null};
  const flow=await run({'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',bridgeStateVersion:2,refs:{},done:[],job:null,result:null,referenceTasks:{'characters:g-lost:1':task}}},
   {characters:[cast('lost',null),cast('b','g-b')]});
  await flow.until(()=>flow.uploads().length===orders.length,'the portraits');await new Promise(done=>setTimeout(done,100));
  assert.deepEqual(made(flow),orders);assert.deepEqual(freed(flow),releases);
 });
}
test('a lost portrait left in its own task is ordered anew by the ordinary start',async()=>{
 const task={job:{requestId:'t',kind:'characters',id:'lost',casting_generation_id:'g-lost',scene_revision:1,submissionPhase:'sent',sentAt:Date.now()-11*60*1000},result:null,error:null};
 const states=saved('prepared',null,{referenceTasks:{'characters:g-lost:1':task}});
 const flow=lab({manifest:{characters:[cast('lost','g-lost'),cast('b','g-b')]},states});
 flow.send({type:'ready'});flow.start();
 await flow.until(()=>flow.uploads().length===2,'both portraits');
 assert.deepEqual(freed(flow),['old','t']);assert.deepEqual(made(flow),['b','lost']);
});

const noFile=(m,send)=>send({type:'error',requestId:m.requestId,error:'Flow image response has no transferable bytes for mediaId x: Error: ERR_UNAVAILABLE_BYTES'});
for(const [name,begin] of [['portrait button',flow=>flow.command({id:'x',action:'start',project_id:'p',scene_ids:null,batch_stage:'portraits',images_only:true})],['ordinary start',async flow=>flow.start()]]){
 test(`a portrait without a file does not stop the others: ${name}`,async()=>{
  const people=['bad','b','c','d','e'];
  const flow=lab({manifest:{characters:people.map(id=>cast(id,'g-'+id)),scenes:[]},answer:(m,send,succeed)=>m.id==='bad'?noFile(m,send):succeed()});
  flow.send({type:'ready'});await begin(flow);
  await flow.until(()=>/Портреты не получены: bad/.test(flow.text()),'the summary');
  await flow.until(()=>flow.uploads().length===4,'the other portraits');assert.equal(freed(flow).length,2);
  assert.deepEqual(made(flow),['b','bad','bad','c','d','e']); // one more order, never a third
  assert.ok(!flow.state().job&&!flow.state().referenceTasks['characters:g-bad:1'].job);
 });
}
test('a portrait that lost its file once is ordered again by itself',async()=>{
 let lost=false;
 const flow=lab({manifest:{characters:['bad','b','c'].map(id=>cast(id,'g-'+id)),scenes:[]},
  answer:(m,send,succeed)=>m.id==='bad'&&!lost?(lost=true,noFile(m,send)):succeed()});
 flow.send({type:'ready'});await flow.command({id:'x',action:'start',project_id:'p',scene_ids:null,batch_stage:'portraits',images_only:true});
 await flow.until(()=>flow.uploads().length===3,'all portraits');
 assert.deepEqual(made(flow),['b','bad','bad','c']);assert.ok(!/не получены/.test(flow.text()));
});
test('several portraits without a file in a row stop new orders',async()=>{
 const people=['a','b','c','d','e','f','g'];
 const flow=lab({manifest:{characters:people.map(id=>cast(id,'g-'+id))},answer:noFile});
 flow.send({type:'ready'});flow.start();
 await flow.until(()=>/подряд не отдал/.test(flow.text()),'the stop');
 assert.ok(made(flow).length<people.length);
});

test('one refused saved picture stops neither the other transfers nor the queue',async()=>{
 const b=lab().bridge,saved=[],notes=[];
 const picture=(id,position)=>({job:{requestId:'r-'+id,kind:'scenes',id,position,scene_revision:1,admissionEnabled:true,submissionPhase:'sent'},
  result:{base64:PNG,mediaId:'m-'+id,mimeType:'image/png'},error:null});
 const state={sceneTasks:{'a:1':picture('a',1),'edited:1':picture('edited',2),'c:1':picture('c',3),'d:1':picture('d',4),'e:1':picture('e',5)}};
 const refusal={a:'Разрешение Flow отсутствует или устарело. Результат сохранён в мосте.',edited:'Кадр изменился после запуска Flow. Результат сохранён в мосте.'};
 const left=await b.recoverSceneTasks({state,save(){},tell:text=>notes.push(text),api:async()=>({}),uploadSavedFn:async local=>{
  const id=local.job.id;if(refusal[id])throw Object.assign(Error(refusal[id]),{status:409});
  saved.push(id);local.job=null;local.result=null;}});
 assert.deepEqual(saved,['c','d','e']);assert.equal(left.length,0);
 assert.equal(state.sceneTasks['a:1'].job,null);          // will be made anew
 assert.ok(state.sceneTasks['edited:1'].result);          // kept for the user
 assert.ok(notes.some(text=>/Кадр 1: .*сделаю новую/.test(text)));
});
test('a lost connection still stops the transfer and keeps the pictures',async()=>{
 const b=lab().bridge,task={job:{requestId:'r',kind:'scenes',id:'a',position:1,scene_revision:1},result:{base64:PNG,mediaId:'m',mimeType:'image/png'},error:null};
 await assert.rejects(b.recoverSceneTasks({state:{sceneTasks:{'a:1':task}},save(){},tell(){},api:async()=>({}),uploadSavedFn:async()=>{throw Error('NETWORK_ERROR');}}),/NETWORK/);
 assert.ok(task.result);
});

test('frames wait until the finished portraits are confirmed',async()=>{
 const frame={scene_id:'s',position:1,prompt:'S',flow_prompt:'S',revision:1,current_revision:1,references:[],ready_for_flow:true};
 const people=[{...cast('hero',null),casting_generation_id:null,name:'Герой',portrait_confirmed:false,variants_count:1,locked:false}];
 const flow=lab({manifest:{characters:people,scenes:[frame]},states:{'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',bridgeStateVersion:2,refs:{},done:['characters:hero'],job:null,result:null}}});
 flow.send({type:'ready'});flow.start();
 await flow.until(()=>/закрепите их в Мираже: Герой/.test(flow.text()),'the request to confirm');
 assert.equal(flow.sent.filter(m=>m.kind==='scenes').length,0);
 people[0].portrait_confirmed=true;people[0].locked=true;
 flow.start();
 await flow.until(()=>flow.uploads().length===1,'the frame');
 assert.equal(flow.sent.filter(m=>m.kind==='scenes').length,1);
});

test('the bridge adds only missing frame rules and never exceeds the limit of Flow',async()=>{
 const {readFileSync}=await import('node:fs');
 const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8').replace(/\r\n/g,'\n');
 const start=source.indexOf('  const FRAME_RULES=['),end=source.indexOf('  const COMPOSITE_REFERENCE_GUIDANCE=');
 const withFrameRules=new Function(source.slice(start,end)+'return withFrameRules;')();
 const short=' Lettering only on a named object. No captions, balloons or sound symbols. One continuous full-bleed 16:9 view.';
 const packed='x'.repeat(3588-short.length)+short;
 assert.equal(withFrameRules(packed),packed);                       // the short wording of Mirage is understood
 const plain=withFrameRules('A quiet room.');
 assert.match(plain,/In-world text is allowed/);assert.match(plain,/sound waves/);assert.match(plain,/Full-bleed 16:9/);
 assert.equal(withFrameRules(plain),plain);
 assert.ok(withFrameRules('x'.repeat(3900)).length<=4000);
});

test('the portrait step also draws the places, and a failed place does not spoil it',async()=>{
 const place=(id,optional)=>({id,name:id,prompt:id,locked:false,optional});
 for(const broken of [false,true]){
  const flow=lab({manifest:{characters:[cast('b','g-b')],locations:[place('shop',true),place('manual',false)]},
   answer:(m,send,succeed)=>broken&&m.id==='shop'?noFile(m,send):succeed()});
  flow.send({type:'ready'});
  await flow.command({id:'x',action:'start',project_id:'p',scene_ids:null,batch_stage:'portraits',images_only:true});
  await flow.until(()=>flow.uploads().length===(broken?1:2),'the pictures');await new Promise(done=>setTimeout(done,100));
  assert.deepEqual(flow.sent.map(m=>m.id),['b','shop']);
 }
});
test('the studio names the places the bridge will draw',()=>{
 const scene=(id,done)=>({data:{location_ref:id},active_generation_id:done?'g':null});
 const project={mode:'dynamic',locations:[{id:'1',name:'Дом'},{id:'2',name:'Магазин'},{id:'3',name:'Улица'},{id:'4',name:'Двор',locked:true}],
  scenes:[...Array(3).fill(scene('Дом')),...Array(4).fill(scene('Магазин')),scene('Улица'),...Array(3).fill(scene('Двор'))]};
 const context=vm.createContext({project});
 vm.runInContext(ui.slice(ui.indexOf('function placesToDraw('),ui.indexOf('function flowPortraitPlan(')),context);
 assert.deepEqual(Array.from(context.placesToDraw(),p=>p.name),['Магазин','Дом']);
 project.mode='characters';assert.equal(context.placesToDraw().length,0);
});
