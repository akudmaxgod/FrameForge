// Индикатор работы на кнопке «Проекты» и окно с прогрессом при наведении.
const MARKS={done:'✓',part:'◐',todo:'○'};
const node=(tag,text,cls)=>{const item=document.createElement(tag);if(cls)item.className=cls;if(text!==undefined)item.textContent=text;return item;};

export function activityState(view){
  const projects=view?.projects||[];
  return {busy:projects.filter(item=>item.busy).length,attention:projects.filter(item=>item.attention).length};
}

export function mountActivity(button,{load=async()=>{const response=await fetch('/api/activity');if(!response.ok)throw Object.assign(Error('HTTP '+response.status),{status:response.status});return response.json();},interval=3000}={}){
  const panel=node('div',undefined,'activity-panel');panel.hidden=true;panel.id='activity-panel';panel.dataset.testid='activity-panel';
  panel.setAttribute('role','region');panel.setAttribute('aria-label','Прогресс проектов');
  const badge=node('i',undefined,'activity-badge');badge.setAttribute('aria-hidden','true');
  button.append(badge);button.removeAttribute('title');button.setAttribute('aria-describedby',panel.id);
  document.body.append(panel);
  let view=null,failed='',hideTimer=null,loading=false,pressed=false;

  function draw(){
    const {busy,attention}=activityState(view);
    button.classList.toggle('is-busy',!failed&&busy>0);
    button.classList.toggle('needs-attention',!failed&&!busy&&attention>0);
    button.setAttribute('aria-label',busy?`Проекты, в работе: ${busy}`:attention?`Проекты, требуют внимания: ${attention}`:'Проекты');
    // A redraw between press and release would swallow the click.
    if(panel.hidden||pressed)return;
    const focused=document.activeElement?.closest?.('.activity-project')?.dataset.project;
    const content=[node('strong',failed?'Прогресс сейчас неизвестен':busy?`В работе: ${busy}`:'Сейчас ничего не генерируется','activity-heading')];
    if(failed)content.push(node('p',failed,'activity-empty'));
    else for(const project of view?.projects||[]){
      const card=node('section',undefined,'activity-project'+(project.busy?' is-busy':''));
      const title=node('button',project.title+(project.current?' · открыт':''),'activity-title');title.type='button';title.title='Открыть проект';
      card.dataset.project=project.id;card.append(title);
      card.addEventListener('click',()=>{hide();window.dispatchEvent(new CustomEvent('mirage-open-project',{detail:project.id}));});
      for(const task of project.tasks){
        const row=node('div',undefined,'activity-task '+task.state);
        row.append(node('span',task.label),node('span',[task.detail,task.percent===null?'':task.percent+'%'].filter(Boolean).join(' · ')));
        card.append(row);
        if(task.state==='work'||task.percent!==null){
          const bar=node('progress');bar.max=100;
          // Без value полоса показывает «идёт, доля неизвестна».
          if(task.percent!==null)bar.value=task.percent;
          card.append(bar);
        }
      }
      const stages=node('ul',undefined,'activity-stages');
      for(const stage of project.stages)stages.append(node('li',`${MARKS[stage.state]} ${stage.label}${stage.note?' '+stage.note:''}`,stage.state));
      card.append(stages);content.push(card);
    }
    panel.replaceChildren(...content);
    if(focused)[...panel.children].find(item=>item.dataset.project===focused)?.querySelector('button').focus();
    place();
  }

  function place(){
    const anchor=button.getBoundingClientRect();
    const narrow=window.innerWidth<900;
    const left=narrow?Math.max(8,window.innerWidth-panel.offsetWidth-8):anchor.right+10;
    const top=narrow?anchor.bottom+8:Math.max(8,Math.min(anchor.bottom,window.innerHeight-8)-panel.offsetHeight);
    panel.style.left=left+'px';panel.style.top=top+'px';
  }

  async function refresh(){
    if(loading||document.hidden)return;
    loading=true;
    try{view=await load();failed='';}
    // The page is served from disk and may be newer than the running server.
    catch(error){failed=error.status===404?'Мираж обновился, но ещё не перезапущен. Перезапустите его, чтобы видеть прогресс. На генерацию это не влияет.':'Нет связи с сервером.';}
    finally{loading=false;}
    draw();
  }
  const show=()=>{clearTimeout(hideTimer);if(panel.hidden){panel.hidden=false;draw();void refresh();}};
  const hide=()=>{clearTimeout(hideTimer);panel.hidden=true;};
  const leave=()=>{clearTimeout(hideTimer);hideTimer=setTimeout(hide,250);};
  for(const target of [button,panel]){target.addEventListener('mouseenter',show);target.addEventListener('mouseleave',leave);}
  button.addEventListener('focus',()=>{if(button.matches(':focus-visible'))show();});
  button.addEventListener('blur',leave);
  panel.addEventListener('focusin',()=>clearTimeout(hideTimer));panel.addEventListener('focusout',leave);
  panel.addEventListener('pointerdown',()=>{pressed=true;});
  for(const name of ['pointerup','pointercancel'])window.addEventListener(name,()=>{pressed=false;});
  button.addEventListener('click',hide);
  document.addEventListener('keydown',event=>{if(event.key==='Escape')hide();});
  document.addEventListener('visibilitychange',()=>void refresh());
  setInterval(refresh,interval);
  void refresh();
  return {refresh,show,hide};
}

const projectsButton=globalThis.document?.querySelector('#projects-button');
if(projectsButton)mountActivity(projectsButton);
