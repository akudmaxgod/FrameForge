// Preview of the built-in montage sounds and of the music level under narration.
// Same rules as montage_sounds.py: events(), Ducker.gain().
const ATTACK=220,RELEASE=480;

export function soundEvents(document,timeline,accents,graphics,catalogue){
  const design=document.sound_design,volume=design?.volume??.45;
  if(!design?.enabled||!volume)return [];
  const joins=new Map((document.transitions||[]).map(row=>[row.left+'|'+row.right,row])),result=[];
  const add=(sound,at,power)=>{if(sound&&catalogue[sound])result.push({sound,start_ms:at-catalogue[sound].peak_ms,gain:volume*power});};
  timeline.clips.slice(1).forEach((clip,index)=>{
    const row=joins.get(timeline.clips[index].edit_clip_id+'|'+clip.edit_clip_id);
    if(row&&clip.in_ms&&design.transitions!==false)add(row.sound,clip.start_ms+(['black','white'].includes(clip.in_kind)?0:clip.in_ms/2),1);
  });
  for(const row of accents)add(row.sound,row.start_ms,.5+row.strength/200);
  for(const row of graphics)add(row.sound,row.start_ms,.8);
  return result.sort((a,b)=>a.start_ms-b.start_ms);
}

export function duckingGain(spans,track,percent,time){
  const shift=(track.offset_ms||0)-track.trim_in_ms,begins=index=>Math.max(spans[index][0],track.trim_in_ms)+shift;
  let low=0,high=spans.length;
  while(low<high){const middle=(low+high)>>1;if(begins(middle)<=time)low=middle+1;else high=middle;}
  let level=0;
  const inside=index=>spans[index]&&spans[index][1]>track.trim_in_ms&&spans[index][0]<track.trim_out_ms;
  if(inside(low-1))level=1-Math.max(0,time-Math.min(spans[low-1][1],track.trim_out_ms)-shift)/RELEASE;
  if(inside(low))level=Math.max(level,1-(begins(low)-time)/ATTACK);
  return 1-percent/100*Math.min(1,(track.volume??1)*4)*Math.max(0,Math.min(1,level));
}

const bytes=text=>Uint8Array.from(atob(text),char=>char.charCodeAt(0)).buffer;
export class MontageSounds{
  // load() -> catalogue, speech(asset_id) -> {spans}
  constructor(load,speech,onError){this.load=load;this.speech=speech;this.onError=onError;this.events=[];this.playing=new Set();this.spans=new Map();}
  update(doc,timeline,accents,graphics){
    this.doc=doc;this.stop();
    const build=()=>{if(this.doc===doc)this.events=this.catalogue?soundEvents(doc,timeline,accents,graphics,this.catalogue):[];};
    build();
    if(doc.sound_design?.enabled&&!this.catalogue&&!this.loading){
      this.loading=this.load().then(value=>{this.catalogue=value;this.loading=null;this.refresh?.();},
        error=>{this.loading=null;this.onError(error);});
    }
    this.refresh=build;
    const voice=doc.audio_tracks.find(track=>track.role==='voice'&&track.enabled!==false);
    const music=doc.audio_tracks.some(track=>track.role==='music'&&track.enabled!==false);
    this.voice=doc.music_ducking&&music?voice:null;
    if(this.voice&&!this.spans.has(voice.asset_id)){
      const id=voice.asset_id;this.spans.set(id,null);
      this.speech(id).then(({spans})=>this.spans.set(id,spans),error=>{this.spans.delete(id);this.onError(error);});
    }
  }
  musicGain(time){
    const spans=this.voice&&this.spans.get(this.voice.asset_id);
    return spans?duckingGain(spans,this.voice,this.doc.music_ducking,time):1;
  }
  // Starts everything whose moment falls inside (from, to]; called on every tick of the shared clock.
  async tick(from,to,volume){
    const due=this.events.filter(row=>row.start_ms>from&&row.start_ms<=to||from<=0&&row.start_ms<=0);
    if(!due.length)return;
    try{
      this.context??=new AudioContext({sampleRate:48000});
      this.buffers??=new Map();
      for(const row of due){
        if(!this.buffers.has(row.sound))this.buffers.set(row.sound,this.context.decodeAudioData(bytes(this.catalogue[row.sound].wav)));
        const run=this.run,buffer=await this.buffers.get(row.sound);
        if(run!==this.run)return;
        const source=this.context.createBufferSource(),gain=this.context.createGain(),late=Math.max(0,to-row.start_ms)/1000;
        if(late>=buffer.duration)continue;
        source.buffer=buffer;gain.gain.value=row.gain*volume;
        source.connect(gain).connect(this.context.destination);
        this.playing.add(source);source.onended=()=>this.playing.delete(source);
        source.start(0,late);
      }
    }catch(error){this.events=[];this.onError(error);}
  }
  stop(){this.run=(this.run||0)+1;for(const source of this.playing){try{source.stop();}catch{}}this.playing.clear();}
  dispose(){this.stop();this.context?.close().catch(()=>{});this.context=null;}
}
