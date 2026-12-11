# A 3D scene for each data source

Author: Claude. User requests: "There are a few data, their data boilers should be different, so your model should be different... just like the factory's atmosphere." User selects: 305 The building uses the “hot water boiler in the main machine room”; all three are finished and read together.

**State: established as default ( 2026-12-03, the user says "set as default", see 5 Sections** below. 1 – 4 Section is the record of the preview phase. Opens the overview without parameters and remains the old version of the DKVR model (as measured). The preview method:
- This machine: `http://127.0.0.1:8000/v2/?plant3d=v3#/overview`, switch data sources to models
- Exiting preview: `?plant3d=old`. Preview switches are recorded in localStorage in this browser, and the browser is not affected.
After user confirmation, change the default to the new model only `plant-v3.ts` It's... `previewEnabled()` One.

## 1.

| Data Sources | What does the data tell you? | Model (assuming it is stated on the page) | Script |
|---|---|---|---|
| Coal-fired boilers at the Zhejiang Chemical Plant (and its Relay Demonstration Source) | Main Airframe 535 °C, pressure around 9.3 (unit not specified) 60; with bag pressure, one wind, second wind, right and right flue oxygen, cooling valves and cooling water | 75 t/h Class High Temperature High Pressure Cyclical Flow Boiler Island: 40 m Steel Structure Boiler Room (Multiple Platform, Yellow bars,The stairwell. The furnace. Two cyclone separators,The end pipe, Packet and safety valve exhaust, Main steam pipes and thermostats,Coal silos and canal bridges, Dry coal sheds, One wind and two wind,EMPLOYMENT, Two wind turbines. Wet devulcanization towers, 90m chimney, Ashkook, Pipes. | `tools/blender/build_coal.py` |
| TUPRAS Steam boiler at the refinery | Steam approximation 56 t/h、 432 °C、 68.6 kgf/cm2 6.7 MPa; water supply 52 t/h、 142 °C、 96 kgf/cm2; boiler model, unpublished fuel | Refrigerator gas/fuel-type D steam boiler: front wall of burner (two burners, gas valves, combustion management cabinets), wind and wind silencer, car bags, coal saver, 46 m Steel chimneys, aerobic platforms, two water pumps, sewage amplifiers, refiner galleries. | `tools/blender/build_refinery.py` |
| Dryad 305 Building | Two Raypak XTherm 1505A condensed gas hot-water boilers metadata.csv flaring rate, water discharge temperature, water intake temperature | Two boilers by plant size 6200.11..................................... 8652; in a large equipment room (steel structure, screeching): coupling cans (hydro-separated), three system cycle pumps, water partitioners/water collectors 5 ) and overhauling platforms, expansion tanks, soft water and medicine, distribution cabinets and control screens, cable bridges, smoke caps on roofs | `tools/blender/build_hotwater_hall.py` |

Common tools: `tools/blender/plantkit.py` (stairs, beams, supported, fenced platforms, stairwells, temperature-conserving tubes and bends, valves, centrifuges, ground-based light-screened baking, combined export). All generated with basics, no external material.

## 2

- `frontend/src/v2/plant-v3.ts`: Selection by boiler asset type (coal combustion, coal, hot water hotwater, steam boiler) Other data sources, such as simulations, are still using old scenes; The corresponding rules for each scene. For example, a single wind in Zhejiang corresponds to a wind engine, a flue oxygen to a tail pipe and a cooling water to a cooler; 305 water discharge and inflow temperatures correspond to the water discharge and backwater interfaces of the furnaces.
- `frontend/src/v2/components/PlantTwinV3.vue` The image is identical to the old version (dark background, label, alarm colour, frame, mobile light, movie mode). `anchors.json` :
  - Flames: The brightness changes with the level of combustion and no longer draws the flames of the furnace shell.
  - Control screen (305).
  - A chimney of white or hot air.
  - Wind rotor: Swing by wind or smoke.
  - Refinery torches: environmental indicators.
- Film mode: Zhejiang 9 Station, TUPRAS 8 Stand, stand. 305 Total 8 Stations, real-time readings of subtitles with corresponding components, with the camera coming to the station before the subtitles come out, and the tags are moved while on tour.
- `OverviewPage.vue`: New logic is followed only when previews are open, and code paths are the same as old versions when closed.
- Three languages: new `plant.v3.*` Peace treaty 40 the name of the widget, and `overview.flow.{supply,return,hotwater,lastValid,name.coal}`.

## 3. Authentication

| Item | Result |
|---|---|
| GLB Structure Check `tools/blender/check_glb.py` | None of the three scenarios were wrong. Volume: Zhejiang 1.65 MB、TUPRAS 1.40 MB、 305 1.39 MB, old scene. 5.36 MB;per cent 3.7 Thousands of triangles. |
| Interactive `scripts/boiler-room-interaction.cjs` (preview open) | All three sources. 11 / 11 Boiler selection, description box and trend link, video spot selection, film mode, stop, Esc, duplicate, no page error, less dynamic effects, failure to load back |
| Screenshots `scripts/boiler-room-capture.cjs` This is the machine. 8000,Preview Open) | Three data sources with a default perspective and full tour stations, see subdirectories; full Chinese and Russian subtitles (RUS TUPRAS, English Zhejiang already measured); 390 px wide and horizontal spills |
| Default remains unchanged | The absence of parameters is still an old DKVR scene (Flammation, Wind Machine, 7 station cruise) and can be found at `default-unchanged/` |
| Front-end type check, build | Pass. |
| Common acceptance `node scripts/verify.cjs --skip-build` | 21/21:`verify-system/verification.json` |

Blender Render (same space with the home page): `blender-coal.png`, `blender-refinery.png`, `blender-hotwater.png`.m2. Three combinations: `overview-three-scenes.png`.

## 4.

- Zhejiang and TUPRAS have no publicly available boilers, sizes, plant layouts, and the model selects the common pattern by physical parameters. The page describes " reference setting " and " assumptions ".
- 305 Only the boiler type of the building is true, and the rooms and other equipment are set with reference.
- Light points, windmills, white steam are all iconic animations. The system in which the flow is measured moves by flow, and no inference by burning state, as illustrated by the legend.
- Old hot-water boiler room assets (%) `plant-hotwater/` 、 `assets/plant/hotwater/` It's still in the warehouse. It's not used.

## 5 set as default (2026-12-03)

Users look at three models and reply "Setted as Default." Only changes can be made to `frontend/src/v2/plant-v3.ts` `previewEnabled()` (repeated at `backups/2026-12-03-plant3d-default/plant-v3.ts`):
- Opens the overview without parameters, and three data sources, Zhejiang, TUPRAS, 305, directly display their own new models; other data sources, such as simulation, are still old DKVR scenes.
- `?plant3d=old` This browser cuts back to the old model (localStorage) `boiler-plant3d` = `old`), `?plant3d=v3` Cancel.

Validation (8000, frontend re-established):
- No arguments. All three data sources interact. 11 / 11 The scene is coal / refinery / hotwater: `default-on/interaction-<数据源>/`.
- `?plant3d=old` Loading old scenes (sense ready no scene type): `default-on/old-escape-zhejiang/`. 8/11, three unexpired (photograms, movie mode subtitles, Esc) are checked by new components, the old component code has not been changed since e403f1c, not returned.
- Uniform acceptance number 3 Numbers 21 / 21 (default-on/verify- system/verification.json ); the first two failed on the old version (/legacy/) of the navigation keyboard focus (log default-on/verify-failed-logs/run) 1 -browser-interprise-ui.txt), this page does not contain 3D codes, reverts to the old logic's control pass, judged as occasional, not fully identified
