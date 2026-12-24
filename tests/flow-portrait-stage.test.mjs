import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import {lab} from './flow_lab.mjs';

const app = fs.readFileSync(new URL('../imagegen/static/app.js', import.meta.url), 'utf8');
const bridge = fs.readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');

for(const alreadyRunning of [false,true])test(`portrait confirmation starts scenes with the bridge ${alreadyRunning?'running':'idle'}`, async () => {
  const calls = [];
  let acknowledged, control, confirmed = false, busy = false, saving = 0;
  const node = () => ({append() {}});
  const subject = {id:'hero', revision:2, references:{}, locked:false};
  const project = {id:'p', scenes:[{id:'scene'}], generations:[]};
  const context = vm.createContext({
    current:'p', project, currentSettings:{image_backend:'flow',real_people_enabled:false}, picked:new Map(),
    el:node, main:node(), render() {}, sceneDisplayGeneration:()=>null,
    stagedObjectReferences:()=>false,flowComposition:()=>'standard',
    referenceSubjects:()=>[subject], sceneBatchBlockReason:()=>null,
    refresh:async()=>{}, showNotice(){}, setTimeout(fn){fn();}, confirm:()=>confirmed,
    button(text, click, _style, id){
      if(id==='generate-scenes')control={text,click};
      return node();
    },
    async api(path, data) {
      if(path==='/bridge/v1/status'){
        const draining=saving>0;
        if(draining)saving--;
        return {
        connected:true, staged_image_batch:true, project_id:'p', last_ack_command_id:acknowledged,
        status:'Портреты готовы к проверке', running:busy||draining||acknowledged==='scenes',
        active_image_requests:draining?2:0,
        };
      }
      calls.push({path,data});
      if(path==='/bridge/v1/command'){
        if(data.action==='pause'){busy=false;saving=2;}
        if(data.batch_stage==='scenes')assert.equal(saving,0);
        acknowledged=data.batch_stage||data.action;
        return {command_id:acknowledged};
      }
      if(path==='/characters/hero/lock'){
        subject.locked=true;
        subject.references=data.references;
      }
      return {};
    },
  });
  vm.runInContext(app.slice(app.indexOf('let sceneBatchStarting='), app.indexOf('async function runStoryAudit(')), context);
  context.renderBatchActionBar();
  assert.match(control.text, /Сгенерировать портреты/);
  await control.click();
  assert.equal(calls[0].data.batch_stage, 'portraits');
  assert.equal(calls.length, 1);

  project.generations.push({character_id:'hero', character_revision:2, state:'succeeded', asset_id:'image'});
  context.renderBatchActionBar();
  assert.match(control.text, /Подтвердить портреты/);
  busy=alreadyRunning;
  await control.click();
  assert.equal(calls.length, 1);
  confirmed=true;
  await control.click();
  assert.equal(calls[1].path, '/characters/hero/lock');
  assert.equal(calls[1].data.references.portrait, 'image');
  if(alreadyRunning)assert.equal(calls[2].data.action, 'pause');
  assert.equal(calls.at(-1).data.batch_stage, 'scenes');
  await control.click();
  assert.equal(calls.length,alreadyRunning?4:3);
});

test('Flow settings use the portrait workflow for unconfirmed variants', async () => {
  let click;
  const calls=[];
  const context=vm.createContext({
    current:'p',project:{id:'p'},flowComposition:()=>'standard',
    flowPortraitPlan:()=>({ready:[{asset:'portrait'}],missing:[]}),
    startAllScenes:async()=>calls.push('prepare'),api:async()=>calls.push('direct'),
    showNotice(){},refreshFlowBridgeStatus(){},button(_label,fn){click=fn;},
  });
  vm.runInContext(app.slice(app.indexOf('const startFlowBtn='),app.indexOf('const pauseFlowBtn=')),context);
  await click();
  assert.deepEqual(calls,['prepare']);
  context.flowPortraitPlan=()=>({ready:[],missing:[]});
  await click();
  assert.deepEqual(calls,['prepare','direct']);
});

test('portrait stage skips reviewed and existing variants, registry entries and scenes', async () => {
  const manifest = {
    characters:[{id:'ready',name:'A',prompt:'A',variants_count:1},{id:'locked',name:'B',prompt:'B',portrait_confirmed:true},{id:'missing',name:'C',prompt:'C'}],
    manual_characters:[{id:'registry'}], locations:[{id:'place',name:'Place',prompt:'Place'}], props:[{id:'prop',name:'Prop',prompt:'Prop'}],
    scenes:[{scene_id:'scene',position:1,prompt:'S',flow_prompt:'S',revision:1,current_revision:1,references:[]}],
  };
  const stage = async (batch_stage, last) => {
    const flow = lab({manifest});
    flow.send({type:'ready'});
    await flow.command({id:batch_stage,action:'start',project_id:'p',scene_ids:null,generation_ids:null,images_only:true,batch_stage});
    await flow.until(()=>flow.uploads().some(call=>call.path.includes(last)), last);
    return flow.sent.map(m=>[m.kind,m.id]);
  };
  assert.deepEqual(await stage('portraits','/missing/'), [['characters','missing']]);
  assert.deepEqual(await stage('scenes','/scene/'), [['locations','place'],['props','prop'],['scenes','scene']]);
});

test('saved scene result survives an isolated portrait run', () => {
  const context=vm.createContext({});
  vm.runInContext(bridge.slice(bridge.indexOf('function scopeSavedWork('), bridge.indexOf('async function run(')),context);
  const state={job:{kind:'scenes',id:'scene'},result:{mediaId:'previous'},error:'saved'};
  context.scopeSavedWork(state,'portraits');
  assert.equal(state.job,null);
  assert.equal(state.deferredSceneWork.job.id,'scene');
  context.scopeSavedWork(state,'scenes');
  assert.equal(state.result.mediaId,'previous');
  assert.equal(state.error,'saved');
  assert.equal(state.deferredSceneWork,undefined);
});

test('manifest and upload timeouts have separate deadlines and messages', async () => {
  const requests = [];
  const context = vm.createContext({GM_xmlhttpRequest(request){
    requests.push(request);
    request.ontimeout();
  }});
  vm.runInContext(bridge.slice(bridge.indexOf('function api('), bridge.indexOf('async function createClientCompositeReference(')), context);
  await assert.rejects(context.api('GET', '/api/projects/p/prompts?references_only=1'), /при подготовке промптов/);
  await assert.rejects(context.api('POST', '/api/scenes/s/upload', {}), /результат сохранён в мосте/);
  assert.ok(requests[0].timeout > 30000);
  assert.equal(requests[1].timeout, 90000);
});
