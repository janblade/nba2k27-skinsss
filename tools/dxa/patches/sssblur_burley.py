# Burley-profile weights for NBA's screen-space skin blur (EFFECT_SUBSURFACE), CS 61e6dd5a9b520f8d and its two
# twins f12b07df778492fd / 796b4eacce554d71 (identical code, only the tile list index differs: 33 / 34 / 35).
#
# The game's blur averages Samplecount taps from a disk table with one equal weight per tap (only a depth test,
# %368), then blends blur-orig per channel with ScatterAmount * [1, Green, Blue]. Our own version (Christensen &
# Burley 2015 normalized diffusion, radial shape exp(-r/d) + exp(-r/3d), normalised to 1 at r = 0):
#   t      = |table offset|                        (the table is a unit disk; t in 0..1 of the blur radius)
#   d_c    = WIDTH * [1, Green, Blue]               (Green/Blue spread become per-channel profile widths)
#   w_c    = depthWeight * 0.5 (exp(-t/d_c) + exp(-t/(3 d_c)))
#   blur_c = (orig_c + sum w_c L_c) / (1 + sum w_c)  (separate weight sums per channel; centre tap weight 1)
#   blend  = ScatterAmount for all channels         (the colour now comes from the widths, not the blend)
# Uniform-area taps need no pdf term, and the 1/r factor of R(r) is left out so the centre tap stays the anchor;
# this is a design choice for an 8..16 tap budget, not a copy of anyone's kernel.
import math
import re
import struct

WIDTH = 0.35          # red e-fold at 35% of the blur radius; the 3d tail reaches the rim


def f(x):
    v = struct.unpack('<f', struct.pack('<f', x))[0]
    return '0x%016X' % struct.unpack('<Q', struct.pack('<d', v))[0]


NLOG2E = -1.0 / math.log(2.0)      # exp(-x) = exp2(x * NLOG2E)
CH = (('r', '%359', '%369', '%338'), ('g', '%358', '%370', '%339'), ('b', '%357', '%371', '%340'))


def line(s):
    return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'


# per-channel inverse widths, before the loop (block %55): k_c = NLOG2E / (WIDTH * spread_c)
pre = [
    '%bs.cb257 = call %dx.types.CBufRet.f32 @dx.op.cbufferLoadLegacy.f32(i32 59, %dx.types.Handle %1, i32 257)',
    '%bs.sg = extractvalue %dx.types.CBufRet.f32 %71, 2',
    '%bs.sb = extractvalue %dx.types.CBufRet.f32 %bs.cb257, 1',
    f'%bs.dr = fadd fast float {f(WIDTH)}, 0.000000e+00',
    f'%bs.dg0 = fmul fast float %bs.sg, {f(WIDTH)}',
    f'%bs.db0 = fmul fast float %bs.sb, {f(WIDTH)}',
    '%bs.dg = call float @dx.op.binary.f32(i32 35, float %bs.dg0, float 0x3F50624DE0000000)',
    '%bs.db = call float @dx.op.binary.f32(i32 35, float %bs.db0, float 0x3F50624DE0000000)',
]
for c in 'rgb':
    pre += [
        f'%bs.k{c} = fdiv fast float {f(NLOG2E)}, %bs.d{c}',
        f'%bs.k3{c} = fmul fast float %bs.k{c}, {f(1.0 / 3.0)}',
    ]

# loop header (block %337): per-channel weight sums
hdr = '\n'.join(f'%bs.w{c} = phi float [ %bs.w{c}.n, %376 ], [ 1.000000e+00, %336 ]' for c in 'rgb')

# valid tap (block %356): profile weights, weighted radiance, new sums
tap = [
    '%bs.tx = fmul fast float %346, %346',
    '%bs.ty = fmul fast float %347, %347',
    '%bs.t2 = fadd fast float %bs.tx, %bs.ty',
    '%bs.t = call float @dx.op.unary.f32(i32 24, float %bs.t2)',
]
for c in 'rgb':
    tap += [
        f'%bs.e1{c} = fmul fast float %bs.t, %bs.k{c}',
        f'%bs.e3{c} = fmul fast float %bs.t, %bs.k3{c}',
        f'%bs.x1{c} = call float @dx.op.unary.f32(i32 21, float %bs.e1{c})',
        f'%bs.x3{c} = call float @dx.op.unary.f32(i32 21, float %bs.e3{c})',
        f'%bs.p0{c} = fadd fast float %bs.x1{c}, %bs.x3{c}',
        f'%bs.p{c} = fmul fast float %bs.p0{c}, 5.000000e-01',
        f'%bs.q{c} = fmul fast float %bs.p{c}, %368',
        f'%bs.w{c}.a = fadd fast float %bs.w{c}, %bs.q{c}',
    ]

EDITS = [
    (line('%335 = icmp eq i32 %79, 0'), 'before', '\n'.join(pre)),
    (line('%342 = phi i32 [ %381, %376 ], [ 0, %336 ]'), 'after', hdr),
    (line('%368 = fsub fast float 1.000000e+00, %367'), 'after', '\n'.join(tap)),
]
# weighted radiance: %369/%370/%371 = w_c * L_c (were %368 * L_c)
for c, lv, num, _ in CH:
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
