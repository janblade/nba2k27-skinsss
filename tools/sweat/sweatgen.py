# sweatgen.py <part> <guide rgba png> <flow npy> <out png> [seed]
# Our own sweat-streak map for NBA 2K27's player skin (face / chest(arms) / legs):
#   RG = tangent-space normal xy * 0.5 + 0.5   (nx = -dH/dx, ny = +dH/dy, image y down; checked against the game's maps)
#   B  = water: 0 .. FILM is a damp film (gloss only, the skin keeps its pores), FILM .. 1 is raised water (gloss + normal)
#   A  = reveal order: water fades in as the player's sweat level passes 1.05 - 0.8 * A
# B and A are continuous, with soft edges, so ordinary averaged mips and filtering are right (no ids, no yes/no tests).
# Model (v15):
#   - a broad soft sheen where the game wants sweat (the guide's alpha, heavily blurred);
#   - a few thin rivulets inside it: they follow the surface gravity field of the real mesh (flowfield.py), meander,
#     vary in width and taper out at both ends;
#   - beads only on the face (forehead, upper lip). The arm and leg maps hold about 1 texel per mm, so a bead there
#     became a 2..4 mm hard dot: isolated dots smoother than the skin around them reflect the dark arena and looked
#     like splashed mud (v3-v14). Fine beads on arms and legs come from the tiled map (beadtile.py).
# Game-derived inputs (guide, flow) stay out of repos; so does the output.
import sys
import numpy as np
from PIL import Image
from npimg import gauss

SIZE = 1024
SS = 4                              # rivulets and beads are drawn at SS x SS per texel, then averaged down
FILM = 0.45
T_WET, T_DRY = 0.15, 0.40            # level where the sheen starts on the sweatiest / least sweaty skin
EDGE = 0.25                         # sheen of the least sweaty skin, also at every UV island edge
PARTS = {   # texels per cm; sheen blur cm; rivulets per cm2 of sweaty skin, half-width mm, length cm; beads per cm2
    'face':  dict(tpc=22.5, blur=1.1, riv=0.16, w=(0.60, 1.05), len=(2.0, 6.0), beads=20.0, gap=5),
    'chest': dict(tpc=9.4,  blur=2.2, riv=0.050, w=(1.40, 2.30), len=(5.0, 15.0), beads=0.0, gap=12),
    'legs':  dict(tpc=11.3, blur=2.2, riv=0.040, w=(1.25, 2.00), len=(5.0, 15.0), beads=0.0, gap=12),
}
THETA = np.radians(52.0)            # cap angle as drawn; averaged down to the map the rim is about 30 deg


def smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def stamp(H, T, x, y, a, t):
    """spherical cap of base radius a at (x, y), all in fine texels; T keeps the reveal level of the water there."""
    r = int(np.ceil(a)) + 1
    n = H.shape[0]
    x0, x1, y0, y1 = max(int(x) - r, 0), min(int(x) + r + 1, n), max(int(y) - r, 0), min(int(y) + r + 1, n)
    if x1 <= x0 or y1 <= y0:
        return
    ys, xs = np.mgrid[y0:y1, x0:x1]
    d2 = (xs + 0.5 - x) ** 2 + (ys + 0.5 - y) ** 2
    R = a / np.sin(THETA)
    h = np.where(d2 < a * a, np.sqrt(np.maximum(R * R - d2, 0)) - R * np.cos(THETA), 0)
    sl = (slice(y0, y1), slice(x0, x1))
    T[sl] = np.where((h > 0) & (T[sl] > t), t, T[sl])
    H[sl] = np.maximum(H[sl], h)


def down(a):
    n = a.shape[0] // SS
    return a.reshape(n, SS, n, SS).mean((1, 3))


def main(part, guide_png, flow_npy, out_png, seed=1):
    P = PARTS[part]
    rng = np.random.default_rng(seed)
    tpc = P['tpc']
    mm = tpc / 10.0
    g = np.array(Image.open(guide_png).convert('RGBA').resize((SIZE, SIZE), Image.BILINEAR))[..., 3] / 255.0
    fl = np.load(flow_npy)
    k = SIZE // fl.shape[0]
    fl = np.repeat(np.repeat(fl, k, 0), k, 1)
    cov = gauss(fl[..., 2], 1.0) > 0.5                      # inside a UV island
    fx, fy = gauss(fl[..., 0], 6.0), gauss(fl[..., 1], 6.0)
    slope = np.hypot(fx, fy)

    # where sweat is: the guide blurred inside the islands, so the sheen does not darken towards UV seams
    s = P['blur'] * tpc
    E = gauss(g * cov, s) / np.maximum(gauss(cov.astype(float), s), 0.05)
    E = np.clip(E / max(np.quantile(E[cov], 0.97), 1e-6), 0, 1) ** 0.6 * cov
    sweaty = smooth((E - 0.12) / 0.75)
    site = sweaty ** 2
    # damp everywhere, wetter where it is sweaty; one constant value at every island edge, so no seam shows
    inner = smooth((gauss(cov.astype(float), 1.3 * tpc) - 0.55) / 0.43)
    film = (EDGE + (1 - EDGE) * sweaty * inner) * cov
    E = E * inner
    bead_site = np.zeros_like(E)
    if part == 'face':
        yw = gauss(fl[..., 3], 2.0)                         # height on the head, cm
        u = np.abs(np.arange(SIZE) - 512)[None, :]          # the face is centred in u; the sides are ears and nape
        bead_site = sweaty * np.maximum(smooth((yw - 66.0) / 5.0) * smooth((400 - u) / 80),
                                        0.8 * np.exp(-((yw - 56.5) / 1.4) ** 2) * smooth((110 - u) / 50))

    H = np.zeros((SIZE * SS, SIZE * SS))
    T = np.full(H.shape, 9.0)

    def pick(w):
        while True:
            x, y = rng.uniform(0, SIZE, 2)
            if rng.random() < w[int(y), int(x)]:
                return x, y

    nriv = int(P['riv'] * site.sum() / tpc ** 2 + 0.5)
    drawn = 0
    trail = np.zeros((SIZE, SIZE), bool)
    for _ in range(nriv * 40):
        if drawn >= nriv:
            break
        x, y = pick(site)
        L = rng.uniform(*P['len']) * tpc
        ang, pts, step = 0.0, [], 0.25
        bend = rng.normal(0, 1, 64)
        while len(pts) * step < L:
            i, j = int(y), int(x)
            if not (0 <= i < SIZE and 0 <= j < SIZE) or not cov[i, j] or slope[i, j] < 0.12 or trail[i, j]:
                break                                       # off the skin, flat, or too close to another rivulet
            u = len(pts) * step / (7 * mm)                  # meander: a new heading about every 7 mm
            b = int(u) % 63
            ang = 0.28 * (bend[b] + (bend[b + 1] - bend[b]) * smooth(u - int(u)))
            c, q, ca, sa = fx[i, j] / slope[i, j], fy[i, j] / slope[i, j], np.cos(ang), np.sin(ang)
            x, y = x + (c * ca - q * sa) * step, y + (c * sa + q * ca) * step
            pts.append((x, y))
        n = len(pts)
        if n * step < 0.6 * P['len'][0] * tpc:
            continue
        drawn += 1
        w0 = rng.uniform(*P['w']) * mm
        t0 = rng.uniform(0.06, 0.38)      # remapped level: ~0.4 early in a game, ~0.65 later (game level 0.23, 0.26)
        wob = np.interp(np.arange(n) * step / (9 * mm) % 60, np.arange(64), rng.uniform(0.7, 1.1, 64))
        for m, (px, py) in enumerate(pts):
            f = m / n
            w = w0 * wob[m] * smooth(f / 0.25) ** 0.5 * smooth((1 - f) / 0.12) ** 0.5
            if w * SS > 0.8:
                stamp(H, T, px * SS, py * SS, w * SS, t0 + 0.15 * f)
        g = int(P['gap'] * mm)                              # keep the next rivulets clear of this one: no overlaps
        for px, py in pts[::4]:
            trail[max(int(py) - g, 0):int(py) + g + 1, max(int(px) - g, 0):int(px) + g + 1] = True

    nb = int(P['beads'] * bead_site.sum() / tpc ** 2)
    for _ in range(nb):
        x, y = pick(bead_site)
        a = float(np.clip(rng.lognormal(np.log(0.36), 0.45), 0.2, 0.95)) * mm * SS
        t = rng.uniform(0.1, 0.5)
        stamp(H, T, x * SS, y * SS, a, t)
        if rng.random() < 0.35:                             # merged neighbour: not every drop is round
            q = rng.uniform(0, 2 * np.pi)
            stamp(H, T, x * SS + np.cos(q) * a * 0.8, y * SS + np.sin(q) * a * 0.8, a * rng.uniform(0.5, 0.9), t)

    wet = (H > 0).astype(float)
    relief = np.clip(gauss(down(wet), 0.45) * 1.15, 0, 1)
    Hs = gauss(H, 0.35 * SS)
    nx = -down((np.roll(Hs, -1, 1) - np.roll(Hs, 1, 1)) * 0.5)
    ny = down((np.roll(Hs, -1, 0) - np.roll(Hs, 1, 0)) * 0.5)
    nz = np.sqrt(1 + nx * nx + ny * ny)

    # reveal level: the sheen comes up from the sweatiest skin outwards; water keeps its own time, spread a little past
    # its edge so filtering never mixes in a "dry" value
    t_film = T_WET + (T_DRY - T_WET) * (1 - E)
    wb = gauss(down(wet), 1.2)
    tb = gauss(down(np.where(wet > 0, T, 0)), 1.2) / np.maximum(wb, 1e-4)
    mix = smooth(wb / 0.15)
    t = t_film * (1 - mix) + tb * mix

    # water pad: carry the sheen a few texels past the islands, so the mips do not pull dry skin in at the seams
    film = np.where(cov, film, EDGE * (gauss(cov.astype(float), 4.0) > 0.01))
    B = FILM * film * (1 - relief) + relief
    out = np.stack([nx / nz * 0.5 + 0.5, ny / nz * 0.5 + 0.5, B, np.clip((1.05 - t) / 0.8, 0, 1)], -1)
    Image.fromarray(np.clip(np.rint(out * 255), 0, 255).astype(np.uint8)).save(out_png)
    print(part, 'rivulets', drawn, 'beads', nb, 'film cover %.3f' % (film > 0.5)[cov].mean(),
          'raised %.4f' % (relief > 0.5)[cov].mean(), 'max slope %.2f' % np.hypot(nx, ny).max())


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 1)
