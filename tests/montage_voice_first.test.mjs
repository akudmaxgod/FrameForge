import test from 'node:test';
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';

const root = fileURLToPath(new URL('..', import.meta.url));
const python = join(root, '.venv', 'Scripts', 'python.exe');

function startFixture() {
  return new Promise((resolve, reject) => {
    const process = spawn(python, ['tests/montage_fixture_server.py', '--voice-first'], {cwd: root});
    let output = '';
    const timeout = setTimeout(() => {process.kill();reject(Error(output));}, 20000);
    process.stdout.on('data', chunk => {
      output += chunk;
      const match = output.match(/READY (\S+) (\S+) (.+)\r?\n/);
      if (match) {clearTimeout(timeout);resolve({process, url:match[1], id:match[2]});}
    });
    process.stderr.on('data', chunk => {output += chunk;});
    process.once('error', error => {clearTimeout(timeout);reject(error);});
    process.once('exit', code => {clearTimeout(timeout);if (code) reject(Error(output));});
  });
}

test('entering the montage with a chosen voice adds ready scenes before asking to fit', {timeout:60000}, async t => {
  const fixture = await startFixture();
  t.after(() => fixture.process.kill());
  const browser = await chromium.launch({
    headless:true, executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    args:['--enable-unsafe-swiftshader'],
  });
  t.after(() => browser.close());
  const page = await browser.newPage({viewport:{width:1450,height:880}});
  page.setDefaultTimeout(15000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const before = await (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json();
  assert.equal(before.document.clips.length, 0);

  await page.goto(fixture.url);
  await page.locator('#project-select').selectOption(fixture.id);
  await page.locator('[data-view=export]').click();

  const plaque = page.getByTestId('montage-audio-progress');
  await plaque.getByText('Озвучка загружена').waitFor();
  // By the time the question shows, the scenes are already on the timeline.
  await page.waitForFunction(() => document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
  const after = await (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json();
  assert.equal(after.document.clips.length, 3);
  assert.equal(after.document.audio_tracks.filter(track => track.role === 'voice').length, 1);
  await plaque.getByRole('button', {name:'Позже'}).click();
  await plaque.waitFor({state:'detached'});
  assert.deepEqual(errors, []);
});
