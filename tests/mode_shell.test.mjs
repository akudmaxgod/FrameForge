import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root=fileURLToPath(new URL('../',import.meta.url));

test('Mirage keeps the story workspace, lazily loads niches and supports URL navigation', {timeout:60000}, async t=>{
  const child=spawn(root+'/.venv/Scripts/python.exe',['tests/montage_fixture_server.py','--tools'],{cwd:root});
  t.after(()=>child.kill());
  const origin=await new Promise((resolve,reject)=>{
    let stdout='',stderr='';
    const timer=setTimeout(()=>reject(Error(stderr||'Fixture timed out')),16000);
    t.after(()=>clearTimeout(timer));
    child.on('error',reject);
    child.stderr.on('data',data=>stderr+=data);
    child.stdout.on('data',data=>{
      stdout+=data;
      const match=stdout.match(/READY (\S+) /);
      if(match){clearTimeout(timer);resolve(match[1]);}
    });
  });
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  page.setDefaultTimeout(8000);
  const errors=[];
  let loads=0;
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{if(new URL(request.url()).pathname==='/niche-finder.mjs')loads++;});
  await page.route('**/api/updates/**',route=>route.fulfill({json:{mode:'developer'}}));
  await page.goto(origin);
  const stories=page.locator('[data-mode-target=stories]');
  const niches=page.locator('[data-mode-target=niches]');
  const toggle=page.locator('[data-rail-toggle]');
  await stories.waitFor();
  assert.equal(loads,0);
  await page.evaluate(()=>{document.querySelector('#main').dataset.draftProbe='story-work';});
  await niches.click();
  await page.waitForURL('**/?mode=niches');
  await page.getByRole('heading',{name:'Поиск ниш'}).waitFor();
  await page.getByText(/Без ключа доступны/).waitFor();
  assert.equal(loads,1);
  const stamp=new Date().toISOString();
  const row={'Ниша (запрос)':'Русская история','Каналов':3,'Вердикт':'БРАТЬ',
    'Частые слова (выстрелившие)':'летопись','Шаблоны заголовков':'Кто основал …'};
  const second={'Ниша (запрос)':'Космос','Каналов':1,'Вердикт':'нет'};
  const channels=[{'Канал':'История','Ниши':'Русская история','Возраст, дн.':50},
    {'Канал':'Звёзды','Ниши':'Космос','Возраст, дн.':60}];
  const hits=[{'Ниша':'Русская история','Канал':'История','Название':'Летопись','Дата':stamp,
    'Просмотры':1600,'Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'}];
  const proof={'Название':'Как жили писцы','Канал':'Архив','Просмотры':42000,'Подписчики канала':900,'Возраст, дн.':40,
    'Дата':'2026-12-01','Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'};
  const micro=['Русская история','Космос'].map((near,index)=>({'Микрониша':['Быт писцов','Жизнь на орбите'][index],'Вердикт':'смотреть',
    'Почему':'Новички набирают.','Риски':'мало каналов','Новички с хитом':'3 из 9','Хитов новичков за 30 дней':4,'Первый хит на ролике №':2,
    'Чем цепляет':'Детали быта','Запрос для поиска':'как жили писцы','Идеи роликов':'Один\nДва','_Рядом':[near],'_Доказательства':[proof]}));
  const channelUrl=letter=>'https://www.youtube.com/channel/UC'+letter.repeat(22);
  const rising=[{...channels[0],'Тип':'взлетел','Почему взлетел':'роликов от 10 тыс. просмотров: 8 за 19 дн.','Сейчас':'растёт',
      'Просм./день с запуска':14690,'Подписчики':750,'Просм. на подписчика':92.6,'Подписчиков в день':12,'Рост за, дн.':3,
      'Ссылка на канал':channelUrl('a'),'_Хиты':[proof]},
    {...channels[1],'Тип':'ожил','Хитов по теме':0,'Возраст, дн.':2000,'Почему взлетел':'старый канал','Ссылка на канал':channelUrl('b'),'_Хиты':[]},
    {'Канал':'Чуть старше','Ниши':'Космос','Возраст, дн.':200,'Тип':'взлетел','Почему взлетел':'хиты','Ссылка на канал':channelUrl('c')}];
  let watched=[];
  const watchCalls=[];
  await page.route(/\/api\/niches\/watch/,route=>{
    const action=new URL(route.request().url()).pathname.split('/')[4];
    if(action)watchCalls.push([action,route.request().postDataJSON()]);
    if(action==='add')watched=[{'Канал':'История','_id':'UC'+'a'.repeat(22),'Подписчиков в день':12,'Ссылка на канал':channelUrl('a'),'Сейчас':'растёт'}];
    if(action==='remove')watched=[];
    return route.fulfill({json:{channels:watched,stale:false}});
  });
  const completed={id:'fixture',state:'done',progress:100,created_at:stamp,keywords:['Русская история','Космос'],
    options:{period:'week',per_query:120},results:{'Ниши':[row,second],'Микрониши':micro,'Все каналы':channels,
      'Свежие растущие':rising,'Выстрелившие видео':hits}};
  let repeated=false;
  await page.route('**/api/niches/jobs/fixture/repeat',route=>{
    repeated=true;return route.fulfill({json:{job_id:'fixture'}});
  });
  await page.route('**/api/niches/preview/*',route=>route.fulfill({status:404,body:''}));
  await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:[completed]}}));
  let submit;
  await page.route('**/api/niches/search',route=>{
    submit=route.request().postDataJSON();
    return route.fulfill({json:{job_id:'fixture'}});
  });
  await page.route('**/api/niches/jobs/fixture',route=>route.fulfill({json:completed}));
  await page.getByTestId('niche-keywords').fill('Русская история');
  await page.getByTestId('niche-search').click();
  await page.getByRole('button',{name:'Русская история',exact:true}).waitFor();
  assert.deepEqual(submit.keywords,['Русская история']);
  await page.getByRole('button',{name:'Каналов',exact:true}).click();
  assert.equal(await page.locator('th[aria-sort]').innerText(),'Каналов');
  const nicheRows=page.locator('tr[data-verdict]');
  assert.equal(await nicheRows.count(),2);
  const colors=await nicheRows.evaluateAll(rows=>Object.fromEntries(rows.map(row=>[row.dataset.verdict,getComputedStyle(row).backgroundColor])));
  assert.equal(colors['БРАТЬ'],'rgb(32, 55, 43)');
  assert.equal(colors['нет'],'rgb(58, 36, 39)');
  await page.getByRole('button',{name:'Взлетевшие каналы (2)',exact:true}).waitFor();
  assert.equal(await page.locator('.niche-micro-card').count(),2);
  const card=page.locator('.niche-micro-card').first();
  await card.getByText('Первый хит обычно на ролике № 2').waitFor();
  assert.equal(await card.getByRole('link',{name:/Как жили писцы/}).getAttribute('href'),'https://www.youtube.com/watch?v=abcdefghijk');
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT,fullPage:true});
  await page.getByRole('button',{name:'Взлетевшие каналы (2)',exact:true}).click();
  const breakouts=page.locator('.niche-micro-card[data-kind]');
  assert.deepEqual(await breakouts.locator('h3').allInnerTexts(),['История','Звёзды']);
  await breakouts.first().getByText(/14\s690 просмотров в день с запуска · 750 подписчиков/).waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-channels.png'),fullPage:true});
  await breakouts.nth(1).getByText(/к вашему запросу он не засчитан/).waitFor();
  await page.getByText('Ещё взлетевших старше 120 дн.: 1').waitFor();
  await page.getByRole('button',{name:'Показать и их',exact:true}).click();
  await page.getByRole('button',{name:'Взлетевшие каналы (3)',exact:true}).waitFor();
  await page.getByLabel('Взлетевший: канал младше, дн.').fill('120');
  await breakouts.first().getByRole('button',{name:'Следить за каналом'}).click();
  await breakouts.first().getByRole('button',{name:'Уже слежу'}).waitFor();
  await page.getByRole('button',{name:'Слежу (1)',exact:true}).click();
  await page.getByLabel('Ссылка на канал или на его ролик').waitFor();
  await page.getByRole('link',{name:'История',exact:true}).waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-watch.png'),fullPage:true});
  await page.getByRole('button',{name:'Не следить за каналом История'}).click();
  await page.getByRole('button',{name:'Слежу (0)',exact:true}).waitFor();
  assert.deepEqual(watchCalls,[['add',{channel:'UC'+'a'.repeat(22)}],['remove',{id:'UC'+'a'.repeat(22)}]]);
  await page.getByRole('button',{name:'Ниши',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).click();
  await page.getByText('Слова хитов — летопись').waitFor();
  assert.deepEqual(await page.locator('.niche-micro-card h3').allInnerTexts(),['Быт писцов']);
  await page.getByRole('button',{name:'Взлетевшие каналы (1)',exact:true}).waitFor();
  await page.getByRole('button',{name:'Галерея этой ниши',exact:true}).click();
  const gallery=page.getByRole('dialog',{name:'Галерея — Русская история'});
  await gallery.getByRole('link',{name:/Летопись/}).waitFor();
  await gallery.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).dblclick();
  await page.getByRole('button',{name:'Все новички (1)',exact:true,pressed:true}).waitFor();
  await page.getByRole('cell',{name:'История',exact:true}).waitFor();
  await page.getByRole('button',{name:'История (1)',exact:true}).click();
  await page.getByRole('button',{name:'Повторить',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).waitFor();
  assert.equal(repeated,true);
  assert.equal(await page.getByLabel('Роликов на один запрос').inputValue(),'120');
  await page.getByRole('button',{name:'Искать глубже: как жили писцы'}).first().click();
  await page.locator('.niche-micro-card').first().waitFor();
  assert.deepEqual(submit.keywords,['как жили писцы']);
  await page.route('**/api/niches/suggest',route=>route.fulfill({json:{total:1,suggestions:[{query:'новая ниша',weight:9}]}}));
  await page.getByRole('button',{name:'Подобрать запросы',exact:true}).click();
  const suggestions=page.getByRole('dialog',{name:'Подобрать запросы'});
  await suggestions.getByRole('textbox',{name:'Тема'}).fill('архитектура');
  await suggestions.getByRole('button',{name:'Подобрать',exact:true}).click();
  await suggestions.getByRole('checkbox',{name:'новая ниша (9)'}).waitFor();
  await suggestions.getByRole('button',{name:'Выбрать все',exact:true}).click();
  await suggestions.getByRole('button',{name:'Добавить выбранные в ниши'}).click();
  await suggestions.getByRole('button',{name:'Закрыть',exact:true}).click();
  assert.match(await page.getByTestId('niche-keywords').inputValue(),/новая ниша/);
  await page.goBack();
  await stories.waitFor();
  assert.equal(await page.locator('#main').getAttribute('data-draft-probe'),'story-work');
  assert.equal(new URL(page.url()).searchParams.has('mode'),false);
  await niches.click();
  await page.getByTestId('niche-keywords').waitFor();
  assert.equal(loads,1);
  assert.match(await page.getByTestId('niche-keywords').inputValue(),/новая ниша/);
  await toggle.click();
  await page.reload();
  await page.getByRole('heading',{name:'Поиск ниш'}).waitFor();
  assert.equal(await toggle.getAttribute('aria-expanded'),'false');
  await page.setViewportSize({width:390,height:844});
  const picker=page.getByRole('combobox',{name:'Выбрать рабочий режим'});
  await picker.selectOption('stories');
  await page.waitForURL(origin+'/');
  await picker.selectOption('niches');
  await page.getByRole('heading',{name:'Поиск ниш'}).waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.route('**/api/niches/settings',route=>route.fulfill({status:404,body:'Old server'}));
  await page.reload();
  await page.getByText(/Перезапустите программу/).waitFor();
  await page.goto(origin+'/?mode=toString');
  await page.locator('[data-mode-target=stories][aria-current=page]').waitFor();
  assert.deepEqual(errors,[]);
});
