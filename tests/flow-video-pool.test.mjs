import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {randomUUID,webcrypto,createHash} from 'node:crypto';
import vm from 'node:vm';

// The served bridge with a small FrameForge and an imitated Flow tool: several
// clips at once when the tool allows it, one at a time with an older tool.
const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
const ORIGIN='https://app.scf.usercontent.goog';
const mp4=Buffer.concat([Buffer.from([0,0,0,16]),Buffer.from('ftypisom0000')]).toString('base64');
const wait=ms=>new Promise(done=>setTimeout(done,ms));

function lab({count=8,pool=5,limit=5,answer=()=>null,failover=null}={}){
 const events={},nodes=[],ticks=[],values=new Map(),media={},live=new Set();
 const result={saved:{},status:{},sent:[],peak:0,foreign:0};
 const image=id=>Buffer.from('picture of '+id);
 const jobs=Array.from({length:count},(_,i)=>{
  const id='s'+(i+1);
  return {kind:'scene_video',scene_id:id,position:i+1,scene_revision:2,engine:'veo_lite',model:'veo-3.1-lite',
   source_image_asset_id:'a-'+id,source_image_sha256:createHash('sha256').update(image(id)).digest('hex'),
   prompt:'Slow camera move',prompt_contract:'image-motion/3',idempotency_key:'key-'+id};
 });
 const hello={imageConcurrency:12,...(pool?{capabilities:['video_pool'],videoConcurrency:pool}:{})};
 const send=data=>events.message({origin:ORIGIN,source:peer,data:{channel:'frameforge.bridge.v1',...data}});
 const peer={postMessage(m){setTimeout(()=>{
  const requestId=m.requestId;
  if(m.type==='ping')return send({type:'pong',requestId,...hello});
  if(m.type==='import_source_image'){
   const mediaId='m-'+Object.keys(media).length;media[mediaId]=m.scene_id;
   return send({type:'source_image_imported',requestId,mediaId,scene_revision:m.scene_revision,
    source_image_asset_id:m.source_image_asset_id,source_image_sha256:m.source_image_sha256});
  }
  if(m.type!=='scene_video')return;
  result.sent.push(m.position);
  if(media[m.firstFrameImageMediaId]!==m.scene_id)result.foreign++;
  const refusal=answer(m,live.size);
  if(refusal)return send({type:'error',requestId,...refusal});
  live.add(requestId);result.peak=Math.max(result.peak,live.size);
  setTimeout(()=>{live.delete(requestId);send({type:'scene_video_result',requestId,flow_media_id:'v-'+m.scene_id,base64:mp4,mimeType:'video/mp4'});},40);
 },0);}};
 const reply=(method,path,data)=>{
  if(path.endsWith('/failover')){(result.asked??=[]).push(data);return failover?.(data)||{switched:false};}
  if(path==='/api/projects/current')return {project_id:'p'};
  if(path.endsWith('/heartbeat'))return {owns_adapter:true,video_concurrency_limit:limit,command:null};
  if(path.endsWith('/animation/jobs'))return {plan_mode:'selective',jobs:jobs.filter(job=>!result.saved[job.scene_id])};
  if(path.endsWith('/animation/recovery'))return {scenes:jobs.map(job=>({scene_id:job.scene_id,position:job.position,video_asset_id:result.saved[job.scene_id]||null}))};
  const scene=/\/api\/scenes\/([^/]+)\//.exec(path)?.[1];
  if(path.endsWith('/animation/progress')){result.status[scene]=data.status;return {};}
  if(path.endsWith('/video')){result.saved[scene]=data.flow_media_id;return {};}
  if(path.endsWith('/prompts'))return {scenes:[],reference_jobs:[],characters:[],locations:[],props:[]};
  return {};
 };
 const context=vm.createContext({URL,TextEncoder,AbortController,atob,btoa,clearTimeout,setInterval:run=>ticks.push(run),
  setTimeout:(run,ms)=>setTimeout(run,ms===15000?20:ms).unref(),console:{log(){},warn(){},error(){}},crypto:{randomUUID,subtle:webcrypto.subtle},
  location:{pathname:'/project/flow/tool/x',origin:'https://flow.google.com'},
  GM_getValue:(key,fallback)=>values.has(key)?structuredClone(values.get(key)):fallback,
  GM_setValue:(key,value)=>values.set(key,value==null?value:JSON.parse(JSON.stringify(value))),GM_deleteValue:key=>values.delete(key),
  GM_xmlhttpRequest:request=>setTimeout(()=>{
   const path=request.url.replace('http://127.0.0.1:8765','');
   const asset=/^\/api\/assets\/a-(.+)$/.exec(path);
   if(asset)return request.onload({status:200,response:new Uint8Array(image(asset[1])),responseHeaders:'content-type: image/png'});
   request.onload({status:200,responseText:JSON.stringify(reply(request.method,path,request.data&&JSON.parse(request.data)))});
  },0),
  window:{addEventListener:(name,run)=>{events[name]=run;}},
  document:{hidden:false,querySelectorAll:()=>[{src:ORIGIN+'/x',contentWindow:peer}],body:{append(){}},
   createElement:()=>{const node={style:{},append(){},addEventListener(name,run){node[name]=run;}};nodes.push(node);return node;}}});
 vm.runInContext(source,context);
 send({type:'ready',...hello});
 return {result,values,async run(){
  ticks.forEach(run=>run());await wait(60);  // The first heartbeat brings the limit from the settings.
  await nodes.find(node=>/старт/.test(node.textContent||'')).click();
  return result;
 }};
}
const all=count=>Array.from({length:count},(_,i)=>'s'+(i+1));

test('five clips are made at once and each is saved to its own frame',async()=>{
 const done=await lab().run();
 assert.equal(done.peak,5);assert.equal(done.foreign,0);
 assert.deepEqual(done.saved,Object.fromEntries(all(8).map(id=>[id,'v-'+id])));
 assert.equal(done.sent.length,8);
});
test('the number from the FrameForge settings is not exceeded',async()=>{
 const done=await lab({limit:2}).run();
 assert.equal(done.peak,2);assert.equal(Object.keys(done.saved).length,8);
});
test('an older tool still gets one clip at a time',async()=>{
 const done=await lab({pool:0,count:4}).run();
 assert.equal(done.peak,1);assert.equal(done.sent.length,4);assert.equal(Object.keys(done.saved).length,4);
});
test('when Flow accepts fewer clips the refused frames are made later',async()=>{
 const done=await lab({answer:(m,busy)=>busy>=3?{error:{message:'Too many requests',code:'RATE_LIMITED'}}:null}).run();
 assert.equal(done.peak,3);assert.equal(Object.keys(done.saved).length,8);
});
test('a spent allowance stops the queue, keeps finished clips and leaves the rest queued',async()=>{
 const l=lab({answer:m=>m.position>3?{error:{message:'usage limit reached',code:'X'}}:null});
 const done=await l.run();
 assert.deepEqual(Object.keys(done.saved).sort(),['s1','s2','s3']);
 assert.ok(done.sent.length<=5,'no new clip starts after the refusal');
 assert.ok(all(8).slice(3).every(id=>[undefined,'queued_veo'].includes(done.status[id])));
});
test('a rejected clip does not stop the others and leaves no pending record',async()=>{
 const l=lab({count:5,answer:m=>m.position===2?{error:{message:'rejected',code:'ERR_GEN_FAILED'}}:null});
 const done=await l.run();
 assert.equal(done.status.s2,'failed');assert.equal(Object.keys(done.saved).length,4);
 const state=[...l.values.values()].find(value=>value?.projectId==='p'&&value.done);
 assert.deepEqual(Object.keys(state.videoTasks||{}),[]);
});
test('without credits the unfinished clips are given to another account',async()=>{
 const refuse=m=>m.position>3?{error:{message:'У вас закончились бонусы Google Flow',code:'FLOW_UNKNOWN_ERROR'}}:null;
 const done=await lab({answer:refuse,failover:()=>({switched:true,account:'аккаунт 3'})}).run();
 assert.deepEqual(Object.keys(done.saved).sort(),['s1','s2','s3']);
 assert.equal(done.asked.length,1);
 const [ask]=done.asked;
 assert.equal(ask.kind,'video');assert.equal(ask.images_only,false);assert.equal(ask.project_id,'p');
 assert.ok(all(8).slice(3).every(id=>ask.scene_ids.includes(id)),'every unfinished frame is handed over');
 assert.ok(done.sent.length<=5,'nothing more is sent from this account');
});
test('other refusals do not change the account',async()=>{
 const done=await lab({count:3,answer:m=>m.position===2?{error:{message:'rejected',code:'ERR_GEN_FAILED'}}:null}).run();
 assert.equal(done.asked,undefined);
});
