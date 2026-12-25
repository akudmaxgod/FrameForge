import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root=fileURLToPath(new URL('../',import.meta.url));

test('The catalogue shows cards, filters them and keeps the picked channels', {timeout:90000}, async t=>{
  const child=spawn(root+'/.venv/Scripts/python.exe',['tests/montage_fixture_server.py'],{cwd:root});
  t.after(()=>child.kill());
  const origin=await new Promise((resolve,reject)=>{
    let stdout='',stderr='';
    const timer=setTimeout(()=>reject(Error(stderr||'Fixture timed out')),20000);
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
  const errors=[],calls=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/api/updates/**',route=>route.fulfill({json:{mode:'developer'}}));
  await page.route('**/api/niches/preview/*',route=>route.fulfill({contentType:'image/svg+xml',
    body:'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="360"><rect width="480" height="360"/><rect y="45" width="480" height="270" fill="#486"/></svg>'}));
  const stamp=new Date().toISOString();
  const channel=(n,more={})=>{
    const id='UC'+String(n).padStart(22,'x');
    return {_id:id,'Канал':'Канал '+n,'Тип':'взлетел','Почему взлетел':'роликов от 10 тыс. просмотров: 5 из 9','Сейчас':'растёт',
      'Подписчики':1000*n,'Просмотров всего':100000*n,'Возраст, дн.':10*n,'Видео на канале':12,'Медиана посл. видео':5000,'_Запросы':['рим'],
      'Ссылка на канал':'https://www.youtube.com/channel/'+id,'_Хиты':[{'Название':'Хит '+n,'Просмотры':90000,'Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'}],
      '_Язык':'ru','_Формат':'','_Тема':'','_О канале':'','_Обложки':null,'_Стабильно':true,'_Найден':stamp,'_Обновлено':stamp,...more};
  };
  const described={'_Формат':'сравнения','_Тема':'история','_О канале':'Сравнивает города и армии','_Обложки':{presenter:false,ai:true}};
  let list=Array.from({length:30},(_,n)=>channel(n+1,n<4?described:{})),waiting=26,empty=true;
  list[29]={...list[29],'Канал':'Der Kanal','_Язык':'de','_Стабильно':false};
  const reply=()=>({channels:empty?[]:list,waiting:empty?0:waiting,portion:60,ai:{labels:true,covers:true}});
  await page.route(/\/api\/niches\/channels/,route=>{
    if(route.request().url().endsWith('/describe')){
      waiting=0;list=list.map(row=>row['_Формат']?row:{...row,'_Формат':'другое','_Тема':'другое','_Обложки':{presenter:true,ai:false}});
      return route.fulfill({json:{...reply(),message:'Описания дополнены.'}});
    }
    return route.fulfill({json:reply()});
  });
  let picked=[];
  await page.route(/\/api\/niches\/watch/,route=>{
    const action=new URL(route.request().url()).pathname.split('/')[4],data=action&&route.request().postDataJSON();
    if(action)calls.push([action,data]);
    if(action==='add')picked=[{...list.find(row=>row._id===data.channel)}];
    if(action==='remove')picked=[];
    return route.fulfill({json:{channels:picked,stale:false}});
  });
  const open=async()=>{await page.goto(origin+'/?mode=niches');await page.getByRole('heading',{name:'Поиск ниш'}).waitFor();};

  // An empty catalogue says where its channels come from and leads there.
  await open();
  await page.getByRole('button',{name:'Каналы (0)',exact:true}).click();
  await page.getByText(/Каталог пока пуст/).waitFor();
  assert.equal(await page.getByTestId('niche-search').isVisible(),false);
  await page.getByRole('button',{name:'Перейти к поиску',exact:true}).click();
  assert.equal(await page.getByTestId('niche-search').isVisible(),true);

  empty=false;await open();
  await page.getByRole('button',{name:'Каналы (30)',exact:true}).click();
  const cards=page.locator('.channel-card'),names=()=>cards.locator('h3').allInnerTexts(),total=page.locator('.channels-total');
  assert.equal(await cards.count(),24);
  const frame=await page.locator('.channel-cover').first().boundingBox();
  assert.ok(Math.abs(frame.width/frame.height-16/9)<.02,'the black stripes of YouTube are cut off');
  assert.equal((await names())[0],'Der Kanal');       // the most viewed one goes first
  await page.getByRole('button',{name:'Показать ещё: 6',exact:true}).click();
  assert.equal(await cards.count(),30);
  assert.equal(await cards.last().getByText('Сравнивает города и армии').isVisible(),true);
  assert.equal(await cards.last().getByRole('link',{name:'Лучший ролик: Хит 1'}).getAttribute('href'),'https://www.youtube.com/watch?v=abcdefghijk');
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-catalog.png')});

  // Every choice shows how many channels it leaves together with the other filters.
  await page.getByLabel('Подписчиков',{exact:true}).selectOption('10000');
  assert.equal(await total.innerText(),'Подходит 10 из 30');
  assert.ok((await page.getByLabel('Формат',{exact:true}).locator('option').allInnerTexts()).includes('сравнения (4)'));
  await page.getByLabel('Формат',{exact:true}).selectOption('сравнения');
  await page.getByLabel('Возраст канала').selectOption('30');
  assert.deepEqual(await names(),['Канал 3','Канал 2','Канал 1']);
  await page.getByLabel('Порядок',{exact:true}).selectOption('young');
  assert.deepEqual(await names(),['Канал 1','Канал 2','Канал 3']);
  await page.getByLabel('Язык',{exact:true}).selectOption('de');
  await page.getByText(/Под эти условия не подошёл ни один канал/).waitFor();

  // Filters and the order survive a restart of the page.
  await open();
  await page.getByRole('button',{name:'Каналы (30)',exact:true}).click();
  await page.getByText(/не подошёл ни один канал/).waitFor();
  assert.equal(await page.getByLabel('Язык',{exact:true}).inputValue(),'de');
  await page.getByRole('button',{name:'Сбросить фильтры',exact:true}).click();
  assert.equal(await total.innerText(),'Каналов: 30');
  assert.equal((await names())[0],'Канал 1');
  await page.getByLabel('Найти в каталоге').fill('армии рим');
  assert.equal(await total.innerText(),'Подходит 4 из 30');
  await page.getByLabel('Найти в каталоге').fill('');
  await page.getByLabel('Успех',{exact:true}).selectOption('no');
  assert.deepEqual(await names(),['Der Kanal']);
  await page.getByLabel('Успех',{exact:true}).selectOption('');

  // The star works in place: the picture is not loaded again and the focus stays.
  const image=await cards.first().locator('img').elementHandle();
  await page.getByRole('button',{name:'Следить: Канал 1',exact:true}).click();
  const star=page.getByRole('button',{name:'Не следить: Канал 1',exact:true});
  await star.waitFor();
  assert.equal(await image.evaluate(item=>item.isConnected),true);
  assert.equal(await star.evaluate(item=>item===document.activeElement),true);
  await page.getByRole('button',{name:'Слежу (1)',exact:true}).click();
  await page.getByRole('link',{name:'Канал 1',exact:true}).waitFor();
  assert.deepEqual(calls,[['add',{channel:list[0]._id}]]);

  // Descriptions are bought by a button only.
  await page.getByRole('button',{name:'Каналы (30)',exact:true}).click();
  await page.getByRole('button',{name:'Определить формат и тему: 26',exact:true}).click();
  await page.getByText('Описания дополнены.').waitFor();
  assert.equal(await page.getByRole('button',{name:/Определить формат и тему/}).isVisible(),false);
  await page.getByLabel('Ведущий на обложках').selectOption('no');
  assert.equal(await total.innerText(),'Подходит 4 из 30');
  await page.getByLabel('Ведущий на обложках').selectOption('');
  await page.getByLabel('По форматам').check();
  assert.deepEqual(await page.locator('.channels-main h2').allInnerTexts(),['Другое 26']);   // the portion ends inside the first group
  await page.getByRole('button',{name:'Показать ещё: 6',exact:true}).click();
  assert.deepEqual(await page.locator('.channels-main h2').allInnerTexts(),['Другое 26','Сравнения 4']);
  assert.equal(await cards.count(),30);

  for(const width of [1024,390]){
    await page.setViewportSize({width,height:800});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true,width+' scrolls sideways');
    if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png',`-catalog-${width}.png`)});
  }

  // «Не знаю, что снимать»: the choice is sent, the finds of this search open by themselves.
  await page.setViewportSize({width:1440,height:900});
  let sent,finished=false;
  const options={kind:'find',formats:['сравнения'],themes:['история'],languages:['ru'],max_age:90};
  const find={id:'found',state:'running',progress:40,message:'Ищу на русском: что больше',created_at:stamp,updated_at:stamp,keywords:['Сравнения · история'],options,
    activity:{steps:{search:[1,4]},log:[{at:stamp,message:'Ищу на русском: что больше'}]}};
  await page.route('**/api/niches/explore',route=>{
    if(route.request().method()==='GET')return route.fulfill({json:{formats:['объяснение','сравнения'],themes:['история','космос'],ages:[90,180,365],limit:6,queries:4,ai:true,api:false}});
    sent=route.request().postDataJSON();return route.fulfill({json:{job_id:'found'}});
  });
  await page.route('**/api/niches/jobs/found',route=>route.fulfill({json:finished?{...find,state:'done',progress:100,message:'',results:{}}:find}));
  await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:sent?[{...find,state:finished?'done':'running',summary:finished?{fresh:2,take:[],hits:0}:null}]:[]}}));
  list=list.map((row,n)=>n<2||n===9?{...row,_Поиски:['found']}:row);
  await open();
  await page.getByRole('button',{name:/^Не знаю, что снимать/}).click();
  const start=page.getByTestId('find-channels'),chip=name=>page.locator('.find-form').getByRole('button',{name,exact:true});
  await page.getByText('4 сочетания, около 6 мин').waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-find.png')});
  await chip('История').click();
  assert.equal(await chip('Любая').getAttribute('aria-pressed'),'false');
  await chip('Космос').click();await page.getByText(/Получилось сочетаний: 8, а за раз можно до 6/).waitFor();
  assert.equal(await start.isDisabled(),true);
  await chip('Космос').click();await chip('Объяснение').click();await chip('Английский').click();
  await page.getByLabel('Канал не старше').selectOption('90');
  await page.getByText('1 сочетание, около 1 мин').waitFor();
  await start.click();
  await page.getByText(/Ищу на русском: что больше · 40%/).waitFor();
  assert.deepEqual(sent,{formats:['сравнения'],themes:['история'],languages:['ru'],max_age:90,fresh:false});
  assert.equal(await start.isDisabled(),true);
  await page.getByRole('button',{name:'Остановить',exact:true}).waitFor();
  finished=true;
  await page.getByText('Находки поиска: Сравнения · история — русский').waitFor();
  assert.deepEqual((await names()).sort(),['Канал 1','Канал 2']);      // the third one is of another format
  await page.getByLabel('Только выбранные форматы и темы: 2 из 3').uncheck();
  assert.deepEqual((await names()).sort(),['Канал 1','Канал 10','Канал 2']);
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-finds.png')});
  await page.getByRole('button',{name:'Показать весь каталог',exact:true}).click();
  assert.equal(await total.innerText(),'Каналов: 30');
  await page.getByRole('button',{name:'Прошлые поиски (1)',exact:true}).click();
  await page.getByText('Подбор: Сравнения · история — русский').waitFor();
  await page.getByText('Взлетевших каналов: 2').waitFor();
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.getByText('Находки поиска: Сравнения · история — русский').waitFor();
  await page.setViewportSize({width:390,height:800});
  await page.getByRole('button',{name:'Поиск',exact:true}).click();
  await page.locator('.find-form').waitFor();
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-find-390.png'),fullPage:true});

  // After a search by topics «Каналы» shows its own finds, one query at a time, without the filters of the day before.
  const topic={id:'topic',state:'done',progress:100,message:'',keywords:['боль','сон'],options:{language:'ru'},created_at:stamp,updated_at:stamp,activity:{steps:{},log:[]},
    results:{'Ниши':[],'Свежие растущие':[{'Канал':'Канал 5','Тип':'взлетел','Возраст, дн.':50,'Ссылка на канал':list[4]['Ссылка на канал']}],'Все каналы':[],'Выстрелившие видео':[]}};
  await page.route('**/api/niches/jobs/topic',route=>route.fulfill({json:topic}));
  await page.unroute('**/api/niches/history');
  await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:[{...topic,summary:{fresh:3,take:[],hits:0}}]}}));
  list=list.map((row,n)=>n>=4&&n<7?{...row,_Поиски:['topic'],_Запросы:[n===4?'сон':'боль','чужой'],_Ждёт:n===4}:row);
  await page.setViewportSize({width:1440,height:900});await open();
  await page.getByRole('button',{name:/^У меня есть тема/}).click();
  await page.getByRole('button',{name:'Каналы (30)',exact:true}).click();
  assert.equal(await total.innerText(),'Каналов: 30');
  await page.getByLabel('Подписчиков',{exact:true}).selectOption('1000');
  await page.getByRole('button',{name:'Поиск',exact:true}).click();
  await page.getByRole('button',{name:'Каналы карточками',exact:true}).click();
  assert.equal(await total.innerText(),'Каналов: 3');assert.equal(await page.getByLabel('Подписчиков',{exact:true}).inputValue(),'');
  await page.getByRole('button',{name:'Определить формат и тему: 1',exact:true}).waitFor();
  const query=page.getByLabel('Запрос',{exact:true});
  assert.deepEqual((await query.locator('option').allInnerTexts()).sort(),['боль (2)','не важно','сон (1)']);
  await query.selectOption('сон');assert.deepEqual(await names(),['Канал 5']);
  await page.setViewportSize({width:390,height:800});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.setViewportSize({width:1440,height:900});
  await page.getByLabel('Каналы из поиска').selectOption('');assert.equal(await total.innerText(),'Каналов: 30');
  assert.equal(await query.isVisible(),false);
  await page.unroute('**/api/niches/history');await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:[]}}));

  // «На других языках»: from a picked channel, language by language, every conclusion has its proof.
  await page.setViewportSize({width:1440,height:900});
  const id=list[0]._id;picked=[list[0]];
  let checked=null,market={channel:id,name:'Канал 1',home:'ru',idea:'',languages:{},ai:true,limit:.03,measured:[]},ready=false;
  const german={verdict:'свободно',demand:'много',channels:1,why:'Хороший ролик здесь набирает от 90 тыс. просмотров.',level:90000,usual:60000,queries:['warum stadt'],rewritten:true,checked_at:stamp,
    neighbours:[{name:'Nachbar',url:'https://www.youtube.com/channel/UC'+'n'.repeat(22),views:90000,title:'Stadt',video:'https://www.youtube.com/watch?v=abcdefghijk',subs:500,age:40}],
    videos:[{title:'Nah dran',channel:'Andere',views:7000,url:'https://www.youtube.com/watch?v=abcdefghijk',same:false}]};
  const russian={...german,verdict:'можно, но тесно',home_ok:false,rewritten:false};
  await page.route(/\/api\/niches\/markets/,route=>{
    if(route.request().method()==='POST'){checked=route.request().postDataJSON();return route.fulfill({json:{job_id:'market'}});}
    return route.fulfill({json:market});
  });
  const check={id:'market',state:'running',progress:30,message:'Немецкий: ищу «warum stadt»',created_at:stamp,updated_at:stamp,keywords:['Канал 1'],
    options:{kind:'markets',channel:id,languages:['ru','de']},activity:{steps:{markets:[1,2]},log:[]}};
  await page.route('**/api/niches/jobs/market',route=>route.fulfill({json:ready?{...check,state:'done',results:{}}:check}));
  await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:checked?[{...check,state:ready?'done':'running',summary:null}]:[]}}));
  await open();
  await page.getByRole('button',{name:'Слежу (1)',exact:true}).click();
  await page.getByRole('button',{name:'На других языках: формат канала Канал 1',exact:true}).click();
  await page.getByRole('heading',{name:'На других языках: Канал 1'}).waitFor();
  await page.getByText('Языков: 8, около 10 мин, ИИ не дороже $0,03').waitFor();
  const language=name=>page.locator('.markets').getByRole('button',{name,exact:true});
  for(const name of ['Английский','Испанский','Польский','Португальский','Французский','Турецкий'])await language(name).click();
  await page.getByText(/Языков: 2,/).waitFor();
  await page.getByTestId('check-markets').click();
  await page.getByText(/ищу «warum stadt» · 30%/).waitFor();await page.getByText('Языки: 1 из 2').waitFor();
  assert.deepEqual(checked,{channel:id,languages:['ru','de'],idea:''});
  market={...market,idea:'Почему города такие',languages:{ru:russian}};
  await page.getByRole('heading',{name:'Русский язык канала'}).waitFor();       // a ready language does not wait for the rest
  market={...market,languages:{ru:russian,de:german}};ready=true;
  await page.getByText(/запросы неточные и выводам ниже верить нельзя/).waitFor();
  await language('Немецкий ✓').waitFor();
  assert.deepEqual(await page.locator('.market-row h3').allInnerTexts(),['Немецкий','Русский язык канала']);
  assert.equal(await page.getByLabel('Что повторяем: предмет и подача').inputValue(),'Почему города такие');
  await page.getByRole('button',{name:'Почему: немецкий',exact:true}).click();
  await page.getByRole('link',{name:'Nachbar',exact:true}).waitFor();await page.getByText(/Первые запросы вели не туда/).waitFor();
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-markets.png'),fullPage:true});
  await page.getByLabel('Что повторяем: предмет и подача').fill('Другое');
  await page.getByText(/прежние выводы будут удалены/).waitFor();
  await page.getByRole('button',{name:'Прошлые поиски (1)',exact:true}).click();
  await page.getByText('Другие языки: Канал 1').waitFor();
  await page.getByRole('button',{name:'Открыть',exact:true}).click();
  await page.getByRole('heading',{name:'На других языках: Канал 1'}).waitFor();
  await page.setViewportSize({width:390,height:800});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);

  // A found niche is checked at once: from its card, from the search and from the catalogue.
  await page.setViewportSize({width:1440,height:900});
  const proof={'Название':'Что скрывает сердце','Просмотры':90000,'Канал':'Канал 1','Ссылка на видео':'https://www.youtube.com/watch?v=abcdefghijk'};
  const theme={id:'body',state:'done',progress:100,message:'',created_at:stamp,updated_at:stamp,keywords:['анатомия','тайны анатомии'],options:{language:'ru',period:'month'},
    activity:{steps:{},log:[]},results:{'Ниши':[{'Ниша (запрос)':'анатомия','Вердикт':'БРАТЬ','_Доказательства':[proof]},{'Ниша (запрос)':'тайны анатомии','Вердикт':'МИМО'}],
      'Микрониши':[{'Микрониша':'Как устроены органы','Запрос для поиска':'как работает орган','Вердикт':'мало данных','Почему':'—','_Доказательства':[proof]}],
      'Свежие растущие':[],'Выстрелившие видео':[{...proof,'Ниша':'анатомия'}],'Все каналы':[]}};
  list=list.map((row,n)=>n<3?{...row,'_Поиски':['body'],'_Запросы':[n?'анатомия':'тайны анатомии']}:row);
  const niches=[],searched=[];
  let place={channel:'niche-0123456789abcdef',niche:true,name:'Как устроены органы',home:'ru',idea:'Как работают органы',queries:{ru:['орган'],de:['wie organe funktionieren','organ erklärt']},languages:{},ai:true,limit:.03,measured:[]};
  await page.route(/\/api\/niches\/markets/,route=>{
    if(route.request().url().endsWith('/niche')){const sent=route.request().postDataJSON();niches.push(sent);place={...place,name:sent.name};}
    return route.fulfill({json:place});
  });
  await page.route('**/api/niches/jobs/body',route=>route.fulfill({json:theme}));
  await page.route('**/api/niches/history',route=>route.fulfill({json:{jobs:[{...theme,results:undefined,summary:{take:['анатомия'],fresh:3,hits:1}},
    {...check,state:'done',summary:{free:['de']}}]}}));
  await page.route('**/api/niches/search',route=>{searched.push(route.request().postDataJSON());return route.fulfill({status:400,json:{error:'стоп'}});});
  await open();
  await page.getByRole('button',{name:'У меня есть тема'}).click();
  await page.getByRole('button',{name:'Проверить на других языках: Как устроены органы',exact:true}).click();
  await page.getByRole('heading',{name:'На других языках: Как устроены органы'}).waitFor();
  await page.getByLabel('Что за ниша').waitFor();
  assert.deepEqual(niches.pop(),{name:'Как устроены органы',language:'ru',queries:['как работает орган'],videos:['Что скрывает сердце']});
  assert.equal(await page.locator('.markets-brief').isVisible(),false);
  await page.getByRole('button',{name:'← Назад',exact:true}).click();
  place={...place,languages:{ru:{...russian,home_ok:true,channels:24},de:german,en:{...russian,home_ok:undefined,channels:30},tr:{...german,verdict:'мало зрителей',demand:'мало'}}};
  await page.getByTestId('abroad-niche').click();                      // the whole search: its queries are one theme
  await page.getByText('Свободно: немецкий. Можно, но тесно: английский. Проверено других языков: 3.').waitFor();
  assert.deepEqual([niches.at(-1).name,niches.at(-1).queries],['анатомия, тайны анатомии',['анатомия','тайны анатомии']]);
  await page.getByRole('heading',{name:'Русский язык ниши'}).waitFor();
  assert.equal(await page.getByRole('button',{name:/^Найти каналы: /}).count(),2);
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-abroad.png'),fullPage:true});
  await page.setViewportSize({width:390,height:800});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.setViewportSize({width:1440,height:900});
  await page.getByRole('button',{name:'Найти каналы: немецкий',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('[data-testid=niche-language]').value==='de');
  assert.deepEqual([searched[0].language,searched[0].keywords],['de',['wie organe funktionieren','organ erklärt']]);

  await page.getByRole('button',{name:'Каналы (30)',exact:true}).click();
  const abroad=page.getByTestId('abroad-channels');
  await page.getByLabel('Каналы из поиска').selectOption('');
  assert.equal(await abroad.isVisible(),false,'all channels together are not a niche');
  await page.getByLabel('Каналы из поиска').selectOption('body');await abroad.click();
  await page.getByRole('heading',{name:'На других языках: анатомия, тайны анатомии'}).waitFor();
  await page.getByRole('button',{name:'← Назад',exact:true}).click();
  await query.selectOption('анатомия');
  if(process.env.NICHE_SHOT)await page.screenshot({path:process.env.NICHE_SHOT.replace('.png','-catalog.png')});
  await abroad.click();
  await page.getByRole('heading',{name:'На других языках: анатомия',exact:true}).waitFor();
  assert.deepEqual(niches.at(-1),{name:'анатомия',language:'ru',queries:['анатомия'],videos:['Хит 3','Хит 2']});
  await page.getByRole('button',{name:'Прошлые поиски (2)',exact:true}).click();
  await page.getByText('Свободно: немецкий',{exact:true}).waitFor();
  assert.deepEqual(errors,[]);
});
