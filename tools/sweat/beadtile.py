# beadtile.py <out png> [seed] - our own seamless 128x128 micro-sweat tile for NBA 2K27's tiled sweat layer
# (the game's slot is sweat_normal; at full sweat it repeats 13x over the head UV and 30x over the arms, about 0.28 mm
# per texel on both).
# Packing: RG normal (nx = -dH/dx, ny = +dH/dy), B = roughness target (the shader floors it at 0.21), A = water:
# 0 .. BASE is film (gloss only), above it beads (gloss + normal).
# v15: sweat pores are ~1 mm apart and a fresh bead is 0.3..1 mm wide, so this is a fine, uneven grain with a film
# between the beads. v1-v13 (evenly spaced round beads on dry skin) read as a dot pattern, v14 (drops up to 5 mm on the
# arms) as rain or splashed mud.
import sys
import numpy as np
from PIL import Image
from npimg import gauss

N, SS = 128, 4
MM = SS / 0.28                      # fine texels per mm
THETA = np.radians(50.0)
BASE = 0.15


def main(out, seed=7):
    rng = np.random.default_rng(seed)
    M = N * SS

    def noise(sigma):
        z = gauss(rng.normal(0, 1, (N, N)), sigma, wrap=True)
        return z / z.std()
    dens = np.clip(0.5 + 0.35 * noise(7), 0.05, 1)          # uneven: some patches bead, others are only damp
    wx, wy = noise(2.5) * 0.12 * MM, noise(2.5) * 0.12 * MM   # outline warp, so beads are not circles
    up = lambda a: np.repeat(np.repeat(a, SS, 0), SS, 1)
    wx, wy = gauss(up(wx), SS, wrap=True), gauss(up(wy), SS, wrap=True)
    H = np.zeros((M, M))
    area = (N * 0.28) ** 2
    n = 0
    for _ in range(int(1.7 * area)):
        x, y = rng.uniform(0, M, 2)
        if rng.random() > dens[int(y) // SS, int(x) // SS]:
            continue
        n += 1
        a = float(np.clip(rng.lognormal(np.log(0.30), 0.35), 0.17, 0.60)) * MM
        r = int(a * 1.9) + 3
        ys, xs = np.mgrid[-r:r + 1, -r:r + 1]
        iy, ix = (ys + int(y)) % M, (xs + int(x)) % M
        d2 = (xs + wx[iy, ix]) ** 2 + ((ys + wy[iy, ix]) / rng.uniform(1.0, 1.3)) ** 2
        R = a / np.sin(THETA)
        H[iy, ix] = np.maximum(H[iy, ix], np.where(d2 < a * a, np.sqrt(np.maximum(R * R - d2, 0)) - R * np.cos(THETA), 0))
    down = lambda a: a.reshape(N, SS, N, SS).mean((1, 3))
    bead = gauss(down((H > 0).astype(float)), 0.4, wrap=True)
    Hs = gauss(H, 0.3 * SS, wrap=True)
    nx = -down((np.roll(Hs, -1, 1) - np.roll(Hs, 1, 1)) * 0.5)
    ny = down((np.roll(Hs, -1, 0) - np.roll(Hs, 1, 0)) * 0.5)
    nz = np.sqrt(1 + nx * nx + ny * ny)
    img = np.stack([nx / nz * 0.5 + 0.5, ny / nz * 0.5 + 0.5, np.zeros((N, N)), BASE + (0.70 - BASE) * bead], -1)
    Image.fromarray(np.clip(np.rint(img * 255), 0, 255).astype(np.uint8)).save(out)
    print('beads', n, 'coverage %.3f' % bead.mean())


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 7)
