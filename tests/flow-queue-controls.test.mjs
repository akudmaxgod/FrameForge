import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
import vm from 'node:vm';

const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
const nextTurn=()=>new Promise(resolve=>setImmediate(resolve));

function fixture({otherOwner=false,projectDetails={},serverLimit}={}) {
    const nodes=[], listeners={}, sent=[], storage=new Map(), manifestReads=[], uploads=[];
    const recoveryKey='ff-flow-v1-recovery:flow';
    storage.set(recoveryKey,{pausedByUser:true,args:[['target'],null,true,null,'project']});
    const origin='https://app.scf.usercontent.goog';
    const receive=data=>listeners.message({source:peer,origin,data:{channel:'frameforge.bridge.v1',...data}});
    const peer={postMessage(message){
        sent.push(message);
        if(message.type==='ping')queueMicrotask(()=>receive({type:'pong',requestId:message.requestId}));
    }};
    let deferManifest=true, adapterId, heartbeat, projectId='project';
    const context=vm.createContext({
        URL,AbortController,atob,crypto:{randomUUID},setInterval(fn){heartbeat=fn;},
        setTimeout:(...args)=>setTimeout(...args).unref(),clearTimeout,
        console:{log(){},warn(){},error(){}},
        location:{pathname:'/project/flow'},
        document:{querySelectorAll:()=>[{src:'https://app.scf.usercontent.goog',contentWindow:peer}],body:{append(){}},createElement(tag){
            const node={tag,style:{},append(){},addEventListener(name,fn){this[name]=fn;}};
            nodes.push(node);return node;
        }},
        window:{addEventListener(name,fn){listeners[name]=fn;}},
        GM_getValue:(key,fallback)=>storage.has(key)?storage.get(key):fallback,
        GM_setValue:(key,value)=>storage.set(key,structuredClone(value)),
        GM_xmlhttpRequest(options){
            const url=new URL(options.url);
            const send=data=>options.onload({status:200,responseText:JSON.stringify(data)});
            if(url.pathname==='/api/projects/current')return send({project_id:projectId});
            if(url.pathname==='/api/projects/project')return send(projectDetails);
            if(url.pathname==='/api/characters/alicent/upload'){
                uploads.push(JSON.parse(options.data));
                return send({asset_id:'portrait'});
            }
            if(url.pathname==='/api/bridge/v1/heartbeat'){
                adapterId=JSON.parse(options.data).adapter_instance_id;
                return send({owns_adapter:true,image_concurrency_limit:serverLimit});
            }
            if(url.pathname==='/api/bridge/v1/status')return send({
                connected:true,project_id:'project',adapter_instance_id:otherOwner?'different-tab':adapterId,
            });
            if(url.pathname==='/api/scenes/target/upload'){
                uploads.push(JSON.parse(options.data));
                return send({asset_id:'saved'});
            }
            if(url.pathname.endsWith('/prompts')){
                manifestReads.push(url);
                if(!deferManifest)return send({scenes:[{scene_id:'target',position:12,revision:1,
                    flow_prompt:'scene',ready_for_flow:true}]});
                return;
            }
            send({});
        },
    });
    vm.runInContext(source,context);
    receive({type:'ready',imageConcurrency:1});
    return {
        button:text=>nodes.find(node=>node.tag==='button'&&node.textContent===text),
        status:()=>nodes.find(node=>node.tag==='div').textContent,
        recovery:()=>storage.get(recoveryKey), queue:context.FFBridgeQueue,
        releaseManifest:()=>{deferManifest=false;}, sent, manifestReads, uploads,
        async scope(project,instance,concurrency=8){
            projectId=project;
            receive({type:'ready',imageConcurrency:concurrency,galleryInstance:instance});
            await nextTurn();
            await heartbeat();
        },
        finish(requestId){
            receive({type:'result',requestId,result:{base64:'cG5n',mediaId:'remote',mimeType:'image/png'}});
        },
    };
}

test('connection check preserves progress and pause stops a stalled manifest read',{timeout:1000},async()=>{
    const bridge=fixture();
    const start=bridge.button('ФФ: продолжить'),pause=bridge.button('Пауза'),check=bridge.button('Проверить связь');
    const running=start.click();
    await nextTurn();
    assert.ok(bridge.manifestReads.length);
    assert.equal(start.disabled,true);
    assert.equal(start.textContent,'Очередь в работе');
    const progress=bridge.status();
    await check.click();
    assert.equal(check.textContent,'Мост подключён');
    assert.equal(bridge.status(),progress);
    await start.click();
    assert.equal(bridge.sent.filter(request=>request.type==='generate').length,0);
    pause.click();
    await running;
    assert.match(bridge.status(),/Очередь на паузе/);
    assert.equal(start.disabled,false);
    assert.equal(start.textContent,'ФФ: продолжить');
    assert.deepEqual(bridge.recovery().args[0],['target']);
    assert.equal(bridge.recovery().enabled,false);
});

test('resume retains scene scope and pause waits for a submitted frame to be saved',{timeout:1000},async()=>{
    const bridge=fixture();
    const start=bridge.button('ФФ: продолжить'),pause=bridge.button('Пауза');
    bridge.releaseManifest();
    const running=start.click();
    await nextTurn();
    const submitted=bridge.sent.filter(request=>request.type==='generate');
    assert.equal(submitted.length,1);
    assert.equal(submitted[0].id,'target');
    pause.click();
    assert.equal(start.disabled,true);
    assert.equal(start.textContent,'Останавливается…');
    bridge.finish(submitted[0].requestId);
    await running;
    assert.equal(bridge.uploads.length,1);
    assert.equal(start.disabled,false);
    assert.equal(bridge.recovery().args[0][0],'target');
});

for(const otherOwner of [false,true]){
    test(otherOwner?'check refuses a different connected tab':'check shows confirmed binding for idle bridge',async()=>{
        const bridge=fixture({otherOwner});
        const check=bridge.button('Проверить связь');
        await check.click();
        assert.equal(check.textContent,otherOwner?'Мост не привязан':'Мост подключён');
        assert.equal(bridge.sent.filter(request=>request.type==='generate').length,0);
    });
}

test('gallery binding follows the selected project and a reloaded iframe without altering saved queue state',async()=>{
    const bridge=fixture(),before=structuredClone(bridge.recovery());
    await bridge.scope('project','iframe-a');
    await bridge.scope('project','iframe-a');
    await bridge.scope('other-project','iframe-a');
    await bridge.scope('other-project','iframe-b');
    const scopes=bridge.sent.filter(message=>message.type==='project_scope');
    assert.deepEqual(scopes.map(m=>[m.project_id,m.flow_project_id]),[
        ['project','flow'],['other-project','flow'],['other-project','flow']
    ]);
    assert.deepEqual(bridge.recovery(),before);
    assert.equal(bridge.sent.filter(m=>m.type==='generate').length,0);
});

test('saved Flow portraits use the encoded image type and the original casting request',async()=>{
    const bridge=fixture();
    const state={job:{kind:'characters',id:'alicent',casting_generation_id:'cast',requestId:'request'},
      result:{dataUrl:'data:image/png;base64,/9j/AA==',media_id:'flow-asset'},refs:{},done:[],
      projectId:'project',flowProject:'flow'};
    await bridge.queue.uploadSaved(state);
    assert.equal(bridge.uploads[0].image,'data:image/jpeg;base64,/9j/AA==');
    assert.equal(bridge.uploads[0].request_id,'request');
    assert.equal(bridge.uploads[0].generation_id,'cast');
    assert.equal(state.job,null);
    assert.equal(state.refs['characters:alicent'],'flow-asset');
});

test('a recovered portrait completes only its exact pending request without asking Flow again',async()=>{
    const bridge=fixture({projectDetails:{generations:[{id:'cast',character_id:'alicent',state:'succeeded',
      asset_id:'portrait',snapshot:{flow_request_id:'request'}}]}});
    const job={kind:'characters',id:'alicent',casting_generation_id:'cast',requestId:'other'};
    const state={job,result:{mediaId:'flow-asset'},refs:{},done:[],projectId:'project',flowProject:'flow'};
    await assert.rejects(bridge.queue.uploadSaved(state),/не передал читаемое изображение/);
    assert.equal(state.job,job);
    job.requestId='request';
    await bridge.queue.uploadSaved(state);
    assert.equal(state.job,null);
    assert.equal(state.refAssets['characters:alicent'],'portrait');
    assert.equal(bridge.uploads.length,0);
    assert.equal(bridge.sent.filter(message=>message.type==='generate').length,0);
});

test('a freed Flow slot wakes only one busy retry before its scheduled backoff',async()=>{
    const bridge=fixture(),woken=[];
    const first=bridge.queue.waitForFlowCapacity(12000).then(()=>woken.push('first'));
    const second=bridge.queue.waitForFlowCapacity(12000).then(()=>woken.push('second'));
    bridge.queue.signalFlowCapacity();
    await first;
    assert.deepEqual(woken,['first']);
    bridge.queue.signalFlowCapacity();
    await second;
    assert.deepEqual(woken,['first','second']);
});

test('the browser uses the lower of the FrameForge and Flow image limits',async()=>{
    const current=fixture({serverLimit:12}), legacy=fixture();
    await current.scope('project','old-flow',8);
    assert.equal(current.queue.effectiveImageConcurrency(),8);
    await current.scope('project','new-flow',12);
    assert.equal(current.queue.effectiveImageConcurrency(),12);
    await legacy.scope('project','new-flow',12);
    assert.equal(legacy.queue.effectiveImageConcurrency(),8);
});

test('an unreadable saved scene is held by request and a late image replaces its incomplete result',async()=>{
    const bridge=fixture();
    const job={kind:'scenes',id:'target',position:499,scene_revision:1,requestId:'old-request'};
    const state={job,result:{mediaId:'asset'},refs:{},done:[],projectId:'project',flowProject:'flow'};
    const options={state,save(){},uploadSavedFn:bridge.queue.uploadSaved};
    assert.equal(bridge.queue.moveUnreadableSceneResult(state,options.save),true);
    assert.equal(state.job,null);
    let waiting=await bridge.queue.recoverSceneTasks(options);
    assert.equal(waiting[0].position,499);
    assert.equal(waiting[0].filePending,true);
    assert.equal(waiting[0].replaceable,false);
    assert.equal(bridge.uploads.length,0);
    const late={type:'result',requestId:'old-request',result:{mediaId:'asset',base64:'/9j/AA=='}};
    assert.equal(bridge.queue.captureLateSceneResult(state,{...late,requestId:'another'}),false);
    assert.equal(bridge.queue.captureLateSceneResult(state,late),true);
    waiting=await bridge.queue.recoverSceneTasks(options);
    assert.equal(waiting.length,0);
    assert.equal(bridge.uploads[0].fidelity_candidate_id,'old-request');
    assert.equal(bridge.sent.filter(message=>message.type==='generate').length,0);
});

test('a missing Flow file becomes one recoverable replacement after batch status confirms unavailable',async()=>{
    const bridge=fixture();
    const job={kind:'scenes',id:'target',position:499,scene_revision:1,requestId:'old-request',
        submissionPhase:'sent',admissionEnabled:false};
    const state={sceneTasks:{'target:1':{job,result:null,error:null}},refs:{},done:[],projectId:'project',flowProject:'flow'};
    const unresolved=await bridge.queue.recoverSceneTasks({state,save(){},retrieveImageBatchFn:async jobs=>{
        assert.equal(jobs.length,1);
        assert.equal(jobs[0].requestId,'old-request');
        return [{requestId:'old-request',status:'unavailable'}];
    }});
    assert.equal(unresolved.length,1);
    assert.equal(unresolved[0].requestId,'old-request');
    assert.equal(unresolved[0].replaceable,true);
    assert.equal(unresolved[0].filePending,undefined);
    assert.equal(state.sceneTasks['target:1'].job.recoveryStatus,'unavailable');
});

test('the bridge can read an existing image and save it without submitting a generation',async()=>{
    const bridge=fixture();
    const job={kind:'scenes',id:'target',position:499,scene_revision:1,requestId:'request'};
    const state={job,result:{mediaId:'asset'},refs:{},done:[],projectId:'project',flowProject:'flow'};
    bridge.queue.moveUnreadableSceneResult(state,()=>{});
    const fetched=[];
    const unresolved=await bridge.queue.recoverSceneTasks({state,save(){},
      uploadSavedFn:bridge.queue.uploadSaved,
      async retrieveSavedImageFn(task){fetched.push(task.requestId);return {mediaId:'asset',base64:'/9j/AA=='};}
    });
    assert.equal(unresolved.length,0);
    assert.deepEqual(fetched,['request']);
    assert.equal(bridge.uploads[0].fidelity_candidate_id,'request');
    assert.equal(bridge.sent.filter(message=>message.type==='generate').length,0);
});
