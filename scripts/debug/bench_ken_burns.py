"""Time the stages of the 2.5D (Ken Burns) render on a synthetic image. Reads no project data.

Usage: .\\.venv\\Scripts\\python.exe scripts\\debug\\bench_ken_burns.py [seconds] [parallel]
"""
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import numpy as np
from PIL import Image

from imagegen import ken_burns
from imagegen.gpu_pixels import CudaImage, cuda, video_frame


def synthetic(size=(1344, 768)):
    rng = np.random.default_rng(1)
    base = rng.integers(0, 255, (size[1] // 8, size[0] // 8, 3), dtype=np.uint8)
    return Image.fromarray(base).resize(size, Image.Resampling.BICUBIC)


def stages(image, frames=96):
    cp = cuda()
    src = CudaImage(image)
    box = (20.0, 12.0, image.width - 20.0, image.height - 12.0)
    for _ in range(3):
        src.resize((1920, 1080), box)  # warm-up / kernel compile
    cp.cuda.Device().synchronize()
    t = time.perf_counter()
    pil = [src.resize((1920, 1080), box) for _ in range(frames)]
    resize = time.perf_counter() - t
    t = time.perf_counter()
    vf = [video_frame(p) for p in pil]
    convert = time.perf_counter() - t
    print(f"per frame: gpu resize+download {1000*resize/frames:.1f} ms, upload+yuv+download {1000*convert/frames:.1f} ms")


def full(image, seconds, label):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "x.mp4"
        t = time.perf_counter()
        info = ken_burns.render_ken_burns_video(image_bytes_or_path=_png(image), output_path=out,
                                                preset_name="slow_zoom_in", duration=seconds, fps=24,
                                                target_size=(1920, 1080))
        dt = time.perf_counter() - t
        print(f"{label}: {info['frames']} frames in {dt:.2f} s = {info['frames']/dt:.1f} fps")
        return dt


def _png(image):
    import io
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


if __name__ == "__main__":
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 6
    parallel = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    image = synthetic()
    stages(image)
    full(image, seconds, "single clip")
    results = []
    threads = [threading.Thread(target=lambda: results.append(full(image, seconds, "parallel clip"))) for _ in range(parallel)]
    t = time.perf_counter()
    [x.start() for x in threads]
    [x.join() for x in threads]
    print(f"{parallel} clips in parallel: total {time.perf_counter()-t:.2f} s")
