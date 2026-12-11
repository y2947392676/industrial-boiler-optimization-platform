<script setup lang="ts">
// Where to look first for one rule alarm: parts whose points moved with it, from /api/alerts/episodes/<id>/root-cause/.
// A statistical lead with reviewed look-and-compare wording; the panel says so once.
import { onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Explain from './Explain.vue'
import { dataName } from '../state'
import { request } from '../../workbench'
import { value as fmt } from '../format'

type Row = { point_key: string; point_name: string; unit: string; part: string | null; is_alarm_point: boolean; shift_sd: number | null; direction?: string; missing_share: number }
type Part = { part: string | null; score: number; points: string[]; point_names: string[]; approx: boolean; check: string }
type Result = { status: string; points: Row[]; parts: Part[]; other_active_alarms: { point_key: string; point_name: string }[]; window_samples: { alarm: number; reference: number } }

const props = defineProps<{ episodeId: number }>()
const { t, te, locale } = useI18n()
const result = ref<Result | null>(null), failed = ref(false)
const partName = (part: string | null) => (part && te('plant.parts.' + part) ? t('plant.parts.' + part) : t('rca.unbound'))

async function load() {
  result.value = null; failed.value = false
  try { result.value = await request<Result>(`alerts/episodes/${props.episodeId}/root-cause/?lang=${locale.value}`) } catch { failed.value = true }
}
watch(() => [props.episodeId, locale.value], load)
onMounted(load)
</script>

<template>
  <section class="rca" aria-labelledby="rca-title">
    <h3 id="rca-title">{{ t('rca.title') }}</h3>
    <p v-if="failed" class="meta">{{ t('rca.failed') }}</p>
    <p v-else-if="!result" class="meta">{{ t('common.loading') }}</p>
    <p v-else-if="result.status !== 'ready'" class="meta">{{ t('rca.noPosition') }}</p>
    <template v-else>
      <ol class="parts">
        <li v-for="p in result.parts.slice(0, 3)" :key="p.part ?? 'unbound'">
          <strong>{{ partName(p.part) }}</strong><span class="meta"> · {{ t('rca.score', { v: fmt(p.score, locale, 1) }) }}</span>
          <div class="meta">{{ p.point_names.join(locale === 'zh' ? '、' : ', ') }}</div>
          <div>{{ p.check }}</div>
        </li>
      </ol>
      <div class="table-wrap">
        <table>
          <thead><tr><th scope="col">{{ t('rca.point') }}</th><th scope="col">{{ t('rca.shift') }}</th><th scope="col">{{ t('rca.missing') }}</th></tr></thead>
          <tbody>
            <tr v-for="row in result.points.slice(0, 6)" :key="row.point_key">
              <th scope="row">{{ dataName(row.point_name, locale) }}<span v-if="row.is_alarm_point" class="tag">{{ t('rca.alarmPoint') }}</span></th>
              <td class="num">{{ row.shift_sd === null ? '—' : (row.shift_sd > 0 ? '+' : '') + fmt(row.shift_sd, locale, 1) }}</td>
              <td class="num">{{ fmt(row.missing_share * 100, locale, 0) }}%</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="result.other_active_alarms.length" class="meta">{{ t('rca.others', { list: result.other_active_alarms.map(a => dataName(a.point_name, locale)).join(', ') }) }}</p>
      <Explain><p>{{ t('rca.note', { a: result.window_samples.alarm, r: result.window_samples.reference }) }}</p></Explain>
    </template>
  </section>
</template>

<style scoped>
.rca { display: grid; gap: 8px; }
h3 { font-size: var(--fs-body); }
.parts { margin: 0; padding-left: 20px; display: grid; gap: 8px; }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; }
th, td { text-align: left; padding: 6px 8px; border-bottom: 1px solid var(--line); font-size: var(--fs-meta); }
thead th { font-weight: 500; color: var(--text-2); }
tbody th { font-weight: 500; }
.tag { margin-left: 6px; font-size: var(--fs-caption); border: 1px solid var(--line-strong); border-radius: var(--radius-sm); padding: 0 4px; }
.note { border-left: 3px solid var(--line-strong); padding-left: 8px; }
</style>
