// Checks the 3D point binding for the hot-water room and the steam house (task 09, 2026-12-03).
//   node scripts/plant-binding-check.mjs
// Inputs are the real building-305 manifest (assets, points, plant_binding) and a steam source shape; no server needed.
import { build } from '../frontend/node_modules/.pnpm/esbuild@0.28.2/node_modules/esbuild/lib/main.js'
import { readFileSync, rmSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { pathToFileURL, fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'

const here = dirname(fileURLToPath(import.meta.url)), bundle = resolve(here, '.plant-binding-bundle.mjs')
await build({ entryPoints: [resolve(here, '../frontend/src/v2/plant-binding.ts')], bundle: true, format: 'esm', platform: 'node', outfile: bundle, logLevel: 'error' })
const results = []
const check = (name, fn) => { fn(); results.push(name) }
try {
  const b = await import(pathToFileURL(bundle).href)
  const manifest = JSON.parse(readFileSync(resolve(here, '../data/public_ingestion/hydronic_dryad_2024_b305/manifest.json'), 'utf8'))
  const assets = manifest.assets, points = manifest.points
  const overrides = Object.values(manifest.sources ?? {}).find(s => s?.metadata?.plant_binding)?.metadata.plant_binding
    ?? JSON.parse(JSON.stringify(manifest)).source?.metadata?.plant_binding ?? findBinding(manifest)
  function findBinding(o) { if (o && typeof o === 'object') { if (o.plant_binding) return o.plant_binding; for (const v of Object.values(o)) { const r = findBinding(v); if (r) return r } } return null }
  const bound = b.boilerIndex(assets)

  check('building 305 uses the hot-water room', () => assert.equal(b.sceneKind(assets), 'hotwater'))
  check('steam assets keep the steam house', () => assert.equal(b.sceneKind([{ key: 'b1', name: 'Boiler 1', kind: 'boiler' }]), 'steam'))
  check('mixed steam and hot-water boilers keep the steam house', () => assert.equal(b.sceneKind([...assets, { key: 's', name: 'Steam boiler', kind: 'boiler' }]), 'steam'))
  const where = key => { const p = points.find(x => x.key === key); return b.targetOf(p.asset_key, p, bound, overrides, 'hotwater') }
  check('outlet temperature -> supply outlet of its own boiler', () => {
    assert.equal(where('b1_outlet_water_temperature_c').node, 'boiler-0__SupplyOutlet')
    assert.equal(where('b2_outlet_water_temperature_c').node, 'boiler-1__SupplyOutlet')
  })
  check('inlet temperature -> return inlet of its own boiler', () => {
    assert.equal(where('b1_inlet_water_temperature_c').node, 'boiler-0__ReturnInlet')
    assert.equal(where('b2_inlet_water_temperature_c').node, 'boiler-1__ReturnInlet')
  })
  check('firing rate -> burner of its own boiler', () => {
    assert.equal(where('b1_firing_rate').node, 'boiler-0__Burner')
    assert.equal(where('b2_firing_rate').node, 'boiler-1__Burner')
  })
  check('no steam part is used for building 305', () => {
    for (const p of points) assert.ok(!/SteamOutlet|UpperDrum|FeedwaterInlet|Economizer/.test(where(p.key).node), p.key)
  })
  check('steam source binding unchanged', () => {
    const steam = new Map([['s1', 0]])
    assert.equal(b.targetOf('s1', { key: 'main_steam_temperature', name: '' }, steam, {}, 'steam').node, 'boiler-0__SteamOutlet')
    assert.equal(b.targetOf('s1', { key: 'drum_pressure', name: '' }, steam, {}, 'steam').node, 'boiler-0__UpperDrum')
  })
  check('hot-water rules without a manifest binding', () => {
    const one = new Map([['x', 0]])
    assert.equal(b.targetOf('x', { key: 'supply_temp' }, one, {}, 'hotwater').node, 'boiler-0__SupplyOutlet')
    assert.equal(b.targetOf('x', { key: 'return_temp' }, one, {}, 'hotwater').node, 'boiler-0__ReturnInlet')
    assert.equal(b.targetOf('x', { key: 'flue_gas_temp' }, one, {}, 'hotwater').node, 'boiler-0__FlueOutlet')
  })
  check('control-screen states: reading, stopped, missing, last valid', () => {
    assert.equal(b.fireState({ level: 0.8 }), 'firing')
    assert.equal(b.fireState({ level: 0 }), 'stopped')
    assert.equal(b.fireState(undefined), 'none')
    assert.equal(b.fireState({ level: 0.8, stale: true }), 'stale')
    assert.equal(b.fireState({ level: 0, stale: true }), 'stopped')
  })
  console.log(JSON.stringify({ passed: results.length, checks: results }, null, 1))
} finally { rmSync(bundle, { force: true }) }
