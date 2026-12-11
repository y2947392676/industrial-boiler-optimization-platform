import geometry from './assets/plant-equipment-layout.json'

/** Metres, Three.js Y-up. The coordinates describe an illustrative installation. */
export type Vec3 = [number, number, number]
export const PLANT_SYSTEMS = ['gas', 'water', 'steam', 'condensate', 'flue', 'air', 'blowdown'] as const
export type PlantSystem = typeof PLANT_SYSTEMS[number]
export interface PlantPort {position: Vec3; system: PlantSystem}
export interface PlantEndpoint {nodeId: string; portId: string}
export interface PlantNode {
  id: string
  kind: 'boiler'|'equipment'|'junction'|'boundary'
  assetGroup?: string
  position: Vec3
  slotIndex?: number
  system?: PlantSystem
  ports: Record<string, PlantPort>
}
export interface PlantBoiler extends PlantNode {
  kind: 'boiler'
  index: number
  slotIndex: number
  rotationY: number
}
export interface PlantEquipment extends PlantNode {
  kind: 'equipment'
  assetGroup: string
  system: PlantSystem
  rotationY: number
  boilerIndex?: number
}
export interface PlantPipe {
  id: string
  system: PlantSystem
  from: PlantEndpoint
  to: PlantEndpoint
  points: Vec3[]
  radius: number
  /** Only a per-boiler steam branch may have an existing replay measurement. */
  measurementScope: 'unavailable'|'recorded-steam-branch'
  boilerIndex?: number
}
export interface PlantLayout {
  count: number
  boilers: PlantBoiler[]
  equipment: PlantEquipment[]
  nodes: PlantNode[]
  pipes: PlantPipe[]
  /** Complete illustrative scene envelope, including outdoor utility equipment. */
  building: {min: Vec3; max: Vec3}
}

interface PortSpecification {position: number[]; system: string}
interface AssetSpecification {system: string; ports: Record<string, PortSpecification>}
type HeaderName = 'gas'|'water'|'steam'|'flue'|'bottom-blowdown'|'continuous-blowdown'
interface HeaderDefinition {
  name: HeaderName
  system: PlantSystem
  x: number
  y: number
  mainZ: number
  branchZ: number
  direction: 'supply'|'collect'
}

const copy = (point: readonly number[]): Vec3 => [point[0], point[1], point[2]]
const plus = (point: readonly number[], offset: readonly number[]): Vec3 =>
  [point[0] + offset[0], point[1] + offset[1], point[2] + offset[2]]
const same = (a: Vec3, b: Vec3) => a.every((value, axis) => value === b[axis])
const endpoint = (nodeId: string, portId = 'flow'): PlantEndpoint => ({nodeId, portId})

function system(value: string): PlantSystem {
  if (!(PLANT_SYSTEMS as readonly string[]).includes(value)) throw new Error(`Unknown plant system: ${value}`)
  return value as PlantSystem
}

function worldPorts(ports: Record<string, PortSpecification>, position: Vec3): Record<string, PlantPort> {
  return Object.fromEntries(Object.entries(ports).map(([id, port]) =>
    [id, {position: plus(port.position, position), system: system(port.system)}]))
}

/**
 * A deterministic visual topology, independent of process data and replay time.
 * Four boiler columns run along Z; each new row advances 18 metres along X.
 * Layout slots are not equipment inventories or statements of live connection.
 */
export function buildPlantLayout(count: number): PlantLayout {
  if (!Number.isInteger(count) || count < 1 || count > 100) {
    throw new RangeError('Plant 3D layout count must be an integer from 1 to 100.')
  }
  const boilers: PlantBoiler[] = [], equipment: PlantEquipment[] = []
  const nodes: PlantNode[] = [], pipes: PlantPipe[] = []
  const nodeMap = new Map<string, PlantNode>(), pipeIds = new Set<string>()
  const {columns, rowPitch, columnPitch} = geometry.grid
  const rows = Math.ceil(count / columns)

  function addNode<T extends PlantNode>(node: T): T {
    if (nodeMap.has(node.id)) throw new Error(`Duplicate plant node: ${node.id}`)
    for (const port of Object.values(node.ports)) {
      if (port.position.length !== 3 || !port.position.every(Number.isFinite)) throw new Error(`Invalid port: ${node.id}`)
    }
    nodes.push(node); nodeMap.set(node.id, node)
    return node
  }
  function port(ref: PlantEndpoint): PlantPort {
    const found = nodeMap.get(ref.nodeId)?.ports[ref.portId]
    if (!found) throw new Error(`Missing plant port: ${ref.nodeId}.${ref.portId}`)
    return found
  }
  const position = (nodeId: string, portId: string): Vec3 => copy(port(endpoint(nodeId, portId)).position)

  function addPipe(id: string, from: PlantEndpoint, to: PlantEndpoint, via: Vec3[] = [], boilerIndex?: number): void {
    const start = port(from), end = port(to)
    if (start.system !== end.system) throw new Error(`Mixed media in plant pipe: ${id}`)
    if (pipeIds.has(id)) throw new Error(`Duplicate plant pipe: ${id}`)
    const points = [start.position, ...via, end.position].map(copy)
      .filter((point, index, all) => index === 0 || !same(point, all[index - 1]))
    if (points.length < 2 || points.some(point => !point.every(Number.isFinite))) throw new Error(`Invalid plant route: ${id}`)
    pipeIds.add(id)
    pipes.push({id, system: start.system, from: {...from}, to: {...to}, points,
      radius: geometry.radii[start.system],
      measurementScope: boilerIndex === undefined ? 'unavailable' : 'recorded-steam-branch',
      ...(boilerIndex === undefined ? {} : {boilerIndex})})
  }
  function junction(id: string, medium: PlantSystem, point: Vec3): PlantEndpoint {
    addNode({id, kind: 'junction', system: medium, position: copy(point), ports: {flow: {position: copy(point), system: medium}}})
    return endpoint(id)
  }
  function boundary(id: string, medium: PlantSystem, point: Vec3): PlantEndpoint {
    addNode({id, kind: 'boundary', system: medium, position: copy(point), ports: {flow: {position: copy(point), system: medium}}})
    return endpoint(id)
  }
  function addEquipment(id: string, assetGroup: string, point: Vec3, boilerIndex?: number): PlantEquipment {
    const asset = (geometry.assets as Record<string, AssetSpecification>)[assetGroup]
    if (!asset) throw new Error(`Missing plant asset template: ${assetGroup}`)
    const item = addNode<PlantEquipment>({id, kind: 'equipment', assetGroup, system: system(asset.system),
      position: copy(point), rotationY: 0, ports: worldPorts(asset.ports, point),
      ...(boilerIndex === undefined ? {} : {boilerIndex, slotIndex: boilerIndex})})
    equipment.push(item)
    return item
  }

  for (const item of geometry.equipment) addEquipment(item.id, item.assetGroup, copy(item.position))
  for (let index = 0; index < count; index++) {
    const point: Vec3 = [Math.floor(index / columns) * rowPitch, 0, (index % columns) * columnPitch]
    boilers.push(addNode<PlantBoiler>({id: `boiler-${index}`, kind: 'boiler', index, slotIndex: index,
      position: point, rotationY: 0, ports: worldPorts(geometry.boilerPorts, point)}))
    for (const item of geometry.perBoiler) addEquipment(`${item.idPrefix}-${index}`, item.assetGroup, plus(point, item.offset), index)
  }

  // Continuous and bottom blowdown have distinct collecting headers, even
  // though the UI assigns both to one system family. No dirty-water feed return.
  const headerDefinitions: HeaderDefinition[] = [
    {name: 'gas', system: 'gas', x: -8, y: 0.85, mainZ: -4.5, branchZ: 2.12, direction: 'supply'},
    {name: 'water', system: 'water', x: -7.1, y: 2.15, mainZ: -5.1, branchZ: 3.35, direction: 'supply'},
    {name: 'steam', system: 'steam', x: -1.5, y: 8.2, mainZ: -6, branchZ: 0, direction: 'collect'},
    {name: 'flue', system: 'flue', x: 10, y: 4.8, mainZ: -10, branchZ: -0.7, direction: 'collect'},
    {name: 'bottom-blowdown', system: 'blowdown', x: 4.8, y: 0.25, mainZ: -7.7, branchZ: 3.8, direction: 'collect'},
    {name: 'continuous-blowdown', system: 'blowdown', x: 5.1, y: 0.5, mainZ: -7, branchZ: 3.65, direction: 'collect'},
  ]
  const heads = {} as Record<HeaderName, PlantEndpoint[]>
  const tees = {} as Record<HeaderName, PlantEndpoint[]>
  for (const header of headerDefinitions) {
    heads[header.name] = []; tees[header.name] = []
    for (let row = 0; row < rows; row++) {
      const x = row * rowPitch + header.x
      const head = junction(`${header.name}-row-${row}-head`, header.system, [x, header.y, header.mainZ])
      heads[header.name].push(head)
      if (row > 0) {
        const previous = heads[header.name][row - 1]
        addPipe(`${header.name}-main-${row - 1}-${row}`,
          header.direction === 'supply' ? previous : head,
          header.direction === 'supply' ? head : previous)
      }
      let previous = head
      for (let column = 0; column < columns; column++) {
        const index = row * columns + column
        if (index >= count) break
        const tee = junction(`${header.name}-branch-${index}`, header.system, [x, header.y, column * columnPitch + header.branchZ])
        tees[header.name][index] = tee
        addPipe(`${header.name}-row-${row}-segment-${column}`,
          header.direction === 'supply' ? previous : tee,
          header.direction === 'supply' ? tee : previous)
        previous = tee
      }
    }
  }

  for (const boiler of boilers) {
    const index = boiler.index, [x, , z] = boiler.position
    const boilerId = boiler.id, economiserId = `economizer-${index}`
    const gas = position(boilerId, 'gas')
    addPipe(`gas-to-boiler-${index}`, tees.gas[index], endpoint(boilerId, 'gas'), [[gas[0], 0.85, gas[2]]])

    const waterIn = position(economiserId, 'waterIn')
    addPipe(`feed-to-economizer-${index}`, tees.water[index], endpoint(economiserId, 'waterIn'),
      [[x + 5.15, 2.15, z + 3.35], [x + 5.15, 2.15, waterIn[2]], [waterIn[0], 2.15, waterIn[2]]])
    const waterOut = position(economiserId, 'waterOut'), boilerWater = position(boilerId, 'water')
    addPipe(`economizer-to-boiler-${index}`, endpoint(economiserId, 'waterOut'), endpoint(boilerId, 'water'),
      [[waterOut[0], 4.65, waterOut[2]], [waterOut[0], 4.65, z + 3.35],
        [boilerWater[0], 4.65, z + 3.35], [boilerWater[0], 0.55, z + 3.35],
        [boilerWater[0], 0.55, boilerWater[2]]])

    const steam = position(boilerId, 'steam')
    addPipe(`boiler-steam-branch-${index}`, endpoint(boilerId, 'steam'), tees.steam[index], [[steam[0], 8.2, steam[2]]], index)

    const flue = position(boilerId, 'flue'), flueIn = position(economiserId, 'flueIn')
    addPipe(`boiler-to-economizer-flue-${index}`, endpoint(boilerId, 'flue'), endpoint(economiserId, 'flueIn'),
      [[x + 4.9, flue[1], flue[2]], [x + 4.9, flueIn[1], flueIn[2]]])
    addPipe(`economizer-to-induced-fan-${index}`, endpoint(economiserId, 'flueOut'), endpoint(`induced-fan-${index}`, 'in'))
    const exhaust = position(`induced-fan-${index}`, 'out')
    addPipe(`induced-fan-to-flue-header-${index}`, endpoint(`induced-fan-${index}`, 'out'), tees.flue[index],
      [[x + 9.5, exhaust[1], exhaust[2]], [x + 9.5, 4.8, exhaust[2]]])

    const fanIn = position(`forced-fan-${index}`, 'in')
    addPipe(`air-intake-${index}`, boundary(`air-inlet-${index}`, 'air', [fanIn[0], fanIn[1], fanIn[2] - 0.8]), endpoint(`forced-fan-${index}`, 'in'))
    const air = position(boilerId, 'air'), fanOut = position(`forced-fan-${index}`, 'out')
    addPipe(`fan-to-burner-air-${index}`, endpoint(`forced-fan-${index}`, 'out'), endpoint(boilerId, 'air'),
      [[x - 4.9, fanOut[1], fanOut[2]], [x - 4.9, air[1], air[2]]])

    const bottom = position(boilerId, 'bottomBlowdown')
    addPipe(`boiler-bottom-blowdown-${index}`, endpoint(boilerId, 'bottomBlowdown'), tees['bottom-blowdown'][index],
      [[bottom[0], bottom[1], z + 3.8], [x + 4.8, bottom[1], z + 3.8]])
    const continuous = position(boilerId, 'continuousBlowdown')
    // The nozzle exits on negative Z: route around the rear before returning
    // to the positive-Z service aisle, rather than crossing the upper drum.
    addPipe(`boiler-continuous-blowdown-${index}`, endpoint(boilerId, 'continuousBlowdown'), tees['continuous-blowdown'][index],
      [[continuous[0], continuous[1], z - 2.35], [x + 5.4, continuous[1], z - 2.35],
        [x + 5.4, continuous[1], z + 3.65], [x + 5.1, continuous[1], z + 3.65]])
  }

  // Utility routes remain separate from the boiler-grid mains. Equipment nodes
  // have typed ports: a heat exchanger connects media thermally, never by pipe.
  const gasIn = position('gas-station', 'in')
  addPipe('site-gas-inlet', boundary('gas-supply', 'gas', [gasIn[0] - 3, gasIn[1], gasIn[2]]), endpoint('gas-station', 'in'))
  addPipe('gas-station-to-main', endpoint('gas-station', 'out'), heads.gas[0], [[-12.5, 0.85, -6.5], [-12.5, 0.85, -4.5]])

  const rawSplit = junction('raw-water-split', 'water', [-27, 0.9, 3])
  addPipe('site-water-inlet', boundary('water-supply', 'water', [-29, 0.9, 3]), rawSplit)
  addPipe('raw-water-to-treatment', rawSplit, endpoint('water-treatment', 'in'))
  addPipe('treated-water-to-deaerator', endpoint('water-treatment', 'out'), endpoint('deaerator', 'waterIn'),
    [[-20, 0.9, 3], [-20, 6.3, 3], [-20, 6.3, 11]])
  addPipe('deaerator-to-feed-pumps', endpoint('deaerator', 'out'), endpoint('feedwater-pumps', 'in'),
    [[-14.5, 0.6, 11.3], [-13, 0.6, 11.3], [-13, 0.6, 6]])
  addPipe('feed-pumps-to-main', endpoint('feedwater-pumps', 'out'), heads.water[0],
    [[-8.8, 2.15, 6], [-9.3, 2.15, 6], [-9.3, 2.15, -5.1]])

  const steamUtilities = junction('steam-utility-branch', 'steam', [-10, 8.2, 9.4])
  addPipe('steam-main-to-utilities', heads.steam[0], steamUtilities, [[-10, 8.2, -6]])
  addPipe('steam-to-process', steamUtilities, endpoint('process-consumer', 'steamIn'),
    [[-10, 8.2, 25], [-14.8, 8.2, 25], [-14.8, 2.6, 25]])
  addPipe('steam-to-deaerator', steamUtilities, endpoint('deaerator', 'steamIn'),
    [[-16.3, 8.2, 9.4], [-16.3, 3.7, 9.4]])
  const deaeratorVent = position('deaerator', 'vent')
  addPipe('deaerator-vent', endpoint('deaerator', 'vent'), boundary('deaerator-vent-outlet', 'steam', plus(deaeratorVent, [0, 2.4, 0])))
  // The consumer asset includes its trap; the receiver asset includes the
  // condensate return pump. Their ports preserve the complete return route.
  addPipe('process-condensate-return', endpoint('process-consumer', 'condensateOut'), endpoint('condensate-receiver', 'in'),
    [[-15.4, 0.7, 27], [-25, 0.7, 27], [-25, 2.4, 27], [-25, 2.4, 18], [-24.4, 2.4, 18]])
  addPipe('condensate-to-deaerator', endpoint('condensate-receiver', 'out'), endpoint('deaerator', 'condensateIn'),
    [[-19.6, 0.5, 16], [-20.5, 0.5, 16], [-20.5, 6.3, 16], [-13.6, 6.3, 16]])

  addPipe('flue-main-to-chimney', heads.flue[0], endpoint('chimney', 'in'),
    [[-8, 4.8, -10], [-8, 1.2, -10], [-8, 1.2, -12]])
  const chimneyOut = position('chimney', 'out')
  addPipe('chimney-outlet', endpoint('chimney', 'out'), boundary('flue-atmosphere', 'flue', plus(chimneyOut, [0, 1, 0])))

  addPipe('continuous-main-to-flash', heads['continuous-blowdown'][0], endpoint('blowdown-flash', 'in'),
    [[-12.5, 0.5, -7], [-12.5, 0.5, -8.3], [-27, 0.5, -8.3], [-27, 0.5, 29], [-23.85, 0.5, 29]])
  // Merging is at the receiving vessel, not a shortcut between boiler outlets.
  const blowdownReceiver = junction('blowdown-cooler-inlet', 'blowdown', [-19.6, 1.4, 32])
  addPipe('bottom-main-to-cooler', heads['bottom-blowdown'][0], blowdownReceiver,
    [[-12, 0.25, -7.7], [-12, 0.25, -8.6], [-28, 0.25, -8.6],
      [-28, 0.25, 34], [-19.6, 0.25, 34], [-19.6, 1.4, 34]])
  addPipe('flash-liquid-to-cooler', endpoint('blowdown-flash', 'out'), blowdownReceiver,
    [[-23, 1.4, 29.8], [-21, 1.4, 29.8], [-21, 1.4, 32]])
  addPipe('blowdown-receiver-connection', blowdownReceiver, endpoint('blowdown-cooler', 'in'))
  addPipe('blowdown-cooling-water', rawSplit, endpoint('blowdown-cooler', 'cold'),
    [[-27, 0.9, 30.8], [-17.5, 0.9, 30.8], [-17.5, 1.8, 30.8]])
  const flashVent = position('blowdown-flash', 'vent')
  addPipe('flash-vent', endpoint('blowdown-flash', 'vent'), boundary('blowdown-vent-outlet', 'blowdown', plus(flashVent, [0, 2, 0])))
  addPipe('cooled-blowdown-to-effluent', endpoint('blowdown-cooler', 'out'), boundary('effluent-outlet', 'blowdown', [-14, 0.4, 35]), [[-14, 0.4, 32]])

  // Margin accommodates authored geometry around the declared visual ports.
  const allPoints = nodes.flatMap(node => [node.position, ...Object.values(node.ports).map(item => item.position)])
    .concat(pipes.flatMap(pipe => pipe.points))
  const min: Vec3 = [Math.min(...allPoints.map(point => point[0])) - 2, 0, Math.min(...allPoints.map(point => point[2])) - 3]
  const max: Vec3 = [Math.max(...allPoints.map(point => point[0])) + 3, Math.max(...allPoints.map(point => point[1])) + 1,
    Math.max(...allPoints.map(point => point[2])) + 3]
  return {count, boilers, equipment, nodes, pipes, building: {min, max}}
}
