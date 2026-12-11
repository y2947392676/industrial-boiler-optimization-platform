import {onUnmounted,ref} from 'vue'
import {request} from '../workbench'
import {emptyPage,historyQuery,parseExperimentPage,type ExperimentSummary,type HistoryFilter,type PageInfo} from '../contracts'

export function useExperimentHistory(){
  const experiments=ref<ExperimentSummary[]>([]),pagination=ref<PageInfo>(emptyPage())
  const filters=ref<HistoryFilter>({}),loading=ref(false),error=ref('')
  let sequence=0,controller:AbortController|undefined
  async function load(page=pagination.value.page,filter=filters.value){
    const token=++sequence;controller?.abort();controller=new AbortController()
    filters.value={...filter};loading.value=true;error.value=''
    try{
      const result=parseExperimentPage(await request<unknown>(`experiments/?${historyQuery(page,filter)}`,undefined,{signal:controller.signal}))
      if(token!==sequence)return
      experiments.value=result.experiments;pagination.value=result
    }catch(e){if(token===sequence)error.value=String(e)}finally{if(token===sequence)loading.value=false}
  }
  onUnmounted(()=>{sequence++;controller?.abort()})
  return {experiments,pagination,filters,loading,error,load}
}
