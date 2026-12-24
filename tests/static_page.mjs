// Opens the interface files in a real browser without a running Mirage.
import {chromium} from 'playwright-core';
import {readFile} from 'node:fs/promises';

const root=new URL('../imagegen/static/',import.meta.url);
const types={html:'text/html',js:'text/javascript',mjs:'text/javascript',css:'text/css',svg:'image/svg+xml',json:'application/json',png:'image/png'};

/** The page with every module available, but without the application itself (app.js is empty). */
export async function staticPage(t,options={}){
 const browser=await chromium.launch({headless:true,executablePath:'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'});
 t.after(()=>browser.close());
 const page=await browser.newPage(options);
 await page.route('http://127.0.0.1:1/**',async route=>{
  const path=new URL(route.request().url()).pathname.replace(/^\/(static\/)?/,'')||'index.html';
  if(path==='app.js')return route.fulfill({contentType:'text/javascript',body:''});
  try{await route.fulfill({contentType:types[path.split('.').at(-1)]||'application/octet-stream',body:await readFile(new URL(path,root))});}
  catch{await route.fulfill({status:404,body:''});}
 });
 await page.goto('http://127.0.0.1:1/');
 return page;
}
