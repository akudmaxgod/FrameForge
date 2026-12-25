import {MOTION_SHADER} from './montage-motion-shader.mjs';

// Same clocks as montage_motion.py; tests/montage_dynamics.test.mjs keeps them equal.
export const JOINS={zoom:1,whip:2,slide:3,burn:4,glitch:5,wipe:6};
export const TRANSITION_KINDS=[
  ['dissolve','Плавное смешивание'],['black','Через чёрный'],['white','Через белый'],
  ['zoom','Пролёт сквозь кадр'],['whip','Смаз вбок'],['slide','Сдвиг'],
  ['burn','Засветка плёнки'],['wipe','Раскрытие по маске'],['glitch','Цифровой сбой'],
];
export const JOIN_SOUND={zoom:'whoosh',whip:'sweep',slide:'sweep',burn:'burn',wipe:'whoosh',glitch:'glitch'};
export const ACCENT_KINDS=[
  ['punch','Быстрый наезд'],['pull','Быстрый отъезд'],['shake','Тряска'],['flash','Вспышка'],['freeze','Стоп-кадр'],
];
export const ACCENT_SOUND={punch:'hit',pull:'whoosh',shake:'hit',flash:'hit',freeze:'shutter'};
export const SOUND_KINDS=[
  ['','Без звука'],['whoosh','Вжух'],['sweep','Быстрый вжух'],['hit','Удар'],['pop','Щелчок'],['shutter','Затвор камеры'],
  ['glitch','Цифровой сбой'],['burn','Шорох плёнки'],['rise','Нарастание'],['count','Бег счётчика'],
];
export const MAX_ACCENTS=400;
const LENGTH={punch:900,pull:900,shake:460,flash:360,freeze:900},FREEZE_HOLD=450;
export const overlapping=kind=>kind==='dissolve'||kind in JOINS;

const clamp=v=>Math.max(0,Math.min(1,v));
const smooth=v=>{v=clamp(v);return v*v*(3-2*v);};

// A new join with the sound that belongs to it; the sound plays only when montage sounds are on.
export function makeTransition(left,right,kind,duration_ms){
  return {left,right,kind,duration_ms,...(JOIN_SOUND[kind]?{sound:JOIN_SOUND[kind]}:{})};
}

export function resolveAccents(rows,timeline){
  const clips=new Map(timeline.clips.map(clip=>[clip.edit_clip_id,clip]));
  return (rows||[]).flatMap(row=>{
    const clip=clips.get(row.clip_id);
    if(!clip)return [];
    const start_ms=clip.start_ms+row.offset_ms;
    const limit=clip.base_end_ms??clip.start_ms+clip.base_duration_ms;
    return start_ms<limit-1000/24?[{...row,start_ms,end_ms:start_ms+LENGTH[row.kind]}]:[];
  }).sort((a,b)=>a.start_ms-b.start_ms);
}

export function camera(accents,time){
  const pose={zoom:1,moveX:0,moveY:0,flash:0};
  for(const row of accents){
    const t=time-row.start_ms,length=row.end_ms-row.start_ms;
    if(t<0||t>=length)continue;
    const power=row.strength/100,left=1-t/length;
    if(row.kind==='punch'){
      const enter=clamp(t/130);
      pose.zoom*=1+.16*power*(1-(1-enter)**2)*(1-smooth((t-480)/420));
    }else if(row.kind==='pull')pose.zoom*=1+.16*power*left*left;
    else if(row.kind==='shake'){
      const reach=.016*power*left*left;
      pose.zoom*=1+2.2*reach;
      pose.moveX+=reach*Math.sin(2*Math.PI*t/97);
      pose.moveY+=.8*reach*Math.sin(2*Math.PI*t/71+1.3);
    }else if(row.kind==='flash')pose.flash=Math.max(pose.flash,.8*power*left*left);
    else{
      pose.zoom*=1+.05*power*smooth(t/90)*(1-smooth((t-600)/300));
      pose.flash=Math.max(pose.flash,.45*power*clamp(1-t/200)**2);
    }
  }
  return pose;
}
export const moving=pose=>pose.zoom!==1||pose.moveX!==0||pose.moveY!==0||pose.flash!==0;

// The picture stands still for FREEZE_HOLD, then catches up at double speed. rate: 0, 2 or 1.
export function heldTime(accents,clip,time){
  if(clip.science_atlas||!(clip.media_type==='image'||(clip.muted??true)))return {time,rate:1};
  for(const row of accents){
    const t=time-row.start_ms;
    if(row.kind==='freeze'&&row.clip_id===clip.edit_clip_id&&t>=0&&t<2*FREEZE_HOLD)
      return t<FREEZE_HOLD?{time:time-t,rate:0}:{time:time-(2*FREEZE_HOLD-t),rate:2};
  }
  return {time,rate:1};
}

export function joinAt(clip,time){
  const kind=JOINS[clip.in_kind],local=time-clip.start_ms;
  return kind&&clip.in_ms&&local<clip.in_ms?{kind,progress:clamp(local/clip.in_ms)}:null;
}

const vertexShader=`#version 300 es
void main() {
  const vec2 points[3] = vec2[3](vec2(-1.,-1.),vec2(3.,-1.),vec2(-1.,3.));
  gl_Position = vec4(points[gl_VertexID],0.,1.);
}`;
const fragmentShader=`#version 300 es
precision highp float;
precision highp int;
uniform sampler2D first, second;
uniform float progress, zoom, moveX, moveY, flash;
uniform int kind, frame, width, height;
out vec4 outputColor;
#define SOURCE
#define PASS
#define V3 vec3
#define rgb vec3
#define absf abs
vec3 readLayer(int layer, int x, int y, int width, int height) {
  ivec2 at = clamp(ivec2(x,y), ivec2(0), ivec2(width-1,height-1));
  return layer == 0 ? texelFetch(first, at, 0).xyz : texelFetch(second, at, 0).xyz;
}
${MOTION_SHADER}
void main() {
  Motion m = Motion(progress,zoom,moveX,moveY,flash,kind,frame,width,height);
  vec3 color = motionPixel(int(gl_FragCoord.x),height-1-int(gl_FragCoord.y),m);
  outputColor = vec4(clamp(color,0.,1.),1.);
}`;

export class MotionRenderer{
  constructor(){this.canvas=document.createElement('canvas');}
  setup(){
    const gl=this.canvas.getContext('webgl2',{alpha:false,antialias:false,preserveDrawingBuffer:true});
    if(!gl)throw Error('Для переходов с движением в предпросмотре требуется WebGL 2.');
    const program=gl.createProgram();
    for(const [type,code] of [[gl.VERTEX_SHADER,vertexShader],[gl.FRAGMENT_SHADER,fragmentShader]]){
      const shader=gl.createShader(type);
      gl.shaderSource(shader,code);gl.compileShader(shader);
      if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error('Не удалось запустить переходы WebGL: '+gl.getShaderInfoLog(shader));
      gl.attachShader(program,shader);gl.deleteShader(shader);
    }
    gl.linkProgram(program);
    if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);gl.disable(gl.DITHER);
    this.at=Object.fromEntries(['first','second','progress','zoom','moveX','moveY','flash','kind','frame','width','height']
      .map(name=>[name,gl.getUniformLocation(program,name)]));
    this.textures=[0,1].map(unit=>{
      const texture=gl.createTexture();
      gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(gl.TEXTURE_2D,texture);
      for(const name of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,name,gl.NEAREST);
      return texture;
    });
    gl.uniform1i(this.at.first,0);gl.uniform1i(this.at.second,1);
    this.gl=gl;
  }
  // Returns a canvas with the finished frame. Both sources must already have the frame size.
  draw(first,second,{kind=0,progress=0,zoom=1,moveX=0,moveY=0,flash=0,index=0}={}){
    const {width,height}=first;
    if(this.canvas.width!==width)this.canvas.width=width;
    if(this.canvas.height!==height)this.canvas.height=height;
    if(!this.gl)this.setup();
    const {gl,at}=this;
    gl.viewport(0,0,width,height);
    for(const [unit,source] of [[0,first],[1,second]]){
      if(!source)continue;
      gl.activeTexture(gl.TEXTURE0+unit);
      gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
    }
    for(const [name,value] of Object.entries({progress,zoom,moveX,moveY,flash}))gl.uniform1f(at[name],value);
    for(const [name,value] of Object.entries({kind,frame:index,width,height}))gl.uniform1i(at[name],value);
    gl.drawArrays(gl.TRIANGLES,0,3);
    return this.canvas;
  }
}
