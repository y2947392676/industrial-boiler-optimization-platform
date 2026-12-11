"""List the root objects of the existing web GLBs (run: blender -b -P probe_assets.py)."""
import bpy, os
root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
bpy.ops.wm.read_factory_settings(use_empty=True)
for name in ('plant-equipment.glb', 'boiler-context.glb'):
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(root, 'frontend', 'src', 'assets', name))
    new = [o for o in bpy.data.objects if o not in before]
    tops = [o for o in new if o.parent is None]
    print('FILE', name, 'objects', len(new), 'roots', len(tops))
    for o in tops[:30]:
        print('  ROOT', o.name, o.type, tuple(round(v, 2) for v in o.location), 'children', len(o.children_recursive))
        for c in o.children[:20]:
            print('    CHILD', c.name, c.type, tuple(round(v, 2) for v in c.location), tuple(round(v, 2) for v in c.rotation_euler), 'n', len(c.children_recursive))
