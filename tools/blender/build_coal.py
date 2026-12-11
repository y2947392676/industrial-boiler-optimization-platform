"""Zhejiang coal-fired boiler island (zhejiang_boiler_2025 and its replay), built headless from primitives.

  E:\\Blender\\blender.exe -b --factory-startup -P tools/blender/build_coal.py -- [--no-bake] [--render]

What the data says: one coal-fired boiler, main steam about 535 degC and about 9.3 (unit not stated; MPa reading is
consistent with a high-temperature high-pressure unit), steam flow about 60 (t/h assumed), drum pressure, primary and
secondary air flow, flue-gas O2 left/right at the economizer inlet, desuperheater valve and spray-water flow.
Assumption (stated in the web view): a 75 t/h-class high-temperature high-pressure circulating fluidized bed (CFB)
boiler as commonly built for Chinese chemical plants — furnace, two cyclones, back pass, top drum, coal bunkers and
conveyor gallery, primary/secondary air fans, electrostatic precipitator, induced-draft fans, wet FGD absorber and
chimney. Dimensions are typical proportions, not the plant's drawings; the site layout is a reference arrangement.
"""
import os, sys, math
sys.path.insert(0, os.path.dirname(__file__))
import plantkit as K
from plantkit import M, box, cyl, sphere, pipe, frustum, empty

root = empty('PlantScene')
site = empty('site', root, plant_unit='site', plant_kind='structure')
gnd = K.ground('site__Ground', -70, 60, -75, 35, site)
# Roads and kerbs.
box('site__RoadFront', (-5, 0.01, 20), (130, 0.02, 7), M['asphalt'], site)
box('site__RoadSide', (26, 0.01, -20), (7, 0.02, 110), M['asphalt'], site)
for k, x in enumerate(range(-65, 60, 8)):
    box(f'site__RoadLine{k}', (x, 0.025, 20), (4, 0.01, 0.15), M['line'], site)

unit = 'boiler-0'
B = empty(unit, root, plant_unit=unit, plant_kind='boiler')
part = lambda n: empty(f'{unit}__{n}', B, plant_unit=unit, plant_part=n)

# ------------------------------------------------------------------ main steel structure (boiler house frame)
frame = empty('boiler-structure', root, plant_unit='boiler-structure', plant_kind='structure', plant_group='Structure')
XS, ZS, TOP = (-10.5, -5.6, 5.6, 10.5), (1.6, -9.0, -20.0), 40.0
for i, x in enumerate(XS):
    for j, z in enumerate(ZS):
        K.column(f'frame_c{i}{j}', (x, 0, z), TOP, frame, size=0.6)
LEVELS = (7.0, 14.0, 21.0, 28.0, 35.0, TOP)
for L in LEVELS:
    for j, z in enumerate(ZS):
        K.beam(f'frame_bx{L}_{j}', (XS[0], L, z), (XS[-1], L, z), frame, depth=0.6)
    for i, x in enumerate((XS[0], XS[-1])):
        K.beam(f'frame_bz{L}_{i}', (x, L, ZS[0]), (x, L, ZS[-1]), frame, depth=0.6)
for i, x in enumerate((XS[0], XS[-1])):                       # side bracing (X) in two bays
    for j in range(2):
        for k in range(5):
            y0, y1 = LEVELS[k] if k else 0.0, LEVELS[k + 1] if k + 1 < len(LEVELS) else TOP
            y0 = 0.0 if k == 0 else LEVELS[k - 1]
            y1 = LEVELS[k]
            K.brace(f'frame_x{i}{j}{k}a', (x, y0, ZS[j]), (x, y1, ZS[j + 1]), frame)
            K.brace(f'frame_x{i}{j}{k}b', (x, y1, ZS[j]), (x, y0, ZS[j + 1]), frame)
box('frame_roof', (0, TOP + 1.2, (ZS[0] + ZS[-1]) / 2), (XS[-1] - XS[0] + 1.2, 0.25, ZS[0] - ZS[-1] + 1.2), M['roof'], frame)
for k, z in enumerate((ZS[0] + 0.4, ZS[-1] - 0.4)):          # roof fascia
    box(f'frame_fascia{k}', (0, TOP + 0.6, z), (XS[-1] - XS[0] + 1.2, 1.2, 0.15), M['clad_blue'], frame)
for k, x in enumerate((XS[0] - 0.4, XS[-1] + 0.4)):
    box(f'frame_fascia_side{k}', (x, TOP + 0.6, (ZS[0] + ZS[-1]) / 2), (0.15, 1.2, ZS[0] - ZS[-1] + 1.2), M['clad_blue'], frame)

# ------------------------------------------------------------------ furnace, windbox, peep holes
FX, FZ0, FZ1, FY0, FY1 = 4.0, -1.0, -7.0, 6.0, 34.0
fur = part('Furnace')
box(f'{unit}__Furnace__walls', (0, (FY0 + FY1) / 2, (FZ0 + FZ1) / 2), (2 * FX, FY1 - FY0, FZ0 - FZ1), M['clad'], fur)
K.seams(f'{unit}__Furnace__front', -FX, FX, FY0, FY1, FZ0 + 0.02, fur, every=1.0)
K.seams(f'{unit}__Furnace__left', FZ1, FZ0, FY0, FY1, -FX - 0.02, fur, every=1.0, axis='z')
K.seams(f'{unit}__Furnace__right', FZ1, FZ0, FY0, FY1, FX + 0.02, fur, every=1.0, axis='z')
for k, y in enumerate(range(9, 34, 5)):                       # buckstays (horizontal stiffeners)
    box(f'{unit}__Furnace__buckstay{k}', (0, y, FZ0 + 0.12), (2 * FX + 0.5, 0.35, 0.2), M['steel_dark'], fur)
    box(f'{unit}__Furnace__buckstayR{k}', (FX + 0.12, y, (FZ0 + FZ1) / 2), (0.2, 0.35, FZ0 - FZ1 + 0.5), M['steel_dark'], fur)
    box(f'{unit}__Furnace__buckstayL{k}', (-FX - 0.12, y, (FZ0 + FZ1) / 2), (0.2, 0.35, FZ0 - FZ1 + 0.5), M['steel_dark'], fur)
wb = part('Windbox')
frustum(f'{unit}__Windbox__hopper', (0, FY0, (FZ0 + FZ1) / 2), (2 * FX, FZ0 - FZ1), (0, 3.6, (FZ0 + FZ1) / 2), (2 * FX - 1.6, FZ0 - FZ1 - 1.2), M['clad'], wb)
box(f'{unit}__Windbox__plenum', (0, 2.6, (FZ0 + FZ1) / 2), (2 * FX - 1.6, 2.0, FZ0 - FZ1 - 1.2), M['clad_blue'], wb)
for k, x in enumerate((-2.0, 2.0)):                           # bottom ash coolers / drains
    cyl(f'{unit}__Windbox__ashdrain{k}', (x, 1.6, -4.0), (x, 0.4, -4.0), 0.3, M['steel_dark'], wb, seg=12)
peep = part('Peep')
for k, (x, y) in enumerate([(-2.4, 9.5), (0, 9.5), (2.4, 9.5), (-1.2, 15), (1.2, 15)]):
    cyl(f'{unit}__Peep__port{k}', (x, y, FZ0 + 0.02), (x, y, FZ0 + 0.16), 0.13, M['peep'], peep, seg=16)
    cyl(f'{unit}__Peep__ring{k}', (x, y, FZ0 + 0.02), (x, y, FZ0 + 0.12), 0.2, M['iron'], peep, seg=16)

# ------------------------------------------------------------------ cyclones and loop seals, back pass
cyc = part('Cyclone')
for k, x in enumerate((-2.7, 2.7)):
    cz = -10.2
    cyl(f'{unit}__Cyclone__barrel{k}', (x, 22, cz), (x, 31.5, cz), 1.9, M['clad'], cyc, seg=32)
    cyl(f'{unit}__Cyclone__cone{k}', (x, 15, cz), (x, 22, cz), 0.55, M['clad'], cyc, seg=32, r2=1.9)
    cyl(f'{unit}__Cyclone__roof{k}', (x, 31.5, cz), (x, 32.0, cz), 2.0, M['steel_dark'], cyc, seg=32)
    box(f'{unit}__Cyclone__inlet{k}', (x, 29.5, (FZ1 + cz + 1.9) / 2 - 0.4), (2.2, 3.2, abs(FZ1 - cz) - 1.0), M['clad'], cyc)
    cyl(f'{unit}__Cyclone__standpipe{k}', (x, 15, cz), (x, 10.5, cz), 0.5, M['clad'], cyc, seg=20)
    box(f'{unit}__Cyclone__loopseal{k}', (x, 9.6, cz + 1.2), (1.4, 1.8, 3.4), M['clad_blue'], cyc)
    cyl(f'{unit}__Cyclone__vortex{k}', (x, 32.0, cz), (x, 33.5, cz), 1.0, M['clad'], cyc, seg=24)
    pipe(f'{unit}__Cyclone__toBackpass{k}', [(x, 33.5, cz), (x, 33.5, -13.0)], 0.9, M['clad'], cyc, system='flue', boiler=0, bend=0.6, res=2)
bp = part('BackPass')
box(f'{unit}__BackPass__casing', (0, 19.5, -15.5), (7.4, 28, 5.2), M['clad'], bp)
K.seams(f'{unit}__BackPass__right', -18.1, -12.9, 5.5, 33.5, 3.72, bp, every=1.0, axis='z')
for k, y in enumerate(range(9, 33, 6)):
    box(f'{unit}__BackPass__stay{k}', (0, y, -12.85), (7.8, 0.3, 0.2), M['steel_dark'], bp)
frustum(f'{unit}__BackPass__hopper', (0, 5.5, -15.5), (7.4, 5.2), (0, 3.2, -15.5), (2.0, 1.6), M['clad'], bp)

# ------------------------------------------------------------------ drum, downcomers, risers, safety valves
drum = part('UpperDrum')
cyl(f'{unit}__UpperDrum__shell', (-5.2, 37.0, -2.2), (5.2, 37.0, -2.2), 0.85, M['jacket'], drum, seg=32)
for s in (-1, 1):
    sphere(f'{unit}__UpperDrum__head{s}', (s * 5.2, 37.0, -2.2), 0.85, M['jacket'], drum, scale=(0.55, 1, 1))
for k, x in enumerate((-4.0, 4.0)):
    cyl(f'{unit}__UpperDrum__saddle{k}', (x, 35.0, -2.2), (x, 36.2, -2.2), 0.35, M['steel_dark'], drum, seg=8)
for k, x in enumerate((-3.0, 3.0)):                           # large downcomers outside the front wall
    pipe(f'{unit}__UpperDrum__downcomer{k}', [(x, 36.3, -1.6), (x, 35.2, -0.3), (x, 4.5, -0.3)], 0.32, M['jacket'], drum, system='water', boiler=0, bend=0.8)
for k, x in enumerate((-3.4, -2.0, -0.6, 0.6, 2.0, 3.4)):    # risers from the furnace roof
    pipe(f'{unit}__UpperDrum__riser{k}', [(x, FY1, -4.5), (x, 35.6, -4.5), (x, 36.6, -2.9)], 0.16, M['jacket'], drum, bend=0.5)
sv = part('SafetyValves')
for k, x in enumerate((-1.5, 0.0, 1.5)):
    cyl(f'{unit}__SafetyValves__body{k}', (x, 37.85, -2.2), (x, 38.6, -2.2), 0.14, M['red'], sv, seg=12)
    pipe(f'{unit}__SafetyValves__vent{k}', [(x, 38.6, -2.2), (x, 39.3, -2.2), (x, 39.3, -0.8), (x, 43.5, -0.8)], 0.12, M['galv'], sv, bend=0.3)
    cyl(f'{unit}__SafetyValves__silencer{k}', (x, 41.8, -0.8), (x, 43.2, -0.8), 0.32, M['galv'], sv, seg=16)

# ------------------------------------------------------------------ main steam, desuperheater, feedwater
st = part('SteamOutlet')
MS = [(3.0, 33.0, -15.5), (6.5, 33.0, -15.5), (8.2, 33.0, -15.5), (8.2, 33.0, -9.6), (8.2, 11.0, -9.6), (14.0, 11.0, -9.6), (52.0, 11.0, -9.6)]
pipe(f'{unit}__SteamOutlet__mainsteam', MS, 0.3, M['jacket'], st, system='steam', boiler=0, bend=1.2)
K.bands(f'{unit}__SteamOutlet__mainsteam_v', (8.2, 31.5, -9.6), (8.2, 12.5, -9.6), 0.3, M['red'], st, every=4.0)
K.bands(f'{unit}__SteamOutlet__mainsteam_h', (15.0, 11.0, -9.6), (50.0, 11.0, -9.6), 0.3, M['red'], st, every=5.0)
K.gate_valve(f'{unit}__SteamOutlet__stopvalve', (8.2, 20.0, -9.6), (0, 1, 0), 0.3, st)
box(f'{unit}__SteamOutlet__header', (0, 33.0, -15.5), (6.8, 0.8, 0.8), M['jacket'], st)
ds = part('Desuperheater')
cyl(f'{unit}__Desuperheater__body', (5.2, 33.0, -15.5), (7.4, 33.0, -15.5), 0.45, M['jacket'], ds, seg=24)
pipe(f'{unit}__Desuperheater__spray', [(6.3, 33.45, -15.5), (6.3, 34.4, -15.5), (6.3, 34.4, -19.6), (9.6, 34.4, -19.6), (9.6, 11.6, -19.6)], 0.07, M['green'], ds, bend=0.3)
K.gate_valve(f'{unit}__Desuperheater__valve', (6.3, 34.4, -17.5), (0, 0, 1), 0.08, ds, wheel=M['green'])
fw = part('FeedwaterInlet')
pipe(f'{unit}__FeedwaterInlet__line', [(52.0, 9.6, -11.0), (14.0, 9.6, -11.0), (4.6, 9.6, -11.0), (4.6, 9.6, -14.0), (3.7, 9.6, -14.0)], 0.18, M['jacket'], fw, system='water', boiler=0, bend=0.8)
K.bands(f'{unit}__FeedwaterInlet__line', (15.0, 9.6, -11.0), (50.0, 9.6, -11.0), 0.18, M['green'], fw, every=5.0)
pipe(f'{unit}__FeedwaterInlet__ecoOut', [(-3.7, 24.0, -13.0), (-4.6, 24.0, -13.0), (-4.6, 36.0, -13.0), (-4.6, 37.0, -3.0), (-4.4, 37.0, -2.4)], 0.16, M['jacket'], fw, system='water', boiler=0, bend=0.8)

# Pipe rack carrying main steam and feedwater to the turbine hall / steam header (off to the right).
rack = empty('pipe-rack', root, plant_unit='pipe-rack', plant_kind='structure', plant_group='PipeRack')
for k, x in enumerate(range(14, 54, 6)):
    for z in (-8.6, -12.0):
        K.column(f'rack_c{k}_{z}', (x, 0, z), 12.2, rack, size=0.35)
    K.beam(f'rack_b{k}a', (x, 9.0, -8.6), (x, 9.0, -12.0), rack, depth=0.35)
    K.beam(f'rack_b{k}b', (x, 12.2, -8.6), (x, 12.2, -12.0), rack, depth=0.35)
for z in (-8.6, -12.0):
    K.beam(f'rack_l{z}', (14, 12.2, z), (50, 12.2, z), rack, depth=0.35)

# ------------------------------------------------------------------ coal bunker bay and conveyor gallery
bay = empty('coal-bunker', root, plant_unit='coal-bunker', plant_kind='equipment', plant_group='CoalBunker', plant_boiler=unit)
for i, x in enumerate((-6.5, 6.5)):
    for j, z in enumerate((4.2, 11.8)):
        K.column(f'coal-bunker_c{i}{j}', (x, 0, z), 31.0, bay, size=0.5)
for L in (12.0, 20.0, 28.0, 31.0):
    for z in (4.2, 11.8):
        K.beam(f'coal-bunker_bx{L}{z}', (-6.5, L, z), (6.5, L, z), bay, depth=0.5)
    for x in (-6.5, 6.5):
        K.beam(f'coal-bunker_bz{L}{x}', (x, L, 4.2), (x, L, 11.8), bay, depth=0.5)
box('coal-bunker_tripper', (0, 29.5, 8.0), (13.6, 3.0, 7.6), M['belt'], bay)                 # tripper house (clad)
for k in range(5):
    box(f'coal-bunker_window{k}', (-5 + k * 2.5, 29.8, 11.85), (1.6, 0.8, 0.05), M['glass'], bay)
box('coal-bunker_roof', (0, 31.2, 8.0), (14.2, 0.3, 8.2), M['roof'], bay)
for k, x in enumerate((-3.0, 3.0)):
    box(f'coal-bunker_bin{k}', (x, 23.5, 8.0), (4.4, 9.0, 4.4), M['clad_light'], bay)
    frustum(f'coal-bunker_cone{k}', (x, 19.0, 8.0), (4.4, 4.4), (x, 15.2, 8.0), (0.9, 0.9), M['clad_light'], bay)
    box(f'coal-bunker_feeder{k}', (x, 13.6, 8.0), (1.4, 1.3, 3.2), M['fan'], bay)
    pipe(f'coal-bunker_chute{k}', [(x, 13.0, 6.6), (x, 10.5, 2.0), (x * 0.6, 8.6, FZ0 + 0.2)], 0.35, M['steel_dark'], bay, system='coal', boiler=0, bend=0.8)
platform_y = 20.0
K.platform('coal-bunker_deck', -6.5, 6.5, 4.2, 11.8, platform_y, bay, rails='sw', hole=(-5.4, 5.4, 5.6, 10.4))
conv = empty('conveyor', root, plant_unit='conveyor', plant_kind='equipment', plant_group='Conveyor', plant_boiler=unit)
a, b = (-56.0, 3.0, 8.0), (-6.5, 29.0, 8.0)
L = math.dist(a, b)
gal = box('conveyor__gallery', (0, 0, 0), (L, 3.0, 3.2), M['belt'], conv)
ang = math.atan2(b[1] - a[1], b[0] - a[0])
gal.data.transform(__import__('mathutils').Matrix.Rotation(ang, 4, 'Y').inverted())
gal.location = K.V((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, a[2])
for k in range(1, 6):                                          # trestles
    t = k / 6
    x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
    for s in (-1.2, 1.2):
        K.column(f'conveyor__trestle{k}{s}', (x, 0, a[2] + s), y - 1.5, conv, size=0.35)
    K.beam(f'conveyor__trestle_b{k}', (x, y - 1.5, a[2] - 1.4), (x, y - 1.5, a[2] + 1.4), conv, depth=0.35)
box('conveyor__transfer', (-58.5, 4.0, 8.0), (5.0, 8.0, 5.0), M['belt'], conv)
# Coal yard pile (shed roof over it)
cyl('conveyor__pile', (-62, 0, -6), (-62, 6.0, -6), 9.0, M['coal'], conv, seg=24, r2=1.0)
box('conveyor__shedroof', (-62, 14.0, -6), (26.0, 0.3, 22.0), M['roof'], conv)
for i, x in enumerate((-74, -50)):
    for j, z in enumerate((-16, 4)):
        K.column(f'conveyor__shedcol{i}{j}', (x + 0.5 if i == 0 else x - 0.5, 0, z), 14.0, conv, size=0.45)

# ------------------------------------------------------------------ fans and air ducts
pf = empty('primary-fan-0', root, plant_unit='primary-fan-0', plant_kind='equipment', plant_group='PrimaryAirFan', plant_boiler=unit)
rp = K.centrifugal_fan('primary-fan-0', (-11.5, 2.0, -15.0), 1.7, 1.3, pf, facing=(1, 0, 0), motor_side=-1)
pipe('primary-fan-0__duct', [(-11.5, 4.1, -14.0), (-11.5, 8.0, -14.0), (-3.9, 8.0, -14.0)], 0.75, M['clad_blue'], pf, system='air', boiler=0, bend=1.0, res=2)
pipe('primary-fan-0__hotduct', [(-3.9, 7.0, -17.0), (-6.0, 7.0, -17.0), (-6.0, 2.6, -17.0), (-6.0, 2.6, -4.0), (-3.2, 2.6, -4.0)], 0.7, M['clad'], pf, system='air', boiler=0, bend=1.0, res=2)
sf = empty('secondary-fan-0', root, plant_unit='secondary-fan-0', plant_kind='equipment', plant_group='SecondaryAirFan', plant_boiler=unit)
rs = K.centrifugal_fan('secondary-fan-0', (11.8, 2.0, -15.0), 1.5, 1.1, sf, facing=(-1, 0, 0), motor_side=1)
pipe('secondary-fan-0__duct', [(11.8, 3.9, -14.0), (11.8, 9.0, -14.0), (3.9, 9.0, -14.0)], 0.65, M['clad_blue'], sf, system='air', boiler=0, bend=1.0, res=2)
pipe('secondary-fan-0__hotduct', [(3.9, 11.5, -12.6), (7.2, 11.5, -12.6), (7.2, 11.5, 0.6), (-4.6, 11.5, 0.6)], 0.55, M['clad'], sf, system='air', boiler=0, bend=0.9, res=2)
for k, x in enumerate((-3, -1, 1, 3)):                        # secondary-air nozzles on the front wall
    pipe(f'secondary-fan-0__nozzle{k}', [(x, 11.5, 0.6), (x, 11.5, 0.0), (x, 10.6, FZ0 + 0.05)], 0.16, M['clad'], sf, bend=0.3)

# ------------------------------------------------------------------ flue path: precipitator, ID fans, FGD, chimney
esp = empty('precipitator', root, plant_unit='precipitator', plant_kind='equipment', plant_group='Precipitator', plant_boiler=unit)
pipe('precipitator__inletduct', [(0, 4.2, -18.2), (0, 4.2, -21.5), (0, 13.0, -24.0), (0, 13.0, -26.0)], 1.3, M['clad'], esp, system='flue', boiler=0, bend=1.6, res=2)
box('precipitator__body', (0, 14.0, -31.5), (13.0, 11.0, 11.0), M['clad_light'], esp)
K.seams('precipitator__front', -6.5, 6.5, 8.5, 19.5, -25.98, esp, every=1.3)
box('precipitator__roof', (0, 20.0, -31.5), (13.6, 1.0, 11.6), M['clad_blue'], esp)
for k in range(4):
    box(f'precipitator__rapper{k}', (-4.8 + k * 3.2, 21.0, -31.5), (0.8, 1.0, 9.0), M['steel_dark'], esp)
for i, x in enumerate((-3.25, 3.25)):
    for j, z in enumerate((-28.75, -34.25)):
        frustum(f'precipitator__hopper{i}{j}', (x, 8.5, z), (6.4, 5.4), (x, 4.5, z), (0.8, 0.8), M['clad_light'], esp)
for i, x in enumerate((-6.4, 0, 6.4)):
    for j, z in enumerate((-26.2, -36.8)):
        K.column(f'precipitator__col{i}{j}', (x, 0, z), 8.6, esp, size=0.5)
K.platform('precipitator__deck', -7.2, 7.2, -37.6, -25.4, 20.5, esp, rails='nsew')
frustum('precipitator__outlet', (0, 14.0, -37.0), (6.0, 6.0), (0, 14.0, -39.0), (2.6, 2.6), M['clad'], esp)
for k, x in enumerate((-3.6, 3.6)):
    idf = empty(f'induced-fan-{k}', root, plant_unit=f'induced-fan-{k}', plant_kind='equipment', plant_group='InducedFan', plant_boiler=unit)
    pipe(f'induced-fan-{k}__suction', [(0, 14.0, -39.0), (0, 14.0, -40.5), (x, 3.0, -42.5), (x, 3.0, -44.0)], 1.0, M['clad'], idf, system='flue', boiler=0, bend=1.4, res=2)
    K.centrifugal_fan(f'induced-fan-{k}', (x, 2.4, -45.8), 1.9, 1.5, idf, facing=(0, 0, -1), motor_side=1 if k else -1)
    pipe(f'induced-fan-{k}__discharge', [(x + (1.0 if x > 0 else -1.0), 4.6, -45.8), (x + (1.0 if x > 0 else -1.0), 6.0, -45.8), (14.0, 6.0, -45.8)], 0.95, M['clad'], idf, system='flue', boiler=0, bend=1.2, res=2)
fgd = empty('fgd', root, plant_unit='fgd', plant_kind='equipment', plant_group='FGD', plant_boiler=unit)
cyl('fgd__absorber', (17.5, 0, -46.0), (17.5, 30.0, -46.0), 4.2, M['clad_light'], fgd, seg=40)
cyl('fgd__top', (17.5, 30.0, -46.0), (17.5, 32.0, -46.0), 4.2, M['clad_light'], fgd, seg=40, r2=1.4)
for k, y in enumerate((9.0, 14.0, 19.0)):
    pipe(f'fgd__spray{k}', [(23.5, 0.6, -46.0 + k), (23.5, y, -46.0 + k), (21.6, y, -46.0 + k)], 0.22, M['green'], fgd, bend=0.4)
for k, y in enumerate((10.0, 20.0, 29.0)):
    K.platform(f'fgd__ring{k}', 13.0, 22.0, -50.5, -41.5, y, fgd, rails='', hole=(13.4, 21.6, -49.9, -42.1))
pipe('fgd__outlet', [(17.5, 32.0, -46.0), (17.5, 34.0, -46.0), (17.5, 34.0, -58.0), (4.0, 34.0, -58.0)], 1.4, M['clad'], fgd, system='flue', boiler=0, bend=2.0, res=2)
pump = empty('fgd-pumps', root, plant_unit='fgd-pumps', plant_kind='equipment', plant_group='FGD', plant_boiler=unit)
for k in range(3):
    cyl(f'fgd-pumps__motor{k}', (23.5 + k * 1.6, 0.5, -40.0), (23.5 + k * 1.6, 0.5, -38.6), 0.45, M['motor'], pump, seg=16)
    cyl(f'fgd-pumps__casing{k}', (23.5 + k * 1.6, 0.6, -41.0), (23.5 + k * 1.6, 0.6, -40.0), 0.6, M['pump'], pump, seg=20)
chim = empty('chimney', root, plant_unit='chimney', plant_kind='equipment', plant_group='Chimney', plant_boiler=unit)
H = 90.0
cyl('chimney__shaft', (0, 0, -58.0), (0, H, -58.0), 4.6, M['chimney'], chim, seg=40, r2=2.8)
for k, y in enumerate((H - 9, H - 6, H - 3)):
    r_at = lambda yy: 4.6 + (2.8 - 4.6) * yy / H
    cyl(f'chimney__band{k}', (0, y, -58.0), (0, y + 3.0, -58.0), r_at(y) + 0.03, M['band_redw'] if k % 2 == 0 else M['band_white'], chim, seg=40, r2=r_at(y + 3) + 0.03)
cyl('chimney__cap', (0, H, -58.0), (0, H + 0.6, -58.0), 3.0, M['steel_dark'], chim, seg=40)
for k, y in enumerate((30.0, 60.0, H - 1)):
    r = 4.6 + (2.8 - 4.6) * y / H
    cyl(f'chimney__gallery{k}', (0, y, -58.0), (0, y + 0.15, -58.0), r + 1.0, M['grating'], chim, seg=40)
    cyl(f'chimney__galleryrail{k}', (0, y + 1.0, -58.0), (0, y + 1.06, -58.0), r + 1.0, M['yellow'], chim, seg=40)
cyl('chimney__ladder', (r_ladder := 4.7, 0, -58.0), (2.9, H, -58.0), 0.06, M['galv'], chim, seg=6)
empty('chimney__Anchor_Plume', chim, at=(0, H + 1.5, -58.0))
silo = empty('ash-silo', root, plant_unit='ash-silo', plant_kind='equipment', plant_group='AshSilo', plant_boiler=unit)
cyl('ash-silo__body', (-16.0, 8.0, -32.0), (-16.0, 24.0, -32.0), 3.6, M['clad_light'], silo, seg=32)
cyl('ash-silo__cone', (-16.0, 5.0, -32.0), (-16.0, 8.0, -32.0), 0.7, M['clad_light'], silo, seg=32, r2=3.6)
cyl('ash-silo__skirt', (-16.0, 0.0, -32.0), (-16.0, 5.0, -32.0), 3.4, M['concrete'], silo, seg=32)
cyl('ash-silo__filter', (-16.0, 24.0, -32.0), (-16.0, 26.0, -32.0), 1.0, M['steel_dark'], silo, seg=16)
pipe('ash-silo__convey', [(-3.25, 4.5, -31.5), (-3.25, 2.0, -31.5), (-12.4, 2.0, -31.5), (-12.4, 24.5, -31.5), (-14.6, 24.5, -32.0)], 0.12, M['galv'], silo, bend=0.6)
ctl = empty('control-building', root, plant_unit='control-building', plant_kind='structure', plant_group='ControlBuilding')
box('control-building__body', (40.0, 5.0, -32.0), (18.0, 10.0, 12.0), M['clad_light'], ctl)
box('control-building__roof', (40.0, 10.15, -32.0), (18.4, 0.3, 12.4), M['roof'], ctl)
for row, y in enumerate((3.0, 7.0)):
    box(f'control-building__windows{row}', (40.0, y, -25.97), (15.0, 1.4, 0.05), M['glass'], ctl)

# ------------------------------------------------------------------ platforms and stair tower around the boiler
for L in (7.0, 14.0, 21.0, 28.0, 35.0):
    K.platform(f'boiler-structure__ring{L}', -5.6, 5.6, -8.4, 1.4, L, frame, rails='sew', hole=(-FX - 0.15, FX + 0.15, FZ1 - 0.15, FZ0 + 0.15))
    K.platform(f'boiler-structure__bp{L}', -4.9, 4.9, -19.2, -11.8, L, frame, rails='new', hole=(-3.85, 3.85, -18.25, -12.75))
st_ = empty('stair-tower', root, plant_unit='stair-tower', plant_kind='structure', plant_group='Stairs')
for k, (y0, y1) in enumerate([(0, 7), (7, 14), (14, 21), (21, 28), (28, 35)]):
    d = 1 if k % 2 == 0 else -1
    K.stairs(f'stair-tower__flight{k}', 11.2 if d > 0 else 11.2 + (y1 - y0) / math.tan(math.radians(42)), -4.8 if d > 0 else -3.4,
             y0, y1, st_, run_axis='x', width=1.1, direction=d)
    K.platform(f'stair-tower__landing{k}', 10.5, 19.6, -5.6, -2.6, y1, st_, rails='nse')

# Anchors for labels, measurement tags and the tour.
empty(f'{unit}__Anchor_Label', B, at=(0, 36.5, 1.8))
K.ANCHORS['boilers'].append({'unit': unit, 'centre': [0, 20, -6], 'anchors': {
    'UpperDrum': [0, 37, -2.2], 'SteamOutlet': [8.2, 20, -9.6], 'Desuperheater': [6.3, 33, -15.5], 'Furnace': [0, 12, -1],
    'BackPass': [0, 20, -12.9], 'FeedwaterInlet': [14, 9.6, -11], 'Windbox': [0, 2.6, -4]}})
K.ANCHORS['equipment'] = {'primary-fan-0': [-11.5, 2, -15], 'secondary-fan-0': [11.8, 2, -15], 'precipitator': [0, 14, -31.5],
                          'induced-fan-0': [-3.6, 2.4, -45.8], 'fgd': [17.5, 15, -46], 'chimney': [0, 45, -58], 'coal-bunker': [0, 23, 8], 'conveyor': [-30, 15, 8]}
K.ANCHORS['effects'] = {
    'peep': [{'node': f'{unit}__Peep', 'boiler': 0}],
    'plumes': [{'anchor': 'chimney__Anchor_Plume', 'boiler': -1, 'scale': 3.0, 'colour': 'steam'}],
    'fans': [{'node': 'primary-fan-0__Rotor', 'axis': [1, 0, 0], 'system': 'air', 'boiler': 0},
             {'node': 'secondary-fan-0__Rotor', 'axis': [1, 0, 0], 'system': 'air', 'boiler': 0},
             {'node': 'induced-fan-0__Rotor', 'axis': [0, 0, 1], 'system': 'flue', 'boiler': 0},
             {'node': 'induced-fan-1__Rotor', 'axis': [0, 0, 1], 'system': 'flue', 'boiler': 0}],
}
v = lambda pos, at: {'position': list(pos), 'target': list(at)}
K.ANCHORS['tour'] = [
    {'title': 'overview', **v((78, 58, 70), (0, 20, -18))},
    {'title': 'coal', 'nodes': ['coal-bunker', 'conveyor'], **v((-30, 30, 42), (-12, 18, 6))},
    {'title': 'furnace', 'nodes': [f'{unit}__Furnace', f'{unit}__Peep'], **v((14, 16, 26), (0, 12, -1))},
    {'title': 'drum', 'nodes': [f'{unit}__UpperDrum'], **v((18, 42, 14), (0, 36.5, -3))},
    {'title': 'steam', 'nodes': [f'{unit}__SteamOutlet', f'{unit}__Desuperheater'], **v((28, 30, 6), (7, 24, -12))},
    {'title': 'fans', 'nodes': ['primary-fan-0', 'secondary-fan-0'], **v((0, 14, 18), (0, 4, -15))},
    {'title': 'flue', 'nodes': [f'{unit}__BackPass', 'precipitator', 'induced-fan-0'], **v((34, 26, -12), (0, 10, -34))},
    {'title': 'chimney', 'nodes': ['chimney', 'fgd'], **v((46, 60, -10), (4, 50, -55))},
    {'title': 'overview', **v((78, 58, 70), (0, 20, -18))},
]
K.finish('coal', {'position': [78, 58, 70], 'target': [0, 20, -18], 'fov': 35},
         note='Reference arrangement: 75 t/h-class high-pressure CFB boiler island (assumed from the measured steam conditions); not the plant drawings.',
         sources=['zhejiang_boiler_2025 manifest: steam ~535 degC, steam/drum pressure, steam flow ~60, primary/secondary air, O2 left/right, desuperheater'],
         ground_obj=gnd, tex_size=2048)
