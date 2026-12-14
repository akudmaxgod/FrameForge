"""CUDA montage effects and pixel-level parity checks against the CPU reference."""
from functools import lru_cache
import re

import numpy as np

from .montage_effects import apply_effects, shader_body, strengths

# The CUDA adapter supplies the vector/texture operations that are built into GLSL.
_CUDA_ADAPTER = r"""
#define SOURCE const unsigned char* src,
#define PASS src,
#define V3 float3
#define rgb make_float3
#define absf fabsf
typedef unsigned int uint;
inline __device__ float3 operator+(float3 a, float3 b) { return rgb(a.x+b.x, a.y+b.y, a.z+b.z); }
inline __device__ float3 operator-(float3 a, float3 b) { return rgb(a.x-b.x, a.y-b.y, a.z-b.z); }
inline __device__ float3 operator*(float3 a, float3 b) { return rgb(a.x*b.x, a.y*b.y, a.z*b.z); }
inline __device__ float3 operator*(float3 a, float b) { return rgb(a.x*b, a.y*b, a.z*b); }
inline __device__ V3 readPixel(SOURCE int x, int y, int width, int height) {
    const unsigned char* p = src + 3 * (min(height-1, max(0, y)) * width + min(width-1, max(0, x)));
    return rgb(p[0] / 255.f, p[1] / 255.f, p[2] / 255.f);
}
"""
_CUDA_ENTRY = r"""
extern "C" __global__ void montage_effects(
    const unsigned char* src, unsigned char* dst, int width, int height, int frame,
    float film, float filmFrame, float crt, float vhs, float light, float sepia, float mono, float soviet, float cut) {
    int x = blockIdx.x * blockDim.x + threadIdx.x;
    int y = blockIdx.y * blockDim.y + threadIdx.y;
    if (x >= width || y >= height) return;
    Effects settings = {film, filmFrame, crt, vhs, light, sepia, mono, soviet, cut, frame, width, height};
    float3 color = montagePixel(src, x, y, settings);
    unsigned char* out = dst + 3 * (y * width + x);
    out[0] = (unsigned char)floorf(sat(color.x) * 255.f + .5f);
    out[1] = (unsigned char)floorf(sat(color.y) * 255.f + .5f);
    out[2] = (unsigned char)floorf(sat(color.z) * 255.f + .5f);
}
"""


@lru_cache(maxsize=1)
def _kernel():
    from .gpu_pixels import cuda
    body = re.sub(r'^((?:float|V3|int|uint) \w+\()', r'inline __device__ \1', shader_body(), flags=re.M)
    # GLSL literals are single precision by default; CUDA needs explicit suffixes.
    body = re.sub(r'(?<![\w.])(?:[0-9]+\.[0-9]*|\.[0-9]+)(?![\w.])', r'\g<0>f', body)
    for method in ('sin', 'sqrt', 'floor'):
        body = body.replace(method + '(', method + 'f(')
    return cuda().RawKernel(_CUDA_ADAPTER + body + _CUDA_ENTRY, 'montage_effects', options=('--fmad=false',))


def apply_device(pixels, levels, index, cut, cp):
    """Keep the RGB source and the result on the GPU throughout the effect pass."""
    source = cp.ascontiguousarray(pixels)
    h, w = source.shape[:2]
    result = cp.empty_like(source)
    _kernel()(((w + 31) // 32, (h + 7) // 8), (32, 8),
              (source, result, np.int32(w), np.int32(h), np.int32(index), *map(np.float32, (*levels, cut))))
    return result


def parity_error(frame, settings, index, cut=0.):
    """Return maximum and mean RGB error on the same unencoded frame."""
    from .gpu_pixels import cuda
    cp = cuda()
    levels = strengths(settings)
    source = cp.asarray(np.asarray(frame.convert('RGB')))
    gpu = cp.asnumpy(apply_device(source, levels, index, cut, cp))
    cpu = np.asarray(apply_effects(frame, settings, index, cut))
    difference = np.abs(gpu.astype(np.int16) - cpu)
    return int(difference.max()), float(difference.mean())
