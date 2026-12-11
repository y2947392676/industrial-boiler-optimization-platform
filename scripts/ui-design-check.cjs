// Read-only responsive checks. Never submit tasks or mutate the primary database.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium, launchOptions } = require('./browser-runtime.cjs');
const base = (process.env.STEAMLAB_UI_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const host = new URL(base);
assert(['127.0.0.1', 'localhost'].includes(host.hostname), 'Use a local preview.');
const out = path.resolve(process.env.STEAMLAB_UI_OUTPUT || path.join(__dirname, '../tmp/ui-pro-max-2026-10-04/visual-check'));
fs.mkdirSync(out, { recursive: true });
const pages = ['overview', 'data', 'forecast', 'optimize', 'control', 'experiments'];
const selectors = ['.operator-workspace', '[data-workspace="data"]', '[data-forecast-workspace]', '[data-workspace="optimize"]', '[data-workspace="control"]', '[data-workspace="experiments"]'];
const report = { base, scope: 'Read-only actual local application; no new simulation or account', checks: [], screenshots: [], errors: [], blockedWrites: [] };
function check(name, condition, detail) {
  report.checks.push({ name, passed: !!condition, ...(detail ? { detail } : {}) });
  if (!condition) console.error('FAIL:', name, JSON.stringify(detail || ''));
}

(async () => {
  const browser = await chromium.launch(launchOptions());
  try {
    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, reducedMotion: 'reduce', deviceScaleFactor: 1 });
    await context.addInitScript(() => localStorage.setItem('steamlab-language', 'zh'));
    const page = await context.newPage();
    page.on('pageerror', error => report.errors.push(error.message));
    await page.route('**/*', route => {
      const req = route.request();
      if (!['127.0.0.1', 'localhost'].includes(new URL(req.url()).hostname)) return route.abort();
      if (!['GET', 'HEAD', 'OPTIONS'].includes(req.method())) {
        report.blockedWrites.push({ url: req.url(), method: req.method() });
        return route.abort();
      }
      return route.continue();
    });
    await page.goto(base + '/legacy/#/workspace/overview', { waitUntil: 'networkidle' });
    await page.locator(selectors[0]).waitFor();
    for (const width of [1440, 1024, 768, 375]) {
      await page.setViewportSize({ width, height: width === 375 ? 844 : 1000 });
      for (const language of ['zh', 'en', 'ru']) {
        await page.locator('.language-switch button').nth(['ru', 'en', 'zh'].indexOf(language)).click();
        for (let index = 0; index < pages.length; index++) {
          await page.locator('.nav-item').nth(index).click();
          await page.locator(selectors[index]).waitFor();
          if (pages[index] === 'data') await page.locator('[data-loaded-interval]').waitFor();
          if (pages[index] === 'forecast') await page.locator('[data-forecast-mae]').waitFor();
          if (pages[index] === 'experiments') await page.locator('[data-workspace="experiments"] .panel[aria-busy="false"]').waitFor();
          await page.waitForTimeout(180);
          const state = await page.evaluate(() => {
            const rect = element => { const box = element.getBoundingClientRect(); return { x: box.x, y: box.y, width: box.width, height: box.height, right: box.right, bottom: box.bottom }; };
            return {
              width: innerWidth, scrollWidth: document.documentElement.scrollWidth,
              navigation: Array.from(document.querySelectorAll('.nav-item')).map(rect),
              heading: document.querySelector('h1')?.textContent,
              errors: document.querySelectorAll('.console-main > .error-banner').length,
              content: rect(document.querySelector('.workspace-content')),
            };
          });
          const label = `${pages[index]} / ${language} / ${width}`;
          check(label + ' no document overflow', state.scrollWidth <= width + 1, state);
          check(label + ' all destinations visible', state.navigation.length === 6 && state.navigation.every(box => box.width >= 42 && box.height >= 44 && box.x >= -1 && box.right <= width + 1), state.navigation);
          check(label + ' loaded without global error', state.errors === 0 && !!state.heading && state.content.width > 0);
          if ((width === 1440 && language === 'zh') || (width === 375 && language === 'ru')) {
            const name = `${pages[index]}-${language}-${width}.png`;
            await page.screenshot({ path: path.join(out, name), animations: 'disabled' });
            report.screenshots.push(name);
          }
        }
      }
    }
    await page.setViewportSize({ width: 375, height: 844 });
    await page.locator('.nav-item').first().click();
    await page.locator('.topbar-method').click();
    const dialog = page.getByRole('dialog');
    await dialog.waitFor();
    const focusedInDialog = await page.evaluate(() => !!document.querySelector('[role=dialog]')?.contains(document.activeElement));
    check('mobile method dialog receives focus', focusedInDialog);
    await page.keyboard.press('Escape');
    check('dialog restores launcher focus', await page.locator('.topbar-method').evaluate(el => el === document.activeElement));
    // Landscape and increased text size exercise layout, rather than screenshots alone.
    for (const viewport of [{ width: 844, height: 390 }, { width: 375, height: 844 }]) {
      await page.setViewportSize(viewport);
      await page.addStyleTag({ content: '.app-shell { font-size: 18px; } .app-shell p,.app-shell label { font-size: 18px !important; }' });
      await page.waitForTimeout(150);
      check(`larger text / ${viewport.width} no document overflow`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
      await page.locator('.nav-item').last().focus();
      check(`landscape or phone / ${viewport.width} last navigation reachable`, await page.locator('.nav-item').last().evaluate(el => {
        const box = el.getBoundingClientRect();
        return box.y >= 0 && box.bottom <= innerHeight;
      }));
    }
    check('no browser runtime errors', report.errors.length === 0, report.errors);
    check('no attempted writes', report.blockedWrites.length === 0, report.blockedWrites);
  } finally {
    await browser.close();
    report.passed = report.checks.every(item => item.passed) && report.errors.length === 0;
    fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2));
  }
  console.log(JSON.stringify({ passed: report.passed, checks: report.checks.length, failed: report.checks.filter(item => !item.passed).map(item => item.name), report: path.join(out, 'verification.json') }));
  if (!report.passed) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
