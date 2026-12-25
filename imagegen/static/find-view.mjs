// «Не знаю, что снимать»: formats, themes and languages instead of the user's own queries.
import {node,button,field} from './niche-ui.mjs';

const storageKey='mirage-channel-find',ANY='';
const defaults={formats:['объяснение','сравнения'],themes:[ANY],languages:['ru','en'],max_age:180,fresh:false};
const capital=text=>text[0].toUpperCase()+text.slice(1);
const plural=(n,one,few,many)=>n%10===1&&n%100!==11?one:n%10>=2&&n%10<=4&&(n%100<12||n%100>14)?few:many;

export function findView({api,languages,submit,openSettings}){
  let choices=null,busy=false,failed='';
  const state=structuredClone(defaults);
  try{
    const saved=JSON.parse(localStorage.getItem(storageKey))??{};
    for(const key of ['formats','themes','languages'])if(Array.isArray(saved[key]))state[key]=saved[key].filter(value=>typeof value==='string');
    if(typeof saved.max_age==='number')state.max_age=saved.max_age;
  }catch{}
  const element=node('form',undefined,'niche-panel find-form');
  const holders={},titles={formats:'Как подан рассказ',themes:'О чём',languages:'На каких языках'};
  for(const [key,title] of Object.entries(titles)){
    const box=node('fieldset');box.append(node('legend',title),holders[key]=node('div',undefined,'find-chips'));element.append(box);
  }
  const age=node('select');age.setAttribute('aria-label','Канал не старше');
  age.onchange=()=>{state.max_age=Number(age.value);save();};
  const fresh=node('input');fresh.type='checkbox';fresh.onchange=()=>{state.fresh=fresh.checked;};
  const line=node('div',undefined,'find-line');
  line.append(field('Канал не старше',age),field('Придумать новые запросы',fresh));
  const hint=node('p','По подписчикам, просмотрам и остальному отберёте потом фильтрами, без нового поиска. Запросы для выбранных сочетаний придумываются один раз; новые дадут другие каналы.','niche-micro-note');
  const start=node('button','Найти каналы','primary'),price=node('span',undefined,'find-price'),note=node('p',undefined,'find-note');
  start.type='submit';start.dataset.testid='find-channels';note.setAttribute('role','status');
  const go=node('div',undefined,'find-go');go.append(start,price);
  const needKey=node('p',undefined,'find-note');
  needKey.append(document.createTextNode('Запросы для подбора пишет DeepSeek. Добавьте его ключ в '),button('Настройках',openSettings),
    document.createTextNode(' или ищите по своей теме.'));
  element.append(line,hint,go,note,needKey);

  function save(){try{localStorage.setItem(storageKey,JSON.stringify({...state,fresh:undefined}));}catch{}}
  const combos=()=>state.formats.length*state.themes.length*state.languages.length;
  function toggle(key,value){
    const list=state[key],on=!list.includes(value);
    // «Любая» and the named themes exclude each other.
    if(key==='themes')state.themes=on?(value===ANY?[ANY]:[...list.filter(item=>item!==ANY),value]):list.filter(item=>item!==value);
    else state[key]=on?[...list,value]:list.filter(item=>item!==value);
    if(key==='themes'&&!state.themes.length)state.themes=[ANY];
    failed='';save();render();
  }

  function render(){
    if(!choices){note.textContent=failed;start.disabled=true;needKey.hidden=true;return;}
    const values={formats:choices.formats.map(value=>[value,capital(value)]),
      themes:[[ANY,'Любая'],...choices.themes.map(value=>[value,capital(value)])],
      languages:Object.entries(languages).map(([code,[name]])=>[code,capital(name)])};
    for(const [key,items] of Object.entries(values)){
      const focused=holders[key].contains(document.activeElement)?document.activeElement.dataset.value:undefined;
      holders[key].replaceChildren(...items.map(([value,label])=>{
        const chip=button(label,()=>toggle(key,value),'find-chip');chip.dataset.value=value;
        chip.setAttribute('aria-pressed',String(state[key].includes(value)));return chip;
      }));
      if(focused!==undefined)[...holders[key].children].find(chip=>chip.dataset.value===focused)?.focus();
    }
    age.replaceChildren(...choices.ages.map(days=>new Option({90:'3 месяцев',180:'6 месяцев',365:'года'}[days]??days+' дн.',days)));
    age.value=state.max_age;
    const count=combos(),many=count>choices.limit,minutes=Math.max(1,Math.round(count*(choices.api?.9:1.4)));
    price.textContent=!count?'Выберите хотя бы один формат и один язык.'
      :many?`Получилось сочетаний: ${count}, а за раз можно до ${choices.limit}. Уберите лишнее.`
      :`${count} ${plural(count,'сочетание','сочетания','сочетаний')}, около ${minutes} мин, ИИ не дороже $0,02`;
    price.classList.toggle('is-wrong',!count||many);
    needKey.hidden=choices.ai;
    start.disabled=busy||!count||many;start.textContent=busy?'Идёт поиск…':'Найти каналы';
    note.textContent=failed;
  }
  element.onsubmit=event=>{
    event.preventDefault();
    if(start.disabled)return;
    failed='';note.textContent='';
    void submit({formats:state.formats,themes:state.themes,languages:state.languages,max_age:state.max_age,fresh:fresh.checked});
    fresh.checked=state.fresh=false;
  };
  return {element,render,
    async load(){
      try{
        choices=await api('/niches/explore');failed='';
        for(const [key,known] of [['formats',choices.formats],['themes',[ANY,...choices.themes]],['languages',Object.keys(languages)]])
          state[key]=state[key].filter(value=>known.includes(value));
        if(!state.themes.length)state.themes=[ANY];
        if(!choices.ages.includes(state.max_age))state.max_age=defaults.max_age;
      }catch(error){failed=error.status===404?'Перезапустите программу, чтобы открыть подбор каналов.':error.message;}
      render();
    },
    lock(value){if(busy!==value){busy=value;render();}},
    say(text){failed=text;note.textContent=text;}
  };
}
