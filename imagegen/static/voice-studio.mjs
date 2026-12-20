import {uploadAudio} from './audio-upload.mjs';

const active = new Set(['queued','running','downloading']);
const fmt = new Intl.NumberFormat('ru-RU');
const names = {standard:'Стандартный',stable:'Стабильный',expressive:'Выразительный',fast:'Быстрый'};
const node = (tag,text,cls) => {
  const el=document.createElement(tag);
  if(text!==undefined)el.textContent=text;
  if(cls)el.className=cls;
  return el;
};
function button(text,run,cls='secondary',testid){
  const el=node('button',text,cls);el.type='button';el.onclick=run;
  if(testid)el.dataset.testid=testid;
  return el;
}
function labeled(label,field){
  const el=node('label',undefined,'voice-field');el.append(node('span',label),field);return el;
}
function options(select,items,empty=null){
  select.replaceChildren();
  if(empty!==null)select.append(new Option(empty,''));
  for(const [value,label] of items)select.append(new Option(label,value));
}
function scalarRange(label,min,max){
  const input=node('input');input.type='range';input.min=min;input.max=max;input.value=100;
  const output=node('output','100%');
  input.oninput=()=>output.textContent=input.value+'%';
  const wrap=labeled(label,input);wrap.firstChild.append(output);
  return {input,wrap};
}
function modal(title){
  const dialog=node('dialog',undefined,'voice-dialog');
  const heading=node('h2',title);heading.id='voice-dialog-title';
  dialog.setAttribute('aria-labelledby',heading.id);
  const head=node('header');head.append(heading,button('Закрыть',()=>dialog.close()));
  const body=node('div',undefined,'voice-dialog-body');
  dialog.append(head,body);return {dialog,body};
}
function voiceId(voice){return voice.voice_id||voice.elevenlabs_voice_id||voice.id;}
function voiceSource(voice,category){
  const source=voice.voice_source||voice.provider||category;
  return source==='custom'||source==='clone'?'custom':source==='elevenlabs'?'elevenlabs':
    source==='cartesia'?'cartesia':String(voiceId(voice)).startsWith('clone:')?'custom':
    String(voiceId(voice)).startsWith('elevenlabs:')?'elevenlabs':'cartesia';
}
const voiceInfo=voice=>[voice.gender,voice.language].filter(Boolean).join(' · ');

async function waveform(canvas,track,context){
  const response=await fetch('/api/assets/'+encodeURIComponent(track.id));
  if(!response.ok)throw Error('Не удалось прочитать аудио.');
  const signal=await context.decodeAudioData(await response.arrayBuffer());
  if(!canvas.isConnected)return;
  const ctx=canvas.getContext('2d'),data=signal.getChannelData(0),start=canvas.height/2;
  const bars=100,step=Math.max(1,Math.floor(data.length/bars));
  ctx.clearRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle=getComputedStyle(canvas).color;
  for(let i=0;i<bars;i++){
    let peak=0;
    for(let j=i*step;j<Math.min((i+1)*step,data.length);j+=Math.max(1,Math.floor(step/240)))peak=Math.max(peak,Math.abs(data[j]));
    const h=Math.max(2,Math.round(peak*canvas.height));
    ctx.fillRect(i*4,start-h/2,2,h);
  }
}

const drafts=new Map();

export function mountVoiceStudio(host,{project,api,notice,goMontage}){
  const root=node('section',undefined,'voice-studio');
  const form=node('div',undefined,'voice-form'),right=node('div',undefined,'voice-main');
  const path='/projects/'+encodeURIComponent(project.id)+'/voice';
  const draft=drafts.get(project.id)||{};
  let disposed=false,timer,dialog,context,player,playerButton,observed;
  let state=null,account=null,selectedVoice=draft.voice,working=false;
  
  const guarded=fn=>async event=>{
    try{await fn(event);}catch(error){if(!disposed)notice(error.message,true);}
  };

  const text=node('textarea');
  text.dataset.testid='voice-text';text.maxLength=1000000;text.rows=10;
  text.value=draft.text??'';
  const count=node('small',undefined,'voice-counter');
  const importStory=button('Импорт из истории',()=>{if(state){text.value=state.text;updateText();}});
  importStory.disabled=true;
  const textLabel=labeled('Введите текст',text);
  form.append(textLabel,importStory,count);
  const voiceButton=button('Выбрать голос',()=>pickVoice(),'secondary','voice-picker');
  voiceButton.disabled=true;
  const voiceMeta=node('small'),voicePlay=button('Прослушать',guarded(()=>playVoice(selectedVoice,voicePlay)));
  voicePlay.hidden=!selectedVoice;
  const voiceRow=node('div',undefined,'voice-inline');
  voiceRow.append(voiceButton,voicePlay);
  form.append(node('h3','Голос'),voiceRow,voiceMeta);
  const model=node('select'),preset=node('select'),template=node('select');
  options(model,[],'Модель по умолчанию');options(preset,[],'Без пресета');options(template,[],'Без шаблона');
  const speed=scalarRange('Скорость',60,150),volume=scalarRange('Громкость',50,200);
  preset.onchange=()=>{speed.input.disabled=volume.input.disabled=Boolean(preset.value);};
  const advanced=node('details');advanced.append(node('summary','Дополнительно'));
  const chunk=node('input'),threads=node('input');
  for(const [input,min,max] of [[chunk,250,5000],[threads,1,50]]){
    input.type='number';input.min=min;input.max=max;input.placeholder='Авто';
  }
  advanced.append(labeled('Символов в чанке',chunk),labeled('Потоки',threads));
  form.append(labeled('Модель',model),labeled('Пресет',preset),speed.wrap,volume.wrap,labeled('Шаблон',template),advanced);
  const balance=node('p');balance.dataset.testid='voice-balance';balance.setAttribute('role','status');
  const progress=node('progress');progress.max=100;progress.setAttribute('aria-label','Прогресс озвучки');
  const taskText=node('p',undefined,'voice-task-status');taskText.setAttribute('role','status');
  const generate=button('Сгенерировать аудио',()=>confirmGeneration(),'primary','voice-generate');
  const cancel=button('Отменить',guarded(async()=>{
    const job=currentJob();if(job){await api(path+'/jobs/'+job.id+'/cancel',{});await refresh();}
  }));
  const next=button('Далее: Монтаж →',()=>goMontage(),'secondary');
  form.append(balance,generate,progress,taskText,cancel,next);
  const title=node('h2','Дорожки · 0'),list=node('div',undefined,'voice-track-list');
  right.append(title,node('p','Нажмите на кружок, чтобы выбрать аудио для монтажа','muted'),list);
  const drop=node('div',undefined,'voice-drop');
  const upload=node('input');upload.type='file';upload.accept='.wav,.mp3,.m4a,.aac';upload.hidden=true;upload.multiple=true;
  upload.dataset.testid='voice-upload';
  const browse=button('Выбрать файлы',()=>upload.click());
  const uploadStatus=node('p',undefined,'muted');uploadStatus.setAttribute('role','status');
  drop.append(node('h3','Свои озвучки'),node('p','Перетащите один или несколько файлов WAV, MP3, M4A или AAC — каждый станет отдельной дорожкой'),browse,upload,uploadStatus,
    node('p','Запись должна совпадать с текстом истории слово в слово, иначе подгонка разойдётся','muted'));
  // Voice clone: a 3-60 s sample becomes a personal VoiceGen voice.
  const cloneBox=node('div',undefined,'voice-drop voice-clone');
  const cloneFile=node('input');cloneFile.type='file';cloneFile.accept='.wav,.mp3';cloneFile.hidden=true;
  cloneFile.dataset.testid='voice-clone-file';
  const cloneName=node('input');cloneName.placeholder='Название голоса';cloneName.maxLength=100;
  const clonePick=button('Выбрать запись',()=>cloneFile.click());
  const cloneStart=button('Создать клон',guarded(()=>startClone()),'primary','voice-clone-start');cloneStart.disabled=true;
  const cloneStatus=node('p',undefined,'muted');cloneStatus.setAttribute('role','status');
  cloneBox.append(node('h3','Клон голоса'),node('p','Запись голоса от 3 до 60 секунд, MP3 или WAV. Нужен платный пакет VoiceGen'),
    labeled('Название',cloneName),clonePick,cloneFile,cloneStart,cloneStatus);
  right.append(drop,cloneBox);root.append(form,right);host.append(root);

  async function addFiles(files){
    files=[...(files||[])];
    if(!files.length||browse.disabled)return;
    const bad=files.find(file=>!/\.(wav|mp3|m4a|aac)$/i.test(file.name));
    if(bad)throw Error('Не подходит формат: '+bad.name+'. Нужны WAV, MP3, M4A или AAC.');
    browse.disabled=true;let done=0;
    try{
      for(const file of files){
        uploadStatus.textContent=`Загружаю ${done+1} из ${files.length}: ${file.name}…`;
        await uploadAudio(api,project.id,file);done++;
      }
      await refresh();notice(files.length>1?`Загружено файлов: ${done}.`:'Аудиофайл загружен.');
    }finally{browse.disabled=false;upload.value='';uploadStatus.textContent=done<files.length&&done?`Загружено ${done} из ${files.length}.`:'';}
  }
  upload.onchange=guarded(()=>addFiles(upload.files));
  drop.ondragover=e=>{e.preventDefault();drop.classList.add('is-over');};
  drop.ondragleave=e=>{if(!drop.contains(e.relatedTarget))drop.classList.remove('is-over');};
  drop.ondrop=guarded(e=>{e.preventDefault();drop.classList.remove('is-over');return addFiles(e.dataTransfer.files);});
  cloneFile.onchange=()=>{const file=cloneFile.files[0];cloneStart.disabled=!file;cloneStatus.textContent=file?'Запись: '+file.name:'';};
  function fileBase64(file){
    return new Promise((resolve,reject)=>{const reader=new FileReader();
      reader.onload=()=>resolve(String(reader.result).split(',')[1]||'');reader.onerror=()=>reject(Error('Не удалось прочитать запись.'));
      reader.readAsDataURL(file);});
  }
  async function startClone(){
    const file=cloneFile.files[0];if(!file)return;
    if(file.size>15_000_000)throw Error('Запись для клона должна быть не больше 15 МБ.');
    cloneStart.disabled=clonePick.disabled=true;cloneStatus.textContent='Отправляю запись в VoiceGen…';
    try{
      let job=await api('/voicegen/clone',{filename:file.name,voice_name:cloneName.value.trim(),audio_b64:await fileBase64(file)});
      for(let i=0;i<200&&!disposed&&!['done','completed','succeeded','failed','error','cancelled'].includes(job.status);i++){
        cloneStatus.textContent='VoiceGen создаёт клон…';
        await new Promise(resolve=>setTimeout(resolve,3000));
        job=await api('/voicegen/clone/'+encodeURIComponent(job.id));
      }
      if(disposed)return;
      if(!job.voice_id)throw Error(job.error||'VoiceGen не создал клон.');
      selectedVoice={voice_id:job.voice_id,name:job.voice_name||cloneName.value.trim()||'Мой клон',voice_source:'clone'};
      showVoice();updateText();cloneStatus.textContent='Клон готов и выбран как голос. Он также есть во вкладке «Мои клоны».';
      notice('Клон голоса создан.');cloneFile.value='';cloneName.value='';
    }catch(error){cloneStatus.textContent=error.message;throw error;}
    finally{clonePick.disabled=false;cloneStart.disabled=!cloneFile.files[0];}
  }

  function updateText(){
    draft.text=text.value;draft.voice=selectedVoice;drafts.set(project.id,draft);
    count.textContent=fmt.format(characters())+' символов';
    updateStatus();
  }
  text.oninput=updateText;
  function characters(){return Array.from(text.value).length;}
  function packageBalance(){
    const info=account?.character_package;
    if(!info||typeof info!=='object')return undefined;
    for(const [key,value] of Object.entries(info))
      if(Number.isFinite(value)&&/remain|left|balance|available/i.test(key))return value;
    return undefined;
  }
  // null: balance unknown, Infinity: paid package active but its balance is not reported.
  function remaining(){
    if(!account?.configured)return null;
    const paid=account.paid_remaining_chars??account.remaining_chars??packageBalance();
    if(account.has_active_subscription)return Number.isFinite(paid)?paid:Infinity;
    return Number.isFinite(account.free_generation_remaining_chars)?account.free_generation_remaining_chars:null;
  }
  function packageUntil(){
    const date=new Date(account?.character_package?.expires_at||account?.package_expires_at||'');
    return Number.isNaN(date.getTime())?'':' до '+date.toLocaleDateString('ru-RU');
  }
  function currentJob(){return state?.jobs.find(job=>active.has(job.state));}
  function updateStatus(){
    const size=characters(),available=remaining(),job=currentJob(),latest=state?.jobs[0];
    balance.textContent=account?.configured===false?'Добавьте ключ VoiceGen в настройках Mirage.':
      available===null?'Баланс VoiceGen недоступен.':available===Infinity?`Пакет VoiceGen активен${packageUntil()} · спишется ${fmt.format(size)} символов`:
      `Осталось ${fmt.format(available)} символов · спишется ${fmt.format(size)}`;
    if(available!==null&&size>available)balance.textContent+=' · Не хватает символов';
    generate.disabled=working||!state||!account?.configured||available===null||size>available||!text.value.trim()||!selectedVoice||Boolean(job);
    voiceButton.disabled=!account?.configured;
    progress.hidden=!job;progress.value=job?.progress||0;
    cancel.hidden=!job;cancel.disabled=Boolean(job?.cancel_requested);
    taskText.textContent=job?(job.cancel_requested?'Запрошена отмена…':job.state==='downloading'?'Сохраняю аудио и субтитры…':`Озвучка · ${job.progress||0}%`):
      latest?.state==='error'?latest.error:latest?.state==='cancelled'?'Озвучка отменена.':latest?.state==='done'?'Аудио готово':'';
    next.hidden=!state?.selected_asset_id&&!state?.tracks.length;
  }

  function stopPlayer(){
    if(player){player.pause();player.removeAttribute('src');player.load();player=null;}
    if(playerButton){playerButton.textContent=playerButton.dataset.idleLabel;playerButton=null;}
  }
  async function play(url,control){
    const same=playerButton===control;
    stopPlayer();
    if(same)return;
    player=new Audio(url);playerButton=control;
    const current=player;
    control.dataset.idleLabel=control.textContent;control.textContent='Остановить';
    player.onended=()=>{if(player===current)stopPlayer();};
    try{await player.play();}catch(error){if(player===current){stopPlayer();throw Error('Не удалось воспроизвести аудио.');}}
  }
  function playVoice(voice,control){
    if(!voice)return;
    return play('/api/voicegen/voices/'+encodeURIComponent(voiceId(voice))+'/preview?source='+voice.source,control);
  }
  function showVoice(){
    voiceButton.textContent=selectedVoice?.name||'Выбрать голос';
    voiceMeta.textContent=selectedVoice?voiceInfo(selectedVoice):'';
    voicePlay.hidden=!selectedVoice;
  }

  function open(title){
    if(dialog?.open)dialog.close();
    const result=modal(title);dialog=result.dialog;root.append(dialog);
    dialog.addEventListener('close',()=>{if(playerButton&&result.dialog.contains(playerButton))stopPlayer();result.dialog.remove();},{once:true});
    dialog.showModal();return result;
  }
  function pickVoice(){
    const {dialog:picker,body}=open('Выбор голоса');
    const tabs=node('div',undefined,'voice-tabs'),search=node('input'),results=node('div',undefined,'voice-results');
    search.type='search';search.placeholder='Найти голос';search.setAttribute('aria-label','Найти голос');
    const status=node('p');status.setAttribute('role','status');
    const tabsData=[['favorite','all','Избранное'],['elevenlabs','all','ElevenLabs'],['cartesia','official','Cartesia'],['cartesia','shared','Опубликованные'],['custom','all','Мои клоны']];
    let index=1,page=1,request=0;
    const more=button('Показать ещё',()=>load(page+1));more.hidden=true;
    const tabButtons=tabsData.map((item,i)=>button(item[2],()=>{index=i;load(1);}));
    tabs.append(...tabButtons);body.append(tabs,search,status,results,more);
    async function load(nextPage){
      const epoch=++request;
      const [source,category]=tabsData[index];
      tabButtons.forEach((tab,i)=>tab.setAttribute('aria-pressed',String(index===i)));
      if(nextPage===1)results.replaceChildren();
      status.textContent='Загружаю голоса…';more.disabled=true;
      try{
        const data=await api('/voicegen/voices?'+new URLSearchParams({source,category,query:search.value,page:nextPage}));
        if(!picker.open||request!==epoch)return;
        page=nextPage;
        status.textContent=data.voices.length?'':'Голоса не найдены';
        for(const entry of data.voices){
          if(!voiceId(entry))continue;
          const voice={...entry,source:voiceSource(entry,source)};
          const row=node('div',undefined,'voice-choice');
          const select=button(entry.name||voiceId(entry),()=>{
            selectedVoice=voice;showVoice();updateText();picker.close();
          });
          const playButton=button('Прослушать',guarded(()=>playVoice(voice,playButton)));
          let favorite=Boolean(entry.is_favorite||source==='favorite');
          const like=button('',guarded(async()=>{
            like.disabled=true;
            try{
              await api('/voicegen/voices/'+encodeURIComponent(voiceId(voice))+'/favorite',{is_favorite:!favorite},'PUT');
              favorite=!favorite;mark();
              if(source==='favorite'&&!favorite)row.remove();
            }finally{like.disabled=false;}
          }));
          function mark(){
            like.textContent=favorite?'★':'☆';
            like.setAttribute('aria-label',favorite?'Убрать из избранного':'Добавить в избранное');
            like.setAttribute('aria-pressed',String(favorite));
          }
          mark();row.append(select,node('small',voiceInfo(voice)),playButton,like);results.append(row);
        }
        more.hidden=page>=data.total_pages;
      }catch(error){if(picker.open&&request===epoch){status.textContent=error.message;more.hidden=true;}}
      finally{if(request===epoch)more.disabled=false;}
    }
    let queryTimer;
    search.oninput=()=>{clearTimeout(queryTimer);queryTimer=setTimeout(()=>load(1),240);};
    picker.addEventListener('close',()=>clearTimeout(queryTimer),{once:true});
    load(1);
  }
  function confirmGeneration(){
    if(generate.disabled||!chunk.reportValidity()||!threads.reportValidity())return;
    const cost=characters();
    const {dialog:confirm,body}=open('Подтвердить озвучку');
    confirm.dataset.testid='voice-confirm';
    const payload={text:text.value,voice_id:voiceId(selectedVoice),voice_name:selectedVoice.name||voiceId(selectedVoice),
      voice_source:selectedVoice.source==='custom'?'clone':selectedVoice.source,model_id:model.value,
      speed:Number(speed.input.value),volume:Number(volume.input.value),settings_preset:preset.value,template_id:template.value};
    if(chunk.value)payload.chunk_size=Number(chunk.value);
    if(threads.value)payload.thread_count=Number(threads.value);
    const approve=button('Озвучить',guarded(async()=>{
      if(working)return;
      working=true;approve.disabled=true;updateStatus();
      try{await api(path+'/jobs',payload);confirm.close();await refresh();}
      finally{working=false;approve.disabled=false;updateStatus();}
    }),'primary');
    const actions=node('div',undefined,'voice-inline');
    actions.append(approve,button('Отмена',()=>confirm.close()));
    body.append(node('p',`Будет списано ${fmt.format(cost)} символов VoiceGen. ${remaining()===Infinity?'Символы спишутся с платного пакета.':'Остаток после: '+fmt.format(remaining()-cost)+'.'} Продолжить?`),actions);
  }

  let trackSignature='';
  function renderTracks(){
    const signature=JSON.stringify([state.tracks,state.selected_asset_id]);
    if(trackSignature===signature)return;
    trackSignature=signature;
    if(playerButton&&list.contains(playerButton))stopPlayer();
    observed?.disconnect();list.replaceChildren();title.textContent='Дорожки · '+state.tracks.length;
    if(!state.tracks.length)list.append(node('p','Здесь появятся ваши озвучки.','muted'));
    const AudioContext=window.AudioContext||window.webkitAudioContext;
    observed=AudioContext?new IntersectionObserver(entries=>{
      for(const {target,isIntersecting} of entries){
        if(!isIntersecting)continue;
        observed.unobserve(target);
        context??=new AudioContext();
        waveform(target,{id:target.dataset.asset},context).catch(()=>{});
      }
    }):null;
    for(const track of state.tracks){
      const row=node('article',undefined,'voice-track');row.dataset.testid='voice-track';
      const radio=node('input');radio.type='radio';radio.name='voice-track';radio.checked=track.id===state.selected_asset_id;
      radio.dataset.testid='voice-track-select';radio.setAttribute('aria-label','В монтаж: '+track.name);
      radio.onchange=guarded(async()=>{
        try{await api(path+'/select',{asset_id:track.id});}
        finally{trackSignature='';await refresh();}
      });
      const label=node('label',undefined,'voice-track-selection');label.append(radio,document.createTextNode('В монтаж'));
      const header=node('header');header.append(node('h3',track.name),label);
      const wave=node('canvas');wave.width=400;wave.height=40;wave.dataset.asset=track.id;wave.setAttribute('aria-hidden','true');
      const seconds=Math.round(track.duration_ms/1000);
      const date=new Date(track.created_at);
      const meta=[track.voice_name,`${Math.floor(seconds/60)}:${String(seconds%60).padStart(2,'0')}`,
        Number.isNaN(date.getTime())?'':date.toLocaleString('ru-RU')].filter(Boolean).join(' · ');
      const url='/api/assets/'+encodeURIComponent(track.id);
      const playButton=button('Прослушать',guarded(()=>play(url,playButton)));
      const download=node('a','Скачать '+track.format.toUpperCase());download.href=url;
      download.download=track.name.toLowerCase().endsWith('.'+track.format)?track.name:track.name+'.'+track.format;
      const actions=node('div',undefined,'voice-inline');actions.append(playButton,download);
      if(track.has_srt){const srt=node('a','Скачать SRT');srt.href='/api'+path+'/'+track.id+'/srt';srt.download='voice.srt';actions.append(srt);}
      row.append(header,wave,node('small',meta),actions);list.append(row);observed?.observe(wave);
    }
  }

  let refreshing=null;
  function refresh(){
    if(refreshing)return refreshing;
    clearTimeout(timer);
    refreshing=(async()=>{
      try{
        const before=state?.jobs[0];
        const result=await api(path);
        if(disposed)return;
        // An old server process answers this route with null: ask for a restart instead of crashing.
        if(!result||!Array.isArray(result.tracks))throw new Error('Сервер не знает шаг «Аудио». Перезапустите программу.');
        if(!state){if(draft.text===undefined)text.value=result.text;importStory.disabled=false;}
        state=result;renderTracks();updateText();
        const latest=state.jobs[0];
        if(before&&latest&&latest.state==='done'&&(before.id!==latest.id||before.state!==latest.state))void loadAccount();
      }catch(error){if(!disposed){taskText.textContent=error.message;}}
      finally{refreshing=null;if(!disposed)timer=setTimeout(refresh,currentJob()?3000:6000);}
    })();
    return refreshing;
  }
  async function loadAccount(){
    try{
      const result=await api('/voicegen/account');
      if(disposed)return;
      account=result;threads.max=Math.max(1,Math.min(50,result.max_threads||50));updateStatus();
    }catch(error){if(!disposed)balance.textContent=error.message;}
  }
  async function initialize(){
    await loadAccount();
    if(disposed||!account?.configured)return;
    const results=await Promise.allSettled(['models','presets','templates'].map(name=>api('/voicegen/'+name)));
    if(disposed)return;
    if(results[0].status==='fulfilled'){
      const data=results[0].value,modelOptions=data.models||[];
      options(model,modelOptions.map(item=>[item.id,item.name||item.id]),'Модель по умолчанию');
      if(data.default_model_id)model.value=data.default_model_id;
    }
    const presetsList=results[1].status==='fulfilled'?(results[1].value.presets||[]):[];
    options(preset,Object.entries(names).map(([id,fallback])=>[id,presetsList.find(p=>p.id===id)?.name||fallback]),'Без пресета');
    if(results[2].status==='fulfilled'){
      const templateOptions=results[2].value.templates||[];
      options(template,templateOptions.map(item=>[item.id,item.name||item.title||item.id]),'Без шаблона');
    }
  }
  showVoice();updateStatus();void refresh();void initialize();
  return {dispose(){
    disposed=true;clearTimeout(timer);observed?.disconnect();stopPlayer();context?.close().catch(()=>{});
    if(dialog?.open)dialog.close();root.remove();
  }};
}
