import { createApp } from 'vue'
import { createI18n } from 'vue-i18n'
import App from './App.vue'
import { uiMessages } from './ui-messages'
import './workbench.css'
import './workspace-design.css'
import './enterprise-design.css'
import './theme.css'
const saved = localStorage.getItem('steamlab-language')
const locale = ['ru','en','zh'].includes(saved || '') ? saved! : 'ru'
createApp(App).use(createI18n({legacy:false,locale,fallbackLocale:'en',messages:uiMessages})).mount('#app')
