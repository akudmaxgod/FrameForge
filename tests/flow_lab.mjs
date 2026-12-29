// The served bridge with a small FrameForge and an imitated Flow tool, for tests of whole runs.
import {readFileSync} from 'node:fs';
import {randomUUID,webcrypto,createHash} from 'node:crypto';
import vm from 'node:vm';

export const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
export const ORIGIN='https://app.scf.usercontent.goog';
export const PNG=Buffer.from([137,80,78,71,13,10,26,10]).toString('base64');
export const MP4=Buffer.concat([Buffer.from([0,0,0,16]),Buffer.from('ftypisom0000')]).toString('base64');
const picture=id=>Buffer.from('picture of '+id);

/** A clip waiting for generation, bound to the current picture of its scene. */
export const clip=(id,position=1,extra={})=>({kind:'scene_video',scene_id:id,position,scene_revision:2,engine:'omni_flash',
 model:'gemini-omni-1.1-flash',source_image_asset_id:'a-'+id,source_image_sha256:createHash('sha256').update(picture(id)).digest('hex'),
 duration_seconds:6,prompt:'Gentle camera move',prompt_contract:'image-motion/3',idempotency_key:'key-'+id,...extra});

/** `answer(message, send, succeed)` handles generation requests; without it every request succeeds.
 * `refuse(method, path, data)` may return `{status, code, error}` instead of the server's answer. */
export function lab({project='p',manifest={},clips=[],settings={},states={},answer=null,recovery=null,refuse=null}={}){
 const events={},nodes=[],values=new Map(Object.entries(states)),sent=[],calls=[],ticks=[],saved={},beat={command:null};
 const send=(data,origin=ORIGIN,from=peer)=>events.message({origin,source:from,data:{channel:'frameforge.bridge.v1',...data}});
 const succeed=m=>m.kind==='scene_video'||m.type==='scene_video'
  ?send({type:'scene_video_result',requestId:m.requestId,flow_media_id:'v-'+m.scene_id,base64:MP4,mimeType:'video/mp4'})
  :send({type:'result',requestId:m.requestId,result:{mediaId:'media-'+m.id,mimeType:'image/png',base64:PNG}});
 const peer={postMessage(m){
  if(m.type==='ping')return void setImmediate(()=>send({type:'pong',requestId:m.requestId,imageConcurrency:1}));
  if(!m.requestId||/ack|scope|status|batch/.test(m.type))return;
  if(m.type==='import_source_image')return void setImmediate(()=>send({type:'source_image_imported',requestId:m.requestId,mediaId:'first-'+m.scene_id,
   scene_revision:m.scene_revision,source_image_asset_id:m.source_image_asset_id,source_image_sha256:m.source_image_sha256}));
  sent.push(m);
  setImmediate(()=>answer?answer(m,send,()=>succeed(m)):succeed(m));
 }};
 const respond=(method,path,data)=>{
  const id=/\/api\/(?:scenes|characters|locations|props)\/([^/]+)\//.exec(path)?.[1];
  if(path==='/api/projects/current')return {project_id:project};
  if(path.endsWith('/heartbeat')){const command=beat.command;beat.command=null;return {owns_adapter:true,command};}
  if(path==='/api/editorial-capabilities')return {version:2,scoped_scene_batches:true,park_unknown_flow_admission:true,flow_unknown_frame_recovery:true,flow_release_lost:true};
  if(path==='/api/settings')return settings;
  if(path.endsWith('/animation/jobs'))return {plan_mode:'selective',jobs:clips.filter(job=>!saved[job.scene_id])};
  if(path.endsWith('/animation/recovery'))return recovery||{scenes:clips.map(job=>({scene_id:job.scene_id,position:job.position,video_asset_id:saved[job.scene_id]||null}))};
  if(path.includes('/prompts')){
   const rows=kind=>(manifest[kind]||[]).map(row=>saved[row.id]?{...row,locked:true,portrait_confirmed:true}:row);
   return {characters:rows('characters'),locations:rows('locations'),props:rows('props'),reference_jobs:[],
    scenes:(manifest.scenes||[]).map(row=>({...row,has_image:Boolean(saved[row.scene_id])||row.has_image===true}))};
  }
  if(path.endsWith('/cast'))return {generation_ids:['g-'+id]};
  if(path.endsWith('/cast-start'))return {prompt:'Portrait of '+id};
  if(method==='POST'&&/\/(upload|video)$/.test(path)){saved[id]=data;return {ok:true};}
  return {};
 };
 const context=vm.createContext({URL,TextEncoder,AbortController,AbortSignal,atob,btoa,clearTimeout,setInterval:run=>ticks.push(run),
  // Waits are shortened; the 5 seconds given to the tool to answer stay enough for a busy computer.
    setTimeout:(run,ms)=>setTimeout(run,Math.min(ms,ms===5000?600:ms>=240000?3000:20)).unref(),console:{log(){},warn(){},error(){}},crypto:{randomUUID,subtle:webcrypto.subtle},
  location:{pathname:'/project/flow/tool/x',origin:'https://flow.google.com'},
  GM_getValue:(key,fallback)=>values.has(key)?structuredClone(values.get(key)):fallback,
  GM_setValue:(key,value)=>values.set(key,value==null?value:JSON.parse(JSON.stringify(value))),GM_deleteValue:key=>values.delete(key),
  GM_xmlhttpRequest:request=>setImmediate(()=>{
   const path=request.url.replace('http://127.0.0.1:8765','').split('?')[0],asset=/^\/api\/assets\/a-(.+)$/.exec(path);
   if(asset)return request.onload({status:200,response:new Uint8Array(picture(asset[1])).buffer,responseHeaders:'content-type: image/png'});
   const data=request.data?JSON.parse(request.data):{};
   calls.push({method:request.method,path,data});
   const refusal=refuse?.(request.method,path,data);
   request.onload({status:refusal?.status||200,responseText:JSON.stringify(refusal||respond(request.method,path,data))});
  }),
  window:{addEventListener:(name,run)=>events[name]=run},
  document:{querySelectorAll:()=>[{src:ORIGIN,contentWindow:peer}],body:{append(){}},createElement(){
   const node={style:{},append(){},addEventListener:(name,run)=>node[name]=run};nodes.push(node);return node;}},
 });
 context.globalThis=context;
 vm.runInContext(source,context);
 const button=label=>nodes.find(node=>label.test(node.textContent||'')&&node.click);
 const [start,check,pause]=[/^ФФ: старт/,/^Проверить связь$/,/^Пауза$/].map(button);
 return {send,sent,calls,saved,values,succeed,bridge:context.FFBridgeQueue,
  start:()=>start.click(),pause:()=>pause.click(),check:()=>check.click(),
  async command(value){beat.command=value;for(let i=0;beat.command&&i<100;i++){ticks.forEach(run=>run());await new Promise(done=>setTimeout(done,5));}},
  state:(id=project)=>values.get(`ff-flow-v1-state:${id}:flow`),
  text:()=>nodes.map(node=>node.textContent||'').join('\n'),
  uploads:kind=>calls.filter(call=>call.method==='POST'&&(kind||/\/(upload|video)$/).test(call.path)),
  async until(ready,what='expected state'){for(let i=0;i<400;i++){if(ready())return;await new Promise(done=>setTimeout(done,5));}throw Error('Not reached: '+what+'\n'+nodes.map(node=>node.textContent||'').join(' | ').slice(0,600));}};
}
