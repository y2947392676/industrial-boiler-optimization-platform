# Overview dashboard panels

December 9, 2026

The instructor asked for the two side panels to follow a large-screen monitoring layout. The redesigned panels keep the 3D scene in the center and move from a status summary to detailed readings and alarms.

| Design reference | Application |
|---|---|
| [Alibaba Cloud DataV](https://help.aliyun.com/zh/datav/datav-6-0/getting-started/introduction-to-data-dashboard-design) | Keep the central visualization prominent and organize the side panels in reading order. Choose charts after deciding what data to show. |
| [Ant Design visualization guidelines](https://ant.design/docs/spec/visualization-page-cn) | Group key metrics in a grid of cards. |
| [Large-screen visualization examples](https://www.woshipm.com/pd/3770137.html) and [design guide](https://www.woshipm.com/pd/1782868.html) | Lead with an overview and give details a clear visual hierarchy. |

The changes are in `OverviewPage.vue` and the English, Chinese, and Russian translations. Each panel has a blue title marker, a gradient header, and monospaced numeric readings. Red, orange, and yellow are reserved for alarms.

## Left panel

1. **Plant status.** A one-line summary and four indicators cover boilers reporting data, active alarms, unacknowledged alarms, and background services. The panel also shows the sample number, read time, and any synthetic-fault notice.
2. **Key readings.** A two-by-two grid shows the value, unit, data status, and position within the recent normal range. The existing range bars still show the normal band, limits, and trigger value.
3. **Trend.** Switch between four readings. The area chart shades the recent normal range and shows the upper and lower scale values. It links to the trends page.

## Right panel

1. **Boilers.** Each row shows the boiler name, status, and firing level relative to its recent high. The 3D flame uses the same data.
2. **Media flow.** Each medium uses the color in the 3D legend. The bar shows flow or firing level relative to its recent high, with an explicit measured or inferred label. The hot-water scene has no flow tag, so the panel uses firing level. Its bar does not use the fixed pump speed from the animation.
3. **Current alarms.** High, medium, and low alarm counts appear above the existing list. Selecting an alarm still locates the associated equipment.

The left panel is 340 pixels wide and the right is 320 pixels. The center region adjusts to fit. All readings come from the existing screen, readings, and alarm APIs.

## Verification

| Check | Result |
|---|---|
| `npm run build` | Passed |
| `node scripts/xray-interaction.cjs` | 41/41 |
| `node scripts/boiler-room-interaction.cjs` | Passed |
| `node scripts/verify.cjs --skip-build` | Passed in a separate run |
| Screenshot | [English replay view](overview-en.png) |

The complete test logs, other screenshots, and the pre-change backup `backups/2026-12-09-bigscreen/` are in the local project archive.
