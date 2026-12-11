"""Build the reference boiler-house scene from the resolved web layout, headless.

  E:\\Blender\\blender.exe -b --factory-startup -P tools/blender/build_plant.py -- <layout.json> <output dir> [--scene-only]

The web overview loads one scene per boiler count (frontend/src/v2/assets/plant/<count>/), built with --scene-only:
  for n in 1 2 3: node tools/blender/export_layout.mjs n assets/plant/generated/layout-n.json
                  blender ... -- assets/plant/generated/layout-n.json frontend/src/v2/assets/plant/n --scene-only

Outputs (all from the same layout):
  plant-scene.glb  the assembled scene (shared meshes), node names = layout ids, glTF extras = unit/part tags
  pipes.json       pipe paths and systems for the web flow light
  build.json       inputs, counts and SHA-256 of every output
  plant-iso.webp, hotspots.json   isometric 2D render and its anchors (skipped with --scene-only; no longer used by the web)
The scene is a reference arrangement (DKVR-type boiler), not a site layout.
"""
import bpy, bmesh, hashlib, json, math, os, sys
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
args = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
SCENE_ONLY = '--scene-only' in args
args = [a for a in args if a != '--scene-only']
LAYOUT = os.path.abspath(args[0] if args else os.path.join(ROOT, 'assets/plant/generated/layout-3.json'))
OUT = os.path.abspath(args[1] if len(args) > 1 else os.path.join(ROOT, 'frontend/src/v2/assets/plant'))
os.makedirs(OUT, exist_ok=True)
layout = json.load(open(LAYOUT, encoding='utf-8'))

# Object colours for the Workbench "object colour" mode: equipment stays grey (ISA-101 practice);
# pipes get muted per-system tints so the process still reads without relying on colour alone.
GREY = (0.47, 0.48, 0.50, 1)
BOILER = (0.62, 0.63, 0.65, 1)
SYSTEM = {'steam': (0.86, 0.87, 0.88, 1), 'water': (0.42, 0.52, 0.62, 1), 'gas': (0.66, 0.60, 0.40, 1),
          'condensate': (0.48, 0.58, 0.60, 1), 'flue': (0.30, 0.31, 0.33, 1), 'air': (0.55, 0.58, 0.62, 1),
          'blowdown': (0.50, 0.46, 0.44, 1)}


def to_blender(p):
    """three.js Y-up metres -> Blender Z-up (same rotation the glTF importer applies)."""
    return Vector((p[0], -p[2], p[1]))


def import_glb(name):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(ROOT, 'frontend', 'src', 'assets', name))
    return [o for o in bpy.data.objects if o not in before]


def instance(group, name, position, rotation_y, parent):
    """Linked copy of an asset group (shared mesh data) placed by the layout."""
    copies = {}
    for source in [group] + list(group.children_recursive):
        copy = source.copy()
        copy.name = f'{name}__{source.name}'
        bpy.context.collection.objects.link(copy)
        copies[source] = copy
    for source, copy in copies.items():
        copy.parent = copies.get(source.parent, parent)
    top = copies[group]
    top.name = name
    top.location = to_blender(position)
    top.rotation_euler = (0, 0, rotation_y)
    return top


def colour(obj, rgba):
    for o in [obj] + list(obj.children_recursive):
        o.color = rgba


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
plant_root = bpy.data.objects.new('PlantScene', None)
bpy.context.collection.objects.link(plant_root)

equipment_assets = import_glb('plant-equipment.glb')
groups = {o.name: o for o in equipment_assets if o.parent and o.parent.name == 'PlantEquipment'}
# boiler.glb has the same footprint as boiler-context.glb but keeps each part (drums, burner, steam outlet, ...)
# as its own node, so the web view can highlight the part an alarm belongs to.
boiler_assets = import_glb('boiler.glb')
boiler_group = next(o for o in boiler_assets if o.name == 'BoilerAssembly')
# The tube banks carry most of the triangles; simplify the shared mesh once, before it is instanced.
for template in boiler_assets:
    if template.type == 'MESH' and template.name.endswith('_TubeSteel'):
        bpy.context.view_layer.objects.active = template
        modifier = template.modifiers.new('reduce', 'DECIMATE')
        modifier.ratio = 0.25
        bpy.ops.object.modifier_apply(modifier=modifier.name)


def tag(top, unit, kind):
    """glTF extras read by the web view: which unit a node belongs to and, for boiler parts, which part."""
    top['plant_unit'], top['plant_kind'] = unit, kind
    for child in top.children:
        if child.type == 'EMPTY' and not child.name.split('__')[-1].startswith(('Anchor_', 'Connection_')):
            child['plant_unit'], child['plant_part'] = unit, child.name.split('__')[-1]


placed = []
for boiler in layout['boilers']:
    top = instance(boiler_group, boiler['id'], boiler['position'], boiler.get('rotationY', 0), plant_root)
    colour(top, BOILER)
    tag(top, boiler['id'], 'boiler')
    placed.append(('boiler', boiler, top))
for item in layout['equipment']:
    group = groups.get(item['assetGroup'])
    if group is None:
        raise SystemExit(f"Layout asset group missing from plant-equipment.glb: {item['assetGroup']}")
    top = instance(group, item['id'], item['position'], item.get('rotationY', 0), plant_root)
    colour(top, GREY)
    top['plant_unit'], top['plant_kind'], top['plant_group'] = item['id'], 'equipment', item['assetGroup']
    owner = item.get('index', item.get('boilerIndex'))
    if owner is not None:
        top['plant_boiler'] = f'boiler-{owner}'
    placed.append(('equipment', item, top))

# Remove the import templates; only placed instances remain.
for o in equipment_assets + boiler_assets:
    bpy.data.objects.remove(o, do_unlink=True)

# Muted per-system pipe materials for the web scene (bright colours stay reserved for alarms).
PIPE_COLOURS = {'steam': (0.62, 0.65, 0.69), 'water': (0.30, 0.42, 0.55), 'gas': (0.55, 0.49, 0.30), 'condensate': (0.30, 0.47, 0.48),
                'flue': (0.26, 0.27, 0.29), 'air': (0.45, 0.50, 0.56), 'blowdown': (0.45, 0.40, 0.37)}
pipe_materials = {}
for system, rgb in PIPE_COLOURS.items():
    material = bpy.data.materials.new(f'Pipe_{system}')
    material.use_nodes = True
    shader = material.node_tree.nodes['Principled BSDF']
    shader.inputs['Base Color'].default_value = (*rgb, 1)
    shader.inputs['Roughness'].default_value = 0.55
    shader.inputs['Metallic'].default_value = 0.2
    pipe_materials[system] = material

pipe_count = 0
for pipe in layout['pipes']:
    points = [to_blender(p) for p in pipe['points']]
    if len(points) < 2:
        continue
    curve = bpy.data.curves.new(pipe['id'], 'CURVE')
    curve.dimensions = '3D'
    curve.bevel_depth = max(0.02, float(pipe.get('radius', 0.08)))
    curve.bevel_resolution = 2
    spline = curve.splines.new('POLY')
    spline.points.add(len(points) - 1)
    for point, co in zip(spline.points, points):
        point.co = (co.x, co.y, co.z, 1)
    if pipe['system'] in pipe_materials:
        curve.materials.append(pipe_materials[pipe['system']])
    obj = bpy.data.objects.new(pipe['id'], curve)
    obj.parent = plant_root
    obj.color = SYSTEM.get(pipe['system'], GREY)
    obj['plant_pipe'], obj['plant_system'] = pipe['id'], pipe['system']
    bpy.context.collection.objects.link(obj)
    pipe_count += 1

# Ground slab for visual reference only.
bmin, bmax = layout['building']['min'], layout['building']['max']
lo, hi = to_blender(bmin), to_blender(bmax)
bpy.ops.mesh.primitive_plane_add(size=1, location=((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, -0.02))
ground = bpy.context.active_object
ground.name = 'Ground'
ground.scale = (abs(hi.x - lo.x) + 6, abs(hi.y - lo.y) + 6, 1)
ground.color = (0.20, 0.21, 0.22, 1)

# Isometric orthographic camera framed on everything that was placed.
camera_data = bpy.data.cameras.new('IsoCamera')
camera_data.type = 'ORTHO'
camera = bpy.data.objects.new('IsoCamera', camera_data)
bpy.context.collection.objects.link(camera)
scene.camera = camera
camera.rotation_euler = (math.radians(60), 0, math.radians(45))
bpy.context.view_layer.update()
corners = []
for o in scene.objects:
    if o.type in ('MESH', 'CURVE') and o.name != 'Ground':
        corners += [o.matrix_world @ Vector(c) for c in o.bound_box]
centre = sum(corners, Vector()) / len(corners)
basis = camera.matrix_world.to_3x3()
right, up, back = basis.col[0], basis.col[1], basis.col[2]
xs = [(c - centre).dot(right) for c in corners]
ys = [(c - centre).dot(up) for c in corners]
width, height = 1800, 1100
scene.render.resolution_x, scene.render.resolution_y = width, height
span_x, span_y = max(xs) - min(xs), max(ys) - min(ys)
camera_data.ortho_scale = max(span_x, span_y * width / height) * 1.08
offset = right * (max(xs) + min(xs)) / 2 + up * (max(ys) + min(ys)) / 2
camera.location = centre + offset + back * 200
camera_data.clip_end = 1000

# Workbench: fast, deterministic, flat studio light with cavity and outline for an engineering look.
scene.render.engine = 'BLENDER_WORKBENCH'
shading = scene.display.shading
shading.light = 'STUDIO'
shading.color_type = 'OBJECT'
shading.show_cavity = True
shading.cavity_type = 'BOTH'
shading.show_object_outline = True
shading.object_outline_color = (0.10, 0.10, 0.11)
scene.render.film_transparent = True
scene.render.image_settings.file_format = 'WEBP'
scene.render.image_settings.quality = 88
scene.render.image_settings.color_mode = 'RGBA'
scene.view_settings.view_transform = 'Standard'
if not SCENE_ONLY:
    scene.render.filepath = os.path.join(OUT, 'plant-iso.webp')
    bpy.ops.render.render(write_still=True)
    # Hotspots: an anchor above each placed item, projected into image fractions.
    hotspots = []
    for kind, item, top in placed:
        world = top.matrix_world.translation + Vector((0, 0, 7.5 if kind == 'boiler' else 3.0))
        view = world_to_camera_view(scene, camera, world)
        hotspots.append({'id': item['id'], 'kind': kind, 'asset_group': item.get('assetGroup'),
                         'index': item.get('index', item.get('boilerIndex')), 'system': item.get('system'),
                         'x': round(view.x, 4), 'y': round(1 - view.y, 4)})
    json.dump({'image': 'plant-iso.webp', 'width': width, 'height': height, 'hotspots': hotspots},
              open(os.path.join(OUT, 'hotspots.json'), 'w', encoding='utf-8'), indent=1)

# Pipe paths for the web flow overlay, in the web scene's metres (Y up). A pipe ending in -<n> serves boiler n;
# '*-row-*' segments are shared headers.
import re
json.dump({'pipes': [{'id': p['id'], 'system': p['system'], 'radius': float(p.get('radius', 0.08)),
                      'boiler': (int(m.group(1)) if (m := re.search(r'-(\d+)$', p['id'])) and '-row-' not in p['id'] else None),
                      'points': [[round(v, 3) for v in point] for point in p['points']]}
                     for p in layout['pipes'] if len(p['points']) >= 2]},
          open(os.path.join(OUT, 'pipes.json'), 'w', encoding='utf-8'))

# Assembled 3D scene for the web viewer (camera and ground excluded).
bpy.data.objects.remove(camera, do_unlink=True)
bpy.data.objects.remove(ground, do_unlink=True)
glb = os.path.join(OUT, 'plant-scene.glb')
bpy.ops.export_scene.gltf(filepath=glb, export_format='GLB', export_apply=True, export_extras=True)


def sha(path):
    return hashlib.sha256(open(path, 'rb').read()).hexdigest()


json.dump({'layout': os.path.relpath(LAYOUT, ROOT).replace('\\', '/'), 'layout_sha256': sha(LAYOUT),
           'blender': bpy.app.version_string, 'boilers': len(layout['boilers']), 'equipment': len(layout['equipment']),
           'pipes': pipe_count, 'outputs': {name: {'bytes': os.path.getsize(os.path.join(OUT, name)), 'sha256': sha(os.path.join(OUT, name))}
                                            for name in (() if SCENE_ONLY else ('plant-iso.webp', 'hotspots.json')) + ('pipes.json', 'plant-scene.glb')},
           'note': 'Reference arrangement generated from frontend/src/plant-layout.ts; not a site layout or calibrated model.'},
          open(os.path.join(OUT, 'build.json'), 'w', encoding='utf-8'), indent=1)
print('BUILD_OK', OUT)
