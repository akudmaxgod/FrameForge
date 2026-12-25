// «Выкладки»: what to publish, where and in how long.
import {node,button,field,link} from './niche-ui.mjs';
import {WEEK,addDays,agenda,daysBetween,local,rhythm,slotKey,slots,stateOf,until,when} from './publish-plan.mjs?v=1';
import {reminders,setReminders} from './plan-bell.mjs?v=1';

const EVERY=[['1','Каждый день'],['2','Через день'],['3','Через два дня'],['7','Раз в неделю'],['14','Раз в две недели'],['week','По дням недели'],['own','Свой шаг']];
const STATE={open:['Нет ролика','my-bad'],ready:['Ролик готов','my-good'],waiting:['Запланирован на YouTube','my-good'],done:['Выложено','my-good'],skip:['Пропущено намеренно','']};
const CELLS=14;

export function planner({act,draw,say,colorOf}){
  let editing=null;          // null: closed, {}: a new plan, otherwise the plan being changed
  const mark=(plan,at,value,done)=>act('Сохраняю…','plan-mark',{id:plan.id,slot:slotKey(at),mark:value},done);

  function form(state){
    const panel=node('form',undefined,'my-panel my-plan-form'),old=editing.id?editing:null,filled=editing.first?editing:null,start=filled?local(filled.first):addDays(new Date(new Date().setHours(18,0)),1);
    const who=node('select'),name=node('input'),often=node('select'),step=node('input'),days=node('div',undefined,'my-weekdays'),date=node('input'),time=node('input'),preview=node('p',undefined,'my-mono'),error=node('p',undefined,'my-bad');
    const taken=new Set(state.plans.filter(item=>item.id!==old?.id).map(item=>item.channel));
    for(const item of state.channels)if(!taken.has(item.id))who.add(new Option(item.title,item.id));
    who.add(new Option('Другой канал, впишу название',''));
    who.value=editing.channel??who.options[0].value;
    who.setAttribute('aria-label','Канал');often.setAttribute('aria-label','Как часто');
    name.maxLength=100;name.value=filled&&!filled.channel?filled.name:'';
    for(const [value,text] of EVERY)often.add(new Option(text,value));
    often.value=filled?.weekdays.length?'week':filled?EVERY.some(([value])=>value===String(filled.every))?String(filled.every):'own':'2';
    step.type='number';step.min=1;step.max=365;step.value=filled?.every||4;
    const boxes=WEEK.map((text,n)=>{const label=node('label'),box=node('input');box.type='checkbox';box.checked=filled?.weekdays.includes(n+1)??false;label.append(box,node('span',text));days.append(label);return box;});
    date.type='date';date.required=true;date.value=slotKey(start).slice(0,10);time.type='time';time.required=true;time.value=slotKey(start).slice(11);
    const read=()=>({every:often.value==='own'?Number(step.value):Number(often.value)||0,weekdays:often.value==='week'?boxes.flatMap((box,n)=>box.checked?[n+1]:[]):[],first:`${date.value}T${time.value}`});
    const nameField=field('Название канала',name),stepField=field('Раз в сколько дней',step);
    function update(){
      nameField.hidden=who.value!=='';stepField.hidden=often.value!=='own';days.hidden=often.value!=='week';error.textContent='';
      const plan=read(),now=new Date();
      const next=date.value&&time.value&&(plan.weekdays.length||plan.every>=1&&plan.every<=365)?slots(plan,now,addDays(new Date(Math.max(now,local(plan.first))),plan.weekdays.length?14:plan.every*3)).slice(0,4):[];
      preview.textContent=next.length?'Ближайшие: '+next.map(at=>at.toLocaleDateString('ru-RU',{weekday:'short',day:'numeric',month:'short'})).join(' · '):'';
    }
    const send=button('Сохранить график',()=>{},'primary'),actions=node('div',undefined,'niche-actions'),grid=node('div',undefined,'my-plan-fields');send.type='submit';
    actions.append(send,button('Отмена',()=>{editing=null;draw();}));
    if(old)actions.append(button('Убрать из плана',async()=>{
      if(!confirm(`Убрать «${old.name}» из плана? График и отметки удалятся.`))return;
      editing=null;await act('Убираю…','plan-drop',{id:old.id},'Канал убран из плана');
    }));
    grid.append(field('Канал',who),nameField,field('Как часто',often),stepField,field(old?'Отсчёт с даты':'Первая выкладка',date),field('Время',time));
    panel.append(node('h2',old?`График: ${old.name}`:'Новый график'),grid,days,preview,error,actions);
    panel.addEventListener('input',update);update();
    panel.addEventListener('submit',async event=>{
      event.preventDefault();
      const plan=read();
      if(!who.value&&!name.value.trim()){error.textContent='Впишите название канала.';name.focus();return;}
      if(often.value==='week'&&!plan.weekdays.length){error.textContent='Отметьте хотя бы один день недели.';return;}
      const data={...(old?{id:old.id}:{}),channel:who.value,name:name.value,...plan};editing=null;
      // Refused: the form comes back with what was typed.
      if(!await act('Сохраняю…','plan',data,'График сохранён')){editing={...old,...data};draw();}
    });
    return panel;
  }

  function tiles(all,now){
    const box=node('div',undefined,'my-totals'),first=all.list.find(item=>item.next&&!item.next.late);
    const cell=(name,value,hint,cls)=>{const item=node('div');item.append(node('span',name),node('b',value,cls),node('small',hint));box.append(item);return item;};
    const near=cell('Ближайшая выкладка',first?until(first.next.at,now):'Нет','text');near.querySelector('small').textContent=first?first.plan.name:'';near.querySelector('b').className='text';
    if(first)near.querySelector('b').dataset.until=+first.next.at;
    cell('Сегодня по плану',String(all.today),all.today?`выложено ${all.out}`:'выкладок нет');
    cell('Без ролика',String(all.empty),'на сегодня и завтра',all.empty?'my-bad':undefined);
    cell('Пропущено',String(all.late),all.late?'выложите или пропустите':'всё вовремя',all.late?'my-bad':undefined);
    return box;
  }
  function row({plan,next},state,now){
    const line=node('article',undefined,'my-due'),name=node('div',undefined,'my-name'),words=node('div'),own=state.channels.find(item=>item.id===plan.channel),actions=node('div',undefined,'niche-actions');
    words.append(node('h3',plan.name),node('span',rhythm(plan),'my-mono'));
    if(own){const dot=node('i',undefined,'my-dot');dot.style.background=colorOf(own);dot.setAttribute('aria-hidden','true');name.append(dot);}
    name.append(words);line.append(name);
    if(next){
      const time=node('div',undefined,'my-cell'),[text,cls]=STATE[next.state],status=node('div',undefined,'my-cell'),left=node('b',until(next.at,now),next.late?'my-bad':undefined);
      left.dataset.until=+next.at;time.append(left,node('p',when(next.at,now),'my-change'));
      status.append(node('p',next.late&&next.state==='open'?'Не выложено':text,next.state==='open'&&!next.late&&daysBetween(now,next.at)>1?'my-soft':cls));
      if(next.video)status.append(link(next.video.title||'Открыть ролик','https://www.youtube.com/watch?v='+encodeURIComponent(next.video.video),true));
      line.append(time,status);
      if(next.state!=='waiting'){
        if(next.late||daysBetween(now,next.at)<=1)actions.append(button('Выложено',()=>mark(plan,next.at,'done','Отмечено: выложено'),next.late||daysBetween(now,next.at)===0?'primary':undefined));
        if(next.late)actions.append(button('Пропустить',()=>mark(plan,next.at,'skip','Дата пропущена')));
        else{const ready=button('Ролик есть',()=>mark(plan,next.at,next.state==='ready'?'':'ready','Сохранено'));ready.setAttribute('aria-pressed',String(next.state==='ready'));actions.append(ready);}
      }
    }else line.append(node('p','Дат впереди нет','my-soft'));
    actions.append(button('График',()=>{editing=plan;draw();document.querySelector('.my-plan-form')?.scrollIntoView({block:'nearest'});}));
    line.append(actions);
    return line;
  }
  function calendar(state,now){
    const panel=node('section',undefined,'my-panel'),holder=node('div',undefined,'my-calendar'),table=node('table'),head=node('thead'),top=node('tr'),list=node('tbody'),from=addDays(new Date(now.getFullYear(),now.getMonth(),now.getDate()),-2);
    const dates=Array.from({length:CELLS},(_,n)=>addDays(from,n));
    top.append(node('th','Канал'));
    for(const date of dates){const cell=node('th');cell.append(node('span',WEEK[(date.getDay()||7)-1]),node('b',String(date.getDate())));if(!daysBetween(now,date))cell.className='today';top.append(cell);}
    head.append(top);
    for(const plan of state.plans){
      const line=node('tr'),title=node('th',plan.name);title.scope='row';title.title=plan.name;line.append(title);
      for(const date of dates){
        const cell=node('td'),at=slots(plan,date,new Date(addDays(date,1)-1))[0];
        if(!daysBetween(now,date))cell.className='today';
        if(at){
          const found=stateOf(plan,at,state.uploads[plan.channel]??[],now),past=at<now,old=past&&at<local(plan.since);
          const missed=past&&!old&&found.state!=='done'&&found.state!=='skip',word=missed?'Не выложено':old&&found.state==='open'?'До начала графика':found.state==='open'&&!past?'Ждёт ролика':STATE[found.state][0];
          // Up to the end of today a click means «out», later «the video is ready»; what YouTube told is not argued with.
          const press=daysBetween(now,at)<=0?'done':'ready',set=plan.marks[slotKey(at)],spot=button('',()=>mark(plan,at,set?'':press,'Сохранено'),`my-spot ${missed?'missed':old&&found.state==='open'?'old':found.state}`);
          spot.title=`${plan.name}, ${when(at,now)}: ${word}`;spot.setAttribute('aria-label',spot.title);spot.textContent={done:'✓',skip:'–',waiting:'✓',ready:'●'}[found.state]??'';
          if(missed)spot.textContent='!';
          if(found.video)spot.disabled=true;
          cell.append(spot);
        }
        line.append(cell);
      }
      list.append(line);
    }
    const legend=node('p',undefined,'my-legend');
    for(const [cls,sign,text] of [['open','','ждёт ролика'],['ready','●','ролик готов'],['done','✓','выложено или запланировано'],['missed','!','не выложено']]){const item=node('span');item.append(node('i',sign,`my-spot ${cls}`),text);legend.append(item);}
    table.append(head,list);holder.append(table);panel.append(node('h2','Две недели'),holder,legend,node('p','Нажмите на дату, чтобы поставить или снять отметку.','my-soft'));
    return panel;
  }

  return {
    busy:()=>editing!==null,
    view(state){
      const now=new Date(),box=node('div',undefined,'my-body'),top=node('div',undefined,'my-top'),remind=node('label',undefined,'my-mark'),tick=node('input');
      top.append(button('Добавить канал',()=>{editing={};draw();},'primary'));
      tick.type='checkbox';tick.checked=reminders();
      tick.addEventListener('change',async()=>{
        const answer=await setReminders(tick.checked);tick.checked=answer.on;say(answer.text,answer.bad);
      });
      remind.append(tick,node('span','Напоминать в Windows'));remind.title='За 3 часа, если нет ролика, и когда пора выложить. Работает, пока вкладка Миража открыта.';
      top.append(remind);
      box.append(top);
      if(editing)box.append(form(state));
      if(!state.plans.length){
        if(!editing){const empty=node('section',undefined,'my-panel');empty.append(node('h3','Графиков пока нет'),node('p','Добавьте канал и выберите, как часто на нём выходят ролики. Мираж покажет, через сколько следующая выкладка. Подключать канал к YouTube для этого не обязательно.','my-soft'));box.append(empty);}
        return box;
      }
      const all=agenda(state.plans,state.uploads,now),list=node('section',undefined,'my-panel my-dues');
      list.append(node('h2','Что и когда выкладывать'));for(const item of all.list)list.append(row(item,state,now));
      box.append(tiles(all,now),list,calendar(state,now));
      const free=state.channels.filter(item=>!state.plans.some(plan=>plan.channel===item.id));
      if(free.length&&!editing){const line=node('div',undefined,'my-top');line.append(node('span','Без графика:','my-soft'));for(const item of free)line.append(button(item.title,()=>{editing={channel:item.id};draw();}));box.append(line);}
      return box;
    },
  };
}
