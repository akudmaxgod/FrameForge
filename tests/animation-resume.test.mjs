import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {webcrypto,createHash} from 'node:crypto';
const imageBytes=new Uint8Array([137,80,78,71]);
const imageSha=createHash('sha256').update(imageBytes).digest('hex');
import {readFileSync} from 'node:fs';
import {animationLaunchPlan,pendingCloudAnimation} from '../imagegen/static/animation-launch.mjs';

const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
const video=(id='s1',requestId='old')=>({kind:'scene_video',id,scene_id:id,position:1,requestId,scene_revision:2,
 source_image_asset_id:'image-'+id,source_image_sha256:imageSha,idempotency_key:'key-'+id,model:'gemini-omni-1.1-flash'});
const job=id=>({...video(id,'new-'+id),engine:'omni_flash',firstFrameImageMediaId:'media-'+id,prompt:'Animate supplied image',duration_seconds:6});
function fixture(initial={},jobs=[],videoReply=null){
 const events={},calls=[],sent=[],nodes=[],store=new Map(),uploaded=new Set();
 store.set('ff-flow-v1-state:p:flow',{projectId:'p',flowProject:'flow',refs:{},done:[],job:null,result:null,...initial});
 const message=m=>events.message({source:peer,origin:'https://app.scf.usercontent.goog',data:{channel:'frameforge.bridge.v1',...m}});
 const peer={postMessage(m){sent.push(m);setImmediate(()=>{
   if(m.type==='ping')message({type:'pong',requestId:m.requestId});
   if(m.type==='import_source_image')message({type:'source_image_imported',requestId:m.requestId,mediaId:'fresh-'+m.scene_id,source_image_asset_id:m.source_image_asset_id,source_image_sha256:m.source_image_sha256});
   if(m.type==='scene_video'){
    if(videoReply)videoReply(m,message);
    else message({type:'result',requestId:m.requestId,result:{base64:'AA==',mimeType:'video/mp4',mediaId:'clip-'+m.scene_id}});
   }
 });}};
 const context={AbortController,URL,Proxy,Buffer,atob,console:{log(){},warn(){},error(){}},setTimeout,clearTimeout,setInterval:()=>0,crypto:{subtle:webcrypto.subtle,randomUUID:()=>Math.random().toString(36)},
  location:{pathname:'/project/flow',origin:'https://flow.google.com'},
  GM_getValue:(key,fallback)=>store.get(key)??fallback,
  GM_setValue:(key,value)=>store.set(key,JSON.parse(JSON.stringify(value))),
  GM_xmlhttpRequest:options=>{
   if(options.url.includes('/api/assets/')){options.onload({status:200,response:imageBytes.buffer,responseHeaders:'Content-Type: image/png'});return;}
   const data=options.data?JSON.parse(options.data):{};calls.push({url:options.url,data,method:options.method});
   let response={};
   if(options.url.endsWith('/current'))response={project_id:'p'};
   else if(options.url.endsWith('/heartbeat'))response={owns_adapter:true};
   else if(options.url.endsWith('/settings'))response={};
   else if(options.url.endsWith('/animation/jobs'))response={jobs:jobs.filter(job=>!uploaded.has(job.scene_id)),plan_mode:'selective'};
   else if(options.url.endsWith('/video'))uploaded.add(new URL(options.url).pathname.split('/').at(-2));
   else if(options.url.includes('/prompts'))throw Error('Animation-only run must not read image prompts');
   options.onload({status:200,responseText:JSON.stringify(response)});
  },
  window:{addEventListener:(name,fn)=>events[name]=fn},
  document:{querySelectorAll:()=>[{src:'https://app.scf.usercontent.goog',contentWindow:peer}],body:{append(){}},createElement(tag){const n={tag,style:{},append(){},addEventListener:(name,fn)=>n[name]=fn};nodes.push(n);return n;}}
 };
 context.globalThis=context;
 vm.runInNewContext(source.replace('globalThis.FFBridgeQueue = {','globalThis.FFBridgeQueue = {run,'),context);
 message({type:'ready'});
 return {bridge:context.FFBridgeQueue,calls,sentVideo:()=>sent.filter(m=>m.type==='scene_video'),sent,nodes,store,message,state:()=>store.get('ff-flow-v1-state:p:flow')};
}

test('launch partitions fresh, queued, generating and completed without treating queue as missing image',()=>{
 const scenes=[{id:'fresh'},{id:'q',data:{animation:{status:'queued_omni'}}},{id:'g',data:{animation:{status:'generating_veo'}}},
  {id:'done',video_asset_id:'video'},{id:'bad'}];
 const plan=animationLaunchPlan(scenes,scenes.map(s=>s.id),s=>s.id==='fresh');
 assert.deepEqual(plan.fresh.map(s=>s.id),['fresh']);assert.deepEqual(plan.resume.map(s=>s.id),['q','g']);
 assert.deepEqual(plan.unavailable.map(s=>s.id),['done','bad']);assert.equal(pendingCloudAnimation(scenes[3]),false);
});
test('animation-only run preserves unknown static work and submits only selected videos',async()=>{
 const old={kind:'scenes',id:'old-image',requestId:'image-request'};
 const f=fixture({job:old,error:'timeout'},[job('s1'),job('s2')]);
 await f.bridge.run(['s1'],null,false,null,'p',true);
 assert.equal(f.sentVideo().length,1);assert.equal(f.sentVideo()[0].scene_id,'s1');assert.equal(f.sentVideo()[0].type,'scene_video');
 assert.deepEqual(f.state().deferredImageWork.job,old);
 assert.equal(f.calls.filter(c=>c.url.endsWith('/video')).length,1);
 assert.ok(!f.calls.some(c=>c.url.includes('/upload')||c.url.includes('/prompts')));
});
test('unknown video is not resubmitted without a server-approved retry and does not block other scenes',async()=>{
 const old=video();const f=fixture({job:old,error:'Flow timeout'},[job('s1'),job('s2')]);
 await f.bridge.run(['s1','s2'],null,false,null,'p',true);
 assert.deepEqual(f.sentVideo().map(m=>m.scene_id),['s2']);assert.deepEqual(f.state().videoTasks.old.job,old);
 await f.bridge.run(['s1'],null,false,null,'p',true);
 assert.equal(f.sentVideo().length,1);
});
test('saved video uploads before queue is fetched and is never generated again',async()=>{
 const f=fixture({job:video(),result:{mimeType:'video/mp4',base64:'AA==',mediaId:'saved'}},[]);
 await f.bridge.run(['s1'],null,false,null,'p',true);
 assert.equal(f.sentVideo().length,0);assert.equal(f.calls.filter(c=>c.url.endsWith('/video')).length,1);
 assert.ok(f.calls.findIndex(c=>c.url.endsWith('/video'))<f.calls.findIndex(c=>c.url.endsWith('/animation/jobs')));
 assert.equal(f.state().videoTasks.old.job,null);
});
test('late exact video result remains recoverable after request was parked',async()=>{
 const f=fixture({job:video(),error:'timeout'},[]);
 await f.bridge.run(['s1'],null,false,null,'p',true);
 f.message({type:'scene_video_result',requestId:'foreign',result:{mimeType:'video/mp4',base64:'AA=='}});
 assert.equal(f.state().videoTasks.old.result,null);
 f.message({type:'scene_video_result',requestId:'old',result:{mimeType:'video/mp4',base64:'AA==',mediaId:'late'}});
 await f.bridge.run(['s1'],null,false,null,'p',true);
 assert.equal(f.sentVideo().length,0);assert.equal(f.calls.filter(c=>c.url.endsWith('/video')).length,1);
});
test('definite video rejection is acknowledged with original binding; timeout remains unknown',async()=>{
 const f=fixture({job:video(),error:'ERR_GEN_FAILED'},[]);
 await f.bridge.run(['s1'],null,false,null,'p',true);
 const progress=f.calls.find(c=>c.url.endsWith('/animation/progress'));
 assert.equal(progress.data.idempotency_key,'key-s1');assert.equal(progress.data.status,'failed');assert.equal(f.sentVideo().length,0);
});
test('a provably unsent video may be submitted; reset refuses parked unknown tasks',async()=>{
 const f=fixture({job:{...video(),submissionPhase:'not_sent'}},[job('s1')]);
 await f.bridge.run(['s1'],null,false,null,'p',true);assert.equal(f.sentVideo().length,1);
 const unknown=fixture({job:video(),error:'timeout'},[]);
 await unknown.bridge.run(['s1'],null,false,null,'p',true);
 await unknown.nodes.find(node=>node.textContent==='Сброс кэша').click();
 assert.ok(unknown.state().videoTasks.old.job);
});

test('saved MP4 bytes with a generic MIME type are recovered without a new video request',async()=>{
 const base64=Buffer.from('00000018667479706d70343200000000','hex').toString('base64');
 const f=fixture({job:video(),result:{base64,mimeType:'application/octet-stream',flow_media_id:'already-made'}});
 await f.bridge.run(['s1'],null,false,null,'p',true);
 const upload=f.calls.find(c=>c.url.endsWith('/video'));
 assert.equal(upload.data.video,'data:video/mp4;base64,'+base64);
 assert.equal(upload.data.flow_media_id,'already-made');
 assert.equal(f.sentVideo().length,0);
});

test('a video response without transferable bytes stays attached to its scene and does not block others',async()=>{
 const broken={mediaId:'remote-only',mimeType:'image/png'};
 const f=fixture({job:video(),result:broken},[job('s1'),job('s2')]);
 await f.bridge.run(['s1','s2'],null,false,null,'p',true);
 assert.deepEqual(f.sentVideo().map(m=>m.scene_id),['s2']);
 assert.deepEqual(f.state().videoTasks.old.result,broken);
 assert.equal(f.calls.filter(c=>c.url.includes('/s1/video')).length,0);
 f.message({type:'scene_video_result',requestId:'old',result:{dataUrl:'data:video/mp4;base64,AA==',mediaId:'remote-only'}});
 await f.bridge.run(['s1'],null,false,null,'p',true);
 assert.equal(f.calls.filter(c=>c.url.includes('/s1/video')).length,1);
});

test('in-flight video progress stays visible when a different scene returns a late result',async()=>{
 let started;
 const submitted=new Promise(resolve=>{started=resolve;});
 const f=fixture({job:video(),error:'timeout'},[job('s1'),{...job('s2'),position:2}],(request,reply)=>{
  started({request,reply});
 });
 const running=f.bridge.run(['s1','s2'],null,false,null,'p',true);
 const {request,reply}=await submitted;
 const status=f.nodes.find(node=>node.tag==='div');
 const [elapsed,notification]=f.nodes.filter(node=>node.tag==='small');
 assert.match(status.textContent,/Видео 1 из 1 · кадр №2 · Omni 1.1 Flash создаёт видео/);
 assert.equal(elapsed.hidden,false);
 f.message({type:'scene_video_progress',requestId:request.requestId,scene_id:'s2',status:'generating_veo'});
 f.message({type:'scene_video_result',requestId:'old',result:{base64:'AA==',mimeType:'video/mp4',mediaId:'late'}});
 assert.match(status.textContent,/кадр №2 · Omni 1.1 Flash создаёт видео/);
 assert.match(notification.textContent,/Позднее видео сохранено/);
 assert.doesNotMatch(notification.textContent,/Продолжите/);
 reply({type:'result',requestId:request.requestId,result:{base64:'AA==',mimeType:'video/mp4',mediaId:'new'}});
 await running;
 assert.equal(elapsed.hidden,true);
 assert.match(notification.textContent,/Продолжите/);
});

const plain=value=>JSON.parse(JSON.stringify(value));
function settleHarness(answers){
 const f=fixture();const calls=[];
 const state={projectId:'p',videoTasks:{old:{job:video(),error:'Flow не ответил за 4 минуты',parkedAt:new Date(0).toISOString()}}};
 const api=async(method,url,data)=>{calls.push({method,url,data});
  if(url.endsWith('/animation/recovery'))return {scenes:[{scene_id:'s1',position:1,current_revision:3,
   resolved_attempt_keys:calls.some(c=>c.url.endsWith('/resolve'))?['key-s1']:[]}]};
  if(url.endsWith('/resolve'))return answers.resolve;
  return {};
 };
 return {f,calls,state,api};
}
test('uncertain video is settled automatically: one retry when the server allows it',async()=>{
 const {f,calls,state,api}=settleHarness({resolve:{scene:{data:{animation:{status:'planned_omni'}}}}});
 const told=[];
 const out=await f.bridge.settleUncertainVideos({state,unresolved:[{scene_id:'s1',position:1,requestId:'old'}],
  save(){},api,uploadSavedFn:async()=>{},tell:m=>told.push(m),isListening:()=>false,sleep:async()=>{}});
 assert.deepEqual(plain(out.retry),['s1']);assert.deepEqual(plain(out.failed),[]);assert.deepEqual(plain(out.waiting),[]);
 const resolve=calls.find(c=>c.url.endsWith('/resolve'));
 assert.equal(resolve.data.automatic,true);assert.equal(resolve.data.idempotency_key,'key-s1');
 assert.equal(resolve.data.expected_scene_revision,3);
 assert.equal(state.videoTasks.old.job,null);
 assert.ok(told.some(m=>m.includes('Повторяю запрос один раз')));
});
test('uncertain video after its retry becomes a still frame without operator action',async()=>{
 const {f,state,api}=settleHarness({resolve:{scene:{data:{animation:{status:'failed'}}}}});
 const out=await f.bridge.settleUncertainVideos({state,unresolved:[{scene_id:'s1',position:1,requestId:'old'}],
  save(){},api,uploadSavedFn:async()=>{},isListening:()=>false,sleep:async()=>{}});
 assert.deepEqual(plain(out.retry),[]);assert.deepEqual(plain(out.failed),[1]);
});
test('a live timed-out request waits for its late video instead of retrying',async()=>{
 const {f,calls,state,api}=settleHarness({resolve:{scene:{data:{animation:{status:'planned_omni'}}}}});
 state.videoTasks.old.parkedAt=new Date().toISOString();
 let polls=0;const uploads=[];
 const out=await f.bridge.settleUncertainVideos({state,unresolved:[{scene_id:'s1',position:1,requestId:'old'}],
  save(){},api,uploadSavedFn:async task=>{uploads.push(task.job.requestId);task.job=null;},
  isListening:()=>true,sleep:async()=>{polls++;state.videoTasks.old.result={mimeType:'video/mp4',base64:'AA==',mediaId:'late'};}});
 assert.equal(polls,1);assert.equal(calls.filter(c=>c.url.endsWith('/resolve')).length,0);
 assert.deepEqual(plain(out.retry),[]);assert.deepEqual(plain(out.failed),[]);assert.equal(uploads.length,1);
});
test('a parked Flow usage-limit refusal goes back to the queue without a retry',async()=>{
 const {f,calls,state,api}=settleHarness({resolve:{scene:{data:{animation:{status:'planned_omni'}}}}});
 state.videoTasks.old.error='Кадр 1: Вы достигли лимита на использование. Повторите попытку позже.. Исход видеозапроса не подтверждён';
 const out=await f.bridge.settleUncertainVideos({state,unresolved:[{scene_id:'s1',position:1,requestId:'old'}],
  save(){},api,uploadSavedFn:async()=>{},isListening:()=>true,sleep:async()=>{}});
 assert.deepEqual(plain(out.limited),[1]);assert.deepEqual(plain(out.retry),[]);assert.deepEqual(plain(out.failed),[]);
 assert.equal(calls.filter(c=>c.url.endsWith('/resolve')).length,0);
 const queued=calls.find(c=>c.url.endsWith('/animation/progress'));
 assert.equal(queued.data.status,'queued_omni');assert.equal(queued.data.idempotency_key,'key-s1');
});
test('a usage-limit reply during a run stops the video queue and keeps scenes queued',async()=>{
 const f=fixture({},[job('s1'),{...job('s2'),position:2}],(m,message)=>message({type:'scene_video_error',requestId:m.requestId,scene_id:m.scene_id,
  error:'Вы достигли лимита на использование. Повторите попытку позже.'}));
 await f.bridge.run(['s1','s2'],null,false,null,'p',true).catch(()=>{});
 assert.equal(f.sentVideo().length,1);
 const progress=f.calls.filter(c=>c.url.endsWith('/animation/progress')).map(c=>c.data.status);
 assert.equal(progress.at(-1),'queued_omni');assert.ok(!progress.includes('failed'));
 assert.equal(f.calls.filter(c=>c.url.endsWith('/resolve')).length,0);
});
