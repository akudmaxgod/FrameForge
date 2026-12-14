let job=null, busy=false, refresh=()=>{};

export function openFinishedVideo(body,api){
  const make=(tag,text)=>{
    const node=document.createElement(tag);
    if(text)node.textContent=text;
    return node;
  };
  const description=make('p','Загрузите готовый MP4. FrameForge сохранит новую копию без C2PA и меток кодировщика (Lavc, Lavf, x264). Исходный файл не меняется, видео не перекодируется, звук пересобирается в AAC.');
  const file=make('input');
  file.type='file';
  file.accept='.mp4,.mov,video/mp4,video/quicktime';
  file.setAttribute('aria-label','Выбрать MP4');
  const options=make('fieldset');
  options.append(make('legend','Параметры'));
  const choice=(name)=>{
    const row=make('div'), label=make('label'), input=make('input');
    input.type='checkbox';
    label.append(input,' '+name);
    row.append(label);
    options.append(row);
    return input;
  };
  const force=choice('Обработать, даже если меток не найдено');
  const neutral=choice('Убрать также имена обработчиков и бренды контейнера (VideoHandler, isom, avc1)');
  const hint=make('p','Водяные знаки внутри самих пикселей и звука эта очистка не убирает.');
  hint.className='muted';
  const start=make('button','Очистить');
  start.type='button';
  start.className='primary';
  const stop=make('button','Отмена');
  stop.type='button';
  const status=make('p');
  status.setAttribute('role','status');
  const progress=make('progress');
  progress.max=100;
  progress.setAttribute('aria-label','Прогресс обработки');
  const report=make('p');
  report.className='muted';
  const download=make('a','Скачать очищенный MP4');
  download.download='video_clear.mp4';
  body.append(description,file,options,hint,start,stop,status,progress,report,download);

  const found=(scan)=>Object.entries(scan||{}).filter(([,count])=>count).map(([name,count])=>`${name}×${count}`).join(', ')||'ничего';
  const mb=(size)=>(size/1048576).toFixed(1)+' МБ';
  refresh=()=>{
    file.disabled=options.disabled=busy;
    start.disabled=busy||!file.files.length;
    stop.hidden=!(busy&&job?.id);
    progress.hidden=!busy;
    if(job?.state==='running')progress.value=job.progress;
    else progress.removeAttribute('value');
    download.hidden=!job?.url;
    if(job?.url)download.href=job.url;
    const eta=job?.eta?` · осталось ~${job.eta} с`:'';
    status.textContent=job?.error||({
      uploading:'Загружаю MP4…',
      running:(job?.backend||'Обрабатываю видео…')+eta,
      cancelled:'Отменено. Файл не создан.',
      skipped:job?.note,
      ready:job?.verify_ok===false?'Готово, но проверка нашла замечания.':'Готово. Файл проверен и его можно скачать.'
    }[job?.state]||'');
    report.textContent=job?.state==='ready'
      ?`Было: ${found(job.scan_before)}. Стало: ${found(job.scan_after)}. Размер ${mb(job.size)}.${job.notes?.length?' '+job.notes.join('; '):''}`
      :job?.state==='skipped'?'Включите «Обработать, даже если меток не найдено», чтобы всё равно пересобрать файл.':'';
  };
  file.addEventListener('change',()=>{job=null;refresh();});
  stop.addEventListener('click',async()=>{
    if(!job?.id)return;
    try{await api(`/finished-video/${job.id}/cancel`,{});}catch(error){status.textContent=error.message;}
  });
  start.addEventListener('click',async()=>{
    const source=file.files[0];
    if(!source||busy)return;
    if(!/\.(mp4|mov)$/i.test(source.name)){job={error:'Выберите файл MP4 или MOV.'};refresh();return;}
    busy=true;
    job={state:'uploading'};
    refresh();
    try{
      job=await api(`/finished-video?force=${force.checked?1:0}&neutral=${neutral.checked?1:0}`,source);
      while(job.state==='running'){
        refresh();
        await new Promise(resolve=>setTimeout(resolve,1000));
        job=await api('/finished-video/'+job.id);
      }
    }catch(error){job={error:error.message};}
    finally{busy=false;refresh();}
  });
  refresh();
}
