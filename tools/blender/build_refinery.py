"""TUPRAS refinery steam boiler island (tupras_boiler_2013), built headless from primitives.

  E:\\Blender\\blender.exe -b --factory-startup -P tools/blender/build_refinery.py -- [--no-bake] [--render]

What the data says (OpenML 41170, TUPRAS refinery): one steam boiler; steam about 56 t/h, 432 degC, 68.6 kgf/cm2 (about
6.7 MPa); feedwater about 52 t/h, 142 degC, 96 kgf/cm2. Boiler type, fuel and site are not published.
Assumption (stated in the web view): a field-erected / large packaged D-type fuel-gas and oil boiler as commonly used in
refineries, standing in the open on a concrete pad: burner front with windbox and two burners, forced-draft fan with
inlet silencer, top steam drum, economizer, steel stack, deaerator on a steel structure with boiler feed pumps, and a
refinery pipe rack; process columns, LPG spheres and tanks in the background are context only.
"""
import os, sys, math
sys.path.insert(0, os.path.dirname(__file__))
import plantkit as K
from plantkit import M, box, cyl, sphere, pipe, frustum, empty

root = empty('PlantScene')
site = empty('site', root, plant_unit='site', plant_kind='structure')
gnd = K.ground('site__Ground', -95, 95, -95, 40, site)
box('site__Pad', (-2, 0.08, 0), (34, 0.16, 30), M['concrete_dark'], site)
box('site__Road', (0, 0.01, 26), (190, 0.02, 7), M['asphalt'], site)
for k, x in enumerate(range(-90, 95, 8)):
    box(f'site__RoadLine{k}', (x, 0.025, 26), (4, 0.01, 0.15), M['line'], site)

unit = 'boiler-0'
B = empty(unit, root, plant_unit=unit, plant_kind='boiler')
part = lambda n: empty(f'{unit}__{n}', B, plant_unit=unit, plant_part=n)

# ------------------------------------------------------------------ boiler casing (D-type), drum, burner front
X, Z0, Z1, Y0, Y1 = 2.8, 7.0, -7.0, 1.2, 9.6
cas = part('Furnace')
box(f'{unit}__Furnace__casing', (0, (Y0 + Y1) / 2, (Z0 + Z1) / 2), (2 * X, Y1 - Y0, Z0 - Z1), M['clad_blue'], cas, bevel=0.05)
K.seams(f'{unit}__Furnace__seamsR', Z1, Z0, Y0, Y1, X + 0.02, cas, every=1.0, axis='z')
K.seams(f'{unit}__Furnace__seamsL', Z1, Z0, Y0, Y1, -X - 0.02, cas, every=1.0, axis='z')
for k, z in enumerate(range(-6, 7, 2)):
    box(f'{unit}__Furnace__stiffR{k}', (X + 0.1, (Y0 + Y1) / 2, z), (0.18, Y1 - Y0 + 0.2, 0.25), M['steel_dark'], cas)
    box(f'{unit}__Furnace__stiffL{k}', (-X - 0.1, (Y0 + Y1) / 2, z), (0.18, Y1 - Y0 + 0.2, 0.25), M['steel_dark'], cas)
box(f'{unit}__Furnace__base', (0, 0.6, 0), (2 * X + 0.6, 1.2, Z0 - Z1 + 0.6), M['concrete'], cas)
peep = part('Peep')
for k, (z, y) in enumerate([(4.5, 4.2), (1.5, 4.2), (-1.5, 4.2), (4.5, 6.8)]):
    cyl(f'{unit}__Peep__port{k}', (X + 0.02, y, z), (X + 0.16, y, z), 0.12, M['peep'], peep, seg=16)
    cyl(f'{unit}__Peep__ring{k}', (X + 0.02, y, z), (X + 0.12, y, z), 0.19, M['iron'], peep, seg=16)
drum = part('UpperDrum')
cyl(f'{unit}__UpperDrum__shell', (1.2, 10.5, -6.4), (1.2, 10.5, 6.2), 0.8, M['jacket'], drum, seg=32)
for s, z in ((-1, -6.4), (1, 6.2)):
    sphere(f'{unit}__UpperDrum__head{s}', (1.2, 10.5, z), 0.8, M['jacket'], drum, scale=(1, 1, 0.5))
sv = part('SafetyValves')
for k, z in enumerate((-3.0, -1.0, 1.0)):
    cyl(f'{unit}__SafetyValves__body{k}', (1.2, 11.25, z), (1.2, 11.9, z), 0.13, M['red'], sv, seg=12)
    pipe(f'{unit}__SafetyValves__vent{k}', [(1.2, 11.9, z), (1.2, 15.5, z)], 0.11, M['galv'], sv)
    cyl(f'{unit}__SafetyValves__silencer{k}', (1.2, 14.0, z), (1.2, 15.4, z), 0.3, M['galv'], sv, seg=16)
bf = part('Burner')
box(f'{unit}__Burner__windbox', (0, 5.0, Z0 + 0.8), (2 * X + 0.4, 6.6, 1.6), M['fan'], bf, bevel=0.04)
for k, y in enumerate((3.6, 6.4)):
    cyl(f'{unit}__Burner__throat{k}', (0, y, Z0 + 1.6), (0, y, Z0 + 2.3), 0.75, M['iron'], bf, seg=28)
    cyl(f'{unit}__Burner__register{k}', (0, y, Z0 + 2.3), (0, y, Z0 + 2.6), 0.95, M['steel_dark'], bf, seg=28)
    cyl(f'{unit}__Burner__gun{k}', (0, y, Z0 + 2.6), (0, y, Z0 + 3.6), 0.08, M['galv'], bf, seg=10)
    cyl(f'{unit}__Burner__scanner{k}', (0.6, y + 0.6, Z0 + 2.6), (0.6, y + 0.6, Z0 + 3.1), 0.07, M['black'], bf, seg=8)
box(f'{unit}__Burner__bms', (-4.4, 1.9, Z0 + 3.6), (1.2, 2.2, 0.5), M['clad_light'], bf, bevel=0.03)   # burner management panel
gas = part('FuelInlet')
pipe(f'{unit}__FuelInlet__gasheader', [(-40.0, 6.45, -20.2), (-6.0, 6.45, -20.2), (-6.0, 6.45, Z0 + 3.0), (-3.6, 6.45, Z0 + 3.0), (-3.6, 2.2, Z0 + 3.0)], 0.12, M['gasy'], gas, system='gas', boiler=0, bend=0.5)
for k, y in enumerate((3.6, 6.4)):
    pipe(f'{unit}__FuelInlet__branch{k}', [(-3.6, y, Z0 + 3.0), (-1.0, y, Z0 + 3.0), (-0.1, y, Z0 + 3.4)], 0.06, M['gasy'], gas, system='gas', boiler=0, bend=0.25)
    K.gate_valve(f'{unit}__FuelInlet__valve{k}', (-2.4, y, Z0 + 3.0), (1, 0, 0), 0.07, gas, wheel=M['gasy'])
for k, y in enumerate((2.8, 4.4)):
    box(f'{unit}__FuelInlet__train{k}', (-3.6, y, Z0 + 3.0), (0.3, 0.5, 0.3), M['iron'], gas)

# ------------------------------------------------------------------ economizer, flue duct, steel stack
eco = part('Economizer')
box(f'{unit}__Economizer__casing', (0, 12.0, -5.4), (4.6, 4.6, 3.2), M['clad'], eco, bevel=0.04)
frustum(f'{unit}__Economizer__transition', (0, 14.3, -5.4), (4.6, 3.2), (0, 15.6, -5.4), (2.0, 2.0), M['clad'], eco)
stack = empty('stack', root, plant_unit='stack', plant_kind='equipment', plant_group='Stack', plant_boiler=unit)
pipe('stack__duct', [(0, 15.6, -5.4), (0, 16.6, -5.4), (0, 16.6, -13.0)], 1.0, M['clad'], stack, system='flue', boiler=0, bend=1.2, res=2)
SH = 46.0
cyl('stack__shell', (0, 0.3, -14.5), (0, SH, -14.5), 1.6, M['clad_light'], stack, seg=32, r2=1.35)
for k, y in enumerate((SH - 6, SH - 4, SH - 2)):
    cyl(f'stack__band{k}', (0, y, -14.5), (0, y + 2, -14.5), 1.42, M['band_redw'] if k % 2 == 0 else M['band_white'], stack, seg=32)
cyl('stack__base', (0, 0, -14.5), (0, 2.0, -14.5), 2.4, M['concrete'], stack, seg=32, r2=1.7)
for k, y in enumerate((20.0, SH - 8)):
    cyl(f'stack__gallery{k}', (0, y, -14.5), (0, y + 0.12, -14.5), 2.5, M['grating'], stack, seg=32)
    cyl(f'stack__galleryrail{k}', (0, y + 1.05, -14.5), (0, y + 1.1, -14.5), 2.5, M['yellow'], stack, seg=32)
cyl('stack__ladder', (1.65, 0.5, -14.5), (1.4, SH, -14.5), 0.05, M['galv'], stack, seg=6)
empty('stack__Anchor_Plume', stack, at=(0, SH + 1.0, -14.5))

# ------------------------------------------------------------------ forced-draft fan with inlet silencer
fdf = empty('forced-fan-0', root, plant_unit='forced-fan-0', plant_kind='equipment', plant_group='ForcedFan', plant_boiler=unit)
K.centrifugal_fan('forced-fan-0', (7.2, 2.0, 9.2), 1.5, 1.2, fdf, facing=(-1, 0, 0), motor_side=1)
cyl('forced-fan-0__silencer', (5.7, 0.4, 9.2), (5.7, 6.5, 9.2), 0.9, M['clad_light'], fdf, seg=24)
cyl('forced-fan-0__silencercap', (5.7, 6.5, 9.2), (5.7, 7.1, 9.2), 1.2, M['steel_dark'], fdf, seg=24, r2=0.3)
pipe('forced-fan-0__duct', [(7.2, 3.8, 8.3), (7.2, 6.0, 8.3), (3.4, 6.0, 8.3), (3.4, 5.0, Z0 + 0.8), (3.0, 5.0, Z0 + 0.8)], 0.7, M['fan'], fdf, system='air', boiler=0, bend=0.9, res=2)

# ------------------------------------------------------------------ steam outlet, feedwater, deaerator, pumps
st = part('SteamOutlet')
pipe(f'{unit}__SteamOutlet__main', [(1.2, 11.3, -2.0), (1.2, 12.2, -2.0), (5.0, 12.2, -2.0), (5.0, 12.2, -18.0), (5.0, 9.6, -19.6), (5.0, 9.6, -21.0), (90.0, 9.6, -21.0)],
     0.26, M['jacket'], st, system='steam', boiler=0, bend=0.9)
K.gate_valve(f'{unit}__SteamOutlet__stopvalve', (5.0, 12.2, -9.0), (0, 0, 1), 0.26, st)
K.bands(f'{unit}__SteamOutlet__main', (8.0, 9.6, -21.0), (88.0, 9.6, -21.0), 0.26, M['red'], st, every=6.0)
fw = part('FeedwaterInlet')
pipe(f'{unit}__FeedwaterInlet__line', [(-10.75, 1.2, 3.0), (-10.75, 3.2, 3.0), (-4.4, 3.2, 3.0), (-4.4, 3.2, -5.4), (-4.4, 12.0, -5.4), (-2.3, 12.0, -5.4)],
     0.15, M['jacket'], fw, system='water', boiler=0, bend=0.6)
K.bands(f'{unit}__FeedwaterInlet__line', (-10.0, 3.2, 3.0), (-5.0, 3.2, 3.0), 0.15, M['green'], fw, every=2.0)
K.gate_valve(f'{unit}__FeedwaterInlet__valve', (-4.4, 7.5, -5.4), (0, 1, 0), 0.15, fw, wheel=M['green'])
pipe(f'{unit}__FeedwaterInlet__ecoOut', [(2.3, 12.0, -5.4), (3.2, 12.0, -5.4), (3.2, 10.5, -5.4), (2.0, 10.5, -5.4)], 0.13, M['jacket'], fw, system='water', boiler=0, bend=0.4)
dea = empty('deaerator', root, plant_unit='deaerator', plant_kind='equipment', plant_group='Deaerator', plant_boiler=unit)
for i, x in enumerate((-14.5, -7.5)):
    for j, z in enumerate((-6.0, -1.0)):
        K.column(f'deaerator__col{i}{j}', (x, 0, z), 10.0, dea, size=0.4)
    K.beam(f'deaerator__bz{i}', (x, 10.0, -6.0), (x, 10.0, -1.0), dea, depth=0.45)
for z in (-6.0, -1.0):
    K.beam(f'deaerator__bx{z}', (-14.5, 10.0, z), (-7.5, 10.0, z), dea, depth=0.45)
K.platform('deaerator__deck', -15.0, -7.0, -6.5, -0.5, 10.0, dea, rails='nsew')
cyl('deaerator__tank', (-14.2, 11.6, -3.5), (-7.8, 11.6, -3.5), 1.35, M['clad_light'], dea, seg=32)
for s, x in ((-1, -14.2), (1, -7.8)):
    sphere(f'deaerator__head{s}', (x, 11.6, -3.5), 1.35, M['clad_light'], dea, scale=(0.5, 1, 1))
cyl('deaerator__column', (-12.0, 12.8, -3.5), (-12.0, 16.5, -3.5), 0.85, M['clad_light'], dea, seg=28)
sphere('deaerator__dome', (-12.0, 16.5, -3.5), 0.85, M['clad_light'], dea, scale=(1, 0.5, 1))
K.stairs('deaerator__stairs', -16.0, -3.5, 0.0, 10.0, dea, run_axis='z', width=1.0, direction=1)
fp = empty('feed-pumps', root, plant_unit='feed-pumps', plant_kind='equipment', plant_group='FeedPumps', plant_boiler=unit)
for k, x in enumerate((-12.5, -9.0)):
    box(f'feed-pumps__skid{k}', (x, 0.25, 2.2), (1.4, 0.5, 3.6), M['concrete'], fp)
    cyl(f'feed-pumps__casing{k}', (x, 1.05, 0.9), (x, 1.05, 2.0), 0.45, M['pump'], fp, seg=20)
    cyl(f'feed-pumps__motor{k}', (x, 1.05, 2.3), (x, 1.05, 3.9), 0.5, M['motor'], fp, seg=24)
    pipe(f'feed-pumps__suction{k}', [(x, 1.05, 0.4), (x, 1.05, -1.0), (x, 10.25, -1.0), (x, 10.25, -2.4)], 0.12, M['jacket'], fp, bend=0.4)
pipe('feed-pumps__discharge', [(-12.5, 1.6, 1.4), (-12.5, 1.6, 3.0), (-10.75, 1.6, 3.0)], 0.12, M['jacket'], fp, bend=0.3)
bd = empty('blowdown', root, plant_unit='blowdown', plant_kind='equipment', plant_group='Blowdown', plant_boiler=unit)
cyl('blowdown__tank', (5.8, 0.2, -8.0), (5.8, 3.6, -8.0), 0.9, M['clad_light'], bd, seg=24)
pipe('blowdown__vent', [(5.8, 3.6, -8.0), (5.8, 7.5, -8.0)], 0.12, M['galv'], bd)
pipe('blowdown__line', [(2.8, 1.6, -6.0), (4.2, 1.6, -6.0), (4.2, 1.6, -8.0), (4.9, 1.6, -8.0)], 0.06, M['galv'], bd, bend=0.2)

# ------------------------------------------------------------------ platforms and stairs on the boiler
plat = empty('boiler-platforms', root, plant_unit='boiler-platforms', plant_kind='structure', plant_group='Structure')
K.platform('boiler-platforms__burner', -5.2, 5.2, Z0 + 2.0, Z0 + 4.6, 3.2, plat, rails='sew')
K.platform('boiler-platforms__top', -X - 1.0, X + 1.0, -7.4, 7.6, Y1 + 0.15, plat, rails='nsew', hole=(-X, X, -7.0, 7.0))
for k, (x, z) in enumerate([(-X - 1.0, Z0 + 4.6), (X + 1.0, Z0 + 4.6), (-X - 1.0, -7.4), (X + 1.0, -7.4)]):
    K.column(f'boiler-platforms__post{k}', (x, 0, z), Y1, plat, size=0.3)
K.stairs('boiler-platforms__stair1', 6.0, 7.5, 0.0, 3.2, plat, run_axis='z', width=1.0, direction=-1)
K.stairs('boiler-platforms__stair2', X + 1.6, 2.0, 3.2, Y1 + 0.15, plat, run_axis='z', width=1.0, direction=-1)

# ------------------------------------------------------------------ refinery pipe rack
rack = empty('pipe-rack', root, plant_unit='pipe-rack', plant_kind='structure', plant_group='PipeRack')
for k, x in enumerate(range(-90, 91, 7)):
    for z in (-18.6, -24.0):
        K.column(f'pipe-rack__c{k}_{z}', (x, 0, z), 10.4, rack, size=0.4, material=M['steel'])
    for y in (6.0, 9.0):
        K.beam(f'pipe-rack__b{k}_{y}', (x, y, -18.6), (x, y, -24.0), rack, depth=0.4)
    K.brace(f'pipe-rack__x{k}', (x, 0.5, -18.6), (x, 5.5, -24.0), rack, r=0.05)
for y in (6.0, 9.0):
    for z in (-18.6, -24.0):
        K.beam(f'pipe-rack__l{y}_{z}', (-90, y, z), (90, y, z), rack, depth=0.35)
for k, (z, y, r, m) in enumerate([(-19.4, 6.5, 0.28, 'green'), (-20.4, 6.45, 0.22, 'jacket'), (-21.4, 6.4, 0.18, 'black'), (-22.3, 6.45, 0.2, 'gasy'),
                                  (-23.2, 6.4, 0.16, 'blue'), (-19.4, 9.45, 0.2, 'jacket'), (-22.4, 9.5, 0.32, 'jacket'), (-23.3, 9.4, 0.14, 'galv')]):
    cyl(f'pipe-rack__line{k}', (-90, y, z), (90, y, z), r, M[m], rack, seg=16)

# ------------------------------------------------------------------ refinery context (columns, spheres, tanks, heater, flare)
ctx = empty('refinery', root, plant_unit='refinery', plant_kind='structure', plant_group='Refinery')
for k, (x, z, h, r) in enumerate([(-38, -50, 52, 3.4), (-26, -58, 40, 2.4), (-14, -52, 60, 3.0), (6, -60, 36, 2.0), (20, -52, 46, 2.8)]):
    cyl(f'refinery__col{k}', (x, 0, z), (x, h, z), r, M['clad_light'], ctx, seg=28)
    sphere(f'refinery__colhead{k}', (x, h, z), r, M['clad_light'], ctx, seg=20, scale=(1, 0.45, 1))
    cyl(f'refinery__colskirt{k}', (x, 0, z), (x, 4, z), r + 0.2, M['concrete'], ctx, seg=28)
    for j, y in enumerate(range(10, int(h), 9)):
        cyl(f'refinery__colring{k}_{j}', (x, y, z), (x, y + 0.12, z), r + 1.1, M['grating'], ctx, seg=28)
        cyl(f'refinery__colrail{k}_{j}', (x, y + 1.0, z), (x, y + 1.05, z), r + 1.1, M['yellow'], ctx, seg=28)
    pipe(f'refinery__overhead{k}', [(x, h + r * 0.4, z), (x, h + 2.0, z), (x + r + 3.0, h + 2.0, z), (x + r + 3.0, 6.0, z)], 0.35, M['jacket'], ctx, bend=1.0)
for k, (x, z) in enumerate([(52, -26), (66, -26), (59, -40)]):
    sphere(f'refinery__sphere{k}', (x, 10.0, z), 6.5, M['tank'], ctx, seg=28)
    for j in range(8):
        a = j * math.pi / 4
        cyl(f'refinery__sphereleg{k}_{j}', (x + 6.2 * math.cos(a), 0, z + 6.2 * math.sin(a)), (x + 6.2 * math.cos(a), 10.0, z + 6.2 * math.sin(a)), 0.25, M['steel'], ctx, seg=8)
for k, (x, z) in enumerate([(-62, -18), (-62, 6), (-84, -6)]):
    cyl(f'refinery__tank{k}', (x, 0, z), (x, 13, z), 10.0, M['tank'], ctx, seg=40)
    cyl(f'refinery__tankroof{k}', (x, 13, z), (x, 14.2, z), 10.0, M['tank'], ctx, seg=40, r2=1.0)
    cyl(f'refinery__tankbund{k}', (x, 0, z), (x, 1.0, z), 11.6, M['concrete_dark'], ctx, seg=40, caps=False)
box('refinery__heater', (32, 9.0, -30), (14, 18, 8), M['clad'], ctx, bevel=0.1)
for k, x in enumerate((28, 36)):
    cyl(f'refinery__heaterstack{k}', (x, 18, -30), (x, 42, -30), 1.0, M['clad_light'], ctx, seg=20)
cyl('refinery__flare', (-80, 0, -60), (-80, 70, -60), 0.6, M['steel'], ctx, seg=12)
for j in range(3):
    a = j * 2 * math.pi / 3
    cyl(f'refinery__flareguy{j}', (-80, 50, -60), (-80 + 22 * math.cos(a), 0, -60 + 22 * math.sin(a)), 0.04, M['galv'], ctx, seg=4, smooth=False)
empty('refinery__Anchor_Flare', ctx, at=(-80, 71.5, -60))
box('refinery__substation', (-34, 4.0, -38.0), (12, 8, 9), M['clad_light'], ctx)
box('refinery__substationroof', (-34, 8.15, -38.0), (12.4, 0.3, 9.4), M['roof'], ctx)

# ------------------------------------------------------------------ anchors, effects, tour
empty(f'{unit}__Anchor_Label', B, at=(0, 12.0, 3.0))
K.ANCHORS['boilers'].append({'unit': unit, 'centre': [0, 5.4, 0], 'anchors': {
    'UpperDrum': [1.2, 10.5, 0], 'SteamOutlet': [5.0, 12.2, 4.0], 'FeedwaterInlet': [-4.4, 7.5, -5.4], 'Burner': [0, 5.0, 9.2],
    'Economizer': [0, 12, -5.4], 'Furnace': [X, 5, 0]}})
K.ANCHORS['equipment'] = {'forced-fan-0': [7.2, 2, 9.2], 'stack': [0, 23, -14.5], 'deaerator': [-11, 11.6, -3.5], 'feed-pumps': [-10.75, 1, 2.2], 'pipe-rack': [20, 8, -21.3]}
K.ANCHORS['effects'] = {
    'peep': [{'node': f'{unit}__Peep', 'boiler': 0}],
    'plumes': [{'anchor': 'stack__Anchor_Plume', 'boiler': 0, 'scale': 1.4, 'colour': 'haze'}],
    'fans': [{'node': 'forced-fan-0__Rotor', 'axis': [1, 0, 0], 'system': 'air', 'boiler': 0}],
    'flare': [{'anchor': 'refinery__Anchor_Flare'}],
}
v = lambda pos, at: {'position': list(pos), 'target': list(at)}
K.ANCHORS['tour'] = [
    {'title': 'overview', **v((36, 24, 38), (-3, 7, -5))},
    {'title': 'burner', 'nodes': [f'{unit}__Burner', f'{unit}__FuelInlet'], **v((10, 9, 24), (0, 5, 8))},
    {'title': 'drum', 'nodes': [f'{unit}__UpperDrum', f'{unit}__SteamOutlet'], **v((14, 18, 12), (2, 11, 0))},
    {'title': 'feedwater', 'nodes': ['deaerator', 'feed-pumps', f'{unit}__FeedwaterInlet'], **v((-2, 14, 18), (-9, 7, -3))},
    {'title': 'fan', 'nodes': ['forced-fan-0'], **v((16, 7, 18), (6, 3, 9))},
    {'title': 'stack', 'nodes': ['stack', f'{unit}__Economizer'], **v((16, 30, 4), (0, 26, -12))},
    {'title': 'rack', 'nodes': ['pipe-rack', f'{unit}__SteamOutlet'], **v((34, 18, 2), (14, 8, -21))},
    {'title': 'overview', **v((36, 24, 38), (-3, 7, -5))},
]
K.finish('refinery', {'position': [36, 24, 38], 'target': [-3, 7, -5], 'fov': 35},
         note='Reference arrangement: refinery fuel-gas/oil steam boiler (assumed type) with deaerator, FD fan and stack; refinery background is context only.',
         sources=['OpenML 41170 TUPRASBoilerData: steam ~56 t/h, 432 degC, 68.6 kgf/cm2; feedwater ~52 t/h, 142 degC, 96 kgf/cm2'],
         ground_obj=gnd, tex_size=2048)
