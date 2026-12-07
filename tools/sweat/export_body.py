# export_body.py <player head id> <out dir> - export one player's LOD0 skin body (face / arms / torso / legs prims of
# hihead.SCNE) from your own install (NBA2K27_DIR) as <out>/png<id>_body.obj, one OBJ group per body part.
# flowfield.py uses it for the direction sweat runs. Read-only on the game; the output is game-derived (keep it local).
import os
import struct
import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'common'))
from nba_archive import byname, unpack, zipof, tree   # noqa: E402

PARTS = {'torso_shader': 'torso', 'arms_shader': 'chest', 'legs_shader': 'legs', 'face_shader': 'face'}


def main(head, out):
    hid = 'png%05d' % int(head)
    os.makedirs(out, exist_ok=True)
    M = tree(zipof(f'char/sig/{hid}.iff').read('hihead.SCNE'))['Model']['hihead']

    def shared(name):
        h = name.split('.')[1]
        return unpack(byname['shared/%s/%s' % (h[:2], name.lower())])
    ib = shared(M['IndexBuffer']['Binary'])
    s0 = shared(M['VertexStream'][0]['Binary'])
    s1 = shared(M['VertexStream'][1]['Binary'])
    VF = M['VertexFormat']
    po, ps = VF['POSITION0']['Offset'], VF['POSITION0']['Scale']
    to, ts = VF['TEXCOORD0']['Offset'], VF['TEXCOORD0']['Scale']
    P, UV = [], []
    for i in range(len(s0) // 8):
        q = struct.unpack_from('<Q', s0, i * 8)[0]
        raw = (q & 0x1FFFFF, (q >> 21) & 0x1FFFFF, (q >> 42) & 0x3FFFFF)
        P.append(tuple(raw[k] * ps[k] + po[k] for k in range(3)))
        u, v = struct.unpack_from('<hh', s1, i * 16 + 4)
        UV.append((max(-1, u / 32767) * ts[0] + to[0], max(-1, v / 32767) * ts[1] + to[1]))
    idx = struct.unpack('<%dH' % (len(ib) // 2), ib)
    cur, groups = None, {}
    for p in M['Prim']:            # Material None continues the previous material
        cur = p.get('Material') or cur
        if cur in PARTS:
            groups.setdefault(PARTS[cur], []).extend(idx[p['Start']:p['Start'] + p['Count']])
    used = sorted({v for t in groups.values() for v in t})
    remap = {v: i + 1 for i, v in enumerate(used)}
    path = os.path.join(out, f'{hid}_body.obj')
    with open(path, 'w') as f:
        f.write(f'# NBA 2K27 {hid} LOD0 skin body (local export, do not share)\n')
        for v in used:
            f.write('v %.5f %.5f %.5f\n' % P[v])
        for v in used:
            u, w = UV[v]
            f.write('vt %.6f %.6f\n' % (u % 1.0, 1 - w))
        for g, tri in groups.items():
            f.write(f'g {g}\n')
            for k in range(0, len(tri), 3):
                a, b, c = remap[tri[k]], remap[tri[k + 1]], remap[tri[k + 2]]
                f.write('f %d/%d %d/%d %d/%d\n' % (a, a, b, b, c, c))
    print(hid, 'verts', len(used), {g: len(t) // 3 for g, t in groups.items()}, '->', path)
    return path


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
