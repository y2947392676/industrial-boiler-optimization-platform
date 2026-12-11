<script setup lang="ts">
// Right-hand assistant panel opened on request (header button or "Ask the assistant" on an alarm).
// Reuses the existing AgentPanel, so tool calls, evidence and human confirmation behave as before.
import { defineAsyncComponent, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Icon from '../../components/AppIcon.vue'
import { state, canAsk } from '../state'

const AgentPanel = defineAsyncComponent(() => import('../../components/AgentPanel.vue'))
const { t, locale } = useI18n()
const heading = ref<HTMLElement>()

function close() { state.assistantOpen = false }
function onKey(event: KeyboardEvent) { if (event.key === 'Escape' && !document.querySelector('dialog[open]')) close() }
onMounted(() => { document.addEventListener('keydown', onKey); void nextTick(() => heading.value?.focus()) })
onUnmounted(() => document.removeEventListener('keydown', onKey))
</script>

<template>
  <aside class="drawer" aria-labelledby="v2-assistant-title">
    <header class="head">
      <h2 id="v2-assistant-title" ref="heading" tabindex="-1"><Icon name="robot" :size="20" />{{ t('assistant.title') }}</h2>
      <button type="button" class="btn ghost" :aria-label="t('assistant.close')" @click="close"><Icon name="close" :size="18" /></button>
    </header>
    <div v-if="state.assistantEvent" class="context">
      <span class="meta">{{ t('assistant.context') }}</span>
      <code class="num">{{ state.assistantEvent }}</code>
      <button type="button" class="btn ghost small" @click="state.assistantEvent = ''">{{ t('assistant.clear') }}</button>
    </div>
    <div class="body">
      <AgentPanel v-if="canAsk" :key="state.assistantEvent" :locale="locale" :event="state.assistantEvent || undefined" job-link="#/records" compact />
      <div v-else class="notice">
        <p>{{ t('assistant.needOperator') }}</p>
        <button v-if="!state.user" type="button" class="btn primary" @click="state.loginOpen = true">{{ t('assistant.signIn') }}</button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.drawer { grid-row: 2; grid-column: 3; position: sticky; top: var(--header-h); height: calc(100vh - var(--header-h)); display: flex; flex-direction: column;
  background: var(--surface); border-left: 1px solid var(--line); min-width: 0; z-index: 15; }
.head { display: flex; align-items: center; gap: 4px; padding: 8px 8px 8px 16px; border-bottom: 1px solid var(--line); }
.head h2 { display: flex; align-items: center; gap: 8px; font-size: var(--fs-h3); margin-right: auto; outline: none; }
.context { display: flex; align-items: center; gap: 8px; padding: 8px 16px; border-bottom: 1px solid var(--line); flex-wrap: wrap; }
.context code { font-size: var(--fs-meta); background: var(--surface-2); padding: 2px 6px; border-radius: var(--radius-sm); }
.small { min-height: 30px; padding: 2px 8px; font-size: var(--fs-meta); }
.body { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.body :deep(.agent-panel) { flex: 1; min-height: 0; border: 0; border-radius: 0; }
.notice { padding: 20px 16px; display: grid; gap: 12px; color: var(--text-2); }
@media (max-width: 1279px) {
  .drawer { position: fixed; right: 0; top: var(--header-h); bottom: 0; height: auto; width: min(var(--drawer-w), 100vw); box-shadow: var(--shadow-side); z-index: 35; }
}
</style>
