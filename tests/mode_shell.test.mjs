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
    'Частые слова (выстрелившие)':'летопись','Шаблоны заголовков':'Кто основал …','Срок жизни':'вечная','_Почему срок':'Интерес не проходит.','Запас тем':'18 — примерно на 4 мес.',
    '_Темы':[{name:'Основание Москвы',videos:2,views:90000}],'_Сравнение':{strong:{'Роликов':12,'Длина, мин':25},weak:{'Роликов':7,'Длина, мин':11},points:['В удачных есть имя'],
      examples:[{'Название':'Слабый ролик','Канал':'Тишина','Просмотры':120,'Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'}]}};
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
    const videos=[['Летопись Рима','выстрелил',7.4],['Быт писцов','не пошёл',.3],['Новый ролик','рано судить',null]].map(([title,verdict,times])=>({'Название':title,'Канал':'История',
      'Итог':verdict,'Раз к обычному':times,'Просмотры':9000,'Дата':'2026-12-29','Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'}));
    return route.fulfill({json:{channels:watched,stale:false,week:watched.length?{videos,shared:[videos.slice(0,2)],quiet:['Тихий'],unknown:[]}:null,
      similar:watched.length?[{'_id':'UC'+'d'.repeat(22),'Канал':'Сосед','Почему':'найден по запросу «Рим»','Подписчики':900,'Ссылка на канал':channelUrl('d')}]:[]}});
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
  assert.deepEqual(await page.locator('.niche-table th').allInnerTexts(),['Вердикт','Ниша (запрос)','Почему','Риски']);
  await page.getByRole('button',{name:/^Все колонки: \d+$/}).click();
  await page.getByRole('button',{name:'Каналов',exact:true}).click();
  assert.equal(await page.locator('th[aria-sort]').innerText(),'Каналов');
  await page.getByRole('button',{name:'Только главные колонки',exact:true}).click();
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
  const settings=page.locator('.niche-settings');
  assert.equal(await settings.evaluate(box=>box.open),false);
  await settings.locator('>summary').click();
  await page.getByLabel('Взлетевший: канал младше, дн.').fill('120');
  await breakouts.first().getByRole('button',{name:'☆ Следить'}).click();
  await breakouts.first().getByRole('button',{name:'★ Слежу'}).waitFor();
  await page.getByRole('button',{name:'Слежу (1)',exact:true}).click();
  await page.getByLabel('Ссылка на канал или на его ролик').waitFor();
  await page.getByRole('link',{name:'История',exact:true}).waitFor();
  const digest=page.getByRole('region',{name:'Сводка за неделю'});
  await digest.getByText('Роликов: 3 · выстрелило: 1 · не пошло: 1').waitFor();
  await digest.getByText('×7,4 к обычному').waitFor();
  await digest.getByText('Без новых роликов: Тихий').waitFor();
  assert.equal(await digest.getByRole('link',{name:'Новый ролик'}).isVisible(),false);
  await digest.getByText('Остальные ролики: 1').click();await digest.getByRole('link',{name:'Новый ролик'}).waitFor();
  await digest.getByRole('button',{name:'Следить: Сосед'}).waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-watch.png'),fullPage:true});
  await page.getByRole('button',{name:'Не следить: История'}).click();
  await page.getByRole('button',{name:'Слежу (0)',exact:true}).waitFor();
  await page.getByRole('button',{name:'Поиск',exact:true}).click();
  await page.getByRole('button',{name:/^У меня есть тема/,pressed:true}).waitFor();
  assert.deepEqual(watchCalls,[['add',{channel:'UC'+'a'.repeat(22)}],['remove',{id:'UC'+'a'.repeat(22)}]]);
  await page.getByRole('button',{name:'Ниши',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).click();
  await page.getByText('Слова хитов — летопись').waitFor();
  await page.getByText('вечная. Интерес не проходит.').waitFor();
  await page.getByText('18 — примерно на 4 мес. при ролике в неделю').waitFor();
  await page.getByText('Чем удачные ролики отличаются от неудачных').click();
  await page.getByRole('link',{name:/Слабый ролик/}).waitFor();await page.getByText('В удачных есть имя').waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-outlook.png'),fullPage:true});
  assert.deepEqual(await page.locator('.niche-micro-card h3').allInnerTexts(),['Быт писцов']);
  await page.getByRole('button',{name:'Взлетевшие каналы (1)',exact:true}).waitFor();
  await page.getByRole('button',{name:'Галерея этой ниши',exact:true}).click();
  const gallery=page.getByRole('dialog',{name:'Галерея — Русская история'});
  await gallery.getByRole('link',{name:/Летопись/}).waitFor();
  await gallery.getByRole('button',{name:'Закрыть',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).dblclick();
  await page.getByRole('button',{name:'Все новички (1)',exact:true,pressed:true}).waitFor();
  await page.getByRole('cell',{name:'История',exact:true}).waitFor();
  await page.getByRole('button',{name:'Прошлые поиски (1)',exact:true}).click();
  await page.getByRole('button',{name:'Повторить',exact:true}).click();
  await page.getByRole('button',{name:'Русская история',exact:true}).waitFor();
  assert.equal(repeated,true);
  assert.equal(await page.getByLabel('Роликов на один запрос').inputValue(),'120');
  await page.getByRole('button',{name:'Искать глубже: как жили писцы'}).first().click();
  await page.locator('.niche-micro-card').first().waitFor();
  assert.deepEqual(submit.keywords,['как жили писцы']);
  await page.route('**/api/niches/suggest',route=>route.fulfill({json:{suggestions:[{query:'как жили писцы',group:'top'},{query:'новая ниша',group:'top'},...Array.from({length:12},(_,n)=>({query:'архитектура города '+n,group:'more'})),{query:'кто построил колизей',group:'near'}]}}));
  await page.getByRole('button',{name:'Подобрать запросы',exact:true}).click();
  const suggestions=page.getByRole('dialog',{name:'Подобрать запросы'});
  await suggestions.getByRole('textbox',{name:'Тема'}).fill('архитектура');
  await suggestions.getByRole('button',{name:'Подобрать',exact:true}).click();
  const hint=suggestions.getByRole('checkbox',{name:'новая ниша'});
  await hint.waitFor();
  assert.equal(await suggestions.getByRole('checkbox',{name:/как жили писцы/}).isDisabled(),true);   // already in the list
  const [box,text]=await hint.evaluate(input=>[input,input.nextElementSibling].map(item=>item.getBoundingClientRect()).map(({left,right})=>({left,right})));
  assert.ok(text.left-box.right>0&&text.left-box.right<20,'the box stands next to its text');
  const addHints=suggestions.getByRole('button',{name:/^Добавить в список ниш/});
  assert.equal(await addHints.isDisabled(),true);
  await suggestions.getByRole('button',{name:'Отметить все'}).nth(1).click();
  await suggestions.getByText(/Отмечено: 12\. За один поиск лучше брать до 10 тем/).waitFor();
  await suggestions.getByRole('button',{name:'Снять все',exact:true}).click();
  await suggestions.getByText('новая ниша',{exact:true}).click();
  for(const [width,height] of [[1366,620],[390,700],[1440,900]]){   // the action stays on the screen without scrolling the window
    await page.setViewportSize({width,height});
    const [button,frame]=[await addHints.boundingBox(),await suggestions.boundingBox()];
    assert.ok(button.y+button.height<=frame.y+frame.height,`${width}x${height}`);
    assert.ok(await suggestions.evaluate(dialog=>dialog.scrollHeight<=dialog.clientHeight+1),`${width}x${height} scrolls`);
  }
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-hints.png')});
  await suggestions.getByRole('button',{name:'Добавить в список ниш: 1',exact:true}).click();
  await suggestions.waitFor({state:'hidden'});
  await page.getByText(/Добавлено запросов: 1\./).waitFor();
  assert.match(await page.getByTestId('niche-keywords').inputValue(),/новая ниша/);
  // Another language: Russian queries are translated first, the choice is sent and kept.
  const tongue=page.getByTestId('niche-language'),list=page.getByTestId('niche-keywords'),kept=await list.inputValue();
  const ukrainian=page.getByLabel('Включать украинские видео');
  for(const box of await page.locator('.niche-settings, .niche-settings details').all())if(!await box.evaluate(item=>item.open))await box.locator('>summary').click();
  assert.equal(await tongue.inputValue(),'ru');
  assert.equal(await ukrainian.isVisible(),true);
  assert.equal(await page.locator('.niche-language-note').isVisible(),false);
  await tongue.selectOption('de');
  assert.equal(await ukrainian.isVisible(),false);
  await page.getByText('Запросы написаны по-русски, а ролики ищем на немецком.').waitFor();
  // The answer to the button is on the screen and leaves with the words it was about.
  const refused=route=>route.fulfill({status:400,json:{error:'Нажмите «Перевести запросы».'}}),answer=page.locator('.niche-form .niche-status');
  await page.route('**/api/niches/search',refused);
  await page.getByTestId('niche-search').click();
  await answer.filter({hasText:'Нажмите'}).waitFor();
  const place=await answer.boundingBox();
  assert.ok(place.y>=0&&place.y+place.height<=page.viewportSize().height,'the error is on the screen');
  await page.unroute('**/api/niches/search',refused);
  let asked;
  await page.route('**/api/niches/translate',route=>{asked=route.request().postDataJSON();return route.fulfill({json:{keywords:['alltag im alten ägypten']}});});
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-lang.png')});
  await page.getByRole('button',{name:'Перевести запросы',exact:true}).click();
  await page.getByText(/Запросы переведены\./).waitFor();
  assert.equal(asked.language,'de');
  assert.equal(await list.inputValue(),'alltag im alten ägypten');
  assert.doesNotMatch(await answer.innerText(),/Нажмите/);
  assert.equal(await page.getByRole('button',{name:'Перевести запросы',exact:true}).isVisible(),false);
  await page.getByTestId('niche-search').click();
  await page.waitForFunction(()=>!document.querySelector('[data-testid=niche-search]').disabled);
  assert.equal(submit.language,'de');
  await tongue.selectOption('ru');
  await list.fill(kept);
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
