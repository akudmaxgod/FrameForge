import {node,button,field,link} from './niche-ui.mjs';
import {planner} from './plan-view.mjs?v=2';
import {current,until} from './publish-plan.mjs?v=1';

const number=value=>Math.round(value).toLocaleString('ru-RU');
const percent=value=>`${(Math.round(value*10)/10).toLocaleString('ru-RU')}%`;
const clock=seconds=>`${Math.floor(seconds/60)}:${String(Math.round(seconds%60)).padStart(2,'0')}`;
const hours=minutes=>minutes<60?`${number(minutes)} мин`:`${(minutes<600?Math.round(minutes/6)/10:Math.round(minutes/60)).toLocaleString('ru-RU')} ч`;
const signed=value=>(value>0?'+':value<0?'−':'')+number(Math.abs(value));
const day=text=>new Date(text+'T12:00:00').toLocaleDateString('ru-RU',{day:'numeric',month:'short'});
const PERIODS=[7,28],USUAL_FROM=4;
// Covers come through Mirage: the page itself may not ask other sites for pictures.
const cover=id=>{const image=node('img',undefined,'my-cover');image.src='/api/niches/preview/'+encodeURIComponent(id);image.alt='';image.loading='lazy';image.addEventListener('error',()=>{image.style.visibility='hidden';});return image;};
const watchPage=id=>'https://www.youtube.com/watch?v='+encodeURIComponent(id);
const times=value=>'×'+(value>=10?number(value):(Math.round(value*10)/10).toLocaleString('ru-RU',{minimumFractionDigits:1}));
const sum=(days,key)=>days.reduce((total,item)=>total+(item[key]||0),0);

function period(entry,length,skip=0){
  const all=entry.numbers.days,days=skip?all.slice(0,-skip):all,now=days.slice(-length),before=days.slice(-2*length,-length),views=sum(now,'views');
  return {days:now,views,before:sum(before,'views'),gained:sum(now,'subscribersGained')-sum(now,'subscribersLost'),
    minutes:sum(now,'estimatedMinutesWatched'),seconds:views?sum(now,'estimatedMinutesWatched')*60/views:0,
    shown:sum(now,'impressions'),clicks:sum(now,'clicks'),
    share:views?now.reduce((total,item)=>total+item.views*(item.averageViewPercentage||0),0)/views:0};
}
// What an ordinary video of the channel gets; with a few videos there is nothing ordinary yet.
function usual(videos){
  if(videos.length<USUAL_FROM)return 0;
  const views=videos.map(item=>item.views).sort((a,b)=>a-b),half=views.length>>1;
  return views.length%2?views[half]:(views[half-1]+views[half])/2;
}
function advice(entry){
  const found=[],{videos,totals}=entry.numbers,normal=usual(videos),best=videos[0],now=period(entry,28);
  if(normal&&best.views>=3*normal)found.push(['Сделайте ещё ролик на похожую тему',`«${best.title}» набрал ${number(best.views)}: в ${times(best.views/normal).slice(1)} раза больше обычного ролика канала`,best.video]);
  const weak=videos.find(item=>item.views>=50&&item.averageViewPercentage<(totals.averageViewPercentage??0)/2);
  if(weak)found.push(['Посмотрите, где уходят зрители',`«${weak.title}» досматривают на ${percent(weak.averageViewPercentage)}, в среднем по каналу ${percent(totals.averageViewPercentage)}`,weak.video]);
  const rate=now.shown?now.clicks/now.shown:0,dull=videos.filter(item=>item.impressions>=500&&item.clicks/item.impressions<rate*.6).sort((a,b)=>b.impressions-a.impressions)[0];
  if(dull)found.unshift(['Смените обложку или название',`«${dull.title}» показали ${number(dull.impressions)} раз, нажали ${percent(dull.clicks/dull.impressions*100)}. В среднем по каналу ${percent(rate*100)}`,dull.video]);
  if(now.before>=100&&now.views<now.before*.7)found.push(['Просмотры падают',`${number(now.views)} за 28 дней, до этого было ${number(now.before)}`]);
  return found;
}
const SVG='http://www.w3.org/2000/svg';

function shape(name,attributes){
  const item=document.createElementNS(SVG,name);
  for(const [key,value] of Object.entries(attributes))item.setAttribute(key,value);
  return item;
}

// A channel keeps its colour whatever is shown next to it; after five the lines are told apart by the tooltip.
const COLORS=['#c99700','#2fa67c','#4f8fe0','#d9629f','#8f79e8'];
const colorOf=entry=>COLORS[(entry.place??1)-1]??'#85858b';
function dot(entry){const item=node('i',undefined,'my-dot');item.style.background=colorOf(entry);item.setAttribute('aria-hidden','true');return item;}
function curve(values,width,height,most){
  const x=n=>n*width/(values.length-1),y=value=>height-value/most*height;
  // Smooth, but never above or below the real values: level at every peak and dip.
  const steps=values.slice(1).map((value,n)=>value-values[n]),third=width/(values.length-1)/3;
  const lean=values.map((_,n)=>{const a=steps[n-1]??steps[n],b=steps[n]??a;return a*b>0?2*a*b/(a+b):0;});
  return values.map((value,n)=>n?`C${x(n-1)+third},${y(values[n-1]+lean[n-1]/3)} ${x(n)-third},${y(value-lean[n]/3)} ${x(n)},${y(value)}`:`M0,${y(value)}`).join('');
}
function ceiling(value){
  const step=10**Math.floor(Math.log10(Math.max(4,value))),top=[1,2,4,6,8,10].find(item=>item*step>=value)*step;
  return Math.max(4,top);
}
function small(entry,values){
  const svg=shape('svg',{viewBox:'0 0 200 36',preserveAspectRatio:'none','aria-hidden':'true',class:'my-small'});
  svg.append(shape('path',{d:curve(values,200,34,Math.max(...values)||1),fill:'none',stroke:colorOf(entry),'stroke-width':1.5,'vector-effect':'non-scaling-stroke'}));
  return svg;
}
function chart(parts){
  const box=node('div',undefined,'my-chart'),field=node('div',undefined,'my-field'),width=1000,height=300,days=parts[0].now.days,last=days.length-1;
  const rows=parts.map(({entry,now})=>({entry,values:days.map(item=>now.days.find(other=>other.day===item.day)?.views??0)}));
  const top=ceiling(Math.max(...rows.flatMap(item=>item.values)));
  for(let n=0;n<=4;n++){const line=node('div',undefined,'my-line');line.style.bottom=`${n*25}%`;line.append(node('span',number(top*n/4)));field.append(line);}
  const svg=shape('svg',{viewBox:`0 0 ${width} ${height}`,preserveAspectRatio:'none',role:'img','aria-label':'Просмотры по дням: '+rows.map(item=>`${item.entry.title}, всего ${number(item.values.reduce((a,b)=>a+b,0))}`).join('; ')});
  for(const {entry,values} of rows){
    const path=curve(values,width,height,top);
    if(rows.length===1)svg.append(shape('path',{d:`${path}L${width},${height}L0,${height}Z`,fill:colorOf(entry),opacity:'.08'}));
    svg.append(shape('path',{d:path,fill:'none',stroke:colorOf(entry),'stroke-width':2,'stroke-linejoin':'round','vector-effect':'non-scaling-stroke'}));
  }
  const mark=node('div',undefined,'my-cross'),tip=node('div',undefined,'my-tip'),dates=node('div',undefined,'my-dates');
  mark.hidden=true;tip.hidden=true;
  const area=node('div',undefined,'my-area');area.append(svg,mark,tip);field.append(area);
  area.addEventListener('pointermove',event=>{
    const place=area.getBoundingClientRect(),n=Math.max(0,Math.min(last,Math.round((event.clientX-place.left)/place.width*last))),left=n/last*100;
    mark.hidden=false;tip.hidden=false;mark.style.left=`${left}%`;tip.style.left=`${left}%`;tip.classList.toggle('left',left>60);
    tip.replaceChildren(node('span',day(days[n].day)));
    for(const {entry,values} of [...rows].sort((a,b)=>b.values[n]-a.values[n])){
      const line=node('div');line.append(dot(entry),node('b',number(values[n])));if(rows.length>1)line.append(node('span',entry.title));tip.append(line);
    }
  });
  area.addEventListener('pointerleave',()=>{mark.hidden=true;tip.hidden=true;});
  for(const n of last>7?[0,.25,.5,.75,1].map(share=>Math.round(share*last)):days.map((_,n)=>n))dates.append(node('span',day(days[n].day)));
  box.append(field,dates);
  return box;
}

export async function mount(root,api){
  const screen=node('section',undefined,'niche-screen my-channels'),status=node('p','','niche-status'),body=node('div',undefined,'my-body');
  status.setAttribute('role','status');status.setAttribute('aria-live','polite');
  const head=node('div',undefined,'niche-head');
  head.append(node('h1','Мои каналы'),node('p','Числа приходят из официального API YouTube, доступ только на чтение. Мираж заходит только в профили с отметкой «Мой».'));
  screen.append(head,status,body);root.append(screen);
  const told=answer=>{const full={plans:[],uploads:{},...answer};window.dispatchEvent(new CustomEvent('mirage-plans',{detail:full}));return full;};
  let state=told(await api('/my-channels')),profiles=null,links={},onlyMine=true,group='',words='',busy=false,timer=0,gone=false,length=28,opened=null,connectOpen=!state.channels.length,tab=state.plans.length?'plan':'stats',ticking=0;

  function say(text,bad=false){status.textContent=text;status.classList.toggle('my-bad',bad);}
  async function act(text,path,data,done=''){
    if(busy)return null;
    busy=true;say(text);screen.setAttribute('aria-busy','true');
    for(const item of screen.querySelectorAll('button'))item.disabled=true;
    let answer=null;
    try{
      answer=await api('/my-channels'+(path?'/'+path:''),data);
      if(answer.channels){
        // Only what the page is asked for again: otherwise the next look at the news finds a change and redraws.
        const {url,problem,profiles:list,taken_back,...rest}=answer;state=told(rest);
      }
      if(answer.profiles)profiles=answer.profiles;
      say(done);
    }catch(error){say(error.message,true);}
    busy=false;screen.removeAttribute('aria-busy');
    if(!gone){draw();watch();}
    return answer;
  }
  function watch(){
    clearTimeout(timer);
    if(gone||!state.waiting.length)return;
    timer=setTimeout(async()=>{
      try{
        const fresh=told(await api('/my-channels')),changed=JSON.stringify(fresh)!==JSON.stringify(state);
        if(busy||gone)return;
        state=fresh;
        // The address being typed must not be wiped by a redraw.
        if(changed&&!plans.busy())draw();
      }catch{}
      if(!busy)watch();
    },3000);
  }

  const plans=planner({act,say,colorOf,draw:()=>draw()});
  // YouTube tells what is already out or waits for its hour; the page does not wait for the answer.
  async function look(){
    if(!state.plans.some(item=>item.channel))return;
    try{const fresh=told(await api('/my-channels/look',{}));if(gone||busy)return;const changed=JSON.stringify(fresh)!==JSON.stringify(state);state=fresh;if(changed&&!plans.busy())draw();}catch{}
  }
  function countdown(){
    const now=Date.now();let passed=false;
    for(const item of body.querySelectorAll('[data-until]')){const at=Number(item.dataset.until),text=until(new Date(at),new Date(now));passed||=at<=now&&item.textContent.startsWith('через');if(item.textContent!==text)item.textContent=text;}
    if(passed&&!busy&&!plans.busy())draw();
  }
  function due(entry){
    const plan=state.plans.find(item=>item.channel===entry.id),next=plan&&current(plan,state.uploads[entry.id]??[],new Date());
    if(!next)return null;
    const line=node('span','Выкладка ','my-mono'),left=node('b',until(next.at,new Date()),next.late?'my-bad':'my-due-soon');left.dataset.until=+next.at;line.append(left);return line;
  }
  function tabs(){
    const bar=node('div',undefined,'my-tabs');
    for(const [id,name] of [['plan','Выкладки'],['stats','Статистика']]){const item=button(name,()=>{tab=id;draw();});item.setAttribute('aria-pressed',String(tab===id));bar.append(item);}
    return bar;
  }

  function adspowerForm(){
    const form=node('form',undefined,'niche-panel niche-form'),input=node('input'),send=button(state.adspower?'Заменить ключ':'Сохранить ключ',()=>{},'primary');
    input.type='password';input.autocomplete='off';input.required=true;send.type='submit';
    form.append(node('h2','1. Ключ AdsPower'),node('p','Запустите AdsPower и откройте в нём раздел API в настройках. Создайте ключ и вставьте его сюда. Он хранится зашифрованным на этом компьютере.'),field('Ключ API',input),send);
    form.addEventListener('submit',event=>{event.preventDefault();void act('Спрашиваю AdsPower…','adspower',{key:input.value},'AdsPower подключён');});
    return form;
  }
  function googleForm(){
    const form=node('div',undefined,'niche-panel niche-form'),input=node('input'),steps=node('ol',undefined,'my-steps');
    const step=(text,name,href)=>{const item=node('li');item.append(text+' ',link(name,href,true));steps.append(item);};
    step('Создайте проект:','Google Cloud','https://console.cloud.google.com/projectcreate');
    step('Включите','YouTube Data API v3','https://console.cloud.google.com/apis/library/youtube.googleapis.com');
    step('Включите','YouTube Analytics API','https://console.cloud.google.com/apis/library/youtubeanalytics.googleapis.com');
    step('Включите для CTR обложек','YouTube Reporting API','https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com');
    step('Заполните экран входа, тип External. В Test users добавьте почту владельца канала:','Google Auth Platform','https://console.cloud.google.com/auth/audience');
    step('Создайте клиент с типом Desktop app и скачайте его JSON:','Clients','https://console.cloud.google.com/auth/clients');
    input.type='file';input.accept='.json,application/json';
    input.addEventListener('change',async()=>{
      let access=null;
      try{access=JSON.parse(await input.files[0].text()).installed;}catch{}
      input.value='';
      if(!access)return say('Это не тот файл. Нужен JSON клиента с типом «Desktop app».',true);
      void act('Сохраняю доступ…','google',{client_id:access.client_id,client_secret:access.client_secret},'Файл доступа сохранён. Скачанный файл можно удалить');
    });
    form.append(node('h2','2. Доступ Google'),steps,field('Файл доступа (JSON)',input));
    return form;
  }

  function profileList(){
    const panel=node('section',undefined,'niche-panel my-profiles'),top=node('div',undefined,'niche-actions');
    top.append(node('h2','Профили AdsPower'),button(profiles?'Обновить список':'Показать профили',()=>void act('Спрашиваю AdsPower…','profiles')));
    panel.append(top);
    if(profiles&&!profiles.length)panel.append(node('p','В AdsPower пока нет профилей.'));
    const own=new Set(state.mine),picked=onlyMine&&own.size>0;
    let shown=(profiles??[]).filter(item=>state.waiting.includes(item.id)||(!picked||own.has(item.id))&&(!group||item.group===group)
      &&`${item.number} ${item.name} ${item.country}`.toLowerCase().includes(words.trim().toLowerCase()));
    if(!profiles)shown=[...new Set([...state.waiting,...Object.keys(state.problems)])].map(id=>({id,number:'',name:'Профиль'}));
    if(profiles?.length)panel.append(filters(own,picked,shown));
    if(profiles?.length&&!shown.length)panel.append(node('p','Под этот отбор ничего не подходит.'));
    for(const profile of shown){
      const row=node('div',undefined,'my-profile'),names=state.channels.filter(item=>item.profile.id===profile.id).map(item=>item.title),waiting=state.waiting.includes(profile.id);
      const title=node('div');title.append(node('b',[profile.number,profile.name].filter(Boolean).join('. ')));
      const about=[profile.group,profile.country,profile.proxy&&'свой прокси'].filter(Boolean).join(', ');
      if(about)title.append(node('small',about));
      if(names.length)title.append(node('small',names.join(', ')));
      if(state.problems[profile.id]&&!waiting)title.append(node('small',state.problems[profile.id],'my-bad'));
      row.append(title);
      if(profiles){
        const mark=node('input'),label=node('label',undefined,'my-mark');
        mark.type='checkbox';mark.checked=own.has(profile.id);mark.setAttribute('aria-label',`Мой профиль: ${profile.name||profile.number}`);
        mark.addEventListener('change',()=>void act('Запоминаю…','mark',{profiles:[profile.id],mine:mark.checked}));
        label.append(mark,node('span','Мой'));row.append(label);
      }
      if(waiting)row.append(button('Отменить вход',()=>void act('Отменяю…','cancel',{profile:profile.id})));
      else if(own.has(profile.id))row.append(button(names.length?'Подключить ещё канал':'Подключить канал',()=>void connect(profile.id)));
      if(waiting)row.append(signIn(profile.id));
      panel.append(row);
    }
    return panel;
  }
  function filters(own,picked,shown){
    const bar=node('div',undefined,'my-filters'),find=node('input'),groups=node('select');
    for(const [name,value] of [[`Только мои: ${own.size}`,true],[`Вся команда: ${profiles.length}`,false]]){
      const item=button(name,()=>{onlyMine=value;draw();});
      item.setAttribute('aria-pressed',String(picked===value));item.disabled=value&&!own.size;bar.append(item);
    }
    const names=[...new Set(profiles.map(item=>item.group).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ru'));
    if(names.length>1){
      groups.setAttribute('aria-label','Группа AdsPower');groups.add(new Option('Все группы',''));
      for(const name of names)groups.add(new Option(name,name,false,name===group));
      groups.addEventListener('change',()=>{group=groups.value;draw();});bar.append(groups);
    }
    find.type='search';find.placeholder='Название, номер или страна';find.value=words;find.setAttribute('aria-label','Найти профиль');
    find.addEventListener('input',()=>{
      words=find.value;const place=find.selectionStart;draw();
      const fresh=body.querySelector('.my-filters input');fresh?.focus();fresh?.setSelectionRange(place,place);
    });
    bar.append(find);
    const strange=shown.filter(item=>!own.has(item.id)).map(item=>item.id);
    // Offered only for a narrowed list: the whole team is not «mine».
    if(!picked&&strange.length>1&&(group||words.trim()))bar.append(button(`Отметить показанные как мои: ${strange.length}`,()=>{onlyMine=true;void act('Запоминаю…','mark',{profiles:strange,mine:true});}));
    const box=node('div',undefined,'my-filter-box');box.append(bar);
    if(!own.size)box.append(node('p','Отметьте галочкой «Мой» профили, в которые заходите с этого компьютера. В остальные Мираж не зайдёт: у профиля без прокси YouTube увидит ваш IP.'));
    return box;
  }
  function signIn(id){
    const box=node('div',undefined,'my-wait'),input=node('input'),form=node('form',undefined,'niche-actions'),send=button('Готово',()=>{});
    box.append(node('p','Жду вход. В открытом профиле выберите канал и отметьте оба разрешения.'));
    if(links[id])box.append(button('Скопировать ссылку входа',async()=>{
      try{await navigator.clipboard.writeText(links[id]);say('Ссылка скопирована. Откройте её в профиле AdsPower');}catch{say('Не удалось скопировать ссылку.',true);}
    }));
    const help=node('details');help.append(node('summary','После входа страница не открылась'));
    input.type='text';input.required=true;input.autocomplete='off';input.placeholder='http://127.0.0.1…';send.type='submit';
    form.append(field('Скопируйте адрес этой страницы сюда',input),send);
    form.addEventListener('submit',event=>{event.preventDefault();void act('Заканчиваю вход…','address',{address:input.value},'Канал подключён');});
    help.append(form);box.append(help);
    return box;
  }
  async function connect(id){
    const answer=await act('Открываю профиль в AdsPower…','connect',{profile:id,port:Number(location.port)||80});
    if(!answer)return;
    links[id]=answer.url;draw();
    say(answer.problem||'Профиль открыт. Закончите вход в нём',Boolean(answer.problem));
  }

  async function refreshAll(){
    const ids=state.channels.map(item=>item.id);
    for(const [n,id] of ids.entries()){
      if(gone||!await act(ids.length>1?`Спрашиваю YouTube: канал ${n+1} из ${ids.length}…`:'Спрашиваю YouTube…','refresh',{channel:id}))return;
    }
    const bad=state.channels.filter(item=>item.message).length;
    say(bad?`Обновлено каналов: ${ids.length-bad}. Не получилось: ${bad}, причина на карточке`:'Числа обновлены',bad>0);
  }

  function change(now){
    const line=node('p',undefined,'my-change'),past=`к прошлым ${length} дням`;
    if(!now.before)line.textContent=now.views?`До этого ${length} дней просмотров не было`:'Просмотров пока нет';
    else{
      const share=now.views/now.before,up=share>=1;
      line.append(node('b',share>=10?`▲ в ${number(share)} раз`:`${up?'▲':'▼'} ${number(Math.abs(share-1)*100)}%`,up?'my-good':'my-bad'),' '+past);
    }
    return line;
  }
  function facts(entry,now){
    const list=node('dl',undefined,'my-facts');
    for(const [name,value,more] of [...(now.shown?[['CTR обложек',percent(now.clicks/now.shown*100)]]:[]),['Удержание',percent(now.share)],['Смотрят',clock(now.seconds)],
      ['Подписчики',entry.subscribers===null?'скрыты':number(entry.subscribers),now.gained?(now.gained>0?'+':'')+number(now.gained):'']]){
      const pair=node('div'),text=node('dd',value);if(more)text.append(' ',node('small',more,now.gained>0?'my-good':'my-bad'));
      pair.append(node('dt',name),text);list.append(pair);
    }
    return list;
  }
  function trouble(entry){
    const box=node('div',undefined,'my-trouble');
    if(entry.message)box.append(node('p',entry.message+(entry.numbers?' Ниже прежние числа.':''),'my-bad'));
    if(entry.state==='expired')box.append(button('Войти снова',()=>void connect(entry.profile.id),'primary'));
    if(!entry.numbers&&!entry.message)box.append(node('p','Нажмите «Обновить», чтобы загрузить числа.'));
    if(entry.numbers&&!entry.numbers.last)box.append(node('p','YouTube пока не посчитал ни одного дня для этого канала.'));
    return box.childNodes.length?box:null;
  }
  function multiple(video,normal){return node('span',times(video.views/normal),video.views>=1.5*normal?'my-times':'my-times low');}
  function show(id){opened=id;draw();screen.scrollIntoView({block:'start'});}

  // Every number of the channel in its own tile: the value, what it was before, how it went by days.
  function tiles(entry,now){
    const box=node('div',undefined,'my-tiles'),old=period(entry,length,length),past=old.views>=20;
    const tile=(name,value,hint,values=[],badge='')=>{
      const item=node('div',undefined,'my-tile'),top=node('p',undefined,'my-value'),foot=node('p',undefined,'my-change');
      top.append(node('b',value));if(badge)top.append(node('span',badge[0],badge[1]?'my-badge':'my-badge low'));
      foot.append(hint);item.append(node('h3',name),top,foot);
      if(values.length>2&&Math.max(...values)>0)item.append(small(entry,values));
      box.append(item);return item;
    };
    // Compared only when the earlier days had viewers: a share of three views says nothing.
    const versus=(value,was,show,otherwise)=>{
      if(!past||!was)return otherwise;
      if(show(value)===show(was))return 'как и раньше';
      const line=node('span'),up=value>=was;
      line.append(node('b',up?'▲':'▼',up?'my-good':'my-bad'),` было ${show(was)}`);return line;
    };
    const seen=now.days.filter(item=>item.views),each=item=>(item.subscribersGained||0)-(item.subscribersLost||0);
    let total=(entry.subscribers??now.gained)-now.gained;
    const grown=now.days.map(item=>total+=each(item)),low=Math.min(...grown);
    if(entry.subscribers===null)tile('Новые подписчики',signed(now.gained),`за ${length} дней, общее число скрыто`,grown.map(value=>value-low));
    else tile('Подписчики',number(entry.subscribers),`за ${length} дней`,grown.map(value=>value-low),[signed(now.gained),now.gained>0]);
    tile('Удержание',percent(now.share),versus(now.share,old.share,percent,'ролика смотрят в среднем'),seen.map(item=>item.averageViewPercentage||0));
    tile('Средний просмотр',clock(now.seconds),versus(now.seconds,old.seconds,clock,'за один просмотр'),seen.map(item=>(item.estimatedMinutesWatched||0)*60/item.views));
    tile('Время просмотра',hours(now.minutes),versus(now.minutes,old.minutes,hours,'всего у зрителей'),now.days.map(item=>item.estimatedMinutesWatched||0));
    if(now.shown){
      const rated=now.days.filter(item=>item.impressions),rate=now.clicks/now.shown*100,was=old.shown?old.clicks/old.shown*100:0;
      tile('CTR обложек',percent(rate),versus(rate,was,percent,'нажали, увидев обложку'),rated.map(item=>(item.clicks||0)/item.impressions));
      tile('Показы обложек',number(now.shown),versus(now.shown,old.shown,number,`за ${length} дней`),now.days.map(item=>item.impressions||0));
    }else{
      const item=node('div',undefined,'my-tile wide');
      item.append(node('h3','CTR обложек'),covers([entry])??node('p',entry.reach==='ready'?'За эти дни показов в отчётах YouTube нет.':'Нажмите «Обновить», чтобы запросить отчёт.','my-soft'));box.append(item);
    }
    return box;
  }
  function totals(){
    const known=state.channels.filter(entry=>entry.numbers?.last),box=node('div',undefined,'my-totals');
    if(!known.length)return null;
    const parts=known.map(entry=>({entry,now:period(entry,length)})),views=parts.reduce((all,item)=>all+item.now.views,0),gained=parts.reduce((all,item)=>all+item.now.gained,0);
    const cell=(name,value,hint,text=false)=>{const item=node('div');item.append(node('span',name),node('b',value,text?'text':undefined),node('small',hint));box.append(item);};
    cell('Просмотры',number(views),known.length>1?'все каналы вместе':`за ${length} дней`);
    const open=known.filter(entry=>entry.subscribers!==null);
    if(open.length)cell('Подписчики',number(open.reduce((all,entry)=>all+entry.subscribers,0)),`${signed(gained)} за ${length} дней`);
    else cell('Новые подписчики',signed(gained),`за ${length} дней`);
    if(known.length>1){
      const lead=parts.reduce((a,b)=>b.now.views-b.now.before>a.now.views-a.now.before?b:a),grown=lead.now.views-lead.now.before;
      cell('Быстрее всех растёт',grown>0?lead.entry.title:'Никто',grown>0?`+${number(grown)} просмотров`:'просмотры не выросли',true);
    }else cell('Удержание',percent(parts[0].now.share),'столько ролика смотрят в среднем');
    const best=known.flatMap(entry=>{const normal=usual(entry.numbers.videos);return entry.numbers.videos.slice(0,1).map(video=>({video,normal,entry}));})
      .reduce((a,b)=>!a||(b.normal?b.video.views/b.normal:0)>(a.normal?a.video.views/a.normal:0)?b:a,null);
    if(best)cell('Лучший ролик за 28 дней',best.normal?`${times(best.video.views/best.normal)} к обычному`:`${number(best.video.views)} просмотров`,best.video.title,true);
    else cell('Лучший ролик','Пока нет','',true);
    return box;
  }
  function todo(){
    const found=state.channels.filter(entry=>entry.numbers?.last).flatMap(entry=>advice(entry).slice(0,2).map(item=>[entry,...item])).slice(0,5);
    if(!found.length)return null;
    const box=node('section',undefined,'my-panel my-todo'),list=node('ul');
    box.append(node('h2','Что сделать'),list);
    for(const [entry,title,why,video] of found){
      const line=node('li'),text=node('div');
      text.append(node('b',title),node('p',(state.channels.length>1?entry.title+'. ':'')+why));line.append(text);
      if(video)line.append(link('Открыть ролик',watchPage(video),true));
      list.append(line);
    }
    return box;
  }

  // One big chart for everything; the rest of the screen stays quiet around it.
  function overview(){
    const known=state.channels.filter(entry=>entry.numbers?.last);
    if(!known.length)return null;
    const parts=known.map(entry=>({entry,now:period(entry,length)})),grid=node('div',undefined,'my-main'),main=node('section',undefined,'my-panel'),side=node('section',undefined,'my-panel');
    const longest=[...parts].sort((a,b)=>a.entry.numbers.last<b.entry.numbers.last?1:-1);
    main.append(node('h2','Просмотры по дням'));
    if(parts.length>1){const names=node('div',undefined,'my-names');for(const {entry} of parts){const item=node('span');item.append(dot(entry),entry.title);names.append(item);}main.append(names);}
    main.append(chart(longest));
    const videos=known.flatMap(entry=>{const normal=usual(entry.numbers.videos);return entry.numbers.videos.map(video=>({entry,video,normal}));}).sort((a,b)=>b.video.views-a.video.views).slice(0,5);
    side.append(node('h2','Лучшие ролики'),node('p','за 28 дней','my-mono'));
    for(const {entry,video,normal} of videos){
      const line=link('',watchPage(video.video),true),text=node('span',undefined,'my-words'),meta=node('span',undefined,'my-mono');
      line.className='my-video';line.title=video.title;
      if(known.length>1)meta.append(dot(entry));
      meta.append(`${number(video.views)} просм.`);if(normal&&video.views>=1.5*normal)meta.append(' ',node('b',times(video.views/normal),'my-good'));
      text.append(node('span',video.title,'my-title'),meta);line.append(cover(video.video),text);side.append(line);
    }
    if(!videos.length)side.append(node('p','Просмотров у роликов пока нет.'));
    grid.append(main,side);
    return grid;
  }
  function covers(list=state.channels){
    const [off,waiting,failed]=['off','waiting','failed'].map(name=>list.some(entry=>entry.reach===name));
    if(!off&&!waiting&&!failed)return null;
    const line=node('p',undefined,'my-soft');
    if(off)line.append('Чтобы увидеть CTR обложек, включите ',link('YouTube Reporting API','https://console.cloud.google.com/apis/library/youtubereporting.googleapis.com',true),' в том же проекте Google Cloud, подождите пару минут и нажмите «Обновить».');
    else if(waiting)line.textContent='Отчёты о CTR обложек заказаны. YouTube пришлёт первые через 1–2 дня, тогда нажмите «Обновить».';
    else line.textContent='CTR обложек сейчас получить не удалось. Остальные числа свежие.';
    return line;
  }
  function rows(){
    const box=node('section',undefined,'my-panel my-rows');box.append(node('h2','Каналы'));
    for(const entry of state.channels){
      const item=node('article',undefined,'my-row'),name=node('div',undefined,'my-name'),warn=trouble(entry),words=node('div');
      words.append(node('h3',entry.title),node('span','профиль '+(entry.profile.number||entry.profile.name),'my-mono'));const soon=due(entry);if(soon)words.append(soon);name.append(dot(entry),words);item.append(name);
      if(entry.numbers?.last){
        const now=period(entry,length),views=node('div',undefined,'my-cell');views.append(node('b',number(now.views)),change(now));
        item.append(views,small(entry,now.days.map(item=>item.views)),facts(entry,now));
      }
      item.append(button('Подробнее',()=>show(entry.id)));if(warn)item.append(warn);
      box.append(item);
    }
    return box;
  }

  function detail(entry){
    const box=node('div',undefined,'my-body'),top=node('div',undefined,'my-top'),data={channel:entry.id},actions=node('div',undefined,'niche-actions'),warn=trouble(entry);
    actions.append(button('Обновить',()=>void act('Спрашиваю YouTube…','refresh',data,'Числа обновлены')),
      button('Открыть студию',()=>void act('Открываю профиль в AdsPower…','studio',data,'Студия открыта в профиле')),
      button('Отключить',async()=>{
        if(!confirm(`Отключить «${entry.title}»? Сохранённые числа удалятся. На самом канале ничего не изменится.`))return;
        const answer=await act('Отключаю…','remove',data,'Канал отключён');
        if(answer&&!answer.taken_back)say('Канал отключён здесь, но доступ у Google остался. Уберите доступ сами: myaccount.google.com/permissions',true);
      }));
    top.append(button('Все каналы',()=>show(null)),dot(entry),node('h2',entry.title),node('span','профиль '+(entry.profile.number||entry.profile.name),'my-mono'));const soon=due(entry);if(soon)top.append(soon);top.append(actions);
    box.append(top);if(warn)box.append(warn);
    if(!entry.numbers?.last)return box;
    const now=period(entry,length),normal=usual(entry.numbers.videos),panel=node('section',undefined,'my-panel'),board=node('div',undefined,'my-board');
    panel.append(node('p',`Просмотры с ${day(now.days[0].day)} по ${day(entry.numbers.last)}`,'my-soft'),node('p',number(now.views),'my-big'),change(now),chart([{entry,now}]));
    board.append(panel,tiles(entry,now));box.append(periods(),board);
    if(!entry.numbers.videos.length)return box;
    const rated=entry.numbers.videos.some(item=>item.impressions);
    const holder=node('div',undefined,'niche-table my-table'),table=node('table'),head=node('thead'),row=node('tr'),list=node('tbody');
    for(const name of ['Ролики за 28 дней','Просмотры',...(normal?['К обычному']:[]),...(rated?['CTR обложки']:[]),'Удержание','Смотрят','Вышел'])row.append(node('th',name));
    head.append(row);
    for(const video of entry.numbers.videos){
      const line=node('tr'),title=node('td'),name=link('',watchPage(video.video),true);
      name.className='my-video';name.append(cover(video.video),node('span',video.title));title.append(name);
      line.append(title,node('td',number(video.views)));
      if(normal){const cell=node('td');cell.append(multiple(video,normal));line.append(cell);}
      if(rated)line.append(node('td',video.impressions?percent(video.clicks/video.impressions*100):''));
      line.append(node('td',percent(video.averageViewPercentage)),node('td',clock(video.averageViewDuration)),node('td',video.published?day(video.published):''));
      list.append(line);
    }
    table.append(head,list);holder.append(table);box.append(holder);
    if(normal)box.append(node('p',`Обычный ролик канала набирает за этот срок ${number(normal)}: столько у ролика в середине списка.`,'niche-hint'));
    return box;
  }
  function periods(){
    const bar=node('div',undefined,'my-periods');
    for(const days of PERIODS){const item=button(`${days} дней`,()=>{length=days;draw();});item.setAttribute('aria-pressed',String(length===days));bar.append(item);}
    return bar;
  }

  function draw(){
    body.replaceChildren();
    const chosen=tab==='stats'&&state.channels.find(item=>item.id===opened);
    if(!chosen)body.append(tabs());
    if(tab==='plan'){body.append(plans.view(state));return;}
    if(!state.adspower||!state.google){
      const forms=node('div',undefined,'my-forms');
      forms.append(state.adspower?done('1. Ключ AdsPower'):adspowerForm(),state.google?done('2. Доступ Google'):googleForm());body.append(forms);return;
    }
    const entry=state.channels.find(item=>item.id===opened);
    if(entry){body.append(detail(entry));return;}
    opened=null;
    if(state.channels.length){
      const bar=node('div',undefined,'my-top'),when=state.channels.map(item=>item.updated_at).filter(Boolean).sort()[0],last=state.channels.map(item=>item.numbers?.last).filter(Boolean).sort()[0];
      bar.append(periods());
      if(when)bar.append(node('small','Обновлено '+new Date(when).toLocaleString('ru-RU',{day:'numeric',month:'long',hour:'2-digit',minute:'2-digit'})+(last?`. YouTube посчитал дни по ${day(last)}`:''),'my-when'));
      bar.append(button('Обновить',()=>void refreshAll(),'my-primary'));
      body.append(...[bar,totals(),covers(),overview(),todo(),rows()].filter(Boolean));
    }
    const setup=node('details',undefined,'my-setup'),keys=node('details',undefined,'my-setup'),forms=node('div',undefined,'my-forms');
    setup.open=connectOpen||state.waiting.length>0;setup.addEventListener('toggle',()=>{connectOpen=setup.open;});
    forms.append(adspowerForm(),googleForm());keys.append(node('summary','Ключ AdsPower и доступ Google'),forms);
    setup.append(node('summary','Подключить каналы'),profileList(),keys);body.append(setup);
  }
  function done(title){const panel=node('div',undefined,'niche-panel niche-form');panel.append(node('h2',title),node('p','Готово','my-good'));return panel;}

  draw();watch();void look();ticking=setInterval(countdown,20000);
  return {dispose(){gone=true;clearTimeout(timer);clearInterval(ticking);}};
}
