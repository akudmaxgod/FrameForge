const active=new Set(['queued','running','cancelling']);
const labels={niches:'Ниши',fresh:'Взлетевшие каналы',hits:'Выстрелившие видео',young:'Все новички',watch:'Слежу',history:'История',log:'Журнал'};
const sheets={niches:'Ниши',fresh:'Свежие растущие',hits:'Выстрелившие видео',young:'Все каналы'};
const columns={
  niches:['Вердикт','Ниша (запрос)','Почему','Рядом растёт','Риски',['Новички с хитом','Новичков с хитом'],
    ['Новички с регулярным успехом','Успех повторили'],['Обычный новичок, просмотров','Обычный новичок'],'На кого смотреть',['1. Нет суперконкуренции','Конкуренция'],['2. Новые набирают','Новые'],
    ['3. Старые набирают','Старые'],['Свежих растущих','Взлетели'],'Каналов','Медиана просмотров',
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
const defaults={period:'month',per_query:40,expand:5,min_duration:10,max_age:120,young_days:365,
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

function node(tag,text,cls){
  const item=document.createElement(tag);
  if(text!==undefined)item.textContent=text;
  if(cls)item.className=cls;
  return item;
}

function button(text,action,cls){
  const item=node('button',text,cls);
  item.type='button';
  item.addEventListener('click',action);
  return item;
}

function field(title,input,hint){
  const label=node('label',undefined,input.type==='checkbox'?'niche-check':undefined);
  label.append(node('span',title),input);
  if(hint){label.title=hint;label.append(node('small',hint,'niche-hint'));}
  return label;
}

function link(text,href,external=false){
  const a=node('a',text);
  a.href=href;
  if(external){a.target='_blank';a.rel='noopener noreferrer';}
  return a;
}

function youtube(href){
  try{
    const url=new URL(href);
    if(url.origin!=='https://www.youtube.com')return null;
    const id=url.searchParams.get('v');
    if(url.pathname==='/watch'&&/^[A-Za-z0-9_-]{11}$/.test(id??''))return {href:url.origin+'/watch?v='+id,id};
    if(/^\/channel\/[A-Za-z0-9_-]+$/.test(url.pathname))return {href:url.origin+url.pathname};
  }catch{}
  return null;
}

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
  let disposed=false,timer,version=0,job=null,running=null,tab='niches',filter='',history=[],busy=false;
  let watched=[],watchStale=false,watchBusy=false,watchNote='',cardLimit=6;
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
  const nicheGallery=button('Галерея этой ниши',()=>openGallery(filter));
  filterBar.append(field('Показать нишу',selection),button('Все ниши',()=>setFilter('')),nicheGallery);
  selection.onchange=()=>setFilter(selection.value);
  const tabButtons={};
  for(const [id,label] of Object.entries(labels)){
    tabButtons[id]=button(label,()=>openTab(id));
    tabs.append(tabButtons[id]);
  }
  results.append(shown,filterBar,tabs,micro,content,details);
  grid.append(form,results);
  const headerActions=node('div',undefined,'niche-actions');
  headerActions.append(apiLabel,button('Ключ API',()=>keyDialog.showModal()));
  top.append(node('h1','Поиск ниш'),headerActions);
  screen.append(top,banner,availability,status,grid);

  const words=node('textarea');words.rows=7;words.maxLength=12500;words.dataset.testid='niche-keywords';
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
  const params=node('div',undefined,'niche-params');
  const advanced=node('details');advanced.append(node('summary','Дополнительные параметры'));
  const inputs={period};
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

  function applyDraft(text,options){
    words.value=text;
    for(const [key,input] of Object.entries(inputs)){
      if(input.type==='checkbox')input.checked=Boolean(options[key]);
      else input.value=options[key]??defaults[key];
    }
    collect();
  }

  function collect(){
    draft.text=words.value;
    for(const [key,input] of Object.entries(inputs)){
      draft.settings[key]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;
    }
    try{localStorage.setItem(storageKey,JSON.stringify(draft));}catch{}
    return {...draft.settings,keywords:queries(words.value)};
  }

  const progress=node('div',undefined,'niche-bar');progress.setAttribute('role','progressbar');
  progress.setAttribute('aria-label','Прогресс поиска');progress.setAttribute('aria-valuemin','0');progress.setAttribute('aria-valuemax','100');
  const progressFill=node('i');progress.append(progressFill);
  const progressStep=node('p',undefined,'niche-progress-step'),progressCounts=node('p',undefined,'niche-progress-counts');
  const progressPanel=node('div',undefined,'niche-progress');progressPanel.hidden=true;
  progressPanel.append(progress,progressStep,progressCounts);
  const start=node('button','Найти ниши','primary');start.type='submit';start.dataset.testid='niche-search';
  const stop=button('Остановить',async()=>{
    if(!running)return;
    stop.disabled=true;
    try{
      const result=await api(jobPath(running.id)+'/cancel',{});
      if(running?.id===result.id){running={...running,...result};updateControls();}
    }catch(error){showError(error);updateControls();}
  });
  const download=link('Открыть Excel','#');
  const folder=button('Папка результатов',async()=>{
    if(!job)return;
    try {await api(jobPath(job.id)+'/open-folder',{});}
    catch(error){showError(error);}
  });
  const allGallery=button('Галерея превью хитов',()=>openGallery(''));
  const outputActions=node('div',undefined,'niche-actions');outputActions.append(download,folder,allGallery);
  const searchActions=node('div',undefined,'niche-actions');searchActions.append(start,stop);
  form.append(field('Ниши (по одной на строку)',words),node('small','Пусто — ~20 широких тем'),
    button('Подобрать запросы',()=>suggestDialog.showModal()),field('Импорт TXT',file),params,advanced,
    searchActions,outputActions);
  results.prepend(progressPanel);
  form.oninput=event=>{
    collect();
    if(event.target===inputs.max_age||event.target===inputs.young_days)render();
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
  const suggestForm=node('form',undefined,'niche-form');
  const seed=node('input');seed.type='text';seed.required=true;seed.maxLength=150;
  const suggestStatus=node('p');suggestStatus.setAttribute('role','status');
  const hintList=node('div',undefined,'niche-suggestions');
  const suggestButton=node('button','Подобрать','primary');suggestButton.type='submit';
  const add=button('Добавить выбранные в ниши',()=>{
    const selected=[...hintList.querySelectorAll('input:checked')].map(input=>input.value);
    const list=queries(words.value);
    const merged=[...new Set([...list,...selected])];
    if(merged.length>80){suggestStatus.textContent='Сократите список до 80 запросов.';return;}
    words.value=merged.join('\n');collect();
    suggestStatus.textContent='Добавлено запросов: '+(merged.length-list.length)+'.';
    for(const input of hintList.querySelectorAll('input'))input.checked=false;
    add.disabled=true;
  });
  const selectAll=button('Выбрать все',()=>{
    for(const input of hintList.querySelectorAll('input'))input.checked=true;
    add.disabled=!hintList.childElementCount;
  });
  add.disabled=true;selectAll.disabled=true;
  const hintActions=node('div',undefined,'niche-actions');hintActions.append(selectAll,add);
  suggestForm.append(field('Тема',seed),suggestButton,suggestStatus,hintList,hintActions);
  suggestDialog.append(suggestForm);
  hintList.onchange=()=>{add.disabled=!hintList.querySelector('input:checked');};
  suggestForm.onsubmit=async event=>{
    event.preventDefault();
    if(suggestButton.disabled)return;
    suggestButton.disabled=true;add.disabled=true;selectAll.disabled=true;
    hintList.replaceChildren();
    suggestStatus.textContent='Собираю подсказки…';
    try{
      const response=await api('/niches/suggest',{seed:seed.value});
      for(const hint of response.suggestions){
        const checkbox=node('input');checkbox.type='checkbox';checkbox.value=hint.query;
        hintList.append(field(hint.query+' ('+hint.weight+')',checkbox));
      }
      selectAll.disabled=!hintList.childElementCount;
      suggestStatus.textContent=hintList.childElementCount
        ?'Найдено: '+response.total+'. Число в скобках — вес подсказки.'
        :'По этой теме подсказок нет.';
    }catch(error){suggestStatus.textContent=error.message;}
    finally{suggestButton.disabled=false;}
  };
  const galleryDialog=addDialog(screen,'Галерея превью хитов');
  const gallery=node('div',undefined,'niche-gallery');
  const galleryMore=button('Показать ещё',()=>appendGallery());
  galleryDialog.append(gallery,galleryMore);

  function jobPath(id){return '/niches/jobs/'+encodeURIComponent(id);}
  function showError(error,target=status){
    if(disposed)return;
    target.textContent=error.status===404?'Перезапустите программу, чтобы загрузить сервер поиска ниш.':error.message;
  }

  function setKey(info){
    remoteKey=info;
    apiLabel.textContent=info.niche_key_configured
      ?(info.verified===false?'API: ключ сохранён':'API: подключён')+(info.key_suffix?' (…'+info.key_suffix+')':'')
      :'API: нет ключа';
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
      if(previous)applyDraft(previous.keywords.join('\n'),previous.options);
      running={id:job_id,state:'queued'};
      job=null;filter='';sort={};logSequence++;status.textContent='Поиск в очереди';
      openTab('log');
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
      if(!job||job.id===id){
        job=next;
        status.textContent=next.message||(next.state==='done'?'Поиск завершён':'Поиск в очереди');
        if(next.state==='done'&&tab==='log')tab='niches';
        render();
      }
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
      if(restore&&!job&&!running&&history.length){
        const latest=history[0];
        if(active.has(latest.state)){
          running=latest;tab='log';void watch(latest.id);
        }else await openSaved(latest.id,false);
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
      job=saved;filter='';sort={};cardLimit=6;
      if(select)tab='niches';
      status.textContent=saved.message||'';
      render();
    }catch(error){showError(error);}
  }

  function openTab(id){
    tab=id;render();
    if(id==='history')void loadHistory();
    if(id==='watch'&&watchStale&&!watchBusy)void changeWatch('refresh',{});
    tabButtons[id].focus();
  }

  function rows(id,niche=filter){
    if(id==='watch')return watched;
    const items=job?.results?.[sheets[id]]??[];
    if(id==='niches')return items;
    const includes=entry=>!niche||(entry['_Запросы']??String(entry['Ниши']??'').split(/,\s*/)).includes(niche);
    const young=Number(inputs.young_days.value)||defaults.young_days;
    const fresh=Number(inputs.max_age.value)||defaults.max_age;
    const within=(age,limit)=>typeof age!=='number'||age<=limit;
    // An old channel that came back to life is a breakout too: the age limit is only about newcomers.
    if(id==='fresh')return items.filter(entry=>includes(entry)&&(entry['Тип']==='ожил'||within(entry['Возраст, дн.'],fresh)));
    if(id==='young')return items.filter(entry=>includes(entry)&&within(entry['Возраст, дн.'],young));
    const ages=new Map((job?.results?.['Все каналы']??[]).flatMap(entry=>[[entry['Канал'],entry['Возраст, дн.']],[entry['Ссылка на канал'],entry['Возраст, дн.']]]));
    const byForce=key=>(a,b)=>(b[key]??0)-(a[key]??0);
    const cutoff=Date.now()-Number(inputs.hit_max_age.value||180)*86400000;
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
    progressPanel.hidden=!state;
    progressPanel.classList.toggle('is-running',active);
    progressPanel.classList.toggle('is-failed',['error','cancelled'].includes(state?.state));
    progressFill.style.width=(active?Math.max(value,3):state?.state==='done'?100:value)+'%';
    progress.setAttribute('aria-valuenow',String(value));
    const steps=state?.activity?.steps??{};
    const pair=(title,step)=>step?`${title}: ${step[0]} из ${step[1]}`:'';
    if(active){
      progressStep.textContent=(state.message||'Поиск идёт…')+` · ${value}%`;
      progressCounts.textContent=[pair('Запросы',steps.search),pair('Каналы',steps.channels)].filter(Boolean).join(' · ');
    }else if(state?.state==='done'){
      const paid=(state.activity?.log??[]).map(item=>item.message).find(text=>text.startsWith('Проверка темы'));
      const take=rows('niches','').filter(entry=>String(entry['Вердикт']||'').toUpperCase()==='БРАТЬ').length;
      progressStep.textContent=`Готово: ниш ${rows('niches','').length}, из них «БРАТЬ» — ${take}`+(job?.results?.['Микрониши']?`. Растущих микрониш рядом — ${microRows().length}`:'');
      progressCounts.textContent=`Взлетевших каналов: ${rows('fresh','').length} · Выстреливших видео: ${rows('hits','').length} · Всех новичков: ${rows('young','').length}`+(paid?' · '+paid:'');
    }else{
      progressStep.textContent=state?.message||({error:'Поиск завершился с ошибкой',cancelled:'Поиск остановлен'}[state?.state]||'');
      progressCounts.textContent=[pair('Запросы',steps.search),pair('Каналы',steps.channels)].filter(Boolean).join(' · ');
    }
    download.hidden=job?.state!=='done';
    if(job?.state==='done')download.href='/api'+jobPath(job.id)+'/export.xlsx';
    folder.disabled=!job;
    allGallery.disabled=!rows('hits','').length;
    nicheGallery.disabled=!filter||!rows('hits').length;
  }

  function updateTabs(){
    for(const [id,control] of Object.entries(tabButtons)){
      const counted=['fresh','hits','young','watch','history'].includes(id);
      const count=id==='history'?history.length:rows(id).length;
      control.textContent=labels[id]+(counted?' ('+count+')':'');
      control.setAttribute('aria-pressed',String(tab===id));
    }
  }

  function updateFilter(){
    const names=[...rows('niches').map(entry=>entry['Ниша (запрос)']),...microRows().map(entry=>entry['Микрониша'])];
    selection.replaceChildren(new Option('Все ниши',''),...names.map(name=>new Option(name,name)));
    selection.value=filter;filterBar.hidden=!names.length;
    const focus=rows('niches').find(entry=>entry['Ниша (запрос)']===filter);
    details.replaceChildren();
    if(focus){
      details.append(node('h2',filter));
      const facts=factLine(focus),proof=evidence(focus);
      if(facts)details.append(node('p',facts));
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
    shown.textContent=job?.state==='done'?'Показан поиск от '+date(job.created_at):'';
    updateControls();
    updateTabs();
    if(!keepTable){
      if(tab==='history')renderHistory();
      else if(tab==='log')renderLog();
      else if(tab==='watch')renderWatch();
      else{renderTable();if(tab==='fresh')renderBreakouts();}
    }
    updateFilter();
    renderMicro();
  }

  function microRows(){return job?.results?.['Микрониши']??[];}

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

  function evidence(entry){
    const items=(entry['_Доказательства']??[]).map(item=>[item,youtube(item['Ссылка на видео'])]).filter(([,target])=>target?.id);
    if(!items.length)return null;
    const holder=node('div',undefined,'niche-proof');
    for(const [item,target] of items){
      const age=item['Возраст, дн.'],subs=item['Подписчики канала'];
      const card=link(undefined,target.href,true);card.className='niche-hit';card.title=item['Название'];
      const image=node('img');image.src='/api/niches/preview/'+target.id;image.alt='';image.loading='lazy';image.width=480;image.height=270;
      card.append(image,node('strong',item['Название']),
        node('span',item['Канал']+(typeof age==='number'?' · каналу '+age+' дн.':'')+(typeof subs==='number'?' · '+format(subs)+' подп.':''),'niche-hit-channel'),
        node('small',format(item['Просмотры'])+' просмотров'+(item['Дата']?' · '+new Date(item['Дата']).toLocaleDateString('ru-RU'):'')));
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
      const proof=evidence(entry);if(proof)card.append(proof);
      if(entry['Идеи роликов']){
        const ideas=node('details'),list=node('ul');
        for(const idea of entry['Идеи роликов'].split('\n'))list.append(node('li',idea));
        ideas.append(node('summary','Идеи роликов от ИИ'),list);card.append(ideas);
      }
      const deeper=button('Искать глубже: '+entry['Запрос для поиска'],()=>{
        words.value=entry['Запрос для поиска'];void submit('/niches/search',collect());
      });
      deeper.disabled=busy||Boolean(running);
      const actions=node('div',undefined,'niche-actions');
      actions.append(deeper,button('Все каналы этой темы',()=>setFilter(entry['Микрониша'],true)));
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
    const follow=button(watched.some(item=>item['_id']===id)?'Уже слежу':'Следить за каналом',()=>void changeWatch('add',{channel:id}));
    follow.disabled=watchBusy||follow.textContent==='Уже слежу'||!id;
    actions.append(follow);card.append(actions);
    return card;
  }

  function renderBreakouts(){
    const items=rows('fresh').filter(entry=>entry['Тип']);
    if(watchNote)content.prepend(node('p',watchNote,'niche-micro-note'));
    const young=Number(inputs.young_days.value)||defaults.young_days,limit=Number(inputs.max_age.value)||defaults.max_age;
    const beyond=(job?.results?.[sheets.fresh]??[]).filter(entry=>entry['Тип']&&entry['Тип']!=='ожил'&&entry['Возраст, дн.']>limit&&entry['Возраст, дн.']<=young).length;
    const block=node('div',undefined,'niche-cards');
    if(beyond){
      const line=node('p',`Ещё взлетевших старше ${limit} дн.: ${beyond}. `,'niche-micro-note');
      line.append(button('Показать и их',()=>{inputs.max_age.value=young;collect();render();}));
      block.append(line);
    }
    for(const entry of items.slice(0,cardLimit))block.append(kindCard(entry));
    if(items.length>cardLimit)block.append(button('Показать ещё каналы',()=>{cardLimit+=12;render();}));
    if(block.childElementCount)content.prepend(block);
  }

  async function changeWatch(action,payload){
    if(watchBusy)return;
    watchBusy=true;watchNote=action==='remove'?'':'Загружаю данные канала…';
    if(action==='refresh')watchNote='Обновляю каналы…';
    render();
    try{
      const data=await api('/niches/watch/'+action,payload);
      if(disposed)return;
      watched=data.channels;watchStale=false;
      watchNote=data.message||(action==='add'?'Канал добавлен во вкладку «Слежу».':'');
    }catch(error){watchNote=error.status===404?'Перезапустите программу, чтобы следить за каналами.':error.message;watchStale=false;}
    finally{watchBusy=false;if(!disposed)render();}
  }

  async function loadWatch(){
    try{
      const data=await api('/niches/watch');
      if(disposed)return;
      watched=data.channels;watchStale=data.stale;updateTabs();
    }catch{}   // an older server without the list: the rest of the screen must work
  }

  // Built once: the screen is redrawn during a search, and the typed address must survive it.
  const watchForm=node('form',undefined,'niche-watch-form'),watchInput=node('input');
  watchInput.type='text';watchInput.maxLength=300;watchInput.required=true;watchInput.placeholder='https://www.youtube.com/@канал';
  const watchSave=node('button','Следить','primary');watchSave.type='submit';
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
    if(!watched.length)content.replaceChildren(node('p','Пока пусто. Добавьте канал по ссылке или кнопкой «Следить за каналом» во вкладке «Взлетевшие каналы».'));
    const focused=document.activeElement===watchInput;
    watchSave.disabled=watchBusy;watchRefresh.disabled=watchBusy||!watched.length;
    const note=node('p',watchNote||'Числа обновляются раз в день, когда вы открываете вкладку. Прирост появится со второго дня.','niche-micro-note');
    note.setAttribute('role','status');
    content.prepend(watchForm,note);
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
    const fields=columns[tab].map(col=>Array.isArray(col)?col:[col,col]);
    let widths={};try{widths=JSON.parse(localStorage.getItem('frameforge.niche.widths')||'{}');}catch{}
    const saved=widths[tab]||{};
    const colgroup=node('colgroup');table.prepend(colgroup);table.classList.add('niche-fixed');
    const fit=()=>{table.style.width=[...colgroup.children].reduce((sum,col)=>sum+parseInt(col.style.width),0)+'px';};
    for(const [key,label] of fields){
      const col=node('col');col.style.width=(saved[key]||(key==='Вердикт'?100:key==='Ниша (запрос)'?170:key==='Почему'?340:/Рядом|Шаблон|слова|Риски|На кого|Название|Канал|видео в выдаче/i.test(key)?240:130))+'px';colgroup.append(col);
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
      }),grip);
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
    content.replaceChildren(wrapTable(table,'Таблица '+labels[tab]));

    function addRow(entry){
      const row=body.insertRow();
      const target=youtube(entry[tab==='hits'?'Ссылка на видео':'Ссылка на канал']);
      if(tab==='niches'){
        row.dataset.niche=entry['Ниша (запрос)'];
        row.dataset.verdict=entry['Вердикт'];
        row.onclick=()=>setFilter(row.dataset.niche);
        row.ondblclick=()=>setFilter(row.dataset.niche,true);
      }else if(target){
        row.ondblclick=event=>{if(!event.target.closest('a'))window.open(target.href,'_blank','noopener,noreferrer');};
      }
      for(const [key] of fields){
        const cell=row.insertCell();
        if(tab==='niches'&&key==='Ниша (запрос)')cell.append(button(entry[key],()=>setFilter(entry[key])));
        else if(target&&key===(tab==='hits'?'Название':'Канал')){
          cell.append(link(entry[key],target.href,true));
          if(tab==='watch'){
            const drop=button('Убрать',()=>void changeWatch('remove',{id:entry['_id']}),'niche-drop');
            drop.setAttribute('aria-label','Не следить за каналом '+entry[key]);drop.disabled=watchBusy;cell.append(drop);
          }
        }
        else if(((tab==='young'&&key==='Лучшее видео в выдаче')||(tab==='watch'&&key==='Лучший за 14 дней'))&&entry[key]&&youtube(entry['Ссылка на видео'])){
          cell.append(link(entry[key],youtube(entry['Ссылка на видео']).href,true));
        }else{const text=String(format(entry[key])??'');if(key==='Почему'&&!entry[key])cell.textContent='Оценка по старым правилам — повторите поиск.';else if(key==='Почему'||key==='Риски'||key==='Рядом растёт')cell.textContent=text;else if(text.length>40){const clip=node('div',text,'niche-clip');cell.title=text;cell.append(clip);}else cell.textContent=text;}
      }
    }
  }

  function renderHistory(){
    if(!history.length){content.replaceChildren(node('p','Поисков пока нет.'));return;}
    const table=node('table'),header=table.createTHead().insertRow(),body=table.createTBody();
    for(const title of ['Дата','Ниши','БРАТЬ','Взлетели','Хитов','Данные','Статус','Действия']){
      const cell=node('th',title);cell.scope='col';header.append(cell);
    }
    const states={done:'Готово',error:'Ошибка',cancelled:'Остановлено'};
    for(const item of history){
      const row=body.insertRow(),summary=item.summary;
      for(const text of [date(item.created_at),item.keywords.join(', '),summary?.take?.join(', ')||'—',
        summary?.fresh??'—',summary?.hits??'—',summary?.sources?.join(', ')||'—',states[item.state]??'В работе']){
        row.insertCell().textContent=text;
      }
      const actions=row.insertCell();
      const repeat=button('Повторить',()=>void submit(jobPath(item.id)+'/repeat',{},item));
      repeat.disabled=Boolean(running)||busy;
      actions.append(button('Открыть результат',()=>void openSaved(item.id)),repeat);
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
    galleryDialog.querySelector('h2').textContent=niche?'Галерея — '+niche:'Галерея превью хитов';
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
      card.append(image,node('strong',entry['Название']),node('span',(entry['Канал']||'Канал неизвестен')+(typeof subs==='number'?' · '+format(subs)+' подписчиков':''),'niche-hit-channel'),node('small',format(entry['Просмотры'])+' просмотров · '+entry['Ниша']));
      gallery.append(card);
    }
    galleryOffset+=40;galleryMore.hidden=galleryOffset>=items.length;
  }

  banner.append(document.createTextNode('Без ключа доступны открытые данные YouTube. Для точных дат и статистики добавьте ключ в '),
    button('Настройках',()=>document.querySelector('#settings-button')?.click()));
  root.append(screen);
  applyDraft(draft.text,draft.settings);render();
  const settingsDialog=document.querySelector('#editor');
  settingsDialog?.addEventListener('close',config);
  void config();void loadWatch();void loadHistory(true);
  return {dispose(){disposed=true;version++;clearTimeout(timer);settingsDialog?.removeEventListener('close',config);screen.remove();}};
}
