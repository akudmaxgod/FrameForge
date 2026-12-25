import test from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {captionAt,groupCaptions,resolveCaptions,retext} from '../imagegen/static/montage-captions.mjs';

const root=fileURLToPath(new URL('..',import.meta.url)),python=join(root,'.venv','Scripts','python.exe');

test('preview and export cut the words into the same subtitles',()=>{
  let seed=7;const random=n=>(seed=seed*16807%2147483647)%n;
  const cases=[];
  for(let n=0;n<40;n++){
    const words=[];let at=random(3000);
    for(let i=0;i<1+random(120);i++){
      const length=120+random(700);
      words.push([at,at+length,'абвгдежзик'.repeat(2).slice(0,1+random(17))+['','','','','','',',','.','!»',' —'][random(10)]]);
      at+=length+(random(12)?random(200):900);
    }
    for(const style of ['outline','words'])for(const portrait of [false,true])cases.push({words,style,portrait});
  }
  const code='import json,sys\nfrom imagegen.montage_captions import group\nprint(json.dumps([group(c["words"],c["style"],c["portrait"]) for c in json.load(sys.stdin)]))';
  const expected=JSON.parse(execFileSync(python,['-X','utf8','-c',code],{cwd:root,input:JSON.stringify(cases),maxBuffer:3e7}));
  cases.forEach((item,n)=>assert.deepEqual(groupCaptions(item.words,item.style,item.portrait).map(({start,end,first,rows})=>({start,end,first,rows})),
    expected[n].map(({start,end,first,rows})=>({start,end,first,rows}))));
});

test('the clock follows the voice and edited text keeps its time',()=>{
  const words=[[0,300,'Раз'],[400,700,'два.'],[1500,1900,'Три.']];
  const doc={captions:{enabled:true,style:'outline',size:'medium',place:'bottom',asset_id:'v',words},
    audio_tracks:[{role:'voice',asset_id:'v',trim_in_ms:0,trim_out_ms:1600,offset_ms:1000}]};
  const cues=resolveCaptions(doc,9000);
  assert.deepEqual(cues.map(cue=>[cue.start_ms,cue.end_ms]),[[1000,2100],[2500,2600]]);
  assert.equal(captionAt(cues,2200),null);assert.equal(captionAt(cues,1500),cues[0]);
  assert.deepEqual(resolveCaptions({...doc,audio_tracks:[{...doc.audio_tracks[0],asset_id:'new'}]},9000),[]);
  assert.deepEqual(retext(words,0,2,'Один два.'),[[0,300,'Один'],[400,700,'два.'],words[2]]);
  assert.deepEqual(retext(words,0,2,'Одно'),[[0,700,'Одно'],words[2]]);
  assert.deepEqual(retext(words,0,2,'  '),[words[2]]);
});

test('subtitles are made from the voice, changed and shown in the player',{timeout:75000},async t=>{
  const child=spawn(python,['tests/montage_fixture_server.py','--tools'],{cwd:root});
  t.after(()=>child.kill());
  const [,url,id,voice]=await new Promise((resolve,reject)=>{
    let output='';const timer=setTimeout(()=>reject(Error(output)),25000);
    child.stderr.on('data',data=>{output+=data;});
    child.stdout.on('data',data=>{output+=data;const found=output.match(/READY (\S+) (\S+) (.+)\r?\n/);if(found){clearTimeout(timer);resolve(found);}});
  });
  const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--enable-unsafe-swiftshader']});
  t.after(()=>browser.close());
  const page=await browser.newPage({viewport:{width:1450,height:880}});page.setDefaultTimeout(12000);
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.goto(url);
  await page.locator('#project-select').selectOption(id);
  await page.locator('[data-view=export]').click();
  await page.getByRole('tab',{name:'Субтитры',exact:true}).click();
  const panel=page.getByRole('tabpanel',{name:'Субтитры',exact:true}),make=panel.getByRole('button',{name:'Сделать субтитры',exact:true});
  await panel.getByText('Сначала добавьте озвучку').waitFor();assert.equal(await make.isDisabled(),true);
  await page.getByRole('tab',{name:'Звук',exact:true}).click();
  const chooser=page.waitForEvent('filechooser');
  await page.locator('[data-audio-role=voice]').getByRole('button',{name:'Загрузить озвучку',exact:true}).click();
  await (await chooser).setFiles(voice.trim());
  const plaque=page.getByTestId('montage-audio-progress');
  await plaque.getByText('Озвучка загружена').waitFor();await plaque.getByRole('button',{name:'Позже'}).click();
  await page.getByRole('tab',{name:'Субтитры',exact:true}).click();
  await make.click();await panel.getByText('Субтитры готовы.').waitFor();
  const lines=panel.locator('.montage-caption-row input');
  assert.match(await lines.first().inputValue(),/^Башня Ивы встречает/);
  assert.equal(await lines.count(),3);
  const canvas=page.getByTestId('montage-caption-preview');
  await panel.locator('.montage-caption-row button').first().click();
  await page.waitForFunction(()=>document.querySelector('[data-testid=montage-caption-preview]').style.visibility==='visible');
  const pixels=()=>canvas.evaluate(item=>item.toDataURL().length);
  const plain=await pixels();
  await panel.getByRole('combobox',{name:'Вид',exact:true}).selectOption('accent');await page.waitForTimeout(150);
  assert.notEqual(await pixels(),plain);
  await lines.first().fill('Другая строка.');await lines.first().blur();
  await page.waitForFunction(()=>document.querySelector('.montage-caption-row input').value==='Другая строка.');
  const saved=async()=>(await page.evaluate(path=>fetch(path).then(reply=>reply.json()),`/api/projects/${id}/edit`)).document.captions;
  for(let n=0;n<40&&(await saved())?.words[0][2]!=='Другая';n++)await page.waitForTimeout(150);
  assert.equal((await saved()).style,'accent');
  if(process.env.CAPTION_SHOT)await page.screenshot({path:process.env.CAPTION_SHOT});
  await panel.getByLabel('Показывать в видео').uncheck();
  await page.waitForFunction(()=>document.querySelector('[data-testid=montage-caption-preview]').style.visibility==='hidden');
  await panel.getByRole('button',{name:'Удалить субтитры',exact:true}).click();
  assert.equal(await lines.count(),0);
  assert.deepEqual(errors,[]);
});
