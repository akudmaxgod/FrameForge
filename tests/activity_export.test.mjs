import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {activityState,timeLeft,withoutHidden} from '../imagegen/static/activity.mjs';

const root=fileURLToPath(new URL('../',import.meta.url));

test('time left and results put away',()=>{
  const first={at:0,percent:10};
  assert.deepEqual([[5000,20],[60000,11],[60000,30],[60000,95],[600000,14],[60000,100]].map(([at,percent])=>timeLeft(first,percent,at)),['','','ещё ~4 мин','меньше минуты','ещё ~3 ч 35 мин','']);
  const done={label:'Видео готово',state:'done',export:'e1'},bad={label:'Экспорт прерван',state:'attention',export:'e2'},flow={label:'Не получилось',state:'attention'};
  const view={projects:[{id:'a',tasks:[done]},{id:'b',current:true,attention:true,tasks:[bad]},{id:'c',attention:true,tasks:[bad,flow]},{id:'d',busy:true,tasks:[{state:'work',export:'e1'}]}]};
  assert.deepEqual(activityState(view),{busy:1,attention:2,done:1});
  const left=withoutHidden(view,['e1','e2']);
  assert.deepEqual(left.projects.map(item=>[item.id,item.tasks.length,item.attention]),[['b',0,false],['c',1,true],['d',1,false]]);
});

test('The progress window follows an export to its result',{timeout:180000},async t=>{
  const child=spawn(root+'/.venv/Scripts/python.exe',['tests/montage_fixture_server.py','--tools'],{cwd:root});
  t.after(()=>child.kill());
  const origin=await new Promise((resolve,reject)=>{
    let text='',errors='';
    const timer=setTimeout(()=>reject(Error(errors||'Fixture timed out')),90000);t.after(()=>clearTimeout(timer));
    child.on('error',reject);child.stderr.on('data',data=>errors+=data);
    child.stdout.on('data',data=>{text+=data;const match=text.match(/READY (\S+) /);if(match)resolve(match[1]);});
  });
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1480,height:900}}),failed=[];
  page.on('pageerror',error=>failed.push(error.message));page.on('dialog',dialog=>dialog.accept());
  const stages=['Сцены','Кадры','Озвучка','Монтаж','Видео'].map((label,n)=>({label,state:n<4?'done':'todo',note:''}));
  const project=(id,title,task)=>({id,title,current:false,busy:task.state==='work',attention:task.state==='attention',tasks:[task],stages});
  const run=percent=>({label:'Экспорт видео',state:'work',percent,detail:'Сборка видео и звука',export:'e1'});
  let task=run(10);
  const other=project('p2','Второй ролик',{label:'Экспорт не получился',state:'attention',percent:null,detail:'На диске закончилось место.',export:'e2'});
  await page.route('**/api/activity',route=>route.fulfill({json:{projects:[project('p1','Первый ролик',task),other]}}));
  await page.route(/\/api\/assets\/a1/,route=>route.fulfill({body:'mp4',headers:{'Content-Type':'video/mp4','Content-Disposition':'attachment; filename="video.mp4"'}}));
  page.setDefaultTimeout(10000);await page.clock.install();
  await page.goto(origin);
  const button=page.locator('#projects-button'),panel=page.getByTestId('activity-panel');
  await button.hover();await panel.getByText('10%',{exact:true}).waitFor();
  task=run(30);await page.clock.runFor(60000);
  await panel.getByText(/^ещё ~[34] мин · 30%/).waitFor();
  if(process.env.SHOTS)await panel.screenshot({path:process.env.SHOTS+'/e1.png'});
  task={label:'Видео готово',state:'done',percent:null,detail:'',url:'/api/assets/a1?download=1',at:'2026-12-26T12:00:00+00:00',export:'e1'};await page.clock.runFor(4000);
  await panel.getByText('Видео готово').waitFor();await panel.getByText('На диске закончилось место.').waitFor();
  if(process.env.SHOTS)await panel.screenshot({path:process.env.SHOTS+'/e2.png'});
  await panel.locator('.activity-project').filter({hasText:'Второй ролик'}).getByRole('button',{name:'Убрать'}).click();
  await panel.getByText('Второй ролик').waitFor({state:'detached'});
  assert.ok(await button.evaluate(item=>item.classList.contains('has-result')&&!item.classList.contains('needs-attention')));
  await page.clock.runFor(4000);assert.equal(await panel.getByText('Второй ролик').count(),0);  // it does not come back
  // Last: the fake clock of the browser stops working after a download.
  await page.mouse.move(700,300);await button.hover();
  const [file]=await Promise.all([page.waitForEvent('download'),panel.getByRole('link',{name:'Скачать видео'}).click()]);
  assert.match(file.url(),/assets\/a1\?download=1/);assert.ok(await panel.isVisible());       // neither closed nor moved to the project
  assert.deepEqual(failed,[]);
});
