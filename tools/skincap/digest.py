# digest.py <shaders dir> <id16> [id16 ...] - dxc -dumpbin digest of dumped shaders: entry, threads, resource
# bindings, op counts (samples/loads/stores/exp/log/loops), float constants of interest. Writes <id>.ll next to
# nothing: prints only. Game-derived output.
import os, re, struct, subprocess, sys

sd, ids = sys.argv[1], sys.argv[2:]
OPS = {'sampleLevel': r'@dx\.op\.sampleLevel', 'sample': r'@dx\.op\.sample\.', 'sampleCmp': r'@dx\.op\.sampleCmp',
       'textureLoad': r'@dx\.op\.textureLoad', 'textureStore': r'@dx\.op\.textureStore', 'bufferLoad': r'@dx\.op\.(raw)?bufferLoad',
       'exp': r'@dx\.op\.unary\.f32\(i32 21,', 'log': r'@dx\.op\.unary\.f32\(i32 23,', 'phi': r'= phi ', 'wave': r'@dx\.op\.wave',
       'gsm': r'addrspace\(3\)'}
for i in ids:
    fs = [n for n in os.listdir(sd) if n.startswith(i)]
    if not fs:
        print(f'==== {i}: not dumped')
        continue
    p = os.path.join(sd, fs[0])
    d = subprocess.run(['dxc', '-dumpbin', p], capture_output=True, text=True, timeout=120).stdout
    open(os.path.join(os.path.dirname(sd), 'dis_' + fs[0] + '.ll'), 'w', encoding='utf-8').write(d)
    nt = re.search(r'NumThreads=\((\d+,\d+,\d+)\)', d)
    sm = re.search(r'!\{!"(cs|ps|vs)", i32 (\d), i32 (\d+)\}', d)
    print(f'==== {fs[0]} {os.path.getsize(p)}B {sm.group(1) + "_" + sm.group(2) + "_" + sm.group(3) if sm else ""} threads={nt.group(1) if nt else "-"}')
    print('  ops: ' + ' '.join(f'{k}={len(re.findall(v, d))}' for k, v in OPS.items()))
    for line in d.splitlines():
        m = re.match(r';\s+(\S+)\s+(texture|UAV|sampler|cbuffer)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*(\S*)', line)
        if m:
            print('  bind ' + ' '.join(g for g in m.groups() if g))
    sig = [l.strip('; ').strip() for l in d.splitlines() if re.match(r';\s+(SV_\w+|TEXCOORD|SV_Target)\s', l)]
    for s in sig[:8]:
        print('  sig  ' + re.sub(r'\s+', ' ', s))
    vals = sorted({round(struct.unpack('>d', bytes.fromhex(h))[0], 6) for h in re.findall(r'0x([0-9A-F]{16})\b', d)})
    vals = [v for v in vals if v == v and 1e-6 < abs(v) < 1e5]
    print(f'  {len(vals)} float consts: ' + ' '.join(f'{v:g}' for v in vals[:70]))
