import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {chromium} from 'playwright-core';
import {STYLE_PRESETS, MAX_SCENES, SECONDS_PER_FRAME, recommendedSceneCount, storyboardTiming, readingDurationSeconds} from '../imagegen/static/ui-config.mjs';

const root = new URL('../', import.meta.url).pathname.replace(/^\/(.:)/, '$1');
const python = root + '.venv/Scripts/python.exe';
const edge = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

function startFixture() {
  return new Promise((resolve, reject) => {
    const process = spawn(python, ['tests/ui_fixture_server.py'], {cwd: root, stdio: ['ignore', 'pipe', 'pipe']});
    let output = '';
    const timer = setTimeout(() => reject(new Error('UI fixture did not start: ' + output)), 15000);
    process.stdout.on('data', data => {
      output += data.toString();
      const match = output.match(/READY (http:\/\/\S+) (\S+)/);
      if (match) { clearTimeout(timer); resolve({process, url: match[1], projectId: match[2]}); }
    });
    process.stderr.on('data', data => { output += data.toString(); });
    process.on('exit', code => { if (code && !output.includes('READY')) reject(new Error(output)); });
  });
}

test('расчёт картинок независим от шестисекундной анимации', () => {
  const story = Array.from({length: 155}, (_, index) => `Предложение ${index + 1}.`).join(' ');
  const recommended = recommendedSceneCount(story);
  assert.equal(SECONDS_PER_FRAME, 4.5);
  assert.equal(recommended, Math.ceil(readingDurationSeconds(story) / SECONDS_PER_FRAME));
  assert.notEqual(recommended, 24);
  assert.equal(MAX_SCENES, 2000);
  const timing = storyboardTiming(story, recommended);
  assert.equal(timing.sentences, 155);
  assert.equal(timing.seconds, recommended * 4.5);
  assert.equal(timing.fixedTiming, true);
});

test('основные кнопки и центральная сетка работают в настоящем браузере', {timeout: 60000}, async t => {
  const fixture = await startFixture();
  t.after(() => fixture.process.kill());
  const browser = await chromium.launch({headless: true, executablePath: edge});
  t.after(() => browser.close());
  const page = await browser.newPage({viewport: {width: 1500, height: 1000}});
  await page.goto(fixture.url);
  // The panel keeps one order before, during and after the analysis: title, script, style, then the rest.
  const sameOrder = async () => {
    const tops = [];
    for (const id of ['project-title-input', 'story-input', 'style-selector-card', 'mode-illustration', 'scene-count']) tops.push((await page.getByTestId(id).boundingBox()).y);
    assert.deepEqual(tops, [...tops].sort((a, b) => a - b));
  };
  await sameOrder();if(process.env.SHOTS)await page.locator('#controls').screenshot({path:process.env.SHOTS+'/o1.png'});
  // The styles open as a gallery with pictures.
  await page.getByTestId('style-selector-card').click();
  assert.equal(await page.locator('[data-testid^="style-card-"]').count(), STYLE_PRESETS.length);
  assert.match(await page.getByTestId('style-card-medieval').innerText(), /Средневековая киноживопись/);
  await page.getByTestId('style-card-noir').click();
  assert.equal(await page.locator('#style-select').inputValue(), 'noir');
  assert.equal(await page.locator('[data-testid^="mode-"]').count(), 4);
  await page.getByTestId('mode-illustration').click();
  await page.getByTestId('story-input').fill('Короткая история для проверки интерфейса.');
  await page.getByTestId('auto-scene-count').click();
  assert.equal(await page.getByTestId('scene-count').getAttribute('max'), '2000');
  await page.getByTestId('scene-count').evaluate(node => { node.value = '6'; node.dispatchEvent(new Event('input', {bubbles:true})); });
  await page.getByTestId('generate-project').click();
  // Nothing processes the queue here: the new project shows that it is waiting.
  await page.getByText('Подготовка проекта').waitFor();
  assert.match(await page.locator('#main').innerText(), /В очереди/);
  await sameOrder();

  await page.locator('#project-select').selectOption(fixture.projectId);
  await page.getByRole('heading', {name:'Готовый тестовый проект'}).waitFor();
  await sameOrder();if(process.env.SHOTS)await page.locator('#controls').screenshot({path:process.env.SHOTS+'/o2.png'});
  // A click in the progress window opens the project, from another mode too.
  await page.locator('[data-mode-target=channels]').click();
  await page.locator('#projects-button').hover();
  const waiting = page.locator('.activity-project').filter({hasText: 'Короткая история'});
  await waiting.waitFor();if(process.env.SHOTS){await waiting.hover();await page.getByTestId('activity-panel').screenshot({path:process.env.SHOTS+'/a1.png'});}
  await waiting.locator('.activity-stages').click();
  await page.getByRole('heading', {name: /Короткая история/}).waitFor();
  assert.equal(await page.getByTestId('activity-panel').isVisible(), false);
  assert.match(page.url(), new RegExp(await page.locator('#project-select').inputValue()));
  await page.locator('#project-select').selectOption(fixture.projectId);
  await page.getByRole('heading', {name:'Готовый тестовый проект'}).waitFor();
  // Frames are being made already, so the references are folded.
  await page.locator('.casting-fold > summary').click();
  // The newest portrait, two location candidates and one fixed prop.
  assert.equal(await page.locator('.candidate-grid .candidate').count(), 4);
  // An unfinished frame must not hide a portrait that still waits to be fixed.
  assert.equal(await page.locator('[data-testid^="lock-"]').first().isDisabled(), false);
  assert.equal(await page.locator('.workspace-title').filter({hasText:'Локации'}).count(), 1);
  assert.equal(await page.locator('.workspace-title').filter({hasText:'Реквизит и классификация'}).count(), 1);
  assert.equal(await page.locator('.scene-card').count(), 4);
  assert.ok(await page.locator('.scene-visual img').count() >= 4);
  await page.screenshot({path: root + 'tests/ui-preview.png', fullPage: true});
  await page.locator('[data-testid^="location-candidate-"]').first().click();
  await page.locator('.candidate.selected [data-testid^="location-candidate-"]').waitFor();
  // Selecting one reference does not clear the other reference group's selection.
  assert.equal(await page.locator('.candidate-grid .candidate.selected').count(), 3);
  // A new portrait is drawn by Flow, so a connected bridge is needed.
  const commands=[];
  await page.route('**/api/bridge/v1/status*', route => route.fulfill({json: {connected: true, character_casting: true, project_id: fixture.projectId}}));
  await page.route('**/api/bridge/v1/command', route => { commands.push(route.request().postDataJSON()); return route.fulfill({json: {ok: true}}); });
  const subjectTestId=await page.locator('.subject-pill').first().getAttribute('data-testid');
  await page.getByTestId('regenerate-' + subjectTestId.replace('subject-','')).click();
  await page.waitForFunction(() => document.querySelector('#notice')?.textContent.includes('Новый портрет поставлен в очередь'));
  assert.equal(commands.length, 1);
  assert.equal(commands[0].action, 'start');
  assert.equal(commands[0].generation_ids.length, 1);
  assert.ok(await page.locator('.scene-card').count() >= 4);

  assert.equal(await page.locator('.scene-card .scene-actions').count(), 0);
  assert.equal(await page.locator('.scene-card .scene-props-tags').count(), 0);
  assert.equal(await page.locator('[data-testid^="regenerate-scene-"]').count(), 4);
  assert.equal(await page.locator('[data-testid^="animate-scene-"]').count(), 4);
  // The user's own picture goes straight into the frame, even the same one in two frames.
  const ownPicture=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==','base64');
  for(const position of [3,4]){
    const [chooser]=await Promise.all([page.waitForEvent('filechooser'),page.getByTestId(`own-frame-${position}`).click()]);
    await chooser.setFiles({name:'own.png',mimeType:'image/png',buffer:ownPicture});
    await page.waitForFunction(n=>document.querySelector('#notice')?.textContent.includes(`Кадр ${n}: ваш кадр загружен`),position);
  }
  // The per-card control is compact until its native disclosure is opened.
  const choice = page.getByTestId('omni-select-1');
  assert.equal(await choice.count(), 1);
  assert.equal(await choice.isChecked(), false);
  await choice.check();
  assert.equal(await page.getByTestId('omni-select-1').isChecked(), true);
  const disclosure = page.getByTestId('scene-animation-disclosure-1');
  await disclosure.evaluate(node => { node.open = true; });
  await page.getByTestId('omni-resolution-1').waitFor({state:'visible'});
  assert.equal(await page.getByTestId('omni-resolution-1').inputValue(), '720p');
  assert.equal(await page.getByTestId('omni-duration-1').inputValue(), '6');
  assert.equal(await page.getByTestId('btn-animate-omni-1').isDisabled(), false);
  assert.equal(await page.getByTestId('veo-motion-1').count(), 0);
});

test('варианты кадра и полноэкранный просмотр работают корректно', {timeout: 60000}, async t => {
  const fixture = await startFixture();
  t.after(() => fixture.process.kill());
  const browser = await chromium.launch({headless: true, executablePath: edge});
  t.after(() => browser.close());
  const page = await browser.newPage({viewport: {width: 1500, height: 1000}});
  await page.goto(fixture.url);

  await page.locator('#project-select').selectOption(fixture.projectId);
  await page.getByRole('heading', {name:'Готовый тестовый проект'}).waitFor();

  // 1. Scene 1 has 2 variants rendered
  const variantsStrip = page.getByTestId('scene-variants-1');
  await variantsStrip.waitFor();
  assert.equal(await variantsStrip.locator('.scene-variant-item').count(), 2);

  // Variant 1 is active, Variant 2 is candidate
  const var1 = page.getByTestId('variant-item-1-1');
  const var2 = page.getByTestId('variant-item-1-2');
  assert.match(await var1.getAttribute('class'), /is-active/);
  assert.doesNotMatch(await var2.getAttribute('class'), /is-active/);
  assert.equal(await var1.locator('.scene-variant-badge').innerText(), '✓ Выбран');
  assert.equal(await var2.locator('.scene-variant-select-btn').innerText(), 'Выбрать');

  // 2. Select Variant 2
  await var2.locator('.scene-variant-select-btn').click();
  await page.waitForFunction(() => document.querySelector('#notice')?.textContent.includes('выбран вариант №2'));

  // Variant 2 is now active, persisted after refresh
  await page.reload();
  await page.locator('#project-select').selectOption(fixture.projectId);
  await page.getByRole('heading', {name:'Готовый тестовый проект'}).waitFor();
  const reloadedVar1 = page.getByTestId('variant-item-1-1');
  const reloadedVar2 = page.getByTestId('variant-item-1-2');
  assert.doesNotMatch(await reloadedVar1.getAttribute('class'), /is-active/);
  assert.match(await reloadedVar2.getAttribute('class'), /is-active/);

  // 3. Fullscreen Lightbox Preview on main image click
  const scene1VisualImg = page.locator('.scene-card[data-scene-id]').first().locator('.scene-visual > img');
  await scene1VisualImg.click();
  const viewer = page.locator('#fullscreen-viewer');
  await viewer.waitFor();
  assert.match(await viewer.getAttribute('class'), /open/);
  assert.ok(await viewer.locator('.fullscreen-img').count() >= 1);

  // Close via Escape
  await page.keyboard.press('Escape');
  await page.waitForFunction(() => !document.querySelector('#fullscreen-viewer')?.classList.contains('open'));

  // Open via variant thumbnail click
  await reloadedVar1.locator('.scene-variant-thumb').click();
  await viewer.waitFor();
  assert.match(await viewer.getAttribute('class'), /open/);

  // Close via Close Button
  await viewer.locator('.fullscreen-close').click();
  await page.waitForFunction(() => !document.querySelector('#fullscreen-viewer')?.classList.contains('open'));
});
