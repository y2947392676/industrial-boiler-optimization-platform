<script setup lang="ts">
import { computed } from 'vue'
import Icon from './AppIcon.vue'
import type { Locale } from '../locales'

const props = defineProps<{
  loads: number[], ids?: string[], outputs?: (number | null)[], availability?: (number | null)[],
  pressure: number, steam: number, delivered?: number | null, pressureUnit?: string,
  demand: number, running: boolean, selected: number, locale: Locale,
}>()
const emit = defineEmits<{ select: [index: number], method: [topic: string] }>()
const copies = {
  zh: { title: '蒸汽生产与交付', source: '锅炉机组', header: '蒸汽母管', user: '用汽端', load: '负荷指令', produced: '产汽', delivered: '实际交付', requested: '请求', missing: '未提供', derated: '降额', fuel: '燃料与给水 → 锅炉', select: '选择设备', theory: '母管原理', note: '连接线表示模型中的流动关系；动画不表示测量流速。' },
  en: { title: 'Steam production & delivery', source: 'Boiler bank', header: 'Steam header', user: 'Steam users', load: 'Firing demand', produced: 'Produced', delivered: 'Delivered', requested: 'Requested', missing: 'Not recorded', derated: 'Derated', fuel: 'Fuel & feedwater → boilers', select: 'Select asset', theory: 'Header model', note: 'Connections show modelled flow paths; animation does not represent measured velocity.' },
  ru: { title: 'Выработка и отпуск пара', source: 'Группа котлов', header: 'Коллектор пара', user: 'Потребители', load: 'Задание', produced: 'Выработка', delivered: 'Отпуск', requested: 'Запрос', missing: 'Не записано', derated: 'Снижение', fuel: 'Топливо и вода → котлы', select: 'Выбрать котёл', theory: 'Модель коллектора', note: 'Линии показывают потоки модели; анимация не отображает измеренную скорость.' },
}
const c = computed(() => copies[props.locale] ?? copies.en)
const fmt = (value: unknown, digits = 0) => typeof value === 'number' && Number.isFinite(value)
  ? new Intl.NumberFormat({ ru: 'ru-RU', en: 'en-GB', zh: 'zh-CN' }[props.locale], { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(value) : '—'
const boilers = computed(() => props.loads.map((raw, index) => ({
  index, load: Number.isFinite(raw) ? raw : null,
  // Stored heat can produce steam even at zero firing demand. Animate only
  // recorded production, never a commanded firing rate or a missing value.
  active: typeof props.outputs?.[index] === 'number' && Number.isFinite(props.outputs[index]) && props.outputs[index]! > 0,
  label: props.ids?.[index] || `B${index + 1}`,
  output: props.outputs?.[index], available: props.availability?.[index],
})))
const deliveryActive = computed(() => typeof props.delivered === 'number' && Number.isFinite(props.delivered) && props.delivered > 0)
const shortfall = computed(() => typeof props.delivered === 'number' && Number.isFinite(props.delivered) && Number.isFinite(props.demand) ? Math.max(0, props.demand - props.delivered) : null)
</script>

<template>
  <div class="boiler-scene" :class="{ 'is-running': running }" :aria-label="c.title">
    <div class="scene-canvas">
      <div class="process-network">
        <div class="source-stack">
          <span class="network-kicker">{{ c.source }}</span>
          <button v-for="boiler in boilers" :key="boiler.label" class="boiler-control" :class="{ 'is-selected': selected === boiler.index }" :aria-pressed="selected === boiler.index" :aria-label="`${c.select} ${boiler.label}, ${c.load} ${fmt(boiler.load === null ? null : boiler.load * 100)}%`" @click="emit('select', boiler.index)">
            <span class="boiler-symbol"><Icon name="flame" :size="20" /></span>
            <span class="boiler-identification"><b class="boiler-id">{{ boiler.label }}</b><span>{{ c.load }} <strong>{{ fmt(boiler.load === null ? null : boiler.load * 100) }}%</strong></span></span>
            <span class="boiler-output"><b>{{ fmt(boiler.output, 1) }}</b><small>t/h</small></span>
            <span v-if="boiler.available != null && boiler.available < .999" class="derating-tag">{{ c.derated }}</span>
            <span class="load-track"><i :style="{ width: `${boiler.load === null ? 0 : Math.max(0, Math.min(100, boiler.load * 100))}%` }" /></span>
          </button>
        </div>
        <div class="header-join" aria-hidden="true"><svg viewBox="0 0 64 240" preserveAspectRatio="none"><path class="pipe" d="M0 49H27V200H0 M0 125H64 M27 49V200"/><path v-for="(path,index) in ['M0 49H27V125','M0 125H27','M0 200H27V125']" :key="index" class="flow boiler-flow" :class="{ 'has-flow': boilers[index]?.active }" :data-boiler="boilers[index]?.label" :d="path"/><path class="flow header-flow" :class="{ 'has-flow': Number.isFinite(steam) && steam > 0 }" d="M27 125H64"/><path class="arrow-tip" d="M56 120L62 125L56 130"/></svg></div>
        <button class="header-node" :aria-label="c.theory" @click="emit('method', 'plant')">
          <span class="network-kicker">{{ c.header }} <Icon name="info" :size="13" /></span>
          <span class="node-symbol"><svg viewBox="0 0 70 32" aria-hidden="true"><path d="M4 12H14M56 12H66M14 6H56V26H14Z M22 6V26M48 6V26M35 6V1"/></svg></span>
          <strong class="pressure-value">{{ fmt(pressure, pressureUnit?.startsWith('bar') ? 2 : 0) }}</strong><span class="node-unit">{{ pressureUnit || 'kPa' }}</span>
          <span class="node-secondary">{{ c.produced }} <b>{{ fmt(steam, 1) }} <small>t/h</small></b></span>
        </button>
        <div class="delivery-link" aria-hidden="true"><svg viewBox="0 0 44 30"><path class="pipe" d="M0 15H42"/><path class="flow" :class="{ 'has-flow': deliveryActive }" d="M0 15H42"/><path class="arrow-tip" d="M35 10L42 15L35 20"/></svg></div>
        <div class="demand-node" :class="{ 'has-shortfall': shortfall !== null && shortfall > .0001 }">
          <span class="network-kicker">{{ c.user }}</span>
          <span class="delivery-label">{{ c.delivered }}</span>
          <strong class="delivery-value">{{ fmt(delivered, 1) }} <small>t/h</small></strong>
          <span class="node-secondary">{{ c.requested }} <b>{{ fmt(demand, 1) }} <small>t/h</small></b></span>
        </div>
      </div>
      <div class="network-footnote"><span><i />{{ c.fuel }}</span><span>{{ c.note }}</span></div>
    </div>
  </div>
</template>

<style scoped>
.boiler-scene{container-type:inline-size;width:100%;min-width:0;color:#eeeff2;isolation:isolate}.scene-canvas{width:100%;padding:16px 18px 12px}.process-network{display:grid;grid-template-columns:minmax(175px,1.35fr) minmax(34px,.28fr) minmax(155px,1fr) minmax(26px,.2fr) minmax(156px,1fr);align-items:center;min-height:257px}.network-kicker{color:#babcbf;font-size:var(--fs-meta);line-height:1.4;font-weight:500;letter-spacing:.03em}.source-stack{display:flex;flex-direction:column;gap:9px}.source-stack>.network-kicker{margin-bottom:2px}.boiler-control{position:relative;width:100%;min-height:66px;display:grid;grid-template-columns:31px minmax(0,1fr) auto;align-items:center;gap:8px;padding:12px 11px 14px;border:1px solid #30425e;border-radius:8px;background:#232528;text-align:left;color:#dfe1e4;cursor:pointer;overflow:hidden;transition:background .15s,border-color .15s}.boiler-control:hover{border-color:#5675a4;background:#192c48}.boiler-control.is-selected{background:#182c4a;border-color:#4a72ae;box-shadow:inset 3px 0 #6594da}.boiler-control:focus-visible,.header-node:focus-visible{outline:2px solid #8bb0e7;outline-offset:3px}.boiler-symbol{display:grid;place-items:center;color:#94acd0}.boiler-identification{display:flex;flex-direction:column;gap:6px;min-width:0}.boiler-id{font-size:16px;letter-spacing:.02em;font-weight:600}.boiler-identification>span{font-size:var(--fs-meta);color:#b3b5b9;line-height:1.3}.boiler-identification strong{font-weight:500;color:#dddfe2}.boiler-output{display:flex;flex-direction:column;text-align:right;gap:4px;font-variant-numeric:tabular-nums}.boiler-output b{font-size:21px;font-weight:600}.boiler-output small{font-size:var(--fs-meta);color:#b0b2b6}.load-track{position:absolute;bottom:0;left:0;right:0;height:3px;background:#393b3f}.load-track i{display:block;height:100%;background:#5c7aa7}.is-selected .load-track i{background:#6088c5}.derating-tag{position:absolute;right:8px;top:3px;font-size:var(--fs-meta);color:#f1c383}.header-join{height:240px;margin-top:26px}.header-join svg{display:block;width:100%;height:100%;overflow:visible}.pipe{fill:none;stroke:#354f77;stroke-width:3;stroke-linejoin:round}.flow{fill:none;stroke:#7099d6;stroke-width:1.5;stroke-dasharray:4 9;animation:flow 1.7s linear infinite;animation-play-state:paused}.arrow-tip{fill:none;stroke:#789dd4;stroke-width:1.5}.is-running .flow.has-flow{animation-play-state:running}.header-node,.demand-node{display:flex;flex-direction:column;min-width:0;min-height:216px;padding:16px 13px;border:1px solid #344968;border-radius:9px;background:#25272b;text-align:left;color:#eaecef}.header-node{cursor:pointer}.header-node:hover{border-color:#637fa9}.header-node>.network-kicker{display:flex;align-items:center;justify-content:space-between;gap:6px}.node-symbol{display:block;height:43px;margin-top:7px}.node-symbol svg{height:36px;width:74px;max-width:100%;stroke:#8ba5cb;stroke-width:1.5;fill:none}.pressure-value{font-size:32px;letter-spacing:-.7px;font-weight:600;line-height:1.1;font-variant-numeric:tabular-nums}.node-unit{font-size:var(--fs-meta);color:#b9bbbf;margin-top:5px}.node-secondary{display:flex;align-items:center;justify-content:space-between;gap:6px;border-top:1px solid #334766;margin-top:auto;padding-top:12px;font-size:var(--fs-meta);color:#bbbdc1;flex-wrap:wrap}.node-secondary b{font-weight:500;color:#e3e5e8;font-variant-numeric:tabular-nums}.node-secondary small{font-size:var(--fs-meta);font-weight:400;color:#b8babd}.delivery-link svg{display:block;width:100%;height:30px;overflow:visible}.demand-node{background:#232529;border-color:#47494c;min-height:194px}.delivery-label{font-size:var(--fs-meta);color:#bcbec1;margin-top:26px}.delivery-value{font-size:30px;line-height:1.35;font-weight:600;letter-spacing:-.5px;white-space:nowrap;font-variant-numeric:tabular-nums}.delivery-value small{font-size:var(--fs-meta);color:#b8babe;font-weight:400;letter-spacing:0}.demand-node.has-shortfall{border-color:#806346}.has-shortfall .delivery-value{color:#f3ca90}.network-footnote{display:flex;align-items:flex-start;justify-content:space-between;gap:14px;margin-top:13px;color:#9c9ea2;font-size:var(--fs-meta);line-height:1.5}.network-footnote>span:first-child{color:#bcbdc0;white-space:nowrap}.network-footnote>span:last-child{max-width:62%;text-align:right}.network-footnote i{display:inline-block;width:15px;border-top:2px solid #c89859;margin-right:6px;vertical-align:middle}@keyframes flow{to{stroke-dashoffset:-26}}
@container(max-width:650px){.scene-canvas{padding:14px 12px}.process-network{grid-template-columns:minmax(0,1fr) 34px minmax(0,1fr);row-gap:18px;min-height:0}.source-stack{grid-column:1/-1;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}.source-stack>.network-kicker{grid-column:1/-1}.boiler-control{grid-template-columns:1fr;padding:10px 8px 13px;gap:7px;min-height:108px}.boiler-symbol{display:none}.boiler-identification>span{font-size:var(--fs-meta)}.boiler-output{flex-direction:row;align-items:baseline;justify-content:flex-start}.boiler-output b{font-size:22px}.boiler-output small{font-size:var(--fs-meta)}.header-join{grid-column:1/-1;position:relative;height:22px;margin:-18px 14% -18px}.header-join svg{display:none}.header-join:before{content:'';position:absolute;left:0;right:0;top:0;height:10px;border-left:2px solid #354f77;border-bottom:2px solid #354f77;border-right:2px solid #354f77;background:linear-gradient(90deg,transparent calc(50% - 1px),#354f77 calc(50% - 1px),#354f77 calc(50% + 1px),transparent calc(50% + 1px))}.header-join:after{content:'';position:absolute;left:15%;top:10px;height:28px;border-left:2px solid #354f77}.header-node{grid-column:1;min-height:176px}.demand-node{grid-column:3;min-height:176px}.delivery-link{grid-column:2;grid-row:3}.node-symbol{height:30px}.node-symbol svg{height:26px}.pressure-value{font-size:28px}.delivery-value{font-size:28px}.network-footnote{flex-direction:column;gap:5px}.network-footnote>span:last-child{max-width:none;text-align:left}.header-node,.demand-node{padding:12px}.delivery-label{margin-top:22px}.node-secondary{font-size:var(--fs-meta)}}
@media(prefers-reduced-motion:reduce){.flow{animation:none}.boiler-control{transition:none}}
</style>
