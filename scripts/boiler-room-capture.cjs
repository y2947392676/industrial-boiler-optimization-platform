// Same-viewport captures of the v2 overview 3D (task 09, 2026-12-03): default view, one movie-mode stop, phone width,
// plus GLB bytes, time to the 3D "ready" state and the frame rate during the tour. Read-only GET browsing as a guest.
//   node scripts/boiler-room-capture.cjs <base url> <output dir> [lang=zh] [source key]
const fs = require('node:fs'), path = require('node:path')
const { chromium, launchOptions } = require('./browser-runtime.cjs')
const [base = 'http://127.0.0.1:8000', out = 'tmp/boiler-room-capture', lang = 'zh', source = ''] = process.argv.slice(2)
fs.mkdirSync(out, { recursive: true })

async function open(browser, viewport, mobile = false) {
  const context = await browser.newContext({ viewport, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile, locale: lang })
  await context.addInitScript(([l, s]) => { try { localStorage.setItem('steamlab-language', l); localStorage.setItem('boiler-3d-xray', 'off'); if (s) localStorage.setItem('boiler-v2-source', s) } catch { /* ignore */ } }, [lang, source])
  const page = await context.newPage(), errors = [], glb = []
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })
  page.on('pageerror', e => errors.push(String(e)))
  page.on('requestfailed', r => errors.push('failed ' + r.url()))
  page.on('response', async r => { if (/\.glb(\?|$)/.test(r.url())) { try { glb.push({ url: r.url().replace(base, ''), bytes: (await r.body()).length }) } catch { /* ignore */ } } })
  const t0 = Date.now()
  await page.goto(`${base}${process.env.OVERVIEW_PATH || "/v2/#/overview"}`, { waitUntil: "domcontentloaded" })
  await page.waitForSelector('[data-v2-twin][data-state="ready"]', { timeout: 60000 })
  const readyMs = Date.now() - t0
  await page.waitForTimeout(2500)
  return { context, page, errors, glb, readyMs }
}
async function fps(page, ms) {
  return page.evaluate(ms => new Promise(done => { let n = 0; const s = performance.now(); const f = t => { n++; if (t - s < ms) requestAnimationFrame(f); else done(Math.round(n * 1000 / (t - s))) }; requestAnimationFrame(f) }), ms)
}
;(async () => {
  const browser = await chromium.launch(launchOptions())
  const report = { base, lang, source, captured_at: new Date().toISOString(), shots: {} }
  try {
    const d = await open(browser, { width: 1440, height: 1000 })
    await d.page.screenshot({ path: path.join(out, `${lang}-desktop-default.png`) })
    const twin = d.page.locator('[data-v2-twin]')
    report.desktop = { readyMs: d.readyMs, glb: d.glb, idleFps: await fps(d.page, 2000), data: await twin.evaluate(el => ({ ...el.dataset })) }
    // Process tour: capture each step mid-dwell.
    if (await d.page.locator('[data-twin-guide]').count()) {
      await d.page.click('[data-twin-guide]')
      const stops = []
      for (let k = 0; k < 8; k++) {
        await d.page.waitForTimeout(k === 0 ? 3000 : 8500)
        const cap = await d.page.locator('[data-twin-xcaption]').innerText().catch(() => null)
        if (!cap) break
        const file = `${lang}-desktop-tour-${k + 1}.png`
        await d.page.screenshot({ path: path.join(out, file) })
        stops.push({ file, caption: cap.replace(/\s+/g, ' ') })
        if (k === 1) report.desktop.tourFps = await fps(d.page, 2000)
      }
      report.desktop.tour = stops
    }
    report.desktop.errors = d.errors
    await d.context.close()
    const m = await open(browser, { width: 390, height: 844 }, true)
    await m.page.screenshot({ path: path.join(out, `${lang}-mobile-default.png`) })
    await m.page.locator('[data-v2-twin]').screenshot({ path: path.join(out, `${lang}-mobile-3d.png`) })
    report.mobile = { readyMs: m.readyMs, errors: m.errors, overflow: await m.page.evaluate(() => document.documentElement.scrollWidth - innerWidth) }
    await m.context.close()
  } finally { await browser.close() }
  fs.writeFileSync(path.join(out, `${lang}-capture.json`), JSON.stringify(report, null, 1))
  console.log(JSON.stringify(report, null, 1))
})().catch(e => { console.error(e); process.exit(1) })
