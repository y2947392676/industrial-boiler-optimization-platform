# Horizontal boiler asset history

> History: The web page has been switched to 2026-10-08 [The Zips, the decomposed model.](3d-model-assets.md). The following sizes, screenshots and authentications are in the current bedroom model; their GLB / List is available at `assets/boiler/legacy-horizontal/`, and the original script is exported to the historical directory and no longer covers the current assets of the web page.

Production date: 2026-10-03. Model by project script in Blender 5.2. 2 Created in LTS for a local three-dimensional operation. The industrial boiler screens recognized by the reference user understand the pattern of the equipment, without downloading or replicating the manufacturer's model, trademark, poster and school logo.

## Documentation & Recurrence

- `scripts/build_boiler_asset.py`: Full Modelling, GLB Optimizing Export and Previewing Scripts.
- `assets/boiler/boiler.blend`: Editable source file, maintain 361 independent geometric object and reverse angle changer; include independent `PreviewStudio` preview light, camera and ground.
- `frontend/src/assets/boiler.glb`: Browser assets, 2, 281, 012 bytes, 51 grids, 70, 456 triangles, 10 PBR materialsNo external stickers, decodors, fonts or network dependency.
- `assets/boiler/asset-manifest.json`: Machine readable coordinates, boundaries, names, sizes and display limits.
- `docs/assets/boiler-model-preview.png`: Preview of the final source model actually rendered in Blender, non-image-generated effects map.

In the project root directory:

```powershell
& 'E:/Blender/blender.exe' --background --python 'scripts/build_boiler_asset.py'
```

Scripts recreate the above assets. The Blender source file retains a fine object, and the browser GLB combines parts and materials to export in order to reduce the drawing of calls. The running web page does not need to be installed or started.

## Coordinates and nodes agreed upon

The Z axis inside Blender is up, the glTF/GLB exported is up on the Y axis; the boiler is long X and the burner is in the X negative direction. The GLB does not preview the ground, camera or light.

Geometric encirclement box approximately: the smallest `(-3.2385, 0, -1.11)` Max `(2.6150, 3.5830, 1.5350)` Long 5.854 Rice, high. 3.583 Rice, wide 2.645 Rice. The minimum seat is Y = 0. The parent component may be based on the actual encirclement box centered and scaled after loading, and should not be reduced to the physical mass of a boiler separately.

The root node is `BoilerAssembly`. Semantic groups include:

| Nodes | Contents |
| --- | --- |
| `PressureVessel` | Metal cylinder shell, temperature-conservation belt, back-end header |
| `FrontServiceDoor` | Pre-repair doors, sealed edges, 24 perimeter bolts, door locks and chains |
| `Burner` | Incendiaries, electrics, wind safety nets and control boxes |
| `SupportFrame` | The sled, the beams and the saddles attached to the shells. |
| `ServiceAccess` | Griding and overhauling platforms, fences, exterior ladders and pedestals |
| `SteamOutlet` | Steam exports, French and static hand wheels |
| `SafetyValves` | Looks like two spring valves. |
| `FuelInlet` / `FeedwaterInlet` | Fuel and water feeder, filtration/valve shape, connection to Frank |
| `Instruments` | Static pressure surface shell with no value and no pointer |
| `FlueOutlet` | The back of the trunk and the smoked-out interface |

`BurnerIndicator` It is also the name of the independent grid and the name of the specific material, which can be used to display the front-end operational status. It does not represent real combustion measurements. Other material names include: `ShellStainless` 、 `BoilerPaint` 、 `FittingSteel` 、 `MachinedEdges` 、 `ServiceTeal` etc.; all of which are exportable base metal/coarse PBR materials.

GLB coordinates for named anchor:

| anchor | Coordinates X/Y/Z, metres |
| --- | --- |
| `Connection_Steam` | `(1.54, 3.40, -0.04)` |
| `Connection_Fuel` | `(-1.59, 0.64, 0.81)` |
| `Connection_Feedwater` | `(2.34, 0.63, 1.08)` |
| `Connection_Flue` | `(2.31, 3.12, -0.05)` |
| `Anchor_Label` | `(0.10, 3.78, 0)` |
| `Anchor_Focus` | `(0.10, 1.65, 0)` |

## Data implications and visual boundaries

This asset represents the form of a general industrial boiler, which is not modelled on the specific equipment CAD, measured size, or safety design standard, and is not a digital twin of equipment manufacture or calibrated. Valves, safety valves, meters, and smoke vents are static structures. The model does not have a fictional water level, valve opening, internal temperature field, flue gas composition and emission values. The true operating value is provided by the existing simulation API; the independent pressure state of the three boilers is currently non-existent.

The model does not have a manufacturer, school or product trademark. Codes and geometry are originally created for this project and no third-party model permits have been introduced. External reference screenshots are used only to understand generic patterns and are not included on the GLB web page.

## Validation of current round

Blender scripts are actually running, GLB is exported, editable source files are saved and final rendering is checked. First round shows that the middle of the ladder is penetrating into the shell, which is changed to the full external ladder and topboarding platform. GLB structural check confirmed: valid glTF 2.0, the key points are complete, only one `BoilerAssembly` Scene nodes, no cameras/lights/ground, no external buffer zone and paste, size less than 3 MB. The final look and play under the page light is supplemented by the front-end receipt and inspection records.

## 2026-10-08: from physical presentation to widget performance check

Opens the 3D profile of the operator's overview, selects the boiler in the device list, and then points to the model widget, circle number or widget button.(a) Current components are bright and green; Highlight the choice, not calling the police. Drag is still used for rotation and moves beyond 5 pixels do not trigger the widget selection; Keyboard buttons can be used to select the widgets and use direction keys, add or decrease keys, and home operating perspective.

| Widget | Geometry | Current Playback Readers | Questions of interpretation |
| --- | --- | --- | --- |
| The burner. | Burner、FuelInlet | Fuel, load instructions, model efficiency. | How does fuel turn into effective calorie at this pace? |
| The furnace and the heat. | PressureVessel、FrontServiceDoor | It's hot, it's hotter than the previous frame, it's hotter, it's hotter. | Why is there a delay in the production of the gas when the load changes? |
| The steam exit. | SteamOutlet | Fuel production, physical delivery at all stations, gas supply gap at all stations | Why can't it be mixed with the actual delivery of the gas from this furnace and the entire station? |
| Pressure and security annex | SafetyValves、Instruments | Public mother tube pressure, recording pressure up and down, all-stop release quality | Relationship of the mother tube stockpile to the pressure boundary |

The Focus Widget changes only the lens; View the whole principle opens the description of the current process. The previous frame, the next frame, and the event button suspend and position the same playback, and the model does not have a stand-alone clock. The event area displays the starting point of the three recorded station-wide events that are the closest to the current frame, and can also open the full list of events; no full station events are attributed to the selected widget failure.

Thermal change is calculated by aligning the adjacent frame with the device ID `E[k] - E[k-1]`; where the first frame, front frame is missing or any value is missing `—`. Show " unknown" when the available capacity is unknown, not default normal; missing loads no longer prevent viewing the model and the rest of the active fields. Fuel, efficiency, vapour and heat storage are derived from simulation records and 3D geometry and security attachments do not have a new independent sensor, control command or valve state.

At `frontend/src/components/BoilerScene3D.vue`, at `boiler-scene-inspector.ts` and at `OperatorWorkspace.vue`. 3D still uses as-needed mapping, concealment, suspension and unloading of releases; Supporting Chinese, English and Russian, reducing dynamic effects preferences, and cutting back to the two-dimensional diagram after the failure of WebGL.

New version of the actual interface: 3 minutes of temperature and adjacent frame change in this furnace (local project archive). The values in the figure are derived from existing local simulation records and are not measured by the plant.

Validation: TypeScript contract check, Vue type check and Vite production build pass. `scripts/scene-3d-operations-check.cjs` It's... 142 Passed through the browser, covering readings of four components, the same playback frame, actual grid-ray clicks, drag-and-drop, keyboard and hotspot selection, event positioning, Chinese-Russian, Russian-speaking, Russian-language, Russian-language, Russian-language, Chinese-language, Russian-language, Russian-language, Russian-language, Russian-language. 375 Pixels, 844 Pixels across screens, magnifying text, missing detection, reduction and parent tube pressure risk. 12 Subpainting pixels check and normal up and down scroll confirmation models are visible; the actual missing WebGL context allows the return of 2D and the retention of the drop position. The unusual input of duplicate device ID is rejected by the existing contract. Risks and missing detectors are only present in the browser response intercept; no backend or offline requests are initiated by this round browser check.

The original validation report is available at `tmp/scene-3d-2026-10-08/acceptance/verification.json`. After local service starts, you can set up `STEAMLAB_UI_URL` to point to the service and execute `node scripts/scene-3d-operations-check.cjs` over. Only the old load locator of the historical script `scripts/ui-3d-smoke.cjs` is updated to the widget reading locator and checked for syntax, and it does not run the complete process that contains the creation of the experiment.
