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
  const film=effects.getByLabel('Старая плёнка',{exact:true});
  await film.focus();
  await page.keyboard.press('ArrowRight');
  const light=effects.getByLabel('Блики и засветки',{exact:true});
  await light.focus();
  await page.keyboard.press('ArrowRight');
  assert.deepEqual((await read()).document.visual_effects,{old_film:1,light_leaks:1});
  await show('Подгонка');
  await fit.getByText(/Монтаж изменился за время расчёта/).waitFor();
  assert.equal(applications,2);
  await show('Эффекты');
  await button(effects,'Сбросить эффекты').click();
  assert.deepEqual((await read()).document.visual_effects,{old_film:0,light_leaks:0});

  const titles=await show('Подписи');
  await button(titles,'Подобрать по сценарию').click();
  await titles.getByText('Добавлено на таймлайн: 3.',{exact:true}).waitFor();
  const automatic=await read();
  assert.deepEqual(automatic.document.titles.map(item=>item.text),['Башня Ивы','Долина Тумана','Мост Ветра']);
  assert.equal(await page.locator('.timeline-block-title').count(),3);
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
  await button(titles,'Сохранить подпись').click();
  assert.ok((await read()).document.titles.some(item=>item.text==='Анна у реки'));
  await button(titles.locator('.montage-title-row').filter({hasText:'Анна у реки'}),'Изменить').click();
  await button(titles,'Закрыть').click();
  await button(titles.locator('.montage-title-row').filter({hasText:'Анна у реки'}),'Изменить').click();
  await button(titles,'Удалить').click();
  assert.equal((await read()).document.titles.length,3);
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

