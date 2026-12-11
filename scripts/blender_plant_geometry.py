"""Small original geometry helpers for the boiler-house asset builder.

Public helpers take Three/glTF Y-up coordinates; Blender storage is Z-up.
This keeps authored connectors identical to the frontend layout specification.
"""
import math
import bpy
from mathutils import Vector


def xyz(p):
    return Vector((p[0],-p[2],p[1]))


def empty(name,parent=None):
    ob=bpy.data.objects.new(name,None)
    bpy.context.collection.objects.link(ob)
    ob.parent=parent
    return ob


def material(name,color,metal=.35,rough=.4):
    mat=bpy.data.materials.new(name)
    mat.diffuse_color=(*color,1)
    mat.use_nodes=True
    node=mat.node_tree.nodes.get('Principled BSDF')
    node.inputs['Base Color'].default_value=(*color,1)
    node.inputs['Metallic'].default_value=metal
    node.inputs['Roughness'].default_value=rough
    return mat


def finish(ob,name,mat,parent,smooth=False):
    ob.name=name
    ob.parent=parent
    ob.data.materials.append(mat)
    if smooth:
        for p in ob.data.polygons:
            p.use_smooth=len(p.vertices)<=4
    return ob


def box(name,p,size,mat,parent,bevel=.012):
    bpy.ops.mesh.primitive_cube_add(size=1,location=xyz(p))
    ob=bpy.context.object
    ob.dimensions=(size[0],size[2],size[1])
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    finish(ob,name,mat,parent)
    if bevel:
        mod=ob.modifiers.new('Manufactured edge','BEVEL')
        mod.width=bevel
        mod.segments=2
        ob.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return ob


def cylinder(name,p,radius,length,mat,parent,axis=(0,1,0),n=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n,radius=radius,depth=length,location=xyz(p))
    ob=bpy.context.object
    ob.rotation_mode='QUATERNION'
    ob.rotation_quaternion=xyz(axis).to_track_quat('Z','Y')
    return finish(ob,name,mat,parent,True)


def rod(name,a,b,radius,mat,parent,n=12):
    a,b=Vector(a),Vector(b)
    return cylinder(name,(a+b)/2,radius,(b-a).length,mat,parent,b-a,n)


def ring(name,p,radius,minor,mat,parent,axis=(0,1,0),n=32):
    bpy.ops.mesh.primitive_torus_add(major_segments=n,minor_segments=6,location=xyz(p),major_radius=radius,minor_radius=minor)
    ob=bpy.context.object
    ob.rotation_mode='QUATERNION'
    ob.rotation_quaternion=xyz(axis).to_track_quat('Z','Y')
    return finish(ob,name,mat,parent,True)


def pipe(name,points,radius,mat,parent,rounding=.16,n=10):
    # Explicit tangent fillets avoid spline overshoot and preserve exact endpoints.
    points=[Vector(p) for p in points]
    points=[p for i,p in enumerate(points) if i==0 or (p-points[i-1]).length>1e-6]
    if len(points)<2:
        return
    sampled=[points[0]]
    for i in range(1,len(points)-1):
        p,prev,nxt=points[i],points[i-1],points[i+1]
        d=min(rounding,(prev-p).length*.3,(nxt-p).length*.3)
        a=p+(prev-p).normalized()*d
        b=p+(nxt-p).normalized()*d
        for j in range(5):
            t=j/4
            sampled.append((1-t)**2*a+2*(1-t)*t*p+t*t*b)
    sampled.append(points[-1])
    curve=bpy.data.curves.new(name,'CURVE')
    curve.dimensions='3D'
    curve.resolution_u=1
    curve.bevel_depth=radius
    curve.bevel_resolution=1
    curve.use_fill_caps=True
    spline=curve.splines.new('POLY')
    spline.points.add(len(sampled)-1)
    for p,co in zip(spline.points,sampled):
        p.co=(*xyz(co),1)
    ob=bpy.data.objects.new(name,curve)
    bpy.context.collection.objects.link(ob)
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    bpy.context.view_layer.objects.active=ob
    bpy.ops.object.convert(target='MESH')
    return finish(bpy.context.object,name,mat,parent,True)


def flange(name,p,radius,mat,parent,axis=(1,0,0),bolts=8):
    cylinder(name+'_flange',p,radius,.055,mat,parent,axis,24)
    axis=Vector(axis).normalized()
    a=axis.cross(Vector((0,1,0)) if abs(axis.y)<.9 else Vector((1,0,0))).normalized()
    b=axis.cross(a)
    for i in range(bolts):
        q=Vector(p)+axis*.038+radius*.76*(a*math.cos(i*math.tau/bolts)+b*math.sin(i*math.tau/bolts))
        cylinder(name+'_bolt',q,.018,.035,mat,parent,axis,6)


def wheel(name,p,radius,mat,parent,axis=(0,1,0)):
    ring(name+'_rim',p,radius,.014,mat,parent,axis)
    axis=Vector(axis).normalized()
    a=axis.cross(Vector((0,1,0)) if abs(axis.y)<.9 else Vector((1,0,0))).normalized()
    b=axis.cross(a)
    for i in range(4):
        rod(name+'_spoke',p,Vector(p)+radius*(a*math.cos(i*math.pi/2)+b*math.sin(i*math.pi/2)),.011,mat,parent)


def tank(name,p,radius,length,mat,parent,horizontal=False):
    axis=(1,0,0) if horizontal else (0,1,0)
    cylinder(name,p,radius,max(.1,length-radius*.55),mat,parent,axis,40)
    for sign in [-1,1]:
        center=Vector(p)+Vector(axis)*sign*(length/2-radius*.275)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=12,radius=1,location=xyz(center))
        ob=bpy.context.object
        scale=(radius*.275,radius,radius) if horizontal else (radius,radius,radius*.275)
        ob.scale=scale
        finish(ob,name+'_dished_end',mat,parent,True)
    for sign in [-1,1]:
        ring(name+'_weld',Vector(p)+Vector(axis)*sign*(length/2-radius*.55),radius,.009,mat,parent,axis)


def bake_group(source,name,parent=None,ratio=1):
    """World-space source geometry -> compact editable batches by material."""
    result=empty(name,parent)
    batches={}
    meshes=[o for o in source.children_recursive if o.type=='MESH']
    deps=bpy.context.evaluated_depsgraph_get()
    for ob in meshes:
        batches.setdefault(ob.data.materials[0],[]).append(ob)
    for mat,objects in batches.items():
        vertices,faces,smooth=[],[],[]
        for ob in objects:
            evaluated=ob.evaluated_get(deps)
            mesh=evaluated.to_mesh()
            offset=len(vertices)
            vertices.extend(tuple(ob.matrix_world@v.co) for v in mesh.vertices)
            faces.extend(tuple(offset+j for j in face.vertices) for face in mesh.polygons)
            smooth.extend(face.use_smooth for face in mesh.polygons)
            evaluated.to_mesh_clear()
        data=bpy.data.meshes.new(name+'_'+mat.name)
        data.from_pydata(vertices,[],faces)
        ob=bpy.data.objects.new(data.name,data)
        bpy.context.collection.objects.link(ob)
        finish(ob,ob.name,mat,result)
        for face,s in zip(data.polygons,smooth):
            face.use_smooth=s
        if ratio<1:
            mod=ob.modifiers.new('Context distance reduction','DECIMATE')
            mod.ratio=ratio
            bpy.context.view_layer.objects.active=ob
            bpy.ops.object.modifier_apply(modifier=mod.name)
    return result


def clone_group(source,name,parent,position):
    result=empty(name,parent)
    result.location=xyz(position)
    for ob in source.children_recursive:
        if ob.type!='MESH':
            continue
        clone=ob.copy()
        clone.data=ob.data
        bpy.context.collection.objects.link(clone)
        clone.parent=result
        clone.name=name+'_'+ob.name
    return result


def export_glb(root,path):
    bpy.ops.object.select_all(action='DESELECT')
    for ob in [root,*root.children_recursive]:
        ob.select_set(True)
    bpy.context.view_layer.objects.active=root
    bpy.ops.export_scene.gltf(filepath=str(path),export_format='GLB',use_selection=True,
        export_yup=True,export_apply=True,export_extras=True,export_animations=False,
        export_cameras=False,export_lights=False)
