# Software delivery and verification

This round of delivery consists of a local software package with a versioned manifest and a reproducible verification process.

## Run the regression checks

From the project root, set up Python, Node.js, and pnpm:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend test
```

Linux/macOS `.venv/bin/python`;or can run directly `python scripts/verify_system.py`. `STEAMLAB_PYTHON` 、 `STEAMLAB_NODE` You can specify that you have installed an interpreter that does not write to the repository's personal path. The Python version that is validated on this machine and the version that relies on is written to the delivery list. The model uses a locked job/ scikit-learn environment; the version is not compatible without retraining.

Playwright is a lock development dependent for frontend, loaded locally from the project first. The browser gives preference to Playwright's installed Chromium, and then finds the system Chrome/Edge. If you have no browser, you can run `pnpm --dir frontend browser:install`, or set up `CHROME_PATH`. `PLAYWRIGHT_MODULE` is only covered as visible compatibility and no longer defaults to search for an individual Codex cache.

Uniform runner execution in sequence: strict contractual type inspection, overall type inspection and production construction; Four Django app backend tests; Delivery of integrity test and front-end contract/inverse check;(a) To implement relocation in the new independent bank; Select the free loopback port to start supervisor, Wayress and worker; Check data, default models and project reports; Perform actual browser accounts, tasks, reviews, backups and cancellation/retest processes; Close the service and confirm port release.

Each result written `tmp/refinement-2026-10-04/delivery/verify-随机ID`. The directory contains a test database and a fixed test account number, which is only a quarantine receipt and inspection folder and does not copy or overwhelm the user database. 8000 Ports are never used to write acceptances. Failures also keep logs and failure intercepts and clean up services.

`pnpm --dir frontend test:browser` Reuses the built front-end, skipping only the build-and-back-end tests. It still creates a new isolation library and does not use the actual platform as a test database. `ui-smoke` 、 `ui-3d-smoke` One screen. `viewport-check` Retain it as a historical script and no longer as a new uniform revenue entry.

## Packages, version lists and verification

Create package by current return:

```powershell
.\.venv\Scripts\python.exe scripts/delivery.py build --version 2026.10.04
.\.venv\Scripts\python.exe scripts/delivery.py verify "tmp\refinement-2026-10-04\delivery\packages\所选版本.zip"
```

The output file name contains both the text and content fingerprints and does not cover the archive already in place. ZIP is available both internally and externally `delivery-manifest.json` Or a counterpart. `.manifest.json`, the bytes of each file are recorded with SHA 256, Python/dependent version, database migration files, validation portals and data source permits.

The package contains backend source code and migration, frontend source code and dit, list of original open data/processing results/sources, trained models and model reports, relying on locks, starter and recovery instructions. Clear exclusion of user database, database backup, `.local` 、 `.secret` The database also contains a SQLite online back-up process that cannot be blended into a shared software package.

Hash verifies that damage, omissions, or document changes are found, and are not digital signatures of the publisher. The open data retain their respective actual permissions: Cogen's non-commercial/same terms of sharing, SteamGen's non-confirmation of standard permits are entered in the list; local packing does not create additional use or re-issuance authorizations.

## Clean Catalogue Restoration Exercise

```powershell
.\.venv\Scripts\python.exe scripts/delivery.py rehearse "tmp\refinement-2026-10-04\delivery\packages\所选版本.zip"
```

Exercise to unplug all ZIP entries and lists into the new empty directory; Deny routes across borders, additional entries, private running documents and overwhelm existing directories. Each software file, installed Python-dependent version and migration compatibility is then checked, a completely new database is created and the Web/worker in the recovery directory is actually activated, three sets of open data, default predictors and source code matching project reports are read and the testing service is finally closed.

The results of the exercise are recorded at `tmp/refinement-2026-10-04/delivery/rehearsal-随机ID/rehearsal.json`. It proves that “the package can be started from a clean catalogue in the existing Python and lock-in environment of the machine.” The user accounts, existing experiments, operating systems or whole units are not restored and cannot be written as a complete plant restoration exercise.

When the package is actually received, you can first run the authentication software and Python dependencies in the package at `python scripts/delivery.py preflight`, and then build a new library using the Unified Runner. When the old experiment needs to be recovered, a separate test of the private database snapshot, the discontinuation of services and the restoration of the old library will be carried out in accordance with the Local Operation and Recovery Manual; Do not reset the new library exercise as old data.

Playwright installation and browser found on:[ Official Library](https://playwright.dev/docs/library)、[ Official Browners](https://playwright.dev/docs/browsers).
