# beadtile.py <out png> [seed] - our own seamless 128x128 sweat-bead tile for NBA 2K27's tiled sweat layer
# (the game's slot is sweat_normal; it is repeated 13..26 times over the UV, roughly 0.2 mm per texel on a face).
# Packing as the game reads it: RG normal (nx = -dH/dx, ny = +dH/dy), B = bead roughness target (the shader floors it
# at 0.21), A = bead coverage (the shader fades it in with the sweat level).
# Beads: Poisson-disc sites, log-normal radii 0.25..1.3 mm, spherical caps (contact angle ~38 deg), slight
# elongation along +y (the tile is laid down the UV, gravity is mostly down there), ~17 % coverage.
import sys
import numpy as np
from PIL import Image
from npimg import gauss

N = 128
MM = 1 / 0.2                        # texels per mm
THETA = np.radians(20.0)


def main(out, seed=7):
    rng = np.random.default_rng(seed)
    H = np.zeros((N, N))
    A = np.zeros((N, N))
    sites = []
    tries = 0
    while tries < 20000 and (A > 0).mean() < 0.17:
        tries += 1
        a = float(np.clip(rng.lognormal(np.log(0.42), 0.5), 0.25, 1.0)) * MM
        x, y = rng.uniform(0, N, 2)
        ok = True
        for (sx, sy, sa) in sites:
            dx = (x - sx + N / 2) % N - N / 2
            dy = (y - sy + N / 2) % N - N / 2
            if np.hypot(dx, dy) < (a + sa) * 1.25:
                ok = False
                break
        if not ok:
            continue
        sites.append((x, y, a))
        el = 1.0 + 0.25 * rng.random()          # elongation along y
        R = a / np.sin(THETA)
        h0 = R * (1 - np.cos(THETA))
        r = int(np.ceil(a * el + 2))
        ys, xs = np.mgrid[-r:r + 1, -r:r + 1]
        fx = xs + np.floor(x) + 0.5 - x
        fy = ys + np.floor(y) + 0.5 - y
        d = np.hypot(fx, fy / el)
        z = np.where(d < a, np.sqrt(np.maximum(R * R - d * d, 0)) - (R - h0), 0)
        cov = np.clip((a + 0.6 - d) / 1.2, 0, 1)
        iy = (ys + int(np.floor(y))) % N
        ix = (xs + int(np.floor(x))) % N
        H[iy, ix] = np.maximum(H[iy, ix], z)
        A[iy, ix] = np.maximum(A[iy, ix], cov)
    Hs = gauss(H, 0.7, wrap=True)
    gx = (np.roll(Hs, -1, 1) - np.roll(Hs, 1, 1)) * 0.5
    gy = (np.roll(Hs, -1, 0) - np.roll(Hs, 1, 0)) * 0.5
    n = np.stack([-gx, gy, np.ones_like(Hs)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    out_img = np.zeros((N, N, 4))
    out_img[..., 0] = n[..., 0] * 0.5 + 0.5
    out_img[..., 1] = n[..., 1] * 0.5 + 0.5
    out_img[..., 2] = 0.0                       # water: as smooth as the shader allows
    out_img[..., 3] = A
    Image.fromarray(np.clip(np.rint(out_img * 255), 0, 255).astype(np.uint8)).save(out)
    print('beads', len(sites), 'coverage', round(float((A > 0.5).mean()), 3))


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 7)
