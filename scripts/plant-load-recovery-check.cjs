// Read-only checks against the running local app; failures are injected in an isolated browser.
const assert = require('node:assert/strict');
const fs = require('node:fs'), path = require('node:path');
const { chromium, launchOptions } = require('./browser-runtime.cjs');
const out = path.resolve(__dirname, '../docs/research/2026-10-16/3d-load-recovery');
const base = (process.env.PLANT_RECOVERY_TEST_URL || 'http://127.0.0.1:8000') + '/legacy/#/workspace/overview';
const checks = [];
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch(launchOptions());
  async function pageFor(locale = 'zh', viewport = { width: 1440, height: 960 }) {
    const context = await browser.newContext({ viewport });
    await context.addInitScript(value => localStorage.setItem('steamlab-language', value), locale);
    return { context, page: await context.newPage() };
  }
  try {
    for (const locale of ['zh', 'en', 'ru']) {
      const { context, page } = await pageFor(locale);
      const errors = []; page.on('pageerror', e => errors.push(e.message));
      const separateSceneStyles = [];
      await page.route('**/assets/PlantScene3D-*.css', route => { separateSceneStyles.push(route.request().url()); return route.abort('failed'); });
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-loader][data-state="ready"]').waitFor();
      assert.equal(await page.locator('[data-plant-view]').count(), 2);
      assert.equal(await page.locator('[data-plant-scene]').getAttribute('data-ready'), 'true');
      assert.equal(await page.locator('canvas.plant-webgl-canvas').count(), 1);
      await page.locator('[data-plant-view="2d"]').click();
      await page.locator('[data-plant-loader]').waitFor({ state: 'detached' });
      await page.locator('[data-plant-view="3d"]').click();
      await page.locator('[data-plant-loader][data-state="ready"]').waitFor();
      assert.deepEqual(errors, []);
      checks.push({ scenario: 'normal and 2D/3D return', locale, passed: true });
      if (locale === 'zh') {
        assert.deepEqual(separateSceneStyles, []);
        checks.push({ scenario: '3D loads with the old standalone CSS path blocked; that path is no longer requested', passed: true });
      }
      if (locale === 'zh') await page.locator('.op-factory-workspace').screenshot({ path: path.join(out, '3d-normal.png') });
      await context.close();
    }
    {
      const { context, page } = await pageFor();
      await page.route('**/assets/three-vendor-*.js', route => route.abort('failed'));
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-load-error]').waitFor({ timeout: 10000 });
      assert.equal(await page.locator('[data-plant-view]').count(), 2);
      assert.match(await page.locator('[data-plant-retry]').innerText(), /刷新页面/);
      await page.screenshot({ path: path.join(out, 'module-failure.png'), fullPage: true });
      await page.unroute('**/assets/three-vendor-*.js');
      const navigation = page.waitForEvent('domcontentloaded');
      await page.locator('[data-plant-retry]').click(); await navigation;
      await page.locator('[data-plant-loader][data-state="ready"]').waitFor();
      checks.push({ scenario: '3D engine module failure shows error and reload recovers', passed: true });
      await context.close();
    }
    {
      const { context, page } = await pageFor();
      let failModel = true;
      await page.route('**/assets/boiler-context-*.glb', route => failModel
        ? route.fulfill({ status: 503, contentType: 'text/plain', body: 'Injected outage' }) : route.continue());
      const errors = []; page.on('pageerror', e => errors.push(e.message));
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-load-error]').waitFor();
      assert.match(await page.locator('[data-plant-load-error]').innerText(), /临时网址/);
      assert.equal(await page.locator('[data-plant-view]').count(), 2);
      failModel = false;
      await page.locator('[data-plant-retry]').click();
      await page.locator('[data-plant-loader][data-state="ready"]').waitFor();
      assert.deepEqual(errors, []);
      checks.push({ scenario: 'model 503 shows error; retry restores real WebGL scene', passed: true });
      await context.close();
    }
    {
      const { context, page } = await pageFor('ru', { width: 390, height: 844 });
      await page.route('**/assets/boiler-context-*.glb', route => route.abort('failed'));
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-load-error]').waitFor();
      const body = await page.locator('[data-plant-load-error]').innerText();
      assert.match(body, /Ресурсы 3D/);
      const fits = await page.locator('[data-plant-load-error]').evaluate(e => e.getBoundingClientRect().right <= innerWidth);
      assert.equal(fits, true);
      await page.locator('[data-plant-loader-fallback]').click();
      await page.locator('[data-plant-loader]').waitFor({ state: 'detached' });
      assert.equal(await page.locator('[data-plant-view="2d"]').getAttribute('aria-pressed'), 'true');
      checks.push({ scenario: 'Russian mobile error remains visible; 2D fallback works', passed: true });
      await context.close();
    }
    {
      const { context, page } = await pageFor('en');
      // The original scene uses matchMedia during mounting; an exception there must stay within its boundary.
      await page.addInitScript(() => {
        const original = window.matchMedia;
        window.matchMedia = function (query) {
          const result = original.call(window, query);
          if (query === '(max-width:700px), (pointer:coarse)') throw new Error('Injected scene mount error');
          return result;
        };
      });
      const errors = []; page.on('pageerror', e => errors.push(e.message));
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-load-error]').waitFor();
      assert.match(await page.locator('[data-plant-load-error]').innerText(), /could not initialize/);
      assert.equal(await page.locator('.op-trends canvas').count(), 2);
      assert.deepEqual(errors, []);
      checks.push({ scenario: 'scene mount exception stays contained; charts survive', passed: true });
      await context.close();
    }
    {
      const { context, page } = await pageFor();
      await page.clock.install();
      await page.route('**/assets/boiler-context-*.glb', async route => {
        await new Promise(resolve => page.once('close', resolve));
        await route.abort().catch(() => {});
      });
      await page.goto(base+'/legacy/');
      await page.locator('[data-plant-loader][data-state="model"]').waitFor();
      await page.clock.fastForward(61_000);
      await page.locator('[data-plant-load-error]').waitFor();
      assert.match(await page.locator('[data-plant-load-error] code').textContent(), /timed out/);
      checks.push({ scenario: 'stalled model stops waiting and offers recovery at 60 seconds', passed: true });
      await context.close();
    }
  } finally { await browser.close(); }
  const webglBrowser = await chromium.launch({ ...launchOptions(), args: ['--disable-webgl'] });
  try {
    const page = await webglBrowser.newPage();
    await page.addInitScript(() => localStorage.setItem('steamlab-language', 'zh'));
    await page.goto(base+'/legacy/');
    await page.locator('[data-plant-load-error]').waitFor();
    assert.match(await page.locator('[data-plant-load-error]').innerText(), /图形加速/);
    assert.equal(await page.locator('[data-plant-view]').count(), 2);
    checks.push({ scenario: 'WebGL failure has specific browser guidance and visible switches', passed: true });
  } finally { await webglBrowser.close(); }
  fs.writeFileSync(path.join(out, 'browser-checks.json'), JSON.stringify({ checks }, null, 2));
  console.log(JSON.stringify({ passed: checks.length, checks }, null, 2));
})().catch(error => {
  fs.writeFileSync(path.join(out, 'browser-failure.txt'), String(error));
  console.error(error); process.exitCode = 1;
});
