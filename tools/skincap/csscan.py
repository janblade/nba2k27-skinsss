# csscan.py <shaders dir> <csnames.tsv> <SkinCap.log> - rank dispatched compute shaders for "screen-space SSS-like":
# integer texture loads masked by a stencil-ish bit, many filtered samples, exp, loops, full/half-res grids.
import collections, concurrent.futures as cf, os, re, subprocess, sys

sd, names, log = sys.argv[1:4]
rows = [l.split('\t') for l in open(names, encoding='utf-8').read().splitlines()[1:]]
disp = {r[0]: int(r[3]) for r in rows}
fns = {r[0]: r[5] for r in rows}
grids = collections.defaultdict(collections.Counter)
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) > 9 and p[1] == 'R' and p[3] == 'C':
        f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
        grids[p[4]][f.get('g')] += 1
files = {n[:16]: n for n in os.listdir(sd) if n.endswith('.cs.dxbc')}

def feat(cid):
    d = subprocess.run(['dxc', '-dumpbin', os.path.join(sd, files[cid[1:]])], capture_output=True, text=True, timeout=120).stdout
    intload = len(re.findall(r'%dx\.types\.ResRet\.i32 @dx\.op\.textureLoad', d))
    masks = re.findall(r'= and i32 %\w+, (16|32|64|128|48|112|255)\b', d)
    return cid, {
        'sampleLevel': len(re.findall(r'@dx\.op\.sampleLevel', d)),
        'load': len(re.findall(r'@dx\.op\.textureLoad', d)),
        'intload': intload,
        'masks': ','.join(sorted(set(masks))),
        'exp': len(re.findall(r'@dx\.op\.unary\.f32\(i32 21,', d)),
        'phi': len(re.findall(r'= phi ', d)),
        'gsm': int('addrspace(3)' in d),
        'u8tex': len(re.findall(r'texture\s+u32\s', d)),
    }

ids = [c for c, n in disp.items() if n > 0 and c[1:] in files]
with cf.ThreadPoolExecutor(12) as ex:
    res = dict(ex.map(feat, ids))

def score(c):
    f = res[c]
    return (f['intload'] > 0 and bool(f['masks'])) * 4 + (f['sampleLevel'] + f['load'] >= 8) * 2 + (f['exp'] > 0) + (f['phi'] > 4) + f['gsm']

print('id                score samp load intld masks       exp phi gsm  disp  grids  | names')
for c in sorted(ids, key=lambda c: (-score(c), -disp[c]))[:40]:
    f = res[c]
    g = ' '.join(f'{k}' for k, _ in grids[c].most_common(2))
    print(f"{c} {score(c):5} {f['sampleLevel']:4} {f['load']:4} {f['intload']:5} {f['masks'] or '-':11} {f['exp']:3} {f['phi']:3} {f['gsm']:3} {disp[c]:5}  {g:22} | {fns[c][:60]}")
