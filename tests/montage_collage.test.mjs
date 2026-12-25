import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {mkdtempSync,readFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {collageCells} from '../imagegen/static/montage-collage.mjs';
import {RAMPS,normalize,ramped} from '../imagegen/static/montage-timeline.mjs';
import {cutOnBeats} from '../imagegen/static/montage-dynamics.mjs';

const root=fileURLToPath(new URL('..',import.meta.url)),python=join(root,'.venv','Scripts','python.exe'),folder=mkdtempSync(join(tmpdir(),'mirage-collage-'));
test.after(()=>rmSync(folder,{recursive:true,force:true}));
const reference=JSON.parse(execFileSync(python,['-X','utf8','tests/montage_collage_reference.py',folder],{cwd:root,maxBuffer:1e8}));

test('places of a collage and the speed curve are the same in the browser and in the export',()=>{
  for(const [n,w,h,cells] of reference.cells)collageCells(n,w,h).flat().forEach((value,k)=>assert.ok(Math.abs(value-cells.flat()[k])<1e-6));
  assert.deepEqual(RAMPS.map(([key])=>key).filter(Boolean),Object.keys(reference.ramps));
  for(const [speed_ramp,wanted] of Object.entries(reference.ramps)){
    const clip={...reference.clip,speed_ramp};
    wanted.forEach((value,n)=>assert.ok(Math.abs(ramped(clip,n*100).local-value)<1e-6,speed_ramp+n));
    for(const at of [400,2000,3600]){                              // the speed of the player is the slope of the same curve
      const slope=(ramped(clip,at+1).local-ramped(clip,at-1).local)/2;assert.ok(Math.abs(slope-ramped(clip,at).rate)<1e-3,speed_ramp+at);
    }
  }
});

test('cuts move to the beats and the length of the video stays',()=>{
  const video=(id,length,extra)=>({edit_clip_id:id,media_type:'video',trim_in_ms:0,trim_out_ms:length,source_duration_ms:8000,muted:true,...extra});
  const doc={clips:[video('a',3100),video('b',8000,{hold_last_ms:200}),video('c',2000,{timing_locked:true}),{edit_clip_id:'d',media_type:'image',trim_in_ms:0,trim_out_ms:1900,muted:true},
    video('e',8000),video('f',900)],transitions:[{left:'d',right:'e',kind:'zoom',duration_ms:400}]};
  const before=normalize(doc),beats=Array.from({length:80},(_,n)=>n*500),result=cutOnBeats(doc,before,beats),after=normalize(doc);
  assert.ok(Math.abs(before.duration_ms-after.duration_ms)<1e-6);
  const at=after.clips.map(clip=>clip.start_ms+(clip.in_ms||0)/2);
  assert.ok(Math.abs(at[1]-3000)<1e-6);                             // was 3100
  assert.equal(at[2],before.clips[2].start_ms);assert.equal(at[3],before.clips[3].start_ms);     // both cuts of a locked clip stay
  assert.ok(Math.min(...beats.map(beat=>Math.abs(beat-at[4])))<21);
  assert.equal(result.total,5);assert.ok(result.moved>=2);
  for(const clip of doc.clips)assert.ok(clip.trim_in_ms>=0&&clip.trim_out_ms<=8000&&(clip.hold_last_ms||0)>=0);
  assert.equal(cutOnBeats(doc,after,beats).moved,0);
});

test('a collage is chosen from the pictures of the montage and looks like the export',{timeout:90000},async t=>{
  const child=spawn(python,['tests/montage_fixture_server.py','--tools'],{cwd:root,env:{...process.env,DEEPSEEK_API_KEY:''}});t.after(()=>child.kill());
  const fixture=await new Promise((resolve,reject)=>{
    let output='';const timer=setTimeout(()=>reject(Error(output)),30000);
    child.stderr.on('data',data=>{output+=data;});
    child.stdout.on('data',data=>{output+=data;const found=output.match(/READY (\S+) (\S+) /);if(found){clearTimeout(timer);resolve({url:found[1],id:found[2]});}});
  });
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1450,height:900}});page.setDefaultTimeout(10000);
  const errors=[];page.on('pageerror',error=>errors.push(error.message));page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  await page.route(/\/api\/assets\/p\d$/,route=>route.fulfill({contentType:'image/png',body:readFileSync(join(folder,route.request().url().slice(-2)+'.png'))}));
  await page.goto(fixture.url);
  const means=await page.evaluate(async({row,moments,pixels})=>{
    const {CollagePainter}=await import('/montage-collage.mjs?v=1');await document.fonts.load('700 30px "FrameForge Golos"','Аа');
    const painter=new CollagePainter(()=>{});for(const {asset_id} of row.images)painter.image(asset_id);
    while(!row.images.every(({asset_id})=>painter.image(asset_id)))await new Promise(resolve=>setTimeout(resolve,20));
    return moments.map((time,n)=>{
      const canvas=document.createElement('canvas');canvas.width=1280;canvas.height=720;const ctx=canvas.getContext('2d',{willReadFrequently:true});
      ctx.fillStyle='#000';ctx.fillRect(0,0,1280,720);painter.draw(ctx,row,time);
      const shown=ctx.getImageData(0,0,1280,720).data,wanted=atob(pixels[n]);let total=0;
      for(let i=0;i<1280*720;i++)for(let c=0;c<3;c++)total+=Math.abs(shown[i*4+c]-wanted.charCodeAt(i*3+c));
      return total/(1280*720*3);
    });
  },reference);
  t.diagnostic('mean difference '+means.map(value=>value.toFixed(2)).join(' '));assert.ok(Math.max(...means)<1.5,means.join(' '));

  await page.locator('#project-select').selectOption(fixture.id);await page.locator('[data-view=export]').click();
  const read=async()=>{
    await page.waitForFunction(()=>document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
    return (await (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json()).document;
  };
  await page.getByRole('tab',{name:'Инфографика',exact:true}).click();
  const panel=page.getByRole('tabpanel',{name:'Инфографика',exact:true});
  await panel.getByRole('button',{name:'Коллаж',exact:true}).click();
  const pictures=panel.locator('.montage-collage-shelf button');
  t.diagnostic('pictures '+await pictures.count());
  await panel.getByLabel(/^Подпись 1/).fill('Начало');
  if(process.env.SHOT){await panel.getByRole('button',{name:'Предпросмотр'}).click();await page.waitForTimeout(1500);await page.screenshot({path:process.env.SHOT});}
  await panel.getByRole('button',{name:'Поставить',exact:true}).click();
  const row=(await read()).infographics[0];
  assert.equal(row.kind,'collage');assert.equal(row.images[0].label,'Начало');assert.ok(row.images.length>=2);
  await page.getByRole('tab',{name:'Динамика',exact:true}).click();
  const snap=page.getByRole('button',{name:'Сдвинуть склейки в такт'});
  assert.equal(await snap.isDisabled(),true);
  const chooser=page.waitForEvent('filechooser');await page.locator('.timeline-label-music').getByRole('button',{name:'+ Файл',exact:true}).click();
  await (await chooser).setFiles(join(folder,'music.wav'));
  await page.waitForFunction(button=>!button.disabled,await snap.elementHandle());
  const before=normalize(await read()).duration_ms;
  await snap.click();await page.getByText(/Ритм: (99|100|101) ударов в минуту. Сдвинуто склеек: 2 из 2/).waitFor();
  const timed=normalize(await read());assert.ok(Math.abs(timed.duration_ms-before)<1e-6);
  for(const clip of timed.clips.slice(1))assert.ok(Math.min(...reference.beats.map(beat=>Math.abs(beat-clip.start_ms)))<15,String(clip.start_ms));
  assert.deepEqual(errors,[]);

  // «Ход видео» switches the sound of the clip off, says so, and the sound can always be brought back.
  // The fixture has only pictures, so its first clip is shown to the page as a video and saves are answered here.
  let saved=null,revision=100;
  await page.route(/\/api\/projects\/[^/]+\/edit$/,async route=>{
    if(route.request().method()!=='GET'){saved=route.request().postDataJSON().document;return route.fulfill({json:{revision:++revision,document:saved,sources:[]}});}
    const answer=await (await route.fetch()).json(),clip=answer.document.clips[0];
    Object.assign(clip,{media_type:'video',source_video_asset_id:'v1',source_duration_ms:20000,hold_last_ms:0,muted:false,playback_rate:1});delete clip.camera_motion;
    return route.fulfill({json:answer});
  });
  await page.route('**/api/assets/v1',route=>route.fulfill({status:200,contentType:'video/mp4',body:''}));
  await page.evaluate(()=>localStorage.clear());await page.reload();
  await page.locator('#project-select').selectOption(fixture.id);await page.locator('[data-view=export]').click();
  await page.getByRole('tab',{name:'Медиа',exact:true}).click();await page.locator('.montage-clip').first().click();
  const course=page.getByLabel('Ход видео',{exact:true}),mute=page.getByLabel('Выключить звук клипа',{exact:true}),told=page.getByText(/звук самого клипа выключен/);
  const state=async()=>{saved=null;for(let n=0;!saved&&n<60;n++)await page.waitForTimeout(100);return [saved.clips[0].speed_ramp??'',saved.clips[0].muted];};
  assert.equal(await mute.isChecked(),false);assert.equal(await told.count(),0);
  await course.selectOption('slow_end');await told.waitFor();assert.deepEqual(await state(),['slow_end',true]);
  await course.selectOption('');assert.deepEqual(await state(),['',false]);
  await course.selectOption('slow_end');assert.deepEqual(await state(),['slow_end',true]);
  await mute.uncheck();assert.deepEqual(await state(),['',false]);
});
