# analyze.py <SkinCap.log> [shaders dir] - summary of a SkinCap capture.
# Per window: which lists drew skin, and the runs that follow the last skin draw on the same list and on
# the lists submitted after it (the candidates for EFFECT_SUBSURFACE). Then, for every dumped compute
# shader that appears among those candidates, a short dxc -dumpbin digest (thread group, resources,
# a few telling constants). Prints to stdout; game-derived, keep out of repos.
import collections, os, re, subprocess, sys

log = sys.argv[1]
shaders = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(log), 'shaders')
# optional retag.tsv: shaders scored skin-like (Y) count as skin too
SKIN = set()
if len(sys.argv) > 3:
    for row in open(sys.argv[3], encoding='utf-8').read().splitlines()[1:]:
        c = row.split('\t')
        if c[5] == 'Y':
            SKIN.add(c[0])
is_skin = lambda r: r[0] == 'R' and (r[3] == 'skin' or r[2] in SKIN)
FOLLOW = 60  # runs to list after the last skin draw

wins = []  # each: {'runs': {list: [run...]}, 'exec': [[lists]], 'marks': {list: [...]}}
cur = None
pso_lines = collections.Counter()
stats = ''
for line in open(log, encoding='utf-8', errors='replace'):
    p = line.split()
    if len(p) < 2:
        continue
    k = p[1]
    if k == 'P':
        pso_lines[(p[2], p[6] if p[2] == 'G' else p[5])] += 1
    elif k == 'S':
        stats = line.strip()
    elif k == 'W' and p[2] == 'open':
        cur = {'runs': collections.defaultdict(list), 'exec': [], 'no': p[3]}
        wins.append(cur)
    elif cur is None:
        continue
    elif k == 'R':
        # R <list> <kind> <id> <tag> d= n= x= g= ei= sr=
        f = dict(x.split('=', 1) for x in p[6:] if '=' in x)
        cur['runs'][p[2]].append(('R', p[3], p[4], p[5], f))
    elif k == 'M':
        cur['runs'][p[2]].append(('M', ' '.join(p[3:])))
    elif k == 'E':
        cur['exec'].append(p[4:])

print(stats)
print('pipelines by tag:', dict(collections.Counter(t for (_, t) in pso_lines.elements())))
cand = collections.Counter()
for w in wins:
    order = [l for e in w['exec'] for l in e]
    skin_lists = [l for l, rs in w['runs'].items() if any(is_skin(r) for r in rs)]
    nskin = sum(int(r[4].get('d', 0)) + int(r[4].get('ei', 0)) for rs in w['runs'].values() for r in rs if is_skin(r))
    print(f"\n== window {w['no']}: {len(w['runs'])} lists, {len(order)} submitted, skin draws {nskin} on {len(skin_lists)} lists")
    if not skin_lists:
        continue
    # follow from the last skin draw: rest of that list, then lists submitted after it
    last = max(skin_lists, key=lambda l: order.index(l) if l in order else -1)
    rs = w['runs'][last]
    i = max(j for j, r in enumerate(rs) if is_skin(r))
    seq = [(last, r) for r in rs[i + 1:]]
    if last in order:
        for l in order[order.index(last) + 1:]:
            seq += [(l, r) for r in w['runs'].get(l, [])]
    print(f'   last skin list {last}; next {FOLLOW} runs:')
    for l, r in seq[:FOLLOW]:
        if r[0] == 'M':
            print(f'     {l[-6:]} M {r[1]}')
        else:
            f = r[4]
            print(f"     {l[-6:]} {r[1]} {r[2]} {r[3]:5} d={f.get('d')} x={f.get('x')} g={f.get('g')} ei={f.get('ei')} sr={f.get('sr')}")
            if r[1] == 'C':
                cand[r[2]] += 1

print('\n== compute shaders after skin (count over windows):')
files = os.listdir(shaders) if os.path.isdir(shaders) else []
for cid, n in cand.most_common(30):
    fn = next((f for f in files if cid.startswith('x') and f.startswith(cid[1:]) and f.endswith('.cs.dxbc')), None)
    print(f'  {cid} x{n} {fn or "(not dumped)"}')
    if not fn:
        continue
    try:
        dis = subprocess.run(['dxc', '-dumpbin', os.path.join(shaders, fn)], capture_output=True, text=True, timeout=60).stdout
    except Exception as e:
        print('    dxc failed:', e)
        continue
    nt = re.search(r'numthreads\((\d+), (\d+), (\d+)\)|!\{i32 (\d+), i32 (\d+), i32 (\d+)\}', dis)
    res = re.findall(r';\s+(\S+)\s+(texture|UAV|sampler|cbuffer)\s+(\S+)\s+(\S+)\s+(\S+)', dis)
    names = sorted(set(re.findall(r'\?([A-Za-z_][A-Za-z0-9_]*)@@', dis)))
    print('    threads:', nt.group(0) if nt else '?', '| resources:', len(res), '| fns:', ' '.join(names[:12]))
