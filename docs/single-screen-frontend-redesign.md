# Single screen frontend redesign

Date: 2026-10-02. Based on user feedback on existing interfaces, the information density and layout of current applications continues to support Russian, English and Chinese.

## Changes

- Replaces the title with a simple page name, scene handler. The desktop page allocates space to the viewable area.
- The operational overview shows four indicators, three boiler diagrams, selected equipment status, playtime axis, supply and demand trends, and stress response.
- Redraw boilers, shared steam mother tubes, water and fuel lines. Animation is suspended, and boilers support mouse and keyboard selection; water levels and burning instructions are still instructional.
- The trend map draws coordinates by the actual size of the container, and does not compress the text with the fixed SVG canvas. Optimizing the candidate dots to fit the range by the actual values, still showing the units and scales.
- Open Data Sheets show the corresponding columns simultaneously when selecting variables by line break; the experimental list is page-by-view height. Keep all the lines returned from the current interface and the original complete data is accessed by linking to the source.
- Simplify the resident statement while retaining the data type, unit, model boundary entry, model baseline and teaching assumptions.
- Pages declare the use of an application translation to avoid the browser autotranslation of terms; the language switch is still controlled by the RU/ EN/ Chinese button.

A " one screen " means that the core of each desktop work page does not need to be scrolled; six work pages are rotated through navigation and long tables are viewed by turning pages. Cell phones and tablers keep a normal vertical reading layout and do not compress desktop contents into small words.

## Open Source Reference

Only the open interface model is used here, and no code is imported or installed for these items.

| Items for information | Check open source permission | This time, learn from it. |
| --- | --- | --- |
| [FUXA](https://github.com/frangoteam/FUXA) | [MIT](https://github.com/frangoteam/FUXA/blob/master/LICENSE) | Industrial process images, conduits and equipment state-of-the-art;[ Official note](https://frangoteam.github.io/FUXA/) |
| [Grafana](https://github.com/grafana/grafana) | [AGPL v3](https://github.com/grafana/grafana/blob/main/LICENSE) | (b) The panel grid allocated to the screen;[ Layout Document](https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/create-dashboard/) |
| [Tabler](https://github.com/tabler/tabler) | [MIT](https://github.com/tabler/tabler/blob/dev/LICENSE) | Close navigation, toolbars, page break tables and consistent spacing of components;[ Layout Document](https://docs.tabler.io/ui/layout) |

The above-mentioned licences are intended only for open-source warehouses, and do not represent payment for the same brand or full-cost enterprise versions.

## Authentication

Browser Matrix uses independent headless Chrome and local Django 8000 Port. Checks the behaviour of page spills, content tailoring, button boundaries, embedded scrolls, trilingual and real page breaks.

The results of the final validation and amplification are presented in the same catalogue as the First Version of the Validation Record. The modified version does not contain additional model training and does not change the level of evidence for the model and simulation results.
