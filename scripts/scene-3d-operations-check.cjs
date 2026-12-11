// Read-only 3D operations acceptance. Real GET data plus labelled browser-only
// fixtures; no login, task submission, experiment creation or database writes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const { chromium, launchOptions } = require('./browser-runtime.cjs');

const base = (process.env.STEAMLAB_UI_URL || 'http://127.0.0.1:8765').replace(/\/$/, '');
const origin = new URL(base);
assert(['127.0.0.1', 'localhost'].includes(origin.hostname), 'Use a local preview only.');
const output = path.resolve(process.env.STEAMLAB_UI_OUTPUT || path.join(__dirname, '../tmp/scene-3d-2026-10-08/acceptance'));
fs.mkdirSync(output, { recursive: true });
const report = { passed: false, base, scope: 'Read-only actual application and browser-only telemetry fixtures; no backend writes.',
  checks: [], screenshots: [], errors: [], blockedWrites: [], externalRequests: [], glbResponses: [], fixtures: [] };
function check(name, condition = true, detail) {
  report.checks.push({ name, passed: !!condition, ...(detail === undefined ? {} : { detail }) });
  assert.ok(condition, name + (detail === undefined ? '' : ': ' + JSON.stringify(detail)));
}
const compact = text => String(text).replace(/[\s\u00a0\u202f]/g, '').replace(/−/g, '-');
const format = (number, digits, language = 'zh') => Number.isFinite(number)
  ? new Intl.NumberFormat({ zh: 'zh-CN', en: 'en-GB', ru: 'ru-RU' }[language], { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(number) : '—';

// Actual rendered pixels distinguish a visible silver boiler from an empty
// WebGL element with correctly positioned HTML controls.
function brightFraction(buffer) {
  let width, height, channels; const chunks = [];
  for (let offset = 8; offset < buffer.length;) {
    const length = buffer.readUInt32BE(offset), type = buffer.toString('ascii', offset + 4, offset + 8), data = buffer.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') { width = data.readUInt32BE(0); height = data.readUInt32BE(4); channels = data[9] === 6 ? 4 : data[9] === 2 ? 3 : 0; assert.equal(data[8], 8); assert.equal(data[12], 0); }
    if (type === 'IDAT') chunks.push(data);
    offset += length + 12;
  }
  assert(channels, 'Screenshot is an RGB/RGBA PNG');
  const raw = zlib.inflateSync(Buffer.concat(chunks)), stride = width * channels, pixels = Buffer.alloc(stride * height);
  const paeth = (a,b,c) => { const p=a+b-c,pa=Math.abs(p-a),pb=Math.abs(p-b),pc=Math.abs(p-c);return pa<=pb&&pa<=pc?a:pb<=pc?b:c; };
  for (let y = 0; y < height; y++) for (let x = 0; x < stride; x++) {
    const i = y * stride + x, left = x >= channels ? pixels[i - channels] : 0, up = y ? pixels[i - stride] : 0, upperLeft = y && x >= channels ? pixels[i - stride - channels] : 0;
    pixels[i] = (raw[y * (stride + 1) + x + 1] + [0,left,up,Math.floor((left+up)/2),paeth(left,up,upperLeft)][raw[y * (stride + 1)]]) & 255;
  }
  let bright = 0;
  for (let i = 0; i < width * height; i++) { const p = i * channels; if ((pixels[p] + pixels[p+1] + pixels[p+2]) / 3 > 130) bright++; }
  return bright / (width * height);
}

(async () => {
  const response = await fetch(base + '/api/bootstrap/');
  assert.equal(response.status, 200, 'Read-only bootstrap is available');
  const bootstrap = await response.json();
  const simulation = bootstrap.simulation;
  assert(simulation.timesteps.length > 3, 'A replay is available');
  const browser = await chromium.launch(launchOptions());
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce', deviceScaleFactor: 1, serviceWorkers: 'block' });
  await context.addInitScript(() => localStorage.setItem('steamlab-language', 'zh'));
  let fixture = null;
  await context.route('**/*', async route => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.protocol === 'blob:' || url.protocol === 'data:') return route.continue();
    if (url.origin !== origin.origin) { report.externalRequests.push(request.url()); return route.abort(); }
    if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method())) {
      report.blockedWrites.push({ method: request.method(), url: request.url() });
      return route.abort();
    }
    if (fixture && url.pathname === '/api/bootstrap/') {
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...bootstrap, simulation: fixture }) });
    }
    return route.continue();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(20000);
  page.on('pageerror', error => report.errors.push(error.message));
  page.on('response', response => { if (/\.glb(?:\?|$)/.test(response.url())) report.glbResponses.push({ url: response.url(), status: response.status() }); });
  async function ready() {
    await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
    await page.locator('canvas.boiler-webgl-canvas').waitFor();
    if (await page.locator('[data-scene-view="readings"]').count()) await page.locator('[data-scene-view="readings"]').click();
    await page.locator('[data-scene-inspector]').waitFor();
  }
  async function open() {
    await page.goto(base + '/legacy/?scene-check=' + Date.now() + '#/workspace/overview', { waitUntil: 'networkidle' });
    await page.locator('.operator-workspace').waitFor();
    await page.locator('[data-view="3d"]').click();
    await ready();
  }
  async function seek(index) {
    await page.locator('.timeline').evaluate((element, value) => {
      element.value = String(value); element.dispatchEvent(new Event('input', { bubbles: true }));
    }, index);
    await page.waitForFunction(index => document.querySelector('.timeline')?.value === String(index), index);
  }
  async function stableFrame(index, name) {
    await page.waitForTimeout(220);
    check(name, await page.locator('.timeline').inputValue() === String(index));
  }
  async function choose(part, keyboard = false) {
    const button = page.locator(`[data-scene-part="${part}"]`);
    if (keyboard) { await button.focus(); await page.keyboard.press('Enter'); } else await button.click();
    await page.waitForFunction(part => document.querySelector('.boiler-scene-3d')?.dataset.part === part, part);
    check(`${part}: selected part is exposed to assistive technology`, await button.getAttribute('aria-pressed') === 'true');
  }
  async function metricText(key) {
    const cell = page.locator(`[data-scene-metric="${key}"]`);
    await cell.waitFor();
    return cell.evaluate(element => (element.querySelector('b,strong,dd') || element).textContent.trim());
  }
  async function metric(key, value, digits, scope, language = 'zh') {
    const actual = compact(await metricText(key));
    const expected = compact(format(value, digits, language));
    check(`${scope}: ${key} matches the source frame`, actual.includes(expected), { actual, expected });
  }
  async function capture(name, fullPage = false) {
    const file = name + '.png';
    const originalViewport = page.viewportSize();
    // A very tall locator screenshot can temporarily resize Chromium into the
    // mobile breakpoint. Keep the desktop panel within a fixed tall viewport.
    if (originalViewport.width >= 1000) await page.setViewportSize({ width: originalViewport.width, height: 1600 });
    await page.locator('.scene-3d-stage').scrollIntoViewIfNeeded();
    await page.waitForTimeout(180);
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const stage = await page.locator('.scene-3d-stage').screenshot({ path: path.join(output, name + '-canvas.png'), animations: 'disabled' });
    const fraction = brightFraction(stage);
    check(`${name}: actual boiler geometry remains visible`, fraction > .03, { brightPixelFraction: fraction });
    if (fullPage || originalViewport.width < 1000) await page.screenshot({ path: path.join(output, file), fullPage: true, animations: 'disabled' });
    else await page.locator('.op-visual-panel').screenshot({ path: path.join(output, file), animations: 'disabled' });
    if (originalViewport.width >= 1000) await page.setViewportSize(originalViewport);
    report.screenshots.push(file);
  }
  try {
    await open();
    check('Local GLB loads successfully', report.glbResponses.some(item => item.status === 200), report.glbResponses);
    check('Burner is the initial inspection part', await page.locator('.boiler-scene-3d').getAttribute('data-part') === 'burner');
    check('Four component choices and four projected hotspots are available', await page.locator('[data-scene-part]').count() === 4 && await page.locator('[data-scene-hotspot]').count() === 4);
    const frame = Math.min(55, simulation.timesteps.length - 1);
    await seek(frame);
    for (const index of [2, 0]) {
      await page.locator('.op-boiler-row').nth(index).click();
      const row = simulation.timesteps[frame], boiler = row.boilers[index];
      await choose('burner', true);
      await metric('load', boiler.load * 100, 1, boiler.id);
      await metric('fuel', boiler.fuel, 1, boiler.id);
      await metric('efficiency', boiler.efficiency * 100, 1, boiler.id);
      await stableFrame(frame, `${boiler.id}: component and boiler selection preserve paused time`);
      check(`${boiler.id}: active boiler matches inspector`, (await page.locator('.scene-3d-heading').innerText()).includes(boiler.id));
    }
    await choose('storage', true);
    await metric('stored_heat_mj', simulation.timesteps[frame].boilers[0].stored_heat_mj, 1, 'Storage');
    await metric('stored_heat_change_mj', simulation.timesteps[frame].boilers[0].stored_heat_mj - simulation.timesteps[frame - 1].boilers[0].stored_heat_mj, 1, 'Storage');
    await choose('steam');
    await metric('steam', simulation.timesteps[frame].boilers[0].steam, 1, 'Steam');
    await metric('delivered', simulation.timesteps[frame].delivered, 1, 'Shared header');
    await metric('shortfall', simulation.timesteps[frame].unserved, 2, 'Shared header');
    await choose('safety');
    await metric('pressure', simulation.timesteps[frame].pressure, 2, 'Shared header');
    await metric('pressure_low', simulation.metadata.pressure_bounds_bar[0], 2, 'Declared pressure bounds');
    await metric('pressure_high', simulation.metadata.pressure_bounds_bar[1], 2, 'Declared pressure bounds');
    await metric('vented_kg', simulation.timesteps[frame].balance.vented_kg, 3, 'Recorded relief');
    await capture('safety-zh-1440');

    if (await page.locator('[data-scene-previous]').count()) {
      await page.locator('[data-scene-previous]').click();
      await stableFrame(frame - 1, '3D previous-frame control uses the shared paused replay');
      await metric('pressure', simulation.timesteps[frame - 1].pressure, 2, 'Previous frame');
      await page.locator('[data-scene-next]').click();
      await stableFrame(frame, '3D next-frame control restores the same replay frame');
    }
    await choose('storage');
    await page.locator('[data-scene-focus]').click();
    await stableFrame(frame, 'Focusing a part changes only the view');
    check('Focused view retains a usable WebGL canvas', await page.locator('canvas.boiler-webgl-canvas').isVisible());
    await page.locator('[data-scene-method]').click();
    await page.getByRole('dialog').waitFor();
    await page.getByRole('dialog').locator('.method-topic-head').waitFor();
    check('Part method opens the existing explanation dialog', (await page.getByRole('dialog').innerText()).length > 100);
    await page.keyboard.press('Escape');
    await ready();
    await page.locator('[data-view="process"]').click();
    await page.locator('.boiler-scene').waitFor();
    await page.locator('[data-view="3d"]').click();
    await ready();
    await stableFrame(frame, '2D / 3D switching preserves paused replay');
    for (let pass = 0; pass < 3; pass++) {
      await page.locator('.op-trends').scrollIntoViewIfNeeded();
      await page.waitForTimeout(100);
      await page.locator('.scene-3d-stage').scrollIntoViewIfNeeded();
      await page.waitForTimeout(180);
      check(`Scroll ${pass + 1}: returning to the canvas redraws the actual model`, brightFraction(await page.locator('.scene-3d-stage').screenshot()) > .03);
    }

    // Mesh selection is exercised through actual pointer events. Temporarily
    // disable only HTML hotspots so the pointer reaches the underlying canvas.
    await choose('burner');
    const canvas = page.locator('canvas.boiler-webgl-canvas');
    await canvas.press('Home');
    await page.waitForTimeout(150);
    await page.locator('[data-scene-hotspot]').evaluateAll(elements => elements.forEach(el => { el.style.pointerEvents = 'none'; }));
    const storageHotspot = await page.locator('[data-scene-hotspot="storage"]').boundingBox();
    const canvasBox = await canvas.boundingBox();
    const points = storageHotspot ? [[storageHotspot.x + storageHotspot.width / 2, storageHotspot.y + storageHotspot.height / 2]] : [];
    points.push(...[.4,.5,.6].flatMap(x => [.45,.55,.65].map(y => [canvasBox.x + canvasBox.width * x, canvasBox.y + canvasBox.height * y])));
    let selectedByMesh = false;
    for (const [x, y] of points) {
      await page.mouse.click(x, y);
      selectedByMesh = await page.locator('.boiler-scene-3d,canvas.boiler-webgl-canvas').evaluateAll(elements => elements.some(el => el.dataset.selectionSource === 'mesh'));
      if (selectedByMesh) break;
    }
    await page.locator('[data-scene-hotspot]').evaluateAll(elements => elements.forEach(el => { el.style.pointerEvents = ''; }));
    check('Actual mesh raycasting selects a part through the canvas', selectedByMesh);
    const beforeDrag = await page.locator('.boiler-scene-3d').getAttribute('data-part');
    await page.mouse.move(canvasBox.x + canvasBox.width * .5, canvasBox.y + canvasBox.height * .65);
    await page.mouse.down();
    await page.mouse.move(canvasBox.x + canvasBox.width * .7, canvasBox.y + canvasBox.height * .7, { steps: 10 });
    await page.mouse.up();
    check('Dragging the camera does not select another part', await page.locator('.boiler-scene-3d').getAttribute('data-part') === beforeDrag);
    await canvas.press('Home');
    await page.locator('[data-scene-hotspot="steam"]').click();
    check('Projected steam hotspot selects the corresponding inspector', await page.locator('.boiler-scene-3d').getAttribute('data-part') === 'steam');

    if (await page.locator('[data-scene-event]').count()) {
      const target = Number(await page.locator('[data-scene-event]').first().getAttribute('data-scene-event'));
      await page.locator('[data-scene-event]').first().click();
      await stableFrame(target, 'Related event jumps to the recorded frame and pauses');
      await metric('delivered', simulation.timesteps[target].delivered, 1, 'Event frame');
    }
    await page.locator('[data-scene-all-events]').click();
    check('All-events action opens the existing station event tab', await page.locator('[data-view="events"]').getAttribute('aria-selected') === 'true');
    await page.locator('[data-view="3d"]').click();
    await ready();
    await seek(frame);

    for (const viewport of [{ width: 1440, height: 1000 }, { width: 375, height: 844 }, { width: 844, height: 390 }]) {
      await page.setViewportSize(viewport);
      for (const language of ['zh', 'en', 'ru']) {
        await page.locator('.header-language select').selectOption(language);
        await choose('storage', true);
        await metric('stored_heat_mj', simulation.timesteps[frame].boilers[0].stored_heat_mj, 1, `Locale ${language}`, language);
        const layout = await page.evaluate(() => {
          const controls = [...document.querySelectorAll('[data-scene-part],[data-scene-focus],[data-scene-method]')];
          const inspector = document.querySelector('[data-scene-inspector]');
          return { width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
            inspectorOverflow: inspector.scrollWidth > inspector.clientWidth + 2,
            controls: controls.map(el => { const box = el.getBoundingClientRect(); return { width: box.width, height: box.height }; }),
            labels: [...document.querySelectorAll('[data-scene-hotspot]')].map(el => el.getAttribute('aria-label')) };
        });
        check(`${language} ${viewport.width}x${viewport.height}: page and inspector do not overflow`, layout.scrollWidth <= viewport.width + 2 && !layout.inspectorOverflow, layout);
        check(`${language} ${viewport.width}: component actions retain 44px targets`, layout.controls.every(box => box.width >= 43.9 && box.height >= 43.9), layout.controls);
        check(`${language}: all hotspots have accessible labels`, layout.labels.every(label => label && label.length > 2), layout.labels);
        await stableFrame(frame, `${language}: translating and resizing do not change the frame`);
        if (viewport.width === 375 || viewport.width === 1440 || (viewport.width === 844 && language === 'ru')) await capture(`storage-${language}-${viewport.width}`);
      }
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.locator('.header-language select').selectOption('zh');
    await seek(2);
    await choose('storage');
    await metric('stored_heat_change_mj', simulation.timesteps[2].boilers[0].stored_heat_mj - simulation.timesteps[1].boilers[0].stored_heat_mj, 1, 'Early transient');
    await capture('storage-transient-zh-1440');
    await page.setViewportSize({ width: 375, height: 844 });
    const largeText = await page.addStyleTag({ content: '.boiler-scene-3d p,.boiler-scene-3d button,.boiler-scene-3d code,.boiler-scene-3d span,.boiler-scene-3d small {font-size:18px!important}' });
    await page.waitForTimeout(180);
    check('Enlarged mobile text remains readable without horizontal page overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2 && document.querySelector('[data-scene-inspector]').scrollWidth <= document.querySelector('[data-scene-inspector]').clientWidth + 2));
    await capture('large-text-zh-375');
    await largeText.evaluate(element => element.remove());

    // A labelled anomalous frame exercises non-color status and related-event
    // navigation, without saving a changed experiment or invoking a controller.
    fixture = structuredClone(simulation);
    fixture.experiment_id = null;
    const riskFrame = 3;
    for (const row of fixture.timesteps) row.events = [];
    const risk = fixture.timesteps[riskFrame];
    risk.pressure = 12.25;
    risk.unserved = 3.25;
    risk.delivered = risk.demand - risk.unserved;
    risk.balance.vented_kg = 1.234;
    risk.boilers[0].available = .5;
    risk.events = ['pressure_high', 'delivery_shortfall', 'relief_venting'];
    report.fixtures.push({ name: 'derating-and-header-risk', frame: riskFrame, scope: 'Browser bootstrap response only; not an experiment result' });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.locator('.header-language select').selectOption('zh');
    await open();
    await seek(riskFrame);
    await choose('safety');
    await metric('pressure', 12.25, 2, 'Browser risk fixture');
    await metric('vented_kg', 1.234, 3, 'Browser risk fixture');
    const riskText = await page.locator('.boiler-scene-3d').innerText();
    check('Capacity limit is named in text rather than color alone', riskText.includes('容量受限'));
    check('Header risk is named in text rather than color alone', riskText.includes('母管压力越界'));
    await capture('risk-fixture-zh-1440');
    await seek(0);
    const riskEvent = page.locator(`[data-scene-event="${riskFrame}"]`).first();
    await riskEvent.waitFor();
    await riskEvent.focus();
    await page.keyboard.press('Enter');
    await stableFrame(riskFrame, 'Keyboard related-event navigation uses the recorded start frame');
    await metric('pressure', 12.25, 2, 'Keyboard event fixture');

    // Explicit missing-data fixture. Numerical top-level fields required by the
    // public contract remain valid; absent optional telemetry remains absent.
    fixture = structuredClone(simulation);
    fixture.experiment_id = null;
    for (const row of fixture.timesteps) {
      delete row.delivered; delete row.unserved;
      if (row.balance) delete row.balance.vented_kg;
      for (const boiler of row.boilers) {
        delete boiler.load; delete boiler.fuel; delete boiler.efficiency;
        delete boiler.available; delete boiler.stored_heat_mj;
      }
    }
    report.fixtures.push({ name: 'missing-optional-telemetry', scope: 'Browser bootstrap response only; persisted experiment untouched' });
    await page.setViewportSize({ width: 1440, height: 1000 });
    await page.locator('.header-language select').selectOption('zh');
    await open();
    check('Missing load keeps the model and component selection available', await canvas.isVisible());
    await choose('burner');
    for (const key of ['load','fuel','efficiency']) check(`Missing ${key} is not presented as zero`, (await metricText(key)).includes('—'));
    check('Unknown availability is explicitly labelled', (await page.locator('.boiler-scene-3d').innerText()).includes('未知'));
    await choose('storage');
    for (const key of ['stored_heat_mj','stored_heat_change_mj']) check(`Missing ${key} remains unavailable`, (await metricText(key)).includes('—'));
    await choose('steam');
    for (const key of ['delivered','shortfall']) check(`Missing ${key} is not invented`, (await metricText(key)).includes('—'));
    await choose('safety');
    check('Missing recorded vented mass remains unavailable', (await metricText('vented_kg')).includes('—'));
    await capture('missing-telemetry-zh-1440');

    fixture = structuredClone(simulation);
    fixture.experiment_id = null;
    fixture.timesteps[1].boilers[1].id = fixture.timesteps[1].boilers[0].id;
    report.fixtures.push({ name: 'ambiguous-previous-device-identity', scope: 'Browser bootstrap only; previous frame has duplicate boiler IDs' });
    await page.goto(base + '/legacy/?scene-check=' + Date.now() + '#/workspace/overview', { waitUntil: 'networkidle' });
    await page.locator('.error-banner').waitFor();
    check('Duplicate device IDs are rejected before entering the 3D replay', await page.locator('.operator-workspace').count() === 0 && (await page.locator('.error-banner').textContent()).includes('duplicate id'));
    fixture = null;
    await open();
    await seek(2);
    await choose('storage');
    await canvas.evaluate(element => {
      const gl = element.getContext('webgl2') || element.getContext('webgl');
      const extension = gl && gl.getExtension('WEBGL_lose_context');
      if (!extension) throw Error('Context-loss extension unavailable for the browser fallback check');
      extension.loseContext();
    });
    await page.locator('.boiler-scene').waitFor();
    check('Actual WebGL context loss returns to a readable 2D process view', await page.locator('[data-view="process"]').getAttribute('aria-selected') === 'true' && await page.locator('.op-scene-warning').isVisible());
    await stableFrame(2, 'WebGL failure preserves the shared replay position');
    await page.screenshot({ path: path.join(output, 'webgl-fallback.png'), fullPage: true, animations: 'disabled' });
    report.screenshots.push('webgl-fallback.png');
    check('No browser runtime errors', report.errors.length === 0, report.errors);
    check('No attempted backend writes', report.blockedWrites.length === 0, report.blockedWrites);
    check('No external network requests', report.externalRequests.length === 0, report.externalRequests);
    report.passed = true;
  } catch (error) {
    report.error = error.stack || String(error);
    await page.screenshot({ path: path.join(output, 'failure.png'), fullPage: true, animations: 'disabled' }).catch(() => {});
    throw error;
  } finally {
    fs.writeFileSync(path.join(output, 'verification.json'), JSON.stringify(report, null, 2));
    await browser.close();
    console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length, report: path.join(output, 'verification.json'), error: report.error }));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
