# slice.py <dis.ll> [depth] [filter regex] - for each texture sample in a dxc disassembly, print the instructions that
# build its coordinates (backward slice, limited depth), with float constants decoded. Reading aid, game-derived output.
import re, struct, sys

ll = open(sys.argv[1], encoding='utf-8-sig').read().splitlines()
depth = int(sys.argv[2]) if len(sys.argv) > 2 else 4
filt = re.compile(sys.argv[3]) if len(sys.argv) > 3 else None
defs = {}
for n, l in enumerate(ll):
    m = re.match(r'\s+(%[\w.]+) = (.*)', l)
    if m:
        defs[m.group(1)] = (n, m.group(2))
hexf = re.compile(r'0x([0-9A-F]{16})')

def pretty(s):
    s = hexf.sub(lambda m: '%g' % struct.unpack('>d', bytes.fromhex(m.group(1)))[0], s)
    s = re.sub(r'\s*;.*$', '', s)
    return re.sub(r'call (%dx\.types\.\w+(\.\w+)?|float|i32|void) @dx\.op\.', '', s)

def walk(v, d, seen, out, ind):
    if d < 0 or v in seen or v not in defs:
        return
    seen.add(v)
    n, rhs = defs[v]
    out.append(f'{"  " * ind}{n:5} {v} = {pretty(rhs)[:150]}')
    if re.search(r'@dx\.op\.(createHandle|cbufferLoad)', rhs):
        return
    for u in re.findall(r'%[\w.]+', rhs.split('(', 1)[-1] if 'dx.op' in rhs else rhs):
        if u != v:
            walk(u, d - 1, seen, out, ind + 1)

for n, l in enumerate(ll):
    m = re.match(r'\s+(%[\w.]+) = call %dx\.types\.ResRet\.f32 @dx\.op\.(sample\w*)\.f32\(i32 \d+, %dx\.types\.Handle (%[\w.]+), %dx\.types\.Handle (%[\w.]+), float ([^,]+), float ([^,]+)', l)
    if not m:
        continue
    out = []
    for c in (m.group(5), m.group(6)):
        walk(c.strip(), depth, set(), out, 1)
    block = '\n'.join(out)
    if filt and not filt.search(block):
        continue
    print(f'== line {n}: {m.group(2)} tex {m.group(3)} coords {m.group(5)} , {m.group(6)}')
    print(f'      tex handle: {pretty(defs.get(m.group(3), (0, "?"))[1])[:140]}')
    print(block)
