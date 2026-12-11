import {computed,onUnmounted,ref,type Ref} from 'vue'
import type {Experiment} from '../contracts'

export function useReplay(simulation: Ref<Experiment|null>) {
  const frame=ref(0), playing=ref(false), speed=ref(1)
  const steps=computed(()=>simulation.value?.timesteps??[])
  const timer=setInterval(()=>{
    if(!playing.value || !steps.value.length)return
    if(frame.value>=steps.value.length-1)playing.value=false
    else frame.value=Math.min(steps.value.length-1,frame.value+speed.value)
  },350)
  function reset(){frame.value=0;playing.value=false}
  onUnmounted(()=>clearInterval(timer))
  return {frame,playing,speed,steps,reset}
}
