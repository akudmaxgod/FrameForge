import test from 'node:test';
import assert from 'node:assert/strict';
import {lab,clip} from './flow_lab.mjs';

// A clip costs credits: an unclear outcome is kept, never charged a second time.
const ready=options=>{const flow=lab(options);flow.send({type:'ready'});return flow;};
const refusal={message:'Service rejected generation',code:'ERR_GEN_FAILED'};
const failed=flow=>flow.calls.filter(call=>call.path.endsWith('/animation/progress')&&call.data.status==='failed');

test('an unclear failure keeps the exact request without another model or charge',async()=>{
 for(const cause of ['INTERNAL','POLICY']){
  const flow=ready({clips:[clip('s')],answer:(m,send)=>send({type:'scene_video_error',requestId:m.requestId,error:{message:'Video failed: '+cause,cause}})});
  await flow.start();
  assert.equal(flow.sent.length,1);
  const [job]=flow.sent,task=flow.state().videoTasks[job.requestId];
  assert.equal(job.modelDisplayName,'Omni 1.1 Flash');assert.equal(task.job.idempotency_key,'key-s');
  assert.equal(task.job.source_image_sha256,clip('s').source_image_sha256);
  assert.equal(flow.uploads().length,0);assert.equal(failed(flow).length,0);
  await flow.start();assert.equal(flow.sent.length,1);
 }
});

test('a definite rejection is recorded once with its binding and the next clip continues',async()=>{
 const flow=ready({clips:[clip('a',105),clip('b',118)],answer:(m,send,succeed)=>m.scene_id==='a'?send({type:'scene_video_error',requestId:m.requestId,error:refusal}):succeed()});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>m.scene_id),['a','b']);
 assert.equal(failed(flow).length,1);
 const [{data}]=failed(flow);
 assert.deepEqual([data.expected_scene_revision,data.idempotency_key,data.source_image_asset_id,data.source_image_sha256],[2,'key-a','a-a',clip('a').source_image_sha256]);
 assert.deepEqual(flow.uploads(/video$/).map(call=>call.path),['/api/scenes/b/video']);
 assert.equal(flow.state().failedVideoJobs['key-a'].code,'ERR_GEN_FAILED');
 assert.match(flow.text(),/105/);
});

test('a command for one clip never submits another waiting scene',async()=>{
 const flow=ready({clips:[clip('a',105),clip('b',118)],answer:(m,send)=>send({type:'scene_video_error',requestId:m.requestId,error:refusal})});
 await flow.command({id:'scoped',action:'start',project_id:'p',scene_ids:['b'],generation_ids:null,images_only:false,animations_only:true});
 await flow.until(()=>failed(flow).length,'the recorded rejection');
 assert.deepEqual(flow.sent.map(m=>m.scene_id),['b']);
 assert.equal(flow.state().failedVideoJobs['key-a'],undefined);
});

test('a pause while a clip fails starts no other clip and keeps the request',async()=>{
 for(const error of [refusal,{message:'Video generation failed'}]){
  let reply;
  const flow=ready({clips:[clip('a'),clip('b',2)],answer:(m,send)=>{reply=()=>send({type:'scene_video_error',requestId:m.requestId,error});}});
  const run=flow.start();await flow.until(()=>reply,'the first clip');
  flow.pause();reply();await run;
  assert.deepEqual(flow.sent.map(m=>m.scene_id),['a']);assert.equal(flow.uploads().length,0);
  const state=flow.state();
  assert.ok([state,...Object.values(state.videoTasks||{})].some(task=>task.job?.idempotency_key==='key-a')||failed(flow).length===1);
 }
});

test('an unconfirmed clip is held after a restart without another generation',async()=>{
 const flow=ready({clips:[clip('s')],states:{'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',bridgeStateVersion:2,refs:{},done:[],
  job:{...clip('s'),requestId:'uncertain'},result:null}}});
 await flow.start();
 assert.equal(flow.sent.length,0);assert.equal(flow.uploads().length,0);
 assert.equal(flow.state().videoTasks.uncertain.job.idempotency_key,'key-s');
});
