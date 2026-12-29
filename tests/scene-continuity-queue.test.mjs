import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const script = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url),'utf8');
const take = (first,last) => script.slice(script.indexOf(first),script.indexOf(last));

test('linked scenes wait for saved images while unrelated scenes run in parallel',async()=>{
  const saved=new Set(), events=[], references=[];
  const ctx=vm.createContext({
    URLSearchParams, encodeURIComponent, referenceImports:new Map(),
    sceneTaskState:state=>({task:{},local:state}),
    async processBridgeItem(item,kind,options){
      const linked=await ctx.includePreviousShot(item,options);
      if(!linked)return {status:'continuity_wait'};
      events.push('start:'+item.scene_id);
      if(item.scene_id==='unknown')return {status:'result_unknown'};
      if(item.scene_id==='a')await new Promise(resolve=>setTimeout(resolve,20));
      if(item.continuity_previous)references.push(linked.references[0].asset_id);
      saved.add(item.scene_id);
      events.push('save:'+item.scene_id);
      return {status:'succeeded'};
    }
  });
  vm.runInContext(take('  async function includePreviousShot','  async function processBridgeItem')+
    take('  async function processScenePool','  function referenceTaskState'),ctx);
  const options={state:{done:[]},project_id:'p',save(){},tell(){},imageConcurrency:3,
    api:async(method,path)=>{
      const query=new URL('http://local'+path).searchParams;
      assert.equal(method,'GET');
      assert.equal(query.get('target_revision'),'1');
      const previous=query.get('previous');
      return saved.has(previous)?{status:'ready',reference:{asset_id:'image-'+previous}}:{status:'waiting'};
    }};
  const scene=(scene_id,position,previous)=>({scene_id,position,revision:1,
    ...(previous?{continuity_previous:{scene_id:previous,position:position-1,revision:1}}:{})});
  const waiting=await ctx.processScenePool([scene('a',1),scene('b',2,'a'),scene('c',3,'b'),
    scene('unknown',4),scene('child',5,'unknown'),scene('independent',6)],options);
  assert.ok(events.indexOf('start:independent')<events.indexOf('save:a'));
  assert.ok(events.indexOf('save:a')<events.indexOf('start:b'));
  assert.ok(events.indexOf('save:b')<events.indexOf('start:c'));
  assert.deepEqual(references,['image-a','image-b']);
  assert.equal(waiting.length,1);
  assert.equal(waiting[0].scene_id,'child');
  assert.ok(!events.includes('start:child'));
  saved.add('unknown');
  assert.equal((await ctx.processScenePool(waiting,options)).length,0);
  assert.ok(events.includes('start:child'));
});

test('an unlocked continuation takes the next slot ahead of unrelated episodes',async()=>{
  const seen=[];
  const ctx=vm.createContext({
    referenceImports:new Map(),
    sceneTaskState:state=>({task:{},local:state}),
    async processBridgeItem(item){
      seen.push(item.scene_id);
      return {status:'succeeded'};
    }
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState'),ctx);
  const frames=[
    {scene_id:'head',position:1},
    {scene_id:'continuation',position:2,continuity_previous:{scene_id:'head'}},
    {scene_id:'separate',position:3},
  ];
  const options={state:{done:[]},save(){},tell(){},imageConcurrency:1};
  await ctx.processScenePool(frames,options);
  assert.deepEqual(seen,['head','continuation','separate']);
  const recovered=[];
  await ctx.processScenePool(frames,{...options,processItem:async item=>{
    recovered.push(item.scene_id);
    return {status:'succeeded'};
  }});
  assert.deepEqual(recovered,['head','continuation','separate']);
});

test('full queue fills holes and their prerequisites before fresh scenes',async()=>{
  const events=[];
  const frames=[
    {scene_id:'stale',position:1,active_generation_id:'old'},
    {scene_id:'gap',position:2,continuity_previous:{scene_id:'stale'}},
    {scene_id:'existing',position:3,has_image:true},
    {scene_id:'fresh',position:4},
  ];
  const ctx=vm.createContext({
    currentRestriction:()=>false,referenceImports:new Map(),
    sceneTaskState:state=>({local:state,task:{}}),
    async processBridgeItem(item){
      if(item.has_image)return {status:'already_has_image'};
      events.push(item.scene_id);
      item.has_image=true;
      return {status:'succeeded'};
    }
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState')+
    take('  async function processBridgeQueue',' function isolateCompletedSceneForPortrait'),ctx);
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(){},imageConcurrency:8,
    api:async()=>({scenes:frames})});
  assert.deepEqual(events,['stale','gap','fresh']);

  const failed=new Set();
  frames[1].has_image=false;
  frames[3].has_image=false;
  events.splice(0);
  ctx.processBridgeItem=async item=>{
    if(item.has_image)return {status:'already_has_image'};
    events.push(item.scene_id);
    return {status:'result_unknown'};
  };
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(){},imageConcurrency:8,
    failedScenePositions:failed,api:async()=>({scenes:frames})});
  assert.deepEqual(events,['gap']);
  assert.deepEqual([...failed],[2]);
});

test('frames sent back for a redraw are drawn before gaps and new frames',async()=>{
  const events=[],said=[];
  const frames=[
    {scene_id:'gap',position:1},
    {scene_id:'existing',position:2,has_image:true},
    {scene_id:'redraw',position:3,active_generation_id:'old'},
    {scene_id:'fresh',position:4},
    {scene_id:'refused',position:5,active_generation_id:'old'},
    {scene_id:'last',position:6},
  ];
  const ctx=vm.createContext({
    currentRestriction:()=>false,referenceImports:new Map(),
    sceneTaskState:state=>({local:state,task:{}}),
    async processBridgeItem(item){
      if(item.has_image)return {status:'already_has_image'};
      events.push(item.scene_id);
      if(item.scene_id==='refused')return {status:'result_unknown'};
      item.has_image=true;
      return {status:'succeeded'};
    }
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState')+
    take('  async function processBridgeQueue',' function isolateCompletedSceneForPortrait'),ctx);
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(text){said.push(text);},imageConcurrency:1,
    api:async()=>({scenes:frames})});
  // The refused one still has its old picture, so it does not hold the plan.
  assert.deepEqual(events,['redraw','refused','gap','fresh','last']);
  assert.ok(said.some(text=>text.includes('перерисовываю отмеченные кадры · 2')));
});

test('an explicitly selected scene keeps its requested scope',async()=>{
  const sent=[];
  const frames=[
    {scene_id:'hole',position:1},
    {scene_id:'existing',position:2,has_image:true},
    {scene_id:'future',position:3},
  ];
  const ctx=vm.createContext({
    currentRestriction:()=>false,referenceImports:new Map(),
    sceneTaskState:state=>({local:state,task:{}}),
    async processBridgeItem(item){sent.push(item.scene_id);return {status:'succeeded'};}
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState')+
    take('  async function processBridgeQueue',' function isolateCompletedSceneForPortrait'),ctx);
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(){},imageConcurrency:8,
    sceneIds:['future'],api:async()=>({scenes:frames})});
  assert.deepEqual(sent,['future']);
});

test('a local source conflict leaves other holes and the later run eligible', async()=>{
  const sent=[];
  const frames=[
    {scene_id:'conflict',position:1,ready_for_flow:true,continuity_contract:{}},
    {scene_id:'gap',position:2,ready_for_flow:true,continuity_contract:{}},
    {scene_id:'existing',position:3,has_image:true},
    {scene_id:'fresh',position:4,ready_for_flow:true,continuity_contract:{}},
  ];
  const ctx=vm.createContext({
    currentRestriction:()=>false,referenceImports:new Map(),
    sceneTaskState:state=>({local:state,task:{}}),
    async processBridgeItem(item){
      if(item.scene_id==='conflict')return {status:'episode_blocked'};
      if(item.has_image)return {status:'already_has_image'};
      sent.push(item.scene_id);item.has_image=true;
      return {status:'succeeded'};
    },
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState')+
    take('  async function processBridgeQueue',' function isolateCompletedSceneForPortrait'),ctx);
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(){},imageConcurrency:8,
    api:async()=>({scenes:frames})});
  assert.deepEqual(sent,['gap','fresh']);
});

test('a frame waiting for its original Flow file does not block later independent images',async()=>{
  const sent=[];
  const pending={id:'missing-file',position:499,revision:1,filePending:true,replaceable:false};
  const frames=[
    {scene_id:'missing-file',position:499,revision:1,ready_for_flow:true,continuity_contract:{}},
    {scene_id:'saved',position:500,revision:1,has_image:true},
    {scene_id:'next',position:501,revision:1,ready_for_flow:true,continuity_contract:{}},
  ];
  const ctx=vm.createContext({
    currentRestriction:()=>false,referenceImports:new Map(),
    sceneTaskState:state=>({local:state,task:{}}),
    recoverSceneTasks:async options=>options.sceneIds.includes(pending.id)?[pending]:[],
    async processBridgeItem(item){
      sent.push(item.scene_id);item.has_image=true;
      return {status:'succeeded'};
    }
  });
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState')+
    take('  async function processBridgeQueue',' function isolateCompletedSceneForPortrait'),ctx);
  const unresolved=[pending];
  await ctx.processBridgeQueue({project_id:'p',state:{done:[]},save(){},tell(){},imageConcurrency:8,
    unresolvedScenes:unresolved,parkUnconfirmed:true,api:async()=>({scenes:frames})});
  assert.deepEqual(sent,['next']);
  assert.deepEqual(unresolved,[pending]);
});

for(const slots of [8,12])test('a '+slots+'-slot pool drains late results on pause and resumes pending frames once', async()=>{
  const active=new Set(), dispatched=new Set(), releases=[];
  let paused=false, peak=0;
  const ctx=vm.createContext({referenceImports:new Map(),sceneTaskState:state=>({local:state,task:{}})});
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState'),ctx);
  const frames=Array.from({length:slots+4},(_,i)=>({scene_id:'id'+i,position:i+1,continuity_contract:{}}));
  const options={state:{done:[]},save(){},tell(){},imageConcurrency:slots,isPaused:()=>paused,
    async processItem(item){
      if(item.has_image)return {status:'already_has_image'};
      assert.ok(!dispatched.has(item.scene_id));
      dispatched.add(item.scene_id);active.add(item.scene_id);peak=Math.max(peak,active.size);
      if(!paused&&releases.length<slots)await new Promise(resolve=>releases.push(resolve));
      active.delete(item.scene_id);item.has_image=true;
      return {status:'succeeded'};
    }};
  const run=ctx.processScenePool(frames,options);
  assert.equal(releases.length,slots);
  paused=true;
  releases.forEach(release=>release());
  await run;
  assert.equal(dispatched.size,slots);
  paused=false;
  await ctx.processScenePool(frames,options);
  assert.equal(peak,slots);
  assert.equal(dispatched.size,slots+4);
});

test('newly unlocked sibling scenes fill idle slots immediately',async()=>{
  let active=0,peak=0;
  const ctx=vm.createContext({referenceImports:new Map(),sceneTaskState:state=>({task:{},local:state})});
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState'),ctx);
  const frames=[{scene_id:'parent',position:1},...Array.from({length:12},(_,i)=>({
    scene_id:'child'+i,position:i+2,continuity_previous:{scene_id:'parent'}
  }))];
  await ctx.processScenePool(frames,{state:{done:[]},save(){},tell(){},imageConcurrency:12,
    async processItem(){
      active++;
      peak=Math.max(active,peak);
      await new Promise(resolve=>setImmediate(resolve));
      active--;
      return {status:'succeeded'};
    }});
  assert.equal(peak,12);
});

test('a new tab loads the pictures of the cast four at a time and each only once',async()=>{
  let running=0,most=0,loads=0;
  const ctx=vm.createContext({referenceImports:new Map(),sceneTaskState:state=>({task:{},local:state}),
    async processBridgeItem(item,kind,options){
      await Promise.all(item.references.map(ref=>options.ensureReferenceMediaIdFn(ref,item.position)));
      return {status:'succeeded'};
    }});
  vm.runInContext(take('  async function processScenePool','  function referenceTaskState'),ctx);
  const done=new Set();
  const frames=Array.from({length:12},(_,i)=>({scene_id:'s'+i,position:i+1,revision:1,
    references:[{type:'character',asset_id:'hero'},{type:'character',asset_id:'p'+i}]}));
  await ctx.processScenePool(frames,{state:{done:[],projectId:'p',flowProject:'f'},save(){},tell(){},imageConcurrency:12,
    ensureReferenceMediaIdFn:async ref=>{
      if(done.has(ref.asset_id))return ref.asset_id;
      loads++;most=Math.max(most,++running);await new Promise(r=>setTimeout(r,10));running--;done.add(ref.asset_id);return ref.asset_id;
    }});
  assert.equal(most,4);assert.equal(loads,13);
});
