# sweatgen.py <part> <guide rgba png> <flow npy> <out png> [seed]
# Our own sweat-streak map for NBA 2K27's player skin (face / chest(arms) / legs), same packing as the game's:
#   RG = tangent-space normal xy * 0.5 + 0.5   (nx = -dH/dx, ny = +dH/dy, image y down; checked against the game's maps)
#   B  = wet strength once revealed: film-only texels <= 0.3 (gloss), beads / rivulets 0.3 + 0.7 * strength.
#        The stock shader blends gloss and the sweat normal by B; ours uses B <= 0.3 for gloss, the rest for relief.
#   A  = reveal order: a texel shows once the player's sweat level > 1.05 - 0.8 * A (so A = (1.05 - t) / 0.8)
# Model (physical, our design):
#   - beads nucleate where sweat glands are dense (the guide's alpha, heavily blurred, says where the game wants sweat);
#   - each bead is a spherical cap (contact angle ~50 deg on skin + sebum) that grows over the match;
#   - a bead runs once its radius beats a slope-dependent pinning limit (contact-angle hysteresis); runners follow the
#     surface gravity field from the real mesh (flowfield.py), meander, sweep up the small beads in their way, lose
#     volume to a thin rivulet behind them, shed residue beads along it and stop in a pooled end drop;
#   - timing: beads first (cores, then growth), trails extend downwards as the level rises; a faint damp film late.
# Game-derived inputs (guide, flow) stay out of repos; so does the output.
import sys
import numpy as np
from PIL import Image
from npimg import gauss

PARTS = {   # texels per cm at 1024, bead density per cm2 of full-emission skin, runner chance scale, film strength
    'face':  dict(tpc=22.5, dens=12.0, run=0.85, film=0.30, maxlen_cm=6.5),
    'chest': dict(tpc=9.4,  dens=5.0, run=0.6, film=0.26, maxlen_cm=10.0),
    'legs':  dict(tpc=11.3, dens=3.0, run=0.55, film=0.22, maxlen_cm=12.0),
}
SIZE = 1024
THETA_BEAD = np.radians(30.0)    # G-buffer has one normal for diffuse and specular: keep the relief
# gentle, or the skin itself looks lumpy (v2 at 34/24 deg read as melted wax); low roughness still makes it sparkle
THETA_TRAIL = np.radians(32.0)   # v5: 13/9 and 19/16 read flat in game: a rivulet only glints where its cross-section
# normal faces the light, so the normal range (contact angle) matters more than width


def cap_profile(d, a, theta):
    """height of a spherical cap of base radius a and contact angle theta at distance d (same units)."""
    R = a / np.sin(theta)
    h0 = R * (1 - np.cos(theta))
    z = np.sqrt(np.maximum(R * R - d * d, 0)) - (R - h0)
    return np.where(d < a, np.maximum(z, 0), 0)


class Canvas:
    def __init__(self, n):
        self.H = np.zeros((n, n))           # height in texels
        self.T = np.full((n, n), 9.0)       # appear time (sweat level)
        self.B = np.zeros((n, n))
        self.n = n

    def stamp(self, x, y, a, theta, t0, grow, fid):
        # B of relief texels = 0.3 + 0.7 * feature id (one id per bead / per runner with its trail and drops); our shader
        # keeps a different subset of ids per player (the game's map is shared by every player)
        strength = 0.3 + 0.7 * fid
        """bead / trail sample of base radius a (texels) at (x, y); appears at t0, rim grows out by `grow` levels."""
        r = int(np.ceil(a + 1.5))
        x0, x1 = max(int(x) - r, 0), min(int(x) + r + 1, self.n)
        y0, y1 = max(int(y) - r, 0), min(int(y) + r + 1, self.n)
        if x1 <= x0 or y1 <= y0:
            return
        ys, xs = np.mgrid[y0:y1, x0:x1]
        d = np.hypot(xs + 0.5 - x, ys + 0.5 - y)
        h = cap_profile(d, a, theta)
        inside = d < a + 0.75
        t = t0 + grow * np.clip(d / max(a, 1e-3), 0, 1.2) ** 2
        sl = (slice(y0, y1), slice(x0, x1))
        self.H[sl] = np.maximum(self.H[sl], h)
        self.T[sl] = np.where(inside, np.minimum(self.T[sl], t), self.T[sl])
        self.B[sl] = np.where(inside & (self.B[sl] <= 0.3), strength, self.B[sl])


def bilinear(f, x, y):
    n = f.shape[0]
    x = min(max(x - 0.5, 0), n - 1.001)
    y = min(max(y - 0.5, 0), n - 1.001)
    i, j = int(y), int(x)
    fy, fx = y - i, x - j
    return (f[i, j] * (1 - fx) * (1 - fy) + f[i, j + 1] * fx * (1 - fy)
            + f[i + 1, j] * (1 - fx) * fy + f[i + 1, j + 1] * fx * fy)


def main(part, guide_png, flow_npy, out_png, seed=1):
    P = PARTS[part]
    rng = np.random.default_rng(seed)
    tpc = P['tpc']
    mm = tpc / 10.0                                        # texels per mm
    g = np.array(Image.open(guide_png).convert('RGBA')).astype(np.float64) / 255
    if g.shape[0] != SIZE:
        g = np.array(Image.fromarray((g * 255).astype(np.uint8)).resize((SIZE, SIZE), Image.BILINEAR)) / 255.0
    fl = np.load(flow_npy)
    k = SIZE // fl.shape[0]
    fl = np.repeat(np.repeat(fl, k, 0), k, 1)
    cov = gauss(fl[..., 2], 1.0) > 0.5                      # inside a UV island
    fx = gauss(fl[..., 0], 6.0)
    fy = gauss(fl[..., 1], 6.0)
    slope = np.hypot(fx, fy)
    fl_n = np.maximum(slope, 1e-6)
    dx, dy = fx / fl_n, fy / fl_n

    # emission: where the game puts sweat, broadened (glands are everywhere there, streak lines are only its art)
    E = gauss(g[..., 3], 0.9 * tpc)
    E = np.clip(E / max(np.quantile(E[cov], 0.995), 1e-6), 0, 1) * cov
    E = E ** 0.8
    if part == 'face':   # glands and pooling: forehead / temples / upper lip carry most of it
        yw = gauss(fl[..., 3], 2.0)
        fore = np.clip((yw - 66.0) / 6.0, 0, 1)
        lip = np.exp(-((yw - 56.5) / 1.6) ** 2)
        E = E * (0.35 + 0.65 * np.maximum(fore, 0.8 * lip))

    cv = Canvas(SIZE)
    area_cm2 = (E.sum()) / (tpc * tpc)
    nb = int(P['dens'] * area_cm2)
    # rejection-sample bead sites with a minimum spacing (glands are not clumped)
    cell = 3
    occ = {}
    beads = []
    tries = 0
    while len(beads) < nb and tries < nb * 40:
        tries += 1
        x, y = rng.uniform(0, SIZE, 2)
        e = E[int(y), int(x)]
        if rng.random() > e:
            continue
        a = float(np.clip(rng.lognormal(np.log(0.45), 0.55), 0.15, 2.2)) * mm   # base radius, texels
        key = (int(x) // cell, int(y) // cell)
        if any(occ.get((key[0] + i, key[1] + j)) for i in (-1, 0, 1) for j in (-1, 0, 1)):
            continue
        occ[key] = True
        t0 = float(np.clip(0.22 + 0.55 * (1 - e) + rng.normal(0, 0.10), 0.2, 0.98))
        beads.append([x, y, a, t0, e, True])
    beads = np.array(beads, dtype=object)

    # spatial hash for sweeping
    grid = {}
    for i, b in enumerate(beads):
        grid.setdefault((int(b[0]) // 8, int(b[1]) // 8), []).append(i)

    maxlen = P['maxlen_cm'] * tpc
    runners = 0
    order = rng.permutation(len(beads))
    for i in order:
        x, y, a, t0, e, alive = beads[i]
        if not alive:
            continue
        s = bilinear(slope, x, y)
        # pinning: bigger beads on steeper skin let go; sweat-heavy areas feed beads until they do
        a_crit = (1.15 * mm) / (0.35 + s) * (1.0 / P['run'])
        a_eff = a * (1 + 0.9 * e)
        if a_eff < a_crit or rng.random() < 0.35:
            continue
        runners += 1
        rid = float(rng.uniform(0.03, 0.97))
        beads[i][5] = False
        V = (a_eff / mm) ** 3                                 # volume ~ r^3, in mm^3 units
        V0 = V
        ang = 0.0
        L = 0.0
        t_start = t0 + 0.08
        px, py = x, y
        pts = []
        step = 0.6
        while L < maxlen and V > 0.05 * V0 + 0.02:
            if not cov[min(int(py), SIZE - 1), min(int(px), SIZE - 1)]:
                break
            s = bilinear(slope, px, py)
            if s < 0.12:                                     # nearly flat: it pools here
                break
            ang += rng.normal(0, 0.10) - 0.08 * ang          # meander, damped
            ux, uy = bilinear(dx, px, py), bilinear(dy, px, py)
            ca, sa = np.cos(ang), np.sin(ang)
            ux, uy = ux * ca - uy * sa, ux * sa + uy * ca
            px, py = px + ux * step, py + uy * step
            L += step
            w = 0.55 * mm * (V ** (1 / 3)) * (0.75 + 0.25 * np.sin(L / (3.2 * mm) + i))   # rivulet half-width, pinches
            V -= 0.0065 * (w / mm) * (step / mm)            # volume left behind in the film
            pts.append((px, py, w, L))
            # sweep up beads in the path
            for key in ((int(px) // 8 + a_, int(py) // 8 + b_) for a_ in (-1, 0, 1) for b_ in (-1, 0, 1)):
                for j in grid.get(key, ()):
                    bj = beads[j]
                    if bj[5] and np.hypot(bj[0] - px, bj[1] - py) < w + bj[2]:
                        bj[5] = False
                        V += (bj[2] / mm) ** 3
        if not pts:
            continue
        Ltot = pts[-1][3]
        for (qx, qy, w, l) in pts[::1]:
            tt = t_start + 0.38 * (l / max(Ltot, 1)) * min(1.0, Ltot / maxlen + 0.4)
            cv.stamp(qx, qy, min(max(w, 1.6), 2.4 * mm), THETA_TRAIL, tt, 0.05, rid)   # >= ~2.6 texels wide: thinner reads as a line, not water
        # residue beads shed along the trail (rivulet break-up)
        nres = int(Ltot / (2.2 * mm))
        for _ in range(nres):
            l = rng.uniform(0, Ltot)
            q = pts[min(int(l / step), len(pts) - 1)]
            off = rng.normal(0, 0.6) * q[2]
            nx_, ny_ = -bilinear(dy, q[0], q[1]), bilinear(dx, q[0], q[1])
            tt = t_start + 0.38 * l / max(Ltot, 1) + 0.05
            cv.stamp(q[0] + nx_ * off, q[1] + ny_ * off, min(q[2] * rng.uniform(0.6, 1.2), 1.2 * mm), THETA_BEAD, tt, 0.04, rid)
        # the pooled drop at the end (and a smaller lead drop just above it)
        ex, ey, ew, _ = pts[-1]
        a_end = min(0.62 * mm * max(V, 0.1) ** (1 / 3) + ew, 2.8 * mm)
        t_end = t_start + 0.38 * min(1.0, Ltot / maxlen + 0.4)
        cv.stamp(ex, ey, a_end, THETA_BEAD, t_end, 0.06, rid)
        # origin bead stays (wider, it keeps feeding)
        cv.stamp(x, y, a * 1.15, THETA_BEAD, t0, 0.10, rid)

    for b in beads:
        if b[5]:
            cv.stamp(b[0], b[1], b[2], THETA_BEAD, b[3], 0.16, float(rng.uniform(0.03, 0.97)))

    # late, faint damp film over the sweatiest skin (no relief: gloss only)
    film = P['film'] * np.clip((E - 0.2) / 0.45, 0, 1) ** 0.7
    t_film = 0.62 + 0.30 * (1 - E)
    fm = (film > 0.01) & (cv.B < film) & (cv.B <= 0.3)
    cv.B[fm] = film[fm]
    cv.T[fm] = np.minimum(cv.T[fm], t_film[fm])

    Hs = gauss(cv.H, 0.7)
    gxh = (np.roll(Hs, -1, 1) - np.roll(Hs, 1, 1)) * 0.5
    gyh = (np.roll(Hs, -1, 0) - np.roll(Hs, 1, 0)) * 0.5
    n = np.stack([-gxh, gyh, np.ones_like(Hs)], -1)
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    A = np.clip((1.05 - cv.T) / 0.8, 0, 1)
    A[cv.T > 1.04] = 0
    B = np.clip(cv.B, 0, 1)
    out = np.zeros((SIZE, SIZE, 4))
    out[..., 0] = n[..., 0] * 0.5 + 0.5
    out[..., 1] = n[..., 1] * 0.5 + 0.5
    out[..., 2] = B
    out[..., 3] = A
    out[~cov] = (0.5, 0.5, 0.0, 0.0)
    out[..., 2] = np.where(out[..., 3] > 0, out[..., 2], 0.0)
    Image.fromarray(np.clip(np.rint(out * 255), 0, 255).astype(np.uint8)).save(out_png)
    print(part, 'beads', len(beads), 'runners', runners, 'texels wet', round(float((A > 0).mean()), 4),
          'A q', np.quantile(A[A > 0], [0.1, 0.5, 0.9]).round(3) if (A > 0).any() else '-')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]) if len(sys.argv) > 5 else 1)
