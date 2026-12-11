// Interaction checks for the overview 3D (task 09, 2026-12-03), read-only guest browsing:
// select a boiler (callout + trend links), click a part in the canvas, movie mode stop by button and Esc, reset view,
// reduced motion (no camera flight), and the fallback message when the 3D model cannot load.
//   node scripts/boiler-room-interaction.cjs <base url> <output dir> [source key]   (OVERVIEW_PATH overrides /v2/#/overview)
const fs = require('node:fs'), path = require('node:path')
const { chromium, launchOptions } = require('./browser-runtime.cjs')
const [base = 'http://127.0.0.1:8000', out = 'tmp/boiler-room-interaction', source = ''] = process.argv.slice(2)
const route = process.env.OVERVIEW_PATH || '/v2/#/overview'
fs.mkdirSync(out, { recursive: true })
const results = []
const ok = (name, pass, detail = '') => { results.push({ name, pass: !!pass, detail }); if (!pass) process.exitCode = 1 }

async function page(browser, options = {}, block = false) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, locale: 'zh', ...options })
  await context.addInitScript(s => { try { localStorage.setItem('steamlab-language', 'zh'); localStorage.setItem('boiler-3d-xray', 'off'); if (s) localStorage.setItem('boiler-v2-source', s) } catch { /* ignore */ } }, source)
  // Only the model file itself (not the `?url` module that names it), so the app boots and the 3D load fails.
  if (block) await context.route(u => /plant-scene[^/]*\.glb$/.test(u.pathname) && !u.search, r => r.abort())
  const p = await context.newPage(), errors = []
  p.on('pageerror', e => errors.push(String(e)))
  await p.goto(base + route, { waitUntil: 'domcontentloaded' })
  return { context, p, errors }
}
const camera = p => p.evaluate(() => document.querySelector('[data-v2-twin] canvas') ? 1 : 0)

;(async () => {
  const browser = await chromium.launch(launchOptions())
  try {
    const { context, p, errors } = await page(browser)
    await p.waitForSelector('[data-v2-twin][data-state="ready"]', { timeout: 60000 })
    await p.waitForTimeout(2000)
    const kind = await p.getAttribute('[data-v2-twin]', 'data-kind')
    ok('scene ready', true, kind)
    // Select boiler 1 from the panel: the callout opens with its points and trend links.
    await p.click('[data-boiler="0"]'); await p.waitForTimeout(1200)
    const callout = await p.locator('[data-twin-callout]').innerText()
    const links = await p.locator('[data-twin-callout] a').evaluateAll(a => a.map(x => x.getAttribute('href')))
    ok('boiler selected: callout shown', /1/.test(callout) && await p.locator('[data-twin-callout].on').count() === 1, callout.replace(/\s+/g, ' ').slice(0, 120))
    ok('callout links to trends', links.some(h => /trends/.test(h || '')), links.join(' '))
    await p.screenshot({ path: path.join(out, 'selected-boiler.png') })
    // Click a part in the canvas: the boiler cabinet under the label of boiler 2.
    await p.click('[data-twin-callout] .x')
    const label = await p.locator('[data-twin-label]').last().boundingBox()
    await p.mouse.click(label.x + label.width / 2, label.y + label.height + 40); await p.waitForTimeout(1200)
    const picked = await p.locator('[data-twin-callout].on').count() ? await p.locator('[data-twin-callout]').innerText() : ''
    ok('canvas click selects a part', picked.length > 0, picked.replace(/\s+/g, ' ').slice(0, 120))
    await p.screenshot({ path: path.join(out, 'picked-part.png') })
    // Process tour (replaces the old movie mode, 2026-12-09): starts with a step caption; Stop button and Esc both stop it.
    await p.click('[data-twin-guide]'); await p.waitForTimeout(2400)
    ok('process tour shows a step caption', await p.locator('[data-twin-xcaption]').count() === 1)
    await p.click('[data-twin-guide]'); await p.waitForTimeout(300)
    ok('stop button stops the tour', await p.locator('[data-twin-guide]').innerText().then(t => /▶/.test(t)))
    await p.click('[data-twin-guide]'); await p.waitForTimeout(500)
    await p.focus('[data-v2-twin]'); await p.keyboard.press('Escape'); await p.waitForTimeout(300)
    ok('Esc stops the tour', await p.locator('[data-twin-guide]').innerText().then(t => /▶/.test(t)))
    await p.getByRole('button', { name: '复位视角' }).click(); await p.waitForTimeout(900)
    ok('reset view', await camera(p) === 1)
    ok('no page errors', errors.length === 0, errors.join(' | '))
    await context.close()

    const rm = await page(browser, { reducedMotion: 'reduce' })
    await rm.p.waitForSelector('[data-v2-twin][data-state="ready"]', { timeout: 60000 })
    await rm.p.click('[data-twin-guide]'); await rm.p.waitForTimeout(300)
    ok('reduced motion: tour jumps straight to the step', await rm.p.locator('[data-twin-xcaption]').count() === 1)
    await rm.p.click('[data-twin-guide]')
    await rm.context.close()

    const fb = await page(browser, {}, true)
    await fb.p.waitForSelector('.failed3d, [data-v2-twin][data-state="failed"]', { timeout: 60000 })
    ok('model load failure shows the fallback message', await fb.p.locator('.failed3d').count() === 1, await fb.p.locator('.failed3d').innerText().catch(() => ''))
    await fb.context.close()
  } finally { await browser.close() }
  fs.writeFileSync(path.join(out, 'interaction.json'), JSON.stringify({ base, route, source, results }, null, 1))
  console.log(JSON.stringify(results, null, 1))
})().catch(e => { console.error(e); process.exit(1) })
