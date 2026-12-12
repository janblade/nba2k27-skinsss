# gen_transmission_cs.py <in.ll> <out_spec.py> - Burley slab transmittance + wrapped back-light for
# NBA's deferred skin-tile lighting CS (the 9 variants; see gen_duallobe_cs.py). The same term as
# eaa2_transmission.py (Christensen & Burley 2015 slab transmittance, Jimenez et al. 2010 wrapped
# back-light), moved from the forward crowd PS to the deferred per-light diffuse: every tile light's
# diffuse contribution gains
#   diff_c += STRENGTH * T_c * back * falloff * lightColour_c * curve_c
#   T_c    = 0.25 * (exp(-D/l_c) + 3 exp(-D/(3 l_c)))     l = L_MFP [mm], red travels furthest
#   back   = saturate((W - N.L) / (1 + W))                W = 0: lights behind the surface only
#   curve_c = the game's own per-channel diffuse curve of this light (the factor its front
#            diffuse carries), so the transmitted light is scaled like the skin's diffuse
# Ordinary lights only (gate): in shape a the N.L merge phi P has three arms - saturate(N.L) for
# ordinary lights, an area-light form factor for type-3 (area) lights, 0 for a degenerate area
# light. The falloff Q (which holds the distance falloff, the spot cone and the screen-space
# shadow) is only meaningful for area lights together with their form factor, so a second phi
# with the same incoming blocks (1 on the N.L arm, 0 on the others) gates the term to ordinary
# lights. Shape b (no merge) has no area-light path; the gate is 1 there.
# 2026-12-12 in-game A/B: the first version (no curve, d from %2190, W = 0.3, STRENGTH 1) blew skin
# out to white: summed over up to 128 tile lights, unshadowed, it outweighed the front lighting.
# %2190 is not a thickness: each curve is FMax(X_c * %2190, %2190), i.e. the game's diffuse
# scale. There is no thickness in the G-buffer, so D is a fixed slab depth.
# Applied at the per-light diffuse products (before the game's cutoff select and the tile
# accumulation), so the transmission feeds the SSS blur like any other diffuse light.
#
# Found by data flow, not by value numbers (the nine variants differ in numbering and in how
# they merge N.L - two shapes are accepted, and the diffuse products validate the choice):
#   shape a: attn = P * Q; P = phi [_,_], [_,_], [0.0,_] (an N.L merge with a zero arm),
#            Q = Z^2 * Y (the squared distance falloff)
#   shape b: attn = falloff * Saturate(Dot3) directly (no merge phi)
#   nl      = the Dot3 behind the Saturate (front N.L; the term wraps -N.L instead)
#   curve_c = the per-channel diffuse curve, FMax(X_c * k, k) (k, its floor, must be one value
#             shared by the three channels - it validates the match)
#   colour  = K * extract(S, 0/1/2) with S a bufferLoad (the light's intensity x colour)
#   seam    = the three per-light diffuse products U*C; the channel is whichever of C or U's
#             operand carries a colour (the game associates R/G and B differently)
# The term rides the FALLOFF alone (back-lighting replaces N.L; the front N.L factor would
# cancel the wrap). Exactly one validated combination is required, else the generator fails.
import math
import re
import struct
import sys

D = 3.0                          # mm: fixed slab depth (no thickness in the G-buffer)
L_MFP = (1.0, 0.45, 0.30)        # mm: red travels furthest
W = 0.0                          # back-light wrap (0: no front light transmits)
STRENGTH = 0.5                   # first value after the A/B; tune in game
T = [0.25 * (math.exp(-D / l) + 3.0 * math.exp(-D / (3.0 * l))) for l in L_MFP]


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


def lines_of(path):
    lo = {}
    for i, l in enumerate(open(path, encoding='utf-8').read().splitlines()):
        m = re.match(r'\s*(%\d+) = ', l)
        if m:
            lo[m.group(1)] = i
    return lo


def sq(d, v):
    m = re.fullmatch(r'fmul fast float (%\d+), (%\d+)', d.get(v, ''))
    return m.group(1) if m and m.group(1) == m.group(2) else None


def binop(d, v, op):
    m = re.fullmatch(op + r' fast float (%\d+|[-0-9.e+x]+), (%\d+|[-0-9.e+x]+)', d.get(v, ''))
    return (m.group(1), m.group(2)) if m else None


def users(d, v):
    return [u for u, r in d.items() if re.search(re.escape(v) + r'\b', r)]


def fmax_floor(d, v):
    m = re.fullmatch(r'call float @dx\.op\.binary\.f32\(i32 35, float %\d+, float (%\d+)\)', d.get(v, ''))
    return m.group(1) if m else None


SAT = r'call float @dx\.op\.unary\.f32\(i32 7, float (%\d+)\)'
PHI0 = (r'phi float \[ %\d+, %\d+ \], \[ %\d+, %\d+ \], \[ 0\.000000e\+00, %\d+ \]')
PHI0_IN = (r'phi float \[ (%\d+), %\d+ \], \[ (%\d+), %\d+ \], \[ 0\.000000e\+00, %\d+ \]')


def find(d):
    # (1)+(2) the per-light N.L * falloff factor, and the two pieces of it:
    #   shape a: attn = P * Q; P = 0.0-merge phi whose arm is Saturate(Dot3); Q = Z^2 * Y
    #            (one variant family merges the N.L through the phi)
    #   shape b: attn = falloff * Saturate(Dot3) directly (the other family has no merge phi)
    # Each candidate is (attn, falloff, nl); step (4) validates against the diffuse products.
    attn_cands = []
    for v, r in d.items():
        ops = binop(d, v, 'fmul')
        if not ops:
            continue
        p, q = ops
        if re.fullmatch(PHI0, d.get(p, '')):
            qops = binop(d, q, 'fmul')
            if qops and (sq(d, qops[0]) or sq(d, qops[1])):
                m = re.fullmatch(PHI0_IN, d[p])
                nl = None
                for inc in (m.group(1), m.group(2)):
                    mi = re.fullmatch(SAT, d.get(inc, ''))
                    if mi and d.get(mi.group(1), '').startswith('call float @dx.op.dot3.f32'):
                        nl = mi.group(1)
                        break
                if nl:
                    attn_cands.append((v, q, nl, p, inc))
        for s, o in ((p, q), (q, p)):
            mi = re.fullmatch(SAT, d.get(s, ''))
            if mi and d.get(mi.group(1), '').startswith('call float @dx.op.dot3.f32') \
                    and re.fullmatch(r'%\d+', o) and binop(d, o, 'fmul'):
                attn_cands.append((v, o, mi.group(1), None, None))
                break
    if not attn_cands:
        return None

    # (3) light colour: K * extract(S, i) for i = 0, 1, 2, one shared K, S = a bufferLoad
    # (the light record - the ambient base also has a K*extract(x, 0/1/2) shape, so the source
    #  must be the light buffer, and step (4) validates the choice against the diffuse products)
    colour_cands = []
    for e0, r0 in d.items():
        m0 = re.fullmatch(r'extractvalue %dx\.types\.ResRet\.f32 (%\d+), 0', r0)
        if not m0:
            continue
        s = m0.group(1)
        if not d.get(s, '').startswith('call %dx.types.ResRet.f32 @dx.op.bufferLoad.f32'):
            continue
        e1 = e2 = None
        for vv, rr in d.items():
            if rr == f'extractvalue %dx.types.ResRet.f32 {s}, 1':
                e1 = vv
            elif rr == f'extractvalue %dx.types.ResRet.f32 {s}, 2':
                e2 = vv
        if e1 is None or e2 is None:
            continue
        cs, ok = [], True
        for e in (e0, e1, e2):
            got = None
            for u in users(d, e):
                ops = binop(d, u, 'fmul')
                if ops and e in ops:
                    other = ops[0] if ops[1] == e else ops[1]
                    if re.fullmatch(r'%\d+', other):
                        got = (u, other)
                        break
            if not got:
                ok = False
                break
            cs.append(got)
        if ok and cs[0][1] == cs[1][1] == cs[2][1]:
            colour_cands.append((cs[0][0], cs[1][0], cs[2][0]))

    # (4) the three per-light diffuse products + the thin value (FMax floor of the curves);
    # validated per (attn, colours) candidate - the first combination that yields all three wins
    for attn, falloff, nl, phi, nl_arm in attn_cands:
        for colours in colour_cands:
            finals = []          # (channel, u, w, w_rhs, curve)
            thins = set()
            for u in users(d, attn):
                ops = binop(d, u, 'fmul')
                if not ops or attn not in ops:
                    continue
                x = ops[0] if ops[1] == attn else ops[1]
                if x == attn:
                    continue
                if x in colours:
                    # the colour sits inside u (the game's B association): w = u * curve (or * colour)
                    for w in users(d, u):
                        wops = binop(d, w, 'fmul')
                        if not wops or u not in wops:
                            continue
                        c = wops[0] if wops[1] == u else wops[1]
                        fm = fmax_floor(d, c)
                        if fm:
                            thins.add(fm)
                            finals.append((colours.index(x), u, w, d[w], c))
                else:
                    # x = the game's curve (its FMax floor is the thin byte); w = u * colour
                    fm = fmax_floor(d, x)
                    if not fm:
                        continue
                    thins.add(fm)
                    for w in users(d, u):
                        wops = binop(d, w, 'fmul')
                        if not wops or u not in wops:
                            continue
                        c = wops[0] if wops[1] == u else wops[1]
                        if c in colours:
                            finals.append((colours.index(c), u, w, d[w], x))
            if len(finals) == 3 and len(thins) == 1 and len({f[0] for f in finals}) == 3:
                return attn, falloff, nl, colours, finals, thins.pop(), phi, nl_arm
    return None


def gate_phi(phi_rhs, nl_arm):
    """P's phi with 1.0 on the N.L arm and 0.0 on every other arm (same incoming blocks)."""
    arms = re.findall(r'\[ ([^,]+), (%\d+) \]', phi_rhs)
    assert len(arms) >= 2 and sum(v == nl_arm for v, _ in arms) == 1, phi_rhs
    return 'phi float ' + ', '.join(
        f'[ {"1.000000e+00" if v == nl_arm else "0.000000e+00"}, {b} ]' for v, b in arms)


def spec(falloff, nl_rhs, colours, finals, lo, gate):
    # the N.L dot3 is duplicated at the seam: the game's own dot3 sits in one branch of the
    # product block's merge (or feeds it through a saturate), so it does not dominate the seam;
    # its operands do (the normal triple is early, the light direction comes from the light-data
    # block that dominates every path into the merge)
    blk = [
        f'%tr.nl = {nl_rhs}',
        f'%tr.bk0 = fsub fast float {f(W)}, %tr.nl',
        f'%tr.bk1 = fmul fast float %tr.bk0, {f(1.0 / (1.0 + W))}',
        f'%tr.bk = call float @dx.op.unary.f32(i32 7, float %tr.bk1)',
        f'%tr.k0 = fmul fast float %tr.bk, {falloff}',
        f'%tr.k = fmul fast float %tr.k0, {gate}',
    ]
    for c in 'rgb':
        i = 'rgb'.index(c)
        blk += [
            f'%tr.u{c} = fmul fast float %tr.k, {f(STRENGTH * T[i])}',
            f'%tr.v{c} = fmul fast float %tr.u{c}, {colours[i]}',
        ]

    def line(s):
        return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'

    # the block rides the first product in file order (dominance); every product is renamed + re-added
    first = min(finals, key=lambda t: lo[t[2]])
    edits = [(line(f'{first[2]} = {first[3]}'), 'before', '\n'.join(blk))]
    # the curve dominates its own product (it is an operand of it or of its u), so each channel's
    # curve is applied there, not in the shared block (a later channel's curve may follow it)
    for ch, u, w, wrhs, curve in finals:
        c = 'rgb'[ch]
        edits += [
            (line(f'{w} = {wrhs}'), 'rename', f'tr.{c}0'),
            (line(f'%tr.{c}0 = {wrhs}'), 'after',
             f'%tr.y{c} = fmul fast float %tr.v{c}, {curve}\n{w} = fadd fast float %tr.{c}0, %tr.y{c}'),
        ]
    return edits


if __name__ == '__main__':
    src, out = sys.argv[1:3]
    d = parse(src)
    hit = find(d)
    if hit is None:
        sys.exit(f'{src}: transmission chain not found (need exactly one of each)')
    attn, falloff, nl, colours, finals, thin, phi, nl_arm = hit
    if phi:
        gate = '%tr.gate'
    else:
        gate = '1.000000e+00'
    edits = spec(falloff, d[nl], colours, finals, lines_of(src), gate)
    if phi:
        # the gate phi joins P at the top of the merge block (phis stay grouped there)
        edits.insert(0, (r'^\s+' + re.escape(f'{phi} = {d[phi]}') + r'(\s*;.*)?$', 'after',
                         f'%tr.gate = {gate_phi(d[phi], nl_arm)}'))
    with open(out, 'w', encoding='utf-8') as fo:
        fo.write('# generated by gen_transmission_cs.py: attn=%s falloff=%s nl=%s thin=%s colours=%s\n'
                 % (attn, falloff, nl, thin, ','.join(colours)))
        fo.write('EDITS = ' + repr(edits) + '\n')
    print(src, 'attn=%s falloff=%s nl=%s gate=%s curves=%s'
          % (attn, falloff, nl, 'phi' if phi else 'none', ','.join(x[4] for x in finals)))
