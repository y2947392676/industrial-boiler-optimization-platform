<script setup lang="ts">
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
const props=defineProps<{publicReport:any,controlReport:any}>()
const {t,locale}=useI18n()
const format=(value:any)=>typeof value==='number'&&Number.isFinite(value)?new Intl.NumberFormat(locale.value==='zh'?'zh-CN':locale.value,{maximumFractionDigits:4}).format(value):'—'
const publicRows=computed(()=>Object.entries(props.publicReport?.datasets||{}).flatMap(([dataset,report]:[string,any])=>Object.entries(report.models||{}).flatMap(([model,result]:[string,any])=>Object.entries(result.test||{}).map(([target,metrics]:[string,any])=>({dataset,model,target,unit:metrics.unit,validation:result.validation?.[target]?.mae,test:metrics.mae,rmse:metrics.rmse})))))
const modelName=(key:string)=>key==='persistence'?t('persistence'):key==='ridge'?'Ridge':key==='residual_mlp'?'ANN':t('predictor_'+key)
const controlRows=computed(()=>Object.entries(props.controlReport?.test||{}).map(([model,result]:[string,any])=>({model,result,validation:props.controlReport?.validation?.[model]})))
</script>
<template>
<div class="model-evidence">
  <section><h3>{{t('baselineReport')}}</h3><p>{{t('publicReviewNote')}}</p><div class="evidence-table-scroll" tabindex="0" :aria-label="t('baselineReport')"><table class="result-table"><thead><tr><th scope="col">{{t('source')}}</th><th scope="col">{{t('metric')}}</th><th scope="col">{{t('model')}}</th><th scope="col">{{t('validation')}} MAE</th><th scope="col">{{t('holdout')}} MAE</th><th scope="col">RMSE</th></tr></thead><tbody><tr v-for="r in publicRows" :key="r.dataset+r.model+r.target"><td>{{r.dataset==='steamgen'?'SteamGen':r.dataset==='demand'?'Cogen':r.dataset}}</td><th scope="row">{{r.target}}<small>{{r.unit}}</small></th><td>{{modelName(r.model)}}</td><td>{{format(r.validation)}}</td><td>{{format(r.test)}}</td><td>{{format(r.rmse)}}</td></tr></tbody></table></div></section>
  <section><h3>{{t('controlValidation')}}</h3><p>{{t('holdout')}} · {{t('syntheticTrajectories')}} · {{t('validationSelection')}}: <b>{{controlReport?.selected_for_control?modelName(controlReport.selected_for_control):'—'}}</b></p><div class="evidence-table-scroll" tabindex="0" :aria-label="t('controlValidation')"><table class="result-table"><thead><tr><th scope="col">{{t('model')}}</th><th scope="col">{{t('oneStepSteam')}}<small>t/h · MAE</small></th><th scope="col">{{t('rolloutSteam')}}<small>t/h · MAE</small></th><th scope="col">{{t('rolloutPressure')}}<small>bar(a) · MAE</small></th></tr></thead><tbody><tr v-for="r in controlRows" :key="r.model"><th scope="row">{{modelName(r.model)}}</th><td>{{format(r.result.one_step?.supply_mae_tph)}}</td><td>{{format(r.result.rollout_8?.supply_mae_tph)}}</td><td>{{format(r.result.rollout_8?.pressure_mae_bar)}}</td></tr></tbody></table></div><p>{{t('syntheticReviewNote')}}</p><p v-if="controlReport?.training?.warnings?.length" class="amber-text">{{t('predictor_ann')}} · {{t('iterationNote')}}</p></section>
</div>
</template>
<style scoped>
.model-evidence{color:#d4d6d9;font-size:14px;line-height:1.7;min-width:0}
.model-evidence section+section{margin-top:30px;padding-top:27px;border-top:1px solid #3a3c40}
.model-evidence h3{color:#e7e8eb;font-size:19px;line-height:1.4;font-weight:600;letter-spacing:-.015em;margin:0 0 10px}
.model-evidence p{color:#b4b6b9;font-size:14px;line-height:1.8;margin:10px 0 15px;max-width:1000px}
.model-evidence b{font-weight:600;color:#dcdee2}.model-evidence .amber-text{color:#d9bd8d}
.evidence-table-scroll{max-width:100%;overflow:auto;border:1px solid #414346;border-radius:9px;scrollbar-width:thin;scrollbar-color:#595b5f transparent}
.evidence-table-scroll:focus-visible{outline:2px solid #7296cd;outline-offset:3px}
.result-table{width:100%;min-width:640px;border-collapse:collapse;font-size:var(--fs-meta);text-align:left;background:#1a1c20}
.result-table th,.result-table td{padding:12px 14px;border-bottom:1px solid #37393c;font-variant-numeric:tabular-nums;vertical-align:middle;line-height:1.6;overflow-wrap:anywhere}
.result-table thead th{color:#afb1b4;background:#242629;font-size:var(--fs-meta);font-weight:600}
.result-table tbody th{font-size:var(--fs-meta);font-weight:500;color:#cfd1d5}
.result-table tbody tr:last-child>*{border-bottom:0}.result-table tbody tr:hover{background:#27292c}
.result-table td:nth-last-child(-n+3){font-variant-numeric:tabular-nums;color:#dcdee2;white-space:nowrap}
.result-table small{display:block;color:#8c9eba;font-size:var(--fs-meta);margin-top:3px;line-height:1.5;font-weight:400}
@media(max-width:640px){.model-evidence h3{font-size:18px}.model-evidence p{font-size:13px}.model-evidence section+section{margin-top:25px;padding-top:22px}.result-table th,.result-table td{padding:10px 12px}.result-table{min-width:610px}}
</style>
