import sys, os
import skia
tl = skia.textlayout
print([n for n in dir(tl) if not n.startswith('_')])
HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.join(HERE, '..', 'assets', 'fonts')
prov = tl.TypefaceFontProvider()
for fam, fn in (('Lalezar','Lalezar-Regular.ttf'),('Ruqaa','ArefRuqaa-Bold.ttf'),('Tajawal','Tajawal-ExtraBold.ttf'),('Cairo','Cairo-Variable.ttf')):
    tf = skia.Typeface.MakeFromFile(os.path.join(F, fn))
    print(fam, tf.getFamilyName(), tf.fontStyle().weight())
    prov.registerTypeface(tf, fam)
fc = tl.FontCollection()
fc.setDefaultFontManager(prov)
def para(text, fam, size, color):
    ps = tl.ParagraphStyle()
    ps.setTextAlign(tl.TextAlign.kCenter)
    ts = tl.TextStyle()
    ts.setFontFamilies([fam]); ts.setFontSize(size); ts.setColor(color)
    b = tl.ParagraphBuilder.make(ps, fc, skia.Unicode())
    b.pushStyle(ts); b.addText(text)
    p = b.Build(); p.layout(1000)
    return p
surf = skia.Surface(1080, 1500)
c = surf.getCanvas(); c.clear(0xFFEDEBE8)
y = 20
for text, fam, size in (('جوعان؟','Lalezar',300),('دجاج مشوي','Lalezar',210),('بالأرز','Lalezar',130),('مطعم الواحة','Ruqaa',190),('اطلب هسه','Tajawal',84),('اطلب هسه','Cairo',84)):
    p = para(text, fam, size, 0xFF1E1A17)
    p.paint(c, 40, y)
    print(text.encode('unicode_escape'), 'h', p.Height, 'longest', p.LongestLine, 'maxintr', p.MaxIntrinsicWidth)
    y += p.Height + 10
surf.makeImageSnapshot().save(os.path.join(HERE, 'texttest.png'), skia.kPNG)
