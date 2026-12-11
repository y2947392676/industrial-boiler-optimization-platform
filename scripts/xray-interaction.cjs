// Interaction checks for the overview 3D X-ray process view (2026-12-09), read-only guest browsing, per public source:
// on by default, flows run, step chips select a stage (caption + highlight), click-to-pick still works, step-by-step
// guide advances and stops on Esc, switching off restores the normal 3D (movie button) and is remembered, English
// labels, phone width without horizontal overflow, and no page errors.
//   node scripts/xray-interaction.cjs [base url] [output dir]
const fs = require('node:fs'), path = require('node:path')
const { chromium, launchOptions } = require('./browser-runtime.cjs')
const [base = 'http://127.0.0.1:8000', out = 'tmp/xray-interaction'] = process.argv.slice(2)
const sources = (process.env.SOURCES || 'zhejiang_boiler_2025,tupras_boiler_2013,hydronic_dryad_2024_b305').split(',')
fs.mkdirSync(out, { recursive: true })
const results = []
const ok = (name, pass, detail = '') => { results.push({ name, pass: !!pass, detail }); if (!pass) process.exitCode = 1 }

async function open(browser, source, { lang = 'zh', viewport = { width: 1600, height: 900 }, xray } = {}) {
  const context = await browser.newContext({ viewport })
  await context.addInitScript(([l, s, x]) => { try { localStorage.setItem('steamlab-language', l); localStorage.setItem('boiler-v2-source', s); if (x) localStorage.setItem('boiler-3d-xray', x) } catch { /* ignore */ } }, [lang, source, xray])
  const p = await context.newPage(), errors = []
  p.on('pageerror', e => errors.push(String(e)))
  await p.goto(base + '/v2/?debug3d=1#/overview', { waitUntil: 'domcontentloaded' })
  await p.waitForSelector('[data-v2-twin][data-state="ready"]', { timeout: 60000 })
  await p.waitForTimeout(2500)
  return { context, p, errors }
}
const ds = (p, key) => p.$eval('[data-v2-twin]', (el, k) => el.dataset[k] ?? null, key)

;(async () => {
  const browser = await chromium.launch(launchOptions())
  try {
    for (const source of sources) {
      const { context, p, errors } = await open(browser, source)
      ok(`${source}: cutaway on by default`, await ds(p, 'reveal') === 'on' && await ds(p, 'xray') === 'all', await ds(p, 'reveal'))
      // Cutaway, not a ghost: process equipment is clipped, the plant around it keeps its opaque materials.
      const look = await p.evaluate(() => {
        const { scene } = window.__plantTwin; let clipped = 0, opaque = 0, ghost = 0
        scene.traverse(o => { if (!o.isMesh || !o.material || o.material.isShaderMaterial || o.material.isPointsMaterial) return
          if (o.material.clippingPlanes?.length) clipped++
          if (!o.material.transparent) opaque++; else if (o.material.opacity < 0.3) ghost++ })
        return { clipped, opaque, ghost }
      })
      ok(`${source}: equipment cut open, plant stays solid`, look.clipped > 0 && look.opaque > look.ghost * 3, JSON.stringify(look))
      const flowing = Number(await ds(p, 'xrayFlowing'))
      ok(`${source}: flow paths moving`, flowing > 0, `${flowing} paths`)
      const chips = await p.$$eval('[data-twin-stage]', els => els.map(e => e.dataset.twinStage))
      ok(`${source}: 7 stage chips plus "all"`, chips.length === 8, chips.join(','))
      const labels = await p.$$eval('[data-twin-xlabel]', els => els.filter(e => e.style.visibility === 'visible').length)
      ok(`${source}: equipment labels shown`, labels >= 3, `${labels} visible`)
      await p.screenshot({ path: path.join(out, `${source}-all.png`) })

      await p.click(`[data-twin-stage="${chips[3]}"]`)
      await p.waitForTimeout(2200)
      const caption = await p.$eval('[data-twin-xcaption]', e => e.textContent.trim()).catch(() => '')
      ok(`${source}: stage chip selects the stage with a caption`, await ds(p, 'xray') === chips[3] && caption.length > 10, caption.slice(0, 60))
      await p.screenshot({ path: path.join(out, `${source}-${chips[3]}.png`) })

      await p.click('[data-twin-stage="all"]')
      await p.waitForTimeout(1800)
      // Screen position of the first boiler's casing (debug handle), so the click lands on equipment in every scene.
      const box = await p.evaluate(() => {
        const { THREE, scene, camera } = window.__plantTwin, c = document.querySelector('[data-v2-twin] canvas').getBoundingClientRect()
        const node = scene.getObjectByName('boiler-0__Furnace') ?? scene.getObjectByName('boiler-0__Cabinet') ?? scene.getObjectByName('boiler-0')
        const v = new THREE.Box3().setFromObject(node).getCenter(new THREE.Vector3()).project(camera)
        return { x: c.left + (v.x + 1) / 2 * c.width, y: c.top + (1 - v.y) / 2 * c.height }
      })
      let picked = false
      for (const [dx, dy] of [[0, 0], [0, 12], [10, -10], [-10, 10]]) {
        await p.mouse.click(box.x + dx, box.y + dy)
        await p.waitForTimeout(500)
        if (await p.$('[data-twin-callout].on')) { picked = true; break }
      }
      ok(`${source}: clicking equipment in X-ray opens the callout`, picked)
      await p.keyboard.press('Escape')

      await p.click('[data-twin-guide]')
      await p.waitForTimeout(1500)
      const first = await ds(p, 'xray')
      await p.waitForTimeout(8800)
      const second = await ds(p, 'xray')
      ok(`${source}: step-by-step guide advances`, first === chips[1] && second === chips[2], `${first} → ${second}`)
      await p.focus('[data-v2-twin]'); await p.keyboard.press('Escape'); await p.waitForTimeout(300)
      const label = await p.$eval('[data-twin-guide]', e => e.textContent.trim())
      ok(`${source}: Esc stops the guide`, label.startsWith('▶'), label)

      await p.click('[data-twin-xray]')
      await p.waitForTimeout(800)
      const closed = await p.evaluate(() => { let n = 0; window.__plantTwin.scene.traverse(o => { if (o.isMesh && o.material?.clippingPlanes?.length) n++ }); return n })
      ok(`${source}: closing the cutaway restores the casings, steps and guide stay`, await ds(p, 'reveal') === 'off' && closed === 0 && !!(await p.$('[data-twin-guide]')) && !!(await p.$('[data-twin-steps]')), `${closed} clipped`)
      const stored = await p.evaluate(() => localStorage.getItem('boiler-3d-xray'))
      await p.reload({ waitUntil: 'domcontentloaded' }); await p.waitForSelector('[data-v2-twin][data-state="ready"]', { timeout: 60000 })
      ok(`${source}: the choice is remembered`, stored === 'off' && await ds(p, 'reveal') === 'off')
      await p.click('[data-twin-xray]'); await p.waitForTimeout(500)
      ok(`${source}: no page errors`, errors.length === 0, errors.join(' | ').slice(0, 300))
      await context.close()
    }
    {
      const { context, p, errors } = await open(browser, sources[0], { lang: 'en', xray: 'on' })
      const text = await p.$eval('[data-twin-steps]', e => e.textContent)
      ok('English step names', /Coal/.test(text) && /Flue gas/.test(text), text.trim().slice(0, 80))
      ok('English: no page errors', errors.length === 0, errors.join(' | '))
      await context.close()
    }
    {
      const { context, p, errors } = await open(browser, sources[2], { viewport: { width: 390, height: 844 }, xray: 'on' })
      const overflow = await p.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      ok('phone width: no horizontal overflow', overflow <= 1, `${overflow}px`)
      ok('phone width: steps reachable', !!(await p.$('[data-twin-steps]')))
      await p.screenshot({ path: path.join(out, 'phone.png') })
      ok('phone: no page errors', errors.length === 0, errors.join(' | '))
      await context.close()
    }
  } finally {
    await browser.close()
    fs.writeFileSync(path.join(out, 'results.json'), JSON.stringify(results, null, 1))
    console.log(JSON.stringify(results, null, 1))
    console.log(`${results.filter(r => r.pass).length}/${results.length} passed`)
  }
})()
