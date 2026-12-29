import test from 'node:test';
import assert from 'node:assert/strict';
import {lab,clip,PNG,ORIGIN} from './flow_lab.mjs';

// Whole runs of the bridge that FrameForge serves today (not of an archived version).
const scene=(id,position=1,extra={})=>({scene_id:id,position,prompt:'Scene '+id,flow_prompt:'Scene '+id,revision:1,current_revision:1,references:[],...extra});
const one={scenes:[scene('s')]};
const ready=options=>{const flow=lab(options);flow.send({type:'ready'});return flow;};
const image=(m,mediaId)=>({type:'result',requestId:m.requestId,result:{mediaId,mimeType:'image/png',base64:PNG}});
const rejected=m=>({type:'error',requestId:m.requestId,name:'Error',error:{message:'Expected object response with media fields',code:'ERR_GEN_FAILED'},code:'ERR_GEN_FAILED',cause:'INTERNAL'});

test('Omni requests identify the model to the hosted adapter and retain six seconds',()=>{
 const original={kind:'scene_video',model:'gemini-omni-1.1-flash',duration_seconds:6,aspect_ratio:'9:16',requestId:'existing',idempotency_key:'same'};
 const result=lab().bridge.videoBridgeJob(original);
 assert.equal(result.modelDisplayName,'Omni 1.1 Flash');assert.equal(result.duration_seconds,6);assert.equal(result.aspectRatio,'9:16');
 assert.equal(result.requestId,'existing');assert.equal(result.idempotency_key,'same');assert.equal(original.modelDisplayName,undefined);
});

test('a foreign page cannot pose as the Flow tool',async()=>{
 const flow=lab({manifest:one});
 flow.send({type:'ready'},'https://evil.test');
 await flow.start();
 assert.equal(flow.sent.length,0);assert.equal(flow.uploads().length,0);
 flow.send({type:'ready'});await flow.check();
 await flow.until(()=>flow.calls.some(call=>call.path==='/api/projects/current'),'the real tool is accepted');assert.equal(flow.sent.length,0);
 await flow.start();assert.equal(flow.uploads().length,1);
});

test('a result from another origin or window is never uploaded',async()=>{
 const flow=ready({manifest:one,answer:(m,send,succeed)=>{
  send(image(m,'forged'),'https://evil.test');send(image(m,'forged'),ORIGIN,{});succeed();
 }});
 await flow.start();
 assert.deepEqual(flow.uploads().map(call=>call.data.flow_media_id),['media-s']);
});

test('pause keeps a single runner and saves the picture already requested',async()=>{
 let release;
 const flow=ready({manifest:{scenes:[scene('s'),scene('later',2)]},answer:(m,send,succeed)=>{release=succeed;}});
 const run=flow.start();await flow.until(()=>release,'the first request');
 flow.pause();await flow.start();assert.equal(flow.sent.length,1);
 release();await run;
 assert.deepEqual(flow.uploads().map(call=>call.path),['/api/scenes/s/upload']);
 assert.deepEqual(flow.state().done,['scenes:s']);assert.equal(flow.sent.length,1);
});

test('a frame with an unknown outcome after a restart gets one replacement bound to the old request',async()=>{
 const flow=ready({manifest:one,states:{'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',refs:{},done:[],result:null,
  job:{kind:'scenes',id:'s',scene_revision:1,position:1,requestId:'old',submissionPhase:'sent'}}}});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>[m.id,m.recoveryOf]),[['s','old']]);
 assert.equal(flow.uploads().length,1);
});

test('an edited scene is made again even when its id is in the local done history',async()=>{
 const flow=ready({manifest:one,states:{'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',refs:{},done:['scenes:s'],job:null,result:null}}});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>m.id),['s']);assert.equal(flow.uploads(/scenes\/s\/upload$/).length,1);
});

test('switching projects keeps the unfinished result of the earlier one',async()=>{
 const old={projectId:'old',flowProject:'flow',refs:{},done:[],job:{kind:'scenes',id:'old-scene',requestId:'old-job'},result:{mediaId:'old-media',mimeType:'image/png',base64:PNG}};
 const flow=ready({project:'new',manifest:one,states:{'ff-flow-v1-state:old:flow':old}});
 await flow.start();
 assert.deepEqual(flow.uploads().map(call=>call.path),['/api/scenes/s/upload']);
 assert.equal(flow.state('old').result.mediaId,'old-media');
 assert.deepEqual(flow.state('new').done,['scenes:s']);
});

test('references go first and only their own scenes receive them',async()=>{
 const flow=ready({manifest:{characters:[{id:'c1',name:'Hero',prompt:'Hero portrait',locked:false}],locations:[{id:'l1',name:'House',prompt:'House',locked:false}],
  props:[{id:'p1',name:'Pot',prompt:'Pot',locked:false}],scenes:[scene('s1',1,{references:[{id:'c1',type:'character',name:'Hero'}]}),scene('s2',2)]}});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>[m.kind,m.id,m.aspectRatio]),[['characters','c1','1:1'],['locations','l1','16:9'],['props','p1','1:1'],['scenes','s1','16:9'],['scenes','s2','16:9']]);
 assert.deepEqual(flow.sent.filter(m=>m.kind==='scenes').map(m=>[...m.referenceImageMediaIds]),[['media-c1'],[]]);
 assert.equal(flow.sent[0].prompt,'Portrait of c1');
 assert.equal(flow.uploads().length,5);assert.equal(flow.state().job,null);
});

test('a place refused by Flow does not stop the frames and is not asked twice',async()=>{
 const manifest={locations:[{id:'l1',name:'Tavern',prompt:'Tavern',locked:false,optional:true}],scenes:[scene('s1',1)]};
 const flow=ready({manifest,answer:(m,send,ok)=>m.kind==='locations'?send({type:'error',requestId:m.requestId,error:'This prompt might violate our policies',code:'FLOW_POLICY_REJECTED'}):ok()});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>m.kind),['locations','scenes']);
 assert.deepEqual(flow.state().placesRefused,['l1']);assert.equal(flow.state().job,null);
});

test('the picture model chosen in the settings is used',async()=>{
 const flow=ready({manifest:one,settings:{flow_image_model:'🍌 Nano Banana 2 Lite'}});
 await flow.start();assert.deepEqual(flow.sent.map(m=>m.modelDisplayName),['🍌 Nano Banana 2 Lite']);
});

test('a failure of Pro repeats the identical request once with Nano Banana 2',async()=>{
 const flow=ready({manifest:one,settings:{flow_image_model:'🍌 Nano Banana Pro'},
  answer:(m,send,succeed)=>m.modelDisplayName==='🍌 Nano Banana Pro'?send(rejected(m)):succeed()});
 await flow.start();
 const [first,second]=flow.sent;
 assert.deepEqual(flow.sent.map(m=>m.modelDisplayName),['🍌 Nano Banana Pro','🍌 Nano Banana 2']);
 assert.equal(second.prompt,first.prompt);assert.notEqual(second.requestId,first.requestId);
 assert.ok(flow.state().diagnostics.some(entry=>entry.phase==='image_model_fallback'));
 assert.equal(flow.uploads().length,1);
});

test('a frame Flow keeps refusing is reported and the others are still made',async()=>{
 const flow=ready({manifest:{scenes:[scene('bad'),scene('good',2)]},answer:(m,send,succeed)=>m.id==='bad'?send(rejected(m)):succeed()});
 await flow.start();
 assert.equal(flow.sent.filter(m=>m.id==='bad').length>=2,true);
 assert.deepEqual(flow.uploads().map(call=>call.path),['/api/scenes/good/upload']);
 assert.equal(flow.state().failedScenes['scenes:bad'].code,'ERR_GEN_FAILED');
 assert.match(flow.text(),/Не создан|не создан|отказ|ERR_GEN_FAILED/);
});

test('a confirmed portrait is brought into Flow before the first scene that needs it',async()=>{
 const imported=[];
 const flow=ready({manifest:{characters:[{id:'c',name:'Daniel',prompt:'x',locked:true,portrait_confirmed:true,asset_id:'a-c',portrait:'a-c'}],
  scenes:[scene('s',1,{references:[{id:'c',type:'character',name:'Daniel',asset_id:'a-c'}]})]}});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>m.kind),['scenes']);
 assert.equal(flow.sent[0].referenceImageMediaIds.length,1);
 assert.equal(flow.state().refs['characters:c'],flow.sent[0].referenceImageMediaIds[0]);
});

test('a picture received before a crash is saved without asking Flow again',async()=>{
 const flow=ready({manifest:one,states:{'ff-flow-v1-state:p:flow':{projectId:'p',flowProject:'flow',refs:{},done:[],
  job:{kind:'scenes',id:'s',scene_id:'s',scene_revision:1,requestId:'r',prompt:'Scene s'},result:{mediaId:'kept',mimeType:'image/png',base64:PNG}}}});
 await flow.start();
 assert.equal(flow.sent.length,0);
 assert.deepEqual(flow.uploads().map(call=>[call.path,call.data.flow_media_id]),[['/api/scenes/s/upload','kept']]);
 assert.equal(flow.state().job,null);assert.equal(flow.state().result,null);
});

test('clips use the current picture of their scene and are saved with its binding',async()=>{
 const flow=ready({clips:[clip('a',1),clip('b',2,{engine:'veo_lite',model:'veo-3.1-lite'})]});
 await flow.start();
 assert.deepEqual(flow.sent.map(m=>[m.scene_id,m.firstFrameImageMediaId]),[['a','first-a'],['b','first-b']]);
 assert.deepEqual(flow.uploads(/video$/).map(call=>[call.path,call.data.idempotency_key,call.data.expected_scene_revision,call.data.source_image_asset_id]),
  [['/api/scenes/a/video','key-a',2,'a-a'],['/api/scenes/b/video','key-b',2,'a-b']]);
});
