# blender -b -P blender_lookdev.py -- <body.obj> <part> <out.png> <level> <map png> [<map png> ...]
# Look-dev render of sweat maps on the exported player mesh (Cycles). Maps are wired like our wet-skin shader; the tiled
# micro-sweat map (sweat_normal.png) is read from the same folder. One render per map: <out>_0.png, <out>_1.png, ...
import os
import sys
import bpy
import numpy as np

argv = sys.argv[sys.argv.index('--') + 1:]
obj_path, part, out_png, level = argv[0], argv[1], argv[2], float(argv[3])
maps = argv[4:]
VIEWS = {   # camera location / target in Blender space (OBJ Y-up imported as Z-up, face looks towards -Y)
    'face': ((16.0, -62.0, 72.0), (0.0, 0.0, 65.0), 30.0),
    'face_front': ((0.0, -55.0, 64.0), (0.0, 0.0, 63.0), 30.0),
    'chest': ((-30.0, -110.0, 40.0), (-30.0, 0.0, 30.0), 50.0),
    'arm': ((-58.0, -50.0, 45.0), (-25.0, 0.0, 37.0), 50.0),
    'legs': ((0.0, -120.0, -55.0), (0.0, 0.0, -55.0), 50.0),
}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
prefs = bpy.context.preferences.addons['cycles'].preferences
try:
    prefs.compute_device_type = 'OPTIX'
    prefs.get_devices()
    for d in prefs.devices:
        d.use = True
    sc.cycles.device = 'GPU'
except Exception as e:
    print('GPU setup failed, CPU:', e)
sc.cycles.samples = 400
sc.cycles.use_denoising = False     # the denoiser eats the micro beads
sc.render.resolution_x = 900
sc.render.resolution_y = 900
sc.view_settings.view_transform = 'AgX'

bpy.ops.wm.obj_import(filepath=obj_path, use_split_groups=True)
grp = 'face' if part.startswith('face') else 'chest' if part == 'arm' else part
keep = [o for o in sc.objects if o.type == 'MESH' and o.name.split('.')[0] == grp]
for o in list(sc.objects):
    if o.type == 'MESH' and o not in keep:
        bpy.data.objects.remove(o)
ob = keep[0]
bpy.context.view_layer.objects.active = ob
ob.select_set(True)
bpy.ops.object.shade_smooth()

world = bpy.data.worlds.new('w')
sc.world = world
world.use_nodes = True
bg = world.node_tree.nodes['Background']
bg.inputs[0].default_value = (0.06, 0.065, 0.075, 1)
bg.inputs[1].default_value = 1.0


def light(name, kind, loc, rot, energy, size, color=(1, 1, 1)):
    d = bpy.data.lights.new(name, kind)
    d.energy = energy
    d.color = color
    if kind == 'AREA':
        d.size = size
    o = bpy.data.objects.new(name, d)
    o.location = loc
    o.rotation_euler = rot
    sc.collection.objects.link(o)


# arena-ish: a big warm-white key from above-front, a cool rim, an overhead bank
light('key', 'AREA', (-40, -70, 120), (np.radians(40), 0, np.radians(-30)), 90000, 40)
light('rim', 'AREA', (60, 60, 90), (np.radians(-50), np.radians(30), np.radians(140)), 50000, 30, (0.85, 0.9, 1.0))
light('top', 'AREA', (0, -10, 170), (0, 0, 0), 60000, 80)

cam_d = bpy.data.cameras.new('cam')
cam = bpy.data.objects.new('cam', cam_d)
sc.collection.objects.link(cam)
sc.camera = cam
loc, tgt, lens_mm = VIEWS[part]
cam.location = loc
d = np.array(tgt) - np.array(loc)
cam_d.lens = 85 if part.startswith('face') else 50
import mathutils
cam.rotation_euler = mathutils.Vector(d.tolist()).to_track_quat('-Z', 'Y').to_euler()


def material(map_path):
    """map dir/<part>.png + sweat_normal.png, wired like gen_wetskin_ps.py v15 ('v14' in the path: the v14 shader)."""
    old = 'v14' in map_path
    m = bpy.data.materials.new('skin')
    m.use_nodes = True
    N, Lk = m.node_tree.nodes, m.node_tree.links
    bsdf = N['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = (0.30, 0.17, 0.11, 1)
    bsdf.inputs['Subsurface Weight'].default_value = 1.0
    bsdf.inputs['Subsurface Radius'].default_value = (1.0, 0.37, 0.19)
    bsdf.inputs['Subsurface Scale'].default_value = 0.35
    bsdf.inputs['IOR'].default_value = 1.4

    def op(kind, a, b=None, clamp=False):
        n = N.new('ShaderNodeMath')
        n.operation = kind
        n.use_clamp = clamp
        for i, v in enumerate((a, b)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            elif v is not None:
                Lk.new(v, n.inputs[i])
        return n.outputs[0]

    def mul(a, b, clamp=False):
        return op('MULTIPLY', a, b, clamp)

    def lerp(a, b, t):
        return op('ADD', a, mul(op('SUBTRACT', b, a), t))

    def tex(path, scale=None):
        t = N.new('ShaderNodeTexImage')
        t.image = bpy.data.images.load(path)
        t.image.colorspace_settings.name = 'Non-Color'
        t.image.alpha_mode = 'CHANNEL_PACKED'
        if scale:
            uv, mp = N.new('ShaderNodeUVMap'), N.new('ShaderNodeMapping')
            mp.inputs['Scale'].default_value = (scale, scale, 1)
            Lk.new(uv.outputs[0], mp.inputs[0])
            Lk.new(mp.outputs[0], t.inputs[0])
        sp = N.new('ShaderNodeSeparateColor')
        Lk.new(t.outputs['Color'], sp.inputs[0])
        return (op('SUBTRACT', mul(sp.outputs[0], 2.0), 1.0), op('SUBTRACT', mul(sp.outputs[1], 2.0), 1.0),
                sp.outputs[2], t.outputs['Alpha'])
    sx, sy, sb, sa = tex(map_path)
    tx, ty, _, ta = tex(os.path.join(os.path.dirname(map_path), 'sweat_normal.png'),
                        (2 - level) * (13 if part.startswith('face') else 30))
    REGION = 0.6                                            # the game's region mask (varies over the body)
    past = op('SUBTRACT', level, op('SUBTRACT', 1.05, mul(sa, 0.8)))
    if old:
        rev = op('GREATER_THAN', past, 0.0)
        raised = mul(op('GREATER_THAN', sb, 0.3), rev)
        film, bead, target = mul(mul(sb, rev), REGION), ta, 0.09
    else:
        rev = mul(past, 8.0, True)
        raised = mul(mul(op('SUBTRACT', sb, 0.45), 1 / 0.55, True), rev)
        film = mul(op('MINIMUM', mul(sb, 0.38 / 0.45), 0.38), rev)
        bead, target = mul(op('SUBTRACT', ta, 0.15), 1 / 0.85, True), 0.10
    wet = op('MAXIMUM', op('MAXIMUM', film, raised), mul(ta, level * REGION))
    nw = mul(op('MAXIMUM', raised, mul(bead, level * REGION)), 1.5, True)
    nx, ny = (mul(lerp(t, mul(s_, level if old else 1.0), raised), nw) for t, s_ in ((tx, sx), (ty, sy)))
    comb = N.new('ShaderNodeCombineColor')
    Lk.new(op('ADD', mul(nx, 0.5), 0.5), comb.inputs[0])
    Lk.new(op('ADD', mul(ny, 0.5), 0.5), comb.inputs[1])
    nz = op('SQRT', op('SUBTRACT', 1.0, op('ADD', mul(nx, nx), mul(ny, ny)), True))
    Lk.new(op('ADD', mul(nz, 0.5), 0.5), comb.inputs[2])
    nm = N.new('ShaderNodeNormalMap')
    nm.uv_map = ob.data.uv_layers[0].name
    Lk.new(comb.outputs[0], nm.inputs['Color'])
    Lk.new(nm.outputs[0], bsdf.inputs['Normal'])
    Lk.new(lerp(0.50, lerp(0.21, target, raised), wet), bsdf.inputs['Roughness'])
    return m


tiles = []
for i, mp in enumerate(maps):
    ob.data.materials.clear()
    ob.data.materials.append(material(mp))
    p = out_png.replace('.png', f'_{i}.png')
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    tiles.append(p)
print('TILES', ' '.join(tiles))
