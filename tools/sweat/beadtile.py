# beadtile.py <out png> [seed] - our own seamless 128x128 sweat-bead tile for NBA 2K27's tiled sweat layer
# (the game's slot is sweat_normal; it is repeated 13..26 times over the UV, roughly 0.2 mm per texel on a face).
# Packing as the game reads it: RG normal (nx = -dH/dx, ny = +dH/dy), B = bead roughness target (the shader floors it
# at 0.21), A = bead coverage (the shader fades it in with the sweat level).
# Beads (v14): clusters of mixed-size spherical caps (0.4..1.8 mm, contact angle 20 deg), some coalesced into lobed
# drops, a few lone small beads, slight elongation along +y (gravity is mostly down the UV), ~7 % coverage.
import sys
import numpy as np
from PIL import Image
from npimg import gauss

N = 128
MM = 1 / 0.2                        # texels per mm
THETA = np.radians(20.0)


def cap(H, A, x, y, a, el, rng):
    # one spherical-cap droplet (radius a texels, contact angle THETA), squashed along y by el
    R = a / np.sin(THETA)
    h0 = R * (1 - np.cos(THETA))
    r = int(np.ceil(a * el + 2))
    ys, xs = np.mgrid[-r:r + 1, -r:r + 1]
    fx = xs + np.floor(x) + 0.5 - x
    fy = ys + np.floor(y) + 0.5 - y
    d = np.hypot(fx, fy / el)
    z = np.where(d < a, np.sqrt(np.maximum(R * R - d * d, 0)) - (R - h0), 0)
    cov = np.clip((a + 0.5 - d) / 1.0, 0, 1)
    iy = (ys + int(np.floor(y))) % N
    ix = (xs + int(np.floor(x))) % N
    H[iy, ix] = np.maximum(H[iy, ix], z)
    A[iy, ix] = np.maximum(A[iy, ix], cov)


def main(out, seed=7):
    # v14: the v1 tile (17 % coverage of 0.25..1 mm beads, Poisson spaced) read as a dotted screen on the arms and its
    # sub-pixel glints flickered. Real sweat beads are sparse and uneven: a few clusters of mixed sizes where small
    # beads have coalesced into larger irregular drops (unions of overlapping caps), bare skin between. ~7 % coverage.
    rng = np.random.default_rng(seed)
    H = np.zeros((N, N))
    A = np.zeros((N, N))
    sites = []
    for _ in range(int(rng.integers(5, 8))):                        # clusters per tile
        cx, cy = rng.uniform(0, N, 2)
        spread = rng.uniform(6, 14)
        for _ in range(int(rng.integers(2, 6))):                    # drops per cluster
            a = float(np.clip(rng.lognormal(np.log(0.75), 0.45), 0.4, 1.8)) * MM
            x = cx + rng.normal(0, spread)
            y = cy + rng.normal(0, spread)
            if any(np.hypot((x - sx + N / 2) % N - N / 2, (y - sy + N / 2) % N - N / 2) < (a + sa) * 1.15
                   for sx, sy, sa in sites):
                continue
            sites.append((x, y, a))
            el = 1.0 + 0.35 * rng.random()
            cap(H, A, x, y, a, el, rng)
            for _ in range(int(rng.integers(0, 3))):                # lobes: a coalesced drop is not round
                ang = rng.uniform(0, 2 * np.pi)
                cap(H, A, x + np.cos(ang) * a * 0.7, y + np.sin(ang) * a * 0.7, a * rng.uniform(0.45, 0.7), el, rng)
    for _ in range(int(rng.integers(6, 12))):                       # a few lone small beads
        a = rng.uniform(0.35, 0.6) * MM
        x, y = rng.uniform(0, N, 2)
        if all(np.hypot((x - sx + N / 2) % N - N / 2, (y - sy + N / 2) % N - N / 2) > (a + sa) * 1.3
               for sx, sy, sa in sites):
            sites.append((x, y, a))
            cap(H, A, x, y, a, 1.0, rng)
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
