import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
import vm from 'node:vm';

const source=readFileSync(new URL('../imagegen/static/frameforge-flow-v1.user.js',import.meta.url),'utf8');
const nextTurn=()=>new Promise(resolve=>setImmediate(resolve));

function fixture({otherOwner=false}={}) {
    const nodes=[], listeners={}, sent=[], storage=new Map(), manifestReads=[], uploads=[];
    const recoveryKey='ff-flow-v1-recovery:flow';
    storage.set(recoveryKey,{pausedByUser:true,args:[['target'],null,true,null,'project']});
    const origin='https://bridge.usercontent.goog';
    const receive=data=>listeners.message({source:peer,origin,data:{channel:'frameforge.bridge.v1',...data}});
    const peer={postMessage(message){
        sent.push(message);
        if(message.type==='ping')queueMicrotask(()=>receive({type:'pong',requestId:message.requestId}));
    }};
    let deferManifest=true, adapterId;
    const context=vm.createContext({
        URL,AbortController,crypto:{randomUUID},setInterval(){},
        setTimeout:(...args)=>setTimeout(...args).unref(),clearTimeout,
        console:{log(){},warn(){},error(){}},
        location:{pathname:'/project/flow'},
        document:{body:{append(){}},createElement(tag){
            const node={tag,style:{},append(){},addEventListener(name,fn){this[name]=fn;}};
            nodes.push(node);return node;
        }},
        window:{addEventListener(name,fn){listeners[name]=fn;}},
        GM_getValue:(key,fallback)=>storage.has(key)?storage.get(key):fallback,
        GM_setValue:(key,value)=>storage.set(key,structuredClone(value)),
        GM_xmlhttpRequest(options){
            const url=new URL(options.url);
            const send=data=>options.onload({status:200,responseText:JSON.stringify(data)});
            if(url.pathname==='/api/projects/current')return send({project_id:'project'});
            if(url.pathname==='/api/bridge/v1/heartbeat'){
                adapterId=JSON.parse(options.data).adapter_instance_id;
                return send({owns_adapter:true});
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
        recovery:()=>storage.get(recoveryKey),
        releaseManifest:()=>{deferManifest=false;}, sent, manifestReads, uploads,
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
