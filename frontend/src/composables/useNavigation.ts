import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import {parseRoute,routeHash,workspacePage,type AppRoute,type AuthMode} from '../navigation'

export function useNavigation(){
  const route=ref<AppRoute>(parseRoute(window.location.hash))
  const page=ref(route.value.kind==='workspace'?route.value.page:route.value.kind==='auth'?route.value.next:'overview')
  const showAuth=computed(()=>route.value.kind!=='workspace')
  const authMode=computed(()=>route.value.kind==='auth'?route.value.mode:'login')
  const returnPage=computed(()=>route.value.kind==='auth'?route.value.next:page.value)
  function read(){route.value=parseRoute(window.location.hash);if(route.value.kind==='workspace'){page.value=route.value.page;if(window.location.hash.startsWith('#/workspace/screen'))window.history.replaceState(null,'',routeHash(route.value))}}
  function navigate(value:Exclude<AppRoute,{kind:'entry'}>,replace=false){
    const hash=routeHash(value)
    if(window.location.hash!==hash)window.history[replace?'replaceState':'pushState'](null,'',hash)
    route.value=value
    if(value.kind==='workspace')page.value=value.page
    window.scrollTo({top:0})
  }
  function openAuth(mode:AuthMode='login'){navigate({kind:'auth',mode,next:returnPage.value})}
  function enterWorkspace(replace=false){navigate({kind:'workspace',page:returnPage.value},replace)}
  function resolveEntry(signedIn:boolean){if(route.value.kind==='entry')navigate(signedIn?{kind:'workspace',page:page.value}:{kind:'auth',mode:'login',next:page.value},true)}
  watch(page,value=>{if(route.value.kind==='workspace'&&route.value.page!==value)navigate({kind:'workspace',page:workspacePage(value)})})
  onMounted(()=>{read();window.addEventListener('hashchange',read)})
  onUnmounted(()=>window.removeEventListener('hashchange',read))
  return {route,page,showAuth,authMode,openAuth,enterWorkspace,resolveEntry}
}
