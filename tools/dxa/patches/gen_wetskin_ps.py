# gen_wetskin_ps.py <in.ll> <out_spec.py> - patch spec: wet skin for NBA 2K27's player skin G-buffer PS (head / arms).
# Found by data flow on NBA's own sweat block (see study.md section 8):
#   streak  = sample(sweatstreaks); shown = level > 1.05 - 0.8 * streak.a; mask = shown ? streak.b : 0
#   wet     = max(droplets.a * level * region, mask * region) * fade       (gloss weight)
#   nweight = saturate(1.75 * wet)                                          (sweat-normal blend weight)
# Our changes (our design; wet-surface ideas from Lagarde 2013, "Water drop" series):
#   1. relief and gloss are separated: B <= 0.3 is damp film (gloss only, the skin keeps its pores); B > 0.3 is a bead
#      or rivulet whose id is (B - 0.3) / 0.7. Each player (hash of the character instance index) keeps a different
#      62 % of the ids and starts sweating up to 0.08 earlier or later, so players do not share one pattern.
#      Relief texels blend the sweat normal at full strength.
#   2. albedo under the water film: albedo^(1 + 0.05 wet) * (1 - 0.03 wet) - a few percent darker and a touch richer,
#      the low-porosity end of the wet-darkening model (skin takes up little water; v1 used 0.25 and looked like stains
#      on dark skin).
#   3. running water is glossier than a damp film: where relief is shown the roughness target drops from the game's
#      max(0.21, droplet.b) towards 0.12.
import re
import struct
import sys


def f(x):
    v = struct.unpack('<f', struct.pack('<f', x))[0]
    return '0x%016X' % struct.unpack('<Q', struct.pack('<d', v))[0]


def line(s):
    return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'


def one(xs, what):
    if len(xs) != 1:
        raise SystemExit(f'{what}: {len(xs)} matches (need 1)')
    return xs[0]


LT, LK, DIAG = 0.18, 8.0, False      # level threshold, ramp, level-band diagnostic
RIM_SCALE, RIM_DARK, UNDER_DARK = 2.0, 0.0, 0.0     # contact-rim darkening, off since v12: without a glint a darker
# ring reads as a dried water spot (v10 0.10 + 0.35 rim, v11 0.04 + 0.18 rim)
GLOSS_RELIEF = 0.09                                    # roughness target on beads / rivulets (v4-v11 0.12, v12 0.06:
# shimmered when the camera moved)
# (v10 0.10 + 0.35 rim read as dark lines without highlights)


def build(path):
    L = open(path, encoding='utf-8').read().splitlines()
    defs = {}
    for i, l in enumerate(L):
        m = re.match(r'\s*(%\d+) = (.*?)(\s*;.*)?$', l)
        if m:
            defs[m.group(1)] = (i, m.group(2))
    rhs = {k: v[1] for k, v in defs.items()}

    def find(pat):
        return [k for k, v in rhs.items() if re.fullmatch(pat, v)]

    # reveal threshold: X = fmul S3, 0.8 ; Y = fsub 1.05, X ; C = fcmp ogt LEVEL, Y ; M = select C, S2, 0
    X = one(find(r'fmul fast float (%\d+), ' + re.escape(f(0.8))), 'streak.a * 0.8')
    S3 = re.fullmatch(r'fmul fast float (%\d+), .*', rhs[X]).group(1)
    R, c3 = re.fullmatch(r'extractvalue %dx\.types\.ResRet\.f32 (%\d+), (\d)', rhs[S3]).groups()
    assert c3 == '3'
    S2 = one(find(r'extractvalue %dx\.types\.ResRet\.f32 ' + re.escape(R) + r', 2'), 'streak.b')
    S0 = one(find(r'extractvalue %dx\.types\.ResRet\.f32 ' + re.escape(R) + r', 0'), 'streak.r')
    S1 = one(find(r'extractvalue %dx\.types\.ResRet\.f32 ' + re.escape(R) + r', 1'), 'streak.g')
    Y = one(find(re.escape(f'fsub fast float {f(1.05)}, {X}')), '1.05 - 0.8a')
    C = one(find(r'fcmp fast ogt float (%\d+), ' + re.escape(Y)), 'level > threshold')
    M = one(find(re.escape(f'select i1 {C}, float {S2}, float 0.000000e+00')), 'mask select')
    # region multiply: F = fmul M, REG ; debug select E = select DBG, S3, F ; MX = FMax(DROP, E)
    F = one(find(r'fmul fast float ' + re.escape(M) + r', (%\d+)'), 'mask * region')
    REG = re.fullmatch(r'fmul fast float %\d+, (%\d+)', rhs[F]).group(1)
    Es = find(r'select i1 %\d+, float ' + re.escape(S3) + r', float ' + re.escape(F))   # head: debug override
    E = one(Es, 'debug select') if Es else F                                                # arms: none
    MX = one(find(r'call float @dx\.op\.binary\.f32\(i32 35, float (%\d+), float ' + re.escape(E) + r'\)'), 'max(drop, mask)')
    DROP = re.fullmatch(r'call float @dx\.op\.binary\.f32\(i32 35, float (%\d+), .*', rhs[MX]).group(1)
    Ws = find(r'fmul fast float ' + re.escape(MX) + r', (%\d+)')                          # head: * distance fade
    if Ws:
        W = one(Ws, 'wet = max * fade')
        FADE = re.fullmatch(r'fmul fast float %\d+, (%\d+)', rhs[W]).group(1)
    else:
        W, FADE = MX, None
    Z = one(find(r'fmul fast float ' + re.escape(W) + r', (1\.750000e\+00|1\.500000e\+00)'), 'wet * k')
    K = re.fullmatch(r'fmul fast float %\d+, (\S+)', rhs[Z]).group(1)

    # the sweat level comes from the character instance buffer: LEVEL = extractvalue (bufferLoad(.., IDX, 8)), 0
    LEVEL = re.fullmatch(r'fcmp fast ogt float (%\d+), .*', rhs[C]).group(1)
    LB = re.fullmatch(r'extractvalue %dx\.types\.ResRet\.f32 (%\d+), 0', rhs[LEVEL]).group(1)
    IDX = re.fullmatch(r'call %dx\.types\.ResRet\.f32 @dx\.op\.bufferLoad\.f32\(i32 68, %dx\.types\.Handle %\d+, '
                       r'i32 (%\d+), i32 8\)', rhs[LB]).group(1)
    edits = []
    # sweat comes on fast (a minute of play is enough): every sweat term reads this one value, remapped at its source
    #   level' = saturate(LK * (level - LT))   (v4 0.75 + 4x, v5 0.3 + 6x, v6 6x: all too wet at tip-off, so the
    #   game's level is already above 0 there; v7 drops everything below LT)
    edits.append((line(f'{LEVEL} = {rhs[LEVEL]}'), 'replace', '\n'.join([
        f'%ws.lraw = {rhs[LEVEL]}',
        f'%ws.lr1 = fmul fast float %ws.lraw, {f(LK)}',
        f'%ws.lr2 = fadd fast float %ws.lr1, {f(-LT * LK)}',
        f'{LEVEL} = call float @dx.op.unary.f32(i32 7, float %ws.lr2)',
    ])))
    # per player (instance index hash): sweat starts a little earlier / later, and a different subset of beads and
    # rivulets is kept (their id is in B: 0.3 + 0.7 id); film texels (B <= 0.3) are always kept
    edits.append((line(f'{C} = {rhs[C]}'), 'replace', '\n'.join([
        f'%ws.h0 = mul i32 {IDX}, -1640531535',
        f'%ws.h1 = lshr i32 %ws.h0, 16',
        f'%ws.h2 = and i32 %ws.h0, 65535',
        f'%ws.h1f = uitofp i32 %ws.h1 to float',
        f'%ws.h2f = uitofp i32 %ws.h2 to float',
        f'%ws.ha = fmul fast float %ws.h1f, {f(1 / 65536)}',
        f'%ws.hb = fmul fast float %ws.h2f, {f(0.16 / 65536)}',
        f'%ws.lv = fadd fast float {LEVEL}, %ws.hb',
        f'%ws.lv2 = fadd fast float %ws.lv, {f(-0.08)}',
        f'{C} = fcmp fast ogt float %ws.lv2, {Y}',
    ])))
    edits.append((line(f'{M} = {rhs[M]}'), 'replace', '\n'.join([
        f'%ws.isr = fcmp fast ogt float {S2}, {f(0.3)}',
        f'%ws.id0 = fadd fast float {S2}, {f(-0.3)}',
        f'%ws.id = fmul fast float %ws.id0, {f(1 / 0.7)}',
        f'%ws.g0 = fadd fast float %ws.id, %ws.ha',
        f'%ws.g = call float @dx.op.unary.f32(i32 22, float %ws.g0)',
        f'%ws.keep = fcmp fast olt float %ws.g, {f(0.62)}',
        f'%ws.ok = select i1 %ws.isr, i1 %ws.keep, i1 true',
        f'%ws.sh = and i1 {C}, %ws.ok',
        f'%ws.st = select i1 %ws.isr, float 1.000000e+00, float {S2}',
        f'{M} = select i1 %ws.sh, float %ws.st, float 0.000000e+00',
        f'%ws.rr = and i1 %ws.sh, %ws.isr',
        f'%ws.s0 = select i1 %ws.rr, float 1.000000e+00, float 0.000000e+00',
        f'%ws.s = fadd fast float %ws.s0, 0.000000e+00',   # v12: relief at full strength, not scaled by the region mask
        # contact line: water at a bead / rivulet edge refracts and shadows the skin under it, so the rim reads dark
        # and the crest bright. The streak slope |RG| is largest at the rim: darkening k = s0 * (0.10 + 0.35 rim)
        f'%ws.nx0 = fmul fast float {S0}, 2.000000e+00',
        f'%ws.nx = fadd fast float %ws.nx0, -1.000000e+00',
        f'%ws.ny0 = fmul fast float {S1}, 2.000000e+00',
        f'%ws.ny = fadd fast float %ws.ny0, -1.000000e+00',
        f'%ws.nxx = fmul fast float %ws.nx, %ws.nx',
        f'%ws.nyy = fmul fast float %ws.ny, %ws.ny',
        f'%ws.n2 = fadd fast float %ws.nxx, %ws.nyy',
        f'%ws.n1 = call float @dx.op.unary.f32(i32 24, float %ws.n2)',
        f'%ws.rim0 = fmul fast float %ws.n1, {f(RIM_SCALE)}',
        f'%ws.rim = call float @dx.op.unary.f32(i32 7, float %ws.rim0)',
        f'%ws.rk0 = fmul fast float %ws.rim, {f(RIM_DARK)}',
        f'%ws.rk1 = fadd fast float %ws.rk0, {f(UNDER_DARK)}',
        f'%ws.rk = fmul fast float %ws.rk1, %ws.s0',
        f'%ws.rkm = fsub fast float 1.000000e+00, %ws.rk',
    ])))
    # v12: the gloss weight wet = max(drop, M * region) * fade drives the roughness blend; on shown relief texels
    # M * region becomes 1, so beads and rivulets get full gloss wherever they are
    edits.append((line(f'{F} = {rhs[F]}'), 'replace', '\n'.join([
        f'%ws.f0 = {rhs[F]}',
        f'{F} = select i1 %ws.rr, float 1.000000e+00, float %ws.f0',
    ])))
    edits.append((line(f'{Z} = {rhs[Z]}'), 'replace', '\n'.join([
        f'%ws.m = call float @dx.op.binary.f32(i32 35, float {DROP}, float %ws.s)',
        (f'%ws.w = fmul fast float %ws.m, {FADE}' if FADE else ''),
        f'{Z} = fmul fast float {"%ws.w" if FADE else "%ws.m"}, {K}',
    ])))

    # gloss target FM = FMax(0.21, droplet.b), used by the two roughness blends
    FM = one(find(r'call float @dx\.op\.binary\.f32\(i32 35, float ' + re.escape(f(0.21)) + r', float %\d+\)'), 'gloss target')
    if defs[FM][0] < defs[M][0]:
        raise SystemExit('gloss target before the streak mask')
    edits.append((line(f'{FM} = {rhs[FM]}'), 'replace', '\n'.join([
        f'%ws.fm = {rhs[FM]}',
        f'%ws.gd = fsub fast float {f(GLOSS_RELIEF)}, %ws.fm',
        f'%ws.gm = fmul fast float %ws.gd, %ws.s0',
        f'{FM} = fadd fast float %ws.fm, %ws.gm',
    ])))

    # albedo: RT0 .xyz are phis; the normal-path incoming value is the first one
    alb = []
    for c in range(3):
        st = [l for l in L if re.search(r'@dx\.op\.storeOutput\.f32\(i32 5, i32 0, i32 0, i8 %d, float (%%\d+)\)' % c, l)]
        P = re.search(r'float (%\d+)\)', one(st, f'RT0.{c} store')).group(1)
        V = re.fullmatch(r'phi float \[ (%\d+), %\d+ \].*', rhs[P])
        if not V:
            raise SystemExit(f'RT0.{c}: {rhs[P][:80]}')
        alb.append(V.group(1))
    last = max(alb, key=lambda v: defs[v][0])
    if defs[last][0] < defs[W][0]:
        raise SystemExit('albedo defined before the wet weight')
    ins = [f'%ws.k = fmul fast float {W}, {f(0.03)}',
           f'%ws.e = fadd fast float %ws.k, 1.000000e+00',
           f'%ws.dk0 = fmul fast float {W}, {f(-0.015)}',
           f'%ws.dk1 = fadd fast float %ws.dk0, 1.000000e+00',
           f'%ws.dk = fmul fast float %ws.dk1, %ws.rkm']
    for c, v in enumerate(alb):
        edits.append((line(f'{v} = {rhs[v]}'), 'replace', f'%ws.a{c} = {rhs[v]}'))
        ins += [f'%ws.m{c} = call float @dx.op.binary.f32(i32 35, float %ws.a{c}, float {f(1e-6)})',
                f'%ws.l{c} = call float @dx.op.unary.f32(i32 23, float %ws.m{c})',
                f'%ws.p{c} = fmul fast float %ws.l{c}, %ws.e',
                f'%ws.x{c} = call float @dx.op.unary.f32(i32 21, float %ws.p{c})',
                f'{"%ws.y" + str(c) if DIAG else v} = fmul fast float %ws.x{c}, %ws.dk']
    if DIAG:
        # level-band diagnostic: albedo shows the raw game level (blue < .12, cyan < .16, green < .2, yellow < .3,
        # orange < .45, red >= .45), so one screenshot at tip-off and one a minute in give the game's ramp
        bands = [(0.12, (0.05, 0.10, 0.60)), (0.16, (0.05, 0.50, 0.55)), (0.20, (0.08, 0.50, 0.08)),
                 (0.30, (0.55, 0.50, 0.05)), (0.45, (0.60, 0.25, 0.03))]
        for j, (t, _) in enumerate(bands):
            ins.append(f'%ws.db{j} = fcmp fast olt float %ws.lraw, {f(t)}')
        for c, v in enumerate(alb):
            cur = f(0.60 if c == 0 else 0.03)
            for j in reversed(range(len(bands))):
                ins.append(f'%ws.dc{c}_{j} = select i1 %ws.db{j}, float {f(bands[j][1][c])}, float {cur}')
                cur = f'%ws.dc{c}_{j}'
            ins.append(f'%ws.zero{c} = fmul fast float %ws.y{c}, 0.000000e+00')
            ins.append(f'{v} = fadd fast float {cur}, %ws.zero{c}')
    edits.append((line(f'{last} = {rhs[last]}'), 'after_renamed', '\n'.join(ins)))
    info = dict(level=LEVEL, idx=IDX, streak=R, mask=M, region=REG, drop=DROP, wet=W, fade=FADE, nweight_pre=Z, albedo=alb)
    return edits, info


if __name__ == '__main__':
    src, out = sys.argv[1:3]
    DIAG = '--diag' in sys.argv[3:]
    edits, info = build(src)
    # the 'after_renamed' anchor is the renamed albedo line
    fixed = []
    for pat, mode, txt in edits:
        if mode == 'after_renamed':
            v = info['albedo'].index(max(info['albedo'], key=lambda x: int(x[1:])))
            fixed.append((r'^\s+' + re.escape(f'%ws.a{v} = ') + r'.*$', 'after', txt))
        else:
            fixed.append((pat, mode, txt))
    with open(out, 'w', encoding='utf-8') as fo:
        fo.write(f'# generated by gen_wetskin_ps.py: {info}\n')
        fo.write('EDITS = ' + repr(fixed) + '\n')
    print(src, info)
