# Process cutaways and transparent piping in the 3D overview

December 9, 2026

## Design brief

After trying the earlier See Inside view, the user reported overlapping controls and said it exposed too much of the plant. The update keeps platforms, buildings, steelwork, stairs, and ground surfaces solid. It opens selected process equipment and uses transparent piping to show flow.

## Design references

| Reference | Application |
|---|---|
| Hightopo thermal-power digital twins ([example 1](https://www.hightopo.com/blog/2596.html), [example 2](https://www.hightopo.com/blog/4684.html)) | Keep the plant context visible. Use cutaways or transparency for selected equipment and animate flow inside pipes. |
| SimonZanta's digital-twin cut-plane example | Expose equipment internals with a section plane while preserving the surrounding model. |
| [iTwin.js clipping](https://www.itwinjs.org/v4/learning/display/clipping/) and [Cognite Reveal clipping](https://cognitedata.github.io/reveal-docs/docs/examples/clipping/) | Apply clipping planes or section boxes to industrial models. |
| PlayCanvas PR 9755 and EBGeometry issue 324 | Apply clipping to selected objects. |
| [three.js X-ray discussion](https://discourse.threejs.org/t/xray-function-implementation/65465) and the Babylon occluded-outline discussion | Use a second depth-tested pass to show a faint trace of an occluded object. |
| [Codrops X-ray reveal](https://tympanus.net/codrops/2026/03/23/building-a-dual-scene-fluid-x-ray-reveal-effect-in-three-js/) and BuildingVisualization | Preserve visual contrast by limiting the effect to the area being examined. |

## Equipment and materials

- `frontend/src/v2/components/xray3d.ts` applies one clipping plane per item listed in `plant-xray.ts`. The plane passes through the equipment center and rotates horizontally with the camera. It removes the half facing the viewer. Interior faces are visible from both sides.
- In the coal-fired scene, clipping covers the furnace, cyclone, tail flue, steam drum, windbox, desuperheater, electrostatic precipitator, flue-gas desulfurization tower, stack, and coal bunker.
- In the refinery scene, clipping covers the furnace, burner, economizer, steam drum, deaerator, and stack. In the hot-water scene it covers the two boiler cabinets, front panels, burners, and coupling vessel.
- Exported pipes are rendered as glass at 22% opacity. This also applies to the coal conveyor bridge and the hot-water supply and return headers and flues.
- While See Inside is active, a second depth-tested pass draws a faint 28% trace of flow hidden by other objects. Turning the view off restores the equipment shells and removes their clipping planes.
- The first implementation clipped the rear half because three.js discards the negative side of the plane. The second revision corrected the normal direction.

## Interaction

| Previous overlap | Result |
|---|---|
| Cinematic mode and a step-by-step tour | A single **Process tour** follows the process steps. It spends 8.5 seconds at each step. Pressing Esc, dragging, or scrolling stops it. |
| Moving dots on old paths and glowing flow lines | The glowing lines remain. They use measured flow when available and otherwise follow the existing firing-level inference. |
| Overview color legend and 3D media legend | The 3D legend gives the media colors. The overview keeps the inference note, alarm colors, and an explanation of the scene. |
| Tour controls changed when See Inside was switched off | The step bar, media legend, and tour remain available. See Inside controls the cutaways and glass materials. |
| Step highlighting and alarm colors competed for the same material | The selected equipment glows pale orange. Alarm colors take priority. |
| Duplicate help text | A single help message is available in English, Chinese, and Russian. |

The updated controls are implemented in `PlantTwinV3.vue` and `OverviewPage.vue`. The help message explains the cutaway, glass piping, and illustrative flow directions.

## Verification

The historical checks used a local Django server serving the compiled front end.

| Check | Result |
|---|---|
| `npm run build` | Contract checks, Vue type checking, and Vite build passed. |
| `node scripts/xray-interaction.cjs` | 41/41 across all three scenes. Coverage included default cutaways, flow, equipment selection, process steps, the tour, Esc, restoring shells, preference persistence, English labels, and mobile width. |
| `node scripts/boiler-room-interaction.cjs` | Passed with the updated process-tour check. |
| `node scripts/verify.cjs --skip-build` | Passed in a separate run. See the [verification record](verification.json). |
| Screenshots | [Coal-fired boiler](v2/zhejiang_boiler_2025-shown.png), [refinery boiler](v2/tupras_boiler_2013-shown.png), and [hot-water boilers](v2/hydronic_dryad_2024_b305-shown.png). Earlier revisions are in the local archive. |

The sections, glowing paths, and flames illustrate the process. Flow animation follows measured flow or firing rate, depending on available tags. Equipment dimensions represent a reference layout. The pre-change files are in the local archive under `backups/2026-12-09-cutaway/`.

## Follow-up corrections

Five fan impellers appeared to orbit outside their housings because their geometry used the offset twice. The initialization in `PlantTwinV3.vue` now moves each blade assembly to its rotation axis before applying movement. Checks confirmed that all five centers stay fixed while the impellers rotate.

The desulfurization tower disappeared when clipped because the equipment node also contained the flue leading to the stack. The plane now passes through the tower's largest mesh. Half of the tower is visible, including its rear interior wall.

The cutaway checks passed 41/41 again. The boiler-room checks and front-end build also passed. The earlier files are in the local archive under `backups/2026-12-09-fan-rotor/`.
