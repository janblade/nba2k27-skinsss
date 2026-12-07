# nba_archive.py - read-only access to NBA 2K27's archives (the game's `manifest` + 0A..0Z packs), using the game's own
# Oodle DLL from the install. Nothing is written to the game folder.
#   NBA2K27_DIR   game install (default: the Steam library path below)
#   zipof(path)   an archive entry that is itself a zip (e.g. 'localbuildglobal.iff', 'char/fpglobal.iff')
#   tree(bytes)   parse 2K's binary key/value tree (TXTR records)
import ctypes
import io
import os
import struct
import zipfile

G = os.environ.get('NBA2K27_DIR', r'C:/Program Files (x86)/Steam/steamapps/common/NBA 2K27').replace(chr(92), '/').rstrip('/') + '/'
if not os.path.exists(G + 'manifest'):
    raise SystemExit(f'NBA 2K27 not found at {G} (set NBA2K27_DIR to the game folder)')
_oo = ctypes.WinDLL(G + 'data/oodle/oo2core_9_win64.dll')
_f = _oo.OodleLZ_Decompress
_f.restype = ctypes.c_ssize_t
_f.argtypes = ([ctypes.c_char_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_ssize_t] + [ctypes.c_int] * 3 +
               [ctypes.c_void_p, ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ssize_t,
                ctypes.c_int])
rows = [l.split(',') for l in open(G + 'manifest', 'r', errors='replace').read().splitlines()]
byname = {r[0]: r for r in rows}


def unpack(r):
    with open(G + r[1], 'rb') as fh:
        fh.seek(int(r[2]))
        d = fh.read(int(r[3]))
    if d[:2] != b'\x1f\x8b':
        return d
    n = struct.unpack('<I', d[-4:])[0]
    b = ctypes.create_string_buffer(n)
    return b.raw if _f(d[16:-8], len(d) - 24, b, n, 1, 0, 0, None, 0, None, None, None, 0, 3) == n else None


def zipof(path):
    return zipfile.ZipFile(io.BytesIO(unpack(byname[path])))


def tree(s):
    NS = 40

    def cstr(o):
        e = s.find(b'\0', o, o + 500)
        return s[o:e].decode('latin1') if e >= 0 else None

    def node(i):
        o = 0x10 + i * NS
        nr, h, t, a, c, v, w = struct.unpack_from('<QIIIIQQ', s, o)
        return o, (cstr(o + nr - 1) if nr else None), t & 0xffff, c, v

    def walk(i):
        o, n, t, c, v = node(i)
        if t in (1, 2):
            j = i + 1
            ch = []
            for _ in range(c):
                x, j = walk(j)
                ch.append(x)
            return (n, t, ch), j
        if t == 5:
            val = struct.unpack('<d', struct.pack('<Q', v))[0]
        elif t == 6:
            val = struct.unpack('<q', struct.pack('<Q', v))[0]
        elif t == 3:
            val = cstr(o + 0x18 + v - 1)
        else:
            val = None
        return (n, t, val), i + 1

    def obj(x):
        n, t, v = x
        return {c[0]: obj(c) for c in v} if t == 1 else [obj(c) for c in v] if t == 2 else v
    return obj(walk(0)[0])
