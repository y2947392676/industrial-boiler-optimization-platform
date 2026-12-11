<script lang="ts">
let launcherCount=0
</script>
<script setup lang="ts">
import {computed,defineAsyncComponent,nextTick,onMounted,onUnmounted,ref,watchEffect} from 'vue'
import Icon from './AppIcon.vue'
import {phrase} from '../workbench'
const AgentPanel=defineAsyncComponent(()=>import('./AgentPanel.vue'))
const props=defineProps<{locale:string;actor?:{username:string;role:string}|null;event?:string;page:string;suspended?:boolean}>()
const emit=defineEmits<{login:[]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const open=ref(false),initialized=ref(false),context=ref<string>(),launcher=ref<HTMLButtonElement>(),panel=ref<{focus:()=>void}>()
const allowed=computed(()=>!!props.actor&&['operator','admin'].includes(props.actor.role))
const shown=computed(()=>props.page!=='assistant'&&!props.suspended)
const fullLink=computed(()=>context.value?`#/workspace/assistant?${new URLSearchParams({event:context.value})}`:'#/workspace/assistant')
async function toggle(){
 if(open.value){close();return}
 if(!initialized.value){context.value=props.event;initialized.value=true}
 open.value=true;await nextTick();panel.value?.focus()
}
function close(){open.value=false;nextTick(()=>launcher.value?.focus({preventScroll:true}))}
function escape(event:KeyboardEvent){if(open.value&&shown.value&&event.key==='Escape'&&!event.defaultPrevented&&!document.querySelector('dialog[open]')){event.preventDefault();close()}}
function revealFocus(event:FocusEvent){
 const target=event.target
 if(!open.value||!shown.value||!(target instanceof HTMLElement)||target.closest('[data-agent-widget]'))return
 const windowRect=document.querySelector<HTMLElement>('[data-agent-chat]')?.getBoundingClientRect(),r=target.getBoundingClientRect()
 if(windowRect&&r.width&&r.height&&r.left<windowRect.right&&r.right>windowRect.left&&r.top<windowRect.bottom&&r.bottom>windowRect.top){
  // Preserve the focused page control and the conversation in this nonmodal UI.
  open.value=false
 }
}
// The page reserves room for the floating button (theme.css) only while it is shown. The launcher is re-keyed on
// sign-in, so the new instance can mount before the old one unmounts; a shared count keeps the class correct.
let reserving=false
function reserve(on:boolean){if(on===reserving)return;reserving=on;launcherCount+=on?1:-1;document.documentElement.classList.toggle('has-agent-launcher',launcherCount>0)}
watchEffect(()=>reserve(shown.value))
onMounted(()=>{document.addEventListener('keydown',escape);document.addEventListener('focusin',revealFocus)})
onUnmounted(()=>{document.removeEventListener('keydown',escape);document.removeEventListener('focusin',revealFocus);reserve(false)})
</script>
<template>
 <div v-show="shown" class="agent-widget" data-agent-widget>
  <section v-if="initialized" v-show="open" id="operations-assistant-chat" class="agent-chat-window" role="dialog" aria-modal="false" aria-labelledby="assistant-chat-heading" data-agent-chat>
   <header class="agent-chat-header"><div class="agent-chat-brand"><span class="agent-chat-avatar"><Icon name="robot" :size="24"/></span><div><h2 id="assistant-chat-heading">{{p('运维助手','Operations assistant','Помощник оператора')}}</h2><span>{{p('异常 · 预测 · 仿真','Events · Forecasts · Simulation','События · Прогнозы · Расчёты')}}</span></div></div><div class="agent-chat-tools"><a :href="fullLink" :aria-label="p('展开对话页面','Open conversation page','Открыть страницу диалога')" :title="p('展开页面','Expand page','Страница диалога')" data-agent-chat-expand><Icon name="external" :size="17"/></a><button type="button" :aria-label="p('收起运维助手','Minimize operations assistant','Свернуть помощника')" :title="p('收起','Minimize','Свернуть')" data-agent-chat-close @click="close"><Icon name="close" :size="20"/></button></div></header>
   <AgentPanel v-if="allowed" ref="panel" :locale="locale" :event="context" compact :visible="open&&shown" />
   <div v-else class="agent-chat-access" role="status"><span class="agent-chat-avatar"><Icon name="robot" :size="30"/></span><h3>{{p('你好，我是运维助手','Hello, I am your operations assistant','Здравствуйте, я помощник оператора')}}</h3><p>{{p('提问需要操作员或管理员账号。你也可以先查看事件证据。','Questions require an operator or administrator account. You can still view event evidence.','Для вопросов нужна запись оператора или администратора. Данные событий доступны для просмотра.')}}</p><button v-if="!actor" type="button" class="primary-button" @click="emit('login')">{{p('登录后提问','Sign in to ask','Войти и задать вопрос')}}</button><a href="#/workspace/events">{{p('查看异常与证据','View events & evidence','Открыть события и данные')}}</a></div>
  </section>
  <button ref="launcher" type="button" class="agent-launcher" :class="{'is-open':open}" :aria-expanded="open" aria-controls="operations-assistant-chat" :aria-label="open?p('收起运维助手','Minimize operations assistant','Свернуть помощника'):p('打开运维助手','Open operations assistant','Открыть помощника')" :title="p('运维助手','Operations assistant','Помощник оператора')" data-agent-launcher @click="toggle"><Icon :name="open?'close':'robot'" :size="25"/></button>
 </div>
</template>
<style scoped>
.agent-widget{position:fixed;right:max(16px,env(safe-area-inset-right));bottom:max(16px,env(safe-area-inset-bottom));z-index:70;font-family:inherit;color:var(--text,#eef0f4)}.agent-launcher{display:flex;align-items:center;justify-content:center;gap:9px;width:52px;height:52px;padding:0;border:1px solid #91b4e0;border-radius:50%;box-shadow:0 8px 30px #0005;background:#6c9bd9;color:#111d2e;font:inherit;font-size:14px;font-weight:600;cursor:pointer}.agent-launcher:hover{background:#88b0e5}.agent-launcher.is-open{background:var(--panel,#222427);border-color:var(--border,#454950);color:var(--text,#eef0f4)}.agent-chat-window{position:absolute;right:0;bottom:66px;width:430px;height:min(650px,calc(100dvh - 128px));min-height:240px;display:flex;flex-direction:column;border:1px solid #515b6c;border-radius:20px;box-shadow:0 20px 80px #0007;background:var(--panel,#222427);overflow:hidden}.agent-chat-header{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:14px 16px;border-bottom:1px solid var(--border,#454950);flex-shrink:0}.agent-chat-brand{display:flex;align-items:center;gap:10px;min-width:0}.agent-chat-header h2{font-size:16px;line-height:1.4;margin:0;font-weight:600}.agent-chat-brand>div>span{font-size:var(--fs-caption);color:var(--muted,#bec3cd)}.agent-chat-avatar{display:inline-flex;align-items:center;justify-content:center;flex:0 0 40px;width:40px;height:40px;background:#314968;color:#b5d4ff;border-radius:14px}.agent-chat-tools{display:flex;gap:3px;flex-shrink:0}.agent-chat-tools :is(a,button){display:inline-flex;align-items:center;justify-content:center;width:36px;height:36px;border:0;border-radius:9px;background:transparent;color:var(--muted,#bec3cd);cursor:pointer}.agent-chat-tools :is(a,button):hover{color:var(--text,#eef0f4);background:var(--bg,#181b20)}.agent-widget :focus-visible{outline:2px solid #b0d3ff;outline-offset:3px}.agent-chat-window :deep(.agent-panel){flex:1;min-height:0}.agent-chat-access{padding:24px;display:flex;flex-direction:column;align-items:flex-start;gap:12px;line-height:1.7}.agent-chat-access h3{font-size:16px;margin:0}.agent-chat-access p{margin:0;color:var(--muted,#bec3cd)}.agent-chat-access a{color:#b5d4ff;display:inline-flex;align-items:center;min-height:44px;text-underline-offset:3px}@media(max-width:600px){.agent-widget{right:max(12px,env(safe-area-inset-right));bottom:max(12px,env(safe-area-inset-bottom))}.agent-launcher{width:52px;height:52px}.agent-chat-window{width:min(430px,calc(100vw - 24px));height:min(620px,calc(100dvh - 100px));bottom:64px;border-radius:16px}.agent-chat-header{padding:12px}.agent-chat-header h2{font-size:15px}}@media(prefers-reduced-motion:no-preference){.agent-launcher{transition:background-color .15s ease}}
</style>
