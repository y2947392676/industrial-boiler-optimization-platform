// Independent local-browser acceptance for the 3D view and Pareto -> experiment flow.
// Run only after the built Django application is ready at 127.0.0.1:8000.
const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const zlib = require('node:zlib');
const root = path.resolve(__dirname, '..');
const output = path.join(root, 'tmp', 'implementation-2026-10-03', 'ui');
const base = new URL(process.env.STEAMLAB_URL || 'http://127.0.0.1:8000');
assert.ok(['127.0.0.1', 'localhost'].includes(base.hostname), 'Acceptance must target a local server');
fs.mkdirSync(output, { recursive: true });

// Decode browser screenshots without adding packages to the application.
function pngPixels(buffer) {
  assert.equal(buffer.subarray(1, 4).toString(), 'PNG');
  let width, height, channels, bitDepth, interlace;
  const chunks = [];
  for (let offset = 8; offset < buffer.length;) {
    const length = buffer.readUInt32BE(offset);
    const type = buffer.toString('ascii', offset + 4, offset + 8);
    const data = buffer.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') {
      width = data.readUInt32BE(0); height = data.readUInt32BE(4);
      bitDepth = data[8]; channels = data[9] === 6 ? 4 : data[9] === 2 ? 3 : 0;
      interlace = data[12];
    }
    if (type === 'IDAT') chunks.push(data);
    offset += length + 12;
  }
  assert.equal(bitDepth, 8); assert.equal(interlace, 0); assert.ok(channels);
  const raw = zlib.inflateSync(Buffer.concat(chunks));
  const stride = width * channels;
  const pixels = Buffer.alloc(stride * height);
  const paeth = (a, b, c) => {
    const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
    return pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
  };
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    for (let x = 0; x < stride; x++) {
      const index = y * stride + x;
      const left = x >= channels ? pixels[index - channels] : 0;
      const up = y ? pixels[index - stride] : 0;
      const upperLeft = y && x >= channels ? pixels[index - stride - channels] : 0;
      const predictors = [0, left, up, Math.floor((left + up) / 2), paeth(left, up, upperLeft)];
      assert.ok(filter <= 4);
      pixels[index] = (raw[y * (stride + 1) + x + 1] + predictors[filter]) & 255;
    }
  }
  return { width, height, channels, pixels };
}

function visualDifference(a, b) {
  assert.equal(a.width, b.width); assert.equal(a.height, b.height);
  let absolute = 0, changed = 0;
  for (let i = 0; i < a.width * a.height; i++) {
    let sum = 0;
    for (let c = 0; c < 3; c++) sum += Math.abs(a.pixels[i * a.channels + c] - b.pixels[i * b.channels + c]);
    absolute += sum;
    if (sum > 24) changed++;
  }
  return { mean_channel_difference: absolute / (a.width * a.height * 3), changed_pixel_fraction: changed / (a.width * a.height) };
}

const result = { passed: false, started_at: new Date().toISOString(), url: base.origin,
  browser_errors: [], console_warnings: [], external_requests: [], failed_requests: [],
  glb_responses: [], visual_checks: {}, languages: [], layouts: [], checks: [] };

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1,
    reducedMotion: 'reduce', acceptDownloads: true, serviceWorkers: 'block' });
  await context.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === base.origin || (url.protocol === 'blob:' && url.pathname.startsWith(base.origin))) return route.continue();
    result.external_requests.push(url.href);
    return route.abort('blockedbyclient');
  });
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  page.on('pageerror', error => result.browser_errors.push(error.message));
  page.on('console', message => {
    if (message.type() === 'error') result.browser_errors.push(message.text());
    if (message.type() === 'warning') result.console_warnings.push(message.text());
  });
  page.on('requestfailed', request => {
    const error = request.failure()?.errorText || '';
    if (!error.includes('ERR_ABORTED')) result.failed_requests.push({ url: request.url(), error });
  });
  page.on('response', response => {
    if (/\.glb(?:\?|$)/.test(response.url())) result.glb_responses.push({ url: response.url(), status: response.status() });
  });
  await page.addInitScript(() => {
    localStorage.setItem('steamlab-language', 'zh');
    localStorage.setItem('steamlab-scene', '3d');
  });

  async function sceneReady() {
    await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
    await page.locator('canvas.boiler-webgl-canvas').waitFor();
    await page.getByRole('button', { name: /^(重置视角|Reset view|Исходный ракурс)$/ }).waitFor();
    await page.waitForTimeout(250);
  }
  async function pause() {
    if (/^(Pause|暂停|Приостановить)/.test(await page.locator('.play-toggle').getAttribute('aria-label') || '')) await page.locator('.play-toggle').click();
    const value = await page.locator('.timeline').inputValue();
    await page.waitForTimeout(400);
    assert.equal(await page.locator('.timeline').inputValue(), value, 'Paused timeline must stop advancing');
    return value;
  }
  async function canvasShot(name) {
    await page.mouse.move(2, 2);
    await page.waitForTimeout(200);
    const buffer = await page.locator('canvas.boiler-webgl-canvas').screenshot({ animations: 'disabled' });
    fs.writeFileSync(path.join(output, name + '.png'), buffer);
    return pngPixels(buffer);
  }
  async function downloadReport(name) {
    const pending = page.waitForEvent('download');
    await page.getByRole('button', { name: '导出报告', exact: true }).click();
    const download = await pending;
    const destination = path.join(output, name);
    await download.saveAs(destination);
    return JSON.parse(fs.readFileSync(destination, 'utf8'));
  }
  async function nav(label) {
    await page.locator('.nav-item').filter({ hasText: label }).click();
  }
  try {
    const bootstrapPending = page.waitForResponse(response => response.url().endsWith('/api/bootstrap/') && response.status() === 200, { timeout: 120000 });
    await page.goto(base.origin+'/legacy/', { waitUntil: 'domcontentloaded', timeout: 120000 });
    const bootstrap = await (await bootstrapPending).json();
    await sceneReady();
    await pause();
    assert.ok(result.glb_responses.some(response => response.status === 200), 'GLB must load successfully from local Django assets');
    const frame = Math.min(55, bootstrap.simulation.timesteps.length - 1);
    await page.locator('.timeline').evaluate((element, value) => {
      element.value = String(value); element.dispatchEvent(new Event('input', { bubbles: true }));
    }, frame);
    const timestep = bootstrap.simulation.timesteps[frame];
    for (const index of [2, 0, 2]) {
      await page.locator('.allocation-row').nth(index).click();
      const selected = timestep.boilers[index];
      await page.waitForFunction(id => document.querySelector('.scene-3d-heading strong')?.textContent?.includes(id), selected.id);
      assert.equal((await page.locator('.allocation-row.selected .op-boiler-name b').textContent()).trim(), selected.id);
      await page.locator('[data-scene-part="burner"]').click();
      const expectedLoad = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(selected.load * 100);
      const actualLoad = await page.locator('[data-scene-metric="load"] b').textContent();
      assert.equal(actualLoad.replace(/\s/g, ''), expectedLoad);
      assert.equal(await page.locator('.timeline').inputValue(), String(frame));
      await page.waitForTimeout(220);
      assert.equal(await page.locator('.timeline').inputValue(), String(frame));
    }
    result.checks.push('B01/B03 selection shows the corresponding API load without advancing the paused experiment');
    await page.locator('[data-view="process"]').click();
    await page.locator('.boiler-scene svg').waitFor();
    assert.equal(await page.locator('.boiler-control[aria-pressed="true"]').count(), 1);
    assert.ok((await page.locator('.boiler-control[aria-pressed="true"]').getAttribute('aria-label')).includes(timestep.boilers[2].id));
    assert.equal(await page.locator('.timeline').inputValue(), String(frame));
    await page.locator('[data-view="3d"]').click();
    await sceneReady();
    assert.equal(await page.locator('.timeline').inputValue(), String(frame));
    assert.ok((await page.locator('.scene-3d-heading strong').textContent()).includes(timestep.boilers[2].id));
    result.checks.push('2D/3D switching retains selection, values and timeline');

    const reference = await canvasShot('canvas-reset-reference');
    let bright = 0;
    for (let i = 0; i < reference.width * reference.height; i++) {
      const p = i * reference.channels;
      if ((reference.pixels[p] + reference.pixels[p + 1] + reference.pixels[p + 2]) / 3 > 110) bright++;
    }
    assert.ok(bright / (reference.width * reference.height) > .01, 'Canvas should contain visible geometry, not just a dark background');
    await page.getByRole('button', { name: '向左旋转', exact: true }).click();
    const rotated = await canvasShot('canvas-rotated');
    result.visual_checks.rotate = visualDifference(reference, rotated);
    assert.ok(result.visual_checks.rotate.changed_pixel_fraction > .005, 'Rotation must change rendered pixels');
    await page.getByRole('button', { name: '放大', exact: true }).click();
    const zoomed = await canvasShot('canvas-zoomed');
    result.visual_checks.zoom = visualDifference(rotated, zoomed);
    assert.ok(result.visual_checks.zoom.changed_pixel_fraction > .005, 'Zoom must change rendered pixels');
    await page.getByRole('button', { name: '重置视角', exact: true }).click();
    const restored = await canvasShot('canvas-reset-restored');
    result.visual_checks.reset = visualDifference(reference, restored);
    assert.ok(result.visual_checks.reset.mean_channel_difference < 4, 'Reset should restore the original view');
    await page.locator('canvas.boiler-webgl-canvas').focus();
    await page.keyboard.press('ArrowRight');
    const keyboardView = await canvasShot('canvas-keyboard-rotation');
    result.visual_checks.keyboard = visualDifference(restored, keyboardView);
    assert.ok(result.visual_checks.keyboard.changed_pixel_fraction > .003, 'Keyboard rotation must change rendered geometry');
    await page.locator('canvas.boiler-webgl-canvas').press('Home');
    await page.mouse.move(2, 2);
    result.checks.push('GLB renders; rotate, zoom, reset and keyboard controls change/restore actual pixels');
    console.log('3D rendering, camera controls and paused-state selection verified.');

    for (const size of [{ width: 1440, height: 900 }, { width: 1920, height: 1080 }, { width: 390, height: 844 }]) {
      await page.setViewportSize(size);
      for (const language of [{ button: 'RU', code: 'ru', label: 'Модель выбранного котла' },
        { button: 'EN', code: 'en', label: 'Selected boiler model' }, { button: '中文', code: 'zh-CN', label: '选中锅炉的三维模型' }]) {
        await page.getByRole('button', { name: language.button, exact: true }).click();
        await page.waitForTimeout(220);
        assert.equal(await page.locator('html').getAttribute('lang'), language.code);
        assert.ok((await page.locator('canvas.boiler-webgl-canvas').getAttribute('aria-label')).includes(language.label));
        assert.equal(await page.locator('.timeline').inputValue(), String(frame));
        const layout = await page.evaluate(() => ({ width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
          canvasWidth: document.querySelector('canvas.boiler-webgl-canvas').getBoundingClientRect().width,
          canvasHeight: document.querySelector('canvas.boiler-webgl-canvas').getBoundingClientRect().height }));
        assert.ok(layout.scrollWidth <= size.width + 2, `${size.width}px ${language.code}: horizontal overflow`);
        assert.ok(layout.canvasWidth > 100 && layout.canvasHeight > 100, '3D viewport remains visible');
        result.layouts.push({ ...size, language: language.code, ...layout });
        if (!result.languages.includes(language.code)) result.languages.push(language.code);
      }
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({ path: path.join(output, `overview-3d-zh-${size.width}x${size.height}.png`), fullPage: true, animations: 'disabled' });
      if (size.width === 1920) await page.screenshot({ path: path.join(root, 'docs', 'assets', 'overview-3d-zh.png'), fullPage: true, animations: 'disabled' });
    }
    result.checks.push('Three languages retain state; 1440x900, 1920x1080 and 390x844 have no horizontal overflow');
    console.log('Three languages and nine viewport/language combinations verified.');
    await page.setViewportSize({ width: 1440, height: 900 });
    const optimizationPending = page.waitForResponse(response => response.url().endsWith('/api/optimize/') && response.status() === 200);
    await nav('优化工作台');
    const optimization = await (await optimizationPending).json();
    const selectedIndex = Math.min(6, optimization.pareto.length - 2);
    const chosen = optimization.pareto[selectedIndex];
    const selectedLoads = chosen.allocations.map(boiler => boiler.load);
    await page.locator('.pareto-point').nth(selectedIndex).click();
    assert.equal((await page.locator('.solution-number').textContent()).trim(), String(selectedIndex + 1).padStart(2, '0'));
    await page.screenshot({ path: path.join(output, 'pareto-selected-before-validation.png'), fullPage: true, animations: 'disabled' });
    const requestPending = page.waitForRequest(request => request.url().endsWith('/api/simulate/') && request.method() === 'POST');
    const simulationPending = page.waitForResponse(response => response.url().endsWith('/api/simulate/') && response.request().method() === 'POST', { timeout: 240000 });
    await page.getByRole('button', { name: '以此方案为初始负荷验证', exact: true }).click();
    const request = await requestPending;
    const submitted = request.postDataJSON();
    assert.deepEqual(submitted.selected_loads, selectedLoads);
    assert.equal(submitted.selection_context.source, 'pareto_selection');
    assert.equal(submitted.selection_context.point_id, chosen.id);
    const response = await simulationPending;
    assert.equal(response.status(), 200, 'Selected-plan simulation should succeed');
    const simulation = await response.json();
    assert.deepEqual(simulation.configuration.selected_loads, selectedLoads);
    assert.equal(simulation.configuration.selection_context.point_id, chosen.id);
    assert.equal(simulation.timesteps.length, submitted.horizon);
    assert.ok(simulation.experiment_id, 'Simulation must be persisted');
    fs.writeFileSync(path.join(output, 'selected-plan-request.json'), JSON.stringify(submitted, null, 2));
    fs.writeFileSync(path.join(output, 'selected-plan-result.json'), JSON.stringify(simulation, null, 2));
    await page.waitForFunction(() => !document.querySelector('.settings-panel .primary-button')?.disabled);
    assert.equal(await page.locator('.error-banner').count(), 0);
    assert.ok((await page.locator('.initial-plan-tag').textContent()).includes('选定初始负荷'));
    const exported = await downloadReport('selected-plan-export.json');
    assert.deepEqual(exported.experiment.configuration.selected_loads, selectedLoads);
    assert.equal(exported.experiment.experiment_id, simulation.experiment_id);
    assert.deepEqual(exported.experiment.timesteps, simulation.timesteps);
    await nav('实验记录');
    const idPrefix = String(simulation.experiment_id).slice(0, 8);
    const exactId = new RegExp('^' + idPrefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '$');
    let row = page.locator('.experiments-panel tbody tr').filter({ has: page.locator('td.mono').filter({ hasText: exactId }) });
    await page.waitForTimeout(250);
    for (let n = 0; !(await row.count()) && n < 5; n++) {
      const next = page.locator('.experiments-panel .pagination button').last();
      if (await next.isDisabled()) break;
      await next.click();
    }
    assert.equal(await row.count(), 1, 'New experiment should be accessible in the saved list');
    const reloadedPending = page.waitForResponse(response => response.url().endsWith(`/api/experiments/${simulation.experiment_id}/`));
    await row.locator('.table-button').click();
    const reloaded = await (await reloadedPending).json();
    assert.deepEqual(reloaded.configuration.selected_loads, selectedLoads);
    assert.deepEqual(reloaded.configuration.selection_context, simulation.configuration.selection_context);
    assert.deepEqual(reloaded.timesteps, simulation.timesteps);
    await page.locator('.control-grid').waitFor();
    assert.ok((await page.locator('.initial-plan-tag').textContent()).includes('选定初始负荷'));
    const reexported = await downloadReport('reloaded-plan-export.json');
    assert.deepEqual(reexported.experiment.configuration, simulation.configuration);
    assert.deepEqual(reexported.experiment.timesteps, simulation.timesteps);
    result.selected_plan = { experiment_id: simulation.experiment_id, point_id: chosen.id, selected_loads: selectedLoads,
      predictor: simulation.metadata.predictor, code_sha256: simulation.metadata.code_sha256,
      request_file: 'selected-plan-request.json', result_file: 'selected-plan-result.json', export_matches_reloaded: true };
    result.checks.push('Clicked Pareto allocation is POSTed, used by saved configuration, exported and restored unchanged');
    console.log('Pareto initial loads verified through POST, saved experiment, export and replay.');

    // One API run only. An explicitly provided matching result may be reused.
    let highDemand;
    if (process.env.STEAMLAB_HIGH_DEMAND_RESULT) {
      highDemand = JSON.parse(fs.readFileSync(path.resolve(process.env.STEAMLAB_HIGH_DEMAND_RESULT), 'utf8'));
      assert.equal(highDemand.configuration.demand_scale, 1.4);
      assert.equal(highDemand.metadata.engine_version, simulation.metadata.engine_version, 'Reused high-demand result must use the same engine');
    } else {
      const highResponse = await context.request.post(new URL('/api/simulate/', base).href, {
        data: { scenario: 'surge', strategy: 'balanced', demand_scale: 1.4, predictor: 'auto', seed: 42, horizon: 120 },
        timeout: 240000, maxRedirects: 0,
      });
      assert.equal(highResponse.status(), 200, 'High-demand API simulation should succeed');
      highDemand = await highResponse.json();
    }
    fs.writeFileSync(path.join(output, 'high-demand-1.4.json'), JSON.stringify(highDemand, null, 2));
    const rows = highDemand.timesteps;
    assert.equal(rows.length, 120);
    assert.ok(rows.every(row => Number.isFinite(row.pressure) && row.pressure > 0), 'High-demand pressure must remain finite and physically positive');
    assert.ok(rows.every(row => Number.isFinite(row.delivered) && row.delivered >= 0 && row.delivered <= row.demand + 1e-7));
    assert.ok(rows.every(row => Math.abs(row.unserved - Math.max(0, row.demand - row.delivered)) < 1e-6));
    assert.ok(highDemand.kpis.unserved_t > 0, 'Demand beyond capacity should be reported as unmet');
    result.high_demand = { file: 'high-demand-1.4.json', reused: !!process.env.STEAMLAB_HIGH_DEMAND_RESULT,
      experiment_id: highDemand.experiment_id, engine_version: highDemand.metadata.engine_version,
      predictor: highDemand.metadata.predictor, code_sha256: highDemand.metadata.code_sha256,
      demand_scale: 1.4, pressure_min: Math.min(...rows.map(row => row.pressure)), pressure_max: Math.max(...rows.map(row => row.pressure)),
      unserved_t: highDemand.kpis.unserved_t, constraint_violations: highDemand.kpis.constraint_violations, kpis: highDemand.kpis };
    result.checks.push('One high-demand 1.4 API run retained with finite positive pressure and explicit actual-delivery shortfall');

    assert.deepEqual(result.browser_errors, []);
    assert.deepEqual(result.external_requests, []);
    assert.deepEqual(result.failed_requests, []);
    result.passed = true;
    result.completed_at = new Date().toISOString();
    result.output = output;
    console.log(JSON.stringify(result));
  } catch (error) {
    result.failure = { message: error.message, stack: error.stack };
    try { await page.screenshot({ path: path.join(output, 'failure.png'), fullPage: true, animations: 'disabled' }); } catch {}
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'ui-3d-results.json'), JSON.stringify(result, null, 2));
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
