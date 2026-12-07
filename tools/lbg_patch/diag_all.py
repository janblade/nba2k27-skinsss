# diag_all.py <in.iff> <out.iff> - DIAGNOSTIC ONLY (M1 test): every skin PS entry of localbuildglobal.iff gets its
# render-target-0 green/blue output forced to 0, so any skin the game draws from these entries renders red.
# Skin PS = entries whose bytes carry NBASkinPixelShader+SkinCore, plus the five live ones found in S2. No other change.
import os, re, sys, zipfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lbg_patch as L                                                # noqa: E402

LIVE = ['eaa28f2fe05b14a4', 'ee41e6365f0de472', '43b5ad86682744bd', '16440f73c41ce884', '1483ab780922673e']
SPEC = os.path.join(L.WORK, 'diag_tint_generic.py')
open(SPEC, 'w').write(
    "EDITS = [\n"
    " (r'@dx\\.op\\.storeOutput\\.f32\\(i32 5, i32 0, i32 0, i8 1, float [^)]+\\)', 'replace',\n"
    "  'call void @dx.op.storeOutput.f32(i32 5, i32 0, i32 0, i8 1, float 0.000000e+00)'),\n"
    " (r'@dx\\.op\\.storeOutput\\.f32\\(i32 5, i32 0, i32 0, i8 2, float [^)]+\\)', 'replace',\n"
    "  'call void @dx.op.storeOutput.f32(i32 5, i32 0, i32 0, i8 2, float 0.000000e+00)'),\n"
    "]\n")

src, dst = sys.argv[1:3]
zin = zipfile.ZipFile(src)
skin = set(LIVE)
for i in zin.infolist():
    m = re.match(r'PS\.([0-9a-f]{16})\.shader$', i.filename)
    if m:
        d = zin.read(i)
        if b'NBASkinPixelShader' in d and b'SkinCore' in d:
            skin.add(m.group(1))
L.PATCHES = os.path.dirname(SPEC)                                    # specs resolved from WORK
wd = os.path.join(L.WORK, 'build', 'diag_all')
repl, fails = {}, []
for n in sorted(skin):
    e = f'PS.{n}.shader'
    try:
        repl[e] = L.patch_shader(n, zin.read(e), [os.path.basename(SPEC)], wd)
    except Exception as x:
        fails.append(f'{n}: {str(x)[:200]}')
print(f'skin PS: {len(skin)}  tinted: {len(repl)}  failed: {len(fails)}')
for f in fails:
    print('  ', f)
with zipfile.ZipFile(dst + '.tmp', 'w', zipfile.ZIP_STORED) as zo:
    for i in zin.infolist():
        zi = zipfile.ZipInfo(i.filename, i.date_time)
        zi.compress_type, zi.external_attr = zipfile.ZIP_STORED, i.external_attr
        zo.writestr(zi, repl.get(i.filename) or zin.read(i))
os.replace(dst + '.tmp', dst)
print('wrote', dst)
