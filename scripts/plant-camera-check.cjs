// Reproducible camera geometry check using the current GLB bounds and process layout.
// Uses the project's installed Three.js and TypeScript; no browser or service writes.
// Run from the project root: node scripts/plant-camera-check.cjs
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{createRequire}=require('node:module'),{pathToFileURL}=require('node:url');
const root=path.resolve(__dirname,'..'),local=createRequire(path.join(root,'frontend/package.json')),ts=local('typescript');
function loadTS(file){const filename=path.join(root,file),module={exports:{}};new Function('require','module','exports',ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022,esModuleInterop:true,resolveJsonModule:true}}).outputText)(createRequire(filename),module,module.exports);return module.exports}
(async()=>{
 const THREE=await import(pathToFileURL(path.join(path.dirname(local.resolve('three')),'three.module.js')).href);
 const {fitPlantPoints}=loadTS('frontend/src/components/plant-camera.ts'),{buildPlantLayout}=loadTS('frontend/src/plant-layout.ts');
 function modelBounds(file){const bytes=fs.readFileSync(path.join(root,file)),gltf=JSON.parse(bytes.toString('utf8',20,20+bytes.readUInt32LE(12))),parents=new Map(),worlds=new Map();gltf.nodes.forEach((n,i)=>(n.children||[]).forEach(c=>parents.set(c,i)));
  function world(i){if(worlds.has(i))return worlds.get(i);const n=gltf.nodes[i],m=new THREE.Matrix4();if(n.matrix)m.fromArray(n.matrix);else m.compose(new THREE.Vector3().fromArray(n.translation||[0,0,0]),new THREE.Quaternion().fromArray(n.rotation||[0,0,0,1]),new THREE.Vector3().fromArray(n.scale||[1,1,1]));if(parents.has(i))m.premultiply(world(parents.get(i)));worlds.set(i,m);return m}
  function descendants(i){return[i,...(gltf.nodes[i].children||[]).flatMap(descendants)]}
  function bounds(indices){const box=new THREE.Box3();for(const i of indices){const n=gltf.nodes[i];if(n.mesh!==undefined)for(const p of gltf.meshes[n.mesh].primitives){const a=gltf.accessors[p.attributes.POSITION];box.union(new THREE.Box3(new THREE.Vector3().fromArray(a.min),new THREE.Vector3().fromArray(a.max)).applyMatrix4(world(i)))}}return box}
  return {all:bounds(gltf.nodes.map((_,i)=>i)),byName:name=>bounds(descendants(gltf.nodes.findIndex(n=>n.name===name)))}
 }
 const boiler=modelBounds('frontend/src/assets/boiler-context.glb'),equipment=modelBounds('frontend/src/assets/plant-equipment.glb'),rows=[];
 for(const count of [1,8,12,100]){
  const layout=buildPlantLayout(count),points=[];
  function corners(box){for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z])points.push(new THREE.Vector3(x,y,z))}
  for(const b of layout.boilers)corners(boiler.all.clone().translate(new THREE.Vector3(...b.position)));
  for(const e of layout.equipment)corners(equipment.byName(e.assetGroup).translate(new THREE.Vector3(...e.position)));
  for(const pipe of layout.pipes)for(const p of pipe.points){const v=new THREE.Vector3(...p),extent=Math.max(.14,pipe.radius*1.8)*1.5;corners(new THREE.Box3(v.clone().addScalar(-extent),v.clone().addScalar(extent)))}
  const {min,max}=layout.building;for(const x of [min[0]-4,max[0]+4])for(const z of [min[2]-4,max[2]+4])points.push(new THREE.Vector3(x,-.07,z));
  corners(new THREE.Box3(new THREE.Vector3(-8.1,0,-3.8),new THREE.Vector3(max[0]-.9,9.04,Math.min(32.2,Math.max(...layout.boilers.map(b=>b.position[2]))+3.7)+.1)));
  for(const aspect of [.4,.8,1.6,2.12,2.6])for(const direction of [[-1,.9,1.2],[.001,1,.001],[1,.4,-1],[1,.03,1]]){
   const toward=new THREE.Vector3(...direction).normalize(),fit=fitPlantPoints(points,toward,38,aspect);assert(fit);
   const camera=new THREE.PerspectiveCamera(38,aspect,.05,10000),target=new THREE.Vector3(fit.target.x,fit.target.y,fit.target.z);camera.position.copy(target).addScaledVector(toward,fit.distance);camera.lookAt(target);camera.updateMatrixWorld();
   let minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity;for(const p of points){const n=p.clone().project(camera);assert(n.z>-1&&n.z<1);minX=Math.min(minX,n.x);maxX=Math.max(maxX,n.x);minY=Math.min(minY,n.y);maxY=Math.max(maxY,n.y)}
   assert(Math.max(Math.abs(minX),Math.abs(maxX),Math.abs(minY),Math.abs(maxY))<=1/1.1+1e-7,'view margin');assert(Math.abs(minX+maxX)<1e-7&&Math.abs(minY+maxY)<1e-7,'perspective centered');rows.push({count,aspect,direction,points:points.length,distance:fit.distance,limits:[minX,maxX,minY,maxY]});
  }
 }
 const reportPath=path.join(root,'docs/research/2026-10-08/plant-3d/validation/camera-projection.json');fs.mkdirSync(path.dirname(reportPath),{recursive:true});fs.writeFileSync(reportPath,JSON.stringify({passed:true,cases:rows.length,rows},null,2));console.log(JSON.stringify({passed:true,cases:rows.length,pointProjections:rows.reduce((s,r)=>s+r.points,0)}));
})().catch(error=>{console.error(error);process.exitCode=1});
