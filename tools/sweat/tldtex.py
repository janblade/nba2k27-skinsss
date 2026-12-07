# tldtex.py - decode a 2K .tld (Oodle LZ segments, optional BC7Prep) to a DDS mip chain with the game's own Oodle DLLs.
# decode(txtr_dict, tld_bytes) -> bytes (DDS). Read-only use of the game install.
import ctypes
import struct
import sys

sys.path.insert(0, r'D:/DEV/OptiScaler-NR/_re-evidence/2026-11-11-nba2k27-face-tool')
from k2 import G, _f  # noqa: E402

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


def decode(t, tld):
    segs = t.get('Segments') or [{'FileOffset': 32, 'FileSize': len(tld) - 32, 'MemorySize': t['PixelDataSize']}]
    mem = bytearray(t['PixelDataSize'])
    for s in segs:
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
    return dds_header(t['Width'], t['Height'], t['Mips'], t['Format']) + bytes(mem)
