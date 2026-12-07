# build_sweat.py <out dir> [head id] - builds the sweat override <out>/mods/char/fpglobal.iff from your own install
# (NBA2K27_DIR). Steps, all in <out>/_sweat:
#   1. export_body.py     one player's LOD0 body mesh (default head 4090; any player works, the UV layout is shared)
#   2. flowfield.py       per body part, the UV direction sweat runs
#   3. extract_guides.py  the game's own sweat maps (only their alpha is used: where sweat appears)
#   4. sweatgen.py        our sweat maps (face, chest = arms, legs); beadtile.py the tiled micro-bead map
#   5. sweatpack.py       the full fpglobal.iff with our maps
# Everything written here is game-derived: keep <out> out of repos.
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SW = os.path.join(os.path.dirname(HERE), 'sweat')


def run(script, *args):
    print('>', script, *args)
    r = subprocess.run([sys.executable, os.path.join(SW, script), *map(str, args)])
    if r.returncode:
        sys.exit(f'{script} failed ({r.returncode})')


def main(out, head=4090):
    w = os.path.join(out, '_sweat')
    mesh, flow, orig, gen = (os.path.join(w, d) for d in ('mesh', 'flow', 'orig', 'gen'))
    for d in (mesh, flow, orig, gen, os.path.join(out, 'mods', 'char')):
        os.makedirs(d, exist_ok=True)
    run('export_body.py', head, mesh)
    run('flowfield.py', os.path.join(mesh, 'png%05d_body.obj' % int(head)), flow, 512)
    run('extract_guides.py', orig)
    for p in ('face', 'chest', 'legs'):
        run('sweatgen.py', p, os.path.join(orig, p + '.png'), os.path.join(flow, p + '_flow.npy'),
            os.path.join(gen, p + '.png'), 1)
    run('beadtile.py', os.path.join(gen, 'sweat_normal.png'), 7)
    run('sweatpack.py', gen, os.path.join(out, 'mods', 'char', 'fpglobal.iff'))


if __name__ == '__main__':
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 4090)
