import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {readdirSync, readFileSync} from 'node:fs';
import {chromium} from 'playwright-core';

const root=new URL('../',import.meta.url).pathname.replace(/^\/(.:)/,'$1'),python=root+'.venv/Scripts/python.exe';
function fixture(){return new Promise((resolve,reject)=>{
  const child=spawn(python,['tests/ui_fixture_server.py'],{cwd:root,stdio:['ignore','pipe','pipe']});let output='';
  const timeout=setTimeout(()=>{child.kill();reject(Error(output));},20000);
  child.stdout.on('data',data=>{output+=data;const m=output.match(/READY (\S+) (\S+)/);if(m){clearTimeout(timeout);resolve({child,url:m[1],pid:m[2]});}});
  child.stderr.on('data',data=>output+=data);
});}

test('every stored field the page reads is sent to it',()=>{
  const service=readFileSync(root+'imagegen/service.py','utf8');
  const sent=new Set([...service.match(/PAGE_SNAPSHOT_KEYS = \(([^)]*)\)/)[1].matchAll(/'(\w+)'/g)].map(m=>m[1]).concat('profile','pending_analysis'));
  const read=new Set();
  for(const name of readdirSync(root+'imagegen/static').filter(name=>/\.m?js$/.test(name)&&!name.endsWith('.user.js')))
    for(const m of readFileSync(root+'imagegen/static/'+name,'utf8').matchAll(/\bsnapshot\?*\.(\w+)/g))read.add(m[1]);
  assert.ok(read.size>8);
  assert.deepEqual([...read].filter(key=>!sent.has(key)),[]);
});

test('new frames appear while a finished choice keeps the focus, unsaved text is left alone',{timeout:60000},async t=>{
  const f=await fixture();t.after(()=>f.child.kill());
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});t.after(()=>browser.close());
  const page=await browser.newPage();let title='Готовый тестовый проект',client;
  await page.route(f.url+'/api/projects/'+f.pid,async route=>{
    client=route.request().headers()['x-client'];
    const project=await (await route.fetch()).json();await route.fulfill({json:{...project,title}});
  });
  await page.goto(f.url);await page.locator('#project-select').selectOption(f.pid);
  await page.getByRole('heading',{name:title}).waitFor();
  assert.equal(client,'mirage-page');
  const field=page.locator('input[type=number]').first();
  await field.focus();await field.dispatchEvent('change');
  title='Обновлено';await page.getByRole('heading',{name:title,exact:true}).waitFor({timeout:15000});
  await page.locator('.casting-fold > summary').click();
  const text=page.locator('textarea[data-testid^="portrait-prompt-addition-"]').first();
  await text.fill('добавь очки');title='Ещё раз';
  await page.waitForTimeout(13000);
  assert.equal(await text.inputValue(),'добавь очки');
  assert.equal(await page.getByRole('heading',{name:title,exact:true}).count(),0);
  await page.evaluate(()=>document.activeElement.blur());
  await page.getByRole('heading',{name:title,exact:true}).waitFor({timeout:15000});
});
