"""Build an original, editable generic horizontal steam-boiler presentation asset.

Run: E:/Blender/blender.exe --background --python scripts/build_boiler_asset.py
Geometry is authored here; no downloaded manufacturer meshes or textures are used.
Blender: Z up, long axis X, burner faces -X. glTF export: Y up, same X axis.
This is visual equipment geometry, not a calibrated mechanical/thermal model.
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import bpy
from mathutils import Vector


ROOT = Path(__file__).resolve().parents[1]
OUT_BLEND = ROOT / "assets/boiler/boiler.blend"
OUT_GLB = ROOT / "assets/boiler/legacy-horizontal/boiler.glb"
OUT_PREVIEW = ROOT / "docs/assets/boiler-model-preview.png"
OUT_MANIFEST = ROOT / "assets/boiler/legacy-horizontal/asset-manifest.json"
for path in (OUT_BLEND, OUT_GLB, OUT_PREVIEW, OUT_MANIFEST):
    path.parent.mkdir(parents=True, exist_ok=True)

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)
for datablocks in (bpy.data.meshes, bpy.data.curves, bpy.data.materials, bpy.data.cameras, bpy.data.lights):
    for block in list(datablocks):
        if block.users == 0:
            datablocks.remove(block)


def material(name, rgba, metallic=0.0, roughness=0.4, emission=None):
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = (*rgba, 1)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgba, 1)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    if emission:
        bsdf.inputs["Emission Color"].default_value = (*rgba, 1)
        bsdf.inputs["Emission Strength"].default_value = emission
    return mat


SHELL = material("ShellStainless", (0.49, 0.57, 0.64), .78, .29)
METAL = material("FittingSteel", (.28, .36, .43), .82, .27)
BRIGHT = material("MachinedEdges", (.68, .74, .77), .85, .23)
NAVY = material("BoilerPaint", (.033, .079, .115), .43, .31)
TEAL = material("ServiceTeal", (.045, .28, .31), .42, .31)
DARK = material("RecessGraphite", (.014, .026, .034), .35, .45)
BLACK = material("GasketRubber", (.007, .012, .018), .05, .63)
BRASS = material("ValveBrass", (.48, .29, .075), .72, .28)
FACE = material("InstrumentFace", (.78, .83, .83), .06, .51)
STATUS = material("BurnerIndicator", (.12, .67, .60), .08, .35, .45)
AMBER = material("CautionAmber", (.80, .36, .045), .2, .40)


def empty(name, loc=(0, 0, 0), parent=None):
    obj = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(obj)
    obj.location = loc
    if parent:
        obj.parent = parent
    obj.empty_display_size = .12
    obj.empty_display_type = "PLAIN_AXES"
    return obj


ASSEMBLY = empty("BoilerAssembly")
ASSEMBLY["asset_kind"] = "original generic horizontal boiler visual"
ASSEMBLY["data_boundary"] = "No simulated water level, temperature field, emissions, or valve opening."
ASSEMBLY["front_direction"] = "negative X"
SHELL_GROUP = empty("PressureVessel", parent=ASSEMBLY)
FRONT = empty("FrontServiceDoor", parent=ASSEMBLY)
BURNER = empty("Burner", parent=ASSEMBLY)
SUPPORT = empty("SupportFrame", parent=ASSEMBLY)
ACCESS = empty("ServiceAccess", parent=ASSEMBLY)
STEAM = empty("SteamOutlet", parent=ASSEMBLY)
FUEL = empty("FuelInlet", parent=ASSEMBLY)
WATER = empty("FeedwaterInlet", parent=ASSEMBLY)
SAFETY = empty("SafetyValves", parent=ASSEMBLY)
INSTRUMENT = empty("Instruments", parent=ASSEMBLY)
FLUE = empty("FlueOutlet", parent=ASSEMBLY)


def finish(obj, name, mat, parent=ASSEMBLY, smooth=False):
    obj.name = name
    if mat:
        obj.data.materials.append(mat)
    if parent:
        obj.parent = parent
    if smooth and obj.type == "MESH":
        for p in obj.data.polygons:
            p.use_smooth = True
    return obj


def bevel(obj, width=.015, segments=2):
    mod = obj.modifiers.new("Manufactured edge radius", "BEVEL")
    mod.width = width
    mod.segments = segments
    mod.affect = "EDGES"
    mod = obj.modifiers.new("Weighted corner normals", "WEIGHTED_NORMAL")
    mod.keep_sharp = True
    mod.weight = 40
    return obj


def box(name, center, size, mat, parent=ASSEMBLY, edge=.015):
    bpy.ops.mesh.primitive_cube_add(size=1, location=center)
    obj = bpy.context.object
    obj.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    finish(obj, name, mat, parent)
    if edge:
        bevel(obj, edge)
    return obj


def cylinder(name, center, radius, depth, mat, axis=(0, 0, 1), parent=ASSEMBLY, vertices=40, edge=.008):
    bpy.ops.mesh.primitive_cylinder_add(vertices=vertices, radius=radius, depth=depth, location=center)
    obj = bpy.context.object
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Vector(axis).to_track_quat("Z", "Y")
    finish(obj, name, mat, parent, smooth=True)
    # Keep end faces flat while the cylindrical wall has interpolated normals.
    for p in obj.data.polygons:
        if len(p.vertices) > 4:
            p.use_smooth = False
    if edge:
        bevel(obj, edge)
    return obj


def tube(name, a, b, radius, mat, parent=ASSEMBLY, vertices=16):
    a, b = Vector(a), Vector(b)
    return cylinder(name, (a+b)/2, radius, (b-a).length, mat, b-a, parent, vertices, edge=0)


def torus(name, center, major, minor, mat, axis=(0, 0, 1), parent=ASSEMBLY, major_segments=48, minor_segments=8):
    bpy.ops.mesh.primitive_torus_add(major_segments=major_segments, minor_segments=minor_segments,
                                   location=center, major_radius=major, minor_radius=minor)
    obj = bpy.context.object
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Vector(axis).to_track_quat("Z", "Y")
    return finish(obj, name, mat, parent, smooth=True)


def lathe_x(name, profile, mat, parent, center_z=1.49, segments=80):
    vertices = []
    for x, r in profile:
        for j in range(segments):
            a = j * math.tau / segments
            vertices.append((x, math.sin(a)*r, center_z+math.cos(a)*r))
    faces = []
    for k in range(len(profile)-1):
        for j in range(segments):
            a = k*segments+j
            b = k*segments+(j+1)%segments
            faces.append((a, b, b+segments, a+segments))
    faces.append(tuple(reversed(range(segments))))
    faces.append(tuple((len(profile)-1)*segments+j for j in range(segments)))
    mesh = bpy.data.meshes.new(name+"Mesh")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    finish(obj, name, mat, parent, smooth=True)
    mesh.polygons[-1].use_smooth = False
    mesh.polygons[-2].use_smooth = False
    return obj


def rounded_pipe(name, points, radius, mat, parent, resolution=3):
    curve = bpy.data.curves.new(name+"Curve", "CURVE")
    curve.dimensions = "3D"
    curve.resolution_u = 10
    curve.bevel_depth = radius
    curve.bevel_resolution = resolution
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points)-1)
    for p, coord in zip(spline.bezier_points, points):
        p.co = coord
        p.handle_left_type = "AUTO"
        p.handle_right_type = "AUTO"
    obj = bpy.data.objects.new(name, curve)
    bpy.context.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.convert(target="MESH")
    obj = bpy.context.object
    obj.select_set(False)
    return finish(obj, name, mat, parent, smooth=True)


def bolt_ring(name, center, radius, axis, count, parent, bolt_radius=.026):
    normal = Vector(axis).normalized()
    ref = Vector((0, 1, 0)) if abs(normal.y) < .9 else Vector((1, 0, 0))
    e1 = normal.cross(ref).normalized()
    e2 = normal.cross(e1).normalized()
    for k in range(count):
        a = math.tau*k/count
        p = Vector(center) + radius*(math.cos(a)*e1+math.sin(a)*e2)
        cylinder(name+f"_{k+1:02d}", p, bolt_radius, .035, BRIGHT, normal, parent, vertices=6, edge=.002)


def flange(name, center, radius, axis, parent, bolts=8):
    cylinder(name+"Flange", center, radius, .055, METAL, axis, parent, 40, .006)
    normal = Vector(axis).normalized()
    bolt_ring(name+"Bolt", Vector(center)+normal*.038, radius*.76, axis, bolts, parent, .014)


def handwheel(name, center, radius, axis, parent, mat=TEAL):
    normal = Vector(axis).normalized()
    ref = Vector((0, 1, 0)) if abs(normal.y) < .9 else Vector((1, 0, 0))
    e1 = normal.cross(ref).normalized()
    e2 = normal.cross(e1).normalized()
    torus(name+"Rim", center, radius, .019, mat, axis, parent, 40, 8)
    cylinder(name+"Hub", center, .041, .06, METAL, axis, parent, 24)
    for k in range(4):
        a = k*math.pi/2
        end = Vector(center)+radius*(math.cos(a)*e1+math.sin(a)*e2)
        tube(name+"Spoke"+str(k), center, end, .012, mat, parent, 10)


# Shell, rear shallow dished head and insulation retaining bands.
lathe_x("InsulatedBarrel", [(-1.86,.96),(-1.78,1.06),(-1.68,1.085),(1.99,1.085),(2.10,1.055),(2.20,.96)], SHELL, SHELL_GROUP)
lathe_x("RearDishedHead", [(2.17,.94),(2.24,.91),(2.31,.78),(2.36,.54),(2.39,.13)], NAVY, SHELL_GROUP)
for i, x in enumerate((-1.70, -.54, .71, 1.98)):
    torus(f"InsulationBand_{i+1}", (x,0,1.49), 1.087, .011, BRIGHT, (1,0,0), SHELL_GROUP, 80, 6)
    box(f"BandClasp_{i+1}", (x,-1.09,1.49), (.07,.029,.105), METAL, SHELL_GROUP, .004)
# Subtle longitudinal outer-jacket seam, not a decorative texture.
tube("JacketLongitudinalSeam", (-1.60,-.813,.766), (1.89,-.813,.766), .005, METAL, SHELL_GROUP, 8)

# Front heavy insulated service door and its machined gasket rim.
lathe_x("DoorOuterRim", [(-1.84,1.025),(-1.90,1.11),(-2.005,1.11),(-2.055,1.065)], BRIGHT, FRONT)
cylinder("DoorSeal", (-2.054,0,1.49), 1.035, .04, BLACK, (1,0,0), FRONT, 80, .005)
lathe_x("DoorFace", [(-2.063,1.01),(-2.101,.985),(-2.14,.93),(-2.17,.72),(-2.18,.10)], NAVY, FRONT)
torus("DoorPerimeterLip", (-2.10,0,1.49), 1.012, .018, METAL, (1,0,0), FRONT, 80, 8)
bolt_ring("DoorFastener", (-2.074,0,1.49), 1.067, (-1,0,0), 24, FRONT, .022)
for side in (-1, 1):
    for z in (1.13, 1.88):
        box(f"DoorLatchPlate_{side}_{z}", (-2.07,side*.95,z), (.095,.16,.18), METAL, FRONT, .012)
        cylinder(f"DoorLatchPin_{side}_{z}", (-2.128,side*.95,z), .047,.065,BRIGHT,(1,0,0),FRONT,16)
        tube(f"DoorLatchHandle_{side}_{z}",(-2.18,side*.95,z),(-2.18,side*.95,z+.20),.019,METAL,FRONT)
for z in (1.03, 1.87):
    cylinder("DoorHinge_"+str(z),(-1.91,.99,z),.058,.27,METAL,(0,0,1),FRONT,32)
    box("DoorHingeLeaf_"+str(z),(-1.85,.95,z),(.24,.14,.12),METAL,FRONT,.009)

# Burner mounting throat, offset rectangular combustion-fan package, detailed grille.
cylinder("BurnerMountPlate",(-2.20,0,1.24),.49,.10,METAL,(1,0,0),BURNER,56)
cylinder("BurnerCeramicCollar",(-2.28,0,1.24),.36,.15,BRIGHT,(1,0,0),BURNER,48)
bolt_ring("BurnerMountBolt",(-2.27,0,1.24),.425,(-1,0,0),8,BURNER,.029)
cylinder("BurnerThroat",(-2.45,0,1.24),.26,.38,DARK,(1,0,0),BURNER,48)
box("BurnerHousing",(-2.79,-.005,1.18),(.60,.79,.80),NAVY,BURNER,.055)
box("BurnerUpperCover",(-2.77,0,1.61),(.62,.75,.07),SHELL,BURNER,.022)
box("BurnerServiceCover",(-3.106,0,1.19),(.045,.70,.65),METAL,BURNER,.035)
cylinder("FanIntakeLip",(-3.148,-.02,1.22),.278,.065,BRIGHT,(1,0,0),BURNER,56)
cylinder("FanIntakeRecess",(-3.182,-.02,1.22),.247,.026,DARK,(1,0,0),BURNER,48,0)
for i, r in enumerate((.071,.114,.158,.202,.239)):
    torus("FanConcentricGuard_"+str(i),(-3.202,-.02,1.22),r,.0065,METAL,(1,0,0),BURNER,56,6)
for k in range(12):
    angle = math.tau*k/12
    tube("FanRadialGuard_"+str(k),(-3.212,-.02,1.22),(-3.212,-.02+math.sin(angle)*.245,1.22+math.cos(angle)*.245),.005,BRIGHT,BURNER,6)
cylinder("FanCenterHub",(-3.226,-.02,1.22),.053,.025,METAL,(1,0,0),BURNER,24,.005)
for y in (-.295,.295):
    for z in (.93,1.48):
        cylinder(f"FanPanelScrew_{y}_{z}",(-3.135,y,z),.014,.02,BRIGHT,(1,0,0),BURNER,6,.001)
# Motor on service side; ribs and terminal box retain recognizable industrial form.
cylinder("BurnerMotor",(-2.70,-.53,1.13),.21,.46,TEAL,(0,1,0),BURNER,36,.015)
for k in range(10):
    a=math.tau*k/10
    box("MotorCoolingFin_"+str(k),(-2.70+math.sin(a)*.193,-.52,1.13+math.cos(a)*.193),(.022,.32,.04),TEAL,BURNER,.002)
cylinder("MotorEndCap",(-2.70,-.78,1.13),.187,.055,METAL,(0,1,0),BURNER,40,.01)
box("MotorTerminalBox",(-2.69,-.50,1.39),(.24,.23,.12),DARK,BURNER,.014)
box("BurnerElectronics",(-2.77,.46,1.21),(.43,.13,.60),TEAL,BURNER,.023)
box("BurnerBlankServicePanel",(-2.994,.46,1.30),(.014,.087,.23),DARK,BURNER,.004)
cylinder("BurnerIndicator",(-3.005,.46,1.40),.021,.012,STATUS,(-1,0,0),BURNER,24,.002)
cylinder("BurnerResetButton",(-3.007,.46,1.27),.023,.015,BLACK,(-1,0,0),BURNER,24,.002)
rounded_pipe("MotorCable",[(-2.78,-.51,1.45),(-2.99,-.55,1.56),(-2.97,.20,1.73),(-2.72,.45,1.54)],.018,BLACK,BURNER,2)

# Steel skid and two correctly curved saddle supports.
for y in (-.78,.78):
    box("SkidBeam_"+str(y),(.17,y,.135),(4.55,.16,.21),NAVY,SUPPORT,.014)
    box("SkidFoot_"+str(y),(.17,y,.028),(4.70,.27,.056),METAL,SUPPORT,.01)
    for x in (-1.97,2.25):
        cylinder(f"AnchorFootBolt_{x}_{y}",(x,y,.072),.034,.04,BRIGHT,(0,0,1),SUPPORT,6,.002)
for x in (-1.13,1.41):
    box("SkidCrossMember_"+str(x),(x,0,.20),(.18,1.65,.14),NAVY,SUPPORT,.01)
    # Concave upper saddle follows shell bottom, with solid lower web.
    n=18
    ys=[-.78+i*1.56/n for i in range(n+1)]
    verts=[]
    for xx in (x-.13,x+.13):
        verts.extend([(xx,y,1.49-math.sqrt(1.085**2-y*y)) for y in ys])
        verts.extend([(xx,y,.25) for y in ys])
    m=n+1; faces=[]
    for i in range(n):
        faces.extend([(i,i+1,i+1+m,i+m),(i+2*m,i+3*m,i+3*m+1,i+2*m+1),
                      (i,i+2*m,i+2*m+1,i+1),(i+m,i+m+1,i+3*m+1,i+3*m)])
    faces.extend([(0,m,3*m,2*m),(n,n+2*m,n+3*m,n+m)])
    mesh=bpy.data.meshes.new("CurvedSaddleMesh")
    mesh.from_pydata(verts,[],faces);mesh.update()
    obj=bpy.data.objects.new("CurvedSaddle_"+str(x),mesh);bpy.context.collection.objects.link(obj)
    finish(obj,obj.name,NAVY,SUPPORT);bevel(obj,.014)
    for y in (-.70,.70):
        box(f"SaddleBasePlate_{x}_{y}",(x,y,.28),(.48,.35,.055),METAL,SUPPORT,.008)

# Raised narrow service catwalk, perforated/grated rather than an opaque flat slab.
for y in (-.48,.48):
    box("CatwalkSideRail_"+str(y),(.16,y,2.735),(3.43,.085,.14),NAVY,ACCESS,.009)
for x in (-1.49,1.82):
    box("CatwalkEnd_"+str(x),(x,0,2.735),(.085,1.02,.14),NAVY,ACCESS,.009)
for k in range(23):
    x=-1.40+k*.141
    box("CatwalkGrate_"+str(k),(x,0,2.765),(.035,.94,.038),METAL,ACCESS,.003)
for x in (-1.34,.30,1.67):
    for y in (-.45,.45):
        tube(f"CatwalkSupport_{x}_{y}",(x,y,2.43),(x,y,2.66),.033,NAVY,ACCESS,16)
        tube(f"CatwalkBrace_{x}_{y}",(x,y*1.63,2.28),(x,y,2.67),.026,METAL,ACCESS,12)
# Safety rail on rear side and end guards; open access point at visible side.
for x in (-1.42,.20,1.74):
    tube("RearRailPost_"+str(x),(x,.49,2.79),(x,.49,3.53),.022,METAL,ACCESS)
for z in (3.10,3.53):
    tube("RearHandrail_"+str(z),(-1.42,.49,z),(1.74,.49,z),.022,METAL,ACCESS)
for x in (-1.42,1.74):
    tube("EndRailPost_"+str(x),(x,-.47,2.79),(x,-.47,3.53),.022,METAL,ACCESS)
    for z in (3.10,3.53):
        tube(f"EndHandrail_{x}_{z}",(x,-.47,z),(x,.49,z),.022,METAL,ACCESS)
for a,b in ((-.78,1.74),(-1.42,-1.22)):
    for z in (3.10,3.53):
        tube(f"FrontHandrail_{a}_{z}",(a,-.49,z),(b,-.49,z),.022,METAL,ACCESS)
for x in (-.78,.45):
    tube("FrontPost_"+str(x),(x,-.49,2.79),(x,-.49,3.53),.022,METAL,ACCESS)
# Slanted service ladder: constant width in X, away from front burner, reach + grip.
for x in (-1.19,-.81):
    tube("LadderStile_"+str(x),(x,-1.45,.10),(x,-1.16,2.82),.025,TEAL,ACCESS)
    rounded_pipe("LadderGrab_"+str(x),[(x,-1.17,2.72),(x,-1.14,3.28),(x,-.76,3.42),(x,-.49,3.39)],.024,TEAL,ACCESS,2)
    box("LadderFoot_"+str(x),(x,-1.46,.045),(.10,.15,.06),BLACK,ACCESS,.008)
for k in range(10):
    z=.28+k*.257
    y=-1.45+(z-.10)/2.72*.29
    box("LadderTread_"+str(k),(-1.00,y,z),(.43,.105,.035),BRIGHT,ACCESS,.004)
    tube("TreadGrip_"+str(k),(-1.21,y-.047,z+.020),(-.79,y-.047,z+.020),.004,DARK,ACCESS,6)
for x in (-1.24,-.76):
    box("LadderLandingSide_"+str(x),(x,-.82,2.735),(.046,.69,.09),NAVY,ACCESS,.006)
for k in range(6):
    box("LadderLandingGrate_"+str(k),(-1.0,-.55-k*.11,2.765),(.45,.03,.035),METAL,ACCESS,.003)

# Main steam connection: flanged riser with isolation bonnet and a horizontal neck.
cylinder("SteamNozzle",(.82,.04,2.65),.115,.32,METAL,(0,0,1),STEAM,40)
flange("SteamLower",(.82,.04,2.85),.21,(0,0,1),STEAM)
cylinder("SteamValveBody",(.82,.04,3.035),.16,.30,TEAL,(0,0,1),STEAM,40,.025)
rounded_pipe("SteamElbow",[(.82,.04,3.13),(.82,.04,3.32),(1.02,.04,3.40),(1.46,.04,3.40)],.105,METAL,STEAM,3)
flange("SteamTerminal",(1.50,.04,3.40),.183,(1,0,0),STEAM)
cylinder("SteamPortDark",(1.534,.04,3.40),.103,.002,DARK,(1,0,0),STEAM,40,0)
tube("SteamValveStem",(.82,-.10,3.04),(.82,-.41,3.04),.026,BRIGHT,STEAM)
cylinder("SteamValveBonnet",(.82,-.23,3.04),.081,.15,METAL,(0,1,0),STEAM,32)
handwheel("SteamHandwheel",(.82,-.455,3.04),.183,(0,1,0),STEAM)
STEAM["opening_state"]="Not simulated; handwheel is static geometry."

# Two spring-loaded safety valves with bonnet ribs and test levers.
for i,x in enumerate((-.43,.06)):
    cylinder(f"SafetyNozzle_{i}",(x,.06,2.68),.068,.35,METAL,(0,0,1),SAFETY,32)
    flange(f"SafetyBase_{i}",(x,.06,2.86),.127,(0,0,1),SAFETY,6)
    cylinder(f"SafetyBody_{i}",(x,.06,3.015),.089,.25,BRASS,(0,0,1),SAFETY,32)
    cylinder(f"SafetyBonnet_{i}",(x,.06,3.225),.070,.23,METAL,(0,0,1),SAFETY,32)
    for z in (3.13,3.19,3.25):
        torus(f"SafetyBonnetRing_{i}_{z}",(x,.06,z),.07,.010,BRIGHT,(0,0,1),SAFETY,28,6)
    cylinder(f"SafetyTop_{i}",(x,.06,3.36),.047,.045,BRIGHT,(0,0,1),SAFETY,24)
    tube(f"SafetyTestLever_{i}",(x-.035,.06,3.389),(x+.13,.06,3.40),.014,METAL,SAFETY,12)
    rounded_pipe(f"SafetyDischarge_{i}",[(x,.14,3.04),(x,.33,3.04),(x,.40,3.18)],.042,METAL,SAFETY,2)

# Fuel train runs on visible service side into burner; no artificial valve angles.
rounded_pipe("FuelPipe",[(-2.77,-.34,.86),(-2.69,-.63,.69),(-2.23,-.81,.64),(-1.68,-.81,.64)],.042,BRASS,FUEL,2)
flange("FuelConnector",(-1.63,-.81,.64),.093,(1,0,0),FUEL,6)
cylinder("FuelFilter",(-2.24,-.81,.64),.079,.22,METAL,(1,0,0),FUEL,32)
cylinder("FuelSolenoidBody",(-1.93,-.81,.64),.069,.17,BRASS,(1,0,0),FUEL,24)
box("FuelSolenoidCoil",(-1.93,-.81,.75),(.13,.13,.15),DARK,FUEL,.018)
tube("FuelValveStem",(-1.72,-.81,.65),(-1.72,-.81,.83),.015,BRIGHT,FUEL)
box("FuelValveHandle",(-1.72,-.81,.85),(.26,.039,.025),TEAL,FUEL,.005)

# Feedwater service connection, coupling and manually operated isolation valve.
rounded_pipe("FeedwaterPipe",[(1.36,-.78,.72),(1.48,-1.05,.63),(1.87,-1.08,.63),(2.23,-1.08,.63)],.062,METAL,WATER,2)
flange("FeedwaterBody",(1.80,-1.08,.63),.125,(1,0,0),WATER,6)
cylinder("FeedwaterValve",(2.015,-1.08,.63),.105,.25,TEAL,(1,0,0),WATER,32,.015)
tube("FeedwaterStem",(2.015,-1.08,.63),(2.015,-1.08,.91),.023,BRIGHT,WATER)
handwheel("FeedwaterHandwheel",(2.015,-1.08,.98),.13,(0,0,1),WATER)
flange("FeedwaterTerminal",(2.30,-1.08,.63),.119,(1,0,0),WATER,6)
cylinder("FeedwaterPortDark",(2.335,-1.08,.63),.061,.002,DARK,(1,0,0),WATER,32,0)

# Dial instrument on a siphon. No numbers, lit display, or false process value.
rounded_pipe("GaugeSiphon",[(-1.45,-.72,2.19),(-1.43,-.86,2.37),(-1.46,-.93,2.45),(-1.60,-.93,2.49)],.012,BRASS,INSTRUMENT,2)
cylinder("GaugeCase",(-1.59,-.995,2.53),.129,.065,METAL,(0,1,0),INSTRUMENT,48)
cylinder("GaugeBlankDial",(-1.59,-1.032,2.53),.109,.005,FACE,(0,1,0),INSTRUMENT,48,0)
torus("GaugeBezel",(-1.59,-1.043,2.53),.118,.009,BRIGHT,(0,1,0),INSTRUMENT,48,8)
for k in range(13):
    a=math.radians(-125+k*250/12)
    r1=.078 if k%3==0 else .086
    p=(-1.59+math.sin(a)*r1,-1.049,2.53+math.cos(a)*r1)
    q=(-1.59+math.sin(a)*.097,-1.049,2.53+math.cos(a)*.097)
    tube("GaugeTick_"+str(k),p,q,.0024,DARK,INSTRUMENT,6)
# Deliberately omit a needle: this asset has no independent dial measurement.
cylinder("GaugeHub",(-1.59,-1.052,2.53),.014,.006,METAL,(0,1,0),INSTRUMENT,16,0)
INSTRUMENT["display_boundary"]="Unnumbered static gauge. Numeric pressure is supplied by the web UI."

# Rear exhaust transition and restrained sheet-metal housing.
box("RearSmokeBox",(2.33,.04,1.80),(.42,.84,1.12),NAVY,FLUE,.035)
box("FlueAccessPanel",(2.552,.04,1.78),(.028,.69,.84),METAL,FLUE,.012)
for y in (-.27,.35):
    for z in (1.42,2.14):
        cylinder(f"FluePanelBolt_{y}_{z}",(2.575,y,z),.018,.02,BRIGHT,(1,0,0),FLUE,6,.002)
cylinder("FlueRiser",(2.31,.05,2.66),.255,.84,SHELL,(0,0,1),FLUE,48,.012)
flange("FlueTop",(2.31,.05,3.08),.305,(0,0,1),FLUE,10)
cylinder("FlueOpening",(2.31,.05,3.111),.235,.005,DARK,(0,0,1),FLUE,48,0)
torus("FlueUpperLip",(2.31,.05,3.115),.25,.012,BRIGHT,(0,0,1),FLUE,48,8)

# Lifting lugs and equipment construction details, without any brand markings.
for x in (-1.12,1.39):
    torus("LiftingLug_"+str(x),(x,.77,2.31),.069,.018,METAL,(1,0,0),SHELL_GROUP,24,8)
    box("LiftingLugWeld_"+str(x),(x,.77,2.26),(.10,.10,.05),METAL,SHELL_GROUP,.006)
box("BlankAssetPlate",(.94,-1.087,1.50),(.42,.025,.16),NAVY,SHELL_GROUP,.014)
for x in (.755,1.125):
    cylinder("AssetPlateRivet_"+str(x),(x,-1.106,1.5),.008,.011,BRIGHT,(0,1,0),SHELL_GROUP,12,.001)

ANCHORS = {
    "Connection_Steam": (1.54,.04,3.40),
    "Connection_Fuel": (-1.59,-.81,.64),
    "Connection_Feedwater": (2.34,-1.08,.63),
    "Connection_Flue": (2.31,.05,3.12),
    "Anchor_Label": (.10,0,3.78),
    "Anchor_Focus": (.10,0,1.65),
}
for name, loc in ANCHORS.items():
    empty(name,loc,ASSEMBLY)

# Export only the asset. Preview studio belongs to a separate collection.
bpy.context.view_layer.update()
asset_objects = [ASSEMBLY, *ASSEMBLY.children_recursive]
meshes = [o for o in asset_objects if o.type == "MESH"]
coords = [o.matrix_world @ Vector(v) for o in meshes for v in o.bound_box]
bb_min = [min(p[i] for p in coords) for i in range(3)]
bb_max = [max(p[i] for p in coords) for i in range(3)]
bpy.ops.object.select_all(action="DESELECT")
for obj in asset_objects:
    obj.select_set(True)
bpy.context.view_layer.objects.active = ASSEMBLY
# Group baked duplicates by semantic assembly and material for low draw-call cost.
# Source meshes and editable modifiers stay separate in the Blender master file.
original_names = {o:o.name for o in asset_objects}
for obj in asset_objects:
    obj.name = "SOURCE_" + original_names[obj]
bpy.ops.object.select_all(action="DESELECT")
export_root = empty("BoilerAssembly")
for key in ASSEMBLY.keys():
    export_root[key]=ASSEMBLY[key]
export_groups={}
for obj in ASSEMBLY.children:
    if obj.type=="EMPTY":
        duplicate=empty(original_names[obj],obj.location.copy(),export_root)
        for key in obj.keys():
            duplicate[key]=obj[key]
        export_groups[obj]=duplicate
mesh_batches={}
for obj in meshes:
    mat=obj.data.materials[0]
    suffix="_Indicator" if original_names[obj]=="BurnerIndicator" else ""
    mesh_batches.setdefault((obj.parent,mat,suffix),[]).append(obj)
depsgraph=bpy.context.evaluated_depsgraph_get()
export_meshes=[]
for (parent,mat,suffix),objects in mesh_batches.items():
    verts,faces,smooth=[],[],[]
    for obj in objects:
        evaluated=obj.evaluated_get(depsgraph)
        mesh=evaluated.to_mesh()
        offset=len(verts)
        verts.extend(tuple(obj.matrix_world@v.co) for v in mesh.vertices)
        faces.extend(tuple(offset+i for i in p.vertices) for p in mesh.polygons)
        smooth.extend(p.use_smooth for p in mesh.polygons)
        evaluated.to_mesh_clear()
    name="BurnerIndicator" if suffix else original_names[parent]+"_"+mat.name
    data=bpy.data.meshes.new(name+"Mesh")
    data.from_pydata(verts,[],faces);data.update()
    obj=bpy.data.objects.new(name,data);bpy.context.collection.objects.link(obj)
    finish(obj,name,mat,export_groups[parent])
    for poly,flag in zip(data.polygons,smooth):
        poly.use_smooth=flag
    export_meshes.append(obj)
for obj in [export_root,*export_root.children_recursive]:
    obj.select_set(True)
bpy.context.view_layer.objects.active=export_root
bpy.ops.export_scene.gltf(filepath=str(OUT_GLB), export_format="GLB", use_selection=True,
                         export_yup=True, export_apply=True, export_animations=False,
                         export_cameras=False, export_lights=False, export_extras=True,
                         export_materials="EXPORT")
for obj in [*export_root.children_recursive,export_root]:
    bpy.data.objects.remove(obj,do_unlink=True)
for obj,name in original_names.items():
    obj.name=name
raw=OUT_GLB.read_bytes()
json_length,chunk_type=struct.unpack_from("<II",raw,12)
gltf=json.loads(raw[20:20+json_length])
triangle_count=sum(gltf["accessors"][p["indices"]]["count"]//3
                   for m in gltf["meshes"] for p in m["primitives"])

manifest = {
    "authoring": "Original geometry generated in Blender by scripts/build_boiler_asset.py; no downloaded mesh or texture.",
    "reference_scope": "Generic industrial form informed by a user-approved public reference screenshot, no copied manufacturer's asset or branding.",
    "units": "metres",
    "gltf_axes": {"up":"+Y", "long_axis":"X", "burner_front":"-X"},
    "blender_bounds": {"min":bb_min,"max":bb_max},
    "gltf_bounds": {"min":[bb_min[0],bb_min[2],-bb_max[1]],"max":[bb_max[0],bb_max[2],-bb_min[1]]},
    "mesh_objects":len(meshes),
    "gltf_meshes":len(gltf["meshes"]),
    "gltf_triangles":triangle_count,
    "external_textures":len(gltf.get("images",[])),
    "root":"BoilerAssembly",
    "groups":[o.name for o in ASSEMBLY.children if o.type=="EMPTY"],
    "gltf_anchors":{k:[v[0],v[2],-v[1]] for k,v in ANCHORS.items()},
    "adjustable_material":"BurnerIndicator",
    "not_simulated":["valve opening", "drum water level", "temperature field", "flue gas", "internal combustion", "independent per-boiler pressure"],
    "file_bytes":OUT_GLB.stat().st_size,
}
OUT_MANIFEST.write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")

STUDIO=empty("PreviewStudio")
GROUND=material("PreviewFloor",(.020,.034,.050),.05,.57)
box("PreviewFloor",(0,0,-.10),(200,200,.18),GROUND,STUDIO,0)
scene=bpy.context.scene
scene.render.engine="CYCLES"
scene.cycles.samples=48
scene.cycles.use_denoising=True
scene.render.resolution_x=1440
scene.render.resolution_y=1024
scene.render.resolution_percentage=100
scene.render.image_settings.file_format="PNG"
scene.render.film_transparent=False
scene.world.color=(.10,.10,.10)
scene.world.use_nodes=True
scene.world.node_tree.nodes["Background"].inputs[0].default_value=(.10,.15,.23,1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value=.40
scene.view_settings.view_transform="AgX"


def area(name, loc, energy, color, size, target=(0,0,1.5)):
    light=bpy.data.lights.new(name,"AREA")
    light.energy=energy
    light.color=color
    light.shape="DISK"
    light.size=size
    obj=bpy.data.objects.new(name,light)
    bpy.context.collection.objects.link(obj)
    obj.location=loc
    obj.rotation_euler=(Vector(target)-obj.location).to_track_quat("-Z","Y").to_euler()
    obj.parent=STUDIO


area("StudioKey",(-4,-5,8),2100,(.79,.88,1),6)
area("StudioWarmRim",(3,4,6),2800,(.98,.86,.66),5)
area("StudioFrontFill",(-7,2,4),1700,(.65,.82,1),4)
area("StudioSideSoftbox",(1,-6,3),1000,(.45,.70,.83),4)
camera_data=bpy.data.cameras.new("PreviewCamera")
camera=bpy.data.objects.new("PreviewCamera",camera_data)
bpy.context.collection.objects.link(camera)
camera.parent=STUDIO
camera.location=(-8.2,-10.5,6.7)
target=Vector((-.27,0,1.63))
camera.rotation_euler=(target-camera.location).to_track_quat("-Z","Y").to_euler()
camera.data.type="ORTHO"
camera.data.ortho_scale=8.0
scene.camera=camera
scene.render.filepath=str(OUT_PREVIEW)

# The blend keeps separated named meshes and live bevel modifiers for editing.
bpy.ops.object.select_all(action="DESELECT")
ASSEMBLY.select_set(True)
bpy.context.view_layer.objects.active=ASSEMBLY
for screen in bpy.data.screens:
    for area_ui in screen.areas:
        if area_ui.type=="VIEW_3D":
            area_ui.spaces.active.region_3d.view_perspective="CAMERA"
bpy.context.preferences.filepaths.save_version=0
bpy.ops.wm.save_as_mainfile(filepath=str(OUT_BLEND))
bpy.ops.render.render(write_still=True)
print("BOILER_ASSET_MANIFEST="+json.dumps(manifest))
