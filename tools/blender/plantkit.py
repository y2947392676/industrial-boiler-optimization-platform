"""Shared helpers for the per-source plant scenes (2026-12-03): primitives in the web frame (metres, Y up, +z toward the
viewer), insulated pipes with bends, valves, steel structure, grating platforms with handrails, stairs, a baked ground,
the merge pass and the glTF export with pipes.json / anchors.json / build.json.

Scene scripts (build_coal.py, build_refinery.py, build_hotwater_hall.py) import this module:
    import sys, os; sys.path.insert(0, os.path.dirname(__file__)); import plantkit as K
Everything is generated from primitives; no outside models or textures, so there is no licence question.
"""
import bpy, bmesh, hashlib, json, math, os, sys
from mathutils import Vector

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
BAKE, RENDER = '--no-bake' not in args, '--render' in args

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.context.preferences.filepaths.save_version = 0
scene = bpy.context.scene
collection = bpy.context.collection
MATS, PIPES = {}, []
ANCHORS = {'boilers': [], 'equipment': {}, 'tour': [], 'effects': {}}


def V(x, y, z):
    """Web frame -> Blender Z up (the glTF exporter applies the inverse)."""
    return Vector((x, -z, y))


def lin(hex_colour):
    c = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(((v / 12.92) if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4) for v in c) + (1,)


def mat(name, colour, metal=0.0, rough=0.6, emit=0.0):
    if name in MATS:
        return MATS[name]
    m = bpy.data.materials.new(name)
    p = m.node_tree.nodes['Principled BSDF']
    p.inputs['Base Color'].default_value = lin(colour)
    p.inputs['Metallic'].default_value = metal
    p.inputs['Roughness'].default_value = rough
    if emit:
        p.inputs['Emission Color'].default_value = lin(colour)
        p.inputs['Emission Strength'].default_value = emit
    m.diffuse_color = lin(colour)
    MATS[name] = m
    return m


# Palette close to the existing overview (muted greys, aluminium cladding, yellow handrails, colour-banded pipes).
M = {
    'steel': mat('Steel_Structure', '#6b737c', 0.45, 0.5),
    'steel_dark': mat('Steel_Dark', '#3f454c', 0.45, 0.55),
    'galv': mat('Steel_Galv', '#8e959b', 0.7, 0.42),
    'clad': mat('Cladding_Aluminium', '#aeb4ba', 0.6, 0.4),
    'clad_blue': mat('Cladding_Blue', '#6f8aa3', 0.35, 0.5),
    'clad_light': mat('Cladding_Light', '#c7cbcf', 0.3, 0.55),
    'jacket': mat('Insulation_Jacket', '#a3a8ad', 0.55, 0.42),
    'grating': mat('Grating', '#4a5057', 0.5, 0.6),
    'yellow': mat('Handrail_Yellow', '#d4a92a', 0.2, 0.5),
    'red': mat('Band_Red', '#b23a2f', 0.0, 0.5),
    'blue': mat('Band_Blue', '#2e5f9f', 0.0, 0.5),
    'green': mat('Band_Green', '#3f7f55', 0.0, 0.5),
    'gasy': mat('Gas_Pipe_Yellow', '#d0a226', 0.1, 0.5),
    'iron': mat('Cast_Iron', '#3b4045', 0.4, 0.55),
    'motor': mat('Motor_Grey_Blue', '#4b5d70', 0.35, 0.45),
    'fan': mat('Fan_Housing', '#5f7488', 0.35, 0.5),
    'concrete': mat('Concrete', '#8e8b84', 0.0, 0.9),
    'concrete_dark': mat('Concrete_Dark', '#5d5b56', 0.0, 0.9),
    'chimney': mat('Chimney_Concrete', '#a19d95', 0.0, 0.9),
    'band_white': mat('Chimney_White', '#d9d9d6', 0.0, 0.7),
    'band_redw': mat('Chimney_Red', '#a5362c', 0.0, 0.7),
    'glass': mat('Window_Glass', '#1d2a33', 0.6, 0.15),
    'coal': mat('Coal_Black', '#1b1b1c', 0.0, 0.9),
    'belt': mat('Conveyor_Gallery', '#9aa3a9', 0.3, 0.55),
    'roof': mat('Roof_Sheet', '#5c6670', 0.4, 0.5),
    'tank': mat('Tank_White', '#c9ccce', 0.3, 0.5),
    'tank_blue': mat('Tank_Blue', '#2f6fb5', 0.2, 0.4),
    'pump': mat('Pump_Body', '#2f6a73', 0.25, 0.45),
    'black': mat('Rubber_Black', '#1b1c1e', 0.0, 0.7),
    'brass': mat('Brass', '#a88a4a', 0.85, 0.35),
    'copper': mat('Copper', '#b8734a', 0.85, 0.35),
    'pvc': mat('PVC_White', '#d0d0ca', 0.0, 0.45),
    'stainless': mat('Stainless', '#b3b8bd', 0.85, 0.3),
    'peep': mat('Peep_Glow', '#ff9a3c', 0.0, 0.4, emit=3.0),       # furnace observation ports (the web drives the glow)
    'asphalt': mat('Asphalt', '#2f3135', 0.0, 0.95),
    'line': mat('Road_Line', '#c9c4b0', 0.0, 0.8),
    'lamp': mat('Lamp_Emissive', '#fff3dd', 0.0, 0.5, emit=3.0),
}


def empty(name, parent=None, at=(0, 0, 0), **extras):
    o = bpy.data.objects.new(name, None)
    o.location = V(*at)
    collection.objects.link(o)
    if parent:
        o.parent = parent
    for k, v in extras.items():
        o[k] = v
    return o


def _finish(name, bm, material, parent, bevel=0.0, smooth=False):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh); bm.free()
    o = bpy.data.objects.new(name, mesh)
    collection.objects.link(o)
    o.data.materials.append(material)
    if bevel:
        mod = o.modifiers.new('bevel', 'BEVEL'); mod.width = bevel; mod.segments = 2; mod.limit_method = 'ANGLE'
    if parent:
        o.parent = parent
    for poly in mesh.polygons:
        poly.use_smooth = smooth
    return o


def box(name, centre, size, material, parent=None, bevel=0.0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    sx, sy, sz = size
    for v in bm.verts:
        v.co = Vector((v.co.x * sx, v.co.y * sz, v.co.z * sy)) + V(*centre)
    return _finish(name, bm, material, parent, bevel)


def cyl(name, a, b, r, material, parent=None, seg=24, r2=None, smooth=True, caps=True):
    a, b = V(*a), V(*b)
    d = b - a
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=caps, cap_tris=False, segments=seg, radius1=r, radius2=r if r2 is None else r2, depth=d.length)
    rot = Vector((0, 0, 1)).rotation_difference(d.normalized()).to_matrix().to_4x4()
    bmesh.ops.transform(bm, matrix=rot, verts=bm.verts)
    bmesh.ops.translate(bm, vec=(a + b) / 2, verts=bm.verts)
    o = _finish(name, bm, material, parent)
    if smooth:
        for poly in o.data.polygons:
            poly.use_smooth = abs(poly.normal.dot(d.normalized())) < 0.5
    return o


def sphere(name, c, r, material, parent=None, seg=20, scale=(1, 1, 1)):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=seg, v_segments=max(8, seg // 2), radius=r)
    for v in bm.verts:
        v.co = Vector((v.co.x * scale[0], v.co.y * scale[2], v.co.z * scale[1]))
    bmesh.ops.translate(bm, vec=V(*c), verts=bm.verts)
    return _finish(name, bm, material, parent, smooth=True)


def frustum(name, top_centre, top_size, bottom_centre, bottom_size, material, parent=None):
    """Rectangular hopper / transition: top rectangle (sx, sz) to bottom rectangle, web frame."""
    bm = bmesh.new()
    vs = []
    for (c, (sx, sz)) in ((top_centre, top_size), (bottom_centre, bottom_size)):
        for dx, dz in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            vs.append(bm.verts.new(V(c[0] + dx * sx / 2, c[1], c[2] + dz * sz / 2)))
    t, b = vs[:4], vs[4:]
    bm.faces.new(t[::-1]); bm.faces.new(b)
    for i in range(4):
        j = (i + 1) % 4
        bm.faces.new((t[i], t[j], b[j], b[i]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return _finish(name, bm, material, parent)


def fillet(points, bend):
    pts = [Vector(p) for p in points]
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = pts[i - 1], pts[i], pts[i + 1]
        u, w = (a - b), (c - b)
        if u.length < 1e-6 or w.length < 1e-6:
            continue
        ang = u.angle(w)
        if abs(ang - math.pi) < 1e-3:
            out.append(b); continue
        t = min(bend / math.tan(ang / 2), u.length / 2, w.length / 2)
        p0, p1 = b + u.normalized() * t, b + w.normalized() * t
        for k in range(7):
            s = k / 6
            out.append((1 - s) ** 2 * p0 + 2 * (1 - s) * s * b + s ** 2 * p1)
    out.append(pts[-1])
    return out


def pipe(name, points, r, material, parent=None, system=None, boiler=None, bend=None, record=True, res=3):
    """Pipe along web-frame points with bent corners; recorded for pipes.json with its system (flow direction = order)."""
    path = fillet(points, bend if bend is not None else max(r * 3, 0.15))
    curve = bpy.data.curves.new(name, 'CURVE')
    curve.dimensions = '3D'; curve.bevel_depth = r; curve.bevel_resolution = res; curve.use_fill_caps = True
    spline = curve.splines.new('POLY'); spline.points.add(len(path) - 1)
    for sp, p in zip(spline.points, path):
        q = V(*p); sp.co = (q.x, q.y, q.z, 1)
    tmp = bpy.data.objects.new(name + '_curve', curve); collection.objects.link(tmp)
    tmp.data.materials.append(material)
    bpy.context.view_layer.update()
    mesh = bpy.data.meshes.new_from_object(tmp.evaluated_get(bpy.context.evaluated_depsgraph_get()))
    bpy.data.objects.remove(tmp); bpy.data.curves.remove(curve)
    o = bpy.data.objects.new(name, mesh); collection.objects.link(o)
    if not o.data.materials:
        o.data.materials.append(material)
    for poly in mesh.polygons:
        poly.use_smooth = True
    if parent:
        o.parent = parent
    if system and record:
        PIPES.append({'id': name, 'system': system, 'radius': round(r, 3), 'boiler': boiler,
                      'points': [[round(c, 3) for c in p] for p in path]})
    return o


def bands(name, start, end, r, material, parent, every=3.0, width=0.18):
    a, b = Vector(start), Vector(end)
    n = max(1, int((b - a).length / every))
    d = (b - a).normalized()
    for k in range(n):
        c = a + (b - a) * ((k + 0.5) / n)
        cyl(f'{name}_band{k}', tuple(c - d * width / 2), tuple(c + d * width / 2), r * 1.04, material, parent, seg=24)


def flange(name, at, axis, r, parent, bolts=8):
    ax = Vector(axis)
    cyl(name, tuple(Vector(at) - ax * 0.03), tuple(Vector(at) + ax * 0.03), r * 1.7, M['iron'], parent, seg=28)
    ref = Vector((0, 1, 0)) if abs(ax.y) < 0.9 else Vector((1, 0, 0))
    u = ax.cross(ref).normalized(); w = ax.cross(u)
    for k in range(bolts):
        ang = k * 2 * math.pi / bolts
        c = Vector(at) + (u * math.cos(ang) + w * math.sin(ang)) * r * 1.45
        cyl(f'{name}_bolt{k}', tuple(c - ax * 0.05), tuple(c + ax * 0.05), max(0.01, r * 0.07), M['galv'], parent, seg=6, smooth=False)


def gate_valve(name, at, axis, r, parent, wheel=None):
    """Gate valve: flanged body, bonnet, stem and hand wheel (wheel colour marks the service)."""
    ax = Vector(axis)
    up = Vector((0, 1, 0)) if abs(ax.y) < 0.9 else Vector((1, 0, 0))
    cyl(name + '_body', tuple(Vector(at) - ax * r * 1.6), tuple(Vector(at) + ax * r * 1.6), r * 1.35, M['iron'], parent, seg=20)
    for s in (-1, 1):
        flange(f'{name}_fl{s}', tuple(Vector(at) + ax * s * r * 1.6), axis, r, parent, bolts=6)
    top = Vector(at) + up * r * 1.3
    cyl(name + '_bonnet', tuple(top), tuple(top + up * r * 2.2), r * 0.7, M['iron'], parent, seg=16)
    cyl(name + '_stem', tuple(top + up * r * 2.2), tuple(top + up * r * 3.4), r * 0.12, M['galv'], parent, seg=8)
    wc = top + up * r * 3.4
    cyl(name + '_wheel', tuple(wc - up * 0.02), tuple(wc + up * 0.02), r * 1.5, wheel or M['red'], parent, seg=20, caps=True)


def hanger(name, at, r, parent, top, axis=(1, 0, 0)):
    x, y, z = at
    cyl(name + '_rod', (x, y + r, z), (x, top, z), 0.012, M['galv'], parent, seg=6, smooth=False)
    a = Vector(axis) * 0.04
    cyl(name + '_clamp', (x - a.x, y - a.y, z - a.z), (x + a.x, y + a.y, z + a.z), r + 0.02, M['galv'], parent, seg=20)


def column(name, base, height, parent, size=0.45, material=None):
    """H-section column drawn as a box with flange strips (reads as a steel H column at plant scale)."""
    x, y, z = base
    m = material or M['steel']
    box(name, (x, y + height / 2, z), (size, height, size * 0.25), m, parent)
    for s in (-1, 1):
        box(f'{name}_fl{s}', (x, y + height / 2, z + s * size * 0.45), (size, height, 0.05), m, parent)
    box(f'{name}_base', (x, y + 0.15, z), (size * 1.8, 0.3, size * 1.8), M['concrete'], parent)


def beam(name, a, b, parent, depth=0.5, width=0.25, material=None):
    a, b = Vector(a), Vector(b)
    c = (a + b) / 2
    d = b - a
    if abs(d.x) >= abs(d.z) and abs(d.x) >= abs(d.y):
        size = (abs(d.x), depth, width)
    elif abs(d.z) >= abs(d.y):
        size = (width, depth, abs(d.z))
    else:
        size = (width, abs(d.y), width)
    return box(name, tuple(c), size, material or M['steel'], parent)


def brace(name, a, b, parent, r=0.07):
    cyl(name, a, b, r, M['steel'], parent, seg=8, smooth=False)


def handrail(name, a, b, parent, h=1.1, post=1.8):
    """Yellow handrail along a straight edge: posts, top rail, knee rail and toe board."""
    a, b = Vector(a), Vector(b)
    n = max(1, int((b - a).length / post))
    for k in range(n + 1):
        p = a + (b - a) * (k / n)
        cyl(f'{name}_post{k}', tuple(p), tuple(p + Vector((0, h, 0))), 0.025, M['yellow'], parent, seg=6, smooth=False)
    for k, hh in enumerate((h, h * 0.5)):
        cyl(f'{name}_rail{k}', tuple(a + Vector((0, hh, 0))), tuple(b + Vector((0, hh, 0))), 0.024, M['yellow'], parent, seg=6, smooth=False)
    d = b - a
    box(f'{name}_toe', tuple((a + b) / 2 + Vector((0, 0.06, 0))), (abs(d.x) + 0.02, 0.12, abs(d.z) + 0.02), M['yellow'], parent)


def platform(name, x0, x1, z0, z1, y, parent, rails='nsew', thick=0.12, hole=None):
    """Grating platform at level y with handrails on the named sides (n=-z, s=+z, w=-x, e=+x). hole=(x0,x1,z0,z1) cut-out."""
    if hole:
        hx0, hx1, hz0, hz1 = hole
        parts = [(x0, x1, z0, hz0), (x0, x1, hz1, z1), (x0, hx0, hz0, hz1), (hx1, x1, hz0, hz1)]
    else:
        parts = [(x0, x1, z0, z1)]
    for k, (a0, a1, b0, b1) in enumerate(parts):
        if a1 - a0 > 0.05 and b1 - b0 > 0.05:
            box(f'{name}_deck{k}', ((a0 + a1) / 2, y - thick / 2, (b0 + b1) / 2), (a1 - a0, thick, b1 - b0), M['grating'], parent)
    sides = {'n': ((x0, y, z0), (x1, y, z0)), 's': ((x0, y, z1), (x1, y, z1)), 'w': ((x0, y, z0), (x0, y, z1)), 'e': ((x1, y, z0), (x1, y, z1))}
    for s in rails:
        handrail(f'{name}_rail_{s}', *sides[s], parent)


def stairs(name, x, z, y0, y1, parent, run_axis='x', width=1.0, direction=1):
    """Straight steel stair flight from y0 to y1 starting at (x, z), climbing along +/- run_axis."""
    rise = y1 - y0
    n = max(3, int(rise / 0.2))
    run = rise / math.tan(math.radians(42))
    for k in range(n):
        t = (k + 0.5) / n
        along = direction * run * t
        cx, cz = (x + along, z) if run_axis == 'x' else (x, z + along)
        size = (run / n + 0.02, 0.04, width) if run_axis == 'x' else (width, 0.04, run / n + 0.02)
        box(f'{name}_tread{k}', (cx, y0 + rise * t, cz), size, M['grating'], parent)
    for s in (-1, 1):
        off = Vector((0, 0, s * width / 2)) if run_axis == 'x' else Vector((s * width / 2, 0, 0))
        a = Vector((x, y0, z)) + off
        b = a + (Vector((direction * run, rise, 0)) if run_axis == 'x' else Vector((0, rise, direction * run)))
        cyl(f'{name}_stringer{s}', tuple(a), tuple(b), 0.06, M['steel'], parent, seg=6, smooth=False)
        cyl(f'{name}_rail{s}', tuple(a + Vector((0, 1.0, 0))), tuple(b + Vector((0, 1.0, 0))), 0.024, M['yellow'], parent, seg=6, smooth=False)


def seams(name, x0, x1, y0, y1, z, parent, every=1.2, axis='x'):
    """Vertical cladding seams on a wall face at z (axis='x') or x (axis='z')."""
    n = int(abs(x1 - x0) / every)
    for k in range(1, n):
        p = x0 + (x1 - x0) * k / n
        c = (p, (y0 + y1) / 2, z) if axis == 'x' else (z, (y0 + y1) / 2, p)
        s = (0.04, y1 - y0, 0.03) if axis == 'x' else (0.03, y1 - y0, 0.04)
        box(f'{name}_seam{k}', c, s, M['steel_dark'], parent)


def centrifugal_fan(name, centre, r, width, parent, facing=(1, 0, 0), motor_side=1):
    """Scroll-housing centrifugal fan with inlet box, motor and a named rotor empty (the web spins '<name>__Rotor')."""
    x, y, z = centre
    ax = Vector(facing).normalized()                          # shaft axis
    cyl(name + '_scroll', tuple(Vector(centre) - ax * width / 2), tuple(Vector(centre) + ax * width / 2), r, M['fan'], parent, seg=32)
    # Outlet duct rising tangentially from the scroll.
    up = Vector((0, 1, 0)); side = ax.cross(up).normalized()
    oc = Vector(centre) + side * r * 0.55 + up * r * 0.9
    box(name + '_outlet', tuple(oc), (abs(side.x) * r * 0.9 + abs(ax.x) * width + 0.01, r * 1.1, abs(side.z) * r * 0.9 + abs(ax.z) * width + 0.01), M['fan'], parent)
    inlet = Vector(centre) - ax * (width / 2 + 0.25)
    cyl(name + '_inlet', tuple(inlet), tuple(Vector(centre) - ax * width / 2), r * 0.62, M['steel_dark'], parent, seg=28)
    rotor = empty(name + '__Rotor', parent, at=tuple(inlet - ax * 0.05))
    for k in range(6):
        a = k * math.pi / 3
        d = (side * math.cos(a) + up * math.sin(a)) * r * 0.5
        cyl(f'{name}__Rotor_blade{k}', tuple(inlet - ax * 0.04), tuple(inlet - ax * 0.04 + d), 0.06 * r, M['galv'], rotor, seg=6, smooth=False)
    m0 = Vector(centre) + ax * motor_side * (width / 2 + 0.2)
    cyl(name + '_shaft', tuple(Vector(centre) + ax * motor_side * width / 2), tuple(m0 + ax * motor_side * 0.3), r * 0.08, M['galv'], parent, seg=10)
    cyl(name + '_motor', tuple(m0 + ax * motor_side * 0.3), tuple(m0 + ax * motor_side * (0.3 + r * 1.3)), r * 0.42, M['motor'], parent, seg=24)
    box(name + '_skid', (x + ax.x * motor_side * r * 0.6, 0.15, z + ax.z * motor_side * r * 0.6),
        (abs(ax.x) * (width + r * 2.4) + abs(side.x) * r * 2.2 + 0.4, 0.3, abs(ax.z) * (width + r * 2.4) + abs(side.z) * r * 2.2 + 0.4), M['concrete'], parent)
    return rotor


def ground(name, x0, x1, z0, z1, parent, colour=('#2c2e32', '#36393e')):
    """Ground slab with a noise colour that the bake multiplies by ambient occlusion (contact shadows under equipment)."""
    floor_mat = bpy.data.materials.new(name + '_Mat')
    o = box(name, ((x0 + x1) / 2, -0.15, (z0 + z1) / 2), (x1 - x0, 0.3, z1 - z0), floor_mat, parent)
    me = o.data
    uv = me.uv_layers.new(name='UVMap')
    for loop in me.loops:
        co = me.vertices[loop.vertex_index].co
        uv.data[loop.index].uv = ((co.x - x0) / (x1 - x0), (co.y + z1) / (z1 - z0))
    nt = floor_mat.node_tree
    P = nt.nodes['Principled BSDF']; P.inputs['Roughness'].default_value = 0.9
    tex = nt.nodes.new('ShaderNodeTexNoise'); tex.inputs['Scale'].default_value = 18; tex.inputs['Detail'].default_value = 6
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = lin(colour[0]); ramp.color_ramp.elements[1].color = lin(colour[1])
    nt.links.new(tex.outputs['Fac'], ramp.inputs['Fac'])
    nt.links.new(ramp.outputs['Color'], P.inputs['Base Color'])
    return o


def bake_ground(obj, png, size=2048, distance=3.0):
    """Bake noise colour x ambient occlusion into one texture (Cycles), then use only that texture."""
    nt = obj.data.materials[0].node_tree
    P = nt.nodes['Principled BSDF']
    ramp = next(n for n in nt.nodes if n.type == 'VALTORGB')
    if BAKE:
        scene.render.engine = 'CYCLES'; scene.cycles.samples = 32; scene.cycles.device = 'CPU'
        world = scene.world or bpy.data.worlds.new('World'); scene.world = world
        world.light_settings.distance = distance
        ao = bpy.data.images.new(obj.name + '_ao', size, size)
        ao_node = nt.nodes.new('ShaderNodeTexImage'); ao_node.image = ao; nt.nodes.active = ao_node
        bpy.ops.object.select_all(action='DESELECT'); obj.select_set(True); bpy.context.view_layer.objects.active = obj
        bpy.ops.object.bake(type='AO', margin=4)
        mix = nt.nodes.new('ShaderNodeMix'); mix.data_type = 'RGBA'; mix.blend_type = 'MULTIPLY'; mix.inputs['Factor'].default_value = 1.0
        nt.links.new(ramp.outputs['Color'], mix.inputs[6]); nt.links.new(ao_node.outputs['Color'], mix.inputs[7])
        nt.links.new(mix.outputs[2], P.inputs['Base Color'])
        final = bpy.data.images.new(os.path.splitext(os.path.basename(png))[0], size, size)
        out = nt.nodes.new('ShaderNodeTexImage'); out.image = final; nt.nodes.active = out
        scene.render.bake.use_pass_direct = False; scene.render.bake.use_pass_indirect = False; scene.render.bake.use_pass_color = True
        bpy.ops.object.bake(type='DIFFUSE', pass_filter={'COLOR'}, margin=4)
        os.makedirs(os.path.dirname(png), exist_ok=True)
        final.filepath_raw = png; final.file_format = 'PNG'; final.save()
    if os.path.exists(png):
        for n in list(nt.nodes):
            if n.type not in ('BSDF_PRINCIPLED', 'OUTPUT_MATERIAL'):
                nt.nodes.remove(n)
        img = bpy.data.images.load(png, check_existing=True)
        node = nt.nodes.new('ShaderNodeTexImage'); node.image = img
        nt.links.new(node.outputs['Color'], P.inputs['Base Color'])


def merge(keep=()):
    """Join each node's meshes by material (fewer draw calls); empties keep the names and extras the web reads."""
    bpy.context.view_layer.update()
    groups = {}
    for o in list(scene.objects):
        if o.type != 'MESH' or o in keep:
            continue
        groups.setdefault((o.parent.name if o.parent else '', o.data.materials[0].name if o.data.materials else ''), []).append(o)
    for (parent_name, material_name), objs in groups.items():
        bpy.ops.object.select_all(action='DESELECT')
        for o in objs:
            o.select_set(True)
        bpy.context.view_layer.objects.active = objs[0]
        bpy.ops.object.convert(target='MESH')
        if len(objs) > 1:
            bpy.ops.object.join()
        merged = bpy.context.view_layer.objects.active
        merged.name = f'{parent_name}__{material_name}' if parent_name else material_name
        merged.data.name = merged.name


def finish(kind, camera, note, sources, render_lights=None, ground_obj=None, tex_size=2048):
    """Bake, merge, save .blend, optional render, export GLB + JSON. camera = {'position','target','fov'} (web frame)."""
    web = os.path.join(ROOT, 'frontend', 'src', 'v2', 'assets', 'plant-v3', kind)
    src = os.path.join(ROOT, 'assets', 'plant', 'v3', kind)
    os.makedirs(web, exist_ok=True); os.makedirs(os.path.join(src, 'textures'), exist_ok=True)
    png = os.path.join(src, 'textures', 'ground.png')
    if ground_obj is not None:
        bake_ground(ground_obj, png, tex_size)
    merge(keep=(ground_obj,) if ground_obj is not None else ())
    cam_data = bpy.data.cameras.new('HomeCamera')
    cam_data.sensor_fit = 'VERTICAL'; cam_data.angle_y = math.radians(camera['fov']); cam_data.clip_end = 2000
    cam = bpy.data.objects.new('HomeCamera', cam_data); collection.objects.link(cam)
    cam.location = V(*camera['position'])
    cam.rotation_euler = (V(*camera['target']) - V(*camera['position'])).to_track_quat('-Z', 'Y').to_euler()
    scene.camera = cam
    sun = bpy.data.lights.new('Sun', 'SUN'); sun.energy = 3.0; sun.angle = math.radians(8)
    so = bpy.data.objects.new('Sun', sun); collection.objects.link(so); so.rotation_euler = (math.radians(50), 0, math.radians(-40))
    for k, (pos, energy, size) in enumerate(render_lights or []):
        ld = bpy.data.lights.new(f'Area{k}', 'AREA'); ld.energy = energy; ld.size = size
        lo = bpy.data.objects.new(f'Area{k}', ld); collection.objects.link(lo); lo.location = V(*pos)
    world = scene.world or bpy.data.worlds.new('World'); scene.world = world
    world.color = lin('#2a2c30')[:3]
    blend = os.path.join(src, f'{kind}.blend')
    bpy.ops.wm.save_as_mainfile(filepath=blend, relative_remap=True)
    if RENDER:
        scene.render.engine = 'BLENDER_EEVEE'
        scene.render.resolution_x, scene.render.resolution_y = 1440, 1000
        scene.view_settings.view_transform = 'AgX'
        scene.render.image_settings.file_format = 'PNG'
        scene.render.filepath = os.path.join(src, 'render.png')
        bpy.ops.render.render(write_still=True)
    glb = os.path.join(web, 'plant-scene.glb')
    bpy.ops.object.select_all(action='DESELECT')
    bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', export_apply=True, export_extras=True, export_cameras=False,
                              export_lights=False, export_image_format='JPEG', export_jpeg_quality=82)
    json.dump({'pipes': PIPES}, open(os.path.join(web, 'pipes.json'), 'w', encoding='utf-8'))
    ANCHORS.update({'kind': kind, 'camera': camera, 'note': note, 'pipe_ends': {p['id']: [p['points'][0], p['points'][-1]] for p in PIPES}})
    json.dump(ANCHORS, open(os.path.join(web, 'anchors.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)

    def sha(path):
        return hashlib.sha256(open(path, 'rb').read()).hexdigest()
    files = [glb, os.path.join(web, 'pipes.json'), os.path.join(web, 'anchors.json'), blend] + ([png] if os.path.exists(png) else [])
    tris = 0
    for o in scene.objects:
        if o.type == 'MESH':
            o.data.calc_loop_triangles(); tris += len(o.data.loop_triangles)
    json.dump({'kind': kind, 'blender': bpy.app.version_string, 'pipes': len(PIPES), 'triangles': tris,
               'outputs': {os.path.relpath(p, ROOT).replace('\\', '/'): {'bytes': os.path.getsize(p), 'sha256': sha(p)} for p in files},
               'sources': sources, 'note': note}, open(os.path.join(web, 'build.json'), 'w', encoding='utf-8'), indent=1, ensure_ascii=False)
    print('BUILD_OK', kind, len(PIPES), tris, os.path.getsize(glb))
