// Factory overview checks against a real local service. No API writes or fake sensor data.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium, launchOptions, isolatedConfig } = require('./browser-runtime.cjs');
const { base, out } = process.env.STEAMLAB_UI_URL ? (() => {
  const base = process.env.STEAMLAB_UI_URL.replace(/\/$/, '');
  assert(['localhost', '127.0.0.1'].includes(new URL(base).hostname), 'Read-only UI checks require a local service');
  const out = path.resolve(process.env.STEAMLAB_UI_OUTPUT || path.join(__dirname, '../tmp/factory-read-only'));
  fs.mkdirSync(out, { recursive: true }); return { base, out };
})() : isolatedConfig();
const LAYOUT_KEY = 'industrial-factory-layout-v1';
// Default example layout, read from the source so this check cannot go stale again (was 8, now 3).
const DEFAULT_COUNT = Number(/DEFAULT_FACTORY_LAYOUT_COUNT\s*=\s*(\d+)/.exec(fs.readFileSync(path.join(__dirname, '../frontend/src/factory-fleet.ts'), 'utf8'))[1]);
const S = {
  root: '[data-factory-overview]', node: '[data-factory-node]', values: '[data-factory-node-values]',
  preset: count => `[data-factory-count-preset="${count}"]`, input: '[data-factory-count-input]',
  apply: '[data-factory-count-apply]', inspect: '[data-factory-inspect]', viewport: '[data-factory-viewport]',
  zoom: direction => `[data-factory-zoom="${direction}"]`, reset: '[data-factory-reset]',
};
const report = { passed: false, base, scope: 'GET-only real isolated service; local example-layout preferences; no site-equipment or industrial-performance claim', checks: [], captures: [], visualFindings: [], errors: [], consoleErrors: [], blockedWrites: [], externalRequests: [] };
function check(name, value, details) {
  assert.ok(value, name + (details === undefined ? '' : ': ' + JSON.stringify(details)));
  report.checks.push({ name, passed: true, ...(details === undefined ? {} : { details }) });
  console.log('PASS ' + name);
}
function visualCheck(name, value, details) {
  if (value) return check(name, true, details);
  report.visualFindings.push({ name, details });
  console.log('VISUAL FINDING ' + name + ': ' + JSON.stringify(details));
}
async function settle(page) {
  await page.evaluate(async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); });
}
async function capture(page, name) {
  await page.evaluate(() => window.scrollTo(0, 0)); await settle(page);
  const file = name + '.png';
  await page.screenshot({ path: path.join(out, file), animations: 'disabled' });
  report.captures.push(file);
}
async function readOnly(context) {
  await context.route('**/*', route => {
    const request = route.request();
    if (new URL(request.url()).origin !== new URL(base).origin) { report.externalRequests.push(request.url()); return route.abort(); }
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) { report.blockedWrites.push({ method: request.method(), url: request.url() }); return route.abort(); }
    return route.continue();
  });
}
async function waitCount(page, count) {
  await page.waitForFunction(expected => document.querySelectorAll('[data-factory-node]').length === expected, count);
}
async function open2D(page) {
  await page.locator('.operator-workspace').waitFor();
  if (await page.locator('[data-plant-view="2d"]').count()) await page.locator('[data-plant-view="2d"]').click();
}
async function customCount(page, count) {
  const config = page.locator('[data-factory-config]');
  if (await config.count() && !await config.evaluate(element => element.open)) await config.locator('summary').click();
  await page.locator(S.input).fill(String(count));
  await page.locator(S.apply).click();
}
async function zoom(page) { return Number(await page.locator(S.root).getAttribute('data-zoom')); }

(async () => {
  const browser = await chromium.launch(launchOptions());
  let activePage;
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1, reducedMotion: 'reduce' });
    await context.addInitScript(() => localStorage.setItem('steamlab-language', 'zh'));
    await readOnly(context);
    const page = activePage = await context.newPage(); page.on('pageerror', error => report.errors.push(error.message));
    page.on('console', message => { if (message.type() === 'error') report.consoleErrors.push(message.text()); });
    const bootResponse = page.waitForResponse(response => response.url() === base + '/api/bootstrap/' && response.request().method() === 'GET');
    await page.goto(base + '/legacy/#/workspace/overview', { waitUntil: 'networkidle' });
    const boot = await (await bootResponse).json();
    await open2D(page);
    await page.locator(S.root).waitFor();
    const recordIds = boot.simulation.timesteps[0].boilers.map(boiler => boiler.id);
    // A small layout never hides recorded boilers, so the default shows max(default, recorded).
    const expected = Math.max(DEFAULT_COUNT, recordIds.length);
    await waitCount(page, expected);
    report.source = { recordBoilerIds: recordIds, defaultSteps: boot.simulation.timesteps.length, note: 'Current simulation response; not a registered factory inventory' };
    const recordedMetrics = await page.locator('.op-kpis').innerText();
    check(`Default example layout has ${expected} boilers (default ${DEFAULT_COUNT}, recorded ${recordIds.length})`, await page.locator(S.node).count() === expected);
    check('Only record boilers are mapped to values', await page.locator(S.node + '[data-mapped="true"]').count() === recordIds.length);
    check('Unconnected gas inlet measurements remain unknown', (await page.locator('[data-factory-gas-inlet] b').allTextContents()).every(value => value.trim() === '—'));
    const unknownValues = await page.locator(S.node + '[data-mapped="false"] ' + S.values).allTextContents();
    check('Unconnected boiler value areas contain no fabricated numbers', unknownValues.length === expected - recordIds.length && unknownValues.every(value => !/\d/.test(value) && value.includes('—')), unknownValues);
    const hierarchy = await page.evaluate(() => ({
      factory: document.querySelector('[data-factory-overview]').getBoundingClientRect().top,
      record: document.querySelector('[data-record-analysis]').getBoundingClientRect().top,
      trends: document.querySelector('.op-trends').getBoundingClientRect().top,
      events: document.querySelector('.op-event-timeline').getBoundingClientRect().top,
      detailOpen: Boolean(document.querySelector('[data-boiler-detail]')),
      viewport: innerHeight,
    }));
    check('Overview retains the record context, factory, trends and event timeline in their current order', hierarchy.record < hierarchy.factory && hierarchy.factory < hierarchy.trends && hierarchy.trends < hierarchy.events && !hierarchy.detailOpen, hierarchy);
    check('Record context identifies the simulation record and its horizon/seed', (await page.locator('[data-record-analysis]').getAttribute('title')).includes('记录') && /seed/.test(await page.locator('[data-record-analysis]').innerText()));

    for (const language of ['zh', 'en', 'ru']) {
      await page.locator('.header-language select').selectOption(language);
      for (const width of [1440, 390]) {
        await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 }); await settle(page);
        await page.locator(S.reset).click();
        const layout = await page.evaluate(() => ({ width: innerWidth, documentWidth: document.documentElement.scrollWidth }));
        check(`${language} ${width}px has no document overflow`, layout.documentWidth <= layout.width + 1, layout);
        check(`${language} ${width}px keeps all ${expected} layout nodes`, await page.locator(S.node).count() === expected);
        const values = await page.locator(S.node + '[data-mapped="false"] ' + S.values).allTextContents();
        check(`${language} ${width}px keeps unconnected values unknown`, values.every(value => !/\d/.test(value) && value.includes('—')));
        const labelCollisions = await page.locator(S.root).evaluate(element => {
          const gas = [...element.querySelectorAll('.factory-pipe-label.gas')].map(label => label.getBoundingClientRect());
          const steam = [...element.querySelectorAll('.factory-pipe-label.steam')].map(label => label.getBoundingClientRect());
          return steam.flatMap((a, index) => gas.flatMap((b, other) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom ? [{ steam: index, gas: other }] : []));
        });
        visualCheck(`${language} ${width}px separates gas and steam header labels`, labelCollisions.length === 0, labelCollisions);
        if (width === 390) {
          const undersized = await page.locator('.factory-toolbar button, .factory-toolbar input, .factory-inspect, [data-factory-return]').evaluateAll(elements => elements.map(element => ({ control: element.getAttribute('aria-label') || element.textContent.trim(), width: element.getBoundingClientRect().width, height: element.getBoundingClientRect().height })).filter(item => item.width < 44 || item.height < 44));
          visualCheck(`${language} mobile diagram controls provide 44px touch targets`, undersized.length === 0, undersized);
        }
        await capture(page, `factory-${language}-${width}`);
        const diagramFile = `factory-panel-${language}-${width}.png`;
        await page.locator(S.root).screenshot({ path: path.join(out, diagramFile), animations: 'disabled' }); report.captures.push(diagramFile);
        if (width === 390) {
          await page.locator('.factory-equipment-list summary').click();
          const listFile = `factory-list-${language}-${width}.png`;
          await page.locator('.factory-equipment-list').screenshot({ path: path.join(out, listFile), animations: 'disabled' }); report.captures.push(listFile);
          check(`${language} mobile list exposes every layout position`, await page.locator('[data-factory-list-node]').count() === expected);
          const last = `[data-factory-list-node="${expected - 1}"]`;
          await page.locator(last).click();
          if (expected > recordIds.length) check(`${language} mobile list selects an unconnected position truthfully`, await page.locator(last).getAttribute('aria-pressed') === 'true' && await page.locator(S.inspect).count() === 0);
          else check(`${language} mobile list selects the last recorded position (default layout has no unconnected position; unconnected nodes are checked with the 8-slot layout below)`, await page.locator(last).getAttribute('aria-pressed') === 'true');
          await page.locator('[data-factory-list-node="0"]').click();
          await page.locator('.factory-equipment-list summary').click();
        }
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.locator('.header-language select').selectOption('zh'); await settle(page);
    await page.locator(S.node + '[data-mapped="true"]').first().click();
    await page.locator(S.reset).click();
    await customCount(page, 0);
    check('Invalid layout count is explained without changing or saving the layout', await page.locator('[data-factory-layout-error]').isVisible() && await page.locator(S.node).count() === expected && await page.evaluate(key => localStorage.getItem(key), LAYOUT_KEY) === null);

    await page.locator(S.preset(12)).click(); await waitCount(page, 12);
    check('Twelve-slot layout leaves recorded values unchanged', await page.locator('.op-kpis').innerText() === recordedMetrics);
    await capture(page, 'factory-12-zh-1440');
    await page.reload({ waitUntil: 'networkidle' }); await open2D(page); await waitCount(page, 12);
    check('Twelve-slot preference survives reload', await page.evaluate(key => JSON.parse(localStorage.getItem(key)).count, LAYOUT_KEY) === 12);
    await customCount(page, 17); await waitCount(page, 17);
    await page.reload({ waitUntil: 'networkidle' }); await open2D(page); await waitCount(page, 17);
    check('Custom example count survives reload without changing the simulation', await page.locator('.op-kpis').innerText() === recordedMetrics && await page.locator(S.node + '[data-mapped="true"]').count() === recordIds.length);
    await customCount(page, 1); await waitCount(page, recordIds.length);
    check('A small layout request never hides record boilers', await page.locator(S.node + '[data-mapped="true"]').count() === recordIds.length);
    await page.locator(S.preset(8)).click(); await waitCount(page, 8);
    await page.reload({ waitUntil: 'networkidle' }); await open2D(page); await waitCount(page, 8);
    check('Eight-slot preference is restored and persists', await page.evaluate(key => JSON.parse(localStorage.getItem(key)).count, LAYOUT_KEY) === 8);

    const secondMapped = page.locator(S.node + '[data-mapped="true"]').nth(1);
    await secondMapped.click();
    check('Mapped boiler selection stays in the factory until Inspect', await secondMapped.getAttribute('aria-pressed') === 'true' && await page.locator('[data-boiler-detail]').count() === 0);
    const unknown = page.locator(S.node + '[data-mapped="false"]').first();
    await unknown.click();
    check('An unconnected layout node cannot open simulated 3D details', await page.locator(S.inspect).count() === 0 && await page.locator('.factory-inspect-hint').isVisible());
    check('Selecting an unconnected node does not open recorded boiler details', await page.locator('[data-boiler-detail]').count() === 0);
    await secondMapped.focus(); await page.keyboard.press('Enter');
    check('Keyboard selects the recorded boiler', await secondMapped.getAttribute('aria-pressed') === 'true');
    await page.locator(S.inspect).click();
    check('Inspect opens the matching record inspector', (await page.locator('.op-selected-title').innerText()).includes(recordIds[1]));
    check('Inspect opens measurement points before the optional 3D scene',await page.locator('[data-view="points"]').getAttribute('aria-selected')==='true');
    await page.locator('[data-view="3d"]').click();
    await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
    check('Inspect opens the selected boiler in the existing 3D view', await page.locator('[data-view="3d"]').getAttribute('aria-selected') === 'true' && (await page.locator('.scene-3d-heading strong').innerText()).includes(recordIds[1]));
    await page.locator('[data-factory-return]').click();
    check('Returning to the factory preserves selection and focuses the diagram', await secondMapped.getAttribute('aria-pressed') === 'true' && await page.locator(S.root).evaluate(element => element === document.activeElement || element.closest('.op-factory-workspace') === document.activeElement));
    check('Returning to the factory closes the boiler details', await page.locator('[data-boiler-detail]').count() === 0);

    await page.locator(S.reset).click(); const fit = await zoom(page);
    await page.locator(S.zoom('in')).click(); check('Zoom in changes the diagram scale', await zoom(page) > fit);
    await page.locator(S.zoom('out')).click(); check('Zoom out restores the previous scale', Math.abs(await zoom(page) - fit) < .001);
    const viewport = page.locator(S.viewport);
    await viewport.focus(); await page.keyboard.press('+'); check('The diagram supports keyboard zoom', await zoom(page) > fit);
    await page.keyboard.press('Home'); check('Home restores the fit scale', Math.abs(await zoom(page) - fit) < .001);
    for (let index = 0; index < 4; index++) await page.locator(S.zoom('in')).click();
    const extent = await viewport.evaluate(element => ({ x: element.scrollWidth > element.clientWidth + 2, y: element.scrollHeight > element.clientHeight + 2, left: element.scrollLeft, top: element.scrollTop }));
    await viewport.focus();
    if (extent.x) { await page.keyboard.press('ArrowRight'); check('Arrow keys pan the diagram locally', await viewport.evaluate(element => element.scrollLeft) > extent.left); }
    else if (extent.y) { await page.keyboard.press('ArrowDown'); check('Arrow keys pan the diagram locally', await viewport.evaluate(element => element.scrollTop) > extent.top); }
    else check('Zoomed diagram fits without requiring local panning', true, extent);
    await page.locator(S.reset).click(); check('Reset returns to the fit scale', Math.abs(await zoom(page) - fit) < .001);

    await page.locator('.op-replay-action').click(); await page.waitForTimeout(300);
    check('Reduced-motion preference suppresses diagram animations', await page.locator(S.root).evaluate(element => element.getAnimations({ subtree: true }).filter(animation => animation.playState === 'running').length) === 0);
    await page.locator('.op-replay-action').click();
    await page.locator('.timeline').evaluate(element => { element.value = '0'; element.dispatchEvent(new Event('input', { bubbles: true })); });
    await context.close();

    const storage = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce' });
    await storage.addInitScript(key => {
      localStorage.setItem('steamlab-language', 'zh');
      const set = Storage.prototype.setItem;
      Storage.prototype.setItem = function (name, value) { if (name === key) throw new DOMException('Intentional local test: preference storage unavailable', 'QuotaExceededError'); return set.call(this, name, value); };
    }, LAYOUT_KEY);
    await readOnly(storage);
    const storagePage = await storage.newPage(); storagePage.on('pageerror', error => report.errors.push(error.message));
    await storagePage.goto(base + '/legacy/#/workspace/overview', { waitUntil: 'networkidle' }); await open2D(storagePage); await storagePage.locator(S.root).waitFor();
    const config = storagePage.locator('[data-factory-config]');
    if (await config.count() && !await config.evaluate(element => element.open)) await config.locator('summary').click();
    await storagePage.locator(S.preset(12)).click();
    await storagePage.locator('[data-factory-layout-error]').waitFor();
    check('Unavailable local preference storage is reported visibly', await storagePage.locator('[data-factory-layout-error]').isVisible());
    await storagePage.reload({ waitUntil: 'networkidle' }); await open2D(storagePage); await waitCount(storagePage, expected);
    check('Failed persistence does not become a saved factory configuration', await storagePage.evaluate(key => localStorage.getItem(key), LAYOUT_KEY) === null);
    await storage.close();

    check('No browser runtime errors', report.errors.length === 0, report.errors);
    check('No browser console errors', report.consoleErrors.length === 0, report.consoleErrors);
    check('No write requests were attempted', report.blockedWrites.length === 0, report.blockedWrites);
    check('No external requests were attempted', report.externalRequests.length === 0, report.externalRequests);
    check('No unresolved layout or touch-target findings', report.visualFindings.length === 0, report.visualFindings);
    report.passed = true;
  } catch (error) {
    report.failure = String(error);
    if (activePage && !activePage.isClosed()) await activePage.screenshot({ path: path.join(out, 'failure.png'), animations: 'disabled' }).catch(() => {});
    throw error;
  } finally {
    fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2));
    await browser.close();
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length, captures: report.captures.length, report: path.join(out, 'verification.json') }));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
