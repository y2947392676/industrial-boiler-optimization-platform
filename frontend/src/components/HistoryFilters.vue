<script setup lang="ts">
import {ref,watch} from 'vue'
import {useI18n} from 'vue-i18n'
import {phrase} from '../workbench'
import {jobLabel,type JobStatus} from '../runtime'
import type {HistoryFilter} from '../contracts'
const props=defineProps<{locale:string;filters:HistoryFilter;tasks?:boolean;busy?:boolean}>()
const emit=defineEmits<{apply:[filters:HistoryFilter]}>(),{t}=useI18n()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const draft=ref<HistoryFilter>({...props.filters})
const states:JobStatus[]=['queued','running','succeeded','failed','cancelled','interrupted','timed_out']
watch(()=>props.filters,value=>{draft.value={...value}},{deep:true})
function reset(){draft.value={};emit('apply',{})}
</script>
<template><form class="history-filters" data-history-filters @submit.prevent="emit('apply',{...draft})">
  <label>{{p('场景','Scenario','Сценарий')}}<select v-model="draft.scenario" :disabled="busy"><option :value="undefined">{{p('全部','All','Все')}}</option><option v-for="s in ['steady','surge','derating']" :key="s" :value="s">{{t(s)}}</option></select></label>
  <template v-if="tasks"><label>{{p('状态','Status','Статус')}}<select v-model="draft.status" :disabled="busy"><option :value="undefined">{{p('全部','All','Все')}}</option><option value="active">{{p('等待或运行','Queued or running','Ожидает или выполняется')}}</option><option v-for="s in states" :key="s" :value="s">{{jobLabel(s,locale)}}</option></select></label><label>{{p('计算类型','Calculation','Расчёт')}}<select v-model="draft.kind" :disabled="busy"><option :value="undefined">{{p('全部','All','Все')}}</option><option value="simulation">{{p('动态仿真','Simulation','Моделирование')}}</option><option value="optimization">{{p('优化','Optimization','Оптимизация')}}</option></select></label></template>
  <label>{{p('起始日期','From date','Начальная дата')}}<input v-model="draft.date_from" type="date" :max="draft.date_to||undefined" :disabled="busy"></label>
  <label>{{p('结束日期','To date','Конечная дата')}}<input v-model="draft.date_to" type="date" :min="draft.date_from||undefined" :disabled="busy"></label>
  <div class="filter-actions"><button class="primary-button" :disabled="busy">{{p('应用筛选','Apply filters','Применить')}}</button><button type="button" class="quiet-button" :disabled="busy" @click="reset">{{p('重置','Reset','Сбросить')}}</button></div>
  <small>{{p('日期按莫斯科时间，包含所选日期当天。','Dates use Moscow time and include both selected days.','Даты по московскому времени, оба дня включены.')}}</small>
</form></template>
<style scoped>
.history-filters{display:flex;gap:12px;flex-wrap:wrap;align-items:end;padding:16px 20px;border-block:1px solid var(--border);background:#1c1e21}.history-filters label{display:grid;gap:7px;font-size:var(--fs-meta);color:var(--muted);flex:1 1 140px;max-width:230px;min-width:0}.history-filters input,.history-filters select{width:100%;min-width:0;min-height:40px;font:inherit;color:#e3e4e7;background:#14161a;border:1px solid #494b4f;border-radius:5px;padding:8px;color-scheme:dark}.filter-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center;min-height:40px}.history-filters small{flex-basis:100%;font-size:var(--fs-meta);color:var(--muted)}@media(max-width:600px){.history-filters{padding:14px}.history-filters label{max-width:none;flex-basis:calc(50% - 12px)}.filter-actions{width:100%}}
</style>
