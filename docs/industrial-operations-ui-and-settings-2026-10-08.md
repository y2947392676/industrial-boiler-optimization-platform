# Industrial operations UI and settings

Date: 2026-10-08. This time, the existing boiler platform will be modified by studying mature industrial products in accordance with user requirements. Local software realization and validation were recorded, not the factory acceptance conclusion.

## Open a new edition

Run `启动演示.cmd`, open [Operations overview](http://127.0.0.1:8000/#/workspace/overview) or [System settings](http://127.0.0.1:8000/#/workspace/settings). Click `Ctrl+F5` to refresh the old page.

Visitors can view the page and the current settings; changing site configuration requires an administrator. The main library does not add a new test account and does not have a preset administrator password; for the first time, you can create an administrator yourself on the login page.

## Structural and operational changes

| Navigation Group | Pages and Purposes |
| --- | --- |
| Run | Operational overview, event centre: examination of key indicators, trends and events in current experiments |
| Analysis | Open data, model prediction, operational optimization: retention of data sources, model evidence and comparison of programmes |
| Simulate | Dynamic control, experimental records: run and replay simulations, check history and comparative experiments |
| Management | Task centre, system set-up: view back-office tasks, manage account numbers and system configuration |

The top provides site information, current location, simulation replay identifiers, task shortcuts, help, language and account numbers. Desktop sidebars are folded; mobile phones switch pages through a text-based navigation drawer to support keyboard focus, Escape off and screen size switching.

The overview is organized according to "Release Time Key Indicators Trends Processes and Equipment Review Records". Keeps the original unit, calculation logic, 2D/3D and joint playback time. The event centre can be screened by type, relative replay location, and located at the overview to see evidence and manual review. The event is a current simulation record and does not represent access to an on-site alarm.

New Desktop Overview (image in the local project archive)

## Set up what you can do.

| Classification | Functional and practical scope |
| --- | --- |
| General Settings | Admin save site name, description, management list refresh frequency; all users share configurations in the database |
| Interface preferences | Current browser saves language, comfort/tight density, default 2D/3D; default process view is effective next load |
| Account numbers and permissions | Reuse existing login, account information and service-end role management |
| Run and backup | View web pages, databases, computation process status; execute and view backup according to existing permissions |
| Operational audit | Admins view operational records; site set-up modifications are also audited |
| Connect to Notification | Show real on-site data, DeepSeek, mobile phone notification of current unconnected or unconfigured status |

General settings are saved before writing to the database; the current draft is kept and the hint is given when the saving fails or other session is first modified. Refreshing frequency is optional 5 、 10 、 15 、 30 、 60 sec, only affects the management task list and the state of health and does not change the speed of the simulation axis, sampling or background calculation.

System settings and task centres can be accessed individually when model data fail to be loaded to facilitate the inspection of services. The new interfaces are service-end administrator validation, CSRF, field validation, simultaneous copy checking and auditing; hidden buttons in browsers are not the only way to protect privileges.

New version of system settings (administrator status of the independent testing library) (image in the local project archive)

## Which products were referred to?

Studyes Siemens Insights Hub OEE, Ignition Personal/Gateway, ThingsBoard, AVEVA PI Vision, and references to Siemens Industrial Exchange, Grafana and IBM Carbon for navigation, classification and interface specifications. The existing Vue and Django of the project continue to be used using group navigation, station context, trend and event separation, shared settings and personal preferences.

The local project archive contains the industry research and design decisions, including reference links, access limits, and trade-offs. The [source notes](../sources/reference-notes.md) link to the original source register and its checksums for the course documents and whiteboard photo.

## Validation of current round

- The front-end Type Type Type check, Vue type check and build pass. The current chart/3D still relies on building volume tips larger than 500 kB and is not considered to be running error.
- Backend 139 The test was passed and included permissions, verification, conflict and audit tests for new site settings.
- The original login, account number, task/backup/audit flow, mission action, history break, operator review of six groups of browsers.
- A new interface dedicated to 122 check was passed, covering real settings to save and reload, conflict retention drafts, browser preferences, privileges, event positioning, keyboard navigation and trilingual/tridimensional/nine pages layout; Health updates are available at 10 seconds. 35 and another 19 have been saved and no error was observed in the browser running.
- The administrator's cut-off chart captures a short visitor's state before the session is finished and then adds the associated preservation/reloading process to the waiting and reloading process. 10 pass; the old chart is maintained and the new chart and the back-up certificate are available for validation aggregation. This does not change the product code or rerun the whole set of tests.
- Backup via SQLite before the main library moves; old 21 Experiments and other previous durable records, original three sources SHA 256 Verifyes. Tests are written in a stand-alone database; the repository does not write a test site configuration or test account.

Full evidence and log index available. Summary of validations for current round (local project archive). In the first set of implementations, the new interface test encounters an old title assertion; the original set has been passed, then the test synchronizes and acclaims have been amended and the new feature has been added independently. The record of failure is kept and the first set of implementations has not been rephrased as approved.

This round is completed with interfaces and settings. Real industrial data access, DeepSeek analysis and mobile phone delivery are still subsequent integration items; current simulations and open data results are not a substitute for the target plant validation.
