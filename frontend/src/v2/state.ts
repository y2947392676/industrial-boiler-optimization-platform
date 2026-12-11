/** Shared app state: who is signed in, which data source is selected, and the assistant drawer. */
import { computed, reactive } from 'vue'
import { request } from '../workbench'

export type Role = 'admin' | 'operator' | 'viewer'
export type AuthMode = 'login' | 'register' | 'setup'
export type SessionUser = { id?: number; username: string; role: Role }
export type SourceInfo = { key: string; name: string; nature: string; enabled: boolean; metadata?: Record<string, unknown>; display_names?: Record<string, { en: string; ru: string }> }

const SOURCE_KEY = 'boiler-v2-source'

export const state = reactive({
  user: null as null | SessionUser,
  sessionLoaded: false,
  setupRequired: false,
  sources: [] as SourceInfo[],
  sourcesLoaded: false,   // false until the first source-list request finishes (slow temporary link)
  source: readStored(SOURCE_KEY),
  unacknowledged: 0,
  assistantOpen: false,
  assistantEvent: '' as string,
  loginOpen: false,
  desktopLoginFailed: false,
  authMode: 'login' as AuthMode,
})

function readStored(key: string) {
  try { return localStorage.getItem(key) || '' } catch { return '' }
}

export const canAsk = computed(() => !!state.user && (state.user.role === 'operator' || state.user.role === 'admin'))
export const selectedSource = computed(() => state.sources.find(source => source.key === state.source) ?? null)

/** English and Russian names of imported (Chinese) source, asset and point names, from the sources API. */
const displayNames = computed(() => Object.assign({} as Record<string, { en: string; ru: string }>, ...state.sources.map(source => source.display_names ?? {})))

/** A source, asset or point name in the interface language; names without a translation are shown as stored. */
export function dataName(name: string | null | undefined, locale: string): string {
  if (!name) return ''
  return locale === 'en' || locale === 'ru' ? displayNames.value[name]?.[locale] ?? name : name
}

export async function loadSession() {
  try {
    const session = await request<{ user: null | SessionUser; setup_required?: boolean }>('ops/session/')
    state.user = session.user
    state.setupRequired = session.setup_required === true
  } catch {
    state.user = null
  } finally {
    state.sessionLoaded = true
  }
}

export function setSources(sources: SourceInfo[], active?: SourceInfo | null) {
  state.sources = sources
  if (!sources.some(source => source.key === state.source)) state.source = active?.key ?? sources[0]?.key ?? ''
}

export function chooseSource(key: string) {
  state.source = key
  try { localStorage.setItem(SOURCE_KEY, key) } catch { /* per-browser convenience only */ }
}

/** Opens the sign-in dialog in one of its modes: sign in, register a viewer account, or create the first administrator. */
export function openAuth(mode: AuthMode = 'login') {
  state.authMode = mode
  state.loginOpen = true
}

export function openAssistant(event = '') {
  state.assistantEvent = event
  state.assistantOpen = true
}

export async function signOut() {
  try { await request('ops/logout/', {}) } finally { state.user = null }
}
