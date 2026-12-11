<script setup lang="ts">
import {computed,nextTick,onMounted,onUnmounted,ref,watch} from 'vue'
import {useI18n} from 'vue-i18n'
import Icon from './AppIcon.vue'
import {phrase} from '../workbench'
import {roleLabel,type Session} from '../runtime'
import {navigationEntry,entryLanding,type WorkspacePage,type NavigationEntry} from '../navigation'
import {uiPreferences,updatePreferences,type SiteSettings} from '../ui-preferences'

const props=defineProps<{page:WorkspacePage,locale:string,session:Session|null,siteSettings:SiteSettings|null,activeEvents:number}>()
const emit=defineEmits<{navigate:[page:WorkspacePage],language:[locale:string],account:[],operations:[],method:[]}>()
const {t}=useI18n()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const mobileOpen=ref(false),menuButton=ref<HTMLButtonElement>(),drawer=ref<HTMLElement>(),preferenceError=ref(false)
const siteName=computed(()=>props.siteSettings?.site_name||p('锅炉与供汽系统','Boiler & steam system','Котлы и пароснабжение'))
const groups=computed(()=>[
  {key:'operations',label:p('运行监控','OPERATIONS','МОНИТОРИНГ'),items:['overview','events','assistant']},
  {key:'analytics',label:p('分析与调度','ANALYSIS','АНАЛИЗ'),items:['data','control']},
  {key:'management',label:p('记录与管理','RECORDS','ЗАПИСИ'),items:['experiments','settings']},
])
const entryTitle=(item:string)=>item==='data'?p('数据与预测','Data & forecasts','Данные и прогнозы'):item==='control'?p('调度与控制','Dispatch & control','Распределение и управление'):item==='experiments'?p('实验与任务','Experiments & tasks','Эксперименты и задачи'):t(item)
const activeEntry=computed(()=>navigationEntry[props.page])
const oldPages=new Set(['overview','data','forecast','optimize','control','experiments'])
const simulationPage=computed(()=>['overview','optimize','control','experiments'].includes(props.page))
const simulationReplayLabel=computed(()=>p('仿真回放','Simulation replay','Запись модели'))
const disconnectedLabel=computed(()=>p('现场未接入','Plant not connected','Объект не подключён'))
const navigationDataContext=computed(()=>simulationPage.value
  ?{mode:'simulation',label:`${simulationReplayLabel.value} · ${disconnectedLabel.value}`}
  :props.page==='data'
    ?{mode:'mixed_sources',label:p('公开历史数据与仿真基准 · 现场未接入','Public history & simulation benchmarks · plant not connected','Открытый архив и модели · объект не подключён')}
    :props.page==='forecast'
      ?{mode:'public_history',label:p('公开历史数据 · 现场未接入','Public historical data · plant not connected','Открытый архив · объект не подключён')}
      :{mode:'disconnected',label:p('现场设备未接入','Plant equipment not connected','Оборудование объекта не подключено')})
const navigationContextTitle=computed(()=>`${p('数据性质','Data context','Источник данных')}: ${navigationDataContext.value.label}`)
const replayEventTitle=computed(()=>p('当前仿真回放事件数','Events in the current simulation frame','События текущего кадра модели'))
function navLabel(item:string){
  if(item==='data-context')return navigationContextTitle.value
  if(item==='events'&&replayBadgeVisible.value)return `${t(item)} · ${replayEventTitle.value}: ${props.activeEvents}`
  return entryTitle(item)
}
const desktop=window.matchMedia('(min-width:901px)')
const desktopViewport=ref(desktop.matches)
const replayBadgeVisible=computed(()=>props.activeEvents>0&&(!desktopViewport.value||simulationPage.value))
const replayBadgeLabel=computed(()=>`${p('仿','SIM','МОД.')} ${props.activeEvents>9?'9+':props.activeEvents}`)
const navigationTip=ref<{text:string,left:number,top:number}|null>(null)
let tipTarget:HTMLElement|null=null,tipTimer:ReturnType<typeof setTimeout>|undefined
function cancelTipHide(){if(tipTimer)clearTimeout(tipTimer);tipTimer=undefined}
function clearTip(){cancelTipHide();navigationTip.value=null;tipTarget=null}
function positionTip(){
  if(!tipTarget||!navigationTip.value||!desktopViewport.value||!uiPreferences.sidebarCollapsed)return
  const rect=tipTarget.getBoundingClientRect()
  navigationTip.value={...navigationTip.value,left:rect.right+12,top:Math.max(30,Math.min(window.innerHeight-30,rect.top+rect.height/2))}
}
function showTip(event:FocusEvent|MouseEvent,item:string){
  if(!desktopViewport.value||!uiPreferences.sidebarCollapsed)return
  cancelTipHide();tipTarget=event.currentTarget as HTMLElement
  navigationTip.value={text:navLabel(item),left:0,top:0};positionTip()
}
function leaveTip(event:FocusEvent|MouseEvent){
  if(document.activeElement===event.currentTarget)return
  cancelTipHide();tipTimer=setTimeout(clearTip,120)
}
function navigate(value:string){const wasOpen=mobileOpen.value;const entry=value as NavigationEntry;emit('navigate',value==='settings'||value==='overview'?value as WorkspacePage:activeEntry.value===entry?props.page:entryLanding[entry]);mobileOpen.value=false;if(wasOpen)nextTick(()=>document.getElementById('page-title')?.focus({preventScroll:true}))}
function focusMain(){document.getElementById('main-content')?.focus()}
async function openMenu(){
  mobileOpen.value=true
  await nextTick()
  // Wait for the drawer's hidden-to-visible style change before moving focus.
  await new Promise<void>(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())))
  if(mobileOpen.value&&!desktop.matches)drawer.value?.querySelector<HTMLButtonElement>('.nav-close')?.focus({preventScroll:true})
}
async function closeMenu(){mobileOpen.value=false;await nextTick();menuButton.value?.focus()}
function keydown(event:KeyboardEvent){
  if(!mobileOpen.value){if(event.key==='Escape'&&navigationTip.value){event.preventDefault();clearTip()}return}
  if(event.key==='Escape'){event.preventDefault();closeMenu();return}
  if(event.key!=='Tab')return
  const elements=Array.from(drawer.value?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href]')??[]).filter(el=>el.getClientRects().length)
  const first=elements[0],last=elements.at(-1)
  if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
  else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus()}
}
function collapse(){preferenceError.value=!updatePreferences({sidebarCollapsed:!uiPreferences.sidebarCollapsed})}
let previousOverflow=''
function viewportChanged(){desktopViewport.value=desktop.matches;clearTip();if(desktop.matches&&mobileOpen.value){mobileOpen.value=false;nextTick(()=>drawer.value?.querySelector<HTMLButtonElement>('[aria-current="page"]')?.focus())}}
onMounted(()=>{desktop.addEventListener('change',viewportChanged);window.addEventListener('resize',positionTip);window.addEventListener('scroll',positionTip,true)})
watch(()=>[uiPreferences.sidebarCollapsed,props.locale,props.page],clearTip)
watch(mobileOpen,open=>{if(open){previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden'}else document.body.style.overflow=previousOverflow})
onUnmounted(()=>{desktop.removeEventListener('change',viewportChanged);window.removeEventListener('resize',positionTip);window.removeEventListener('scroll',positionTip,true);clearTip();if(mobileOpen.value)document.body.style.overflow=previousOverflow})
</script>

<template>
  <div class="app-shell enterprise-shell" :class="{'rail-collapsed':uiPreferences.sidebarCollapsed,'mobile-menu-open':mobileOpen}" :data-density="uiPreferences.density" :lang="locale" @keydown="keydown">
    <a class="skip-link" href="#main-content" @click.prevent="focusMain">{{p('跳到内容','Skip to content','К содержимому')}}</a>
    <div v-if="mobileOpen" class="navigation-scrim" @click="closeMenu"/>
    <aside id="application-navigation" ref="drawer" class="app-navigation" :class="{'is-open':mobileOpen}" :role="mobileOpen?'dialog':undefined" :aria-modal="mobileOpen?true:undefined" :aria-label="p('主导航','Main navigation','Главное меню')">
      <div class="navigation-brand"><a href="#/workspace/overview" :aria-label="p('工业运行平台首页','Industrial platform home','Главная промышленной платформы')" @click.prevent="navigate('overview')"><span class="enterprise-mark" aria-hidden="true"><Icon name="plant" :size="22"/></span><span class="brand-word">STEAMLAB<small>{{p('工业运行平台','INDUSTRIAL OPERATIONS','ПРОМЫШЛЕННАЯ СИСТЕМА')}}</small></span></a><button class="nav-close" :aria-label="p('关闭导航','Close navigation','Закрыть меню')" @click="closeMenu"><Icon name="close"/></button></div>
      <button v-if="!desktopViewport" class="site-selector" :title="siteName" @click="navigate('settings')"><Icon name="plant" :size="18"/><span><small>{{p('当前站点','CURRENT SITE','ТЕКУЩИЙ ОБЪЕКТ')}}</small><b>{{siteName}}</b></span><Icon name="chevron" :size="14"/></button>
      <nav class="application-menu" :aria-label="p('功能导航','Application navigation','Разделы приложения')">
        <div v-for="group in groups" :key="group.key" class="application-nav-group" :class="{'application-nav-management':group.key==='management'}" :data-navigation-group="group.key" :data-navigation-management="group.key==='management'?'':undefined"><p class="application-group-label">{{group.label}}</p>
          <button v-for="item in group.items" :key="item" :class="['application-nav-link',oldPages.has(item)?'nav-item':'management-nav-item',{active:activeEntry===item}]" :data-nav="item" :title="navLabel(item)" :aria-label="navLabel(item)" :aria-current="activeEntry===item?'page':undefined" @click="navigate(item)" @mouseenter="showTip($event,item)" @mouseleave="leaveTip" @focus="showTip($event,item)" @blur="leaveTip">
            <Icon :name="item" :size="19"/><span class="application-nav-text">{{entryTitle(item)}}</span><span v-if="item==='events'&&replayBadgeVisible" class="navigation-count" data-navigation-count :title="`${replayEventTitle}: ${activeEvents}`" :aria-label="`${replayEventTitle}: ${activeEvents}`">{{desktopViewport?replayBadgeLabel:`${p('回放','Replay','Модель')} ${activeEvents}`}}</span>
          </button>
        </div>
      </nav>
      <div class="navigation-footer"><button class="collapse-navigation" :aria-expanded="!uiPreferences.sidebarCollapsed" :aria-label="uiPreferences.sidebarCollapsed?p('展开导航','Expand navigation','Раскрыть меню'):p('收起导航','Collapse navigation','Свернуть меню')" :title="uiPreferences.sidebarCollapsed?p('展开导航','Expand navigation','Раскрыть меню'):p('收起导航','Collapse navigation','Свернуть меню')" @click="collapse"><Icon name="panel" :size="18"/><span>{{uiPreferences.sidebarCollapsed?p('展开导航','Expand menu','Раскрыть меню'):p('收起导航','Collapse menu','Свернуть меню')}}</span></button><p v-if="preferenceError" data-navigation-preference-error role="status">{{p('浏览器无法保存此偏好。','This browser could not save the preference.','Не удалось сохранить настройку браузера.')}}</p></div>
    </aside>
    <div class="main-shell" :inert="mobileOpen||undefined">
      <header class="application-header">
        <div class="header-location"><button ref="menuButton" class="mobile-menu-toggle" aria-controls="application-navigation" :aria-expanded="mobileOpen" :aria-label="p('打开导航菜单','Open navigation menu','Открыть меню')" @click="openMenu"><Icon name="menu"/></button><span class="header-site" :title="siteSettings?.site_description||siteName">{{siteName}}<small v-if="siteSettings?.site_description">{{siteSettings.site_description}}</small></span><Icon class="header-separator" name="chevron" :size="13"/><span class="header-page">{{entryTitle(activeEntry)}}</span></div>
        <div class="header-actions"><span class="environment-chip" data-header-data-mode :data-mode="navigationDataContext.mode" :title="navigationContextTitle"><span aria-hidden="true"/><span class="environment-chip-text">{{navigationDataContext.label}}</span></span><button class="header-icon" data-operations-open :title="p('任务快捷查看','Quick task view','Быстрый просмотр задач')" :aria-label="p('任务快捷查看','Quick task view','Быстрый просмотр задач')" @click="emit('operations')"><Icon name="tasks" :size="19"/></button><button class="header-icon header-help" :title="p('模型与方法','Models & methods','Модели и методы')" :aria-label="p('模型与方法','Models & methods','Модели и методы')" @click="emit('method')"><Icon name="help" :size="19"/></button>
          <label class="header-language"><Icon name="globe" :size="17"/><span class="sr-only">{{p('界面语言','Interface language','Язык интерфейса')}}</span><select :value="locale" @change="emit('language',($event.target as HTMLSelectElement).value)"><option value="zh">中文</option><option value="en">EN</option><option value="ru">RU</option></select></label>
          <button class="header-account" data-auth-entry :title="session?.user?roleLabel(session.user.role,locale):p('登录 / 注册','Sign in / Register','Вход / Регистрация')" @click="emit('account')"><span class="header-avatar" aria-hidden="true">{{session?.user?.username.slice(0,1).toUpperCase()||'G'}}</span><span>{{session?.user?.username||p('访客','Guest','Гость')}}<small>{{session?.user?roleLabel(session.user.role,locale):p('登录账号','Sign in','Войти')}}</small></span><Icon name="chevron" :size="13"/></button>
        </div>
      </header>
      <slot/>
    </div>
  </div>
  <Teleport to="body"><div v-if="navigationTip" class="navigation-tooltip" data-nav-tooltip role="tooltip" aria-hidden="true" :style="{left:`${navigationTip.left}px`,top:`${navigationTip.top}px`}" @mouseenter="cancelTipHide" @mouseleave="clearTip">{{navigationTip.text}}</div></Teleport>
</template>
