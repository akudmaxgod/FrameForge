// Small pieces shared by the screens of the niche search.
export function node(tag,text,cls){
  const item=document.createElement(tag);
  if(text!==undefined)item.textContent=text;
  if(cls)item.className=cls;
  return item;
}

export function button(text,action,cls){
  const item=node('button',text,cls);
  item.type='button';
  item.addEventListener('click',action);
  return item;
}

export function field(title,input,hint){
  const label=node('label',undefined,input.type==='checkbox'?'niche-check':undefined);
  label.append(node('span',title),input);
  if(hint){label.title=hint;label.append(node('small',hint,'niche-hint'));}
  return label;
}

export function link(text,href,external=false){
  const a=node('a',text);
  a.href=href;
  if(external){a.target='_blank';a.rel='noopener noreferrer';}
  return a;
}

export function youtube(href){
  try{
    const url=new URL(href);
    if(url.origin!=='https://www.youtube.com')return null;
    const id=url.searchParams.get('v');
    if(url.pathname==='/watch'&&/^[A-Za-z0-9_-]{11}$/.test(id??''))return {href:url.origin+'/watch?v='+id,id};
    if(/^\/channel\/[A-Za-z0-9_-]+$/.test(url.pathname))return {href:url.origin+url.pathname};
  }catch{}
  return null;
}
