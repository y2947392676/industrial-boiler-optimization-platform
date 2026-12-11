type Point = {x:number,y:number,z:number}
type ProjectionPoint = {horizontal:number,vertical:number,depth:number}

/** Fit real scene points, avoiding the empty upper corners of a plant-wide AABB. */
export function fitPlantPoints(points:readonly Point[],direction:Point,verticalFov:number,aspect:number,padding=1.1):{target:Point,distance:number}|null {
  const length=Math.hypot(direction.x,direction.y,direction.z)
  if(!points.length||!Number.isFinite(length)||length<1e-8)return null
  const toward={x:direction.x/length,y:direction.y/length,z:direction.z/length}
  const rightLength=Math.hypot(toward.x,toward.z)
  const right=rightLength<1e-8?{x:1,y:0,z:0}:{x:toward.z/rightLength,y:0,z:-toward.x/rightLength}
  const up={x:toward.y*right.z,y:toward.z*right.x-toward.x*right.z,z:-toward.y*right.x}
  const tanVertical=Math.tan(Math.max(1,Math.min(170,verticalFov))*Math.PI/360)/Math.max(1,padding)
  const tanHorizontal=tanVertical*Math.max(.05,aspect)
  const projected:ProjectionPoint[]=[]
  let minDepth=Infinity,maxDepth=-Infinity,hLow=-Infinity,hHigh=Infinity,vLow=-Infinity,vHigh=Infinity
  for(const point of points){
    if(![point.x,point.y,point.z].every(Number.isFinite))continue
    const horizontal=point.x*right.x+point.y*right.y+point.z*right.z
    const vertical=point.x*up.x+point.y*up.y+point.z*up.z
    const depth=point.x*toward.x+point.y*toward.y+point.z*toward.z
    projected.push({horizontal,vertical,depth});minDepth=Math.min(minDepth,depth);maxDepth=Math.max(maxDepth,depth)
    hLow=Math.max(hLow,horizontal+tanHorizontal*depth);hHigh=Math.min(hHigh,horizontal-tanHorizontal*depth)
    vLow=Math.max(vLow,vertical+tanVertical*depth);vHigh=Math.min(vHigh,vertical-tanVertical*depth)
  }
  if(!projected.length)return null
  // Intersect all view-frustum half-spaces. This is the closest depth at which
  // both horizontal and vertical target intervals can contain every point.
  const cameraDepth=Math.max(maxDepth+.1,(hLow-hHigh)/(2*tanHorizontal),(vLow-vHigh)/(2*tanVertical))
  function screenCenter(axis:'horizontal'|'vertical',low:number,high:number):number {
    // Within the feasible target interval, center the actual perspective
    // silhouette rather than the world-coordinate bounding box.
    for(let step=0;step<30;step++){
      const middle=(low+high)/2;let min=Infinity,max=-Infinity
      for(const point of projected){const value=(point[axis]-middle)/(cameraDepth-point.depth);min=Math.min(min,value);max=Math.max(max,value)}
      if(min+max>0)low=middle;else high=middle
    }
    return (low+high)/2
  }
  const horizontal=screenCenter('horizontal',hLow-tanHorizontal*cameraDepth,hHigh+tanHorizontal*cameraDepth)
  const vertical=screenCenter('vertical',vLow-tanVertical*cameraDepth,vHigh+tanVertical*cameraDepth)
  const depth=(minDepth+maxDepth)/2
  return {target:{x:right.x*horizontal+up.x*vertical+toward.x*depth,y:up.y*vertical+toward.y*depth,z:right.z*horizontal+up.z*vertical+toward.z*depth},distance:cameraDepth-depth}
}
