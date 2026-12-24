import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root = fileURLToPath(new URL('..', import.meta.url));
const python = join(root, '.venv', 'Scripts', 'python.exe');

function startFixture() {
  return new Promise((resolve, reject) => {
    const process = spawn(python, ['tests/montage_fixture_server.py', '--tools'], {cwd: root});
    let output = '';
    const timeout = setTimeout(() => {process.kill();reject(Error(output));}, 20000);
    process.stdout.on('data', chunk => {
      output += chunk;
      const match = output.match(/READY (\S+) (\S+) (.+)\r?\n/);
      if (match) {
        clearTimeout(timeout);
        resolve({process, url:match[1], id:match[2], voice:match[3].trim()});
      }
    });
    process.stderr.on('data',chunk=>{output+=chunk;});
    process.once('error',error=>{clearTimeout(timeout);reject(error);});
    process.once('exit',code=>{clearTimeout(timeout);if(code)reject(Error(output));});
  });
}

test('montage tools save changes and apply fitting and captions in one click', {timeout:75000}, async t => {
  const fixture = await startFixture();
  t.after(()=>fixture.process.kill());
  const browser = await chromium.launch({
    headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    args:['--enable-unsafe-swiftshader'],
  });
  t.after(()=>browser.close());
  const page = await browser.newPage({viewport:{width:1450,height:880}});
  page.setDefaultTimeout(10000);
  const errors = [];
  let applications = 0;
  page.on('pageerror',error=>errors.push(error.message));
  page.on('request',request=>{
    if(request.method()==='POST'&&/\/voice-fit\/[^/]+\/apply$/.test(request.url()))applications++;
  });
  const show = async name => {
    const tab=page.getByRole('tab',{name,exact:true});
    await tab.click();
    return page.getByRole('tabpanel',{name,exact:true});
  };
  const save = () => page.waitForFunction(()=>document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
  const read = async () => {
    await save();
    return (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json();
  };
  const button = (pane,name) => pane.getByRole('button',{name,exact:true});
  const screenshot = async (name) => {
    const folder = process.env.FRAMEFORGE_TEST_SCREENSHOTS;
    if(folder){await mkdir(folder,{recursive:true});await page.screenshot({path:join(folder,name+'.png')});}
  };

  await page.goto(fixture.url);
  await page.locator('#project-select').selectOption(fixture.id);
  await page.locator('[data-view=export]').click();

  const fit=await show('Подгонка');
  assert.equal(await button(fit,'Подогнать озвучку').isDisabled(),true);
  const audio=await show('Звук');
  const source=audio.getByLabel('Включить звуки исходных клипов',{exact:true});
  await source.check();
  assert.equal((await read()).document.source_audio,true);
  await source.uncheck();
  const voice=audio.locator('[data-audio-role=voice]');
  const music=audio.locator('[data-audio-role=music]');
  const voiceChooser=page.waitForEvent('filechooser');
  await button(voice,'Загрузить озвучку').click();
  await (await voiceChooser).setFiles(fixture.voice);
  // The upload plaque asks whether to fit the voice now; this test fits later.
  const plaque=page.getByTestId('montage-audio-progress');
  await plaque.getByText('Озвучка загружена').waitFor();
  await plaque.getByRole('button',{name:'Позже'}).click();
  await plaque.waitFor({state:'detached'});
  await voice.getByText(/Длительность файла/).waitFor();
  const volume=voice.getByLabel('Громкость',{exact:true});
  await volume.focus();
  await page.keyboard.press('ArrowLeft');
  assert.equal((await read()).document.audio_tracks.find(track=>track.role==='voice').volume,.99);
  const enabled=voice.getByLabel('Включена',{exact:true});
  await enabled.uncheck();
  assert.equal((await read()).document.audio_tracks.find(track=>track.role==='voice').enabled,false);
  await enabled.check();
  await voice.getByText('Время и затухание',{exact:true}).click();
  await voice.getByLabel('Появление, с',{exact:true}).fill('0.333');
  await voice.getByLabel('Появление, с',{exact:true}).press('Tab');
  assert.equal((await read()).document.audio_tracks.find(track=>track.role==='voice').fade_in_ms,333);
  const musicChooser=page.waitForEvent('filechooser');
  await button(music,'Загрузить музыку').click();
  await (await musicChooser).setFiles(fixture.voice);
  await music.getByText(/Длительность файла/).waitFor();
  const replacement=page.waitForEvent('filechooser');
  await button(music,'Заменить файл').click();
  await (await replacement).setFiles(fixture.voice);
  await music.getByText(/Длительность файла/).waitFor();
  await page.waitForFunction(()=>!document.querySelector('[data-audio-role=music] input[type=file]').disabled);
  await button(music,'Убрать дорожку').click();
  assert.equal((await read()).document.audio_tracks.some(track=>track.role==='music'),false);
  await audio.evaluate(panel=>panel.scrollTop=0);
  await screenshot('audio');

  const transitions=await show('Переходы');
  await transitions.getByLabel('Через чёрный',{exact:true}).uncheck();
  assert.equal(await button(transitions,'Применить переходы').isDisabled(),true);
  await transitions.getByLabel('Плавное смешивание',{exact:true}).check();
  await transitions.getByLabel('Через белый',{exact:true}).check();
  await transitions.getByLabel('Интервал, стыков',{exact:true}).fill('1');
  await transitions.getByLabel('Длительность, с',{exact:true}).fill('0.35');
  await button(transitions,'Применить переходы').click();
  assert.deepEqual((await read()).document.transitions.map(item=>[item.kind,item.duration_ms]),[['dissolve',350],['white',350]]);
  await screenshot('transitions');
  await button(transitions,'Убрать автопереходы').click();
  assert.deepEqual((await read()).document.transitions,[]);

  await show('Подгонка');
  await button(fit,'Подогнать озвучку').click();
  await button(fit,'Отменить расчёт').click();
  await fit.getByText(/Расчёт отменён/).waitFor();
  assert.equal(applications,0);
  await button(fit,'Подогнать озвучку').click();
  await button(fit,'Отменить расчёт').waitFor();
  await page.reload();
  await page.locator('#project-select').selectOption(fixture.id);
  await page.locator('[data-view=export]').click();
  await show('Подгонка');
  await fit.getByText('Подгонка применена',{exact:true}).waitFor();
  const fitted=await read();
  assert.equal(fitted.document.voice_fit.method,'smooth');
  assert.equal(fitted.timeline.duration_ms,24000);
  assert.equal(applications,1);
  assert.equal(await button(fit,'Применить подгонку').count(),0);
  await screenshot('fit');
  await button(fit,'Отменить подгонку').click();
  await fit.getByText('Подгонка отменена',{exact:true}).waitFor();
  assert.equal((await read()).timeline.duration_ms,25500);
  await fit.getByText('Другие способы подгонки',{exact:true}).click();
  await fit.getByLabel('Способ подгонки к озвучке').selectOption('duration_freeze');
  await button(fit,'Рассчитать вариант').click();
  await button(fit,'Применить подгонку').waitFor();
  await button(fit,'Прослушать вариант').click();
  await page.waitForFunction(()=>Number(document.querySelector('[aria-label="Предпросмотр подгонки"]').value)>100);
  await button(fit,'Прослушать вариант').click();
  assert.equal(applications,1);
  await button(fit,'Применить подгонку').click();
  await fit.getByText('Подгонка применена',{exact:true}).waitFor();
  assert.equal((await read()).document.voice_fit.method,'duration_freeze');
  await button(fit,'Отменить подгонку').click();
  await fit.getByText('Подгонка отменена',{exact:true}).waitFor();
  await button(fit,'Подогнать озвучку').click();
  await button(fit,'Отменить расчёт').waitFor();

  const effects=await show('Эффекты');
  assert.equal(await effects.getByRole('slider').count(),8);
  const film=effects.getByLabel('Старая плёнка',{exact:true});
  await film.focus();
  await page.keyboard.press('ArrowRight');
  const light=effects.getByLabel('Блики и засветки',{exact:true});
  await light.focus();
  await page.keyboard.press('ArrowRight');
  assert.deepEqual((await read()).document.visual_effects,{film:1,light:1});
  await page.locator('.montage-effect-preview').waitFor({state:'visible'});
  await show('Подгонка');
  await fit.getByText(/Монтаж изменился за время расчёта/).waitFor();
  assert.equal(applications,2);
  await show('Эффекты');
  await button(effects,'Сбросить эффекты').click();
  assert.deepEqual((await read()).document.visual_effects,{film:0,film_frame:0,crt:0,vhs:0,light:0,sepia:0,monochrome:0,soviet_film:0});

  const titles=await show('Подписи');
  await page.waitForFunction(()=>document.querySelectorAll('.montage-title-sample img').length===6);
  await button(titles,'Подобрать по сценарию').click();
  await titles.getByText('Добавлено на таймлайн: 3.',{exact:true}).waitFor();
  const automatic=await read();
  assert.deepEqual(automatic.document.titles.map(item=>item.text),['Башня Ивы','Долина Тумана','Мост Ветра']);
  assert.equal(await page.locator('.timeline-block-title').count(),3);
  assert.ok(automatic.document.titles.every(item=>item.style==='motion'));
  await titles.getByRole('button',{name:/Перейти к подписи Долина Тумана/}).click();
  // The player moves just after the click: wait for it instead of reading the slider at the same moment.
  const clock=await page.getByLabel('Время монтажа').elementHandle();
  await page.waitForFunction(input=>Number(input.value)>8000,clock);
  await button(titles,'Подобрать по сценарию').click();
  await titles.getByText('Новых подписей по сценарию не найдено.',{exact:true}).waitFor();
  assert.equal((await read()).revision,automatic.revision);
  await screenshot('titles');
  await button(titles,'Добавить вручную').click();
  await titles.getByLabel('Тип',{exact:true}).selectOption('person');
  await titles.getByLabel('Текст',{exact:true}).fill('Анна Речная');
  await titles.getByLabel('Начало, с',{exact:true}).fill('5');
  await button(titles,'Предпросмотр').click();
  await page.waitForFunction(()=>Number(document.querySelector('[aria-label="Время монтажа"]').value)>5000);
  await button(titles,'Поставить подпись').click();
  assert.equal((await read()).document.titles.length,4);
  const manual=titles.locator('.montage-title-row').filter({hasText:'Анна Речная'});
  await button(manual,'Изменить').click();
  await titles.getByLabel('Текст',{exact:true}).fill('Анна у реки');
  await titles.getByLabel('Оформление',{exact:true}).selectOption('classic');
  await button(titles,'Сохранить подпись').click();
  assert.ok((await read()).document.titles.some(item=>item.text==='Анна у реки'&&!item.style));
  await button(titles,'Применить стиль ко всем подписям').click();
  await titles.getByText('Обновлено подписей: 1.',{exact:true}).waitFor();
  assert.ok((await read()).document.titles.every(item=>item.style==='motion'));
  await titles.getByRole('radio',{name:'Стекло',exact:true}).press('Space');
  await button(titles,'Применить стиль ко всем подписям').click();
  await titles.getByText('Обновлено подписей: 4.',{exact:true}).waitFor();
  assert.ok((await read()).document.titles.every(item=>item.style==='glass'));
  await button(titles.locator('.montage-title-row').filter({hasText:'Анна у реки'}),'Изменить').click();
  await button(titles,'Закрыть').click();
  await button(titles.locator('.montage-title-row').filter({hasText:'Анна у реки'}),'Изменить').click();
  await button(titles,'Удалить').click();
  assert.equal((await read()).document.titles.length,3);
  await page.locator('.montage-export-menu summary').click();
  await page.getByLabel('Формат кадра').selectOption('1920');
  assert.deepEqual((await read()).document.export_settings,{width:1080,height:1920,fps:24});
  const geometry=await page.getByTestId('montage-title-preview').evaluate(canvas=>{
    const bounds=canvas.getBoundingClientRect();
    return [canvas.width,canvas.height,bounds.width/bounds.height];
  });
  assert.deepEqual(geometry.slice(0,2),[1080,1920]);
  assert.ok(Math.abs(geometry[2]-9/16)<.01);
  await page.locator('.montage-export-menu summary').click();
  await page.getByRole('tab',{name:'Подписи',exact:true}).focus();
  await page.keyboard.press('Home');
  assert.equal(await page.getByRole('tab',{name:'Медиа',exact:true}).getAttribute('aria-selected'),'true');
  await page.keyboard.press('ArrowRight');
  assert.equal(await page.getByRole('tab',{name:'Звук',exact:true}).getAttribute('aria-selected'),'true');
  await page.setViewportSize({width:1366,height:768});
  for(const name of ['Звук','Переходы','Подгонка','Эффекты','Подписи']){
    const pane=await show(name);
    const width=await pane.evaluate(node=>node.scrollWidth-node.clientWidth);
    assert.ok(width<=1,name+' has horizontal overflow');
  }
  assert.deepEqual(errors,[]);
});


test('photo overlay can be dragged and resized in preview, saved, undone and restored on reload', {timeout:60000}, async t => {
  const fixture=await startFixture();
  t.after(()=>fixture.process.kill());
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1450,height:880}});
  page.setDefaultTimeout(12000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const route=fixture.url+'/api/projects/'+fixture.id+'/edit';
  const read=async()=>{
    await page.waitForFunction(()=>document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
    return (await (await page.request.get(route)).json()).document;
  };
  const open=async()=>{
    await page.goto(fixture.url);
    await page.locator('#project-select').selectOption(fixture.id);
    await page.locator('[data-view=export]').click();
    await page.locator('.timeline-block-video').first().waitFor();
  };
  const seek=async()=>page.getByLabel('Время монтажа',{exact:true}).evaluate(input=>{
    input.value=500;input.dispatchEvent(new Event('input'));
  });
  await open();
  const initial=await read(),base=initial.clips[0];
  const photo=await (await page.request.get(fixture.url+'/api/assets/'+base.source_image_asset_id)).body();
  await page.locator('.timeline-block-video').first().click();
  const chooser=page.waitForEvent('filechooser');
  await page.getByRole('button',{name:'Добавить фото / видео',exact:true}).click();
  await (await chooser).setFiles({name:'card.png',mimeType:'image/png',buffer:photo});
  await page.locator('.timeline-block-overlay').first().waitFor();
  await seek();
  const handle=page.getByRole('button',{name:'Переместить фотоплашку',exact:true});
  await handle.waitFor();
  const before=await handle.boundingBox();
  const start=[before.x+before.width/2,before.y+before.height/2];
  const target=await page.evaluate(([x,y])=>document.elementFromPoint(x,y)?.outerHTML.slice(0,240),start);
  await page.mouse.move(...start);
  await page.mouse.down();
  await page.mouse.move(start[0]-75,start[1]+65,{steps:8});
  const moving=await handle.boundingBox();
  assert.ok(moving.x<before.x-60,JSON.stringify({before,moving,target}));
  await page.mouse.up();
  const saved=await read(),after=await handle.boundingBox();
  const layer=saved.clips[0].footage_overlay;
  assert.ok(layer.card_position.x>=0&&layer.card_position.x<.87);
  assert.ok(layer.card_position.y>.1&&layer.card_position.y<=1);
  assert.ok(after.y>before.y+50);
  assert.equal(layer.overlay_start_ms,0);
  assert.equal(saved.clips[0].source_image_asset_id,base.source_image_asset_id);

  await page.getByRole('button',{name:'↶ Отменить',exact:true}).click();
  assert.equal((await read()).clips[0].footage_overlay.card_position,undefined);
  await page.getByRole('button',{name:'↷ Повторить',exact:true}).click();
  assert.deepEqual((await read()).clips[0].footage_overlay.card_position,layer.card_position);
  await open();
  await seek();
  await handle.waitFor();
  const reloaded=await handle.boundingBox();
  assert.ok(Math.abs(reloaded.x-after.x)<2);
  assert.ok(Math.abs(reloaded.y-after.y)<2);
  const resize=page.getByRole('button',{name:'Изменить размер фотоплашки',exact:true});
  await resize.waitFor();
  const corner=await resize.boundingBox();
  const origin=[corner.x+corner.width/2,corner.y+corner.height/2];
  const xDirection=origin[0]>reloaded.x+reloaded.width/2?1:-1;
  const yDirection=origin[1]>reloaded.y+reloaded.height/2?1:-1;
  await page.mouse.move(...origin);
  await page.mouse.down();
  await page.mouse.move(origin[0]+75*xDirection,origin[1]+42*yDirection,{steps:8});
  const resizing=await handle.boundingBox();
  assert.ok(resizing.width>reloaded.width+45,JSON.stringify({reloaded,resizing,corner}));
  await page.mouse.up();
  const resized=await read(),scale=resized.clips[0].footage_overlay.card_scale;
  assert.ok(scale>1.15&&scale<=2);
  assert.equal(resized.clips[0].footage_overlay.overlay_start_ms,0);
  await page.getByRole('button',{name:'↶ Отменить',exact:true}).click();
  assert.equal((await read()).clips[0].footage_overlay.card_scale,undefined);
  await page.getByRole('button',{name:'↷ Повторить',exact:true}).click();
  assert.equal((await read()).clips[0].footage_overlay.card_scale,scale);
  await open();
  await seek();
  await handle.waitFor();
  assert.ok(Math.abs((await handle.boundingBox()).width-resizing.width)<2);
  assert.deepEqual(errors,[]);
});
