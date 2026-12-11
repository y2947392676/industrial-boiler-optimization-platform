// Resolve the parametric plant layout (frontend/src/plant-layout.ts) for N boilers into plain JSON,
// so Blender reads exactly the same topology the web 3D scene uses. Usage:
//   node tools/blender/export_layout.mjs <count> <output.json>
import { build } from '../../frontend/node_modules/.pnpm/esbuild@0.28.2/node_modules/esbuild/lib/main.js'
import { writeFileSync, mkdirSync, rmSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { pathToFileURL, fileURLToPath } from 'node:url'

const [count = '3', output = 'assets/plant/generated/layout-3.json'] = process.argv.slice(2)
const here = dirname(fileURLToPath(import.meta.url))
const bundle = resolve(here, '.layout-bundle.mjs')
await build({ entryPoints: [resolve(here, '../../frontend/src/plant-layout.ts')], bundle: true, format: 'esm', platform: 'node', outfile: bundle, logLevel: 'error' })
try {
  const { buildPlantLayout } = await import(pathToFileURL(bundle).href)
  const layout = buildPlantLayout(Number(count))
  mkdirSync(dirname(resolve(output)), { recursive: true })
  writeFileSync(resolve(output), JSON.stringify({ source: 'frontend/src/plant-layout.ts buildPlantLayout', count: Number(count), units: 'metres', up: '+Y (three.js)', ...layout }, null, 1))
  console.log(JSON.stringify({ output, boilers: layout.boilers.length, equipment: layout.equipment.length, pipes: layout.pipes.length }))
} finally { rmSync(bundle, { force: true }) }
