<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref,useId,watch} from 'vue'
import Icon from './AppIcon.vue'
import {ApiError,phrase,request} from '../workbench'
import {detail,submit,cancel,history} from '../agent/api'
import type {AgentRun,AgentAction,Citation} from '../agent/contracts'
// jobLink: where "view calculation and result" goes; the new interface passes its own Records page (2026-11-26).
const props=withDefaults(defineProps<{locale:string;event?:string;compact?:boolean;visible?:boolean;jobLink?:string}>(),{compact:false,visible:true,jobLink:'#/workspace/tasks'})
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
// Evidence button names keep only the start of the fact; the full text is on the page and the number keeps names unique.
const brief=(text:string)=>{const chars=Array.from(text.trim());return chars.length>20?chars.slice(0,20).join('').trimEnd()+'…':chars.join('')}
const uid='agent-'+useId().replace(/[^a-z0-9]/gi,'')
const input=ref<HTMLTextAreaElement>(),transcript=ref<HTMLElement>(),question=ref(''),run=ref<AgentRun|null>(null),past=ref<AgentRun[]>([])
const busy=ref(false),error=ref(''),snapshot=ref<{runId:number;payload:unknown}|null>(null),available=ref(false),mode=ref('live'),loaded=ref(false),restoring=ref(true)
let timer:ReturnType<typeof setInterval>|undefined,active=true,pending:Record<string,unknown>|null=null
watch(question,value=>{if(pending&&value.trim()!==pending.message)pending=null})
const running=computed(()=>!!run.value&&['queued','running'].includes(run.value.status))
const turns=computed(()=>[...past.value,...(run.value?[run.value]:[])])
const latest=computed(()=>run.value?.id)
const labels:Record<string,[string,string,string]>={queued:['排队中','Queued','В очереди'],running:['正在查询与分析…','Reading evidence…','Анализ данных…'],succeeded:['已完成，需人工核对','Completed; human review required','Завершено; нужна проверка'],failed:['任务失败','Task failed','Ошибка'],failed_validation:['回答未通过校验','Answer failed checks','Ответ не прошёл проверку'],cancelled:['已取消','Cancelled','Отменено'],interrupted:['任务已中断','Interrupted','Прервано'],limit_reached:['达到任务限制','Task limit reached','Достигнут лимит'],disabled:['助手尚未启用','Assistant is disabled','Помощник выключен']}
const status=computed(()=>run.value?p(...(labels[run.value.status]??labels.failed)):'')
const starters=computed(()=>[
 {label:p('核对异常','Review an event','Проверить событие'),question:p('请核对异常的证据和预测状态。','Review this warning and its forecast evidence.','Проверьте данные события и состояние прогноза.')},
 {label:p('查看预测','Forecast status','Статус прогноза'),question:p('请查看当前预测状态及其依据。','Review the current forecast status and its evidence.','Проверьте состояние прогноза и его основания.')},
 {label:p('仿真提议','Simulation proposal','Предложить расчёт'),question:p('请提出一次需求突增仿真任务。','Propose a demand-surge simulation task.','Предложите моделирование скачка потребности.')},
])
function focus(){if(props.visible)input.value?.focus({preventScroll:true})}
defineExpose({focus})
function prepare(value:string){question.value=value;focus()}
async function scrollLatest(){await nextTick();if(props.compact&&props.visible&&transcript.value)transcript.value.scrollTop=transcript.value.scrollHeight}
watch(()=>[run.value?.id,run.value?.status],scrollLatest)
watch(()=>props.visible,async value=>{if(value){await nextTick();focus();void scrollLatest()}})
async function refresh(){if(!active||!run.value||busy.value)return;try{const row=await detail(run.value.id);if(active)run.value=row}catch{if(active)error.value=p('状态读取失败，可稍后重试。','Could not refresh status. Retry later.','Не удалось обновить состояние.')}}
async function send(){
 if(busy.value||running.value||!available.value||!question.value.trim())return
 busy.value=true;error.value='';snapshot.value=null
 if(!pending)pending={message:question.value.trim(),language:props.locale,event_context:props.event??'',request_key:crypto.randomUUID(),...(run.value?{conversation_id:run.value.conversation_id,...(run.value.status==='succeeded'?{parent_run_id:run.value.id}:{})}:{})}
 try{const row=await submit(pending);if(active){if(run.value&&!past.value.some(turn=>turn.id===run.value!.id))past.value=[...past.value,run.value].slice(-7);run.value=row;pending=null;question.value=''}}catch(caught){if(active)error.value=caught instanceof ApiError&&caught.code==='user_queue_full'?p('你的进行中任务已达上限，请等待完成或取消后重试。','You have reached your active task limit. Wait or cancel a task before retrying.','Достигнут ваш лимит активных задач. Дождитесь завершения или отмените задачу.'):p('提交未确认。可重试同一请求，避免重复任务。','Submission was not confirmed. Retry the same request.','Отправка не подтверждена. Повторите тот же запрос.')}finally{busy.value=false}
}
function handleEnter(event:KeyboardEvent){if(event.key==='Enter'&&!event.shiftKey&&!event.ctrlKey&&!event.altKey&&!event.metaKey&&!event.isComposing){event.preventDefault();void send()}}
async function stop(){if(!run.value)return;busy.value=true;try{run.value=await cancel(run.value.id)}catch{error.value=p('取消请求失败，请重试。','Could not cancel. Retry.','Не удалось отменить.')}finally{busy.value=false}}
async function locate(turn:AgentRun,citation:Citation){
 try{const record=turn.steps?turn:await detail(turn.id);const step=record.steps?.find(s=>s.index===citation.step);if(!step?.evidence_id)return;const payload=await request(`assistant/agent/evidence/${step.evidence_id}/`);if(active)snapshot.value={runId:turn.id,payload}}
 catch{if(active)error.value=p('证据读取失败。','Evidence could not be read.','Не удалось прочитать данные.')}
}
async function decide(turn:AgentRun,action:AgentAction,decision:'confirm'|'reject'){
 busy.value=true;error.value=''
 try{await request(`assistant/agent/actions/${action.id}/${decision}/`,{sha256:action.sha256});const row=await detail(turn.id);if(active){if(run.value?.id===row.id)run.value=row;else past.value=past.value.map(item=>item.id===row.id?row:item)}}catch{if(active)error.value=p('操作失败；请检查权限、有效期和任务状态。','Action failed. Check access, expiry and task status.','Действие не выполнено. Проверьте права, срок и состояние.')}finally{busy.value=false}
}
function actionLabel(value:string){return ({pending:p('等待你确认','Waiting for your confirmation','Ожидает подтверждения'),confirmed:p('已确认提交','Confirmed and submitted','Подтверждено и отправлено'),rejected:p('已拒绝','Rejected','Отклонено'),expired:p('已过期','Expired','Срок истёк')} as Record<string,string>)[value]??p('请核对状态','Review status','Проверьте статус')}
function parameters(action:AgentAction){return action.arguments.configuration??action.arguments}
function proposalSummary(action:AgentAction){
 const value=parameters(action) as Record<string,unknown>
 if(action.tool==='propose_optimization')return `${p('蒸汽需求','Steam demand','Потребность в паре')}: ${value.demand??'—'} · ${p('策略','Strategy','Стратегия')}: ${value.strategy??'—'}`
 const scenario=({surge:p('需求突增','Demand surge','Скачок потребности'),steady:p('稳定需求','Steady demand','Постоянная потребность'),derating:p('出力受限','Derating','Снижение мощности')} as Record<string,string>)[String(value.scenario)]??String(value.scenario??'—')
 return `${scenario} · ${p('需求倍率','Demand multiplier','Множитель потребности')} ${value.demand_scale??'—'} · ${value.horizon??'—'} ${p('分钟','minutes','минут')} · ${p('随机种子','Seed','Seed')} ${value.seed??'—'}`
}

onMounted(async()=>{
 try{
  const info=await request<{agent_enabled:boolean;mode:string}>('assistant/agent/status/')
  if(!active)return;available.value=info.agent_enabled;mode.value=info.mode;loaded.value=true
  const rows=await history();if(!active)return
  run.value=rows.find(row=>row.event_context===(props.event??''))??null
  if(run.value){const current=run.value;const previous=rows.filter(row=>row.conversation_id===current.conversation_id&&row.id<current.id).sort((a,b)=>a.id-b.id).slice(-7);const records=await Promise.all(previous.map(row=>detail(row.id)));if(!active)return;past.value=records;await refresh()}
 }catch{if(active)error.value=p('助手服务暂不可用，请检查平台是否仍在运行。','Assistant unavailable. Check that the platform is still running.','Помощник недоступен. Проверьте, работает ли платформа.')}
 if(active){restoring.value=false;timer=setInterval(()=>{if(!document.hidden&&running.value)void refresh()},1500);if(props.compact&&props.visible)focus();void scrollLatest()}
})
onUnmounted(()=>{active=false;clearInterval(timer)})
</script>
<template>
 <section class="agent-panel" :class="{'agent-compact':compact}" :aria-labelledby="uid+'-title'" data-agent-panel>
  <h2 :id="uid+'-title'" :class="compact?'sr-only':'agent-heading'">{{p('与运维助手对话','Chat with the operations assistant','Диалог с помощником')}}</h2>
  <div class="agent-mode">
   <p v-if="loaded&&mode!=='live'" class="agent-offline" data-agent-offline>{{compact?p('离线演练 · 不调用真实模型','Offline demo · no live model calls','Офлайн-демо · без вызовов модели'):p('离线演练：假客户端或录制回放，不代表真实模型效果。','OFFLINE UI FIXTURE: fake client or recorded replay; not model quality.','Офлайн-проверка: тестовый клиент или запись; не качество модели.')}}</p>
   <p v-if="loaded&&!available">{{p('助手保持关闭，可查看已有记录。','The assistant is disabled. Saved records remain available.','Помощник выключен. Сохранённые записи доступны.')}}</p>
   <p v-if="!loaded&&!error" role="status">{{p('正在连接助手…','Connecting to the assistant…','Подключение помощника…')}}</p>
   <p v-if="event" class="agent-context-note">{{p('关联事件','Related event','Связанное событие')}} · {{event}}</p>
  </div>
  <div ref="transcript" class="agent-transcript" data-agent-transcript role="log" aria-live="polite" aria-relevant="additions text">
   <div v-if="!turns.length" class="agent-welcome"><span class="agent-avatar"><Icon name="robot" :size="23"/></span><div><strong>{{p('你好，我是运维助手','Hello, I am your operations assistant','Здравствуйте, я помощник оператора')}}</strong><p>{{p('你可以询问异常依据、预测记录，或提出需要人工确认的仿真任务。','Ask about event evidence, forecast records, or a simulation proposal that needs your confirmation.','Спросите о данных событий, прогнозах или расчёте, требующем вашего подтверждения.')}}</p></div></div>
   <article v-for="turn in turns" :key="turn.id" class="agent-turn" :data-agent-turn="turn.id" :data-current-turn="turn.id===latest?'true':undefined">
    <div class="agent-user-message"><span class="agent-speaker">{{p('你','You','Вы')}}</span><p>{{turn.message}}</p></div>
    <div v-if="turn.final_answer" class="agent-bot-message" data-agent-answer><span class="agent-avatar"><Icon name="robot" :size="21"/></span><div class="agent-answer-bubble"><strong>{{turn.final_answer.summary}}</strong>
     <ul v-if="turn.final_answer.observations.length"><li v-for="(observation,index) in turn.final_answer.observations" :key="index">{{observation.text}}<div class="agent-citations"><button v-for="(citation,i) in observation.citations" :key="i" type="button" :disabled="restoring" :aria-label="`${p('查看证据','View evidence','Проверить данные')}: ${brief(observation.text)} (${index+1}.${i+1})`" @click="locate(turn,citation)"><Icon name="data" :size="13"/>{{p('查看证据','View evidence','Проверить данные')}} {{index+1}}.{{i+1}}</button></div></li></ul>
     <p v-for="(cause,index) in turn.final_answer.possible_causes" :key="index">{{p('待核实','Unverified','Требует проверки')}}：{{cause.text}}</p>
     <ul v-if="turn.final_answer.checks.length"><li v-for="(text,index) in turn.final_answer.checks" :key="index">{{text}}</li></ul>
     <details v-if="turn.final_answer.limitations.length" class="agent-limits"><summary>{{p('适用范围与局限','Scope & limitations','Область применения')}}</summary><p v-for="(text,index) in turn.final_answer.limitations" :key="index">{{text}}</p></details>
    </div></div>
    <p v-if="turn.error_code" class="agent-error">{{p('状态类别','Status category','Категория')}} · {{turn.error_code}}</p>
    <article v-for="action in turn.actions" :key="action.id" class="agent-action" data-agent-action :data-action-status="action.status">
     <h3>{{action.tool==='propose_optimization'?p('优化计算提议','Optimization proposal','Предложение оптимизации'):p('仿真计算提议','Simulation proposal','Предложение моделирования')}}</h3><p class="agent-action-status">{{actionLabel(action.status)}}</p>
     <p class="agent-action-summary">{{proposalSummary(action)}}</p>
     <details class="agent-parameters"><summary>{{p('查看计算参数','Review calculation parameters','Проверить параметры расчёта')}}</summary><pre>{{JSON.stringify(parameters(action),null,2)}}</pre></details>
     <template v-if="action.status==='pending'"><button type="button" class="agent-primary" :disabled="busy" data-agent-confirm @click="decide(turn,action,'confirm')">{{p('确认并提交计算','Confirm calculation','Подтвердить расчёт')}}</button><button type="button" :disabled="busy" data-agent-reject @click="decide(turn,action,'reject')">{{p('拒绝','Reject','Отклонить')}}</button></template>
     <p v-if="action.job_id"><a class="agent-job-link" :href="props.jobLink">{{p('查看计算任务与结果','View calculation and result','Открыть расчёт и результат')}}</a></p>
    </article>
    <details v-if="turn.steps" data-agent-trace class="agent-trace"><summary>{{p('工具执行记录','Tool execution record','Запись выполнения')}} · {{mode==='live'?p('模型请求','Model requests','Запросы модели'):p('离线脚本回合','Offline script rounds','Шаги тестового сценария')}} {{turn.model_requests}} · {{p('工具调用','Tool calls','Вызовы инструментов')}} {{turn.tool_calls}}</summary><ol><li v-for="step in turn.steps" :key="step.index">{{step.kind}} {{step.tool_name}} · {{step.status}}<pre v-if="step.tool_name">{{JSON.stringify(step.arguments,null,2)}}</pre></li></ol></details>
    <section v-if="snapshot?.runId===turn.id" class="agent-evidence"><h3>{{p('分析时保存的证据','Saved analysis evidence','Сохранённые данные')}}</h3><pre>{{JSON.stringify(snapshot.payload,null,2)}}</pre></section>
   </article>
   <p role="status" class="agent-status" data-agent-status>{{status}}</p><p v-if="error" class="agent-error" role="alert">{{error}}</p>
  </div>
  <form class="agent-composer" @submit.prevent="send">
   <div class="agent-starters" :aria-label="p('常用问题','Suggested questions','Примеры вопросов')"><button v-for="starter in starters" :key="starter.label" type="button" :disabled="busy||running||!available" data-agent-starter @click="prepare(starter.question)">{{starter.label}}</button></div>
   <label :for="uid+'-question'" class="sr-only">{{p('问题或追问','Question or follow-up','Вопрос или уточнение')}}</label>
   <div class="agent-input-row"><textarea :id="uid+'-question'" ref="input" v-model="question" maxlength="2000" rows="2" :placeholder="p('输入你的问题…','Type your question…','Введите вопрос…')" :disabled="busy||running||!available" data-agent-question @keydown="handleEnter"/><button type="submit" class="agent-send agent-primary" :disabled="busy||running||!available||!question.trim()" data-agent-send :aria-label="p('发送问题','Send question','Отправить вопрос')"><Icon name="arrow" :size="21"/></button></div>
   <div class="agent-composer-foot"><small>{{p('AI辅助分析，重要结论请核对','AI assistance; verify important conclusions','Проверяйте важные выводы AI')}}</small><button v-if="running" type="button" :disabled="busy" @click="stop">{{p('取消任务','Cancel task','Отменить')}}</button></div>
  </form>
 </section>
</template>
<style scoped>
.agent-panel{display:flex;flex-direction:column;width:100%;min-width:0;box-sizing:border-box;border:1px solid var(--border,#454950);border-radius:16px;background:var(--panel,#222427);color:var(--text,#eef0f4);font-size:14px;line-height:1.65;overflow:hidden}.agent-heading{font-size:18px;margin:0;padding:20px 22px 0}.agent-mode{padding:0 20px}.agent-mode p{margin:12px 0 0}.agent-offline{font-size:var(--fs-meta);padding:8px 12px;background:#a8852814;border:1px solid #b6965466;border-radius:8px;color:#eed9a8}.agent-context-note{font-size:var(--fs-meta);color:var(--muted,#bec3cd)}.agent-transcript{padding:22px;min-width:0;overflow-wrap:anywhere}.agent-panel:not(.agent-compact) .agent-transcript{max-height:440px;overflow:auto;overscroll-behavior:contain}.agent-welcome,.agent-bot-message{display:flex;align-items:flex-start;gap:10px}.agent-welcome p{margin:7px 0;color:var(--muted,#bec3cd)}.agent-avatar{display:inline-flex;align-items:center;justify-content:center;flex:0 0 34px;width:34px;height:34px;border-radius:12px;color:#b5d4ff;background:#314968}.agent-turn{display:grid;gap:12px;margin:0 0 22px;min-width:0}.agent-user-message{justify-self:end;max-width:88%;border-radius:15px 15px 4px 15px;padding:9px 14px;background:#365d8b;color:#f4f7fc}.agent-speaker{font-size:var(--fs-caption);color:#d6e6fa}.agent-user-message p{margin:0;white-space:pre-wrap}.agent-answer-bubble{background:var(--bg,#181b20);border:1px solid var(--border,#454950);border-radius:4px 14px 14px 14px;padding:12px 14px;min-width:0;flex:1}.agent-answer-bubble p{margin:8px 0}.agent-answer-bubble ul{padding-left:19px;margin:8px 0}.agent-answer-bubble li{margin:5px 0}.agent-panel button{font:inherit;cursor:pointer;min-height:40px;border:1px solid var(--border,#454950);border-radius:8px;padding:7px 11px;background:var(--bg,#181b20);color:inherit}.agent-panel button:disabled{opacity:.5;cursor:default}.agent-panel :focus-visible{outline:2px solid #9cc8ff;outline-offset:3px}.agent-citations{display:flex;gap:5px;flex-wrap:wrap;margin-top:6px}.agent-citations button{display:inline-flex;gap:5px;align-items:center;font-size:var(--fs-meta);min-height:32px;padding:4px 8px;color:#b5d4ff}.agent-limits,.agent-trace{font-size:var(--fs-meta);color:var(--muted,#bec3cd)}.agent-panel summary{cursor:pointer;min-height:32px;display:flex;align-items:center;gap:7px}.agent-panel summary::before{content:'+';font-size:16px}.agent-panel details[open]>summary::before{content:'−'}.agent-panel pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;font-size:var(--fs-meta);max-width:100%}.agent-panel h3{font-size:14px;margin:0}.agent-action,.agent-evidence{padding:12px;border:1px solid #aa8b5666;border-radius:10px;background:#a885280a}.agent-action-status{color:#eed9a8;margin:4px 0 8px}.agent-action button{margin:10px 8px 0 0}.agent-job-link{color:#b5d4ff;min-height:40px;display:inline-flex;align-items:center}.agent-status{font-size:var(--fs-meta);color:var(--muted,#bec3cd);margin:0}.agent-error{color:#ffb9b1;font-size:13px}.agent-composer{margin-top:auto;padding:14px 18px 10px;border-top:1px solid var(--border,#454950);background:var(--panel,#222427)}.agent-starters{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.agent-starters button{font-size:var(--fs-meta);min-height:32px;padding:4px 9px;border-radius:8px;background:var(--bg,#181b20);color:var(--muted,#bec3cd)}.agent-input-row{display:flex;gap:8px;align-items:flex-end}.agent-panel textarea{font:inherit;flex:1;min-width:0;box-sizing:border-box;resize:vertical;min-height:64px;max-height:150px;background:var(--bg,#181b20);color:inherit;border:1px solid var(--border,#454950);border-radius:10px;padding:10px 12px;line-height:1.5}.agent-panel textarea::placeholder{color:var(--muted,#bec3cd)}.agent-panel .agent-primary{background:#729ee0;border-color:#729ee0;color:#111c2b;font-weight:600}.agent-panel .agent-send{flex:0 0 42px;width:42px;min-height:42px;display:flex;align-items:center;justify-content:center;padding:8px}.agent-composer-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:6px;color:var(--muted,#bec3cd)}.agent-composer-foot small{font-size:var(--fs-caption)}.agent-composer-foot button{min-height:30px;font-size:var(--fs-meta);padding:3px 8px}.agent-compact{height:100%;border:0;border-radius:0;font-size:13px}.agent-compact .agent-mode{padding:0 14px}.agent-compact .agent-offline{padding:6px 9px;margin-top:10px}.agent-compact .agent-transcript{flex:1;overflow:auto;overscroll-behavior:contain;min-height:0;padding:16px 14px}.agent-compact .agent-composer{padding:12px 14px 8px}.agent-compact .agent-avatar{flex-basis:30px;width:30px;height:30px}.agent-compact .agent-answer-bubble{padding:10px 12px}.agent-compact .agent-welcome strong{font-size:14px}@media(max-width:480px){.agent-transcript{padding:16px 12px}.agent-mode{padding:0 12px}.agent-composer{padding:12px}.agent-heading{padding:16px 12px 0}.agent-user-message{max-width:92%}}
</style>
