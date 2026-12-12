# build_shaders.py <out dir> - builds the plugin's shader folder (plugins\SkinSSS\<digest>.mod.dxbc) from your own
# NBA 2K27 install (NBA2K27_DIR). Read-only on the game.
#
# Every target is found in localbuildglobal.iff by its DXBC digest, disassembled with dxc, patched by our generators
# (tools/dxa/patches), reassembled with dxa, and validated + signed with dxv (tools/lbg_patch/lbg_patch.py).
# Needs: dxc and dxv on PATH (DirectX Shader Compiler), dxa built by tools/dxa/build_dxa.ps1.
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(TOOLS, 'common'))
sys.path.insert(0, os.path.join(TOOLS, 'lbg_patch'))
sys.path.insert(0, os.path.join(TOOLS, 'dxa', 'patches'))
import nba_archive                     # noqa: E402
import lbg_patch as L                  # noqa: E402
from targets import BUILDS             # noqa: E402

PATCHES = os.path.join(TOOLS, 'dxa', 'patches')
L.PATCHES = PATCHES


def gen(script, ll, spec, *extra):
    r = subprocess.run([sys.executable, os.path.join(PATCHES, script), ll, spec, *extra], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'{script} {os.path.basename(ll)}: {r.stdout[-400:]}{r.stderr[-800:]}')


def dumpbin(dxbc, wd, name):
    f = os.path.join(wd, name + '.orig.dxbc')
    open(f, 'wb').write(dxbc)
    r = subprocess.run([L.tool('dxc'), '-dumpbin', f], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'dxc -dumpbin {name}: {r.stderr[-400:]}')
    ll = os.path.join(wd, name + '.ll')
    open(ll, 'w', encoding='utf-8').write(r.stdout)
    return ll


def main(out):
    wd = os.path.join(out, '_work')
    os.makedirs(wd, exist_ok=True)
    z = nba_archive.zipof('localbuildglobal.iff')
    by_digest = {}
    for n in z.namelist():
        if n.startswith(('CS.', 'PS.')) and n.endswith('.shader'):
            d = z.read(n)
            if d[:4] == b'DXBC':
                by_digest[d[4:20].hex()] = d
    build = None
    for name, t in BUILDS.items():
        want = set(t['lighting']) | set(t['blur']) | {s for s, _ in t['wetskin']}
        if want <= set(by_digest):
            build = name
            break
    if not build:
        sys.exit('no known shader set in this install (game updated? see tools/build/targets.py)')
    t = BUILDS[build]
    print('game shaders:', build)
    shaders = os.path.join(out, 'SkinSSS')
    shutil.rmtree(shaders, ignore_errors=True)
    os.makedirs(shaders)
    jobs = []
    for dg in t['lighting']:      # dual-lobe + ambient + transmission + wet-lighting/glint in the lighting CS
        ll = dumpbin(by_digest[dg], wd, dg[:16])
        a = os.path.join(wd, f'dl_{dg[:16]}.py')
        b = os.path.join(wd, f'amb_{dg[:16]}.py')
        w = os.path.join(wd, f'wl_{dg[:16]}.py')
        gen('gen_duallobe_cs.py', ll, a)
        gen('gen_skinambient_cs.py', ll, b)
        c = os.path.join(wd, f'tr_{dg[:16]}.py')
        gen('gen_transmission_cs.py', ll, c)  # ordinary lights only (area lights gated off)
        gen('gen_wetlighting_cs.py', ll, w)   # wet boost + glint, both at D*V*F
        jobs.append((dg, [a, b, c, w], [dg]))
    for dg in t['blur']:          # Burley-profile weights in the screen-space blur CS
        # gen_golubev_blur.py, fixed 2026-12-12: taps sampled for the same 0.35 profile width the
        # weights use and clipped to the blur disc (the first version sampled ~0.1 wide: weight spikes on
        # the sparse outer taps speckled close-ups). sssblur_burley.py is the rollback.
        dbg = ['blur_tapdebug.py'] if os.environ.get('SKINSSS_BLUR_DEBUG') == '1' else []  # diagnostic tint
        jobs.append((dg, ['gen_golubev_blur.py'] + dbg, [dg]))
    for dg, also in t['wetskin']:  # wet skin in the replay-quality head / arms PS, also used for the game camera
        ll = dumpbin(by_digest[dg], wd, dg[:16])
        spec = os.path.join(wd, f'ws_{dg[:16]}.py')
        gen('gen_wetskin_ps.py', ll, spec)
        jobs.append((dg, [spec], [dg] + list(also)))
    for dg, specs, names in jobs:
        new = L.patch_shader(dg[:16], by_digest[dg], specs, os.path.join(wd, 'build'))
        for n in names:
            open(os.path.join(shaders, n + '.mod.dxbc'), 'wb').write(new)
        print(dg[:16], 'ok', '+'.join(os.path.basename(s) for s in specs))
    print('wrote', len(os.listdir(shaders)), 'shaders to', shaders)


if __name__ == '__main__':
    main(sys.argv[1])
