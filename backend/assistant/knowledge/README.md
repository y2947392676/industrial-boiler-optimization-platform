# Platform knowledge bundle

Maintainers update this bundle from the source code and verified references. It documents platform behavior and operating concepts. Current equipment and service status come from the assistant's operational tools. The original validation used the fixed offline client.

## Loading and citation

For each new `AgentRun`, `agent/service.initialize()` loads `platform_profile` and selects up to two additional topics using English, Chinese, or Russian keywords. It reads only allowlisted documents and their source fingerprints. The interface language controls the language of the bundle.

The topics cover the platform overview, navigation, data dictionary, forecasting, computational jobs, and troubleshooting. The first version uses topic keywords. Its knowledge context complements tools for events, readings, forecasts, and jobs. The status and error summary tools query recorded heartbeats and failure categories. The toolset version is `operator-tools-v3-rootcause`.

The loader records the context as a step with `kind=context` and `tool_name=platform_knowledge`. The snapshot contains the bundle version, manifest SHA, document SHAs, source names, and capture time. Resumed jobs use that snapshot. New jobs load the current version. The evidence API exposes old snapshots independently of the version on disk.

Cite a step and a fact path of the form `data.documents[index].facts.fact_name`. Version strings, hashes, source filenames, and whole objects are metadata. The existing numeric and unit validation applies to measurement evidence.

## Budgets and source changes

Each local document is limited to 32 KiB. The bundle context is limited to 12 KiB and counts toward the 48 KiB task input budget. Loading fails when required context exceeds the budget.

The task fails before calling the model if a document hash, source file, or toolset version differs from the manifest. Error codes include `knowledge_hash_mismatch`, `knowledge_source_changed`, `knowledge_unavailable`, and `knowledge_invalid`. Review the changed source before updating the manifest.

Run the read-only check from the project root:

```powershell
.\.venv\Scripts\python.exe scripts/update_agent_knowledge.py
```

After review and backup, write a new bundle version with the actual review date. The command below shows the required arguments. Then rerun the read-only check.

```powershell
.\.venv\Scripts\python.exe scripts/update_agent_knowledge.py --write --version platform-2026-10-24.1 --reviewed-on 2026-10-24
```

The script rejects updated content or sources under an existing version. Review the loader allowlist when adding managed documents or sources.

## Verification

The isolated SQLite tests for `assistant.knowledge` cover loading, language and topic selection, source drift, versioned snapshots, permissions, and numeric, unit, and metadata citation rules. Use an explicitly isolated test database.

```powershell
.\.venv\Scripts\python.exe scripts/verify_agent.py --knowledge-browser --output tmp/knowledge-browser-new-run
```

Choose a new output directory. The browser check uses an isolated database, synthetic accounts, a random loopback port, and a fixed fake client to check the chat launcher, languages, and evidence panel. It makes no requests to DeepSeek.

For a manual offline demo, launch `启动Agent离线演练.cmd` and open the assistant panel. Try “What does this system do?”, “Where does the forecast data come from?”, or “What should I check if forecasts stop updating?” These examples exercise the offline workflow. Real-model interpretation requires a separate integration test.
