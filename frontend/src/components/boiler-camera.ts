type Axis={x:number,y:number,z:number}

/** Distance that fits every AABB corner for this camera direction and aspect. */
export function boxCameraDistance(size:Axis,direction:Axis,verticalFov:number,aspect:number,padding=1.18):number {
  const length=Math.hypot(direction.x,direction.y,direction.z)
  if(!(length>0)||!Number.isFinite(length))return 10
  const toward={x:direction.x/length,y:direction.y/length,z:direction.z/length}
  let right={x:toward.z,y:0,z:-toward.x}
  let rightLength=Math.hypot(right.x,right.z)
  if(rightLength<1e-8){right={x:1,y:0,z:0};rightLength=1}
  right={x:right.x/rightLength,y:right.y/rightLength,z:right.z/rightLength}
  const up={x:toward.y*right.z-toward.z*right.y,y:toward.z*right.x-toward.x*right.z,z:toward.x*right.y-toward.y*right.x}
  const tanVertical=Math.tan(Math.max(1,Math.min(170,verticalFov))*Math.PI/360)
  const tanHorizontal=tanVertical*Math.max(.05,aspect)
  let distance=.35
  for(const sx of [-1,1])for(const sy of [-1,1])for(const sz of [-1,1]){
    const corner={x:size.x*sx/2,y:size.y*sy/2,z:size.z*sz/2}
    const horizontal=corner.x*right.x+corner.y*right.y+corner.z*right.z
    const vertical=corner.x*up.x+corner.y*up.y+corner.z*up.z
    const depth=corner.x*toward.x+corner.y*toward.y+corner.z*toward.z
    distance=Math.max(distance,depth+Math.abs(horizontal)*padding/tanHorizontal,depth+Math.abs(vertical)*padding/tanVertical)
  }
  return Number.isFinite(distance)?distance:10
}
