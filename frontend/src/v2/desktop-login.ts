import { request } from '../workbench'
import { openAuth, state } from './state'

/** Redeem the launcher capability before mounting the application or loading its data. */
export async function desktopLogin(): Promise<void> {
  const match = /^#\/desktop-login\?ticket=([A-Za-z0-9_-]{43})$/.exec(location.hash)
  if (!location.hash.startsWith('#/desktop-login')) return
  // Fragments never reach HTTP logs; clear the capability from browser history immediately.
  history.replaceState(null, '', location.pathname + location.search + '#/overview')
  try {
    if (!match || !['127.0.0.1', 'localhost', '[::1]'].includes(location.hostname)) throw new Error('local only')
    await request('ops/session/', undefined, { timeoutMs: 10000 })
    await request('ops/desktop-login/', { ticket: match[1] }, { timeoutMs: 10000 })
  } catch {
    state.desktopLoginFailed = true
    openAuth('login')
  }
}
