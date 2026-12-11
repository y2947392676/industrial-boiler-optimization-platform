<script setup lang="ts">
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {phrase,request} from '../workbench'
import HistoryFilters from './HistoryFilters.vue'
import InfoHint from './InfoHint.vue'
import PaginationControls from './PaginationControls.vue'
import AccountAccess from './AccountAccess.vue'
import type {AuthMode} from '../navigation'
import {emptyPage,historyQuery,type HistoryFilter,type PageInfo} from '../contracts'
import {parseJob,parseJobList,jobLabel,jobError,roleLabel,type Session,type Job,type JobList,type Health} from '../runtime'
const props=defineProps<{locale:string,session:Session|null,initialTab?:string,embedded?:boolean,refreshInterval?:number}>()
const emit=defineEmits<{session:[value:Session],auth:[mode:AuthMode],openJob:[job:Job],track:[job:Job]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const tab=ref(props.initialTab??'tasks'),pending=ref(0),busy=computed(()=>pending.value>0),error=ref(''),message=ref('')
const taskPage=ref<PageInfo>(emptyPage()),taskFilters=ref<HistoryFilter>({})
const jobs=ref<Job[]>([]),health=ref<Health|null>(null)
const isAdmin=computed(()=>props.session?.user?.role==='admin')
const errorMessage=computed(()=>{
  const code=error.value.replace(/^ApiError:\s*/, '')
  const labels:Record<string,[string,string,string]>={
    invalid_credentials:['用户名或密码不正确，或账号已停用。','Incorrect username or password, or the account is disabled.','Неверное имя или пароль, либо учётная запись отключена.'],
    authentication_required:['登录已失效，请重新登录。','Your session expired. Sign in again.','Сеанс завершён. Войдите снова.'],
    permission_denied:['当前账号没有执行此操作的权限。','Your account does not have permission for this action.','У этой учётной записи нет прав на действие.'],
    last_admin_required:['至少需要保留一名启用的管理员。','Keep at least one active administrator.','Должен оставаться хотя бы один активный администратор.'],
    login_throttled:['登录失败次数较多，请稍后再试。','Too many failed sign-in attempts. Try again later.','Слишком много неудачных попыток входа. Попробуйте позже.'],
    csrf_failed:['会话校验已失效，请刷新页面后再试。','Session verification expired. Reload the page and try again.','Проверка сеанса устарела. Обновите страницу.'],
    setup_already_completed:['管理员已由另一会话建立，请使用已有账号登录。','An administrator has already been created. Sign in with an existing account.','Администратор уже создан. Войдите в существующую учётную запись.'],
  }
  return labels[code]?phrase(props.locale,...labels[code]):error.value
})
interface AuditEvent{id:number;created_at:string;actor:string;action:string;target:string;details:Record<string,unknown>}
const events=ref<AuditEvent[]>([]),auditPage=ref(1),hasNext=ref(false)
const queue=computed(()=>health.value?.queue as Record<string,number>|undefined)
const lastBackup=computed(()=>health.value?.last_backup as {status?:string,created_at?:string,filename?:string,size_bytes?:number,checked_at?:string,verification?:string}|undefined)
const retryKeys=new Map<string,string>()
const tabs=computed(()=>[
  {key:'tasks',label:p('任务记录','Tasks','Задачи')},
  {key:'health',label:p('运行状态','Service status','Состояние службы')},
  {key:'account',label:p('账号与权限','Account & access','Учётная запись')},
  ...(isAdmin.value?[{key:'audit',label:p('操作审计','Audit trail','Журнал действий')}]:[]),
])
let timer:ReturnType<typeof setInterval>|undefined
let mounted=true,sequence=0
const timestamp=(value:string|null)=>value?new Date(value).toLocaleString(props.locale==='zh'?'zh-CN':props.locale):'—'
function readable(value:unknown):string {
  if(value===null||value===undefined)return p('尚无记录','No record','Нет записи')
  if(typeof value==='boolean')return value?p('正常','OK','Норма'):p('待检查','Check needed','Требует проверки')
  if(typeof value==='object')return JSON.stringify(value,null,2)
  return String(value)
}
function healthText(value:unknown):string {
  const source=typeof value==='object'&&value!==null?value as Record<string,unknown>:{}
  const state=typeof value==='string'?value:String(source.status??'')
  const labels:Record<string,[string,string,string]>={ok:['正常','Healthy','Норма'],healthy:['正常','Healthy','Норма'],ready:['就绪','Ready','Готово'],running:['运行中','Running','Работает'],stale:['心跳过期','Heartbeat stale','Устаревший сигнал'],missing:['未启动','Not started','Не запущено'],unavailable:['不可用','Unavailable','Недоступно'],degraded:['需要检查','Needs attention','Требует внимания'],error:['异常','Error','Ошибка'],none:['尚无记录','No record','Нет записи']}
  return labels[state]?phrase(props.locale,...labels[state]):readable(value)
}
async function load(silent=false){
  const current=++sequence
  if(!silent){pending.value++;error.value=''}
  try{
    if(tab.value==='tasks'){
      const result=parseJobList(await request<unknown>(`jobs/?${historyQuery(taskPage.value.page,taskFilters.value)}`))
      if(mounted&&current===sequence){jobs.value=result.jobs;taskPage.value=result}
    }else if(tab.value==='health'){
      const result=await request<Health>('ops/health/')
      if(mounted&&current===sequence)health.value=result
    }else if(tab.value==='audit'&&isAdmin.value){
      const result=await request<{events:AuditEvent[],has_next:boolean}>(`ops/audit/?page=${auditPage.value}`)
      if(mounted&&current===sequence){events.value=result.events;hasNext.value=result.has_next}
    }
  }catch(e){if(mounted&&current===sequence)error.value=String(e)}
  finally{if(!silent)pending.value--}
}
async function act(action:()=>Promise<void>){pending.value++;error.value='';message.value='';try{await action()}catch(e){error.value=String(e)}finally{pending.value--}}
async function jobAction(job:Job,action:'cancel'|'retry'){await act(async()=>{
  if(action==='retry'&&!retryKeys.has(job.id))retryKeys.set(job.id,crypto.randomUUID())
  const identity=props.session?.user?.username
  const result=parseJob(await request<unknown>(`jobs/${job.id}/${action}/`,action==='retry'?{idempotency_key:retryKeys.get(job.id)}:{}))
  if(!mounted||identity!==props.session?.user?.username)return
  retryKeys.delete(job.id)
  emit('track',result);await load();message.value=action==='retry'?p('已建立新的重试任务，原记录保留。','A new retry task was created; the original record is preserved.','Создана новая задача; исходная запись сохранена.'):p('取消请求已记录。','Cancellation recorded.','Запрос отмены зарегистрирован.')
})}
async function backup(){await act(async()=>{await request('ops/backup/',{});await load();message.value=p('数据库备份已创建并校验。模型与数据文件仍须按运行手册保留。','Database backup created and checked. Retain model and data files as described in the runbook.','Резервная копия базы создана и проверена. Сохраните также файлы моделей и данных по инструкции.')})}
async function verifyBackup(){await act(async()=>{await request('ops/backup/verify/',{});await load();message.value=p('已完成数据库备份深度校验。','Deep database backup verification completed.','Глубокая проверка резервной копии завершена.')})}
async function queryTasks(page:number,filters=taskFilters.value){taskPage.value={...taskPage.value,page};taskFilters.value={...filters};await load()}
watch(tab,()=>{error.value='';message.value='';load()})
watch(()=>props.initialTab,value=>{if(value&&['tasks','health','account','audit'].includes(value))tab.value=value==='audit'&&!isAdmin.value?'account':value})
watch(()=>props.session?.user?.username,()=>{sequence++;jobs.value=[];events.value=[];taskPage.value=emptyPage();load()})
watch(isAdmin,value=>{if(!value&&tab.value==='audit')tab.value='account'})
function startPolling(){
  clearInterval(timer)
  const seconds=typeof props.refreshInterval==='number'&&Number.isFinite(props.refreshInterval)&&props.refreshInterval>=5?props.refreshInterval:5
  timer=setInterval(()=>{if(!busy.value&&(tab.value==='tasks'||tab.value==='health'))load(true)},seconds*1000)
}
watch(()=>props.refreshInterval,()=>{if(mounted)startPolling()})
onMounted(()=>{load();startPolling()})
onUnmounted(()=>{mounted=false;sequence++;clearInterval(timer)})
</script>
<template>
  <div class="operations-center" data-operations-center>
    <div v-if="!embedded" class="ops-intro"><div><span class="eyebrow">{{tab==='account'?p('工作空间访问','WORKSPACE ACCESS','ДОСТУП К РАБОЧЕЙ СРЕДЕ'):p('本地服务','LOCAL SERVICE','ЛОКАЛЬНАЯ СЛУЖБА')}}</span><h3>{{tab==='account'?p('账号与权限','Account & access','Учётная запись и доступ'):p('知道谁操作、任务到哪一步、异常如何恢复。','Trace actions, task status and recovery.','Действия, состояние задач и восстановление.')}}</h3></div><span class="actor-badge">{{session?.user?`${session.user.username} · ${roleLabel(session.user.role,locale)}`:p('访客 · 只读','Guest · read only','Гость · только чтение')}}</span></div>
    <nav v-if="!embedded" class="ops-tabs" :aria-label="p('运行管理','Operations management','Управление службой')"><button v-for="item in tabs" :key="item.key" :data-ops-tab="item.key" :aria-pressed="tab===item.key" :class="{selected:tab===item.key}" @click="tab=item.key">{{item.label}}</button></nav>
    <div v-if="error" class="ops-error" role="alert"><b>{{p('操作未完成','Operation incomplete','Операция не завершена')}}</b><p>{{errorMessage}}</p><button class="quiet-button" :disabled="busy" @click="load()">{{p('重新加载','Reload','Обновить')}}</button></div>
    <p v-if="message" class="ops-message" role="status">{{message}}</p>
    <section v-if="tab==='tasks'" class="ops-section">
      <header><div class="info-hint-row"><h3>{{p('任务状态与结果','Task status & results','Состояние задач и результаты')}}</h3><InfoHint :label="p('说明','About this','Пояснение')">{{p('刷新页面不会重复提交。失败或中断保留记录，重试会创建新任务。','Reloading does not resubmit tasks. Failures and interruptions remain recorded; retries create new tasks.','Обновление страницы не отправляет задачу повторно. Ошибки сохраняются; повторный запуск создаёт новую задачу.')}} {{p('按当前权限检索完整任务历史；运行中不显示虚构的完成百分比。','Search all tasks visible to your account. Running tasks do not display estimated percentages.','Поиск всех доступных задач. Процент выполнения не выдумывается.')}}</InfoHint></div><button class="quiet-button" :disabled="busy" @click="load()">{{p('刷新','Refresh','Обновить')}}</button></header>
      <HistoryFilters :locale="locale" :filters="taskFilters" tasks :busy="busy" @apply="queryTasks(1,$event)"/>
      <p v-if="!jobs.length" class="ops-empty">{{busy?p('正在加载…','Loading…','Загрузка…'):p('暂无可见任务。登录后可提交新的计算。','No visible tasks. Sign in to submit a calculation.','Нет доступных задач. Войдите для запуска расчёта.')}}</p>
      <article v-for="job in jobs" :key="job.id" class="job-card" :data-job-id="job.id"><div class="job-heading"><b>{{job.kind==='simulation'?p('动态仿真','Dynamic simulation','Динамическая модель'):p('优化计算','Optimization','Оптимизация')}}</b><span :class="['job-state',job.status]">{{jobLabel(job.status,locale)}}</span></div><code>{{job.id}}</code><dl><div><dt>{{p('提交时间','Submitted','Отправлена')}}</dt><dd>{{timestamp(job.created_at)}}</dd></div><div><dt>{{p('开始时间','Started','Запущена')}}</dt><dd>{{timestamp(job.started_at)}}</dd></div><div><dt>{{p('结束时间','Finished','Завершена')}}</dt><dd>{{timestamp(job.finished_at)}}</dd></div></dl><p v-if="jobError(job)" class="job-error">{{jobError(job)}}</p><p v-if="job.retry_of" class="muted">{{p('重试来源','Retry of','Повтор задачи')}}: {{job.retry_of}}</p><div class="ops-buttons"><button v-if="job.status==='succeeded'" class="primary-button" @click="emit('openJob',job)">{{p('查看结果','Open result','Открыть результат')}}{{job.experiment_id?` · #${job.experiment_id}`:''}}</button><button v-if="job.can_cancel" class="quiet-button" :disabled="busy" @click="jobAction(job,'cancel')">{{p('取消任务','Cancel task','Отменить')}}</button><button v-if="job.can_retry" class="quiet-button" :disabled="busy" @click="jobAction(job,'retry')">{{p('重新计算','Retry calculation','Повторить расчёт')}}</button></div></article>
      <PaginationControls :locale="locale" :pagination="taskPage" :busy="busy" @page="queryTasks($event)"/>
      
    </section>
    <section v-else-if="tab==='health'" class="ops-section">
      <header><div><h3>{{p('运行检查','Runtime checks','Проверка работы')}}</h3><p>{{p('检查本地服务及数据库，不表示工厂设备在线。','Local service and database checks; this does not indicate a plant connection.','Проверка локальной службы и базы; это не статус заводского оборудования.')}}</p></div><button class="quiet-button" :disabled="busy" @click="load()">{{p('刷新','Refresh','Обновить')}}</button></header>
      <div v-if="health" class="health-grid"><article><span>{{p('Web 服务','Web service','Веб-служба')}}</span><b>{{p('已响应','Responding','Отвечает')}}</b></article><article><span>{{p('数据库','Database','База данных')}}</span><b>{{healthText(health.database)}}</b></article><article><span>{{p('计算进程','Task worker','Обработчик задач')}}</span><b>{{healthText(health.worker)}}</b></article><article><span>{{p('预警与预测检查','Warning & forecast monitor','Монитор прогнозов')}}</span><b>{{healthText(health.alerts)}}</b></article><article><span>{{p('模型训练进程','Forecast trainer','Обучение моделей')}}</span><b>{{healthText(health.trainer)}}</b></article><article><span>{{p('等待 / 运行','Queued / running','Ожидают / работают')}}</span><b>{{queue?.queued??'—'}} / {{queue?.running??'—'}}</b><span>{{p('失败记录','Failed records','Записи ошибок')}}: {{queue?.failed??'—'}}</span></article></div>
      <article v-if="health" class="backup-card"><h3>{{p('最近数据库备份','Latest database backup','Последняя копия базы')}}</h3>
        <p v-if="lastBackup?.created_at">{{p('备份创建时间','Backup created','Копия создана')}} · {{timestamp(lastBackup.created_at)}}</p>
        <p v-if="lastBackup?.status==='verified'">{{p('最近完整校验通过','Last full verification passed','Последняя полная проверка пройдена')}} · {{timestamp(lastBackup.checked_at??null)}}</p>
        <p v-else-if="lastBackup?.status==='stale'" role="status">{{p('备份文件已变化，旧校验结果失效，需要重新深度校验。','Backup files changed; the earlier verification is stale. Run a deep check.','Файлы копии изменились; нужна повторная глубокая проверка.')}}</p>
        <p v-else-if="lastBackup?.status==='invalid'">{{p('最近备份未通过校验，请检查存储并重新备份。','The backup failed verification. Inspect storage and create a new backup.','Копия не прошла проверку. Проверьте хранилище и создайте новую.')}}</p>
        <p v-else>{{p('尚无有效的完整校验记录。','No valid full verification record yet.','Нет действующей записи полной проверки.')}}</p>
        <code v-if="lastBackup?.filename">{{lastBackup.filename}}</code>
        <p class="muted">{{p('查找配置的备份目录及子目录，仅显示与当前数据库匹配的备份；按备份创建时间选择最新项，下面的校验时间不代表备份更新。','Searches the configured backup directory and its subdirectories for this database. The latest backup is selected by creation time; verification time does not mean newer data.','Поиск в настроенном каталоге и его подкаталогах для текущей базы. Последняя копия выбирается по времени создания; время проверки не означает обновление данных.')}}</p>
        <p class="muted">{{p('日常刷新仅检查文件元数据，沿用上述时间的深度校验记录；不会在每次刷新时扫描整个备份。','Routine refresh checks file metadata and reuses the dated deep-check record; it does not rescan the full backup at each refresh.','Обычное обновление проверяет метаданные файла и использует результат указанной глубокой проверки.')}}</p>
        <p>{{p('数据库备份含账号、任务、实验与复核记录。软件、模型和公开数据由独立交付包保留。恢复须停止本项目服务，按运行手册执行。','The database backup contains accounts, tasks, experiments and reviews. Software, models and public data are retained in a separate delivery package. Stop this service before restoration and follow the runbook.','Копия базы содержит пользователей, задачи, опыты и проверки. ПО, модели и открытые данные входят в отдельный пакет. Перед восстановлением остановите службу и следуйте инструкции.')}}</p>
        <div v-if="isAdmin" class="ops-buttons"><button class="quiet-button" :disabled="busy" @click="backup">{{p('创建并校验备份','Create & verify backup','Создать и проверить копию')}}</button><button v-if="lastBackup?.filename" class="quiet-button" :disabled="busy" data-backup-verify @click="verifyBackup">{{p('重新深度校验','Run deep verification','Повторная глубокая проверка')}}</button></div>
      </article>
      <details v-if="health"><summary>{{p('诊断详情','Diagnostic details','Диагностика')}}</summary><pre>{{JSON.stringify(health,null,2)}}</pre></details>
    </section>
    <AccountAccess v-else-if="tab==='account'" :locale="locale" :session="session" @session="emit('session',$event)" @auth="emit('auth',$event)"/>
    <section v-else-if="tab==='audit'&&isAdmin" class="ops-section"><header><div><h3>{{p('操作审计','Audit trail','Журнал действий')}}</h3><p>{{p('记录身份、时间、动作与关联对象。数据库管理员仍有修改本地文件的能力，不宣称防篡改存证。','Records actor, time, action and target. Local database administrators can modify files; this is not tamper-proof storage.','Записываются автор, время, действие и объект. Администратор базы может изменять файлы; это не неизменяемое хранилище.')}}</p></div><button class="quiet-button" :disabled="busy" @click="load()">{{p('刷新','Refresh','Обновить')}}</button></header><p v-if="!events.length" class="ops-empty">{{p('暂无记录','No records','Нет записей')}}</p><article v-for="event in events" :key="event.id" class="audit-card"><div><b>{{event.actor||p('系统','System','Система')}}</b><time>{{timestamp(event.created_at)}}</time></div><code>{{event.action}} · {{event.target}}</code><details><summary>{{p('查看关联信息','Related details','Связанные данные')}}</summary><pre>{{JSON.stringify(event.details,null,2)}}</pre></details></article><div class="ops-buttons"><button class="quiet-button" :disabled="busy||auditPage<=1" @click="auditPage--;load()">{{p('上一页','Previous','Назад')}}</button><span>{{auditPage}}</span><button class="quiet-button" :disabled="busy||!hasNext" @click="auditPage++;load()">{{p('下一页','Next','Далее')}}</button></div></section>
  </div>
</template>
<style scoped>
.operations-center{font-size:14px;line-height:1.65;color:#dddfe2}.ops-intro{display:flex;gap:24px;justify-content:space-between;align-items:flex-start;margin-bottom:22px}.ops-intro h3{font-size:19px;font-weight:600;max-width:650px}.actor-badge{max-width:100%;overflow-wrap:anywhere;border:1px solid #47494c;background:#202226;color:#b6c4d9;padding:7px 12px;border-radius:18px;font-size:var(--fs-meta);white-space:normal}.ops-tabs{display:flex;gap:6px;border-bottom:1px solid #37393d;margin-bottom:24px;flex-wrap:wrap}.ops-tabs button{appearance:none;background:transparent;border:0;font:inherit;cursor:pointer;padding:12px 18px;color:#afb1b5;border-bottom:2px solid transparent;min-height:44px}.ops-tabs button.selected{background:#26282c;color:#75a1e3;border-color:#75a1e3;border-radius:6px 6px 0 0}.ops-section>header{display:flex;align-items:flex-start;gap:20px;justify-content:space-between;margin-bottom:18px}.ops-section h3{font-size:17px;margin:0 0 6px}.ops-section p{color:#b2b4b8;margin-bottom:14px}.ops-section>header p{max-width:760px}.ops-error,.ops-message{padding:14px 16px;border-radius:8px;margin-bottom:18px;overflow-wrap:anywhere}.ops-error{background:#49262c;border:1px solid #81535e}.ops-message{background:#152235;border:1px solid #374b6a}.ops-empty{padding:32px;text-align:center;border:1px dashed #444649;border-radius:8px}.job-card,.audit-card,.backup-card{border:1px solid #3a3c40;background:#1b1d20;padding:18px;border-radius:10px;margin-bottom:12px}.job-heading,.audit-card>div{display:flex;justify-content:space-between;gap:12px;align-items:center}.job-state{font-size:var(--fs-meta);background:#34363a;color:#c9cbce;border-radius:16px;padding:3px 10px}.job-state.succeeded{background:#172841;color:#8cb0e7}.job-state.running,.job-state.queued{background:#233755;color:#acc9f5}.job-state.failed,.job-state.interrupted,.job-state.timed_out{background:#503132;color:#ffc2b7}code{display:block;font:12px/1.6 Consolas,monospace;color:#a5a7ab;overflow-wrap:anywhere;margin-top:5px}dl{display:flex;gap:32px;flex-wrap:wrap;margin:16px 0}dt{font-size:var(--fs-meta);color:#95979a}dd{margin:3px 0 0;font-size:13px}.ops-buttons{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.muted{font-size:var(--fs-meta);color:#a1a3a7!important;margin-top:10px}.job-error{color:#efb1ac!important}.health-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:18px}.health-grid article{padding:18px;border:1px solid #3e4044;border-radius:9px;background:#202225;min-width:0}.health-grid span{display:block;color:#aaacaf;font-size:var(--fs-meta)}.health-grid b{display:block;margin-top:9px;font-size:18px;font-weight:600;overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.7 Consolas,monospace;color:#b9bbbf}.audit-card time{font-size:var(--fs-meta);color:#a8aaad}.audit-card details{margin-top:10px}details summary{cursor:pointer;color:#9bb0cf}.operations-center button:disabled{cursor:not-allowed}@media(max-width:760px){.ops-intro{flex-direction:column;gap:12px}.ops-tabs button{padding:10px;font-size:var(--fs-meta)}.health-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.ops-section>header{flex-wrap:wrap}dl{gap:12px 24px}.job-heading{align-items:flex-start}.audit-card>div{align-items:flex-start;flex-direction:column}.ops-intro h3{font-size:16px}}
</style>
