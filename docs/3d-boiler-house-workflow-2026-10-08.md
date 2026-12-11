# 3d boiler house workflow

2026-10-08 In accordance with the user's requirement to “make a 3D model of the entire process”, add boiler boiler fittings to the existing boiler that can be deciphered. A default full-plant view of the local platform is achieved and not posted to the external service.

## Operating Entry

Open < http://127.0.0.1:8000/#/workspace/overview >, view the scene at the " Plant-wide 3D and supporting facilities ". The default layout is: 8 A boiler, support. 1 – 100 table; 2D diagrams and 3D shared browser number settings. Devices already recorded will not be hidden because the number of illustrative stations is reduced; a list of devices will be kept when the 3D capacity is exceeded and a 2D entry is provided.

- Drag to rotate, right to drag to horizontally, roller to scaling; mobile phone to single-touch, double-touch to horizontally zoom in.
- (b) The `failure-wide' and `overlooking' restoration overviews; the plant framework or network can be hidden.
- Click on systems such as gas, water, steam, etc. to highlight the appropriate pipe. The arrow indicates the direction of the connection and does not indicate the state of the flow or valve.
- Click on a list of 3D devices or lower devices to view functionality and data sources and then use Focus Selection Devices to look at the shape.
- Select the mapd boiler to enter the original unit, remove the shell and explode and then return to the plant.
- Keyboard steering keys rotate, Shift + orientation keys horizontally, add or decrease keys scaling, Home adapt to the whole plant, T overlooking. The list of devices provides an option entry that does not depend on a three-dimensional click.

The whole plant is loaded separately from the detailed single furnace model, and the ancillary facilities do not copy the measurements of the boiler; the interface supports Chinese, English and Russian.

## Model content

Default scenario contains **8 A boiler, a boiler. 33 Supporting equipment, 164 Part of the process pipe**. 12 original Blender component.

| System | 3D connection |
|---|---|
| Gas | The entrance to the plant, the repressure measurement components, the gas mother tube, the gas feeders, the gas feeders, the gas support roads. |
| Water. | Raw water filtering/softified components poaching oxygen and connecting to pumps poaching coal on the side of the stoves poaching boilers |
| Steam. | Thermal components for the production of the furnaces; and the deoxygen-heated steam trails. |
| Condensed water. | Production of heat-for-heaters, poachers, poachers, condensed water tanks and refuelling pumps, poachers. |
| Air | The air entrance, the furnaces, the burners, the air entrance. |
| Smoke. | The stoves, the side of the coal, the windmaker, the public pipe, the chimney. |
| Sewage. | Continuous discharges, shimmering cans, flashing, cooling collection; bottom discharges, independent access to cooling collection; then to the treatment boundary. |

The plant uses open steel structures to make indoor equipment and pipes visible. The chimneys are located outside.

The boiler room's original 3D rendering. (image in the local project archive)

## Editable files and recurrences

| Documentation | Purpose |
|---|---|
| `assets/plant/boiler-house.blend` | Complete eight-manufacturing scenes, subsystem networks, stand-alone equipment and hidden reusable original components |
| `assets/plant/layout-8.json` | Coordinates, ports, nodes and direct connections from the same layout function of the web page |
| `assets/plant/asset-manifest.json` | Bytes of assets, SHA256, group names, face numbers and applicable limits |
| `frontend/src/assets/plant-equipment.glb` | Twelve types of toolkit library for web pages, with semantic groups and ports maintained |
| `frontend/src/assets/boiler-context.glb` | Project-wide vision boiler model; single-manufacturing still using the original detailed model |
| `frontend/src/assets/plant-equipment-layout.json` | Device template location, port, medium and indicative tube path |
| `frontend/src/plant-layout.ts` | Common certainty process layout generation function |
| `scripts/build_plant_assets.py` | Blender Original Created Model, GLB Export and scene assembly script |
| `scripts/blender_plant_geometry.py` | Y-up Coordinate Conversion, Curvelines, Francs and Grid Batching Tool |

The original `assets/boiler/dkvr-10-13.blend` and detailed `boiler.glb` remain unchanged. The package components can be edited in Blender by equipment, pipe and internal parts; the web page provides facility selection, focus and system highlight, and the blast decomposition function remains for detailed boilers.

Run on the root directory (Blender path adjusted for actual installation):

```powershell
node scripts/export-plant-layout.cjs
& 'E:/Blender/blender.exe' --background --python-exit-code 1 --python scripts/build_plant_assets.py
& 'E:/Blender/blender.exe' --background --python-exit-code 1 --python scripts/check_plant_native.py
```

Build Next `frontend`. The web page is based on an example of a re-use boiler, facility, and a network of media pipelines; a needs-based drawing takes place when the scene is invisible, and the model and WebGL resources are released when you leave. The plant-wide boiler assets reduce the internal invisibility of liners and fine and tight items, and close to dismantling is still using the original detailed assets.

## Source and range of data

The type of facility is based on the Russian boiler manufacturer's catalogue and publicly available technical information on the steam, water, condensed water and sewage connection reference equipment plant. 13 The source and the status of the visit are shown below. Technical research records (local project archive) and Source Index (local project archive). A picture of the unreusable source website or CAD; add geometry as original.

This is a source-based process layout, which is not yet an on-site recapturing or construction control chart of the target plant. 8 Station or 100 The station does not expand the original 3-group dynamic model; the units of fuel recorded are maintained in kg/h and are not converted to natural gas volume flows. Receiving and inspection records (local project archive).

## Validation completed

- TypeScript contract, Vue type check and formal frontend build pass; Vite keeps the existing big file volume hint.
- Final Build 300 The site-wide browser was checked, including the real model network content, the selection of all assistive facilities, the three-language desktops and mobile phones, and the following: 100 Station layout, frame device identity, static arrow and WebGL are lost. There is no running error, external request or writing request.
- 155 Process sprawl, 380 The location of the primary scene and the endpoint of the pipe are checked. 80 Group perspective versus width, 1, 278, 400 A projection point maintains a drawing margin.
- Yes. 8 It's the stage. 387 Line execution 3, 483 Cross-sampling rays of equipment to take over the absence of crossovers outside the neighbourhood; no coverage of inter-pipe collisions, heat transfer and installation of net spacing certification.
- Existing 2D Plant View 65 Division, Monument Operation 142 Entry re-entry check passed. 21 A copy of the experiment and three source documents for the course were retained; the detailed boiler GLB Hash has not changed.

Physical plant-wide view on the platform (image in the local project archive)
