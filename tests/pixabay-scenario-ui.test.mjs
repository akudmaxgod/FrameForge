import test from 'node:test';
import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';

test('Pixabay scenario button launches bounded plan and renders durable job results', {timeout:30000}, async t=>{
 const browser=await chromium.launch({headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 t.after(()=>browser.close());
 const page=await browser.newPage();
 await page.route('**/app.js?*',r=>r.fulfill({contentType:'text/javascript',body:''}));
 await page.goto('http://127.0.0.1:8765');
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.evaluate(async()=>{
  const {openMaterialSearchModal}=await import('/static/material-search.mjs?v=pixabay-test');
  window.testCalls=[];
  const req={id:'r1',quote:'Глаз и зрение',enabled:true,origin_clip_ids:['c1'],effective_queries:['eye']};
  const plan={plan_id:'plan1',requirements:[req],total_queries:1,segments_count:1};
  const api=async(path,body)=>{
   window.testCalls.push({path,body});
   if(path.endsWith('/providers'))return {providers:[]};
   if(path.endsWith('/pixabay-latest'))return {job:null,plan:null};
   if(path.endsWith('/plans'))return plan;
   if(path.endsWith('/jobs'))return {id:'job1',state:'queued'};
   if(path.endsWith('/jobs/job1'))return {id:'job1',state:'completed',progress:1};
   if(path.endsWith('/candidates'))return {candidates:[{id:'cand1',requirement_id:'r1',semantic_status:'needs_review',candidate:{title:'Human eye',description:'eye',provider:'pixabay',media_type:'photo'}}]};
   throw Error(path);
  };
  await openMaterialSearchModal({projectId:'project1',api,notice:(text)=>{window.testNotice=text}});
 });
 await page.getByRole('button',{name:'📋 По сценарию',exact:true}).click();
 await page.getByRole('button',{name:'✨ Подобрать вставки Pixabay по сценарию',exact:true}).click();
 await page.getByText('Human eye',{exact:true}).waitFor();
 const calls=await page.evaluate(()=>window.testCalls);
 const planCall=calls.find(c=>c.path.endsWith('/plans'));
 assert.equal(planCall.body.options.pixabay_scenario,true);
 assert.equal(planCall.body.options.pixabay_media_type,'both');
 assert.ok(calls.some(c=>c.path.endsWith('/jobs/job1')));
 assert.equal(await page.getByRole('button',{name:'✓ Применить к сцене',exact:true}).count(),1);
 assert.deepEqual(errors,[]);
});

test('Find materials opens Pixabay and imports both photos and videos to the timeline', {timeout:30000}, async t=>{
 const browser=await chromium.launch({headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 t.after(()=>browser.close());
 const page=await browser.newPage();
 await page.route('**/app.js?*',r=>r.fulfill({contentType:'text/javascript',body:''}));
 await page.goto('http://127.0.0.1:8765');
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.evaluate(async()=>{
  const {mountMaterialSearchButton}=await import('/static/material-search.mjs?v=pixabay-direct-test');
  window.stockCalls=[];
  window.added=[];
  const toolbar=document.createElement('div');
  document.body.append(toolbar);
  mountMaterialSearchButton(toolbar,{
   projectId:'fixture',
   notice:(text,isError)=>{if(isError)throw Error(text)},
   onManualAdd:item=>window.added.push(item),
   api:async(path,body)=>{
    window.stockCalls.push({path,body});
    if(path.endsWith('/providers'))return {providers:[]};
    if(path.endsWith('/search')){
     const type=body.media_type;
     return {ok:true,total_hits:1,items:[{
      external_id:'123',media_type:type,title:type==='photo'?'Стоковое фото':'Стоковое видео',
      width:1920,height:1080,author:'Автор',page_url:'https://pixabay.com/'
     }]};
    }
    if(path.endsWith('/import'))return {ok:true,item:{id:body.media_type}};
    if(path.endsWith('/auto'))return body?{plan:{options:{auto_scenario:true,review_candidates:true}},job:{id:'test',state:'running'}}:{job:null,plan:null};
    if(path.endsWith('/jobs/test'))return {state:'completed'};
    if(path.endsWith('/candidates'))return {candidates:[]};
    throw Error(path);
   }
  });
 });
 const query=page.getByRole('searchbox',{name:'Запрос Pixabay'});
 await page.getByRole('button',{name:'🔍 Найти материалы'}).click();
 await page.getByRole('button',{name:'Pixabay',exact:true}).click();
 await query.fill('waterfall');
 await query.press('Enter');
 await page.getByText('Стоковое фото',{exact:true}).waitFor();
 await page.getByRole('button',{name:'+ В медиатеку',exact:true}).click();
 await page.getByRole('button',{name:'✓ В медиатеке',exact:true}).waitFor();
 await page.getByRole('button',{name:'+ На таймлайн',exact:true}).click();
 await query.waitFor({state:'detached'});

 await page.getByRole('button',{name:'🔍 Найти материалы'}).click();
 await page.getByRole('button',{name:'Pixabay',exact:true}).click();
 await query.fill('waterfall');
 await page.getByRole('combobox',{name:'Тип материала Pixabay'}).selectOption('video');
 await page.getByText('Стоковое видео',{exact:true}).waitFor();
 await page.getByRole('button',{name:'+ На таймлайн',exact:true}).click();
 await query.waitFor({state:'detached'});

 const {stockCalls,added}=await page.evaluate(()=>({stockCalls,added}));
 assert.deepEqual(stockCalls.filter(c=>c.path.endsWith('/search')).map(c=>c.body.media_type),['photo','video']);
 assert.deepEqual(stockCalls.filter(c=>c.path.endsWith('/import')).map(c=>c.body.media_type),['photo','video']);
 assert.deepEqual(added,[{id:'photo'},{id:'video'}]);
 assert.ok(stockCalls.some(c=>c.path.endsWith('/auto')&&c.body?.review_candidates));
 assert.deepEqual(errors,[]);
});

test('Find materials presents candidates before adding an explicitly selected variant', {timeout:30000}, async t=>{
 const browser=await chromium.launch({headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 t.after(()=>browser.close());
 const page=await browser.newPage();
 await page.route('**/app.js?*',r=>r.fulfill({contentType:'text/javascript',body:''}));
 await page.goto('http://127.0.0.1:8765');
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await page.evaluate(async()=>{
  const {mountMaterialSearchButton}=await import('/static/material-search.mjs?v=auto-placement-ui-test');
  window.events=[];
  let revision=3;
  const toolbar=document.createElement('div');
  document.body.append(toolbar);
  const plan={options:{auto_scenario:true,review_candidates:true,voice_segments:['seg_1','seg_2']},requirements:[
   {id:'r1',segment_key:'seg_1',start_ms:1000,end_ms:5000,quote:'Первая фраза'},
   {id:'r2',segment_key:'seg_2',start_ms:6000,end_ms:10000,quote:'Вторая фраза'}
  ]};
  const job={id:'job',state:'completed',stage:'ready_for_review',current_step:'Найдено два варианта'};
  mountMaterialSearchButton(toolbar,{
   projectId:'fixture',
   getSelectedClip:()=>({expected_revision:revision}),
   prepareTimeline:async()=>{window.events.push({path:'fit'});revision=4;},
   onDocumentChanged:(_doc,rev)=>{revision=rev;window.events.push({path:'edit accepted',body:rev});},
   notice:(_text,isError)=>{if(isError)throw Error(_text)},
   api:async(path,body)=>{
    window.events.push({path,body});
    if(path.endsWith('/providers'))return {providers:[]};
    if(path.endsWith('/auto'))return body?{plan,job}:{job:null,plan:null};
    if(path.endsWith('/jobs/job'))return job;
    if(path.endsWith('/candidates'))return {candidates:[
      {id:'archive',requirement_id:'r1',rank_score:.9,candidate:{provider:'commons',title:'Архив'}},
      {id:'spare',requirement_id:'r1',rank_score:.5,candidate:{provider:'pixabay',title:'Запасной кадр'}},
      {id:'rejected',requirement_id:'r2',semantic_status:'rejected',reasons:['Проверка оригинала: другой объект'],
       candidate:{provider:'pixabay',media_type:'video',title:'Стоковый футаж'}}
    ]};
    if(path.endsWith('/spare/apply'))return {document:{},revision:5};
    if(path.endsWith('/edit'))return {document:{},revision:revision===4?5:6};
    throw Error(path);
   }
  });
 });
 await page.getByRole('button',{name:'🔍 Найти материалы'}).click();
 await page.getByText('Стоковый футаж',{exact:true}).waitFor();
 await page.getByText('Архив',{exact:true}).waitFor();
 const before=await page.evaluate(()=>window.events);
 assert.ok(before.findIndex(e=>e.path==='fit')<before.findIndex(e=>e.path.endsWith('/auto')&&e.body?.review_candidates));
 assert.equal(before.some(e=>e.path.endsWith('/apply')),false);
 // The best frame of each place is pre-selected; a place whose only frame failed the check is not.
 assert.equal(await page.getByRole('checkbox',{name:/Ставить Архив/}).isChecked(),true);
 assert.equal(await page.getByRole('checkbox',{name:/Ставить Стоковый футаж/}).isChecked(),false);
 // One click on a spare replaces the chosen frame of that place.
 await page.getByRole('button',{name:/Заменить на Запасной кадр/}).click();
 await page.getByRole('checkbox',{name:/Ставить Запасной кадр/}).waitFor();
 await page.getByRole('button',{name:'Поставить 1 вставку',exact:true}).click();
 await page.waitForFunction(()=>window.events.some(e=>e.path==='edit accepted'&&e.body===5));
 const events=await page.evaluate(()=>window.events);
 assert.deepEqual(events.find(e=>e.path.endsWith('/spare/apply')).body,
  {cover_animated:true,user_confirmed:true,expected_revision:4});
 assert.equal(events.some(e=>e.path.endsWith('/archive/apply')||e.path.endsWith('/rejected/apply')),false);
 assert.deepEqual(errors,[]);
});
