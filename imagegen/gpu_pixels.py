"""CUDA pixel operations. Heavy image transforms never fall back to CPU."""
import os
from pathlib import Path
from functools import lru_cache
import numpy as np
from PIL import Image

from .gpu_runtime import prepare_dlls

@lru_cache(maxsize=1)
def cuda():
    prepare_dlls()
    os.environ.setdefault('CUPY_CACHE_DIR',str(Path(__file__).resolve().parents[1]/'data/cuda-cache'))
    import cupy as cp
    if cp.cuda.runtime.getDeviceCount()<1:raise RuntimeError('CUDA GPU недоступна. CPU-рендер отключён.')
    return cp

_CUBIC_WEIGHT = r"""
    __device__ float cubic(float x){x=fabsf(x);if(x<=1)return (1.5f*x-2.5f)*x*x+1;
      if(x<2)return ((-.5f*x+2.5f)*x-4)*x+2;return 0;}
"""


@lru_cache(maxsize=1)
def crop_kernel():
    return cuda().RawKernel(_CUBIC_WEIGHT + r"""
    extern "C" __global__ void crop(const unsigned char* src,unsigned char* dst,
      int sw,int sh,int dw,int dh,int channels,float x0,float y0,float bw,float bh){
      int i=blockDim.x*blockIdx.x+threadIdx.x;if(i>=dw*dh*channels)return;
      int c=i%channels,p=i/channels,x=p%dw,y=p/dw;
      float sx=x0+(x+.5f)*bw/dw-.5f,sy=y0+(y+.5f)*bh/dh-.5f;
      int ix=(int)floorf(sx),iy=(int)floorf(sy);float value=0,weight=0;
      for(int j=-1;j<=2;j++)for(int k=-1;k<=2;k++){
        float w=cubic(sx-ix-k)*cubic(sy-iy-j);int px=max(0,min(sw-1,ix+k)),py=max(0,min(sh-1,iy+j));
        value+=w*src[(py*sw+px)*channels+c];weight+=w;
      }
      dst[i]=(unsigned char)min(255.f,max(0.f,roundf(value/weight)));
    }""",'crop')

@lru_cache(maxsize=1)
def crop_rgb_kernel():
    """Same bicubic samples and rounding as crop, sharing weights across the three channels."""
    return cuda().RawKernel(_CUBIC_WEIGHT + r"""
    extern "C" __global__ void crop_rgb(const unsigned char* src, unsigned char* dst,
        int sw, int sh, int dw, int dh, float x0, float y0, float bw, float bh) {
      int x=blockIdx.x*blockDim.x+threadIdx.x;
      int y=blockIdx.y*blockDim.y+threadIdx.y;
      if (x>=dw || y>=dh) return;
      float sx=x0+(x+.5f)*bw/dw-.5f, sy=y0+(y+.5f)*bh/dh-.5f;
      int ix=(int)floorf(sx), iy=(int)floorf(sy);
      float weights[4];
      int columns[4];
      #pragma unroll
      for (int k=-1; k<=2; k++) {
        weights[k+1]=cubic(sx-ix-k);
        columns[k+1]=3*max(0,min(sw-1,ix+k));
      }
      float r=0.f,g=0.f,b=0.f,weight=0.f;
      #pragma unroll
      for (int j=-1; j<=2; j++) {
        float wy=cubic(sy-iy-j);
        const unsigned char* row=src+3*sw*max(0,min(sh-1,iy+j));
        #pragma unroll
        for (int k=0; k<4; k++) {
          float w=weights[k]*wy;
          const unsigned char* pixel=row+columns[k];
          r+=w*pixel[0]; g+=w*pixel[1]; b+=w*pixel[2]; weight+=w;
        }
      }
      unsigned char* pixel=dst+3*(y*dw+x);
      pixel[0]=(unsigned char)min(255.f,max(0.f,roundf(r/weight)));
      pixel[1]=(unsigned char)min(255.f,max(0.f,roundf(g/weight)));
      pixel[2]=(unsigned char)min(255.f,max(0.f,roundf(b/weight)));
    }""", 'crop_rgb')


@lru_cache(maxsize=1)
def crop_yuv420_kernel():
    """Bicubic crop+resize of an RGB image straight into one yuv420p buffer (Y, then U, then V planes).

    One thread per 2x2 pixel block: bicubic weights are computed once per pixel for all three channels, RGB is
    rounded to 8 bit exactly like `crop`, and the BT.601 limited-range conversion matches `video_frame`.
    Nothing but the finished 1.5 bytes/pixel buffer ever leaves the GPU."""
    return cuda().RawKernel(_CUBIC_WEIGHT + r"""
    __device__ void rgb_at(const unsigned char* src,int sw,int sh,int x,int y,int dw,int dh,
        float x0,float y0,float bw,float bh,float* out){
      float sx=x0+(x+.5f)*bw/dw-.5f,sy=y0+(y+.5f)*bh/dh-.5f;
      int ix=(int)floorf(sx),iy=(int)floorf(sy);float v0=0,v1=0,v2=0,weight=0;
      for(int j=-1;j<=2;j++){float wy=cubic(sy-iy-j);int py=max(0,min(sh-1,iy+j));
        for(int k=-1;k<=2;k++){float w=cubic(sx-ix-k)*wy;int px=max(0,min(sw-1,ix+k));
          const unsigned char* p=src+(py*sw+px)*3;v0+=w*p[0];v1+=w*p[1];v2+=w*p[2];weight+=w;}}
      out[0]=fminf(255.f,fmaxf(0.f,roundf(v0/weight)));
      out[1]=fminf(255.f,fmaxf(0.f,roundf(v1/weight)));
      out[2]=fminf(255.f,fmaxf(0.f,roundf(v2/weight)));
    }
    extern "C" __global__ void crop_yuv420(const unsigned char* src,unsigned char* dst,
      int sw,int sh,int dw,int dh,float x0,float y0,float bw,float bh){
      int cw=dw/2,ch=dh/2;int i=blockDim.x*blockIdx.x+threadIdx.x;if(i>=cw*ch)return;
      int cx=i%cw,cy=i/cw;float us=0,vs=0;
      for(int j=0;j<2;j++)for(int k=0;k<2;k++){
        int x=2*cx+k,y=2*cy+j;float c[3];rgb_at(src,sw,sh,x,y,dw,dh,x0,y0,bw,bh,c);
        float yy=rintf(.256788f*c[0]+.504129f*c[1]+.097906f*c[2]+16.f);
        dst[y*dw+x]=(unsigned char)fminf(235.f,fmaxf(16.f,yy));
        us+=-.148223f*c[0]-.290993f*c[1]+.439216f*c[2]+128.f;
        vs+=.439216f*c[0]-.367788f*c[1]-.071427f*c[2]+128.f;}
      dst[dw*dh+cy*cw+cx]=(unsigned char)fminf(240.f,fmaxf(16.f,rintf(us/4.f)));
      dst[dw*dh+cw*ch+cy*cw+cx]=(unsigned char)fminf(240.f,fmaxf(16.f,rintf(vs/4.f)));
    }""",'crop_yuv420',options=('--fmad=false',))

class CudaImage:
    def __init__(self,image):
        from .components import cpu_render
        if cpu_render.get():
            self.cpu_source = image.copy()
            return
        cp=cuda();image=image if image.mode in ('RGB','RGBA','L') else image.convert('RGB');self.mode=image.mode;self.data=cp.asarray(np.asarray(image));self.height,self.width=self.data.shape[:2];self.channels=1 if self.data.ndim==2 else self.data.shape[2]
        if self.channels==1:self.data=self.data[:,:,None]
        if self.channels==4:self.data[:,:,:3]=cp.rint(self.data[:,:,:3].astype(cp.float32)*self.data[:,:,3:4]/255).astype(cp.uint8)
    def resize_yuv420(self,size,box=None):
        """Crop+resize to `size` and return a host uint8 array (h*3//2, w) in yuv420p layout."""
        cp=cuda();w,h=size
        if self.channels!=3:raise ValueError('YUV-путь рассчитан на RGB-кадры.')
        if h%2 or w%2:raise ValueError('GPU H.264 требует чётные размеры кадра.')
        x,y,bw,bh=(0,0,self.width,self.height) if box is None else (box[0],box[1],box[2]-box[0],box[3]-box[1])
        out=cp.empty(h*3//2*w,dtype=cp.uint8);n=(w//2)*(h//2)
        crop_yuv420_kernel()(((n+255)//256,),(256,),(self.data,out,np.int32(self.width),np.int32(self.height),np.int32(w),np.int32(h),np.float32(x),np.float32(y),np.float32(bw),np.float32(bh)))
        return cp.asnumpy(out).reshape(h*3//2,w)
    def resize(self,size,box=None):
        if hasattr(self, 'cpu_source'):
            return self.cpu_source.resize(size, Image.Resampling.BICUBIC, box=box)
        cp=cuda();w,h=size;x,y,bw,bh=(0,0,self.width,self.height) if box is None else (box[0],box[1],box[2]-box[0],box[3]-box[1])
        out=cp.empty((h,w,self.channels),dtype=cp.uint8);n=h*w*self.channels
        crop_kernel()(((n+255)//256,),(256,),(self.data,out,np.int32(self.width),np.int32(self.height),np.int32(w),np.int32(h),np.int32(self.channels),np.float32(x),np.float32(y),np.float32(bw),np.float32(bh)))
        if self.channels==4:out[:,:,:3]=cp.clip(cp.rint(out[:,:,:3].astype(cp.float32)*255/cp.maximum(out[:,:,3:4],1)),0,255).astype(cp.uint8)
        return Image.fromarray(cp.asnumpy(out[:,:,0] if self.channels==1 else out))

def blend(left,right,alpha):
    from .components import cpu_render
    if cpu_render.get():
        return Image.blend(left, right, alpha)
    cp=cuda();gpu=isinstance(left,cp.ndarray) or isinstance(right,cp.ndarray)
    a=cp.asarray(left if isinstance(left,cp.ndarray) else np.asarray(left),dtype=cp.float32);b=cp.asarray(right if isinstance(right,cp.ndarray) else np.asarray(right),dtype=cp.float32)
    out=cp.clip(a*(1-alpha)+b*alpha,0,255).astype(cp.uint8)
    return out if gpu else Image.fromarray(cp.asnumpy(out))

def fit(image,size,fill=False):
    from .components import cpu_render
    if cpu_render.get():
        from PIL import ImageOps
        return (ImageOps.fit(image,size,Image.Resampling.BICUBIC) if fill else
                ImageOps.pad(image,size,Image.Resampling.BICUBIC,color='black'))
    src=CudaImage(image);w,h=image.size;ratio=size[0]/size[1]
    if fill:
        cw,ch=(h*ratio,h) if w/h>ratio else (w,w/ratio)
        return src.resize(size,((w-cw)/2,(h-ch)/2,(w+cw)/2,(h+ch)/2))
    scale=min(size[0]/w,size[1]/h);out_size=(max(1,round(w*scale)),max(1,round(h*scale)))
    result=src.resize(out_size)
    if out_size==size:return result
    cp=cuda();out=cp.zeros((size[1],size[0],3),dtype=cp.uint8);x=(size[0]-out_size[0])//2;y=(size[1]-out_size[1])//2
    out[y:y+out_size[1],x:x+out_size[0]]=cp.asarray(np.asarray(result))
    return Image.fromarray(cp.asnumpy(out))

def effects(frame, settings, index, cut=0.):
    from .components import cpu_render
    if cpu_render.get():
        from .montage_effects import apply_effects
        return apply_effects(frame, settings, index, cut)
    from .finished_video_gpu import apply_device
    from .montage_effects import strengths

    levels = strengths(settings)
    if not any(levels):
        return frame
    cp = cuda()
    if isinstance(frame, cp.ndarray):
        return apply_device(frame, levels, index, cut, cp)
    source = cp.asarray(np.asarray(frame.convert('RGB')))
    return Image.fromarray(cp.asnumpy(apply_device(source, levels, index, cut, cp)))


def resize(image,size):return CudaImage(image).resize(size)

def affine(image,size,data):
    from .components import cpu_render
    if cpu_render.get():
        return image.transform(size, Image.Transform.AFFINE, tuple(data), Image.Resampling.BICUBIC)
    cp=cuda()
    from cupyx.scipy.ndimage import map_coordinates
    a=cp.asarray(np.asarray(image));y,x=cp.ogrid[:size[1],:size[0]]
    xx=cp.broadcast_to(data[0]*x+data[1]*y+data[2],(size[1],size[0]));yy=cp.broadcast_to(data[3]*x+data[4]*y+data[5],xx.shape)
    coords=cp.stack((yy,xx));channels=1 if a.ndim==2 else a.shape[2]
    if channels==1:a=a[:,:,None]
    a=a.astype(cp.float32)
    if channels==4:a[:,:,:3]*=a[:,:,3:4]/255
    out=cp.stack([map_coordinates(a[:,:,c],coords,order=3,mode='constant',cval=0,prefilter=True) for c in range(channels)],axis=2)
    if channels==4:out[:,:,:3]*=255/cp.maximum(out[:,:,3:4],1)
    out=cp.clip(cp.rint(out),0,255).astype(cp.uint8)
    return Image.fromarray(cp.asnumpy(out[:,:,0] if channels==1 else out))

def rotate(image,angle,center):
    import math
    theta=math.radians(angle);a,b=math.cos(theta),math.sin(theta);x,y=center
    return affine(image,image.size,(a,-b,x-a*x+b*y,b,a,y-b*x-a*y))

def paste(image,layer,box,mask=None):
    from .components import cpu_render
    if cpu_render.get():
        image.paste(layer, box, mask)
        return
    cp=cuda();x,y=box[:2]
    if isinstance(layer,tuple):
        width,height=box[2]-x,box[3]-y;src=cp.empty((height,width,len(layer)),dtype=cp.uint8);src[:]=cp.asarray(layer)
    else:src=cp.asarray(np.asarray(layer));height,width=src.shape[:2]
    out=cp.asarray(np.asarray(image));left,top=max(0,x),max(0,y);right,bottom=min(image.width,x+width),min(image.height,y+height)
    if right<=left or bottom<=top:return
    region=src[top-y:bottom-y,left-x:right-x];dst=out[top:bottom,left:right]
    if region.ndim==3 and region.shape[2]!=dst.shape[2]:region=region[:,:,:dst.shape[2]]
    if mask is not None:
        opacity=cp.asarray(np.asarray(mask));opacity=opacity[:,:,3] if opacity.ndim==3 else opacity
        opacity=opacity[top-y:bottom-y,left-x:right-x].astype(cp.float32)/255
        if dst.ndim==3:opacity=opacity[:,:,None]
        region=cp.rint(dst*(1-opacity)+region*opacity).astype(cp.uint8)
    out[top:bottom,left:right]=region
    image.frombytes(cp.asnumpy(out).tobytes())

def video_frame(image):
    import av
    from .components import cpu_render
    if cpu_render.get():
        from av import VideoFrame
        return VideoFrame.from_image(image if isinstance(image, Image.Image) else Image.fromarray(image)).reformat(format='yuv420p')
    cp=cuda();a=cp.asarray(image if isinstance(image,cp.ndarray) else np.asarray(image.convert('RGB')),dtype=cp.float32);h,w=a.shape[:2]
    if h%2 or w%2:raise ValueError('GPU H.264 требует чётные размеры кадра.')
    red,green,blue=a[:,:,0],a[:,:,1],a[:,:,2]
    y=cp.clip(cp.rint(.256788*red+.504129*green+.097906*blue+16),16,235).astype(cp.uint8)
    u=-.148223*red-.290993*green+.439216*blue+128
    v=.439216*red-.367788*green-.071427*blue+128
    uv=lambda plane:cp.clip(cp.rint(plane.reshape(h//2,2,w//2,2).mean(axis=(1,3))),16,240).astype(cp.uint8)
    flat=cp.concatenate((y.ravel(),uv(u).ravel(),uv(v).ravel())).reshape(h*3//2,w)
    return av.VideoFrame.from_ndarray(cp.asnumpy(flat),format='yuv420p')

def image_from_video(frame):
    from .components import cpu_render
    if cpu_render.get():
        return frame.to_image()
    cp=cuda();h,w=frame.height,frame.width;name=frame.format.name
    if name in ('yuv420p','nv12'):
        raw=cp.asarray(frame.to_ndarray());flat=raw.ravel();y=flat[:h*w].reshape(h,w).astype(cp.float32)
        if name=='yuv420p':
            u=flat[h*w:h*w+h*w//4].reshape(h//2,w//2);v=flat[h*w+h*w//4:].reshape(h//2,w//2)
        else:
            chroma=flat[h*w:].reshape(h//2,w);u=chroma[:,::2];v=chroma[:,1::2]
        u=u.astype(cp.float32).repeat(2,axis=0).repeat(2,axis=1)-128;v=v.astype(cp.float32).repeat(2,axis=0).repeat(2,axis=1)-128
        y=1.164384*(y-16)
        rgb=cp.stack((y+1.596027*v,y-.391762*u-.812968*v,y+2.017232*u),axis=2)
        return Image.fromarray(cp.asnumpy(cp.clip(cp.rint(rgb),0,255).astype(cp.uint8)))
    raise RuntimeError(f'GPU-конвертация формата {name} пока не поддерживается; CPU-конвертация отключена.')
