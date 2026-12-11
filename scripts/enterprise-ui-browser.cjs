// End-to-end checks against a real isolated service. No successful API response is stubbed.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {chromium, launchOptions, isolatedConfig} = require('./browser-runtime.cjs');

const {base, out} = isolatedConfig();
const adminSettingsCaptureOnly = process.argv.includes('--admin-settings-capture-only');
const ADMIN = {username: 'isolated-admin', password: 'Isolated-QA-2026!Only'};
const VIEWER = {username: `enterprise-viewer-${Date.now()}`, password: 'Birch!79-Lantern-Copper'};
const report = {
  status: 'running', base,
  scope: 'Real settings, permissions, preferences, recorded simulation events and responsive navigation on an isolated local service. No main-database writes or factory-validation claims.',
  checks: [], captures: [], errors: [], writes: [],
};
const SETTINGS = {
  workspace: '[data-settings-workspace]', tab: key => `[data-settings-section="${key}"]`,
  name: '#settings-site-name', description: '#settings-site-description', interval: '#settings-refresh',
  save: '.settings-form .settings-primary', conflict: '.settings-warning',
  density: value => `input[name="settings-density"][value="${value}"]`,
};
const check = (name, value = true, details) => {
  assert.ok(value, `${name}${details === undefined ? '' : ': ' + JSON.stringify(details)}`);
  report.checks.push({name, passed: true, ...(details === undefined ? {} : {details})});
  console.log('PASS ' + name);
};

async function api(page, route, data) {
  return page.evaluate(async ({route, data}) => {
    const response = await fetch('/api/' + route, {
      method: data === undefined ? 'GET' : 'POST', credentials: 'same-origin',
      headers: {'Content-Type': 'application/json', 'X-CSRFToken': decodeURIComponent(document.cookie.split(';').map(value => value.trim()).find(value => value.startsWith('csrftoken='))?.slice(10) || '')},
      ...(data === undefined ? {} : {body: JSON.stringify(data)}),
    });
    return {status: response.status, body: await response.json()};
  }, {route, data});
}

async function postClick(page, locator, route) {
  const response = page.waitForResponse(value => value.url() === base + '/api/' + route && value.request().method() === 'POST');
  await locator.click();
  const value = await response;
  return {status: value.status(), body: await value.json()};
}

async function settle(page) {
  await page.evaluate(async () => {
    await document.fonts.ready;
    await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  });
}

async function capture(page, name) {
  await settle(page);
  const filename = name + '.png';
  await page.screenshot({path: path.join(out, filename), fullPage: false});
  report.captures.push(filename);
}

async function noOverflow(page, name) {
  await settle(page);
  const measurements = await page.evaluate(() => ({
    width: innerWidth, documentWidth: document.documentElement.scrollWidth,
    offenders: Array.from(document.querySelectorAll('main *,header *')).filter(element => {
      const box = element.getBoundingClientRect();
      return element.getClientRects().length && box.width > 0 && box.right > innerWidth + 1 && getComputedStyle(element).position !== 'fixed';
    }).slice(0, 8).map(element => ({tag: element.tagName, class: String(element.className).slice(0, 100)})),
  }));
  check(name, measurements.documentWidth <= measurements.width + 1, measurements);
}

async function go(page, destination) {
  await page.goto(base + '/legacy/#/workspace/' + destination, {waitUntil: 'domcontentloaded'});
  await page.locator('.enterprise-shell').waitFor();
  await page.waitForFunction(value => document.querySelector(`[data-nav="${value}"]`)?.getAttribute('aria-current') === 'page', entryFor(destination));
  if(destination==='events'&&await page.locator('.simulation-event-history').count()&&!await page.locator('.simulation-event-history').evaluate(el=>el.open))await page.locator('.simulation-event-history>summary').click();
}

function entryFor(destination){return {forecast:'data',optimize:'control',tasks:'experiments'}[destination]||destination}
async function navigate(page, destination) {
  const link = page.locator(`[data-nav="${entryFor(destination)}"]`);
  if (await page.locator('.mobile-menu-toggle').isVisible() && !await page.locator('.app-navigation.is-open').count()) await page.locator('.mobile-menu-toggle').click();
  await link.click();
  if(['data','forecast','optimize','control','experiments','tasks'].includes(destination))await page.locator(`[data-entry-tab="${destination}"]`).click();
  await page.waitForFunction(value => location.hash === '#/workspace/' + value, destination);
}

async function signIn(page, account) {
  await page.goto(base + '/legacy/#/login', {waitUntil: 'domcontentloaded'});
  // API-created fixtures change the server session outside Vue. A hash-only
  // navigation does not reload that session or the first-installation flag.
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('[name="username"]').fill(account.username);
  await page.locator('[name="password"]').fill(account.password);
  const response = await postClick(page, page.locator('[data-auth-submit]'), 'ops/login/');
  assert.equal(response.status, 200, 'Fixture account signs in through the real form');
  await page.locator('.enterprise-shell').waitFor();
}

async function ensureAdministrator(page) {
  const session = await api(page, 'ops/session/');
  assert.equal(session.status, 200);
  if (session.body.setup_required) {
    const created = await api(page, 'ops/setup/', ADMIN);
    assert.equal(created.status, 201, 'Fresh isolated database explicitly creates the test administrator');
    await api(page, 'ops/logout/', {});
  }
  await signIn(page, ADMIN);
}

async function drawerChecks(page) {
  await page.setViewportSize({width: 1440, height: 1000});
  await navigate(page, 'overview');
  await page.locator('.operator-workspace').waitFor();
  const collapsed = await page.locator('.enterprise-shell').evaluate(element => element.classList.contains('rail-collapsed'));
  if (collapsed) await page.locator('.collapse-navigation').click();
  const expandedWidth = await page.locator('.app-navigation').evaluate(element => element.getBoundingClientRect().width);
  await page.locator('.collapse-navigation').click();
  check('Desktop navigation collapses through its actual control', await page.locator('.enterprise-shell').evaluate(element => element.classList.contains('rail-collapsed')));
  await settle(page);
  check('Collapsed navigation uses less horizontal space', await page.locator('.app-navigation').evaluate(element => element.getBoundingClientRect().width) < expandedWidth);
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('.operator-workspace').waitFor();
  check('Navigation collapse survives reload', await page.locator('.enterprise-shell').evaluate(element => element.classList.contains('rail-collapsed')));
  await page.locator('.collapse-navigation').click();
  await capture(page, 'navigation-expanded-1440');

  await page.setViewportSize({width: 375, height: 844});
  const toggle = page.locator('.mobile-menu-toggle');
  await toggle.focus();
  await page.keyboard.press('Enter');
  const drawer = page.locator('.app-navigation.is-open');
  await drawer.waitFor();
  check('Keyboard opens mobile navigation with focus inside its dialog', await drawer.evaluate(element => element.getAttribute('role') === 'dialog' && element.contains(document.activeElement)));
  check('The mobile navigation makes the background inert', await page.locator('.main-shell').evaluate(element => element.inert));
  const focusable = drawer.locator('button:not(:disabled):visible,a[href]:visible');
  await focusable.last().focus();
  await page.keyboard.press('Tab');
  check('Mobile navigation traps Tab at its last control', await focusable.first().evaluate(element => element === document.activeElement));
  await page.keyboard.press('Shift+Tab');
  check('Mobile navigation traps reverse Tab at its first control', await focusable.last().evaluate(element => element === document.activeElement));
  await capture(page, 'navigation-drawer-375');
  await page.keyboard.press('Escape');
  check('Escape closes the drawer, releases content and restores launcher focus', await drawer.count() === 0 && !await page.locator('.main-shell').evaluate(element => element.inert) && await toggle.evaluate(element => element === document.activeElement));
  await toggle.click();
  await page.locator('[data-nav="settings"]').click();
  check('Selecting a mobile destination closes the navigation', await drawer.count() === 0 && new URL(page.url()).hash === '#/workspace/settings');
  await toggle.click();
  await page.setViewportSize({width: 1440, height: 1000});
  await settle(page);
  check('Returning to desktop releases the mobile drawer and background', !await page.locator('.main-shell').evaluate(element => element.inert) && await page.evaluate(() => document.body.style.overflow !== 'hidden'));
}

async function eventChecks(page) {
  await go(page, 'events');
  await page.locator('[data-workspace="events"]').waitFor();
  await page.locator('.simulation-event-history').waitFor();
  if(!await page.locator('.simulation-event-history').evaluate(el=>el.open))await page.locator('.simulation-event-history>summary').click();
  const source = await api(page, 'bootstrap/');
  assert.equal(source.status, 200);
  const rows = source.body.simulation.timesteps;
  const expected = [];
  rows.forEach((row, frame) => {
    for (const code of new Set(row.events)) {
      if (!frame || !rows[frame - 1].events.includes(code)) expected.push({code, frame});
    }
  });
  check('Default simulation provides real recorded events for the event-center check', expected.length > 0);
  await page.waitForFunction(expected=>Number((document.querySelector('[data-event-count]')?.textContent||'').replace(/\D/g,''))===expected,expected.length);
  const count = Number((await page.locator('[data-event-count]').innerText()).replace(/\D/g, ''));
  check('Event center counts recorded segments from the actual bootstrap response', count === expected.length, {actual: count, expected: expected.length});
  const code = expected[0].code;
  await page.locator('[data-event-type]').selectOption(code);
  check('Event type filtering returns only matching recorded segments', await page.locator('tr[data-event-code]').count() === expected.filter(value => value.code === code).length && await page.locator('tr[data-event-code]').evaluateAll((elements, value) => elements.every(element => element.dataset.eventCode === value), code));
  await page.locator('[data-event-type]').selectOption('all');
  await page.locator('[data-event-state]').selectOption('active');
  check('Replay-position filter reflects the actual frame-zero event list', await page.locator('tr[data-event-code]').count() === new Set(rows[0].events).size);
  await page.locator('[data-event-state]').selectOption('all');
  const target = expected.find(value => value.frame > 0) || expected[0];
  const targetRow = page.locator(`tr[data-event-code="${target.code}"]`).filter({has: page.locator(`[data-event-seek="${target.frame}"]`)}).first();
  await targetRow.locator('[data-event-seek]').click();
  await page.locator('.operator-workspace').waitFor();
  check('Locate in replay opens the overview at the recorded event frame', new URL(page.url()).hash === '#/workspace/overview' && Number(await page.locator('.operator-workspace .timeline').inputValue()) === target.frame);
  const state = await page.locator('[data-replay-state]').innerText();
  check('Locating recorded evidence leaves playback paused', await page.locator('[data-replay-state]').getAttribute('data-playing')==='false', {state});
  await capture(page, 'event-located-overview-1440');
}

async function responsiveChecks(page) {
  const destinations = {
    overview: '.operator-workspace', events: '[data-workspace="events"]',
    data: '[data-workspace="data"]', forecast: '[data-forecast-workspace]',
    optimize: '[data-workspace="optimize"]', control: '[data-workspace="control"]',
    experiments: '[data-workspace="experiments"]', tasks: '[data-operations-center]',
    settings: SETTINGS.workspace,
  };
  for (const width of [1440, 900, 375]) {
    await page.setViewportSize({width, height: width === 375 ? 844 : 1000});
    for (const locale of ['zh', 'en', 'ru']) {
      await page.locator('.header-language select').selectOption(locale);
      for (const [destination, selector] of Object.entries(destinations)) {
        await navigate(page, destination);
        await page.locator(selector).waitFor();
        await noOverflow(page, `${destination}/${locale}: no document overflow at ${width}px`);
        if (['overview', 'events', 'settings'].includes(destination)) await capture(page, `${destination}-${locale}-${width}`);
      }
    }
  }
  await page.setViewportSize({width: 1440, height: 1000});
  await page.locator('.header-language select').selectOption('zh');
}

async function settingsTab(page, tab) {
  await page.locator(SETTINGS.tab(tab)).click();
}

async function generalSettings(page) {
  await go(page, 'settings');
  await page.locator(SETTINGS.workspace).waitFor();
  await settingsTab(page, 'general');
  await page.locator(SETTINGS.name).waitFor();
}

async function fillProfile(page, name, description, interval) {
  await page.locator(SETTINGS.name).fill(name);
  await page.locator(SETTINGS.description).fill(description);
  await page.locator(SETTINGS.interval).selectOption(String(interval));
}

async function saveAndCaptureAdministratorSettings(page) {
  await generalSettings(page);
  const profile = {name: '能源运行中心', description: '锅炉与供汽运行数据工作空间', interval: 10};
  await fillProfile(page, profile.name, profile.description, profile.interval);
  const saved = await postClick(page, page.locator(SETTINGS.save), 'ops/settings/');
  check('Administrator settings form persists to the actual backend', saved.status === 200 && saved.body.site_name === profile.name && saved.body.site_description === profile.description && saved.body.refresh_interval_seconds === profile.interval);
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator(SETTINGS.name).waitFor();
  // Shared settings can arrive before the asynchronous session snapshot.
  // Wait for the actual administrator controls, not just the public values.
  await page.locator(SETTINGS.tab('audit')).waitFor();
  await page.waitForFunction(() => {
    const name = document.querySelector('#settings-site-name');
    return name && !name.matches(':disabled') && document.querySelector('.settings-form .settings-primary');
  });
  const reloadedSession = await api(page, 'ops/session/');
  check('Reloaded session is the actual signed-in administrator', reloadedSession.status === 200 && reloadedSession.body.user?.username === ADMIN.username && reloadedSession.body.user?.role === 'admin');
  check('Administrator screenshot waits for editable fields, save action and audit navigation', await page.locator(SETTINGS.name).isEnabled() && await page.locator(SETTINGS.description).isEnabled() && await page.locator(SETTINGS.interval).isEnabled() && await page.locator(SETTINGS.save).isVisible() && await page.locator(SETTINGS.tab('audit')).isVisible());
  check('Site name, description and refresh interval survive browser reload', await page.locator(SETTINGS.name).inputValue() === profile.name && await page.locator(SETTINGS.description).inputValue() === profile.description && await page.locator(SETTINGS.interval).inputValue() === String(profile.interval));
  const headerProfile = await page.locator('.header-site').evaluate(element => ({
    name: Array.from(element.childNodes).filter(node => node.nodeType === Node.TEXT_NODE).map(node => node.textContent).join('').trim(),
    description: element.querySelector('small')?.textContent?.trim(),
  }));
  check('Saved site name is used by the application header', headerProfile.name === profile.name);
  check('Saved site description is displayed separately in the application header', headerProfile.description === profile.description);
  await capture(page, 'settings-admin-general-1440');
}

async function settingsChecks(page, context) {
  await saveAndCaptureAdministratorSettings(page);
  const concurrent = await context.newPage();
  concurrent.on('pageerror', error => report.errors.push(error.message));
  try {
    await generalSettings(concurrent);
    await page.locator(SETTINGS.name).fill('当前页面未保存草稿');
    await concurrent.locator(SETTINGS.name).fill('另一会话已保存的站点');
    const first = await postClick(concurrent, concurrent.locator(SETTINGS.save), 'ops/settings/');
    assert.equal(first.status, 200);
    const stale = await postClick(page, page.locator(SETTINGS.save), 'ops/settings/');
    await page.locator(SETTINGS.conflict).waitFor();
    check('Concurrent edit produces a real revision conflict and preserves the local draft', stale.status === 409 && stale.body.error === 'settings_conflict' && await page.locator(SETTINGS.name).inputValue() === '当前页面未保存草稿');
    const current = await api(page, 'ops/settings/');
    check('A rejected stale save cannot overwrite the other session', current.body.site_name === '另一会话已保存的站点' && current.body.revision === first.body.revision);
    await capture(page, 'settings-concurrent-conflict-1440');
  } finally { await concurrent.close(); }
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator(SETTINGS.name).waitFor();
  check('Explicit reload resolves a stale draft from the current server settings', await page.locator(SETTINGS.name).inputValue() === '另一会话已保存的站点');

  await settingsTab(page, 'health');
  await page.locator('.health-grid').waitFor();
  const healthRequests = [];
  const observe = request => { if (request.method() === 'GET' && request.url() === base + '/api/ops/health/') healthRequests.push(Date.now()); };
  page.on('request', observe);
  try {
    // Start a fresh visible service panel so its initial read anchors the polling interval.
    await settingsTab(page, 'general');
    await settingsTab(page, 'health');
    await page.locator('.health-grid').waitFor();
    await page.waitForTimeout(6200);
    check('A ten-second service interval does not retain the former five-second health poll', healthRequests.length === 1, {requestCount: healthRequests.length});
    await page.waitForTimeout(5000);
    check('The saved interval triggers a real subsequent health request', healthRequests.length >= 2 && healthRequests[1] - healthRequests[0] >= 9000, {intervalMs: healthRequests[1] - healthRequests[0]});
  } finally { page.off('request', observe); }
}

async function preferenceChecks(page) {
  await generalSettings(page);
  await settingsTab(page, 'preferences');
  const writesBefore = report.writes.filter(value => value === '/api/ops/settings/').length;
  await page.locator(SETTINGS.density('compact')).check();
  check('Redundant default scene preference is removed',await page.locator('input[name="settings-scene"]').count()===0);
  await page.locator('#settings-language').selectOption('en');
  check('Personal preferences update the interface without changing shared settings', await page.locator('.enterprise-shell').getAttribute('data-density') === 'compact' && report.writes.filter(value => value === '/api/ops/settings/').length === writesBefore);
  const stored = await page.evaluate(() => ({language: localStorage.getItem('steamlab-language'), preferences: JSON.parse(localStorage.getItem('industrial-ui-preferences-v1'))}));
  check('Density and language are saved in the documented browser keys', stored.language === 'en' && stored.preferences.density === 'compact');
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator(SETTINGS.workspace).waitFor();
  await settingsTab(page, 'preferences');
  check('Personal preferences survive a full page reload', await page.locator(SETTINGS.density('compact')).isChecked() && await page.locator('#settings-language').inputValue() === 'en');
  await capture(page, 'settings-personal-preferences-1440-en');
  await go(page, 'overview');
  await page.locator('.operator-workspace').waitFor();
  check('Factory startup opens the simple 2D overview', await page.locator('[data-plant-view="2d"]').getAttribute('aria-pressed') === 'true');
  await page.locator('[data-factory-inspect]').click();
  check('Equipment opens measurements first',await page.locator('[data-view="points"]').getAttribute('aria-selected')==='true');
  await page.locator('[data-view="3d"]').click();
  check('3D remains an explicit auxiliary view',await page.locator('[data-view="3d"]').getAttribute('aria-selected')==='true');
  // Return to 2D for deterministic responsive captures without changing model data.
  await generalSettings(page);
  await settingsTab(page, 'preferences');
  await page.locator(SETTINGS.density('comfortable')).check();
  await page.locator('#settings-language').selectOption('zh');
  await go(page, 'overview');
  await page.reload({waitUntil: 'domcontentloaded'});
  await page.locator('.operator-workspace').waitFor();
  check('Next startup still opens the 2D overview', await page.locator('[data-plant-view="2d"]').getAttribute('aria-pressed') === 'true');
}

async function permissionChecks(page, browser) {
  await generalSettings(page);
  await settingsTab(page, 'account');
  await page.locator('[data-account-profile]').waitFor();
  check('Administrator can access the real account directory from system settings', await page.locator('[data-account-create-toggle]').isVisible());
  await settingsTab(page, 'audit');
  await page.locator('.audit-card').first().waitFor();
  check('Saved settings have a visible audit event in the administrator view', await page.locator('.audit-card').filter({hasText: 'settings.update'}).count() > 0);
  const created = await api(page, 'ops/users/', {...VIEWER, role: 'viewer'});
  assert.equal(created.status, 201, 'Create a real isolated viewer for permission checks');
  report.fixtureViewer = {id: created.body.id, username: VIEWER.username};
  const viewerContext = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce'});
  const viewer = await viewerContext.newPage();
  viewer.on('pageerror', error => report.errors.push(error.message));
  await viewer.addInitScript(() => {if (!localStorage.getItem('steamlab-language')) localStorage.setItem('steamlab-language', 'zh');});
  try {
    await signIn(viewer, VIEWER);
    await generalSettings(viewer);
    check('Viewer sees shared settings without an editable save action', await viewer.locator(SETTINGS.name).isDisabled() && await viewer.locator(SETTINGS.save).count() === 0);
    check('Viewer navigation does not expose administrator audit', await viewer.locator(SETTINGS.tab('audit')).count() === 0);
    const settings = await api(viewer, 'ops/settings/');
    check('Server independently rejects viewer settings writes and audit access', (await api(viewer, 'ops/settings/', settings.body)).status === 403 && (await api(viewer, 'ops/audit/')).status === 403);
    await settingsTab(viewer, 'health');
    await viewer.locator('.health-grid').waitFor();
    check('Viewer can read service health without administrator backup controls', await viewer.locator('.health-grid').isVisible() && await viewer.locator('[data-backup-verify]').count() === 0 && await viewer.getByRole('button', {name: '创建并校验备份', exact: true}).count() === 0);
    await settingsTab(viewer, 'account');
    await viewer.locator('[data-account-profile]').waitFor();
    check('Viewer account section exposes its profile without user-administration controls', await viewer.locator('[data-account-create-toggle]').count() === 0);
    await capture(viewer, 'settings-viewer-account-1440');
  } finally { await viewerContext.close(); }
}

(async () => {
  const browser = await chromium.launch(launchOptions());
  const context = await browser.newContext({viewport: {width: 1440, height: 1000}, reducedMotion: 'reduce', deviceScaleFactor: 1});
  const page = await context.newPage();
  let originalSettings;
  page.on('pageerror', error => report.errors.push(error.message));
  context.on('request', request => {if (request.method() === 'POST') report.writes.push(new URL(request.url()).pathname);});
  await page.addInitScript(() => {if (!localStorage.getItem('steamlab-language')) localStorage.setItem('steamlab-language', 'zh');});
  try {
    await generalSettings(page);
    check('Direct settings URL renders an independent workspace for an anonymous visitor', new URL(page.url()).hash === '#/workspace/settings' && await page.locator('.modal-backdrop').count() === 0);
    const session = await api(page, 'ops/session/');
    check('The initial general settings view is anonymous and read-only', session.body.user === null && await page.locator(SETTINGS.name).isDisabled() && await page.locator(SETTINGS.description).isDisabled() && await page.locator(SETTINGS.interval).isDisabled() && await page.locator(SETTINGS.save).count() === 0);
    const initial = await api(page, 'ops/settings/');
    assert.equal(initial.status, 200);
    originalSettings = initial.body;
    check('Opening settings does not submit a write', report.writes.length === 0);
    await capture(page, 'settings-guest-general-1440');
    await ensureAdministrator(page);
    if (adminSettingsCaptureOnly) {
      report.scope = 'Targeted administrator screenshot synchronization check only: real login, shared settings save, reload, administrator controls and header values on a new isolated database. The complete browser suite is not rerun.';
      await saveAndCaptureAdministratorSettings(page);
    } else {
      await settingsChecks(page, context);
      await preferenceChecks(page);
      await permissionChecks(page, browser);
      await eventChecks(page);
      await drawerChecks(page);
      await responsiveChecks(page);
    }
    check('No uncaught browser runtime errors', report.errors.length === 0, report.errors);
    report.status = 'passed';
  } catch (error) {
    report.status = 'failed';
    report.error = String(error);
    await capture(page, 'failure').catch(() => {});
    throw error;
  } finally {
    if (originalSettings) {
      try {
        const current = await api(page, 'ops/settings/');
        const restored = await api(page, 'ops/settings/', {...originalSettings, revision: current.body.revision});
        report.restoredSharedSettings = restored.status === 200;
      } catch (error) { report.restoreError = String(error); }
    }
    await browser.close();
    fs.writeFileSync(path.join(out, 'verification.json'), JSON.stringify(report, null, 2));
  }
  console.log(JSON.stringify({status: report.status, passed: report.checks.length, captures: report.captures.length, report: path.join(out, 'verification.json')}));
})().catch(error => {console.error(error); process.exitCode = 1;});
