# extract_guides.py <out dir> - decode the game's own face/chest/legs sweat-streak maps (char/fpglobal.iff) to PNG.
# sweatgen.py uses their alpha as the guide for where sweat appears. Read-only on the game install (NBA2K27_DIR).
# Output is game-derived: keep it out of repos.
import io
import os
import sys
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'common'))
from nba_archive import byname, unpack, zipof, tree   # noqa: E402
from tldtex import decode                            # noqa: E402


def main(out):
    os.makedirs(out, exist_ok=True)
    z = zipof('char/fpglobal.iff')
    for p in ('face', 'chest', 'legs'):
        t = tree(z.read(f'{p}_sweatstreaks.TXTR'))
        t = t if 'Width' in t else list(t.values())[0]
        h = t['Binary'].split('.')[1]

        def by_hash(ext):
            hit = [n for n in byname if n.startswith('shared/%s/' % h[:2]) and n.endswith('.' + h + ext)]
            return unpack(byname[hit[0]]) if hit else None
        tld = z.read(t['Binary']) if t['Binary'] in z.namelist() else by_hash('.tld')
        try:
            m0 = by_hash('.mip0')
        except FileNotFoundError:     # some installs lack the packs holding mip 0: the guide is blurred anyway
            m0 = None
        dds = decode(t, tld, m0)
        Image.open(io.BytesIO(dds)).convert('RGBA').resize((t['Width'], t['Height']), Image.BILINEAR).save(os.path.join(out, p + '.png'))
        print(p, t['Width'], t['Height'], t['Format'])


if __name__ == '__main__':
    main(sys.argv[1])
