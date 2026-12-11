import { createApp } from 'vue'
import { createI18n } from 'vue-i18n'
import App from './App.vue'
import zh from './i18n/zh'
import en from './i18n/en'
import ru from './i18n/ru'
import { openAuth } from './state'
import { desktopLogin } from './desktop-login'
import './styles.css'

// Shares the language choice with the original interface.
let saved: string | null = null
try { saved = localStorage.getItem('steamlab-language') } catch { saved = null }
const locale = saved === 'en' || saved === 'ru' || saved === 'zh' ? saved : 'zh'
document.documentElement.lang = locale

// Since 2026-11-08 "/" opens this interface. Links and bookmarks into the original workspace
// ("/#/workspace/...") continue there, at /legacy/. The old sign-in addresses ("/#/login", "/#/register",
// "/#/setup") open the same dialog here, over the overview. Checked on load and on every address change.
function followOldLink(): boolean {
  if (/^#\/workspace\//.test(location.hash)) {
    location.replace('/legacy/' + location.search + location.hash)
    return true
  }
  const authLink = /^#\/(login|register|setup)(?:[/?]|$)/.exec(location.hash)
  if (authLink) {
    openAuth(authLink[1] as 'login' | 'register' | 'setup')
    location.replace(location.pathname + location.search + '#/overview')
  }
  return false
}

async function bootstrap() {
  await desktopLogin()
  if (followOldLink()) return
  window.addEventListener('hashchange', followOldLink)
  createApp(App)
    .use(createI18n({ legacy: false, locale, fallbackLocale: 'en', messages: { zh, en, ru } }))
    .mount('#app')
}
void bootstrap()
