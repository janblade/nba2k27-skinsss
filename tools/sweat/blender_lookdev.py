# blender -b -P blender_lookdev.py -- <body.obj> <part> <out.png> <level> <map png> [<map png> ...]
# Look-dev render of sweat maps on the exported player mesh (Cycles). The map is wired like NBA 2K27's head shader:
#   revealed = level > 1.05 - 0.8 A ; mask = B * revealed ; sweat normal (RG, OpenGL-style) blended in by
#   saturate(1.75 mask) and scaled by the level ; roughness lerps from dry skin to the wet floor by the mask.
# One render per map, tiled side by side into <out.png>. Skin: Principled BSDF with random-walk subsurface.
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
sc.cycles.samples = 96
sc.cycles.use_denoising = True
sc.render.resolution_x = 760
sc.render.resolution_y = 760
sc.view_settings.view_transform = 'AgX'

bpy.ops.wm.obj_import(filepath=obj_path, use_split_groups=True)
grp = 'face' if part.startswith('face') else part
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
    m = bpy.data.materials.new('skin')
    m.use_nodes = True
    nt = m.node_tree
    N = nt.nodes
    Lk = nt.links
    bsdf = N['Principled BSDF']
    bsdf.inputs['Base Color'].default_value = (0.30, 0.17, 0.11, 1)
    bsdf.inputs['Subsurface Weight'].default_value = 1.0
    bsdf.inputs['Subsurface Radius'].default_value = (1.0, 0.37, 0.19)
    bsdf.inputs['Subsurface Scale'].default_value = 0.35
    bsdf.inputs['IOR'].default_value = 1.4
    tex = N.new('ShaderNodeTexImage')
    tex.image = bpy.data.images.load(map_path)
    tex.image.colorspace_settings.name = 'Non-Color'
    tex.interpolation = 'Cubic'
    sep = N.new('ShaderNodeSeparateColor')
    Lk.new(tex.outputs['Color'], sep.inputs[0])

    def op(kind, a, b=None, clamp=False):
        n = N.new('ShaderNodeMath')
        n.operation = kind
        n.use_clamp = clamp
        for i, v in enumerate((a, b)):
            if v is None:
                continue
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            else:
                Lk.new(v, n.inputs[i])
        return n.outputs[0]

    # revealed = A > 1.05 - 0.8 A  <=>  0.8 A > 1.05 - level
    rev = op('GREATER_THAN', op('MULTIPLY', tex.outputs['Alpha'], 0.8), 1.05 - level)
    mask = op('MULTIPLY', sep.outputs[2], rev)
    w = op('MULTIPLY', mask, 1.75, clamp=True)
    # sweat normal xy scaled by level * w, z rebuilt
    nx = op('MULTIPLY', op('MULTIPLY', op('SUBTRACT', op('MULTIPLY', sep.outputs[0], 2.0), 1.0), level), w)
    ny = op('MULTIPLY', op('MULTIPLY', op('SUBTRACT', op('MULTIPLY', sep.outputs[1], 2.0), 1.0), level), w)
    comb = N.new('ShaderNodeCombineColor')
    Lk.new(op('ADD', op('MULTIPLY', nx, 0.5), 0.5), comb.inputs[0])
    Lk.new(op('ADD', op('MULTIPLY', ny, 0.5), 0.5), comb.inputs[1])
    comb.inputs[2].default_value = 1.0
    nm = N.new('ShaderNodeNormalMap')
    nm.uv_map = ob.data.uv_layers[0].name
    Lk.new(comb.outputs[0], nm.inputs['Color'])
    Lk.new(nm.outputs[0], bsdf.inputs['Normal'])
    # roughness: dry 0.52 -> wet 0.14 by the mask (the game: lerp towards max(0.21, droplet) with the wet weight)
    rough = op('ADD', 0.52, op('MULTIPLY', mask, -0.38))
    Lk.new(rough, bsdf.inputs['Roughness'])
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
