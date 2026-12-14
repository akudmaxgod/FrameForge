const clamp=(value,min=0,max=1)=>Math.min(max,Math.max(min,value));

export function mountCardPosition(stage,onChange){
  function control(label,title,className){
    const button=document.createElement('button');
    button.type='button';
    button.className=className;
    button.setAttribute('aria-label',label);
    button.title=title;
    button.hidden=true;
    return button;
  }

  const handle=control('Переместить фотоплашку','Перетащите фотоплашку','montage-card-position');
  const corner=control('Изменить размер фотоплашки','Потяните за угол, чтобы изменить размер','montage-card-resize');
  stage.append(handle,corner);
  let card,drag,playing=false,restoreFocus;

  function frame(){
    const {canvas}=card;
    const scale=Math.min(canvas.clientWidth/canvas.width,canvas.clientHeight/canvas.height);
    return {scale,left:canvas.offsetLeft+(canvas.clientWidth-canvas.width*scale)/2,
      top:canvas.offsetTop+(canvas.clientHeight-canvas.height*scale)/2};
  }

  function resizeDirection(){
    const {canvas,geometry:{x,y,w,h}}=card;
    return {x:x+w/2>=canvas.width/2?-1:1,y:y+h/2>=canvas.height/2?-1:1};
  }

  function update(){
    handle.hidden=corner.hidden=!card||playing;
    if(handle.hidden)return;
    const {scale,left,top}=frame(),{x,y,w,h}=card.geometry;
    Object.assign(handle.style,{left:`${left+x*scale}px`,top:`${top+y*scale}px`,
      width:`${w*scale}px`,height:`${h*scale}px`});
    const direction=drag?.direction||resizeDirection();
    corner.style.left=`${left+(x+(direction.x>0?w:0))*scale+(direction.x>0?-9:9)}px`;
    corner.style.top=`${top+(y+(direction.y>0?h:0))*scale+(direction.y>0?-9:9)}px`;
    corner.style.cursor=direction.x===direction.y?'nwse-resize':'nesw-resize';
    if(restoreFocus){
      restoreFocus.focus({preventScroll:true});
      restoreFocus=null;
    }
  }

  function position(x,y,w=card.geometry.w,h=card.geometry.h){
    const {canvas}=card;
    return {x:clamp(x/Math.max(1,canvas.width-w)),y:clamp(y/Math.max(1,canvas.height-h))};
  }

  function resizeCard(scale,geometry,direction){
    const next=card.geometryFor(undefined,scale);
    const width=next.w+2*next.pad,height=next.h+2*next.pad;
    const x=geometry.x+(direction.x<0?geometry.w-width:0);
    const y=geometry.y+(direction.y<0?geometry.h-height:0);
    return {card_scale:scale,card_position:position(x,y,width,height)};
  }

  function repaint(){
    card.geometry=card.paint(card.clip.card_position,card.clip.card_scale);
  }

  for(const control of [handle,corner]){
    const scaling=control===corner;
    control.onpointerdown=event=>{
      if(!card||playing||drag||event.button!==0)return;
      event.preventDefault();
      control.focus({preventScroll:true});
      control.setPointerCapture(event.pointerId);
      drag={id:event.pointerId,clientX:event.clientX,clientY:event.clientY,geometry:card.geometry,
        direction:scaling?resizeDirection():null,initialScale:card.clip.card_scale??1};
    };
    control.onpointermove=event=>{
      if(!drag||drag.id!==event.pointerId||!card)return;
      const dx=event.clientX-drag.clientX,dy=event.clientY-drag.clientY;
      if(!drag.changes&&Math.hypot(dx,dy)<3)return;
      const {scale}=frame(),{geometry,direction,initialScale}=drag;
      if(scaling){
        const progress=(direction.x*dx*geometry.w+direction.y*dy*geometry.h)
          /(scale*(geometry.w**2+geometry.h**2));
        drag.changes=resizeCard(clamp(initialScale*(1+progress),.5,2),geometry,direction);
      }else{
        drag.changes={card_position:position(geometry.x+dx/scale,geometry.y+dy/scale)};
      }
      card.geometry=card.paint(drag.changes.card_position,drag.changes.card_scale??card.clip.card_scale);
      update();
    };
    control.onpointerup=event=>{
      if(!drag||drag.id!==event.pointerId)return;
      const {changes}=drag;
      drag=null;
      if(card&&changes)onChange(card.clip,changes);
    };
    control.onlostpointercapture=()=>{
      if(!drag)return;
      drag=null;
      if(card){repaint();update();}
    };
    control.onkeydown=event=>{
      if(drag&&event.key==='Escape'){
        event.preventDefault();
        control.releasePointerCapture(drag.id);
        return;
      }
      if(!card||playing||drag)return;
      const vectors={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]};
      const vector=vectors[event.key],field=scaling?'card_scale':'card_position';
      if(!vector&&(event.key!=='Home'||card.clip[field]===undefined))return;
      event.preventDefault();
      restoreFocus=control;
      if(!vector){onChange(card.clip,{[field]:null});return;}
      const {geometry}=card;
      if(scaling){
        const scale=clamp((card.clip.card_scale??1)+(vector[0]-vector[1])*(event.shiftKey ? .1 : .025),.5,2);
        onChange(card.clip,resizeCard(scale,geometry,resizeDirection()));
      }else{
        const step=event.shiftKey?40:10;
        onChange(card.clip,{card_position:position(geometry.x+step*vector[0],geometry.y+step*vector[1])});
      }
    };
  }

  const resize=new ResizeObserver(update);
  resize.observe(stage);
  return {
    show(clip,canvas,geometry,paint,geometryFor){
      if(drag)return;
      card={clip,canvas,geometry,paint,geometryFor};
      update();
    },
    clear(){card=drag=null;update();},
    setPlaying(value){
      playing=value;
      if(playing&&card&&drag){repaint();drag=null;}
      update();
    },
    dispose(){resize.disconnect();handle.remove();corner.remove();}
  };
}
