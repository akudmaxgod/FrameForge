"""Device-resident frames and an overlapped writer for the montage export.

The export keeps its frames on the GPU between the reader and the encoder, converts RGB to yuv420p in one kernel
(the old path used about fifteen full-frame float32 passes and three PCIe round trips) and lets the encoder run
while the GPU prepares the next frame. Any failure falls back to the previous per-frame path.
"""
import logging
import os
import queue
import threading
from functools import lru_cache

import numpy as np
from PIL import Image

from .gpu_pixels import cuda, crop_rgb_kernel

log = logging.getLogger(__name__)
ENABLED = os.environ.get('FRAMEFORGE_EXPORT_SLOW') != '1'
QUEUE_DEPTH = 6


@lru_cache(maxsize=1)
def _rgb_to_yuv420_kernel():
    """One thread per 2x2 block. Same BT.601 limited-range coefficients and operation order as gpu_pixels.video_frame."""
    return cuda().RawKernel(r"""
    extern "C" __global__ void rgb_yuv420(const unsigned char* src,unsigned char* dst,int w,int h){
      int cw=w/2,ch=h/2;int i=blockDim.x*blockIdx.x+threadIdx.x;if(i>=cw*ch)return;
      int cx=i%cw,cy=i/cw;float uu[4],vv[4];
      for(int j=0;j<2;j++)for(int k=0;k<2;k++){
        int x=2*cx+k,y=2*cy+j;const unsigned char* p=src+(y*w+x)*3;
        float r=p[0],g=p[1],b=p[2];
        float yy=rintf(.256788f*r+.504129f*g+.097906f*b+16.f);
        dst[y*w+x]=(unsigned char)fminf(235.f,fmaxf(16.f,yy));
        uu[j*2+k]=-.148223f*r-.290993f*g+.439216f*b+128.f;
        vv[j*2+k]=.439216f*r-.367788f*g-.071427f*b+128.f;}
      /* Column-pair order (top+bottom, then left+right): the order CuPy's mean uses, so the result is bit-identical. */
      float us=(uu[0]+uu[2])+(uu[1]+uu[3]),vs=(vv[0]+vv[2])+(vv[1]+vv[3]);
      dst[w*h+cy*cw+cx]=(unsigned char)fminf(240.f,fmaxf(16.f,rintf(us/4.f)));
      dst[w*h+cw*ch+cy*cw+cx]=(unsigned char)fminf(240.f,fmaxf(16.f,rintf(vs/4.f)));
    }""", 'rgb_yuv420', options=('--fmad=false',))


@lru_cache(maxsize=1)
def _yuv_to_rgb_kernel():
    """Decoded yuv420p / nv12 -> RGB, the arithmetic of gpu_pixels.image_from_video, without leaving the GPU."""
    return cuda().RawKernel(r"""
    extern "C" __global__ void yuv_rgb(const unsigned char* src,unsigned char* dst,int w,int h,int nv12){
      int i=blockDim.x*blockIdx.x+threadIdx.x;if(i>=w*h)return;
      int x=i%w,y=i/w,cx=x/2,cy=y/2,cw=w/2;
      float u,v;
      if(nv12){const unsigned char* c=src+w*h+cy*w+2*cx;u=c[0];v=c[1];}
      else{u=src[w*h+cy*cw+cx];v=src[w*h+cw*(h/2)+cy*cw+cx];}
      u-=128.f;v-=128.f;
      float yy=1.164384f*((float)src[i]-16.f);
      float r=yy+1.596027f*v,g=yy-.391762f*u-.812968f*v,b=yy+2.017232f*u;
      dst[i*3]=(unsigned char)fminf(255.f,fmaxf(0.f,rintf(r)));
      dst[i*3+1]=(unsigned char)fminf(255.f,fmaxf(0.f,rintf(g)));
      dst[i*3+2]=(unsigned char)fminf(255.f,fmaxf(0.f,rintf(b)));
    }""", 'yuv_rgb', options=('--fmad=false',))


def rgb_to_video_frame(canvas, download=None):
    """RGB (device array or PIL image) -> av.VideoFrame in yuv420p."""
    import av
    cp = cuda()
    array = canvas if isinstance(canvas, cp.ndarray) else cp.asarray(np.asarray(canvas.convert('RGB')))
    h, w = array.shape[:2]
    if h % 2 or w % 2:
        raise ValueError('GPU H.264 требует чётные размеры кадра.')
    array = cp.ascontiguousarray(array)
    out = cp.empty(h * 3 // 2 * w, dtype=cp.uint8)
    blocks = (w // 2) * (h // 2)
    _rgb_to_yuv420_kernel()(((blocks + 255) // 256,), (256,), (array, out, np.int32(w), np.int32(h)))
    packed = out.reshape(h * 3 // 2, w)
    pixels = download(packed) if download is not None else cp.asnumpy(packed)
    return av.VideoFrame.from_ndarray(pixels, format='yuv420p')


def decoded_to_device(frame):
    """A decoded yuv420p / nv12 frame -> RGB uint8 device array (h, w, 3)."""
    cp = cuda()
    name = frame.format.name
    if name not in ('yuv420p', 'nv12'):
        raise RuntimeError(f'GPU-конвертация формата {name} пока не поддерживается; CPU-конвертация отключена.')
    h, w = frame.height, frame.width
    raw = cp.asarray(np.ascontiguousarray(frame.to_ndarray()).ravel())
    out = cp.empty((h, w, 3), dtype=cp.uint8)
    _yuv_to_rgb_kernel()((((w * h) + 255) // 256,), (256,), (raw, out, np.int32(w), np.int32(h), np.int32(name == 'nv12')))
    return out


def resize_device(source, size, box=None):
    """Bicubic RGB crop+resize, using one thread per pixel and no host transfers."""
    cp = cuda()
    sh, sw = source.shape[:2]
    w, h = size
    x, y, bw, bh = (0, 0, sw, sh) if box is None else (box[0], box[1], box[2] - box[0], box[3] - box[1])
    if (sw, sh) == (w, h) and (x, y, bw, bh) == (0, 0, w, h):
        return source
    out = cp.empty((h, w, 3), dtype=cp.uint8)
    crop_rgb_kernel()(((w + 31) // 32, (h + 7) // 8), (32, 8),
                      (source, out, np.int32(sw), np.int32(sh), np.int32(w), np.int32(h),
                       np.float32(x), np.float32(y), np.float32(bw), np.float32(bh)))
    return out


def letterbox(image, size):
    """Centre a smaller device image on black, as montage_media.StillReader does for non-16:9 photos."""
    cp = cuda()
    out = cp.zeros((size[1], size[0], 3), dtype=cp.uint8)
    x, y = (size[0] - image.shape[1]) // 2, (size[1] - image.shape[0]) // 2
    out[y:y + image.shape[0], x:x + image.shape[1]] = image
    return out


def fit_device(source, size, fill=False):
    """gpu_pixels.fit for a device array."""
    h, w = source.shape[:2]
    ratio = size[0] / size[1]
    if fill:
        cw, ch = (h * ratio, h) if w / h > ratio else (w, w / ratio)
        return resize_device(source, size, ((w - cw) / 2, (h - ch) / 2, (w + cw) / 2, (h + ch) / 2))
    scale = min(size[0] / w, size[1] / h)
    out_size = (max(1, round(w * scale)), max(1, round(h * scale)))
    result = resize_device(source, out_size)
    return result if out_size == size else letterbox(result, size)


def still_device(reader, seconds, size, fill):
    """montage_media.StillReader.image for a plain photo, kept on the device."""
    from .montage_media import camera_box
    cp = cuda()
    source = getattr(reader, '_device_source', None)
    if source is None:
        source = reader._device_source = cp.asarray(np.asarray(reader.source))
    sh, sw = source.shape[:2]
    plan = reader.clip.get('camera_motion')
    if plan:
        total_ms = reader.clip.get('camera_motion_total_ms') or reader.clip['base_duration_ms']
        duration = (total_ms - reader.clip.get('hold_last_ms', 0)) / 1000
        phase = seconds / max(1 / 24, duration - 1 / 24)
        x, y, w, h = camera_box(sw, sh, plan, phase)
        if fill:
            ratio = size[0] / size[1]
            if w / h > ratio:
                next_w = h * ratio
                x += (w - next_w) / 2
                w = next_w
            else:
                next_h = w / ratio
                y += (h - next_h) / 2
                h = next_h
            output_size = size
        else:
            scale = min(size[0] / sw, size[1] / sh)
            output_size = (max(1, round(sw * scale)), max(1, round(sh * scale)))
        moving = resize_device(source, output_size, (x, y, min(sw, x + w), min(sh, y + h)))
        return moving if output_size == size else letterbox(moving, size)
    key = (size, fill)
    cached = getattr(reader, '_device_static', None)
    if cached is None or cached[0] != key:
        image = fit_device(source, size, fill)
        if image.shape[1] != size[0] or image.shape[0] != size[1]:
            image = letterbox(image, size)
        reader._device_static = cached = (key, image)
    return cached[1]


class Fast:
    """Per-export switchboard. The first failure turns the fast path off for the rest of this export."""

    def __init__(self):
        from .components import cpu_render
        self.enabled = ENABLED and not cpu_render.get()
        self.reason = ''
        self._pinned_yuv = None
        self._pin_available = True

    def _off(self, error):
        if self.enabled:
            log.warning('Export fast path disabled: %s: %s', type(error).__name__, str(error)[:200])
        self.enabled = False
        self.reason = type(error).__name__

    def image(self, reader, seconds, size, fill):
        """Device image for a plain photo or decoded video, else None (the caller uses reader.image)."""
        if not self.enabled:
            return None
        try:
            kind = type(reader).__name__
            if kind == 'StillReader':
                return still_device(reader, seconds, size, fill)
            if kind == 'VideoReader':
                return reader.device_image(seconds, size, fill)
        except Exception as error:
            self._off(error)
        return None

    def _download_yuv(self, packed):
        # A per-export pinned buffer avoids an extra staging copy during the GPU download.
        # PyAV then copies it into its own frame before the background writer can receive it.
        if not self._pin_available:
            return packed.get()
        if self._pinned_yuv is None or self._pinned_yuv.shape != packed.shape:
            cp = cuda()
            try:
                memory = cp.cuda.alloc_pinned_memory(packed.nbytes)
            except (MemoryError, cp.cuda.runtime.CUDARuntimeError):
                self._pin_available = False
                self._pinned_yuv = None
                return packed.get()
            self._pinned_yuv = np.ndarray(packed.shape, dtype=np.uint8, buffer=memory)
        packed.get(out=self._pinned_yuv)
        return self._pinned_yuv

    def frame(self, canvas, fallback):
        if self.enabled:
            try:
                return rgb_to_video_frame(canvas, self._download_yuv)
            except Exception as error:
                self._off(error)
        return fallback(canvas)


class Sink:
    """Encode and mux on one background thread, in exactly the order frames were queued."""

    def __init__(self, out, depth=QUEUE_DEPTH):
        self.out = out
        self.queue = queue.Queue(depth)
        self.error = None
        self.cancel = False
        self.thread = threading.Thread(target=self._run, name='export-writer', daemon=True)
        self.thread.start()

    def _run(self):
        while True:
            item = self.queue.get()
            if item is None:
                return
            stream, frame = item
            if self.error is not None or self.cancel:
                continue
            try:
                for packet in stream.encode(frame):
                    self.out.mux(packet)
            except BaseException as error:  # reported to the producer; keep draining so it never blocks
                self.error = error

    def __enter__(self):
        return self

    def __exit__(self, kind, value, trace):
        if kind is None:
            self.close()
        else:
            self.abort()
        return False

    def put(self, stream, frame):
        if self.error is not None:
            raise self.error
        self.queue.put((stream, frame))

    def close(self):
        self.queue.put(None)
        self.thread.join()
        if self.error is not None:
            raise self.error

    def abort(self):
        self.cancel = True
        self.queue.put(None)
        self.thread.join()
