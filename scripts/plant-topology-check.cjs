// Independent process-connection acceptance. Geometric consistency is not
// hydraulic, combustion, controls or pressure-equipment certification.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const Module = require('node:module');
const crypto = require('node:crypto');
const root = path.resolve(__dirname, '..');
const local = Module.createRequire(path.join(root, 'frontend/package.json'));
const ts = local('typescript');
function load(file) { const filename = path.join(root, file), m = new Module(filename, module); m.filename = filename; m.paths = Module._nodeModulePaths(path.dirname(filename)); m._compile(ts.transpileModule(fs.readFileSync(filename, 'utf8'), { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, esModuleInterop: true, resolveJsonModule: true } }).outputText, filename); return m.exports; }
const checks = [];
function check(name, passed, detail) { checks.push({ name, passed: !!passed, ...(detail === undefined ? {} : { detail }) }); console.log((passed ? 'PASS ' : 'FAIL ') + name); assert.ok(passed, name + (detail === undefined ? '' : ': ' + JSON.stringify(detail))); }
const equalPoint = (a, b) => a?.length === 3 && b?.length === 3 && a.every((v, i) => Number.isFinite(v) && Math.abs(v - b[i]) < 1e-6);
const finitePoint = point => Array.isArray(point) && point.length === 3 && point.every(Number.isFinite);
const key = endpoint => endpoint.nodeId + '\0' + endpoint.portId;
function verify() {
  const { buildPlantLayout, PLANT_SYSTEMS } = load('frontend/src/plant-layout.ts');
  const configFile = path.join(root, 'frontend/src/assets/plant-equipment-layout.json');
  const configBytes = fs.readFileSync(configFile), config = JSON.parse(configBytes);
  const boilerAsset = JSON.parse(fs.readFileSync(path.join(root, 'assets/boiler/asset-manifest.json'), 'utf8'));
  const exactPorts = { gas: 'Connection_Fuel', water: 'Connection_Feedwater', steam: 'Connection_Steam', flue: 'Connection_Flue' };
  for (const [port, anchor] of Object.entries(exactPorts)) check(`${port}: canonical boiler port matches the actual detailed asset anchor`, equalPoint(config.boilerPorts[port].position, boilerAsset.gltf_anchors[anchor]), { layout: config.boilerPorts[port].position, asset: boilerAsset.gltf_anchors[anchor] });
  check('Economizer declares four separate water and flue interfaces', ['waterIn', 'waterOut'].every(p => config.assets.Economizer.ports[p].system === 'water') && ['flueIn', 'flueOut'].every(p => config.assets.Economizer.ports[p].system === 'flue'));
  const snapshot = JSON.parse(fs.readFileSync(path.join(root, 'assets/plant/layout-8.json'), 'utf8'));
  check('Editable Blender layout snapshot exactly matches the browser layout helper', JSON.stringify(snapshot) === JSON.stringify(buildPlantLayout(8)));
  const summaries = [];
  for (const count of [1, 3, 8, 12, 100]) {
    const layout = buildPlantLayout(count), nodes = Array.isArray(layout.nodes) ? layout.nodes : Object.values(layout.nodes), byId = new Map(nodes.map(node => [node.id, node]));
    check(`${count}: every requested boiler is represented once`, layout.count === count && layout.boilers.length === count && new Set(layout.boilers.map(b => b.id)).size === count);
    check(`${count}: node and pipe identities are unique`, byId.size === nodes.length && new Set(layout.pipes.map(p => p.id)).size === layout.pipes.length);
    check(`${count}: every boiler has its own economizer and two fan units`, ['Economizer', 'ForcedFan', 'InducedFan'].every(group => layout.equipment.filter(e => e.assetGroup === group).length === count));
    const errors = [], adjacency = new Map();
    const edge = (from, to) => { if (!adjacency.has(from)) adjacency.set(from, []); adjacency.get(from).push(to); };
    for (const pipe of layout.pipes) {
      const from = byId.get(pipe.from.nodeId)?.ports?.[pipe.from.portId], to = byId.get(pipe.to.nodeId)?.ports?.[pipe.to.portId];
      if (!from || !to) { errors.push({ pipe: pipe.id, issue: 'missing endpoint', from: pipe.from, to: pipe.to }); continue; }
      if (!PLANT_SYSTEMS.includes(pipe.system) || from.system !== pipe.system || to.system !== pipe.system) errors.push({ pipe: pipe.id, issue: 'medium mismatch', systems: [pipe.system, from.system, to.system] });
      if (!Array.isArray(pipe.points) || pipe.points.length < 2 || !pipe.points.every(finitePoint) || !equalPoint(pipe.points[0], from.position) || !equalPoint(pipe.points.at(-1), to.position)) errors.push({ pipe: pipe.id, issue: 'geometry does not terminate at port coordinates' });
      if (!(pipe.radius > 0) || !Number.isFinite(pipe.radius)) errors.push({ pipe: pipe.id, issue: 'invalid radius' });
      if (pipe.points.some((p, i) => i > 0 && equalPoint(p, pipe.points[i - 1]))) errors.push({ pipe: pipe.id, issue: 'zero-length rendered segment' });
      if (!['unavailable', 'recorded-steam-branch'].includes(pipe.measurementScope)) errors.push({ pipe: pipe.id, issue: 'undeclared measurement boundary' });
      if (pipe.measurementScope === 'recorded-steam-branch' && (pipe.system !== 'steam' || !Number.isInteger(pipe.boilerIndex))) errors.push({ pipe: pipe.id, issue: 'recorded branch claims a non-steam measurement' });
      edge(key(pipe.from), key(pipe.to));
    }
    check(`${count}: every pipe has finite geometry, valid endpoints, matching media and truthful measurement scope`, errors.length === 0, errors);
    // The four ports of an economizer are not one fluid junction. Explicit
    // equipment transitions prevent a graph walk mixing water and flue gas.
    const transitions = {
      GasStation: [['in', 'out']], WaterTreatment: [['in', 'out']], FeedwaterPumps: [['in', 'out']],
      CondensateReceiver: [['in', 'out']], Economizer: [['waterIn', 'waterOut'], ['flueIn', 'flueOut']],
      ForcedFan: [['in', 'out']], InducedFan: [['in', 'out']], BlowdownFlash: [['in', 'out']], BlowdownCooler: [['in', 'out']],
    };
    for (const node of nodes) {
      for (const [from, to] of transitions[node.assetGroup] || []) if (node.ports[from] && node.ports[to]) edge(key({ nodeId: node.id, portId: from }), key({ nodeId: node.id, portId: to }));
      if (node.kind === 'junction') for (const [a, pa] of Object.entries(node.ports)) for (const [b, pb] of Object.entries(node.ports)) if (pa.system === pb.system) edge(key({ nodeId: node.id, portId: a }), key({ nodeId: node.id, portId: b }));
    }
    const reaches = (fromNode, fromPort, toNode, toPort) => {
      const target = key({ nodeId: toNode, portId: toPort }), queue = [key({ nodeId: fromNode, portId: fromPort })], visited = new Set(queue);
      for (let i = 0; i < queue.length; i++) { if (queue[i] === target) return true; for (const next of adjacency.get(queue[i]) || []) if (!visited.has(next)) { visited.add(next); queue.push(next); } } return false;
    };
    for (const boiler of layout.boilers) {
      const index = boiler.index ?? boiler.slotIndex;
      const auxiliary = type => layout.equipment.find(e => e.assetGroup === type && e.boilerIndex === index);
      const economizer = auxiliary('Economizer'), forced = auxiliary('ForcedFan'), induced = auxiliary('InducedFan');
      assert(economizer && forced && induced, `${boiler.id} auxiliaries`);
      const required = {
        gas: reaches('gas-station', 'out', boiler.id, 'gas'),
        waterToEconomizer: reaches('feedwater-pumps', 'out', economizer.id, 'waterIn'),
        economizerToBoiler: reaches(economizer.id, 'waterOut', boiler.id, 'water'),
        flueToEconomizer: reaches(boiler.id, 'flue', economizer.id, 'flueIn'),
        economizerToInducedFan: reaches(economizer.id, 'flueOut', induced.id, 'in'),
        inducedFanToChimney: reaches(induced.id, 'out', 'chimney', 'in'),
        combustionAir: reaches(forced.id, 'out', boiler.id, 'air'),
        steamToConsumer: reaches(boiler.id, 'steam', 'process-consumer', 'steamIn'),
        steamToDeaerator: reaches(boiler.id, 'steam', 'deaerator', 'steamIn'),
        continuousToFlash: reaches(boiler.id, 'continuousBlowdown', 'blowdown-flash', 'in'),
        bottomToCooler: reaches(boiler.id, 'bottomBlowdown', 'blowdown-cooler', 'in'),
        bottomBypassesFlash: !reaches(boiler.id, 'bottomBlowdown', 'blowdown-flash', 'in'),
        waterAndFlueRemainSeparate: !reaches(economizer.id, 'waterIn', economizer.id, 'flueOut') && !reaches(economizer.id, 'flueIn', economizer.id, 'waterOut'),
      };
      check(`${count} ${boiler.id}: supply, return and exhaust paths follow the declared process arrangement`, Object.values(required).every(Boolean), required);
    }
    const common = {
      treatedMakeup: reaches('water-treatment', 'out', 'deaerator', 'waterIn'),
      deaeratedFeed: reaches('deaerator', 'out', 'feedwater-pumps', 'in'),
      condensateRecovery: reaches('process-consumer', 'condensateOut', 'condensate-receiver', 'in'),
      condensateReturn: reaches('condensate-receiver', 'out', 'deaerator', 'condensateIn'),
      flashToCooler: reaches('blowdown-flash', 'out', 'blowdown-cooler', 'in'),
    };
    check(`${count}: shared water, condensate and blowdown recovery paths are connected`, Object.values(common).every(Boolean), common);
    summaries.push({ count, nodes: nodes.length, equipment: layout.equipment.length, pipes: layout.pipes.length });
  }
  return { passed: true, scope: 'Declared visual process topology and exact endpoint geometry only; not a hydraulic or equipment safety assessment.', sourceSha256: crypto.createHash('sha256').update(configBytes).digest('hex'), checks, summaries };
}
if (require.main === module) {
  let result;
  try { result = verify(); }
  catch (error) { result = { passed: false, checks, error: error.stack || String(error) }; process.exitCode = 1; }
  const output = path.resolve(process.env.STEAMLAB_UI_OUTPUT || process.env.STEAMLAB_TEST_OUTPUT || path.join(root, 'docs/research/2026-10-08/plant-3d/validation'));
  fs.mkdirSync(output, { recursive: true }); fs.writeFileSync(path.join(output, 'topology-verification.json'), JSON.stringify(result, null, 2)); console.log(JSON.stringify({ passed: result.passed, checks: checks.length, output, error: result.error }));
}
module.exports = { verify };
