// The number next to «Мои каналы» in the menu and the reminders of Windows. Works on every screen of Mirage.
import {agenda,duties,slotKey,until} from './publish-plan.mjs?v=1';

const HOUR=3600000,REMIND='mirage-plan-remind',TOLD='mirage-plan-told',LOOK=30*60000;
const stored=(name,otherwise)=>{try{return JSON.parse(localStorage.getItem(name))??otherwise;}catch{return otherwise;}};
const keep=(name,value)=>{try{localStorage.setItem(name,JSON.stringify(value));}catch{}};
export const reminders=()=>stored(REMIND,false)===true&&globalThis.Notification?.permission==='granted';
export async function setReminders(on){
  if(!on){keep(REMIND,false);return {on:false,text:'Напоминания выключены'};}
  if(!globalThis.Notification)return {on:false,bad:true,text:'Этот браузер не умеет показывать напоминания.'};
  if(await Notification.requestPermission()!=='granted')return {on:false,bad:true,text:'Браузер запретил уведомления. Разрешите их для этой страницы: значок слева от адреса.'};
  keep(REMIND,true);return {on:true,text:'Напоминания включены. Они приходят, пока вкладка Миража открыта'};
}
// One message for a date without a video three hours before, one when the time has come.
export function messages(plans,uploads,now){
  return agenda(plans,uploads,now).list.flatMap(({plan,next})=>{
    if(!next||next.state==='waiting')return [];
    const left=next.at-now,id=`${plan.id} ${slotKey(next.at)}`;
    if(next.late)return left>-6*HOUR?[{key:id+' now',title:`Пора выложить: ${plan.name}`,text:next.state==='ready'?'Ролик готов.':'Отметьте в Мираже, когда выложите.'}]:[];
    return left<=3*HOUR&&next.state==='open'?[{key:id+' soon',title:`Нет ролика: ${plan.name}`,text:`Выкладка ${until(next.at,now)}.`}]:[];
  });
}
export function startBell(api){
  let known={plans:[],uploads:{}};
  function show(){
    const place=document.querySelector('[data-mode-target=channels]');if(!place)return;
    const count=duties(known.plans,known.uploads,new Date());let mark=place.querySelector('.my-count');
    if(!count){mark?.remove();place.setAttribute('aria-label','Мои каналы');return;}
    if(!mark){mark=document.createElement('i');mark.className='my-count';place.append(mark);}
    mark.textContent=count;place.setAttribute('aria-label',`Мои каналы, выкладок на сегодня: ${count}`);
  }
  function tick(){
    show();
    if(!reminders())return;
    const now=new Date(),told=Object.fromEntries(Object.entries(stored(TOLD,{})).filter(([,at])=>now-at<3*24*HOUR));
    for(const {key,title,text} of messages(known.plans,known.uploads,now)){
      if(told[key])continue;
      told[key]=+now;keep(TOLD,told);
      const note=new Notification(title,{body:text,tag:key});
      note.onclick=()=>{window.focus();document.querySelector('[data-mode-target=channels]')?.click();note.close();};
    }
  }
  const take=state=>{if(Array.isArray(state?.plans)){known={plans:state.plans,uploads:state.uploads??{}};tick();}};
  window.addEventListener('mirage-plans',event=>take(event.detail));
  const look=async()=>{try{take(await (known.plans.some(item=>item.channel)?api('/my-channels/look',{}):api('/my-channels')));}catch{}};
  void look();setInterval(tick,30000);setInterval(look,LOOK);
}
