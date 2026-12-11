const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const out = path.resolve(__dirname, '../tmp/second-review-2026-10-04/root');
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const page = await browser.newPage({ viewport: { width: 1536, height: 960 } });
  const checks = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  await page.addInitScript(() => localStorage.setItem('steamlab-language', 'zh'));
  try {
    await page.goto('http://127.0.0.1:8000/legacy/', { waitUntil: 'networkidle' });
    await page.locator('.operator-workspace').waitFor();
    await page.locator('[data-control-setup]').click();
    await page.locator('#run-horizon').fill('60');
    await page.locator('#run-seed').fill('202');
    await page.screenshot({ path: path.join(out, '04-after-configuration.png') });
    let run;
    if (process.argv.includes('--reuse')) {
      const previous = JSON.parse(fs.readFileSync(path.join(out, 'actual-run.json')));
      const response = await page.request.get(`http://127.0.0.1:8000/api/experiments/${previous.experiment_id}/`);
      assert.equal(response.status(), 200);
      run = await response.json();
      await page.keyboard.press('Escape');
    } else {
      const resultPromise = page.waitForResponse(response => response.url().endsWith('/api/simulate/'), { timeout: 120000 });
      await page.locator('.settings-form .primary-button').click();
      const response = await resultPromise;
      assert.equal(response.status(), 200);
      run = await response.json();
      fs.writeFileSync(path.join(out, 'actual-run.json'), JSON.stringify(run, null, 2));
      await page.getByRole('status').filter({ hasText: '实验已完成' }).waitFor();
    }
    assert.equal(run.configuration.horizon, 60);
    assert.equal(run.configuration.seed, 202);
    assert.equal(run.timesteps.length, 60);
    checks.push({ name: 'non-default duration and seed reach actual backend and persist', experiment_id: run.experiment_id });

    await page.locator('[data-control-setup]').click();
    await page.locator('#run-horizon').fill('120');
    await page.locator('#run-seed').fill('42');
    await page.keyboard.press('Escape');
    await page.locator('.nav-item').nth(5).click();
    await page.locator('tbody tr').filter({ has: page.locator('strong', { hasText: '#' + run.experiment_id }) }).first().getByRole('button').click();
    await page.locator('[data-workspace="control"]').waitFor();
    await page.locator('[data-control-setup]').click();
    assert.equal(await page.locator('#run-horizon').inputValue(), '60');
    assert.equal(await page.locator('#run-seed').inputValue(), '202');
    checks.push({ name: 'opening saved experiment restores its duration and seed' });

    let submitted;
    await page.route('**/api/simulate/', async route => {
      submitted = route.request().postDataJSON();
      await route.fulfill({ json: run }); // UI request regression only; do not create a duplicate run.
    });
    const repeatResponse = page.waitForResponse(r => r.url().endsWith('/api/simulate/'));
    await page.locator('.settings-form .primary-button').click();
    await repeatResponse;
    assert.equal(submitted.horizon, 60);
    assert.equal(submitted.seed, 202);
    await page.unroute('**/api/simulate/');
    checks.push({ name: 'rerun request retains restored configuration', response_fixture: true });
    await page.waitForTimeout(250);

    await page.locator('[data-control-setup]').click();
    await page.locator('#run-horizon').fill('240');
    await page.locator('#controller-mode').selectOption('estimated_sequence');
    assert.equal(await page.locator('.settings-form .primary-button').isDisabled(), true);
    assert.match(await page.locator('.settings-validation').innerText(), /120/);
    await page.locator('#run-horizon').fill('60');
    await page.locator('#run-seed').fill('1.5');
    assert.equal(await page.locator('.settings-form .primary-button').isDisabled(), true);
    await page.locator('#run-seed').fill('202');
    assert.equal(await page.locator('.settings-form .primary-button').isDisabled(), false);
    await page.keyboard.press('Escape');
    checks.push({ name: 'advanced horizon and seed constraints validated before submission' });

    await page.locator('.nav-item').nth(3).click();
    await page.locator('.pareto-point').first().waitFor();
    const delayed = await (await page.request.get('http://127.0.0.1:8000/api/optimize/?demand=83')).json();
    let release;
    const gate = new Promise(resolve => { release = resolve; });
    await page.route('**/api/optimize/', async route => { await gate; await route.fulfill({ json: delayed }); });
    await page.locator('.dispatch-form input[type="number"]').fill('83');
    await page.locator('.dispatch-form .primary-button').click();
    await page.locator('.nav-item').nth(0).click();
    await page.locator('.nav-item').nth(3).click();
    await page.locator('.dispatch-form').waitFor();
    const optimizeResponse = page.waitForResponse(r => r.url().endsWith('/api/optimize/'));
    release();
    await optimizeResponse;
    await page.waitForTimeout(200);
    assert.equal(await page.locator('.dispatch-form input[type="number"]').inputValue(), '83');
    assert.equal(await page.locator('.dispatch-form .badge.amber').count(), 0);
    await page.unroute('**/api/optimize/');
    checks.push({ name: 'late optimization response restores acknowledged demand after navigation', response_fixture: true });

    for (const [language, tag] of [['中文', 'zh'], ['EN', 'en'], ['RU', 'ru']]) {
      await page.getByRole('button', { name: language, exact: true }).click();
      await page.setViewportSize({ width: 390, height: 844 });
      assert.equal(await page.locator('.mobile-nav-label:visible').count(), 6);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.locator('.nav-item').nth(0).click();
      await page.waitForTimeout(180);
      await page.screenshot({ path: path.join(out, `05-after-mobile-${tag}.png`) });
      await page.locator('[data-control-setup]').click();
      assert.ok(await page.evaluate(() => document.querySelector('.workbench-modal').getBoundingClientRect().right <= innerWidth));
      await page.screenshot({ path: path.join(out, `06-after-settings-${tag}.png`) });
      await page.keyboard.press('Escape');
      assert.equal(await page.locator('[data-control-setup]').evaluate(el => el === document.activeElement), true);
      checks.push({ name: 'touch labels, layout, settings and focus return', language });
    }
    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify({ status: 'passed', checks, errors, real_run: run.experiment_id }, null, 2));
    console.log(JSON.stringify({ status: 'passed', checks: checks.length, real_run: run.experiment_id, errors }));
  } catch (error) {
    fs.writeFileSync(path.join(out, 'failure.json'), JSON.stringify({ error: error.stack, checks, errors }, null, 2));
    await page.screenshot({ path: path.join(out, 'failure.png') });
    throw error;
  } finally { await browser.close(); }
})();
