/*
 * Read-only desktop layout regression check; does not run/save simulations.
 * Run: node scripts/viewport-check.cjs
 * Optional: STEAMLAB_URL, STEAMLAB_CHROME, STEAMLAB_PLAYWRIGHT,
 * STEAMLAB_SCREENSHOTS=fail|all|none (default fail), STEAMLAB_VIEWPORT=1280x720.
 * The default matrix is 5 viewport sizes x 3 languages x 6 application pages.
 * Data sources, forecast tabs, and next table pages are additional checkpoints.
 * A labelled 24-row browser-only fixture tests experiment pagination when the
 * real list is shorter. No fixture is written to the server or its database.
 * Results: tmp/ui/viewport-check/results.json. Exit 1 means a check failed.
 */
const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require(process.env.STEAMLAB_PLAYWRIGHT ||
  'C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'tmp', 'ui', 'viewport-check');
const URL = process.env.STEAMLAB_URL || 'http://127.0.0.1:8000';
const ALL_VIEWPORTS = [{ width: 2557, height: 1345 }, { width: 1920, height: 1080 }, { width: 1536, height: 864 },
  { width: 1366, height: 768 }, { width: 1280, height: 720 }];
const VIEWPORTS = process.env.STEAMLAB_VIEWPORT ? ALL_VIEWPORTS.filter(viewport =>
  `${viewport.width}x${viewport.height}` === process.env.STEAMLAB_VIEWPORT) : ALL_VIEWPORTS;
if (!VIEWPORTS.length) throw new Error('STEAMLAB_VIEWPORT must match a configured viewport.');
const LANGUAGES = [{ id: 'ru', button: 'RU' }, { id: 'en', button: 'EN' }, { id: 'zh', button: '中文' }];
const PAGES = ['overview', 'data', 'forecast', 'optimize', 'control', 'experiments'];
const PAGINATION = '.pagination, .table-pagination, [data-testid="pagination"], [aria-label*="pagination" i]';
const SCREENSHOTS = process.env.STEAMLAB_SCREENSHOTS || 'fail';

async function settle(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
    window.scrollTo(0, 0);
  });
}

// DOM clicks avoid Playwright's automatic scrollIntoView masking offscreen controls.
async function click(locator) { await locator.evaluate(element => element.click()); }

async function ready(page, name) {
  await page.waitForFunction(() => !document.querySelector('.loading-stage, .inline-loading'), null, { timeout: 30000 });
  if (name === 'overview') await page.locator('.boiler-scene, .boiler-scene-3d').waitFor();
  if (name === 'data') await page.locator('.data-table tbody tr').first().waitFor();
  if (name === 'forecast') await page.locator('.trend-wrap svg').first().waitFor();
  if (name === 'optimize') await page.locator('.pareto-point').first().waitFor();
  if (name === 'control') await page.locator('.control-grid').waitFor();
  await settle(page);
}

async function inspect(page, expectedRows) {
  return page.evaluate(({ expectedRows, paginationSelector }) => {
    const EPS = 2;
    const violations = [];
    const round = value => Math.round(value * 100) / 100;
    const describe = element => ({
      tag: element.tagName.toLowerCase(),
      selector: element.id ? `#${element.id}` : element.tagName.toLowerCase() +
        (typeof element.className === 'string' ? '.' + element.className.trim().split(/\s+/).filter(Boolean).join('.') : ''),
      text: (element.getAttribute('aria-label') || element.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 130),
    });
    const bounds = element => {
      const rect = element.getBoundingClientRect();
      return { x: round(rect.x), y: round(rect.y), width: round(rect.width), height: round(rect.height),
        right: round(rect.right), bottom: round(rect.bottom) };
    };
    const displayed = element => {
      if (!element.getClientRects().length) return false;
      const style = getComputedStyle(element);
      return style.visibility !== 'hidden' && style.visibility !== 'collapse' && style.display !== 'none';
    };
    const outside = rect => rect.x < -EPS || rect.y < -EPS || rect.right > innerWidth + EPS || rect.bottom > innerHeight + EPS;
    const documentSize = {
      width: Math.max(document.documentElement.scrollWidth, document.body.scrollWidth),
      height: Math.max(document.documentElement.scrollHeight, document.body.scrollHeight),
      viewportWidth: innerWidth, viewportHeight: innerHeight,
    };
    if (documentSize.width > innerWidth + EPS) violations.push({ type: 'document-horizontal-overflow', ...documentSize });
    if (documentSize.height > innerHeight + EPS) violations.push({ type: 'document-vertical-overflow', ...documentSize });

    const critical = [...new Set(document.querySelectorAll([
      '.sidebar', '.topbar', '.page-intro', '.app-footer', '.panel', '.op-panel', '.op-kpi', '.kpi-card', '.source-card',
      '.scenario-toolbar', '.page-toolbar', '.data-toolbar', '.optimization-toolbar', '.model-selection',
      '.footnote', paginationSelector, 'button', 'a[href]', 'input', 'select', '[role="button"]',
    ].join(',')))];
    let checkedElements = 0;
    for (const element of critical) {
      if (!displayed(element)) continue;
      const rect = bounds(element);
      if (!rect.width || !rect.height) continue;
      checkedElements++;
      if (outside(rect)) violations.push({ type: 'element-outside-viewport', ...describe(element), bounds: rect });
      // A clipped ancestor can hide content while document scrollHeight still passes.
      for (let ancestor = element.parentElement; ancestor && ancestor !== document.body; ancestor = ancestor.parentElement) {
        const style = getComputedStyle(ancestor);
        const clipX = /^(hidden|clip|auto|scroll)$/.test(style.overflowX);
        const clipY = /^(hidden|clip|auto|scroll)$/.test(style.overflowY);
        if (!clipX && !clipY) continue;
        const parent = bounds(ancestor);
        if ((clipX && (rect.x < parent.x - EPS || rect.right > parent.right + EPS)) ||
            (clipY && (rect.y < parent.y - EPS || rect.bottom > parent.bottom + EPS))) {
          violations.push({ type: 'element-clipped-by-ancestor', ...describe(element), bounds: rect,
            ancestor: describe(ancestor), ancestorBounds: parent });
          break;
        }
      }
    }

    const nestedOverflow = [];
    for (const element of document.querySelectorAll('main *, .sidebar *')) {
      if (!(element instanceof HTMLElement) || !displayed(element) ||
          /^(INPUT|SELECT|OPTION|TEXTAREA)$/.test(element.tagName)) continue;
      const style = getComputedStyle(element);
      // One-pixel clipped instructions are intentionally available to screen readers.
      if (style.clipPath === 'inset(50%)' && element.clientWidth <= 1 && element.clientHeight <= 1) continue;
      const dx = element.scrollWidth - element.clientWidth;
      const dy = element.scrollHeight - element.clientHeight;
      const x = dx > EPS && /^(hidden|clip|auto|scroll)$/.test(style.overflowX);
      const y = dy > EPS && /^(hidden|clip|auto|scroll)$/.test(style.overflowY);
      if (x || y) nestedOverflow.push({ type: 'nested-content-overflow', ...describe(element),
        axis: [x && 'x', y && 'y'].filter(Boolean), overflowX: style.overflowX, overflowY: style.overflowY,
        excessX: round(Math.max(0, dx)), excessY: round(Math.max(0, dy)), bounds: bounds(element) });
    }
    violations.push(...nestedOverflow);

    const tables = [];
    for (const table of document.querySelectorAll('main table')) {
      const rows = [...table.querySelectorAll('tbody tr')];
      const hiddenRows = rows.filter(row => !displayed(row));
      if (hiddenRows.length) violations.push({ type: 'table-rows-hidden-with-css', ...describe(table), count: hiddenRows.length });
      let clippedCells = 0;
      for (const cell of table.querySelectorAll('th, td')) {
        if (displayed(cell) && outside(bounds(cell))) clippedCells++;
      }
      if (clippedCells) violations.push({ type: 'table-cells-outside-viewport', ...describe(table), count: clippedCells });
      const pagination = [...document.querySelectorAll(paginationSelector)].filter(displayed);
      const sourceCount = table.classList.contains('data-table') ? expectedRows.data : expectedRows.experiments;
      // Control comparison tables have no associated API row count.
      const isDatasetTable = table.classList.contains('data-table') || expectedRows.page === 'experiments';
      if (isDatasetTable && sourceCount > 0 && rows.length === 0) {
        violations.push({ type: 'empty-paginated-table-with-available-data', ...describe(table), availableRows: sourceCount });
      }
      if (isDatasetTable && Number.isFinite(sourceCount) && rows.length < sourceCount && !pagination.length) {
        violations.push({ type: 'table-truncated-without-pagination', ...describe(table),
          renderedRows: rows.length, availableRows: sourceCount });
      }
      tables.push({ ...describe(table), renderedRows: rows.length, availableRows: isDatasetTable ? sourceCount : null,
        paginationVisible: Boolean(pagination.length) });
    }
    const textSizes = [...document.querySelectorAll('main h1, main h2, main p, main button, main th, main td, .footnote')]
      .filter(displayed).map(element => parseFloat(getComputedStyle(element).fontSize)).filter(Number.isFinite);
    return { document: documentSize, checkedElements, tables, violations,
      typography: { minimumCssFontPx: textSizes.length ? Math.min(...textSizes) : null,
        elementsBelow10Px: textSizes.filter(size => size < 10).length } };
  }, { expectedRows, paginationSelector: PAGINATION });
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const report = { startedAt: new Date().toISOString(), url: URL, expectedCases: VIEWPORTS.length * LANGUAGES.length * PAGES.length,
    viewports: VIEWPORTS, partialMatrix: VIEWPORTS.length !== ALL_VIEWPORTS.length,
    tolerancePx: 2, policy: 'No document or nested content scrolling; cards/actions visible; tables paginate rather than clip.',
    experimentFixture: { rows: 24, scope: 'Browser response interception only; never saved or replayed; enabled if real list contains 1–23 rows.' },
    cases: [], browserErrors: [], externalRequests: [] };
  const browser = await chromium.launch({ executablePath: process.env.STEAMLAB_CHROME ||
    'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  try {
    for (const viewport of VIEWPORTS) {
      const context = await browser.newContext({ viewport, deviceScaleFactor: 1, reducedMotion: 'reduce' });
      const page = await context.newPage();
      page.setDefaultTimeout(15000);
      const historyRows = {};
      let experimentRows;
      let experimentPayload;
      const pendingResponses = new Set();
      await page.route('**/*', route => {
        const requested = new global.URL(route.request().url());
        if (['127.0.0.1', 'localhost'].includes(requested.hostname)) return route.continue();
        report.externalRequests.push(requested.href);
        return route.abort();
      });
      page.on('pageerror', error => report.browserErrors.push({ viewport, message: error.message }));
      page.on('console', message => {
        if (message.type() === 'error') report.browserErrors.push({ viewport, message: message.text() });
      });
      page.on('response', response => {
        const responseUrl = new global.URL(response.url());
        if (!/^\/api\/(history|experiments)\/$/.test(responseUrl.pathname) || !response.ok()) return;
        const promise = response.json().then(data => {
          if (responseUrl.pathname.includes('history')) historyRows[responseUrl.searchParams.get('source')] = data.rows?.length;
          else { experimentRows = data.experiments?.length; experimentPayload = data; }
        }).catch(() => {}).finally(() => pendingResponses.delete(promise));
        pendingResponses.add(promise);
      });
      try {
        await page.goto(URL+'/legacy/', { waitUntil: 'networkidle' });
        await ready(page, 'overview');
        if (await page.locator('.live-pill:not(.paused)').count()) await click(page.locator('.play-toggle'));
        for (const language of LANGUAGES) {
          await click(page.getByRole('button', { name: language.button, exact: true }));
          for (const [index, name] of PAGES.entries()) {
            const result = { viewport, language: language.id, page: name, checkpoints: [], fixtureCheckpoints: [] };
            report.cases.push(result);
            let selectedData = 'boiler';
            const checkpoint = async label => {
              await settle(page);
              await Promise.all([...pendingResponses]);
              const audit = await inspect(page, { page: name, data: historyRows[selectedData], experiments: experimentRows });
              if (await page.locator('.error-banner').count()) audit.violations.push({ type: 'application-error-banner' });
              const isFixture = label.startsWith('layout-fixture');
              const item = { label, dataMode: isFixture ? 'layout-fixture' : 'live-api', ...audit };
              (isFixture ? result.fixtureCheckpoints : result.checkpoints).push(item);
              if (SCREENSHOTS === 'all' || (SCREENSHOTS === 'fail' && item.violations.length)) {
                const filename = `${viewport.width}x${viewport.height}-${language.id}-${name}-${label}.png`;
                await page.screenshot({ path: path.join(OUT, filename), fullPage: false, animations: 'disabled' });
                item.screenshot = filename;
              }
              return item;
            };
            const checkPagination = async label => {
              const pager = page.locator(PAGINATION).filter({ visible: true }).first();
              if (!await pager.count()) return;
              const buttons = pager.locator('button');
              if (!await buttons.count()) return;
              const next = buttons.last();
              if (!await next.isEnabled()) return;
              const before = await page.locator('main table tbody').allTextContents();
              await click(next);
              await settle(page);
              const after = await page.locator('main table tbody').allTextContents();
              const checked = await checkpoint(`${label}-next-page`);
              if (JSON.stringify(before) === JSON.stringify(after)) checked.violations.push({ type: 'pagination-did-not-change-rows' });
            };
            try {
              const navigationResponse = name === 'experiments' ? page.waitForResponse(value =>
                new global.URL(value.url()).pathname === '/api/experiments/') : null;
              await click(page.locator('.nav-item').nth(index));
              if (navigationResponse) await (await navigationResponse).finished();
              await ready(page, name);
              if (name === 'data') {
                for (const [sourceIndex, source] of ['boiler', 'steamgen', 'demand'].entries()) {
                  selectedData = source;
                  await click(page.locator('.source-card').nth(sourceIndex));
                  await ready(page, name);
                  await checkpoint(source);
                  await checkPagination(source);
                }
              } else if (name === 'forecast') {
                for (const [tab, label] of ['steamgen', 'demand'].entries()) {
                  await click(page.locator('.page-toolbar .segmented button').nth(tab));
                  await checkpoint(label);
                }
              } else {
                await checkpoint('default');
                if (name === 'experiments') {
                  await checkPagination('experiments');
                  const realList = experimentPayload?.experiments || [];
                  if (realList.length > 0 && realList.length < 24) {
                    const fixture = { ...experimentPayload, experiments: Array.from({ length: 24 }, (_, i) =>
                      ({ ...realList[i % realList.length], id: `L${String(i + 1).padStart(7, '0')}` })) };
                    const fixtureHandler = route => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(fixture) });
                    const refresh = async () => {
                      const response = page.waitForResponse(value => new global.URL(value.url()).pathname === '/api/experiments/');
                      await click(page.locator('.page-toolbar .quiet-button').first());
                      await (await response).finished();
                      await settle(page);
                    };
                    const firstPage = async () => {
                      const previous = page.locator(PAGINATION).filter({ visible: true }).first().locator('button').first();
                      for (let i = 0; i < 24 && await previous.count() && await previous.isEnabled(); i++) {
                        await click(previous);
                        await settle(page);
                      }
                    };
                    await page.route('**/api/experiments/', fixtureHandler);
                    try {
                      await refresh();
                      await firstPage();
                      await checkpoint('layout-fixture-24-first-page');
                      await checkPagination('layout-fixture-24');
                      const next = page.locator(PAGINATION).filter({ visible: true }).first().locator('button').last();
                      for (let i = 0; i < 24 && await next.count() && await next.isEnabled(); i++) {
                        await click(next);
                        await settle(page);
                      }
                      await checkpoint('layout-fixture-24-last-page');
                    } finally {
                      await firstPage();
                      await page.unroute('**/api/experiments/', fixtureHandler);
                      await refresh();
                    }
                  }
                }
              }
            } catch (error) {
              result.checkpoints.push({ label: 'navigation-or-readiness', violations: [{ type: 'test-error', message: error.message }] });
            }
            const allCheckpoints = [...result.checkpoints, ...result.fixtureCheckpoints];
            result.passed = result.checkpoints.length > 0 && allCheckpoints.every(item => !item.violations.length);
            const count = allCheckpoints.reduce((sum, item) => sum + item.violations.length, 0);
            console.log(`${result.passed ? 'PASS' : 'FAIL'} ${viewport.width}x${viewport.height} ${language.id} ${name}: ${count} issue(s)`);
          }
        }
      } catch (error) {
        report.browserErrors.push({ viewport, message: `Viewport setup failed: ${error.message}` });
      } finally { await context.close(); }
    }
  } finally {
    await browser.close();
    report.finishedAt = new Date().toISOString();
    report.completedCases = report.cases.length;
    report.passedCases = report.cases.filter(item => item.passed).length;
    report.failedCases = report.completedCases - report.passedCases;
    const fixtureChecks = report.cases.flatMap(item => item.fixtureCheckpoints);
    report.layoutFixtureSummary = { checkpoints: fixtureChecks.length, failedCheckpoints: fixtureChecks.filter(item => item.violations.length).length };
    report.passed = report.completedCases === report.expectedCases && report.failedCases === 0 &&
      report.browserErrors.length === 0 && report.externalRequests.length === 0;
    fs.writeFileSync(path.join(OUT, 'results.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify({ passed: report.passed, cases: report.completedCases, passedCases: report.passedCases,
      failedCases: report.failedCases, browserErrors: report.browserErrors.length, report: path.join(OUT, 'results.json') }));
    if (!report.passed) process.exitCode = 1;
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
