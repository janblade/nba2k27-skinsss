# order.py <SkinCap.log> <window no> [retag.tsv] - every compute run (and fullscreen-ish draw) from the last skin
# draw to the first DLSS marker, over all lists in submission order, for one window.
import os, sys

log, want = sys.argv[1], '#' + sys.argv[2].lstrip('#')
skin = set()
if len(sys.argv) > 3:
    for row in open(sys.argv[3], encoding='utf-8').read().splitlines()[1:]:
        c = row.split('\t')
        if c[5] == 'Y':
            skin.add(c[0])
runs, order, win = {}, [], None
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) < 3:
        continue
    if p[1] == 'W' and p[2] == 'open':
        win = p[3]
        continue
    if p[1] == 'W' and p[2] == 'close':
        if win == want:
            break
        win = None
        continue
    if win != want:
        continue
    if p[1] in ('R', 'M'):
        runs.setdefault(p[2], []).append(p)
    elif p[1] == 'E':
        order += p[4:]

is_skin = lambda p: p[1] == 'R' and p[3] == 'G' and (p[5] == 'skin' or p[4] in skin)
seq = [(l, p) for l in order for p in runs.get(l, [])]
last = max(i for i, (_, p) in enumerate(seq) if is_skin(p))
print(f'{len(order)} submitted lists, {len(seq)} records; last skin record at {last}')
for i, (l, p) in enumerate(seq[last + 1:], last + 1):
    if p[1] == 'M':
        print(f'{i:6} {l[-6:]} M {" ".join(p[3:])}')
        if 'dlss' in ' '.join(p[3:]).lower():
            break
        continue
    f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
    if p[3] == 'C' or (int(f.get('d', 0)) and int(f.get('n', 99)) <= 6):
        print(f'{i:6} {l[-6:]} {p[3]} {p[4]} {p[5]:5} d={f["d"]} n={f["n"]} x={f["x"]} g={f["g"]} ei={f["ei"]} sr={f["sr"]}')
