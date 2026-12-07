# preview.py <map png> [<map png> ...] --out <png> [--crop x0,y0,x1,y1] [--levels 0.45,0.7,1.0]
# Rough look-dev of a sweat map under the game's rule: revealed where level > 1.05 - 0.8 A, mask = B, normal scaled by
# the level, gloss rises with the mask. Grey-brown skin, one key light up-left, one Blinn-Phong highlight.
import argparse
import numpy as np
from PIL import Image

ap = argparse.ArgumentParser()
ap.add_argument('maps', nargs='+')
ap.add_argument('--out', required=True)
ap.add_argument('--crop', default=None)
ap.add_argument('--levels', default='0.45,0.7,1.0')
ap.add_argument('--tile', type=int, default=420)
o = ap.parse_args()
levels = [float(x) for x in o.levels.split(',')]
L = np.array([-0.55, -0.62, 0.33]); L /= np.linalg.norm(L)
Hh = L + np.array([0, 0, 1.0]); Hh /= np.linalg.norm(Hh)
skin = np.array([0.42, 0.27, 0.20])
rows = []
for p in o.maps:
    m = np.array(Image.open(p).convert('RGBA')).astype(np.float64) / 255
    if o.crop:
        x0, y0, x1, y1 = [int(v) for v in o.crop.split(',')]
        m = m[y0:y1, x0:x1]
    row = []
    for lv in levels:
        rev = lv > 1.05 - 0.8 * m[..., 3]
        mask = np.where(rev, m[..., 2], 0)
        w = np.clip(mask * 1.75, 0, 1)
        nx = (m[..., 0] * 2 - 1) * lv * w
        ny = -(m[..., 1] * 2 - 1) * lv * w        # image-up for display
        nz = np.sqrt(np.clip(1 - nx * nx - ny * ny, 0, 1))
        N = np.stack([nx, ny, nz], -1)
        ndl = np.clip(N @ L, 0, 1)
        gloss = 12 + 260 * mask
        spec = (0.03 + 0.9 * mask) * np.clip(N @ Hh, 0, 1) ** gloss * (gloss + 8) / 25
        c = skin * (0.25 + 0.85 * ndl[..., None]) * (1 - 0.06 * mask[..., None]) + spec[..., None]
        img = Image.fromarray(np.clip(np.rint((c ** (1 / 2.2)) * 255), 0, 255).astype(np.uint8))
        row.append(np.array(img.resize((o.tile, int(o.tile * img.height / img.width)), Image.LANCZOS)))
    rows.append(np.concatenate(row, 1))
Image.fromarray(np.concatenate(rows, 0)).save(o.out)
print('wrote', o.out)
