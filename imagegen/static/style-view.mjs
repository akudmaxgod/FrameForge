// «Как это сделано»: techniques of a picked channel, each proved by frames of its videos.
import {node,button,link,youtube} from './niche-ui.mjs';

const tones={'умеет':'good','частично':'warn','пока нет':'bad'};
const titles={base:'Что в кадре',over:'Поверх кадра',join:'Смена кадров',move:'Движение кадра'};
const shareOf={base:'кадров',over:'кадров',join:'смен',move:'планов'};
const capital=text=>text[0].toUpperCase()+text.slice(1);
const plural=new Intl.PluralRules('ru');
const videosText=count=>count+' '+({one:'ролике',few:'роликах',many:'роликах'}[plural.select(count)]);
const clock=seconds=>`${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}`;
const dollars=value=>'$'+value.toFixed(3).replace('.',',');

export function styleView({api,languages,submit,back,openSettings,openDraft,onProfile}){
  let channel='',data=null,busy=false,failed='',ticket=0,shown=null,playing=false,film=0;
  const element=node('section',undefined,'markets made-study'),head=node('header',undefined,'markets-head'),title=node('h2');
  head.append(button('← Назад',back),title);
  const trust=node('p',undefined,'find-note'),result=node('div',undefined,'made-result');
  const form=node('form',undefined,'niche-panel find-form'),links=node('fieldset'),inputs=[0,1,2].map(n=>{
    const input=node('input');input.type='text';input.maxLength=300;input.placeholder='Ссылка на ролик';input.setAttribute('aria-label','Ролик '+(n+1));
    input.oninput=()=>{failed='';controls();};return input;
  });
  links.className='made-links';links.append(node('legend','Какие ролики разобрать'),...inputs);
  const start=node('button','Разобрать','primary'),price=node('span',undefined,'find-price'),note=node('p',undefined,'find-note'),go=node('div',undefined,'find-go');
  start.type='submit';start.dataset.testid='study-style';note.setAttribute('role','status');go.append(start,price);
  const drop=button('Удалить разбор и его кадры',()=>void change('remove',{}));go.append(drop);
  const needKey=node('p',undefined,'find-note');
  needKey.append(document.createTextNode('Кадры смотрит Google. Добавьте его ключ в '),button('Настройках',openSettings),document.createTextNode('.'));
  form.append(links,go,note,needKey);
  // The way from the kept techniques to an own video.
  const mine=node('section',undefined,'niche-panel made-profile'),nameBox=node('input'),make=button('Сделать профиль',()=>void work(async id=>{
    const next=await api('/niches/style/profile',{channel:id,name:nameBox.value.trim()});onProfile();
    return ()=>{data=next;said='Профиль сохранён. Он появился в «Историях», в блоке «Выбрать стиль».';compared=null;};}),'primary');
  const forget=button('Удалить профиль',()=>{
    if(!sure){sure=true;said='Профиль исчезнет из списков. Уже созданные по нему проекты останутся как есть.';drawMine();return;}
    void work(async id=>{const next=await api('/niches/style/profile-remove',{channel:id});onProfile();return ()=>{data=next;said='Профиль удалён.';topics=[];compared=null;};});
  });forget.dataset.testid='remove-profile';
  nameBox.type='text';nameBox.maxLength=100;nameBox.setAttribute('aria-label','Название моего профиля');nameBox.oninput=()=>drawMine();
  const nameLine=node('div',undefined,'find-go made-name'),passport=node('div',undefined,'made-passport'),pilot=node('div',undefined,'made-pilot'),ours=node('div',undefined,'made-compare'),saying=node('p',undefined,'find-note');
  saying.setAttribute('role','status');nameLine.append(nameBox,make,forget);
  const tongue=node('select');tongue.setAttribute('aria-label','Язык пробного ролика');for(const [code,[name]] of Object.entries(languages))tongue.add(new Option(capital(name),code));
  const think=button('Предложить три темы',()=>void work(async id=>{const found=(await api('/niches/style/topics',{channel:id,language:tongue.value})).topics;return ()=>{topics=found;};}));
  const choices=node('div',undefined,'made-topics'),pilotLine=node('div',undefined,'find-line'),tongueLabel=node('label');tongueLabel.append(node('span','Язык'),tongue);pilotLine.append(tongueLabel,think);
  pilot.append(node('h4','Пробный ролик на минуту'),node('p','Mirage предложит темы и напишет текст по найденному строению рассказа. Текст откроется в «Историях»: его можно поправить до запуска.','niche-micro-note'),pilotLine,choices);
  mine.append(node('h3','Мой профиль'),node('p','Из отмеченных «Беру» собирается стиль, по которому Mirage создаёт новые ролики.','niche-micro-note'),nameLine,saying,passport,pilot,ours);
  element.append(head,trust,result,mine,form);
  const toMine=button('К моему профилю ↓',()=>{mine.scrollIntoView({behavior:'smooth',block:'start'});nameBox.focus({preventScroll:true});});head.append(toMine);
  let working=false,said='',topics=[],compared=null,project=0,sure=false,turn=0;
  async function work(action){
    // `action` returns what to show; another channel opened meanwhile must not get it.
    if(working)return;working=true;sure=false;said='Готовлю…';drawMine();const mine=++turn;let show;
    try{show=await action(channel);}catch(error){show=()=>{said=error.message;};}
    if(mine!==turn)return;
    working=false;said='';show?.();draw();
  }

  const picture=(video,n)=>`/api/niches/style/${channel}/${video}/${n}`;
  const wanted=()=>inputs.map(input=>input.value.trim()).filter(Boolean);
  function controls(){
    const count=wanted().length;
    price.textContent=count?`Роликов: ${count}, ИИ не дороже ${dollars(data?.limit??0)}`:'Нужна хотя бы одна ссылка.';
    price.classList.toggle('is-wrong',!count);note.textContent=failed;
    needKey.hidden=!data||data.ai;start.disabled=busy||!count||!data?.ai;drop.hidden=!data?.study;drop.disabled=busy;
    start.textContent=busy?'Идёт разбор…':data?.study?'Разобрать заново':'Разобрать';
  }
  function select(video,frame,time){shown={video,frame,time};playing=false;draw();}

  function viewer(){
    const box=node('div',undefined,'made-viewer'),stage=node('div',undefined,'made-stage'),info=data.study.videos.find(video=>video.id===shown.video);
    const target=youtube('https://www.youtube.com/watch?v='+shown.video),second=Math.max(0,Math.floor(shown.time)-1);
    if(playing){
      const player=node('iframe');player.title='Ролик: '+info.title;player.allow='autoplay; encrypted-media; fullscreen';player.referrerPolicy='strict-origin-when-cross-origin';
      player.src=`https://www.youtube-nocookie.com/embed/${target.id}?start=${second}&autoplay=1`;stage.append(player);
    }else{
      const image=node('img');image.src=picture(shown.video,shown.frame);image.alt='Кадр ролика на '+clock(shown.time);
      stage.append(image,button('▶ Смотреть с '+clock(shown.time),()=>{playing=true;draw();},'made-play'));
    }
    const line=node('p');line.append(link(info.title||'Ролик',target.href+'&t='+second+'s',true),document.createTextNode(' · '+clock(shown.time)));
    box.append(stage,line);return box;
  }

  function strip(){
    const box=node('div',undefined,'made-film'),tabs=node('div',undefined,'find-chips');
    data.study.videos.forEach((video,n)=>{
      const chip=button('Ролик '+(n+1),()=>{film=n;textNote=judgeNote='';draw();},'find-chip');chip.title=video.title;chip.setAttribute('aria-pressed',String(film===n));tabs.append(chip);
    });
    const video=data.study.videos[film]??data.study.videos[0],line=node('div',undefined,'made-strip');
    video.times.forEach((time,n)=>{
      const answer=video.frames[n],item=button('',()=>select(video.id,n,time)),image=node('img');
      image.src=picture(video.id,n);image.alt='';image.loading='lazy';image.width=128;image.height=72;
      const name=answer?.base??'не разобрано';item.append(image,node('span',clock(time)));
      item.title=[name,...(answer?.over??[])].join(', ');item.setAttribute('aria-label',clock(time)+': '+item.title);
      item.setAttribute('aria-pressed',String(shown?.video===video.id&&shown.frame===n));line.append(item);
    });
    box.append(node('h3','Весь ролик по кадрам'),tabs,line);return box;
  }

  // --- strong and weak sides of the chosen video ---
  const count=value=>new Intl.NumberFormat('ru',{notation:'compact',maximumFractionDigits:1}).format(value);
  function playAt(video,time){
    const near=video.times.reduce((best,at,n)=>Math.abs(at-time)<Math.abs(video.times[best]-time)?n:best,0);
    shown={video:video.id,frame:near,time};playing=true;draw();result.querySelector('.made-top')?.scrollIntoView({behavior:'smooth',block:'nearest'});
  }
  let judging='',judgeNote='';
  async function judge(video){
    const id=channel,mine=++ticket;judging=video;judgeNote='';draw();
    try{const next=await api('/niches/style/review',{channel:id,video});if(id===channel){if(mine===ticket)data=next;else void load();}}
    catch(error){if(id===channel)judgeNote=error.status===404?'Перезапустите программу, чтобы оценить ролик.':error.message;}
    if(id===channel){judging='';draw();}
  }
  function interestChart(video,interest){
    const box=node('figure',undefined,'made-interest'),plot=node('div',undefined,'made-interest-plot'),tip=node('span',undefined,'made-interest-tip'),length=interest.duration,values=interest.values;
    const points=values.map((value,n)=>`${(n/(values.length-1)*1000).toFixed(1)},${(100-value*92).toFixed(1)}`).join(' ');
    plot.innerHTML=`<svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true"><polygon points="0,100 ${points} 1000,100"/><polyline points="${points}"/><line x1="0" y1="0" x2="0" y2="100" hidden/></svg>`;
    const cross=plot.querySelector('line');tip.hidden=true;plot.append(tip);
    const at=event=>{const area=plot.getBoundingClientRect();return Math.max(0,Math.min(1,(event.clientX-area.left)/area.width));};
    plot.onpointermove=event=>{
      const part=at(event),value=values[Math.round(part*(values.length-1))];
      cross.removeAttribute('hidden');cross.setAttribute('x1',part*1000);cross.setAttribute('x2',part*1000);
      tip.hidden=false;tip.style.left=Math.max(6,Math.min(94,part*100))+'%';tip.textContent=`${clock(part*length)} · ${Math.round(value*100)}%`;
    };
    plot.onpointerleave=()=>{tip.hidden=true;cross.setAttribute('hidden','');};
    plot.onclick=event=>playAt(video,at(event)*length);
    const line=(title,mark,times)=>{
      if(!times.length)return;const row=node('div',undefined,'made-interest-line');row.append(node('span',mark+' '+title));
      for(const time of times){const jump=button(clock(time),()=>playAt(video,time));jump.setAttribute('aria-label',`${title}: ${clock(time)}`);row.append(jump);}box.append(row);
    };
    const ends=node('div',undefined,'made-interest-ends');ends.append(node('span','0:00'),node('span',clock(length)));
    box.append(node('h4','Что зрители пересматривают'),plot,ends);
    line('Пересматривают чаще','▲',interest.again);line('Интерес ниже всего','▽',interest.least);
    box.append(node('figcaption','График YouTube «самые популярные моменты», 100% — самое пересматриваемое место после начала. Это не удержание: его видит только автор канала.','niche-micro-note'));
    return box;
  }
  function lesson(video,kind,item,n){
    const box=node('li',undefined,'made-lesson'),head=node('div',undefined,'made-line'),name=video.id+':'+n;box.dataset.kind=kind;
    const take=button(item.take?'✓ Беру':'Не беру',()=>void change('keep',{kind,name,take:!item.take}),'made-take');
    take.setAttribute('aria-pressed',String(item.take));take.setAttribute('aria-label','Беру совет: '+item.do);
    head.append(node('b',item.what),take);
    const own=node('p');own.append(node('b','Как сделать у себя: '),document.createTextNode(item.do));
    const proof=node('div',undefined,'made-proofs');
    if(item.at!==null&&item.at!==undefined){const jump=button('▶ '+clock(item.at),()=>playAt(video,item.at));jump.setAttribute('aria-label','Смотреть место '+clock(item.at));proof.append(jump);}
    for(const text of item.proofs.length?item.proofs:['мнение ИИ, без доказательства'])proof.append(node('span',text,'niche-badge'));
    box.append(head,own,proof);return box;
  }
  function verdict(){
    const video=data.study.videos[film]??data.study.videos[0],review=data.study.reviews?.[video.id],box=node('section',undefined,'made-review');
    box.append(node('h3','Сильные и слабые стороны'+(data.study.videos.length>1?`: ролик ${data.study.videos.indexOf(video)+1}`:'')));
    if(!review){
      const ask=button(judging?'Смотрю ролик глазами зрителей…':'Найти сильные и слабые стороны',()=>void judge(video.id),'primary'),line=node('div',undefined,'niche-actions'),said=node('p',judgeNote,'niche-micro-note');
      said.setAttribute('role','status');ask.disabled=Boolean(judging)||busy;line.append(ask,node('span','До минуты, ИИ дешевле цента','find-price'));
      box.append(node('p','Мираж сверит речь ролика, обложку, график пересмотров и комментарии: что сработало, что нет и как сделать лучше.','niche-micro-note'),line,said);return box;
    }
    const facts=review.stats,line=node('p',[facts.views&&count(facts.views)+' просмотров',facts.times&&(facts.times>1.2?`в ${String(facts.times).replace('.',',')} раза больше обычного ролика канала`:facts.times<.8?'меньше обычного ролика канала':'как обычный ролик канала'),facts.subs&&`${String(facts.subs).replace('.',',')} просмотра на подписчика`,
      facts.likes&&`лайков на 1000 просмотров: ${String(facts.likes).replace('.',',')}`,facts.day&&'вышел '+new Date(facts.day).toLocaleDateString('ru-RU')].filter(Boolean).join(' · '),'market-fact');
    box.append(line);
    if(review.interest)box.append(interestChart(video,review.interest));
    const about=node('div',undefined,'made-passport'),add=(title,text)=>{if(text){const row=node('p');row.append(node('b',title+': '),document.createTextNode(text));about.append(row);}};
    if(review.cover){add('Обложка',review.cover.shown);add('Слова на обложке',review.cover.words);add('Почему нажимают',review.cover.hook);add('Что мешает на обложке',review.cover.weak);}
    add('Обещание и ответ',review.promise);add('Первые 30 секунд',review.hook);if(about.childElementCount)box.append(about);
    const sides=node('div',undefined,'made-sides');
    for(const [kind,title] of [['strong','✓ Что сделано сильно'],['weak','✕ Где ролик слабый']]){
      const side=node('div'),list=node('ul');side.append(node('h4',title));
      if(review[kind].length){review[kind].forEach((item,n)=>list.append(lesson(video,kind,item,n)));side.append(list);}else side.append(node('p','Ничего заметного.','niche-micro-note'));
      sides.append(side);
    }
    box.append(sides);
    if(review.likes||review.dislikes||review.asks){
      const people=node('div',undefined,'made-passport'),row=(title,text)=>{if(text){const p=node('p');p.append(node('b',title+': '),document.createTextNode(text));people.append(p);}};
      people.append(node('h4','Что пишут зрители'));row('Хвалят',review.likes);row('Ругают',review.dislikes);row('Просят',review.asks);box.append(people);
    }
    if(review.plan.length){const list=node('ol',undefined,'made-plan');for(const step of review.plan)list.append(node('li',step));box.append(node('h4','Как сделать не хуже'),list);}
    box.append(node('p',`Комментариев прочитано: ${review.comments}. Советы с отметкой «Беру» войдут в «Мой профиль» и в тексты по нему; после выбора нажмите там «Обновить профиль».`,'niche-micro-note'));
    return box;
  }

  // The whole narration without times: read from the server only when it is asked for.
  let texts={},reading='',textNote='';
  async function readText(video){
    const id=channel;reading=video;textNote='';draw();
    try{const reply=await api(`/niches/style/${id}/${video}/text`);if(id===channel)texts[video]=reply;}
    catch(error){if(id===channel)textNote=error.status===404?'Перезапустите программу, чтобы открыть текст ролика.':error.message;}
    if(id===channel){reading='';draw();}
  }
  function narration(){
    const video=data.study.videos[film]??data.study.videos[0],ready=texts[video.id],box=node('div',undefined,'made-text'),line=node('div',undefined,'niche-actions');
    const said=node('p',textNote,'niche-micro-note');said.setAttribute('role','status');
    box.append(node('h3',data.study.videos.length>1?`Текст ролика ${data.study.videos.indexOf(video)+1}`:'Текст ролика'));
    if(!ready){
      const open=button(reading?'Беру текст…':'Показать полный текст',()=>void readText(video.id));open.disabled=Boolean(reading);line.append(open);box.append(line,said);return box;
    }
    const area=node('textarea');area.value=ready.text;area.readOnly=true;area.rows=14;area.setAttribute('aria-label','Полный текст ролика');
    const copy=button('Скопировать текст',async()=>{
      try{await navigator.clipboard.writeText(ready.text);}catch{area.select();document.execCommand('copy');}
      said.textContent='Скопировано.';
    },'primary');
    line.append(copy,node('span',`Слов: ${ready.words.toLocaleString('ru-RU')}`,'market-fact'));
    box.append(line,said,area,node('p','Текст взят из субтитров YouTube: в автоматических бывают ошибки и нет знаков препинания. Это чужой текст: берите строение и факты, а не фразы.','niche-micro-note'));
    return box;
  }

  function card(item){
    const box=node('article',undefined,'market-row made-card'),place=item.places[0],image=node('img'),look=button('',()=>select(place.video,place.frame,place.time),'made-cover');
    image.src=picture(place.video,place.frame);image.alt='';image.loading='lazy';look.append(image);look.setAttribute('aria-label','Показать пример: '+item.name);
    const body=node('div',undefined,'made-body'),line=node('div',undefined,'made-line'),badge=node('span','Мираж: '+item.status,'niche-badge');badge.dataset.tone=tones[item.status];
    const take=button(item.take?'✓ Беру':'Не беру',()=>void change('keep',{kind:item.kind,name:item.name,take:!item.take}),'made-take');
    take.setAttribute('aria-pressed',String(item.take));take.setAttribute('aria-label','Беру приём: '+item.name);
    line.append(node('h4',item.name),badge,take);
    body.append(line,node('p',`${item.share}% ${shareOf[item.kind]}, в ${videosText(item.videos)} из ${data.study.videos.length}`,'market-fact'),node('p',item.about+' '+item.how,'niche-micro-note'));
    const places=node('div',undefined,'made-places');
    for(const spot of item.places.slice(0,8)){
      const jump=button(clock(spot.time),()=>select(spot.video,spot.frame,spot.time));
      jump.title=data.study.videos.find(video=>video.id===spot.video)?.title??'';places.append(jump);
    }
    body.append(places);box.append(look,body);return box;
  }

  function drawMine(){
    const study=data?.study,made=data?.profile,taken=(study?.techniques??[]).filter(item=>item.take).length;
    mine.hidden=toMine.hidden=!study&&!made;if(mine.hidden)return;
    nameBox.hidden=make.hidden=!study;forget.hidden=!made;forget.disabled=working||busy;forget.textContent=sure?'Точно удалить профиль':'Удалить профиль';
    make.textContent=made?'Обновить профиль':'Сделать профиль';make.disabled=working||busy||!taken||!nameBox.value.trim();
    saying.textContent=said||(!study?'Разбор удалён, профиль работает. Новый разбор канала продолжит этот же профиль.':!taken?'Отметьте «Беру» хотя бы у одного приёма.':'');
    passport.hidden=pilot.hidden=ours.hidden=!made;if(!made)return;
    passport.replaceChildren(node('h4',`${made.name}, версия ${made.version}`));
    for(const [title,key] of [['Стиль','style_prompt'],['Линии','line_style'],['Фон','background_style'],['Планы и свет','composition_rules'],['Движение и темп','animation_rules'],['Строение рассказа','story_rules']])
      if(made[key]){const line=node('p');line.append(node('b',title+': '),document.createTextNode(made[key]));passport.append(line);}
    pilot.hidden=ours.hidden=!study;if(!study)return;
    think.disabled=working;
    choices.replaceChildren(...topics.map(topic=>{
      const box=node('article',undefined,'market-row'),go=button('Написать текст',()=>void work(async id=>{
        const draft=await api('/niches/style/script',{channel:id,language:tongue.value,title:topic.title,idea:topic.idea});return ()=>openDraft(draft);}));
      go.disabled=working;go.setAttribute('aria-label','Написать текст: '+topic.title);box.append(node('h4',topic.title),node('p',topic.idea),go);return box;
    }));
    if(!compared){compared={projects:[]};const id=channel;api(`/niches/style/${id}/compare`).then(next=>{if(id===channel){compared=next;drawMine();}},()=>{});}
    ours.replaceChildren();const list=compared.projects,chosen=list[project]??list[0];if(!chosen)return;
    const pick=node('select');pick.setAttribute('aria-label','Мой ролик');list.forEach((item,n)=>pick.add(new Option(item.title,n)));pick.value=String(list.indexOf(chosen));pick.onchange=()=>{project=Number(pick.value);drawMine();};
    const line=node('div',undefined,'find-line'),label=node('label');label.append(node('span','Мой ролик'),pick);line.append(label,node('span',`Готово кадров: ${chosen.ready} из ${chosen.frames}`,'market-fact'));
    ours.append(node('h4','У них и у нас'),line);
    if(typeof chosen.ai_share==='number')ours.append(node('p',`Кадры Миража занимают ${chosen.ai_share}% ролика`+(chosen.ai_share>40?'. Практики советуют не больше 40%: добавьте съёмку, архив или фото через поиск материалов. Это совет, а не правило YouTube.':'.'),chosen.ai_share>40?'find-note':'market-fact'));
    for(const item of study.techniques.filter(item=>item.take)){
      const row=node('div',undefined,'made-pair'),place=item.places[0],theirs=node('img'),side=node('div',undefined,'made-ours'),found=chosen.ours[item.kind+':'+item.name];
      theirs.src=picture(place.video,place.frame);theirs.alt='У них: '+item.name;theirs.loading='lazy';
      const frames=Array.isArray(found)?found:item.kind==='base'&&!found?[]:null;
      if(Array.isArray(found)&&found.some(frame=>frame.asset))for(const frame of found.filter(frame=>frame.asset).slice(0,3)){const image=node('img');image.src='/api/assets/'+frame.asset;image.alt='У нас, кадр '+frame.position;image.loading='lazy';side.append(image);}
      else if(Array.isArray(found))side.append(node('p','Выбрано кадров: '+found.length+', картинок ещё нет.'));
      else if(found)side.append(node('p','Есть в монтаже: '+found));
      else if(frames&&chosen.ours.usual.length&&['рисунок','фото','съёмка','нарисованный герой'].includes(item.name))for(const frame of chosen.ours.usual.slice(0,3)){const image=node('img');image.src='/api/assets/'+frame.asset;image.alt='У нас, кадр '+frame.position;image.loading='lazy';side.append(image);}
      else side.append(node('p','Пока нет. '+item.how));
      row.append(node('b',item.name),theirs,side);ours.append(row);
    }
  }

  function draw(){
    title.textContent=data?'Как это сделано: '+data.name:'Как это сделано';
    form.hidden=!data;trust.textContent=!data?failed:'';
    controls();drawMine();
    const study=data?.study,film_at=result.querySelector('.made-strip')?.scrollLeft??0,focused=result.contains(document.activeElement)?document.activeElement.getAttribute('aria-label'):null;
    if(!study){result.replaceChildren();return;}
    shown??=(({video,frame,time})=>({video,frame,time}))(study.techniques[0].places[0]);
    if(study.agreement!==null&&study.agreement<80)trust.textContent=`Разбор неточный: один и тот же лист Google дважды описал по-разному (совпало ${study.agreement}%). Проверяйте приёмы по кадрам.`;
    else if(study.known<80)trust.textContent=`Google разобрал только ${study.known}% кадров. Доли посчитаны по ним.`;
    const facts=node('div',undefined,'made-facts'),fact=(name,text)=>{const box=node('div');box.append(node('b',name),node('span',text));facts.append(box);};
    if(study.exact_pace)fact('Темп','картинка меняется раз в '+String(study.exact_pace).replace('.',',')+' с');
    else if(study.pace)fact('Темп','картинка меняется не реже, чем раз в '+study.pace+' с');
    if(study.words_per_minute)fact('Речь',study.words_per_minute+' слов в минуту');
    if(study.titles)fact('Надписи',study.titles);
    if(study.sizes.length)fact('Крупность',study.sizes.map(item=>`${item.name} ${item.share}%`).join(', '));
    if(study.backgrounds.length)fact('Фон',study.backgrounds.map(item=>item.name).join(', '));
    if(typeof study.ai_share==='number')fact('Картинки от ИИ',`похоже, ${study.ai_share}% кадров — оценка Google на глаз`+(study.ai_share>40?'. Практики советуют не больше 40%':''));
    const colours=node('div'),dots=node('span',undefined,'made-colours');colours.append(node('b','Цвета'),dots);
    for(const colour of study.videos[film]?.palette??study.videos[0].palette){const dot=node('i');dot.style.background=colour;dot.title=colour;dots.append(dot);}
    facts.append(colours);
    const top=node('div',undefined,'made-top');top.append(viewer(),facts);
    const typed=result.querySelector('.made-text textarea')?.scrollTop??0;
    result.replaceChildren(top,strip(),verdict(),narration());const area=result.querySelector('.made-text textarea');if(area)area.scrollTop=typed;
    for(const kind of ['base','over','join','move']){
      const items=study.techniques.filter(item=>item.kind===kind);
      if(items.length){const list=node('div',undefined,'made-list');list.append(...items.map(card));result.append(node('h3',titles[kind]),list);}
    }
    if(study.story){
      const box=node('div',undefined,'made-story'),add=(title,text)=>{if(text){const line=node('p');line.append(node('b',title+': '),document.createTextNode(text));box.append(line);}},list=node('ol');
      add('Начало',study.story.opening);for(const block of study.story.blocks){const line=node('li');line.append(node('b',block.name+'. '),document.createTextNode(block.what));list.append(line);}
      box.append(list);add('Повторяется',study.story.repeat);add('Конец',study.story.ending);add('Тон',study.story.tone);result.append(node('h3','Как построен рассказ'),box);
    }
    if(study.gaps?.length)result.append(node('p','Не удалось узнать: '+study.gaps.join('; ')+'.','find-note'));
    result.append(node('p',`Доли картинок посчитаны по кадрам раз в несколько секунд, переходы и движение — по трём отрезкам первого ролика. Берём приёмы и темп; чужие кадры, герои и тексты в ваши ролики не попадают. Разбор стоил ${dollars(study.cost)}.`,'niche-micro-note'));
    result.querySelector('.made-strip').scrollLeft=film_at;
    if(focused)[...result.querySelectorAll('[aria-label]')].find(item=>item.getAttribute('aria-label')===focused)?.focus({preventScroll:true});
  }

  async function change(action,extra){
    const mine=++ticket;
    try{const next=await api('/niches/style/'+action,{channel,...extra});if(mine===ticket){data=next;failed=said='';sure=false;if(action==='remove'){shown=null;topics=[];}}}
    catch(error){if(mine===ticket)failed=error.message;}
    if(mine===ticket)draw();
  }
  form.onsubmit=event=>{event.preventDefault();if(start.disabled)return;failed='';void submit({channel,videos:wanted()});};
  async function load(){
    const mine=++ticket;
    try{
      const next=await api('/niches/style/'+channel);if(mine!==ticket)return;
      const first=!data;data=next;shown=null;film=0;
      compared=null;
      if(first){nameBox.value=next.profile?.name??'';if(languages[next.language])tongue.value=next.language;}
      if(first)inputs.forEach((input,n)=>{input.value=(next.study?.videos.map(video=>'https://www.youtube.com/watch?v='+video.id)??next.offered)[n]??'';});
    }catch(error){if(mine!==ticket)return;failed=error.status===404&&!data?'Канал не найден, или программу нужно перезапустить.':error.message;}
    draw();
  }
  return {element,draw,
    open(id){channel=id;data=null;shown=null;failed='';said='';topics=[];compared=null;project=0;texts={};reading=textNote=judging=judgeNote='';working=sure=false;turn++;draw();return load();},
    finish:load,channel:()=>channel,
    lock(value){if(busy!==value){busy=value;controls();drawMine();}},
    say(text){failed=text;if(data)controls();else draw();}
  };
}
