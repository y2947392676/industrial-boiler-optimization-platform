<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, useId, watch } from 'vue'
import type * as Three from 'three'
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import boilerUrl from '../assets/boiler.glb?url'
import { sceneCopy, type SceneLocale } from './boiler-scene-3d-copy'
import type { OperationBoiler } from '../operations'
import { buildSceneInspector, inspectorCopy, sceneParts, type ScenePart } from './boiler-scene-inspector'
import {structureCopy,structureDefinitions,structureForName,structureOperation,explosionVector,type StructurePart,type AssemblyMode} from './boiler-structure'
import {boxCameraDistance} from './boiler-camera'

type BoilerState = Partial<OperationBoiler>

const props = withDefaults(defineProps<{
  boilers: BoilerState[]
  selected: number
  pressure: number
  demand: number
  steam: number
  running: boolean
  locale: SceneLocale
  active?: boolean
  pressureUnit?: string
  previous?: BoilerState | null
  pressureBounds?: [number, number] | null
  delivered?: number | null
  shortfall?: number | null
  ventedKg?: number | null
  frame?: number
  frameCount?: number
  minute?: number | null
  eventsKnown?: boolean
  activeEvents?: string[]
  events?: { key: string, label: string, frame: number, minute: number | null }[]
}>(), { active: true, pressureUnit: 'bar(a)' })
const emit = defineEmits<{
  select: [index: number]
  ready: []
  error: [reason: string]
  fallback: []
  seek: [frame: number]
  events: []
  method: [topic: string]
}>()

const copy = computed(() => sceneCopy[props.locale] ?? sceneCopy.en)
const labels = computed(() => inspectorCopy[props.locale] ?? inspectorCopy.en)
const structureLabels=computed(()=>structureCopy[props.locale]??structureCopy.en)
const sceneView=ref<'readings'|'structure'>('readings')
const assemblyMode=ref<AssemblyMode>('assembled')
const explode=ref(0)
const structurePart=ref<StructurePart>('upperDrum')
const structurePresent=ref<StructurePart[]>([])
const structureVisible=reactive(Object.fromEntries(structureDefinitions.map(group=>[group.id,true])) as Record<StructurePart,boolean>)
const structureGroups=computed(()=>structureDefinitions.filter(group=>structurePresent.value.includes(group.id)))
const visibleGroupIds=computed(()=>structureGroups.value.filter(group=>structureVisible[group.id]).map(group=>group.id).join(','))
const referenceModel=computed(()=>structurePresent.value.includes('upperDrum')&&structurePresent.value.includes('lowerDrum'))
const selectedStructureCopy=computed(()=>structureLabels.value.parts[structurePart.value])
const boiler = computed(() => props.boilers[props.selected] ?? {})
const boilerId = computed(() => boiler.value.id || `B${String(props.selected + 1).padStart(2, '0')}`)
const finite = (value: unknown): number | null => typeof value === 'number' && Number.isFinite(value) ? value : null
const available = computed(() => finite(boiler.value.available))
const limited = computed(() => available.value !== null && available.value < .999)
const status = computed(() => available.value === null ? labels.value.unknown : available.value <= 0
  ? labels.value.offline : limited.value ? labels.value.limited : labels.value.available)
const load = computed(() => finite(boiler.value.load))
const part = ref<ScenePart>('burner')
const selectionSource = ref<'mesh' | 'button' | 'hotspot'>('button')
const inspection = computed(() => buildSceneInspector(part.value, {
  boiler: boiler.value, previous: props.previous ?? null,
  pressure: finite(props.pressure), pressureBounds: props.pressureBounds ?? null, pressureUnit: props.pressureUnit,
  production: finite(props.steam), delivered: finite(props.delivered), demand: finite(props.demand),
  shortfall: finite(props.shortfall), ventedKg: finite(props.ventedKg),
}, props.locale))
const pressureOutside = computed(() => finite(props.pressure) !== null && props.pressureBounds
  && (props.pressure < props.pressureBounds[0] || props.pressure > props.pressureBounds[1]))
const currentAlerts = computed(() => [
  ...(pressureOutside.value ? [labels.value.pressureOutside] : []),
  ...(finite(props.shortfall) !== null && props.shortfall! > .0001 ? [labels.value.shortfall] : []),
  ...(props.activeEvents ?? []),
].filter((value, index, list) => list.indexOf(value) === index))
const currentState = computed(() => [...currentAlerts.value, ...(!props.eventsKnown ? [labels.value.eventsUnknown] : [])].join(' · ') || labels.value.nominal)
const nearbyEvents = computed(() => [...(props.events ?? [])]
  .sort((a, b) => Math.abs(a.frame - (props.frame ?? 0)) - Math.abs(b.frame - (props.frame ?? 0))).slice(0, 3))
const format = (value: number | null | undefined, digits = 1, signed = false) => Number.isFinite(value)
  ? new Intl.NumberFormat({ ru: 'ru-RU', en: 'en-GB', zh: 'zh-CN' }[props.locale], {
    maximumFractionDigits: digits, minimumFractionDigits: digits, signDisplay: signed ? 'exceptZero' : 'auto',
  }).format(value!) : '—'
const host = ref<HTMLDivElement>()
const loading = ref(true)
const failed = ref(false)
const instructionsId = `scene3d-${useId().replace(/[^\w-]/g, '')}`

let THREE: typeof Three | undefined
let scene: Three.Scene | undefined
let camera: Three.PerspectiveCamera | undefined
let renderer: Three.WebGLRenderer | undefined
let controls: OrbitControls | undefined
let model: Three.Group | undefined
let environment: Three.WebGLRenderTarget | undefined
let keyLight: Three.DirectionalLight | undefined
let indicators: Three.MeshStandardMaterial[] = []
const partGroups: Record<ScenePart, string[]> = {
  burner: ['Burner', 'FuelInlet'], storage: ['PressureVessel', 'FrontServiceDoor'],
  steam: ['SteamOutlet'], safety: ['SafetyValves', 'Instruments'],
}
const highlightMaterials: { part?: ScenePart, structure?:StructurePart, material: Three.MeshStandardMaterial, color: Three.Color, intensity: number }[] = []
const originalMaterials = new Set<Three.Material>()
const partCenters = new Map<ScenePart, Three.Vector3>()
const operationBounds=new Map<ScenePart,Three.Box3>()
const structureCenters=new Map<StructurePart,Three.Vector3>()
const structureBounds=new Map<StructurePart,Three.Box3>()
const assemblyRoots:{object:Three.Object3D,part:StructurePart,position:Three.Vector3,offset:[number,number,number]}[]=[]
let fitCenter:Three.Vector3|undefined
let assemblyBounds:Three.Box3|undefined
let cameraFraming:{kind:'assembly'}|{kind:'operation',part:ScenePart}|{kind:'structure',part:StructurePart}={kind:'assembly'}
let cameraZoomRatio=1
const hotspots = ref<{ part: ScenePart, x: number, y: number, visible: boolean }[]>([])
let pointerStart: { id: number, x: number, y: number, dragged: boolean } | undefined
let raycaster: Three.Raycaster | undefined
let resizeObserver: ResizeObserver | undefined
let intersectionObserver: IntersectionObserver | undefined
let motionQuery: MediaQueryList | undefined
let frameId = 0
let disposed = false
let inView = true
let viewportWidth = 0
let viewportHeight = 0
let targetHeight = 1.4
let fitDistance = 12
const loadAbort = new AbortController()

// Render only on interaction or a changed visual value. Playback has no separate
// 3D clock: all values come from the parent experiment frame.
function canRender() {
  return !disposed && !failed.value && props.active && inView && !document.hidden
    && viewportWidth > 0 && viewportHeight > 0 && !!renderer && !!scene && !!camera
}

function requestRender() {
  if (!canRender() || frameId) return
  frameId = requestAnimationFrame(() => {
    frameId = 0
    if (!canRender()) return
    const changed = controls?.update()
    try {
      renderer!.render(scene!, camera!)
      projectHotspots()
    } catch (error) {
      fail(error)
      return
    }
    if (changed && controls?.enableDamping) requestRender()
  })
}

function suspendRender() {
  if (frameId) cancelAnimationFrame(frameId)
  frameId = 0
}

function visibilityChanged() {
  if (controls) controls.enabled = props.active && !document.hidden && inView
  if (canRender()) requestRender()
  else suspendRender()
}

function resize() {
  if (!host.value || !renderer || !camera) return
  const bounds = host.value.getBoundingClientRect()
  viewportWidth = Math.round(bounds.width)
  viewportHeight = Math.round(bounds.height)
  if (viewportWidth <= 0 || viewportHeight <= 0) return suspendRender()
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75))
  renderer.setSize(viewportWidth, viewportHeight, false)
  camera.aspect = viewportWidth / viewportHeight
  camera.updateProjectionMatrix()
  reframeCurrentView()
  requestRender()
}

function frameBox(box:Three.Box3,direction:Three.Vector3,padding=1.18){
  if(!camera||!controls||!THREE||box.isEmpty())return
  const size=box.getSize(new THREE.Vector3())
  const center=box.getCenter(new THREE.Vector3())
  const fitted=boxCameraDistance(size,direction,camera.fov,camera.aspect,padding)
  const sceneSize=assemblyBounds?.getSize(new THREE.Vector3())??size
  const assemblyFit=boxCameraDistance(sceneSize,direction,camera.fov,camera.aspect)
  controls.minDistance=.35
  controls.maxDistance=Math.max(35,assemblyFit*3,fitted*3)
  camera.near=.025
  camera.far=Math.max(120,controls.maxDistance+sceneSize.length()*2)
  camera.updateProjectionMatrix()
  controls.target.copy(center)
  camera.position.copy(center).addScaledVector(direction.clone().normalize(),Math.max(controls.minDistance,Math.min(controls.maxDistance,fitted*cameraZoomRatio)))
  controls.update()
  requestRender()
}

function reframeCurrentView(){
  if(!camera||!controls)return
  const box=cameraFraming.kind==='operation'?operationBounds.get(cameraFraming.part):cameraFraming.kind==='structure'?structureBounds.get(cameraFraming.part):assemblyBounds
  if(!box||box.isEmpty())return
  frameBox(box,camera.position.clone().sub(controls.target).normalize())
}

function resetView() {
  if (!camera || !controls || !THREE) return
  // The asset's burner points along -X, so this presents its front and side.
  const direction = new THREE.Vector3(-1, .52, 1.15).normalize()
  cameraFraming={kind:'assembly'};cameraZoomRatio=1
  if(assemblyBounds&&!assemblyBounds.isEmpty()){frameBox(assemblyBounds,direction);return}
  const aspectAllowance = Math.max(1, 1.25 / camera.aspect)
  if(fitCenter)controls.target.copy(fitCenter)
  else controls.target.set(0, targetHeight, 0)
  camera.position.copy(controls.target).addScaledVector(direction, fitDistance * aspectAllowance)
  controls.update()
  requestRender()
}

function zoom(factor: number) {
  if (!camera || !controls) return
  const offset = camera.position.clone().sub(controls.target)
  const previousLength=offset.length()
  offset.setLength(Math.max(controls.minDistance, Math.min(controls.maxDistance, previousLength * factor)))
  cameraZoomRatio*=offset.length()/previousLength
  camera.position.copy(controls.target).add(offset)
  controls.update()
  requestRender()
}

function rotate(horizontal: number, vertical = 0) {
  if (!camera || !controls || !THREE) return
  const offset = camera.position.clone().sub(controls.target)
  const spherical = new THREE.Spherical().setFromVector3(offset)
  spherical.theta += horizontal
  spherical.phi = Math.max(controls.minPolarAngle, Math.min(controls.maxPolarAngle, spherical.phi + vertical))
  camera.position.copy(controls.target).add(offset.setFromSpherical(spherical))
  controls.update()
  requestRender()
}

function keyDown(event: KeyboardEvent) {
  const keys: Record<string, () => void> = {
    ArrowLeft: () => rotate(-.15), ArrowRight: () => rotate(.15),
    ArrowUp: () => rotate(0, -.1), ArrowDown: () => rotate(0, .1),
    '+': () => zoom(.85), '=': () => zoom(.85), '-': () => zoom(1.18), Home: resetView,
  }
  if (keys[event.key]) { event.preventDefault(); keys[event.key]() }
}

function objectPart(object: Three.Object3D): ScenePart | undefined {
  const structural=objectStructure(object)
  if(structural){const operation=structureOperation(structural);if(operation)return operation}
  let current: Three.Object3D | null = object
  while (current && current !== model) {
    const found = sceneParts.find(key => partGroups[key].some(name => current!.name === name || current!.name.startsWith(`${name}_`)))
    if (found) return found
    current = current.parent
  }
}

function objectStructure(object:Three.Object3D):StructurePart|undefined {
  let current:Three.Object3D|null=object
  while(current&&current!==model){
    const found=structureForName(typeof current.userData.assemblyGroup==='string'?current.userData.assemblyGroup:current.name)
    if(found)return found
    current=current.parent
  }
}

function actuallyVisible(object:Three.Object3D):boolean {
  let current:Three.Object3D|null=object
  while(current){if(!current.visible)return false;current=current.parent}
  return true
}

function selectStructure(value:StructurePart,source:'mesh'|'button'){
  structurePart.value=value;selectionSource.value=source
}

function refreshPartBounds(){
  if(!model||!THREE)return
  model.updateWorldMatrix(true,true)
  partCenters.clear();operationBounds.clear();structureCenters.clear();structureBounds.clear()
  const operationBoxes=operationBounds,visibleBounds=new THREE.Box3()
  model.traverse(object=>{
    if(!(object as Three.Mesh).isMesh||!actuallyVisible(object))return
    const box=new THREE!.Box3().setFromObject(object)
    visibleBounds.union(box)
    const structural=objectStructure(object),operation=objectPart(object)
    if(structural){if(!structureBounds.has(structural))structureBounds.set(structural,new THREE!.Box3());structureBounds.get(structural)!.union(box)}
    if(operation){if(!operationBoxes.has(operation))operationBoxes.set(operation,new THREE!.Box3());operationBoxes.get(operation)!.union(box)}
  })
  operationBoxes.forEach((box,key)=>{if(!box.isEmpty())partCenters.set(key,box.getCenter(new THREE!.Vector3()))})
  structureBounds.forEach((box,key)=>{if(!box.isEmpty())structureCenters.set(key,box.getCenter(new THREE!.Vector3()))})
  if(!visibleBounds.isEmpty()){
    assemblyBounds=visibleBounds.clone()
    fitCenter=visibleBounds.getCenter(new THREE.Vector3())
    const size=visibleBounds.getSize(new THREE.Vector3())
    fitDistance=Math.max(9,size.length()*1.32)
  }
}

function applyStructureLayout(frameAssembly=false){
  if(!model)return
  const ratio=explode.value/100
  assemblyRoots.forEach(item=>{
    item.object.position.copy(item.position)
    item.object.position.x+=item.offset[0]*ratio
    item.object.position.y+=item.offset[1]*ratio
    item.object.position.z+=item.offset[2]*ratio
    item.object.visible=structureVisible[item.part]
  })
  refreshPartBounds()
  if(frameAssembly&&camera&&controls&&fitCenter){
    const direction=camera.position.clone().sub(controls.target).normalize()
    cameraFraming={kind:'assembly'};cameraZoomRatio=1
    if(assemblyBounds)frameBox(assemblyBounds,direction)
  }
  updateHighlight();requestRender()
}

function setAssemblyMode(mode:'assembled'|'cutaway'|'exploded'){
  assemblyMode.value=mode;explode.value=mode==='exploded'?75:0
  structureDefinitions.forEach(group=>{structureVisible[group.id]=!(mode==='cutaway'&&'cover' in group&&group.cover)})
  applyStructureLayout(true)
}
function setExplosion(event:Event){
  const value=Number((event.target as HTMLInputElement).value)
  explode.value=Number.isFinite(value)?Math.max(0,Math.min(100,value)):0
  assemblyMode.value=structureGroups.value.every(group=>structureVisible[group.id])?(explode.value?'exploded':'assembled'):'custom'
  applyStructureLayout(true)
}
function toggleStructure(value:StructurePart,visible:boolean){
  structureVisible[value]=visible;assemblyMode.value='custom';applyStructureLayout()
}
function focusStructure(){
  const center=structureCenters.get(structurePart.value),box=structureBounds.get(structurePart.value)
  if(!center||!box||!controls||!camera||!THREE)return
  const direction=camera.position.clone().sub(controls.target).normalize()
  cameraFraming={kind:'structure',part:structurePart.value};cameraZoomRatio=1
  frameBox(box,direction,1.25)
}

function selectPart(value: ScenePart, source: 'mesh' | 'button' | 'hotspot') {
  part.value = value
  selectionSource.value = source
}

function pointerDown(event: PointerEvent) {
  if (!event.isPrimary || event.button !== 0) { pointerStart = undefined; return }
  pointerStart = { id: event.pointerId, x: event.clientX, y: event.clientY, dragged: false }
}

function pointerMove(event: PointerEvent) {
  if (pointerStart && Math.hypot(event.clientX - pointerStart.x, event.clientY - pointerStart.y) > 5) pointerStart.dragged = true
}

function pointerCancel() { pointerStart = undefined }

function pointerUp(event: PointerEvent) {
  const start = pointerStart
  pointerStart = undefined
  if (!start || start.dragged || start.id !== event.pointerId || !renderer || !camera || !model || !THREE || !raycaster) return
  const bounds = renderer.domElement.getBoundingClientRect()
  if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) return
  raycaster.setFromCamera(new THREE.Vector2((event.clientX - bounds.left) / bounds.width * 2 - 1,
    -(event.clientY - bounds.top) / bounds.height * 2 + 1), camera)
  // The closest visible mesh owns the hit; never select a hidden part through a support or cover.
  const hit = raycaster.intersectObject(model, true).find(intersection=>actuallyVisible(intersection.object))
  if(sceneView.value==='structure'){
    const selectedGroup=hit&&objectStructure(hit.object)
    if(selectedGroup)selectStructure(selectedGroup,'mesh')
  }else{
    const selectedPart = hit && objectPart(hit.object)
    if (selectedPart) selectPart(selectedPart, 'mesh')
  }
}

function projectHotspots() {
  if (!camera) return
  const placed: { x: number, y: number }[] = []
  hotspots.value = sceneParts.map(key => {
    const center = partCenters.get(key)?.clone().project(camera!)
    if (!center) return { part: key, x: 0, y: 0, visible: false }
    const x = Math.max(25, Math.min(viewportWidth - 25, (center.x + 1) / 2 * viewportWidth))
    let y = Math.max(25, Math.min(viewportHeight - 80, (1 - center.y) / 2 * viewportHeight))
    // Separate labels in screen space; the numbered component buttons remain an
    // equivalent keyboard route even when the part is behind the vessel.
    for (let attempt = 0; attempt < 4 && placed.some(point => Math.hypot(x - point.x, y - point.y) < 48); attempt++) {
      y = Math.max(25, Math.min(viewportHeight - 80, y + (y > viewportHeight / 2 ? -48 : 48)))
    }
    placed.push({ x, y })
    return { part: key, x, y, visible: center.z > -1 && center.z < 1 }
  })
}

function focusPart() {
  const center = partCenters.get(part.value)
  const box=operationBounds.get(part.value)
  if (!center || !controls || !camera || !THREE) return
  const direction = new THREE.Vector3(part.value === 'steam' ? .55 : -1, .65, 1.3).normalize()
  cameraFraming={kind:'operation',part:part.value};cameraZoomRatio=1
  if(box){frameBox(box,direction,1.25);return}
  controls.target.copy(center)
  camera.position.copy(center).addScaledVector(direction, Math.min(20, 8 * Math.max(1, 1 / camera.aspect)))
  controls.update()
  requestRender()
}

function updateHighlight() {
  highlightMaterials.forEach(item => {
    item.material.emissive.copy(item.color)
    item.material.emissiveIntensity = item.intensity
    if (sceneView.value==='structure'?item.structure===structurePart.value:item.part === part.value) {
      item.material.emissive.set('#2f6fd6')
      item.material.emissiveIntensity = .27
    }
  })
  requestRender()
}

function updateState() {
  if (!THREE) return
  const color = available.value === null ? '#94a3b8' : limited.value ? '#e9ae65' : '#3dbe8b'
  indicators.forEach(material => {
    material.color.set(color)
    material.emissive.set(color)
    // An equipment status lamp only: no invented flame, water level or valve state.
    material.emissiveIntensity = .12 + .42 * Math.max(0, Math.min(1, load.value ?? 0))
  })
  requestRender()
}

function reducedMotionChanged() {
  if (controls) controls.enableDamping = !motionQuery?.matches
  requestRender()
}

function disposeObject(object: Three.Object3D) {
  const geometries = new Set<Three.BufferGeometry>()
  const materials = new Set<Three.Material>()
  const textures = new Set<Three.Texture>()
  object.traverse(child => {
    const mesh = child as Three.Mesh
    if (mesh.geometry) geometries.add(mesh.geometry)
    if (mesh.material) {
      const list = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      list.forEach(material => {
        materials.add(material)
        Object.values(material).forEach(value => { if (value?.isTexture) textures.add(value) })
      })
    }
  })
  textures.forEach(texture => {
    const image = texture.source?.data
    if (typeof ImageBitmap !== 'undefined' && image instanceof ImageBitmap) image.close()
    texture.dispose()
  })
  materials.forEach(material => material.dispose())
  geometries.forEach(geometry => geometry.dispose())
}

function disposeGraphics() {
  suspendRender()
  controls?.removeEventListener('change', requestRender)
  controls?.dispose()
  controls = undefined
  if (renderer) {
    renderer.domElement.removeEventListener('webglcontextlost', contextLost)
    renderer.domElement.removeEventListener('keydown', keyDown)
    renderer.domElement.removeEventListener('pointerdown', pointerDown)
    renderer.domElement.removeEventListener('pointermove', pointerMove)
    renderer.domElement.removeEventListener('pointerup', pointerUp)
    renderer.domElement.removeEventListener('pointercancel', pointerCancel)
  }
  if (scene) { scene.environment = null; disposeObject(scene); scene.clear() }
  keyLight?.shadow.dispose()
  environment?.dispose()
  environment = undefined
  renderer?.dispose()
  renderer?.forceContextLoss()
  renderer?.domElement.remove()
  renderer = undefined
  scene = undefined
  camera = undefined
  model = undefined
  indicators = []
  highlightMaterials.length = 0
  originalMaterials.forEach(material => material.dispose())
  originalMaterials.clear()
  partCenters.clear();operationBounds.clear();assemblyBounds=undefined
  structureCenters.clear();structureBounds.clear();assemblyRoots.length=0;structurePresent.value=[];fitCenter=undefined
  hotspots.value = []
  raycaster = undefined
}

function fail(error: unknown) {
  if (disposed || failed.value) return
  failed.value = true
  loading.value = false
  disposeGraphics()
  emit('error', error instanceof Error ? error.message : String(error))
}

function contextLost(event: Event) {
  event.preventDefault()
  fail(new Error('WebGL context lost'))
}

async function initialize() {
  try {
    const [three, { OrbitControls: Controls }, { GLTFLoader }, { RoomEnvironment }] = await Promise.all([
      import('three'), import('three/addons/controls/OrbitControls.js'),
      import('three/addons/loaders/GLTFLoader.js'), import('three/addons/environments/RoomEnvironment.js'),
    ])
    if (disposed || !host.value) return
    THREE = three
    scene = new three.Scene()
    renderer = new three.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' })
    renderer.setClearColor(0x000000, 0)
    renderer.outputColorSpace = three.SRGBColorSpace
    renderer.toneMapping = three.ACESFilmicToneMapping
    renderer.toneMappingExposure = 1.05
    renderer.shadowMap.enabled = true
    renderer.shadowMap.type = three.PCFShadowMap
    const canvas = renderer.domElement
    canvas.className = 'boiler-webgl-canvas'
    canvas.tabIndex = 0
    canvas.setAttribute('role', 'group')
    canvas.setAttribute('aria-describedby', instructionsId)
    canvas.addEventListener('webglcontextlost', contextLost)
    canvas.addEventListener('keydown', keyDown)
    canvas.addEventListener('pointerdown', pointerDown)
    canvas.addEventListener('pointermove', pointerMove)
    canvas.addEventListener('pointerup', pointerUp)
    canvas.addEventListener('pointercancel', pointerCancel)
    raycaster = new three.Raycaster()
    host.value.appendChild(canvas)
    camera = new three.PerspectiveCamera(34, 1, .025, 120)
    controls = new Controls(camera, canvas)
    controls.enablePan = false
    controls.enableDamping = !motionQuery?.matches
    controls.dampingFactor = .09
    controls.minPolarAngle = .22
    controls.maxPolarAngle = Math.PI / 2 - .025
    controls.minDistance = .35
    controls.maxDistance = 60
    controls.addEventListener('change', requestRender)

    // A generated studio environment gives metal readable reflections offline.
    const room = new RoomEnvironment()
    const pmrem = new three.PMREMGenerator(renderer)
    environment = pmrem.fromScene(room, .06)
    scene.environment = environment.texture
    scene.environmentIntensity = .8
    room.dispose()
    pmrem.dispose()
    scene.add(new three.HemisphereLight(0xe4f2ff, 0x263340, 2.1))
    keyLight = new three.DirectionalLight(0xfff2dc, 3.4)
    keyLight.position.set(-4, 9, 6)
    keyLight.castShadow = true
    keyLight.shadow.mapSize.set(2048, 2048)
    keyLight.shadow.camera.left = -7
    keyLight.shadow.camera.right = 7
    keyLight.shadow.camera.top = 7
    keyLight.shadow.camera.bottom = -7
    keyLight.shadow.camera.near = .5
    keyLight.shadow.camera.far = 30
    keyLight.shadow.normalBias = .025
    keyLight.shadow.bias = -.0001
    scene.add(keyLight)
    const rim = new three.DirectionalLight(0x87c9ff, 1.6)
    rim.position.set(4, 5, -6)
    scene.add(rim)
    const ground = new three.Mesh(new three.PlaneGeometry(40, 40), new three.ShadowMaterial({
      color: 0x03090e, opacity: .32,
    }))
    ground.rotation.x = -Math.PI / 2
    ground.position.y = -.035
    ground.receiveShadow = true
    scene.add(ground)

    resizeObserver = new ResizeObserver(resize)
    resizeObserver.observe(host.value)
    intersectionObserver = new IntersectionObserver(entries => {
      inView = entries[0]?.isIntersecting ?? true
      visibilityChanged()
    })
    intersectionObserver.observe(host.value)
    resize()

    // The GLB is a Vite asset with embedded materials. Fetch is abortable on unmount.
    const response = await fetch(boilerUrl, { signal: loadAbort.signal })
    if (!response.ok) throw new Error(`3D asset request failed (${response.status})`)
    const buffer = await response.arrayBuffer()
    if (disposed) return
    const gltf = await new GLTFLoader().parseAsync(buffer, '')
    if (disposed || failed.value) { disposeObject(gltf.scene); return }
    model = gltf.scene
    const rawBounds = new three.Box3().setFromObject(model)
    const rawSize = rawBounds.getSize(new three.Vector3())
    const largestDimension = Math.max(rawSize.x, rawSize.y, rawSize.z)
    if (!(largestDimension > 0)) throw new Error('3D asset has no visible geometry')
    model.scale.multiplyScalar(6.4 / largestDimension)
    const bounds = new three.Box3().setFromObject(model)
    const center = bounds.getCenter(new three.Vector3())
    model.position.add(new three.Vector3(-center.x, -bounds.min.y, -center.z))
    const size = bounds.getSize(new three.Vector3())
    targetHeight = size.y * .47
    fitDistance = Math.max(10, size.length() * 1.32)
    model.traverse(object=>{
      const group=structureForName(typeof object.userData.assemblyGroup==='string'?object.userData.assemblyGroup:object.name)
      if(!group||object.parent&&objectStructure(object.parent)===group)return
      const definition=structureDefinitions.find(item=>item.id===group)!
      assemblyRoots.push({object,part:group,position:object.position.clone(),offset:explosionVector(object.userData.explode,definition.offset)})
    })
    structurePresent.value=structureDefinitions.filter(group=>assemblyRoots.some(root=>root.part===group.id)).map(group=>group.id)
    if(!structurePresent.value.includes(structurePart.value)&&structurePresent.value.length)structurePart.value=structurePresent.value[0]!
    const clonedMaterials = new Map<string, Three.MeshStandardMaterial>()
    model.traverse(object => {
      const mesh = object as Three.Mesh
      if (!mesh.isMesh) return
      mesh.castShadow = true
      mesh.receiveShadow = true
      const component = objectPart(mesh)
      const structural=objectStructure(mesh)
      const originals = Array.isArray(mesh.material) ? mesh.material : [mesh.material]
      const materials = originals.map(original => {
        const standard = original as Three.MeshStandardMaterial
        if (!(component||structural) || !standard.isMeshStandardMaterial || original.name.includes('BurnerIndicator')) return original
        const key = `${component??''}:${structural??''}:${original.uuid}`
        if (!clonedMaterials.has(key)) {
          const clone = standard.clone()
          clonedMaterials.set(key, clone)
          originalMaterials.add(original)
          highlightMaterials.push({ part: component, structure:structural, material: clone, color: clone.emissive.clone(), intensity: clone.emissiveIntensity })
        }
        return clonedMaterials.get(key)!
      })
      mesh.material = Array.isArray(mesh.material) ? materials : materials[0]!
      materials.forEach(material => {
        if ((material as Three.MeshStandardMaterial).isMeshStandardMaterial
          && (mesh.name.includes('BurnerIndicator') || material.name.includes('BurnerIndicator'))) {
          indicators.push(material as Three.MeshStandardMaterial)
        }
      })
    })
    scene!.add(model)
    model.updateWorldMatrix(true, true)
    refreshPartBounds()
    resetView()
    updateHighlight()
    updateState()
    updateAccessibility()
    loading.value = false
    emit('ready')
    visibilityChanged()
  } catch (error) {
    if (!disposed) fail(error)
  }
}

function updateAccessibility() {
  renderer?.domElement.setAttribute('aria-label', `${copy.value.detail} · ${boilerId.value}. ${copy.value.keyboard}`)
}

watch(() => props.selected, () => { resetView(); updateState(); updateAccessibility() })
watch([load, available], updateState)
watch(part, updateHighlight)
watch([structurePart,sceneView],updateHighlight)
watch(() => props.locale, updateAccessibility)
watch(() => props.active, visibilityChanged)

onMounted(() => {
  motionQuery = window.matchMedia('(prefers-reduced-motion: reduce)')
  motionQuery.addEventListener('change', reducedMotionChanged)
  document.addEventListener('visibilitychange', visibilityChanged)
  initialize()
})

onBeforeUnmount(() => {
  disposed = true
  loadAbort.abort()
  resizeObserver?.disconnect()
  intersectionObserver?.disconnect()
  motionQuery?.removeEventListener('change', reducedMotionChanged)
  document.removeEventListener('visibilitychange', visibilityChanged)
  disposeGraphics()
})

defineExpose({ resetView })
</script>

<template>
  <div class="boiler-scene-3d" :class="{ 'is-limited': limited, 'is-unknown': available === null }"
    :data-part="part" :data-selection-source="selectionSource" :data-scene-view-mode="sceneView" :data-assembly-mode="assemblyMode" :data-explode="explode" :data-structure-part="structurePart" :data-visible-groups="visibleGroupIds" :aria-busy="loading">
    <div class="scene-3d-heading">
      <div><strong>{{ boilerId }} <span>· {{ copy.boiler }} {{ selected + 1 }}</span></strong><small>{{ referenceModel ? structureLabels.reference : labels.scope }}</small></div>
      <span class="scene-3d-status"><i />{{ status }}</span>
    </div>
    <div class="scene-3d-view-switch" role="group" :aria-label="structureLabels.view"><button type="button" data-scene-view="readings" :aria-pressed="sceneView==='readings'" @click="sceneView='readings'">{{structureLabels.readings}}</button><button type="button" data-scene-view="structure" :aria-pressed="sceneView==='structure'" @click="sceneView='structure'">{{structureLabels.structure}}</button></div>
    <p v-show="sceneView==='readings'" class="scene-3d-flow">{{ labels.flowHint }}</p>
    <div v-show="sceneView==='readings'" class="scene-3d-parts" role="group" :aria-label="labels.selectHint">
      <button v-for="(key, index) in sceneParts" :key="key" type="button" :data-scene-part="key"
        :aria-pressed="part === key" @click="selectPart(key, 'button')"><span>{{ index + 1 }}</span>{{ labels.parts[key] }}</button>
    </div>
    <div v-show="sceneView==='structure'" class="scene-structure-controls">
      <div class="scene-structure-presets" role="group" :aria-label="structureLabels.structure"><button v-for="mode in (['assembled','cutaway','exploded'] as const)" :key="mode" type="button" :data-structure-mode="mode" :aria-pressed="assemblyMode===mode" :disabled="loading||failed||!structureGroups.length" @click="setAssemblyMode(mode)">{{structureLabels[mode]}}</button><button type="button" data-structure-reset :disabled="loading||failed" @click="setAssemblyMode('assembled');resetView()">{{structureLabels.restore}}</button></div>
      <div class="scene-structure-range"><label :for="`${instructionsId}-explode`">{{structureLabels.separation}}</label><input :id="`${instructionsId}-explode`" data-structure-explode type="range" min="0" max="100" step="1" :value="explode" :aria-valuetext="`${explode}%`" :disabled="loading||failed||!structureGroups.length" @input="setExplosion"/><output :for="`${instructionsId}-explode`">{{explode}}%</output></div>
    </div>
    <div class="scene-3d-stage" :class="{'structure-stage':sceneView==='structure'}">
      <div ref="host" class="scene-3d-viewport" />
      <template v-if="!loading && !failed">
        <button v-for="spot in hotspots" v-show="spot.visible&&sceneView==='readings'" :key="spot.part" type="button"
          class="scene-3d-hotspot" :data-scene-hotspot="spot.part" :aria-pressed="part === spot.part"
          :aria-label="`${labels.hotspot}: ${labels.parts[spot.part]}`" :title="labels.parts[spot.part]"
          :style="{ left: `${spot.x}px`, top: `${spot.y}px` }" @click="selectPart(spot.part, 'hotspot')">
          <span>{{ sceneParts.indexOf(spot.part) + 1 }}</span>
        </button>
      </template>
      <div v-if="loading" class="scene-3d-cover" role="status"><span class="scene-3d-spinner" /><span>{{ copy.loading }}</span></div>
      <div v-if="failed" class="scene-3d-cover scene-3d-error" role="alert"><strong>{{ copy.unavailable }}</strong><span>{{ copy.errorHint }}</span><button type="button" @click="emit('fallback')">{{ copy.fallback }}</button></div>
    </div>
    <div v-if="!loading&&!failed" class="scene-3d-tools" role="group" :aria-label="copy.interaction">
      <span>{{copy.interaction}}</span>
      <button type="button" :title="copy.rotateLeft" :aria-label="copy.rotateLeft" @click="rotate(-.3)">↶</button>
      <button type="button" :title="copy.rotateRight" :aria-label="copy.rotateRight" @click="rotate(.3)">↷</button>
      <button type="button" :title="copy.zoomIn" :aria-label="copy.zoomIn" @click="zoom(.85)">+</button>
      <button type="button" :title="copy.zoomOut" :aria-label="copy.zoomOut" @click="zoom(1.18)">−</button>
      <button type="button" :title="copy.reset" :aria-label="copy.reset" @click="resetView"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M20 7V3l-3 3a8 8 0 1 0 3 10M20 3h-5" /></svg></button>
    </div>
    <div class="scene-3d-caption"><span>{{ sceneView==='structure'?structureLabels.hint:labels.selectHint }}</span></div>
    <p v-if="referenceModel" class="scene-structure-reference" data-structure-reference>{{structureLabels.boundary}}</p>
    <section v-show="sceneView==='structure'" class="scene-structure-inspector" data-structure-inspector :aria-label="structureLabels.groups">
      <div class="scene-structure-list"><h3>{{structureLabels.groups}} <small>{{structureGroups.filter(group=>structureVisible[group.id]).length}} / {{structureGroups.length}}</small></h3><div class="scene-structure-list-scroll"><div v-for="group in structureGroups" :key="group.id" class="scene-structure-row" :class="{selected:structurePart===group.id,hidden:!structureVisible[group.id]}"><label><input type="checkbox" :data-structure-toggle="group.id" :checked="structureVisible[group.id]" :disabled="loading||failed" :aria-label="`${structureLabels.show}: ${structureLabels.parts[group.id].name}`" @change="toggleStructure(group.id,($event.target as HTMLInputElement).checked)"/></label><button type="button" :data-structure-group="group.id" :aria-pressed="structurePart===group.id" :disabled="loading||failed" @click="selectStructure(group.id,'button')">{{structureLabels.parts[group.id].name}}</button></div><p v-if="!structureGroups.length" class="scene-structure-empty">{{structureLabels.noGroups}}</p></div></div>
      <div class="scene-structure-description"><span>{{structureLabels.selection}}</span><h3>{{selectedStructureCopy.name}}</h3><p>{{selectedStructureCopy.description}}</p><button type="button" data-structure-focus :disabled="loading||failed||!structurePresent.includes(structurePart)||!structureVisible[structurePart]" @click="focusStructure">{{structureLabels.focus}} <span aria-hidden="true">⌖</span></button><p v-if="!structureVisible[structurePart]" class="scene-structure-hidden" role="status">{{structureLabels.hidden}}</p><p class="scene-structure-boundary">{{structureLabels.disassembly}}</p></div>
    </section>
    <section v-show="sceneView==='readings'" class="scene-3d-inspector" data-scene-inspector :aria-label="inspection.title">
      <div class="scene-3d-inspector-head">
        <div><h3>{{ inspection.title }}</h3><p>{{ inspection.description }}</p></div>
        <button data-scene-focus type="button" :disabled="loading || failed" @click="focusPart">{{ labels.focus }} <span aria-hidden="true">⌖</span></button>
      </div>
      <div class="scene-3d-frame">
        <span>{{ labels.readings }} · <b>{{ format(minute, 0) }} {{ labels.minute }}</b> · {{ running ? labels.playing : labels.paused }}</span>
        <div><button data-scene-previous type="button" :disabled="!(frame && frame > 0)" :title="labels.previousStep" :aria-label="labels.previousStep" @click="emit('seek', (frame ?? 0) - 1)">‹</button>
          <button data-scene-next type="button" :disabled="frame == null || frame >= (frameCount ?? 0) - 1" :title="labels.nextFrame" :aria-label="labels.nextFrame" @click="emit('seek', (frame ?? 0) + 1)">›</button></div>
      </div>
      <div class="scene-3d-readings" :class="{ 'four-metrics': inspection.metrics.length === 4 }">
        <div v-for="metric in inspection.metrics" :key="metric.key" :data-scene-metric="metric.key">
          <span>{{ metric.label }}</span><div><b>{{ format(metric.value, metric.digits, metric.signed) }}</b><small>{{ metric.unit }}</small></div>
        </div>
      </div>
      <div class="scene-3d-principle"><div><strong>{{ labels.principle }}</strong><button data-scene-method type="button" @click="emit('method', inspection.method)">{{ labels.method }} <span aria-hidden="true">↗</span></button></div>
        <p>{{ inspection.principle }}</p><code>{{ inspection.formula }}</code><p class="scene-3d-note">{{ inspection.note }}</p>
      </div>
    </section>
    <div v-show="sceneView==='readings'" class="scene-3d-event-summary" :class="{ 'has-alert': currentAlerts.length }">
      <span>{{ labels.currentState }}</span><b>{{ currentState }}</b>
    </div>
    <div v-show="sceneView==='readings'" class="scene-3d-events">
      <div><span>{{ labels.stationEvents }}</span><button data-scene-all-events type="button" @click="emit('events')">{{ labels.allEvents }} <span aria-hidden="true">→</span></button></div>
      <div v-if="nearbyEvents.length" class="scene-3d-event-links"><button v-for="event in nearbyEvents" :key="`${event.key}-${event.frame}`"
        type="button" :data-scene-event="event.frame" :aria-label="`${labels.eventJump}: ${event.label}, ${format(event.minute, 0)} ${labels.minute}`" @click="emit('seek', event.frame)"><span>{{ event.label }}</span><b>{{ format(event.minute, 0) }} {{ labels.minute }}</b></button></div>
    </div>
    <p :id="instructionsId" class="scene-3d-sr">{{ labels.selectHint }} {{ copy.keyboard }}</p>
  </div>
</template>

<style scoped>
.boiler-scene-3d { position: relative; isolation: isolate; width: 100%; overflow: hidden; border: 1px solid #3f4144; border-radius: 8px; background: #1f2124; color: #eeeff1; }
.boiler-scene-3d button { min-height: 44px; cursor: pointer; font: inherit; color: inherit; }
.boiler-scene-3d button:disabled { opacity: .4; cursor: default; }
.boiler-scene-3d button:focus-visible { outline: 2px solid #8cb1e9; outline-offset: -3px; }
.scene-3d-heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 16px 8px; }
.scene-3d-heading strong { display: block; font-size: 17px; }
.scene-3d-heading strong span { color: #cbcdd0; font-size: 13px; font-weight:500; }
.scene-3d-heading small { display: block; margin-top: 4px; color: #babcbf; font-size:12px; }
.scene-3d-status { display: inline-flex; align-items: center; gap: 6px; color: #94b4e5; font-size: 12px; padding: 6px 9px; border: 1px solid #538bde40; border-radius: 5px; }
.scene-3d-status i { width: 6px; height: 6px; border-radius: 50%; background: currentColor; flex-shrink: 0; }
.is-limited .scene-3d-status { color: #efbd7c; border-color: #efb86f50; }
.is-unknown .scene-3d-status { color: #c5c6c9; border-color: #828487; }
.scene-3d-flow { margin: 0; padding: 5px 16px 14px; color: #c3c5c8; font-size: 12px; line-height: 1.5; }
.scene-3d-parts { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 1px; padding: 1px; background: #414347; }
.scene-3d-parts button { display: flex; align-items: center; justify-content: center; gap: 7px; border: 0; padding: 9px 8px; background: #27292d; font-size: 12px; line-height: 1.4; text-align: left; }
.scene-3d-parts button > span { display: grid; place-items: center; width: 21px; height: 21px; flex-shrink: 0; border: 1px solid #7a8da9; border-radius: 50%; font-size:12px; }
.scene-3d-parts button[aria-pressed="true"] { background: #243753; color: #c5dbfc; box-shadow: inset 0 -2px #8cb1e9; }
.scene-3d-parts button:hover { background: #434549; }
.scene-3d-stage { position: relative; height: 340px; background:#3a3c40; }
.scene-3d-viewport { position: absolute; inset: 0; }
.scene-3d-viewport :deep(canvas) { display: block; width: 100%; height: 100%; touch-action: none; outline: none; }
.scene-3d-viewport :deep(canvas:focus-visible) { outline: 2px solid #538bde; outline-offset: -3px; }
.scene-3d-hotspot { position: absolute; transform: translate(-50%, -50%); width: 44px; height: 44px; display: grid; place-items: center; border: 0; background: transparent; padding: 0; }
.scene-3d-hotspot span { display: grid; place-items: center; width: 29px; height: 29px; background: #1e2024ed; color: #d9e5f6; border: 1px solid #a3b8d8; border-radius: 50%; font-size: 13px; font-weight:700; box-shadow: 0 2px 9px #0d0f12; }
.scene-3d-hotspot[aria-pressed="true"] span { background: #a5c3f0; color: #122137; border-color: #dce9fd; box-shadow: 0 0 0 4px #739edf30; }
.scene-3d-hotspot:hover span { border-width: 2px; }
.scene-3d-tools { display: flex; align-items:center; justify-content:flex-end; gap:4px; padding:4px 12px; border-top:1px solid #414347; border-bottom:1px solid #414347; background:#202226; } .scene-3d-tools > span { margin-right:auto; color:#b5b7ba; font-size:12px; padding-left:4px; }
.scene-3d-tools button { display: inline-flex; align-items: center; justify-content: center; width: 44px; height: 44px; border: 0; border-radius: 4px; background: transparent; color: #dadce0; font-size: 21px; }
.scene-3d-tools button:hover { background: #538bde19; color: #8ab0ea; }
.scene-3d-cover { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; gap: 10px; background: #1b1d20ea; color: #c7c9cc; font-size: 12px; }
.scene-3d-spinner { width: 17px; height: 17px; border: 2px solid #538bde33; border-top-color: #538bde; border-radius: 50%; animation: scene3d-spin .9s linear infinite; }
.scene-3d-error { flex-direction: column; gap: 9px; padding: 20px; text-align: center; }
.scene-3d-error strong { color: #ebc08b; }
.scene-3d-error button { margin-top: 6px; padding: 8px 12px; border: 1px solid #538bde55; border-radius: 5px; background: #538bde11; color: #a6c4f0; cursor: pointer; }
.scene-3d-caption { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 5px 16px; padding: 9px 14px; color: #c0c2c6; font-size:12px; line-height: 1.6; border-bottom: 1px solid #404246; }
.scene-3d-inspector { padding: 16px; }
.scene-3d-inspector-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; }
.scene-3d-inspector h3 { margin: 0; color: #e3eefe; font-size: 16px; }
.scene-3d-inspector-head p { margin: 5px 0 0; color: #c8cace; font-size: 12px; line-height: 1.6; }
.scene-3d-inspector-head button { flex-shrink: 0; border: 1px solid #70829c; border-radius: 5px; background: #343639; padding: 6px 10px; font-size: 12px; }
.scene-3d-frame { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin: 8px 0; color: #c9cbcf; font-size:12px; }
.scene-3d-frame > div { display: flex; gap: 4px; }
.scene-3d-frame button { width: 44px; border: 1px solid #515356; border-radius: 4px; background: #2a2c30; font-size: 22px; }
.scene-3d-readings { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.scene-3d-readings.four-metrics { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.scene-3d-readings > div { background: #2c2e32; border: 1px solid #47494d; border-radius: 5px; padding: 10px; }
.scene-3d-readings > div > span { display: block; min-height: 18px; color: #ced0d3; font-size:12px; line-height: 1.5; }
.scene-3d-readings > div > div { display: flex; align-items: baseline; gap: 5px; flex-wrap: wrap; margin-top: 6px; }
.scene-3d-readings b { color: #f5f6f9; font-size: 20px; font-weight:600; font-variant-numeric: tabular-nums; }
.scene-3d-readings small { color: #c8cace; font-size:12px; }
.scene-3d-principle { margin-top: 14px; padding-top: 8px; border-top: 1px solid #434548; }
.scene-3d-principle > div { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.scene-3d-principle strong { font-size: 12px; }
.scene-3d-principle button, .scene-3d-events > div:first-child > button { background: transparent; border: 0; padding: 4px 0 4px 8px; color: #9cbbe9; font-size: 12px; text-align: right; }
.scene-3d-principle p { margin: 0 0 8px; color: #ccced1; font-size: 12px; line-height: 1.65; }
.scene-3d-principle code { display: block; padding: 10px 12px; background: #1a1c20; border-left: 2px solid #7698cb; border-radius: 3px; color: #c3d5f0; font-size: 13px; white-space: normal; overflow-wrap: anywhere; line-height: 1.65; }
.scene-3d-principle .scene-3d-note { margin: 9px 0 0; color: #bbbdc0; font-size:12px; }
.scene-3d-event-summary { display: flex; gap: 8px 12px; padding: 11px 16px; border-top: 1px solid #494b4f; font-size: 12px; line-height: 1.6; background: #282a2d; }
.scene-3d-event-summary > span { flex-shrink: 0; color: #c5c7ca; }
.scene-3d-event-summary b { font-weight:500; }
.scene-3d-event-summary.has-alert b { color: #f1c78f; }
.scene-3d-events { padding: 0 16px 12px; }
.scene-3d-events > div:first-child { display: flex; align-items: center; justify-content: space-between; gap: 12px; font-size:12px; color: #c5c7ca; }
.scene-3d-event-links { display: flex; flex-wrap: wrap; gap: 6px; }
.scene-3d-event-links button { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 1px solid #5c5e61; border-radius: 5px; background: #2e3034; color: #dfd9c7; font-size:12px; text-align: left; }
.scene-3d-event-links b { color: #e0b982; white-space: nowrap; font-weight:500; }
.scene-3d-sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.scene-3d-view-switch{display:flex;gap:4px;padding:8px 16px 12px;border-bottom:1px solid #414347}.scene-3d-view-switch button{min-width:118px;padding:8px 14px;border:1px solid #535559;border-radius:5px;background:#2a2c2f;color:#bec0c3;font-size:12px}.scene-3d-view-switch button[aria-pressed=true]{border-color:#839dc3;background:#293e5e;color:#eaecf0}.scene-structure-controls{padding:12px 16px;border-bottom:1px solid #47494d;background:#25272a}.scene-structure-presets{display:flex;gap:6px;flex-wrap:wrap}.scene-structure-presets button{padding:8px 12px;border:1px solid #57595d;border-radius:4px;background:#303235;font-size:12px}.scene-structure-presets button[aria-pressed=true]{background:#31486a;border-color:#8ea7cd;color:#e9eaed}.scene-structure-presets button:last-child{margin-left:auto;background:transparent;color:#b7b9bd}.scene-structure-range{display:flex;align-items:center;gap:14px;margin-top:12px}.scene-structure-range label{font-size:12px;color:#c0c2c5;flex-shrink:0}.scene-structure-range input{flex:1;min-width:40px;height:30px;accent-color:#8da5ca;cursor:pointer}.scene-structure-range output{min-width:42px;text-align:right;font-size:12px;color:#d8dade;font-variant-numeric:tabular-nums}.scene-3d-stage.structure-stage{height:480px}.scene-structure-reference{padding:10px 16px;margin:0;border-bottom:1px solid #434548;background:#25272a;color:#a8aaad;font-size:12px;line-height:1.7}.scene-structure-inspector{display:grid;grid-template-columns:minmax(240px,.85fr) minmax(0,1.15fr);gap:22px;padding:18px 16px 20px}.scene-structure-list{min-width:0}.scene-structure-list h3{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin:0 0 10px;font-size:13px;color:#d1d3d6;font-weight:500}.scene-structure-list h3 small{color:#8c9fbb;font-size:12px;font-weight:400}.scene-structure-list-scroll{max-height:284px;overflow:auto;border:1px solid #4b4d51;border-radius:5px;scrollbar-width:thin;scrollbar-color:#506482 #202225}.scene-structure-row{display:flex;border-bottom:1px solid #3e4044;background:#27292d;min-height:44px;align-items:stretch}.scene-structure-row:last-child{border-bottom:0}.scene-structure-row.selected{background:#293d5c;box-shadow:inset 3px 0 #97aed1}.scene-structure-row>label{display:flex;align-items:center;justify-content:center;width:44px;flex-shrink:0;cursor:pointer}.scene-structure-row input{width:16px;height:16px;accent-color:#a4b9d8;cursor:pointer}.scene-structure-row button{flex:1;min-width:0;background:transparent;border:0;padding:9px 12px 9px 0;text-align:left;font-size:12px;color:#d1d3d6;overflow-wrap:anywhere}.scene-structure-row.hidden button{color:#95979b}.scene-structure-row:hover{background:#3b3d40}.scene-structure-description{min-width:0;padding-top:1px}.scene-structure-description>span{font-size:12px;color:#8ca0bd}.scene-structure-description h3{font-size:19px;color:#e2e4e7;margin:8px 0 11px;font-weight:600}.scene-structure-description p{font-size:13px;color:#bdbfc3;line-height:1.85;margin:0 0 18px}.scene-structure-description button{display:flex;align-items:center;justify-content:space-between;gap:18px;min-width:150px;padding:8px 13px;border:1px solid #60789c;border-radius:4px;background:#283c59;font-size:12px;color:#e1e3e6}.scene-structure-description .scene-structure-hidden{font-size:12px;color:#c4b798;margin:10px 0}.scene-structure-description .scene-structure-boundary{font-size:12px;line-height:1.7;color:#96989c;border-top:1px solid #424447;padding-top:12px;margin:20px 0 0}.scene-structure-empty{font-size:12px;color:#91a3bf;padding:12px;margin:0}.scene-structure-range input:focus-visible,.scene-structure-row input:focus-visible{outline:2px solid #a0b9de;outline-offset:3px}
@keyframes scene3d-spin { to { transform: rotate(360deg); } }
@media (max-width: 600px) {
  .scene-3d-view-switch{padding:8px 12px 10px}.scene-3d-view-switch button{flex:1;min-width:0;font-size:12px}.scene-structure-controls{padding:12px}.scene-structure-presets{gap:5px}.scene-structure-presets button{padding:7px 10px;font-size:12px}.scene-structure-presets button:last-child{margin-left:0}.scene-structure-range{gap:10px}.scene-3d-stage.structure-stage{height:360px}.scene-structure-reference{padding:9px 12px}.scene-structure-inspector{grid-template-columns:minmax(0,1fr);gap:18px;padding:16px 12px}.scene-structure-list-scroll{max-height:222px}.scene-structure-description h3{font-size:17px}.scene-structure-description p{font-size:12px;line-height:1.8}.scene-structure-description .scene-structure-boundary{margin-top:14px}.scene-structure-description button{min-height:44px}.scene-structure-range label{font-size:12px}
  .scene-3d-heading { padding-inline: 12px; align-items: flex-start; }
  .scene-3d-parts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .scene-3d-parts button { justify-content: flex-start; padding-inline: 10px; }
  .scene-3d-stage { height: 300px; }
  .scene-3d-tools { padding:4px 8px; gap:2px; } .scene-3d-tools > span { display:none; }
  .scene-3d-inspector { padding: 12px; }
  .scene-3d-inspector-head { flex-wrap: wrap; }
  .scene-3d-inspector-head button { min-height: 44px; }
  .scene-3d-readings, .scene-3d-readings.four-metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .scene-3d-readings b { font-size: 18px; }
  .scene-3d-frame > span { line-height: 1.6; }
  .scene-3d-event-summary { flex-direction: column; gap: 3px; padding-inline: 12px; }
  .scene-3d-events { padding-inline: 12px; }
}
@media (prefers-reduced-motion: reduce) { .scene-3d-spinner { animation: none; } }
</style>
