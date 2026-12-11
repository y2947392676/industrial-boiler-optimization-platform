// Actual local plant WebGL acceptance. GET-only; all fixtures stay in the browser.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const zlib = require('node:zlib');
const { createRequire } = require('node:module');
const { pathToFileURL } = require('node:url');
const { chromium, launchOptions } = require('./browser-runtime.cjs');
const { pixels, difference, brightFraction } = require('./browser-pixels.cjs');
const root = path.resolve(__dirname, '..');
const base = (process.env.STEAMLAB_UI_URL || process.env.STEAMLAB_TEST_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const origin = new URL(base);
assert(['localhost', '127.0.0.1'].includes(origin.hostname), 'Use only a local preview.');
const out = path.resolve(process.env.STEAMLAB_UI_OUTPUT || process.env.STEAMLAB_TEST_OUTPUT || path.join(root, 'docs/research/2026-10-08/plant-3d/validation'));
fs.mkdirSync(out, { recursive: true });
const report = { passed: false, startedAt: new Date().toISOString(), base, scope: 'GET-only actual WebGL and labelled browser fixtures; no accounts, saved experiments, industrial telemetry or process controls are written.', checks: [], captures: [], errors: [], consoleErrors: [], blockedWrites: [], externalRequests: [], assets: [], fixtures: [] };
function check(name, value, detail) { report.checks.push({ name, passed: !!value, ...(detail === undefined ? {} : { detail }) }); console.log((value ? 'PASS ' : 'FAIL ') + name); assert.ok(value, name + (detail === undefined ? '' : ': ' + JSON.stringify(detail))); }
const sha = buffer => crypto.createHash('sha256').update(buffer).digest('hex');
const compact = value => String(value).replace(/[\s\u00a0\u202f]/g, '').replace(/−/g, '-');
const format = (value, digits = 1, language = 'zh') => Number.isFinite(value) ? new Intl.NumberFormat({ zh: 'zh-CN', en: 'en-GB', ru: 'ru-RU' }[language], { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value) : '—';
async function assetChecks() {
  const manifest = JSON.parse(fs.readFileSync(path.join(root, 'assets/plant/asset-manifest.json'), 'utf8'));
  const spec = JSON.parse(fs.readFileSync(path.join(root, 'frontend/src/assets/plant-equipment-layout.json'), 'utf8'));
  const local = createRequire(path.join(root, 'frontend/package.json'));
  const THREE = await import(pathToFileURL(path.join(path.dirname(local.resolve('three')), 'three.module.js')).href);
  const sources = [];
  for (const reference of [manifest.layout, manifest.equipment_spec]) { const bytes = fs.readFileSync(path.join(root, reference.path)); check(`${reference.path}: asset build records the current geometry/layout contract`, bytes.length === reference.bytes && sha(bytes) === reference.sha256); }
  for (const file of manifest.assets) {
    const bytes = fs.readFileSync(path.join(root, file.path));
    check(`${file.path}: source bytes and hash match the manifest`, bytes.length === file.bytes && sha(bytes) === file.sha256);
    if (!file.path.endsWith('.glb')) {
      const signature = bytes.subarray(0, 4).toString('hex'), content = signature === '28b52ffd' ? zlib.zstdDecompressSync(bytes) : signature.startsWith('1f8b') ? zlib.gunzipSync(bytes) : bytes;
      check('The full boiler-house scene includes a native editable Blender project', content.toString('ascii', 0, 7) === 'BLENDER');
      continue;
    }
    check(`${file.path}: complete glTF binary`, bytes.toString('ascii', 0, 4) === 'glTF' && bytes.readUInt32LE(4) === 2 && bytes.readUInt32LE(8) === bytes.length);
    const gltf = JSON.parse(bytes.toString('utf8', 20, 20 + bytes.readUInt32LE(12)));
    check(`${file.path}: geometry is self-contained without external textures or buffers`, !(gltf.buffers || []).some(b => b.uri && !b.uri.startsWith('data:')) && !(gltf.images || []).some(i => i.uri && !i.uri.startsWith('data:')));
    sources.push({ file: file.path, bytes: bytes.length, sha256: sha(bytes), meshes: gltf.meshes.length });
    const parents = new Map(), matrices = new Map(); gltf.nodes.forEach((node, i) => (node.children || []).forEach(child => parents.set(child, i)));
    function world(index) { if (matrices.has(index)) return matrices.get(index); const node = gltf.nodes[index], matrix = new THREE.Matrix4(); if (node.matrix) matrix.fromArray(node.matrix); else matrix.compose(new THREE.Vector3().fromArray(node.translation || [0, 0, 0]), new THREE.Quaternion().fromArray(node.rotation || [0, 0, 0, 1]), new THREE.Vector3().fromArray(node.scale || [1, 1, 1])); if (parents.has(index)) matrix.premultiply(world(parents.get(index))); matrices.set(index, matrix); return matrix; }
    function descendants(index) { return [index, ...(gltf.nodes[index].children || []).flatMap(descendants)]; }
    function bounds(indices) { const result = new THREE.Box3(); for (const index of indices) { const node = gltf.nodes[index]; if (node.mesh !== undefined) for (const primitive of gltf.meshes[node.mesh].primitives) { const a = gltf.accessors[primitive.attributes.POSITION]; result.union(new THREE.Box3(new THREE.Vector3().fromArray(a.min), new THREE.Vector3().fromArray(a.max)).applyMatrix4(world(index))); } } return result; }
    if (file.path.endsWith('/plant-equipment.glb')) {
      for (const [name, definition] of Object.entries(spec.assets)) {
        const group = gltf.nodes.findIndex(node => node.name === name); check(`${name}: auxiliary template has its own reusable assembly root`, group >= 0);
        const children = descendants(group), geometry = bounds(children); check(`${name}: reusable assembly contains visible geometry`, !geometry.isEmpty());
        for (const [portId, port] of Object.entries(definition.ports)) {
          const marker = children.find(index => gltf.nodes[index].extras?.portId === portId); check(`${name}.${portId}: exported port marker exists with the correct medium`, marker !== undefined && gltf.nodes[marker].extras?.system === port.system);
          const actual = new THREE.Vector3().setFromMatrixPosition(world(marker)).toArray(); check(`${name}.${portId}: GLB connector position equals the layout interface`, actual.every((v, i) => Math.abs(v - port.position[i]) < 1e-5), { actual, expected: port.position });
        }
      }
    } else if (file.path.endsWith('/boiler-context.glb')) {
      const box = bounds(gltf.nodes.map((_, index) => index)), size = box.getSize(new THREE.Vector3());
      check('The contextual boiler retains metre-scale geometry instead of a normalized unit cube', size.x > 6 && size.y > 5 && size.z > 3, { size: size.toArray(), min: box.min.toArray(), max: box.max.toArray() });
    }
  }
  report.assetSources = sources;
}

// Explicit UI contract; kept together so any implementation adjustment is visible.
const S = {
  root: '[data-plant-scene]', canvas: 'canvas.plant-webgl-canvas', view: '[data-plant-view="3d"]',
  node: '[data-plant-boiler]', facility: '[data-plant-equipment]', system: '[data-plant-system]',
  detail: '[data-plant-detail]', inspect: '[data-plant-inspect]', return: '[data-factory-return]',
  toggle: '[data-plant-pipes]', reset: '[data-plant-camera="reset"]',
};

(async () => {
  await assetChecks();
  report.buildIndexSha256 = sha(fs.readFileSync(path.join(root, 'frontend/dist/index.html')));
  const response = await fetch(base + '/api/bootstrap/'); assert.equal(response.status, 200);
  const bootstrap = await response.json(), original = bootstrap.simulation;
  assert(original.timesteps.length > 3); let fixture;
  report.source = { frameCount: original.timesteps.length, boilerIds: original.timesteps[0].boilers.map(b => b.id), note: 'Current replay identities only; additional layout slots are not connected plant assets.' };
  const browser = await chromium.launch(launchOptions());
  const context = await browser.newContext({ viewport: { width: 1440, height: 1100 }, reducedMotion: 'reduce', deviceScaleFactor: 1, serviceWorkers: 'block' });
  await context.addInitScript(() => { localStorage.setItem('steamlab-language', 'zh'); localStorage.removeItem('industrial-factory-layout-v1'); });
  await context.route('**/*', async route => {
    const request = route.request(), url = new URL(request.url());
    if (['blob:', 'data:'].includes(url.protocol)) return route.continue();
    if (url.origin !== origin.origin) { report.externalRequests.push(request.url()); return route.abort(); }
    if (request.method() !== 'GET') { report.blockedWrites.push({ method: request.method(), url: request.url() }); return route.abort(); }
    if (fixture && url.pathname === '/api/bootstrap/') return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ ...bootstrap, simulation: fixture }) });
    return route.continue();
  });
  const page = await context.newPage(); page.setDefaultTimeout(30000);
  page.on('pageerror', error => report.errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') report.consoleErrors.push(message.text()); });
  page.on('response', response => { if (/\.glb(?:\?|$)/.test(response.url())) report.assets.push({ url: response.url(), status: response.status() }); });
  const scene = page.locator(S.root), canvas = page.locator(S.canvas);
  async function settle() { await page.evaluate(async () => { await document.fonts.ready; await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))); }); await page.waitForTimeout(200); }
  async function open() { await page.goto(base + '/legacy/?plant-check=' + Date.now() + '#/workspace/overview', { waitUntil: 'networkidle' }); await page.locator('.operator-workspace').waitFor(); await page.locator(S.view).click(); await page.locator(S.root + '[data-ready="true"]').waitFor(); await canvas.waitFor(); await settle(); }
  async function seek(index) { await page.locator('.timeline').evaluate((element, value) => { element.value = String(value); element.dispatchEvent(new Event('input', { bubbles: true })); }, index); await settle(); }
  async function stable(name, index) { check(name, await page.locator('.timeline').inputValue() === String(index)); }
  async function count(value) { const config = page.locator('[data-plant-config]'); if (await config.count() && !await config.evaluate(element => element.open)) await config.locator('summary').click(); await page.locator('[data-factory-count-input]').fill(String(value)); await page.locator('[data-factory-count-apply]').click(); await settle(); }
  async function canvasCapture(name) { await canvas.scrollIntoViewIfNeeded(); await canvas.evaluate(element => element.blur()); await settle(); const file = name + '-canvas.png'; const png = pixels(await canvas.screenshot({ path: path.join(out, file), animations: 'disabled' })); report.captures.push(file); return png; }
  async function panel(name) { await scene.scrollIntoViewIfNeeded(); await settle(); const file = name + '.png'; await scene.screenshot({ path: path.join(out, file), animations: 'disabled' }); report.captures.push(file); }
  async function identityList() { return page.locator(S.node).evaluateAll(elements => elements.map(element => ({ identity: element.dataset.recordId, index: element.dataset.plantBoiler, mapped: element.dataset.connected, state: element.dataset.state, text: element.textContent.trim() }))); }
  async function nodeFor(id) { const list = await identityList(); const item = list.find(item => item.identity === id); assert(item, `Recorded device ${id} remains in the layout`); return page.locator(`[data-plant-boiler="${item.index}"]`); }
  async function chooseNode(id) { const node = await nodeFor(id); await node.focus(); await page.keyboard.press('Enter'); await settle(); check(`${id}: keyboard selects the recorded boiler`, await node.getAttribute('aria-pressed') === 'true'); return node; }
  async function metric(key, value, digits = 1, language = 'zh') { const actual = compact(await page.locator(`[data-plant-metric="${key}"]`).innerText()), expected = compact(format(value, digits, language)); check(`${key} retains its source value`, actual.includes(expected), { actual, expected }); }
  try {
    await open();
    for (const asset of report.assetSources) {
      const name = path.basename(asset.file, '.glb'), response = report.assets.find(item => item.status === 200 && new URL(item.url).pathname.includes(name));
      check(`${name}: the browser loads the local asset`, !!response, report.assets);
      const actual = sha(Buffer.from(await (await fetch(response.url)).arrayBuffer())); check(`${name}: served GLB exactly matches the validated source`, actual === asset.sha256, { actual, expected: asset.sha256 });
    }
    const frame = Math.min(23, original.timesteps.length - 1); await seek(frame);
    check('The default plant scene exposes eight boiler layout positions', await page.locator(S.node).count() === 8);
    const initial = await canvasCapture('plant-zh-1440'); check('The actual plant WebGL geometry is visible', brightFraction(initial) > .02, { brightFraction: brightFraction(initial) }); await panel('plant-zh-1440');
    await stable('Entering the plant scene preserves paused replay time', frame);
    report.initialIdentities = await identityList();
    check('Only actual recorded identities are connected to the replay', report.initialIdentities.filter(item => item.mapped === 'true').length === original.timesteps[frame].boilers.length, report.initialIdentities);
    const ids = original.timesteps[frame].boilers.map(boiler => boiler.id), selectedId = ids[1];
    await chooseNode(selectedId);
    const selectedBoiler = original.timesteps[frame].boilers.find(boiler => boiler.id === selectedId);
    await metric('steam', selectedBoiler.steam); await metric('fuel', selectedBoiler.fuel, 0); await metric('load', selectedBoiler.load * 100, 0);
    await page.locator(S.inspect).click(); await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
    check('Plant drill-down opens the exact selected recorded boiler', (await page.locator('.scene-3d-heading').innerText()).includes(selectedId));
    await page.locator('[data-scene-view="structure"]').click(); await page.locator('[data-structure-mode="exploded"]').click();
    check('The existing single-boiler disassembly remains available from the plant', await page.locator('.boiler-scene-3d').getAttribute('data-assembly-mode') === 'exploded');
    await page.locator(S.return).click(); await canvas.waitFor(); await settle();
    check('Returning to the plant retains the chosen identity', await (await nodeFor(selectedId)).getAttribute('aria-pressed') === 'true');
    await stable('Plant to single-boiler disassembly and back preserves replay time', frame);
    const unknown = (await identityList()).find(item => item.mapped !== 'true'); assert(unknown);
    await page.locator(`[data-plant-boiler="${unknown.index}"]`).click(); await settle();
    const unknownMetrics = await page.locator('[data-plant-metric]').allTextContents();
    check('Unconnected layout slots keep all measurements unavailable', unknownMetrics.length > 0 && unknownMetrics.every(text => text.includes('—')), unknownMetrics);
    check('Unconnected layout slots cannot borrow a recorded boiler detail', await page.locator(S.inspect).count() === 0 || await page.locator(S.inspect).isDisabled());
    check('Unconnected layout selection does not relabel the active recorded boiler', (await page.locator('.op-selected-title').innerText()).includes(selectedId));
    await panel('unconnected-layout-slot');

    const equipmentIds = await page.locator(S.facility).evaluateAll(elements => elements.map(element => element.dataset.plantEquipment));
    check('The scene includes individually inspectable auxiliary facilities', equipmentIds.length >= 6, equipmentIds);
    await page.locator('.plant-lists details').nth(1).locator('summary').click();
    for (const id of equipmentIds) {
      const control = page.locator(`[data-plant-equipment="${id}"]`); await control.focus(); await page.keyboard.press('Enter'); await settle();
      check(`${id}: facility selection identifies the real structure group`, await scene.getAttribute('data-selected-kind') === 'equipment' && await scene.getAttribute('data-selected-id') === id);
      const fields = await page.locator('[data-plant-metric]').allTextContents();
      check(`${id}: unconnected auxiliary pressure and flow remain unknown`, fields.length > 0 && fields.every(text => text.includes('—')), fields);
    }
    await panel('facility-inspection'); await stable('Facility inspection does not change the replay cursor', frame);
    check('The visible flow annotation describes schematic direction', await scene.getAttribute('data-flow-kind') === 'schematic-direction' && /示意/.test(await scene.innerText()));
    const systems = await page.locator(S.system).evaluateAll(elements => elements.map(element => element.dataset.plantSystem));
    check('Process systems are individually selectable', systems.includes('all') && systems.length >= 6, systems);
    for (const key of systems) { await page.locator(`[data-plant-system="${key}"]`).click(); await settle(); check(`${key}: process-system selection is reflected in the scene`, await scene.getAttribute('data-selected-system') === key); }
    await page.locator('[data-plant-system="all"]').click(); await page.locator(S.reset).click(); await settle();
    const withPipes = await canvasCapture('plant-all-pipes'); await page.locator(S.toggle).uncheck(); await settle();
    check('Pipe visibility can be disabled without hiding equipment identities', await scene.getAttribute('data-pipes-visible') === 'false' && await page.locator(S.node).count() === 8);
    const withoutPipes = await canvasCapture('plant-pipes-hidden'), pipeDifference = difference(withPipes, withoutPipes);
    check('Pipe visibility changes the actual WebGL scene', pipeDifference.changedFraction > .0005, pipeDifference);
    await page.locator(S.toggle).check(); await settle();
    const withPipesAgain = await canvasCapture('plant-pipes-restored'), pipeRestore = difference(withPipes, withPipesAgain);
    check('Restoring pipes returns to the same process geometry', pipeRestore.changedFraction < .01, pipeRestore);
    const building = page.locator('[data-plant-building]'); const initialBuilding = await building.isChecked(); await building.setChecked(!initialBuilding); await settle();
    const changedBuilding = await canvasCapture('plant-building-toggle'), buildingDifference = difference(withPipesAgain, changedBuilding);
    check('Building visibility changes actual geometry', buildingDifference.changedFraction > .0005, buildingDifference);
    await building.setChecked(initialBuilding); await settle(); await stable('System and visibility controls preserve replay time', frame);
    await page.locator(S.reset).click(); await canvas.scrollIntoViewIfNeeded(); await settle();
    const hitBox = await canvas.boundingBox(), initialHitSelection = await scene.getAttribute('data-selected-id'); let meshSelected = false;
    for (const x of [.5, .6, .4, .7, .3, .8, .2]) { for (const y of [.5, .6, .4, .7, .3, .8, .2]) { await page.mouse.click(hitBox.x + hitBox.width * x, hitBox.y + hitBox.height * y); if (await scene.getAttribute('data-selection-source') === 'mesh' && await scene.getAttribute('data-selected-id') !== initialHitSelection) { meshSelected = true; break; } } if (meshSelected) break; }
    check('Actual canvas raycasting selects a visible equipment instance', meshSelected);
    const beforeDrag = await scene.getAttribute('data-selected-id'); await page.mouse.move(hitBox.x + hitBox.width * .4, hitBox.y + hitBox.height * .5); await page.mouse.down(); await page.mouse.move(hitBox.x + hitBox.width * .65, hitBox.y + hitBox.height * .6, { steps: 12 }); await page.mouse.up();
    check('Dragging the plant camera does not accidentally select equipment', await scene.getAttribute('data-selected-id') === beforeDrag);
    await page.locator(S.reset).click(); const normalView = await canvasCapture('plant-camera-default'); await page.locator('[data-plant-camera="top"]').click(); const topView = await canvasCapture('plant-camera-top');
    const topDifference = difference(normalView, topView); check('The top-view command changes the actual camera projection', topDifference.changedFraction > .02, topDifference); await page.locator(S.reset).click();

    const recordedKpis = await page.locator('.op-kpis').innerText();
    for (const n of [1, 12, 100, 8]) {
      await count(n); const expectedCount = Math.max(n, ids.length); await page.waitForFunction(({ selector, count }) => document.querySelectorAll(selector).length === count, { selector: S.node, count: expectedCount });
      check(`${n}-slot request creates all corresponding WebGL boiler instances`, Number(await scene.getAttribute('data-boiler-instances')) === expectedCount);
      check(`${n}-slot request retains all recorded identities`, (await identityList()).filter(item => item.mapped === 'true').map(item => item.identity).sort().join('|') === [...ids].sort().join('|'));
      check(`${n}-slot layout never changes recorded KPIs`, await page.locator('.op-kpis').innerText() === recordedKpis);
      check(`${n}-slot count is only a local layout preference`, await page.evaluate(() => JSON.parse(localStorage.getItem('industrial-factory-layout-v1')).count) === n);
      if (n === 100) { const allUnits = await canvasCapture('plant-100-layout'); check('One hundred layout slots render a nonempty scene', brightFraction(allUnits) > .005); }
      await stable(`${n}-slot change preserves paused replay time`, frame);
    }
    for (const invalid of [0, 101]) { await count(invalid); check(`Invalid count ${invalid} is explained without changing the layout`, await page.locator('[data-factory-layout-error]').isVisible() && await page.locator(S.node).count() === 8); }
    await count(8); await page.locator('[data-plant-view="2d"]').click(); await page.locator('[data-factory-overview]').waitFor();
    check('The 2D diagram keeps the same saved eight-slot layout', await page.locator('[data-factory-node]').count() === 8);
    await page.locator(S.view).click(); await page.locator(S.root + '[data-ready="true"]').waitFor();
    await stable('2D and plant 3D switching keeps replay time', frame);

    for (const viewport of [{ width: 1440, height: 1100 }, { width: 375, height: 844 }, { width: 844, height: 390 }]) {
      await page.setViewportSize(viewport);
      for (const language of ['zh', 'en', 'ru']) {
        await page.locator('.header-language select').selectOption(language); await page.locator(S.reset).click(); await settle();
        const layout = await page.evaluate(() => { const p = document.querySelector('[data-plant-scene]'); const controls = [...p.querySelectorAll('button,input,select')].filter(element => element.getClientRects().length && element.getBoundingClientRect().width && element.type !== 'checkbox'); return { width: innerWidth, documentWidth: document.documentElement.scrollWidth, panelWidth: p.clientWidth, panelScrollWidth: p.scrollWidth, smallControls: controls.map(e => ({ label: e.getAttribute('aria-label') || e.textContent.trim(), width: e.getBoundingClientRect().width, height: e.getBoundingClientRect().height })).filter(b => b.width < 43.9 || b.height < 43.9), unnamed: [...p.querySelectorAll('input')].filter(e => !e.labels?.length && !e.getAttribute('aria-label') && !e.getAttribute('aria-labelledby')).map(e => e.outerHTML) }; });
        check(`${language} ${viewport.width}: plant view has no horizontal overflow`, layout.documentWidth <= layout.width + 2 && layout.panelScrollWidth <= layout.panelWidth + 2, layout);
        check(`${language} ${viewport.width}: visible controls have 44px targets`, layout.smallControls.length === 0, layout.smallControls);
        check(`${language} ${viewport.width}: form controls have accessible labels`, layout.unnamed.length === 0, layout.unnamed);
        const capture = await canvasCapture(`plant-${language}-${viewport.width}`); check(`${language} ${viewport.width}: actual WebGL scene remains visible`, brightFraction(capture) > .01, { brightFraction: brightFraction(capture) });
        await panel(`plant-${language}-${viewport.width}`); await stable(`${language} ${viewport.width}: translation and resize preserve replay time`, frame);
      }
    }

    await page.setViewportSize({ width: 1440, height: 1100 }); await page.locator('.header-language select').selectOption('zh');
    fixture = structuredClone(original); fixture.experiment_id = null;
    const [firstId, secondId, thirdId] = ids; assert(thirdId, 'The identity fixture needs three recorded IDs');
    const synthetic = new Map(ids.slice(0, 3).map((id, index) => [id, { ...original.timesteps[0].boilers.find(boiler => boiler.id === id), steam: (index + 1) * 11, fuel: (index + 1) * 111, load: (index + 1) * .2 }]));
    for (const [index, row] of fixture.timesteps.entries()) { const order = index === 0 ? [secondId, firstId] : index === 1 ? [firstId] : [thirdId, secondId, firstId]; row.boilers = order.map(id => structuredClone(synthetic.get(id))); row.supply = row.boilers.reduce((n, b) => n + b.steam, 0); row.fuel = row.boilers.reduce((n, b) => n + b.fuel, 0); }
    report.fixtures.push({ name: 'reordered-and-missing-frame-identities', scope: 'Browser-only GET bootstrap override. Values and missing rows are synthetic, never saved as an experiment.' });
    await open();
    for (const index of [0, 1, 2]) {
      await seek(index); const list = await identityList(), presentIds = fixture.timesteps[index].boilers.map(b => b.id);
      check(`Fixture frame ${index}: all historical identities retain layout positions`, ids.every(id => list.some(item => item.identity === id)), list);
      check(`Fixture frame ${index}: connectivity follows the actual current identities`, list.filter(item => item.mapped === 'true').map(item => item.identity).sort().join('|') === [...presentIds].sort().join('|'), list);
      await chooseNode(secondId);
      if (!presentIds.includes(secondId)) { check('Missing-frame boiler values are unavailable, without stale readings', (await page.locator('[data-plant-metric]').allTextContents()).every(text => text.includes('—'))); check('A missing-frame boiler cannot open another device by array position', await page.locator(S.inspect).count() === 0 || await page.locator(S.inspect).isDisabled()); }
      else { await metric('steam', 22); await metric('fuel', 222, 0); await page.locator(S.inspect).click(); await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor(); check(`Fixture frame ${index}: drill-down uses the matching source index`, (await page.locator('.scene-3d-heading').innerText()).includes(secondId)); await page.locator(S.return).click(); await settle(); }
    }
    await panel('identity-fixture');
    await seek(2); await page.locator(S.reset).click(); await settle(); const pausedPaths = await canvasCapture('paths-paused');
    await page.locator('.op-replay-action').click(); await page.waitForTimeout(650); const playingPaths = await canvasCapture('paths-playing'); await page.locator('.op-replay-action').click();
    const pathMovement = difference(pausedPaths, playingPaths);
    check('Static design-direction arrows do not animate as unmeasured flow during replay', pathMovement.changedFraction < .001 && await scene.getAttribute('data-flow-kind') === 'schematic-direction', pathMovement);
    fixture = structuredClone(original); fixture.experiment_id = null;
    fixture.boilers = Array.from({ length: 101 }, (_, index) => ({ id: `QA-${index + 1}`, name: `QA-${index + 1}` }));
    fixture.timesteps = fixture.timesteps.slice(0, 3).map(row => ({ ...row, boilers: fixture.boilers.map(definition => ({ ...structuredClone(original.timesteps[0].boilers[0]), ...definition })) }));
    report.fixtures.push({ name: '101-recorded-identities', scope: 'Browser-only bootstrap identity catalogue; checks graceful capacity handling, not 101-boiler performance.' });
    await page.goto(base + '/legacy/?plant-capacity-check=' + Date.now() + '#/workspace/overview', { waitUntil: 'networkidle' }); await page.locator('[data-plant-capacity]').waitFor();
    check('A catalogue beyond the 3D capacity preserves all identities with an explanation', await page.locator(S.node).count() === 101 && (await page.locator('[data-plant-capacity]').innerText()).includes('101'));
    check('Capacity handling never silently renders a truncated boiler fleet', await scene.getAttribute('data-boiler-instances') === '0');
    await page.locator('[data-plant-fallback]').click(); await page.locator('[data-factory-overview]').waitFor();
    check('Capacity fallback retains the complete catalogue in the 2D overview', await page.locator('[data-factory-node]').count() === 101);
    fixture = null; await open(); await seek(frame);
    await canvas.evaluate(element => { const gl = element.getContext('webgl2') || element.getContext('webgl'); const extension = gl && gl.getExtension('WEBGL_lose_context'); if (!extension) throw Error('Context loss extension is unavailable'); extension.loseContext(); });
    await page.locator('[data-plant-fallback]').waitFor();
    check('Actual WebGL loss explains failure and provides a usable fallback action', await page.locator('[data-plant-fallback]').isVisible());
    await page.locator('[data-plant-fallback]').click();
    await page.locator('[data-factory-overview]').waitFor();
    check('Actual WebGL context loss returns to a usable 2D factory diagram', await page.locator('[data-factory-node]').count() === 8);
    await stable('Plant WebGL failure preserves the replay position', frame); await page.screenshot({ path: path.join(out, 'webgl-fallback.png'), fullPage: true }); report.captures.push('webgl-fallback.png');
    check('No runtime errors', report.errors.length === 0, report.errors); check('No browser console errors', report.consoleErrors.length === 0, report.consoleErrors); check('No attempted writes', report.blockedWrites.length === 0, report.blockedWrites); check('No external network dependency', report.externalRequests.length === 0, report.externalRequests);
    report.passed = true;
  } catch (error) { report.error = error.stack || String(error); await page.screenshot({ path: path.join(out, 'failure.png'), fullPage: true }).catch(() => {}); throw error; }
  finally { report.completedAt = new Date().toISOString(); fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2)); await browser.close(); console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length, output: out, error: report.error })); }
})().catch(error => { report.error ||= error.stack || String(error); fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2)); console.error(error); process.exitCode = 1; });
