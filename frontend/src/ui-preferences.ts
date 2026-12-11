import {reactive} from 'vue'

export interface SiteSettings {
  site_name: string
  site_description: string
  refresh_interval_seconds: number
  revision: number
}
export interface UiPreferences {
  density: 'comfortable'|'compact'
  sidebarCollapsed: boolean
}
export const UI_PREFERENCES_KEY='industrial-ui-preferences-v1'
const defaults:UiPreferences={density:'comfortable',sidebarCollapsed:false}
function validated(value:unknown):Partial<UiPreferences> {
  if(!value||typeof value!=='object'||Array.isArray(value))return {}
  const source=value as Record<string,unknown>,result:Partial<UiPreferences>={}
  if(source.density==='comfortable'||source.density==='compact')result.density=source.density
  if(typeof source.sidebarCollapsed==='boolean')result.sidebarCollapsed=source.sidebarCollapsed
  return result
}
function stored():Partial<UiPreferences> {
  try {
    if(typeof window==='undefined')return {}
    return validated(JSON.parse(window.localStorage.getItem(UI_PREFERENCES_KEY)??'null'))
  } catch {return {}}
}
export const uiPreferences=reactive<UiPreferences>({...defaults,...stored()})
/** Apply only a valid, successfully persisted change; callers can report failure. */
export function updatePreferences(partial:Partial<UiPreferences>):boolean {
  const safe=validated(partial)
  if(!partial||Object.keys(partial).some(key=>!Object.hasOwn(safe,key)))return false
  const next:UiPreferences={...uiPreferences,...safe}
  try {
    if(typeof window==='undefined')return false
    window.localStorage.setItem(UI_PREFERENCES_KEY,JSON.stringify(next))
    Object.assign(uiPreferences,next)
    return true
  } catch {return false}
}
