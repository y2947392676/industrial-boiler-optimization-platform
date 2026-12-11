<script setup lang="ts">
import {computed,defineAsyncComponent,nextTick,onMounted,onUnmounted,ref,watch} from 'vue'
import {useI18n} from 'vue-i18n'
import Icon from './components/AppIcon.vue'
import ApplicationShell from './components/ApplicationShell.vue'
import NewAlarmBanner from './components/NewAlarmBanner.vue'
import AgentLauncher from './components/AgentLauncher.vue'
const AgentWorkspace=defineAsyncComponent(()=>import('./components/AgentWorkspace.vue'))
const DemoMode=defineAsyncComponent(()=>import('./components/DemoMode.vue'))
import {uiPreferences,type SiteSettings} from './ui-preferences'
const SettingsWorkspace=defineAsyncComponent(()=>import('./components/SettingsWorkspace.vue'))
const EventWorkspace=defineAsyncComponent(()=>import('./components/EventWorkspace.vue'))
import OperatorWorkspace from './components/OperatorWorkspace.vue'
const DataWorkspace=defineAsyncComponent(()=>import('./components/DataWorkspace.vue'))
const ForecastWorkspace=defineAsyncComponent(()=>import('./components/ForecastWorkspace.vue'))
const OptimizationWorkspace=defineAsyncComponent(()=>import('./components/OptimizationWorkspace.vue'))
const ControlWorkspace=defineAsyncComponent(()=>import('./components/ControlWorkspace.vue'))
const ExperimentsWorkspace=defineAsyncComponent(()=>import('./components/ExperimentsWorkspace.vue'))
const MethodWorkbench=defineAsyncComponent(()=>import('./components/MethodWorkbench.vue'))
const ModelEvidence=defineAsyncComponent(()=>import('./components/ModelEvidence.vue'))
const EngineeringValidation=defineAsyncComponent(()=>import('./components/EngineeringValidation.vue'))
import ModalFrame from './components/ModalFrame.vue'
import TaskStatus from './components/TaskStatus.vue'
const OperationsCenter=defineAsyncComponent(()=>import('./components/OperationsCenter.vue'))
import {activeStatus,roleLabel,type Job,type Session} from './runtime'
import {navigationEntry,entryTabs,type AuthMode,type WorkspacePage} from './navigation'
import {useNavigation} from './composables/useNavigation'
const AuthPage=defineAsyncComponent(()=>import('./components/AuthPage.vue'))
import {ApiError} from './workbench'
import {parseBootstrap,parseExperiment,parseOptimization,type Bootstrap,type Experiment,type Optimization,type JsonRecord,type RunConfiguration} from './contracts'
import {useReplay} from './composables/useReplay'
import {useTaskQueue} from './composables/useTaskQueue'
import {useExperimentHistory} from './composables/useExperimentHistory'
import {exportExperimentReport} from './composables/useReportExport'
import {engineeringCopy,type EngineeringLocale} from './components/engineering-copy'
import {phrase,request} from './workbench'
const {t,locale}=useI18n(),p=(zh:string,en:string,ru:string)=>phrase(locale.value,zh,en,ru)
const {route,page,showAuth,authMode,openAuth:routeToAuth,enterWorkspace,resolveEntry}=useNavigation()
const subtitles=computed(()=>({assistant:p('直接提问、核对异常依据，确认后提交计算。','Ask questions, review evidence and confirm calculations.','Задавайте вопросы, проверяйте данные и подтверждайте расчёты.'),settings:p('管理站点信息、个人偏好与系统服务。','Manage site information, preferences and system services.','Информация об объекте, настройки и системные службы.'),tasks:p('查看计算进度、历史任务与执行结果。','Track calculations, task history and results.','Ход расчётов, история задач и результаты.'),events:p('定位设备与测点预警，查看异常依据并记录处理过程。','Locate equipment and measurement warnings, inspect evidence and record actions.','Предупреждения оборудования и точек, проверка данных и действия.'),overview:p('查看公共管网、全部锅炉与蒸汽汇集关系。','Explore shared pipework, the boiler fleet and steam collection.','Общий трубопровод, парк котлов и сбор пара.'),data:p('核对来源、时间和记录，建立可信的数据基础。','Inspect sources, time and records to establish reliable evidence.','Проверьте источники, время и записи для надёжной основы.'),forecast:p('预测表现需要与基线和误差一起阅读。','Read predictions together with errors and baselines.','Оценивайте прогнозы вместе с ошибками и базовыми моделями.'),optimize:p('比较候选分配，检查约束，再验证动态效果。','Compare allocations, check constraints, then validate dynamics.','Сравните распределения, проверьте ограничения и динамику.'),control:p('观察控制动作、约束与过程响应之间的关系。','Inspect the relationship between actions, constraints and response.','Изучите связь управляющих воздействий, ограничений и отклика.'),experiments:p('保留配置与原始结果，让每次结论可以追溯。','Preserve configurations and original results for traceable conclusions.','Сохраняйте настройки и результаты для проверяемых выводов.')}))
const entry=computed(()=>navigationEntry[page.value])
const entryTitle=computed(()=>entry.value==='data'?p('数据与预测','Data & forecasts','Данные и прогнозы'):entry.value==='control'?p('调度与控制','Dispatch & control','Распределение и управление'):entry.value==='experiments'?p('实验与任务','Experiments & tasks','Эксперименты и задачи'):t(page.value))
const entrySubtitle=computed(()=>({data:p('核对来源与原始记录，再看预测模型与基线的比较。','Check sources and raw records, then compare forecast models with baselines.','Проверьте источники и записи, затем сравните прогноз с базовой моделью.'),control:p('先做静态负荷分配，再用动态仿真比较 MPC 与 PI。','Allocate load statically, then compare MPC with PI in dynamic simulation.','Сначала статическое распределение, затем сравнение MPC и PI в динамике.'),experiments:p('保存的仿真实验与计算任务；每次结论都可追溯。','Saved simulation experiments and calculation tasks, each traceable.','Сохранённые эксперименты и расчётные задачи с прослеживаемостью.')} as Record<string,string>)[entry.value]??subtitles.value[page.value])
const tabs=computed(()=>entryTabs[entry.value]??[])
const tabLabel=(value:WorkspacePage)=>({data:p('原始数据','Raw data','Исходные данные'),forecast:p('预测与预警','Forecasts & alerts','Прогнозы и отклонения'),optimize:p('① 负荷分配','1 · Load allocation','1 · Распределение'),control:p('② 动态验证','2 · Dynamic validation','2 · Динамическая проверка'),experiments:p('已保存实验','Saved experiments','Сохранённые эксперименты'),tasks:p('计算任务','Calculation tasks','Расчётные задачи')} as Record<string,string>)[value]??t(value)
const boot=ref<Bootstrap|null>(null),simulation=ref<Experiment|null>(null),loading=ref(true),pendingRequests=ref(0),error=ref(''),toast=ref('')
const busy=computed(()=>pendingRequests.value>0||activeStatus(activeJob.value?.status))
const horizon=ref(120),seed=ref(42)
const scenario=ref('surge'),strategy=ref('balanced'),scale=ref(1),predictor=ref('auto'),controllerMode=ref('standard'),sensorProfile=ref('nominal'),initialPlan=ref<{loads:number[];context:JsonRecord|null} | null>(null)
const {frame,playing,speed,steps,reset:resetReplay}=useReplay(simulation)
const selectedBoiler=ref(0),sceneMode=ref<'2d'|'3d'>('2d'),sceneFailed=ref(false)
const optimization=ref<Optimization|null>(null),selectedPoint=ref(0)
const {experiments,pagination:experimentPage,filters:experimentFilters,loading:historyLoading,error:historyError,load:loadExperiments}=useExperimentHistory()
const overlay=ref<'method'|'evidence'|'engineering'|'setup'|'scope'|'operations'|''>(''),methodTopic=ref('plant'),engineeringBusy=ref(false),engineeringReport=ref<any>(null),engineeringError=ref('')
const ec=computed(()=>engineeringCopy[locale.value as EngineeringLocale]||engineeringCopy.en),sources=computed(()=>boot.value?.sources??[]),configuration=computed<Partial<RunConfiguration>>(()=>simulation.value?.configuration??{})
const configPending=computed(()=>horizon.value!==configuration.value.horizon||seed.value!==configuration.value.seed||scenario.value!==configuration.value.scenario||strategy.value!==configuration.value.strategy||Number(scale.value)!==configuration.value.demand_scale||predictor.value!==(configuration.value.predictor??'auto')||controllerMode.value!==(configuration.value.controller_mode??'standard')||sensorProfile.value!==(configuration.value.sensor_profile??'nominal')||JSON.stringify(initialPlan.value?.loads??null)!==JSON.stringify(configuration.value.selected_loads??null))
const maxHorizon=computed(()=>controllerMode.value==='estimated_sequence'?120:240)
const configurationError=computed(()=>{
  if(typeof scale.value!=='number'||!Number.isFinite(scale.value)||scale.value<.5||scale.value>1.5)return p('需求倍率须为 0.5–1.5。','Demand multiplier must be 0.5–1.5.','Множитель потребности должен быть от 0,5 до 1,5.')
  if(!Number.isInteger(horizon.value)||horizon.value<30||horizon.value>maxHorizon.value)return p(`实验时长须为 30–${maxHorizon.value} 的整数分钟。`,`Duration must be an integer from 30 to ${maxHorizon.value} minutes.`,`Длительность должна быть целым числом от 30 до ${maxHorizon.value} минут.`)
  if(!Number.isInteger(seed.value)||seed.value<0||seed.value>4294967295)return p('随机种子须为 0–4294967295 的整数。','Seed must be an integer from 0 to 4294967295.','Seed должен быть целым числом от 0 до 4294967295.')
  return ''
})
const siteSettings=ref<SiteSettings|null>(null),settingsError=ref('')
const settingsSection=ref('general')
const activeEventCount=computed(()=>{const events=simulation.value?.timesteps?.[frame.value]?.events;return Array.isArray(events)?events.length:0})
async function loadSiteSettings(){settingsError.value='';try{siteSettings.value=await request<SiteSettings>('ops/settings/')}catch(e){settingsError.value=String(e)}}
function savedSiteSettings(value:SiteSettings){siteSettings.value=value}
onMounted(()=>{loadSiteSettings()})
const activePredictor=computed(()=>simulation.value?.metadata?.predictor?.actual??simulation.value?.metadata?.predictor?.selected??'physics')
const point=computed(()=>optimization.value?.pareto?.[selectedPoint.value])
const overlayTitle=computed(()=>overlay.value==='method'?p('模型与方法','Models & methods','Модели и методы'):overlay.value==='evidence'?t('modelEvidence'):overlay.value==='engineering'?ec.value.heading:overlay.value==='operations'?p('运行与账号','Service & accounts','Служба и пользователи'):overlay.value==='setup'?p('实验配置','Run configuration','Настройка расчёта'):t('notice'))
const opsTab=ref('tasks')
function openOperations(tab='tasks'){opsTab.value=tab;overlay.value='operations'}
function openAuth(mode:AuthMode='login'){overlay.value='';playing.value=false;routeToAuth(mode)}
function requireAccess(){if(account.value?.user)openOperations('account');else openAuth('login')}
const {account,activeJob,taskConnectionError,sessionLoading,sessionError,sessionReady,setSession,reconnectTasks,trackJob,cancelTask,submitJob,readResult}=useTaskQueue({
  apply:applyJob,signIn:requireAccess,
  completed:()=>flash(p('计算已完成，结果已保存。','Calculation completed and saved.','Расчёт завершён и сохранён.'))
})
async function authenticated(value:Session){
  const update=setSession(value)
  enterWorkspace(true)
  await update
  flash(p('登录成功，欢迎回来。','Signed in. Welcome back.','Вход выполнен. Добро пожаловать.'))
}
async function accountChanged(value:Session){
  const update=setSession(value)
  if(!value.user)openAuth('login')
  await update
}
function applyJob(job:Job){
  if(job.status!=='succeeded'||!job.result)return
  if(job.kind==='simulation'){restore(job.result);loadExperiments().catch(e=>error.value=String(e))}
  else {optimization.value=parseOptimization(job.result);selectedPoint.value=Math.max(0,optimization.value.pareto.findIndex(r=>r.id===optimization.value?.selected.id))}
}
async function openJob(job:Job){pendingRequests.value++;try{const detail=await readResult(job.id);if(!detail)return;applyJob(detail);page.value=detail.kind==='simulation'?'control':'optimize';overlay.value=''}catch(e){error.value=String(e)}finally{pendingRequests.value--}}
let toastTimer:ReturnType<typeof setTimeout>
function restore(value:unknown){const result=parseExperiment(value);simulation.value=result;const c=result.configuration;horizon.value=c.horizon??120;seed.value=c.seed??42;scenario.value=c.scenario??'surge';strategy.value=c.strategy??'balanced';scale.value=c.demand_scale??1;predictor.value=c.predictor??'auto';controllerMode.value=c.controller_mode??'standard';sensorProfile.value=c.sensor_profile??'nominal';initialPlan.value=c.selected_loads?{loads:c.selected_loads,context:c.selection_context??null}:null;resetReplay()}
async function refreshExperiments(){await loadExperiments()}
async function initialize(){loading.value=true;error.value='';try{boot.value=parseBootstrap(await request<unknown>('bootstrap/'));if(!simulation.value)restore(boot.value.simulation);await loadExperiments()}catch(e){error.value=String(e)}finally{loading.value=false}}
async function run(){
  if(busy.value)return
  if(configurationError.value){error.value=configurationError.value;overlay.value='setup';return}
  pendingRequests.value++;error.value='';playing.value=false
  try{await submitJob('simulation',{scenario:scenario.value,strategy:strategy.value,demand_scale:Number(scale.value),predictor:predictor.value,controller_mode:controllerMode.value,sensor_profile:sensorProfile.value,seed:seed.value,horizon:horizon.value,...(initialPlan.value?{selected_loads:initialPlan.value.loads,selection_context:initialPlan.value.context}:{})})}
  catch(e){error.value=String(e)}finally{pendingRequests.value--}
}
async function optimize(demand=46){
  if(busy.value)return
  pendingRequests.value++;error.value=''
  try{await submitJob('optimization',{demand,strategy:strategy.value})}
  catch(e){error.value=String(e)}finally{pendingRequests.value--}
}
async function loadLatestOptimization(){try{const latest=await request<any>('optimize/');if(latest?.available===false)return;optimization.value=parseOptimization(latest);selectedPoint.value=Math.max(0,optimization.value.pareto.findIndex(r=>r.id===optimization.value?.selected.id))}catch(e){if(!(e instanceof ApiError)||e.status!==404)error.value=String(e)}}
async function validatePlan(){if(!point.value||point.value.solver_success!==true)return;initialPlan.value={loads:point.value.allocations.map((a:any)=>a.load),context:{source:'pareto_selection',point_id:point.value.id,demand:optimization.value.demand,fuel:point.value.fuel,unmet:point.value.unmet,meaning:'Initial load allocation only; both controllers may adjust subsequent loads.'}};page.value='control';await run()}
async function openExperiment(id:string){pendingRequests.value++;error.value='';try{restore(await request<unknown>(`experiments/${id}/`));page.value='control'}catch(e){error.value=String(e)}finally{pendingRequests.value--}}
function openMethod(topic?:string){playing.value=false;methodTopic.value=topic??({overview:'plant',assistant:'prediction',demo:'prediction',data:'data',forecast:'prediction',optimize:'optimization',control:'control',experiments:'comparison',events:'plant',tasks:'plant',settings:'plant'}[page.value]??'plant');overlay.value='method'}
async function openEngineering(){playing.value=false;overlay.value='engineering';engineeringBusy.value=true;engineeringError.value='';engineeringReport.value=null;try{engineeringReport.value=await request('engineering/')}catch(e){engineeringError.value=String(e)}finally{engineeringBusy.value=false}}
function submitSettings(){if(configurationError.value)return;overlay.value='';run()}
function changeController(){if(controllerMode.value==='estimated_sequence')predictor.value='physics';else sensorProfile.value='nominal'}
function sceneError(){sceneFailed.value=true;sceneMode.value='2d'}
function flash(message:string){toast.value=message;clearTimeout(toastTimer);toastTimer=setTimeout(()=>toast.value='',4000)}
async function exportReport(){
  if(!simulation.value)return
  await exportExperimentReport(simulation.value,boot.value,locale.value,t('reportScope'))
  flash(p('已导出当前显示实验。','Exported the currently displayed run.','Экспортирован текущий расчёт.'))
}
watch(locale,l=>{toast.value='';clearTimeout(toastTimer);localStorage.setItem('steamlab-language',l);document.documentElement.lang=l==='zh'?'zh-CN':l},{immediate:true})
watch(page,async value=>{playing.value=false;window.scrollTo({top:0});error.value='';if(value==='optimize'&&!optimization.value)loadLatestOptimization();if(value==='experiments')refreshExperiments();await nextTick();document.getElementById('page-title')?.focus({preventScroll:true})})
watch(overlay,value=>{if(value)playing.value=false})
watch([sessionReady,()=>account.value?.user,()=>route.value.kind],()=>{if(sessionReady.value)resolveEntry(!!account.value?.user)})
watch(showAuth,value=>{playing.value=false;overlay.value='';if(!value&&!boot.value)initialize()},{immediate:true})
watch([authMode,showAuth,page,locale],()=>{document.title=showAuth.value?`${p(authMode.value==='login'?'登录':authMode.value==='register'?'注册':'初始化管理员',authMode.value==='login'?'Sign in':authMode.value==='register'?'Create account':'Administrator setup',authMode.value==='login'?'Вход':authMode.value==='register'?'Регистрация':'Настройка администратора')} · STEAMLAB`:`${tabs.value.length?`${tabLabel(page.value).replace(/^[①②]\s*|^\d\s·\s/,'')} · ${entryTitle.value}`:entryTitle.value} · STEAMLAB`},{immediate:true})
function showAlarmEvidence(item:any){const query=new URLSearchParams({source:item.source_key,event:`${item.event_type}:${item.id}`});window.location.hash=`#/workspace/events?${query}`}
onUnmounted(()=>clearTimeout(toastTimer))
</script>
<template><AuthPage v-if="showAuth" :mode="authMode" :session="account" :session-loading="sessionLoading" :session-error="sessionError" :locale="locale" @authenticated="authenticated" @navigate="openAuth" @guest="enterWorkspace()" @retry="reconnectTasks" @language="locale=$event"/><DemoMode v-else-if="page==='demo'" :locale="locale" :actor="account?.user" :initial-source="route.kind==='workspace'?route.source:undefined" @exit="page='data'" @locale="locale=$event" @login="openAuth('login')"/><ApplicationShell v-else :page="page" :locale="locale" :session="account" :site-settings="siteSettings" :active-events="activeEventCount" @navigate="page=$event" @language="locale=$event" @account="account?.user?openOperations('account'):openAuth('login')" @operations="openOperations()" @method="openMethod()">
  <main id="main-content" :class="['console-main','page-'+page]" tabindex="-1"><NewAlarmBanner :locale="locale" :actor="account?.user" @evidence="showAlarmEvidence"/><div class="page-intro"><div class="page-heading"><span class="page-heading-icon" aria-hidden="true"><Icon :name="page" :size="24"/></span><div class="page-title-block"><h1 id="page-title" tabindex="-1">{{entryTitle}}</h1><p>{{entrySubtitle}}</p></div></div><div v-if="entry==='data'||entry==='control'" class="intro-actions"><button v-if="entry==='data'" class="quiet-button" data-demo-open :aria-label="p('演示模式：点击运行，看系统怎么回应','Demo mode: run it and see how the system responds','Демо: запустите и смотрите реакцию')" @click="page='demo'"><Icon name="activity" :size="16"/><span class="action-label-full">{{p('演示模式','Demo mode','Демо')}}</span><span class="action-label-short">{{p('演示','Demo','Демо')}}</span></button><button v-if="entry==='control'" class="quiet-button" :aria-label="p('实验配置','Run configuration','Настройка расчёта')" data-control-setup @click="overlay='setup'"><Icon name="control" :size="16"/><span class="action-label-full">{{p('实验配置','Run configuration','Настройка расчёта')}}</span><span class="action-label-short">{{p('配置','Configure','Настройки')}}</span></button></div></div>
    <nav v-if="tabs.length" class="entry-tabs" :aria-label="entryTitle" data-entry-tabs><button v-for="item in tabs" :key="item" type="button" class="entry-tab" :data-entry-tab="item" :aria-current="page===item?'page':undefined" @click="page=item">{{tabLabel(item)}}</button></nav>
    <section v-if="loading&&!['settings','tasks'].includes(page)" class="loading-stage" role="status"><span class="loading-dot"/><h2>{{t('loading')}}</h2></section>
    <div v-if="error" class="error-banner" role="alert"><div><b>{{p('操作未完成','Operation incomplete','Операция не завершена')}}</b><details><summary>{{p('查看详情','Show details','Подробности')}}</summary><pre>{{error}}</pre></details></div><button v-if="!boot" class="quiet-button" @click="initialize">{{t('retry')}}</button><button class="icon-button" :aria-label="t('close')" @click="error=''"><Icon name="close"/></button></div>
    <TaskStatus :job="activeJob" :locale="locale" :connection-error="taskConnectionError" @open="openOperations()" @cancel="cancelTask" @reconnect="reconnectTasks"/>
    <SettingsWorkspace v-if="page==='settings'&&overlay!=='operations'" :locale="locale" :session="account" :initial-section="settingsSection" :site-settings="siteSettings" :settings-error="settingsError" @retry-settings="loadSiteSettings" @saved="savedSiteSettings" @language="locale=$event" @session="accountChanged" @auth="openAuth" @open-job="openJob" @track="trackJob"/>
    <section v-else-if="page==='tasks'&&overlay!=='operations'" class="service-page"><OperationsCenter :locale="locale" :session="account" initial-tab="tasks" embedded :refresh-interval="siteSettings?.refresh_interval_seconds??5" @session="accountChanged" @auth="openAuth" @open-job="openJob" @track="trackJob"/></section>
    <div v-if="boot&&!loading&&!['settings','tasks'].includes(page)" class="workspace-content">
      <AgentWorkspace v-if="page==='assistant'" :key="account?.user?.username??'guest'" :locale="locale" :actor="account?.user" :initial-event="route.kind==='workspace'?route.event:undefined" @login="openAuth('login')"/>
      <EventWorkspace v-else-if="page==='events'" :initial-event="route.kind==='workspace'?route.event:undefined" :initial-source="route.kind==='workspace'?route.source:undefined" :simulation="simulation" :frame="frame" :locale="locale as any" :actor="account?.user" :busy="busy" @frame="frame=$event;playing=false" @pause="playing=false" @navigate="page=$event" @run="run" @method="openMethod"/>
      <OperatorWorkspace v-else-if="page==='overview'" :actor="account?.user" :simulation="simulation" :frame="frame" :playing="playing" :speed="speed" :selected-boiler="selectedBoiler" :scenario="scenario" :busy="busy" :pending="configPending" :active-predictor="activePredictor" :locale="locale as any" :scene-mode="sceneMode" :scene-failed="sceneFailed" @frame="frame=$event" @playing="playing=$event" @speed="speed=$event" @select="selectedBoiler=$event" @scenario="scenario=$event" @run="run" @scene-mode="sceneMode=$event;sceneFailed=false" @scene-error="sceneError" @navigate="page=$event" @evidence="overlay='evidence'" @method="openMethod"/>
      <DataWorkspace v-else-if="page==='data'" :sources="sources" :locale="locale" @method="openMethod"/>
      <ForecastWorkspace v-else-if="page==='forecast'" :boot="boot" :locale="locale" :actor="account?.user" @method="openMethod" @evidence="overlay='evidence'"/>
      <OptimizationWorkspace v-else-if="page==='optimize'" :optimization="optimization" :selected="selectedPoint" :busy="busy" :locale="locale" @calculate="optimize" @select="selectedPoint=$event" @validate="validatePlan" @method="openMethod"/>
      <ControlWorkspace v-else-if="page==='control'" :simulation="simulation" :frame="frame" :playing="playing" :speed="speed" :busy="busy" :pending="configPending" :locale="locale" @frame="frame=$event" @playing="playing=$event" @speed="speed=$event" @method="openMethod" @setup="overlay='setup'" @run="run" @export="exportReport"/>
      <ExperimentsWorkspace v-else-if="page==='experiments'" :experiments="experiments" :pagination="experimentPage" :filters="experimentFilters" :loading="historyLoading" :history-error="historyError" :busy="busy" :locale="locale" @refresh="refreshExperiments" @query="(page,filters)=>loadExperiments(page,filters)" @open="openExperiment" @method="openMethod"/>
    </div>
    <footer class="workspace-footer"><span>{{p('公开数据分析与动态仿真分别提供证据。','Public-data analysis and dynamic simulation provide separate evidence.','Анализ открытых данных и динамическая модель дают отдельные свидетельства.')}}</span><button class="text-button" data-scope-open @click="overlay='scope'">{{p('数据与模型边界','Data & model scope','Границы данных и моделей')}}</button></footer>
  </main>
  <ModalFrame v-if="overlay" :title="overlayTitle" :close-label="t('close')" :compact="overlay==='setup'||overlay==='scope'" @close="overlay=''"><OperationsCenter v-if="overlay==='operations'" :locale="locale" :session="account" :initial-tab="opsTab" :refresh-interval="siteSettings?.refresh_interval_seconds??5" @session="accountChanged" @auth="openAuth" @open-job="openJob" @track="trackJob"/><MethodWorkbench v-else-if="overlay==='method'" :locale="locale" :topic="methodTopic" :simulation="simulation" :public-report="boot?.public_baselines" :frame="frame" @topic="methodTopic=$event" @evidence="overlay='evidence'" @engineering="openEngineering"/><ModelEvidence v-else-if="overlay==='evidence'" :public-report="boot?.public_baselines" :control-report="boot?.control_model"/><template v-else-if="overlay==='engineering'"><p v-if="engineeringBusy" class="empty-state">{{t('loading')}}</p><div v-else-if="engineeringError" class="error-banner"><p>{{engineeringError}}</p><button class="quiet-button" @click="openEngineering">{{t('retry')}}</button></div><EngineeringValidation v-else :report="engineeringReport" :locale="locale as EngineeringLocale"/></template>
    <form v-else-if="overlay==='setup'" class="settings-form" @submit.prevent="submitSettings"><p>{{p('应用配置后运行并保存新实验。回放中的旧结果不会提前改变。','Run and save a new experiment with these settings. Existing replay results remain until completion.','Запустите и сохраните новый расчёт. Текущая запись сохраняется до завершения.')}}</p><label>{{t('scenario')}}<select v-model="scenario" :disabled="busy"><option v-for="s in ['steady','surge','derating']" :key="s" :value="s">{{t(s)}}</option></select></label><label>{{p('需求倍率','Demand multiplier','Множитель потребности')}}<input v-model.number="scale" type="number" min="0.5" max="1.5" step="0.05" required :disabled="busy"></label><label>{{p('动态控制策略','Dynamic control strategy','Стратегия управления')}}<select v-model="strategy" :disabled="busy"><option v-for="s in ['balanced','economy','tracking']" :key="s" :value="s">{{t(s)}}</option></select></label><label>{{ec.controllerMode}}<select id="controller-mode" v-model="controllerMode" :disabled="busy" @change="changeController"><option value="standard">{{ec.standardController}}</option><option value="estimated_sequence">{{ec.measuredSequence}}</option></select></label><label v-if="controllerMode==='standard'">{{p('控制预测器','Control predictor','Предиктор управления')}}<select v-model="predictor" :disabled="busy"><option v-for="m in ['auto','physics','linear','ann']" :key="m" :value="m">{{m.toUpperCase()}}</option></select></label><template v-else><label>{{ec.sensorProfile}}<select id="sensor-profile" v-model="sensorProfile" :disabled="busy"><option value="nominal">{{ec.nominalSensor}}</option><option value="degraded">{{ec.degradedSensor}}</option></select></label><p class="settings-boundary">{{ec.advancedBoundary}} {{ec.measurementScope}}</p></template><div v-if="initialPlan" class="settings-boundary"><p>{{p('使用优化方案初始负荷','Initial loads from selected allocation','Начальные нагрузки из выбранного варианта')}}: {{initialPlan.loads.map((x:number)=>(x*100).toFixed(1)+'%').join(' / ')}}</p><button type="button" class="text-button" :disabled="busy" @click="initialPlan=null">{{p('恢复默认初始负荷','Restore default initial loads','Вернуть начальные нагрузки')}}</button></div><div class="settings-pair"><label>{{p('实验时长（分钟）','Duration (minutes)','Длительность (минуты)')}}<input id="run-horizon" v-model.number="horizon" type="number" min="30" :max="maxHorizon" step="1" required :disabled="busy"></label><label>{{p('随机种子','Random seed','Случайный seed')}}<input id="run-seed" v-model.number="seed" type="number" min="0" max="4294967295" step="1" required :disabled="busy"></label></div><p class="settings-hint">{{p('保留相同配置和模型版本可复现实验。重新运行使用当前安装的模型，原记录保留。','Matching settings and model versions support reproduction. A new run uses the installed model and preserves the original record.','Одинаковые настройки и версии модели позволяют повторить расчёт. Новый запуск использует установленную модель; исходная запись сохраняется.')}}</p><p v-if="configurationError" class="settings-validation" role="alert">{{configurationError}}</p><p class="subtle">{{horizon}} min · seed {{seed}} · {{p('仿真环境','Simulation environment','Среда моделирования')}}</p><div class="button-row"><button type="button" class="quiet-button" @click="overlay=''">{{p('保留配置并关闭','Keep settings & close','Сохранить настройки и закрыть')}}</button><button class="primary-button" :disabled="busy||!!configurationError">{{busy?t('running'):t('run')}}</button></div></form>
    <div v-else class="scope-content"><p>{{t('scope')}}</p><p>{{t('modelBoundary')}}</p><p>{{t('reportScope')}}</p></div>
  </ModalFrame><div v-if="toast" class="toast-message" role="status"><Icon name="check" :size="18"/>{{toast}}</div>
</ApplicationShell><AgentLauncher v-if="!showAuth" :key="(account?.user?.username??'guest')+':'+(account?.user?.role??'')" :locale="locale" :actor="account?.user" :page="page" :suspended="!!overlay" :event="route.kind==='workspace'?route.event:undefined" @login="openAuth('login')"/></template>

