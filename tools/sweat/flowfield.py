# flowfield.py <body.obj> <out dir> [size] - per body part, the UV-space direction sweat runs (gravity projected onto the
# surface and expressed in UV), rasterised to <part>_flow.npy (H,W,4: dx, dy in image pixels per unit, coverage, world height in cm).
# Arms (the 'chest' part, A-pose) use the limb axis towards the hand: in play the arms hang down.
# Image convention: x = u*W, y = (1-v)*H (checked against the game's own streaks with flowcheck).
import os
import sys
import numpy as np


def load_obj(p):
    V, T, F, g = [], [], {}, None
    for l in open(p):
        if l.startswith('v '):
            V.append([float(x) for x in l.split()[1:4]])
        elif l.startswith('vt '):
            T.append([float(x) for x in l.split()[1:3]])
        elif l.startswith('g '):
            g = l.split()[1]
            F[g] = []
        elif l.startswith('f '):
            F[g].append([[int(y) - 1 for y in x.split('/')[:2]] for x in l.split()[1:4]])
    return np.array(V), np.array(T), {k: np.array(v) for k, v in F.items()}


def down_dir(P):
    g = np.tile([0.0, -1.0, 0.0], (len(P), 1))
    ax = np.abs(P[:, 0])
    w = np.clip((ax - 18.0) / 8.0, 0, 1)[:, None]            # shoulder -> arm blend
    limb = np.stack([np.sign(P[:, 0]) * 58.0, np.full(len(P), -37.0), np.zeros(len(P))], 1)
    limb /= np.linalg.norm(limb, axis=1, keepdims=True)
    d = g * (1 - w) + limb * w
    return d / np.linalg.norm(d, axis=1, keepdims=True)


def raster(V, T, F, size, flipv, arms):
    H = W = size
    out = np.zeros((H, W, 4))
    for tri in F:
        vi, ti = tri[:, 0], tri[:, 1]
        P = V[vi]
        uv = T[ti].copy()
        if flipv:
            uv[:, 1] = 1 - uv[:, 1]
        px = uv * [W, H]
        e1, e2 = P[1] - P[0], P[2] - P[0]
        d1, d2 = px[1] - px[0], px[2] - px[0]
        det = d1[0] * d2[1] - d1[1] * d2[0]
        if abs(det) < 1e-9:
            continue
        # dP/dx, dP/dy (x,y in pixels)
        Px = (e1 * d2[1] - e2 * d1[1]) / det
        Py = (e2 * d1[0] - e1 * d2[0]) / det
        n = np.cross(e1, e2)
        nn = np.linalg.norm(n)
        if nn < 1e-12:
            continue
        n /= nn
        c = P.mean(0, keepdims=True)
        g = down_dir(c)[0] if arms else np.array([0.0, -1.0, 0.0])
        gt = g - g.dot(n) * n
        # solve a*Px + b*Py = gt (least squares)
        A = np.stack([Px, Py], 1)
        ab, *_ = np.linalg.lstsq(A, gt, rcond=None)
        slope = np.linalg.norm(gt)
        L = np.linalg.norm(ab)
        dirv = ab / L * slope if L > 0 else ab
        x0, y0 = np.floor(px.min(0)).astype(int)
        x1, y1 = np.ceil(px.max(0)).astype(int)
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, W - 1), min(y1, H - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        q = np.stack([xs - px[0, 0], ys - px[0, 1]], -1)
        l1 = (q[..., 0] * d2[1] - q[..., 1] * d2[0]) / det
        l2 = (d1[0] * q[..., 1] - d1[1] * q[..., 0]) / det
        m = (l1 >= -1e-3) & (l2 >= -1e-3) & (l1 + l2 <= 1 + 1e-3)
        sub = out[y0:y1 + 1, x0:x1 + 1]
        sub[m, 0] = dirv[0]
        sub[m, 1] = dirv[1]
        sub[m, 2] = 1.0
        sub[m, 3] = c[0, 1]
    return out


if __name__ == '__main__':
    obj, outd = sys.argv[1:3]
    size = int(sys.argv[3]) if len(sys.argv) > 3 else 512
    flip = os.environ.get('FLIPV', '1') == '1'
    os.makedirs(outd, exist_ok=True)
    V, T, F = load_obj(obj)
    for part, f in F.items():
        fl = raster(V, T, f, size, flip, part == 'chest')
        np.save(os.path.join(outd, f'{part}_flow{"" if flip else "_noflip"}.npy'), fl)
        print(part, 'coverage', round(float(fl[..., 2].mean()), 3))
