# lut_gen.py - our own pre-integrated skin LUT (Penner & Borshukov 2011 ring integration) from published profiles:
#   deon   : d'Eon & Luebke 2007 six-Gaussian skin fit (GPU Gems 3 ch. 14), variances in mm^2
#   burley : Christensen & Burley 2015 normalized diffusion, R(r) = (e^{-r/d} + e^{-r/3d}) / (8 pi d r), per-channel d (mm)
# The ring integral uses the profile projected onto a line, P(x) = int R(sqrt(x^2 + y^2)) dy (the 1D cross-section
# of a 2D radial profile; for Gaussians this is the same Gaussian), with the chord distance 2 r sin(t/2).
#
#   python lut_gen.py fit  <game lut .npy>                      -> radius per row fitted with the d'Eon profile
#   python lut_gen.py make <out .npy> [--profile burley] [--d 1.0,0.45,0.30] [--rows rows.npy] [--size 64]
import argparse, math, sys
import numpy as np

DEON_V = np.array([0.0064, 0.0484, 0.187, 0.567, 1.99, 7.41])
DEON_W = np.array([[0.233, 0.455, 0.649], [0.100, 0.336, 0.344], [0.118, 0.198, 0.0],
                   [0.113, 0.007, 0.007], [0.358, 0.004, 0.0], [0.078, 0.0, 0.0]])


def proj_deon(x):
    # sum of normalized 1D Gaussians (projection of the 2D ones), per channel -> (len(x), 3)
    g = np.exp(-x[:, None] ** 2 / (2 * DEON_V[None])) / np.sqrt(2 * np.pi * DEON_V[None])
    return g @ DEON_W


def proj_burley(x, d):
    # P(x) = int_{-inf}^{inf} R(sqrt(x^2+y^2)) dy, numerically (y on a log grid), per channel
    out = np.zeros((len(x), 3))
    y = np.concatenate([[0.0], np.geomspace(1e-5, 60.0, 600)])
    for c in range(3):
        dc = d[c]
        r = np.sqrt(x[:, None] ** 2 + y[None] ** 2) + 1e-9
        R = (np.exp(-r / dc) + np.exp(-r / (3 * dc))) / (8 * np.pi * dc * r)
        out[:, c] = 2 * np.trapezoid(R, y, axis=1)
    return out


def ring(theta, radius, proj, n=721):
    # D(theta) = int cos+(theta + t) P(2 r sin|t/2|) dt / int P(...) dt, t in [-pi, pi]; per channel
    t = np.linspace(-np.pi, np.pi, n)
    p = proj(np.abs(2 * radius * np.sin(t / 2)))            # (n, 3)
    cosp = np.clip(np.cos(theta[:, None] + t[None]), 0, None)  # (len(theta), n)
    num = cosp @ p
    den = p.sum(0)
    return num / den[None]


def srgb_to_lin(v):
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def lin_to_srgb(v):
    v = np.clip(v, 0, 1)
    return np.where(v <= 0.0031308, v * 12.92, 1.055 * v ** (1 / 2.4) - 0.055)


def thetas(w):
    x = (np.arange(w) + 0.5) / w           # texel centres, x = 0.5 N.L + 0.5
    return np.arccos(np.clip(2 * x - 1, -1, 1))


def fit(game):
    h, w, _ = game.shape
    lin = srgb_to_lin(game)
    th = thetas(w)
    radii = np.geomspace(0.5, 400.0, 160)
    curves = [ring(th, r, proj_deon) for r in radii]
    rows = []
    for y in range(h):
        err = [np.mean((c - lin[y]) ** 2) for c in curves]
        k = int(np.argmin(err))
        rows.append((y, radii[k], err[k]))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['fit', 'make'])
    ap.add_argument('path')
    ap.add_argument('--profile', default='burley')
    ap.add_argument('--d', default='1.0,0.45,0.30')
    ap.add_argument('--rows', default=None, help='npy of per-row radius in mm (from fit)')
    ap.add_argument('--size', type=int, default=64)
    a = ap.parse_args()
    if a.mode == 'fit':
        game = np.load(a.path)
        rows = fit(game)
        np.save(a.path.replace('.npy', '_rows.npy'), np.array([r for _, r, _ in rows]))
        for y, r, e in rows[::4] + [rows[-1]]:
            print(f'row {y:2}: radius {r:8.2f} mm  rms {math.sqrt(e):.4f}')
        print('overall rms (linear):', math.sqrt(np.mean([e for *_, e in rows])))
        return
    d = np.array([float(v) for v in a.d.split(',')])
    proj = proj_deon if a.profile == 'deon' else (lambda x: proj_burley(x, d))
    rows = np.load(a.rows)
    if len(rows) != a.size:  # resample the radius curve (log space) to the output height
        rows = np.exp(np.interp(np.linspace(0, len(rows) - 1, a.size), np.arange(len(rows)), np.log(rows)))
    th = thetas(a.size)
    lut = np.stack([ring(th, r, proj) for r in rows])        # (size, size, 3) linear
    np.save(a.path, lin_to_srgb(lut).astype(np.float32))
    print('wrote', a.path, lut.shape)


if __name__ == '__main__':
    main()
