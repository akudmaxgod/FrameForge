import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import vm from 'node:vm';

const source=readFileSync(new URL('../integrations/flow-v1/HostedApp.tsx',import.meta.url),'utf8');
const component=source.slice(source.indexOf('const CHANNEL'),source.lastIndexOf('  return ('))
  .replace('export default function App()','function App()');
const code=stripTypeScriptTypes(component+'\n}\nApp();');

test('switching the hosted gallery hides old results but a late result completes its original request',async()=>{
 const state=[], replies=[], requests=[];
 const parent={postMessage:m=>replies.push(m)};
 let handler;
 const context={
  crypto, atob, window:{top:parent,parent,addEventListener:(_,fn)=>{handler=fn;},removeEventListener(){}},
  setInterval(){},clearInterval(){},useRef:current=>({current}),useEffect:fn=>fn(),useCallback:fn=>fn,
  useState(initial){const index=state.push(initial)-1;return [initial,update=>{
   state[index]=typeof update==='function'?update(state[index]):update;
  }];},
  Flow:{generate:{image:()=>new Promise(resolve=>requests.push(resolve))}},
 };
 vm.runInNewContext(code,context);
 const send=message=>handler({source:parent,origin:'https://flow.google.com',data:{channel:'frameforge.bridge.v1',...message}});
 const scope=id=>send({type:'project_scope',project_id:id,flow_project_id:'flow'});
 const job=(id,project)=>send({type:'generate',kind:'scenes',requestId:id,project_id:project,flow_project_id:'flow'});
 const complete=(i,mediaId)=>requests[i]({mediaId,base64:'iVBORw0KGgo=',mimeType:'image/png'});
 await scope('a');
 const first=job('first','a');
 complete(0,'photo-a');
 await first;
 assert.equal(state[3][0].mediaId,'photo-a');
 const late=job('late','a');
 await scope('b');
 assert.equal(state[3].length,0);
 complete(1,'late-photo-a');
 await late;
 assert.equal(state[3].length,0);
 assert.ok(replies.some(m=>m.type==='result'&&m.requestId==='late'&&m.result?.mediaId==='late-photo-a'));
 const current=job('next','b');
 complete(2,'photo-b');
 await current;
 await scope('b');
 assert.equal(state[3].length,1);
 assert.equal(state[3][0].mediaId,'photo-b');
 assert.ok(replies.some(m=>m.type==='ready'&&m.imageConcurrency===12));
 const batch=Array.from({length:12},(_,i)=>job('parallel-'+i,'b'));
 await job('thirteenth','b');
 assert.equal(requests.length,15);
 assert.ok(replies.some(m=>m.requestId==='thirteenth'&&m.code==='FLOW_BUSY'));
 for(let i=0;i<12;i++)complete(i+3,'photo-'+i);
 await Promise.all(batch);
});
