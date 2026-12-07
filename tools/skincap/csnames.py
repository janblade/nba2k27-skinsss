# csnames.py <shaders dir> <SkinCap.log> <out tsv>
# For every dumped compute shader: inlined function names + struct names (from DXIL metadata strings),
# thread-group size, and how often it was dispatched in capture windows that also drew skin.
import collections, os, re, sys

sd, log, out = sys.argv[1:4]
fn = re.compile(rb'\x01\?([A-Za-z_][A-Za-z0-9_]*)@@')
st = re.compile(rb'(?:struct|class)\.([A-Za-z_][A-Za-z0-9_]*)')
KEY = re.compile(r'(?i)subsurf|sss|scatter|skin|diffus|kernel|blur|stencil|separab|bilateral|gauss|profile|burley|jimenez|transmi')

# windows that drew skin (retag Y ids + static tag); dispatch counts per CS in those windows
skin_ids = set()
rt = os.path.join(os.path.dirname(log), 'retag.tsv')
if os.path.exists(rt):
    for row in open(rt, encoding='utf-8').read().splitlines()[1:]:
        c = row.split('\t')
        if c[5] == 'Y':
            skin_ids.add(c[0])
win, has_skin, disp = None, set(), collections.defaultdict(collections.Counter)
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) < 4:
        continue
    if p[1] == 'W' and p[2] == 'open':
        win = p[3]
    elif p[1] == 'W' and p[2] == 'close':
        win = None
    elif p[1] == 'R' and win:
        if p[3] == 'G' and (p[5] == 'skin' or p[4] in skin_ids):
            has_skin.add(win)
        elif p[3] == 'C':
            f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
            disp[p[4]][win] += int(f.get('x', 0)) + int(f.get('ei', 0))

rows = []
for n in sorted(os.listdir(sd)):
    if not n.endswith('.cs.dxbc'):
        continue
    b = open(os.path.join(sd, n), 'rb').read()
    fs = sorted(set(m.group(1).decode() for m in fn.finditer(b)))
    ss = sorted(set(m.group(1).decode() for m in st.finditer(b)))
    cid = 'x' + n[:16]
    sk = sum(v for w, v in disp[cid].items() if w in has_skin)
    allw = sum(disp[cid].values())
    hit = sorted(set(k for k in fs + ss if KEY.search(k)))
    rows.append((cid, len(b), sk, allw, ' '.join(hit), ' '.join(fs), ' '.join(ss)))
with open(out, 'w', newline='\n') as o:
    o.write('id\tbytes\tdisp_skinwin\tdisp_all\tkeyword_names\tfunctions\tstructs\n')
    for r in rows:
        o.write('\t'.join(map(str, r)) + '\n')
print(f'{len(rows)} CS; windows with skin: {sorted(has_skin, key=lambda w: int(w[1:]))[:5]}... ({len(has_skin)})')
print(f'dispatched in a skin window: {sum(r[2] > 0 for r in rows)}; dispatched at all: {sum(r[3] > 0 for r in rows)}')
print('keyword hits:')
for r in sorted(rows, key=lambda r: -r[2]):
    if r[4]:
        print(f'  {r[0]} {r[1]:>6}B skinwin={r[2]:<5} all={r[3]:<6} {r[4]}')
