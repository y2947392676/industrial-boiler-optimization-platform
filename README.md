# Industrial Boiler Intelligent Optimization Platform

A Django + Vue platform for analysing the operation of multiple boilers. The interface is available in English, Chinese and Russian. It covers data ingestion and replay, a 3D process overview, boiler status and alarms, ANN forecasting, multi-objective optimization, simplified MPC, a knowledge graph and an operations assistant.

![Process overview of the Zhejiang coal-fired boiler](docs/research/2026-12-09/cutaway-3d/v2/zhejiang_boiler_2025-shown.png)

## Running from source

The development environment is Windows with Python 3.13, Node.js 22 or newer, and pnpm. Install the dependencies and build the front end:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend run build
```

Before the first full run of the models and checks, restore the SteamGen simulation data from its original source. The script downloads, processes and verifies the data against a fixed source manifest and keeps the original files.

```powershell
.\.venv\Scripts\python.exe scripts/prepare_public_data.py --restore
.\.venv\Scripts\python.exe backend/manage.py migrate
.\Start-Demo.ps1
```

If the DaISy website is temporarily unreachable, put saved copies of `steamgen.dat.gz` and `steamgen.txt` into `data/raw/steamgen/`, then run `scripts/prepare_public_data.py --offline --restore` to verify them and generate the processed files.

The local address is [http://127.0.0.1:8000/v2/](http://127.0.0.1:8000/v2/). A fresh installation uses SQLite by default; create an administrator when the page asks for one. The CSV files, manifests and preparation scripts for the three public historical data sources are in [data/public_ingestion](data/public_ingestion). MySQL installation, data ingestion and day-to-day operation are described in the handbooks below (the Chinese originals are kept next to them in [docs/handbook](docs/handbook)):

- [Installation guide](docs/handbook/installation-guide.md)
- [Operator handbook](docs/handbook/operator-handbook.md)
- [Administrator handbook](docs/handbook/administrator-handbook.md)
- [Plant integration guide](docs/handbook/plant-integration-guide.md) and [tag mapping template](docs/handbook/tag-mapping-template.csv)
- [Operator trial tasks](docs/handbook/operator-trial-tasks.md)
- [Pilot package](docs/handbook/pilot-package.md)
- [Data sources, processing and licences](data/README.md)

## Local verification

```powershell
pnpm --dir frontend exec playwright install chromium
.\.venv\Scripts\python.exe scripts/verify_system.py
```

The verification run uses its own SQLite database and a random loopback port. The [3D interaction and acceptance record](docs/research/2026-12-09/cutaway-3d/说明.md) (Chinese) keeps the interaction results and screenshots from local development.

## Scope of the data and results

The public historical data comes from different equipment and facilities, not from one plant. The 3D cutaways, flow directions and flames illustrate the process; some flow velocities are inferred from the firing level. The optimization and simplified MPC results are based on public data and simulated conditions. Before connecting a real plant, the platform has to be validated against that plant's equipment, measurement points and access rights.

The SustainGym Cogen data is used under its [CC BY-NC-SA 4.0 licence](data/raw/cogen/LICENSE). Sources and citations for SteamGen are in the [data manifest](sources/public_data_manifest.json). Original course materials, full-text papers, videos, the business database and private configuration are kept in a local archive and are not part of this repository.
