// When the next video is due on every channel. Only dates and words, no page: checked by tests/publish_plan.test.mjs.
const DAY=86400000,HOUR=3600000,OVERDUE=7,AHEAD=400;
const two=value=>String(value).padStart(2,'0');
export const slotKey=date=>`${date.getFullYear()}-${two(date.getMonth()+1)}-${two(date.getDate())}T${two(date.getHours())}:${two(date.getMinutes())}`;
export const dayKey=date=>slotKey(date).slice(0,10);
export const local=text=>{const [y,m,d,h,i]=text.split(/[-T:]/).map(Number);return new Date(y,m-1,d,h,i);};
const midnight=date=>new Date(date.getFullYear(),date.getMonth(),date.getDate());
export const addDays=(date,days)=>new Date(date.getFullYear(),date.getMonth(),date.getDate()+days,date.getHours(),date.getMinutes());
// Calendar days, not hours: a day of the clock change is a day too.
export const daysBetween=(from,to)=>Math.round((Date.UTC(to.getFullYear(),to.getMonth(),to.getDate())-Date.UTC(from.getFullYear(),from.getMonth(),from.getDate()))/DAY);

export function slots(plan,from,to){
  const first=local(plan.first),found=[],step=plan.weekdays?.length?1:plan.every;
  if(!(step>0))return found;
  let shift=Math.max(0,Math.floor(daysBetween(first,from)/step)*step);
  for(;;shift+=step){
    const date=addDays(first,shift);
    if(date>to)return found;
    if(date>=from&&(!plan.weekdays?.length||plan.weekdays.includes(date.getDay()||7)))found.push(date);
  }
}
// The video belongs to the nearest date, up to a day away; with daily videos up to half a day.
function videoFor(plan,slot,uploads){
  const long=uploads.filter(item=>!item.short),reach=(plan.weekdays?.length||plan.every===1?12:24)*HOUR;
  let best=null;
  for(const item of long.length?long:uploads){
    const at=new Date(item.at),gap=Math.abs(at-slot);
    if(gap>reach||best&&Math.abs(new Date(best.at)-slot)<=gap)continue;
    const nearer=slots(plan,new Date(at-reach),new Date(+at+reach)).some(other=>Math.abs(at-other)<gap);
    if(!nearer)best=item;
  }
  return best;
}
// done, skip, ready: marked by hand; done and waiting may also come from YouTube.
export function stateOf(plan,slot,uploads,now){
  const mark=plan.marks?.[slotKey(slot)];
  if(mark==='done'||mark==='skip')return {state:mark,video:null};
  const video=videoFor(plan,slot,uploads);
  if(video&&(video.public||new Date(video.at)<=now))return {state:'done',video};
  if(video)return {state:'waiting',video};
  return {state:mark==='ready'?'ready':'open',video:null};
}
const closed=state=>state==='done'||state==='skip';
// What to do on this channel now: the last date if it was missed, otherwise the nearest one not closed yet.
export function current(plan,uploads,now){
  const since=local(plan.since),week=addDays(now,-OVERDUE),last=slots(plan,since>week?since:week,now).at(-1);
  if(last){const found=stateOf(plan,last,uploads,now);if(!closed(found.state))return {at:last,late:true,...found};}
  for(const at of slots(plan,new Date(+now+1),addDays(now,AHEAD))){
    const found=stateOf(plan,at,uploads,now);
    if(!closed(found.state))return {at,late:false,...found};
  }
  return null;
}
export function plural(value,one,few,many){
  const tens=value%100,ones=value%10;
  return tens>10&&tens<15?many:ones===1?one:ones>1&&ones<5?few:many;
}
export function until(at,now){
  const gap=at-now,minutes=Math.max(1,Math.ceil(Math.abs(gap)/60000)),hours=Math.floor(minutes/60),days=daysBetween(now,at);
  const words=minutes<60?`${minutes} мин`:Math.abs(gap)<DAY?`${hours} ч${minutes%60&&hours<10?` ${minutes%60} мин`:''}`:`${Math.max(1,Math.abs(days))} ${plural(Math.max(1,Math.abs(days)),'день','дня','дней')}`;
  return gap<0?`опоздание ${words}`:`через ${words}`;
}
export function when(at,now){
  const days=daysBetween(now,at),time=`${two(at.getHours())}:${two(at.getMinutes())}`;
  const name={'-1':'Вчера',0:'Сегодня',1:'Завтра',2:'Послезавтра'}[days]??at.toLocaleDateString('ru-RU',{weekday:'short',day:'numeric',month:'short'});
  return `${name} в ${time}`;
}
export const WEEK=['пн','вт','ср','чт','пт','сб','вс'];
export function rhythm(plan){
  if(plan.weekdays?.length)return plan.weekdays.length===7?'каждый день':plan.weekdays.map(day=>WEEK[day-1]).join(', ');
  return {1:'каждый день',2:'через день',3:'через два дня',4:'через три дня',7:'раз в неделю',14:'раз в две недели'}[plan.every]
    ??(plan.every%10===1&&plan.every%100!==11?`каждый ${plan.every} день`:`каждые ${plan.every} ${plural(plan.every,'день','дня','дней')}`);
}
// Everything the screen and the reminder need, the most urgent first.
export function agenda(plans,uploads,now){
  const list=plans.map(plan=>({plan,next:current(plan,uploads[plan.channel]??[],now)}))
    .sort((a,b)=>(a.next?.at??Infinity)-(b.next?.at??Infinity)||a.plan.name.localeCompare(b.plan.name,'ru'));
  const end=addDays(midnight(now),1),today=plans.flatMap(plan=>slots(plan,midnight(now),new Date(end-1)).filter(at=>at>=local(plan.since)||at>=now||plan.marks?.[slotKey(at)]).map(at=>stateOf(plan,at,uploads[plan.channel]??[],now).state));
  return {list,late:list.filter(item=>item.next?.late).length,today:today.length,out:today.filter(closed).length,
    empty:list.filter(item=>item.next&&!item.next.late&&item.next.state==='open'&&daysBetween(now,item.next.at)<=1).length};
}
// The number in the menu: what has to be done today, videos already waiting on YouTube excluded.
export const duties=(plans,uploads,now)=>agenda(plans,uploads,now).list.filter(({next})=>next&&next.state!=='waiting'&&(next.late||daysBetween(now,next.at)===0)).length;
