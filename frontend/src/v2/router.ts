import { computed, ref } from 'vue'

export const pages = ['overview', 'alarms', 'assets', 'trends', 'control', 'records', 'evidence', 'knowledge', 'system'] as const
export type Page = typeof pages[number]

/** The original interface, kept at /legacy/ after the switch (2026-11-08) for functions not yet moved. */
export const LEGACY = '/legacy/'

/** Where each page's remaining features live in the original interface. */
export const legacyLink: Record<Page, string> = {
  overview: LEGACY + '#/workspace/overview', alarms: LEGACY + '#/workspace/events', assets: LEGACY + '#/workspace/overview',
  trends: LEGACY + '#/workspace/forecast', control: LEGACY + '#/workspace/optimize', records: LEGACY + '#/workspace/experiments', evidence: LEGACY + '#/workspace/optimize', knowledge: LEGACY + '#/workspace/optimize', system: LEGACY + '#/workspace/settings',
}

type Route = { page: Page; params: URLSearchParams }

function parse(hash: string): Route {
  const [path, query = ''] = hash.replace(/^#\/?/, '').split('?', 2)
  const page = (pages as readonly string[]).includes(path) ? path as Page : 'overview'
  return { page, params: new URLSearchParams(query) }
}

const current = ref<Route>(parse(location.hash))
window.addEventListener('hashchange', () => { current.value = parse(location.hash) })

export const route = computed(() => current.value)

export function href(page: Page, params: Record<string, string> = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value)).toString()
  return `#/${page}${query ? '?' + query : ''}`
}

export function go(page: Page, params: Record<string, string> = {}) {
  location.hash = href(page, params)
}
