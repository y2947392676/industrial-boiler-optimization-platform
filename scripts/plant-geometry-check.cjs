// Sampled pipe/equipment intersection review of the actual local GLB assets.
// This is a visual regression check, not an installation-clearance certificate.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const Module = require('node:module');
const {pathToFileURL} = require('node:url');
const root = path.resolve(__dirname, '..');
const local = Module.createRequire(path.join(root, 'frontend/package.json'));
const CONTACT_RADIUS = 0.55, SEGMENT_TRIM = 0.005, RIM_SAMPLES = 8;

function source(file) {
  const absolute = path.resolve(root, file), bytes = fs.readFileSync(absolute);
  return {absolute, bytes, evidence: {path: path.relative(root, absolute).replaceAll('\\', '/'),
    bytes: bytes.length, sha256: crypto.createHash('sha256').update(bytes).digest('hex')}};
}

function loadGeometry(input, T) {
  const data = input.bytes;
  if (data.length < 28 || data.readUInt32LE(0) !== 0x46546c67 || data.readUInt32LE(4) !== 2 || data.readUInt32LE(8) !== data.length) {
    throw new Error(`Invalid GLB 2.0 container: ${input.evidence.path}`);
  }
  let json, binary;
  for (let offset = 12; offset < data.length;) {
    const length = data.readUInt32LE(offset), type = data.readUInt32LE(offset + 4), end = offset + 8 + length;
    if (end > data.length) throw new Error(`Truncated GLB chunk: ${input.evidence.path}`);
    if (type === 0x4e4f534a) json = JSON.parse(data.subarray(offset + 8, end));
    if (type === 0x004e4942) binary = data.subarray(offset + 8, end);
    offset = end;
  }
  if (!json?.nodes?.length || !binary || json.buffers?.length !== 1 || json.buffers[0].uri) throw new Error('Expected one embedded static GLB buffer.');
  function attribute(index) {
    const accessor = json.accessors[index], view = json.bufferViews[accessor?.bufferView];
    const size = {SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4}[accessor?.type];
    const ArrayType = {5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array, 5121: Uint8Array}[accessor?.componentType];
    if (!view || view.buffer !== 0 || !size || !ArrayType || accessor.sparse || accessor.normalized) throw new Error(`Unsupported accessor ${index}; refusing an incomplete geometry check.`);
    const bytes = ArrayType.BYTES_PER_ELEMENT, values = new ArrayType(accessor.count * size);
    const stride = view.byteStride || size * bytes;
    for (let i = 0; i < accessor.count; i++) for (let n = 0; n < size; n++) {
      const offset = (view.byteOffset || 0) + (accessor.byteOffset || 0) + i * stride + n * bytes;
      values[i * size + n] = accessor.componentType === 5126 ? binary.readFloatLE(offset)
        : bytes === 4 ? binary.readUInt32LE(offset) : bytes === 2 ? binary.readUInt16LE(offset) : binary.readUInt8(offset);
    }
    return new T.BufferAttribute(values, size);
  }
  const material = new T.MeshBasicMaterial({side: T.DoubleSide});
  const objects = json.nodes.map(node => {
    if (node.skin !== undefined) throw new Error('Skinned meshes need a different geometry checker.');
    const object = new T.Group(); object.name = node.name || '';
    if (node.matrix) object.applyMatrix4(new T.Matrix4().fromArray(node.matrix));
    else {
      if (node.translation) object.position.fromArray(node.translation);
      if (node.rotation) object.quaternion.fromArray(node.rotation);
      if (node.scale) object.scale.fromArray(node.scale);
    }
    if (node.mesh !== undefined) for (const primitive of json.meshes[node.mesh].primitives) {
      if ((primitive.mode ?? 4) !== 4 || primitive.targets || primitive.extensions) throw new Error('Expected static, uncompressed triangle primitives.');
      const geometry = new T.BufferGeometry(); geometry.setAttribute('position', attribute(primitive.attributes.POSITION));
      if (primitive.indices !== undefined) geometry.setIndex(attribute(primitive.indices));
      geometry.computeBoundingBox();
      const mesh = new T.Mesh(geometry, material); mesh.name = node.name; object.add(mesh);
    }
    return object;
  });
  json.nodes.forEach((node, index) => (node.children || []).forEach(child => objects[index].add(objects[child])));
  const scene = new T.Group();
  (json.scenes[json.scene || 0].nodes || []).forEach(index => scene.add(objects[index]));
  return scene;
}

async function verify(options = {}) {
  const T = await import(pathToFileURL(path.join(path.dirname(local.resolve('three')), 'three.module.js')).href);
  const inputs = {
    layout: source(options.layoutPath || 'assets/plant/layout-8.json'),
    boiler: source(options.boilerPath || 'frontend/src/assets/boiler-context.glb'),
    equipment: source(options.equipmentPath || 'frontend/src/assets/plant-equipment.glb'),
    specification: source('frontend/src/assets/plant-equipment-layout.json'),
    layoutImplementation: source('frontend/src/plant-layout.ts'),
  };
  const layout = JSON.parse(inputs.layout.bytes), boiler = loadGeometry(inputs.boiler, T), library = loadGeometry(inputs.equipment, T);
  if (!layout.boilers?.length || !layout.equipment?.length || !layout.pipes?.length) throw new Error('Empty layout cannot pass geometry review.');
  const scene = new T.Group(), meshes = [], nodes = new Map(layout.nodes.map(node => [node.id, node]));
  const finitePoint = value => Array.isArray(value) && value.length === 3 && value.every(Number.isFinite);
  for (const item of [...layout.boilers, ...layout.equipment]) {
    const template = item.kind === 'boiler' ? boiler : library.getObjectByName(item.assetGroup);
    if (!template || !finitePoint(item.position)) throw new Error(`Invalid placed equipment: ${item.id}`);
    const placement = new T.Group(); placement.position.fromArray(item.position); placement.rotation.y = item.rotationY || 0;
    placement.add(template.clone(true)); scene.add(placement);
    let meshCount = 0;
    placement.traverse(object => {if (object.isMesh) {object.userData.owner = item.id; meshes.push(object); meshCount++;}});
    if (!meshCount) throw new Error(`Asset has no triangle geometry: ${item.id}`);
  }
  scene.updateMatrixWorld(true);
  const ray = new T.Raycaster(), findings = [];
  let segments = 0, rays = 0, excludedContactHits = 0;
  for (const pipe of layout.pipes) {
    if (!(pipe.radius > 0) || !Number.isFinite(pipe.radius) || pipe.points.length < 2 || !pipe.points.every(finitePoint)) throw new Error(`Invalid pipe: ${pipe.id}`);
    for (const [ref, point] of [[pipe.from, pipe.points[0]], [pipe.to, pipe.points.at(-1)]]) {
      const port = nodes.get(ref.nodeId)?.ports?.[ref.portId];
      if (!port || port.system !== pipe.system || point.some((v, i) => Math.abs(v - port.position[i]) > 1e-6)) throw new Error(`Pipe endpoint does not match a declared port: ${pipe.id}`);
    }
    const start = new T.Vector3(...pipe.points[0]), end = new T.Vector3(...pipe.points.at(-1));
    for (let i = 1; i < pipe.points.length; i++) {
      const a = new T.Vector3(...pipe.points[i - 1]), b = new T.Vector3(...pipe.points[i]);
      const direction = b.clone().sub(a), length = direction.length();
      if (length <= SEGMENT_TRIM * 2) throw new Error(`Pipe segment too short for this sampler: ${pipe.id}:${i - 1}`);
      segments++; direction.normalize();
      const reference = Math.abs(direction.y) > .9 ? new T.Vector3(1, 0, 0) : new T.Vector3(0, 1, 0);
      const normal = new T.Vector3().crossVectors(direction, reference).normalize();
      const second = new T.Vector3().crossVectors(direction, normal).normalize();
      const offsets = [new T.Vector3(), ...Array.from({length: RIM_SAMPLES}, (_, j) =>
        normal.clone().multiplyScalar(Math.cos(j * Math.PI * 2 / RIM_SAMPLES) * pipe.radius)
          .addScaledVector(second, Math.sin(j * Math.PI * 2 / RIM_SAMPLES) * pipe.radius))];
      for (let sample = 0; sample < offsets.length; sample++) {
        ray.set(a.clone().add(offsets[sample]), direction); ray.near = SEGMENT_TRIM; ray.far = length - SEGMENT_TRIM; rays++;
        for (const hit of ray.intersectObjects(meshes, false)) {
          const owner = hit.object.userData.owner;
          if ((owner === pipe.from.nodeId && hit.point.distanceTo(start) < CONTACT_RADIUS)
            || (owner === pipe.to.nodeId && hit.point.distanceTo(end) < CONTACT_RADIUS)) {excludedContactHits++; continue;}
          findings.push({pipe: pipe.id, segment: i - 1, owner, part: hit.object.name,
            sample: sample === 0 ? 'center' : `rim-${sample}`, point: hit.point.toArray().map(v => +v.toFixed(4))});
        }
      }
    }
  }
  const unique = [...new Map(findings.map(item => [JSON.stringify([item.pipe, item.segment, item.owner, item.part]), item])).values()];
  return {
    passed: unique.length === 0, checkedAt: new Date().toISOString(),
    scope: 'Sampled visual pipe/equipment intersections in the declared layout and actual GLB triangle geometry.',
    inputs: Object.fromEntries(Object.entries(inputs).map(([key, value]) => [key, value.evidence])),
    counts: {boilers: layout.boilers.length, equipment: layout.equipment.length, meshes: meshes.length,
      pipes: layout.pipes.length, segments, rays, excludedContactTriangleHits: excludedContactHits, unexpectedIntersections: unique.length},
    method: {units: 'metres', coordinateSystem: 'Y-up', centerRaysPerSegment: 1, rimRaysPerSegment: RIM_SAMPLES,
      rimRadius: 'declared pipe radius', segmentEndpointTrim: SEGMENT_TRIM,
      connectedEquipmentContactExclusionRadius: CONTACT_RADIUS,
      contactRule: 'Exclude hits only on the pipe endpoint owner within the stated distance of its own declared connector.'},
    limits: [
      'Nine straight rays per segment are discrete samples, not an exact swept-solid collision test.',
      'Sampling follows the polyline, not the rounded elbow mesh; spaces between samples and endpoint trims are not certified.',
      'Connected-equipment geometry inside the stated connector neighbourhood is intentionally excluded.',
      'Building structure, foundations, pipe-to-pipe contact, insulation, maintenance space and thermal movement are not included.',
      'Only the supplied layout snapshot is checked; visual review and separate topology checks remain necessary.',
      'Results do not establish hydraulic sizing, equipment selection or installation safety.'
    ],
    findings: unique,
  };
}

if (require.main === module) {
  (async () => {
    let result;
    try {result = await verify();}
    catch (error) {result = {passed: false, checkedAt: new Date().toISOString(), error: error.stack || String(error)};}
    const output = path.resolve(process.env.STEAMLAB_UI_OUTPUT || process.env.STEAMLAB_TEST_OUTPUT || path.join(root, 'docs/research/2026-10-08/plant-3d/validation'));
    fs.mkdirSync(output, {recursive: true}); fs.writeFileSync(path.join(output, 'geometry.json'), JSON.stringify(result, null, 2) + '\n');
    console.log(JSON.stringify({passed: result.passed, counts: result.counts, output: path.join(output, 'geometry.json'), error: result.error}));
    if (!result.passed) process.exitCode = 1;
  })();
}
module.exports = {verify};
