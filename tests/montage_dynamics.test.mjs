import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {mkdir} from 'node:fs/promises';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import * as motion from '../imagegen/static/montage-motion.mjs';
import {graphicPose,resolveGraphics} from '../imagegen/static/montage-infographics.mjs';
import {duckingGain,soundEvents} from '../imagegen/static/montage-sounds.mjs';
import {applyDynamics,clearDynamics} from '../imagegen/static/montage-dynamics.mjs';

const root=fileURLToPath(new URL('..',import.meta.url));
const python=join(root,'.venv','Scripts','python.exe');
const reference=JSON.parse(execFileSync(python,['-X','utf8','tests/montage_motion_reference.py'],{cwd:root,maxBuffer:1e8}));
const near=(a,b,message)=>assert.ok(Math.abs(a-b)<1e-9,`${message}: ${a} ≠ ${b}`);

test('browser and export share the same clocks',()=>{
  const accents=motion.resolveAccents(reference.accents,reference.timeline),clip=reference.timeline.clips[0];
  reference.times.forEach((time,index)=>{
    const pose=motion.camera(accents,time);
    [pose.zoom,pose.moveX,pose.moveY,pose.flash].forEach((value,part)=>near(value,reference.camera[index][part],'camera '+time));
    near(motion.heldTime(accents,clip,time).time,reference.held[index],'freeze '+time);
    const graphic=graphicPose(reference.graphic,time);
    [graphic.step,graphic.opacity,graphic.shift].forEach((value,part)=>near(value,reference.pose[index][part],'graphic '+time));
    near(duckingGain(reference.spans,reference.track,60,time),reference.duck[index],'music '+time);
  });
  assert.deepEqual(motion.JOINS,reference.joins);
  assert.deepEqual(Object.fromEntries(motion.SOUND_KINDS.filter(([key])=>key)),reference.sounds);
});

test('sound events, automatic rows and infographics keep manual work',()=>{
  const timeline={duration_ms:8000,clips:[{edit_clip_id:'a',start_ms:0,base_duration_ms:4000},{edit_clip_id:'b',start_ms:4000,base_duration_ms:4000,in_ms:400,in_kind:'zoom'}]};
  const doc={audio_tracks:[{role:'music'}],transitions:[{left:'a',right:'b',kind:'zoom',sound:'whoosh'}],accents:[{id:'m',clip_id:'a'}],
    sound_design:{enabled:true,volume:.5}};
  const events=soundEvents(doc,timeline,[{start_ms:100,strength:100,sound:'hit'}],[],{whoosh:{peak_ms:300},hit:{peak_ms:12}});
  assert.deepEqual(events,[{sound:'hit',start_ms:88,gain:.5},{sound:'whoosh',start_ms:3900,gain:.5}]);
  const quiet=soundEvents({...doc,sound_design:{...doc.sound_design,transitions:false}},timeline,[{start_ms:100,strength:100,sound:'hit'}],[],{whoosh:{peak_ms:300},hit:{peak_ms:12}});
  assert.deepEqual(quiet.map(row=>row.sound),['hit']);
  applyDynamics(doc,'punchy',{transitions:[{left:'b',right:'c',automatic:true}],accents:[{id:'n',automatic:true}]});
  assert.equal(doc.transitions.length,2);assert.equal(doc.accents.length,2);
  assert.equal(doc.sound_design.volume,.5);assert.equal(doc.music_ducking,60);
  doc.music_ducking=0;
  applyDynamics(doc,'calm',{transitions:[],accents:[]});
  assert.equal(doc.music_ducking,0);assert.equal(doc.transitions.length,1);
  clearDynamics(doc);assert.deepEqual(doc.accents,[{id:'m',clip_id:'a'}]);assert.equal(doc.dynamics,undefined);
  assert.equal(resolveGraphics([{id:'g',clip_id:'gone',duration_ms:3000}],timeline).length,0);
  assert.equal(resolveGraphics([{id:'g',clip_id:'a',offset_ms:3000,duration_ms:3000}],timeline)[0].end_ms,6000);
  assert.equal(resolveGraphics([{id:'m',kind:'arrow',clip_id:'a',offset_ms:3000,duration_ms:3000}],timeline)[0].end_ms,4000);
});

function startFixture(){
  return new Promise((resolve,reject)=>{
    const process=spawn(python,['tests/montage_fixture_server.py','--tools'],{cwd:root,env:{...globalThis.process.env,DEEPSEEK_API_KEY:''}});
    let output='';
    const timeout=setTimeout(()=>{process.kill();reject(Error(output));},30000);
    process.stdout.on('data',chunk=>{
      output+=chunk;const match=output.match(/READY (\S+) (\S+) (.+)\r?\n/);
      if(match){clearTimeout(timeout);resolve({process,url:match[1],id:match[2]});}
    });
    process.stderr.on('data',chunk=>{output+=chunk;});
    process.once('error',reject);
  });
}

test('dynamics and infographics work in the editor and look like the export',{timeout:110000},async t=>{
  const fixture=await startFixture();t.after(()=>fixture.process.kill());
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    args:['--enable-unsafe-swiftshader','--autoplay-policy=no-user-gesture-required']});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1450,height:900}});page.setDefaultTimeout(15000);
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  const shot=async name=>{
    const folder=process.env.FRAMEFORGE_TEST_SCREENSHOTS;
    if(folder){await mkdir(folder,{recursive:true});await page.screenshot({path:join(folder,name+'.png')});}
  };
  await page.goto(fixture.url);

  const worst=await page.evaluate(async({cases,pixels})=>{
    const {MotionRenderer}=await import('/montage-motion.mjs?v=1');
    const picture=(a,b,c)=>{
      const canvas=document.createElement('canvas');canvas.width=320;canvas.height=180;
      const ctx=canvas.getContext('2d',{alpha:false}),data=ctx.createImageData(320,180);
      for(let y=0;y<180;y++)for(let x=0;x<320;x++)data.data.set([(x*a+y)%256,(y*b+40)%256,(x+y*c)%256,255],(y*320+x)*4);
      ctx.putImageData(data,0,0);return canvas;
    };
    const renderer=new MotionRenderer(),first=picture(2,1,1),second=picture(1,2,3),probe=document.createElement('canvas');
    probe.width=320;probe.height=180;const ctx=probe.getContext('2d',{willReadFrequently:true});
    return cases.map((state,index)=>{
      ctx.drawImage(renderer.draw(first,second,state),0,0);
      const shown=ctx.getImageData(0,0,320,180).data,wanted=atob(pixels[index]);let total=0;
      for(let i=0;i<320*180;i++)for(let c=0;c<3;c++)total+=Math.abs(shown[i*4+c]-wanted.charCodeAt(i*3+c));
      return total/(320*180*3);
    });
  },reference);
  worst.forEach((mean,index)=>assert.ok(mean<1,`join ${reference.cases[index].kind} at ${reference.cases[index].progress}: ${mean}`));

  await page.locator('#project-select').selectOption(fixture.id);
  await page.locator('[data-view=export]').click();
  const show=async name=>{await page.getByRole('tab',{name,exact:true}).click();return page.getByRole('tabpanel',{name,exact:true});};
  const read=async()=>{
    await page.waitForFunction(()=>document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
    return (await (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json()).document;
  };
  const canvasShown=()=>page.evaluate(()=>[...document.querySelectorAll('canvas.montage-motion-preview')].some(c=>c.style.visibility==='visible'));

  const dynamics=await show('Динамика');
  await dynamics.getByText('Ударно',{exact:true}).click();
  await dynamics.getByRole('button',{name:'Расставить по сценарию'}).click();
  await dynamics.getByText(/Переходов: \d+, акцентов: \d+/).waitFor();
  let doc=await read();
  assert.ok(doc.transitions.length>=1);
  assert.ok(doc.transitions.every(row=>row.automatic&&row.kind in reference.joins&&row.sound));
  assert.equal(doc.dynamics.level,'punchy');assert.equal(doc.sound_design.enabled,true);
  await dynamics.getByRole('button',{name:'Поставить акцент здесь'}).click();
  doc=await read();
  const own=doc.accents.find(row=>!row.automatic);assert.equal(own.kind,'punch');
  await dynamics.getByLabel(/^Приём · /).first().selectOption('shake');
  await dynamics.getByLabel(/^Сила акцента · /).first().fill('100');
  doc=await read();
  assert.deepEqual(doc.accents.filter(row=>!row.automatic).map(row=>[row.kind,row.strength,row.sound]),[['shake',100,'hit']]);
  await dynamics.evaluate(panel=>{panel.scrollTop=0;});
  await shot('dynamics');
  const joins=await show('Переходы'),joinSounds=joins.getByLabel('Звуки на переходах');
  assert.equal(await joinSounds.isChecked(),true);
  await joinSounds.uncheck();doc=await read();
  assert.deepEqual([doc.sound_design.enabled,doc.sound_design.transitions],[true,false]);
  assert.ok(doc.transitions.every(row=>row.sound));       // the sounds themselves are kept for the way back
  await joinSounds.scrollIntoViewIfNeeded();await shot('transitions');
  await joinSounds.check();doc=await read();
  assert.equal(doc.sound_design.transitions,undefined);
  await show('Динамика');

  // On the accent and in the middle of a join the processed picture is on screen, elsewhere it is not.
  const seek=async time=>{
    await page.getByLabel('Время монтажа').evaluate((input,value)=>{input.value=value;input.dispatchEvent(new Event('input'));},time);
    await page.waitForTimeout(350);
  };
  await seek(120);assert.equal(await canvasShown(),true);
  await seek(4000);assert.equal(await canvasShown(),false);
  const moment=await page.evaluate(async doc=>{
    const {normalize}=await import('/montage-timeline.mjs?v=beats-1');
    const clip=normalize(doc).clips.find(c=>c.in_ms);return clip.start_ms+clip.in_ms/2;
  },doc);
  await seek(moment);assert.equal(await canvasShown(),true);
  await shot('join');
  await dynamics.getByRole('button',{name:'Убрать расставленное'}).click();
  doc=await read();
  assert.equal(doc.transitions.length,0);assert.equal(doc.accents.length,1);

  const graphics=await show('Инфографика');
  await graphics.getByRole('button',{name:'Подобрать по сценарию'}).click();
  await graphics.getByText(/не нашлось чисел/).waitFor();
  await seek(2000);
  await graphics.getByRole('button',{name:'Вручную'}).click();
  await graphics.getByLabel('Вид').selectOption('compare');
  await graphics.getByLabel('Заголовок').fill('Высота башен');
  await graphics.getByLabel(/Единица/).fill('м');
  for(const [index,[name,value]] of [['Восточная','146'],['Западная','93.5']].entries()){
    await graphics.getByLabel('Название').nth(index).fill(name);await graphics.getByLabel('Число').nth(index).fill(value);
  }
  await shot('infographic-form');
  await graphics.getByRole('button',{name:'Поставить',exact:true}).click();
  doc=await read();
  assert.deepEqual(doc.infographics[0].values,[{value:146,label:'Восточная'},{value:93.5,label:'Западная'}]);
  assert.equal(doc.infographics[0].start_ms,2000);
  await seek(4200);
  await page.waitForFunction(()=>document.querySelector('[data-testid=montage-graphic-preview]').style.visibility==='visible');
  await shot('infographic');
  await page.locator('.timeline-block-title').first().click();
  await graphics.getByRole('button',{name:'Удалить'}).click();
  doc=await read();assert.equal(doc.infographics.length,0);

  // Playback through the accent starts its sound and keeps running.
  const played=await page.evaluate(()=>{window.started=0;const start=AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start=function(...a){window.started++;return start.apply(this,a);};});
  assert.equal(played,undefined);
  await seek(0);await page.getByRole('button',{name:/Воспроизвести/}).click();
  await page.waitForFunction(()=>window.started>=1);
  await page.getByRole('button',{name:/Пауза/}).click();
  await page.setViewportSize({width:1100,height:760});await (await show('Динамика')).evaluate(panel=>{panel.scrollTop=0;});await shot('dynamics-small');
  assert.deepEqual(errors,[]);
});
