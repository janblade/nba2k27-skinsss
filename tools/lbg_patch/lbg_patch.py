# lbg_patch.py - patches the skin pixel shaders inside an NBA 2K27 localbuildglobal.iff (a stored zip).
#
#   python lbg_patch.py build  [--iff IN] [--out OUT] [--only NAME,...]   -> writes a patched copy (never in place)
#   python lbg_patch.py install [--out OUT]                                -> backs up mods\localbuildglobal.iff, copies OUT
#   python lbg_patch.py restore [BACKUP]                                   -> puts a backup back into mods\
#   python lbg_patch.py status [--iff IN]                                  -> which targets are present/patched
#
# Per target shader (manifest.TARGETS):  entry bytes -> dxc -dumpbin -> patch specs (tools/dxa/patch_ir) -> dxa ->
# drop parts the original lacks (STAT) -> dxv -o (validate + sign) -> checks (ISG1/OSG1/SFI0/PSV0 unchanged,
# disassembly == patched IR) -> new entry. All other entries are copied byte-for-byte, same order, stored.
# IN defaults to the user's mods copy (keeps ArenaLight's edits). Shaders already patched by this tool are skipped
# (sha256 recorded in WORK\patched.json). Refuses install/restore while NBA2K27.exe runs. Work files: WORK (H:).
# Output contains game-derived bytes: keep it on H:/the game folder, never in a repo.
import argparse, hashlib, json, os, re, shutil, struct, subprocess, sys, time, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))                     # _skin-sss
sys.path.insert(0, os.path.join(ROOT, 'tools', 'dxa'))
import patch_ir                                                     # noqa: E402

GAME = os.environ.get('NBA2K27_DIR', r'C:/Program Files (x86)/Steam/steamapps/common/NBA 2K27')
MODS_IFF = os.path.join(GAME, 'mods', 'localbuildglobal.iff')
WORK = os.environ.get('SKINSSS_WORK', os.path.join(ROOT, '_work', 'lbg_patch'))
OUT_DEFAULT = os.path.join(WORK, 'out', 'localbuildglobal.iff')
BACKUPS = os.path.join(WORK, 'backup')
DXA_BIN = os.path.join(ROOT, '_deps', 'dxc-build', 'bin')         # dxa.exe + dxcompiler.dll + dxil.dll
DXA = os.path.join(DXA_BIN, 'dxa.exe')
PATCHES = os.path.join(ROOT, 'tools', 'dxa', 'patches')
STATE = os.path.join(WORK, 'patched.json')


def tool(name):
    p = shutil.which(name)
    if not p:
        sys.exit(f'{name} not on PATH (DirectX Shader Compiler)')
    return p


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    return r.returncode, r.stdout + r.stderr


def sha(b):
    return hashlib.sha256(b).hexdigest()


# --- DXBC container ---------------------------------------------------------------------------------------------
def parts(b):
    if b[:4] != b'DXBC':
        raise ValueError('not a DXBC container')
    n = struct.unpack_from('<I', b, 28)[0]
    out = []
    for i in range(n):
        o = struct.unpack_from('<I', b, 32 + 4 * i)[0]
        fcc, size = b[o:o + 4], struct.unpack_from('<I', b, o + 4)[0]
        out.append((fcc, b[o + 8:o + 8 + size]))
    return out


def container(ps, version=b'\x01\x00\x00\x00'):
    hdr = 32 + 4 * len(ps)
    offs, body, o = [], b'', hdr
    for fcc, data in ps:
        offs.append(o)
        chunk = fcc + struct.pack('<I', len(data)) + data
        body += chunk
        o += len(chunk)
    return (b'DXBC' + b'\0' * 16 + version + struct.pack('<II', o, len(ps)) +
            b''.join(struct.pack('<I', x) for x in offs) + body)         # digest zero: dxv signs it


# --- one shader -------------------------------------------------------------------------------------------------
def patch_shader(name, orig, specs, wd):
    os.makedirs(wd, exist_ok=True)
    f_orig = os.path.join(wd, f'{name}.orig.dxbc')
    open(f_orig, 'wb').write(orig)
    rc, dis = run([tool('dxc'), '-dumpbin', f_orig])
    if rc:
        raise RuntimeError(f'dxc -dumpbin failed:\n{dis[-2000:]}')
    lines = dis.splitlines()
    for s in specs:
        lines = patch_ir.apply(lines, patch_ir.load_edits(os.path.join(PATCHES, s)), s)
    ir = '\n'.join(patch_ir.strip_comments(lines)) + '\n'
    f_ll = os.path.join(wd, f'{name}.patched.ll')
    open(f_ll, 'w', encoding='utf-8', newline='\n').write(ir)

    f_asm = os.path.join(wd, f'{name}.asm.dxbc')
    rc, log = run([DXA, f_ll, f'-o={f_asm}'])
    if rc or not os.path.exists(f_asm):
        raise RuntimeError(f'dxa failed:\n{log[-3000:]}')
    want = [p[0] for p in parts(orig)]
    asm = dict(parts(open(f_asm, 'rb').read()))
    missing = [f for f in want if f not in asm and f != b'HASH']
    if missing:
        raise RuntimeError(f'dxa output lacks parts {missing}')
    # original part order; HASH is recomputed by the validator, so keep the original placeholder size
    ps = [(f, asm.get(f, b'\0' * 20) if f == b'HASH' else asm[f]) for f in want]
    f_uns = os.path.join(wd, f'{name}.unsigned.dxbc')
    f_new = os.path.join(wd, f'{name}.dxbc')
    open(f_uns, 'wb').write(container(ps))
    rc, log = run([tool('dxv'), f_uns, f'-o={f_new}'])
    if rc or 'Validation succeeded' not in log:
        raise RuntimeError(f'dxv failed:\n{log[-3000:]}')
    new = open(f_new, 'rb').read()
    if new[4:20] == b'\0' * 16:
        raise RuntimeError('dxv did not sign the container')

    # checks: interface parts unchanged, and the signed shader disassembles to exactly our IR
    po, pn = dict(parts(orig)), dict(parts(new))
    for f in (b'SFI0', b'ISG1', b'OSG1', b'PSV0'):
        if f in po and po[f] != pn.get(f):
            raise RuntimeError(f'part {f.decode()} changed (bindings/signature must stay identical)')
    # (compare printer output with printer output: dxa's own assembly vs the signed container, inline comments off)
    def canon(f):
        rc, d = run([tool('dxc'), '-dumpbin', f])
        return [re.sub(r'\s*;.*$', '', l) for l in patch_ir.strip_comments(d.splitlines())]
    c_asm, c_new = canon(f_asm), canon(f_new)
    if c_asm != c_new:
        open(os.path.join(wd, f'{name}.redis.ll'), 'w', encoding='utf-8').write('\n'.join(c_new))
        raise RuntimeError('signed shader does not disassemble like the dxa output (see .redis.ll)')
    n_ins = sum(1 for l in c_new if re.match(r'\s+%[\w.]+ = ', l))
    n_ref = len([l for l in ir.splitlines() if re.match(r'\s+%[\w.]+ = ', l)])
    if n_ins != n_ref:
        raise RuntimeError(f'instruction count {n_ins} != patched IR {n_ref}')
    return new


# --- commands ---------------------------------------------------------------------------------------------------
def load_state():
    return json.load(open(STATE)) if os.path.exists(STATE) else {}


def game_running():
    rc, out = run(['tasklist', '/FI', 'IMAGENAME eq NBA2K27.exe', '/NH'])
    return 'NBA2K27.exe' in out


def targets(only):
    t = runpy_manifest()
    if only:
        t = {k: v for k, v in t.items() if k in only}
    return t


def runpy_manifest():
    import runpy
    return runpy.run_path(os.path.join(HERE, 'manifest.py'))['TARGETS']


def entry(name):
    return f'PS.{name}.shader'


def cmd_status(a):
    st = load_state()
    z = zipfile.ZipFile(a.iff)
    names = set(z.namelist())
    for name, specs in targets(None).items():
        e = entry(name)
        if e not in names:
            print(f'{name}: MISSING from {a.iff}')
            continue
        h = sha(z.read(e))
        tag = 'patched by lbg_patch' if h in st.get('outputs', {}) else (
            'original (known)' if h == st.get('originals', {}).get(name) else 'unpatched / unknown build')
        print(f'{name}: {tag}  specs={specs}')


def cmd_build(a):
    for p in (DXA, os.path.join(DXA_BIN, 'dxil.dll')):
        if not os.path.exists(p):
            sys.exit(f'missing {p} (run tools/dxa/build_dxa.ps1; copy dxil.dll from the DXC install)')
    if os.path.abspath(a.out).lower() == os.path.abspath(a.iff).lower():
        sys.exit('--out must differ from --iff (build never writes in place; use install)')
    st = load_state()
    st.setdefault('outputs', {}), st.setdefault('originals', {})
    zin = zipfile.ZipFile(a.iff)
    names = set(zin.namelist())
    stamp = time.strftime('%Y%m%d-%H%M%S')
    wd = os.path.join(WORK, 'build', stamp)
    repl, fails = {}, []
    for name, specs in targets(a.only).items():
        specs = specs + [s for s in (a.extra or []) if name[:4] in s]   # e.g. diag_tint_eaa2.py for eaa2 only
        e = entry(name)
        if e not in names:
            fails.append(f'{name}: not in iff (shader renamed by a game update?)')
            continue
        orig = zin.read(e)
        if sha(orig) in st['outputs']:
            print(f'{name}: already patched, kept as is')
            continue
        try:
            repl[e] = patch_shader(name, orig, specs, wd)
            if not a.extra:
                st['originals'][name] = sha(orig)
                st['outputs'][sha(repl[e])] = {'name': name, 'specs': specs, 'built': stamp}
            print(f'{name}: patched {len(orig)} -> {len(repl[e])} bytes ({", ".join(specs)})')
        except patch_ir.PatchError as x:
            fails.append(f'{name}: {x}\n    -> this shader build differs from the one the spec was written for; re-anchor the spec')
        except Exception as x:
            fails.append(f'{name}: {x}')
    if fails:
        print('FAILED:\n  ' + '\n  '.join(fails))
        if not a.partial:
            sys.exit('nothing written (use --partial to write the shaders that did patch)')
    if not repl:
        sys.exit('no shader changed; nothing written')
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    tmp = a.out + '.tmp'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_STORED) as zo:
        for i in zin.infolist():
            data = repl.get(i.filename) or zin.read(i)
            zi = zipfile.ZipInfo(i.filename, i.date_time)
            zi.compress_type, zi.external_attr = zipfile.ZIP_STORED, i.external_attr
            zo.writestr(zi, data)
    # verify: same entries, same order; untouched entries byte-identical
    zc = zipfile.ZipFile(tmp)
    if [i.filename for i in zc.infolist()] != [i.filename for i in zin.infolist()]:
        sys.exit('verify failed: entry list differs')
    for i in zin.infolist():
        if zc.read(i.filename) != repl.get(i.filename, None) and i.filename not in repl:
            if zc.read(i.filename) != zin.read(i):
                sys.exit(f'verify failed: {i.filename} changed')
    zc.close()
    os.replace(tmp, a.out)
    json.dump(st, open(STATE, 'w'), indent=1)
    print(f'wrote {a.out}  ({len(repl)} shader(s) replaced, {len(zin.infolist())} entries)  work: {wd}')


def cmd_install(a):
    if game_running():
        sys.exit('NBA2K27.exe is running: close the game first')
    if not os.path.exists(a.out):
        sys.exit(f'{a.out} missing: run build first')
    os.makedirs(BACKUPS, exist_ok=True)
    if os.path.exists(MODS_IFF):
        bk = os.path.join(BACKUPS, f'localbuildglobal.{time.strftime("%Y%m%d-%H%M%S")}.iff')
        shutil.copy2(MODS_IFF, bk)
        if sha(open(bk, 'rb').read()) != sha(open(MODS_IFF, 'rb').read()):
            sys.exit('backup verify failed; nothing installed')
        print(f'backup: {bk}')
    shutil.copy2(a.out, MODS_IFF)
    print(f'installed {a.out} -> {MODS_IFF}')


def cmd_restore(a):
    if game_running():
        sys.exit('NBA2K27.exe is running: close the game first')
    bks = sorted(f for f in os.listdir(BACKUPS) if f.endswith('.iff')) if os.path.isdir(BACKUPS) else []
    src = a.backup or (os.path.join(BACKUPS, bks[-1]) if bks else None)
    if not src or not os.path.exists(src):
        sys.exit('no backup found')
    shutil.copy2(src, MODS_IFF)
    print(f'restored {src} -> {MODS_IFF}')


def main():
    ap = argparse.ArgumentParser(description='NBA 2K27 localbuildglobal.iff skin shader patcher')
    sub = ap.add_subparsers(dest='cmd', required=True)
    b = sub.add_parser('build')
    b.add_argument('--iff', default=MODS_IFF)
    b.add_argument('--out', default=OUT_DEFAULT)
    b.add_argument('--only', type=lambda s: set(s.split(',')))
    b.add_argument('--partial', action='store_true')
    b.add_argument('--extra', type=lambda s: s.split(','),
                   help='extra spec(s) appended for targets whose name starts with the 4 hex in the spec name '
                        '(diagnostics, e.g. diag_tint_eaa2.py); output is never recorded as a normal patch')
    i = sub.add_parser('install')
    i.add_argument('--out', default=OUT_DEFAULT)
    r = sub.add_parser('restore')
    r.add_argument('backup', nargs='?')
    s = sub.add_parser('status')
    s.add_argument('--iff', default=MODS_IFF)
    a = ap.parse_args()
    os.makedirs(WORK, exist_ok=True)
    {'build': cmd_build, 'install': cmd_install, 'restore': cmd_restore, 'status': cmd_status}[a.cmd](a)


if __name__ == '__main__':
    main()
