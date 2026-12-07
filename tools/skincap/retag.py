# retag.py <SkinCap.log> <static full dir> <dumped shaders dir> <out tsv>
# Scores every pixel shader drawn in a capture window (plus the statically tagged skin set as a control)
# on NBA's skin-shading constants (study.md 2.2), from dxc -dumpbin float constants. Game-derived output.
import collections, concurrent.futures as cf, os, re, struct, subprocess, sys

log, full, dumped, out = sys.argv[1:5]
SIG = {  # name: values (any one matching within tolerance counts)
    'luma_lut': [0.298939, 0.586625, 0.114436],
    'gtao': [2.0404, 0.3324, 4.7951, 0.6417, 2.7552, 0.6903],
    'blend': [0.23, 0.63],
}
TOL = 2e-4

draws = collections.defaultdict(lambda: collections.Counter())  # id -> window -> draws
tag = {}
win = None
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) < 3:
        continue
    if p[1] == 'W' and p[2] == 'open':
        win = p[3]
    elif p[1] == 'W' and p[2] == 'close':
        win = None
    elif p[1] == 'P' and p[2] == 'G' and p[4] == 'ps':
        tag[p[5]] = p[6]
    elif p[1] == 'R' and win and p[3] == 'G':
        f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
        draws[p[4]][win] += int(f.get('d', 0)) + int(f.get('ei', 0))

dumped_files = {n[:16]: n for n in os.listdir(dumped) if n.endswith('.ps.dxbc')}
ids = set(draws) | {i for i, t in tag.items() if t == 'skin'}

def path(i):
    if i.startswith('x'):
        n = dumped_files.get(i[1:])
        return os.path.join(dumped, n) if n else None
    p = os.path.join(full, i + '.PS')
    return p if os.path.exists(p) else None

hexf = re.compile(r'0x([0-9A-F]{16})\b')

def score(i):
    p = path(i)
    if not p:
        return i, None
    dis = subprocess.run(['dxc', '-dumpbin', p], capture_output=True, text=True, timeout=120).stdout
    vals = set()
    for h in hexf.findall(dis):
        v = struct.unpack('>d', bytes.fromhex(h))[0]
        if v == v and abs(v) < 1e6:
            vals.add(round(abs(v), 6))
    hits = {}
    for k, ts in SIG.items():
        hits[k] = sum(any(abs(v - t) < TOL for v in vals) for t in ts)
    return i, hits

with cf.ThreadPoolExecutor(12) as ex:
    res = dict(ex.map(score, sorted(ids)))

wins = sorted({w for c in draws.values() for w in c}, key=lambda w: int(w.strip('#')))
with open(out, 'w', newline='\n') as o:
    o.write('id\ttag\tluma_lut\tgtao\tblend\tskinlike\ttotal_draws\t' + '\t'.join(wins) + '\n')
    for i in sorted(ids, key=lambda i: -sum(draws[i].values())):
        h = res.get(i)
        if h is None:
            sl = '?'
            cols = ['?', '?', '?']
        else:
            sl = 'Y' if h['luma_lut'] >= 2 and h['gtao'] >= 4 else ('y' if h['luma_lut'] >= 2 or h['gtao'] >= 4 else '-')
            cols = [str(h['luma_lut']), str(h['gtao']), str(h['blend'])]
        o.write('\t'.join([i, tag.get(i, '?'), *cols, sl, str(sum(draws[i].values()))] + [str(draws[i][w]) for w in wins]) + '\n')

# summary
ctrl = [res[i] for i, t in tag.items() if t == 'skin' and res.get(i)]
print(f'{len(ids)} shaders scored; control (static skin tag): {len(ctrl)}')
print('  control luma_lut>=2:', sum(h["luma_lut"] >= 2 for h in ctrl), ' gtao>=4:', sum(h["gtao"] >= 4 for h in ctrl),
      ' both:', sum(h["luma_lut"] >= 2 and h["gtao"] >= 4 for h in ctrl))
drawn = [i for i in draws if res.get(i)]
for lab, cond in (('Y (both)', lambda h: h['luma_lut'] >= 2 and h['gtao'] >= 4), ('luma_lut only', lambda h: h['luma_lut'] >= 2 and h['gtao'] < 4),
                  ('gtao only', lambda h: h['gtao'] >= 4 and h['luma_lut'] < 2)):
    s = [i for i in drawn if cond(res[i])]
    print(f'drawn {lab}: {len(s)} shaders, {sum(sum(draws[i].values()) for i in s)} draws; untagged among them: {sum(tag.get(i) != "skin" for i in s)}')
