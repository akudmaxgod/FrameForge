import copy
from .gpu_pixels import video_frame as gpu_video_frame, image_from_video as gpu_video_image
from .gpu_pixels import blend as gpu_blend
"""Bounded-memory H.264/AAC exports using the application's FFmpeg libraries."""
import hashlib
import json
import math
import shutil
import threading
import time
from fractions import Fraction
from pathlib import Path
try:
    import av
    import numpy as np
except ImportError:
    av = None
from PIL import Image, ImageOps, ImageDraw, ImageFont
from .db import uid, now, dump
from .domain import DomainError
from .editing import normalize, number

RATE = 48000

def illustrative_label(image):
    """Identify generic footage without implying it depicts the actual site."""
    scale=image.width/1280
    try:
        font=ImageFont.truetype('arial.ttf',max(10,round(24*scale)))
    except OSError:
        font=ImageFont.truetype('DejaVuSans.ttf',max(10,round(24*scale)))
    draw=ImageDraw.Draw(image)
    draw.rectangle(tuple(round(v*scale) for v in (18,668,336,704)),fill='#16202b')
    draw.text((round(27*scale),round(672*scale)),'Иллюстративный план',font=font,fill='#edf4ff')
    return image


def opacity(c, time_ms):
    local = time_ms - c['start_ms']
    if c.get('in_kind') == 'dissolve' and c['in_ms'] and local < c['in_ms']:
        return max(0, local / c['in_ms'])
    if c.get('in_kind') == 'black' and c['in_ms'] and local < c['in_ms']/2:
        return max(0, local / (c['in_ms']/2))
    if c['out_kind'] == 'black' and c['out_ms'] and c['duration_ms']-local < c['out_ms']/2:
        return max(0, (c['duration_ms']-local)/(c['out_ms']/2))
    return 1


def audio_share(c, time_ms):
    """Sound of the clip itself: every join with both pictures on screen is a crossfade for the ear."""
    from .montage_motion import OVERLAPPING
    local = time_ms - c['start_ms']
    if c.get('in_kind') in OVERLAPPING and c['in_ms'] and local < c['in_ms']:
        return max(0, local / c['in_ms'])
    return opacity(c, time_ms)


def white_fade(c,time_ms):
    local=time_ms-c['start_ms']
    if c.get('in_kind')=='white' and c['in_ms'] and local<c['in_ms']/2:
        return max(0,min(1,1-local/(c['in_ms']/2)))
    if c.get('out_kind')=='white' and c['out_ms'] and c['duration_ms']-local<c['out_ms']/2:
        return max(0,min(1,1-(c['duration_ms']-local)/(c['out_ms']/2)))
    return 0


class VideoReader:
    def __init__(self, path, seconds):
        from av.codec.hwaccel import HWAccel
        from .components import cpu_render
        self.container = av.open(str(path)) if cpu_render.get() else av.open(
            str(path), hwaccel=HWAccel('cuda', allow_software_fallback=False))
        stream = self.container.streams.video[0]
        self.origin = float((stream.start_time or 0) * stream.time_base)
        self.container.seek(int((seconds+self.origin)/stream.time_base), stream=stream, backward=True)
        self.frames = iter(self.container.decode(stream))
        self.previous = None
        self.next = next(self.frames, None)

    def _frame(self, seconds):
        while self.next is not None and float(self.next.time or 0)-self.origin <= seconds+1e-6:
            self.previous, self.next = self.next, next(self.frames, None)
        frame = self.previous or self.next
        if frame is None:
            raise ValueError('Не удалось декодировать видеоклип.')
        return frame

    def device_image(self, seconds, size, fill=False):
        """Same picture as image(), as an RGB device array: no PIL objects and no PCIe round trips."""
        from .export_fast import decoded_to_device, fit_device
        source = decoded_to_device(self._frame(seconds))
        return source if (source.shape[1], source.shape[0]) == tuple(size) else fit_device(source, size, fill)

    def image(self, seconds, size, fill=False):
        frame = self._frame(seconds)
        source = gpu_video_image(frame)
        if source.size == size:
            return source
        from .gpu_pixels import fit
        return fit(source,size,fill)

    def close(self):
        self.container.close()


class AudioReader:
    def __init__(self, path, seconds):
        self.container = av.open(str(path))
        streams = self.container.streams.audio
        self.segment = None
        self.frames = iter(())
        if streams:
            stream = streams[0]
            origin = float((stream.start_time or 0)*stream.time_base)
            self.container.seek(int((seconds+origin)/stream.time_base),stream=stream,backward=True)
            self.frames = self.segments(stream, origin)
            self.segment = next(self.frames, None)

    def segments(self, stream, origin):
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=RATE)
        cursor = 0
        for frame in self.container.decode(stream):
            for converted in resampler.resample(frame):
                start = round((float(converted.time)-origin)*RATE) if converted.time is not None else cursor
                array = converted.to_ndarray()
                cursor = start + array.shape[1]
                yield start, array
        for converted in resampler.resample(None):
            yield cursor, converted.to_ndarray()
            cursor += converted.samples

    def read(self, seconds, count):
        start = round(seconds*RATE)
        result = np.zeros((2,count),dtype=np.float32)
        while self.segment is not None:
            pos, array = self.segment
            end = pos+array.shape[1]
            if pos >= start+count:
                break
            lo, hi = max(pos,start), min(end,start+count)
            if hi > lo:
                result[:,lo-start:hi-start] = array[:,lo-pos:hi-pos]
            if end <= start+count:
                self.segment = next(self.frames,None)
            else:
                break
        return result

    def close(self):
        self.container.close()


def paint_insert_card(canvas, reader, size, seconds, alpha):
    from .gpu_pixels import cuda
    from .montage_layers import card_geometry

    if alpha <= 0:
        return canvas
    x,y,w,h,pad = card_geometry(size, reader.source.size, reader.clip.get('card_position'), reader.clip.get('card_scale', 1))
    plate = getattr(reader,'insert_plate',None)
    if plate is None:
        plate = Image.new('RGB', (w + 2 * pad,h + 2 * pad), '#1b222c')
        plate.paste(reader.image(seconds,(w,h),fill=True),(pad,pad))
        if not reader.clip.get('camera_motion'):
            reader.insert_plate = plate
    from .components import cpu_render
    if not cpu_render.get():
        cp = cuda()
    if not cpu_render.get() and isinstance(canvas,cp.ndarray):
        result = canvas.copy()
        region = result[y:y+plate.height,x:x+plate.width]
        pixels = cp.asarray(np.asarray(plate))
        region[:] = pixels if alpha >= 1 else gpu_blend(region,pixels,alpha)
        return result
    result = canvas.copy()
    if alpha < 1:
        plate = Image.blend(result.crop((x,y,x+plate.width,y+plate.height)),plate,alpha)
    result.paste(plate,(x,y))
    return result


def render(service, document, output, progress, cancelled, size=(1280,720)):
    from .components import cpu_render, installed_profile
    from pathlib import Path
    token = cpu_render.set(installed_profile(Path(__file__).resolve().parents[1])['export'] == 'cpu')
    try:
        return _render(service, document, output, progress, cancelled, size)
    finally:
        cpu_render.reset(token)


def _render(service, document, output, progress, cancelled, size):
    from .components import cpu_render
    on_cpu = cpu_render.get()
    from .gpu_pixels import effects as apply_effects
    from .montage_pacing import freeze_scale
    from .gpu_pixels import cuda
    from .montage_effects import cut_pulse, normalize_effects
    from .montage_layers import card_alpha
    from .montage_motion import OVERLAPPING, apply_motion, camera, held_time, join, ramped, resolve_accents
    from .montage_sounds import Ducker, SoundMixer, events, voice_spans
    timeline = normalize(document)
    effects = {key: value for key, value in normalize_effects(document.get('visual_effects') or {}).items() if value}
    device = cuda() if effects and not on_cpu else None
    title_overlay = None
    if document.get('titles') or any(c.get('documentary_title') for c in timeline['clips']):
        from .montage_titles import TitleOverlay
        title_overlay = TitleOverlay(document.get('titles',[]), timeline, size)
    accents = resolve_accents(document.get('accents'), timeline)
    graphics = None
    if document.get('infographics'):
        from .montage_infographics import GraphicOverlay
        graphics = GraphicOverlay(document['infographics'], timeline, size,
                                  lambda asset: service.root / service.asset(asset)['path'])
    captions = None
    if document.get('captions'):
        from .montage_captions import CaptionOverlay
        captions = CaptionOverlay(document, timeline, size, title_overlay)
    cues = events(document, timeline, accents, graphics.items if graphics else ())
    duration = timeline['duration_ms']
    frames = math.ceil(duration*24/1000)
    videos, audios = {}, {}
    use_audio = document.get('source_audio') or any(a.get('enabled',True) for a in document['audio_tracks']) or bool(cues)
    paths = {}
    def path(aid):
        if aid not in paths:
            paths[aid] = service.root/service.asset(aid)['path']
        return paths[aid]
    mixer = SoundMixer(cues)
    ducker = None
    speech = next((a for a in timeline['audio_tracks'] if a['role'] == 'voice' and a.get('enabled', True)), None)
    if (document.get('music_ducking') and speech
            and any(a['role'] == 'music' and a.get('enabled', True) for a in timeline['audio_tracks'])):
        ducker = Ducker(voice_spans(path(speech['asset_id'])), speech, document['music_ducking'])
    try:
        from .export_fast import Fast, Sink
        fast = Fast()
        # The writer thread encodes and muxes in queue order while the GPU prepares the next frame;
        # it is closed (or aborted on error/cancel) before the container, because it is entered after it.
        with av.open(str(output),'w',format='mp4',options={'movflags':'+faststart'}) as out, Sink(out) as sink:
            video = out.add_stream('libx264' if on_cpu else 'h264_nvenc',rate=24)
            video.width,video.height=size
            video.pix_fmt='yuv420p'
            video.options=({'preset':'veryfast','crf':'20'} if on_cpu else {'preset':'p4','cq':'20','rc':'vbr'})
            audio = out.add_stream('aac',rate=RATE) if use_audio else None
            if audio:
                audio.layout='stereo'
                audio.bit_rate=192000
            black = Image.new('RGB', size, 'black')
            white = Image.new('RGB', size, 'white')
            clips = timeline['clips']
            overlays = [clip for clip in timeline['overlays'] if clip.get('enabled',True)]
            audio_clips = [clip for clip in (*clips,*overlays)
                           if clip.get('media_type')!='image' and not clip.get('muted',True)]
            active = []
            active_overlays = []
            next_clip = next_overlay = 0
            for index in range(frames):
                if cancelled():
                    raise InterruptedError('Экспорт отменён.')
                time_ms=index*1000/24
                active = [c for c in active if time_ms < c['end_ms']]
                while next_clip < len(clips) and clips[next_clip]['start_ms'] <= time_ms:
                    clip = clips[next_clip]
                    if time_ms < clip['end_ms']:
                        active.append(clip)
                    next_clip += 1
                active_overlays = [clip for clip in active_overlays if time_ms < clip['end_ms']]
                while next_overlay < len(overlays) and overlays[next_overlay]['start_ms'] <= time_ms:
                    clip = overlays[next_overlay]
                    if time_ms < clip['end_ms']:
                        active_overlays.append(clip)
                    next_overlay += 1
                visible = active + active_overlays[-1:]
                active_ids={c['edit_clip_id'] for c in visible}
                for cid in list(videos):
                    if cid not in active_ids:
                        videos.pop(cid).close()
                canvas = black
                for c in visible:
                    cid=c['edit_clip_id']
                    clip_ms=held_time(accents,c,time_ms)
                    seconds=((time_ms-c['start_ms']) if c.get('science_atlas') else c['trim_in_ms']+ramped(c,clip_ms-c['start_ms'])*c.get('playback_rate',1))/1000
                    if cid not in videos:
                        if c.get('media_type')=='image':
                            if c.get('overlay_mode') == 'card':
                                from .montage_media import StillReader
                                videos[cid]=StillReader(path(c['source_image_asset_id']),c)
                            elif c.get('science_atlas'):
                                from .science_atlas_render import ScienceReader
                                atlas=copy.deepcopy(c['science_atlas'])
                                atlas.setdefault('illustration_motion',{'kind':'push_in','strength':.07})['duration_seconds']=c.get('base_duration_ms',c['duration_ms'])/1000
                                videos[cid]=ScienceReader(atlas,path)
                            elif c.get('foreground_effect'):
                                from .montage_foreground import ForegroundReader
                                videos[cid] = ForegroundReader(path(c['source_image_asset_id']), c, path)
                            else:
                                from .montage_media import StillReader
                                videos[cid] = StillReader(path(c['source_image_asset_id']), c)
                        else:videos[cid]=VideoReader(path(c['source_video_asset_id']),seconds)
                    if c.get('media_type')!='image':seconds=min(seconds,max(c['trim_in_ms']/1000,c['trim_out_ms']/1000-.001))
                    reader=videos[cid]
                    if c.get('overlay_mode') == 'card':
                        canvas=paint_insert_card(canvas,reader,size,seconds,card_alpha(c,time_ms))
                        continue
                    scale=freeze_scale(c,time_ms)
                    if scale>1:
                        from .gpu_pixels import CudaImage
                        if not hasattr(reader,'montage_freeze'):
                            reader.montage_freeze=CudaImage(reader.image(seconds,size,fill=c.get('framing')=='fill'))
                        w,h=size
                        x=(w-w/scale)/2;y=(h-h/scale)/2
                        image=reader.montage_freeze.resize(size,(x,y,w-x,h-y))
                    elif getattr(reader,'slide',False):
                        image=reader.gpu_image(seconds,size)
                    else:
                        fill=c.get('framing')=='fill'
                        image=fast.image(reader,seconds,size,fill)
                        if image is None:
                            image=reader.image(seconds,size,fill=fill)
                    fade=white_fade(c,time_ms)
                    if fade:image=gpu_blend(image,white,fade)
                    if c.get('illustrative'):
                        from .gpu_pixels import cuda
                        if not on_cpu and isinstance(image,cuda().ndarray):image=Image.fromarray(cuda().asnumpy(image))
                        image=illustrative_label(image.copy())
                    moving = join(c, time_ms)
                    alpha = opacity(c, time_ms)
                    if moving and canvas is not black:
                        canvas = apply_motion(canvas, image, kind=moving[0], progress=moving[1], index=index)
                    elif alpha >= 1:
                        canvas = image
                    elif alpha > 0:
                        canvas = gpu_blend(canvas, image, alpha)
                if active and accents:
                    zoom, move_x, move_y, flash = camera(accents, time_ms)
                    if zoom != 1 or move_x or move_y or flash:
                        canvas = apply_motion(canvas, zoom=zoom, move_x=move_x, move_y=move_y, flash=flash)
                if active and effects:
                    cuts = [clip['start_ms'] for clip in active]
                    if next_clip < len(clips):
                        cuts.append(clips[next_clip]['start_ms'])
                    if device is not None and not isinstance(canvas, device.ndarray):
                        canvas = device.asarray(np.asarray(canvas))
                    canvas = apply_effects(canvas, effects, index, cut_pulse(time_ms, *cuts))
                if graphics:
                    canvas = graphics.paint(canvas, time_ms)
                if title_overlay:
                    canvas = title_overlay.paint(canvas, time_ms)
                if captions:
                    canvas = captions.paint(canvas, time_ms)
                frame=fast.frame(canvas,gpu_video_frame)
                frame.pts=index
                frame.time_base=Fraction(1,24)
                sink.put(video,frame)
                if audio:
                    sample_start=index*2000
                    count=2000
                    samples=np.zeros((2,count),dtype=np.float32)
                    clock=(sample_start+np.arange(count))/RATE*1000
                    sources=[]
                    for a in timeline['audio_tracks']:
                        if a.get('enabled',True):
                            sources.append((a['role'],a['asset_id'],a['offset_ms'],a['trim_in_ms'],a['trim_out_ms']-a['trim_in_ms'],a.get('volume',1),a.get('fade_in_ms',0),a.get('fade_out_ms',0),None))
                    if document.get('source_audio'):
                        for c in audio_clips:
                            if c['start_ms']<clock[-1]+1 and c['end_ms']>clock[0]:
                                sources.append(('clip:'+c['edit_clip_id'],c['source_video_asset_id'],c['start_ms'],c['trim_in_ms'],min(c['duration_ms'],(c['trim_out_ms']-c['trim_in_ms'])/c.get('playback_rate',1)),c.get('volume',1),0,0,c))
                    audio_ids=set()
                    for key,aid,start,trim,length,volume,fade_in,fade_out,clip in sources:
                        mask=(clock>=start)&(clock<start+length)
                        positions=np.flatnonzero(mask)
                        if not len(positions):
                            continue
                        audio_ids.add(key)
                        lo,hi=int(positions[0]),int(positions[-1])+1
                        seconds=(trim+clock[lo]-start)/1000
                        if key not in audios:
                            audios[key]=AudioReader(path(aid),seconds)
                        local=clock[lo:hi]-start
                        gain=np.full(hi-lo,volume,dtype=np.float32)
                        if fade_in:
                            gain*=np.minimum(1,local/fade_in)
                        if fade_out:
                            gain*=np.minimum(1,(length-local)/fade_out)
                        if clip:
                            gain*=np.array([audio_share(clip,t) for t in clock[lo:hi]],dtype=np.float32)
                            if clip['out_kind'] in OVERLAPPING and clip['out_ms']:
                                gain*=np.minimum(1,(clip['end_ms']-clock[lo:hi])/clip['out_ms'])
                        if ducker and key == 'music':
                            gain*=np.linspace(ducker.gain(clock[lo]),ducker.gain(clock[hi-1]),hi-lo,dtype=np.float32)
                        samples[:,lo:hi]+=audios[key].read(seconds,hi-lo)*gain
                    for key in list(audios):
                        if key not in audio_ids:
                            audios.pop(key).close()
                    mixer.add(samples,sample_start)
                    np.clip(samples,-1,1,out=samples)
                    af=av.AudioFrame.from_ndarray(samples,format='fltp',layout='stereo')
                    af.sample_rate=RATE
                    af.pts=sample_start
                    af.time_base=Fraction(1,RATE)
                    sink.put(audio,af)
                if index%12==0:
                    progress(index/frames*95,'Сборка видео и звука')
            for stream in (video,audio):
                if stream:
                    sink.put(stream,None)
        progress(98,'Проверка файла')
        with av.open(str(output)) as check:
            if not check.streams.video or (use_audio and not check.streams.audio):
                raise ValueError('В итоговом файле отсутствует дорожка.')
            if check.streams.video[0].codec_context.name!='h264' or (use_audio and check.streams.audio[0].codec_context.name!='aac'):
                raise ValueError('Некорректный кодек результата.')
        return frames/24
    finally:
        for reader in [*videos.values(),*audios.values()]:
            reader.close()


class ExportWorker:
    def __init__(self, service):
        self.service,self.db=service,service.db
        # Called once at application startup, never per HTTP request.
        with self.db.transaction() as conn:
            conn.execute("UPDATE edit_exports SET status='interrupted', stage='Прервано перезапуском', updated_at=? WHERE status IN ('queued','running')",(now(),))
        self.lock=threading.Lock()
        self.slot=threading.Semaphore(1)

    def get(self, project_id, job_id):
        row=self.db.one('SELECT * FROM edit_exports WHERE id=? AND project_id=?',(job_id,project_id))
        if not row:
            raise DomainError('Экспорт не найден.',404)
        settings=json.loads(row.pop('snapshot')).get('export_settings',{'width':1280,'height':720})
        dimensions=self.db.one('SELECT width,height FROM assets WHERE id=?',(row['asset_id'],)) if row['asset_id'] else None
        row['width'],row['height']=(dimensions or settings)['width'],(dimensions or settings)['height']
        row['url']=f"/api/assets/{row['asset_id']}?download=1" if row['asset_id'] else None
        return row

    def start(self, project_id, data):
        edit=self.service.editing.get(project_id)
        if data.get('expected_revision')!=edit['revision']:
            raise DomainError('Сначала сохраните текущую версию монтажа.',409)
        doc=self.service.editing.validate(project_id,edit['document'])
        if not normalize(doc)['clips']:
            raise DomainError('Добавьте готовые клипы в монтаж.')
        video_end = normalize(doc)['duration_ms']
        voice_end = max((a.get('offset_ms', 0)+a['trim_out_ms']-a['trim_in_ms'] for a in doc['audio_tracks']
                         if a['role'] == 'voice' and a.get('enabled', True)), default=0)
        if voice_end-video_end > 1000/24:
            raise DomainError('Видеоряд заканчивается раньше озвучки. Дополните сцены или исправьте монтаж перед экспортом.', 409)
        for c in doc['clips']:
            state=edit['sources'][c['edit_clip_id']]
            if not c.get('excluded') and (state['missing'] or state['stale']):
                scene=self.db.one('SELECT position FROM scenes WHERE id=?',(c['scene_id'],))
                raise DomainError(f"Обновите источник сцены {(scene or {}).get('position','?')}: медиа отсутствует или устарело.",409)
        # A disk that fills up in the middle also stops the database from saving.
        needed = 1024**3 + video_end * 3000
        if shutil.disk_usage(self.service.root).free < needed:
            raise DomainError(f'На диске мало места для экспорта. Освободите хотя бы {needed / 1024**3:.0f} ГБ и повторите.', 507)
        # Capability check does not install anything on export.
        try:
            from .components import installed_profile
            profile = installed_profile(Path(__file__).resolve().parents[1])
            av.Codec('libx264' if profile['export'] == 'cpu' else 'h264_nvenc', 'w')
            av.Codec('aac','w')
        except Exception as error:
            raise DomainError('Установите зависимости FrameForge (PyAV с FFmpeg H.264/AAC).',503) from error
        with self.lock, self.db.transaction() as conn:
            states="('queued','running','completed')" if data.get('request_key') else "('queued','running')"
            row=conn.execute(f"SELECT id FROM edit_exports WHERE project_id=? AND edit_revision=? AND status IN {states} ORDER BY created_at DESC LIMIT 1",(project_id,edit['revision'])).fetchone()
            if row:
                job=row['id']
            else:
                job=uid()
                conn.execute('INSERT INTO edit_exports(id,project_id,edit_revision,snapshot,status,stage,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(job,project_id,edit['revision'],dump(doc),'queued','В очереди',now(),now()))
        if not row:
            threading.Thread(target=self.run,args=(job,),daemon=True).start()
        return self.get(project_id,job)

    def cancel(self, project_id, job_id):
        self.get(project_id,job_id)
        with self.db.transaction() as conn:
            conn.execute("UPDATE edit_exports SET cancel_requested=1,stage=CASE WHEN status='queued' THEN 'Отменено' ELSE 'Отмена…' END,status=CASE WHEN status='queued' THEN 'cancelled' ELSE status END,updated_at=? WHERE id=? AND status IN ('queued','running')",(now(),job_id))
        return self.get(project_id,job_id)

    def run(self, job_id):
        row=self.db.one('SELECT * FROM edit_exports WHERE id=?',(job_id,))
        directory=self.service.root/'assets'/row['project_id']
        directory.mkdir(parents=True,exist_ok=True)
        temporary=directory/(job_id+'.partial.mp4')
        final=directory/(job_id+'.mp4')
        next_cancel_check = 0.0
        cancel_requested = False
        def cancelled(force=False):
            nonlocal next_cancel_check, cancel_requested
            if cancel_requested:
                return True
            current_time = time.monotonic()
            if force or current_time >= next_cancel_check:
                cancel_requested = bool(self.db.one(
                    'SELECT cancel_requested FROM edit_exports WHERE id=?', (job_id,))['cancel_requested'])
                next_cancel_check = current_time + 0.2
            return cancel_requested
        def progress(percent,stage):
            with self.db.transaction() as conn:
                conn.execute('UPDATE edit_exports SET progress=?,stage=?,updated_at=? WHERE id=?',(percent,stage,now(),job_id))
        try:
            with self.slot:
                if cancelled(force=True):
                    raise InterruptedError()
                with self.db.transaction() as conn:
                    conn.execute("UPDATE edit_exports SET status='running' WHERE id=?",(job_id,))
                document=json.loads(row['snapshot'])
                settings=document['export_settings']
                size=(settings['width'],settings['height'])
                render(self.service,document,temporary,progress,cancelled,size=size)
                if cancelled(force=True):
                    raise InterruptedError()
                digest=hashlib.sha256()
                with temporary.open('rb') as source:
                    for chunk in iter(lambda:source.read(1024*1024),b''):
                        digest.update(chunk)
                aid,gid=uid(),uid()
                with self.db.transaction() as conn:
                    if conn.execute('SELECT cancel_requested FROM edit_exports WHERE id=?',(job_id,)).fetchone()[0]:
                        raise InterruptedError()
                    temporary.replace(final)
                    conn.execute("INSERT INTO generations(id,project_id,purpose,state,snapshot,seed,asset_id,created_at) VALUES(?,?,'edit_export','succeeded',?,0,?,?)",(gid,row['project_id'],row['snapshot'],aid,now()))
                    conn.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',(aid,row['project_id'],gid,str(final.relative_to(self.service.root)),digest.hexdigest(),size[0],size[1],final.stat().st_size))
                    conn.execute("UPDATE edit_exports SET status='completed',progress=100,stage='Готово',asset_id=?,updated_at=? WHERE id=?",(aid,now(),job_id))
        except Exception as error:
            temporary.unlink(missing_ok=True)
            final.unlink(missing_ok=True)
            with self.db.transaction() as conn:
                conn.execute('UPDATE edit_exports SET status=?,error=?,stage=?,updated_at=? WHERE id=?',('cancelled' if isinstance(error,InterruptedError) else 'failed',str(error),'Отменено' if isinstance(error,InterruptedError) else 'Ошибка',now(),job_id))
