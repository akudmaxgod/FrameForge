// «Очередь проектов»: по проекту на аккаунт Google, остальные ждут.
const STATES={waiting:'ждёт',running:'генерируется',paused:'пауза',check:'нужна ваша проверка',done:'готово',problem:'не вышло'};
const node=(tag,text,cls)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text!==undefined)item.textContent=text;return item;};
const plural=(count,one,few,many)=>count%10===1&&count%100!==11?one:[2,3,4].includes(count%10)&&![12,13,14].includes(count%100)?few:many;

export function queueSummary(view){
  if(!view)return '';
  const count=state=>view.entries.filter(entry=>entry.state===state).length;
  const attention=count('problem')+count('check'),parts=[];
  if(count('running'))parts.push('в работе '+view.entries.filter(entry=>entry.state==='running').map(entry=>`«${entry.title}» ${entry.ready} из ${entry.total}`).join(', '));
  if(count('paused'))parts.push(`на паузе ${count('paused')}`);
  if(count('waiting'))parts.push(`${plural(count('waiting'),'ждёт','ждут','ждут')} ${count('waiting')}`);
  if(attention)parts.push(`${plural(attention,'требует','требуют','требуют')} внимания: ${attention}`);
  if(!parts.length)return '';
  return 'Очередь'+(view.paused?' остановлена':'')+': '+parts.join(', ');
}

// Opens every missing Flow tab and reports the ones the browser has blocked.
export async function openMissingTabs({api,openWindow}){
  let answer;
  try{answer=await api('/flow-queue/open',{});}catch{return null;}  // An older server cannot do this.
  const list=answer.open||[],blocked=list.filter((account,index)=>!openWindow(account.url,index,list.length));
  if(!list.length)return {opened:[],blocked,helper:false};
  const next=blocked.length?await api('/flow-queue/open',{failed:blocked.map(account=>account.role)}):answer;
  return {opened:list.filter(account=>!blocked.includes(account)),blocked,helper:next.helper===true};
}

export function openedText(result){
  if(!result)return '';
  const names=list=>list.map(account=>account.name).join(', ');
  if(result.blocked.length)return result.helper?`Открываю вкладки Flow через мост: ${names(result.blocked)}.`:
    `Chrome не дал открыть вкладки Flow: ${names(result.blocked)}. Разрешите Миражу всплывающие окна (значок справа в адресной строке) или нажмите «Открыть» рядом с аккаунтом в окне очереди.`;
  return result.opened.length?`Открыл вкладки Flow: ${names(result.opened)}. Мост подключится сам, когда они загрузятся.`:'';
}

export function accountText(account,titles){
  const name=account.name[0].toUpperCase()+account.name.slice(1);
  if(account.opening)return `${name}: вкладка Flow открывается, жду мост`;
  if(!account.open)return `${name}: вкладка Flow не открыта`;
  if(account.outdated)return `${name}: обновите мост, эта версия не умеет брать проекты из очереди`;
  if(account.provider_hold)return `${name}: Google просит проверку, пройдите её во вкладке Flow`;
  if(account.resting_seconds)return `${name}: перестал отдавать кадры, вернётся через ${Math.ceil(account.resting_seconds/60)} мин.`;
  if(account.video_resting&&!account.project_id)return `${name}: свободен для кадров, кредиты на видео закончились`;
  if(account.project_id)return `${name}: занят проектом «${titles.get(account.project_id)||'без названия'}»`;
  return `${name}: свободен`;
}

export function createFlowQueue({api,modal,dialog,showNotice,currentProject,settings,saveSettings,openFlow,openWindow,configure}){
  let view=null,timer=null,projects=[];
  const listeners=new Set();
  const receive=next=>{view=next;for(const listener of listeners)listener(view);return view;};
  const load=async()=>receive(await api('/flow-queue'));
  const act=async(action,id)=>receive(await api('/flow-queue/act',{action,...(id?{id}:{})}));
  const add=async ids=>receive(await api('/flow-queue/add',{project_ids:ids}));
  // Called straight from a click: the browser allows new windows only then.
  const launch=async()=>{
    const result=await openMissingTabs({api,openWindow}),text=openedText(result);
    if(text)showNotice(text,result.blocked.length>0&&!result.helper);
    if(text)await load();
    return Boolean(text);
  };
  const control=(text,handler,cls='',testid='')=>{
    const button=node('button',text,cls);button.type='button';if(testid)button.dataset.testid=testid;
    button.addEventListener('click',async()=>{
      button.disabled=true;
      try{await handler();}catch(error){showNotice(error.message,true);}
      finally{button.disabled=false;}
    });
    return button;
  };

  async function enqueue(projectId,title){
    const next=await add([projectId]);
    if(await launch())return next;
    const entry=next.entries.find(item=>item.project_id===projectId);
    const ahead=next.entries.filter(item=>item.state==='waiting').findIndex(item=>item.project_id===projectId);
    showNotice(entry?.state==='running'?`Проект «${title}» взят в работу.`:
      ahead>0?`Проект «${title}» в очереди, перед ним ${ahead}.`:`Проект «${title}» в очереди, он следующий.`);
    return next;
  }

  function open(){
    const body=modal('Очередь проектов');
    const root=node('div',undefined,'flow-queue');root.dataset.testid='flow-queue';
    const intro=node('p','Мираж сам генерирует кадры проектов по очереди. Можно открывать и править любой проект: работа во Flow не прервётся.','muted');
    const parallel=node('label',undefined,'flow-queue-parallel'),amount=node('select');amount.dataset.testid='flow-queue-parallel';
    parallel.append(node('span','Проектов одновременно'),amount);
    const opening=node('label',undefined,'flow-queue-parallel'),box=node('input');box.type='checkbox';box.dataset.testid='flow-queue-open';
    opening.append(box,node('span','Самому открывать недостающие вкладки Flow'));
    box.addEventListener('change',async()=>{
      try{await saveSettings({flow_open_tabs:box.checked});if(box.checked)await launch();}
      catch(error){showNotice(error.message,true);}
      drawn='';draw();
    });
    const hint=node('p',undefined,'muted flow-queue-hint'),accounts=node('ul',undefined,'flow-queue-accounts');
    const list=node('ol',undefined,'flow-queue-list'),tools=node('div',undefined,'flow-queue-tools');
    const chooser=node('details',undefined,'flow-queue-add'),options=node('div',undefined,'flow-queue-options');
    chooser.append(node('summary','Добавить проекты'));
    const chosen=new Set();
    const addButton=control('Добавить выбранные',async()=>{
      if(!chosen.size)throw Error('Отметьте хотя бы один проект.');
      const ids=projects.filter(item=>chosen.has(item.id)).map(item=>item.id);
      await add(ids);chosen.clear();chooser.open=false;draw();await launch();draw();
    },'primary','flow-queue-add');
    chooser.append(options,addButton);
    const hold=control('',()=>act(view?.paused?'resume':'hold').then(next=>next.paused||launch()).then(draw),'small-button','flow-queue-hold');
    const clear=control('Убрать готовые',()=>act('clear').then(draw),'small-button','flow-queue-clear');
    tools.append(hold,clear);
    root.append(intro,parallel,opening,hint,accounts,list,tools,chooser);body.append(root);

    amount.addEventListener('change',async()=>{
      try{await saveSettings({flow_parallel_projects:Number(amount.value)});await load();await launch();}
      catch(error){showNotice(error.message,true);}
      draw();
    });

    const row=(entry,index,waiting)=>{
      const item=node('li',undefined,'flow-queue-row');item.dataset.state=entry.state;item.dataset.testid='flow-queue-row';
      const main=node('div',undefined,'flow-queue-main');
      const state=STATES[entry.state]+(entry.account?` · ${entry.account}`:'');
      main.append(node('strong',entry.title||'Без названия'),node('span',`${state} · кадров ${entry.ready} из ${entry.total}`,'flow-queue-state'));
      if(['running','paused','check'].includes(entry.state)){
        const bar=node('progress');bar.max=Math.max(1,entry.total);bar.value=entry.ready;bar.setAttribute('aria-label',`Готово кадров: ${entry.ready} из ${entry.total}`);main.append(bar);
      }
      if(entry.note)main.append(node('small',entry.note,'flow-queue-note'));
      const buttons=node('div',undefined,'flow-queue-buttons');
      if(entry.state==='waiting'){
        if(index>0)buttons.append(control('Первым',()=>act('first',entry.id).then(draw)),control('Выше',()=>act('up',entry.id).then(draw)));
        if(index<waiting-1)buttons.append(control('Ниже',()=>act('down',entry.id).then(draw)));
      }
      if(entry.state==='running')buttons.append(control('Пауза',()=>act('pause',entry.id).then(draw)));
      if(['paused','check'].includes(entry.state))buttons.append(control('Продолжить',()=>act('continue',entry.id).then(launch).then(draw)));
      if(entry.state==='problem')buttons.append(control('Повторить',()=>act('continue',entry.id).then(launch).then(draw)));
      buttons.append(control(entry.state==='done'?'Убрать':'Убрать из очереди',async()=>{
        if(entry.state==='running'&&!confirm(`Остановить «${entry.title}» и убрать из очереди? Готовые кадры останутся.`))return;
        await act('remove',entry.id);draw();
      }));
      item.append(main,buttons);return item;
    };

    let drawn='';
    function draw(){
      if(!view||!root.isConnected)return;
      const snapshot=JSON.stringify([view,projects.length,settings()?.flow_parallel_projects]);
      if(snapshot===drawn)return;
      drawn=snapshot;
      const titles=new Map([...projects,...view.entries.map(entry=>({id:entry.project_id,title:entry.title}))].map(item=>[item.id,item.title]));
      if(amount.options.length!==view.configured)amount.replaceChildren(...Array.from({length:view.configured},(_,index)=>{const option=node('option',String(index+1));option.value=String(index+1);return option;}));
      amount.value=String(view.parallel);amount.disabled=view.configured<2;
      box.checked=settings()?.flow_open_tabs!==false;
      hint.replaceChildren();
      if(view.configured<2)hint.append('Чтобы вести несколько проектов сразу, добавьте ссылки на Flow других аккаунтов Google. ',control('Настроить аккаунты',async()=>configure(),'small-button'));
      else{
        const spare=view.configured-view.parallel;
        if(spare>0&&view.entries.some(entry=>entry.state==='waiting'))
          hint.append(node('strong',`Проекты ждут своей очереди. Чтобы шли сразу ${view.parallel+1}, поставьте «Проектов одновременно»: ${view.parallel+1}. `));
        if(spare>0)hint.append(`Аккаунтов в списке: ${view.configured}. ${spare===1?'Один запасной: подхватит':`Запасных ${spare}: подхватят`} работу, когда у другого кончится лимит. `);
        if(view.parallel>1)hint.append('Вкладки Flow можно свернуть (мост 0.1.168 и новее), но не закрывайте их.');
      }
      if(view.same_account.length)hint.append(node('strong',` В одном аккаунте Google открыты сразу два: ${view.same_account.join(' и ')}. Лимит у них общий, вместе они быстрее не сделают. `,'flow-queue-warning'),control('Настроить аккаунты',async()=>configure(),'small-button'));
      hint.hidden=!hint.childNodes.length;
      accounts.replaceChildren(...view.accounts.map(account=>{
        const item=node('li',accountText(account,titles));item.dataset.open=String(account.open&&!account.outdated);
        if(!account.open&&!account.opening)item.append(control('Открыть',async()=>{openFlow(account.role);await api('/flow-queue/open',{opened:[account.role]}).catch(()=>{});},'small-button'));
        return item;
      }));
      const order=['running','check','paused','waiting','problem','done'];
      const entries=[...view.entries].sort((a,b)=>order.indexOf(a.state)-order.indexOf(b.state));
      const waiting=entries.filter(entry=>entry.state==='waiting');
      list.replaceChildren(...entries.map(entry=>row(entry,waiting.indexOf(entry),waiting.length)));
      if(!entries.length)list.append(node('li','Очередь пуста. Добавьте проекты, у которых готова раскадровка.','muted flow-queue-empty'));
      hold.textContent=view.paused?'Снова брать проекты':'Не брать новые проекты';
      hold.title=view.paused?'':'Начатые проекты доделаются, следующие подождут.';
      clear.hidden=!entries.some(entry=>['done','problem'].includes(entry.state));
      const busy=new Set(view.entries.filter(entry=>!['done','problem'].includes(entry.state)).map(entry=>entry.project_id));
      options.replaceChildren(...projects.filter(item=>!busy.has(item.id)).map(item=>{
        const label=node('label'),check=node('input');check.type='checkbox';check.checked=chosen.has(item.id);
        check.addEventListener('change',()=>check.checked?chosen.add(item.id):chosen.delete(item.id));
        label.append(check,node('span',(item.title||'Без названия')+(item.id===currentProject()?.id?' · открыт сейчас':'')));return label;
      }));
      if(!options.childNodes.length)options.append(node('p','Все проекты уже в очереди.','muted'));
    }
    const poll=async()=>{
      clearTimeout(timer);
      if(!root.isConnected||!dialog.open)return;
      try{await load();draw();}catch(error){hint.hidden=false;hint.textContent='Нет связи с Миражом: '+error.message;drawn='';}
      timer=setTimeout(poll,2000);
    };
    api('/projects').then(rows=>{projects=rows;drawn='';draw();}).catch(()=>{});
    void poll();
  }

  return {open,enqueue,load,summary:()=>queueSummary(view),onChange:listener=>{listeners.clear();listeners.add(listener);}};
}
