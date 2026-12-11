// Read-only acceptance of the DKVR assembly against the actual local WebGL app.
// All non-GET requests are blocked. No accounts, experiments or plant writes.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const zlib = require('node:zlib');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');
const { pathToFileURL } = require('node:url');
const { chromium, launchOptions } = require('./browser-runtime.cjs');
const root = path.resolve(__dirname, '..');
const base = (process.env.STEAMLAB_UI_URL || process.env.STEAMLAB_TEST_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const origin = new URL(base);
assert(['localhost', '127.0.0.1'].includes(origin.hostname), 'Only a local application may be checked.');
const out = path.resolve(process.env.STEAMLAB_UI_OUTPUT || process.env.STEAMLAB_TEST_OUTPUT || path.join(root, 'docs/research/2026-10-08/dkvr-model/validation'));
fs.mkdirSync(out, { recursive: true });
const report = { passed: false, startedAt: new Date().toISOString(), base, scope: 'GET-only actual local application; assembly geometry and read-only replay inspection, no engineering certification.', checks: [], captures: [], errors: [], consoleErrors: [], blockedWrites: [], externalRequests: [], glbResponses: [], fixtures: [] };
const groups = ['casing', 'refractory', 'upperDrum', 'lowerDrum', 'waterWalls', 'convection', 'burner', 'fuel', 'feedwater', 'steam', 'safety', 'instruments', 'flue', 'frame', 'access', 'blowdown'];
function check(name, passed, detail) {
  report.checks.push({ name, passed: !!passed, ...(detail === undefined ? {} : { detail }) });
  console.log((passed ? 'PASS ' : 'FAIL ') + name);
  assert.ok(passed, name + (detail === undefined ? '' : ': ' + JSON.stringify(detail)));
}
function pixels(buffer) {
  let width, height, channels; const chunks = [];
  for (let offset = 8; offset < buffer.length;) {
    const length = buffer.readUInt32BE(offset), type = buffer.toString('ascii', offset + 4, offset + 8), data = buffer.subarray(offset + 8, offset + 8 + length);
    if (type === 'IHDR') { width = data.readUInt32BE(0); height = data.readUInt32BE(4); channels = data[9] === 6 ? 4 : data[9] === 2 ? 3 : 0; assert.equal(data[8], 8); assert.equal(data[12], 0); }
    if (type === 'IDAT') chunks.push(data); offset += length + 12;
  }
  assert(channels); const raw = zlib.inflateSync(Buffer.concat(chunks)), stride = width * channels, data = Buffer.alloc(stride * height);
  const paeth = (a, b, c) => { const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c); return pa <= pb && pa <= pc ? a : pb <= pc ? b : c; };
  for (let y = 0; y < height; y++) for (let x = 0; x < stride; x++) {
    const i = y * stride + x, left = x >= channels ? data[i - channels] : 0, up = y ? data[i - stride] : 0, upperLeft = y && x >= channels ? data[i - stride - channels] : 0;
    data[i] = (raw[y * (stride + 1) + x + 1] + [0, left, up, Math.floor((left + up) / 2), paeth(left, up, upperLeft)][raw[y * (stride + 1)]]) & 255;
  }
  return { width, height, channels, data };
}
function difference(a, b) {
  assert.equal(a.width, b.width); assert.equal(a.height, b.height); let changed = 0, absolute = 0;
  for (let i = 0; i < a.width * a.height; i++) { let sum = 0; for (let c = 0; c < 3; c++) sum += Math.abs(a.data[i * a.channels + c] - b.data[i * b.channels + c]); absolute += sum; if (sum > 24) changed++; }
  return { changedFraction: changed / (a.width * a.height), meanChannelDifference: absolute / (a.width * a.height * 3) };
}
function brightFraction(png) { let bright = 0; for (let i = 0; i < png.width * png.height; i++) if ((png.data[i * png.channels] + png.data[i * png.channels + 1] + png.data[i * png.channels + 2]) / 3 > 110) bright++; return bright / (png.width * png.height); }
function bottomEdgeGeometry(png) { let bright = 0, total = 0; for (let y = png.height - 5; y < png.height - 2; y++) for (let x = 12; x < png.width - 12; x++) { const i = (y * png.width + x) * png.channels; if ((png.data[i] + png.data[i + 1] + png.data[i + 2]) / 3 > 110) bright++; total++; } return bright / total; }
async function assetCheck() {
  const file = path.join(root, 'frontend/src/assets/boiler.glb'), bytes = fs.readFileSync(file);
  check('Asset is a complete glTF 2 binary', bytes.toString('ascii', 0, 4) === 'glTF' && bytes.readUInt32LE(4) === 2 && bytes.readUInt32LE(8) === bytes.length);
  const length = bytes.readUInt32LE(12), gltf = JSON.parse(bytes.toString('utf8', 20, 20 + length));
  check('Asset is offline with no remote buffer or image dependencies', !(gltf.buffers || []).some(b => b.uri && !b.uri.startsWith('data:')) && !(gltf.images || []).some(i => i.uri && !i.uri.startsWith('data:')));
  check('Asset contains independent mesh nodes, not a single fused shell', (gltf.nodes || []).filter(node => node.mesh !== undefined).length >= groups.length);
  report.asset = { file: 'frontend/src/assets/boiler.glb', bytes: bytes.length, sha256: crypto.createHash('sha256').update(bytes).digest('hex'), nodes: gltf.nodes.length, meshes: gltf.meshes.length, nodeNames: gltf.nodes.map(n => n.name).filter(Boolean) };
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'assets/boiler/asset-manifest.json'), 'utf8'));
  check('Asset manifest matches the actual exported binary', manifest.glb_sha256 === report.asset.sha256 && manifest.file_bytes === bytes.length);
  check('All documented assembly roots survive export as separate nodes', manifest.groups.length >= groups.length && manifest.groups.every(name => gltf.nodes.some(node => node.name === name)), manifest.groups);
  const blend = fs.readFileSync(path.join(root, 'assets/boiler/dkvr-10-13.blend'));
  // Blender can save gzip or Zstandard compressed native files. Verify the
  // decoded file header instead of rejecting a valid compressed source file.
  const blendContent = blend.subarray(0, 4).toString('hex') === '28b52ffd' ? zlib.zstdDecompressSync(blend)
    : blend.subarray(0, 2).toString('hex') === '1f8b' ? zlib.gunzipSync(blend) : blend;
  check('An editable native Blender project accompanies the web asset', blendContent.toString('ascii', 0, 7) === 'BLENDER');
  report.asset.blend = { file: 'assets/boiler/dkvr-10-13.blend', bytes: blend.length, sha256: crypto.createHash('sha256').update(blend).digest('hex') };
  const localRequire = createRequire(path.join(root, 'frontend/package.json'));
  const THREE = await import(pathToFileURL(path.join(path.dirname(localRequire.resolve('three')), 'three.module.js')).href);
  const nodeByName = name => gltf.nodes.findIndex(node => node.name === name);
  const upper = nodeByName('UpperDrum'), lower = nodeByName('LowerDrum');
  check('Upper and lower pressure drums are separate named assemblies', upper >= 0 && lower >= 0 && upper !== lower);
  const matrices = new Map(), parents = new Map();
  gltf.nodes.forEach((node, index) => (node.children || []).forEach(child => parents.set(child, index)));
  function world(index) { if (matrices.has(index)) return matrices.get(index); const node = gltf.nodes[index], matrix = new THREE.Matrix4(); if (node.matrix) matrix.fromArray(node.matrix); else matrix.compose(new THREE.Vector3().fromArray(node.translation || [0, 0, 0]), new THREE.Quaternion().fromArray(node.rotation || [0, 0, 0, 1]), new THREE.Vector3().fromArray(node.scale || [1, 1, 1])); if (parents.has(index)) matrix.premultiply(world(parents.get(index))); matrices.set(index, matrix); return matrix; }
  function bounds(index) { const box = new THREE.Box3(); const node = gltf.nodes[index]; if (node.mesh !== undefined) for (const primitive of gltf.meshes[node.mesh].primitives) { const accessor = gltf.accessors[primitive.attributes.POSITION]; box.union(new THREE.Box3(new THREE.Vector3().fromArray(accessor.min), new THREE.Vector3().fromArray(accessor.max)).applyMatrix4(world(index))); } for (const child of node.children || []) box.union(bounds(child)); return box; }
  const upperBox = bounds(upper), lowerBox = bounds(lower), upperCenter = upperBox.getCenter(new THREE.Vector3()), lowerCenter = lowerBox.getCenter(new THREE.Vector3());
  report.asset.drumBounds = { upper: { min: upperBox.min.toArray(), max: upperBox.max.toArray() }, lower: { min: lowerBox.min.toArray(), max: lowerBox.max.toArray() } };
  check('Both drum assemblies contain geometry and have the expected vertical order', !upperBox.isEmpty() && !lowerBox.isEmpty() && upperCenter.y > lowerCenter.y + .5, report.asset.drumBounds);
  const invalidPrimitives = [];
  gltf.meshes.forEach((mesh, mi) => mesh.primitives.forEach((p, pi) => { const a = gltf.accessors[p.attributes.POSITION]; if (!a || a.count < 3 || !a.min?.every(Number.isFinite) || !a.max?.every(Number.isFinite)) invalidPrimitives.push([mi, pi]); }));
  check('Every exported mesh has nonempty finite position bounds', invalidPrimitives.length === 0, invalidPrimitives);
}

(async () => {
  await assetCheck();
  report.buildIndexSha256 = crypto.createHash('sha256').update(fs.readFileSync(path.join(root, 'frontend/dist/index.html'))).digest('hex');
  const response = await fetch(base + '/api/bootstrap/'); assert.equal(response.status, 200); const bootstrap = await response.json();
  const original = bootstrap.simulation; assert(original.timesteps.length > 3); let fixture;
  report.source = { frameCount: original.timesteps.length, boilerIds: original.timesteps[0].boilers.map(b => b.id), note: 'Existing replay; asset shape does not calibrate the simulation to DKVR.' };
  const browser = await chromium.launch(launchOptions());
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, reducedMotion: 'reduce', deviceScaleFactor: 1, serviceWorkers: 'block' });
  await context.addInitScript(() => { localStorage.setItem('steamlab-language', 'zh'); localStorage.setItem('steamlab-scene', '3d'); });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (['data:', 'blob:'].includes(url.protocol)) return route.continue();
    if (url.origin !== origin.origin) { report.externalRequests.push(request.url()); return route.abort(); }
    if (request.method() !== 'GET') { report.blockedWrites.push({ method: request.method(), url: request.url() }); return route.abort(); }
    if (fixture && url.pathname === '/api/bootstrap/') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...bootstrap, simulation: fixture }) });
    return route.continue();
  });
  const page = await context.newPage(); page.setDefaultTimeout(20000);
  page.on('pageerror', error => report.errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') report.consoleErrors.push(message.text()); });
  page.on('response', response => { if (/\.glb(?:\?|$)/.test(response.url())) report.glbResponses.push({ url: response.url(), status: response.status() }); });
  const scene = page.locator('.boiler-scene-3d'), canvas = page.locator('canvas.boiler-webgl-canvas');
  async function settle() { await page.evaluate(async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); }); await page.waitForTimeout(180); }
  async function open() { await page.goto(base + '/legacy/?dkvr-check=' + Date.now() + '#/workspace/overview', { waitUntil: 'networkidle' }); await page.locator('.operator-workspace').waitFor(); await page.locator('[data-view="3d"]').click(); await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor(); await canvas.waitFor(); await settle(); }
  async function seek(index) { await page.locator('.timeline').evaluate((e, value) => { e.value = String(value); e.dispatchEvent(new Event('input', { bubbles: true })); }, index); await settle(); }
  async function frameStable(name, index) { check(name, await page.locator('.timeline').inputValue() === String(index)); }
  async function mode(value) { await page.locator(`[data-structure-mode="${value}"]`).click(); await settle(); check(`${value} structure mode is reflected in the scene`, await scene.getAttribute('data-assembly-mode') === value); }
  async function slider(value) { await page.locator('[data-structure-explode]').evaluate((e, value) => { e.value = String(value); e.dispatchEvent(new Event('input', { bubbles: true })); }, value); await settle(); }
  async function visible() { return (await scene.getAttribute('data-visible-groups') || '').split(',').filter(Boolean); }
  async function toggle(id, state) { const input = page.locator(`[data-structure-toggle="${id}"]`); if (await input.isChecked() !== state) await input.setChecked(state); await settle(); }
  async function snapshot(name) { await canvas.scrollIntoViewIfNeeded(); await canvas.evaluate(element => element.blur()); await settle(); const file = name + '-canvas.png', png = pixels(await canvas.screenshot({ path: path.join(out, file), animations: 'disabled' })); report.captures.push(file); return png; }
  async function panel(name) { await scene.scrollIntoViewIfNeeded(); await settle(); const file = name + '.png'; await scene.screenshot({ path: path.join(out, file), animations: 'disabled' }); report.captures.push(file); }
  async function metric(key, value, digits) { const actual = (await page.locator(`[data-scene-metric="${key}"]`).innerText()).replace(/[\s\u00a0\u202f]/g, ''); const expected = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value).replace(/\s/g, ''); check(`${key} matches the existing replay`, actual.includes(expected), { actual, expected }); }
  try {
    await open(); check('Local new GLB loaded successfully', report.glbResponses.some(r => r.status === 200), report.glbResponses);
    const servedAsset = await fetch(report.glbResponses.find(r => r.status === 200).url);
    const servedHash = crypto.createHash('sha256').update(Buffer.from(await servedAsset.arrayBuffer())).digest('hex');
    check('Browser serves the exact newly validated source GLB', servedHash === report.asset.sha256, { served: servedHash, source: report.asset.sha256 });
    const frame = Math.min(23, original.timesteps.length - 1); await seek(frame);
    await page.locator('[data-scene-view="structure"]').click(); await settle();
    const exposed = await page.locator('[data-structure-group]').evaluateAll(elements => elements.map(e => e.dataset.structureGroup));
    check('Every specified mechanical group can be selected independently', groups.every(id => exposed.includes(id)), exposed);
    await mode('assembled'); await canvas.press('Home'); await settle();
    const assembled = await snapshot('assembled-zh-1440'); check('Actual assembled WebGL geometry is visible', brightFraction(assembled) > .03, { brightFraction: brightFraction(assembled) }); await panel('assembled-zh-1440');
    check('Default assembled framing leaves space below the boiler base', bottomEdgeGeometry(assembled) < .01, { brightBottomEdgeFraction: bottomEdgeGeometry(assembled) });
    const initialVisible = await visible(); report.groups = exposed;
    check('Assembled mode exposes all groups', groups.every(id => initialVisible.includes(id)), initialVisible);
    await mode('cutaway'); const cutaway = await snapshot('cutaway-zh-1440');
    check('Default cutaway framing leaves space below the boiler base', bottomEdgeGeometry(cutaway) < .01, { brightBottomEdgeFraction: bottomEdgeGeometry(cutaway) });
    check('Cutaway hides the casing and refractory', !(await visible()).includes('casing') && !(await visible()).includes('refractory'), await visible());
    const shellDifference = difference(assembled, cutaway); check('Cutaway changes actual rendered geometry', shellDifference.changedFraction > .025, shellDifference); await panel('cutaway-zh-1440');
    await mode('exploded'); await slider(100); const exploded = await snapshot('exploded-zh-1440');
    const explosionDifference = difference(cutaway, exploded); check('Exploding parts changes actual rendered geometry', explosionDifference.changedFraction > .025, explosionDifference); await panel('exploded-zh-1440');
    await slider(35); const partial = await snapshot('exploded-35-zh-1440'); const partialDifference = difference(exploded, partial); check('Explosion slider affects WebGL geometry between endpoints', partialDifference.changedFraction > .01, partialDifference);
    await page.locator('[data-structure-reset]').click(); await canvas.press('Home'); await settle(); const restored = await snapshot('restored-zh-1440');
    const restoration = difference(assembled, restored); check('Restore returns to the initial assembled geometry', restoration.changedFraction < .01, restoration); await frameStable('All assembly views and slider preserve the paused replay time', frame);
    for (const id of groups) {
      const button = page.locator(`[data-structure-group="${id}"]`); await button.focus(); await page.keyboard.press('Enter'); await settle();
      check(`${id}: keyboard selects this structure group`, await scene.getAttribute('data-structure-part') === id && await button.getAttribute('aria-pressed') === 'true');
      await toggle(id, false); check(`${id}: hidden group leaves the visible group set`, !(await visible()).includes(id));
      await toggle(id, true); check(`${id}: restored group re-enters the visible group set`, (await visible()).includes(id));
      await page.locator('[data-structure-focus]').click(); await settle(); check(`${id}: focus retains a visible canvas`, await canvas.isVisible());
    }
    await frameStable('Sixteen group selections, visibility changes and camera focus preserve replay time', frame);
    await page.locator('[data-structure-reset]').click(); await canvas.press('Home'); await settle();
    const beforeFocus = await snapshot('before-focus'); await page.locator('[data-structure-group="upperDrum"]').click(); await page.locator('[data-structure-focus]').click(); await settle();
    const focused = await snapshot('upper-drum-focus'); const focusDifference = difference(beforeFocus, focused); check('Group focus actually changes the rendered view', focusDifference.changedFraction > .01, focusDifference);
    await canvas.press('Home'); await settle();
    for (const id of groups) await toggle(id, false);
    check('Every structure group can be hidden', (await visible()).length === 0, await visible());
    const beforeHidden = await scene.getAttribute('data-structure-part'), beforeSource = await scene.getAttribute('data-selection-source');
    await canvas.scrollIntoViewIfNeeded(); const box = await canvas.boundingBox();
    for (const x of [.3, .5, .7]) for (const y of [.3, .5, .7]) await page.mouse.click(box.x + box.width * x, box.y + box.height * y);
    check('Hidden meshes cannot be selected through actual pointer raycasts', await scene.getAttribute('data-structure-part') === beforeHidden && await scene.getAttribute('data-selection-source') === beforeSource);
    const blank = await snapshot('all-groups-hidden'); const hiddenDifference = difference(assembled, blank);
    check('Hiding all groups removes actual model pixels', hiddenDifference.changedFraction > .025, hiddenDifference);
    await mode('cutaway'); await canvas.press('Home'); await settle(); await canvas.scrollIntoViewIfNeeded();
    const cutBox = await canvas.boundingBox(); let selectedByMesh = false;
    for (const x of [.4, .5, .6, .3, .7]) { for (const y of [.4, .5, .6, .3, .7]) { await page.mouse.click(cutBox.x + cutBox.width * x, cutBox.y + cutBox.height * y); if (await scene.getAttribute('data-selection-source') === 'mesh') { selectedByMesh = true; break; } } if (selectedByMesh) break; }
    check('Visible cutaway internals are selectable by actual mesh raycast', selectedByMesh);
    check('Invisible casing and refractory never take the cutaway raycast hit', !['casing', 'refractory'].includes(await scene.getAttribute('data-structure-part')));
    await page.locator('[data-structure-reset]').click();
    for (const viewport of [{ width: 1440, height: 1100 }, { width: 375, height: 844 }, { width: 844, height: 390 }]) {
      await page.setViewportSize(viewport);
      for (const language of ['zh', 'en', 'ru']) {
        await page.locator('.header-language select').selectOption(language); await mode('cutaway'); await settle();
        const layout = await page.evaluate(() => { const p = document.querySelector('.boiler-scene-3d'); return { width: innerWidth, documentWidth: document.documentElement.scrollWidth, panelWidth: p.clientWidth, panelScrollWidth: p.scrollWidth, undersized: [...p.querySelectorAll('[data-structure-mode],[data-structure-group],[data-structure-focus],[data-structure-reset],[data-scene-view]')].map(e => ({ label: e.textContent.trim(), width: e.getBoundingClientRect().width, height: e.getBoundingClientRect().height })).filter(b => b.width < 43.9 || b.height < 43.9), unlabeled: [...p.querySelectorAll('input')].filter(e => !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby')).map(e => e.outerHTML) }; });
        check(`${language} ${viewport.width}: structure controls do not overflow`, layout.documentWidth <= layout.width + 2 && layout.panelScrollWidth <= layout.panelWidth + 2, layout);
        check(`${language} ${viewport.width}: primary buttons retain 44px targets`, layout.undersized.length === 0, layout.undersized);
        check(`${language} ${viewport.width}: structure inputs have accessible names`, layout.unlabeled.length === 0, layout.unlabeled);
        await frameStable(`${language} ${viewport.width}: locale and resize preserve paused replay`, frame);
        await panel(`cutaway-${language}-${viewport.width}`);
        const render = await snapshot(`cutaway-${language}-${viewport.width}`); check(`${language} ${viewport.width}: actual model still renders`, brightFraction(render) > .015, { brightFraction: brightFraction(render) });
      }
    }
    await page.setViewportSize({ width: 1440, height: 1100 }); await page.locator('.header-language select').selectOption('zh');
    await page.locator('[data-scene-view="readings"]').click(); await page.locator('[data-scene-part="burner"]').click();
    const boiler = original.timesteps[frame].boilers[0]; await metric('fuel', boiler.fuel, 1); await metric('load', boiler.load * 100, 1);
    await page.locator('[data-scene-part="safety"]').click(); await metric('pressure', original.timesteps[frame].pressure, 2);
    check('The readings explicitly retain the simulation/data boundary', /仿真|模拟/.test(await scene.innerText()));
    await page.locator('[data-view="process"]').click(); await page.locator('[data-view="3d"]').click(); await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor(); await frameStable('Leaving and returning to 3D preserves the same paused frame', frame);
    fixture = structuredClone(original); fixture.experiment_id = null;
    for (const row of fixture.timesteps) for (const boiler of row.boilers) { delete boiler.load; delete boiler.fuel; delete boiler.efficiency; delete boiler.stored_heat_mj; }
    report.fixtures.push({ name: 'missing-optional-telemetry', scope: 'Browser-only GET bootstrap override; no saved experiment changes' });
    await open(); await page.locator('[data-scene-view="readings"]').click(); await page.locator('[data-scene-part="burner"]').click();
    for (const key of ['load', 'fuel', 'efficiency']) check(`Missing ${key} stays unavailable after the model replacement`, (await page.locator(`[data-scene-metric="${key}"]`).innerText()).includes('—'));
    await page.locator('[data-scene-view="structure"]').click(); await mode('cutaway'); check('Mechanical inspection remains available when optional telemetry is missing', await page.locator('[data-structure-group]').count() >= groups.length); await panel('missing-telemetry');
    fixture = null;
    check('No browser runtime errors', report.errors.length === 0, report.errors); check('No browser console errors', report.consoleErrors.length === 0, report.consoleErrors); check('No attempted backend writes', report.blockedWrites.length === 0, report.blockedWrites); check('No external network dependency', report.externalRequests.length === 0, report.externalRequests);
    report.passed = true;
  } catch (error) { report.error = error.stack || String(error); await page.screenshot({ path: path.join(out, 'failure.png'), fullPage: true }).catch(() => {}); throw error; }
  finally { report.completedAt = new Date().toISOString(); fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2)); await browser.close(); console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length, report: path.join(out, 'verification.json'), error: report.error })); }
})().catch(error => { report.error ||= error.stack || String(error); fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2)); console.error(error); process.exitCode = 1; });
