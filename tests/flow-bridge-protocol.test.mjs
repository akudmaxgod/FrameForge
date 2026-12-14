
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import vm from 'node:vm';

const channel = 'frameforge.bridge.v1';
const file = {mediaId:'m1',base64:'iVBORw0KGgo=',mimeType:'image/png'};
const hosted = readFileSync(new URL('../integrations/flow-v1/HostedApp.tsx',import.meta.url),'utf8');
const hostCode = stripTypeScriptTypes(hosted.slice(hosted.indexOf('const CHANNEL'),hosted.lastIndexOf('  return ('))
  .replace('export default function App()','function App()')+'\n}\nApp();');
const script = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8')
  .replace("  if (typeof globalThis !== 'undefined') {",
    "  globalThis.testBridge={syncGalleryProject, generate, loadQueue, uploadSaved, save, set:s=>{state=s;}, retrieveImageBatch};\n  if (typeof globalThis !== 'undefined') {");
const next = () => new Promise(resolve=>setImmediate(resolve));

function hostedFixture({image,upload,media}={}) {
  const replies=[],values=[],imageCalls=[],uploadCalls=[];
  let handler;
  const parent={postMessage:m=>replies.push(m)};
  vm.runInNewContext(hostCode,{
    crypto,atob,window:{top:parent,parent,addEventListener:(_,fn)=>{handler=fn;},removeEventListener(){}},
    setInterval(){},clearInterval(){},useRef:current=>({current}),useEffect:fn=>fn(),useCallback:fn=>fn,
    useState(value){
      const i=values.push(value)-1;
      return [value, update=>{values[i]=typeof update==='function'?update(values[i]):update;}];
    },
    Flow:{generate:{image:options=>{imageCalls.push(options);return image?image(options):Promise.resolve(file);}},
      upload:options=>{uploadCalls.push(options);return upload?upload(options):Promise.resolve({mediaId:'imported'});},media},
  });
  const send=(m,source=parent)=>handler({source,origin:'https://flow.google.com',data:{channel,...m}});
  const hello=replies.find(m=>m.type==='ready');
  const scope=(project,id='scope-'+project)=>({project_id:project,flow_project_id:'flow',
    clientInstance:'tab1',scopeId:id,galleryInstance:hello.galleryInstance});
  const bind=project=>send({type:'project_scope',...scope(project)});
  const request=(id,project='A',type='generate',payload={})=>send({type,...scope(project),
    kind:'scenes',requestId:id,prompt:'same image',...payload});
  return {replies,values,imageCalls,uploadCalls,send,hello,scope,bind,request};
}

test('the new hosted app binds an exact instance, replies once and replays the cached image',async()=>{
  const tool=hostedFixture();
  assert.equal(tool.replies.length,1);
  assert.match(tool.hello.build,/hosted/);
  assert.ok(tool.hello.capabilities.includes('scope_ack'));
  await tool.request('too-early');
  assert.equal(tool.imageCalls.length,0);
  await tool.send({type:'project_scope',...tool.scope('A'),galleryInstance:'older'});
  assert.ok(!tool.replies.some(m=>m.type==='scope_ack'));
  await tool.bind('A');
  const ack=tool.replies.find(m=>m.type==='scope_ack');
  assert.equal(ack.project_id,'A');
  assert.equal(ack.scopeId,'scope-A');
  assert.equal(ack.clientInstance,'tab1');
  await tool.request('same');
  await tool.request('same');
  assert.equal(tool.imageCalls.length,1);
  await tool.request('read','A','image_result_batch',{requestIds:['same','missing']});
  const batch=tool.replies.find(m=>m.type==='image_result_batch');
  assert.equal(batch.statuses[0].status,'ready');
  assert.equal(batch.statuses[0].result.base64,file.base64);
  assert.equal(batch.statuses[1].status,'unavailable');
  await tool.request('same','A','image_result_ack');
  await tool.request('same','A','image_result_status');
  assert.equal(tool.replies.at(-1).status,'saved');
  assert.equal(tool.replies.at(-1).result,undefined);
  await tool.request('same');
  assert.equal(tool.imageCalls.length,1);
  await tool.bind('B');
  assert.equal(tool.values[3].length,0);
  await tool.request('same','B','image_result_status');
  assert.equal(tool.replies.at(-1).status,'unavailable');
});

test('the hosted app keeps running, missing bytes, and explicit refusal distinct',async()=>{
  let complete;
  const tool=hostedFixture({image:options=>options.prompt==='failure'
    ?Promise.reject(Object.assign(Error('provider refused'),{code:'ERR_GEN_FAILED'}))
    :new Promise(resolve=>{complete=resolve})});
  await tool.bind('A');
  const current=tool.request('working');
  await tool.request('working','A','image_result_status');
  assert.equal(tool.replies.at(-1).status,'running');
  complete({mediaId:'no-file'});
  await current;
  await tool.request('working','A','image_result_status');
  assert.equal(tool.replies.at(-1).status,'unavailable');
  await tool.request('rejected','A','generate',{prompt:'failure'});
  await tool.request('rejected','A','image_result_status');
  assert.equal(tool.replies.at(-1).status,'rejected');
  assert.equal(tool.replies.at(-1).error.code,'ERR_GEN_FAILED');
  const recovery=hostedFixture({image:async()=>({mediaId:'only-id'}),
    media:{getBase64:async({mediaId})=>{assert.equal(mediaId,'only-id');return file.base64;}}});
  await recovery.bind('A');
  await recovery.request('sdk-bytes');
  assert.ok(recovery.replies.some(m=>m.type==='result'&&m.result.mediaId==='only-id'&&m.result.base64===file.base64));
});

test('the hosted limit includes imports and prevents video during shared use',async()=>{
  const releases=[];
  const tool=hostedFixture({image:()=>new Promise(r=>releases.push(()=>r(file))),
    upload:()=>new Promise(r=>releases.push(()=>r({mediaId:'imported'})))});
  await tool.bind('A');
  const tasks=Array.from({length:12},(_,i)=>i<4
    ?tool.request('i'+i,'A','import_source_image',{imageDataUrl:'data:image/png;base64,aA=='})
    :tool.request('g'+i));
  assert.equal(tool.imageCalls.length,8);
  assert.equal(tool.uploadCalls.length,4);
  await tool.request('overflow');
  await tool.request('video','A','scene_video');
  assert.ok(tool.replies.some(m=>m.requestId==='overflow'&&m.code==='FLOW_BUSY'));
  assert.ok(tool.replies.some(m=>m.requestId==='video'&&m.code==='FLOW_BUSY'));
  releases.forEach(r=>r());await Promise.all(tasks);
  assert.equal(tool.replies.filter(m=>m.type==='pool_state'&&m.released).length,12);
});

function userscriptFixture() {
  const nodes=[],listeners={},sent=[],uploads=[],storage=new Map();
  const origin='https://real-preview.scf.usercontent.goog';
  const peer={postMessage:m=>sent.push(m)}, unrelated={postMessage(){}};
  const receive=(m,source=peer,from=origin)=>listeners.message({source,origin:from,data:{channel,...m}});
  const context=vm.createContext({URL,AbortController,atob,crypto,
    setTimeout:(...args)=>setTimeout(...args).unref(),clearTimeout,setInterval(){},
    console:{log(){},warn(){},error(){}},location:{pathname:'/project/flow'},
    document:{body:{append(){}},querySelectorAll:()=>[{src:'blob:'+origin+'/test',contentWindow:peer}],
      createElement(tag){const node={tag,style:{},append(){},addEventListener(name,fn){this[name]=fn;}};nodes.push(node);return node;}},
    window:{addEventListener(name,fn){listeners[name]=fn;}},
    GM_getValue:(key,fallback)=>storage.has(key)?structuredClone(storage.get(key)):fallback,
    GM_setValue:(key,value)=>storage.set(key,structuredClone(value)),
    GM_deleteValue:key=>storage.delete(key),
    GM_xmlhttpRequest(options){
      const url=new URL(options.url);
      if(url.pathname.endsWith('/upload'))uploads.push({path:url.pathname,...JSON.parse(options.data)});
      options.onload({status:200,responseText:'{"asset_id":"confirmed"}'});
    },
  });
  vm.runInContext(script,context);
  return {bridge:context.testBridge,sent,receive,origin,unrelated,uploads,storage};
}

const capabilities=['scope_ack','image_result_status','image_result_batch','image_result_ack','shared_image_pool'];
const envelope=request=>Object.fromEntries(['project_id','flow_project_id','scopeId','galleryInstance','clientInstance'].map(k=>[k,request[k]]));
const queue=(project,job=null)=>({projectId:project,flowProject:'flow',job,result:null,done:[],refs:{}});
const imageJob=(requestId,id='scene-a')=>({requestId,id,kind:'scenes',prompt:'same image',scene_revision:1});

test('a wrong origin, iframe, tab or scope cannot release a job; a late A reply saves only A',async()=>{
  const {bridge,sent,receive,unrelated,uploads}=userscriptFixture();
  const ready={type:'ready',galleryInstance:'preview-1',imageConcurrency:12,capabilities};
  receive(ready,unrelated);
  bridge.syncGalleryProject('A','flow');
  assert.equal(sent.length,0);
  // An unrelated window and a lookalike origin both fail independently.
  receive(ready,undefined,'https://flow.google.com.evil.example');
  assert.equal(sent.length,0);
  receive(ready);
  const a=sent.at(-1);
  assert.equal(a.type,'project_scope');
  const stateA=queue('A',imageJob('req-a'));
  bridge.set(stateA);
  const task=bridge.generate(stateA.job);
  receive({type:'scope_ack',...envelope(a),clientInstance:'other-tab'});
  await next();
  assert.ok(!sent.some(m=>m.type==='generate'));
  receive({type:'scope_ack',...envelope(a)});
  await next();
  assert.equal(sent.filter(m=>m.type==='generate').length,1);
  bridge.syncGalleryProject('B','flow');
  const b=sent.at(-1);
  receive({type:'scope_ack',...envelope(b)});
  const stateB=queue('B');
  bridge.set(stateB);
  receive({type:'result',requestId:'req-a',...envelope(b),result:file});
  assert.equal(stateA.result,null);
  const late={type:'result',requestId:'req-a',...envelope(a),result:file};
  receive(late);
  await task;
  assert.equal(bridge.loadQueue('A','flow').result.mediaId,'m1');
  await bridge.uploadSaved(stateA);
  receive(late);
  assert.equal(uploads.length,1);
  assert.equal(uploads[0].path,'/api/scenes/scene-a/upload');
  assert.equal(stateB.result,null);
  assert.equal(stateB.done.length,0);
  assert.equal(sent.filter(m=>m.type==='image_result_ack').length,0);
});

test('ready from a restarted iframe triggers a scoped read and no second generation',async()=>{
  const {bridge,sent,receive,uploads}=userscriptFixture();
  receive({type:'ready',galleryInstance:'original',imageConcurrency:12,capabilities});
  const state=queue('A',imageJob('exact'));
  bridge.set(state);
  bridge.syncGalleryProject('A','flow');
  receive({type:'scope_ack',...envelope(sent.at(-1))});
  const job=bridge.generate(state.job);
  await next();
  receive({type:'ready',galleryInstance:'restarted',imageConcurrency:12,capabilities});
  const rebound=sent.at(-1);
  assert.equal(rebound.type,'project_scope');
  assert.equal(rebound.galleryInstance,'restarted');
  receive({type:'scope_ack',...envelope(rebound)});
  await next();
  const read=sent.find(m=>m.type==='image_result_batch');
  assert.ok(read);
  assert.deepEqual(Array.from(read.requestIds),['exact']);
  receive({type:'image_result_batch',requestId:read.requestId,...envelope(rebound),
    statuses:[{requestId:'exact',status:'ready',result:file}]});
  await job;
  assert.equal(sent.filter(m=>m.type==='generate').length,1);
  await bridge.uploadSaved(state);
  assert.equal(uploads.length,1);
  const receipt=sent.find(m=>m.type==='image_result_ack');
  assert.equal(receipt.requestId,'exact');
  receive({type:'image_ack_saved',...envelope(receipt),requestId:'exact'});
  assert.equal(bridge.loadQueue('A','flow').imageAcks.length,0);
});

test('the userscript still accepts a legacy result reply for exclusive video',async()=>{
  const {bridge,sent,receive}=userscriptFixture();
  receive({type:'ready',imageConcurrency:1});
  const job={kind:'scene_video',id:'v',scene_id:'v',requestId:'legacy-video',firstFrameImageMediaId:'frame'};
  const state=queue('A',job);
  bridge.set(state);
  const transfer=bridge.generate(job,'scene_video');
  await next();
  assert.equal(sent.at(-1).type,'scene_video');
  const result={mediaId:'clip',base64:'AAAAHGZ0eXBpc29t',mimeType:'video/mp4'};
  receive({type:'result',requestId:job.requestId,result});
  assert.equal((await transfer).mediaId,'clip');
  assert.equal(bridge.loadQueue('A','flow').result.mediaId,'clip');
});
