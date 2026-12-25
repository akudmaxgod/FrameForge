import {TRANSITION_KINDS,makeTransition} from './montage-motion.mjs?v=1';

const KINDS=TRANSITION_KINDS.map(([kind])=>kind);
export function applyAutomaticTransitions(doc,{kind='dissolve',kinds,every=3,duration_ms=300}={}){
 const chosen=kinds===undefined?[kind]:kinds;
 if(!Array.isArray(chosen)||!chosen.length||chosen.some(k=>!KINDS.includes(k))||
    new Set(chosen).size!==chosen.length||!Number.isInteger(every)||every<1||every>20||
    !Number.isFinite(duration_ms)||duration_ms<50||duration_ms>5000)throw Error('Отметьте хотя бы один вид перехода и проверьте частоту и длительность.');
 const clips=doc.clips.filter(c=>!c.excluded);
 const transitions=(doc.transitions||[]).filter(t=>!t.automatic);
 const manual=new Set(transitions.map(t=>`${t.left}|${t.right}`));
 let count=0;
 for(let i=0;i<clips.length-1;i++)if((i+1)%every===0&&!manual.has(`${clips[i].edit_clip_id}|${clips[i+1].edit_clip_id}`))
  transitions.push({...makeTransition(clips[i].edit_clip_id,clips[i+1].edit_clip_id,chosen[count++%chosen.length],duration_ms),automatic:true});
 doc.transitions=transitions;doc.auto_transitions={kind:chosen[0],kinds:[...chosen],every,duration_ms};return doc;
}


export function mountTransitionControls(host,{getDocument,onEdit,onPause,onError}){
  const node=(tag,text,cls)=>{
    const item=document.createElement(tag);
    if(text!==undefined)item.textContent=text;
    if(cls)item.className=cls;
    return item;
  };
  const form=node('form',undefined,'montage-transition-form');
  const types=node('fieldset',undefined,'montage-transition-types');
  types.append(node('legend','Виды переходов'));
  const checks=new Map();
  for(const [kind,title] of TRANSITION_KINDS){
    const label=node('label',undefined,'montage-transition-type');
    const check=node('input');check.type='checkbox';check.name='transition';check.value=kind;
    const sample=node('span',undefined,'montage-transition-swatch');sample.dataset.kind=kind;sample.setAttribute('aria-hidden','true');
    label.append(sample,node('span',title),check);types.append(label);checks.set(kind,check);
  }
  const settings=node('div',undefined,'montage-transition-settings');
  const number=(name,min,max,step)=>{
    const label=node('label',name);
    const input=node('input');Object.assign(input,{type:'number',min,max,step,required:true});
    label.append(input);settings.append(label);
    return input;
  };
  const every=number('Интервал, стыков',1,20,1);
  const duration=number('Длительность, с',.05,5,.05);
  // Works at once, for the joins that are already placed too; accents have their own sounds.
  const soundBox=node('label',undefined,'montage-dynamics-switch'),sound=node('input');
  sound.type='checkbox';soundBox.append(sound,node('span','Звуки на переходах'));
  sound.onchange=()=>onEdit(doc=>{
    doc.sound_design={enabled:false,volume:.45,...doc.sound_design};
    if(sound.checked){doc.sound_design.enabled=true;delete doc.sound_design.transitions;}
    else doc.sound_design.transitions=false;
  });
  const actions=node('div',undefined,'montage-tool-actions');
  const apply=node('button','Применить переходы','montage-action-primary');apply.type='submit';
  const remove=node('button','Убрать автопереходы');remove.type='button';
  const status=node('p',undefined,'montage-tool-note');status.setAttribute('role','status');
  actions.append(apply,remove);
  form.append(types,settings,soundBox,actions,status);
  host.append(node('h3','Переходы между сценами'),form);
  let signature;
  const selected=()=>[...checks].filter(([,check])=>check.checked).map(([kind])=>kind);
  function refresh(){
    const doc=getDocument();
    const count=doc.transitions.filter(item=>item.automatic).length;
    const hasJoins=doc.clips.filter(clip=>!clip.excluded).length>=2;
    apply.disabled=!hasJoins||!selected().length;
    remove.disabled=!count;
    sound.checked=Boolean(doc.sound_design?.enabled&&doc.sound_design.transitions!==false);
    status.textContent=hasJoins?(count?'Автопереходов на таймлайне: '+count+'.':'Отмеченные виды чередуются.'):
      'Добавьте хотя бы два клипа.';
  }
  function render(){
    const preset=getDocument().auto_transitions||{};
    const current=JSON.stringify(preset);
    if(signature!==current){
      signature=current;
      const kinds=preset.kinds||[preset.kind||'black'];
      for(const [kind,check] of checks)check.checked=kinds.includes(kind);
      every.value=preset.every??3;duration.value=(preset.duration_ms??500)/1000;
    }
    refresh();
  }
  types.onchange=refresh;
  form.onsubmit=event=>{
    event.preventDefault();
    if(apply.disabled)return;
    try{
      onPause();
      onEdit(doc=>applyAutomaticTransitions(doc,{kinds:selected(),every:every.valueAsNumber,duration_ms:Math.round(duration.valueAsNumber*1000)}));
    }catch(error){onError(error);}
  };
  remove.onclick=()=>{
    onPause();
    onEdit(doc=>{doc.transitions=doc.transitions.filter(item=>!item.automatic);});
  };
  render();
  return {render};
}

