"""Read-only validation of the saved native scene against the shared layout."""
from pathlib import Path
import sys,json,hashlib
import bpy
from mathutils import Vector

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from blender_plant_geometry import xyz

source=ROOT/'assets/plant/boiler-house.blend'
layout=json.loads((ROOT/'assets/plant/layout-8.json').read_text(encoding='utf-8-sig'))
bpy.ops.wm.open_mainfile(filepath=str(source))
checks=[]
def check(name,condition):
    checks.append({'name':name,'passed':bool(condition)})
    if not condition:raise AssertionError(name)

check('Editable scene has BoilerHouse root','BoilerHouse' in bpy.data.objects)
check('Detailed original asset is not overwritten',hashlib.sha256((ROOT/'frontend/src/assets/boiler.glb').read_bytes()).hexdigest()=='873b60f525656d185638460fd318244b08d833cf998782384af3813f24dc17e6')
for node in layout['boilers']+layout['equipment']:
    ob=bpy.data.objects.get(node['id'])
    check('Placed geometry '+node['id'],bool(ob) and (ob.location-xyz(node['position'])).length<1e-5 and len(ob.children_recursive)>0)
for medium in ['gas','water','steam','condensate','flue','air','blowdown']:
    root=bpy.data.objects.get('Network_'+medium)
    expected={edge['id'] for edge in layout['pipes'] if edge['system']==medium}
    check('Separate network '+medium,bool(root) and {ob.name for ob in root.children}==expected)
for edge in layout['pipes']:
    ob=bpy.data.objects[edge['id']]
    check('Native pipe metadata '+edge['id'],json.loads(ob['from'])==edge['from'] and json.loads(ob['to'])==edge['to'] and ob['medium']==edge['system'])
    # Curve conversion triangulates end caps. Recover each terminal ring from
    # actual mesh vertices in the plane perpendicular to the terminal segment.
    vertices=[ob.matrix_world@v.co for v in ob.data.vertices]
    valid=True
    for index,neighbor in [(0,1),(-1,-2)]:
        end=xyz(edge['points'][index]);axis=(xyz(edge['points'][neighbor])-end).normalized()
        ring={tuple(v) for v in vertices if abs((v-end).dot(axis))<1e-4 and abs((v-end).length-edge['radius'])<1e-4}
        valid=valid and len(ring)>=6 and (sum((Vector(v) for v in ring),Vector())/len(ring)-end).length<1e-4
    check('Native exact endpoints '+edge['id'],valid)
check('Reusable templates hidden from render',bpy.data.collections['Asset templates (hidden)'].hide_render)
check('Usable preview camera',bpy.context.scene.camera is not None)
meshes=[o for o in bpy.data.objects if o.type=='MESH']
report={'passed':True,'blender_version':bpy.app.version_string,'scene':str(source.relative_to(ROOT)),
        'sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'checks':checks,'mesh_objects':len(meshes),
        'note':'Native geometry and process graph consistency only. No mechanical, pipe-sizing or industrial validation.'}
target=ROOT/'docs/research/2026-10-08/plant-3d/validation/native.json'
target.parent.mkdir(parents=True,exist_ok=True)
target.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(f'NATIVE_CHECKS={len(checks)} PASSED',flush=True)
