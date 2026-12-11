<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,shallowRef,useId,watch} from 'vue'
import type * as Three from 'three'
import type {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import boilerUrl from '../assets/boiler-context.glb?url'
import equipmentUrl from '../assets/plant-equipment.glb?url'
import type {Operations} from '../operations'
import {buildFactoryFleet,loadFactoryLayoutCount,saveFactoryLayoutCount,validFactoryLayoutCount,type FactoryInventory,type FactoryUnit} from '../factory-fleet'
import {buildPlantLayout,PLANT_SYSTEMS,type PlantLayout,type PlantSystem,type PlantEquipment,type Vec3} from '../plant-layout'
import {plantCopy,plantSystemNames,plantEquipmentCopy,type PlantLocale} from './plant-copy'
import {factoryCopy} from './factory-copy'
import {phrase} from '../workbench'

const props=withDefaults(defineProps<{operations:Operations,inventory?:FactoryInventory,locale:PlantLocale,selectedIndex:number,playing:boolean,active?:boolean}>(),{active:true})
const emit=defineEmits<{select:[index:number],inspect:[index:number],fallback:[],ready:[],error:[reason:string]}>()
const c=computed(()=>plantCopy[props.locale]),fc=computed(()=>factoryCopy[props.locale])
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const systemNames=computed(()=>plantSystemNames[props.locale]),equipmentCopy=computed(()=>plantEquipmentCopy[props.locale])
const count=ref(loadFactoryLayoutCount()),customCount=ref(String(count.value)),layoutError=ref('')
const fleet=computed(()=>buildFactoryFleet(props.operations,count.value,props.inventory))
const capacityExceeded=computed(()=>fleet.value.count>100)
const layout=shallowRef<PlantLayout|null>(null)
const selected=ref<{kind:'boiler'|'equipment',id:string}>({kind:'boiler',id:''})
const selectedSystem=ref<PlantSystem|'all'>('all'),showBuilding=ref(true),showPipes=ref(true)
const selectedBoiler=computed(()=>selected.value.kind==='boiler'?fleet.value.units.find(unit=>unit.id===selected.value.id):undefined)
const selectedEquipment=computed(()=>selected.value.kind==='equipment'?layout.value?.equipment.find(unit=>unit.id===selected.value.id):undefined)
const genericName=/^(?:boiler|котел|котёл|锅炉)\s*0*(\d+)$/i
const nameOfBoiler=(unit:FactoryUnit)=>{const match=unit.recordId?genericName.exec(unit.label.trim()):null;return unit.recordId&&!match?unit.label:`${fc.value.boiler} ${String(match?Number(match[1]):unit.index+1).padStart(2,'0')}`}
const nameOfEquipment=(unit:PlantEquipment)=>`${equipmentCopy.value[unit.assetGroup]?.name??unit.assetGroup}${unit.boilerIndex!==undefined?` · ${fc.value.boiler} ${String(unit.boilerIndex+1).padStart(2,'0')}`:''}`
const selectionName=computed(()=>selectedBoiler.value?nameOfBoiler(selectedBoiler.value):selectedEquipment.value?nameOfEquipment(selectedEquipment.value):c.value.none)
const description=computed(()=>selectedEquipment.value?equipmentCopy.value[selectedEquipment.value.assetGroup]?.description??'':selectedBoiler.value?.connected?c.value.gasWarning:selectedBoiler.value?.recordId?c.value.missingRecord:c.value.noRecord)
const format=(value:unknown,digits=1)=>typeof value==='number'&&Number.isFinite(value)?new Intl.NumberFormat({zh:'zh-CN',en:'en-GB',ru:'ru-RU'}[props.locale],{minimumFractionDigits:digits,maximumFractionDigits:digits}).format(value):'—'
const statusOf=(unit:FactoryUnit)=>({producing:fc.value.producing,derated:fc.value.derated,unavailable:fc.value.unavailable,'no-production':fc.value.stopped,missing:fc.value.missing,ambiguous:fc.value.ambiguous,unconfigured:fc.value.disconnected,unknown:fc.value.unknown})[unit.state]
const selectedStatus=computed(()=>selectedBoiler.value?statusOf(selectedBoiler.value):c.value.unconnected)
const selectedState=computed(()=>selectedBoiler.value?.state??'utility')
const uid=`plant-${useId().replace(/[^\w-]/g,'')}`
const host=ref<HTMLDivElement>(),loading=ref(true),failed=ref(false),ready=ref(false),selectionSource=ref('list')
const stage=ref<HTMLDivElement>(),topBar=ref<HTMLDivElement>(),bottomBar=ref<HTMLDivElement>(),detailPanel=ref<HTMLElement>(),selectedTag=ref<HTMLDivElement>()
const touchViewport=ref(false),touchInteraction=ref(false),gestureButton=ref<HTMLButtonElement>()
const renderedBoilers=ref(0),instanceBatches=ref(0)
const visibleSystems=computed(()=>showPipes.value?PLANT_SYSTEMS.join(','):'')
/** Light "clay" palette: same hue per system as before, darkened for a light stage. */
const colors:Record<PlantSystem,string>={gas:'#d4862a',water:'#3a76d6',steam:'#0f9d80',condensate:'#9161cc',flue:'#977e6b',air:'#2aa1c2',blowdown:'#c55a67'}
const ACCENT='#2f6bff',STAGE_BG='#eceff6'
/** Flat, low-metal colours applied to the authored GLB materials (geometry is unchanged). */
const CLAY:Record<string,string>={
  CladdingSatin:'#f3f5f9',EnamelPetrol:'#3d6ff0',FeedwaterBlue:'#5b87ec',FrameGraphite:'#5d6679',GraphiteRecess:'#434a5a',MachinedSteel:'#d9dee8',PressureSteel:'#a1abbe',
  GasYellow:'#f2b43d',ValveRed:'#e2654f',UnmarkedDial:'#ffffff',BurnerIndicator:'#27b98c',
  PlantSteel:'#e9edf4',PlantGraphite:'#5d6679',PlantFlange:'#c9d0dd',FoundationConcrete:'#dde2ec',InstrumentUnmarked:'#ffffff',PlantPetrol:'#3d6ff0',PumpBlue:'#3563de',
  WaterTreatmentGreen:'#36b597',ValveTerracotta:'#e2654f',GasOchre:'#f2b43d',SteamPipe:colors.steam,FeedwaterPipe:colors.water,CondensatePipe:colors.condensate,BlowdownPipe:colors.blowdown,
}
const taggedBoilers=computed(()=>fleet.value.units.filter(unit=>unit.connected))
const tagEls=new Map<string,HTMLElement>()
function setTagRef(id:string,el:unknown){if(el instanceof HTMLElement)tagEls.set(id,el);else tagEls.delete(id)}
const steamFlow=ref<'recorded-relative'|'none'>('none')

let THREE:typeof Three|undefined,scene:Three.Scene|undefined,camera:Three.OrthographicCamera|undefined,renderer:Three.WebGLRenderer|undefined,controls:OrbitControls|undefined
let boilerAsset:Three.Group|undefined,equipmentAsset:Three.Group|undefined,layoutRoot:Three.Group|undefined,buildingRoot:Three.Group|undefined,pipesRoot:Three.Group|undefined
let environment:Three.WebGLRenderTarget|undefined,wholeBounds:Three.Box3|undefined,raycaster:Three.Raycaster|undefined
let keyLight:Three.DirectionalLight|undefined,bracket:any,footprint:Three.Mesh|undefined,flowMesh:Three.InstancedMesh|undefined
let lineKit:{LineSegments2:any,LineSegmentsGeometry:any,LineMaterial:any}|undefined
let resizeObserver:ResizeObserver|undefined,intersectionObserver:IntersectionObserver|undefined,motionQuery:MediaQueryList|undefined,gestureQuery:MediaQueryList|undefined
let idleTimer=0,frameId=0,disposed=false,inView=true,width=0,height=0,manualCamera=false,lastFrame=0,pulseUntil=0
const abort=new AbortController(),geometries=new Set<Three.BufferGeometry>(),materials=new Set<Three.Material>()
const batches:{mesh:Three.InstancedMesh,kind:'boiler'|'equipment',ids:string[],systems:(PlantSystem|null)[]}[]=[]
const pipeBatches:{mesh:Three.InstancedMesh,system:PlantSystem}[]=[]
const entityBounds=new Map<string,Three.Box3>()
const sceneFitPoints:Three.Vector3[]=[]
type FlowPath={points:Three.Vector3[],cumulative:number[],length:number,boilerIndex?:number,phases:number[],travel:number,speed:number,radius:number}
const flowPaths:FlowPath[]=[]
let pointer:{id:number,x:number,y:number,dragged:boolean}|undefined
/** Orthographic frustum half-height at zoom 1 (metres) and a fixed eye distance. */
const VIEW_HALF=30,EYE_DISTANCE=320,DEFAULT_DIRECTION:Vec3=[-1,.95,1.15]
let flight:{start:number,duration:number,fromTarget:Three.Vector3,toTarget:Three.Vector3,fromDir:Three.Vector3,toDir:Three.Vector3,fromZoom:number,toZoom:number}|undefined

watch(()=>`${fleet.value.count}|${fleet.value.units.map(unit=>unit.id).join('|')}`,()=>{
  layout.value=fleet.value.count<=100?buildPlantLayout(fleet.value.count):null
  if(selected.value.kind==='equipment'&&!layout.value?.equipment.some(unit=>unit.id===selected.value.id))selected.value={kind:'boiler',id:fleet.value.units[0]?.id??''}
  if(boilerAsset&&equipmentAsset&&scene){try{rebuildLayout()}catch(error){fail(error)}}
},{immediate:true})
watch(()=>props.selectedIndex,value=>{const unit=fleet.value.units.find(item=>item.sourceIndex===value);if(unit)selected.value={kind:'boiler',id:unit.id}},{immediate:true})
watch(()=>fleet.value.units.map(unit=>unit.id).join('|'),()=>{
  if(selected.value.kind==='boiler'&&!fleet.value.units.some(unit=>unit.id===selected.value.id))selected.value={kind:'boiler',id:(fleet.value.units.find(unit=>unit.sourceIndex===props.selectedIndex)??fleet.value.units[0])?.id??''}
},{immediate:true})
function applyCount(value:unknown){
  if(!validFactoryLayoutCount(value)){layoutError.value=c.value.invalidCount;return}
  const result=saveFactoryLayoutCount(value)
  if(!result.saved){layoutError.value=result.error==='invalid-count'?c.value.invalidCount:c.value.storageError;return}
  count.value=value;customCount.value=String(value);layoutError.value=''
}
function applyCustom(){const value=String(customCount.value??'').trim();applyCount(/^\d+$/.test(value)?Number(value):NaN)}
function selectBoiler(unit:FactoryUnit,source='list'){selected.value={kind:'boiler',id:unit.id};selectionSource.value=source;if(unit.sourceIndex!==null)emit('select',unit.sourceIndex);bringIntoView()}
function selectEquipment(unit:PlantEquipment,source='list'){selected.value={kind:'equipment',id:unit.id};selectionSource.value=source;bringIntoView()}
function inspect(){if(selectedBoiler.value?.sourceIndex!==null&&selectedBoiler.value?.sourceIndex!==undefined)emit('inspect',selectedBoiler.value.sourceIndex)}
function canRender(){return !disposed&&!failed.value&&props.active&&inView&&!document.hidden&&width>0&&height>0&&!!renderer&&!!scene&&!!camera}
function reducedMotion(){return motionQuery?.matches??false}
function flowRunning(){return !!flowMesh&&!reducedMotion()&&actuallyVisible(flowMesh)&&flowPaths.some(path=>path.speed>0)}
function requestRender(){
  if(!canRender()||frameId)return
  frameId=requestAnimationFrame(now=>{
    frameId=0;if(!canRender())return
    const delta=lastFrame?Math.min(.1,(now-lastFrame)/1000):0;lastFrame=now
    stepFlight(now);stepFlow(delta);stepPulse(now)
    const changed=controls?.update()
    try{renderer!.render(scene!,camera!)}catch(error){fail(error);return}
    updateTags()
    if((changed&&controls?.enableDamping)||flight||pulseUntil>now)requestRender()
    else if(flowRunning()){clearTimeout(idleTimer);idleTimer=window.setTimeout(requestRender,30)}
    else lastFrame=0
  })
}
function visibilityChanged(){
  if(controls)controls.enabled=props.active&&!document.hidden&&inView&&(!touchViewport.value||touchInteraction.value)
  if(renderer)renderer.domElement.style.touchAction=touchViewport.value&&!touchInteraction.value?'pan-y':'none'
  if(canRender())requestRender();else{cancelAnimationFrame(frameId);frameId=0;lastFrame=0}
}
function gestureModeChanged(){touchViewport.value=gestureQuery?.matches??false;touchInteraction.value=false;visibilityChanged()}
function toggleTouchInteraction(){touchInteraction.value=!touchInteraction.value;visibilityChanged()}
function routeWheel(event:WheelEvent){if(!event.ctrlKey)event.stopImmediatePropagation();else if(controls?.enabled){manualCamera=true;flight=undefined}}

/* ---------- Orthographic camera framing ---------- */
function aspect(){return width>0&&height>0?width/height:1.6}
function updateFrustum(){if(!camera)return;const ratio=aspect();camera.left=-VIEW_HALF*ratio;camera.right=VIEW_HALF*ratio;camera.top=VIEW_HALF;camera.bottom=-VIEW_HALF;camera.updateProjectionMatrix()}
function currentDirection(){return camera&&controls?camera.position.clone().sub(controls.target).normalize():new THREE!.Vector3(...DEFAULT_DIRECTION).normalize()}
/** Pixels of the stage covered by floating panels, so framing centres on the free area. */
function viewInsets(){
  const insets={left:0,right:0,top:0,bottom:0}
  const box=host.value?.getBoundingClientRect();if(!box||!box.width)return insets
  const covered=(element:HTMLElement|undefined)=>element&&getComputedStyle(element).position==='absolute'?element.getBoundingClientRect():null
  const detail=covered(detailPanel.value);if(detail&&detail.width)insets.right=Math.max(0,box.right-detail.left+8)
  const top=covered(topBar.value);if(top&&top.height)insets.top=Math.max(0,top.bottom-box.top+6)
  // The bottom card covers only the left corner, so it counts half towards the framing area.
  const bottom=covered(bottomBar.value);if(bottom&&bottom.height)insets.bottom=Math.max(0,box.bottom-bottom.top+6)*.5
  insets.right=Math.min(insets.right,box.width*.45);insets.top=Math.min(insets.top,box.height*.3);insets.bottom=Math.min(insets.bottom,box.height*.3)
  return insets
}
function axes(direction:Three.Vector3){
  const three=THREE!,basis=new three.Matrix4().lookAt(direction,new three.Vector3(),new three.Vector3(0,1,0))
  return {right:new three.Vector3().setFromMatrixColumn(basis,0),up:new three.Vector3().setFromMatrixColumn(basis,1)}
}
/** Target and zoom that fit `points` inside the uncovered part of the stage. */
function frame(points:readonly Three.Vector3[],direction:Three.Vector3,padding:number,fixedZoom?:number){
  if(!THREE||!points.length)return null
  const dir=direction.clone().normalize(),{right,up}=axes(dir)
  let hMin=Infinity,hMax=-Infinity,vMin=Infinity,vMax=-Infinity,depth=0
  for(const point of points){const h=point.dot(right),v=point.dot(up);hMin=Math.min(hMin,h);hMax=Math.max(hMax,h);vMin=Math.min(vMin,v);vMax=Math.max(vMax,v);depth+=point.dot(dir)}
  const insets=viewInsets(),freeWidth=Math.max(80,width-insets.left-insets.right),freeHeight=Math.max(80,height-insets.top-insets.bottom)
  const zoom=fixedZoom??Math.min(2*VIEW_HALF*aspect()*(freeWidth/width)/Math.max(hMax-hMin,.05),2*VIEW_HALF*(freeHeight/height)/Math.max(vMax-vMin,.05))/padding
  const metresPerPixel=2*VIEW_HALF/(height*zoom)
  const offsetX=(insets.left-insets.right)/2*metresPerPixel,offsetY=(insets.top-insets.bottom)/2*metresPerPixel
  const target=right.clone().multiplyScalar((hMin+hMax)/2-offsetX).addScaledVector(up,(vMin+vMax)/2+offsetY).addScaledVector(dir,depth/points.length)
  return {target,dir,zoom}
}
function applyView(target:Three.Vector3,dir:Three.Vector3,zoom:number){
  if(!camera||!controls)return
  controls.target.copy(target);camera.position.copy(target).addScaledVector(dir,EYE_DISTANCE);camera.zoom=zoom;camera.updateProjectionMatrix();controls.update()
}
function flyTo(view:{target:Three.Vector3,dir:Three.Vector3,zoom:number}|null,duration=650){
  if(!view||!camera||!controls)return
  if(duration<=0||reducedMotion()||!ready.value){flight=undefined;applyView(view.target,view.dir,view.zoom);requestRender();return}
  flight={start:performance.now(),duration,fromTarget:controls.target.clone(),toTarget:view.target.clone(),fromDir:currentDirection(),toDir:view.dir.clone().normalize(),fromZoom:camera.zoom,toZoom:view.zoom}
  requestRender()
}
function stepFlight(now:number){
  if(!flight)return
  const k=Math.min(1,(now-flight.start)/flight.duration),e=k<.5?4*k*k*k:1-Math.pow(-2*k+2,3)/2
  const target=flight.fromTarget.clone().lerp(flight.toTarget,e),dir=flight.fromDir.clone().lerp(flight.toDir,e)
  if(dir.lengthSq()<1e-6)dir.copy(flight.toDir);dir.normalize()
  applyView(target,dir,flight.fromZoom*Math.pow(flight.toZoom/flight.fromZoom,e))
  if(k>=1)flight=undefined
}
function setZoomLimits(fitZoom:number){if(controls){controls.minZoom=fitZoom*.35;controls.maxZoom=fitZoom*14}}
function resize(){
  if(!host.value||!renderer||!camera)return
  const box=host.value.getBoundingClientRect();width=Math.round(box.width);height=Math.round(box.height)
  if(!width||!height)return
  renderer.setPixelRatio(Math.min(window.devicePixelRatio||1,1.5));renderer.setSize(width,height,false)
  updateFrustum();bracket?.material?.resolution?.set(width,height)
  if(!manualCamera&&wholeBounds)fitPlant(undefined,0)
  requestRender()
}
function fitPlant(direction?:Three.Vector3,duration=650){
  if(!THREE||!camera||!controls||!wholeBounds)return
  const view=frame(sceneFitPoints,direction??currentDirection(),.98)
  if(view){setZoomLimits(view.zoom);flyTo(view,duration)}
}
function resetView(top=false){if(!THREE||!wholeBounds)return;manualCamera=false;fitPlant(top?new THREE.Vector3(0,1,.002).normalize():new THREE.Vector3(...DEFAULT_DIRECTION).normalize())}
function boxCorners(box:Three.Box3){const points:Three.Vector3[]=[];for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z])points.push(new THREE!.Vector3(x,y,z));return points}
function focusSelection(){const box=entityBounds.get(`${selected.value.kind}:${selected.value.id}`);if(!box||!camera)return;manualCamera=true;const view=frame(boxCorners(box),currentDirection(),2.8);if(view){view.zoom=Math.max(view.zoom,camera.zoom);flyTo(view,750)}}
/** Pan (never zoom) so a newly selected item is comfortably inside the free area. */
function bringIntoView(){
  if(!THREE||!camera||!ready.value)return
  const box=entityBounds.get(`${selected.value.kind}:${selected.value.id}`);if(!box)return
  pulseUntil=performance.now()+1800
  const insets=viewInsets(),centre=box.getCenter(new THREE.Vector3()).project(camera)
  const x=(centre.x+1)/2*width,y=(1-centre.y)/2*height
  const inside=x>insets.left+width*.12&&x<width-insets.right-width*.08&&y>insets.top+height*.1&&y<height-insets.bottom-height*.1
  if(!inside){manualCamera=true;flyTo(frame(boxCorners(box),currentDirection(),1,camera.zoom),600)}else requestRender()
}
function zoom(factor:number){if(!camera||!controls)return;manualCamera=true;const next=Math.max(controls.minZoom,Math.min(controls.maxZoom,camera.zoom/factor));flyTo({target:controls.target.clone(),dir:currentDirection(),zoom:next},220)}
function rotate(horizontal:number,vertical=0){if(!THREE||!camera||!controls)return;manualCamera=true;const spherical=new THREE.Spherical().setFromVector3(currentDirection());spherical.theta+=horizontal;spherical.phi=Math.max(controls.minPolarAngle,Math.min(controls.maxPolarAngle,spherical.phi+vertical));flyTo({target:controls.target.clone(),dir:new THREE.Vector3().setFromSpherical(spherical).normalize(),zoom:camera.zoom},320)}
function pan(horizontal:number,vertical:number){if(!THREE||!camera||!controls)return;manualCamera=true;flight=undefined;camera.updateMatrixWorld();const distance=(VIEW_HALF/camera.zoom)*.12,right=new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld,0),up=new THREE.Vector3().setFromMatrixColumn(camera.matrixWorld,1),offset=right.multiplyScalar(horizontal*distance).addScaledVector(up,vertical*distance);camera.position.add(offset);controls.target.add(offset);controls.update();requestRender()}
function keyDown(event:KeyboardEvent){
  if(event.key==='Escape'&&touchInteraction.value){event.preventDefault();touchInteraction.value=false;visibilityChanged();gestureButton.value?.focus();return}
  const arrows:Record<string,[number,number]>={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}
  if(arrows[event.key]){event.preventDefault();const [x,y]=arrows[event.key];if(event.shiftKey)pan(x,y);else rotate(x*.15,-y*.12)}
  else if(event.key==='+'||event.key==='='){event.preventDefault();zoom(.85)}else if(event.key==='-'){event.preventDefault();zoom(1.18)}else if(event.key==='Home'){event.preventDefault();resetView()}else if(event.key.toLowerCase()==='t'){event.preventDefault();resetView(true)}
}
function actuallyVisible(object:Three.Object3D){let current:Three.Object3D|null=object;while(current){if(!current.visible)return false;current=current.parent}return true}
function pointerDown(event:PointerEvent){if(!event.isPrimary||event.button!==0){pointer=undefined;return}pointer={id:event.pointerId,x:event.clientX,y:event.clientY,dragged:false}}
function pointerMove(event:PointerEvent){if(pointer&&Math.hypot(event.clientX-pointer.x,event.clientY-pointer.y)>5){pointer.dragged=true;if(controls?.enabled){manualCamera=true;flight=undefined}}}
function pointerCancel(){pointer=undefined}
function pointerUp(event:PointerEvent){
  const start=pointer;pointer=undefined
  if(!start||start.id!==event.pointerId||start.dragged||!THREE||!raycaster||!camera||!renderer||!layoutRoot)return
  const box=renderer.domElement.getBoundingClientRect();raycaster.setFromCamera(new THREE.Vector2((event.clientX-box.left)/box.width*2-1,-(event.clientY-box.top)/box.height*2+1),camera)
  const hit=raycaster.intersectObject(layoutRoot,true).find(item=>actuallyVisible(item.object)&&item.object.userData.kind)
  if(!hit)return
  const data=hit.object.userData
  if(data.kind==='pipe'){selectedSystem.value=data.system;selectionSource.value='mesh';return}
  const id=(data.ids as string[]|undefined)?.[hit.instanceId??-1]
  if(!id)return
  if(data.kind==='boiler'){const unit=fleet.value.units.find(item=>item.id===id);if(unit)selectBoiler(unit,'mesh')}
  else{const unit=layout.value?.equipment.find(item=>item.id===id);if(unit)selectEquipment(unit,'mesh')}
}

/* ---------- Scene content ---------- */
function clayMaterial(material:Three.Material){
  const clone=material.clone() as Three.MeshStandardMaterial
  const hex=CLAY[material.name]
  if(hex&&clone.color)clone.color.set(hex)
  if(clone.isMeshStandardMaterial){clone.metalness=Math.min(clone.metalness,.06);clone.roughness=Math.max(clone.roughness,.66);clone.envMapIntensity=.55}
  materials.add(clone);return clone
}
function addInstances(template:Three.Object3D,placements:{id:string,position:Vec3,rotationY:number,system:PlantSystem|null}[],kind:'boiler'|'equipment'){
  if(!THREE||!layoutRoot||!placements.length)return
  const three=THREE;template.updateWorldMatrix(true,true)
  template.traverse(object=>{
    const source=object as Three.Mesh;if(!source.isMesh)return
    const originals=Array.isArray(source.material)?source.material:[source.material]
    const cloned=originals.map(clayMaterial)
    const batch=new three.InstancedMesh(source.geometry,Array.isArray(source.material)?cloned:cloned[0],placements.length)
    batch.name=`PlantInstance_${kind}_${source.name}`;batch.castShadow=true;batch.receiveShadow=true
    const ids=placements.map(item=>item.id);batch.userData={kind,ids}
    source.geometry.computeBoundingBox()
    placements.forEach((placement,index)=>{
      const transform=new three.Matrix4().compose(new three.Vector3(...placement.position),new three.Quaternion().setFromAxisAngle(new three.Vector3(0,1,0),placement.rotationY),new three.Vector3(1,1,1)).multiply(source.matrixWorld)
      batch.setMatrixAt(index,transform);batch.setColorAt(index,new three.Color('#ffffff'))
      if(source.geometry.boundingBox){const key=`${kind}:${placement.id}`,box=source.geometry.boundingBox.clone().applyMatrix4(transform);if(!entityBounds.has(key))entityBounds.set(key,new three.Box3());entityBounds.get(key)!.union(box)}
    })
    batch.instanceMatrix.needsUpdate=true;batch.computeBoundingBox();batch.computeBoundingSphere()
    batches.push({mesh:batch,kind,ids,systems:placements.map(item=>item.system)});layoutRoot!.add(batch)
  })
}

function addPipeNetwork(){
  if(!THREE||!layoutRoot||!layout.value)return
  const three=THREE;pipesRoot=new three.Group();pipesRoot.name='ProcessPiping';layoutRoot.add(pipesRoot)
  const cylinder=new three.CylinderGeometry(1,1,1,10),sphere=new three.SphereGeometry(1,10,8),cone=new three.ConeGeometry(1,1,10)
  geometries.add(cylinder);geometries.add(sphere);geometries.add(cone)
  for(const system of PLANT_SYSTEMS){
    const segments:Three.Matrix4[]=[],joints:Three.Matrix4[]=[],arrows:Three.Matrix4[]=[]
    for(const pipe of layout.value.pipes.filter(item=>item.system===system)){
      const radius=pipe.radius
      const points=pipe.points.map(point=>new three.Vector3(...point))
      const extent=Math.max(.14,radius*1.8)*1.5
      for(const point of points)addFitCorners(new three.Box3(point.clone().addScalar(-extent),point.clone().addScalar(extent)))
      for(let index=0;index<points.length-1;index++){
        const start=points[index],end=points[index+1],delta=end.clone().sub(start),length=delta.length();if(length<.001)continue
        const rotation=new three.Quaternion().setFromUnitVectors(new three.Vector3(0,1,0),delta.clone().normalize())
        segments.push(new three.Matrix4().compose(start.clone().add(end).multiplyScalar(.5),rotation,new three.Vector3(radius,length,radius)))
        if(length>1.5&&system!=='steam'){const arrowRadius=Math.max(.14,radius*1.8);arrows.push(new three.Matrix4().compose(start.clone().lerp(end,.6),rotation,new three.Vector3(arrowRadius,arrowRadius*2.7,arrowRadius)))}
      }
      points.slice(1,-1).forEach(point=>joints.push(new three.Matrix4().compose(point,new three.Quaternion(),new three.Vector3(radius,radius,radius))))
      if(system==='steam')addFlowPath(points,radius,pipe.boilerIndex)
    }
    for(const [geometry,matrices,isArrow] of [[cylinder,segments,false],[sphere,joints,false],[cone,arrows,true]] as [Three.BufferGeometry,Three.Matrix4[],boolean][]){
      if(!matrices.length)continue
      const material=new three.MeshStandardMaterial({color:colors[system],metalness:.05,roughness:.55,emissive:isArrow?colors[system]:'#000000',emissiveIntensity:isArrow?.12:0})
      materials.add(material)
      const mesh=new three.InstancedMesh(geometry,material,matrices.length);matrices.forEach((matrix,index)=>mesh.setMatrixAt(index,matrix));mesh.instanceMatrix.needsUpdate=true;mesh.computeBoundingSphere();mesh.computeBoundingBox();mesh.castShadow=true;mesh.receiveShadow=true;mesh.userData={kind:'pipe',system};pipesRoot.add(mesh);pipeBatches.push({mesh,system})
    }
  }
  const dots=flowPaths.reduce((sum,path)=>sum+path.phases.length,0)
  if(dots){
    const geometry=new three.SphereGeometry(1,12,8),material=new three.MeshBasicMaterial({color:'#ffffff'});geometries.add(geometry);materials.add(material)
    flowMesh=new three.InstancedMesh(geometry,material,dots);flowMesh.name='SteamFlowDots';flowMesh.frustumCulled=false;flowMesh.raycast=()=>{};pipesRoot.add(flowMesh)
  }
}
/** Steam pipes carry moving dots; speed follows the branch boiler's recorded steam (relative). */
function addFlowPath(points:Three.Vector3[],radius:number,boilerIndex?:number){
  const cumulative=[0];for(let index=1;index<points.length;index++)cumulative.push(cumulative[index-1]+points[index].distanceTo(points[index-1]))
  const length=cumulative[cumulative.length-1];if(length<.5)return
  const spacing=1.7,count=Math.max(1,Math.floor(length/spacing))
  flowPaths.push({points,cumulative,length,boilerIndex,phases:Array.from({length:count},(_,index)=>index*length/count),travel:0,speed:0,radius})
}
function updateFlowRates(){
  const units=fleet.value.units,steamOf=(unit:FactoryUnit|undefined)=>unit?.connected&&typeof unit.steamTph==='number'&&Number.isFinite(unit.steamTph)?Math.max(0,unit.steamTph):0
  const recorded=units.map(steamOf).filter(value=>value>0),reference=Math.max(0,...recorded)
  const header=recorded.length&&reference>0?recorded.reduce((sum,value)=>sum+value/reference,0)/recorded.length:0
  for(const path of flowPaths){const ratio=path.boilerIndex!==undefined?(reference>0?steamOf(units[path.boilerIndex])/reference:0):header;path.speed=ratio>0?1.1+3.4*ratio:0}
  steamFlow.value=recorded.length?'recorded-relative':'none'
  stepFlow(0);requestRender()
}
const flowTemp={position:undefined as Three.Vector3|undefined,matrix:undefined as Three.Matrix4|undefined,quaternion:undefined as Three.Quaternion|undefined,scale:undefined as Three.Vector3|undefined}
function stepFlow(delta:number){
  if(!THREE||!flowMesh)return
  const three=THREE,position=flowTemp.position??=new three.Vector3(),matrix=flowTemp.matrix??=new three.Matrix4(),quaternion=flowTemp.quaternion??=new three.Quaternion(),scale=flowTemp.scale??=new three.Vector3()
  const moving=!reducedMotion();let index=0
  for(const path of flowPaths){
    if(moving)path.travel=(path.travel+path.speed*delta)%path.length
    for(const phase of path.phases){
      if(path.speed<=0){matrix.makeScale(0,0,0);flowMesh.setMatrixAt(index++,matrix);continue}
      const distance=(phase+path.travel)%path.length;let segment=1
      while(segment<path.cumulative.length-1&&path.cumulative[segment]<distance)segment++
      const from=path.cumulative[segment-1],span=Math.max(1e-6,path.cumulative[segment]-from)
      position.copy(path.points[segment-1]).lerp(path.points[segment],(distance-from)/span)
      const size=path.radius*1.32;scale.set(size,size,size);matrix.compose(position,quaternion,scale);flowMesh.setMatrixAt(index++,matrix)
    }
  }
  flowMesh.instanceMatrix.needsUpdate=true
}

function addFitCorners(box:Three.Box3){
  if(!THREE||box.isEmpty())return
  for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z])sceneFitPoints.push(new THREE.Vector3(x,y,z))
}

function addSite(){
  if(!THREE||!layoutRoot||!layout.value)return
  const three=THREE,{min,max}=layout.value.building
  const sx=max[0]-min[0],sz=max[2]-min[2],cx=(max[0]+min[0])/2,cz=(max[2]+min[2])/2
  // A ground plane in the stage colour fades into the background; the raised slab marks the site.
  const groundGeometry=new three.PlaneGeometry(sx*8+200,sz*8+200),groundMaterial=new three.MeshStandardMaterial({color:STAGE_BG,roughness:1,metalness:0})
  const slabGeometry=new three.BoxGeometry(sx+8,.14,sz+8),slabMaterial=new three.MeshStandardMaterial({color:'#f8f9fc',roughness:.9,metalness:0})
  const laneGeometry=new three.PlaneGeometry(1,1),laneMaterial=new three.MeshBasicMaterial({color:'#cfd6e4'})
  for(const item of [groundGeometry,slabGeometry,laneGeometry])geometries.add(item);for(const item of [groundMaterial,slabMaterial,laneMaterial])materials.add(item)
  const ground=new three.Mesh(groundGeometry,groundMaterial);ground.rotation.x=-Math.PI/2;ground.position.set(cx,-.16,cz);ground.receiveShadow=true;layoutRoot.add(ground)
  const slab=new three.Mesh(slabGeometry,slabMaterial);slab.position.set(cx,-.14,cz);slab.receiveShadow=true;layoutRoot.add(slab)
  // Thin border line around the slab, like painted site markings.
  const border=.12,edges:[number,number,number,number][]=[[cx,min[2]-3.4,sx+6.8,border],[cx,max[2]+3.4,sx+6.8,border],[min[0]-3.4,cz,border,sz+6.8],[max[0]+3.4,cz,border,sz+6.8]]
  for(const [x,z,w,d] of edges){const lane=new three.Mesh(laneGeometry,laneMaterial);lane.rotation.x=-Math.PI/2;lane.scale.set(w,d,1);lane.position.set(x,-.065,z);layoutRoot.add(lane)}
  buildingRoot=new three.Group();buildingRoot.name='BuildingFrame'
  // An illustrative open boiler hall, excluding the outdoor utility area.
  // Keep the columns sparse and the roof open so process connections remain visible.
  const hallMinX=-8,hallMaxX=max[0]-1,hallMinZ=-3.7,hallMaxZ=Math.min(32.2,Math.max(...layout.value.boilers.map(item=>item.position[2]))+3.7),hallHeight=8.9
  const frameGeometry=new three.BoxGeometry(1,1,1),frameMaterial=new three.MeshStandardMaterial({color:'#ffffff',metalness:0,roughness:.7})
  geometries.add(frameGeometry);materials.add(frameMaterial)
  const transforms:Three.Matrix4[]=[]
  const member=(x:number,y:number,z:number,w:number,h:number,d:number)=>{transforms.push(new three.Matrix4().compose(new three.Vector3(x,y,z),new three.Quaternion(),new three.Vector3(w,h,d)));addFitCorners(new three.Box3(new three.Vector3(x-w/2,y-h/2,z-d/2),new three.Vector3(x+w/2,y+h/2,z+d/2)))}
  const frameXs:number[]=[]
  for(let x=-6;x<=hallMaxX;x+=9)frameXs.push(x)
  for(const x of frameXs){for(const z of [hallMinZ,hallMaxZ])member(x,hallHeight/2,z,.26,hallHeight,.26);member(x,hallHeight,(hallMinZ+hallMaxZ)/2,.26,.34,hallMaxZ-hallMinZ+.26)}
  for(const z of [hallMinZ,hallMaxZ])member((hallMinX+hallMaxX)/2,hallHeight,z,hallMaxX-hallMinX+.26,.36,.26)
  const hallFrame=new three.InstancedMesh(frameGeometry,frameMaterial,transforms.length);transforms.forEach((matrix,index)=>hallFrame.setMatrixAt(index,matrix));hallFrame.instanceMatrix.needsUpdate=true;hallFrame.computeBoundingBox();hallFrame.computeBoundingSphere();hallFrame.castShadow=true;hallFrame.receiveShadow=true;buildingRoot.add(hallFrame);layoutRoot.add(buildingRoot)
}
/** Corner-bracket box (fat lines) plus a soft footprint under the selection. */
function addSelectionMarker(){
  if(!THREE||!layoutRoot||!lineKit)return
  const three=THREE,positions:number[]=[],arm=.24
  for(const sx of [-.5,.5])for(const sy of [-.5,.5])for(const sz of [-.5,.5]){positions.push(sx,sy,sz,sx-Math.sign(sx)*arm,sy,sz,sx,sy,sz,sx,sy-Math.sign(sy)*arm,sz,sx,sy,sz,sx,sy,sz-Math.sign(sz)*arm)}
  const geometry=new lineKit.LineSegmentsGeometry();geometry.setPositions(positions)
  const material=new lineKit.LineMaterial({color:ACCENT,linewidth:3,transparent:true,depthTest:false,depthWrite:false});material.resolution.set(Math.max(1,width),Math.max(1,height))
  bracket=new lineKit.LineSegments2(geometry,material);bracket.renderOrder=30;bracket.frustumCulled=false;bracket.visible=false;layoutRoot.add(bracket)
  geometries.add(geometry);materials.add(material)
  const plane=new three.PlaneGeometry(1,1),fill=new three.MeshBasicMaterial({color:ACCENT,transparent:true,opacity:.16,depthWrite:false,polygonOffset:true,polygonOffsetFactor:-2,polygonOffsetUnits:-2})
  geometries.add(plane);materials.add(fill)
  footprint=new three.Mesh(plane,fill);footprint.rotation.x=-Math.PI/2;footprint.renderOrder=2;footprint.visible=false;layoutRoot.add(footprint)
}
function stepPulse(now:number){
  if(!footprint)return
  const material=footprint.material as Three.MeshBasicMaterial
  material.opacity=pulseUntil>now&&!reducedMotion()?.13+.13*Math.sin((pulseUntil-now)/1800*Math.PI*4-Math.PI/2)**2:.16
}
function fitShadow(){
  if(!THREE||!keyLight||!wholeBounds)return
  const centre=wholeBounds.getCenter(new THREE.Vector3()),radius=wholeBounds.getSize(new THREE.Vector3()).length()/2
  keyLight.position.copy(centre).addScaledVector(new THREE.Vector3(-.5,1,.32).normalize(),radius*2.2);keyLight.target.position.copy(centre);keyLight.target.updateMatrixWorld()
  const shadow=keyLight.shadow.camera as Three.OrthographicCamera;shadow.left=-radius;shadow.right=radius;shadow.top=radius;shadow.bottom=-radius;shadow.near=.5;shadow.far=radius*4.5;shadow.updateProjectionMatrix()
  refreshShadows()
}
function refreshShadows(){if(renderer)renderer.shadowMap.needsUpdate=true}

function clearLayout(){
  if(layoutRoot){scene?.remove(layoutRoot);layoutRoot.traverse(object=>{if((object as Three.InstancedMesh).isInstancedMesh)(object as Three.InstancedMesh).dispose()});layoutRoot.clear()}
  geometries.forEach(geometry=>geometry.dispose());materials.forEach(material=>material.dispose());geometries.clear();materials.clear();batches.length=0;pipeBatches.length=0;flowPaths.length=0;entityBounds.clear();sceneFitPoints.length=0;layoutRoot=undefined;buildingRoot=undefined;pipesRoot=undefined;bracket=undefined;footprint=undefined;flowMesh=undefined;wholeBounds=undefined;renderedBoilers.value=0;instanceBatches.value=0
}
function rebuildLayout(){
  if(!THREE||!scene||!boilerAsset||!equipmentAsset)return
  clearLayout()
  if(!layout.value){ready.value=false;loading.value=false;requestRender();return}
  const three=THREE;layoutRoot=new three.Group();scene.add(layoutRoot)
  addInstances(boilerAsset,layout.value.boilers.map(item=>({id:fleet.value.units[item.index].id,position:item.position,rotationY:item.rotationY,system:null})),'boiler')
  for(const assetGroup of new Set(layout.value.equipment.map(item=>item.assetGroup))){
    const template=equipmentAsset.getObjectByName(assetGroup)
    if(!template)throw new Error(`Missing equipment asset: ${assetGroup}`)
    addInstances(template,layout.value.equipment.filter(item=>item.assetGroup===assetGroup).map(item=>({id:item.id,position:item.position,rotationY:item.rotationY,system:item.system})),'equipment')
  }
  entityBounds.forEach(addFitCorners);addPipeNetwork();addSite();layoutRoot.updateWorldMatrix(true,true)
  wholeBounds=new three.Box3();for(const point of sceneFitPoints)wholeBounds.expandByPoint(point)
  addSelectionMarker();fitShadow()
  renderedBoilers.value=layout.value.boilers.length;instanceBatches.value=batches.length+pipeBatches.length;ready.value=true;loading.value=false
  updateFlowRates();updateVisualState();manualCamera=false;fitPlant(new three.Vector3(...DEFAULT_DIRECTION).normalize(),0);updateAccessibility();emit('ready')
}
function updateVisualState(){
  if(!THREE)return
  const three=THREE,normal=new three.Color('#ffffff'),muted=new three.Color('#a7b0c2'),dim=new three.Color('#d3d8e2'),highlight=new three.Color('#d3e0ff')
  const unitById=new Map(fleet.value.units.map(unit=>[unit.id,unit]))
  const equipmentById=new Map(layout.value?.equipment.map(unit=>[unit.id,unit])??[])
  for(const batch of batches){batch.ids.forEach((id,index)=>{
    const isSelected=batch.kind===selected.value.kind&&id===selected.value.id,system=batch.systems[index]
    const related=system===selectedSystem.value||Object.values(equipmentById.get(id)?.ports??{}).some(port=>port.system===selectedSystem.value)
    const color=isSelected?highlight:selectedSystem.value!=='all'&&(batch.kind==='boiler'||!related)?dim:batch.kind==='boiler'&&!unitById.get(id)?.connected?muted:normal
    batch.mesh.setColorAt(index,color)
  });if(batch.mesh.instanceColor)batch.mesh.instanceColor.needsUpdate=true}
  for(const batch of pipeBatches){const material=batch.mesh.material as Three.MeshStandardMaterial,active=selectedSystem.value==='all'||selectedSystem.value===batch.system;material.color.set(active?colors[batch.system]:'#d5dae4');material.emissiveIntensity=active&&material.emissive.getHex()!==0?.12:0}
  if(flowMesh)flowMesh.visible=selectedSystem.value==='all'||selectedSystem.value==='steam'
  if(buildingRoot)buildingRoot.visible=showBuilding.value
  if(pipesRoot)pipesRoot.visible=showPipes.value
  const selectedBounds=entityBounds.get(`${selected.value.kind}:${selected.value.id}`)
  if(bracket&&footprint){
    bracket.visible=footprint.visible=!!selectedBounds
    if(selectedBounds){
      const size=selectedBounds.getSize(new three.Vector3()),centre=selectedBounds.getCenter(new three.Vector3()),pad=Math.max(size.x,size.z)*.08+.35
      bracket.position.copy(centre);bracket.scale.set(size.x+pad,size.y+pad*.6,size.z+pad);bracket.updateMatrixWorld(true)
      footprint.position.set(centre.x,selectedBounds.min.y+.02,centre.z);footprint.scale.set(size.x+pad*1.8,size.z+pad*1.8,1);footprint.updateMatrixWorld(true)
    }
  }
  refreshShadows();requestRender()
}
/** Screen-anchored HTML tags that follow the 3D boxes (no extra WebGL text). */
function updateTags(){
  if(!THREE||!camera||!width)return
  const place=(element:HTMLElement|undefined|null,box:Three.Box3|undefined,lift:number)=>{
    if(!element)return
    if(!box||!ready.value){element.dataset.visible='false';return}
    const point=new THREE!.Vector3((box.min.x+box.max.x)/2,box.max.y,(box.min.z+box.max.z)/2).project(camera!)
    const x=(point.x+1)/2*width,y=(1-point.y)/2*height,visible=Math.abs(point.x)<=1.02&&Math.abs(point.y)<=1.02
    element.dataset.visible=String(visible);element.style.transform=`translate(${x.toFixed(1)}px,${(y-lift).toFixed(1)}px) translate(-50%,-100%)`
  }
  const key=`${selected.value.kind}:${selected.value.id}`
  place(selectedTag.value,entityBounds.get(key),14)
  for(const [id,element] of tagEls){if(`boiler:${id}`===key){element.dataset.visible='false';continue}place(element,entityBounds.get(`boiler:${id}`),8)}
}
function updateAccessibility(){renderer?.domElement.setAttribute('aria-label',`${c.value.title}. ${c.value.keyboard}`)}
function reducedMotionChanged(){if(controls)controls.enableDamping=!motionQuery?.matches;requestRender()}
function disposeAsset(root:Three.Object3D){
  const ownedGeometries=new Set<Three.BufferGeometry>(),ownedMaterials=new Set<Three.Material>(),textures=new Set<Three.Texture>()
  root.traverse(object=>{const mesh=object as Three.Mesh;if(mesh.geometry)ownedGeometries.add(mesh.geometry);if(mesh.material)(Array.isArray(mesh.material)?mesh.material:[mesh.material]).forEach(material=>{ownedMaterials.add(material);Object.values(material).forEach(value=>{if(value?.isTexture)textures.add(value)})})})
  textures.forEach(texture=>{const image=texture.source?.data;if(typeof ImageBitmap!=='undefined'&&image instanceof ImageBitmap)image.close();texture.dispose()});ownedMaterials.forEach(material=>material.dispose());ownedGeometries.forEach(geometry=>geometry.dispose())
}
function disposeGraphics(){
  cancelAnimationFrame(frameId);clearTimeout(idleTimer);frameId=0;flight=undefined;controls?.removeEventListener('change',requestRender);controls?.dispose();controls=undefined
  clearLayout();if(boilerAsset)disposeAsset(boilerAsset);if(equipmentAsset)disposeAsset(equipmentAsset);boilerAsset=undefined;equipmentAsset=undefined
  if(renderer){const canvas=renderer.domElement;canvas.removeEventListener('webglcontextlost',contextLost);canvas.removeEventListener('keydown',keyDown);canvas.removeEventListener('pointerdown',pointerDown);canvas.removeEventListener('pointermove',pointerMove);canvas.removeEventListener('pointerup',pointerUp);canvas.removeEventListener('pointercancel',pointerCancel);canvas.removeEventListener('wheel',routeWheel,true);renderer.dispose();renderer.forceContextLoss();canvas.remove()}
  if(scene){scene.environment=null;scene.clear()}environment?.dispose();environment=undefined;renderer=undefined;scene=undefined;camera=undefined;raycaster=undefined;keyLight=undefined;ready.value=false
}
function fail(error:unknown){if(disposed||failed.value)return;failed.value=true;loading.value=false;abort.abort();disposeGraphics();emit('error',error instanceof Error?error.message:String(error))}
function contextLost(event:Event){event.preventDefault();fail(new Error('WebGL context lost'))}
async function initialize(){
  try{
    const [three,{OrbitControls:Controls},{GLTFLoader},{RoomEnvironment},{LineSegments2},{LineSegmentsGeometry},{LineMaterial}]=await Promise.all([import('three'),import('three/addons/controls/OrbitControls.js'),import('three/addons/loaders/GLTFLoader.js'),import('three/addons/environments/RoomEnvironment.js'),import('three/addons/lines/LineSegments2.js'),import('three/addons/lines/LineSegmentsGeometry.js'),import('three/addons/lines/LineMaterial.js')])
    if(disposed||!host.value)return
    THREE=three;lineKit={LineSegments2,LineSegmentsGeometry,LineMaterial}
    scene=new three.Scene();scene.background=new three.Color(STAGE_BG)
    camera=new three.OrthographicCamera(-VIEW_HALF,VIEW_HALF,VIEW_HALF,-VIEW_HALF,1,EYE_DISTANCE*2.5);camera.position.set(-60,50,65)
    renderer=new three.WebGLRenderer({antialias:true,powerPreference:'high-performance'});renderer.outputColorSpace=three.SRGBColorSpace;renderer.toneMapping=three.NeutralToneMapping;renderer.toneMappingExposure=1
    renderer.shadowMap.enabled=true;renderer.shadowMap.type=three.PCFShadowMap;renderer.shadowMap.autoUpdate=false
    const canvas=renderer.domElement;canvas.className='plant-webgl-canvas';canvas.tabIndex=0;canvas.setAttribute('role','group');canvas.setAttribute('aria-describedby',`${uid}-instructions`)
    canvas.addEventListener('webglcontextlost',contextLost);canvas.addEventListener('keydown',keyDown);canvas.addEventListener('pointerdown',pointerDown);canvas.addEventListener('pointermove',pointerMove);canvas.addEventListener('pointerup',pointerUp);canvas.addEventListener('pointercancel',pointerCancel);host.value.appendChild(canvas)
    canvas.addEventListener('wheel',routeWheel,{capture:true,passive:true})
    controls=new Controls(camera,canvas);controls.enablePan=true;controls.enableDamping=!motionQuery?.matches;controls.dampingFactor=.09;controls.minPolarAngle=.02;controls.maxPolarAngle=Math.PI/2-.12;controls.zoomToCursor=true;controls.addEventListener('change',requestRender);controls.addEventListener('start',()=>{flight=undefined})
    const room=new RoomEnvironment(),pmrem=new three.PMREMGenerator(renderer);environment=pmrem.fromScene(room,.04);scene.environment=environment.texture;scene.environmentIntensity=.35;room.dispose();pmrem.dispose()
    scene.add(new three.HemisphereLight(0xffffff,0xaeb8ce,.72))
    keyLight=new three.DirectionalLight(0xfffaf2,2.7);keyLight.castShadow=true;keyLight.shadow.mapSize.set(2048,2048);keyLight.shadow.bias=-.0004;keyLight.shadow.normalBias=.04;keyLight.shadow.radius=4;scene.add(keyLight,keyLight.target)
    const fill=new three.DirectionalLight(0xe2eaff,.6);fill.position.set(45,30,-40);scene.add(fill)
    raycaster=new three.Raycaster();resizeObserver=new ResizeObserver(resize);resizeObserver.observe(host.value);intersectionObserver=new IntersectionObserver(entries=>{inView=entries[0]?.isIntersecting??true;visibilityChanged()});intersectionObserver.observe(host.value);resize()
    const loader=new GLTFLoader()
    for(const [url,key] of [[boilerUrl,'boiler'],[equipmentUrl,'equipment']] as const){
      const response=await fetch(url,{signal:abort.signal});if(!response.ok)throw new Error(`Plant model request failed (${response.status})`);const buffer=await response.arrayBuffer();if(disposed)return
      const parsed=await loader.parseAsync(buffer,'');if(disposed||failed.value){disposeAsset(parsed.scene);return}
      if(key==='boiler')boilerAsset=parsed.scene;else equipmentAsset=parsed.scene
    }
    rebuildLayout();visibilityChanged()
  }catch(error){if(!disposed)fail(error)}
}
watch([selected,selectedSystem,showBuilding,showPipes,()=>fleet.value.units.map(unit=>`${unit.id}:${unit.connected}`).join('|')],updateVisualState)
watch(selected,()=>{pulseUntil=performance.now()+1800;requestRender()})
watch(()=>fleet.value.units.map(unit=>`${unit.id}:${unit.steamTph}`).join('|'),updateFlowRates)
watch(()=>props.locale,updateAccessibility);watch(()=>props.active,visibilityChanged)
onMounted(()=>{motionQuery=window.matchMedia('(prefers-reduced-motion: reduce)');motionQuery.addEventListener('change',reducedMotionChanged);gestureQuery=window.matchMedia('(max-width:700px), (pointer:coarse)');gestureQuery.addEventListener('change',gestureModeChanged);gestureModeChanged();document.addEventListener('visibilitychange',visibilityChanged);initialize()})
onBeforeUnmount(()=>{disposed=true;abort.abort();resizeObserver?.disconnect();intersectionObserver?.disconnect();motionQuery?.removeEventListener('change',reducedMotionChanged);gestureQuery?.removeEventListener('change',gestureModeChanged);document.removeEventListener('visibilitychange',visibilityChanged);disposeGraphics()})
</script>

<template>
  <section class="plant-scene" data-plant-scene :data-gesture-mode="touchViewport&&!touchInteraction?'scroll':'scene'" :data-ready="ready" :data-layout-count="fleet.count" :data-boiler-instances="renderedBoilers" :data-instance-batches="instanceBatches" :data-selected-kind="selected.kind" :data-selected-id="selected.id" :data-selection-source="selectionSource" :data-selected-system="selectedSystem" :data-pipes-visible="showPipes" :data-visible-systems="visibleSystems" data-flow-kind="schematic-direction" :data-steam-flow="steamFlow" data-camera="orthographic">
    <header class="plant-heading"><div><span>{{c.example}} · {{fleet.count}} {{c.units}} · {{fleet.mappedCount}} {{c.mapped}}</span><h2>{{c.title}}</h2><p>{{c.subtitle}}</p></div><span class="plant-record-badge">{{c.scope}}</span></header>
    <div class="plant-mapping-legend" data-plant-legend :aria-label="p('读数映射图例','Reading mapping legend','Легенда источников показаний')">
      <span data-plant-mapping="record"><i class="plant-legend-record" aria-hidden="true"/>{{p('有数据','With data','С данными')}} <b>{{fleet.mappedCount}}</b></span>
      <span data-plant-mapping="example"><i class="plant-legend-example" aria-hidden="true"/>{{p('无数据','No data','Нет данных')}} <b>{{fleet.count-fleet.mappedCount}}</b></span>
      <span data-plant-mapping="utility"><i class="plant-legend-utility" aria-hidden="true"/>{{p('配套设施（无测点）','Utilities (no instruments)','Вспомогательные (без датчиков)')}}</span>
      <small>{{p('蓝色角框：当前选中','Blue corner brackets: selected','Синие уголки: выбрано')}}</small>
    </div>
    <details class="plant-config" data-plant-config><summary>{{p('布局配置','Layout configuration','Настройка размещения')}} <span>{{count}} {{c.units}} · {{p('仅本机','This browser only','Только этот браузер')}}</span></summary>
      <div class="plant-layout-tools"><div><span>{{c.layout}}</span><button v-for="size in [3,8,12]" :key="size" type="button" :data-factory-count-preset="size" :aria-pressed="count===size" @click="applyCount(size)">{{size}}</button><form novalidate @submit.prevent="applyCustom"><label :for="`${uid}-count`">{{c.custom}}</label><input :id="`${uid}-count`" v-model="customCount" data-factory-count-input type="number" inputmode="numeric" min="1" max="100" step="1" :aria-label="c.count"/><button type="submit" data-factory-count-apply>{{c.apply}}</button></form></div><small>{{c.layoutOnly}}</small></div>
    </details>
    <p v-if="count<fleet.recordCount" class="plant-kept-records">{{c.keptRecords.replace('{count}',String(fleet.recordCount))}}</p>
    <p v-if="layoutError" class="plant-error" data-factory-layout-error role="alert">{{layoutError}}</p>
    <div class="plant-scene-layout"><div class="plant-scene-main">
      <div ref="stage" class="plant-stage" data-plant-style="clay">
        <div class="plant-canvas">
          <div :id="`${uid}-viewport`" ref="host" class="plant-viewport"/>
          <div class="plant-tags" aria-hidden="true">
            <div v-for="unit in taggedBoilers" :key="unit.id" :ref="el=>setTagRef(unit.id,el)" class="plant-mini-tag" data-plant-tag :data-unit="unit.id" data-visible="false"><b>{{nameOfBoiler(unit)}}</b><span>{{format(unit.steamTph)}} t/h</span></div>
            <div ref="selectedTag" class="plant-selected-tag" data-plant-selected-tag data-visible="false"><b>{{selectionName}}</b><span class="plant-chip" :data-state="selectedState">{{selectedStatus}}</span><span v-if="selectedBoiler?.connected" class="plant-tag-value">{{format(selectedBoiler.steamTph)}} t/h</span></div>
          </div>
          <button v-if="touchViewport" ref="gestureButton" type="button" class="plant-touch-toggle" data-plant-touch-toggle :disabled="!ready" :aria-pressed="touchInteraction" :aria-controls="`${uid}-viewport`" @click="toggleTouchInteraction">{{touchInteraction?p('退出 3D 操作','Exit 3D controls','Выйти из 3D'):p('操作 3D','Enable 3D controls','Управлять 3D')}}</button>
          <p v-if="touchViewport&&ready" class="plant-touch-hint" data-plant-touch-hint role="status">{{touchInteraction?`${c.touch} · ${p('退出按钮恢复页面滚动','Exit to restore page scrolling','Выход вернёт прокрутку страницы')}`:p('滑动页面；启用后可旋转模型','Swipe to scroll; enable to orbit the model','Листайте страницу; включите управление для поворота')}}</p>
          <div v-if="loading" class="plant-cover" role="status">{{c.loading}}</div>
          <div v-if="failed||capacityExceeded" class="plant-cover plant-failed" role="alert"><p v-if="capacityExceeded" data-plant-capacity>{{c.capacity.replace('{count}',String(fleet.recordCount))}}</p><p v-else>{{c.unavailable}}</p><button type="button" data-plant-fallback @click="emit('fallback')">{{c.fallback}}</button></div>
        </div>
        <div ref="topBar" class="plant-float plant-float-top">
          <div class="plant-stage-label"><b>{{selectionName}}</b><span>{{selectedStatus}}</span></div>
          <div class="plant-systems" role="group" :aria-label="c.systems"><button type="button" data-plant-system="all" :aria-pressed="selectedSystem==='all'" @click="selectedSystem='all'">{{c.allSystems}}</button><button v-for="system in PLANT_SYSTEMS" :key="system" type="button" :data-plant-system="system" :aria-pressed="selectedSystem===system" @click="selectedSystem=selectedSystem===system?'all':system"><i :style="{background:colors[system]}"/>{{systemNames[system]}}</button></div>
        </div>
        <div class="plant-camera-tools plant-float" role="group" :aria-label="c.camera">
          <button type="button" data-plant-camera="zoom-in" :disabled="!ready" :aria-label="c.zoomIn" :title="c.zoomIn" @click="zoom(.8)"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 4v12M4 10h12"/></svg></button>
          <button type="button" data-plant-camera="zoom-out" :disabled="!ready" :aria-label="c.zoomOut" :title="c.zoomOut" @click="zoom(1.25)"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M4 10h12"/></svg></button>
          <i class="plant-tool-sep" aria-hidden="true"/>
          <button type="button" data-plant-camera="left" :disabled="!ready" :aria-label="c.rotateLeft" :title="c.rotateLeft" @click="rotate(-.35)"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M6.5 6.5A5.5 5.5 0 1 1 4.5 11"/><path d="M3.5 4v4h4"/></svg></button>
          <button type="button" data-plant-camera="right" :disabled="!ready" :aria-label="c.rotateRight" :title="c.rotateRight" @click="rotate(.35)"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M13.5 6.5A5.5 5.5 0 1 0 15.5 11"/><path d="M16.5 4v4h-4"/></svg></button>
          <i class="plant-tool-sep" aria-hidden="true"/>
          <button type="button" data-plant-camera="top" :disabled="!ready" :aria-label="c.top" :title="c.top" @click="resetView(true)"><svg viewBox="0 0 20 20" aria-hidden="true"><rect x="4" y="4" width="12" height="12" rx="2"/><path d="M10 7v6M7 10h6"/></svg><span class="plant-sr">{{c.top}}</span></button>
          <button type="button" data-plant-camera="reset" :disabled="!ready" :aria-label="c.reset" :title="c.reset" @click="resetView()"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 9.5 10 4l6.5 5.5"/><path d="M5.5 8.5V16h9V8.5"/></svg><span class="plant-sr">{{c.reset}}</span></button>
        </div>
        <div ref="bottomBar" class="plant-float plant-float-bottom">
          <div class="plant-layers"><label><input v-model="showBuilding" data-plant-building type="checkbox"/>{{c.building}}</label><label><input v-model="showPipes" data-plant-pipes type="checkbox"/>{{c.pipes}}</label></div>
          <p class="plant-path-scope"><b>{{c.pathScope}}</b><span>{{c.staticPaths}}</span><span data-plant-flow-note>{{steamFlow==='recorded-relative'?p('蒸汽管上的白色光点：速度按该支路锅炉记录产汽量相对缩放，仅示意；无数据支路不流动。','White dots on steam lines move at a speed scaled to the recorded steam output of each branch boiler (relative, illustrative); branches without data stay still.','Белые точки на паровых линиях движутся со скоростью, пропорциональной записанной паропроизводительности котла ветви (относительно, условно); ветви без данных неподвижны.'):p('当前记录无产汽数据，蒸汽管不显示流动。','No recorded steam output, so steam lines show no flow.','В записи нет паропроизводительности, поэтому паровые линии без движения.')}}</span></p>
          <p v-if="!touchViewport" class="plant-interaction" data-plant-desktop-hint>{{p('拖动旋转 · Ctrl + 滚轮缩放 · 普通滚轮滚动页面','Drag to orbit · Ctrl + wheel to zoom · wheel to scroll the page','Перетаскивание — поворот · Ctrl + колёсико — масштаб · колёсико — прокрутка')}}</p>
        </div>
        <aside ref="detailPanel" class="plant-detail plant-float" data-plant-detail><span>{{c.detail}}</span><h3>{{selectionName}}</h3><b class="plant-detail-status" :data-state="selectedState">{{selectedStatus}}</b><p>{{description}}</p><dl v-if="selectedBoiler"><div><dt>{{c.steam}}</dt><dd data-plant-metric="steam">{{format(selectedBoiler.steamTph)}} <small>t/h</small></dd></div><div><dt>{{c.load}}</dt><dd data-plant-metric="load">{{format(selectedBoiler.loadPct,0)}} <small>%</small></dd></div><div><dt>{{c.fuel}}</dt><dd data-plant-metric="fuel">{{format(selectedBoiler.fuelKgh,0)}} <small>kg/h</small></dd></div><div><dt>{{c.pressure}}</dt><dd data-plant-metric="pressure">{{format(selectedBoiler.pressure,2)}} <small>{{fleet.pressureUnit}}</small></dd></div></dl><dl v-else><div><dt>{{c.pressure}}</dt><dd data-plant-metric="pressure">—</dd></div><div><dt>{{c.flow}}</dt><dd data-plant-metric="flow">—</dd></div></dl><div v-if="selectedBoiler?.connected&&selectedBoiler.loadPct!==null" class="plant-load-bar" aria-hidden="true"><i :style="{width:`${Math.max(0,Math.min(100,selectedBoiler.loadPct))}%`}"/></div><div class="plant-source"><span>{{c.source}}</span><b>{{selectedBoiler?.connected?c.record:c.structureOnly}}</b><small v-if="selectedEquipment">{{c.noUtilityData}}</small></div><div class="plant-detail-actions"><button type="button" data-plant-focus :disabled="!ready" @click="focusSelection">{{c.focus}}</button><button v-if="selectedBoiler?.sourceIndex!==null&&selectedBoiler?.sourceIndex!==undefined" type="button" data-plant-inspect @click="inspect">{{c.inspect}} <span aria-hidden="true">↗</span></button></div></aside>
      </div>
    </div></div>
    <div class="plant-lists"><details open><summary>{{c.boilers}} <span>{{fleet.count}}</span></summary><div class="plant-boiler-list"><button v-for="unit in fleet.units" :key="unit.id" type="button" :data-plant-boiler="unit.index" :data-record-id="unit.recordId??''" :data-connected="unit.connected" :aria-pressed="selected.kind==='boiler'&&selected.id===unit.id" @click="selectBoiler(unit)"><b>{{nameOfBoiler(unit)}}</b><small>{{statusOf(unit)}}</small><span data-plant-node-values>{{format(unit.steamTph)}} <small>t/h</small></span></button></div></details><details><summary>{{c.equipment}} <span>{{layout?.equipment.length??0}}</span></summary><div class="plant-equipment-list"><button v-for="unit in layout?.equipment??[]" :key="unit.id" type="button" :data-plant-equipment="unit.id" :data-asset-group="unit.assetGroup" :aria-pressed="selected.kind==='equipment'&&selected.id===unit.id" @click="selectEquipment(unit)"><b>{{nameOfEquipment(unit)}}</b><small>{{systemNames[unit.system]}} · {{c.unconnected}}</small></button></div></details></div>
    <p class="plant-boundary">{{c.boundary}}</p><p :id="`${uid}-instructions`" class="plant-sr">{{c.keyboard}}</p>
  </section>
</template>

<style scoped>
/* ---------- Card chrome (unchanged dark theme) ---------- */
.plant-scene{container-type:inline-size;container-name:plant;border:1px solid var(--border,#45474b);border-radius:8px;background:var(--panel,#1f2124);color:#dadce0;overflow:hidden;min-width:0;font-size:13px;line-height:1.6}
.plant-heading{display:flex;justify-content:space-between;gap:20px;padding:14px 20px;border-bottom:1px solid #414347}.plant-heading>div>span{font-size:12px;color:#a6a8ab}.plant-heading h2{font-size:20px;margin:5px 0;color:#e8e9ec;font-weight:600}.plant-heading p{margin:0;font-size:12px;color:#acaeb2}
.plant-record-badge{align-self:flex-start;font-size:12px;padding:4px 8px;border:1px solid #425673;border-radius:4px;max-width:180px;color:#c4c6ca}
.plant-scene button{font:inherit;cursor:pointer;min-height:44px;min-width:44px;color:inherit}
.plant-layout-tools{display:flex;justify-content:space-between;align-items:center;gap:14px;padding:12px 22px 8px;flex-wrap:wrap}.plant-layout-tools>div,.plant-layout-tools form{display:flex;gap:7px;align-items:center;flex-wrap:wrap}.plant-layout-tools>div>span,.plant-layout-tools label{color:#9aadc9;font-size:12px}
.plant-layout-tools button{border:1px solid #3d506d;background:#2f3134;border-radius:4px;padding:6px 12px;font-size:12px}.plant-layout-tools button[aria-pressed=true]{background:#31486a;border-color:#819dc6}.plant-layout-tools form{margin-left:7px}
.plant-layout-tools input{box-sizing:border-box;width:58px;min-height:44px;border:1px solid #4a5c78;background:#1e2023;color:#e8e9ec;padding:5px 7px;border-radius:4px;font:inherit}.plant-layout-tools>small{font-size:12px;color:#8b9db9}
.plant-kept-records{font-size:12px;color:#b6b8bb;padding:0 22px;margin:0}.plant-error{margin:5px 22px 12px;background:#38272c;border:1px solid #895e66;border-radius:4px;padding:8px 12px;color:#e6bbc3;font-size:12px}
.plant-mapping-legend{display:flex;align-items:center;flex-wrap:wrap;gap:7px 16px;padding:7px 20px;background:#242629;border-bottom:1px solid #47494d;color:#d3d5d8;font-size:12px;line-height:1.5}
.plant-mapping-legend>span{display:inline-flex;align-items:center;gap:6px}.plant-mapping-legend b{font-variant-numeric:tabular-nums;color:#ecedf0}.plant-mapping-legend i{width:12px;height:12px;border-radius:2px;flex:none}
.plant-legend-record{background:#d2d3d6;border:1px solid #e9eaec}.plant-legend-example{background:#85878a;border:1px dashed #c2c4c8}.plant-legend-utility{border:1px solid #91a4c0;background:repeating-linear-gradient(135deg,#91a4c040 0 2px,transparent 2px 4px)}.plant-mapping-legend>small{color:#b5b7ba;font-size:12px}
.plant-config{border-bottom:1px solid #47494d}.plant-config>summary{min-height:44px;padding:11px 20px;font-size:12px;color:#d2d4d7;cursor:pointer;box-sizing:border-box}.plant-config>summary>span{margin-left:8px;font-size:12px;color:#b0b2b6}.plant-config>summary:hover{background:#2d2f33}.plant-config[open]>summary{border-bottom:1px solid #47494d}.plant-config .plant-layout-tools{padding-top:10px;padding-bottom:12px}
.plant-lists{display:grid;grid-template-columns:1fr 1fr;gap:0;border-top:1px solid #46484b}.plant-lists details{min-width:0;padding:0 16px 14px}.plant-lists details+details{border-left:1px solid #46484b}
.plant-lists summary{cursor:pointer;min-height:44px;padding:11px 0;box-sizing:border-box;font-size:12px;color:#cbcdd1}.plant-lists summary>span{font-size:12px;color:#8b9fbe;margin-left:7px}
.plant-boiler-list,.plant-equipment-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;max-height:225px;overflow:auto;scrollbar-width:thin;scrollbar-color:#4a6080 #25272b}
.plant-lists button{display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:2px;min-height:68px;padding:8px 10px;border:1px solid #3b4f6e;border-radius:4px;background:#2a2c2f;color:#ced0d4;min-width:0}.plant-lists button[aria-pressed=true]{border-color:#93aacd;background:#2c4262}
.plant-lists button>b{font-size:12px;font-weight:500;overflow-wrap:anywhere}.plant-lists button small{font-size:12px;color:#92a6c5}.plant-lists button>span{font-size:13px;font-variant-numeric:tabular-nums}.plant-equipment-list{grid-template-columns:minmax(0,1fr)}
.plant-boundary{border-top:1px solid #44464a;margin:0;padding:10px 16px;color:#8da0bc;font-size:12px;line-height:1.7}
.plant-scene>*:not(.plant-scene-layout) button:hover:not(:disabled),.plant-lists button:hover:not(:disabled){background-color:#344a6c}
.plant-scene button:disabled{opacity:.4;cursor:not-allowed}
.plant-scene button:focus-visible,.plant-scene input:focus-visible,.plant-scene summary:focus-visible{outline:2px solid #a0b8dd;outline-offset:2px}
.plant-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}

/* ---------- Light "clay" stage with floating panels ---------- */
.plant-stage{
  --stage-bg:#eceff6;--glass:rgba(255,255,255,.88);--glass-edge:rgba(255,255,255,.96);--ink:#1b2333;--ink-2:#4f596c;--line:#dfe4ee;--accent:#2f6bff;--accent-ink:#1d55d8;--accent-soft:#e7eeff;
  --float-shadow:0 10px 28px rgba(35,52,96,.12),0 1px 3px rgba(35,52,96,.08);
  position:relative;height:clamp(540px,70vh,760px);background:var(--stage-bg);min-width:0;color:var(--ink);border-top:1px solid #414347
}
.plant-canvas{position:absolute;inset:0;overflow:hidden}
.plant-viewport{position:absolute;inset:0}
.plant-viewport :deep(canvas){display:block;width:100%;height:100%;touch-action:none;outline:none}
.plant-viewport :deep(canvas:focus-visible){outline:2px solid var(--accent);outline-offset:-3px}
.plant-float{position:absolute;z-index:3;background:var(--glass);border:1px solid var(--glass-edge);border-radius:12px;box-shadow:var(--float-shadow);-webkit-backdrop-filter:blur(12px) saturate(1.2);backdrop-filter:blur(12px) saturate(1.2)}
.plant-stage .plant-float button{border:1px solid var(--line);background:#f5f7fb;color:var(--ink);border-radius:8px;transition:background-color .15s ease,border-color .15s ease,color .15s ease}
.plant-stage .plant-float button:hover:not(:disabled){background:#e9effd;border-color:#c9d6f5}
.plant-stage .plant-float button:focus-visible,.plant-stage .plant-float input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}

/* Top: system filter */
.plant-float-top{left:14px;top:14px;right:calc(var(--detail-w,292px) + 86px);padding:6px;display:flex;align-items:center;gap:8px;width:max-content;max-width:calc(100% - var(--detail-w,292px) - 124px)}
.plant-float-top .plant-stage-label{display:none}
.plant-systems{display:flex;gap:4px;flex-wrap:wrap}
.plant-stage .plant-systems button{display:flex;gap:7px;align-items:center;padding:6px 11px;font-size:12px;border-color:transparent;background:transparent;color:var(--ink-2)}
.plant-stage .plant-float .plant-systems button[aria-pressed=true],.plant-stage .plant-float .plant-systems button[aria-pressed=true]:hover:not(:disabled){background:var(--accent-soft);border-color:#c3d3ff;color:var(--accent-ink);font-weight:600}
.plant-systems i{width:8px;height:8px;border-radius:50%;flex-shrink:0}

/* Right: tool column next to the detail card */
.plant-camera-tools{right:calc(var(--detail-w,292px) + 28px);top:14px;display:flex;flex-direction:column;gap:4px;padding:5px}
.plant-stage .plant-camera-tools button{display:grid;place-items:center;width:44px;height:44px;padding:0;border-color:transparent;background:transparent}
.plant-camera-tools svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.7;stroke-linecap:round;stroke-linejoin:round}
.plant-tool-sep{display:block;height:1px;margin:1px 8px;background:var(--line)}

/* Bottom-left: layers + data scope */
.plant-float-bottom{left:14px;bottom:14px;max-width:min(560px,calc(100% - var(--detail-w,292px) - 60px));padding:10px 14px;display:flex;flex-direction:column;gap:4px}
.plant-layers{display:flex;gap:6px 16px;flex-wrap:wrap}
.plant-layers label{display:flex;align-items:center;gap:7px;min-height:32px;font-size:12px;color:var(--ink);cursor:pointer}
.plant-layers input{accent-color:var(--accent);width:16px;height:16px;margin:0}
.plant-path-scope{display:flex;flex-direction:column;gap:1px;margin:0;color:var(--ink-2);font-size:12px;line-height:1.55}
.plant-path-scope b{font-weight:600;color:var(--ink)}
.plant-interaction{margin:0;color:#68728a;font-size:12px}

/* Right: detail card */
.plant-detail{--detail-pad:16px;right:14px;top:14px;width:var(--detail-w,292px);box-sizing:border-box;max-height:calc(100% - 28px);overflow:auto;padding:var(--detail-pad);scrollbar-width:thin}
.plant-detail>span{font-size:12px;color:var(--accent-ink);font-weight:600;letter-spacing:.02em}
.plant-detail h3{font-size:19px;font-weight:650;margin:2px 0 8px;line-height:1.35;color:var(--ink);overflow-wrap:anywhere}
.plant-detail-status,.plant-chip{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:500;padding:2px 9px;border-radius:999px;color:#3d4659;background:#eef1f6;border:1px solid #dde2eb}
.plant-detail-status::before,.plant-chip::before{content:"";width:6px;height:6px;border-radius:50%;background:#8a94a8}
.plant-detail-status[data-state=producing],.plant-chip[data-state=producing]{color:#11734f;background:#e6f6ef;border-color:#bfe6d4}
.plant-detail-status[data-state=producing]::before,.plant-chip[data-state=producing]::before{background:#1aa36f}
.plant-detail-status[data-state=derated],.plant-chip[data-state=derated]{color:#8a5a00;background:#fff4dd;border-color:#f2d9a4}
.plant-detail-status[data-state=derated]::before,.plant-chip[data-state=derated]::before{background:#e0a21a}
.plant-detail>p{font-size:12px;line-height:1.7;color:var(--ink-2);margin:10px 0}
.plant-detail dl{margin:10px 0 6px;display:grid;grid-template-columns:1fr 1fr;gap:8px}
.plant-detail dl>div{padding:8px 10px;background:#f5f7fb;border:1px solid #e8ecf3;border-radius:9px;min-width:0}
.plant-detail dt{font-size:12px;color:var(--ink-2)}
.plant-detail dd{font-size:18px;font-weight:650;font-variant-numeric:tabular-nums;color:var(--ink);margin:0;white-space:nowrap}
.plant-detail dd small{font-size:12px;font-weight:400;color:var(--ink-2)}
.plant-load-bar{height:6px;border-radius:3px;background:#e4e8f0;overflow:hidden;margin:2px 0 10px}.plant-load-bar i{display:block;height:100%;background:var(--accent);border-radius:3px}
.plant-source{display:flex;flex-direction:column;gap:2px;margin:8px 0 12px;padding-top:10px;border-top:1px solid var(--line)}
.plant-source>span,.plant-source>small{font-size:12px;color:var(--ink-2)}.plant-source>b{font-size:12px;color:var(--ink);font-weight:500}
.plant-detail-actions{display:flex;flex-direction:column;gap:6px}
.plant-stage .plant-detail-actions button{display:flex;justify-content:space-between;align-items:center;gap:8px;width:100%;padding:9px 12px;text-align:left;font-size:13px}
.plant-stage .plant-detail-actions button[data-plant-inspect]{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.plant-stage .plant-detail-actions button[data-plant-inspect]:hover:not(:disabled){background:#2359e8;border-color:#2359e8}

/* 3D-anchored tags */
.plant-tags{position:absolute;inset:0;pointer-events:none;z-index:2;overflow:hidden}
.plant-mini-tag,.plant-selected-tag{position:absolute;left:0;top:0;display:flex;align-items:center;gap:6px;white-space:nowrap;border-radius:8px;background:rgba(255,255,255,.94);box-shadow:0 4px 14px rgba(35,52,96,.16);color:var(--ink);transition:opacity .2s ease;will-change:transform}
.plant-mini-tag{padding:3px 8px;font-size:12px;border:1px solid #e3e8f1}.plant-mini-tag b{font-weight:600}.plant-mini-tag span{color:var(--ink-2);font-variant-numeric:tabular-nums}
.plant-selected-tag{padding:5px 6px 5px 10px;font-size:12px;border:1.5px solid var(--accent);z-index:1}.plant-selected-tag b{font-size:13px;font-weight:650}
.plant-selected-tag::after{content:"";position:absolute;left:50%;bottom:-6px;width:10px;height:10px;background:#fff;border-right:1.5px solid var(--accent);border-bottom:1.5px solid var(--accent);transform:translateX(-50%) rotate(45deg)}
.plant-tag-value{font-weight:600;color:var(--accent-ink);font-variant-numeric:tabular-nums;padding-right:4px}
.plant-mini-tag[data-visible=false],.plant-selected-tag[data-visible=false]{opacity:0}

/* Overlays inside the canvas */
.plant-cover{position:absolute;inset:0;z-index:4;display:flex;align-items:center;justify-content:center;background:rgba(236,239,246,.94);color:var(--ink-2);padding:20px;text-align:center;font-size:13px}
.plant-failed{flex-direction:column;gap:12px}.plant-failed p{margin:0;overflow-wrap:anywhere}
.plant-failed button{border:1px solid var(--accent);border-radius:8px;padding:9px 15px;background:var(--accent);color:#fff}
.plant-touch-toggle{position:absolute;z-index:5;bottom:12px;right:12px;min-height:44px;max-width:55%;padding:8px 12px;border:1px solid var(--line);border-radius:10px;background:#fff;color:var(--ink);font:inherit;font-size:12px;cursor:pointer;box-shadow:var(--float-shadow)}
.plant-touch-toggle[aria-pressed=true]{background:var(--accent);border-color:var(--accent);color:#fff}
.plant-touch-hint{position:absolute;z-index:4;left:10px;bottom:64px;max-width:calc(100% - 20px);padding:6px 10px;margin:0;border-radius:8px;background:rgba(27,35,51,.82);color:#fff;font-size:12px;line-height:1.6;pointer-events:none}

/* Narrow cards: panels stack below/above the canvas instead of floating */
@container plant (max-width:900px){
  .plant-stage{height:auto;display:flex;flex-direction:column;gap:10px;padding:10px}
  .plant-canvas{position:relative;inset:auto;height:420px;border-radius:12px;order:1}
  .plant-float{position:static;max-width:none;width:auto;-webkit-backdrop-filter:none;backdrop-filter:none;background:#fff}
  .plant-float-top{order:0;width:auto;flex-direction:column;align-items:stretch;gap:4px}.plant-float-top .plant-stage-label{display:flex;flex-wrap:wrap}
  .plant-camera-tools{order:2;flex-direction:row;flex-wrap:wrap;justify-content:flex-start}.plant-tool-sep{width:1px;height:auto;margin:8px 2px}
  .plant-float-bottom{order:4}.plant-detail{order:3;width:auto;max-height:none}
}
@container plant (max-width:650px){
  .plant-heading{padding:15px;gap:10px}.plant-heading h2{font-size:18px}.plant-record-badge{max-width:100px}
  .plant-layout-tools{padding:12px 15px 7px;gap:7px}.plant-layout-tools>div>span{display:none}.plant-layout-tools form{flex-wrap:wrap}
  .plant-canvas{height:360px}.plant-stage{padding:8px;gap:8px}
  .plant-detail dl{grid-template-columns:1fr 1fr}
  .plant-lists{grid-template-columns:minmax(0,1fr)}.plant-lists details+details{border-left:0;border-top:1px solid #46484b}
  .plant-error{margin-inline:15px}.plant-kept-records{padding-inline:15px}
  .plant-mapping-legend{padding:10px 15px;gap:5px 12px}.plant-mapping-legend>small{flex-basis:100%}.plant-config>summary{padding-inline:15px}
  .plant-mini-tag{display:none}
}
.plant-stage-label{display:flex;gap:6px 12px;align-items:baseline;padding:4px 8px;font-size:12px}
.plant-stage-label b{font-weight:600;color:var(--ink)}.plant-stage-label span{color:var(--ink-2)}
.plant-scene[data-gesture-mode=scroll] .plant-stage-label{max-width:45%}
@media(prefers-reduced-motion:reduce){.plant-scene *{scroll-behavior:auto;transition:none!important}}
</style>
