import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {chromium} from 'playwright-core';
const root=new URL('../',import.meta.url).pathname.replace(/^\/(.:)/,'$1');
const python=root+'/.venv/Scripts/python.exe';
const edge='C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
function fixture(){return new Promise((resolve,reject)=>{
 const child=spawn(python,['tests/ui_fixture_server.py','--confirmed-portrait'],{cwd:root,stdio:['ignore','pipe','pipe']});
 let output='';const timer=setTimeout(()=>{child.kill();reject(Error(output||'fixture timeout'));},15000);
 child.once('error',error=>{clearTimeout(timer);reject(error);});
 child.once('exit',code=>{clearTimeout(timer);reject(Error(output||'fixture exited: '+code));});
 child.stdout.on('data',data=>{output+=data;const m=output.match(/READY (http:\/\/\S+) (\S+)/);if(m){clearTimeout(timer);resolve({child,url:m[1],projectId:m[2]});}});
 child.stderr.on('data',data=>output+=data);
});}
test('FF shows bridge status and dispatches start for selected project', {timeout:30000},async t=>{
 const f=await fixture();t.after(()=>f.child.kill());
 const browser=await chromium.launch({headless:true,executablePath:edge});t.after(()=>browser.close());
 const page=await browser.newPage();await page.goto(f.url);
 await page.getByTestId('backend-flow').click();
 await page.getByTestId('flow-image-model').locator('option').first().waitFor({state:'attached'});
 assert.deepEqual(await page.getByTestId('flow-image-model').locator('option').allTextContents(),['🍌 Nano Banana 2 Lite','🍌 Nano Banana 2','🍌 Nano Banana Pro']);
 assert.doesNotMatch(await page.locator('#controls').innerText(),/до\s*\d+\s*референс|Референсы не отбрасываются/i);
 assert.equal(await page.getByTestId('flow-image-model').inputValue(),'🍌 Nano Banana 2');
 await page.getByTestId('flow-image-model').selectOption('🍌 Nano Banana Pro');
 await page.waitForFunction(() => document.querySelector('#notice')?.textContent.includes('Nano Banana Pro'));
 const settings=await (await fetch(f.url+'/api/settings')).json();
 assert.equal(settings.flow_image_model,'🍌 Nano Banana Pro');
 await page.locator('#project-select').selectOption(f.projectId);
 await page.getByTestId('flow-bridge-check').waitFor();
 await page.locator('#flow-bridge-status').filter({hasText:/не подключён/}).waitFor();
 const sendHeartbeat = async (ackCommandId) => {
  const response=await fetch(f.url+'/api/bridge/v1/heartbeat',{
   method:'POST',
   headers:{'Content-Type':'application/json','X-Client':'google-flow'},
   body:JSON.stringify({
    project_id:f.projectId,flow_project_id:'d72dddb5-c45a-4375-8026-d3e5db47d807',
    adapter_instance_id:'ui-test-adapter',adapter_connected:true,image_concurrency:12,
    status:'Готов',running:false,ack_command_id:ackCommandId
   })
  });
  assert.equal(response.status,200);
  return response.json();
 };
 assert.equal((await sendHeartbeat()).owns_adapter,true);
 const commandResponse=() => page.waitForResponse(response =>
  new URL(response.url()).pathname==='/api/bridge/v1/command' && response.request().method()==='POST'
 );
 const [checkResponse]=await Promise.all([commandResponse(),page.getByTestId('flow-bridge-check').click()]);
 assert.equal(checkResponse.status(),200);
 const check=(await sendHeartbeat()).command;
 assert.equal(check.action,'check');
 assert.equal(check.project_id,f.projectId);
 await sendHeartbeat(check.id);
 await page.waitForFunction(() => document.querySelector('#notice')?.textContent.includes('Мост проверен и подключён'));
 await page.locator('#flow-bridge-status').filter({hasText:/Flow · кадров одновременно 12 · Готов/}).waitFor();
 const [startResponse]=await Promise.all([commandResponse(),page.getByTestId('flow-bridge-start').click()]);
 assert.equal(startResponse.status(),200);
 const status=await (await fetch(f.url+'/api/bridge/v1/status')).json();
 assert.equal(status.pending_command,'start');
 assert.equal(status.project_id,f.projectId);
 assert.equal(await page.getByTestId('flow-bridge-open').count(),1);
});
