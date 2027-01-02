// The week of the watched channels and what tells strong channels of a niche from the weak ones.
import {node,button,link,youtube} from './niche-ui.mjs';

const number=new Intl.NumberFormat('ru');
const times=value=>'×'+number.format(value)+' к обычному';

function videoLine(video,tail){
  const item=node('li'),target=youtube(video['Ссылка на видео']);
  item.append(target?link(video['Название'],target.href,true):node('span',video['Название']),
    node('small',[video['Канал'],number.format(video['Просмотры'])+' просмотров',tail].filter(Boolean).join(' · ')));
  return item;
}
function listOf(videos,tail=()=>''){
  const list=node('ul',undefined,'week-list');
  list.append(...videos.map(video=>videoLine(video,tail(video))));
  return list;
}
function folded(title,...inside){
  const box=node('details');box.append(node('summary',title),...inside);return box;
}

// data: {videos,shared,quiet,unknown}; similar: channels of the catalogue; cards(videos): covers with links.
export function weekBlock({data,similar=[],cards,follow,busy}){
  const box=node('section',undefined,'niche-week');box.setAttribute('aria-label','Сводка за неделю');
  const of=result=>data.videos.filter(video=>video['Итог']===result),hits=of('выстрелил'),misses=of('не пошёл');
  const rest=data.videos.filter(video=>!hits.includes(video)&&!misses.includes(video));
  box.append(node('h2','Что вышло за неделю'));
  if(data.videos.length){
    box.append(node('p',`Роликов: ${data.videos.length} · выстрелило: ${hits.length} · не пошло: ${misses.length}`,'niche-facts'));
    if(hits.length)box.append(node('h3','Выстрелило'),cards(hits.slice(0,8).map(video=>({...video,'Пометка':times(video['Раз к обычному'])}))));
    if(hits.length>8)box.append(folded('Ещё выстрелило: '+(hits.length-8),listOf(hits.slice(8),video=>times(video['Раз к обычному']))));
    if(data.shared.length){
      box.append(node('h3','Об одном и том же на разных каналах'));
      for(const group of data.shared)box.append(listOf(group,video=>video['Итог']));
    }
    if(misses.length)box.append(node('h3','Не пошло'),listOf(misses.slice(0,8),()=>'вдвое ниже обычного или хуже'));
    if(misses.length>8)box.append(folded('Ещё не пошло: '+(misses.length-8),listOf(misses.slice(8))));
    if(rest.length)box.append(folded('Остальные ролики: '+rest.length,listOf(rest,video=>video['Итог'])));
    box.append(node('p','Ролик сравнивается с обычным для своего канала, с поправкой на возраст. Первые три дня судить рано, если он ещё не выстрелил.','niche-micro-note'));
  }else if(data.quiet.length)box.append(node('p','За последние 7 дней у ваших каналов не было новых роликов.'));
  if(data.videos.length&&data.quiet.length)box.append(node('p','Без новых роликов: '+data.quiet.join(', '),'niche-facts'));
  if(data.unknown.length)box.append(node('p','Ещё нет данных за неделю: '+data.unknown.join(', ')+'. Нажмите «Обновить сейчас».','niche-facts'));
  if(similar.length){
    const list=node('ul',undefined,'week-list week-similar');
    for(const channel of similar){
      const item=node('li'),text=node('div'),target=youtube(channel['Ссылка на канал']);
      text.append(target?link(channel['Канал'],target.href,true):node('span',channel['Канал']),
        node('small',[channel['Почему'],typeof channel['Подписчики']==='number'&&number.format(channel['Подписчики'])+' подписчиков'].filter(Boolean).join(' · ')));
      const add=button('☆ Следить',()=>follow(channel['_id']));add.disabled=busy;add.setAttribute('aria-label','Следить: '+channel['Канал']);
      item.append(text,add);list.append(item);
    }
    box.append(node('h3','Похожие каналы из ваших поисков'),list);
  }
  return box;
}

// Lines about the life of a niche, its proven subjects and the comparison; nothing for the searches made before.
export function outlookParts(entry,cards){
  const parts=[],line=(title,text)=>{const item=node('p');item.append(node('b',title+': '),document.createTextNode(text));parts.push(item);};
  if(entry['Срок жизни'])line('Срок жизни',entry['Срок жизни']+(entry['_Почему срок']?'. '+entry['_Почему срок']:''));
  if(entry['_Темы']?.length){
    line('Проверенных тем',entry['Запас тем']+' при ролике в неделю');
    const list=node('ul');
    for(const theme of entry['_Темы'])list.append(node('li',`${theme.name} — до ${number.format(theme.views)} просмотров`));
    parts.push(folded('Показать темы, которые уже набирали',list));
  }
  const both=entry['_Сравнение'];
  if(both){
    const table=node('table',undefined,'week-compare'),head=table.createTHead().insertRow(),body=table.createTBody();
    for(const text of ['','С хитами','Без хитов']){const cell=node('th',text);cell.scope='col';head.append(cell);}
    for(const [key,value] of Object.entries(both.strong)){
      if(value===null&&both.weak[key]===null)continue;
      const row=body.insertRow(),name=node('th',key);name.scope='row';
      row.append(name,node('td',value??'—'),node('td',both.weak[key]??'—'));
    }
    const inside=[];
    if(both.points?.length){const list=node('ul');list.append(...both.points.map(text=>node('li',text)));inside.push(node('p','Что видит ИИ в названиях:'),list);}
    inside.push(table);
    const examples=cards(both.examples??[]);
    if(examples)inside.push(node('p','Ролики новичков, которые не пошли:'),examples);
    parts.push(folded('Чем удачные ролики отличаются от неудачных',...inside));
  }
  return parts;
}
