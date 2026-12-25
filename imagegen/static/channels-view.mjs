// The catalogue: every channel that took off in any search, as cards with filters and a star.
import {node,button,field,link,youtube} from './niche-ui.mjs';

const storageKey='mirage-channel-filters',PAGE=24,UNKNOWN='не описано';
const compact=[0,1].map(digits=>new Intl.NumberFormat('ru',{notation:'compact',maximumFractionDigits:digits}));
const short=value=>typeof value==='number'?compact[value>=1e4&&value<999500?0:1].format(value):'—';
const day=value=>new Date(value).toLocaleDateString('ru-RU');
const num=(row,key)=>typeof row[key]==='number'?row[key]:null;
const usual=row=>num(row,'Медиана посл. видео');

const orders={
  views:['Больше просмотров',(a,b)=>(num(b,'Просмотров всего')??-1)-(num(a,'Просмотров всего')??-1)],
  usual:['Сильнее обычный ролик',(a,b)=>(usual(b)??-1)-(usual(a)??-1)],
  found:['Недавно найденные',(a,b)=>b['_Найден'].localeCompare(a['_Найден'])],
  young:['Моложе канал',(a,b)=>(num(a,'Возраст, дн.')??1e9)-(num(b,'Возраст, дн.')??1e9)],
  subs:['Меньше подписчиков',(a,b)=>(num(a,'Подписчики')??1e12)-(num(b,'Подписчики')??1e12)]
};
// Every filter: title, fixed choices [value, label] or none (then they come from the channels), and the check.
const upTo=key=>(row,value)=>num(row,key)!==null&&num(row,key)<=Number(value);
const cover=(name,no,yes)=>[[['no',no],['yes',yes]],(row,value)=>row['_Обложки']?.[name]===(value==='yes')];
const filters={
  subs:['Подписчиков',[1e3,1e4,5e4,1e5].map(n=>[String(n),'до '+short(n)]),upTo('Подписчики')],
  views:['Просмотров',[1e5,5e5,1e6,5e6].map(n=>[String(n),'от '+short(n)]),(row,value)=>(num(row,'Просмотров всего')??0)>=Number(value)],
  age:['Возраст канала',[[30,'до месяца'],[60,'до 2 месяцев'],[120,'до 4 месяцев'],[365,'до года']].map(([n,text])=>[String(n),text]),upTo('Возраст, дн.')],
  steady:['Успех',[['yes','повторился'],['no','пока разовый']],(row,value)=>row['_Стабильно']===(value==='yes')],
  language:['Язык',null,(row,value)=>row['_Язык']===value],
  format:['Формат',null,(row,value)=>(row['_Формат']||UNKNOWN)===value],
  theme:['Тема',null,(row,value)=>(row['_Тема']||UNKNOWN)===value],
  presenter:['Ведущий на обложках',...cover('presenter','без ведущего','с живым ведущим')],
  ai:['Картинки на обложках',...cover('ai','обычные','похожи на ИИ')]
};
const source={language:'_Язык',format:'_Формат',theme:'_Тема'};
filters.query=['Запрос',null,(row,value)=>Boolean(row['_Запросы']?.includes(value))];     // only inside one search
const blank=()=>({text:'',sort:'views',group:false,...Object.fromEntries(Object.keys(filters).map(key=>[key,'']))});

export function channelsView({api,languages,picked,toggle,study,markets,search,changed}){
  const TITLES=12;
  let searches=[],channels=[],waiting=0,ai={},limit=PAGE,portion=60,busy=false,loaded=false,job=null,strict=true;
  const state=blank();
  try{
    const saved=JSON.parse(localStorage.getItem(storageKey))??{};
    for(const key of Object.keys(state))if(typeof saved[key]===typeof state[key])state[key]=saved[key];
    if(!orders[state.sort])state.sort='views';
    state.query='';
  }catch{}

  const element=node('section',undefined,'channels'),bar=node('div',undefined,'channels-filters niche-panel niche-form');
  const main=node('div',undefined,'channels-main'),top=node('div',undefined,'channels-top'),list=node('div');
  const total=node('p',undefined,'channels-total'),note=node('p',undefined,'niche-micro-note');
  total.setAttribute('role','status');note.setAttribute('role','status');
  const text=node('input');text.type='search';text.maxLength=100;text.placeholder='Название, тема, запрос';text.value=state.text;
  text.oninput=()=>change('text',text.value);
  bar.append(field('Найти в каталоге',text));
  const selects={};
  for(const [key,[title]] of Object.entries(filters)){
    const select=selects[key]=node('select');select.setAttribute('aria-label',title);
    select.onchange=()=>change(key,select.value);
    bar.append(field(title,select));
  }
  const reset=button('Сбросить фильтры',()=>{
    Object.assign(state,blank(),{sort:state.sort,group:state.group});
    text.value='';change('text','');
  });
  bar.append(reset);
  const sort=node('select');
  for(const [key,[title]] of Object.entries(orders))sort.add(new Option(title,key));
  sort.setAttribute('aria-label','Порядок');sort.value=state.sort;sort.onchange=()=>change('sort',sort.value);
  const group=node('input');group.type='checkbox';group.checked=state.group;group.onchange=()=>change('group',group.checked);
  const describe=button('',()=>void fill());
  const abroad=button('Эта ниша на других языках',()=>{const niche=subject();if(niche)markets(niche);},'channels-abroad');
  abroad.dataset.testid='abroad-channels';
  top.append(total,abroad,describe,field('По форматам',group),field('Порядок',sort));
  // The finds of one search: from its own button or from the history.
  const finds=node('div',undefined,'channels-finds'),findsText=node('p');
  // The catalogue holds the finds of all searches together: the first question is always «of which one».
  const scope=node('select'),scopeField=field('Каналы из поиска',scope);scopeField.className='channels-scope';
  scope.onchange=()=>{show(searches.find(item=>item.id===scope.value)??null);render();};
  // Only DeepSeek knows the format of a channel: without its labels there is nothing to choose by.
  const strictBox=node('input'),strictText=node('span'),strictLabel=node('label',undefined,'channels-strict');
  strictBox.type='checkbox';strictLabel.append(strictBox,strictText);
  strictBox.onchange=()=>{strict=strictBox.checked;limit=PAGE;render();};
  finds.append(findsText,strictLabel,button('Показать весь каталог',()=>{show(null);render();}));
  main.append(scopeField,finds,top,note,list);element.append(bar,main);

  function change(key,value){
    state[key]=value;limit=PAGE;
    try{localStorage.setItem(storageKey,JSON.stringify(state));}catch{}
    render();
  }
  // A new set of channels starts without the old filters: they would hide it for no visible reason.
  function show(finished,query=''){
    if(finished)Object.assign(state,blank(),{sort:state.sort,group:state.group});
    state.query=finished?query:'';text.value=state.text;job=finished;strict=true;limit=PAGE;
  }
  function drawScope(){
    const size=id=>channels.filter(row=>row['_Поиски']?.includes(id)).length;
    const known=[...searches,...(job&&!searches.some(item=>item.id===job.id)?[job]:[])].map(item=>[item,size(item.id)]).filter(([item,count])=>count||item.id===job?.id);
    scope.replaceChildren(new Option(`Все поиски вместе (${channels.length})`,''),...known.map(([item,count])=>new Option(`${item.when?item.when+' · ':''}${item.title} (${count})`,item.id)));
    scope.value=job?.id??'';scopeField.hidden=!known.length;
  }
  const words=row=>[row['Канал'],row['_О канале'],row['_Формат'],row['_Тема'],...(row['_Запросы']??[]),
    ...(row['_Хиты']??[]).map(hit=>hit['Название'])].join(' ').toLowerCase();
  const found=()=>channels.filter(row=>row['_Поиски']?.includes(job.id));
  const wanted=row=>(!job.formats?.length||job.formats.includes(row['_Формат']))&&(!job.themes?.some(Boolean)||job.themes.includes(row['_Тема']));
  const pool=()=>{
    if(!job)return channels;
    const rows=found(),fitting=rows.filter(wanted);
    return strict&&fitting.length?fitting:rows;
  };
  // All filters but one: this is how many channels each of its choices would leave.
  function passing(except){
    const parts=state.text.toLowerCase().split(/\s+/).filter(Boolean);
    return pool().filter(row=>Object.entries(filters).every(([key,[,,check]])=>key===except||!state[key]||check(row,state[key]))
      &&(!parts.length||parts.every(part=>words(row).includes(part))));
  }
  // What the shown channels have in common: the chosen query, format and theme, or the search itself.
  function subject(rows=passing()){
    const kind=[state.format,state.theme].filter(value=>value&&value!==UNKNOWN);
    const name=state.query||[...new Set(kind)].join(': ')||job?.whole;
    if(!name||!rows.length)return null;
    const count={};for(const row of rows)count[row['_Язык']]=(count[row['_Язык']]??0)+1;
    const language=state.language||Object.entries(count).sort((a,b)=>b[1]-a[1])[0][0];
    const own=rows.filter(row=>row['_Язык']===language).sort(orders.views[1]);
    return {name:String(name).slice(0,400),language,queries:state.query?[state.query]:[...new Set(own.flatMap(row=>row['_Запросы']??[]))].slice(0,TITLES),
      videos:own.map(row=>row['_Хиты']?.[0]?.['Название']).filter(Boolean).slice(0,TITLES)};
  }
  const languageName=code=>languages[code]?.[0]??code;

  function drawFilters(){
    for(const [key,[,fixed,check]] of Object.entries(filters)){
      const rows=passing(key),select=selects[key];
      const choices=key==='query'?[...new Set(pool().flatMap(row=>row['_Запросы']??[]))].filter(name=>job?.queries?.includes(name)).map(name=>[name,name])
        :fixed??[...new Set(pool().map(row=>row[source[key]]||UNKNOWN))].map(value=>[value,key==='language'?languageName(value):value])
        .sort((a,b)=>(a[0]===UNKNOWN)-(b[0]===UNKNOWN)||a[1].localeCompare(b[1],'ru'));
      const options=choices.map(([value,label])=>[value,label,rows.filter(row=>check(row,value)).length]);
      // A saved choice that is no longer in the catalogue stays visible: otherwise the empty list has no cause.
      if(state[key]&&!choices.some(([value])=>value===state[key]))options.push([state[key],key==='language'?languageName(state[key]):state[key],0]);
      select.replaceChildren(new Option('не важно',''),...options.map(([value,label,count])=>new Option(`${label} (${count})`,value)));
      select.value=state[key];
      select.closest('label').classList.toggle('is-set',Boolean(state[key]));
      const known=key==='presenter'||key==='ai'?channels.some(row=>row['_Обложки'])
        :key==='query'?Boolean(job)&&choices.length>1:key==='format'||key==='theme'?channels.some(row=>row[source[key]]):true;
      select.closest('label').hidden=!known&&!state[key];
    }
    reset.disabled=!state.text&&!Object.keys(filters).some(key=>state[key]);
  }

  // What can be done with a channel: follow it, see how it is made, see where else it would work.
  function actions(row){
    const box=node('div',undefined,'channel-actions'),said=node('p',undefined,'niche-micro-note');said.setAttribute('role','status');
    let waits=false;
    const follow=button('',async()=>{
      if(waits)return;
      const on=!picked(row['_id']);waits=true;said.textContent='';follow.textContent=on?'Добавляю…':'Убираю…';
      try{const message=await toggle(row['_id'],on);if(picked(row['_id'])!==on)said.textContent=message;}
      finally{waits=false;paint(follow);}
    },'channel-follow');
    follow.dataset.star=row['_id'];follow.dataset.name=row['Канал'];paint(follow);
    const made=button('Как это сделано',()=>study(row['_id'])),where=button('На других языках',()=>markets(row['_id']));
    made.setAttribute('aria-label','Как сделаны ролики канала '+row['Канал']);where.setAttribute('aria-label','На других языках: формат канала '+row['Канал']);
    made.title='Разобрать ролики канала: приёмы, темп, строение рассказа';where.title='Проверить формат канала на других языках';
    box.append(follow,made,where,said);return box;
  }
  function paint(item){
    const on=picked(item.dataset.star);
    item.textContent=on?'★ Слежу':'☆ Следить';item.setAttribute('aria-pressed',String(on));
    item.setAttribute('aria-label',(on?'Не следить: ':'Следить: ')+item.dataset.name);
    item.title=on?'Канал в разделе «Слежу». Нажмите, чтобы убрать':'Добавить в раздел «Слежу»: рост подписчиков и просмотров, новые ролики';
  }
  // The cards stay as they are, so that their pictures do not blink.
  function stars(){for(const item of list.querySelectorAll('[data-star]'))paint(item);}

  function card(row){
    const item=node('article',undefined,'channel-card'),picture=node('div',undefined,'channel-cover'),body=node('div',undefined,'channel-body');
    const best=row['_Хиты']?.[0],video=youtube(best?.['Ссылка на видео']),home=youtube(row['Ссылка на канал']);
    if(video?.id){
      const open=link(undefined,video.href,true),image=node('img');
      open.setAttribute('aria-label','Лучший ролик: '+best['Название']);open.title=best['Название'];
      image.src='/api/niches/preview/'+video.id;image.alt='';image.loading='lazy';image.width=480;image.height=270;
      open.append(image,node('span',short(best['Просмотры'])+' у лучшего ролика','channel-views'));picture.append(open);
    }
    const name=node('h3');name.append(home?link(row['Канал'],home.href,true):document.createTextNode(row['Канал']));
    const tags=node('div',undefined,'channel-tags');
    const kind=node('span',row['Тип'],'niche-badge');tags.dataset.kind=row['Тип'];tags.append(kind);
    for(const tag of [row['_Формат'],row['_Тема']&&row['_Тема']!==row['_Формат']&&row['_Тема'],row['_Язык']!=='ru'&&languageName(row['_Язык']),
      row['Сейчас'],row['_Обложки']?.presenter&&'живой ведущий',row['_Обложки']?.ai&&'похоже на ИИ'])if(tag)tags.append(node('span',tag,'niche-badge'));
    const facts=node('dl',undefined,'channel-facts');
    for(const [title,value,hint] of [['просмотров',num(row,'Просмотров всего'),'Все просмотры канала'],
      ['подписчиков',num(row,'Подписчики'),''],['обычный ролик',usual(row),'Столько просмотров набирает средний из последних длинных роликов']]){
      const pair=node('div');pair.title=hint;pair.append(node('dt',title),node('dd',short(value)));facts.append(pair);
    }
    const age=num(row,'Возраст, дн.'),count=num(row,'Видео на канале');
    const life=[count!==null&&'роликов: '+count,age!==null&&'каналу '+age+' дн.','данные от '+day(row['_Обновлено'])].filter(Boolean).join(' · ');
    body.append(name,tags);
    if(row['_О канале'])body.append(node('p',row['_О канале'],'channel-about'));
    body.append(facts,node('p',life,'channel-life'),node('p',row['Почему взлетел'],'channel-why'));
    if(row['Продаёт товары'])body.append(node('p','Похоже, канал что-то продаёт: его успех сложно повторить.','channel-why'));
    if(row['_Запросы']?.length)body.append(node('p','Нашёлся по запросу: '+row['_Запросы'].slice(0,3).join(', '),'channel-life'));
    item.append(picture,body,actions(row));
    return item;
  }

  function cards(rows){const holder=node('div',undefined,'channel-cards');holder.append(...rows.map(card));return holder;}

  function render(){
    const rows=passing().sort(orders[state.sort][1]);
    bar.hidden=!channels.length;top.hidden=!channels.length;element.classList.toggle('is-empty',!channels.length);
    drawScope();drawFilters();
    const all=pool().length;
    total.textContent=rows.length===all?`Каналов: ${all}`:`Подходит ${rows.length} из ${all}`;
    finds.hidden=!job||!channels.length||Boolean(job.topic&&all);
    if(job){
      const rows=found(),fitting=rows.filter(wanted).length;
      strictLabel.hidden=!fitting||fitting===rows.length;strictBox.checked=strict;
      strictText.textContent=`Только выбранные форматы и темы: ${fitting} из ${rows.length}`;
      findsText.replaceChildren(node('b',all?'Находки поиска: ':'Этот поиск не нашёл взлетевших каналов: '),document.createTextNode(job.title));
      findsText.title=job.queries?.length?'Искали: '+job.queries.join(', '):'';
    }
    const niche=subject(rows);abroad.hidden=!niche;
    abroad.title=niche?'Проверить, где свободно: '+niche.name:'';
    const left=job?found().filter(row=>row['_Ждёт']).length:waiting;
    describe.hidden=!left;describe.disabled=busy;
    describe.textContent=busy?'Определяю…':'Определить формат и тему: '+(left>portion?portion+' из '+left:left);
    describe.title=[ai.labels&&'DeepSeek назовёт формат, тему и о чём канал',ai.covers&&'Google посмотрит на обложки: есть ли ведущий, похоже ли на ИИ'].filter(Boolean).join('. ')
      +`. За одно нажатие — до ${portion} каналов, меньше цента.`;
    list.replaceChildren();
    if(!channels.length){
      if(loaded)list.append(node('p','Каталог пока пуст. Сюда попадают каналы, которые недавно взлетели: их находит каждый поиск, и они остаются здесь.'),
        button('Перейти к поиску',search,'primary'));
      return;
    }
    if(job&&!all){
      list.append(node('p',job.topic?'Новых каналов, которые недавно взлетели, по этим запросам не нашлось. Возьмите период «Год» или запросы пошире.':'Так бывает с узкими темами. Попробуйте тему «Любая», другой формат, более старые каналы или отметьте «Придумать новые запросы».'));
      return;
    }
    if(!rows.length){list.append(node('p','Под эти условия не подошёл ни один канал. Ослабьте один из выделенных фильтров.'));return;}
    const shown=rows.slice(0,limit);
    if(state.group){
      const names=[...new Set(rows.map(row=>row['_Формат']||UNKNOWN))]
        .map(name=>[name,rows.filter(row=>(row['_Формат']||UNKNOWN)===name).length])
        .sort((a,b)=>(a[0]===UNKNOWN)-(b[0]===UNKNOWN)||b[1]-a[1]);
      let left=limit;
      for(const [name,count] of names){
        if(left<=0)break;
        const own=rows.filter(row=>(row['_Формат']||UNKNOWN)===name).slice(0,left);left-=own.length;
        const title=node('h2',name[0].toUpperCase()+name.slice(1)+' ');title.append(node('small',String(count)));
        list.append(title,cards(own));
      }
    }else list.append(cards(shown));
    if(rows.length>limit)list.append(button('Показать ещё: '+Math.min(PAGE,rows.length-limit),()=>{limit+=PAGE;render();},'channels-more'));
  }

  function take(data){channels=data.channels;waiting=data.waiting;portion=data.portion??60;ai=data.ai??{};loaded=true;changed();}
  async function load(){
    try{take(await api('/niches/channels'));note.textContent='';}
    catch(error){note.textContent=error.status===404?'Перезапустите программу, чтобы открыть каталог каналов.':error.message;}
    if(element.isConnected)render();
  }
  async function fill(){
    if(busy)return;
    busy=true;note.textContent='';render();
    try{const data=await api('/niches/channels/describe',job?{search:job.id}:{});take(data);note.textContent=data.message;}
    catch(error){note.textContent=error.message;}
    finally{busy=false;render();}
  }
  return {element,load,render,stars,count:()=>channels.length,
    show,searches(items){searches=items;if(element.isConnected)drawScope();},
    say(message){note.textContent=message;}};
}
