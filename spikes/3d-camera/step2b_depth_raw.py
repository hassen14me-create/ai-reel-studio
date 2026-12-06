"""Step 2b (spike venv): the depth upsampled by plain bicubic (no guided filter), 518 px model input: what A2 would use if the depth should not follow the photo's texture."""
import numpy as np, cv2
import common, depthlib

for name, p in common.IMAGES.items():
    rgb = cv2.cvtColor(cv2.imread(str(p)), cv2.COLOR_BGR2RGB)
    d = depthlib.run(rgb, 518)
    up = np.clip(cv2.resize(d, (rgb.shape[1], rgb.shape[0]), interpolation=cv2.INTER_CUBIC), 0, 1)
    cv2.imwrite(str(common.OUT / "depth" / f"{name}-raw.png"), (up * 65535).astype(np.uint16))
    print(name, "ok")
