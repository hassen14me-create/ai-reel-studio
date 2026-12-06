import sys, os, time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import numpy as np, skia
import reel
film = reel.Film()
def tm(label, fn, n=3):
    t=time.time()
    for _ in range(n): fn()
    print('  ', label, round((time.time()-t)/n*1000), 'ms', flush=True)
M = film.cam_a(1.0)
p = skia.Paint()
surfs = [('native N32', skia.Surface(1080,1920))]
for name, surf in surfs:
    c = surf.getCanvas()
    ii = surf.imageInfo()
    print(name, ii.colorType(), ii.alphaType(), flush=True)
    tm('drawImage cubic', lambda: (c.save(), c.concat(reel.mat(M)), c.drawImage(film.top.img, 0, 0, reel.CUBIC, p), c.restore()))
    tm('drawImage linear', lambda: (c.save(), c.concat(reel.mat(M)), c.drawImage(film.top.img, 0, 0, skia.SamplingOptions(skia.FilterMode.kLinear), p), c.restore()))
    tm('drawImage nearest', lambda: (c.save(), c.concat(reel.mat(M)), c.drawImage(film.top.img, 0, 0, skia.SamplingOptions(), p), c.restore()))
    tm('drawImage identity', lambda: c.drawImage(film.top.img, 0, 0, skia.SamplingOptions(), p))
    tm('vignette', lambda: c.drawPaint(skia.Paint(Shader=film.vig)))
    tm('clear', lambda: c.clear(0xFF112233))
    tm('readback', lambda: surf.makeImageSnapshot().toarray())
ii = film.top.img.imageInfo(); print(ii.colorType(), ii.alphaType())
print(os.cpu_count())
surf = skia.Surface(1080,1920); c = surf.getCanvas()
tm('photo mirror cubic', lambda: film.photo(c, film.top, M), 1)
def clamp_shader():
    pp = skia.Paint(); pp.setShader(film.top.img.makeShader(skia.TileMode.kClamp, skia.TileMode.kClamp, skia.SamplingOptions(skia.FilterMode.kLinear), reel.mat(M))); c.drawPaint(pp)
tm('photo clamp linear shader', clamp_shader)
def mirror_lin():
    pp = skia.Paint(); pp.setShader(film.top.img.makeShader(skia.TileMode.kMirror, skia.TileMode.kMirror, skia.SamplingOptions(skia.FilterMode.kLinear), reel.mat(M))); c.drawPaint(pp)
tm('photo mirror linear shader', mirror_lin)
tm('tray', lambda: film.tray(c, film.top, M, 10))
tm('finish', lambda: film.finish(c, 1.0, 0))
buf = np.zeros((1920,1080,4), np.uint8)
info = skia.ImageInfo.Make(1080,1920,skia.kRGBA_8888_ColorType, skia.kPremul_AlphaType)
tm('readPixels into numpy', lambda: surf.readPixels(info, buf, 1080*4, 0, 0))
print(buf[5,5], flush=True)
