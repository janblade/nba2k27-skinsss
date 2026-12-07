# blender -b -P scatter_on_off.py -- <body.obj> <off.png> <on.png> [radius cm = 0.4]
# README picture for the subsurface scattering alone: dry skin, one hard side light, the same highlights in both images.
# "on" runs the mod's own blur (tools/dxa/patches/sssblur_burley.py, release settings) over the rendered skin light:
#   taps in a screen-space disk, weight 0.5 (exp(-t/d) + exp(-t/3d)), d = 0.35 * [1, 0.4, 0.2] of the radius, depth test,
#   skin colour applied after the blur.
# Two differences from the game: 600 taps instead of 24 (no noise), and the radius is set to a skin-like 4 mm (red falls
# off over 1.4 mm). The game scales ScatterDistance with constants it sets at run time, so its size in mm isn't known here.
import sys
import bpy
import mathutils
import numpy as np

a = sys.argv[sys.argv.index('--') + 1:]
obj, f_off, f_on = a[:3]
RADIUS = float(a[3]) if len(a) > 3 else 0.4
N = 1000
LOC, AT, LENS = (-17, -60, 63.5), (-0.5, -7, 61.6), 138

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
pr = bpy.context.preferences.addons['cycles'].preferences
pr.compute_device_type = 'OPTIX'
pr.get_devices()
for d in pr.devices:
    d.use = True
sc.cycles.device = 'GPU'
sc.cycles.use_denoising = False
sc.cycles.max_bounces = 2
sc.render.film_transparent = True
sc.render.resolution_x = sc.render.resolution_y = N
sc.render.image_settings.file_format = 'OPEN_EXR'
sc.render.image_settings.color_depth = '32'
sc.render.image_settings.color_mode = 'RGBA'
bpy.ops.wm.obj_import(filepath=obj, use_split_groups=True)
for o in [o for o in sc.objects if o.type == 'MESH']:
    if o.name.split('.')[0] not in ('face', 'chest', 'torso'):
        bpy.data.objects.remove(o)
        continue
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
bpy.ops.object.join()
body = bpy.context.view_layer.objects.active
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.mesh.remove_doubles(threshold=0.02)
bpy.ops.mesh.customdata_custom_splitnormals_clear()
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.object.shade_smooth()
sub = body.modifiers.new('s', 'SUBSURF')
sub.levels = sub.render_levels = 2

w = sc.world = bpy.data.worlds.new('w')
w.use_nodes = True
w.node_tree.nodes['Background'].inputs[0].default_value = (0.05, 0.055, 0.065, 1)


def aim(o, loc, at):
    o.location = loc
    o.rotation_euler = (mathutils.Vector(at) - mathutils.Vector(loc)).to_track_quat('-Z', 'Y').to_euler()
    sc.collection.objects.link(o)


d = bpy.data.lights.new('key', 'AREA')
d.energy, d.size = 210000, 5
aim(bpy.data.objects.new('key', d), (-125, -75, 125), (0, -5, 62))
cam = sc.camera = bpy.data.objects.new('c', bpy.data.cameras.new('c'))
cam.data.lens = LENS
aim(cam, LOC, AT)


def render(kind, samples):
    m = bpy.data.materials.new(kind)
    m.use_nodes = True
    T, L = m.node_tree.nodes, m.node_tree.links
    surf = T['Material Output'].inputs['Surface']
    co, vo, no, bp, ra = (T.new('ShaderNode' + k) for k in ('TexCoord', 'TexVoronoi', 'TexNoise', 'Bump', 'ValToRGB'))
    for t, s in ((vo, 20.0), (no, 1.1)):
        t.inputs['Scale'].default_value = s
        L.new(co.outputs['Object'], t.inputs['Vector'])
    no.inputs['Detail'].default_value = 8
    bp.inputs['Distance'].default_value = 0.008
    bp.inputs['Strength'].default_value = 0.6
    L.new(vo.outputs['Distance'], bp.inputs['Height'])
    ra.color_ramp.elements[0].position, ra.color_ramp.elements[1].position = 0.3, 0.7
    ra.color_ramp.elements[0].color = (0.40, 0.215, 0.140, 1)
    ra.color_ramp.elements[1].color = (0.47, 0.265, 0.180, 1)
    L.new(no.outputs[0], ra.inputs[0])
    if kind == 'light':
        b = T.new('ShaderNodeBsdfDiffuse')
        b.inputs['Color'].default_value = (0.3, 0.3, 0.3, 1)
        L.new(bp.outputs[0], b.inputs['Normal'])
    elif kind == 'spec':
        b = T['Principled BSDF']
        b.inputs['Base Color'].default_value = (0, 0, 0, 1)
        b.inputs['Roughness'].default_value = 0.48
        b.inputs['IOR'].default_value = 1.4
        L.new(bp.outputs[0], b.inputs['Normal'])
    else:
        b = T.new('ShaderNodeEmission')
        L.new(ra.outputs[0] if kind == 'albedo' else T.new('ShaderNodeCameraData').outputs['View Z Depth'], b.inputs[0])
    L.new(b.outputs[0], surf)
    body.data.materials.clear()
    body.data.materials.append(m)
    for p in body.data.polygons:
        p.material_index = 0
    sc.cycles.samples = samples
    sc.render.filepath = f_off.replace('.png', f'_{kind}.exr')
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(sc.render.filepath)
    px = np.empty(N * N * 4, np.float32)
    im.pixels.foreach_get(px)
    return px.reshape(N, N, 4)


light = render('light', 3000)
mask = light[..., 3] > 0.99
light = light[..., :3] / 0.3
spec = render('spec', 1500)[..., :3]
albedo = render('albedo', 32)[..., :3]
z = np.where(mask, render('depth', 1)[..., 0], 0)

px_per_cm = LENS / 36 * N / np.maximum(z, 1)
acc, wsum = light.copy(), np.ones((N, N, 3))
yy, xx = np.mgrid[0:N, 0:N]
K = 600
D = 0.35 * np.array([1, 0.4, 0.2])
# the game's 24 taps against a centre weight of 1: keep that ratio with more taps
for i in range(K):
    t, ang = np.sqrt((i + 0.5) / K), i * 2.399963
    x = np.clip(np.rint(xx + np.cos(ang) * t * RADIUS * px_per_cm), 0, N - 1).astype(int)
    y = np.clip(np.rint(yy + np.sin(ang) * t * RADIUS * px_per_cm), 0, N - 1).astype(int)
    dz = np.where(mask[y, x], 1 - np.clip((np.abs(z[y, x] - z) - 0.5 * RADIUS) / RADIUS, 0, 1), 0)
    wt = dz[..., None] * 0.5 * (np.exp(-t / D) + np.exp(-t / (3 * D))) * 24 / K
    acc += wt * light[y, x]
    wsum += wt
blur = acc / wsum


def save(diffuse, path):
    c = (albedo * diffuse + spec) * 0.48 / np.quantile((albedo * light)[mask].mean(-1), 0.97)
    c = np.where(mask[..., None], c, (0.007, 0.008, 0.011))
    c = c * (1 + c / 2.5 ** 2) / (1 + 0.35 * c)                    # soft shoulder, same for both
    c = np.clip(c, 0, 1)
    c = np.where(c < 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)
    im = bpy.data.images.new('o', N, N)
    im.pixels.foreach_set(np.concatenate([c, np.ones((N, N, 1))], -1).astype(np.float32).ravel())
    im.filepath_raw, im.file_format = path, 'PNG'
    im.save()


save(light, f_off)
save(blur, f_on)
