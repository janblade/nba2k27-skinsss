# gen_wetskin_ps.py <in.ll> <out_spec.py> - patch spec: wet skin for NBA 2K27's player skin G-buffer PS (head / arms).
# Found by data flow on NBA's own sweat block (see study.md section 8):
#   streak  = sample(sweatstreaks); shown = level > 1.05 - 0.8 * streak.a; mask = shown ? streak.b : 0
#   wet     = max(droplets.a * level * region, mask * region) * fade       (gloss weight)
#   nweight = saturate(1.75 * wet)                                          (sweat-normal blend weight)
# Our changes (our design; wet-surface ideas from Lagarde 2013, "Water drop" series). v15, everything is continuous:
#   1. streak.b holds the water: 0 .. FILM damp film (gloss only, the skin keeps its pores), FILM .. 1 raised water
#      (gloss + sweat normal). It fades in over a short level range instead of a yes/no test.
#   2. tiled droplets.a the same way: 0 .. TBASE film, above it micro beads (gloss + normal).
#   3. film and raised water share nearly the same roughness, so water differs from the damp skin around it by its shape.
#      A much smoother spot on duller skin reflects the dark arena and reads as a dark stain (v4-v14).
#   4. the sweat level is remapped (dry at tip-off, wet after a few minutes). Albedo is not changed.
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
FILM, TBASE = 0.45, 0.15             # film / raised water split: sweatgen.py FILM, beadtile.py BASE
FILM_GLOSS = 0.38                    # gloss weight of a full film (raised water: 1)
REVEAL = 8.0                         # reveal slope: water fades in over 0.12 of the remapped level
GLOSS_RELIEF = 0.10                  # roughness target on raised water (film: the game's 0.21)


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
    DA, WLR = re.fullmatch(r'fmul fast float (%\d+), (%\d+)', rhs[DROP]).groups()         # droplets.a, level * region
    if not re.fullmatch(r'extractvalue %dx\.types\.ResRet\.f32 %\d+, 3', rhs[DA]):
        raise SystemExit(f'droplets.a: {rhs[DA]}')
    edits.append((line(f'{M} = {rhs[M]}'), 'replace', '\n'.join([
        f'%ws.v0 = fsub fast float {LEVEL}, {Y}',
        f'%ws.v1 = fmul fast float %ws.v0, {f(REVEAL)}',
        f'%ws.rev = call float @dx.op.unary.f32(i32 7, float %ws.v1)',
        f'%ws.r0 = fadd fast float {S2}, {f(-FILM)}',
        f'%ws.r1 = fmul fast float %ws.r0, {f(1 / (1 - FILM))}',
        f'%ws.r2 = call float @dx.op.unary.f32(i32 7, float %ws.r1)',
        f'{M} = fmul fast float %ws.r2, %ws.rev',                         # raised water: streak normal over the tile
        f'%ws.g0 = fmul fast float {S2}, {f(FILM_GLOSS / FILM)}',
        f'%ws.g1 = call float @dx.op.binary.f32(i32 36, float %ws.g0, float {f(FILM_GLOSS)})',
        f'%ws.g2 = fmul fast float %ws.g1, %ws.rev',
    ])))
    # streak normal at full height: the game scales it by the sweat level, which halves it for most of a match (the
    # reveal already fades the water in)
    for ch in (0, 1):
        S = one(find(r'extractvalue %dx\.types\.ResRet\.f32 ' + re.escape(R) + f', {ch}'), f'streak.{ch}')
        S = one(find(r'fmul fast float ' + re.escape(S) + r', 2\.000000e\+00'), f'streak.{ch} * 2')
        S = one(find(r'fadd fast float ' + re.escape(S) + r', -1\.000000e\+00'), f'streak.{ch} * 2 - 1')
        N = one([k for k, v in rhs.items() if re.fullmatch(r'fmul fast float %\d+, %\d+', v)
                 and S in v.replace(',', '').split() and v.split()[3].strip(',') != v.split()[4]], f'streak.{ch} * level')
        edits.append((line(f'{N} = {rhs[N]}'), 'replace', f'{N} = fadd fast float {S}, 0.000000e+00'))
    # gloss weight: the map says where the water is, so it is not scaled down by the game's region mask
    edits.append((line(f'{F} = {rhs[F]}'), 'replace',
                  f'{F} = call float @dx.op.binary.f32(i32 35, float %ws.g2, float {M})'))
    # normal weight: raised water and micro beads only, not the film
    edits.append((line(f'{Z} = {rhs[Z]}'), 'replace', '\n'.join([
        f'%ws.b0 = fadd fast float {DA}, {f(-TBASE)}',
        f'%ws.b1 = fmul fast float %ws.b0, {f(1 / (1 - TBASE))}',
        f'%ws.b2 = call float @dx.op.unary.f32(i32 7, float %ws.b1)',
        f'%ws.b3 = fmul fast float %ws.b2, {WLR}',
        f'%ws.m = call float @dx.op.binary.f32(i32 35, float %ws.b3, float {M})',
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
        f'%ws.gm = fmul fast float %ws.gd, {M}',
        f'{FM} = fadd fast float %ws.fm, %ws.gm',
    ])))

    # albedo: RT0 .xyz are phis; the normal-path incoming value is the first one (used by the diagnostic only)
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
    ins = []
    if DIAG:
        for c, v in enumerate(alb):
            edits.append((line(f'{v} = {rhs[v]}'), 'replace', f'%ws.a{c} = {rhs[v]}'))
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
            ins.append(f'%ws.zero{c} = fmul fast float %ws.a{c}, 0.000000e+00')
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
