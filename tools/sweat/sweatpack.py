# sweatpack.py <gen dir> <out iff> - build a full mods\char\fpglobal.iff with our sweat maps.
#   - every entry of the game's char/fpglobal.iff is copied unchanged (read from the archives, never written there);
#   - face/chest/legs_sweatstreaks (pixel data normally in the shared archive store): text TXTR (the game's fields,
#     Min/Max updated) + <stem>.dds next to it, the format the user's other mods already load;
#   - sweat_normal (its .tld lives inside fpglobal, stored unpacked): the .tld is rewritten in place, same size;
#   - torso_sweatstreaks is left alone (under the jersey; the game's map is empty).
# Output is game-derived: keep it out of repos.
import io
import json
import os
import sys
import zipfile
import numpy as np
from PIL import Image

sys.path.insert(0, r'D:/DEV/OptiScaler-NR/_re-evidence/2026-11-11-nba2k27-face-tool')
if os.environ.get('K2DIR'):        # a k2.py pointing at another game install (e.g. after an update)
    sys.path.insert(0, os.environ['K2DIR'])
from k2 import zipof, tree            # noqa: E402
from bc7m6 import encode_image, mip_chain   # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from tldtex import dds_header         # noqa: E402

STREAKS = ['face', 'chest', 'legs']


def txtr_text(name, t):
    def fmt(v, ind):
        if isinstance(v, dict):
            inner = ',\n'.join('\t' * (ind + 1) + json.dumps(k) + ': ' + fmt(x, ind + 1) for k, x in v.items())
            return '{\n' + inner + '\n' + '\t' * ind + '}'
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return '[\n' + '\t' * (ind + 1) + ', '.join(fmt(x, ind + 1) for x in v) + '\n' + '\t' * ind + ']'
        if isinstance(v, list):
            return '[ ' + ', '.join('%.9g' % x if isinstance(x, float) else str(x) for x in v) + ' ]'
        if isinstance(v, float):
            return '%.9g' % v
        return json.dumps(v)
    return (json.dumps(name) + ': ' + fmt(t, 0) + '\n').encode('utf-8')


def bc7_chain(img, mips):
    return b''.join(encode_image(l) for l in mip_chain(img.astype(np.float64), mips))


def main(gen, out):
    zin = zipof('char/fpglobal.iff')
    names = zin.namelist()
    repl, extra = {}, []
    for p in STREAKS:
        n = f'{p}_sweatstreaks'
        t = tree(zin.read(n + '.TXTR'))
        t = t if 'Width' in t else list(t.values())[0]
        img = np.array(Image.open(os.path.join(gen, p + '.png')).convert('RGBA'))
        assert img.shape[:2] == (t['Height'], t['Width']), (p, img.shape)
        data = bc7_chain(img, t['Mips'])
        assert len(data) == t['PixelDataSize'], (p, len(data), t['PixelDataSize'])
        dds = dds_header(t['Width'], t['Height'], t['Mips'], t['Format']) + data
        dec = np.array(Image.open(io.BytesIO(dds)).convert('RGBA')).astype(np.float64)
        print(p, 'bc7 rmse %.2f' % np.sqrt(((dec - img) ** 2).mean()))
        t = dict(t)
        t['Min'] = [float(x) for x in img.reshape(-1, 4).min(0) / 255.0]
        t['Max'] = [float(x) for x in img.reshape(-1, 4).max(0) / 255.0]
        repl[n + '.TXTR'] = txtr_text(n, t)
        extra.append((t['Binary'].rsplit('.', 1)[0] + '.dds', dds))
    # droplet tile: same-size unpacked .tld
    t = tree(zin.read('sweat_normal.TXTR'))
    t = t if 'Width' in t else list(t.values())[0]
    tldname = t['Binary']
    old = zin.read(tldname)
    img = np.array(Image.open(os.path.join(gen, 'sweat_normal.png')).convert('RGBA'))
    data = bc7_chain(img, t['Mips'])
    assert len(old) == 32 + len(data), (len(old), len(data))
    repl[tldname] = old[:32] + data
    with zipfile.ZipFile(out, 'w') as zo:
        for it in zin.infolist():
            d = repl.get(it.filename, None)
            if d is None:
                d = zin.read(it.filename)
            zi = zipfile.ZipInfo(it.filename, it.date_time)
            zi.compress_type = it.compress_type
            zi.external_attr = it.external_attr
            zo.writestr(zi, d)
        for n, d in extra:
            zi = zipfile.ZipInfo(n, (2026, 12, 5, 0, 0, 0))
            zi.compress_type = zipfile.ZIP_DEFLATED
            zo.writestr(zi, d)
    print('wrote', out, os.path.getsize(out), 'entries', len(names) + len(extra))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
