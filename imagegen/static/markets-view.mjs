// «На других языках»: a found niche or the format of a picked channel, and where the place is free.
import {node,button,field,link,youtube} from './niche-ui.mjs';

const OFFERED=['ru','en','de','es','pl','pt','fr','tr'];
const colours={'свободно':'good','можно, но тесно':'warn','мало зрителей':'bad'};
const number=new Intl.NumberFormat('ru');
const capital=text=>text[0].toUpperCase()+text.slice(1);

export function marketsView({api,languages,submit,back,openSettings,search}){
  let channel='',data=null,busy=false,failed='',opened='',ticket=0,touched=false,chosen=new Set();
  const element=node('section',undefined,'markets'),head=node('header',undefined,'markets-head');
  const title=node('h2'),warning=node('p',undefined,'find-note'),table=node('div',undefined,'markets-list'),brief=node('p',undefined,'markets-brief');
  head.append(button('← Назад',back),title);
  const form=node('form',undefined,'niche-panel find-form'),idea=node('textarea');
  idea.rows=2;idea.maxLength=300;idea.placeholder='Пусто — DeepSeek опишет формат сам по названиям роликов';
  idea.oninput=()=>{touched=true;failed='';draw();};
  const ideaLabel=field('Что повторяем: предмет и подача',idea),box=node('fieldset'),chips=node('div',undefined,'find-chips');
  ideaLabel.className='markets-idea';box.append(node('legend','На каких языках проверить'),chips);
  const start=node('button','Проверить','primary'),price=node('span',undefined,'find-price'),note=node('p',undefined,'find-note'),go=node('div',undefined,'find-go');
  start.type='submit';start.dataset.testid='check-markets';note.setAttribute('role','status');go.append(start,price);
  const needKey=node('p',undefined,'find-note');
  needKey.append(document.createTextNode('Для проверки нужен DeepSeek. Добавьте его ключ в '),button('Настройках',openSettings),document.createTextNode('.'));
  form.append(ideaLabel,box,go,note,needKey);element.append(head,brief,warning,table,form);

  const done=code=>data?.languages[code]&&data.languages[code].verdict!=='не удалось проверить';
  const changed=()=>touched&&idea.value.trim()!==(data?.idea??'');
  function preselect(){
    const left=[...new Set([data.home,...OFFERED])].filter(code=>!done(code));
    chosen=new Set(left);
  }

  function row(code,result){
    const item=node('article',undefined,'market-row'),line=node('div',undefined,'market-line'),open=opened===code;
    const verdict=node('span',result.verdict,'niche-badge');verdict.dataset.tone=colours[result.verdict]??'';
    const more=button(open?'Скрыть':'Почему',()=>{opened=open?'':code;draw();table.querySelector(`[data-why="${code}"]`)?.focus();});
    more.dataset.why=code;more.setAttribute('aria-expanded',String(open));more.setAttribute('aria-label',(open?'Скрыть: ':'Почему: ')+languages[code][0]);
    // The found place is looked at with the queries that have already led to it.
    const queries=(data.queries?.[code]??result.queries??[]).slice(0,4),deeds=node('div',undefined,'market-actions');
    if(code!==data.home&&queries.length&&['свободно','можно, но тесно'].includes(result.verdict)){
      const deeper=button('Найти каналы',()=>search(code,queries));deeper.disabled=busy;
      deeper.setAttribute('aria-label','Найти каналы: '+languages[code][0]);deeper.title='Обычный поиск ниш '+languages[code][1]+': '+queries.join(', ');deeds.append(deeper);
    }
    deeds.append(more);
    const name=node('h3',capital(languages[code][0]));if(code===data.home)name.append(node('small',data.niche?' язык ниши':' язык канала'));
    line.append(name,verdict,node('span',result.demand?'Смотрят: '+result.demand:'','market-fact'),
      node('span',result.demand?(data.niche?'Каналов: ':'Соседей: ')+result.channels:'','market-fact'),deeds);
    item.append(line);
    if(!open)return item;
    const proof=node('div',undefined,'market-proof');proof.append(node('p',result.why));
    if(result.neighbours?.length){
      proof.append(node('h4','Кто уже так делает'));const list=node('ul');
      for(const entry of result.neighbours){
        const line=node('li'),home=youtube(entry.url),video=youtube(entry.video);
        line.append(home?link(entry.name,home.href,true):document.createTextNode(entry.name));
        const facts=[typeof entry.subs==='number'&&number.format(entry.subs)+' подп.',typeof entry.age==='number'&&'каналу '+number.format(entry.age)+' дн.',number.format(entry.views)+' просмотров: '].filter(Boolean).join(' · ');
        line.append(document.createTextNode(' · '+facts),video?link(entry.title,video.href,true):document.createTextNode(entry.title));list.append(line);
      }
      proof.append(list);
    }
    const near=(result.videos??[]).filter(video=>!video.same);
    if(near.length){
      proof.append(node('h4','Близкие ролики, но поданы иначе'));const list=node('ul');
      for(const video of near){
        const line=node('li'),target=youtube(video.url);
        line.append(target?link(video.title,target.href,true):document.createTextNode(video.title),document.createTextNode(` · ${video.channel} · ${number.format(video.views)} просмотров`));list.append(line);
      }
      proof.append(list);
    }
    if(result.queries?.length)proof.append(node('p','Искали: '+result.queries.join(', ')+(result.rewritten?'. Первые запросы вели не туда, их пришлось заменить.':''),'niche-micro-note'));
    if(result.checked_at)proof.append(node('p','Проверено '+new Date(result.checked_at).toLocaleDateString('ru-RU')+'. Числа верны на эту дату.','niche-micro-note'));
    item.append(proof);
    return item;
  }

  function sum(){
    const others=Object.entries(data.languages).filter(([code])=>languages[code]&&code!==data.home);
    const named=verdict=>others.filter(([,result])=>result.verdict===verdict).map(([code])=>languages[code][0]).join(', ');
    const free=named('свободно'),tight=named('можно, но тесно'),checked=others.filter(([code])=>done(code)).length;
    brief.replaceChildren();brief.hidden=!checked||data.languages[data.home]?.home_ok===false;      // nothing is promised by queries that failed at home
    if(checked)brief.append(node('b',free?'Свободно: '+free+'.':'Свободных языков пока не нашлось.'),document.createTextNode((tight?' Можно, но тесно: '+tight+'.':'')+` Проверено других языков: ${checked}.`));
  }

  function draw(){
    note.textContent=failed;
    title.textContent=data?'На других языках: '+data.name:'На других языках';ideaLabel.firstChild.textContent=data?.niche?'Что за ниша':'Что повторяем: предмет и подача';
    form.hidden=!data;table.replaceChildren();warning.textContent='';brief.hidden=true;
    if(!data)return;
    sum();
    const order={'свободно':0,'можно, но тесно':1,'мало зрителей':2},results=Object.entries(data.languages).filter(([code])=>languages[code]);
    results.sort((a,b)=>(order[a[1].verdict]??3)-(order[b[1].verdict]??3)||(b[1].level||0)/(b[1].usual||1)-(a[1].level||0)/(a[1].usual||1));
    table.append(...results.map(([code,result])=>row(code,result)));
    if(data.languages[data.home]?.home_ok===false)
      warning.textContent=data.niche?'На языке, где ниша найдена, запросы не нашли её роликов. Значит, запросы неточные и выводам ниже верить нельзя. Опишите нишу точнее и проверьте заново.':'На языке самого канала запросы не нашли ни его, ни похожих. Значит, запросы неточные и выводам ниже верить нельзя. Опишите формат точнее и проверьте заново.';
    const focused=chips.contains(document.activeElement)?document.activeElement.dataset.value:undefined;
    const fresh=changed();
    chips.replaceChildren(...Object.entries(languages).map(([code,[name]])=>{
      const chip=button(capital(name)+(!fresh&&done(code)?' ✓':''),()=>{chosen.has(code)?chosen.delete(code):chosen.add(code);failed='';draw();},'find-chip');
      chip.dataset.value=code;chip.setAttribute('aria-pressed',String(chosen.has(code)));return chip;
    }));
    if(focused!==undefined)[...chips.children].find(chip=>chip.dataset.value===focused)?.focus();
    const codes=[...chosen];
    if(codes.length&&!chosen.has(data.home)&&(fresh||!data.languages[data.home]?.home_ok))codes.unshift(data.home);
    // A language checked for the first time also needs a measure of what is usual there.
    const minutes=Math.max(1,Math.round(codes.reduce((sum,code)=>sum+(data.measured.includes(code)?.7:1.2),0)));
    price.textContent=!codes.length?'Выберите хотя бы один язык.':`Языков: ${codes.length}, около ${minutes} мин, ИИ не дороже $${String(data.limit).replace('.',',')}`
      +(fresh&&results.length?'. Описание изменилось: прежние выводы будут удалены.':'');
    price.classList.toggle('is-wrong',!codes.length);
    needKey.hidden=data.ai;start.disabled=busy||!codes.length||!data.ai;
    start.textContent=busy?'Идёт проверка…':results.length&&codes.every(done)&&!fresh?'Проверить снова':'Проверить';
  }
  form.onsubmit=event=>{
    event.preventDefault();
    if(start.disabled)return;
    failed='';
    void submit({channel,languages:[...chosen],idea:touched?idea.value.trim():data.idea});
  };
  async function load(first,niche){
    const mine=++ticket,id=channel;
    try{
      const next=niche?await api('/niches/markets/niche',niche):await api('/niches/markets/'+encodeURIComponent(id));
      if(mine!==ticket||id!==channel)return;
      channel=next.channel;
      data=next;
      if(!touched||first)idea.value=data.idea;
      if(first)preselect();
    }catch(error){
      if(mine!==ticket)return;
      failed=error.status===404&&!data?'Не найдено, или программу нужно перезапустить.':error.message;
      if(!data)warning.textContent=failed;
      note.textContent=failed;return;
    }
    draw();
  }
  return {element,draw,
    // A channel comes as its id, a found niche as {name, language, queries, videos}.
    open(target){const niche=typeof target==='object'?target:undefined;channel=niche?'':target;data=null;opened='';failed='';touched=false;draw();return load(true,niche);},
    // Called while the check goes on: ready languages appear one by one.
    refresh:()=>channel?load(false):undefined,
    finish(){touched=false;return load(true);},
    channel:()=>channel,
    lock(value){if(busy!==value){busy=value;draw();}},
    say(text){failed=text;note.textContent=text;}
  };
}
