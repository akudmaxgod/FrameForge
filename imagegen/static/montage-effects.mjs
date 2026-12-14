import {EFFECT_SHADER} from './montage-effect-shader.mjs';

export const EFFECTS = [
  ['film','Старая плёнка'],
  ['film_frame','Рамка кинокадра'],
  ['crt','Старый телевизор'],
  ['vhs','VHS'],
  ['light','Блики и засветки'],
  ['sepia','Сепия'],
  ['monochrome','Чёрно-белое'],
  ['soviet_film','Советская плёнка'],
];
const LEGACY = {film:'old_film',light:'light_leaks'};

export function effectLevel(settings,key) {
  return settings?.[key] ?? settings?.[LEGACY[key]] ?? 0;
}

export function cutPulse(time, ...cuts) {
  return Math.max(0,...cuts.filter(cut=>cut>0).map(cut=>Math.max(0,1-Math.abs(time-cut)/165)**2));
}

const vertexShader = `#version 300 es
void main() {
  const vec2 points[3] = vec2[3](vec2(-1.,-1.),vec2(3.,-1.),vec2(-1.,3.));
  gl_Position = vec4(points[gl_VertexID],0.,1.);
}`;

const fragmentShader = `#version 300 es
precision highp float;
precision highp int;
uniform sampler2D source;
uniform int frame, width, height;
uniform float levels[8];
uniform float cut;
out vec4 outputColor;
#define SOURCE
#define PASS
#define V3 vec3
#define rgb vec3
#define absf abs
vec3 readPixel(int x, int y, int width, int height) {
  return texelFetch(source, clamp(ivec2(x,y), ivec2(0), ivec2(width-1,height-1)), 0).xyz;
}
${EFFECT_SHADER}
void main() {
  Effects fx = Effects(levels[0],levels[1],levels[2],levels[3],levels[4],levels[5],levels[6],levels[7],cut,frame,width,height);
  ivec2 p = ivec2(int(gl_FragCoord.x),height-1-int(gl_FragCoord.y));
  outputColor = vec4(clamp(montagePixel(p.x,p.y,fx),0.,1.),1.);
}`;

function compile(gl,type,source) {
  const shader=gl.createShader(type);
  gl.shaderSource(shader,source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader,gl.COMPILE_STATUS)) {
    throw new Error('Не удалось запустить эффекты WebGL: '+gl.getShaderInfoLog(shader));
  }
  return shader;
}

function setup(canvas) {
  const gl=canvas.getContext('webgl2',{alpha:false,antialias:false,preserveDrawingBuffer:true});
  if (!gl) throw new Error('Для предпросмотра эффектов требуется WebGL 2.');
  const program=gl.createProgram();
  for (const [type,code] of [[gl.VERTEX_SHADER,vertexShader],[gl.FRAGMENT_SHADER,fragmentShader]]) {
    const shader=compile(gl,type,code);
    gl.attachShader(program,shader);
    gl.deleteShader(shader);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program,gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  gl.disable(gl.DITHER);
  gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
  gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
  const uniforms=Object.fromEntries(['levels[0]','cut','frame','width','height'].map(name=>[name,gl.getUniformLocation(program,name)]));
  return {gl,uniforms,width:0,height:0};
}

const renderers=new WeakMap();
export function drawEffects(canvas, settings={}, index=0, source, cut=0) {
  const values=EFFECTS.map(([key])=>effectLevel(settings,key)/100);
  if (!source || !values.some(Boolean)) {
    canvas.style.visibility='hidden';
    return false;
  }
  let renderer=renderers.get(canvas);
  if (!renderer) {
    renderer=setup(canvas);
    renderers.set(canvas,renderer);
  }
  const {gl,uniforms}=renderer;
  const {width,height}=canvas;
  gl.viewport(0,0,width,height);
  if (renderer.width===width && renderer.height===height) {
    gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,source);
  } else {
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,source);
    renderer.width=width;
    renderer.height=height;
  }
  gl.uniform1fv(uniforms['levels[0]'],values);
  gl.uniform1f(uniforms.cut,cut);
  gl.uniform1i(uniforms.frame,index);
  gl.uniform1i(uniforms.width,width);
  gl.uniform1i(uniforms.height,height);
  gl.drawArrays(gl.TRIANGLES,0,3);
  canvas.style.visibility='visible';
  return true;
}

export function effectThumbnails(cards) {
  const picture=new Image();
  picture.src='/presets/realism.png';
  picture.decode().then(()=>{
    const source=document.createElement('canvas');
    source.width=256;
    source.height=144;
    const context=source.getContext('2d');
    const scale=Math.max(source.width/picture.width,source.height/picture.height);
    const w=picture.width*scale,h=picture.height*scale;
    context.drawImage(picture,(source.width-w)/2,(source.height-h)/2,w,h);
    const renderer=document.createElement('canvas');
    renderer.width=source.width;
    renderer.height=source.height;
    for (const [key,canvas] of cards) {
      drawEffects(renderer,{[key]:100},39,source,key==='light'?.38:0);
      canvas.getContext('2d').drawImage(renderer,0,0);
    }
  }).catch(()=>{/* Live preview reports WebGL errors when the effect is selected. */});
}
