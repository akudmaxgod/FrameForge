"""Time the stages of the montage export on synthetic media. Reads no project data.

Usage: .\\.venv\\Scripts\\python.exe scripts\\debug\\bench_export.py [frames]
It mirrors the per-frame work of imagegen/export_worker.py: still with camera motion, a decoded
video clip, RGB->YUV conversion, NVENC encoding and the per-frame audio mix.
"""
import sys
import tempfile
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import av
import numpy as np
from PIL import Image

from imagegen.gpu_pixels import CudaImage, cuda, fit, video_frame, image_from_video
from imagegen.montage_media import StillReader

SIZE = (1280, 720)
PLAN = {'overscan': .06, 'scale_start': 1.0, 'scale_end': 1.12, 'pan_x_start': 0, 'pan_x_end': .05,
        'pan_y_start': 0, 'pan_y_end': 0}


def synthetic(size):
    rng = np.random.default_rng(1)
    base = rng.integers(0, 255, (size[1] // 8, size[0] // 8, 3), dtype=np.uint8)
    return Image.fromarray(base).resize(size, Image.Resampling.BICUBIC)


def timed(label, frames, function):
    cuda().cuda.Device().synchronize()
    start = time.perf_counter()
    result = function()
    cuda().cuda.Device().synchronize()
    seconds = time.perf_counter() - start
    print(f'{label:<46} {1000 * seconds / frames:7.2f} ms/frame  {frames / seconds:7.1f} fps')
    return result


def make_clip(path, frames=96, size=(1920, 1080)):
    base = synthetic(size)
    with av.open(str(path), 'w') as out:
        stream = out.add_stream('h264_nvenc', rate=24)
        stream.width, stream.height, stream.pix_fmt = size[0], size[1], 'yuv420p'
        for index in range(frames):
            frame = video_frame(base.rotate(index * .1))
            frame.pts, frame.time_base = index, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def encode(frames_list, preset='p4'):
    with tempfile.TemporaryDirectory() as tmp, av.open(str(Path(tmp) / 'e.mp4'), 'w', format='mp4') as out:
        stream = out.add_stream('h264_nvenc', rate=24)
        stream.width, stream.height, stream.pix_fmt = SIZE[0], SIZE[1], 'yuv420p'
        stream.options = {'preset': preset, 'cq': '20', 'rc': 'vbr'}
        for index, frame in enumerate(frames_list):
            frame.pts, frame.time_base = index, Fraction(1, 24)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)


def main(count):
    with tempfile.TemporaryDirectory() as tmp:
        still_path = Path(tmp) / 'still.png'
        synthetic((1344, 768)).save(still_path)
        clip_path = Path(tmp) / 'clip.mp4'
        make_clip(clip_path)
        clip = {'camera_motion': PLAN, 'base_duration_ms': count * 1000 / 24}
        reader = StillReader(still_path, clip)
        for _ in range(3):
            reader.image(0, SIZE, fill=True)

        print(f'--- {count} frames, {SIZE[0]}x{SIZE[1]} ---')
        images = timed('still+camera: GPU resize + download (PIL)', count,
                       lambda: [reader.image(index / 24, SIZE, fill=True) for index in range(count)])
        frames = timed('RGB(PIL) -> upload -> YUV -> download', count, lambda: [video_frame(image) for image in images])
        timed('NVENC encode p4 (frames prepared)', count, lambda: encode(frames, 'p4'))
        timed('NVENC encode p1 (frames prepared)', count, lambda: encode(frames, 'p1'))

        # A video clip as export_worker.VideoReader reads it.
        from imagegen.export_worker import VideoReader

        def video_pass():
            video = VideoReader(clip_path, 0)
            output = [video.image(min(index, 95) / 24, SIZE, fill=True) for index in range(min(count, 96))]
            video.close()
            return output

        shown = min(count, 96)
        timed('video clip: decode + GPU convert + fit (PIL)', shown, video_pass)

        # Per-frame audio mix as export_worker does it (silent source, one track).
        rate = 48000
        track = np.zeros((2, rate * 12), dtype=np.float32)

        def audio_pass():
            clock_base = np.arange(2000)
            total = 0.0
            for index in range(count):
                start = index * 2000
                clock = (start + clock_base) / rate * 1000
                mask = (clock >= 0) & (clock < 10_000)
                positions = np.flatnonzero(mask)
                lo, hi = int(positions[0]), int(positions[-1]) + 1
                gain = np.full(hi - lo, 1.0, dtype=np.float32)
                samples = np.zeros((2, 2000), dtype=np.float32)
                samples[:, lo:hi] += track[:, start:start + hi - lo] * gain
                np.clip(samples, -1, 1, out=samples)
                total += float(samples[0, 0])
            return total
        timed('audio mix per frame (numpy part only)', count, audio_pass)

        # Whole per-frame chain exactly as the export runs it: compose -> convert -> encode, serial.
        def serial():
            with av.open(str(Path(tmp) / 's.mp4'), 'w', format='mp4') as out:
                stream = out.add_stream('h264_nvenc', rate=24)
                stream.width, stream.height, stream.pix_fmt = SIZE[0], SIZE[1], 'yuv420p'
                stream.options = {'preset': 'p4', 'cq': '20', 'rc': 'vbr'}
                for index in range(count):
                    frame = video_frame(reader.image(index / 24, SIZE, fill=True))
                    frame.pts, frame.time_base = index, Fraction(1, 24)
                    for packet in stream.encode(frame):
                        out.mux(packet)
                for packet in stream.encode():
                    out.mux(packet)
        timed('SERIAL chain as in export (still clips)', count, serial)

        # What imagegen/export_worker.py does now: device-resident frames, fused RGB->YUV, overlapped writer.
        from imagegen import export_fast

        def new_chain(next_image, total):
            with av.open(str(Path(tmp) / 'n.mp4'), 'w', format='mp4') as out, export_fast.Sink(out) as sink:
                stream = out.add_stream('h264_nvenc', rate=24)
                stream.width, stream.height, stream.pix_fmt = SIZE[0], SIZE[1], 'yuv420p'
                stream.options = {'preset': 'p4', 'cq': '20', 'rc': 'vbr'}
                for index in range(total):
                    frame = export_fast.rgb_to_video_frame(next_image(index))
                    frame.pts, frame.time_base = index, Fraction(1, 24)
                    sink.put(stream, frame)
                sink.put(stream, None)

        timed('NOW still chain (device frames + writer thread)', count,
              lambda: new_chain(lambda i: export_fast.still_device(reader, i / 24, SIZE, True), count))

        def old_video_chain():
            video = VideoReader(clip_path, 0)
            with av.open(str(Path(tmp) / 'ov.mp4'), 'w', format='mp4') as out:
                stream = out.add_stream('h264_nvenc', rate=24)
                stream.width, stream.height, stream.pix_fmt = SIZE[0], SIZE[1], 'yuv420p'
                stream.options = {'preset': 'p4', 'cq': '20', 'rc': 'vbr'}
                for index in range(shown):
                    frame = video_frame(video.image(index / 24, SIZE, fill=True))
                    frame.pts, frame.time_base = index, Fraction(1, 24)
                    for packet in stream.encode(frame):
                        out.mux(packet)
                for packet in stream.encode():
                    out.mux(packet)
            video.close()

        def new_video_chain():
            video = VideoReader(clip_path, 0)
            new_chain(lambda i: video.device_image(i / 24, SIZE, True), shown)
            video.close()

        timed('BEFORE video chain (decode+convert+fit+encode)', shown, old_video_chain)
        timed('NOW video chain (device frames + writer thread)', shown, new_video_chain)

        # Candidate: fused crop+resize+YUV kernel (one download), encode overlapped with the next frames.
        import threading
        import queue
        source = CudaImage(synthetic((1344, 768)))
        from imagegen.montage_media import camera_box

        def fused():
            jobs = queue.Queue(maxsize=6)

            def worker():
                with av.open(str(Path(tmp) / 'f.mp4'), 'w', format='mp4') as out:
                    stream = out.add_stream('h264_nvenc', rate=24)
                    stream.width, stream.height, stream.pix_fmt = SIZE[0], SIZE[1], 'yuv420p'
                    stream.options = {'preset': 'p4', 'cq': '20', 'rc': 'vbr'}
                    index = 0
                    while (array := jobs.get()) is not None:
                        frame = av.VideoFrame.from_ndarray(array, format='yuv420p')
                        frame.pts, frame.time_base = index, Fraction(1, 24)
                        index += 1
                        for packet in stream.encode(frame):
                            out.mux(packet)
                    for packet in stream.encode():
                        out.mux(packet)
            thread = threading.Thread(target=worker)
            thread.start()
            for index in range(count):
                x, y, w, h = camera_box(1344, 768, PLAN, index / max(1, count - 1))
                jobs.put(source.resize_yuv420(SIZE, (x, y, x + w, y + h)))
            jobs.put(None)
            thread.join()
        timed('CANDIDATE fused YUV kernel + overlapped encode', count, fused)


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 240)
