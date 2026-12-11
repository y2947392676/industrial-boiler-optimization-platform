// The native Blender scene and browser share this deterministic layout source.
const fs = require('node:fs');
const path = require('node:path');
const {createRequire} = require('node:module');
const root = path.resolve(__dirname, '..');
const requireFrontend = createRequire(path.join(root, 'frontend/package.json'));
const esbuild = createRequire(requireFrontend.resolve('vite'))('esbuild');
const output = path.join(root, 'assets/plant/layout-8.json');
const compiled = esbuild.buildSync({
  entryPoints: [path.join(root, 'frontend/src/plant-layout.ts')],
  bundle: true, platform: 'node', format: 'cjs', write: false,
});
const moduleResult = {exports: {}};
new Function('module', 'exports', compiled.outputFiles[0].text)(moduleResult, moduleResult.exports);
const layout = moduleResult.exports.buildPlantLayout(8);
fs.mkdirSync(path.dirname(output), {recursive: true});
fs.writeFileSync(output, JSON.stringify(layout, null, 2) + '\n');
console.log(`Exported ${layout.boilers.length} boilers, ${layout.equipment.length} utility units and ${layout.pipes.length} pipe runs to assets/plant/layout-8.json`);
