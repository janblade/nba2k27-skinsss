# blender -b -P before_after.py -- <body.obj> <view> <stock|ours> <map dir> <out.png> [game sweat level = 0.26]
# The README comparison: one offline Cycles render of the player mesh, shaded like the stock game or like this mod.
# Everything else (mesh, skin colour, pores, lights, camera, the game's own sweat level) is the same for both.
#   stock  2K's sweat maps and blend, one highlight lobe, no screen-space scattering (the game turns it off in play)
#   ours   our maps and blend (gen_wetskin_ps.py), two highlight lobes, Burley scattering
# It approximates the shaders; it is not a game screenshot. <map dir> holds face/chest/torso.png and sweat_normal.png.
import os
import sys
import bpy
import mathutils

a = sys.argv[sys.argv.index('--') + 1:]
obj, view, ours, maps, out = a[0], a[1], a[2] == 'ours', a[3], a[4]
raw = float(a[5]) if len(a) > 5 else 0.26
level = min(max(8 * (raw - 0.18), 0), 1) if ours else raw
REGION = 0.6                        # the game's region mask (varies over the body), same for both
CAM = {'shoulder': ((-50, -52, 54), (-21.5, 0, 46), 68), 'forehead': ((-13, -46, 80), (-2.2, -5, 73.2), 150)}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
pr = bpy.context.preferences.addons['cycles'].preferences
pr.compute_device_type = 'OPTIX'
pr.get_devices()
for d in pr.devices:
    d.use = True
sc.cycles.device = 'GPU'
sc.cycles.samples = 1500
sc.cycles.use_denoising = False
sc.render.resolution_x = sc.render.resolution_y = 1000
sc.view_settings.view_transform = 'AgX'
sc.view_settings.look = 'AgX - Medium High Contrast'
bpy.ops.wm.obj_import(filepath=obj, use_split_groups=True)
w = sc.world = bpy.data.worlds.new('w')
w.use_nodes = True
w.node_tree.nodes['Background'].inputs[0].default_value = (0.018, 0.020, 0.026, 1)


def light(loc, at, energy, size, col=(1, 1, 1)):
    d = bpy.data.lights.new('l', 'AREA')
    d.energy, d.size, d.color = energy, size, col
    o = bpy.data.objects.new('l', d)
    o.location = loc
    o.rotation_euler = (mathutils.Vector(at) - mathutils.Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(o)


# arena: rows of small bright overhead lights, a cool one behind
for x in (-110, -40, 40):
    light((x, -90, 170), (-10, 0, 50), 70000, 16, (1, 0.97, 0.92))
light((-120, 70, 130), (-15, 0, 50), 110000, 25, (0.82, 0.9, 1))
loc, at, lens = CAM[view]
cam = bpy.data.objects.new('c', bpy.data.cameras.new('c'))
cam.data.lens = lens
cam.location = loc
cam.rotation_euler = (mathutils.Vector(at) - mathutils.Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
sc.collection.objects.link(cam)
sc.camera = cam


def material(part):
    m = bpy.data.materials.new(part)
    m.use_nodes = True
    N, L = m.node_tree.nodes, m.node_tree.links

    def op(kind, p, q=None, clamp=False):
        n = N.new('ShaderNodeMath')
        n.operation, n.use_clamp = kind, clamp
        for i, v in enumerate((p, q)):
            if isinstance(v, (int, float)):
                n.inputs[i].default_value = v
            elif v is not None:
                L.new(v, n.inputs[i])
        return n.outputs[0]

    def mul(p, q, clamp=False):
        return op('MULTIPLY', p, q, clamp)

    def lerp(p, q, t):
        return op('ADD', p, mul(op('SUBTRACT', q, p), t))

    def tex(name, scale=1.0):
        t, uv, mp, sp = (N.new('ShaderNode' + k) for k in ('TexImage', 'UVMap', 'Mapping', 'SeparateColor'))
        t.image = bpy.data.images.load(os.path.join(maps, name), check_existing=True)
        t.image.colorspace_settings.name = 'Non-Color'
        t.image.alpha_mode = 'CHANNEL_PACKED'
        mp.inputs['Scale'].default_value = (scale, scale, 1)
        L.new(uv.outputs[0], mp.inputs[0])
        L.new(mp.outputs[0], t.inputs[0])
        L.new(t.outputs['Color'], sp.inputs[0])
        return [op('SUBTRACT', mul(sp.outputs[i], 2.0), 1.0) for i in (0, 1)] + [sp.outputs[2], t.outputs['Alpha']]

    sx, sy, sb, sa = tex(part + '.png') if part != 'torso' or not ours else (0.0, 0.0, 0.1125, 0.8125)
    tx, ty, _, ta = tex('sweat_normal.png', (2 - level) * (13 if part == 'face' else 30))
    past = op('SUBTRACT', level, op('SUBTRACT', 1.05, mul(sa, 0.8)))
    if ours:
        rev = mul(past, 8.0, True)
        raised = mul(mul(op('SUBTRACT', sb, 0.45), 1 / 0.55, True), rev)
        film = mul(op('MINIMUM', mul(sb, 0.38 / 0.45), 0.38), rev)
        bead = mul(op('SUBTRACT', ta, 0.15), 1 / 0.85, True)
        gloss, nw = op('MAXIMUM', film, raised), op('MAXIMUM', raised, mul(bead, level * REGION))
        target, height = lerp(0.21, 0.10, raised), 1.0
    else:
        raised = mul(sb, op('GREATER_THAN', past, 0.0))
        gloss = mul(raised, REGION)
        nw = op('MAXIMUM', gloss, mul(ta, level * REGION))
        target, height = 0.21, level
    wet = op('MAXIMUM', gloss, mul(ta, level * REGION))
    nw = mul(nw, 1.75 if part == 'face' else 1.5, True)
    nx, ny = (mul(lerp(t, mul(s, height), raised), nw) for t, s in ((tx, sx), (ty, sy)))
    cc = N.new('ShaderNodeCombineColor')
    nz = op('SQRT', op('SUBTRACT', 1.0, op('ADD', mul(nx, nx), mul(ny, ny)), True))
    for i, v in enumerate((nx, ny, nz)):
        L.new(op('ADD', mul(v, 0.5), 0.5), cc.inputs[i])
    nm = N.new('ShaderNodeNormalMap')
    L.new(cc.outputs[0], nm.inputs['Color'])
    # pores and skin tone variation (procedural, same for both); raised water covers the pores
    co = N.new('ShaderNodeTexCoord')
    vo, no, bp, ra = (N.new('ShaderNode' + k) for k in ('TexVoronoi', 'TexNoise', 'Bump', 'ValToRGB'))
    vo.inputs['Scale'].default_value = 20.0
    no.inputs['Scale'].default_value = 0.9
    no.inputs['Detail'].default_value = 8
    L.new(co.outputs['Object'], vo.inputs['Vector'])
    L.new(co.outputs['Object'], no.inputs['Vector'])
    bp.inputs['Distance'].default_value = 0.008
    L.new(mul(op('SUBTRACT', 1.0, nw), 0.55), bp.inputs['Strength'])
    L.new(vo.outputs['Distance'], bp.inputs['Height'])
    L.new(nm.outputs[0], bp.inputs['Normal'])
    ra.color_ramp.elements[0].position, ra.color_ramp.elements[1].position = 0.3, 0.7
    ra.color_ramp.elements[0].color = (0.180, 0.089, 0.053, 1)
    ra.color_ramp.elements[1].color = (0.212, 0.107, 0.065, 1)
    L.new(no.outputs[0], ra.inputs[0])
    rough = lerp(0.50, target, wet)

    def skin(k):
        b = N.new('ShaderNodeBsdfPrincipled')
        L.new(ra.outputs[0], b.inputs['Base Color'])
        L.new(mul(rough, k, True), b.inputs['Roughness'])
        L.new(bp.outputs[0], b.inputs['Normal'])
        b.inputs['IOR'].default_value = 1.4
        if ours:
            b.subsurface_method = 'BURLEY'
            b.inputs['Subsurface Weight'].default_value = 1.0
            b.inputs['Subsurface Radius'].default_value = (1.0, 0.37, 0.19)
            b.inputs['Subsurface Scale'].default_value = 0.25
        return b.outputs[0]
    surf = N['Material Output'].inputs['Surface']
    if ours:                        # alpha x 0.5625 (85 %) and x 1.69 (15 %)
        mx = N.new('ShaderNodeMixShader')
        mx.inputs[0].default_value = 0.15
        L.new(skin(0.75), mx.inputs[1])
        L.new(skin(1.3), mx.inputs[2])
        L.new(mx.outputs[0], surf)
    else:
        L.new(skin(1.0), surf)
    return m


keep = []
for o in [o for o in sc.objects if o.type == 'MESH']:
    g = o.name.split('.')[0]
    if g not in ('face', 'chest', 'torso'):
        bpy.data.objects.remove(o)
        continue
    o.data.materials.clear()
    o.data.materials.append(material(g))
    o.data.uv_layers[0].name = 'UVMap'
    o.select_set(True)
    keep.append(o)
# one welded body, so no gaps open where the parts meet
bpy.context.view_layer.objects.active = body = keep[0]
bpy.ops.object.join()
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.remove_doubles(threshold=0.02, use_sharp_edge_from_normals=False)
bpy.ops.mesh.customdata_custom_splitnormals_clear()
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.object.shade_smooth()
sub = body.modifiers.new('s', 'SUBSURF')
sub.levels = sub.render_levels = 2
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
