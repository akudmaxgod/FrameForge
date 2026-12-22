import {mirageIcon} from './mirage-ui-icons.mjs?v=1';

export function mountModeShell(rail, stories, outlet, api, modes) {
  const menu=rail.querySelector('select'), toggle=rail.querySelector('[data-rail-toggle]');
  const navigation=rail.querySelector('nav'), root=rail.parentElement;
  const key='mirage-mode-rail-collapsed';
  let folded=false,active=null,instance=null,revision=0;
  const loaded=new Map(), buttons=new Map();
  try{folded=localStorage.getItem(key)==='true';}catch{}
  function resize(){root.classList.toggle('rail-collapsed',folded);toggle.setAttribute('aria-expanded',String(!folded));}
  toggle.onclick=()=>{folded=!folded;try{localStorage.setItem(key,String(folded));}catch{}resize();};
  for(const [id,mode] of Object.entries(modes)){
    const button=document.createElement('button'),label=document.createElement('span');
    button.type='button';label.textContent=mode.title;button.title=mode.title;
    button.dataset.modeTarget=id;button.setAttribute('aria-label',mode.title);
    button.append(mirageIcon(mode.icon),label);
    button.onclick=()=>void show(id);
    navigation.append(button);buttons.set(id,button);
    menu.add(new Option(mode.title,id));
  }
  menu.onchange=()=>void show(menu.value);
  function read(){return new URL(location.href).searchParams.get('mode')||'stories';}
  async function show(id,update=true){
    if(!Object.hasOwn(modes,id))id='stories';
    if(update){
      const url=new URL(location.href);
      if(id==='stories')url.searchParams.delete('mode');else url.searchParams.set('mode',id);
      if(url.href!==location.href)history.pushState(null,'',url);
    }
    if(active===id)return;
    const ticket=++revision;
    instance?.dispose?.();instance=null;
    active=id;root.dataset.workspaceMode=id;outlet.dataset.mode=id;stories.hidden=id!=='stories';outlet.hidden=id==='stories';
    menu.value=id;
    for(const [name,button] of buttons){
      if(name===id)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
    }
    outlet.replaceChildren();
    const load=modes[id].load;
    if(!load)return;
    outlet.textContent='Открываю экран…';
    try{
      if(!loaded.has(id))loaded.set(id,load().catch(error=>{loaded.delete(id);throw error;}));
      const {mount}=await loaded.get(id);
      if(ticket!==revision)return;
      outlet.replaceChildren();
      const mounted=await mount(outlet,api);
      if(ticket===revision)instance=mounted;else mounted?.dispose?.();
    }catch{
      if(ticket!==revision)return;
      const retry=document.createElement('button');retry.textContent='Повторить';
      retry.onclick=()=>{active=null;void show(id,false);};
      outlet.replaceChildren(document.createTextNode('Не удалось открыть экран. '),retry);
    }
  }
  window.addEventListener('popstate',()=>void show(read(),false));
  resize();void show(read(),false);
}
