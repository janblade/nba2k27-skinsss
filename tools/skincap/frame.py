# frame.py <SkinCap.log> <window no> <retag.tsv> [frame index] - one whole frame (between two DLSS markers) in
# submission order: compute runs, small/fullscreen draws, and skin draws collapsed to one line per run of them.
import collections, sys

log, want, rt = sys.argv[1], '#' + sys.argv[2].lstrip('#'), sys.argv[3]
k = int(sys.argv[4]) if len(sys.argv) > 4 else 1
skin = {r.split('\t')[0] for r in open(rt, encoding='utf-8').read().splitlines()[1:] if r.split('\t')[5] == 'Y'}
tags = {}
runs, order, win = {}, [], None
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) < 3:
        continue
    if p[1] == 'W':
        if p[2] == 'open':
            win = p[3]
        elif win == want:
            break
        else:
            win = None
        continue
    if win != want:
        continue
    if p[1] in ('R', 'M'):
        runs.setdefault(p[2], []).append(p)
    elif p[1] == 'E':
        order += p[4:]
seq = [(l, p) for l in order for p in runs.get(l, [])]
dl = [i for i, (_, p) in enumerate(seq) if p[1] == 'M' and 'dlss' in ' '.join(p).lower() and p[3] == 'begin']
a, b = dl[k - 1], dl[k]
print(f'frame {k}: records {a}..{b} ({b - a})')
fwd = collections.Counter()
pending = None

def flush():
    global pending
    if pending:
        print(f'        ... {pending[1]} forward draw runs on {pending[0][-6:]} ({pending[2]} skin, {pending[3]} draws)')
    pending = None

for i in range(a, b + 1):
    l, p = seq[i]
    if p[1] == 'M':
        flush()
        print(f'{i:6} {l[-6:]} M {" ".join(p[3:])}')
        continue
    f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
    d, n, x, ei = int(f['d']), int(f['n']), int(f['x']), int(f['ei'])
    sk = p[3] == 'G' and (p[5] == 'skin' or p[4] in skin)
    if p[3] == 'G' and not (d and n <= 6):
        if pending and pending[0] != l:
            flush()
        if not pending:
            pending = [l, 0, 0, 0]
        pending[1] += 1
        pending[2] += sk
        pending[3] += d + ei
        continue
    flush()
    print(f'{i:6} {l[-6:]} {p[3]} {p[4]} {p[5]:5} d={d} n={n} x={x} g={f["g"]} ei={ei} sr={f["sr"]}')
flush()
