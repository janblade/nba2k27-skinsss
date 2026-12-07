# lut_compare.py <game lut .npy> <rows .npy> <out dir> - regenerate the game's LUT from d'Eon (method check), fit Burley
# d per channel to it, then write a side-by-side PNG (game | d'Eon regen | Burley fitted | Burley x scale) and print
# per-row differences. Our LUTs only; the game LUT is shown for reference (game-derived PNG stays in H:\Temp).
import os, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lut_gen import proj_burley, proj_deon, ring, srgb_to_lin, lin_to_srgb, thetas

game, rows, out = np.load(sys.argv[1]), np.load(sys.argv[2]), sys.argv[3]
N = game.shape[0]
th = thetas(N)
deon = np.stack([ring(th, r, proj_deon) for r in rows])
lin_game = srgb_to_lin(game)
print('d\'Eon regen vs game: rms linear %.4f' % np.sqrt(np.mean((deon - lin_game) ** 2)))

best = []
for c in range(3):
    cand = np.geomspace(0.05, 40.0, 48)
    errs = []
    for d in cand:
        dd = np.array([d, d, d])
        lut = np.stack([ring(th, r, lambda x: proj_burley(x, dd))[:, c] for r in rows[::3]])
        errs.append(np.mean((lut - deon[::3, :, c]) ** 2))
    k = int(np.argmin(errs))
    best.append(cand[k])
    print(f'channel {"RGB"[c]}: Burley d = {cand[k]:.3f} mm  (rms vs d\'Eon {np.sqrt(errs[k]):.4f})')
d = np.array(best)
bur = np.stack([ring(th, r, lambda x: proj_burley(x, d)) for r in rows])
print('Burley(fitted) vs d\'Eon: rms %.4f, max %.4f' % (np.sqrt(np.mean((bur - deon) ** 2)), np.abs(bur - deon).max()))
for y in (0, 16, 32, 48, 63):
    i = np.argmax(np.abs(bur[y] - deon[y]).sum(1))
    print(f'  row {y:2} (r {rows[y]:.2f} mm): largest diff at x={i / N:.2f}: deon {deon[y, i].round(3)} burley {bur[y, i].round(3)}')
np.save(os.path.join(out, 'burley_d.npy'), d)
tiles = [game, lin_to_srgb(deon), lin_to_srgb(bur)]
img = np.concatenate([np.pad(t, ((0, 0), (0, 2), (0, 0)), constant_values=1) for t in tiles], 1)
Image.fromarray((np.clip(img, 0, 1) * 255 + 0.5).astype(np.uint8)).resize((img.shape[1] * 4, N * 4), Image.NEAREST).save(
    os.path.join(out, 'compare_x4.png'))
print('wrote', os.path.join(out, 'compare_x4.png'), '(game | d\'Eon regen | Burley fitted)')
