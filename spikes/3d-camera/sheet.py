"""Contact sheet for looking: python sheet.py out.jpg scale img1 img2 ... (paths under out/stills or absolute)."""
import sys, cv2, numpy as np
import common
out, sc = sys.argv[1], float(sys.argv[2])
ims = []
for p in sys.argv[3:]:
    pp = p if p.startswith(("/", "C:")) else str(common.OUT / "stills" / p)
    im = cv2.imread(pp)
    ims.append(cv2.resize(im, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA))
h = max(i.shape[0] for i in ims)
ims = [cv2.copyMakeBorder(i, 0, h - i.shape[0], 0, 6, cv2.BORDER_CONSTANT, value=(40, 40, 40)) for i in ims]
cv2.imwrite(str(common.OUT / "stills" / out), np.hstack(ims), [cv2.IMWRITE_JPEG_QUALITY, 88])
