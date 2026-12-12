# gen_transmission_cs.py <in.ll> <out_spec.py> - Burley slab transmittance + wrapped back-light for
# NBA's deferred skin-tile lighting CS (the 9 variants; see gen_duallobe_cs.py). The same term as
# eaa2_transmission.py (Christensen & Burley 2015 slab transmittance, Jimenez et al. 2010 wrapped
# back-light), moved from the forward crowd PS to the deferred per-light diffuse: every tile light's
# diffuse contribution gains
#   diff_c += STRENGTH * T_c * back * falloff * lightColour_c
#   T_c    = 0.25 * (exp(-d/l_c) + 3 exp(-d/(3 l_c)))     l = L_MFP [mm], red travels furthest
#   d      = lerp(D_MAX, D_MIN, thin)                     bright = thin (as on the forward path)
#   back   = saturate((W - N.L) / (1 + W))                0.3 wrap; only back-lit pixels glow
# Applied at the per-light diffuse products (before the game's cutoff select and the tile
# accumulation), so the transmission feeds the SSS blur like any other diffuse light.
#
# Found by data flow, not by value numbers (the nine variants differ in numbering and in how
# they merge N.L - two shapes are accepted, and the diffuse products validate the choice):
#   shape a: attn = P * Q; P = phi [_,_], [_,_], [0.0,_] (an N.L merge with a zero arm),
#            Q = Z^2 * Y (the squared distance falloff)
#   shape b: attn = falloff * Saturate(Dot3) directly (no merge phi)
#   nl      = the Dot3 behind the Saturate (front N.L; the term wraps -N.L instead)
#   thin    = the FMax floor of the game's per-channel diffuse curves (its material byte)
#   colour  = K * extract(S, 0/1/2) with S a bufferLoad (the light's intensity x colour)
#   seam    = the three per-light diffuse products U*C; the channel is whichever of C or U's
#             operand carries a colour (the game associates R/G and B differently)
# The term rides the FALLOFF alone (back-lighting replaces N.L; the front N.L factor would
# cancel the wrap). Exactly one validated combination is required, else the generator fails.
import math
import re
import struct
import sys

D_MIN, D_MAX = 0.6, 6.0          # mm: ear rim / nostril .. cheek (as eaa2_transmission.py)
L_MFP = (1.0, 0.45, 0.30)        # mm: red travels furthest
W = 0.3                          # back-light wrap
STRENGTH = 1.0
LOG2E = 1.0 / math.log(2.0)
A = [-LOG2E / l for l in L_MFP]  # exp(-d/l) = exp2(d * a)
B = [x / 3.0 for x in A]         # exp(-d/3l) = exp2(d * b)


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
                    attn_cands.append((v, q, nl))
        for s, o in ((p, q), (q, p)):
            mi = re.fullmatch(SAT, d.get(s, ''))
            if mi and d.get(mi.group(1), '').startswith('call float @dx.op.dot3.f32') \
                    and re.fullmatch(r'%\d+', o) and binop(d, o, 'fmul'):
                attn_cands.append((v, o, mi.group(1)))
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
    for attn, falloff, nl in attn_cands:
        for colours in colour_cands:
            finals = []          # (channel, u, w, w_rhs)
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
                        if c in colours or fm:
                            if fm:
                                thins.add(fm)
                            finals.append((colours.index(x), u, w, d[w]))
                else:
                    # x = the game's curve (its FMax floor is the thin byte); w = u * colour
                    fm = fmax_floor(d, x)
                    if fm:
                        thins.add(fm)
                    for w in users(d, u):
                        wops = binop(d, w, 'fmul')
                        if not wops or u not in wops:
                            continue
                        c = wops[0] if wops[1] == u else wops[1]
                        if c in colours:
                            finals.append((colours.index(c), u, w, d[w]))
            if len(finals) == 3 and len(thins) == 1 and len({ch for ch, _, _, _ in finals}) == 3:
                return attn, falloff, nl, colours, finals, thins.pop()
    return None


def spec(falloff, nl_rhs, colours, finals, lo, thin):
    # the N.L dot3 is duplicated at the seam: the game's own dot3 sits in one branch of the
    # product block's merge (or feeds it through a saturate), so it does not dominate the seam;
    # its operands do (the normal triple is early, the light direction comes from the light-data
    # block that dominates every path into the merge)
    blk = [
        f'%tr.nl = {nl_rhs}',
        f'%tr.bk0 = fsub fast float {f(W)}, %tr.nl',
        f'%tr.bk1 = fmul fast float %tr.bk0, {f(1.0 / (1.0 + W))}',
        f'%tr.bk = call float @dx.op.unary.f32(i32 7, float %tr.bk1)',
        f'%tr.dd = fmul fast float {thin}, {f(D_MIN - D_MAX)}',
        f'%tr.d = fadd fast float %tr.dd, {f(D_MAX)}',
    ]
    for c in 'rgb':
        i = 'rgb'.index(c)
        blk += [
            f'%tr.e1{c} = fmul fast float %tr.d, {f(A[i])}',
            f'%tr.e3{c} = fmul fast float %tr.d, {f(B[i])}',
            f'%tr.x1{c} = call float @dx.op.unary.f32(i32 21, float %tr.e1{c})',
            f'%tr.x3{c} = call float @dx.op.unary.f32(i32 21, float %tr.e3{c})',
            f'%tr.x3m{c} = fmul fast float %tr.x3{c}, 3.000000e+00',
            f'%tr.t{c} = fadd fast float %tr.x1{c}, %tr.x3m{c}',
            f'%tr.k{c} = fmul fast float %tr.bk, {falloff}',
            f'%tr.ks{c} = fmul fast float %tr.k{c}, {f(STRENGTH * 0.25)}',
            f'%tr.u{c} = fmul fast float %tr.t{c}, %tr.ks{c}',
            f'%tr.v{c} = fmul fast float %tr.u{c}, {colours[i]}',
        ]

    def line(s):
        return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'

    # the block rides the first product in file order (dominance); every product is renamed + re-added
    first = min(finals, key=lambda t: lo[t[2]])
    edits = [(line(f'{first[2]} = {first[3]}'), 'before', '\n'.join(blk))]
    for ch, u, w, wrhs in finals:
        c = 'rgb'[ch]
        edits += [
            (line(f'{w} = {wrhs}'), 'rename', f'tr.{c}0'),
            (line(f'%tr.{c}0 = {wrhs}'), 'after', f'{w} = fadd fast float %tr.{c}0, %tr.v{c}'),
        ]
    return edits


if __name__ == '__main__':
    src, out = sys.argv[1:3]
    d = parse(src)
    hit = find(d)
    if hit is None:
        sys.exit(f'{src}: transmission chain not found (need exactly one of each)')
    attn, falloff, nl, colours, finals, thin = hit
    edits = spec(falloff, d[nl], colours, finals, lines_of(src), thin)
    with open(out, 'w', encoding='utf-8') as fo:
        fo.write('# generated by gen_transmission_cs.py: attn=%s falloff=%s nl=%s thin=%s colours=%s\n'
                 % (attn, falloff, nl, thin, ','.join(colours)))
        fo.write('EDITS = ' + repr(edits) + '\n')
    print(src, 'attn=%s falloff=%s nl=%s thin=%s' % (attn, falloff, nl, thin))
