"""Building 305 hot-water boiler hall (hydronic_dryad_2024_b305), built headless from primitives.

  E:\\Blender\\blender.exe -b --factory-startup -P tools/blender/build_hotwater_hall.py -- [--no-bake] [--render]

Real: two Raypak XTherm 1505A condensing hot-water boilers (Dryad metadata.csv), cabinet 31-1/8 in x 67-1/8 in, length
estimated ~55 in (Raypak 6200.11 p.4); boiler loop per Raypak 8652 (built-in boiler pump, relief valve, isolation valves,
reverse-return headers, closely spaced tees / hydraulic separation, expansion, fill, system pump).
Reference arrangement (stated in the web view): a high-bay plant hall with steel portal frames, hydraulic separator,
duty/standby system pumps, supply/return manifolds with zone branches, expansion vessels, water softening, electrical
panels and an overhead pipe rack. The building's real plant room, its size and its other equipment are not known.
"""
import os, sys, math
sys.path.insert(0, os.path.dirname(__file__))
import plantkit as K
from plantkit import M, box, cyl, sphere, pipe, frustum, empty

IN = 0.0254
CAB_W, CAB_H, CAB_L = 31.125 * IN, 67.125 * IN, 55 * IN
PAD_H, GAP = 0.10, 24 * IN
PIPE_R, INS_R = 1.75 * IN, 1.75 * IN + 1.5 * IN
MAIN_R = 5.4 * IN                       # 10 in main with insulation (system side of the reference hall)
HX0, HX1, HZ0, HZ1, HH = -9.0, 19.0, -12.0, 2.0, 9.0
BZ = -2.4                              # boiler cabinet centre z (fronts face +z)
xs = [-6.2, -6.2 + CAB_W + GAP]
cab = K.mat('Cabinet_Green', '#4f7d70', 0.15, 0.5)
frame_m = K.mat('Cabinet_Frame', '#2c3034', 0.2, 0.55)
louvre = K.mat('Louvre_Slot', '#1d2023', 0.0, 0.8)
display_m = K.mat('Display_Glass', '#0e1215', 0.0, 0.15)
wall_m = K.mat('Hall_Wall', '#3d434a', 0.3, 0.6)
epoxy = ('#33363b', '#3b3f45')

root = empty('PlantScene')
hall = empty('hall', root, plant_unit='hall', plant_kind='structure')
gnd = K.ground('hall__Floor', HX0 - 6, HX1 + 6, HZ0 - 6, HZ1 + 8, hall, colour=epoxy)
# Portal frames, cut away at the front (like a section drawing) so the equipment stays in view: columns on the back
# line, the back half of each roof truss, purlins over that half; back and left walls clad.
ZC = HZ0 + 0.62 * (HZ1 - HZ0)
APEX_Z = (HZ0 + HZ1) / 2
for i, x in enumerate((-9, -2, 5, 12, 19)):
    K.column(f'hall__col{i}', (x, 0, HZ0), HH, hall, size=0.5)
    K.beam(f'hall__chord{i}', (x, HH, HZ0), (x, HH, ZC), hall, depth=0.3, width=0.25)
    apex = (x, HH + 2.0, APEX_Z)
    K.brace(f'hall__rafterA{i}', (x, HH, HZ0), apex, hall, r=0.12)
    K.brace(f'hall__rafterB{i}', apex, (x, HH + 2.0 * (1 - (ZC - APEX_Z) / (HZ1 - APEX_Z)), ZC), hall, r=0.12)
    for k in range(1, 5):
        z = HZ0 + (ZC - HZ0) * k / 5
        yy = HH + 2.0 * (1 - abs(z - APEX_Z) / (APEX_Z - HZ0))
        K.brace(f'hall__web{i}{k}', (x, HH, z), (x, yy, z), hall, r=0.05)
for k, z in enumerate((HZ0, -9.0, -6.0, APEX_Z, ZC)):
    yy = HH + 2.0 * (1 - abs(z - APEX_Z) / (APEX_Z - HZ0))
    K.beam(f'hall__purlin{k}', (HX0, yy, z), (HX1, yy, z), hall, depth=0.2, width=0.15)
for j, z in enumerate((HZ0, -5.0)):
    K.column(f'hall__colL{j}', (HX0, 0, z), HH, hall, size=0.5)
box('hall__WallBack', (0, HH / 2, HZ0 - 0.3), (HX1 - HX0, HH, 0.12), wall_m, hall)
box('hall__WallLeft', (HX0 - 0.3, HH / 2, (HZ0 + ZC) / 2), (0.12, HH, ZC - HZ0), wall_m, hall)
K.seams('hall__WallBackSeams', HX0, HX1, 0.0, HH, HZ0 - 0.22, hall, every=1.0)
box('hall__WindowBack', (0, 8.3, HZ0 - 0.22), (HX1 - HX0 - 1.0, 1.2, 0.05), M['glass'], hall)
box('hall__DadoBack', (0, 0.6, HZ0 - 0.22), (HX1 - HX0, 1.2, 0.04), K.mat('Hall_Dado', '#2a2e33', 0.2, 0.7), hall)
for k, x in enumerate((-5.5, 1.5, 8.5, 15.5)):                # high-bay lamps under the trusses
    box(f'hall__Lamp{k}', (x, HH - 0.6, -5.0), (0.9, 0.12, 0.9), M['lamp'], hall)
    cyl(f'hall__LampRod{k}', (x, HH - 0.55, -5.0), (x, HH, -5.0), 0.02, M['galv'], hall, seg=6)


def boiler(i, x):
    """Raypak XTherm 1505A-class cabinet with front display and rear connections (as the earlier hot-water room)."""
    unit = f'boiler-{i}'
    top = empty(unit, root, plant_unit=unit, plant_kind='boiler')
    part = lambda n: empty(f'{unit}__{n}', top, plant_unit=unit, plant_part=n)
    y0, zf, zr = PAD_H, BZ + CAB_L / 2, BZ - CAB_L / 2
    box(f'{unit}__Pad', (x, PAD_H / 2, BZ), (CAB_W + 0.3, PAD_H, CAB_L + 0.3), M['concrete'], top, bevel=0.01)
    c = part('Cabinet')
    box(f'{unit}__Cabinet__body', (x, y0 + 0.06 + (CAB_H - 0.06) / 2, BZ), (CAB_W - 0.03, CAB_H - 0.06, CAB_L - 0.03), cab, c, bevel=0.006)
    box(f'{unit}__Cabinet__base', (x, y0 + 0.04, BZ), (CAB_W, 0.08, CAB_L), frame_m, c)
    box(f'{unit}__Cabinet__top', (x, y0 + CAB_H - 0.012, BZ), (CAB_W + 0.01, 0.025, CAB_L + 0.01), frame_m, c)
    for sx in (-1, 1):
        for zc in (zf, zr):
            box(f'{unit}__Cabinet__post{sx}{zc}', (x + sx * (CAB_W / 2 - 0.012), y0 + CAB_H / 2, zc - math.copysign(0.012, zc - BZ)), (0.03, CAB_H, 0.03), frame_m, c)
        for d, zc in enumerate((BZ + CAB_L / 4, BZ - CAB_L / 4)):
            for row, yy in enumerate((0.25, 0.62, 1.0, 1.42)):
                for col in (-1, 1):
                    box(f'{unit}__Cabinet__louvre{sx}{d}{row}{col}', (x + sx * (CAB_W / 2 - 0.008), y0 + yy + 0.025, zc + col * 0.12), (0.01, 0.06, 0.17), louvre, c)
    bur = part('Burner')
    box(f'{unit}__Burner__door', (x, y0 + 1.22, zf + 0.004), (CAB_W - 0.08, 0.84, 0.012), cab, bur)
    box(f'{unit}__Burner__seam', (x, y0 + 0.79, zf + 0.006), (CAB_W - 0.06, 0.025, 0.012), frame_m, bur)
    box(f'{unit}__Burner__logo', (x - 0.05, y0 + 1.5, zf + 0.012), (0.42, 0.08, 0.006), K.mat('Logo_Plate', '#121314', 0.1, 0.4), bur)
    disp = part('Display')
    box(f'{unit}__Display__screen', (x - 0.08, y0 + 1.22, zf + 0.012), (0.2, 0.14, 0.01), display_m, disp)
    box(f'{unit}__Display__bezel', (x - 0.08, y0 + 1.22, zf + 0.008), (0.24, 0.18, 0.008), frame_m, disp)
    fr = part('Front')
    box(f'{unit}__Front__door', (x, y0 + 0.43, zf + 0.004), (CAB_W - 0.08, 0.7, 0.012), cab, fr)
    box(f'{unit}__Front__handle', (x + 0.18, y0 + 0.62, zf + 0.022), (0.14, 0.022, 0.025), M['galv'], fr)
    cx, out_y, in_y = x + 0.17, y0 + 1.33, y0 + 0.42
    sup = part('SupplyOutlet')
    cyl(f'{unit}__SupplyOutlet__stub', (cx, out_y, zr), (cx, out_y, zr - 0.22), PIPE_R, M['copper'], sup)
    K.flange(f'{unit}__SupplyOutlet__union', (cx, out_y, zr - 0.12), (0, 0, -1), PIPE_R, sup)
    rel = part('ReliefValve')
    cyl(f'{unit}__ReliefValve__body', (cx, out_y + PIPE_R, zr - 0.2), (cx, out_y + 0.25, zr - 0.2), 0.035, M['brass'], rel, seg=12)
    ret = part('ReturnInlet')
    cyl(f'{unit}__ReturnInlet__stub', (cx, in_y, zr), (cx, in_y, zr - 0.22), PIPE_R, M['copper'], ret)
    K.flange(f'{unit}__ReturnInlet__union', (cx, in_y, zr - 0.12), (0, 0, -1), PIPE_R, ret)
    gas = part('GasInlet')
    cyl(f'{unit}__GasInlet__stub', (x - 0.22, y0 + 1.5, zr), (x - 0.22, y0 + 1.5, zr - 0.15), 0.03, M['gasy'], gas, seg=12)
    flu = part('FlueOutlet')
    fz = zr + 0.3
    cyl(f'{unit}__FlueOutlet__collar', (x - 0.17, y0 + CAB_H, fz), (x - 0.17, y0 + CAB_H + 0.12, fz), 4 * IN + 0.01, M['stainless'], flu, seg=28)
    air = part('AirInlet')
    cyl(f'{unit}__AirInlet__collar', (x + 0.17, y0 + CAB_H, fz), (x + 0.17, y0 + CAB_H + 0.12, fz), 4 * IN + 0.006, M['pvc'], air, seg=28)
    cond = part('Condensate')
    pipe(f'{unit}__Condensate__line', [(x - 0.05, y0 + 0.12, zr), (x - 0.05, y0 + 0.12, zr - 0.25), (x - 0.05, 0.08, zr - 0.25), (x - 0.6, 0.08, zr - 0.25)], 0.014, M['pvc'], cond, bend=0.04)
    empty(f'{unit}__Anchor_Label', top, at=(x, y0 + CAB_H * 0.85, BZ))
    K.ANCHORS['boilers'].append({'unit': unit, 'centre': [x, round(y0 + CAB_H / 2, 3), BZ], 'anchors': {
        'Burner': [x, round(y0 + 1.22, 3), round(zf, 3)], 'SupplyOutlet': [cx, round(out_y, 3), round(zr - 0.22, 3)],
        'ReturnInlet': [cx, round(in_y, 3), round(zr - 0.22, 3)], 'FlueOutlet': [x - 0.17, round(y0 + CAB_H + 0.12, 3), round(fz, 3)]}})
    return {'x': x, 'cx': cx, 'out_y': out_y, 'in_y': in_y, 'zr': zr, 'fz': fz, 'top': top}


Bs = [boiler(i, x) for i, x in enumerate(xs)]

# ------------------------------------------------------------------ boiler loop (8652): branches, reverse-return headers
SUP_Y, RET_Y, SUP_Z, RET_Z = 2.65, 2.3, -4.0, -4.45
SEP_X, SEP_Z = -1.2, -6.4
supply_hdr = empty('supply-header', root, plant_unit='supply-header', plant_kind='equipment', plant_group='SupplyHeader')
return_hdr = empty('return-header', root, plant_unit='return-header', plant_kind='equipment', plant_group='ReturnHeader')
x_start = xs[0] - 0.45
for i, b in enumerate(Bs):
    cx, zr = b['cx'], b['zr']
    pipe(f'supply-branch-{i}', [(cx, b['out_y'], zr - 0.22), (cx, b['out_y'], SUP_Z), (cx, SUP_Y, SUP_Z)], INS_R, M['jacket'], b['top'], system='supply', boiler=i)
    K.bands(f'supply-branch-{i}', (cx, b['out_y'] + 0.3, SUP_Z), (cx, SUP_Y - 0.25, SUP_Z), INS_R, M['red'], b['top'], every=0.9, width=0.12)
    pipe(f'return-branch-{i}', [(cx, RET_Y, RET_Z), (cx, b['in_y'], RET_Z), (cx, b['in_y'], zr - 0.22)], INS_R, M['jacket'], b['top'], system='return', boiler=i)
    K.bands(f'return-branch-{i}', (cx, b['in_y'] + 0.35, RET_Z), (cx, RET_Y - 0.3, RET_Z), INS_R, M['blue'], b['top'], every=0.9, width=0.12)
    for (y, z, ax) in ((b['out_y'], zr - 0.45, (0, 0, -1)), (b['in_y'], zr - 0.45, (0, 0, 1))):
        K.gate_valve(f'boiler-{i}__valve{y:.2f}', (cx, y, z), ax, PIPE_R, b['top'])
pipe('supply-header-run', [(x_start, SUP_Y, SUP_Z), (SEP_X - 0.6, SUP_Y, SUP_Z), (SEP_X - 0.6, SUP_Y, SEP_Z), (SEP_X - 0.45, SUP_Y, SEP_Z)], INS_R, M['jacket'], supply_hdr, system='supply')
pipe('return-header-run', [(SEP_X - 0.45, 1.2, SEP_Z), (SEP_X - 1.0, 1.2, SEP_Z), (SEP_X - 1.0, RET_Y, SEP_Z), (SEP_X - 1.0, RET_Y, RET_Z), (x_start, RET_Y, RET_Z)], INS_R, M['jacket'], return_hdr, system='return')
K.bands('supply-header', (x_start + 0.3, SUP_Y, SUP_Z), (SEP_X - 0.8, SUP_Y, SUP_Z), INS_R, M['red'], supply_hdr, every=1.5, width=0.15)
K.bands('return-header', (x_start + 0.3, RET_Y, RET_Z), (SEP_X - 1.2, RET_Y, RET_Z), INS_R, M['blue'], return_hdr, every=1.5, width=0.15)
for k, hx in enumerate((-5.0, -3.0)):
    K.hanger(f'supply-header-hanger{k}', (hx, SUP_Y, SUP_Z), INS_R, supply_hdr, top=HH)
    K.hanger(f'return-header-hanger{k}', (hx, RET_Y, RET_Z), INS_R, return_hdr, top=HH)

# ------------------------------------------------------------------ hydraulic separator, system pumps, manifolds
sep = empty('hydraulic-separator', root, plant_unit='hydraulic-separator', plant_kind='equipment', plant_group='HydraulicSeparator')
cyl('hydraulic-separator__body', (SEP_X, 0.6, SEP_Z), (SEP_X, 3.4, SEP_Z), 0.45, M['clad_light'], sep, seg=32)
for s, y in ((1, 3.4), (-1, 0.6)):
    sphere(f'hydraulic-separator__head{s}', (SEP_X, y, SEP_Z), 0.45, M['clad_light'], sep, scale=(1, 0.45, 1))
cyl('hydraulic-separator__vent', (SEP_X, 3.6, SEP_Z), (SEP_X, 3.85, SEP_Z), 0.05, M['brass'], sep, seg=10)
for k in range(3):
    a = k * 2 * math.pi / 3
    cyl(f'hydraulic-separator__leg{k}', (SEP_X + 0.38 * math.cos(a), 0, SEP_Z + 0.38 * math.sin(a)), (SEP_X + 0.38 * math.cos(a), 0.45, SEP_Z + 0.38 * math.sin(a)), 0.04, M['steel'], sep, seg=6)
pumps = empty('system-pumps', root, plant_unit='system-pumps', plant_kind='equipment', plant_group='SystemPump')
PX = (2.6, 4.6, 6.6)
PZ = -8.0
pipe('system-pumps__suctionmain', [(SEP_X + 0.45, 2.9, SEP_Z), (1.2, 2.9, SEP_Z), (1.2, 2.9, PZ + 1.4), (7.4, 2.9, PZ + 1.4)], MAIN_R, M['jacket'], pumps, system='primary')
K.bands('system-pumps__suctionmain', (1.6, 2.9, PZ + 1.4), (7.2, 2.9, PZ + 1.4), MAIN_R, M['red'], pumps, every=2.0)
for k, px in enumerate(PX):
    box(f'system-pumps__pad{k}', (px, 0.1, PZ), (1.2, 0.2, 2.2), M['concrete'], pumps, bevel=0.01)
    cyl(f'system-pumps__casing{k}', (px, 0.75, PZ + 0.45), (px, 0.75, PZ - 0.05), 0.42, M['pump'], pumps, seg=28)
    cyl(f'system-pumps__bearing{k}', (px, 0.75, PZ - 0.05), (px, 0.75, PZ - 0.35), 0.16, M['pump'], pumps, seg=16)
    cyl(f'system-pumps__motor{k}', (px, 0.75, PZ - 0.45), (px, 0.75, PZ - 1.05), 0.3, M['motor'], pumps, seg=24)
    pipe(f'system-pumps__suction{k}', [(px, 2.9 - MAIN_R, PZ + 1.4), (px, 0.75, PZ + 1.4), (px, 0.75, PZ + 0.5)], 0.11, M['jacket'], pumps, bend=0.2)
    pipe(f'system-pumps__discharge{k}', [(px, 1.15, PZ + 0.2), (px, 3.6, PZ + 0.2), (px, 3.6, PZ - 2.2)], 0.11, M['jacket'], pumps, bend=0.25)
    K.gate_valve(f'system-pumps__valve{k}', (px, 2.2, PZ + 0.2), (0, 1, 0), 0.11, pumps)
man = empty('manifolds', root, plant_unit='manifolds', plant_kind='equipment', plant_group='Manifold')
MZ_S, MZ_R = -10.4, -11.3
cyl('manifolds__supply', (1.8, 3.6, MZ_S), (13.6, 3.6, MZ_S), 0.36, M['jacket'], man, seg=32)
cyl('manifolds__return', (1.8, 1.5, MZ_R), (13.6, 1.5, MZ_R), 0.36, M['jacket'], man, seg=32)
for s in (1.8, 13.6):
    for y, z in ((3.6, MZ_S), (1.5, MZ_R)):
        sphere(f'manifolds__cap{s}{y}', (s, y, z), 0.36, M['jacket'], man, scale=(0.4, 1, 1))
K.bands('manifolds__supply', (2.2, 3.6, MZ_S), (13.2, 3.6, MZ_S), 0.36, M['red'], man, every=2.2)
K.bands('manifolds__return', (2.2, 1.5, MZ_R), (13.2, 1.5, MZ_R), 0.36, M['blue'], man, every=2.2)
for k, x in enumerate((3.8, 6.0, 8.2, 10.4, 12.6)):            # five zone circuits up to the high level and out
    pipe(f'manifolds__zoneS{k}', [(x, 3.96, MZ_S), (x, 8.6, MZ_S), (x, 8.6, HZ0 + 0.2)], 0.12, M['jacket'], man, system='zone', bend=0.4)
    pipe(f'manifolds__zoneR{k}', [(x + 0.45, 8.1, HZ0 + 0.2), (x + 0.45, 8.1, MZ_R), (x + 0.45, 1.86, MZ_R)], 0.12, M['jacket'], man, system='zone', bend=0.4)
    K.gate_valve(f'manifolds__valveS{k}', (x, 5.0, MZ_S), (0, 1, 0), 0.12, man)
    K.gate_valve(f'manifolds__valveR{k}', (x + 0.45, 2.6, MZ_R), (0, 1, 0), 0.12, man, wheel=M['blue'])
    cyl(f'manifolds__gauge{k}', (x, 4.6, MZ_S + 0.12), (x, 4.6, MZ_S + 0.25), 0.07, M['band_white'], man, seg=12)
pipe('manifolds__returnmain', [(1.8, 1.5, MZ_R), (0.2, 1.5, MZ_R), (0.2, 1.5, SEP_Z), (SEP_X + 0.45, 1.5, SEP_Z)], MAIN_R, M['jacket'], man, system='primary')
K.bands('manifolds__returnmain', (0.3, 1.5, MZ_R + 0.5), (0.3, 1.5, SEP_Z - 0.5), MAIN_R, M['blue'], man, every=1.5)
plat = empty('mezzanine', root, plant_unit='mezzanine', plant_kind='structure', plant_group='Structure')
K.platform('mezzanine__deck', 1.4, 14.2, -9.6, -8.2, 4.6, plat, rails='sew')
for k, x in enumerate((1.4, 7.8, 14.2)):
    K.column(f'mezzanine__post{k}', (x, 0, -8.2), 4.6, plat, size=0.25)
K.stairs('mezzanine__stairs', 15.0, -4.0, 0.0, 4.6, plat, run_axis='z', width=1.0, direction=-1)

# ------------------------------------------------------------------ expansion, water treatment, electrical, gas, vents
exp = empty('expansion-tank', root, plant_unit='expansion-tank', plant_kind='equipment', plant_group='ExpansionTank')
for k, x in enumerate((15.2, 16.6)):
    cyl(f'expansion-tank__shell{k}', (x, 0.3, -9.8), (x, 2.4, -9.8), 0.6, M['tank_blue'], exp, seg=32)
    sphere(f'expansion-tank__dome{k}', (x, 2.4, -9.8), 0.6, M['tank_blue'], exp, scale=(1, 0.5, 1))
    sphere(f'expansion-tank__base{k}', (x, 0.3, -9.8), 0.6, M['tank_blue'], exp, scale=(1, 0.5, 1))
pipe('expansion-tank__line', [(15.9, 2.7, -9.8), (15.9, 3.2, -9.8), (15.9, 3.2, MZ_R), (13.9, 3.2, MZ_R), (13.9, 1.5, MZ_R)], 0.05, M['copper'], exp, bend=0.15)
wt = empty('water-treatment', root, plant_unit='water-treatment', plant_kind='equipment', plant_group='WaterTreatment')
for k, x in enumerate((14.6, 15.6)):
    cyl(f'water-treatment__vessel{k}', (x, 0.1, -3.6), (x, 1.8, -3.6), 0.32, M['clad_blue'], wt, seg=24)
    sphere(f'water-treatment__top{k}', (x, 1.8, -3.6), 0.32, M['clad_blue'], wt)
    box(f'water-treatment__valvehead{k}', (x, 2.2, -3.6), (0.28, 0.3, 0.28), M['black'], wt)
cyl('water-treatment__brine', (16.9, 0.0, -3.6), (16.9, 1.2, -3.6), 0.45, M['band_white'], wt, seg=24)
cyl('water-treatment__dosing', (13.4, 0.2, -3.4), (13.4, 1.1, -3.4), 0.22, M['stainless'], wt, seg=20)
elec = empty('electrical-panel', root, plant_unit='electrical-panel', plant_kind='equipment', plant_group='ElectricalPanel')
for k in range(5):
    box(f'electrical-panel__cab{k}', (HX0 + 0.55, 1.1, -9.0 + k * 0.85), (0.6, 2.2, 0.82), M['clad_light'], elec, bevel=0.01)
    box(f'electrical-panel__handle{k}', (HX0 + 0.87, 1.1, -9.0 + k * 0.85 + 0.25), (0.03, 0.2, 0.03), M['black'], elec)
box('electrical-panel__bms', (HX0 + 0.55, 1.0, -3.6), (0.6, 2.0, 1.2), M['clad_light'], elec, bevel=0.01)
box('electrical-panel__screen', (HX0 + 0.86, 1.4, -3.6), (0.02, 0.5, 0.8), display_m, elec)
tray = empty('cable-tray', root, plant_unit='cable-tray', plant_kind='structure', plant_group='CableTray')
box('cable-tray__run', (5.0, 6.4, -7.0), (27.0, 0.1, 0.6), M['galv'], tray)
box('cable-tray__drop', (HX0 + 0.55, 4.25, -7.0), (0.6, 4.3, 0.1), M['galv'], tray)
for k, x in enumerate(range(-8, 18, 3)):
    cyl(f'cable-tray__rod{k}', (x, 6.45, -7.0), (x, HH, -7.0), 0.012, M['galv'], tray, seg=6)
gas = empty('gas-train', root, plant_unit='gas-train', plant_kind='equipment', plant_group='GasTrain')
GZ, GY = -5.2, 4.2
pipe('gas-main', [(HX1, GY, GZ), (xs[0] - 0.22 - 0.3, GY, GZ)], 0.06, M['gasy'], gas, system='gas')
box('gas-train__meter', (HX1 - 1.0, 1.4, HZ0 + 0.4), (0.7, 0.9, 0.4), M['iron'], gas, bevel=0.02)
pipe('gas-train__riser', [(HX1 - 1.0, 1.9, HZ0 + 0.4), (HX1 - 1.0, GY, HZ0 + 0.4), (HX1 - 1.0, GY, GZ)], 0.06, M['gasy'], gas, bend=0.2)
for i, b in enumerate(Bs):
    gx = b['x'] - 0.22
    pipe(f'gas-drop-{i}', [(gx, GY, GZ), (gx, 1.6, GZ), (gx, 1.6, b['zr'] - 0.15)], 0.03, M['gasy'], b['top'], system='gas', boiler=i, bend=0.1)
    flue = empty(f'flue-{i}', root, plant_unit=f'flue-{i}', plant_kind='equipment', plant_group='FlueVent', plant_boiler=f'boiler-{i}')
    fx, axx = b['x'] - 0.17, b['x'] + 0.17
    pipe(f'flue-{i}__vent', [(fx, PAD_H + CAB_H + 0.12, b['fz']), (fx, HH + 3.0, b['fz'])], 4 * IN, M['stainless'], flue, system='flue', boiler=i)
    cyl(f'flue-{i}__cap', (fx, HH + 3.1, b['fz']), (fx, HH + 3.3, b['fz']), 4 * IN * 2.1, M['stainless'], flue, seg=28, r2=0.02)
    empty(f'flue-{i}__Anchor_Plume', flue, at=(fx, HH + 3.4, b['fz']))
    pipe(f'air-{i}', [(axx, HH + 2.6, b['fz']), (axx, PAD_H + CAB_H + 0.12, b['fz'])], 4 * IN, M['pvc'], flue, system='air', boiler=i)
    pipe(f'air-{i}__gooseneck', [(axx, HH + 2.55, b['fz']), (axx, HH + 2.85, b['fz']), (axx + 0.35, HH + 2.85, b['fz']), (axx + 0.35, HH + 2.55, b['fz'])], 4 * IN, M['pvc'], flue, bend=0.14)
    neu = empty(f'neutralizer-{i}', root, plant_unit=f'neutralizer-{i}', plant_kind='equipment', plant_group='Neutralizer', plant_boiler=f'boiler-{i}')
    cyl(f'neutralizer-{i}__tube', (b['x'] - 0.65, 0.09, b['zr'] - 0.25), (b['x'] - 1.1, 0.09, b['zr'] - 0.25), 0.07, M['pvc'], neu, seg=20)
# Boiler service clearance marking.
gx0, gx1, gz0, gz1 = xs[0] - CAB_W / 2 - 0.6, xs[-1] + CAB_W / 2 + 0.6, BZ - CAB_L / 2 - 0.25, BZ + CAB_L / 2 + 0.9
for k, (c, s) in enumerate([(((gx0 + gx1) / 2, gz1), (gx1 - gx0, 0.06)), ((gx0, (gz0 + gz1) / 2), (0.06, gz1 - gz0)), ((gx1, (gz0 + gz1) / 2), (0.06, gz1 - gz0))]):
    box(f'hall__Mark{k}', (c[0], 0.004, c[1]), (s[0], 0.006, s[1]), M['yellow'], hall)

K.ANCHORS['equipment'] = {'system-pumps': [4.6, 0.75, PZ], 'hydraulic-separator': [SEP_X, 2.0, SEP_Z], 'manifolds': [7.7, 2.5, -10.8],
                          'expansion-tank': [15.9, 1.4, -9.8], 'water-treatment': [15.2, 1.0, -3.6]}
K.ANCHORS['effects'] = {
    'displays': [{'node': f'boiler-{i}__Display', 'boiler': i} for i in range(2)],
    'plumes': [{'anchor': f'flue-{i}__Anchor_Plume', 'boiler': i, 'scale': 1.0, 'colour': 'steam'} for i in range(2)],
}
v = lambda pos, at: {'position': list(pos), 'target': list(at)}
xm = sum(xs) / 2
K.ANCHORS['tour'] = [
    {'title': 'overview', **v((11, 10.5, 12), (-3.0, 1.8, -5.5))},
    {'title': 'boilers', 'nodes': ['boiler-0__SupplyOutlet', 'boiler-1__SupplyOutlet'], **v((xm + 4.2, 3.6, 3.4), (xm - 0.3, 1.3, -3.4))},
    {'title': 'burnerScreen', 'nodes': ['boiler-{lit}__Burner'], **v((xm + 1.8, 2.0, 2.4), (xm, 1.2, -1.6))},
    {'title': 'connections', 'nodes': ['boiler-{lit}__SupplyOutlet', 'boiler-{lit}__ReturnInlet'], **v((xm + 3.6, 2.8, -5.6), (xm, 1.2, -4.0))},
    {'title': 'separator', 'nodes': ['hydraulic-separator'], **v((3.5, 4.0, -1.5), (-1.2, 2.0, -6.4))},
    {'title': 'pumps', 'nodes': ['system-pumps'], **v((10.0, 4.5, -1.0), (4.6, 1.5, -8.5))},
    {'title': 'manifolds', 'nodes': ['manifolds'], **v((9.0, 6.5, -2.0), (7.7, 4.0, -10.8))},
    {'title': 'overview', **v((11, 10.5, 12), (-3.0, 1.8, -5.5))},
]
K.finish('hotwater', {'position': [11, 10.5, 12], 'target': [-3.0, 1.8, -5.5], 'fov': 35},
         note='Two real Raypak XTherm 1505A boilers (Dryad metadata) in a reference high-bay plant hall; hall, pumps, manifolds and other equipment are a reference arrangement.',
         sources=['Dryad metadata.csv tag 305: Raypak XTherm 1505A x2', 'Raypak 6200.11 p.4', 'Raypak 8652'],
         render_lights=[((x, HH - 0.8, -5.0), 600, 1.2) for x in (-5.5, 1.5, 8.5, 15.5)], ground_obj=gnd, tex_size=2048)
