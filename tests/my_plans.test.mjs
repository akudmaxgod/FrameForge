import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root=fileURLToPath(new URL('../',import.meta.url));

test('Publishing plan: rhythm, countdown, marks, counter and reminders',{timeout:180000},async t=>{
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
  // The real server keeps the plans; two connected channels and their videos are added to its answers.
  const about=(id,place,title)=>({id,place,title,profile:{id:'p'+place,number:String(9+place),name:title},state:'ready',message:'',reach:'',subscribers:1,updated_at:null,numbers:null});
  const channels=[about('UC1',1,'Космос по-немецки'),about('UC2',2,'Карты и страны')],sent=[];
  const video=(text,title,open)=>({video:title,title,at:new Date(text).toISOString(),public:open,short:false});
  const uploads={UC1:[video('2026-12-25T18:00','Самая одинокая планета во Вселенной',false),video('2026-12-23T18:02','Звук на Марсе',true)]};
  await page.route(/\/api\/my-channels/,async route=>{
    const request=route.request(),data=request.method()==='POST'?request.postDataJSON():null,tail=new URL(request.url()).pathname.replace('/api/my-channels','');
    if(tail==='/look')return route.fulfill({json:{adspower:true,google:true,mine:[],waiting:[],problems:{},channels,uploads,plans}});
    if(data)sent.push([tail,data]);
    // The server does not know these two channels: their plans go to it by name.
    const known=channels.find(item=>item.id===data?.channel),reply=await route.fetch(known?{postData:JSON.stringify({...data,channel:'',name:known.title})}:{});
    if(!reply.ok())return route.fulfill({response:reply});
    const answer=await reply.json();
    plans=answer.plans.map(item=>({...item,since:'2026-12-20T00:00',channel:channels.find(other=>other.title===item.name)?.id??''}));
    return route.fulfill({json:{...answer,adspower:true,google:true,channels,uploads,plans}});
  });
  let plans=[];page.setDefaultTimeout(8000);const screen=page.locator('.my-channels');
  await page.clock.install({time:new Date('2026-12-25T16:20:00')});
  await page.addInitScript(()=>{
    window.told=[];
    window.Notification=class{static permission='default';static async requestPermission(){return this.permission='granted';}constructor(title,more){window.told.push([title,more.body]);}close(){}};
  });
  await page.goto(origin+'/?mode=channels');
  await page.getByRole('button',{name:'Выкладки'}).click();
  await page.getByText('Графиков пока нет').waitFor();
  const add=async(who,often,date,time='18:00',more=async()=>{})=>{
    await page.getByRole('button',{name:'Добавить канал'}).click();
    if(who.startsWith('UC'))await screen.getByLabel('Канал',{exact:true}).selectOption(who);
    else{await screen.getByLabel('Канал',{exact:true}).selectOption('');await screen.locator('.my-plan-form').getByLabel('Название канала').fill(who);}
    await screen.getByLabel('Как часто').selectOption(often);await screen.getByLabel('Первая выкладка').fill(date);await screen.getByLabel('Время').fill(time);
    await more();
    await page.getByRole('button',{name:'Сохранить график'}).click();await page.locator('.my-plan-form').waitFor({state:'detached'});
  };
  await add('UC1','2','2026-12-23');
  await add('Очень длинное название канала про лапы','1','2026-12-25','18:30');
  await page.getByRole('button',{name:'Добавить канал'}).click();
  await screen.getByLabel('Канал',{exact:true}).selectOption('');await page.getByRole('button',{name:'Сохранить график'}).click();
  await page.getByText('Впишите название канала.').waitFor();
  await screen.locator('.my-plan-form').getByLabel('Название канала').fill('Труба');await screen.getByLabel('Как часто').selectOption('week');
  await page.getByRole('button',{name:'Сохранить график'}).click();await page.getByText('Отметьте хотя бы один день недели.').waitFor();
  for(const day of ['пн','чт'])await page.locator('.my-weekdays').getByText(day,{exact:true}).click();
  await screen.getByLabel('Первая выкладка').fill('2026-12-21');
  assert.match(await page.locator('.my-plan-form .my-mono').innerText(),/Ближайшие: пн, 28 дек\. · чт, 31 дек\./);
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/p1.png'});
  await page.getByRole('button',{name:'Сохранить график'}).click();await page.locator('.my-plan-form').waitFor({state:'detached'});
  await add('Профессор','own','2026-12-27','12:00',()=>screen.getByLabel('Раз в сколько дней').fill('5'));
  // The most urgent first; what waits on YouTube needs nothing more.
  const row=name=>page.locator('.my-due').filter({has:page.getByRole('heading',{name})}),order=()=>page.locator('.my-due h3').allInnerTexts();
  assert.deepEqual(await order(),['Труба','Космос по-немецки','Очень длинное название канала про лапы','Профессор']);
  await row('Труба').getByText('опоздание 22 ч').waitFor();await row('Труба').getByText('Не выложено').waitFor();
  await row('Космос по-немецки').getByText('Запланирован на YouTube').waitFor();await row('Космос по-немецки').getByText('через 1 ч 40 мин').waitFor();
  assert.equal(await row('Космос по-немецки').getByRole('button',{name:'Выложено'}).count(),0);
  await row('Профессор').getByText('каждые 5 дней').waitFor();
  assert.equal(await page.locator('[data-mode-target=channels] .my-count').innerText(),'2');
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/p2.png',fullPage:true});
  // Reminders: only for what has no video.
  await screen.getByLabel('Напоминать в Windows').click();await page.getByText('Напоминания включены').waitFor();
  await page.clock.runFor(31000);
  assert.deepEqual((await page.evaluate(()=>window.told)).map(item=>item[0]),['Нет ролика: Очень длинное название канала про лапы']);
  // Marks move the list on, a click in the calendar takes them back.
  await row('Труба').getByRole('button',{name:'Пропустить'}).click();await row('Труба').getByText('через 3 дня').waitFor();
  const paws=row('Очень длинное');
  await paws.getByRole('button',{name:'Ролик есть'}).click();await paws.getByText('Ролик готов').waitFor();
  await paws.getByRole('button',{name:'Выложено'}).click();await paws.getByText('Завтра в 18:30').waitFor();
  await page.locator('[data-mode-target=channels] .my-count').waitFor({state:'detached'});
  await page.getByRole('button',{name:/лапы, Сегодня в 18:30: Выложено/}).click();await paws.getByText('Сегодня в 18:30').waitFor();
  assert.ok(await page.getByRole('button',{name:/Космос по-немецки, .*23 дек.*: Выложено/}).isDisabled());
  // The hour comes while the page is open.
  await page.clock.fastForward('02:15:00');await paws.getByText(/опоздание \d+ мин/).waitFor();
  await page.waitForFunction(()=>window.told.length===2);
  assert.equal((await page.evaluate(()=>window.told))[1][0],'Пора выложить: Очень длинное название канала про лапы');
  await row('Космос по-немецки').getByText('через 2 дня').waitFor();
  // Changing and removing.
  await row('Профессор').getByRole('button',{name:'График'}).click();
  assert.equal(await screen.getByLabel('Раз в сколько дней').inputValue(),'5');assert.equal(await screen.locator('.my-plan-form').getByLabel('Название канала').inputValue(),'Профессор');
  await screen.getByLabel('Как часто').selectOption('7');await page.getByRole('button',{name:'Сохранить график'}).click();await row('Профессор').getByText('раз в неделю').waitFor();
  await row('Профессор').getByRole('button',{name:'График'}).click();await page.getByRole('button',{name:'Убрать из плана'}).click();await row('Профессор').waitFor({state:'detached'});
  // The same countdown next to the numbers of the channel.
  await page.getByRole('button',{name:'Статистика'}).click();
  await page.locator('.my-row').filter({hasText:'Космос по-немецки'}).getByText(/Выкладка через 2 дня/).waitFor();
  await page.setViewportSize({width:390,height:800});await page.getByRole('button',{name:'Выкладки'}).click();await paws.waitFor();
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  if(process.env.SHOTS)await page.screenshot({path:process.env.SHOTS+'/p3.png',fullPage:true});
  await page.setViewportSize({width:1480,height:900});await page.reload();await page.getByText('Что и когда выкладывать').waitFor();
  assert.equal(await page.locator('.my-due').count(),3);
  assert.deepEqual(failed,[]);
});
