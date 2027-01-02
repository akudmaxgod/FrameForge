import {node,button,field,link,youtube} from './niche-ui.mjs';
import {channelsView} from './channels-view.mjs?v=3';
import {findView} from './find-view.mjs';
import {marketsView} from './markets-view.mjs?v=3';
import {styleView} from './style-view.mjs?v=7';
import {weekBlock,outlookParts} from './week-view.mjs?v=1';

const active=new Set(['queued','running','cancelling']);
const labels={niches:'Ниши',fresh:'Взлетевшие каналы',hits:'Выстрелившие видео',young:'Все новички',log:'Журнал',
  channels:'Каналы',watch:'Слежу',history:'Прошлые поиски'};
const wide=new Set(['find','channels','watch','markets','style','history']);   // screens of their own, without the search form
const sheets={niches:'Ниши',fresh:'Свежие растущие',hits:'Выстрелившие видео',young:'Все каналы'};
const columns={
  niches:['Вердикт','Ниша (запрос)','Почему','Рядом растёт','Риски',['Новички с хитом','Новичков с хитом'],
    ['Новички с регулярным успехом','Успех повторили'],['Обычный новичок, просмотров','Обычный новичок'],'На кого смотреть',['1. Нет суперконкуренции','Конкуренция'],['2. Новые набирают','Новые'],
    ['3. Старые набирают','Старые'],['Свежих растущих','Взлетели'],'Каналов','Медиана просмотров','Срок жизни','Запас тем',
    'Роликов по теме','Макс. просмотров','Видео/нед. у конкурентов',
    'Частые слова (выстрелившие)','Шаблоны заголовков'],
  fresh:['Канал','Тип',['Просм./день с запуска','Просм. в день'],'Сейчас',['Роликов-хитов','Хитов'],'Хитов по теме','Подписчики',
    ['Просм. на подписчика','Хит: просм. на подписчика'],'Возраст, дн.',['Видео на канале','Видео'],['Просмотров всего','Просмотров'],
    ['Подписчиков в день','Прирост подп./день'],['Просмотров в день','Прирост просм./день'],
    'Видео/нед.','Продаёт товары',['Свежий растущий','Почему взлетел']],
  watch:['Канал','Сейчас',['Подписчиков в день','Прирост подп./день'],['Просмотров в день','Прирост просм./день'],['Рост за, дн.','Замер за, дн.'],
    'Подписчики',['Просмотров всего','Просмотров'],'Роликов за 14 дней','Лучший за 14 дней',['Его просмотры','Его просм.'],'Возраст, дн.','Тип'],
  hits:['Ниша','Канал','Название','Просмотры','Просм./день',['× к медиане канала','× к обычному'],'Просм. на подписчика','Подписчики канала','Дата'],
  young:['Канал','Подписчики','Возраст, дн.',['Видео на канале','Видео'],['Медиана посл. видео','Медиана посл.'],
    ['Выстреливших видео','Хитов'],'Видео/нед.','Лучшее видео в выдаче',['Его просмотры','Его просм.']]
};
// What fits the screen without scrolling sideways: [column, share of the width].
const mainColumns={
  niches:[['Вердикт',14],['Ниша (запрос)',21],['Почему',36],['Риски',29]],
  fresh:[['Канал',26],['Тип',14],['Просм./день с запуска',16],['Подписчики',18],['Роликов-хитов',12],['Возраст, дн.',14]],
  watch:[['Канал',26],['Сейчас',13],['Подписчиков в день',16],['Просмотров в день',16],['Подписчики',14],['Роликов за 14 дней',15]],
  hits:[['Название',35],['Канал',18],['Просмотры',17],['× к медиане канала',15],['Дата',15]],
  young:[['Канал',24],['Подписчики',17],['Возраст, дн.',14],['Выстреливших видео',10],['Лучшее видео в выдаче',35]]
};
// The same list as in niche_finder/languages.py: a test compares them.
const languages={ru:['русский','на русском'],en:['английский','на английском'],de:['немецкий','на немецком'],
  es:['испанский','на испанском'],pl:['польский','на польском'],pt:['португальский','на португальском'],
  fr:['французский','на французском'],tr:['турецкий','на турецком'],it:['итальянский','на итальянском']};
const defaults={language:'ru',period:'month',per_query:40,expand:5,min_duration:10,max_age:120,young_days:365,
  hit_max_age:180,min_subs:10000,workers:3,history_pages:4,allow_ukrainian:false,no_api:false};
const collator=new Intl.Collator('ru',{numeric:true});
const number=new Intl.NumberFormat('ru');
const storageKey='mirage-niche-draft';
const draft={text:'',settings:{...defaults}};
try {
  const saved=JSON.parse(localStorage.getItem(storageKey));
  if(typeof saved?.text==='string')draft.text=saved.text;
  if(saved?.settings)Object.assign(draft.settings,saved.settings);
}catch{}

function format(value){return typeof value==='number'?number.format(value):value??'—';}
function date(value){return new Date(value).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});}
function queries(text){return [...new Set(text.split(/\r?\n/).map(line=>line.trim()).filter(line=>line&&!line.startsWith('#')))];}
function addDialog(screen,title){
  const dialog=node('dialog',undefined,'niche-dialog');
  const id='niche-dialog-'+screen.querySelectorAll('dialog').length;
  const heading=node('h2',title);
  heading.id=id;
  dialog.setAttribute('aria-labelledby',id);
  dialog.append(heading,button('Закрыть',()=>dialog.close(),'niche-close'));
  screen.append(dialog);
  return dialog;
}

export function mount(root,api){
  let disposed=false,timer,version=0,job=null,running=null,tab='niches',searchTab='niches',topicTab='niches',filter='',history=[],busy=false;
  let week=null,similar=[],clickedNiche='';
  let watched=[],watchStale=false,watchBusy=false,watchNote='',cardLimit=6;
  // The limits the shown search was made with; the numbers of the form change them, but only when they are edited.
  const limits=['max_age','young_days','hit_max_age'],view={};
  const useLimits=options=>{for(const key of limits)view[key]=options?.[key]??defaults[key];};
  useLimits();
  let remoteKey={},sort={},galleryNiche=null,galleryOffset=0,logSequence=0;
  const screen=node('section',undefined,'niche-screen');
  const top=node('header',undefined,'niche-head');
  const apiLabel=node('span',undefined,'niche-api-label');
  const banner=node('p',undefined,'niche-banner');banner.hidden=true;
  const status=node('p',undefined,'niche-status');status.setAttribute('role','status');
  const availability=node('p',undefined,'niche-status');availability.setAttribute('role','status');
  const shown=node('p',undefined,'niche-shown');
  const grid=node('div',undefined,'niche-grid');
  const form=node('form',undefined,'niche-panel niche-form');
  const results=node('div',undefined,'niche-results');
  const content=node('div',undefined,'niche-result-content niche-panel');
  const tabs=node('nav',undefined,'niche-tabs');tabs.setAttribute('aria-label','Результаты поиска');
  const filterBar=node('div',undefined,'niche-actions niche-filter');
  const selection=node('select');
  const details=node('section',undefined,'niche-insight');
  const micro=node('section',undefined,'niche-micro');micro.setAttribute('aria-label','Микрониши, где растут новички');
  const galleryButton=button('Галерея хитов',()=>openGallery(filter)),filterField=field('Ниша',selection);
  const translateTitles=button('Перевести названия на русский',()=>void loadTitles());
  const cardsButton=button('Каналы карточками',()=>openCards());cardsButton.title='Все взлетевшие каналы этого поиска: с фильтрами, слежением и разбором';
  const abroadButton=button('Проверить на других языках',()=>{const niche=nicheOf(filter);if(niche)openMarkets(niche);});
  abroadButton.dataset.testid='abroad-niche';abroadButton.title='Смотрят ли эту нишу на других языках и где в ней мало каналов';
  filterBar.append(filterField,abroadButton,cardsButton,galleryButton,translateTitles);
  selection.onchange=()=>setFilter(selection.value);
  const tabButtons={},sections=node('nav',undefined,'niche-sections');sections.setAttribute('aria-label','Разделы');
  const searchButton=button('Поиск',()=>{openTab(searchTab);searchButton.focus();});const inSearch=()=>tab==='find'||!wide.has(tab);
  sections.append(searchButton);
  for(const [id,label] of Object.entries(labels)){
    tabButtons[id]=button(label,()=>openTab(id));
    (wide.has(id)?sections:tabs).append(tabButtons[id]);
  }
  // Two ways to start: from formats and themes or from the user's own queries.
  const modes=node('div',undefined,'niche-modes');modes.setAttribute('role','group');modes.setAttribute('aria-label','С чего начать');
  const modeButtons={};
  for(const [id,title,text] of [['find','Не знаю, что снимать','Мираж сам обойдёт форматы и темы'],['topic','У меня есть тема','Ищем по вашим запросам']]){
    const item=modeButtons[id]=button(undefined,()=>{openTab(id==='find'?'find':topicTab);item.focus();});
    item.append(node('b',title),node('span',text));modes.append(item);
  }
  const find=findView({api,languages,openSettings:()=>document.querySelector('#settings-button')?.click(),submit:choice=>submit('/niches/explore',choice)});
  const markets=marketsView({api,languages,openSettings:()=>document.querySelector('#settings-button')?.click(),
    submit:choice=>submit('/niches/markets',choice),back:goBack,
    search:(code,queries)=>{if(busy||running)return;words.value=queries.join('\n');language.value=code;void submit('/niches/search',collect());}});
  const style=styleView({api,languages,onProfile:()=>window.dispatchEvent(new CustomEvent('mirage-profiles')),openDraft:detail=>window.dispatchEvent(new CustomEvent('mirage-draft',{detail})),openSettings:()=>document.querySelector('#settings-button')?.click(),
    submit:choice=>submit('/niches/style',choice),back:goBack});
  // Both screens are opened from several places and return to where they were opened.
  let cameFrom='watch',place=0;
  const page=document.scrollingElement;
  function leave(){if(tab!=='markets'&&tab!=='style'){cameFrom=tab;place=page.scrollTop;}}
  function goBack(){const top=place;openTab(cameFrom);page.scrollTop=top;}
  function openStyle(id){leave();tab='style';void style.open(id);render();style.element.querySelector('button').focus();}
  function openMarkets(id){leave();tab='markets';void markets.open(id);render();markets.element.querySelector('button').focus();}
  const channels=channelsView({api,languages,picked:id=>watched.some(item=>item['_id']===id),changed:()=>{if(!disposed)updateTabs();},study:id=>openStyle(id),markets:id=>openMarkets(id),
    search:()=>{openTab(searchTab);words.focus();},
    async toggle(id,on){
      if(watchBusy)return 'Подождите: числа каналов ещё обновляются.';
      await changeWatch(on?'add':'remove',on?{channel:id}:{id});
      return watchNote;
    }});
  const titleNote=node('p',undefined,'niche-status');titleNote.setAttribute('role','status');
  results.append(titleNote,tabs,filterBar,micro,content,details);
  grid.append(form,results);
  const headerActions=node('div',undefined,'niche-actions niche-api');
  headerActions.append(apiLabel,button('Ключ API',()=>keyDialog.showModal()));
  top.append(node('h1','Поиск ниш'),headerActions);
  screen.append(top,sections,modes,banner,availability,grid);

  const words=node('textarea');words.rows=4;words.placeholder='Пусто — широкие темы на выбранном языке';words.maxLength=12500;words.dataset.testid='niche-keywords';
  const file=node('input');file.type='file';file.accept='.txt,text/plain';
  file.onchange=async()=>{
    const picked=file.files[0];
    if(!picked)return;
    try{
      if(picked.size>30000)throw Error('Файл должен быть не больше 30 КБ.');
      words.value=(await picked.text()).replace(/^\uFEFF/,'');
      collect();
    }catch(error){showError(error);}
    finally{file.value='';}
  };
  const period=node('select');
  for(const [id,label] of [['week','Неделя'],['month','Месяц'],['year','Год']])period.add(new Option(label,id));
  const params=node('div',undefined,'niche-params'),settingsBox=node('details',undefined,'niche-settings'),settingsTitle=node('summary');
  const advanced=node('details');advanced.append(node('summary','Дополнительные параметры'));
  const language=node('select');language.dataset.testid='niche-language';
  for(const [id,[label]] of Object.entries(languages))language.add(new Option(label,id));
  const languageNote=node('p',undefined,'niche-language-note'),languageText=node('span');
  const translateButton=button('Перевести запросы',()=>void translateWords());
  languageNote.setAttribute('role','status');languageNote.append(languageText,translateButton);
  const inputs={language,period};
  const settings=[
    ['min_duration','Длина ролика от, мин',1,180,'Ролики короче не учитываются (Shorts и нарезки отсекаются)'],
    ['max_age','Взлетевший: канал младше, дн.',1,3650,'Молодой канал с хитами от 10 тыс. просмотров — вкладка «Взлетевшие каналы»'],
    ['min_subs','Взлёт по подписчикам: от',0,10000000,'Столько подписчиков и хотя бы один длинный ролик от 10 тыс. просмотров — уже взлёт. Остальные взлёты видны по просмотрам'],
    ['young_days','Новичок: канал младше, дн.',1,3650,'Любой новый канал, даже без подписчиков — вкладка «Все новички» и колонка «Новые»'],
    ['per_query','Роликов на один запрос',1,200,'Сколько роликов из выдачи YouTube разбирать по каждой нише'],
    ['expand','Доп. поиск по хитам',0,20,'Сколько лучших роликов взять и искать похожие по их названиям; 0 — выключено'],
    ['hit_max_age','Хит: не старше, дней',1,3650,''],['workers','Потоки',1,6,''],['history_pages','Страницы истории канала',1,10,'']
  ];
  params.append(field('Ролики, вышедшие за',period,'Период публикации роликов в поиске'));
  settings.forEach(([key,title,min,max,hint],index)=>{
    const input=node('input');
    input.type='number';input.min=min;input.max=max;input.required=true;
    inputs[key]=input;
    (index<6?params:advanced).append(field(title,input,hint));
  });
  for(const [key,title] of [['allow_ukrainian','Включать украинские видео'],['no_api','Использовать только открытые страницы YouTube']]){
    const input=node('input');input.type='checkbox';
    inputs[key]=input;
    (key==='no_api'?advanced:params).append(field(title,input));
  }
  const russian=text=>/[а-яё]/i.test(text);
  function showSettings(){
    settingsTitle.textContent='Настройки поиска: за '+{week:'неделю',month:'месяц',year:'год'}[period.value]+', от '+inputs.min_duration.value+' мин';
  }
  function showLanguage(){
    const foreign=language.value!=='ru',wrong=foreign&&russian(words.value);
    inputs.allow_ukrainian.closest('label').hidden=foreign;
    languageNote.hidden=!foreign;translateButton.hidden=!wrong;
    languageText.textContent=wrong?'Запросы написаны по-русски, а ролики ищем '+languages[language.value][1]+'.'
      :'Запросы нужны '+languages[language.value][1]+'. Можно написать по-русски и перевести.';
  }
  let formError='';
  async function translateWords(){
    const before=words.value,code=language.value;
    translateButton.disabled=true;translateButton.textContent='Перевожу…';
    try{
      const reply=await api('/niches/translate',{language:code,keywords:queries(before)});
      if(words.value!==before||language.value!==code)return;   // the user has changed the list meanwhile
      dropError();
      words.value=reply.keywords.join('\n');collect();
      status.textContent='Запросы переведены. Проверьте список и нажмите «Найти ниши».';
    }catch(error){showError(error);}
    finally{translateButton.disabled=false;translateButton.textContent='Перевести запросы';}
  }

  function applyDraft(text,options){
    words.value=text;
    for(const [key,input] of Object.entries(inputs)){
      if(input.type==='checkbox')input.checked=Boolean(options[key]);
      else input.value=options[key]??defaults[key];
    }
    if(!language.value)language.value='ru';
    if(!period.value)period.value=defaults.period;
    collect();
  }

  function collect(){
    draft.text=words.value;
    for(const [key,input] of Object.entries(inputs)){
      draft.settings[key]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;
    }
    showLanguage();showSettings();
    try{localStorage.setItem(storageKey,JSON.stringify(draft));}catch{}
    return {...draft.settings,keywords:queries(words.value)};
  }

  const progress=node('div',undefined,'niche-bar');progress.setAttribute('role','progressbar');
  progress.setAttribute('aria-label','Прогресс поиска');progress.setAttribute('aria-valuemin','0');progress.setAttribute('aria-valuemax','100');
  const progressFill=node('i');progress.append(progressFill);
  const progressStep=node('p',undefined,'niche-progress-step'),progressCounts=node('p',undefined,'niche-progress-counts');
  const progressPanel=node('div',undefined,'niche-progress');progressPanel.hidden=true;
  const start=node('button','Найти ниши','primary');start.type='submit';start.dataset.testid='niche-search';
  const stop=button('Остановить',async()=>{
    if(!running)return;
    stop.disabled=true;
    try{
      const result=await api(jobPath(running.id)+'/cancel',{});
      if(running?.id===result.id){running={...running,...result};updateControls();}
    }catch(error){showError(error);updateControls();}
  });
  progressPanel.append(progress,progressStep,shown,progressCounts,stop);
  const ideas=button('Подобрать запросы',()=>{
    showHints([]);suggestStatus.textContent='';
    suggestIntro.textContent='Введите тему — Мираж покажет, что люди ищут о ней на YouTube '+languages[language.value][1]+'. '
      +(language.value==='ru'?'':'Тему можно написать по-русски. ')+'Отметьте подходящее и добавьте в список ниш.';
    suggestDialog.showModal();seed.focus();
  });
  settingsBox.append(settingsTitle,params,advanced,field('Импорт TXT',file));
  form.append(field('Язык роликов',language),field('Ниши (по одной на строку)',words),languageNote,
    ideas,start,status,settingsBox);
  // A wrong number inside a closed block would stop the search without a word.
  form.addEventListener('invalid',event=>{for(let box=event.target.closest('details');box;box=box.parentElement.closest('details'))box.open=true;},true);
  results.prepend(progressPanel);
  form.oninput=event=>{
    collect();dropError();
    const key=limits.find(name=>inputs[name]===event.target);
    if(key){view[key]=Number(event.target.value)||defaults[key];render();}
  };
  form.onsubmit=event=>{event.preventDefault();void submit('/niches/search',collect());};

  const keyDialog=addDialog(screen,'Ключ YouTube Data API');
  const keyForm=node('form',undefined,'niche-form');
  const keyInput=node('input');keyInput.type='password';keyInput.autocomplete='new-password';keyInput.maxLength=2000;
  const keyStatus=node('p');keyStatus.setAttribute('role','status');
  const keySave=node('button','Сохранить и проверить','primary');keySave.type='submit';
  const keyRemove=button('Удалить ключ',()=>void updateKey(false));
  const keyActions=node('div',undefined,'niche-actions');keyActions.append(keySave,keyRemove);
  keyForm.append(field('Ключ YouTube Data API',keyInput),keyActions,keyStatus);
  keyDialog.append(keyForm);
  keyForm.onsubmit=event=>{event.preventDefault();void updateKey(true);};
  keyDialog.addEventListener('close',()=>{keyInput.value='';keyStatus.textContent='';});

  const suggestDialog=addDialog(screen,'Подобрать запросы');
  const MANY=10;   // with more topics at once AI has to check a part of the videos by words
  const hintGroups={top:['Главные запросы','YouTube подсказывает их чаще всего'],
    more:['Более узкие запросы','YouTube подсказывает их реже'],
    near:['Соседние темы','Без слов вашей темы: подойдёт не всё']};
  const suggestForm=node('form',undefined,'niche-form niche-suggest');
  const seed=node('input');seed.type='text';seed.required=true;seed.maxLength=150;seed.placeholder='Например: катастрофы';
  const suggestStatus=node('p',undefined,'niche-suggest-status');suggestStatus.setAttribute('role','status');
  const hintList=node('div',undefined,'niche-suggestions');
  const suggestButton=node('button','Подобрать','primary');suggestButton.type='submit';
  const seedLine=node('div',undefined,'niche-suggest-line');seedLine.append(field('Тема',seed),suggestButton);
  const chosen=()=>[...hintList.querySelectorAll('input:checked:not(:disabled)')];
  const add=button('Добавить в список ниш',()=>{
    const list=queries(words.value);
    const merged=[...new Set([...list,...chosen().map(input=>input.value)])];
    if(merged.length>80){picked.textContent='В списке ниш помещается до 80 запросов. Отметьте меньше.';return;}
    words.value=merged.join('\n');collect();
    status.textContent='Добавлено запросов: '+(merged.length-list.length)+'. Проверьте список и нажмите «Найти ниши».';
    suggestDialog.close();words.focus();
  },'primary');
  const picked=node('p',undefined,'niche-suggest-picked');picked.setAttribute('role','status');
  const hintActions=node('div',undefined,'niche-suggest-foot');hintActions.append(picked,add);
  const suggestIntro=node('p',undefined,'niche-suggest-intro');
  suggestForm.append(suggestIntro,
    seedLine,suggestStatus,hintList,hintActions);
  suggestDialog.append(suggestForm);
  function countHints(){
    const count=chosen().length;
    hintActions.hidden=!hintList.childElementCount;
    add.disabled=!count;add.textContent=count?'Добавить в список ниш: '+count:'Добавить в список ниш';
    picked.textContent=!count?'Ничего не отмечено':count>MANY?`Отмечено: ${count}. За один поиск лучше брать до ${MANY} тем: ИИ проверит их точнее.`:'Отмечено: '+count;
    for(const group of hintList.children){
      const free=[...group.querySelectorAll('input:not(:disabled)')],toggle=group.querySelector('.niche-hints-all');
      toggle.hidden=!free.length;toggle.textContent=free.length&&free.every(input=>input.checked)?'Снять все':'Отметить все';
    }
  }
  function showHints(items){
    const present=new Set(queries(words.value).map(line=>line.toLowerCase()));
    hintList.replaceChildren();
    for(const [id,[title,note]] of Object.entries(hintGroups)){
      const own=items.filter(item=>(item.group??'more')===id);
      if(!own.length)continue;
      const group=node('section',undefined,'niche-hints'),heading=node('header'),caption=node('div'),grid=node('div',undefined,'niche-hints-grid');
      caption.append(node('h3',title),node('small',note));
      const toggle=button('Отметить все',()=>{
        const free=[...grid.querySelectorAll('input:not(:disabled)')],on=!free.every(input=>input.checked);
        for(const input of free)input.checked=on;
        countHints();
      },'niche-hints-all');
      heading.append(caption,toggle);
      for(const item of own){
        const label=node('label',undefined,'niche-hint-item'),box=node('input');
        box.type='checkbox';box.value=item.query;
        label.append(box,node('span',item.query));
        if(present.has(item.query.toLowerCase())){box.checked=box.disabled=true;label.append(node('small','уже в списке'));}
        grid.append(label);
      }
      group.append(heading,grid);hintList.append(group);
    }
    hintList.scrollTop=0;countHints();
  }
  hintList.onchange=countHints;countHints();
  suggestForm.onsubmit=async event=>{
    event.preventDefault();
    if(suggestButton.disabled)return;
    suggestButton.disabled=true;suggestButton.textContent='Подбираю…';
    showHints([]);suggestStatus.textContent='';
    try{
      const response=await api('/niches/suggest',{seed:seed.value,language:language.value});
      if(response.seed&&response.seed!==seed.value.trim()){
        suggestStatus.textContent=`Ищем ${languages[language.value][1]}: «${seed.value.trim()}» → «${response.seed}».`;seed.value=response.seed;
      }
      showHints(response.suggestions);
      if(!response.suggestions.length)suggestStatus.textContent='YouTube ничего не подсказал. Попробуйте тему короче: одно-два слова.';
    }catch(error){suggestStatus.textContent=error.message;}
    finally{suggestButton.disabled=false;suggestButton.textContent='Подобрать';}
  };
  const galleryDialog=addDialog(screen,'Галерея хитов');
  const gallery=node('div',undefined,'niche-gallery');
  const galleryMore=button('Показать ещё',()=>appendGallery());
  galleryDialog.append(gallery,galleryMore);

  const isFind=item=>item?.options?.kind==='find',isMarkets=item=>item?.options?.kind==='markets',isStyle=item=>item?.options?.kind==='style';
  const findTitle=item=>item.keywords.join(', ')+' — '+item.options.languages.map(code=>languages[code]?.[0]??code).join(', ');
  const findQueries=item=>(item.activity?.log??[]).map(entry=>/^Ищу на \S+: (.+)$/.exec(entry.message)?.[1]).filter(Boolean);
  async function showFinds(item){
    channels.show(scopeOf(item));
    await channels.load();openTab('channels');
  }

  const plain=item=>!isFind(item)&&!isMarkets(item)&&!isStyle(item);
  function scopeOf(item){
    const when=new Date(item.created_at).toLocaleDateString('ru-RU',{day:'numeric',month:'short'});
    if(isFind(item))return {id:item.id,when,title:findTitle(item),whole:item.keywords.length===1?item.keywords[0]:'',queries:findQueries(item),formats:item.options.formats,themes:item.options.themes};
    const names=item.keywords;
    return {id:item.id,when,topic:true,whole:names.length<=MANY_QUERIES?names.join(', '):'',title:names.slice(0,2).join(', ')+(names.length>2?` и ещё ${names.length-2}`:''),
      queries:[...names,...(item.results?.['Микрониши']??[]).map(entry=>entry['Микрониша'])]};
  }
  // The found channels of the shown search as cards with filters.
  function openCards(){channels.show(scopeOf(job),filter);openTab('channels');}
  function jobPath(id){return '/niches/jobs/'+encodeURIComponent(id);}
  function showError(error,target=status){
    if(disposed)return;
    if(target===status&&tab==='find'){find.say(error.message);return;}
    if(target===status&&tab==='markets'){markets.say(error.message);return;}
    if(target===status&&tab==='style'){style.say(error.message);return;}
    if(target===status&&wide.has(tab))target=availability;   // the form with its own line is not on this screen
    target.textContent=error.status===404?'Перезапустите программу, чтобы загрузить сервер поиска ниш.':error.message;
    target.scrollIntoView({block:'nearest'});
    if(target===status)formError=target.textContent;
  }
  // An answer to the old words must not stay under the new ones.
  function dropError(){if(formError&&status.textContent===formError)status.textContent='';formError='';}

  function setKey(info){
    remoteKey=info;
    apiLabel.textContent=!info.niche_key_configured?'Нет ключа YouTube':info.verified===false?'Ключ YouTube сохранён':'YouTube подключён';
    apiLabel.title=info.key_suffix?'Ключ заканчивается на '+info.key_suffix:'';
    apiLabel.dataset.state=!info.niche_key_configured?'none':info.verified===false?'saved':'ready';
    keyRemove.disabled=!info.niche_key_configured;
    banner.hidden=info.niche_key_configured;
  }

  async function config(){
    try{
      const info=await api('/niches/settings');
      if(!disposed){setKey(info);availability.textContent='';}
    }catch(error){showError(error,availability);}
  }

  async function updateKey(save){
    if(keySave.disabled)return;
    keySave.disabled=true;keyRemove.disabled=true;
    keyStatus.textContent=save?'Проверяю ключ…':'Удаляю ключ…';
    try{
      const info=await api('/niches/settings/'+(save?'check':'remove'),save?{key:keyInput.value}:{});
      setKey(info);
      keyInput.value='';
      keyStatus.textContent=info.message;
    }catch(error){keyStatus.textContent=error.message;}
    finally{keySave.disabled=false;keyRemove.disabled=!remoteKey.niche_key_configured;}
  }

  async function submit(path,payload,previous){
    if(busy||running)return;
    busy=true;updateControls();
    try{
      const {job_id}=await api(path,payload);
      if(disposed)return;
      const finding=path==='/niches/explore'||isFind(previous),studying=path==='/niches/style'||isStyle(previous),checking=studying||path==='/niches/markets'||isMarkets(previous);
      if(previous&&!finding&&!checking)applyDraft(previous.keywords.join('\n'),previous.options);
      running={id:job_id,state:'queued'};
      logSequence++;
      if(!finding&&!checking){job=null;filter='';sort={};status.textContent='Поиск в очереди';}   // the tables of the last topic stay
      if(!checking)openTab(finding?'find':'log');
      else if(previous)(studying?openStyle:openMarkets)(previous.options.channel);
      void loadHistory();
      void watch(job_id);
    }catch(error){showError(error);}
    finally{busy=false;updateControls();}
  }

  async function watch(id){
    const ticket=++version;
    clearTimeout(timer);
    try{
      const next=await api(jobPath(id));
      if(disposed||ticket!==version)return;
      running=active.has(next.state)?next:null;
      if(isFind(next)){
        updateControls();updateTabs();
        if(!running&&next.state!=='done')find.say(next.message);
      }else if(isMarkets(next)){
        updateControls();updateTabs();
        if(markets.channel()===next.options.channel){
          if(running)void markets.refresh();
          else{await markets.finish();if(next.state!=='done')markets.say(next.message);}
        }
      }else if(isStyle(next)){
        updateControls();updateTabs();
        if(!running&&style.channel()===next.options.channel){await style.finish();if(next.state!=='done')style.say(next.message);}
      }else if(!job||job.id===id){
        if(!job)useLimits(next.options);
        job=next;
        status.textContent=next.message||(next.state==='done'?'Поиск завершён':'Поиск в очереди');
        if(next.state==='done')channels.show(scopeOf(next));       // «Каналы» opens on what has just been found
        if(next.state==='done'&&topicTab==='log')topicTab='niches';
        if(next.state==='done'&&searchTab==='log')searchTab='niches';
        if(next.state==='done'&&tab==='log')tab='niches';
        if(wide.has(tab)){updateControls();updateTabs();}else render();
      }
      if(next.state==='done'&&isFind(next)&&tab==='find')void showFinds(next);
      else if(!active.has(next.state)&&!isMarkets(next)&&!isStyle(next))void channels.load();   // a stopped search has saved the languages it had finished
      if(running)timer=setTimeout(()=>void watch(id),1200);
      else void loadHistory();
      updateControls();
    }catch(error){
      if(ticket!==version||disposed)return;
      showError(error);
      if(running)timer=setTimeout(()=>void watch(id),3500);
    }
  }

  async function loadHistory(restore=false){
    try{
      const data=await api('/niches/history');
      if(disposed)return;
      history=data.jobs;
      channels.searches(history.filter(item=>item.state==='done'&&(isFind(item)||plain(item))).map(scopeOf));
      if(restore&&!job&&!running&&history.length){
        const latest=history[0],topic=history.find(item=>!item.options?.kind);
        if(active.has(latest.state)){
          running=latest;
          if(isMarkets(latest))openMarkets(latest.options.channel);else if(isStyle(latest))openStyle(latest.options.channel);else tab=isFind(latest)?'find':'log';
          void watch(latest.id);
        }else if(topic)await openSaved(topic.id,false);
      }
      if(tab==='history')render();
      else updateTabs();
    }catch(error){showError(error);}
  }

  async function openSaved(id,select=true){
    const sequence=++logSequence;
    try{
      const saved=await api(jobPath(id));
      if(disposed||sequence!==logSequence)return;
      if(isFind(saved)){await showFinds(saved);return;}
      if(isMarkets(saved)){openMarkets(saved.options.channel);return;}
      if(isStyle(saved)){openStyle(saved.options.channel);return;}
      job=saved;filter='';sort={};cardLimit=6;useLimits(saved.options);
      if(select&&saved.state==='done')channels.show(scopeOf(saved));
      if(select)tab='niches';
      status.textContent=saved.message||'';titleNote.textContent='';
      render();
    }catch(error){showError(error);}
  }

  function openTab(id){
    tab=id;render();
    if(id==='history')void loadHistory();
    if(id==='watch'&&watchStale&&!watchBusy)void changeWatch('refresh',{});
    tabButtons[id]?.focus();
  }

  function rows(id,niche=filter){
    if(id==='watch')return watched;
    const items=job?.results?.[sheets[id]]??[];
    if(id==='niches')return items;
    const includes=entry=>!niche||(entry['_Запросы']??String(entry['Ниши']??'').split(/,\s*/)).includes(niche);
    const young=view.young_days,fresh=view.max_age;
    const within=(age,limit)=>typeof age!=='number'||age<=limit;
    // An old channel that came back to life is a breakout too: the age limit is only about newcomers.
    if(id==='fresh')return items.filter(entry=>includes(entry)&&(entry['Тип']==='ожил'||within(entry['Возраст, дн.'],fresh)));
    if(id==='young')return items.filter(entry=>includes(entry)&&within(entry['Возраст, дн.'],young));
    const ages=new Map((job?.results?.['Все каналы']??[]).flatMap(entry=>[[entry['Канал'],entry['Возраст, дн.']],[entry['Ссылка на канал'],entry['Возраст, дн.']]]));
    const byForce=key=>(a,b)=>(b[key]??0)-(a[key]??0);
    const cutoff=Date.now()-view.hit_max_age*86400000;
    return items.filter(entry=>(!niche||entry['Ниша']===niche)&&within(ages.get(entry['Ссылка на канал']??entry['Канал']),young)
      && !(Date.parse(entry['Дата'])<cutoff)).sort((a,b)=>byForce('Просм./день')(a,b)||byForce('× к медиане канала')(a,b));
  }

  function setFilter(value,drill=false){
    filter=value;cardLimit=6;
    if(drill)tab='young';
    render(tab==='niches'&&!drill);
  }

  function updateControls(){
    start.disabled=busy||Boolean(running);
    stop.disabled=!running||running.state==='cancelling';
    const state=running??job;
    const value=state?.progress??0,active=Boolean(running);
    progressPanel.hidden=!state||wide.has(tab)&&!active;stop.hidden=!active;
    find.lock(busy||active);markets.lock(busy||active);style.lock(busy||active);
    progressPanel.classList.toggle('is-running',active);progressPanel.classList.toggle('is-done',!active&&state?.state==='done');
    progressPanel.classList.toggle('is-failed',['error','cancelled'].includes(state?.state));
    progressFill.style.width=(active?Math.max(value,3):state?.state==='done'?100:value)+'%';
    progress.setAttribute('aria-valuenow',String(value));
    const steps=state?.activity?.steps??{};
    const pair=(title,step)=>step?`${title}: ${step[0]} из ${step[1]}`:'';
    if(active){
      progressStep.textContent=(state.message||'Поиск идёт…')+` · ${value}%`;
      progressCounts.textContent=[pair('Языки',steps.markets),pair('Ролики',steps.videos),pair('Запросы',steps.markets||steps.videos?null:steps.search),pair('Каналы',steps.channels)].filter(Boolean).join(' · ');
    }else if(state?.state==='done'){
      const paid=(state.activity?.log??[]).map(item=>item.message).find(text=>text.startsWith('Проверка темы'));
      const take=rows('niches','').filter(entry=>String(entry['Вердикт']||'').toUpperCase()==='БРАТЬ').length;
      progressStep.textContent=`Стоит брать ниш: ${take} из ${rows('niches','').length}`+(job?.results?.['Микрониши']&&!microSkipped()?`. Растущих микрониш рядом: ${microRows().length}`:'');
      progressCounts.textContent=paid??'';
    }else{
      progressStep.textContent=state?.message||({error:'Поиск завершился с ошибкой',cancelled:'Поиск остановлен'}[state?.state]||'');
      progressCounts.textContent=[pair('Запросы',steps.search),pair('Каналы',steps.channels)].filter(Boolean).join(' · ');
    }
    translateTitles.hidden=!untranslated();
    abroadButton.hidden=job?.state!=='done'||!nicheOf(filter);
    cardsButton.hidden=job?.state!=='done'||!job.results?.[sheets.fresh]?.length;
    galleryButton.textContent=filter?'Галерея этой ниши':'Галерея хитов';galleryButton.disabled=!rows('hits').length;
  }

  function updateTabs(){
    for(const [id,control] of Object.entries(tabButtons)){
      const counted=['fresh','hits','young','channels','watch','history'].includes(id);
      const count=id==='history'?history.length:id==='channels'?channels.count():rows(id).length;
      control.textContent=labels[id];
      if(counted){control.append(node('span',number.format(count),'niche-count'));control.setAttribute('aria-label',labels[id]+' ('+count+')');}
      control.setAttribute('aria-pressed',String(tab===id||id===cameFrom&&['markets','style'].includes(tab)));
    }
    searchButton.setAttribute('aria-pressed',String(inSearch()||['markets','style'].includes(tab)&&(cameFrom==='find'||!wide.has(cameFrom))));
    modes.hidden=!inSearch();
    modeButtons.find.setAttribute('aria-pressed',String(tab==='find'));modeButtons.topic.setAttribute('aria-pressed',String(!wide.has(tab)));
  }

  function updateFilter(){
    const names=[...rows('niches').map(entry=>entry['Ниша (запрос)']),...microRows().map(entry=>entry['Микрониша'])];
    selection.replaceChildren(new Option('Все ниши',''),...names.map(name=>new Option(name,name)));
    selection.value=filter;filterField.hidden=names.length<2;filterBar.hidden=!job||wide.has(tab)||tab==='log';
    // The only niche needs no choice: its proofs are shown at once.
    const own=rows('niches'),focus=own.find(entry=>entry['Ниша (запрос)']===filter)??(tab==='niches'&&own.length===1&&!filter?own[0]:undefined);
    details.replaceChildren();
    if(focus&&!wide.has(tab)){
      details.append(node('h2',focus['Ниша (запрос)']));
      const facts=factLine(focus),proof=evidence(focus);
      if(facts)details.append(node('p',facts));
      if(focus['На кого смотреть'])details.append(node('p','На кого смотреть — '+focus['На кого смотреть']));
      details.append(...outlookParts(focus,proofs));
      if(!focus['Срок жизни']&&microSkipped())details.append(node('p','Срок жизни и запас тем не определены: '+microSkipped()+'.'));
      if(proof)details.append(node('h3','Ролики новичков, на которых основан вывод'),proof);
      details.append(node('p','Слова хитов — '+(focus['Частые слова (выстрелившие)']||'—')),
        node('p','Шаблоны заголовков — '+(focus['Шаблоны заголовков']||'—')));
    }
    for(const row of content.querySelectorAll('[data-niche]')){
      const selected=row.dataset.niche===filter;
      row.classList.toggle('is-selected',selected);
      row.querySelector('button')?.setAttribute('aria-pressed',String(selected));
    }
  }

  function render(keepTable=false){
    const apart=wide.has(tab);
    if(inSearch())searchTab=tab;
    if(!apart)topicTab=tab;
    form.hidden=tabs.hidden=apart;grid.classList.toggle('is-wide',apart);content.classList.toggle('is-plain',['channels','find','markets','style','history'].includes(tab));
    shown.textContent=!apart&&job?.state==='done'?'Поиск от '+date(job.created_at)+', ролики '+languages[job.options?.language??'ru'][1]:'';
    updateControls();
    updateTabs();
    if(!keepTable){
      if(tab==='channels'){
        if(content.firstChild!==channels.element)content.replaceChildren(channels.element);
        channels.render();
      }else if(tab==='markets'){
        if(content.firstChild!==markets.element)content.replaceChildren(markets.element);
        markets.draw();
      }else if(tab==='style'){
        if(content.firstChild!==style.element)content.replaceChildren(style.element);
        style.draw();
      }else if(tab==='find'){
        if(content.firstChild!==find.element)content.replaceChildren(find.element);
        find.render();
      }else if(tab==='history')renderHistory();
      else if(tab==='log')renderLog();
      else if(tab==='watch')renderWatch();
      else{renderTable();if(tab==='fresh')renderBreakouts();}
    }
    updateFilter();
    renderMicro();
  }

  function microRows(){return job?.results?.['Микрониши']??[];}
  // A found niche as the check of other languages wants it. Without a name it is the whole search, unless that is a set of different themes.
  const MANY_QUERIES=5;
  function nicheOf(name){
    const queries=job?.keywords??[];
    if(!name&&(!queries.length||queries.length>MANY_QUERIES))return null;
    const micro=microRows().find(entry=>entry['Микрониша']===name),own=rows('niches','').filter(entry=>name?entry['Ниша (запрос)']===name:true);
    const proofs=(micro?[micro]:own).flatMap(entry=>entry['_Доказательства']??[]),hits=(job.results?.[sheets.hits]??[]).filter(entry=>!name||entry['Ниша']===name);
    return {name:name||queries.join(', '),language:job.options?.language??'ru',queries:micro?[micro['Запрос для поиска']].filter(Boolean):name?[name]:queries,
      videos:[...new Set([...proofs,...hits].map(entry=>entry['Название']).filter(Boolean))].slice(0,12)};
  }
  function microSkipped(){return rows('niches','').find(entry=>entry['_Микрониши'])?.['_Микрониши'];}

  // Russian translations of foreign titles, kept by the server with the search.
  const inRussian=title=>job?.activity?.titles?.[title];
  function untranslated(){
    if(job?.state!=='done'||(job.options?.language??'ru')==='ru')return 0;
    const inner=(name,key)=>(job.results?.[name]??[]).flatMap(entry=>(entry[key]??[]).map(item=>item['Название']));
    const titles=[...inner('Микрониши','_Доказательства'),...inner('Ниши','_Доказательства'),...inner(sheets.fresh,'_Хиты'),
      ...(job.results?.[sheets.hits]??[]).map(entry=>entry['Название'])];
    return new Set(titles.filter(title=>title&&!russian(title)&&!inRussian(title))).size;
  }
  async function loadTitles(){
    const id=job?.id;
    if(!id)return;
    translateTitles.disabled=true;translateTitles.textContent='Перевожу названия…';
    try{
      const reply=await api(jobPath(id)+'/translate',{});
      if(disposed||job?.id!==id)return;
      job.activity={...job.activity,titles:reply.titles};titleNote.textContent='';render();
    }catch(error){if(job?.id===id)showError(error,titleNote);}
    finally{translateTitles.disabled=false;translateTitles.textContent='Перевести названия на русский';}
  }
  function withRussian(item,title){
    const text=inRussian(title);
    if(text)item.append(node('span',text,'niche-ru'));
    return item;
  }

  function factLine(entry){
    const known=value=>value!==undefined&&value!==null&&value!=='';
    return [
      known(entry['Новички с хитом'])&&'Новичков с хитом: '+entry['Новички с хитом'],
      known(entry['Хитов новичков за 30 дней'])&&'Хитов за 30 дней: '+entry['Хитов новичков за 30 дней'],
      known(entry['Первый хит на ролике №'])&&'Первый хит обычно на ролике № '+entry['Первый хит на ролике №'],
      known(entry['Длина хитов, мин'])&&'Длина хитов: около '+entry['Длина хитов, мин']+' мин',
      known(entry['Обычный новичок, просмотров'])&&'Лучший ролик обычного новичка: '+format(entry['Обычный новичок, просмотров'])
    ].filter(Boolean).join(' · ');
  }

  const proofs=items=>evidence({'_Доказательства':items});
  function evidence(entry){
    const items=(entry['_Доказательства']??[]).map(item=>[item,youtube(item['Ссылка на видео'])]).filter(([,target])=>target?.id);
    if(!items.length)return null;
    const holder=node('div',undefined,'niche-proof');
    for(const [item,target] of items){
      const age=item['Возраст, дн.'],subs=item['Подписчики канала'];
      const card=link(undefined,target.href,true);card.className='niche-hit';card.title=item['Название'];
      const image=node('img');image.src='/api/niches/preview/'+target.id;image.alt='';image.loading='lazy';image.width=480;image.height=270;
      card.append(image,node('strong',item['Название']));
      withRussian(card,item['Название']).append(
        node('span',item['Канал']+(typeof age==='number'?' · каналу '+age+' дн.':'')+(typeof subs==='number'?' · '+format(subs)+' подп.':''),'niche-hit-channel'),
        node('small',format(item['Просмотры'])+' просмотров'+(item['Дата']?' · '+new Date(item['Дата']).toLocaleDateString('ru-RU'):'')));
      if(item['Пометка'])card.append(node('small',item['Пометка'],'week-times'));
      holder.append(card);
    }
    return holder;
  }

  function renderMicro(){
    const items=microRows().filter(entry=>!filter||entry['Микрониша']===filter||(entry['_Рядом']??[]).includes(filter));
    micro.replaceChildren();
    micro.hidden=tab!=='niches'||job?.state!=='done'||!job.results?.['Микрониши'];
    if(micro.hidden)return;
    micro.append(node('h2','Микрониши, где растут новички'));
    if(!items.length&&microSkipped()){
      micro.append(node('p','Микрониши не искались: '+microSkipped()+'. Остальной результат от этого не зависит.'));
      return;
    }
    if(!items.length){
      micro.append(node('p','Рядом с '+(filter?'этой нишей':'вашими запросами')+' не нашлось темы, где растут сразу несколько новых каналов. Попробуйте период «Год» или соседние запросы.'));
      return;
    }
    micro.append(node('p','Темы собраны по хитам молодых каналов, и каждая проверена отдельным поиском на YouTube.','niche-micro-note'));
    for(const entry of items){
      const card=node('article',undefined,'niche-micro-card');card.dataset.microVerdict=entry['Вердикт'];
      const heading=node('header');
      heading.append(node('span',entry['Вердикт'],'niche-badge'),node('h3',entry['Микрониша']));
      card.append(heading,node('p',entry['Почему']));
      const line=(title,text)=>{if(!text)return;const item=node('p');item.append(node('b',title+': '),document.createTextNode(text));card.append(item);};
      line('Чем цепляет',entry['Чем цепляет']);
      card.append(node('p',factLine(entry),'niche-facts'));
      line('На кого смотреть',entry['На кого смотреть']);
      line('Риски',entry['Риски']);
      card.append(...outlookParts(entry,proofs));
      const proof=evidence(entry);if(proof)card.append(proof);
      if(entry['Идеи роликов']){
        const ideas=node('details'),list=node('ul');
        for(const idea of entry['Идеи роликов'].split('\n'))list.append(withRussian(node('li',idea),idea));
        ideas.append(node('summary','Идеи роликов от ИИ'),list);card.append(ideas);
      }
      const deeper=button('Искать глубже: '+entry['Запрос для поиска'],()=>{
        words.value=entry['Запрос для поиска'];language.value=job?.options?.language??'ru';void submit('/niches/search',collect());
      });
      deeper.disabled=busy||Boolean(running);
      const year=entry['Вердикт']==='мало данных'&&period.value!=='year'&&button('Искать за год',()=>{
        words.value=entry['Запрос для поиска'];language.value=job?.options?.language??'ru';period.value='year';void submit('/niches/search',collect());
      });
      if(year)year.disabled=deeper.disabled;
      const actions=node('div',undefined,'niche-actions');
      const abroad=button('Проверить на других языках',()=>openMarkets(nicheOf(entry['Микрониша'])));
      abroad.setAttribute('aria-label','Проверить на других языках: '+entry['Микрониша']);
      actions.append(deeper,...(year?[year]:[]),abroad,button('Все каналы этой темы',()=>setFilter(entry['Микрониша'],true)));
      card.append(actions);micro.append(card);
    }
    if(!filter)micro.append(node('h2','Ваши запросы'));
  }

  function kindCard(entry){
    const target=youtube(entry['Ссылка на канал']),card=node('article',undefined,'niche-micro-card');
    card.dataset.kind=entry['Тип'];
    const heading=node('header'),title=node('h3');
    title.append(target?link(entry['Канал'],target.href,true):document.createTextNode(entry['Канал']));
    heading.append(node('span',entry['Тип'],'niche-badge'),title);
    const known=(key,text)=>typeof entry[key]==='number'&&text(format(entry[key]));
    const facts=[
      known('Просм./день с запуска',value=>value+(entry['Тип']==='ожил'?' просмотров в день за 2 месяца':' просмотров в день с запуска')),
      known('Подписчики',value=>value+' подписчиков'),
      known('Просм. на подписчика',value=>'лучший ролик: '+value+' просмотров на подписчика'),
      entry['Сейчас']&&'сейчас '+entry['Сейчас'],
      known('Подписчиков в день',value=>'прирост '+value+' подписчиков в день (замер за '+entry['Рост за, дн.']+' дн.)')
    ].filter(Boolean).join(' · ');
    card.append(heading,node('p',entry['Почему взлетел']),node('p',facts,'niche-facts'));
    if(entry['Хитов по теме']===0)card.append(node('p','Хиты этого канала на другие темы: к вашему запросу он не засчитан.','niche-facts'));
    if(entry['Продаёт товары'])card.append(node('p','Похоже, канал что-то продаёт: его успех сложно повторить.','niche-facts'));
    const proof=evidence({'_Доказательства':(entry['_Хиты']??[]).map(item=>({...item,'Канал':entry['Канал']}))});
    if(proof)card.append(proof);
    const id=target?.href.split('/').pop(),actions=node('div',undefined,'niche-actions');
    const on=watched.some(item=>item['_id']===id);
    const follow=button(on?'★ Слежу':'☆ Следить',()=>void changeWatch(on?'remove':'add',on?{id}:{channel:id}));
    follow.disabled=watchBusy||!id;follow.setAttribute('aria-pressed',String(on));
    actions.append(follow);
    if(id)actions.append(button('Как это сделано',()=>openStyle(id)),button('На других языках',()=>openMarkets(id)));
    card.append(actions);
    return card;
  }

  function renderBreakouts(){
    const items=rows('fresh').filter(entry=>entry['Тип']);
    if(watchNote)content.prepend(node('p',watchNote,'niche-micro-note'));
    const young=view.young_days,limit=view.max_age;
    const beyond=(job?.results?.[sheets.fresh]??[]).filter(entry=>entry['Тип']&&entry['Тип']!=='ожил'&&entry['Возраст, дн.']>limit&&entry['Возраст, дн.']<=young).length;
    const block=node('div',undefined,'niche-cards');
    if(beyond){
      const line=node('p',`Ещё взлетевших старше ${limit} дн.: ${beyond}. `,'niche-micro-note');
      line.append(button('Показать и их',()=>{view.max_age=young;render();}));
      block.append(line);
    }
    for(const entry of items.slice(0,cardLimit))block.append(kindCard(entry));
    if(items.length>cardLimit)block.append(button('Показать ещё каналы',()=>{cardLimit+=12;render();}));
    if(block.childElementCount)content.prepend(block);
  }

  function takeWatch(data){watched=data.channels;watchStale=Boolean(data.stale);week=data.week??null;similar=data.similar??[];}
  async function changeWatch(action,payload){
    if(watchBusy)return;
    watchBusy=true;watchNote=action==='remove'?'':'Загружаю данные канала…';
    if(action==='refresh')watchNote='Обновляю каналы…';
    const redraw=()=>{if(tab==='channels'){channels.stars();updateTabs();}else render();};
    redraw();
    try{
      const data=await api('/niches/watch/'+action,payload);
      if(disposed)return;
      // A channel starred in the catalogue is asked about when the section is opened.
      takeWatch(data);if(action==='refresh'||tab==='watch')watchStale=false;
      watchNote=data.message||(action==='add'?'Канал добавлен в раздел «Слежу».':'');
    }catch(error){watchNote=error.status===404?'Перезапустите программу, чтобы следить за каналами.':error.message;watchStale=false;}
    finally{watchBusy=false;if(!disposed)redraw();}
  }

  async function loadWatch(){
    try{
      const data=await api('/niches/watch');
      if(disposed)return;
      takeWatch(data);updateTabs();channels.stars();
    }catch{}   // an older server without the list: the rest of the screen must work
  }

  // Built once: the screen is redrawn during a search, and the typed address must survive it.
  const watchForm=node('form',undefined,'niche-watch-form'),watchInput=node('input');
  watchInput.type='text';watchInput.maxLength=300;watchInput.required=true;watchInput.placeholder='https://www.youtube.com/@канал';
  const watchSave=node('button','Добавить','primary');watchSave.type='submit';
  const watchRefresh=button('Обновить сейчас',()=>void changeWatch('refresh',{}));
  watchForm.append(field('Ссылка на канал или на его ролик',watchInput),watchSave,watchRefresh);
  watchForm.onsubmit=async event=>{
    event.preventDefault();
    const before=watched.length;
    await changeWatch('add',{channel:watchInput.value});
    if(watched.length>before)watchInput.value='';
  };

  function renderWatch(){
    renderTable();
    if(!watched.length)content.replaceChildren(node('p','Пока пусто. Нажмите «Следить» у канала в разделе «Каналы» или добавьте его по ссылке.'));
    const focused=document.activeElement===watchInput;
    watchSave.disabled=watchBusy;watchRefresh.disabled=watchBusy||!watched.length;
    const note=node('p',watchNote||'Каналы, за которыми вы следите: растут ли подписчики и просмотры, что вышло за неделю. Числа обновляются раз в день, когда вы открываете этот раздел. Прирост появится со второго дня.','niche-micro-note');
    note.setAttribute('role','status');
    content.prepend(watchForm,note);
    if(week&&watched.length)note.after(weekBlock({data:week,similar,cards:proofs,busy:watchBusy,follow:id=>void changeWatch('add',{channel:id})}));
    if(focused)watchInput.focus();
  }

  function wrapTable(table,label){
    const holder=node('div',undefined,'niche-table');
    holder.setAttribute('role','region');holder.setAttribute('aria-label',label);holder.tabIndex=0;
    holder.append(table);
    return holder;
  }

  function renderTable(){
    const items=rows(tab);
    if(!items.length){content.replaceChildren(node('p',job?.state==='done'?'Подходящих результатов нет.':'Результаты появятся после поиска.'));return;}
    const table=node('table'),head=table.createTHead().insertRow(),body=table.createTBody();
    const order=sort[tab];
    const known=columns[tab].map(col=>Array.isArray(col)?col:[col,col]),names=new Map(known);
    let wide=false;try{wide=localStorage.getItem('frameforge.niche.columns')==='all';}catch{}
    const share=new Map(mainColumns[tab]);
    const fields=wide?known:[...share.keys()].map(key=>[key,names.get(key)]);
    let widths={};try{widths=JSON.parse(localStorage.getItem('frameforge.niche.widths')||'{}');}catch{}
    const saved=widths[tab]||{};
    const colgroup=node('colgroup');table.prepend(colgroup);table.classList.add('niche-fixed');table.classList.toggle('niche-compact',!wide);
    const fit=()=>{if(wide)table.style.width=[...colgroup.children].reduce((sum,col)=>sum+parseInt(col.style.width),0)+'px';};
    for(const [key,label] of fields){
      const col=node('col');col.style.width=!wide?share.get(key)+'%':(saved[key]||(key==='Вердикт'?100:key==='Ниша (запрос)'?170:key==='Почему'?340:/Рядом|Шаблон|слова|Риски|На кого|Название|Канал|видео в выдаче/i.test(key)?240:130))+'px';colgroup.append(col);
      const cell=node('th');cell.scope='col';
      const grip=node('span',undefined,'niche-grip');grip.title='Потяните, чтобы изменить ширину. Двойной клик — сброс';
      grip.onclick=event=>event.stopPropagation();
      grip.ondblclick=event=>{event.stopPropagation();delete saved[key];widths[tab]=saved;try{localStorage.setItem('frameforge.niche.widths',JSON.stringify(widths));}catch{}render();};
      grip.onpointerdown=event=>{
        event.preventDefault();event.stopPropagation();grip.setPointerCapture(event.pointerId);
        const x0=event.clientX,w0=parseInt(col.style.width);
        grip.onpointermove=move=>{col.style.width=Math.max(50,Math.min(800,w0+move.clientX-x0))+'px';fit();};
        grip.onpointerup=()=>{grip.onpointermove=grip.onpointerup=null;saved[key]=parseInt(col.style.width);widths[tab]=saved;
          try{localStorage.setItem('frameforge.niche.widths',JSON.stringify(widths));}catch{}};
      };
      if(order?.key===key)cell.setAttribute('aria-sort',order.desc?'descending':'ascending');
      cell.append(button(label,()=>{
        sort[tab]={key,desc:order?.key===key&&!order.desc};
        render();
        content.querySelector('[aria-sort] button')?.focus();
      }));
      if(wide)cell.append(grip);
      head.append(cell);
    }
    fit();
    if(order){
      const {key,desc}=order;
      items.slice().sort((a,b)=>{
        const x=a[key],y=b[key];
        return (desc?-1:1)*(typeof x==='number'&&typeof y==='number'?x-y:collator.compare(x??'',y??''));
      }).forEach(addRow);
    }else items.forEach(addRow);
    const more=button(wide?'Только главные колонки':'Все колонки: '+known.length,()=>{
      try{localStorage.setItem('frameforge.niche.columns',wide?'main':'all');}catch{}
      renderTable();if(tab==='fresh')renderBreakouts();if(tab==='watch')renderWatch();
      content.querySelector('.niche-columns')?.focus();
    },'niche-columns');
    content.replaceChildren(more,wrapTable(table,'Таблица '+labels[tab]));

    function addRow(entry){
      const row=body.insertRow();
      const target=youtube(entry[tab==='hits'?'Ссылка на видео':'Ссылка на канал']);
      if(tab==='niches'){
        row.dataset.niche=entry['Ниша (запрос)'];
        row.dataset.verdict=entry['Вердикт'];
        // The page moves after the first click, so the second one may land on a neighbour: the first decides.
        row.onclick=event=>{if(event.detail<2){clickedNiche=row.dataset.niche;setFilter(clickedNiche);}};
        row.ondblclick=()=>setFilter(clickedNiche||row.dataset.niche,true);
      }else if(target){
        row.ondblclick=event=>{if(!event.target.closest('a'))window.open(target.href,'_blank','noopener,noreferrer');};
      }
      for(const [key] of fields){
        const cell=row.insertCell();cell.dataset.label=names.get(key);
        if(tab==='niches'&&key==='Ниша (запрос)')cell.append(button(entry[key],()=>{}));   // the row answers the click
        else if(target&&key===(tab==='hits'?'Название':'Канал')){
          cell.append(link(entry[key],target.href,true));
          if(tab==='hits')withRussian(cell,entry[key]);
          if(tab==='watch'){
            const drop=button('Убрать',()=>void changeWatch('remove',{id:entry['_id']}),'niche-drop');
            drop.setAttribute('aria-label','Не следить: '+entry[key]);drop.disabled=watchBusy;
            const check=button('На других языках',()=>openMarkets(entry['_id']),'niche-check-markets');
            check.setAttribute('aria-label','На других языках: формат канала '+entry[key]);const made=button('Как это сделано',()=>openStyle(entry['_id']),'niche-check-markets');
            made.setAttribute('aria-label','Как сделаны ролики канала '+entry[key]);cell.append(check,made,drop);
          }
        }
        else if(((tab==='young'&&key==='Лучшее видео в выдаче')||(tab==='watch'&&key==='Лучший за 14 дней'))&&entry[key]&&youtube(entry['Ссылка на видео'])){
          cell.append(link(entry[key],youtube(entry['Ссылка на видео']).href,true));
          if(tab==='young')withRussian(cell,entry[key]);
        }else{const text=String(format(entry[key])??'');if(key==='Почему'&&!entry[key])cell.textContent='Оценка по старым правилам — повторите поиск.';else if(key==='Почему'||key==='Риски'||key==='Рядом растёт')cell.textContent=text;else if(text.length>40){const clip=node('div',text,'niche-clip');cell.title=text;cell.append(clip);}else cell.textContent=text;}
      }
    }
  }

  function renderHistory(){
    if(!history.length){content.replaceChildren(node('p','Поисков пока нет.'));return;}
    const table=node('table'),header=table.createTHead().insertRow(),body=table.createTBody();
    table.classList.add('niche-history');
    for(const title of ['Дата','Ниши','Итог','Действия']){
      const cell=node('th',title);cell.scope='col';header.append(cell);
    }
    for(const item of history){
      const row=body.insertRow(),summary=item.summary,code=item.options?.language??'ru',result=node('td');
      row.insertCell().textContent=date(item.created_at);
      row.insertCell().textContent=isFind(item)?'Подбор: '+findTitle(item):isMarkets(item)?'Другие языки: '+item.keywords.join(', '):isStyle(item)?'Стиль: '+item.keywords.join(', '):item.keywords.join(', ')+(code==='ru'?'':` (${languages[code]?.[0]??code})`);
      row.append(result);
      if(item.state==='done'&&summary&&isFind(item))result.append(node('b','Взлетевших каналов: '+summary.fresh));
      else if(item.state==='done'&&isStyle(item))result.append(node('b','Разобрано роликов: '+(item.activity?.steps?.videos?.[1]??item.options.videos.length)));
      else if(item.state==='done'&&isMarkets(item)){
        const free=summary?.free;
        if(free)result.append(node('b',free.length?'Свободно: '+free.map(code=>languages[code]?.[0]??code).join(', '):'Свободных языков нет'));
        result.append(node('span','Проверено языков: '+item.options.languages.length));
      }
      else if(item.state==='done'&&summary){
        result.append(node('b',summary.take?.length?'Брать: '+summary.take.join(', '):'Явных ниш нет'),
          node('span',`Взлетевших каналов: ${summary.fresh}, хитов: ${summary.hits}`+(summary.sources?.includes('web')?'. Без ключа YouTube':'')));
      }else result.append(node('span',item.state==='done'?'Готово':item.state==='cancelled'?'Остановлен':item.state==='error'?item.message||'Ошибка':'Идёт'));
      const actions=row.insertCell();
      const repeat=button('Повторить',()=>void submit(jobPath(item.id)+'/repeat',{},item));
      repeat.disabled=Boolean(running)||busy;
      actions.append(button('Открыть',()=>void openSaved(item.id)),repeat);
      row.ondblclick=event=>{if(!event.target.closest('button'))void openSaved(item.id);};
    }
    content.replaceChildren(wrapTable(table,'История поиска'));
  }

  function renderLog(){
    const entries=job?.activity?.log??[];
    const clear=button('Очистить журнал',async()=>{
      const id=job?.id;
      if(!id)return;
      try{
        await api(jobPath(id)+'/clear-log',{});
        if(job?.id===id){job.activity.log=[];if(tab==='log')renderLog();}
      }catch(error){showError(error);}
    });
    clear.disabled=!entries.length;
    const list=node('ol',undefined,'niche-log');
    list.setAttribute('aria-label','Журнал поиска');
    for(const entry of entries)list.append(node('li',date(entry.at)+' · '+entry.message));
    content.replaceChildren(clear,list);
    if(!entries.length)list.append(node('li','Записей пока нет.'));
    list.scrollTop=list.scrollHeight;
  }

  function openGallery(niche){
    galleryNiche=niche;galleryOffset=0;gallery.replaceChildren();
    galleryDialog.querySelector('h2').textContent=niche?'Галерея — '+niche:'Галерея хитов';
    appendGallery();galleryDialog.showModal();
  }

  function appendGallery(){
    const items=rows('hits',galleryNiche);
    for(const entry of items.slice(galleryOffset,galleryOffset+40)){
      const target=youtube(entry['Ссылка на видео']);
      if(!target?.id)continue;
      const card=link(undefined,target.href,true);card.className='niche-hit';
      const image=node('img');image.src='/api/niches/preview/'+target.id;image.alt='';image.loading='lazy';
      image.width=480;image.height=270;
      const subs=entry['Подписчики канала'];
      card.append(image,node('strong',entry['Название']));
      withRussian(card,entry['Название']).append(node('span',(entry['Канал']||'Канал неизвестен')+(typeof subs==='number'?' · '+format(subs)+' подписчиков':''),'niche-hit-channel'),node('small',format(entry['Просмотры'])+' просмотров · '+entry['Ниша']));
      gallery.append(card);
    }
    galleryOffset+=40;galleryMore.hidden=galleryOffset>=items.length;
  }

  banner.append(document.createTextNode('Без ключа доступны открытые данные YouTube. Для точных дат и статистики добавьте ключ в '),
    button('Настройках',()=>document.querySelector('#settings-button')?.click()));
  root.append(screen);
  applyDraft(draft.text,draft.settings);render();
  const settingsDialog=document.querySelector('#editor');
  const settingsClosed=()=>{void config();void find.load();};
  settingsDialog?.addEventListener('close',settingsClosed);
  void config();void loadWatch();void loadHistory(true);void channels.load();void find.load();
  return {dispose(){disposed=true;version++;clearTimeout(timer);settingsDialog?.removeEventListener('close',settingsClosed);screen.remove();}};
}
