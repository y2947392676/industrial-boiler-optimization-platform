"""Build original ancillary plant equipment and an editable eight-boiler scene.

Run Blender --background --python scripts/build_plant_assets.py.
All authored positions and the layout snapshot use metres, glTF Y-up.
This is an illustrative process arrangement, not an installation drawing.
"""
from pathlib import Path
import sys,json,math,struct,hashlib
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import bpy
from mathutils import Vector
from blender_plant_geometry import (xyz,empty,material,box,cylinder,rod,ring,pipe,
    flange,wheel,tank,bake_group,clone_group,export_glb)

OUT=ROOT/'assets/plant'
WEB=ROOT/'frontend/src/assets'
PREVIEW=ROOT/'docs/assets/plant-3d'
for p in [OUT,PREVIEW]:p.mkdir(parents=True,exist_ok=True)
spec=json.loads((WEB/'plant-equipment-layout.json').read_text(encoding='utf-8'))

# Reuse our own detailed editable DKVr master for an inexpensive contextual LOD.
bpy.ops.wm.open_mainfile(filepath=str(ROOT/'assets/boiler/dkvr-10-13.blend'))
original=bpy.data.objects['BoilerAssembly']
excluded={'WaterWallsLeft','WaterWallsRight','ConvectionBank','Refractory'}
for group in list(original.children):
    if group.name in excluded or group.type=='EMPTY' and 'assemblyGroup' not in group:
        for child in list(group.children_recursive):bpy.data.objects.remove(child,do_unlink=True)
        bpy.data.objects.remove(group,do_unlink=True)
for ob in list(original.children_recursive):
    if ob.type=='MESH' and any(token in ob.name.lower() for token in ['bolt','claddingfix','registerfin','weld']):
        bpy.data.objects.remove(ob,do_unlink=True)
rod('ContinuousBlowdownNozzle',(2.6,5.58,-.45),(2.6,5.58,-.7),.035,bpy.data.materials['PressureSteel'],original)
bpy.context.view_layer.update()
boiler=bake_group(original,'BoilerContext',ratio=.38)
boiler['asset_scope']='Original DKVr context LOD. Use separate detailed asset for disassembly.'
keep={boiler,*boiler.children_recursive}
for ob in list(bpy.data.objects):
    if ob not in keep:bpy.data.objects.remove(ob,do_unlink=True)
export_glb(boiler,WEB/'boiler-context.glb')

# Materials remain readable without textures or a network environment map.
STEEL=material('PlantSteel',(.40,.48,.52),.72,.36)
BRIGHT=material('PlantFlange',(.61,.66,.68),.8,.28)
PAINT=material('PlantPetrol',(.055,.23,.27),.42,.36)
BLUE=material('PumpBlue',(.04,.15,.30),.4,.35)
DARK=material('PlantGraphite',(.06,.085,.11),.5,.46)
GAS=material('GasOchre',(.88,.57,.07),.38,.37)
GREEN=material('WaterTreatmentGreen',(.12,.34,.33),.4,.40)
VALVE=material('ValveTerracotta',(.62,.14,.065),.4,.35)
WHITE=material('InstrumentUnmarked',(.72,.78,.77),.1,.55)
CONCRETE=material('FoundationConcrete',(.29,.34,.36),.05,.8)
SYSTEM_MATS={
    'gas':GAS,'water':material('FeedwaterPipe',(.07,.30,.58),.4,.36),
    'steam':material('SteamPipe',(.79,.32,.08),.43,.4),
    'condensate':material('CondensatePipe',(.075,.50,.42),.4,.38),
    'air':material('AirDuct',(.48,.59,.68),.6,.41),
    'flue':material('FlueDuct',(.20,.27,.31),.6,.44),
    'blowdown':material('BlowdownPipe',(.50,.27,.14),.4,.43),
}
library=empty('PlantEquipment')
groups={name:empty(name,library) for name in spec['assets']}
for name,g in groups.items():
    g['assetGroup']=name
    g['system']=spec['assets'][name]['system']
    g['geometry_scope']='Authored ancillary-equipment reference; no site dimensions or live state.'


def skid(g,dx=3.4,dz=2):
    for z in [-dz/2,dz/2]:box('SkidChannel',(0,.12,z),(dx,.20,.13),DARK,g)
    for x in [-dx/2+.15,dx/2-.15]:box('SkidCross',(x,.12,0),(.13,.20,dz),DARK,g)


def gauge(g,p):
    rod('GaugeStem',Vector(p)-Vector((0,.18,0)),p,.012,BRIGHT,g)
    cylinder('GaugeCase',p,.095,.055,BRIGHT,g,(0,0,1),32)
    cylinder('GaugeBlank',Vector(p)+Vector((0,0,.031)),.080,.006,WHITE,g,(0,0,1),32)


def valve(g,p,axis=(1,0,0),color=PAINT):
    cylinder('ValveBody',p,.14,.30,color,g,axis)
    for s in [-1,1]:flange('ValveUnion',Vector(p)+Vector(axis)*s*.19,.17,BRIGHT,g,axis,6)
    rod('ValveStem',p,Vector(p)+Vector((0,.26,0)),.020,BRIGHT,g)
    wheel('ValveWheel',Vector(p)+Vector((0,.29,0)),.14,VALVE,g)


def pump(g,offset=(0,0,0),color=BLUE):
    p=Vector(offset)
    box('PumpBase',p+Vector((0,.18,0)),(1.8,.20,.75),DARK,g)
    cylinder('PumpMotor',p+Vector((.43,.51,0)),.26,.72,color,g,(1,0,0),32)
    for x in [.16,.28,.40,.52,.64]:
        ring('MotorCoolingRib',p+Vector((x,.51,0)),.268,.013,color,g,(1,0,0))
    cylinder('MotorFanCap',p+Vector((.83,.51,0)),.27,.14,DARK,g,(1,0,0),32)
    cylinder('PumpVolute',p+Vector((-.45,.51,0)),.32,.35,color,g,(1,0,0),32)
    cylinder('PumpCoupling',p+Vector((-.02,.51,0)),.12,.25,BRIGHT,g,(1,0,0))
    flange('PumpSuction',p+Vector((-.73,.51,0)),.17,BRIGHT,g,(1,0,0))
    box('MotorTerminalBox',p+Vector((.4,.82,0)),(.30,.20,.28),color,g)


# Outdoor gas pressure-regulation/measurement skid, two parallel branches.
g=groups['GasStation'];skid(g,4.8,2.2)
for z in [-.60,.60]:
    pipe('GasSkidBranch',[(-2.4,.85,0),(-2.0,.85,z),(2.0,.85,z),(2.4,.85,0)],.074,GAS,g)
    tank('GasFilter',(-1.20,1.12,z),.21,.83,DARK,g)
    flange('GasFilterLid',(-1.20,1.55,z),.25,BRIGHT,g,(0,1,0))
    valve(g,(-.30,.85,z),color=GAS)
    cylinder('RegulatorDiaphragm',(.53,1.2,z),.26,.16,DARK,g)
    rod('RegulatorStem',(.53,.85,z),(.53,1.2,z),.07,BRIGHT,g)
    cylinder('GasMeter',(1.22,.85,z),.16,.42,PAINT,g,(1,0,0))
    gauge(g,(1.22,1.28,z))
box('GasControlCabinet',(0,1.1,-1.13),(1.40,1.80,.30),DARK,g,.04)
box('GasCabinetDoor',(0,1.12,-.966),(1.23,1.59,.016),STEEL,g)
for x in [-1.9,1.9]:box('GasSkidPipeSupport',(x,.42,0),(.1,.7,1.8),DARK,g)

# Filtering/softening pressure vessels and brine tank; reference shapes only.
g=groups['WaterTreatment'];skid(g,3.3,4.8)
for z in [-1.3,0,1.3]:
    tank('TreatmentVessel',(-.15,1.65,z),.48,2.6,GREEN,g)
    for x in [-.40,.10]:box('VesselLeg',(x,.40,z),(.08,.65,.08),DARK,g)
    flange('TreatmentHead',(-.15,3.0,z),.16,BRIGHT,g,(0,1,0))
    pipe('TreatmentInlet',[(-1.4,.9,0),(-1.0,.9,z),(-.64,.9,z)],.051,SYSTEM_MATS['water'],g)
    pipe('TreatmentOutlet',[(.3,2.45,z),(.9,2.45,z),(.9,.9,z),(1.4,.9,0)],.051,SYSTEM_MATS['water'],g)
    valve(g,(.85,1.55,z),(0,1,0))
    gauge(g,(-.4,2.5,z+.46))
tank('BrineTank',(.3,.70,2.40),.55,1.25,WHITE,g)
cylinder('BrineLid',(.3,1.36,2.4),.57,.05,DARK,g)

# Elevated deaerator: horizontal feedwater storage vessel, upper degassing column.
g=groups['Deaerator']
for x in [-2.15,2.15]:
    for z in [-.85,.85]:box('DeaeratorColumn',(x,1.5,z),(.16,3.0,.16),DARK,g)
    box('TankSaddle',(x,2.93,0),(.38,.22,1.8),DARK,g)
    for z in [-.85,.85]:rod('DeaeratorCrossBrace',(x,0,z),(x,2.8,-z),.05,DARK,g)
tank('DeaeratorStorage',(0,3.8,0),.90,6.0,STEEL,g,True)
tank('DeaeratingColumn',(1.4,6.05,0),.58,2.75,STEEL,g)
for y in [5.0,5.85,6.65]:ring('DeaeratorColumnSeam',(1.4,y,0),.584,.018,BRIGHT,g)
pipe('DeaeratorVent',[(1.4,7.30,0),(1.4,7.7,0)],.045,STEEL,g)
pipe('DeaeratorWaterIn',[(.9,6.3,0),(.9,6.3,-.35),(1.15,6.3,-.4)],.063,SYSTEM_MATS['water'],g)
pipe('DeaeratorCondensateIn',[(1.9,6.3,0),(1.9,6.3,.35),(1.65,6.3,.4)],.063,SYSTEM_MATS['condensate'],g)
pipe('DeaeratorSteamConnection',[(-.8,3.7,-.9),(-.8,3.7,-.65)],.07,SYSTEM_MATS['steam'],g)
pipe('DeaeratorDrain',[(1,3.02,.3),(1,2.9,.3)],.07,SYSTEM_MATS['water'],g)
box('DeaeratorDeck',(0,4.45,1.32),(6.40,.11,.90),DARK,g)
for x in [-3,-1.5,0,1.5,3]:rod('DeckPost',(x,4.5,1.76),(x,5.55,1.76),.024,BRIGHT,g)
for y in [5.02,5.55]:rod('DeckGuard',(-3,y,1.76),(3,y,1.76),.023,BRIGHT,g)
for x in [-3.1,-2.7]:rod('DeaeratorLadder',(x,.1,1.75),(x,5.3,1.75),.029,BRIGHT,g)
for i in range(19):rod('DeaeratorRung',(-3.1,.30+i*.26,1.75),(-2.7,.30+i*.26,1.75),.018,BRIGHT,g)

# Parallel feed pumps (no assertion that one is actually running or standby).
g=groups['FeedwaterPumps'];skid(g,3.4,2.8)
for z in [-.85,.85]:
    pump(g,(0,0,z))
    pipe('PumpSuctionBranch',[(-1.7,.6,0),(-1.3,.6,z),(-.73,.51,z)],.073,SYSTEM_MATS['water'],g)
    pipe('PumpDeliveryBranch',[(-.45,.77,z),(-.45,1.1,z),(1.2,1.1,z),(1.7,.6,0)],.063,SYSTEM_MATS['water'],g)
    valve(g,(.6,1.1,z))
    gauge(g,(.85,1.5,z))

# Condensate tank with pump on its own end of the skid.
g=groups['CondensateReceiver'];skid(g,7,2.2)
tank('CondensateTank',(-.6,1.23,0),.70,4.25,STEEL,g,True)
for x in [-1.7,.6]:box('CondensateSaddle',(x,.43,0),(.30,.50,1.30),DARK,g)
pump(g,(2.4,0,0),GREEN)
pipe('ReturnPumpSuction',[(.6,.7,0),(1.2,.51,0),(1.67,.51,0)],.072,SYSTEM_MATS['condensate'],g)
pipe('ReturnPumpDischarge',[(1.95,.80,0),(1.95,1.2,0),(3.4,1.2,0),(3.4,.5,0)],.063,SYSTEM_MATS['condensate'],g)
pipe('CondensateTankIn',[(-1.4,1.9,0),(-1.4,1.7,0)],.063,SYSTEM_MATS['condensate'],g)
pipe('CondensateBreather',[(-.3,1.9,0),(-.3,2.7,0),(-.1,2.7,0)],.043,STEEL,g)

# Abstract industrial steam user: shell-and-tube heat exchangers and steam trap.
g=groups['ProcessConsumer'];skid(g,4.4,3.8)
for z in [-.75,.75]:
    tank('ProcessHeatExchanger',(.15,1.55,z),.47,3.0,STEEL,g,True)
    for x in [-.9,.9]:box('HeatExchangerSaddle',(x,.62,z),(.20,.90,.60),DARK,g)
    for x in [-1.37,1.67]:flange('ExchangerTubeSheet',(x,1.55,z),.53,BRIGHT,g,(1,0,0),12)
    pipe('SteamUserBranch',[(-1.8,2.6,0),(-1.1,2.6,z),(-.8,2.02,z)],.08,SYSTEM_MATS['steam'],g)
    pipe('UserCondensateBranch',[(1,1.10,z),(1,.65,z),(0,.65,z),(0,.65,1)],.058,SYSTEM_MATS['condensate'],g)
valve(g,(-1.3,2.6,0),color=VALVE)
pipe('UserTrapInlet',[(0,.65,1),(-.51,.65,1)],.058,SYSTEM_MATS['condensate'],g)
cylinder('SteamTrapBody',(-.65,.65,1),.16,.28,PAINT,g,(1,0,0))
pipe('UserTrapOutlet',[(-.79,.65,1),(-1.4,.65,1),(-1.8,.7,1)],.058,SYSTEM_MATS['condensate'],g)
box('ProcessInterfaceCabinet',(2.0,1.2,-1.2),(.50,1.8,.70),PAINT,g)

# Continuous blowdown flash separator and separate cooling/collection vessel.
g=groups['BlowdownFlash'];skid(g,2.3,2.3)
tank('FlashSeparator',(0,1.85,0),.68,2.75,STEEL,g)
for z in [-.48,.48]:
    for x in [-.48,.48]:box('FlashSeparatorLeg',(x,.42,z),(.09,.75,.09),DARK,g)
pipe('FlashInlet',[(-.85,1.5,0),(-.58,1.5,0)],.068,SYSTEM_MATS['blowdown'],g)
pipe('FlashDrain',[(0,.55,0),(0,.3,.8)],.068,SYSTEM_MATS['blowdown'],g)
pipe('FlashVent',[(0,3.2,0),(0,3.5,0)],.10,STEEL,g)
g=groups['BlowdownCooler'];skid(g,3.4,2.0)
tank('BlowdownReceiver',(0,1,0),.76,2.8,STEEL,g,True)
for x in [-.85,.85]:box('CoolerSaddle',(x,.27,0),(.24,.48,1.25),DARK,g)
pipe('BottomBlowdownIn',[(-1.4,1.4,0),(-1.12,1.4,0)],.07,SYSTEM_MATS['blowdown'],g)
pipe('BlowdownOutlet',[(1.10,.4,0),(1.4,.4,0)],.07,SYSTEM_MATS['blowdown'],g)
pipe('QuenchWaterIn',[(0,1.8,-.7),(0,1.65,-.4)],.04,SYSTEM_MATS['water'],g)
pipe('CoolerVent',[(.5,1.76,0),(.5,2.6,0),(.7,2.6,0)],.07,STEEL,g)

# Shared chimney is separated from clean steam and deaerator vent systems.
g=groups['Chimney']
box('ChimneyConcreteBase',(0,.2,0),(2.6,.4,2.6),CONCRETE,g,.045)
cylinder('ChimneyStack',(0,7.65,0),.56,14.7,STEEL,g,n=48)
for y in [.45,3.8,7.5,11.2,14.8]:ring('StackSectionJoint',(0,y,0),.575,.026,DARK,g)
for y in [11.5,13.5]:cylinder('StackVisibilityBand',(0,y,0),.564,.95,WHITE,g,n=48)
cylinder('ChimneyOpenTop',(0,15.01,0),.515,.01,DARK,g,n=48)
ring('ChimneyTopLip',(0,15,0),.555,.034,STEEL,g)
pipe('ChimneyBaseDuct',[(.8,1.2,0),(.5,1.2,0)],.33,DARK,g)
for z in [-.20,.20]:rod('StackLadderSide',(.70,.4,z),(.70,14.6,z),.025,BRIGHT,g)
for i in range(48):rod('StackLadderRung',(.70,.5+i*.29,-.20),(.70,.5+i*.29,.20),.014,BRIGHT,g)

# Per-boiler economizer: separate water and flue connectors on one exchanger.
g=groups['Economizer'];skid(g,2.0,2.2)
box('EconomizerInsulatedCasing',(0,2.4,0),(1.6,3.55,1.65),STEEL,g,.04)
for y in [.7,1.8,2.9,4.15]:box('EconomizerFrame',(0,y,0),(1.70,.08,1.74),PAINT,g)
for x in [-.72,.72]:
    for z in [-.73,.73]:box('EconomizerLeg',(x,.45,z),(.09,.8,.09),DARK,g)
box('EconomizerAccessDoor',(-.84,2.15,0),(.055,1.2,1.15),PAINT,g)
pipe('EconomizerFlueIn',[(-.85,4,0),(-.5,4,0)],.30,DARK,g)
pipe('EconomizerFlueOut',[(.55,1,0),(.85,1,0)],.30,DARK,g)
for y in [.55,4.4]:
    pipe('EconomizerWaterPort',[(0,y,-.95),(0,y,-.70)],.055,SYSTEM_MATS['water'],g)
    flange('EconomizerWaterFlange',(0,y,-.95),.12,BRIGHT,g,(0,0,1),6)
pipe('EconomizerWaterHeader',[(0,.55,-.7),(.55,.55,-.7),(.55,4.4,-.7),(0,4.4,-.7)],.055,SYSTEM_MATS['water'],g)

for name in ['ForcedFan','InducedFan']:
    g=groups[name];skid(g,2.15,1.9)
    cylinder('CentrifugalFanVolute',(0,.90,0),.63,.70,PAINT,g,(0,0,1),40)
    ring('FanCasingRim',(0,.90,.36),.60,.035,BRIGHT,g,(0,0,1))
    box('FanOutlet',(.44,.58,0),(.52,.52,.60),PAINT,g,.02)
    cylinder('FanDriveMotor',(0,.63,.83),.26,.65,BLUE,g,(0,0,1),32)
    for z in [.57,.71,.85,1.0]:ring('FanMotorRib',(0,.63,z),.27,.012,BLUE,g,(0,0,1))
    box('FanMotorFoot',(0,.22,.78),(.60,.19,.90),DARK,g)
    for y in [.55,.68,.81,.94,1.07,1.20]:rod('FanIntakeGuard',(-.38,y,-.37),(.38,y,-.37),.01,BRIGHT,g)
    for port_name,port in spec['assets'][name]['ports'].items():
        p=port['position']
        if name=='ForcedFan' and port_name=='in':pipe('AirIntake',[(0,.9,-.35),p],.24,STEEL,g)
        elif port_name=='in':pipe('FanInlet',[p,(-.25,.9,0)],.25,DARK,g)
        else:pipe('FanDischarge',[(.44,.58,0),p],.25,DARK,g)

# Mark every published connector as an empty so geometry/graph checks are explicit.
for name,g in groups.items():
    for port_name,port in spec['assets'][name]['ports'].items():
        marker=empty('Port_'+name+'_'+port_name,g)
        marker.location=xyz(port['position'])
        marker['system']=port['system']
        marker['portId']=port_name
        # Consistent small flange at the exact connector endpoint.
        if port_name not in ['vent','out'] or name not in ['Chimney','BlowdownFlash']:
            directions={
                'Deaerator':{'waterIn':(0,0,1),'condensateIn':(0,0,1),'steamIn':(0,0,1),'out':(0,1,0),'vent':(0,1,0)},
                'CondensateReceiver':{'in':(0,1,0),'out':(0,1,0)},
                'BlowdownFlash':{'out':(0,0,1)},
                'BlowdownCooler':{'cold':(0,-.15,.3)},
                'Economizer':{'waterIn':(0,0,1),'waterOut':(0,0,1)},
                'ForcedFan':{'in':(0,0,1)},
            }
            axis=directions.get(name,{}).get(port_name,(1,0,0))
            radius=.37 if port['system']=='flue' else .20 if port['system']=='air' else .11
            flange('PortFlange_'+port_name,port['position'],radius,BRIGHT,g,axis,6)

# A compact equipment library retains semantic roots and ports (not layout poses).
bpy.context.view_layer.update()
export=empty('ExportPlantEquipment')
for name,g in groups.items():
    compact=bake_group(g,'Export_'+name,export)
    compact['assetGroup']=name
    compact['system']=g['system']
    compact.name=name+'_ExportTemporary'
    for port_name,port in spec['assets'][name]['ports'].items():
        marker=empty('Port_'+name+'_'+port_name,compact)
        marker.location=xyz(port['position'])
        marker['system']=port['system'];marker['portId']=port_name
# Avoid Blender name suffixes changing the exported semantic group contract.
for name,g in groups.items():g.name='SOURCE_'+name
library.name='SOURCE_PlantEquipment'
export.name='PlantEquipment'
for ob in export.children:ob.name=ob['assetGroup']
export_glb(export,WEB/'plant-equipment.glb')
for ob in [*export.children_recursive,export]:bpy.data.objects.remove(ob,do_unlink=True)
library.name='PlantEquipmentTemplates'
for name,g in groups.items():g.name=name

# Assemble the same eight-boiler graph used by the web renderer into a native file.
snapshot=OUT/'layout-8.json'
if not snapshot.exists():raise RuntimeError('Generate assets/plant/layout-8.json from buildPlantLayout(8) first')
layout=json.loads(snapshot.read_text(encoding='utf-8-sig'))
plant=empty('BoilerHouse')
plant['scope']='Eight-boiler reference process layout; original geometry, not a plant installation plan.'
plant['layout_source']='assets/plant/layout-8.json / frontend/src/plant-layout.ts'
for node in layout['boilers']:
    instance=clone_group(boiler,node['id'],plant,node['position'])
    instance['kind']='boiler';instance['slotIndex']=node['slotIndex']
for node in layout['equipment']:
    instance=clone_group(groups[node['assetGroup']],node['id'],plant,node['position'])
    instance['kind']='equipment';instance['assetGroup']=node['assetGroup']
networks={name:empty('Network_'+name,plant) for name in SYSTEM_MATS}
for edge in layout['pipes']:
    ob=pipe(edge['id'],edge['points'],edge['radius'],SYSTEM_MATS[edge['system']],networks[edge['system']],max(.14,edge['radius']*2))
    if ob:
        ob['from']=json.dumps(edge['from']);ob['to']=json.dumps(edge['to'])
        ob['medium']=edge['system'];ob['measurement_scope']=edge['measurementScope']

# Foundations, open steel building and shared service pipe supports.
building=empty('BuildingStructure',plant)
lo,hi=layout['building']['min'],layout['building']['max']
sx,sz=hi[0]-lo[0],hi[2]-lo[2]
cx,cz=(hi[0]+lo[0])/2,(hi[2]+lo[2])/2
box('FactorySlab',(cx,-.22,cz),(sx,.35,sz),CONCRETE,building,.03)
for x in range(-6,int(hi[0])+1,9):
    for z in [-3.7,32.2]:
        box('BuildingColumn',(x,4.45,z),(.22,8.9,.22),PAINT,building)
        box('ColumnBase',(x,.05,z),(.66,.16,.66),DARK,building)
    rod('RoofCrossMember',(x,8.9,-3.7),(x,8.9,32.2),.105,PAINT,building)
for z in [-3.7,32.2]:rod('RoofSideMember',(-8,8.9,z),(hi[0]-1,8.9,z),.13,PAINT,building)
for x in range(-7,int(hi[0]),9):
    box('PipeRackColumn',(x,3.6,-6.1),(.14,7.2,.14),DARK,building)
    rod('PipeRackCrossbar',(x,6.9,-10.3),(x,6.9,-4.1),.07,DARK,building)
for node in layout['equipment']:
    if node['id'] in [n['id'] for n in spec['equipment']]:
        x,_,z=node['position']
        box('EquipmentFoundation_'+node['id'],(x,-.025,z),(4.5,.15,3.5),CONCRETE,building,.02)

# Preserve templates in a hidden, reusable collection and placed objects editable.
templates=bpy.data.collections.new('Asset templates (hidden)')
bpy.context.scene.collection.children.link(templates)
for ob in [library,*library.children_recursive,boiler,*boiler.children_recursive]:
    for col in list(ob.users_collection):col.objects.unlink(ob)
    templates.objects.link(ob)
templates.hide_render=True
templates.hide_viewport=True

studio=empty('PreviewStudio')
floor=material('StudioGround',(.045,.063,.08),0,.85)
box('StudioGround',(0,-.51,0),(1000,.1,1000),floor,studio,0)
scene=bpy.context.scene
scene.render.engine='CYCLES'
scene.cycles.samples=24
scene.cycles.use_denoising=True
scene.render.resolution_x,scene.render.resolution_y=1800,1250
scene.render.resolution_percentage=100
scene.render.image_settings.file_format='PNG'
scene.world.use_nodes=True
scene.world.node_tree.nodes['Background'].inputs[0].default_value=(.17,.22,.28,1)
scene.world.node_tree.nodes['Background'].inputs[1].default_value=.55
scene.view_settings.view_transform='AgX'
for name,p,power,color,size in [
    ('Key',(-28,35,38),60000,(.84,.91,1),25),
    ('Rim',(30,32,-5),70000,(1,.89,.73),22),
    ('Fill',(-25,20,-22),40000,(.76,.86,1),20)]:
    data=bpy.data.lights.new(name,'AREA')
    data.energy,data.color,data.shape,data.size=power,color,'DISK',size
    ob=bpy.data.objects.new(name,data);bpy.context.collection.objects.link(ob)
    ob.location=xyz(p);ob.parent=studio
    ob.rotation_euler=(xyz((cx,2,cz))-ob.location).to_track_quat('-Z','Y').to_euler()
camera=bpy.data.objects.new('PlantPreviewCamera',bpy.data.cameras.new('PlantPreviewCamera'))
bpy.context.collection.objects.link(camera)
camera.parent=studio
camera.location=xyz((-53,43,68))
target=xyz((cx,2.4,cz))
camera.rotation_euler=(target-camera.location).to_track_quat('-Z','Y').to_euler()
camera.data.type='ORTHO';camera.data.ortho_scale=max(sx,sz)*1.35
scene.camera=camera
bpy.ops.object.select_all(action='DESELECT')
plant.select_set(True);bpy.context.view_layer.objects.active=plant
for screen in bpy.data.screens:
    for area in screen.areas:
        if area.type=='VIEW_3D':
            area.spaces.active.region_3d.view_perspective='CAMERA'
            area.spaces.active.clip_end=1000
bpy.context.preferences.filepaths.save_version=0
scene.render.filepath=str(PREVIEW/'boiler-house.png')
bpy.ops.wm.save_as_mainfile(filepath=str(OUT/'boiler-house.blend'))
bpy.ops.render.render(write_still=True)
for ob in building.children_recursive:
    if 'Roof' in ob.name or 'BuildingColumn' in ob.name:ob.hide_render=True
scene.render.filepath=str(PREVIEW/'process-layout.png')
bpy.ops.render.render(write_still=True)

def file_info(path):
    raw=path.read_bytes()
    result={'path':path.relative_to(ROOT).as_posix(),'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
    if path.suffix=='.glb':
        length=struct.unpack_from('<I',raw,12)[0];gltf=json.loads(raw[20:20+length])
        result.update({'meshes':len(gltf['meshes']),'triangles':sum(gltf['accessors'][p['indices']]['count']//3 for m in gltf['meshes'] for p in m['primitives']),
                       'nodes':[n.get('name') for n in gltf['nodes']], 'external_images':len(gltf.get('images',[]))})
    return result
manifest={'created_on':'2026-10-08','authoring':'Original Blender geometry; contextual boiler LOD from our own DKVr source.',
    'units':'metres','web_axes':'+Y up, boiler front -X','scope':'Reference process scene, not site layout or control model.',
    'assets':[file_info(WEB/'boiler-context.glb'),file_info(WEB/'plant-equipment.glb'),file_info(OUT/'boiler-house.blend')],
    'layout':file_info(snapshot),'equipment_spec':file_info(WEB/'plant-equipment-layout.json'),
    'native_default_boilers':len(layout['boilers']),'native_equipment':len(layout['equipment']),'native_pipes':len(layout['pipes']),
    'equipment_groups':list(spec['assets']),'coordinate_contract':'All template origins zero; ports are local Y-up m; layout ports are world Y-up m.',
    'limits':['No factory survey or installation clearances certified','Equipment forms are authored approximations, not exact pump/fan selections','Gas pressure, water flow, auxiliaries and valve states remain unmeasured','Process arrows describe connections, not measured fluid motion','Detailed boiler disassembly uses the separate 122164-triangle asset']}
(OUT/'asset-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('PLANT_BUILD='+json.dumps({k:v for k,v in manifest.items() if k!='assets'}),flush=True)
