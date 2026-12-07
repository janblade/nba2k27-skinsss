# lut_dump.py <fpglobal.iff (unpacked zip)> <texture name> <out dir>
# Decodes a small unpacked BC1 texture ("TLD " + 28 bytes + mip chain, optionally 2K-twiddled) to PNG (mip 0) and
# .npy (float RGB, sRGB-encoded values as stored). Game-derived output: keep out of repos.
import json, os, sys, zipfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'common'))
import numpy as np
from PIL import Image
from nba_archive import tree

zp, name, out = sys.argv[1:4]
os.makedirs(out, exist_ok=True)
z = zipfile.ZipFile(zp)
t = tree(z.read(name + '.TXTR'))
t = t if 'Width' in t else list(t.values())[0]
W, H, mips, fmt = t['Width'], t['Height'], t['Mips'], t['Format']
print({k: v for k, v in t.items() if not isinstance(v, (list, dict))})
assert fmt == 'BC1_UNORM', fmt
binname = t['Binary']
stem = binname.rsplit('.', 1)[0] if binname.count('.') >= 2 else binname
tld = next(z.read(i.filename) for i in z.infolist() if i.filename.startswith(stem) and i.filename.endswith('.tld'))
assert tld[:4] == b'TLD ', tld[:4]
data = tld[32:]

def lvl(m):
    return max(1, (max(1, W >> m) + 3) // 4) * max(1, (max(1, H >> m) + 3) // 4) * 8

if t.get('Twiddled') and os.environ.get('LUT_UNTWIDDLE') == '1':  # unpacked images are already in memory order
    plain, off = bytearray(), 0
    for m in range(mips):  # unpacked image: each level its own plane group
        nb = lvl(m) // 8
        lv = np.frombuffer(data[off:off + nb * 8], np.uint8)
        plain += np.concatenate([lv[:nb * 4].reshape(nb, 4), lv[nb * 4:].reshape(nb, 4)], 1).tobytes()
        off += nb * 8
    data = bytes(plain)

def bc1(buf, w, h):
    bw, bh = (w + 3) // 4, (h + 3) // 4
    img = np.zeros((bh * 4, bw * 4, 3), np.float32)
    b = np.frombuffer(buf[:bw * bh * 8], np.uint8).reshape(bh * bw, 8)
    for k in range(bw * bh):
        c0, c1 = int(b[k, 0]) | int(b[k, 1]) << 8, int(b[k, 2]) | int(b[k, 3]) << 8
        def rgb(c):
            return np.array([(c >> 11 & 31) / 31, (c >> 5 & 63) / 63, (c & 31) / 31], np.float32)
        p0, p1 = rgb(c0), rgb(c1)
        pal = [p0, p1, (2 * p0 + p1) / 3, (p0 + 2 * p1) / 3] if c0 > c1 else [p0, p1, (p0 + p1) / 2, np.zeros(3, np.float32)]
        bits = int.from_bytes(bytes(b[k, 4:8]), 'little')
        y0, x0 = (k // bw) * 4, (k % bw) * 4
        for i in range(16):
            img[y0 + i // 4, x0 + i % 4] = pal[bits >> (2 * i) & 3]
    return img[:h, :w]

img = bc1(data, W, H)
np.save(os.path.join(out, name + '.npy'), img)
Image.fromarray((img * 255 + 0.5).astype(np.uint8)).resize((W * 4, H * 4), Image.NEAREST).save(os.path.join(out, name + '_x4.png'))
print(f'{name}: {W}x{H} mips {mips} twiddled {t.get("Twiddled")}')
# rows: y = curvature (0 top .. 1 bottom as stored); columns: x = 0.5 N.L + 0.5
for y in (0, H // 4, H // 2, 3 * H // 4, H - 1):
    row = img[y]
    print(f'  y={y:2}: x=0 {row[0].round(3)}  x=.25 {row[W // 4].round(3)}  x=.5 {row[W // 2].round(3)}  x=.75 {row[3 * W // 4].round(3)}  x=1 {row[-1].round(3)}')
