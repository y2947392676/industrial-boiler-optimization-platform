"""Original, separable DKVr-10-13 GM reference geometry (metres).

E:/Blender/blender.exe --background --python scripts/build_dkvr_asset.py
Reference drawing 00.8022.400, published at dkwr.ru; see reference-notes.md.
Equipment arrangement/proportions are referenced; fittings, cladding and tube
sampling are simplified authored geometry, not fabrication or maintenance CAD.
"""
from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets/boiler"
GLB = ROOT / "frontend/src/assets/boiler.glb"
PREVIEW = ROOT / "docs/assets/dkvr-model"
OUT.mkdir(parents=True, exist_ok=True)
PREVIEW.mkdir(parents=True, exist_ok=True)
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete(use_global=False)


def mat(name, color, metal=0.0, rough=.4):
    m = bpy.data.materials.new(name)
    m.diffuse_color = (*color, 1)
    m.use_nodes = True
    p = m.node_tree.nodes.get("Principled BSDF")
    p.inputs["Base Color"].default_value = (*color, 1)
    p.inputs["Metallic"].default_value = metal
    p.inputs["Roughness"].default_value = rough
    return m


PAINT = mat("EnamelPetrol", (.07, .22, .26), .45, .34)
PANEL = mat("CladdingSatin", (.42, .49, .51), .65, .38)
STEEL = mat("PressureSteel", (.18, .23, .26), .8, .31)
TUBE = mat("TubeSteel", (.30, .36, .38), .78, .35)
EDGE = mat("MachinedSteel", (.61, .67, .69), .85, .26)
FRAME = mat("FrameGraphite", (.085, .11, .13), .62, .40)
REFRACTORY = mat("RefractoryCeramic", (.47, .40, .30), 0, .87)
DARK = mat("GraphiteRecess", (.016, .021, .025), .2, .62)
GAS = mat("GasYellow", (.82, .49, .055), .35, .39)
WATER = mat("FeedwaterBlue", (.045, .21, .35), .5, .33)
VALVE = mat("ValveRed", (.40, .075, .038), .45, .39)
WHITE = mat("UnmarkedDial", (.78, .80, .77), .12, .49)
STATUS = mat("BurnerIndicator", (.15, .60, .46), .1, .31)


def empty(name, parent=None, loc=(0, 0, 0)):
    ob = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(ob)
    ob.parent = parent
    ob.location = loc
    return ob


assembly = empty("BoilerAssembly")
assembly["reference_model"] = "DKVr-10-13 GM / drawing 00.8022.400"
assembly["geometry_scope"] = "Original structural reference, simplified internals and fittings; not fabrication CAD."
assembly["data_boundary"] = "Geometry dimensions do not calibrate the replay simulation."
# All groups have zero origins; these vectors are explicitly glTF Y-up metres.
EXPLODE = {
    "CasingLeft": (3.8, .3, 3.8), "CasingRight": (0, .2, -3.5),
    "CasingRoof": (0, 3.4, 0), "CasingFront": (-3.8, .3, -3.5),
    "CasingRear": (3.0, 0, 0), "Refractory": (0, 0, -4.4),
    "UpperDrum": (0, 1.65, 0), "LowerDrum": (-2.8, 0, 4.1),
    "WaterWallsLeft": (-.3, 0, 1.8), "WaterWallsRight": (-.3, 0, -1.8),
    "ConvectionBank": (2.2, .25, 0), "Burner": (-2.2, 0, 0),
    "FuelInlet": (-1.5, 0, 1.5), "FeedwaterInlet": (0, .5, 2.5),
    "SteamOutlet": (0, 2.6, .6), "SafetyValves": (0, 2.6, -.6),
    "Instruments": (-2.2, 1.0, .5), "FlueOutlet": (3.3, .3, -1.0),
    "SupportFrame": (0, 0, 0), "ServiceAccess": (-4.5, .2, 3.8),
    "Blowdown": (1.0, 0, 1.8),
}
groups = {}
for name, vector in EXPLODE.items():
    g = empty(name, assembly)
    g["assemblyGroup"] = name
    g["explode"] = list(vector)
    groups[name] = g


def finish(ob, name, material, group, smooth=False):
    ob.name = name
    ob.parent = groups[group] if isinstance(group, str) else group
    ob.data.materials.append(material)
    if smooth:
        for face in ob.data.polygons:
            face.use_smooth = len(face.vertices) <= 4
    return ob


def box(name, pos, size, material, group, bevel=.008):
    bpy.ops.mesh.primitive_cube_add(size=1, location=pos)
    ob = bpy.context.object
    ob.dimensions = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    finish(ob, name, material, group)
    if bevel:
        mod = ob.modifiers.new("Edge radii", "BEVEL")
        mod.width, mod.segments = bevel, 2
        ob.modifiers.new("Corner normals", "WEIGHTED_NORMAL")
    return ob


def cyl(name, pos, radius, length, material, group, axis=(0, 0, 1), n=24):
    bpy.ops.mesh.primitive_cylinder_add(vertices=n, radius=radius, depth=length, location=pos)
    ob = bpy.context.object
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = Vector(axis).to_track_quat("Z", "Y")
    return finish(ob, name, material, group, True)


def rod(name, a, b, radius, material, group, n=12):
    a, b = Vector(a), Vector(b)
    return cyl(name, (a + b) / 2, radius, (b - a).length, material, group, b-a, n)


def pipe(name, points, radius, material, group, resolution=3):
    bpy.ops.object.select_all(action="DESELECT")
    curve = bpy.data.curves.new(name, "CURVE")
    curve.dimensions, curve.resolution_u = "3D", resolution
    curve.bevel_depth, curve.bevel_resolution = radius, 1
    spline = curve.splines.new("BEZIER")
    spline.bezier_points.add(len(points)-1)
    for p, co in zip(spline.bezier_points, points):
        p.co = co
        p.handle_left_type = p.handle_right_type = "AUTO"
    ob = bpy.data.objects.new(name, curve)
    bpy.context.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    ob.select_set(True)
    bpy.ops.object.convert(target="MESH")
    ob = bpy.context.object
    ob.select_set(False)
    return finish(ob, name, material, group, True)


def ring(name, pos, radius, minor, material, group, axis=(0, 0, 1), n=32):
    bpy.ops.mesh.primitive_torus_add(major_segments=n, minor_segments=6, location=pos,
                                   major_radius=radius, minor_radius=minor)
    ob = bpy.context.object
    ob.rotation_mode = "QUATERNION"
    ob.rotation_quaternion = Vector(axis).to_track_quat("Z", "Y")
    return finish(ob, name, material, group, True)


def flange(name, pos, radius, group, axis=(1, 0, 0), bolts=8):
    cyl(name+"_flange", pos, radius, .055, EDGE, group, axis, 32)
    normal = Vector(axis).normalized()
    a = normal.cross(Vector((0, 1, 0)) if abs(normal.y) < .9 else Vector((1, 0, 0))).normalized()
    b = normal.cross(a)
    for i in range(bolts):
        p = Vector(pos) + normal*.045 + radius*.77*(a*math.cos(i*math.tau/bolts)+b*math.sin(i*math.tau/bolts))
        cyl(name+f"_bolt{i}", p, .019, .035, STEEL, group, axis, 6)


def wheel(name, pos, radius, group, axis=(0, 0, 1)):
    ring(name+"_rim", pos, radius, .018, VALVE, group, axis)
    normal = Vector(axis).normalized()
    a = normal.cross(Vector((0, 1, 0)) if abs(normal.y)<.9 else Vector((1,0,0))).normalized()
    b = normal.cross(a)
    for i in range(4):
        rod(name+f"_spoke{i}", pos, Vector(pos)+radius*(a*math.cos(i*math.pi/2)+b*math.sin(i*math.pi/2)), .012, STEEL, group)


def drum(name, center_x, length, z, group):
    # 1 m inner bore + 14 mm wall reference; dished ends and welds are simplified.
    r, half = .514, length/2
    profile = [(-half, .12), (-half+.055,.31), (-half+.16,.465), (-half+.26,r),
               (half-.26,r), (half-.16,.465), (half-.055,.31), (half,.12)]
    verts, faces, n = [], [], 64
    for x, radius in profile:
        verts.extend((center_x+x, math.sin(j*math.tau/n)*radius, z+math.cos(j*math.tau/n)*radius) for j in range(n))
    for k in range(len(profile)-1):
        for j in range(n):
            a, b = k*n+j, k*n+(j+1)%n
            faces.append((a,b,b+n,a+n))
    faces.extend([tuple(reversed(range(n))), tuple((len(profile)-1)*n+j for j in range(n))])
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    ob = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(ob)
    finish(ob,name,STEEL,group,True)
    for x in [center_x-half+.32, center_x, center_x+half-.32]:
        ring(name+"_weld", (x,0,z), .514, .008, EDGE, group, (1,0,0),64)
    for sign in [-1,1]:
        p=(center_x+sign*(half+.02),0,z)
        flange(name+"_manway",p,.175,group,(sign,0,0))
        box(name+"_manway_bridge",(p[0]+sign*.08,0,z),(.06,.36,.055),FRAME,group)


# Long upper drum spans furnace and convection chamber; short lower drum is aft.
drum("SteamDrum", 0, 6.990, 5.715, "UpperDrum")
drum("MudDrum", 1.66, 3.587, 2.965, "LowerDrum")
for x in [0.25,3.0]:
    for y in [-.34,.34]:
        box("LowerDrumPedestal",(x,y,1.45),(.26,.25,2.45),FRAME,"SupportFrame")
    box("LowerDrumSaddle",(x,0,2.44),(.38,1.1,.16),FRAME,"SupportFrame")

# Furnace water walls: individual 51 mm illustrative tubes and bottom collectors.
for side, group in [(-1,"WaterWallsLeft"),(1,"WaterWallsRight")]:
    for i in range(35):
        x=-2.90+i*.083
        pipe(f"FurnaceScreen_{side}_{i}", [(x,side*.31,5.31),(x,side*.95,5.02),
             (x,side*1.43,4.57),(x,side*1.43,1.54),(x,side*1.39,1.06)], .0255,TUBE,group)
    rod("ScreenLowerCollector",(-3.02,side*1.39,1.05),(.08,side*1.39,1.05),.1095,STEEL,group,32)
    flange("CollectorFront",(-3.055,side*1.39,1.05),.15,group,(-1,0,0))
    pipe("ScreenDrumConnection",[(.30,side*.32,2.61),(.18,side*.70,2.4),(.12,side*1.3,1.5),(.08,side*1.39,1.05)],.080,STEEL,group,5)

# Rear convective evaporator bank; representative rows, not a manufacturing tube schedule.
for i in range(22):
    x=.27+i*.127
    for side in [-1,1]:
        for j in range(7):
            end_y=.075+j*.057
            rise=math.sqrt(.514**2-end_y**2)
            mid_y=.34+j*.166
            pipe(f"Convection_{i}_{side}_{j}",[(x,side*end_y,5.715-rise),
                 (x,side*(end_y+.12),5.08),(x,side*mid_y,4.75),
                 (x,side*mid_y,3.86),(x,side*(end_y+.12),3.56),
                 (x,side*end_y,2.965+rise)],.0255,TUBE,"ConvectionBank",3)

# Floor/lining and separating baffle remain distinct from external sheet cladding.
box("FurnaceHearth",(-1.59,0,.56),(3.47,3.36,.44),REFRACTORY,"Refractory",.018)
for side in [-1,1]:
    box("FurnaceLining",(-1.60,side*1.69,2.78),(3.55,.30,4.18),REFRACTORY,"Refractory")
    # Expansion-joint lines on the lining, visible only when opened.
    for z in [1.4,2.25,3.1,3.95,4.8]:
        box("LiningJoint",(-1.60,side*1.535,z),(3.4,.007,.009),DARK,"Refractory",0)
box("RearChamberFloor",(1.63,0,2.30),(3.44,3.30,.20),REFRACTORY,"Refractory")
box("ChamberBaffle",(-.06,.36,2.58),(.13,2.45,3.65),REFRACTORY,"Refractory")

# Reference overall jacket footprint 6.86 m x 3.83 m; panel fabrication is authored.
for side, group in [(-1,"CasingLeft"),(1,"CasingRight")]:
    for i in range(7):
        x=-2.935+i*.979
        for row in range(3):
            z=1.13+row*1.54
            box(f"CladdingPanel_{side}_{i}_{row}",(x,side*1.897,z),(.96,.035,1.51),PANEL if row else PAINT,group,.009)
            for bx in [-.43,.43]:
                for bz in [-.68,.68]:
                    cyl("CladdingFixing",(x+bx,side*1.922,z+bz),.012,.015,EDGE,group,(0,side,0),6)
    for x in [-3.43,-1.47,.49,2.45,3.43]:
        box("JacketStiffener",(x,side*1.913,2.69),(.065,.055,4.65),PAINT,group)
    for z in [.36,1.90,3.44,4.98]:
        box("JacketHorizontalRail",(0,side*1.915,z),(6.89,.05,.04),PAINT,group)

# Split roof panels leave the pressure drum visually identifiable along its top.
for side in [-1,1]:
    for i in range(7):
        roof=box("RoofPanel",(-2.935+i*.979,side*1.20,5.32),(.96,1.52,.045),PANEL,"CasingRoof")
        roof.rotation_euler.x=-side*math.atan2(.56,1.40)
for x, group in [(-3.44,"CasingFront"),(3.44,"CasingRear")]:
    # Front lower plate has two genuine round burner openings (mesh booleans).
    panel=box("FrontLowerPanel" if x<0 else "RearLowerPanel",(x,0,1.20),(.065,3.83,1.68),PAINT,group)
    if x<0:
        for y in [-.4,.4]:
            cutter=cyl("TemporaryBurnerCut",(x,y,1),.235,.4,DARK,group,(1,0,0),40)
            mod=panel.modifiers.new("Burner port", "BOOLEAN")
            mod.operation,mod.object="DIFFERENCE",cutter
            bpy.context.view_layer.objects.active=panel
            bpy.ops.object.modifier_apply(modifier=mod.name)
            bpy.data.objects.remove(cutter,do_unlink=True)
    for row in range(2):
        box("EndCladding",(x,0,2.76+row*1.5),(.05,3.83,1.48),PANEL,group)
    capmesh=bpy.data.meshes.new("RoofEndCap")
    capmesh.from_pydata([(x,-1.915,4.99),(x,-.50,5.60),(x,.50,5.60),(x,1.915,4.99)],[],[(0,1,2,3)])
    cap=bpy.data.objects.new("RoofEndCap",capmesh)
    bpy.context.collection.objects.link(cap)
    finish(cap,"RoofEndCap",PANEL,group)
    solid=cap.modifiers.new("Sheet thickness","SOLIDIFY")
    solid.thickness=.035
    for y in [-1.91,-.64,.64,1.91]:
        box("EndRail",(x-.04, y,2.7),(.05,.055,4.65),PAINT,group)
    for y in [-1.15,1.15]:
        box("InspectionDoor",(x+(-.055 if x<0 else .055),y,2.2),(.055,.48,.58),FRAME,group,.025)
        box("InspectionDoorFace",(x+(-.088 if x<0 else .088),y,2.2),(.018,.39,.49),PAINT,group,.02)
        rod("InspectionLatch",(x-.12,y-.07,2.2),(x-.12,y+.08,2.2),.018,EDGE,group)

# Two low front gas burners with air plenums, register rings, and service hardware.
for i,y in enumerate([-.4,.4]):
    cyl(f"BurnerThroat{i}",(-3.41,y,1.0),.20,.65,STEEL,"Burner",(1,0,0),40)
    flange(f"BurnerMount{i}",(-3.50,y,1.0),.28,"Burner",(-1,0,0),10)
    cyl(f"BurnerAirRegister{i}",(-3.83,y,1.0),.265,.55,PAINT,"Burner",(1,0,0),48)
    flange(f"BurnerCover{i}",(-4.13,y,1.0),.275,"Burner",(-1,0,0),10)
    cyl(f"BurnerNozzle{i}",(-4.24,y,1.0),.09,.22,STEEL,"Burner",(1,0,0))
    box(f"BurnerAirPlenum{i}",(-3.84,y,.67),(.43,.37,.39),PAINT,"Burner",.02)
    for j in range(8):
        box("RegisterFin",(-3.89+j*.037,y-.27,1.0),(.012,.014,.29),EDGE,"Burner",.002)
    pipe(f"AirBranch{i}",[(-3.8,y,.6),(-3.8,y,.36),(-3.8,y+.70,.30)],.13,FRAME,"Burner")
box("BurnerStatusBox",(-3.77,-1.30,1.8),(.23,.33,.32),FRAME,"Burner")
cyl("BurnerIndicator",(-3.90,-1.30,1.86),.035,.02,STATUS,"Burner",(-1,0,0))

# Gas train is static equipment geometry; valve positions carry no process signal.
pipe("GasCommonPipe",[(-4.42,-2.12,.67),(-4.42,-1.7,.67),(-4.42,.8,.67)],.055,GAS,"FuelInlet",6)
for y in [-.4,.4]:
    pipe("GasBurnerBranch",[(-4.42,y,.67),(-4.47,y,.9),(-4.36,y,1),(-4.24,y,1)],.032,GAS,"FuelInlet")
    flange("GasBranchCoupling",(-4.42,y,.80),.078,"FuelInlet",(0,0,1),6)
for y in [-1.75,-1.35]:
    cyl("GasValveBody",(-4.42,y,.67),.105,.23,FRAME,"FuelInlet",(0,1,0))
    box("GasValveCoil",(-4.42,y,.87),(.15,.16,.22),DARK,"FuelInlet")
flange("GasConnection",(-4.42,-2.12,.67),.13,"FuelInlet",(0,-1,0))

# Steam, safety, water and blowdown fittings follow their actual drum attachment.
pipe("SteamRiser",[(-1.68,0,6.19),(-1.68,0,6.55),(-1.40,0,6.8),(-.95,0,6.8)],.11,STEEL,"SteamOutlet",6)
flange("SteamIsolation",(-1.37,0,6.80),.18,"SteamOutlet")
cyl("SteamValveBody",(-1.25,0,6.8),.15,.24,PAINT,"SteamOutlet",(1,0,0))
rod("SteamValveStem",(-1.25,0,6.8),(-1.25,0,7.1),.026,EDGE,"SteamOutlet")
wheel("SteamWheel",(-1.25,0,7.1),.18,"SteamOutlet")
flange("SteamTerminal",(-.93,0,6.8),.18,"SteamOutlet")
for x in [-2.75,-2.35]:
    cyl("SafetyNozzle",(x,0,6.29),.07,.19,STEEL,"SafetyValves")
    flange("SafetyBase",(x,0,6.39),.13,"SafetyValves",(0,0,1))
    cyl("SafetyBody",(x,0,6.54),.095,.30,PAINT,"SafetyValves")
    cyl("SafetyBonnet",(x,0,6.79),.06,.24,EDGE,"SafetyValves")
    rod("SafetyTestLever",(x-.04,0,6.93),(x+.15,0,6.93),.012,STEEL,"SafetyValves")
    pipe("SafetyDischarge",[(x,.06,6.55),(x,.30,6.55),(x,.38,6.8)],.045,STEEL,"SafetyValves")
pipe("FeedwaterLine",[(-2.08,-2.1,.9),(-2.08,-2.1,4.3),(-2.08,-1.7,5.2),(-2.08,-.35,5.80)],.044,WATER,"FeedwaterInlet",6)
flange("FeedwaterConnection",(-2.08,-2.1,.9),.10,"FeedwaterInlet",(0,0,1))
cyl("FeedwaterValve",(-2.08,-2.1,1.65),.086,.24,WATER,"FeedwaterInlet")
rod("FeedwaterValveStem",(-2.08,-2.12,1.65),(-2.08,-2.33,1.65),.019,EDGE,"FeedwaterInlet")
wheel("FeedwaterWheel",(-2.08,-2.38,1.65),.13,"FeedwaterInlet",(0,1,0))
pipe("MudDrumBlowdown",[(2.60,0,2.46),(2.60,0,2.15),(2.60,-1.2,1.65),(2.60,-2.12,.70)],.039,STEEL,"Blowdown",6)
cyl("BlowdownValve",(2.60,-2.12,.80),.085,.23,PAINT,"Blowdown")
wheel("BlowdownWheel",(2.60,-2.3,.80),.12,"Blowdown",(0,1,0))

# Unnumbered static instruments: no needle, invented water level or false reading.
pipe("PressureGaugeSiphon",[(-3.02,-.2,6.13),(-3.11,-.40,6.35),(-3.35,-.48,6.38)],.014,STEEL,"Instruments")
cyl("PressureGaugeCase",(-3.42,-.48,6.40),.14,.08,EDGE,"Instruments",(1,0,0),40)
cyl("PressureGaugeBlank",(-3.465,-.48,6.40),.121,.008,WHITE,"Instruments",(1,0,0),40)
for side in [-1,1]:
    y=side*.70
    pipe("LevelGaugeUpper",[(-3.3,side*.27,5.99),(-3.55,y,5.99),(-3.63,y,5.9)],.018,STEEL,"Instruments")
    pipe("LevelGaugeLower",[(-3.3,side*.27,5.46),(-3.55,y,5.46),(-3.63,y,5.5)],.018,STEEL,"Instruments")
    box("LevelGaugeBody",(-3.65,y,5.70),(.09,.10,.42),EDGE,"Instruments")
    box("LevelGaugeUnlitWindow",(-3.70,y,5.70),(.012,.045,.30),DARK,"Instruments",.003)

# Rear flue transition, without an invented animated flow field.
box("RearFlueTransition",(3.78,.7,4.22),(.63,1.12,1.0),FRAME,"FlueOutlet",.035)
box("RearFlueDuct",(4.15,.7,4.47),(.42,1.08,1.5),PANEL,"FlueOutlet",.02)
for z in [3.75,4.47,5.2]:
    box("FlueStiffener",(4.15,.7,z),(.46,1.13,.04),FRAME,"FlueOutlet")

# Steel base frame, side columns, realistic access platforms and two-flight stair.
for y in [-1.78,1.78]:
    box("BaseChannel",(0,y,.19),(7.10,.19,.30),FRAME,"SupportFrame")
for x in [-3.45,-1.1,1.2,3.45]:
    box("BaseCrossMember",(x,0,.20),(.20,3.67,.28),FRAME,"SupportFrame")
    for y in [-1.78,1.78]:
        box("BaseFoot",(x,y,.055),(.43,.42,.11),STEEL,"SupportFrame")
        cyl("FoundationBolt",(x-.12,y,.135),.028,.16,EDGE,"SupportFrame",n=6)


def platform(name, x0,x1,y0,y1,z):
    box(name+"_frame",((x0+x1)/2,(y0+y1)/2,z-.08),(x1-x0,y1-y0,.14),FRAME,"ServiceAccess")
    for i in range(int((x1-x0)/.085)+1):
        x=x0+i*.085
        box(name+"_grate",(x,(y0+y1)/2,z),(.026,y1-y0,.045),PANEL,"ServiceAccess",.002)
    for y in [y0,y1]:
        rod(name+"_rail",(x0,y,z+1.05),(x1,y,z+1.05),.023,EDGE,"ServiceAccess")
        rod(name+"_midrail",(x0,y,z+.55),(x1,y,z+.55),.017,EDGE,"ServiceAccess")
        box(name+"_toeboard",((x0+x1)/2,y,z+.10),(x1-x0,.024,.18),PAINT,"ServiceAccess")
        for i in range(4):
            x=x0+(x1-x0)*i/3
            rod(name+"_post",(x,y,z),(x,y,z+1.05),.025,STEEL,"ServiceAccess")


platform("UpperServiceWalk",-3.5,3.5,-2.83,-1.98,4.60)
platform("MidLanding",.0,1.25,-2.83,-1.98,2.40)
# An access stair rises along the service side, then reverses to the top landing.
for n,x0,x1,z0,z1 in [("LowerStair",-3.5,.05,.18,2.40),("UpperStair",.05,-3.5,2.40,4.60)]:
    for i in range(14):
        t=(i+1)/14
        x=x0+(x1-x0)*t
        z=z0+(z1-z0)*t
        box(n+"_tread",(x,-2.41,z),(.25,.80,.05),PANEL,"ServiceAccess",.004)
    for y in [-2.83,-1.98]:
        rod(n+"_stringer",(x0,y,z0),(x1,y,z1),.044,FRAME,"ServiceAccess")
        rod(n+"_handrail",(x0,y,z0+.95),(x1,y,z1+.95),.022,EDGE,"ServiceAccess")
        for t in [0,.33,.66,1]:
            x,z=x0+(x1-x0)*t,z0+(z1-z0)*t
            rod(n+"_post",(x,y,z),(x,y,z+.95),.021,STEEL,"ServiceAccess")
for x in [-3.45,.20,3.4]:
    box("WalkwayColumn",(x,-2.75,2.30),(.11,.11,4.6),FRAME,"ServiceAccess")
    rod("WalkwayBrace",(x,-2.75,3.7),(x,-1.97,4.51),.037,FRAME,"ServiceAccess")

ANCHORS = {"Connection_Steam":(-.90,0,6.80), "Connection_Fuel":(-4.42,-2.12,.67),
           "Connection_Feedwater":(-2.08,-2.1,.9), "Connection_Flue":(4.15,.7,5.22),
           "Anchor_Label":(0,0,7.4),"Anchor_Focus":(0,0,3.4)}
for name,p in ANCHORS.items():
    empty(name,assembly,p)

# Bake copies into one mesh per assembly/material to keep the GLB inexpensive.
# The .blend master retains every tube, panel, fitting and editable modifier.
bpy.context.view_layer.update()
meshes=[o for o in assembly.children_recursive if o.type=="MESH"]
coords=[o.matrix_world@Vector(p) for o in meshes for p in o.bound_box]
lo=[min(p[i] for p in coords) for i in range(3)]
hi=[max(p[i] for p in coords) for i in range(3)]
names={o:o.name for o in [assembly,*assembly.children_recursive]}
for ob,name in names.items():
    ob.name="SOURCE_"+name
export=empty("BoilerAssembly")
for k in assembly.keys():
    export[k]=assembly[k]
export_groups={}
for ob in assembly.children:
    clone=empty(names[ob],export,ob.location)
    for k in ob.keys():
        clone[k]=ob[k]
    export_groups[ob]=clone
batches={}
for ob in meshes:
    material=ob.data.materials[0]
    batches.setdefault((ob.parent,material),[]).append(ob)
deps=bpy.context.evaluated_depsgraph_get()
for (parent,material),objects in batches.items():
    verts,faces,smooth=[],[],[]
    for ob in objects:
        evaluated=ob.evaluated_get(deps)
        mesh=evaluated.to_mesh()
        offset=len(verts)
        verts.extend(tuple(ob.matrix_world@v.co) for v in mesh.vertices)
        faces.extend(tuple(offset+j for j in face.vertices) for face in mesh.polygons)
        smooth.extend(face.use_smooth for face in mesh.polygons)
        evaluated.to_mesh_clear()
    name="BurnerIndicator" if material==STATUS else names[parent]+"_"+material.name
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(verts,[],faces)
    ob=bpy.data.objects.new(name,mesh)
    bpy.context.collection.objects.link(ob)
    finish(ob,name,material,export_groups[parent])
    for face,s in zip(mesh.polygons,smooth):
        face.use_smooth=s
bpy.ops.object.select_all(action="DESELECT")
for ob in [export,*export.children_recursive]:
    ob.select_set(True)
bpy.context.view_layer.objects.active=export
bpy.ops.export_scene.gltf(filepath=str(GLB),export_format="GLB",use_selection=True,
                         export_yup=True,export_apply=True,export_extras=True,
                         export_animations=False,export_cameras=False,export_lights=False)
for ob in [*export.children_recursive,export]:
    bpy.data.objects.remove(ob,do_unlink=True)
for ob,name in names.items():
    ob.name=name
raw=GLB.read_bytes()
length=struct.unpack_from("<I",raw,12)[0]
gltf=json.loads(raw[20:20+length])
manifest={
    "authoring":"Original geometry authored in Blender by scripts/build_dkvr_asset.py; no third-party meshes or textures.",
    "reference_model":"DKVr-10-13 GM structural reference",
    "reference_scope":"Drawing 00.8022.400 and manufacturer spare drum dimensions; simplified cladding, fixtures, tube sampling and access details; not as-built or fabrication CAD.",
    "reference_index":"docs/research/2026-10-08/dkvr-model/references.json",
    "units":"metres", "gltf_axes":{"up":"+Y","long_axis":"X","burner_front":"-X"},
    "root":"BoilerAssembly", "groups":list(groups),
    "explode_vectors":EXPLODE, "explode_coordinates":"glTF model-local Y-up metres",
    "blender_bounds":{"min":lo,"max":hi},
    "gltf_bounds":{"min":[lo[0],lo[2],-hi[1]],"max":[hi[0],hi[2],-lo[1]]},
    "reference_dimensions_m":{"upper_drum_length":6.990,"lower_drum_length":3.587,
        "drum_bore":1.0,"drum_wall_spare_parts_variant":.014,
        "upper_drum_axis_height":5.715,"lower_drum_axis_height":2.965,
        "burner_axis_height":1.0,"burner_spacing":.8,"jacket_plan":[6.86,3.83]},
    "dimension_note":"Replacement parts and historical drawing are different published versions; dimensions do not certify one complete manufacturer's configuration.",
    "mesh_objects":len(meshes), "gltf_meshes":len(gltf["meshes"]),
    "gltf_triangles":sum(gltf["accessors"][p["indices"]]["count"]//3 for m in gltf["meshes"] for p in m["primitives"]),
    "external_textures":len(gltf.get("images",[])),
    "gltf_anchors":{k:[p[0],p[2],-p[1]] for k,p in ANCHORS.items()},
    "adjustable_material":"BurnerIndicator",
    "not_simulated":["valve opening","drum water level","temperature field","flue gas","internal combustion","independent per-boiler pressure"],
    "file_bytes":len(raw),"glb_sha256":hashlib.sha256(raw).hexdigest(),
}
(OUT/"asset-manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

studio=empty("PreviewStudio")
ground=mat("StudioFloor",(.045,.064,.081),.05,.67)
box("PreviewFloor",(0,0,-.13),(200,200,.20),ground,studio,0)
scene=bpy.context.scene
scene.render.engine="CYCLES"
scene.cycles.samples=32
scene.cycles.use_denoising=True
scene.render.resolution_x,scene.render.resolution_y=1600,1200
scene.render.resolution_percentage=100
scene.render.image_settings.file_format="PNG"
scene.world.use_nodes=True
scene.world.node_tree.nodes["Background"].inputs[0].default_value=(.12,.17,.22,1)
scene.world.node_tree.nodes["Background"].inputs[1].default_value=.45
scene.view_settings.view_transform="AgX"
for name,pos,power,color,size in [
    ("Key",(-7,-9,14),6500,(.84,.92,1),9),
    ("WarmRim",(5,6,12),8000,(1,.88,.70),8),
    ("Front",(-12,3,7),5000,(.72,.86,1),7),
    ("Side",(3,-8,8),4000,(.63,.81,1),7)]:
    data=bpy.data.lights.new(name,"AREA")
    data.energy,data.color,data.shape,data.size=power,color,"DISK",size
    light=bpy.data.objects.new(name,data)
    bpy.context.collection.objects.link(light)
    light.parent,light.location=studio,pos
    light.rotation_euler=(Vector((0,0,3))-light.location).to_track_quat("-Z","Y").to_euler()
camera=bpy.data.objects.new("PreviewCamera",bpy.data.cameras.new("PreviewCamera"))
bpy.context.collection.objects.link(camera)
camera.parent=studio
camera.location=(-12,-15,10.5)
target=Vector((-.15,0,3.30))
camera.rotation_euler=(target-camera.location).to_track_quat("-Z","Y").to_euler()
camera.data.type="ORTHO"
camera.data.ortho_scale=13.5
scene.camera=camera
bpy.context.preferences.filepaths.save_version=0
scene.render.filepath=str(PREVIEW/"assembled.png")
bpy.ops.object.select_all(action="DESELECT")
assembly.select_set(True)
bpy.context.view_layer.objects.active=assembly
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type=="VIEW_3D":
            area.spaces.active.region_3d.view_perspective="CAMERA"
            area.spaces.active.clip_end=250
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/"dkvr-10-13.blend"))
bpy.ops.render.render(write_still=True)
for name,g in groups.items():
    if name.startswith("Casing") or name=="Refractory":
        for ob in g.children_recursive:
            ob.hide_render=True
scene.render.filepath=str(PREVIEW/"internal.png")
bpy.ops.render.render(write_still=True)
for name,g in groups.items():
    for ob in g.children_recursive:
        ob.hide_render=False
    x,y,z=EXPLODE[name]
    g.location=(x,-z,y)
camera.data.ortho_scale=23
scene.render.filepath=str(PREVIEW/"exploded.png")
bpy.ops.render.render(write_still=True)
print("DKVR_ASSET_MANIFEST="+json.dumps(manifest),flush=True)
