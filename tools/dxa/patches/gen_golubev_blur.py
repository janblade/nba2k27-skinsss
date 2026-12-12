# gen_golubev_blur.py <in.ll> <out_spec.py> - Golubev importance-sampled Burley diffusion for NBA's
# screen-space skin blur (EFFECT_SUBSURFACE), CS 61e6dd5a9b520f8d and its two twins f12b07df778492fd /
# 796b4eacce554d71 (identical code, only the tile list index differs: 33 / 34 / 35).
#
# Replaces sssblur_burley.py (kept for rollback). Same anchors, same per-channel weight sums and
# normalisation; what changes is WHERE the taps land and WHAT corrects them:
#
#   The game's taps sit at uniform disk-table offsets (area-uniform). Golubev 2018 ("Efficient
#   Screen-Space Subsurface Scattering Using Burley's Normalized Diffusion", the sampling of Game
#   A's resolve) draws each tap's radius from the inverse CDF of the profile instead, keeping the
#   table's direction (already TEA-rotated):
#     u   = (i + 0.5) / N                                   (N = the sample count, cb259[2])
#     g   = 1 + 4u(2u + sqrt(1 + 4u^2))
#     n   = g^(-1/3)                                        (exp2(-log2(g)/3))
#     c   = 1 + n + 1/n                                     (g*n^2 = g^(1/3) = 1/n)
#     r   = 2.0794415*(log2(c) - log2(u)) - 4.158883        (GTA VI's constants, S = 1)
#     s_i = r(u_i) / r(u_0)                                 (tap 0 at the full radius; s_i <= 1)
#   The tap offset becomes (table offset / |table offset|) * s_i, so the radius is the sampled one
#   and the direction is the table's.
#
#   Weights. With the area measure dA = 2*pi*t dt, an estimator weight is P_c(t) * t / q(t), q the
#   radial sampling density. q(s_i) = r_0 / |dr/du|(u_i), so the correction factor is
#     f_i = s_i * |dr/du|(u_i) * r_0^-1,   w_c,i = depth * P_c(s_i) * f_i
#   with the same per-channel Burley profile P_c(t) = 0.5*(exp(-t/d_c) + exp(-t/(3 d_c))),
#   d_c = WIDTH * [1, Green, Blue] of the blur radius. For uniform-area taps f_i degenerates to a
#   constant and this is sssblur_burley back; here it keeps the mean of the area-measured profile
#   while concentrating the samples where the profile has its mass (lower variance at 8..24 taps).
#   The per-channel weight sums and the final division are unchanged, so the centre tap stays the
#   anchor (weight 1) and ScatterDistance/ScatterAmount keep their meaning.
#
#   r_0 and u_0 are per pixel (N is a per-pixel constant); the rest is per tap. All primitives are
#   the shader's own: sqrt (unary 24), log2 (23), exp2 (21), FAbs (6), FMax (binary 35).
import math
import re
import struct
import sys

WIDTH = 0.35          # red e-fold at 35% of the blur radius (as sssblur_burley.py)
G_A = 3.0 * math.log(2.0)          # 2.0794415...
G_B = 2.0 * G_A                    # 4.158883...
NLOG2E = -1.0 / math.log(2.0)      # exp(-x) = exp2(x * NLOG2E)
THIRD = 1.0 / 3.0
EPS = 1.0e-4                       # |offset| floor for the direction divide
CH = (('r', '%359', '%369'), ('g', '%358', '%370'), ('b', '%357', '%371'))


def f(x):
    v = struct.unpack('<f', struct.pack('<f', x))[0]
    return '0x%016X' % struct.unpack('<Q', struct.pack('<d', v))[0]


def line(s):
    return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'


def rad_chain(p, u):
    """The inverse-CDF radius r and the weight factor f, for the uniform value `u` and prefix `p`.
    Emits (lines, r_name, f_name)."""
    L = [
        f'%{p}u2 = fmul fast float {u}, {u}',
        f'%{p}u4 = fmul fast float %{p}u2, {f(4.0)}',
        f'%{p}sq = fadd fast float %{p}u4, 1.000000e+00',
        f'%{p}rt = call float @dx.op.unary.f32(i32 24, float %{p}sq)',
        f'%{p}d2 = fmul fast float {u}, {f(2.0)}',
        f'%{p}inn = fadd fast float %{p}d2, %{p}rt',
        f'%{p}m = fmul fast float %{p}u4, %{p}inn',
        f'%{p}g = fadd fast float %{p}m, 1.000000e+00',
        # g' = 16u + 4rt + 16u^2/rt
        f'%{p}g1 = fmul fast float {u}, {f(16.0)}',
        f'%{p}g2 = fmul fast float %{p}rt, {f(4.0)}',
        f'%{p}g3n = fmul fast float %{p}u4, {f(4.0)}',
        f'%{p}g3 = fdiv fast float %{p}g3n, %{p}rt',
        f'%{p}gpa = fadd fast float %{p}g1, %{p}g2',
        f'%{p}gpb = fadd fast float %{p}gpa, %{p}g3',
        # n = g^(-1/3)
        f'%{p}lg = call float @dx.op.unary.f32(i32 23, float %{p}g)',
        f'%{p}nl = fmul fast float %{p}lg, {f(-THIRD)}',
        f'%{p}n = call float @dx.op.unary.f32(i32 21, float %{p}nl)',
        # c = 1 + n + 1/n
        f'%{p}in2 = fdiv fast float 1.000000e+00, %{p}n',
        f'%{p}ca = fadd fast float 1.000000e+00, %{p}in2',
        f'%{p}cb = fadd fast float %{p}ca, %{p}n',
        # r = A*(log2(c) - log2(u)) - B   (GTA VI's written form; the 4 lives in B)
        f'%{p}lc = call float @dx.op.unary.f32(i32 23, float %{p}cb)',
        f'%{p}lu = call float @dx.op.unary.f32(i32 23, float {u})',
        f'%{p}lr = fsub fast float %{p}lc, %{p}lu',
        f'%{p}ra = fmul fast float %{p}lr, {f(G_A)}',
        f'%{p}rb = fsub fast float %{p}ra, {f(G_B)}',
    ]
    return L


def tap_rad(p):
    """Per tap: the radius from the loop counter %342 and the weight factor f. Needs %gb.un (1/N)
    and %gb.r0i (1/r_0) from the pre block."""
    L = [
        # u = (i + 0.5) / N
        '%gb.ui = sitofp i32 %342 to float',
        '%gb.uih = fadd fast float %gb.ui, 5.000000e-01',
        '%gb.u = fmul fast float %gb.uih, %gb.un',
    ]
    L += rad_chain('gb.', '%gb.u')
    L += [
        # s = r * r_0^-1
        '%gb.s = fmul fast float %gb.rb, %gb.r0i',
        # dr/du = 3*(c'/c - 1/u);  c' = (g'/3)*n^2*(1-n^2)
        '%gb.n2 = fmul fast float %gb.n, %gb.n',
        '%gb.n2b = fsub fast float 1.000000e+00, %gb.n2',
        '%gb.cp1 = fmul fast float %gb.gpb, %gb.n2',
        '%gb.cp2 = fmul fast float %gb.cp1, %gb.n2b',
        '%gb.cp3 = fmul fast float %gb.cp2, ' + f(THIRD),
        '%gb.r1 = fdiv fast float %gb.cp3, %gb.cb',
        '%gb.r2 = fdiv fast float 1.000000e+00, %gb.u',
        '%gb.r3 = fsub fast float %gb.r1, %gb.r2',
        '%gb.du = fmul fast float %gb.r3, 3.000000e+00',
        '%gb.ad = call float @dx.op.unary.f32(i32 6, float %gb.du)',
        # f = s * |dr/du| * r_0^-1
        '%gb.f0 = fmul fast float %gb.s, %gb.ad',
        '%gb.f = fmul fast float %gb.f0, %gb.r0i',
        # the tap direction: table offset / max(|offset|, EPS), scaled by s
        '%gb.tx = fmul fast float %346, %346',
        '%gb.ty = fmul fast float %347, %347',
        '%gb.t2 = fadd fast float %gb.tx, %gb.ty',
        '%gb.tt = call float @dx.op.unary.f32(i32 24, float %gb.t2)',
        f'%gb.ts = call float @dx.op.binary.f32(i32 35, float %gb.tt, float {f(EPS)})',
        '%gb.dx = fdiv fast float %346, %gb.ts',
        '%gb.dy = fdiv fast float %347, %gb.ts',
        '%gb.dxs = fmul fast float %gb.dx, %gb.s',
        '%gb.dys = fmul fast float %gb.dy, %gb.s',
    ]
    return L


def pre_block():
    """Per pixel: 1/N, u_0 = 0.5/N, r_0 and its inverse, and the per-channel profile widths."""
    L = [
        '%gb.un = fdiv fast float 1.000000e+00, %78',
        '%gb.u0h = fmul fast float %gb.un, 5.000000e-01',
    ]
    L += rad_chain('g0.', '%gb.u0h')
    L += [
        '%gb.r0i = fdiv fast float 1.000000e+00, %g0.rb',
        # the profile widths, as sssblur_burley.py has them
        '%bs.cb257 = call %dx.types.CBufRet.f32 @dx.op.cbufferLoadLegacy.f32(i32 59, %dx.types.Handle %1, i32 257)',
        '%bs.sg = extractvalue %dx.types.CBufRet.f32 %71, 2',
        '%bs.sb = extractvalue %dx.types.CBufRet.f32 %bs.cb257, 1',
        f'%bs.dr = fadd fast float {f(WIDTH)}, 0.000000e+00',
        f'%bs.dg0 = fmul fast float %bs.sg, {f(WIDTH)}',
        f'%bs.db0 = fmul fast float %bs.sb, {f(WIDTH)}',
        f'%bs.dg = call float @dx.op.binary.f32(i32 35, float %bs.dg0, float {f(1.0 / 128.0)})',
        f'%bs.db = call float @dx.op.binary.f32(i32 35, float %bs.db0, float {f(1.0 / 128.0)})',
    ]
    for c in 'rgb':
        L += [
            f'%bs.k{c} = fdiv fast float {f(NLOG2E)}, %bs.d{c}',
            f'%bs.k3{c} = fmul fast float %bs.k{c}, {f(THIRD)}',
        ]
    return L


def tap_block():
    """After %368 (the depth weight): the profile weights at the sampled radius and the new sums."""
    L = []
    for c in 'rgb':
        L += [
            f'%bs.e1{c} = fmul fast float %gb.s, %bs.k{c}',
            f'%bs.e3{c} = fmul fast float %gb.s, %bs.k3{c}',
            f'%bs.x1{c} = call float @dx.op.unary.f32(i32 21, float %bs.e1{c})',
            f'%bs.x3{c} = call float @dx.op.unary.f32(i32 21, float %bs.e3{c})',
            f'%bs.p0{c} = fadd fast float %bs.x1{c}, %bs.x3{c}',
            f'%bs.p{c} = fmul fast float %bs.p0{c}, 5.000000e-01',
            f'%bs.w1{c} = fmul fast float %bs.p{c}, %gb.f',
            f'%bs.q{c} = fmul fast float %bs.w1{c}, %368',
            f'%bs.w{c}.a = fadd fast float %bs.w{c}, %bs.q{c}',
        ]
    return L


EDITS = [
    (line('%335 = icmp eq i32 %79, 0'), 'before', '\n'.join(pre_block())),
    # the loop header (block %337): per-channel weight sums, centre tap weight 1
    (line('%342 = phi i32 [ %381, %376 ], [ 0, %336 ]'), 'after',
     '\n'.join(f'%bs.w{c} = phi float [ %bs.w{c}.n, %376 ], [ 1.000000e+00, %336 ]' for c in 'rgb')),
    # the sampled radius, the weight factor and the tap direction, before the offsets are scaled
    (line('%347 = extractvalue %dx.types.CBufRet.f32 %345, 1'), 'after', '\n'.join(tap_rad('gb.'))),
    (line('%348 = fmul fast float %346, %76'), 'replace', '%348 = fmul fast float %gb.dxs, %76'),
    (line('%349 = fmul fast float %347, %76'), 'replace', '%349 = fmul fast float %gb.dys, %76'),
    # the profile weights at the sampled radius (block %356, after the depth test)
    (line('%368 = fsub fast float 1.000000e+00, %367'), 'after', '\n'.join(tap_block())),
]
# weighted radiance: %369/%370/%371 = w_c * L_c (were %368 * L_c)
for c, lv, num in CH:
    EDITS += [
        (line(f'{num} = fmul fast float %368, {lv}'), 'replace', f'{num} = fmul fast float %bs.q{c}, {lv}'),
    ]
EDITS += [
    # merge after the tap (block %376) and after the loop (block %384)
    (line('%380 = phi float [ %341, %337 ], [ %375, %356 ]'), 'after',
     '\n'.join(f'%bs.w{c}.n = phi float [ %bs.w{c}, %337 ], [ %bs.w{c}.a, %356 ]' for c in 'rgb')),
    (line('%388 = phi float [ 1.000000e+00, %55 ], [ %380, %383 ]'), 'after',
     '\n'.join(f'%bs.f{c} = phi float [ 1.000000e+00, %55 ], [ %bs.w{c}.n, %383 ]' for c in 'rgb')),
    # normalise per channel
    (line('%389 = fdiv fast float %385, %388'), 'replace', '%389 = fdiv fast float %385, %bs.fr'),
    (line('%390 = fdiv fast float %386, %388'), 'replace', '%390 = fdiv fast float %386, %bs.fg'),
    (line('%391 = fdiv fast float %387, %388'), 'replace', '%391 = fdiv fast float %387, %bs.fb'),
    # blend: ScatterAmount for every channel (Green/Blue now act as widths)
    (line('%400 = fmul fast float %397, %394'), 'replace', '%400 = fmul fast float %397, 1.000000e+00'),
    (line('%403 = fmul fast float %402, %395'), 'replace', '%403 = fmul fast float %402, 1.000000e+00'),
]

if __name__ == '__main__':
    src, out = sys.argv[1:3]
    with open(out, 'w', encoding='utf-8') as fo:
        fo.write('# generated by gen_golubev_blur.py: Golubev importance-sampled Burley diffusion\n')
        fo.write('EDITS = ' + repr(EDITS) + '\n')
    print(src, 'ok')
