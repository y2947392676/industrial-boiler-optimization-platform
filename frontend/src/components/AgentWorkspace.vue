<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import AgentPanel from './AgentPanel.vue'
import {phrase,request,siteDateTime} from '../workbench'
const props=defineProps<{locale:string;actor?:{username:string;role:string}|null;initialEvent?:string}>()
const emit=defineEmits<{login:[]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
type EventChoice={key:string;kind:string;point:string;source:string;detected_at:string|null;condition_active:boolean;acknowledged:boolean|null;priority:number}
const selected=ref(props.initialEvent??''),events=ref<EventChoice[]>([]),failed=ref(false),loading=ref(true)
const allowed=computed(()=>!!props.actor&&['operator','admin'].includes(props.actor.role))
const evidenceLink=computed(()=>`#/workspace/events?${new URLSearchParams({event:selected.value})}`)
let active=true,controller:AbortController|undefined
watch(()=>props.initialEvent,value=>{selected.value=value??''})
function choose(){const url=new URL(window.location.href);if(selected.value)url.hash=`/workspace/assistant?${new URLSearchParams({event:selected.value})}`;else url.hash='/workspace/assistant';window.location.hash=url.hash}
async function load(){
 controller?.abort();controller=new AbortController();loading.value=true;failed.value=false
 try{
  // The server orders by handling priority, so unrecovered events are never pushed out by newer ones.
  const data=await request<{events:EventChoice[]}>('assistant/agent/event-choices/',undefined,{signal:controller.signal})
  if(!active)return
  events.value=data.events
 }catch{if(active)failed.value=true}finally{if(active)loading.value=false}
}
function eventState(event:EventChoice){return !event.condition_active?p('已恢复','Recovered','Восстановлено'):event.acknowledged===false?p('未恢复·待确认','Active · unacknowledged','Активно · не подтверждено'):p('未恢复','Active','Активно')}
function eventName(event:EventChoice){const kind=({missing:p('测量缺失','Missing measurement','Пропуск измерения'),above:p('超过上限','Above limit','Выше границы'),below:p('低于下限','Below limit','Ниже границы'),stale:p('数据超时','Data timeout','Тайм-аут данных'),forecast:p('预测偏差','Forecast deviation','Отклонение прогноза')} as Record<string,string>)[event.kind]??event.kind;const time=event.detected_at&&Number.isFinite(Date.parse(event.detected_at))?siteDateTime(event.detected_at,props.locale):p('时间未知','Time unknown','Время неизвестно');return `${eventState(event)} · ${kind} #${event.key.split(':')[1]} · ${event.point} · ${time} · ${event.source}`}
onMounted(load)
onUnmounted(()=>{active=false;controller?.abort()})
</script>
<template>
 <div class="agent-workspace" data-workspace="assistant">
  <section class="agent-context" aria-labelledby="agent-context-title">
   <div class="agent-context-heading"><div><h2 id="agent-context-title">{{p('选择分析对象','Choose what to review','Выберите объект анализа')}}</h2></div><a href="#/workspace/events" class="quiet-button">{{p('查看全部异常','All events','Все события')}}</a></div>
   <div class="agent-context-picker"><label for="agent-context-event">{{p('关联异常（可选）','Related event (optional)','Связанное событие (необязательно)')}}</label><select id="agent-context-event" v-model="selected" data-agent-context :disabled="loading" @change="choose"><option value="">{{p('直接提问，不指定事件','Ask without selecting an event','Вопрос без выбора события')}}</option><option v-if="selected&&!events.some(event=>event.key===selected)" :value="selected">{{p('指定事件','Selected event','Выбранное событие')}} · {{selected}}</option><option v-for="event in events" :key="event.key" :value="event.key">{{eventName(event)}}</option></select><a v-if="selected" class="quiet-button" :href="evidenceLink" data-agent-view-event>{{p('查看此事件证据','View event evidence','Данные этого события')}}</a></div>
   <p>{{p('按处理优先级列出前十条：未恢复且待确认优先，其次未恢复，再按严重等级和检测记录时间（莫斯科时间）。其他记录可从事件中心进入分析。','Up to ten records by handling priority: active unacknowledged first, then active, then by severity and detection record time (Moscow time). Open other records from the event center.','До десяти записей по приоритету: сначала активные неподтверждённые, затем активные, далее по важности и времени записи обнаружения (московское время). Остальные доступны в центре событий.')}}</p>
   <p v-if="failed" role="status">{{p('事件列表未载入，仍可直接提问。','The event list could not be loaded. You can still ask a question.','Список событий недоступен. Можно задать вопрос.')}} <button type="button" class="text-button" @click="load">{{p('重试','Retry','Повторить')}}</button></p>
  </section>
  <AgentPanel v-if="allowed" :key="selected" :locale="locale" :event="selected||undefined" />
  <section v-else class="agent-context" role="status"><h2>{{p('使用运维助手','Use the operations assistant','Использование помощника')}}</h2><p>{{p('提问需要操作员或管理员账号；事件证据可从事件中心查看。','Questions require an operator or administrator account. Event evidence is available in the event center.','Для вопросов нужна запись оператора или администратора. Данные доступны в центре событий.')}}</p><button v-if="!actor" type="button" class="primary-button" @click="emit('login')">{{p('登录后提问','Sign in to ask','Войти и задать вопрос')}}</button></section>
 </div>
</template>
<style scoped>
.agent-workspace{display:grid;gap:18px;min-width:0;max-width:1100px;margin:0 auto}.agent-context{background:var(--panel,#222427);border:1px solid var(--border,#464d58);border-radius:10px;padding:20px;min-width:0}.agent-context h2{font-size:17px;margin:0}.agent-context p{color:var(--muted,#b5b7bb);line-height:1.6;margin:6px 0 0}.agent-context-heading{display:flex;justify-content:space-between;align-items:center;gap:16px;flex-wrap:wrap}.agent-context a{min-height:44px;display:inline-flex;align-items:center;justify-content:center;text-decoration:none;box-sizing:border-box}.agent-context-picker{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 12px;margin-top:16px;align-items:center}.agent-context-picker label{grid-column:1/-1;font-size:13px}.agent-context select{min-width:0;width:100%;max-width:100%;min-height:44px;background:var(--bg,#181a1d);color:inherit;border:1px solid var(--border,#64748b);border-radius:6px;padding:8px;font:inherit}.agent-context :focus-visible{outline:2px solid var(--cyan,#83c7fa);outline-offset:3px}@media(max-width:600px){.agent-context{padding:14px}.agent-context-picker{grid-template-columns:minmax(0,1fr)}.agent-context-picker a{justify-self:start}}
</style>
