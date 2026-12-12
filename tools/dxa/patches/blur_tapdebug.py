# blur_tapdebug.py - DIAGNOSTIC overlay for the skin blur CS (61e6dd5a9b520f8d + twins), applied after
# gen_golubev_blur.py. Build with SKINSSS_BLUR_DEBUG=1 (out-blurdebug). Not for play.
#
# v4 (current): colours the depth the radius divides by and the size of the offset table, see the edit below.
# v3 (result: magenta, >= 1024 px at every angle): the blur radius in pixels.
# v2 (counters kept, no longer shown): splits the N taps of every pixel the pass writes by fate, scaled by the pixel's brightness m:
#   red   = taps whose source alpha (linear depth) is <= 0: off skin / off screen / source not written
#   green = taps rejected by the depth test (1 - %368 summed: |dz| beyond cb260.y + cb260.z)
#   blue  = taps accepted (%368 summed)
#   white = the centre pixel's own alpha depth <= 0 (the radius cb258.w / (cb261.x * depth) blows up)
# Pixels the pass never touches keep their normal colour.
import re
import struct


def f(x):
    v = struct.unpack('<f', struct.pack('<f', x))[0]
    return '0x%016X' % struct.unpack('<Q', struct.pack('<d', v))[0]


def line(s):
    return r'^\s+' + re.escape(s) + r'(\s*;.*)?$'


EDITS = [
    # loop header (block %337): counters
    (line('%342 = phi i32 [ %381, %376 ], [ 0, %336 ]'), 'after', '\n'.join([
        '%td.ca = phi float [ %td.ca.n, %376 ], [ 0.000000e+00, %336 ]',
        '%td.cd = phi float [ %td.cd.n, %376 ], [ 0.000000e+00, %336 ]',
        '%td.ck = phi float [ %td.ck.n, %376 ], [ 0.000000e+00, %336 ]',
    ])),
    (line('%343 = add i32 %327, %342'), 'after', '%td.ca1 = fadd fast float %td.ca, 1.000000e+00'),
    # valid tap (block %356): depth-rejected part and accepted part
    (line('%368 = fsub fast float 1.000000e+00, %367'), 'after', '\n'.join([
        '%td.cd.a = fadd fast float %td.cd, %367',
        '%td.ck.a = fadd fast float %td.ck, %368',
    ])),
    # after the tap (block %376)
    (line('%380 = phi float [ %341, %337 ], [ %375, %356 ]'), 'after', '\n'.join([
        '%td.ca.n = phi float [ %td.ca1, %337 ], [ %td.ca, %356 ]',
        '%td.cd.n = phi float [ %td.cd, %337 ], [ %td.cd.a, %356 ]',
        '%td.ck.n = phi float [ %td.ck, %337 ], [ %td.ck.a, %356 ]',
    ])),
    # after the loop (block %384)
    (line('%388 = phi float [ 1.000000e+00, %55 ], [ %380, %383 ]'), 'after', '\n'.join([
        '%td.A = phi float [ 0.000000e+00, %55 ], [ %td.ca.n, %383 ]',
        '%td.D = phi float [ 0.000000e+00, %55 ], [ %td.cd.n, %383 ]',
        '%td.K = phi float [ 0.000000e+00, %55 ], [ %td.ck.n, %383 ]',
    ])),
    # v4: left third of the screen = the raw depth %61 the radius divides by, middle third = cb261.x * depth
    #   (%73), right third = |table offset| of one random table entry (the game's disk table, cb rows 0..255); bands: <0.001 blue, <0.01 cyan, <0.1 green, <1 yellow, <10 red, <100 magenta, >=100 white
    (line('%467 = fadd fast float %464, %460'), 'after', '\n'.join(['%td.m0 = fadd fast float %465, %466', '%td.m = fadd fast float %td.m0, %467', '%td.tb = and i32 %327, 255', '%td.tr = call %dx.types.CBufRet.f32 @dx.op.cbufferLoadLegacy.f32(i32 59, %dx.types.Handle %1, i32 %td.tb)', '%td.tx = extractvalue %dx.types.CBufRet.f32 %td.tr, 0', '%td.ty = extractvalue %dx.types.CBufRet.f32 %td.tr, 1', '%td.tx2 = fmul fast float %td.tx, %td.tx', '%td.ty2 = fmul fast float %td.ty, %td.ty', '%td.t2 = fadd fast float %td.tx2, %td.ty2', '%td.tl = call float @dx.op.unary.f32(i32 24, float %td.t2)', '%td.a1 = fcmp fast olt float %69, 0x3FD5555560000000', '%td.a2 = fcmp fast olt float %69, 0x3FE5555560000000', '%td.v1 = select i1 %td.a2, float %73, float %td.tl', '%td.v0 = select i1 %td.a1, float %61, float %td.v1', '%td.v = call float @dx.op.unary.f32(i32 6, float %td.v0)', '%td.c0 = fcmp fast oge float %td.v, 0x3F50624DE0000000', '%td.c1 = fcmp fast oge float %td.v, 0x3F847AE140000000', '%td.c2 = fcmp fast oge float %td.v, 0x3FB99999A0000000', '%td.c3 = fcmp fast oge float %td.v, 0x3FF0000000000000', '%td.c4 = fcmp fast oge float %td.v, 0x4024000000000000', '%td.c5 = fcmp fast oge float %td.v, 0x4059000000000000', '%td.r0 = select i1 %td.c0, float 0.000000e+00, float 0.000000e+00', '%td.r1 = select i1 %td.c1, float 0.000000e+00, float %td.r0', '%td.r2 = select i1 %td.c2, float 1.000000e+00, float %td.r1', '%td.r3 = select i1 %td.c3, float 1.000000e+00, float %td.r2', '%td.r4 = select i1 %td.c4, float 1.000000e+00, float %td.r3', '%td.r5 = select i1 %td.c5, float 1.000000e+00, float %td.r4', '%td.r = fmul fast float %td.r5, %td.m', '%td.g0 = select i1 %td.c0, float 1.000000e+00, float 0.000000e+00', '%td.g1 = select i1 %td.c1, float 1.000000e+00, float %td.g0', '%td.g2 = select i1 %td.c2, float 1.000000e+00, float %td.g1', '%td.g3 = select i1 %td.c3, float 0.000000e+00, float %td.g2', '%td.g4 = select i1 %td.c4, float 0.000000e+00, float %td.g3', '%td.g5 = select i1 %td.c5, float 1.000000e+00, float %td.g4', '%td.g = fmul fast float %td.g5, %td.m', '%td.b0 = select i1 %td.c0, float 1.000000e+00, float 1.000000e+00', '%td.b1 = select i1 %td.c1, float 0.000000e+00, float %td.b0', '%td.b2 = select i1 %td.c2, float 0.000000e+00, float %td.b1', '%td.b3 = select i1 %td.c3, float 0.000000e+00, float %td.b2', '%td.b4 = select i1 %td.c4, float 1.000000e+00, float %td.b3', '%td.b5 = select i1 %td.c5, float 1.000000e+00, float %td.b4', '%td.b = fmul fast float %td.b5, %td.m'])),
    (line('call void @dx.op.textureStore.f32(i32 67, %dx.types.Handle %19, i32 %53, i32 %54, i32 undef, '
          'float %465, float %466, float %467, float %465, i8 15)'), 'replace',
     '  call void @dx.op.textureStore.f32(i32 67, %dx.types.Handle %19, i32 %53, i32 %54, i32 undef, '
     'float %td.r, float %td.g, float %td.b, float %465, i8 15)'),
]
