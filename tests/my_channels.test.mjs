import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root=fileURLToPath(new URL('../',import.meta.url));

test('Own channels: setup, sign-in in a profile, numbers and disconnecting',{timeout:180000},async t=>{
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
  const profile={id:'p1',number:'10',name:'Космос DE',group:'Группа А',country:'DE',proxy:false},team=[profile,{id:'p2',number:'11',name:'Карты',group:'Группа А'},{id:'p3',number:'12',name:'Мемы',group:'Группа Б'},{id:'p4',number:'13',name:'Еда',group:'Группа Б'}];
  const days=Array.from({length:56},(_,n)=>({day:new Date(Date.UTC(2026,9,29+n)).toISOString().slice(0,10),views:n<28?50:Math.round(100+n*7+90*Math.sin(n)),estimatedMinutesWatched:200,averageViewPercentage:37.66,subscribersGained:1,subscribersLost:0,impressions:2000,clicks:84}));
  const video=(id,title,views,averageViewPercentage=40)=>({video:id,title,views,averageViewDuration:131,averageViewPercentage,impressions:9000,clicks:id==='bbbbbbbbbbb'?90:400,published:'2026-12-10'});
  const make=(id,place,title,more={})=>({id,place,title,profile,state:'ready',message:'',reach:'ready',subscribers:112,updated_at:'2026-12-25T12:24:00+00:00',
    numbers:{first:days[28].day,last:days[55].day,days,totals:{views:5446,averageViewPercentage:37.66},videos:[video('aaaaaaaaaaa','Самая одинокая планета',1735),video('bbbbbbbbbbb','Что внутри Юпитера',620),
      video('ccccccccccc','Звук на Марсе',300,12),video('ddddddddddd','Почему Луна уходит от нас каждый год и что будет потом',210),video('eeeeeeeeeee','Край Солнечной системы',90)]},...more});
  const channel=make('UC1',1,'Космос по-немецки');
  let state={adspower:false,google:false,mine:[],waiting:[],problems:{},channels:[]};const sent=[];
  await page.route(/\/api\/my-channels/,route=>{
    const request=route.request(),tail=new URL(request.url()).pathname.replace('/api/my-channels','');
    let extra={};
    if(request.method()==='POST'){
      const data=request.postDataJSON();sent.push([tail,data]);
      if(tail==='/adspower'){state={...state,adspower:true};extra={profiles:team};}
      if(tail==='/google')state={...state,google:true};
      if(tail==='/mark')state={...state,mine:data.mine?[...state.mine,...data.profiles]:state.mine.filter(id=>!data.profiles.includes(id))};
      if(tail==='/connect'){state={...state,waiting:['p1']};extra={url:'https://accounts.google.com/x',problem:''};}
      if(tail==='/address')state={...state,waiting:[],channels:[channel]};
      if(tail==='/refresh'&&data.channel==='UC1')state={...state,channels:[...state.channels.slice(1),{...channel,state:'expired',message:'Вход в Google истёк. Нажмите «Войти снова».'}]};
      if(tail==='/remove'){state={...state,channels:[]};extra={taken_back:true};}
    }
    return route.fulfill({json:{...state,...extra}});
  });
  await page.route(/\/api\/niches\/preview\//,route=>route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 9"><rect width="16" height="9" fill="#3b4a63"/><circle cx="8" cy="5" r="3" fill="#c98f5a"/></svg>'}));
  await page.goto(origin+'/?mode=channels');
  await page.getByLabel('Ключ API').fill('ads-key-value');await page.getByRole('button',{name:'Сохранить ключ'}).click();
  await page.getByText('AdsPower подключён').waitFor();
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c1.png'});
  const file=content=>({name:'client.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(content))});
  await page.getByLabel('Файл доступа (JSON)').setInputFiles(file({web:{client_id:'a'}}));
  await page.getByText('Это не тот файл').waitFor();
  await page.getByLabel('Файл доступа (JSON)').setInputFiles(file({installed:{client_id:'id',client_secret:'s'}}));
  const rows=page.locator('.my-profile');
  await rows.nth(3).waitFor();
  assert.equal(await page.getByRole('button',{name:'Подключить канал'}).count(),0);      // nothing is marked, nothing can be opened
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c5.png'});
  await page.getByLabel('Найти профиль').pressSequentially('кар');
  assert.equal(await rows.count(),1);assert.ok(await page.getByLabel('Найти профиль').evaluate(item=>item===document.activeElement));
  await page.getByLabel('Найти профиль').fill('');
  await page.getByLabel('Группа AdsPower').selectOption('Группа А');
  await page.getByRole('button',{name:'Отметить показанные как мои: 2'}).click();
  await page.getByRole('button',{name:'Только мои: 2'}).and(page.locator('[aria-pressed=true]')).waitFor();
  await page.getByLabel('Группа AdsPower').selectOption('');
  assert.equal(await rows.count(),2);                         // the rest of the team is out of sight
  await page.getByLabel('Мой профиль: Карты').click();         // not uncheck(): the row leaves the list at once
  await page.getByRole('button',{name:'Только мои: 1'}).waitFor();assert.equal(await rows.count(),1);
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c6.png'});
  await page.getByRole('button',{name:'Подключить канал'}).click();
  await page.getByText('Профиль открыт. Закончите вход в нём').waitFor();
  assert.equal(sent.at(-1)[1].port,Number(new URL(origin).port));
  await page.getByText('После входа страница не открылась').click();
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c2.png'});
  await page.getByLabel('Скопируйте адрес этой страницы сюда').fill('http://127.0.0.1/x');
  await page.waitForTimeout(3300);                            // the page asks for news meanwhile and must not wipe the address
  assert.equal(await page.getByLabel('Скопируйте адрес этой страницы сюда').inputValue(),'http://127.0.0.1/x');
  await page.getByRole('button',{name:'Готово'}).click();
  await page.getByRole('heading',{name:'Космос по-немецки'}).waitFor();
  const views=days.slice(28).reduce((all,item)=>all+item.views,0),plain=text=>text.replace(/\s/g,' ');
  assert.equal(plain(await page.locator('.my-totals b').first().innerText()),plain(views.toLocaleString('ru-RU')));
  await page.getByText('×5,8 к обычному').waitFor();                                       // 1735 against 300 in the middle of the list
  await page.getByText(/Сделайте ещё ролик/).waitFor();await page.getByText(/«Что внутри Юпитера» показали 9.000 раз, нажали 1%. В среднем по каналу 4,2%/).waitFor();
  await page.locator('.my-area').hover();await page.locator('.my-tip').waitFor();
  await page.getByRole('button',{name:'7 дней'}).click();
  assert.equal(plain(await page.locator('.my-totals b').first().innerText()),plain(days.slice(49).reduce((all,item)=>all+item.views,0).toLocaleString('ru-RU')));
  await page.getByRole('button',{name:'28 дней'}).click();
  await page.getByRole('button',{name:'Подробнее'}).click();
  assert.equal(await page.locator('.my-table tbody tr').count(),5);await page.locator('.my-value').getByText('56 000').waitFor();
  assert.deepEqual((await page.locator('.my-tile h3').allInnerTexts()),['Подписчики','Удержание','Средний просмотр','Время просмотра','CTR обложек','Показы обложек']);
  assert.equal(plain(await page.locator('.my-tile').first().locator('.my-value').innerText()).trim(),'112 +28');
  assert.equal(await page.locator('.my-tile').nth(1).locator('.my-change').innerText(),'как и раньше');
  assert.equal(await page.locator('.my-table a').first().getAttribute('href'),'https://www.youtube.com/watch?v=aaaaaaaaaaa');
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c4.png',fullPage:true});
  await page.getByRole('button',{name:'Все каналы'}).click();
  // A young channel: nothing before, no reports on covers yet.
  const seen=[0,0,0,0,0,0,0,0,0,0,0,0,0,0,0,23,30,12,12,2,7,11,99,44,179,125,143,51],young=days.map((item,n)=>{const views=seen[n-28]??0;return {day:item.day,views,estimatedMinutesWatched:Math.round(views*(1.7+n%3*.3)),averageViewPercentage:views?24+n%4*3:0,subscribersGained:[45,50,52,53,54,55].includes(n)?1:0,subscribersLost:0};});
  state={...state,channels:[make('UC1',1,'Космос по-немецки',{subscribers:8,reach:'waiting',numbers:{...channel.numbers,days:young,videos:channel.numbers.videos.map(({impressions,clicks,...item})=>item)}})]};
  await page.goto(origin+'/?mode=channels');await page.getByRole('button',{name:'Подробнее'}).click();
  assert.equal(plain(await page.locator('.my-tile').first().locator('.my-value').innerText()).trim(),'8 +6');
  await page.locator('.my-tile.wide').getByText(/Отчёты о CTR обложек заказаны/).waitFor();
  assert.equal(await page.locator('.my-tiles').getByText(/было/).count(),0);
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c7.png'});
  await page.setViewportSize({width:390,height:800});assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c8.png',fullPage:true});
  await page.setViewportSize({width:1480,height:900});
  // Several channels: one line for each, the colour belongs to the channel and not to its place in the list.
  const low=days.map((item,n)=>({...item,views:Math.round(item.views*.4+30*Math.cos(n/2)+30)}));
  state={...state,channels:[channel,make('UC2',3,'Карты и страны',{numbers:{...channel.numbers,days:low,videos:[video('fffffffffff','Почему Чили такая длинная',410)]}}),make('UC3',2,'Новый канал',{numbers:null,reach:'off'})]};
  await page.goto(origin+'/?mode=channels');
  await page.locator('.my-row').nth(2).waitFor();
  assert.equal(await page.locator('.my-chart path').count(),2);
  assert.deepEqual(await page.locator('.my-names .my-dot').evaluateAll(items=>items.map(item=>item.style.background)),['rgb(201, 151, 0)','rgb(79, 143, 224)']);
  await page.getByText('Нажмите «Обновить», чтобы загрузить числа.').waitFor();await page.getByRole('link',{name:'YouTube Reporting API'}).first().waitFor();
  await page.locator('.my-area').hover();
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c3.png',fullPage:true});
  await page.setViewportSize({width:390,height:800});
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/c6.png',fullPage:true});
  await page.setViewportSize({width:1360,height:900});
  const before=sent.length;await page.getByRole('button',{name:'Обновить',exact:true}).click();
  await page.getByRole('status').getByText('Не получилось: 1').waitFor();
  assert.deepEqual(sent.slice(before).map(item=>item[1].channel),['UC1','UC2','UC3']);
  await page.getByRole('button',{name:'Войти снова'}).waitFor();await page.getByText('Ниже прежние числа.').waitFor();
  await page.getByRole('button',{name:'Подробнее'}).first().click();
  await page.getByRole('button',{name:'Отключить'}).click();await page.getByText('Канал отключён').waitFor();
  assert.deepEqual(failed,[]);
});
