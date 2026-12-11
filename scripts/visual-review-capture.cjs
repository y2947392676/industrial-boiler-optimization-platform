/* Read-only visual review of this platform. No personal browser profile is used. */
'use strict';

const { chromium, launchOptions } = require('./browser-runtime.cjs');

const ORIGIN = 'http://127.0.0.1:8000';
const PAGES = Object.freeze(['overview', 'screen', 'data', 'forecast', 'optimize', 'control', 'experiments', 'events', 'tasks', 'settings']);
const VIEWPORTS = Object.freeze({
  desktop: Object.freeze({ width: 1440, height: 1000 }),
  wall: Object.freeze({ width: 1920, height: 1080 }),
  mobile: Object.freeze({ width: 390, height: 844 }),
});
const LANGUAGES = Object.freeze({ zh: 'zh-CN', en: 'en-GB', ru: 'ru-RU' });
const ROOTS = Object.freeze({
  overview: '.operator-workspace', screen: '[data-industrial-screen]', data: '[data-workspace="data"]',
  forecast: '[data-forecast-workspace]', optimize: '[data-workspace="optimize"]',
  control: '[data-workspace="control"]', experiments: '[data-workspace="experiments"]',
  events: '[data-workspace="events"]', tasks: '.service-page', settings: '[data-settings-workspace]',
});

function fail(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

function validateOptions(input = {}) {
  if (input === null || Array.isArray(input) || typeof input !== 'object') throw fail('invalid_options', 'Options must be a JSON object.');
  const keys = ['page', 'viewport', 'language', 'preset', 'section'];
  if (Object.keys(input).some(key => !keys.includes(key))) throw fail('invalid_options', 'Only page, viewport, language, preset and section are accepted.');
  const options = { page: 'overview', viewport: 'desktop', language: 'zh', preset: 'default', section: 0, ...input };
  if (!PAGES.includes(options.page)) throw fail('invalid_page', 'Choose an enumerated platform page.');
  if (typeof options.viewport !== 'string' || !Object.hasOwn(VIEWPORTS, options.viewport)) throw fail('invalid_viewport', 'Viewport must be desktop, wall or mobile.');
  if (typeof options.language !== 'string' || !Object.hasOwn(LANGUAGES, options.language)) throw fail('invalid_language', 'Language must be zh, en or ru.');
  if (!['default', 'plant3d'].includes(options.preset)) throw fail('invalid_preset', 'Preset must be default or plant3d.');
  if (options.preset === 'plant3d' && options.page !== 'overview') throw fail('invalid_preset', 'The plant3d preset is available only on overview.');
  if (!Number.isInteger(options.section) || options.section < 0 || options.section > 4) throw fail('invalid_section', 'Section must be an integer from 0 through 4.');
  return options;
}

/** Exported for a bounded policy check; URLs cannot be supplied to capturePage. */
function readOnlyRequestAllowed(url, method) {
  if (!['GET', 'HEAD'].includes(method)) return false;
  try { return new URL(url).origin === ORIGIN; } catch { return false; }
}

async function visibleViewportText(page) {
  return page.evaluate(() => {
    const output = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let node, length = 0, previousParent = null;
    while ((node = walker.nextNode()) && length < 12000) {
      const parent = node.parentElement;
      if (!parent || parent.closest('script,style,noscript,[hidden],[aria-hidden="true"]')) continue;
      // Browser Range rectangles can exist for closed <details> descendants.
      // Only its summary is visually exposed; do not send collapsed reports.
      let ancestor = parent, collapsed = false;
      while (ancestor) {
        if (ancestor.tagName === 'DETAILS' && !ancestor.open) {
          const summary = Array.from(ancestor.children).find(child => child.tagName === 'SUMMARY');
          if (!summary || !summary.contains(parent)) { collapsed = true; break; }
        }
        ancestor = ancestor.parentElement;
      }
      if (collapsed) continue;
      const text = node.textContent.replace(/\s+/g, ' ').trim();
      if (!text) continue;
      const style = getComputedStyle(parent);
      if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
      const range = document.createRange(); range.selectNodeContents(node);
      const visible = Array.from(range.getClientRects()).some(rect => rect.width > 0 && rect.height > 0 && rect.right > 0 && rect.bottom > 0 && rect.left < innerWidth && rect.top < innerHeight);
      if (!visible) continue;
      const separator = previousParent === parent ? ' ' : '\n';
      output.push(separator + text); length += text.length + separator.length; previousParent = parent;
    }
    return output.join('').trim().slice(0, 12000);
  });
}

async function capturePage(input = {}) {
  const options = validateOptions(input), started = Date.now();
  const blocked = { external: 0, writes: 0, websockets: 0 };
  const readiness = { page: false, chart: 'not_applicable', plant3d: 'not_requested' };
  let browser, timer, deadlineExpired = false;
  // Work gets 40 seconds, leaving five seconds for owned-browser cleanup.
  const deadline = new Promise((_, reject) => {
    timer = setTimeout(() => { deadlineExpired = true; reject(fail('capture_timeout', 'The page did not finish within the bounded capture time.')); }, 40000);
  });
  try {
    return await Promise.race([deadline, (async () => {
      browser = await chromium.launch({ ...launchOptions(), timeout: 8000 });
      const viewport = VIEWPORTS[options.viewport];
      const context = await browser.newContext({ viewport, locale: LANGUAGES[options.language], deviceScaleFactor: 1, reducedMotion: 'reduce', serviceWorkers: 'block', acceptDownloads: false });
      await context.addInitScript(language => { localStorage.setItem('steamlab-language', language); }, options.language);
      await context.route('**/*', route => {
        const request = route.request();
        if (readOnlyRequestAllowed(request.url(), request.method())) return route.continue();
        if (!['GET', 'HEAD'].includes(request.method())) blocked.writes += 1;
        else blocked.external += 1;
        return route.abort('blockedbyclient');
      });
      await context.routeWebSocket('**/*', socket => { blocked.websockets += 1; socket.close(); });
      const page = await context.newPage();
      page.setDefaultTimeout(15000);
      page.setDefaultNavigationTimeout(15000);
      let consoleErrors = 0, pageErrors = 0;
      page.on('console', entry => { if (entry.type() === 'error') consoleErrors += 1; });
      page.on('pageerror', () => { pageErrors += 1; });
      const response = await page.goto(ORIGIN + '/legacy/#/workspace/' + options.page, { waitUntil: 'domcontentloaded' });
      if (!response || !response.ok()) throw fail('platform_unavailable', 'The local platform is not available on 127.0.0.1:8000.');
      await page.locator(ROOTS[options.page]).waitFor({ state: 'visible' });
      readiness.page = true;
      if (options.page === 'screen') {
        await page.locator('.screen-metrics[aria-busy="false"]').waitFor();
        await page.waitForFunction(() => !!document.querySelector('.screen-chart canvas') || !!document.querySelector('.screen-chart-empty'));
        readiness.chart = await page.locator('.screen-chart canvas').count() ? 'rendered' : 'no_plottable_data';
      } else if (options.page === 'forecast') {
        await page.locator('[data-auto-forecast]').waitFor();
        // Wait for the selected task to finish fetching, or the explicit empty/error state.
        await page.waitForFunction(() => {
          const detail = document.querySelector('.auto-task-detail');
          return detail ? detail.getAttribute('aria-busy') === 'false' : !!document.querySelector('.auto-forecast .auto-empty, .auto-forecast .auto-error');
        });
        readiness.chart = await page.locator('.auto-future-chart canvas, .auto-future-chart svg').count() ? 'rendered' : 'not_available';
      }
      if (options.preset === 'plant3d') {
        await page.locator('[data-plant-view="3d"]').click();
      }
      // The actual overview currently defaults to 3D. Wait for that view even
      // when no preset was requested, so a slow model is not reviewed as a UI.
      if (options.page === 'overview' && await page.locator('[data-plant-view="3d"][aria-pressed="true"]').count()) {
        await page.locator('[data-plant-scene][data-ready="true"]').waitFor({ timeout: 22000 });
        await page.locator('canvas.plant-webgl-canvas').waitFor({ state: 'visible' });
        readiness.plant3d = 'rendered';
      }
      await page.evaluate(async () => {
        await Promise.race([document.fonts.ready, new Promise(resolve => setTimeout(resolve, 2000))]);
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      });
      await page.waitForTimeout(250);
      const scrolling = await page.evaluate(section => {
        const height = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
        const requested = Math.floor(section * innerHeight * .85);
        const target = Math.max(0, Math.min(requested, height - innerHeight));
        window.scrollTo({ top: target, left: 0, behavior: 'instant' });
        return { scrollHeight: height, requestedScrollY: requested, scrollY: target, sectionClamped: requested !== target };
      }, options.section);
      await page.waitForTimeout(150);
      const text = await visibleViewportText(page);
      const screenshot = await page.screenshot({ type: 'png', fullPage: false, animations: 'disabled', timeout: 6000 });
      return {
        mimeType: 'image/png', image: screenshot.toString('base64'), text,
        metadata: {
          page: options.page, preset: options.preset, language: options.language,
          viewport: options.viewport, width: viewport.width, height: viewport.height, section: options.section,
          capturedAt: new Date().toISOString(), elapsedMs: Date.now() - started,
          scope: 'Anonymous read-only view of public historical data and simulation. No authenticated live sources, account settings or equipment controls are accessed.',
          snapshot: true, readiness, ...scrolling, blockedRequests: blocked,
          consoleErrorCount: consoleErrors, pageErrorCount: pageErrors,
          limitation: 'A fresh snapshot is produced for each request. Arbitrary browser interaction, administrator views and individual-boiler disassembly are not exposed.',
        },
      };
    })()]);
  } catch (error) {
    if (deadlineExpired) throw fail('capture_timeout', 'The page did not finish within the bounded capture time.');
    if (error && error.code) throw error;
    if (error && error.name === 'TimeoutError') throw fail('page_not_ready', 'The selected page or 3D model did not reach its ready state.');
    throw fail('capture_failed', 'The local page could not be captured. Check that the platform and project browser dependencies are available.');
  } finally {
    clearTimeout(timer);
    if (browser) {
      let closeTimer;
      await Promise.race([browser.close().catch(() => {}), new Promise(resolve => { closeTimer = setTimeout(resolve, 4500); })]);
      clearTimeout(closeTimer);
    }
  }
}

async function cli() {
  let content = '';
  for await (const chunk of process.stdin) {
    content += chunk.toString('utf8');
    if (Buffer.byteLength(content, 'utf8') > 8192) throw fail('invalid_options', 'The options payload is too large.');
  }
  let input;
  try { input = JSON.parse(content || '{}'); } catch { throw fail('invalid_json', 'Provide one JSON object on standard input.'); }
  process.stdout.write(JSON.stringify(await capturePage(input)) + '\n');
}

module.exports = { validateOptions, capturePage, visibleViewportText, PAGES, VIEWPORTS, readOnlyRequestAllowed };
if (require.main === module) cli().catch(error => {
  process.stdout.write(JSON.stringify({ error: { code: error.code || 'capture_failed', message: error.code ? error.message : 'The local page could not be captured.' } }) + '\n');
  process.exitCode = 1;
});
