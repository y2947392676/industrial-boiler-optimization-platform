// Local acceptance: real measured-control run -> persistence -> replay -> verified export.
// Creates one explicitly synthetic experiment in the local database.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const root = path.resolve(__dirname, '..');
const out = path.join(root, 'docs', 'research', '2026-10-04', 'screenshots');
fs.mkdirSync(out, { recursive: true });
const base = process.env.STEAMLAB_URL || 'http://127.0.0.1:8000';
assert.ok(['127.0.0.1', 'localhost'].includes(new URL(base).hostname));
const result = { date: '2026-10-04', passed: false, checks: [], browser_errors: [], external_requests: [] };
const check = label => result.checks.push(label);
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true, reducedMotion: 'reduce', serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === base || url.protocol === 'blob:') return route.continue();
    result.external_requests.push(url.href); return route.abort();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  page.on('pageerror', error => result.browser_errors.push(error.message));
  await page.addInitScript(() => { localStorage.setItem('steamlab-language', 'zh'); localStorage.setItem('steamlab-scene', '2d'); });
  async function nav(index) { await page.locator('.nav-item').nth(index).click(); }
  async function pause() {
    const button = page.locator('.play-toggle');
    if (/^(Pause|暂停|Приостановить)/.test(await button.getAttribute('aria-label') || '')) await button.click();
  }
  async function exportJson(name) {
    const pending = page.waitForEvent('download');
    await page.getByRole('button', { name: '导出报告', exact: true }).click();
    const download = await pending;
    const destination = path.join(out, name);
    await download.saveAs(destination);
    return JSON.parse(fs.readFileSync(destination, 'utf8'));
  }
  try {
    await page.goto(base+'/legacy/', { waitUntil: 'networkidle' });
    await page.locator('.operator-workspace').waitFor();
    await pause();
    await nav(4);
    await page.locator('[data-control-setup]').click();
    await page.locator('#controller-mode').selectOption('estimated_sequence');
    await page.locator('#sensor-profile').selectOption('degraded');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('#control-predictor').inputValue(), 'physics');
    assert.equal(await page.locator('#control-predictor').isDisabled(), true);
    assert.equal(await page.locator('.pending-settings').isVisible(), true);
    check('Selecting measured mode fixes the predictor to physics and marks settings pending');
    const pendingRun = page.waitForResponse(response => response.url().endsWith('/api/simulate/') && response.request().method() === 'POST', { timeout: 120000 });
    await page.locator('.scenario-toolbar .primary-button').click();
    const response = await pendingRun;
    assert.equal(response.status(), 200);
    const experiment = await response.json();
    const posted = response.request().postDataJSON();
    assert.equal(posted.controller_mode, 'estimated_sequence');
    assert.equal(posted.sensor_profile, 'degraded');
    assert.equal(experiment.timesteps.length, 120);
    assert.equal(experiment.metadata.predictor.actual, 'physics');
    assert.equal(experiment.metadata.predictor.report_sha256, null);
    assert.equal(experiment.metadata.ann_in_control, false);
    assert.equal(experiment.metadata.engineering_validation.status_at_run, 'ready');
    assert.ok(experiment.metadata.engineering_validation.control_report_sha256);
    assert.deepEqual(experiment.kpis.initial_state, experiment.baseline.kpis.initial_state);
    result.experiment_id = experiment.experiment_id;
    result.kpis = experiment.kpis;
    check('Real 120-minute run uses measured states and identical initial conditions for MPC and PI');
    await page.locator('.scenario-toolbar .primary-button:not([disabled])').waitFor();
    assert.equal(await page.locator('.pending-settings').count(), 0);
    assert.ok((await page.locator('.engine-caption').textContent()).includes('三段 MPC'));
    await page.screenshot({ path: path.join(out, 'control-measured-zh.png') });
    await nav(0); await pause();
    const staleFrame = experiment.timesteps.findIndex(row => row.events.includes('measurement_stale'));
    assert.ok(staleFrame >= 0);
    await page.locator('.timeline').evaluate((input, frame) => { input.value = String(frame); input.dispatchEvent(new Event('input', { bubbles: true })); }, staleFrame);
    await page.locator('[data-control-setup]').click();
    const summary = page.locator('.observer-summary');
    assert.ok((await summary.textContent()).includes('控制前估计压力'));
    const summaryValues = await summary.locator('dd').allTextContents();
    const row = experiment.timesteps[staleFrame];
    assert.equal(summaryValues[0].trim(), `${row.measurement.control_state_step} 分钟`);
    assert.ok(summaryValues[1].includes(row.observer.pressure_bar_abs.toFixed(3)));
    assert.ok(summaryValues[3].includes(String(experiment.kpis.measurement_fallback_steps)));
    await page.screenshot({ path: path.join(out, 'measured-settings-zh.png') });
    await page.keyboard.press('Escape');
    await page.locator('[data-view="events"]').click();
    assert.ok((await page.locator('.operator-workspace').textContent()).includes('测量过期'));
    check('Stale measurement event and observer diagnostics show the pre-control timestamp, distinct from output time');
    await nav(5);
    const firstExport = await exportJson('measured-experiment-export.json');
    assert.deepEqual(firstExport.experiment, experiment);
    assert.ok(firstExport.engineering_control);
    assert.equal(firstExport.engineering_control.comparisons.length, 36);
    assert.equal(firstExport.engineering_control.report_sha256, experiment.metadata.engineering_validation.control_report_sha256);
    assert.equal(firstExport.control_model, null);
    check('Export attaches only the matching, source-verified controller report and preserves complete diagnostics');
    // Change pending options, then reload the saved record to check restoration.
    await nav(4); await page.locator('[data-control-setup]').click();
    await page.locator('#controller-mode').selectOption('standard'); await page.keyboard.press('Escape');
    await nav(5);
    const record = page.locator('.experiments-panel tbody tr').filter({ has: page.locator('td.mono', { hasText: String(experiment.experiment_id) }) });
    await record.first().locator('.table-button').click();
    await page.locator('.control-grid').waitFor();
    await page.locator('[data-control-setup]').click();
    assert.equal(await page.locator('#controller-mode').inputValue(), 'estimated_sequence');
    assert.equal(await page.locator('#sensor-profile').inputValue(), 'degraded');
    await page.keyboard.press('Escape');
    assert.equal(await page.locator('.pending-settings').count(), 0);
    check('Saved record restores its original control and sensor modes after pending settings were changed');
    await page.route('**/api/engineering/', route => route.fulfill({ json: { schema_version: 'engineering-validation-v1', status: 'stale', source_hashes_valid: false, components: { control: { status: 'stale' } }, comparisons: firstExport.engineering_control.comparisons, checks: [], provenance: { report_sha256: { control: experiment.metadata.engineering_validation.control_report_sha256 } } } }));
    await page.locator('[data-engineering-open]').click();
    await page.locator('.engineering-validation').waitFor();
    assert.equal(await page.locator('.ev-control-table').count(), 0);
    assert.ok((await page.locator('.ev-report-state').textContent()).includes('重新'));
    await page.keyboard.press('Escape');
    await nav(5);
    const staleExport = await exportJson('measured-experiment-stale-export.json');
    assert.equal(staleExport.engineering_control, null);
    assert.equal(staleExport.experiment.metadata.engineering_validation.control_report_sha256, experiment.metadata.engineering_validation.control_report_sha256);
    assert.deepEqual(staleExport.experiment.timesteps, experiment.timesteps);
    check('Stale evidence hides numerical claims and is omitted from exports without discarding the original experiment');
    assert.deepEqual(result.browser_errors, []); assert.deepEqual(result.external_requests, []);
    result.passed = true;
  } finally {
    fs.writeFileSync(path.join(out, 'integration-checks.json'), JSON.stringify(result, null, 2));
    await browser.close();
  }
  console.log(JSON.stringify({ passed: result.passed, experiment_id: result.experiment_id, checks: result.checks.length }));
})().catch(error => { console.error(error); process.exitCode = 1; });
