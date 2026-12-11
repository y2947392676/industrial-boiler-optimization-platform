<script setup lang="ts">
import {computed,onUnmounted,reactive,ref,watch} from 'vue'
import OperationsCenter from './OperationsCenter.vue'
import AiConnectionPanel from './AiConnectionPanel.vue'
import {ApiError,phrase,request} from '../workbench'
import {roleLabel,type Job,type Session} from '../runtime'
import type {AuthMode} from '../navigation'
import {uiPreferences,updatePreferences,type SiteSettings,type UiPreferences} from '../ui-preferences'

const props=defineProps<{locale:string,session:Session|null,initialSection?:string,siteSettings:SiteSettings|null,settingsError?:string}>()
const emit=defineEmits<{session:[value:Session],auth:[mode:AuthMode],openJob:[job:Job],track:[job:Job],language:[value:string],saved:[value:SiteSettings],retrySettings:[]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
type Section='general'|'preferences'|'account'|'health'|'audit'|'integrations'
const isAdmin=computed(()=>props.session?.user?.role==='admin')
const sections=computed(()=>[
  {key:'general' as Section,label:p('常规设置','General','Общие'),description:p('站点信息与刷新频率','Site details and refresh interval','Название и обновление')},
  {key:'preferences' as Section,label:p('界面偏好','Preferences','Интерфейс'),description:p('语言、密度与默认视图','Language, density and default view','Язык, плотность и вид')},
  {key:'account' as Section,label:p('账号与权限','Account & access','Учётная запись'),description:p('个人资料与访问权限','Your profile and access','Профиль и доступ')},
  {key:'health' as Section,label:p('运行与备份','Health & backups','Служба и резервные копии'),description:p('服务状态与数据备份','Service status and database backups','Состояние и резервирование')},
  ...(isAdmin.value?[{key:'audit' as Section,label:p('操作审计','Audit trail','Журнал действий'),description:p('操作记录与关联对象','Actions and related records','Действия и связанные записи')}]:[]),
  {key:'integrations' as Section,label:p('连接与通知','Connections & notifications','Подключения и уведомления'),description:p('外部连接的当前状态','Status of external connections','Статус внешних подключений')},
])
const section=ref<Section>('general')
function resolveSection(value?:string):Section {return sections.value.some(item=>item.key===value)?value as Section:'general'}
watch(()=>props.initialSection,value=>{section.value=resolveSection(value)},{immediate:true})
watch(isAdmin,value=>{if(!value&&section.value==='audit')section.value='account';else if(value&&props.initialSection==='audit')section.value='audit'})
const activeSection=computed(()=>sections.value.find(item=>item.key===section.value)??sections.value[0])
const isOperationsSection=computed(()=>['account','health','audit'].includes(section.value))
const baseline=ref<SiteSettings|null>(null)
const draft=reactive({site_name:'',site_description:'',refresh_interval_seconds:5})
const saving=ref(false),saveError=ref(''),saveMessage=ref(''),conflict=ref(false)
const fieldErrors=ref<Record<string,string[]>>({})
const preferenceMessage=ref(''),preferenceError=ref(false)
const intervals=[5,10,15,30,60]
const dirty=computed(()=>!!baseline.value&&(draft.site_name!==baseline.value.site_name||draft.site_description!==baseline.value.site_description||draft.refresh_interval_seconds!==baseline.value.refresh_interval_seconds))
const newerSettings=computed(()=>!!props.siteSettings&&!!baseline.value&&props.siteSettings.revision!==baseline.value.revision)
let alive=true,saveEpoch=0,saveController:AbortController|undefined

function applySettings(value:SiteSettings) {
  baseline.value={...value}
  draft.site_name=value.site_name
  draft.site_description=value.site_description
  draft.refresh_interval_seconds=value.refresh_interval_seconds
  fieldErrors.value={};conflict.value=false
}
watch(()=>props.siteSettings,value=>{if(value&&(!baseline.value||!dirty.value))applySettings(value)},{immediate:true})
watch(()=>props.session?.user?.username,()=>{saveEpoch++;saveController?.abort();saving.value=false;saveError.value='';saveMessage.value=''})
watch(draft,()=>{saveMessage.value='';fieldErrors.value={}},{flush:'sync'})
onUnmounted(()=>{alive=false;saveEpoch++;saveController?.abort()})
function resetDraft() {if(props.siteSettings)applySettings(props.siteSettings);saveError.value='';saveMessage.value=''}
function reloadSettings() {resetDraft();emit('retrySettings')}
function changePreference(value:Partial<UiPreferences>,event?:Event) {
  const ok=updatePreferences(value)
  preferenceError.value=!ok
  preferenceMessage.value=ok?p('偏好已保存到此浏览器。','Preferences saved in this browser.','Настройки сохранены в этом браузере.'):p('浏览器存储不可用，偏好未更改。请检查存储设置后重试。','Browser storage is unavailable. Preferences were not changed; check storage settings and retry.','Хранилище браузера недоступно. Настройки не изменены; проверьте доступ и повторите.')
  if(!ok&&event?.target instanceof HTMLInputElement){
    const selected=uiPreferences.density
    event.target.closest('fieldset')?.querySelectorAll<HTMLInputElement>('input[type=radio]').forEach(input=>{input.checked=input.value===selected})
  }
}
function settingError(error:unknown):string {
  if(error instanceof ApiError){
    if(error.status===401)return p('登录已失效。请重新登录后保存；当前修改已保留。','Your session expired. Sign in again to save; your changes are preserved.','Сеанс завершён. Войдите снова; изменения сохранены в форме.')
    if(error.status===403)return p('只有管理员可以修改站点设置。当前修改已保留。','Only administrators can change site settings. Your changes are preserved.','Изменять настройки сайта может только администратор. Изменения сохранены в форме.')
    if(error.status===409)return p('设置已被另一会话修改。当前草稿已保留，请重新载入最新设置后再修改。','Another session changed these settings. Your draft is preserved. Reload the latest settings before editing again.','Настройки изменены в другом сеансе. Черновик сохранён. Загрузите актуальные настройки перед редактированием.')
    if(error.code==='validation_error')return p('请检查标出的字段后重新保存。','Check the marked fields and save again.','Проверьте отмеченные поля и сохраните снова.')
    if(error.code==='unknown_settings_fields')return p('服务端未接受这些设置字段，请刷新页面后重试。当前修改已保留。','The server did not accept these settings fields. Refresh the page and retry. Your draft is preserved.','Сервер не принял поля настроек. Обновите страницу и повторите; черновик сохранён.')
    if(error.code==='request_timeout')return p('保存请求超时，无法确认是否已生效。当前修改已保留；重新载入以核对服务器设置。','The save request timed out; its outcome is unknown. Your draft is preserved. Reload to check the server settings.','Время ожидания истекло; результат неизвестен. Черновик сохранён. Загрузите настройки с сервера для проверки.')
  }
  return p('保存失败，当前修改已保留。请检查服务连接后重试。','Could not save. Your changes are preserved. Check the service connection and retry.','Не удалось сохранить. Изменения остались в форме. Проверьте соединение и повторите.')
}
function isSiteSettings(value:unknown):value is SiteSettings {
  if(!value||typeof value!=='object')return false
  const row=value as SiteSettings
  return typeof row.site_name==='string'&&typeof row.site_description==='string'&&intervals.includes(row.refresh_interval_seconds)&&Number.isInteger(row.revision)&&row.revision>=0
}
async function saveSettings() {
  if(!isAdmin.value||saving.value||!baseline.value||!dirty.value)return
  const errors:Record<string,string[]>={}
  if(draft.site_name.trim().length>64)errors.site_name=[p('站点名称最多 64 个字符。','Use no more than 64 characters for the site name.','Название должно содержать не более 64 символов.')]
  if(draft.site_description.trim().length>160)errors.site_description=[p('说明最多 160 个字符。','Use no more than 160 characters.','Не более 160 символов.')]
  if(!intervals.includes(draft.refresh_interval_seconds))errors.refresh_interval_seconds=[p('请选择可用的刷新频率。','Choose an available refresh interval.','Выберите допустимый интервал обновления.')]
  fieldErrors.value=errors;saveError.value='';saveMessage.value=''
  if(Object.keys(errors).length)return
  const epoch=++saveEpoch
  saveController=new AbortController();saving.value=true
  try {
    const result=await request<unknown>('ops/settings/',{site_name:draft.site_name.trim(),site_description:draft.site_description.trim(),refresh_interval_seconds:draft.refresh_interval_seconds,revision:baseline.value.revision},{signal:saveController.signal})
    if(!alive||epoch!==saveEpoch)return
    if(!isSiteSettings(result))throw new Error('Invalid settings response')
    applySettings(result);emit('saved',result)
    saveMessage.value=p('站点设置已保存。','Site settings saved.','Настройки сайта сохранены.')
  } catch(error) {
    if(!alive||epoch!==saveEpoch)return
    saveError.value=settingError(error)
    if(error instanceof ApiError){fieldErrors.value=error.fieldErrors??{};conflict.value=error.status===409;if(conflict.value)emit('retrySettings')}
  } finally {if(alive&&epoch===saveEpoch)saving.value=false}
}
</script>

<template>
  <section class="settings-workspace" data-settings-workspace>
    <header class="settings-header"><span class="settings-context">{{p('站点管理与个人偏好','Site management and personal preferences','Управление сайтом и личные настройки')}}</span><span class="settings-actor">{{session?.user?`${session.user.username} · ${roleLabel(session.user.role,locale)}`:p('访客 · 只读','Guest · read only','Гость · только чтение')}}</span></header>
    <div class="settings-layout">
      <nav class="settings-nav" :aria-label="p('设置分类','Settings categories','Разделы настроек')"><button v-for="item in sections" :key="item.key" type="button" :data-settings-section="item.key" :aria-label="item.label" :aria-current="section===item.key?'page':undefined" :class="{selected:section===item.key}" @click="section=item.key"><span>{{item.label}}</span><small>{{item.description}}</small><span v-if="item.key==='general'&&dirty" class="settings-dirty-dot" :aria-label="p('有未保存修改','Unsaved changes','Есть несохранённые изменения')"></span></button></nav>
      <div class="settings-content">
        <header class="settings-section-heading"><h3>{{activeSection.label}}</h3><p>{{activeSection.description}}</p></header>
        <div v-if="section==='general'" class="settings-general">
          <div v-if="settingsError" class="settings-notice settings-error" role="alert"><p>{{settingsError}}</p><button type="button" class="settings-button" :disabled="saving" @click="emit('retrySettings')">{{p('重试加载','Retry loading','Повторить загрузку')}}</button></div>
          <p v-if="!baseline" class="settings-empty" role="status">{{settingsError?p('暂时无法显示站点设置。','Site settings are currently unavailable.','Настройки сайта пока недоступны.'):p('正在加载站点设置…','Loading site settings…','Загрузка настроек сайта…')}}</p>
          <template v-else>
            <div v-if="!isAdmin" class="settings-notice"><p>{{p('站点设置对所有用户生效，由管理员修改。你可以在“界面偏好”中调整自己的显示方式。','Site settings apply to everyone and are managed by administrators. Change your own display options in Preferences.','Общие настройки меняет администратор. Собственные параметры отображения доступны в разделе «Интерфейс».')}}</p></div>
            <div v-if="conflict||newerSettings" class="settings-notice settings-warning" role="alert"><p>{{p('服务器上已有更新的设置。重新载入会丢弃当前未保存的修改。','Newer settings are available on the server. Reloading will discard your unsaved changes.','На сервере есть новые настройки. Загрузка отменит несохранённые изменения.')}}</p><button type="button" class="settings-button" :disabled="saving" @click="reloadSettings">{{p('重新载入最新设置','Reload latest settings','Загрузить актуальные настройки')}}</button></div>
            <form class="settings-form" :aria-busy="saving" @submit.prevent="saveSettings">
              <fieldset :disabled="!isAdmin||saving">
                <div class="settings-field"><label for="settings-site-name">{{p('站点名称','Site name','Название сайта')}}</label><input id="settings-site-name" v-model="draft.site_name" type="text" maxlength="64" autocomplete="off" :aria-invalid="!!fieldErrors.site_name" aria-describedby="settings-site-name-help settings-site-name-error"/><p id="settings-site-name-help" class="settings-help">{{p('显示在工作空间标题中，最多 64 个字符；留空使用默认名称。','Shown in the workspace title. Up to 64 characters; leave blank to use the default name.','Отображается в заголовке. До 64 символов; пустое поле возвращает название по умолчанию.')}}</p><p id="settings-site-name-error" v-if="fieldErrors.site_name" class="settings-field-error">{{fieldErrors.site_name.join(' ')}}</p></div>
                <div class="settings-field"><label for="settings-site-description">{{p('站点说明','Site description','Описание сайта')}}</label><textarea id="settings-site-description" v-model="draft.site_description" rows="3" maxlength="160" :aria-invalid="!!fieldErrors.site_description" aria-describedby="settings-description-error"></textarea><div class="settings-field-meta"><span>{{draft.site_description.length}} / 160</span></div><p id="settings-description-error" v-if="fieldErrors.site_description" class="settings-field-error">{{fieldErrors.site_description.join(' ')}}</p></div>
                <div class="settings-field settings-field-short"><label for="settings-refresh">{{p('状态刷新间隔','Status refresh interval','Интервал обновления статуса')}}</label><select id="settings-refresh" v-model.number="draft.refresh_interval_seconds" :aria-invalid="!!fieldErrors.refresh_interval_seconds" aria-describedby="settings-refresh-help settings-refresh-error"><option v-for="seconds in intervals" :key="seconds" :value="seconds">{{seconds}} {{p('秒','seconds','сек.')}}</option></select><p id="settings-refresh-help" class="settings-help">{{p('用于任务列表与服务状态刷新；不改变数据采样频率。','Controls task list and service status refresh; data sampling is unchanged.','Интервал обновления списка задач и состояния службы; частота измерений не меняется.')}}</p><p id="settings-refresh-error" v-if="fieldErrors.refresh_interval_seconds" class="settings-field-error">{{fieldErrors.refresh_interval_seconds.join(' ')}}</p></div>
              </fieldset>
              <div v-if="saveError" class="settings-notice settings-error" role="alert"><p>{{saveError}}</p><button v-if="!session?.user" type="button" class="settings-button" @click="emit('auth','login')">{{p('登录','Sign in','Войти')}}</button></div>
              <p v-if="saveMessage" class="settings-notice settings-success" role="status">{{saveMessage}}</p>
              <footer class="settings-form-footer"><span class="settings-save-state" role="status">{{dirty?p('有未保存的修改','Unsaved changes','Есть несохранённые изменения'):p('已与服务器同步','Up to date with the server','Синхронизировано с сервером')}}</span><div v-if="isAdmin" class="settings-actions"><button type="button" class="settings-button" :disabled="!dirty||saving" @click="resetDraft">{{p('撤销修改','Discard changes','Отменить изменения')}}</button><button type="submit" class="settings-button settings-primary" :disabled="!dirty||saving||conflict||newerSettings">{{saving?p('正在保存…','Saving…','Сохранение…'):p('保存设置','Save settings','Сохранить')}}</button></div></footer>
            </form>
          </template>
        </div>
        <div v-else-if="section==='preferences'" class="settings-preferences">
          <p class="settings-scope">{{p('这些选项保存在当前浏览器，只影响你的界面。','These options are stored in this browser and affect your interface only.','Эти параметры хранятся в текущем браузере и влияют только на ваш интерфейс.')}}</p>
          <div class="settings-preference-row"><div><label for="settings-language">{{p('界面语言','Interface language','Язык интерфейса')}}</label><p>{{p('应用于导航、表单与说明。','Used for navigation, forms and descriptions.','Язык навигации, форм и описаний.')}}</p></div><select id="settings-language" :value="locale" @change="emit('language',($event.target as HTMLSelectElement).value)"><option value="zh">简体中文</option><option value="en">English</option><option value="ru">Русский</option></select></div>
          <fieldset class="settings-preference-row"><legend>{{p('界面密度','Display density','Плотность интерфейса')}}</legend><p>{{p('调整工作空间的间距。','Adjust workspace spacing.','Настройка отступов в рабочей среде.')}}</p><div class="settings-choices"><label :class="{selected:uiPreferences.density==='comfortable'}"><input type="radio" name="settings-density" value="comfortable" :checked="uiPreferences.density==='comfortable'" @change="changePreference({density:'comfortable'},$event)"/><span>{{p('舒适','Comfortable','Обычная')}}</span></label><label :class="{selected:uiPreferences.density==='compact'}"><input type="radio" name="settings-density" value="compact" :checked="uiPreferences.density==='compact'" @change="changePreference({density:'compact'},$event)"/><span>{{p('紧凑','Compact','Компактная')}}</span></label></div></fieldset>
          <p v-if="preferenceMessage" :class="['settings-notice',preferenceError?'settings-error':'settings-success']" :role="preferenceError?'alert':'status'">{{preferenceMessage}}</p>
        </div>
        <OperationsCenter v-else-if="isOperationsSection" :key="section" :locale="locale" :session="session" :initial-tab="section" embedded :refresh-interval="siteSettings?.refresh_interval_seconds??5" @session="emit('session',$event)" @auth="emit('auth',$event)" @open-job="emit('openJob',$event)" @track="emit('track',$event)"/>
        <div v-else-if="section==='integrations'" class="settings-integrations">
          <p class="settings-scope">{{p('当前连接能力和配置状态。','Current connection capabilities and configuration status.','Доступные подключения и состояние конфигурации.')}}</p>
          <article class="settings-integration"><div><h4>{{p('现场工业数据','Plant data','Данные предприятия')}}</h4><p>{{p('当前使用公开数据与本地仿真。尚未连接现场设备、网关或生产系统。','The system currently uses public data and local simulation. Plant equipment, gateways and production systems are not connected.','Используются открытые данные и локальная модель. Оборудование, шлюзы и производственные системы предприятия не подключены.')}}</p></div><span class="settings-status">{{p('未接入','Not connected','Не подключено')}}</span></article>
          <AiConnectionPanel :locale="locale" :actor="session?.user" />
          <article class="settings-integration"><div><h4>{{p('手机通知','Mobile notifications','Мобильные уведомления')}}</h4><p>{{p('Keep 与 ntfy 通知通道尚未配置。当前不会向手机推送告警。','Keep and ntfy notification channels are not configured. Alerts are not currently sent to mobile devices.','Каналы Keep и ntfy не настроены. Оповещения на мобильные устройства не отправляются.')}}</p></div><span class="settings-status">{{p('未配置','Not configured','Не настроено')}}</span></article>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.settings-workspace{color:#e3e4e6;font-size:14px;line-height:1.6;min-width:0}.settings-header{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;margin-bottom:24px}.settings-context{font-size:var(--fs-meta);color:var(--muted,#a9abae);padding-top:6px}.settings-section-heading p{margin:0;color:var(--muted,#a9abae)}.settings-actor{font-size:var(--fs-meta);padding:6px 10px;border:1px solid var(--border,#404245);border-radius:4px;color:#c1c3c7;overflow-wrap:anywhere}.settings-layout{display:grid;grid-template-columns:230px minmax(0,1fr);gap:28px;align-items:start}.settings-nav{display:flex;flex-direction:column;gap:4px}.settings-nav button{position:relative;appearance:none;display:flex;flex-direction:column;align-items:flex-start;text-align:left;gap:3px;padding:12px 14px;background:transparent;color:#c4c6c9;border:1px solid transparent;border-radius:5px;min-height:54px;font:inherit;cursor:pointer}.settings-nav button:hover{background:#25272a}.settings-nav button.selected{background:#2b2d31;color:#eff0f3;border-color:#354865}.settings-nav button.selected:before{content:'';position:absolute;left:0;top:10px;bottom:10px;width:3px;background:var(--cyan,#80aae9);border-radius:2px}.settings-nav small{font-size:var(--fs-meta);line-height:1.5;color:var(--muted,#a9abae)}.settings-dirty-dot{position:absolute;right:10px;top:14px;width:6px;height:6px;border-radius:50%;background:#e7bc7c}.settings-content{min-width:0;padding:25px 28px;background:var(--panel,#1e2024);border:1px solid var(--border,#404245);border-radius:7px}.settings-section-heading{padding-bottom:20px;margin-bottom:22px;border-bottom:1px solid var(--border,#404245)}.settings-section-heading h3{margin:0 0 4px;font-size:18px;font-weight:600}.settings-section-heading p{font-size:13px}.settings-form fieldset{border:0;padding:0;margin:0;min-width:0}.settings-field{margin-bottom:24px;max-width:680px}.settings-field>label,.settings-preference-row label,.settings-preference-row legend{font-weight:500;color:#e1e2e5}.settings-field>label{display:block;margin-bottom:8px}.settings-field>label>span{color:#9eb4d4}.settings-workspace input[type=text],.settings-workspace textarea,.settings-workspace select{display:block;box-sizing:border-box;width:100%;border:1px solid #4f5155;border-radius:4px;background:#181a1d;color:#ebecef;font:inherit;padding:10px 12px;min-height:44px}.settings-workspace textarea{resize:vertical;min-height:94px}.settings-workspace select{padding-right:26px}.settings-workspace input:disabled,.settings-workspace textarea:disabled,.settings-workspace select:disabled{opacity:1;color:#b6b8bb;background:#1d1f23;cursor:not-allowed}.settings-workspace [aria-invalid=true]{border-color:#cf898d}.settings-help{font-size:var(--fs-meta);color:var(--muted,#a9abae);margin:7px 0 0;line-height:1.6}.settings-field-meta{display:flex;gap:15px;justify-content:space-between;align-items:baseline}.settings-field-meta>span{font-size:var(--fs-meta);color:var(--muted,#a9abae);white-space:nowrap}.settings-field-short select{max-width:210px}.settings-field-error{font-size:var(--fs-meta);color:#f0b0b3;margin:6px 0}.settings-notice{border:1px solid #494b4e;border-radius:5px;background:#26282c;padding:12px 14px;margin:0 0 20px;color:#c9cbce;font-size:13px;overflow-wrap:anywhere}.settings-notice p{margin:0}.settings-notice button{margin-top:10px}.settings-error{background:#35272e;border-color:#79515c;color:#f0bcc5}.settings-warning{background:#302d26;border-color:#78694c;color:#dfcca7}.settings-success{background:#232427;border-color:#424f63;color:#b1c0d7}.settings-empty{padding:24px 0;color:var(--muted,#a9abae)}.settings-form-footer{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:16px;border-top:1px solid var(--border,#404245);padding-top:20px;margin-top:30px}.settings-save-state{font-size:var(--fs-meta);color:var(--muted,#a9abae)}.settings-actions{display:flex;gap:10px;flex-wrap:wrap}.settings-button{appearance:none;min-height:44px;padding:8px 15px;border:1px solid #56585c;background:#313337;color:#dddfe2;border-radius:4px;font:inherit;font-size:13px;cursor:pointer;transition:background .15s}.settings-button:hover:not(:disabled){background:#434549}.settings-primary{background:#a0bde8;border-color:#a0bde8;color:#222428;font-weight:600}.settings-primary:hover:not(:disabled){background:#bbd0ef}.settings-button:disabled{opacity:.45;cursor:not-allowed}.settings-workspace button:focus-visible,.settings-workspace input:focus-visible,.settings-workspace select:focus-visible,.settings-workspace textarea:focus-visible{outline:2px solid var(--cyan,#91b7ef);outline-offset:3px}.settings-scope{font-size:13px;color:var(--muted,#a9abae);margin:0 0 22px}.settings-preference-row{margin:0 0 24px;padding:0 0 24px;border:0;border-bottom:1px solid var(--border,#404245);min-width:0}.settings-preference-row>div>p,.settings-preference-row>p{margin:5px 0 12px;color:var(--muted,#a9abae);font-size:var(--fs-meta)}.settings-preference-row>legend{padding:0;font-size:14px}.settings-preference-row>select{max-width:240px}.settings-choices{display:flex;gap:10px;flex-wrap:wrap;margin-top:12px}.settings-choices>label{display:flex;align-items:center;gap:10px;min-height:44px;padding:8px 14px;border:1px solid #4a4c50;background:#212326;border-radius:5px;cursor:pointer;font-weight:400}.settings-choices>label.selected{background:#343639;border-color:#718cb5;color:#eaebee}.settings-choices input{accent-color:#a6c2eb;width:16px;height:16px;flex-shrink:0}.settings-integration{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;padding:20px 0;border-top:1px solid var(--border,#404245)}.settings-integration h4{margin:0 0 6px;font-size:14px;font-weight:600}.settings-integration p{margin:0;color:var(--muted,#a9abae);font-size:13px;max-width:640px}.settings-status{flex-shrink:0;padding:3px 8px;font-size:var(--fs-meta);border:1px solid #535558;color:#c1c2c5;border-radius:4px;background:#303235}
@media(max-width:1100px){.settings-layout{grid-template-columns:190px minmax(0,1fr);gap:18px}.settings-content{padding:22px}.settings-nav button{padding:11px}.settings-nav small{font-size:var(--fs-meta)}}
@media(max-width:760px){.settings-header{flex-direction:column;gap:12px}.settings-layout{grid-template-columns:minmax(0,1fr);gap:16px}.settings-nav{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}.settings-nav button{min-height:48px;border-color:var(--border,#404245);justify-content:center}.settings-nav small{display:none}.settings-nav button.selected:before{top:8px;bottom:8px}.settings-content{padding:18px 16px}.settings-form-footer{align-items:flex-start}.settings-actions{width:100%}.settings-actions button{flex:1}.settings-integration{flex-direction:column;gap:10px}.settings-choices{flex-direction:column}.settings-choices>label{min-height:48px}.settings-field-meta{align-items:flex-start}.settings-actor{font-size:var(--fs-meta)}}
@media(prefers-reduced-motion:reduce){.settings-button{transition:none}}
</style>
