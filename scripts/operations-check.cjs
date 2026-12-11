/* Pure replay-fact checks. Node 24's built-in TypeScript stripping; no server or dependency install. */
const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
  const { buildOperations } = await import(pathToFileURL(path.resolve(__dirname, '../frontend/src/operations.ts')).href);
  const cases = [];
  const check = (name, test) => cases.push({ name, test });
  const point = (result, id) => result.points.find(entry => entry.id === id);
  const definitions = [{ id: 'B1', capacity: 24 }, { id: 'B2', capacity: 21 }, { id: 'B3', capacity: 18 }];
  const modern = () => ({
    metadata: { pressure_basis: 'absolute', units: { pressure: 'bar absolute' }, pressure_bounds_bar: [8.5, 11.5] },
    boilers: definitions.map(definition => ({ ...definition })),
    timesteps: [{ minute: 1, pressure: 9.7, demand: 48, supply: 50, delivered: 46, unserved: 2, fuel: 2400,
      efficiency: 0.91, status: 'constrained', events: ['delivery_shortfall'], boilers: [
        { id: 'B1', name: 'Boiler 01', load: 0.8, control: 0.8, steam: 20, fuel: 900, available: 1 },
        { id: 'B2', name: 'Boiler 02', load: 0.75, steam: 18, fuel: 850, available: 1 },
        { id: 'B3', name: 'Boiler 03', load: 0.6, steam: 12, fuel: 650, available: 0.5 },
      ] }],
  });

  check('production, actual delivery and unmet demand remain distinct', () => {
    const result = buildOperations(modern(), 0);
    assert.equal(result.production, 50);
    assert.equal(result.delivered, 46);
    assert.equal(result.demand, 48);
    assert.equal(result.shortfall, 2);
    assert.equal(result.current.supply, result.production);
    assert.equal(result.current.delivered, result.delivered);
    assert.equal(result.pressureUnit, 'bar(a)');
    assert.deepEqual(result.pressureBounds, [8.5, 11.5]);
    assert.equal(point(result, 'B1.load').value, 80);
    assert.equal(result.boilers[0].load, 0.8);
    assert.ok(result.points.every(entry => entry.source === 'simulation'));
    assert.ok(result.points.every(entry => ['computed', 'unavailable'].includes(entry.quality)));
  });

  check('nominal capacity difference is not derated or delivered reserve', () => {
    const result = buildOperations(modern(), 0);
    assert.equal(result.nominalCapacity, 63);
    assert.equal(result.capacityMargin, 15);
    assert.equal(result.boilers[2].available, 0.5);
    assert.equal(result.boilers[2].nominalCapacity, 18);
    assert.equal(result.shortfall, 2, 'a nominal margin can coexist with actual unmet demand');
    assert.equal(point(result, 'plant.nominal_capacity_margin').labelKey, 'nominal_capacity_margin');
  });

  check('old schema supply never becomes delivered flow or delivery shortfall', () => {
    const result = buildOperations({ timesteps: [{ minute: 0, pressure: 10, demand: 40, supply: 39, boilers: [{ id: 'B1', load: 0.4, available: true }] }] }, 0);
    assert.equal(result.production, 39);
    assert.equal(result.delivered, null);
    assert.equal(result.shortfall, null);
    assert.equal(result.nominalCapacity, null);
    assert.equal(result.capacityMargin, null);
    assert.equal(result.boilers[0].available, null, 'boolean is not a numerical derating factor');
    assert.equal(result.pressureUnit, 'bar', 'legacy basis is unspecified');
    assert.equal(result.pressureBounds, null);
    assert.equal(point(result, 'plant.delivered').quality, 'unavailable');
  });

  check('shortfall is derived only from finite actual delivery, and explicit invalid data stays unavailable', () => {
    const simulation = { timesteps: [{ demand: 12, delivered: 9 }, { demand: 9, delivered: 12 }, { demand: 12, delivered: 9, unserved: NaN }] };
    assert.equal(buildOperations(simulation, 0).shortfall, 3);
    assert.equal(buildOperations(simulation, 1).shortfall, 0);
    assert.equal(buildOperations(simulation, 2).shortfall, null);
  });

  check('NaN, infinity, null, empty strings and booleans cannot become measurements', () => {
    const result = buildOperations({ boilers: [{ id: 'B1', capacity: Infinity }], timesteps: [{
      minute: NaN, pressure: Infinity, demand: '48', supply: '', delivered: false, unserved: null, fuel: -Infinity,
      boilers: [{ id: 'B1', load: NaN, steam: null, fuel: '900', efficiency: true }],
    }] }, 0);
    for (const value of [result.current.minute, result.current.pressure, result.delivered, result.production, result.demand, result.shortfall, result.nominalCapacity]) assert.equal(value, null);
    assert.ok(result.points.every(entry => entry.value === null && entry.quality === 'unavailable'));
    assert.ok(result.points.every(entry => entry.minute === null));
  });

  check('event gaps split spans, duplicate keys do not, and future events are not active now', () => {
    const simulation = { timesteps: [
      { minute: 1, events: ['pressure_low', 'pressure_low', '', null] },
      { minute: 2, events: ['pressure_low', 'delivery_shortfall'] },
      { minute: 3, events: [] },
      { minute: 4, events: ['pressure_low'] },
      { minute: 5, events: ['pressure_low'] },
    ] };
    const result = buildOperations(simulation, 1);
    assert.deepEqual(result.activeEvents, ['pressure_low', 'delivery_shortfall']);
    assert.deepEqual(result.eventSpans, [
      { key: 'pressure_low', start: 0, end: 1, startMinute: 1, endMinute: 2, active: true },
      { key: 'delivery_shortfall', start: 1, end: 1, startMinute: 2, endMinute: 2, active: true },
      { key: 'pressure_low', start: 3, end: 4, startMinute: 4, endMinute: 5, active: false },
    ]);
    assert.deepEqual(buildOperations(simulation, 2).activeEvents, []);
    assert.ok(buildOperations(simulation, 2).eventSpans.every(span => !span.active));
    assert.equal(buildOperations(simulation, 4).eventSpans[2].active, true);
  });

  check('malformed frames preserve indices and break event spans without fabricating minutes', () => {
    const result = buildOperations({ timesteps: [{ events: ['pressure_low'] }, null, { minute: 9, events: ['pressure_low'] }] }, 1);
    assert.equal(result.currentFrame, 1);
    assert.equal(result.current.minute, null);
    assert.deepEqual(result.activeEvents, []);
    assert.deepEqual(result.eventSpans.map(span => [span.start, span.end, span.startMinute, span.endMinute, span.active]), [[0, 0, null, null, false], [2, 2, 9, 9, false]]);
  });

  check('frame bounds are clamped, fractional indices are floored, invalid inputs do not throw', () => {
    const simulation = { timesteps: [{ minute: 1 }, { minute: 2 }, { minute: 3 }] };
    assert.equal(buildOperations(simulation, -8).currentFrame, 0);
    assert.equal(buildOperations(simulation, 999).currentFrame, 2);
    assert.equal(buildOperations(simulation, 1.9).currentFrame, 1);
    assert.equal(buildOperations(simulation, Infinity).currentFrame, 0);
    assert.equal(buildOperations(simulation, '2').currentFrame, 0);
    for (const input of [undefined, null, 7, '', [], {}, { timesteps: {} }]) {
      const result = buildOperations(input, 5);
      assert.equal(result.currentFrame, -1);
      assert.equal(result.delivered, null);
      assert.deepEqual(result.eventSpans, []);
    }
  });

  check('capacity metadata matches identity rather than row position and rejects partial/duplicate totals', () => {
    const simulation = modern();
    simulation.timesteps[0].boilers.reverse();
    let result = buildOperations(simulation, 0);
    assert.equal(result.boilers[0].id, 'B3');
    assert.equal(result.boilers[0].nominalCapacity, 18);
    simulation.boilers.pop();
    result = buildOperations(simulation, 0);
    assert.equal(result.nominalCapacity, null);
    assert.equal(result.boilers[0].nominalCapacity, null);
    simulation.boilers = [{ id: 'B1', capacity: 24 }, { id: 'B1', capacity: 24 }];
    assert.equal(buildOperations(simulation, 0).nominalCapacity, null);
  });

  check('conflicting duplicate metadata makes only the ambiguous boiler capacity unavailable', () => {
    for (const capacities of [[24, 99], [99, 24], [24, 99, 18]]) {
      const simulation = {
        boilers: [...capacities.map(capacity => ({ id: 'B1', capacity })), { id: 'B2', capacity: 21 }],
        timesteps: [{ minute: 1, demand: 40, boilers: [{ id: 'B1', load: 0.5, steam: 10 }, { id: 'B2', load: 0.7 }] }],
      };
      const result = buildOperations(simulation, 0);
      assert.equal(result.boilers[0].capacity, null);
      assert.equal(result.boilers[0].nominalCapacity, null);
      assert.equal(result.boilers[0].load, 0.5, 'independent frame values remain usable');
      assert.equal(result.boilers[0].steam, 10);
      assert.equal(result.boilers[1].nominalCapacity, 21, 'unambiguous devices retain metadata');
      assert.equal(result.nominalCapacity, null);
      assert.equal(result.capacityMargin, null);
      assert.equal(point(result, 'plant.nominal_capacity').quality, 'unavailable');
    }
  });

  check('matching duplicate capacities and normalized duplicate IDs still cannot establish identity', () => {
    for (const definitions of [
      [{ id: 'B1', capacity: 24 }, { id: 'B1', capacity: 24 }],
      [{ id: 'B1', capacity: 24 }, { id: ' B1 ', capacity: 99 }],
    ]) {
      const result = buildOperations({ boilers: definitions, timesteps: [{ boilers: [{ id: 'B1', load: 0.6 }] }] }, 0);
      assert.equal(result.boilers[0].capacity, null);
      assert.equal(result.boilers[0].nominalCapacity, null);
      assert.equal(result.nominalCapacity, null);
    }
  });

  check('absent sensor dynamics remain unavailable even with an isothermal header assumption', () => {
    const simulation = modern();
    simulation.metadata.parameters = { plant: { steam_temperature_k: 493.15 } };
    simulation.timesteps[0].boilers[0].temperature = 220;
    simulation.timesteps[0].boilers[0].water_level = 50;
    const result = buildOperations(simulation, 0);
    for (const id of ['B1.temperature', 'B1.water_level']) {
      assert.equal(point(result, id).value, null);
      assert.equal(point(result, id).quality, 'unavailable');
    }
  });

  check('pressure basis requires metadata, invalid limits and incompatible units stay unavailable', () => {
    assert.equal(buildOperations({ timesteps: [{ delivered: 40, pressure: 10 }] }, 0).pressureUnit, 'bar');
    assert.equal(buildOperations({ metadata: { pressure_basis: 'gauge' } }, 0).pressureUnit, 'bar(g)');
    for (const limits of [[11.5, 8.5], [8.5, Infinity], [8.5], ['8.5', 11.5]]) {
      assert.equal(buildOperations({ metadata: { pressure_bounds_bar: limits } }, 0).pressureBounds, null);
    }
    const result = buildOperations({ metadata: { units: { pressure: 'kPa' }, pressure_bounds_bar: [8.5, 11.5] } }, 0);
    assert.equal(result.pressureUnit, 'kPa');
    assert.equal(result.pressureBounds, null);
  });

  check('derivation leaves the experiment untouched and owns its returned mutable collections', () => {
    const simulation = modern();
    const before = JSON.stringify(simulation);
    const result = buildOperations(simulation, 0);
    result.activeEvents.push('local-only');
    result.boilers[0].load = 0;
    result.pressureBounds[0] = 0;
    result.eventSpans[0].end = 900;
    assert.equal(JSON.stringify(simulation), before);
  });

  let failures = 0;
  for (const { name, test } of cases) {
    try { test(); console.log(`PASS ${name}`); }
    catch (error) { failures++; console.error(`FAIL ${name}\n${error.stack}`); }
  }
  console.log(`${cases.length - failures}/${cases.length} operation checks passed.`);
  if (failures) process.exitCode = 1;
})().catch(error => { console.error(error); process.exitCode = 1; });
