import assert from 'node:assert/strict';
import test from 'node:test';
import {spawn} from 'node:child_process';
import {chromium} from 'playwright-core';

const root=new URL('../',import.meta.url).pathname.replace(/^\/(.:)/,'$1');
const python=root+'/.venv/Scripts/python.exe';

async function fixture(t){
  const child=spawn(python,['tests/montage_fixture_server.py','--tools'],{cwd:root});
  t.after(()=>child.kill());
  return new Promise((resolve,reject)=>{
    let output='';
    const timeout=setTimeout(()=>reject(Error(output||'Fixture timed out')),18000);
    child.on('error',reject);
    child.stderr.on('data',data=>output+=data);
    child.stdout.on('data',data=>{
      output+=data;
      const match=output.match(/READY (\S+) (\S+) (.+)\r?\n/);
      if(match){clearTimeout(timeout);resolve({url:match[1],pid:match[2],voice:match[3].trim()});}
    });
  });
}

test('Audio loads story, confirms charge, uploads and selects a track, then offers Montage fitting', {timeout:60000},async t=>{
  const f=await fixture(t);
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1440,height:930}});
  page.setDefaultTimeout(8000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/api/updates/**',route=>route.fulfill({json:{mode:'developer'}}));
  await page.route('**/api/voicegen/account',route=>route.fulfill({json:{configured:true,free_generation_remaining_chars:150,max_threads:8}}));
  await page.route('**/api/voicegen/models',route=>route.fulfill({json:{default_model_id:'sonic-3.6',models:[{id:'sonic-3.6',name:'Sonic 3.6'}]}}));
  await page.route('**/api/voicegen/presets',route=>route.fulfill({json:{presets:[]}}));
  await page.route('**/api/voicegen/templates',route=>route.fulfill({json:{templates:[]}}));
  await page.route('**/api/voicegen/voices?*',route=>route.fulfill({json:{voices:[{voice_id:'calm',name:'Спокойный голос',voice_source:'elevenlabs',language:'ru'}],page:1,total_pages:1}}));
  let payload;
  await page.route('**/api/projects/*/voice/jobs',route=>{
    payload=route.request().postDataJSON();
    return route.fulfill({json:{id:'stubbed',state:'queued'}});
  });
  const expected=await (await fetch(f.url+'/api/projects/'+f.pid+'/voice')).json();
  await page.goto(f.url);
  await page.locator('#project-select').selectOption(f.pid);
  await page.locator('[data-view=audio]').click();
  const text=page.getByTestId('voice-text');
  await page.waitForFunction(value=>document.querySelector('[data-testid=voice-text]')?.value===value,expected.text);
  await page.getByTestId('voice-picker').click();
  await page.getByRole('button',{name:'Спокойный голос',exact:true}).click();
  await text.fill('Аудио 🎧');
  assert.match(await page.getByTestId('voice-balance').textContent(),/Осталось 150 символов · спишется 7/);
  await text.fill('а'.repeat(151));assert.equal(await page.getByTestId('voice-generate').isDisabled(),true);
  await text.fill('Аудио 🎧');
  await page.getByTestId('voice-generate').click();
  const confirmation=page.getByTestId('voice-confirm');
  await confirmation.getByText(/Будет списано 7 символов.*143/).waitFor();
  assert.equal(payload,undefined);
  await confirmation.getByRole('button',{name:'Отмена',exact:true}).click();
  await page.getByTestId('voice-generate').click();
  await page.getByRole('button',{name:'Озвучить',exact:true}).click();
  await confirmation.waitFor({state:'hidden'});
  assert.equal(payload.text,'Аудио 🎧');
  assert.equal(payload.model_id,'sonic-3.6');
  await page.getByTestId('voice-upload').setInputFiles(f.voice);
  await page.getByTestId('voice-track-select').first().check();
  await page.waitForFunction(async pid=>(await (await fetch('/api/projects/'+pid+'/voice')).json()).selected_asset_id,f.pid);
  await page.locator('[data-view=export]').click();
  const plaque=page.getByTestId('montage-audio-progress');
  await plaque.getByText(/Применить подгонку звука/).waitFor();
  await plaque.getByRole('button',{name:'Позже',exact:true}).click();
  await page.getByRole('button',{name:'Сохранить',exact:true}).click();
  const saved=await (await fetch(f.url+'/api/projects/'+f.pid+'/edit')).json();
  const voice=await (await fetch(f.url+'/api/projects/'+f.pid+'/voice')).json();
  assert.equal(saved.document.audio_tracks.find(track=>track.role==='voice')?.asset_id,voice.selected_asset_id);
  await page.locator('[data-view=audio]').click();
  assert.equal(await page.getByTestId('voice-text').inputValue(),'Аудио 🎧');
  await page.setViewportSize({width:390,height:844});
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  assert.deepEqual(errors,[]);
});
