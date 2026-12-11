<script setup lang="ts">
import { computed, onBeforeUnmount, onErrorCaptured, onMounted, ref } from 'vue'
import PlantScene3D from './PlantScene3D.vue'
import type { Operations } from '../operations'
import type { FactoryInventory } from '../factory-fleet'
import type { PlantLocale } from './plant-copy'
import { phrase } from '../workbench'

const props = defineProps<{
  operations: Operations, inventory?: FactoryInventory, locale: PlantLocale,
  selectedIndex: number, playing: boolean,
}>()
const emit = defineEmits<{ select: [index: number], inspect: [index: number], fallback: [] }>()
const p = (zh: string, en: string, ru: string) => phrase(props.locale, zh, en, ru)
// Keep this component and its scoped CSS in the main entry. A failed lazy CSS
// preload used to remove the whole scene before its own error UI could mount.
const phase = ref<'model' | 'ready' | 'failed'>('model')
const failure = ref(''), failureKind = ref<'network' | 'graphics' | 'runtime'>('network')
const reloadRequired = ref(false), instance = ref(0)
let disposed = false, timer: ReturnType<typeof setTimeout> | undefined

const message = computed(() => failureKind.value === 'graphics'
  ? p('浏览器未能启动 3D 显示。请用最新版 Edge 或 Chrome 打开；若仍失败，请检查浏览器的图形加速设置。',
    'The browser could not start the 3D view. Open this link in an up-to-date Edge or Chrome; if it still fails, check graphics acceleration.',
    'Браузер не смог запустить 3D. Откройте ссылку в обновлённом Edge или Chrome; если ошибка повторится, проверьте графическое ускорение.')
  : failureKind.value === 'network'
    ? p('3D 资源未能完整加载。请检查网络和临时网址是否仍有效，然后重试。',
      'The 3D resources did not finish loading. Check your connection and that the temporary link is still active, then retry.',
      'Ресурсы 3D не загрузились полностью. Проверьте сеть и срок действия временной ссылки, затем повторите попытку.')
    : p('3D 视图未能初始化。可以重试，或先打开 2D 工艺图。',
      'The 3D view could not initialize. Retry, or open the 2D process view.',
      'Не удалось запустить 3D. Повторите попытку или откройте схему 2D.'))

function clearTimer() { clearTimeout(timer); timer = undefined }
function fail(error: unknown) {
  if (disposed || phase.value === 'failed') return
  const reason = error instanceof Error ? error.message : String(error)
  reloadRequired.value = /dynamically imported module|importing a module|module script|loading chunk|preload/i.test(reason)
  failureKind.value = /webgl|context lost/i.test(reason) ? 'graphics'
    : /fetch|network|request|load|import|timed? ?out/i.test(reason) ? 'network' : 'runtime'
  failure.value = reason.slice(0, 500)
  phase.value = 'failed'
  clearTimer()
}
function watchLoad() {
  clearTimer()
  // A stalled chunk or fetch must not leave an empty view indefinitely.
  timer = setTimeout(() => fail(new Error('3D loading timed out (60 s)')), 60_000)
}
function ready() {
  if (disposed || phase.value === 'failed') return
  phase.value = 'ready'
  clearTimer()
}
function retry() {
  // Browsers retain failed module imports. A new document can fetch them again.
  if (reloadRequired.value) { window.location.reload(); return }
  failure.value = ''
  instance.value += 1
  phase.value = 'model'
  watchLoad()
}
onErrorCaptured(error => { fail(error); return false })
onMounted(() => { if (phase.value === 'model') watchLoad() })
onBeforeUnmount(() => { disposed = true; clearTimer() })
</script>

<template>
  <div class="plant-loader" data-plant-loader :data-state="phase">
    <div v-if="phase === 'failed'" class="plant-loader-status plant-loader-failed" data-plant-load-error role="alert">
      <h2>{{ p('3D 视图暂时不可用', '3D view is currently unavailable', '3D временно недоступен') }}</h2>
      <p>{{ message }}</p>
      <div class="plant-loader-actions">
        <button type="button" data-plant-retry @click="retry">{{ reloadRequired ? p('刷新页面重试 3D', 'Reload page to retry 3D', 'Обновить страницу для 3D') : p('重试 3D', 'Retry 3D', 'Повторить 3D') }}</button>
        <button type="button" data-plant-loader-fallback @click="emit('fallback')">{{ p('打开 2D 工艺图', 'Open 2D process view', 'Открыть схему 2D') }}</button>
      </div>
      <details><summary>{{ p('错误详情', 'Error details', 'Подробности ошибки') }}</summary><code>{{ failure }}</code></details>
    </div>
    <PlantScene3D v-else :key="instance" :operations="operations" :inventory="inventory" :locale="locale"
      :playing="playing" :selected-index="selectedIndex" @select="emit('select', $event)" @inspect="emit('inspect', $event)"
      @fallback="emit('fallback')" @ready="ready" @error="fail" />
  </div>
</template>

<style scoped>
.plant-loader{min-width:0}
.plant-loader-status{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:16px;min-height:400px;padding:28px;border:1px solid var(--border,#3d3f42);border-radius:10px;background:var(--panel,#1c1e21);color:var(--text-primary,#eceef0);text-align:center}
.plant-loader-status h2{margin:0;font-size:18px;line-height:1.5}
.plant-loader-status p{max-width:640px;margin:0;font-size:14px;line-height:1.7;color:var(--text-secondary,#c2c6cb)}
.plant-loader-actions{display:flex;justify-content:center;gap:12px;flex-wrap:wrap}
.plant-loader-actions button{min-height:44px;padding:10px 16px;border:1px solid #526a8f;border-radius:6px;background:#273750;color:#e1ebfa;font:inherit;cursor:pointer}
.plant-loader-actions button:focus-visible,.plant-loader-status summary:focus-visible{outline:2px solid #9ab4da;outline-offset:3px}
.plant-loader-status details{max-width:100%;text-align:left;font-size:13px;line-height:1.7;color:var(--text-secondary,#c2c6cb)}
.plant-loader-status summary{min-height:44px;padding:10px 0;cursor:pointer}
.plant-loader-status code{display:block;max-width:640px;overflow-wrap:anywhere;white-space:pre-wrap}
</style>
