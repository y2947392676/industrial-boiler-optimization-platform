import {request} from '../workbench'
import type {Bootstrap,Experiment} from '../contracts'
import type {EngineeringValidationReport} from '../components/engineering-copy'

/** Take a snapshot before awaiting evidence; never attach a mismatched current model. */
export async function exportExperimentReport(simulation:Experiment,boot:Bootstrap|null,language:string,scope:string){
  const experiment=JSON.parse(JSON.stringify(simulation)) as Experiment
  let engineeringControl:unknown=null
  const controlHash=experiment.metadata?.engineering_validation?.control_report_sha256
  if(controlHash){
    try{
      const latest=await request<EngineeringValidationReport & {components?:{control?:{status?:string}}}>('engineering/')
      if(latest.source_hashes_valid&&latest.components?.control?.status==='ready'&&latest.provenance?.report_sha256?.control===controlHash)
        engineeringControl={schema_version:latest.schema_version,report_sha256:controlHash,boundary:latest.boundary,comparisons:latest.comparisons,limitations:latest.limitations,provenance:latest.provenance}
    }catch{/* Original experiment fingerprints remain intact if current evidence is unavailable. */}
  }
  const report={title:'STEAMLAB',language,exported_at:new Date().toISOString(),scope,sources:boot?.sources??[],models:boot?.models,
    control_model:experiment.metadata?.predictor?.report_sha256===boot?.control_model?.report_sha256&&!!boot?.control_model?.report_sha256?boot.control_model:null,
    engineering_control:engineeringControl,
    model_report_scope:'Public-model reports describe currently installed comparisons. Control evidence is attached only when its verified SHA256 matches this experiment. The experiment retains its original fingerprints. The independent non-isothermal header is not used by this experiment.',experiment}
  const url=URL.createObjectURL(new Blob([JSON.stringify(report,null,2)],{type:'application/json;charset=utf-8'}))
  const link=document.createElement('a');link.href=url;link.download=`STEAMLAB-${experiment.experiment_id??'run'}-${language}.json`;link.click()
  setTimeout(()=>URL.revokeObjectURL(url),1000)
}
