import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {markReach} from '../imagegen/static/montage-marks.mjs';

const root=fileURLToPath(new URL('..',import.meta.url)),python=join(root,'.venv','Scripts','python.exe');
const reference=JSON.parse(execFileSync(python,['-X','utf8','tests/montage_marks_reference.py'],{cwd:root,maxBuffer:1e8}));

test('marks are drawn at the same speed in the browser and in the export',()=>{
  reference.clock.forEach((row,index)=>reference.times.forEach((time,n)=>{
    const {share,opacity}=markReach(row,time),[wanted,visible]=reference.reach[index][n];
    assert.ok(Math.abs(share-wanted)<1e-9&&Math.abs(opacity-visible)<1e-9,`${row.kind} at ${time}`);
  }));
});

test('arrows, outlines and routes are placed on the picture and look like the export',{timeout:90000},async t=>{
  const child=spawn(python,['tests/montage_fixture_server.py','--tools'],{cwd:root,env:{...process.env,DEEPSEEK_API_KEY:''}});t.after(()=>child.kill());
  const fixture=await new Promise((resolve,reject)=>{
    let output='';const timer=setTimeout(()=>reject(Error(output)),30000);
    child.stderr.on('data',data=>{output+=data;});
    child.stdout.on('data',data=>{output+=data;const found=output.match(/READY (\S+) (\S+) /);if(found){clearTimeout(timer);resolve({url:found[1],id:found[2]});}});
  });
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1450,height:900}});page.setDefaultTimeout(10000);
  const errors=[];page.on('pageerror',error=>errors.push(error.message));page.on('console',message=>{if(message.type()==='error')errors.push(message.text());});
  await page.goto(fixture.url);
  const means=await page.evaluate(async cases=>{
    const {drawMark}=await import('/montage-marks.mjs?v=1');await document.fonts.load('700 30px "FrameForge Golos"','Аа');
    return cases.map(({art,share,box,pixels})=>{
      const canvas=document.createElement('canvas');canvas.width=1280;canvas.height=720;const ctx=canvas.getContext('2d',{willReadFrequently:true});
      ctx.fillStyle='#7a8a70';ctx.fillRect(0,0,1280,720);drawMark(ctx,art,share,1);
      const shown=ctx.getImageData(...box).data,wanted=atob(pixels);let total=0;
      for(let i=0;i<box[2]*box[3];i++)for(let c=0;c<3;c++)total+=Math.abs(shown[i*4+c]-wanted.charCodeAt(i*3+c));
      return total/(box[2]*box[3]*3);
    });
  },reference.cases);
  t.diagnostic('mean difference '+means.map(value=>value.toFixed(2)).join(' '));
  assert.ok(Math.max(...means)<2.2,means.join(' '));

  await page.locator('#project-select').selectOption(fixture.id);await page.locator('[data-view=export]').click();
  await page.getByRole('tab',{name:'Инфографика',exact:true}).click();
  const panel=page.getByRole('tabpanel',{name:'Инфографика',exact:true}),layer=page.locator('.montage-mark-layer');
  const read=async()=>{
    await page.waitForFunction(()=>document.querySelector('.montage-save')?.textContent.startsWith('Сохранено'));
    return (await (await page.request.get(fixture.url+'/api/projects/'+fixture.id+'/edit')).json()).document.infographics;
  };
  await panel.getByRole('button',{name:'Стрелка',exact:true}).click();
  assert.equal(await layer.locator('button').count(),2);
  const frame=await page.getByTestId('montage-graphic-preview').boundingBox(),handle=layer.getByRole('button',{name:/^Точка 2/});
  const spot=await handle.boundingBox();
  await page.mouse.move(spot.x+14,spot.y+14);await page.mouse.down();
  await page.mouse.move(frame.x+frame.width*.8,frame.y+frame.height*.7,{steps:4});await page.mouse.up();
  await handle.press('ArrowLeft');
  await panel.getByLabel(/Подпись/).fill('Главный вход');
  if(process.env.SHOT){await page.waitForTimeout(400);await page.screenshot({path:process.env.SHOT});}
  await panel.getByRole('button',{name:'Поставить',exact:true}).click();
  const [arrow]=await read();
  assert.deepEqual([arrow.kind,arrow.title,arrow.offset_ms],['arrow','Главный вход',0]);assert.ok(arrow.clip_id);
  assert.ok(Math.abs(arrow.points[1].x-.79)<.01&&Math.abs(arrow.points[1].y-.7)<.01,JSON.stringify(arrow.points));
  assert.equal(await layer.isHidden(),true);

  await panel.getByRole('button',{name:'Маршрут',exact:true}).click();
  await page.mouse.click(frame.x+frame.width*.9,frame.y+frame.height*.2);
  await panel.getByLabel('Остановка 3').fill('Пекин');
  await panel.getByRole('button',{name:'Поставить',exact:true}).click();
  const route=(await read()).find(row=>row.kind==='route');
  assert.deepEqual(route.points.map(point=>point.label),[undefined,undefined,'Пекин']);
  assert.equal(await page.locator('.timeline-block-title').count(),2);

  await panel.getByRole('button',{name:'Обводка',exact:true}).click();await layer.waitFor();
  await page.getByRole('tab',{name:'Медиа',exact:true}).click();
  assert.equal(await layer.isHidden(),true);                                  // points never stay over another tab
  assert.deepEqual(errors,[]);
});
