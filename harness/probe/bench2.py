import sys, os, time, math
import numpy as np, skia
from PIL import Image
def tm(label, fn, n=4):
    t=time.time()
    for _ in range(n): fn()
    print('  ', label, round((time.time()-t)/n*1000), 'ms', flush=True)
im = Image.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'assets', 'top.jpg')).convert('RGB')
def bgra(im, alpha=None):
    a = np.asarray(im)
    out = np.empty(a.shape[:2] + (4,), np.uint8)
    out[..., 0] = a[..., 2]; out[..., 1] = a[..., 1]; out[..., 2] = a[..., 0]; out[..., 3] = 255
    return skia.Image.fromarray(out, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)
i1 = bgra(im)
i2 = bgra(im.resize((im.width*2, im.height*2), Image.LANCZOS))
surf = skia.Surface(1080,1920); c = surf.getCanvas()
LIN = skia.SamplingOptions(skia.FilterMode.kLinear)
p = skia.Paint()
def draw(img, sx, rot=0.0, samp=LIN, paint=p):
    c.save(); c.translate(540, 960); c.rotate(rot); c.scale(sx, sx); c.drawImage(img, -img.width()/2, -img.height()/2, samp, paint); c.restore()
tm('1x identity', lambda: c.drawImage(i1, 0, 0, skia.SamplingOptions(), p))
tm('1x linear scale 1.3', lambda: draw(i1, 1.3))
tm('1x linear scale 1.3 rot 3', lambda: draw(i1, 1.3, 3))
tm('2x linear scale 0.65', lambda: draw(i2, 0.65))
tm('2x linear scale 0.65 rot 3', lambda: draw(i2, 0.65, 3))
tm('2x linear+mip scale 0.65', lambda: draw(i2, 0.65, 0, skia.SamplingOptions(skia.FilterMode.kLinear, skia.MipmapMode.kLinear)))
pa = skia.Paint(); pa.setAlphaf(0.5)
tm('1x linear scale 1.3 alpha .5', lambda: draw(i1, 1.3, 0, LIN, pa))
def sh(tile, m):
    pp = skia.Paint(); pp.setShader(i1.makeShader(tile, tile, LIN, m)); c.drawPaint(pp)
tm('shader clamp scale', lambda: sh(skia.TileMode.kClamp, skia.Matrix.Scale(1.3,1.3)))
tm('shader mirror scale', lambda: sh(skia.TileMode.kMirror, skia.Matrix.Scale(1.3,1.3)))
# premade overlay
ov = np.zeros((1920,1080,4), np.uint8); ov[..., 3] = 30
io = skia.Image.fromarray(ov, colorType=skia.kBGRA_8888_ColorType, alphaType=skia.kPremul_AlphaType, copy=True)
tm('overlay srcover identity', lambda: c.drawImage(io, 0, 0, skia.SamplingOptions(), p))
bl = skia.Paint(AntiAlias=True, Color=0x80000000); bl.setMaskFilter(skia.MaskFilter.MakeBlur(skia.kNormal_BlurStyle, 30))
tm('blurred oval', lambda: c.drawOval(skia.Rect.MakeLTRB(140, 600, 940, 1400), bl))
path = skia.Path(); path.addCircle(540, 960, 700)
def clip():
    c.save(); c.clipPath(path, True); c.drawColor(0xFF160F0A); c.restore()
tm('clip circle fill', clip)
buf = np.zeros((1920,1080,4), np.uint8)
info = skia.ImageInfo.Make(1080,1920,skia.kBGRA_8888_ColorType, skia.kPremul_AlphaType)
tm('readPixels bgra', lambda: surf.readPixels(info, buf, 1080*4, 0, 0))
acc = np.zeros((1920,1080,4), np.uint32)
def accf():
    global acc
    acc += buf
tm('acc += buf', accf)
acc16 = np.zeros((1920,1080,4), np.uint16)
def acc16f():
    np.add(acc16, buf, out=acc16)
tm('acc16 += buf', acc16f)
tm('avg', lambda: np.copyto(buf, (acc16 // 6).astype(np.uint8)))
tm('tobytes', lambda: buf.tobytes())
