# 3d model assets

Update: 2026-10-08. According to the user's request, the generic bedroom cylinder model in the web page is replaced by the original Blender creation model, with access to the unit 3D details of the plant's overview.

The model is based on the public use of -10-13 sit-ins as the basis for the structure. It is a structural reference, partially simplified and attached, and is not a recapitulation or fabrication of specific plant equipment; the three-dimensional shape does not re-mark the existing simulation.

## Usage

1. Opens `http://127.0.0.1:8000/#/workspace/overview`, refreshs existing pages.
2. Select the boiler from the current record, enter "3D condition" and click "Structure View" on the chart; you can also switch directly with the 3D of the overview.
3. The whole machine displays the encirclement and attachments; the “de-shell” hides the five-faced shell and the furnace liner; the “explosive map” expands the components. 0 – 100% Dismantling.
4. list. The hidden widget will not be selected by a canvas click.
5. “Operational readings” retain burners, furnaces and accumulators, steam exports, pressure and safety checks in Annex IV groups. Structure operations do not change release frames or operating numbers.

Supports Russian/English, mobile phones and keyboards. Draging, rolling wheel scaling, arrows, buttons and home also works. Reduces dynamic effects, hides pauses, and WebGL fails to continue with 2D.

## Documentation & Recurrence

| Documentation | Purpose |
|---|---|
| `assets/boiler/dkvr-10-13.blend` | Can edit the whole machine source file; 1, 143 Grid objects, 21 Semantic parent group, keep the changer and use the preview camera when opening. |
| `scripts/build_dkvr_asset.py` | Original creation module, group export and tri-state rendering scripts. |
| `frontend/src/assets/boiler.glb` | Current web-based assets; 68 Grid, 122, 164 Triangular. 3, 598, 684 bytes, no external stickers or network dependence. |
| `assets/boiler/asset-manifest.json` | Practical envelopes, reference scales, nodes, decomposition migrations and GLB Hash. |
| `docs/assets/dkvr-model/assembled.png` | Blender's actual rendering of the whole look. |
| `docs/assets/dkvr-model/internal.png` | Blender actually renders de-shell structures. |
| `docs/assets/dkvr-model/exploded.png` | The component actually rendered by Blender is expanded. |

Revert: Run in the root directory `E:/Blender/blender.exe --background --python scripts/build_dkvr_asset.py`. Actual modeling version 5.2. 2 LTS; Blender is not required to run the web page. The source file retains each display tube, panel and attachment; GLB draws fewer calls by combination of components and materials, and retains a group that can be moved independently. Lights, cameras, and ground do not enter GLB.

## Grouping & Coordinates

Blender is Z Up, GLB is Y Up, in millimetres; Axes X, Front-X. Root Node `BoilerAssembly`. 21 Each of the breakable groups is a brother node, a zero point; `extras.explode` Explicitly uses the GLB model for local Y upward coordinates. The zoom is not used to calculate the physical amount.

| Web Widget | GLB Node |
|---|---|
| Shell Panel | `CasingLeft/Right/Roof/Front/Rear` |
| Fire-resistant lining. | `Refractory` |
| Up / Down | `UpperDrum`, `LowerDrum` |
| The boiler's cold wall. | `WaterWallsLeft`, `WaterWallsRight` |
| Controls on currents | `ConvectionBank` |
| Double burner | `Burner` |
| Gas / Water / Steam / Sewage | `FuelInlet`, `FeedwaterInlet`, `SteamOutlet`, `Blowdown` |
| Safety valve/ instrument/ smoke | `SafetyValves`, `Instruments`, `FlueOutlet` |
| Base shelf / overhaul platform | `SupportFrame`, `ServiceAccess` |

Interface merges the above nodes into one 16 Class. `Connection_Steam/Fuel/Feedwater/Flue` and `Anchor_Label/Focus` It's fixed anchor, not involved in dismantling. `BurnerIndicator` It is still equipment-state lamps and grids from the current relay status, not flame measurements.

## Source and simplification

I'll see you out and out. Reference Check (local project archive) and Source records (local project archive). The total load scanned four pages has been verified and the pan scale is cross-checked with the manufacturer's spare parts catalogue.

- Up / Down Cows 6.990 / 3.587 m;heart height 5.715 / 2.965 m.
- Two burner center high. 1.000 m. Horizontal centre distance 0.800 m;perimeter plane reference 6.86 × 3.83 m.
- Inner diameter of the current widget directory 1.000 m, wall thickness 0.014 m For extrapolation 1.028 m External. Old maps have different wall thickness and total length revisions; they are not certified dimensions of the same device.
- The spatial relationship is based on drawings; the shell partition, valves, burner details, platforms and ladders are original approximations.
- Boilers can be viewed independently and do not provide internal processing structures for the pressurized parts.
- No new water level, flame, temperature field, flue gas stream, valve or stand-alone monomer pressure values have been added.

The STEP/SolidWorks candidate found does not confirm the application of an open permit for distribution, so the model is created on the basis of information. 2017 The annual maintenance records are historical only and do not support the current equipment configuration or M 5 Case model; the product interface did not add school identifiers.

## Achieved and validated

Achieved: `BoilerScene3D.vue` 、 `boiler-structure.ts` 、 `boiler-camera.ts`. The camera calculates the view based on the visible package, the direction, the FOV and the width of the screen; the widget focus uses the real widget envelope. The toolbar is moved to the bottom of the canvas to avoid shielding the frame.

Validation includes creation / tri-state rendering / re-opening of original files, GLB grouping and limited boundaries, type checking and production construction, physical browser dismantling, restoration, visibility, focus, trilingual and cellular interaction. `scripts/dkvr-model-browser.cjs` check the actual download of the GLB with the source document Hashi; `scripts/scene-3d-operations-check.cjs` Keeps original running readings, playbacks, event and failure claims. The final result and the evidence are available. Receiving and inspection records (local project archive). The browser only reads local services and does not create new experiments or accounts; it is not the same as factory acceptances.

## History Version

[A history description of the undercover model](horizontal-boiler-asset-history-2026-10-03.md) Keep previous records. `assets/boiler/boiler.blend` is an old-fashioned source file; The old GLB/ List is at `assets/boiler/legacy-horizontal/`. The old script `scripts/build_boiler_asset.py` is exported to the historical directory to avoid overwhelming the current web asset.
