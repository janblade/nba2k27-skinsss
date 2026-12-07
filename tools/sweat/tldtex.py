# tldtex.py - decode a 2K .tld (Oodle LZ segments, optional BC7Prep) to a DDS mip chain with the game's own Oodle DLLs.
# decode(txtr_dict, tld_bytes) -> bytes (DDS). Read-only use of the game install.
import ctypes
import struct
import sys

import os  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'common'))
from nba_archive import G, _f  # noqa: E402

_rt = ctypes.WinDLL(G + 'data/oodle/oo2texrt_9_win64.dll')
SINT = ctypes.c_ssize_t
_rt.OodleTexRT_BC7Prep_ReadHeader.restype = SINT
_rt.OodleTexRT_BC7Prep_ReadHeader.argtypes = [ctypes.c_void_p, ctypes.POINTER(SINT), ctypes.POINTER(SINT)]
_rt.OodleTexRT_BC7Prep_MinDecodeScratchSize.restype = SINT
_rt.OodleTexRT_BC7Prep_MinDecodeScratchSize.argtypes = [SINT]
_rt.OodleTexRT_BC7Prep_Decode.restype = SINT
_rt.OodleTexRT_BC7Prep_Decode.argtypes = [ctypes.c_void_p, SINT, ctypes.c_void_p, SINT, ctypes.c_void_p, ctypes.c_uint32,
                                          ctypes.c_void_p, SINT]
DXGI = {'BC7_UNORM': 98, 'BC5_UNORM': 83, 'BC1_UNORM': 71}


def dds_header(W, H, M, fmt):
    hdr = bytearray(148)
    hdr[0:4] = b'DDS '
    struct.pack_into('<IIIIIII', hdr, 4, 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x20000, H, W, 0, 0, M)
    struct.pack_into('<II', hdr, 76, 32, 0x4)
    hdr[84:88] = b'DX10'
    struct.pack_into('<I', hdr, 108, 0x1000 | 0x400000 | 0x8)
    struct.pack_into('<IIIII', hdr, 128, DXGI[fmt], 3, 0, 1, 0)
    return bytes(hdr)


def decode(t, tld, mip0=None):
    """TXTR dict + .tld bytes (+ the separate .mip0 bytes when mip 0 is stored outside the .tld) -> DDS bytes."""
    segs = t.get('Segments') or [{'FileOffset': 32, 'FileSize': len(tld) - 32, 'MemorySize': t['PixelDataSize']}]
    m0segs = [s for s in segs if 'MinMip' not in s]
    m0base = min(s['FileOffset'] for s in m0segs) if (m0segs and mip0 is not None) else None
    mem = bytearray(t['PixelDataSize'])
    skip0 = bool(m0segs) and mip0 is None and t.get('Segments') and any(s['FileOffset'] + s['FileSize'] > len(tld) for s in m0segs)
    for s in segs:
        if skip0 and 'MinMip' not in s:
            continue                      # mip 0 lives in a .mip0 we don't have: decode from mip 1 down
        if 'MinMip' not in s and m0base is not None:
            src = mip0[s['FileOffset'] - m0base:s['FileOffset'] - m0base + s['FileSize']]
        else:
            src = tld[s['FileOffset']:s['FileOffset'] + s['FileSize']]
        n = s['MemorySize']
        inf = s.get('InflatedSize', n)
        if s['FileSize'] == inf:
            lz = bytes(src)
        else:
            b = ctypes.create_string_buffer(inf)
            r = _f(src, len(src), b, inf, 1, 0, 0, None, 0, None, None, None, 0, 3)
            assert r == inf, (s, r)
            lz = b.raw
        if 'InflatedSize' in s:
            buf = ctypes.create_string_buffer(lz, len(lz))
            nb, ps = SINT(0), SINT(0)
            e = _rt.OodleTexRT_BC7Prep_ReadHeader(buf, ctypes.byref(nb), ctypes.byref(ps))
            assert e == 0, e
            scratch = ctypes.create_string_buffer(_rt.OodleTexRT_BC7Prep_MinDecodeScratchSize(nb.value))
            out = ctypes.create_string_buffer(n)
            r = _rt.OodleTexRT_BC7Prep_Decode(out, n, ctypes.byref(buf, 48), ps.value, buf, 0, scratch, len(scratch))
            assert r == n, ('bc7prep', r, s)
            dec = out.raw
        else:
            dec = lz
        o = s.get('MemoryOffset', 0)
        mem[o:o + n] = dec
    W, H, M = t['Width'], t['Height'], t['Mips']
    if t.get('Twiddled'):      # byte planes per 8-byte unit, per mip
        import numpy as np
        bb = {'BC7_UNORM': 16, 'BC5_UNORM': 16, 'BC1_UNORM': 8}[t['Format']]
        out, off = bytearray(), 0
        for m in range(M):
            nbk = max(1, (max(1, W >> m) + 3) // 4) * max(1, (max(1, H >> m) + 3) // 4)
            lv = np.frombuffer(bytes(mem[off:off + nbk * bb]), np.uint8)
            off += nbk * bb
            out += np.concatenate([lv[k * nbk * 4:(k + 1) * nbk * 4].reshape(nbk, 4) for k in range(bb // 4)], 1).tobytes()
        mem = out
    if skip0:
        bb = {'BC7_UNORM': 16, 'BC5_UNORM': 16, 'BC1_UNORM': 8}[t['Format']]
        n0 = ((W + 3) // 4) * ((H + 3) // 4) * bb
        return dds_header(max(1, W // 2), max(1, H // 2), M - 1, t['Format']) + bytes(mem[n0:])
    return dds_header(W, H, M, t['Format']) + bytes(mem)
