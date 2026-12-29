import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash, randomUUID, webcrypto } from 'node:crypto';
import vm from 'node:vm';

const source = readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js', import.meta.url), 'utf8');

function loadBridge() {
    const bridge = vm.createContext({
        console: { log() {}, warn() {}, error() {} },
        URLSearchParams, TextEncoder, crypto: { randomUUID, subtle: webcrypto.subtle },
        location: { pathname: '/project/flow_main', origin: 'https://flow.google.com' },
        document: {
            createElement: () => ({ style: {}, append() {}, addEventListener() {} }),
            body: { append() {} }
        },
        window: { addEventListener() {} },
        GM_getValue: (_, fallback) => fallback,
        GM_xmlhttpRequest() {},
        setInterval() {},
    });
    vm.runInContext(source, bridge);
    return bridge.FFBridgeQueue;
}

test('a confirmed caption rejection retries the source scene with a lettering correction',async()=>{
    const bridge=loadBridge();
    const state={projectId:'p',flowProject:'f',done:[],refs:{},flowImageModel:'🍌 Nano Banana 2'};
    const prompts=[];
    const item={scene_id:'s1',position:1,flow_prompt:'A potter beside a clay kiln.',flow_prompt_version:'source-scene-wire/1',references:[]};
    await bridge.processBridgeItem(item,'scenes',{project_id:'p',state,save(){},tell(){},
        api:async()=>({project_id:'p'}),generateImageFn:async job=>{
            prompts.push(job.prompt);
            return {base64:'cG5n',mediaId:'m',mimeType:'image/png'};
        },uploadSavedFn:async local=>{
            if(prompts.length===1)throw Error('В кадре обнаружены субтитры.');
            local.job=null;local.result=null;
        }});
    assert.equal(prompts.length,2);
    assert.ok(prompts[1].includes('remove all captions') && prompts[1].endsWith(item.flow_prompt));
});

for (const pauseDuringBackoff of [false, true]) {
    test(pauseDuringBackoff ? 'pause preserves the busy scene for continuation' : 'confirmed busy retries the scene before continuing', async () => {
        const bridgeModule=loadBridge();
        const state={projectId:'proj_1',flowProject:'flow_main',done:[],refs:{},refAssets:{},flowImageModel:'🍌 Nano Banana 2'};
        const scenes=[738,739].map(position=>({scene_id:'s'+position,position,ready_for_flow:true,
            flow_prompt:'wide shot',references:[],google_queue_enabled:true,current_revision:2}));
        const sent=[], released=[], delays=[], uploaded=[], reserved=new Set();
        let paused=false;
        const api=async(method,url,data)=>{
            if(url.split('?')[0]==='/api/projects/proj_1/prompts')return {scenes};
            if(url==='/api/projects/current')return {project_id:'proj_1'};
            if(url==='/api/bridge/v1/admission'){reserved.add(data.request_id);return {allowed:true};}
            if(url==='/api/bridge/v1/admission/failure'){
                assert.equal(data.code,'FLOW_BUSY');
                assert.ok(reserved.delete(data.request_id),'Only the rejected attempt loses its reservation');
                released.push(data.request_id);return {state:'busy'};
            }
            throw Error('Unexpected API '+url);
        };
        const options={project_id:'proj_1',state,save:()=>{},tell:()=>{},api,isPaused:()=>paused,
            sleepFn:async delay=>{delays.push(delay);paused=pauseDuringBackoff;},
            generateImageFn:async job=>{
                const first=sent.length===0;
                sent.push({id:job.requestId,position:job.position,prompt:job.prompt,model:job.modelDisplayName});
                assert.ok(reserved.has(job.requestId));
                if(first){
                    const error=Error('Adapter busy');
                    error.flow={code:'FLOW_BUSY',remoteReply:true};
                    throw error;
                }
                return {base64:'cG5n',mediaId:'m'+job.position,mimeType:'image/png'};
            },
            uploadSavedFn:async local=>{
                uploaded.push(local.job.position);
                state.done.push('scenes:'+local.job.id);
                local.job=null;local.result=null;
            }};
        await bridgeModule.processBridgeQueue(options);
        assert.deepEqual(released,[sent[0].id]);
        assert.equal(delays.length,1);
        assert.ok(delays[0]>=2000 && delays[0]<2500);
        if(pauseDuringBackoff){
            assert.equal(state.job.retryPending,true);
            assert.equal(state.job.submissionPhase,'prepared');
            assert.equal(sent.length,1);
            assert.deepEqual(uploaded,[]);
            paused=false;
            await bridgeModule.processBridgeQueue(options);
        }
        assert.deepEqual(sent.map(job=>job.position),[738,738,739]);
        assert.equal(new Set(sent.map(job=>job.id)).size,3);
        assert.equal(sent[0].prompt,sent[1].prompt);
        assert.equal(sent[0].model,sent[1].model);
        assert.deepEqual(uploaded,[738,739]);
    });
}

test('saved busy acknowledgement does not require another user action', async () => {
        const bridgeModule=loadBridge();
        const busy={requestId:'declined',sceneId:'s738',code:'FLOW_BUSY',status:'failed_remote',admissionEnabled:true};
        const state={failedScenes:{'scenes:s738':busy},sceneTasks:{}};
        const calls=[];
        await bridgeModule.recoverSceneTasks({state,save:()=>{},api:async(...args)=>calls.push(args)});
        assert.equal(busy.admissionReleased,true);
        assert.equal(calls.length,1);
        assert.equal(calls[0][2].request_id,'declined');
});

test('both pictures of a frame are loaded into Flow side by side and keep their order',async()=>{
    const bridge=loadBridge(),sent=[];let running=0,most=0;
    const state={projectId:'p',flowProject:'flow_main',done:[],refs:{},refAssets:{},flowImageModel:'🍌 Nano Banana 2'};
    const result=await bridge.processBridgeItem({scene_id:'s',position:1,revision:1,flow_prompt:'Scene',flow_prompt_version:'source-scene-wire/1',
        references:[{type:'character',id:'c1',name:'Hero',asset_id:'slow'},{type:'location',id:'l1',name:'Home',asset_id:'fast'}]},'scenes',
        {project_id:'p',state,save(){},tell(){},api:async()=>({project_id:'p'}),
        ensureReferenceMediaIdFn:async ref=>{most=Math.max(most,++running);await new Promise(done=>setTimeout(done,ref.asset_id==='slow'?30:5));running--;return 'm-'+ref.asset_id;},
        generateImageFn:async job=>{sent.push(job);return {base64:'cG5n',mediaId:'image',mimeType:'image/png'};},
        uploadSavedFn:async local=>{local.done.push('scenes:'+local.job.id);local.job=null;local.result=null;}});
    assert.equal(result.status,'succeeded');assert.equal(most,2);
    assert.deepEqual(Array.from(sent[0].referenceImageMediaIds),['m-slow','m-fast']);
});

test('changing previous shots reuse a single sheet of pinned refs',async()=>{
    const bridge=loadBridge();
    const state={projectId:'p',flowProject:'flow_main',done:[],refs:{},refAssets:{},flowImageModel:'🍌 Nano Banana 2'};
    const sent=[], imports=[], previousAssets=[];
    let sheetRequests=0;
    const references=[
        {type:'character',id:'c1',name:'Hero',asset_id:'face'},
        {type:'location',id:'l1',name:'Home',asset_id:'place'},
    ];
    const options={project_id:'p',state,save(){},tell(){},api:async(_method,path)=>{
        if(path==='/api/projects/current')return {project_id:'p'};
        if(path.includes('/continuity-reference/')){
            const id=new URL(path,'http://local').searchParams.get('previous');
            return {status:'ready',reference:{type:'location',name:'Previous',asset_id:id,id}};
        }
        if(path.endsWith('/composite-reference')){
            sheetRequests++;
            return {has_composite:true,count:2,data_url:'data:image/png;base64,cG5n',sha256:'same-sheet'};
        }
        throw Error('Unexpected API '+path);
    },createClientCompositeReferenceFn:async()=>{throw Error('Unexpected full-sheet rebuild');},
    ensureReferenceMediaIdFn:async ref=>{previousAssets.push(ref.asset_id);return 'remote-'+ref.asset_id;},
    generate:async request=>{imports.push(request.source_image_asset_id);return {mediaId:'remote-sheet'};},
    generateImageFn:async job=>{sent.push(job);return {base64:'cG5n',mediaId:'image',mimeType:'image/png'};},
    uploadSavedFn:async local=>{local.done.push('scenes:'+local.job.id);local.job=null;local.result=null;}};
    for(const n of [2,3]){
        const result=await bridge.processBridgeItem({scene_id:'s'+n,position:n,revision:1,references,
            flow_prompt:'Same scene',flow_prompt_version:'source-scene-wire/1',
            continuity_previous:{scene_id:'s'+(n-1),revision:1}},'scenes',options);
        assert.equal(result.status,'succeeded');
    }
    assert.equal(sheetRequests,1);
    assert.deepEqual(imports,['composite_ref:same-sheet']);
    assert.deepEqual(previousAssets,['s1','s2']);
    assert.deepEqual(sent.map(job=>Array.from(job.referenceImageMediaIds)),
        [['remote-sheet','remote-s1'],['remote-sheet','remote-s2']]);
});


test('episode checks the exact prompt and builds a composite from manifest assets',async()=>{
    const bridge=loadBridge();
    const state={projectId:'p',flowProject:'flow_main',done:[],refs:{},refAssets:{},flowImageModel:'🍌 Nano Banana 2'};
    const references=[
        {type:'character',id:'c1',name:'Mara',asset_id:'mara'},
        {type:'location',id:'l1',name:'Harbour',asset_id:'harbour'},
        {type:'prop',id:'p1',name:'Keys',asset_id:'keys'},
    ];
    const prompt='Keep all three brass keys in view. Overhead composition.';
    const scene={scene_id:'s2',position:2,revision:1,references,flow_prompt:prompt,
        flow_prompt_version:'source-scene-wire/1',continuity_contract:{
            reference_asset_ids:references.map(ref=>ref.asset_id),
            prompt_sha256:createHash('sha256').update(prompt).digest('hex'),
        }};
    const calls=[];
    const options={project_id:'p',state,save(){},tell(){},
        api:async(_method,path)=>{
            assert.equal(path,'/api/projects/current');
            return {project_id:'p'};
        },
        createClientCompositeReferenceFn:async(_item,refs)=>{
            calls.push(Array.from(refs,({ref})=>ref.asset_id));
            return {has_composite:true,count:3,data_url:'data:image/png;base64,cG5n',sha256:'episode-sheet'};
        },
        generate:async()=>{calls.push('import');return {mediaId:'checked-sheet'};},
        generateImageFn:async job=>{
            assert.deepEqual(Array.from(job.referenceImageMediaIds),['checked-sheet']);
            assert.ok(job.prompt.endsWith(prompt));
            calls.push('generate');
            return {base64:'cG5n',mediaId:'image',mimeType:'image/png'};
        },
        uploadSavedFn:async local=>{local.job=null;local.result=null;}};
    assert.equal((await bridge.processBridgeItem({...scene,flow_prompt:prompt+' Extra.'},'scenes',options)).status,'episode_blocked');
    const altered=[...references.slice(0,2),{...references[2],asset_id:'other-keys'}];
    assert.equal((await bridge.processBridgeItem({...scene,references:altered},'scenes',options)).status,'episode_blocked');
    assert.deepEqual(calls,[]);
    assert.equal((await bridge.processBridgeItem(scene,'scenes',options)).status,'succeeded');
    assert.deepEqual(calls,[['mara','harbour','keys'],'import','generate']);
});

test('exhausted capacity retries park the frame for continuation',async()=>{
    const bridge=loadBridge();
    const state={done:[],refs:{},flowImageModel:'🍌 Nano Banana 2'};
    const failedScenePositions=new Set();
    let attempts=0;
    const result=await bridge.processBridgeItem({scene_id:'s',position:9,flow_prompt:'wide shot',references:[]},'scenes',{
        project_id:'p',state,save(){},tell(){},parkUnconfirmed:true,failedScenePositions,
        api:async()=>({project_id:'p'}),sleepFn:async()=>{},generateImageFn:async()=>{
            attempts++;
            const error=Error('busy');
            error.flow={code:'FLOW_BUSY',remoteReply:true};
            throw error;
        }});
    assert.equal(result.status,'capacity_deferred');
    assert.equal(attempts,7);
    assert.equal(state.job.retryPending,true);
    assert.ok(failedScenePositions.has(9));
});
