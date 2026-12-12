# gen_wetlighting_cs.py <in.ll> <out_spec.py> - the GTA VI wet-skin lighting response for NBA's
# deferred skin-tile lighting CS (the 9 variants; see gen_duallobe_cs.py): the _WETNESS and
# _GLOBAL_GLINTS analogues, applied together at the per-light D*V*F.
#
# GTA VI lights wet skin through a _WETNESS variant of the skin lighting PS (2c062bc42807dc97):
# the same PBR coefficients and the same texture set as the base skin PS, with a wet response
# woven into the per-light loop (~220 extra conditional selects; the light loop is bounded at
# 128), decoded from H:\Temp\skin-sss\ll\gtavi_wetness.ll. Separately, GTA VI's _GLOBAL_GLINTS
# variant (323b3764101b1296) adds ONE new constant over the base skin PS (0.75) + ~200 selects:
# a per-light glint, decoded from H:\Temp\skin-sss\ll\gtavi_glints.ll as
#   glint_c = (0.1718201 * c) * (0.75 / (x + 1.25)^1.5 + 2)
# - a power-law falloff, NOT a second GGX lobe; the one specular extra GTA VI's skin carries,
# and it complements (does not replace) the dual-lobe. The decoded x / sample weights stay
# approximate ([U]); here the glint is rebuilt on the lighting CS's own specular angle.
#
# Our equivalent, applied at the per-light D*V*F (the specular before occlusion and colour, so
# both terms feed the SSS blur like any other light):
#   D*V*F_final = D*V*F * (1 + WET_GAIN * wetness) * (1 + GLINT_K * (0.75/(s+1.25)^1.5 + 2))
# wetness = saturate((A_WET - a) * WET_SLOPE) is roughness-derived - the sweat pass
# (gen_wetskin_ps.py) pulls roughness down on wet skin, so low `a` = wet; an explicit sweat
# channel carried in the G-buffer needs player-PS plumbing and is left as a follow-up. s is the
# D chain's own saturate-clamped NoH (the specular angle; 1 = highlight-aligned).
#
# Both terms ride D*V*F because the per-light products sit behind an occlusion-merge phi whose
# shadow arm skips the D chain, so no D-chain value (roughness `a`, angle `s`) dominates the
# product block; D*V*F is the last seam the whole D chain dominates. The D chain is found
# exactly as gen_duallobe_cs.py finds it (data flow, not value numbers), so the same generator
# works on every variant; exactly one match is required, else it fails.
import re
import struct
import sys

WET_GAIN = 0.5       # specular boost on fully wet skin: spec *= 1 + this
A_WET = 0.10         # roughness^2 at/below which skin counts as wet (sweat pulls it toward ~0.01)
WET_SLOPE = 6.0      # wetness transition sharpness
GLINT_K = 0.1718201  # GTA VI's glint factor (the study's 0.1718201)
GLINT_A = 0.75       # the glint's numerator constant (the variant's one new constant)
GLINT_B = 0.0        # the glint's floor offset: 0 (2026-12-12). GTA VI's +2 applies to the one component it
                     # scales; as a multiplier on all specular it was a flat 1.38-1.44x boost, not a glint
GLINT_C = 1.25       # the glint's offset inside the power


def f(x):
    v = struct.unpack('<f', struct.pack('<f', x))[0]
    return '0x%016X' % struct.unpack('<Q', struct.pack('<d', v))[0]


def parse(path):
    d = {}
    for l in open(path, encoding='utf-8').read().splitlines():
        m = re.match(r'\s*(%\d+) = (.*?)(\s*;.*)?$', l)
        if m:
            d[m.group(1)] = m.group(2)
    return d


def sq(d, v):
    m = re.fullmatch(r'fmul fast float (%\d+), (%\d+)', d.get(v, ''))
    return m.group(1) if m and m.group(1) == m.group(2) else None


def binop(d, v, op):
    m = re.fullmatch(op + r' fast float (%\d+|[-0-9.e+x]+), (%\d+|[-0-9.e+x]+)', d.get(v, ''))
    return (m.group(1), m.group(2)) if m else None


def users(d, v):
    return [u for u, r in d.items() if re.search(re.escape(v) + r'\b', r)]


def find(d):
    # the D chain (identical walk to gen_duallobe_cs.find) -> (a, dv, noh2)
    found = []
    for mv, r in d.items():
        m = re.fullmatch(r'fadd fast float (%\d+), -1\.000000e\+00', r)
        if not m:
            continue
        a2 = m.group(1)
        a = sq(d, a2)
        if not a:
            continue
        for h in users(d, mv):
            ops = binop(d, h, 'fmul')
            if not ops or mv not in ops:
                continue
            noh2 = ops[0] if ops[1] == mv else ops[1]
            if not sq(d, noh2):
                continue
            for q in users(d, h):
                if d[q] != f'fadd fast float {h}, 1.000000e+00':
                    continue
                for sel in users(d, q):
                    if not re.fullmatch(r'select i1 %\d+, float %\d+, float ' + re.escape(q), d[sel]):
                        continue
                    for rv in users(d, sel):
                        if d[rv] != f'fdiv fast float 1.000000e+00, {sel}':
                            continue
                        for k in users(d, rv):
                            if d[k] not in (f'fmul fast float {rv}, {a}', f'fmul fast float {a}, {rv}'):
                                continue
                            for dv in users(d, k):
                                if d[dv] == f'fmul fast float {k}, {k}':
                                    found.append((a, dv, noh2))
    if len(found) != 1:
        return None
    a, dv, noh2 = found[0]
    # dv's fmul user is the per-light D*V*F (the other operand is visibility*Fresnel)
    dvf = []
    for u in users(d, dv):
        ops = binop(d, u, 'fmul')
        if ops and dv in ops:
            x = ops[0] if ops[1] == dv else ops[1]
            if x != dv:
                dvf.append((u, x, d[u]))
    if len(dvf) != 1:
        return None
    u, vf, rhs = dvf[0]
    return a, dv, u, vf, rhs, noh2


def spec(a, dv, dvf, vf, rhs, s):
    blk = [
        # wet: wetness-gated specular boost (m_wet = 1 + WET_GAIN * wetness)
        f'%wq.w0 = fsub fast float {f(A_WET)}, {a}',
        f'%wq.w1 = fmul fast float %wq.w0, {f(WET_SLOPE)}',
        f'%wq.w = call float @dx.op.unary.f32(i32 7, float %wq.w1)',
        f'%wq.g = fmul fast float %wq.w, {f(WET_GAIN)}',
        f'%wq.mw = fadd fast float %wq.g, 1.000000e+00',
        # glint: power-law specular sparkle; (x+C)^1.5 = (x+C)*sqrt(x+C) via dx.op.unary 24
        f'%wq.x0 = fadd fast float {s}, {f(GLINT_C)}',
        f'%wq.x1 = call float @dx.op.unary.f32(i32 24, float %wq.x0)',
        f'%wq.x2 = fmul fast float %wq.x0, %wq.x1',
        f'%wq.x3 = fdiv fast float {f(GLINT_A)}, %wq.x2',
        f'%wq.x4 = fadd fast float %wq.x3, {f(GLINT_B)}',
        f'%wq.k = fmul fast float %wq.x4, {f(GLINT_K)}',
        f'%wq.mg = fadd fast float %wq.k, 1.000000e+00',
        # combine both boosts and apply at D*V*F
        f'%wq.mm = fmul fast float %wq.mw, %wq.mg',
        f'{dvf} = fmul fast float %wq.s0, %wq.mm',
    ]

    def line(t):
        return r'^\s+' + re.escape(t) + r'(\s*;.*)?$'

    return [
        (line(f'{dvf} = {rhs}'), 'rename', 'wq.s0'),
        (line(f'%wq.s0 = {rhs}'), 'after', '\n'.join(blk)),
    ]


if __name__ == '__main__':
    src, out = sys.argv[1:3]
    d = parse(src)
    hit = find(d)
    if hit is None:
        sys.exit(f'{src}: wet-lighting chain not found (need exactly one D chain and its D*VF)')
    a, dv, dvf, vf, rhs, noh2 = hit
    s = sq(d, noh2)
    if not s:
        sys.exit(f'{src}: glint angle not found (noh2 {noh2} is not a square)')
    edits = spec(a, dv, dvf, vf, rhs, s)
    with open(out, 'w', encoding='utf-8') as fo:
        fo.write('# generated by gen_wetlighting_cs.py: a=%s dv=%s dvf=%s s=%s\n'
                 % (a, dv, dvf, s))
        fo.write('EDITS = ' + repr(edits) + '\n')
    print(src, 'a=%s dv=%s D*VF=%s s=%s' % (a, dv, dvf, s))