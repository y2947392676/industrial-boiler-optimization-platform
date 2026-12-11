<script setup lang="ts">
// 同一个燃料模型、同一个产汽目标下，多种负荷分配算法的并排比较。
// 数据来自 GET /api/optimize/reference/（只读、即时计算、不保存），
// 若已有计算任务结果中带 algorithm_comparison，则优先展示该结果。
import {computed,onUnmounted,ref,watch} from 'vue'
import {phrase,number,request} from '../workbench'
const props=defineProps<{demand:number,locale:string,comparison?:any}>()
const emit=defineEmits<{method:[topic:string]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const n=(v:any,d=2)=>number(v,props.locale,d)
const fetched=ref<any>(null),loading=ref(false),error=ref('')
let controller:AbortController|undefined,timer:ReturnType<typeof setTimeout>|undefined
const data=computed(()=>props.comparison??fetched.value)
async function load(){
  controller?.abort();controller=new AbortController();loading.value=true;error.value=''
  try{
    const result=await request(`optimize/reference/?demand=${encodeURIComponent(String(props.demand))}`,undefined,{signal:controller.signal,timeoutMs:20000})
    fetched.value=result?.algorithm_comparison??null
  }catch(e){if(!controller.signal.aborted)error.value=String(e)}
  finally{loading.value=false}
}
watch(()=>[props.demand,props.comparison],()=>{
  if(props.comparison)return
  const value=Number(props.demand)
  if(!Number.isFinite(value)||value<1||value>110)return
  clearTimeout(timer);timer=setTimeout(load,350)
},{immediate:true})
onUnmounted(()=>{clearTimeout(timer);controller?.abort()})
const names:Record<string,[string,string,string]>={
  proportional:['等负荷分配','Equal-load split','Равная загрузка'],
  slsqp:['SLSQP 序列二次规划（单起点）','SLSQP (single start)','SLSQP (одна начальная точка)'],
  slsqp_multistart:['SLSQP 多起点','SLSQP multistart','SLSQP, множество стартов'],
  dynamic_programming:['动态规划（网格）','Dynamic programming (grid)','Динамическое программирование (сетка)'],
  dp_slsqp:['动态规划 + SLSQP 精修','DP + SLSQP refinement','ДП + уточнение SLSQP'],
  differential_evolution:['差分进化','Differential evolution','Дифференциальная эволюция'],
}
const families:Record<string,[string,string,string]>={baseline:['基线','Baseline','База'],local:['局部','Local','Локальный'],global:['全局','Global','Глобальный']}
const name=(key:string)=>{const v=names[key];return v?p(v[0],v[1],v[2]):key}
const family=(key:string)=>{const v=families[key];return v?p(v[0],v[1],v[2]):key}
const methods=computed<any[]>(()=>data.value?.methods??[])
const byKey=computed<Record<string,any>>(()=>Object.fromEntries(methods.value.map(m=>[m.key,m])))
const baseline=computed(()=>byKey.value.proportional)
const best=computed(()=>methods.value.find(m=>m.key===data.value?.best_key))
const single=computed(()=>byKey.value.slsqp)
const multi=computed(()=>byKey.value.slsqp_multistart)
function detail(m:any){
  if(m.key==='proportional')return p('三台锅炉同一负荷率，不做优化','Same load fraction on all boilers; no optimisation','Одинаковая доля нагрузки, без оптимизации')
  if(m.key==='slsqp')return p('从等负荷点出发的梯度法，只保证局部最优','Gradient method from the equal-load point; local optimum only','Градиентный метод от равной загрузки; только локальный оптимум')
  if(m.key==='slsqp_multistart')return p(`${m.starts} 个随机起点：${m.stuck_starts} 个停在较差的局部最优，共找到 ${m.distinct_optima} 个不同解`,`${m.starts} random starts: ${m.stuck_starts} stopped at a worse local optimum; ${m.distinct_optima} distinct solutions`,`${m.starts} случайных стартов: ${m.stuck_starts} остановились в худшем локальном оптимуме; решений: ${m.distinct_optima}`)
  if(m.key==='dynamic_programming')return p(`在 ${n(m.grid_tph,2)} t/h 产汽网格上穷举组合，网格内全局最优`,`Exhaustive search on a ${n(m.grid_tph,2)} t/h steam grid; globally optimal on that grid`,`Перебор на сетке ${n(m.grid_tph,2)} т/ч; глобальный оптимум на сетке`)
  if(m.key==='dp_slsqp')return p('系统采用：先全局定位，再连续精修','Used by the system: global search, then continuous refinement','Используется системой: глобальный поиск и уточнение')
  if(m.key==='differential_evolution')return p(`随机种群搜索，${m.generations} 代 · ${m.evaluations} 次评估，用作独立核对`,`Population search, ${m.generations} generations · ${m.evaluations} evaluations; independent check`,`Популяционный поиск: ${m.generations} поколений · ${m.evaluations} вычислений; независимая проверка`)
  return ''
}
const verdict=computed(()=>{
  if(!best.value||!baseline.value)return ''
  const save=baseline.value.fuel-best.value.fuel,pct=save/baseline.value.fuel*100
  const agree=methods.value.filter(m=>m.family==='global').every(m=>m.reached_best)
  const head=agree?p('动态规划与差分进化两种全局算法得到同一最优解','Both global algorithms (DP and differential evolution) reach the same optimum','Оба глобальных алгоритма (ДП и дифференциальная эволюция) дают один оптимум'):p('全局算法结果不完全一致，请查看下表','Global algorithms disagree; see the table','Глобальные алгоритмы расходятся; см. таблицу')
  const fuel=p(`最低燃料 ${n(best.value.fuel,1)} kg/h，比等负荷分配少 ${n(save,1)} kg/h（${n(pct,2)}%）`,`lowest fuel ${n(best.value.fuel,1)} kg/h, ${n(save,1)} kg/h (${n(pct,2)}%) below the equal-load split`,`минимальный расход ${n(best.value.fuel,1)} кг/ч, на ${n(save,1)} кг/ч (${n(pct,2)}%) меньше равной загрузки`)
  // Be explicit when the benefit is small: it reflects the assumed, similar efficiency curves (2026-10-14).
  const small=pct<1?p('收益小是因为三台锅炉的假设效率曲线很接近；实际节省取决于用现场数据标定的各炉效率差异。','The saving is small because the three assumed efficiency curves are close; real savings depend on efficiency differences calibrated from plant data.','Экономия мала, так как принятые кривые КПД близки; реальная экономия зависит от откалиброванных по данным различий КПД.'):''
  return p(`${head}：${fuel}。${small}`,`${head}: ${fuel}. ${small}`,`${head}: ${fuel}. ${small}`)
})
const localNote=computed(()=>{
  if(!multi.value)return ''
  if(multi.value.stuck_starts>0)return p(`燃料曲线在低负荷段非凸：单纯的梯度法从不同起点出发会停在不同解（本目标下 ${multi.value.starts} 次中有 ${multi.value.stuck_starts} 次没找到最优），所以系统用动态规划先做全局定位。`,`The fuel curve is non-convex at low load: from different starts a gradient method stops at different solutions (${multi.value.stuck_starts} of ${multi.value.starts} here), so the system locates the optimum with DP first.`,`Кривая топлива невыпукла при малой нагрузке: градиентный метод из разных стартов даёт разные решения (${multi.value.stuck_starts} из ${multi.value.starts}), поэтому система сначала применяет ДП.`)
  return p(`本目标下 ${multi.value.starts} 个随机起点都收敛到同一解；但在其他目标（如 20–30 t/h、50 t/h）会出现局部最优，因此系统统一用动态规划先做全局定位。`,`All ${multi.value.starts} random starts converge here; other targets (e.g. 20–30 t/h, 50 t/h) do show local optima, so the system always locates the optimum with DP first.`,`Здесь все ${multi.value.starts} стартов сходятся; при других целях (20–30, 50 т/ч) есть локальные оптимумы, поэтому система всегда начинает с ДП.`)
})
const kkt=computed(()=>data.value?.optimality)
const bound=(b:string)=>b==='lower'?p('在下限','at lower bound','на нижней границе'):b==='upper'?p('在上限','at upper bound','на верхней границе'):p('未到边界','interior','внутри диапазона')
</script>

<template>
  <section class="panel algo-panel" data-dispatch-algorithms :aria-busy="loading">
    <div class="panel-head">
      <div>
        <h2>{{p('最低燃料分配','Minimum-fuel allocation','Распределение с минимумом топлива')}}</h2>
        <p>{{p('按目标产汽即时求解最低燃料的三炉负荷分配，并用等微增率检验最优性。不保存、不进任务队列。','Instantly solves the minimum-fuel load split for the target and checks optimality by equal incremental cost. Not saved or queued.','Мгновенный расчёт распределения с минимумом топлива и проверка оптимальности по равенству приростов. Без сохранения.')}}</p>
      </div>
      <button class="quiet-button" type="button" @click="emit('method','optimization')">{{p('模型与算法说明','Model & algorithms','Модель и алгоритмы')}}</button>
    </div>
    <p v-if="loading&&!data" class="algo-status" role="status">{{p('正在计算…','Calculating…','Расчёт…')}}</p>
    <p v-else-if="error&&!data" class="algo-status" role="alert">{{p('对比计算失败，请稍后重试。','The comparison could not be calculated. Please retry.','Не удалось выполнить сравнение. Повторите позже.')}}</p>
    <template v-if="data">
      <div class="algo-verdict">
        <p class="algo-verdict-main">{{verdict}}</p>
        <p class="algo-verdict-sub">{{p('产汽目标','Steam target','Цель по пару')}} {{n(data.target,2)}} t/h<template v-if="single&&single.gap_to_best>0.05"> · {{p(`单起点 SLSQP 停在局部最优，多耗 ${n(single.gap_to_best,1)} kg/h`,`single-start SLSQP stopped at a local optimum, +${n(single.gap_to_best,1)} kg/h`,`SLSQP с одной точки — локальный оптимум, +${n(single.gap_to_best,1)} кг/ч`)}}</template></p>
      </div>
      <details class="algo-details" data-algorithm-details>
        <summary>{{p(`算法核对：${methods.length} 种算法的结果对照`,`Algorithm cross-check: ${methods.length} methods compared`,`Сверка алгоритмов: ${methods.length} методов`)}}</summary>
      <div class="table-scroll">
        <table class="result-table algo-table">
          <thead><tr>
            <th>{{p('算法','Algorithm','Алгоритм')}}</th><th>{{p('类型','Type','Тип')}}</th>
            <th>{{p('燃料','Fuel','Топливо')}} kg/h</th><th>{{p('与最优差','Gap to best','Отклонение')}}</th>
            <th>{{p('较等负荷节省','Saving vs equal load','Экономия')}}</th><th>{{p('负荷 B1 / B2 / B3','Load B1 / B2 / B3','Нагрузка B1 / B2 / B3')}}</th>
            <th>{{p('耗时','Time','Время')}}</th><th>{{p('说明','Notes','Примечание')}}</th>
          </tr></thead>
          <tbody>
            <tr v-for="m in methods" :key="m.key" :data-algorithm="m.key" :class="{'algo-adopted':m.key==='dp_slsqp'}">
              <td><b>{{name(m.key)}}</b></td>
              <td><span :class="['algo-family',m.family]">{{family(m.family)}}</span></td>
              <td class="num">{{n(m.fuel,1)}}</td>
              <td class="num"><span :class="m.reached_best?'algo-ok':'algo-gap'">{{m.reached_best?p('最优','optimal','оптимум'):'+'+n(m.gap_to_best,1)}}</span></td>
              <td class="num">{{m.key==='proportional'?'—':`${n(m.saving_vs_proportional,1)} (${n(m.saving_vs_proportional_pct,2)}%)`}}</td>
              <td class="num">{{m.loads.map((x:number)=>n(x*100,0)+'%').join(' / ')}}</td>
              <td class="num">{{n(m.computation_ms,0)}} ms</td>
              <td class="algo-note">{{detail(m)}}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="algo-local">{{localNote}}</p>
      </details>
      <div v-if="kkt" class="algo-kkt">
        <div class="algo-kkt-head">
          <h3>{{p('最优性检验：等微增率（KKT 条件）','Optimality check: equal incremental cost (KKT)','Проверка оптимальности: равенство приростов (ККТ)')}}</h3>
          <span :class="kkt.satisfied?'algo-ok':'algo-gap'">{{kkt.satisfied?p('满足','satisfied','выполнено'):p('不满足','not satisfied','не выполнено')}}</span>
        </div>
        <p>{{p('最优时，未到负荷边界的每台锅炉再多产 1 t 蒸汽所需的燃料（微增燃耗 ∂Fᵢ/∂qᵢ）必须相等，都等于拉格朗日乘子 λ；在边界上的锅炉则不能低于（下限）或高于（上限）λ。','At the optimum every boiler that is not at a load limit needs the same extra fuel for one more tonne of steam (∂Fᵢ/∂qᵢ), equal to the Lagrange multiplier λ; boilers at a limit may not be below (lower) or above (upper) λ.','В оптимуме у котлов внутри диапазона прирост топлива на тонну пара (∂Fᵢ/∂qᵢ) одинаков и равен множителю Лагранжа λ.')}}</p>
        <div class="algo-kkt-units">
          <div v-for="u in kkt.units" :key="u.id"><span>{{u.id}} · {{bound(u.bound)}}</span><strong>{{n(u.incremental_kg_per_t,2)}}</strong><small>kg/t · {{p('负荷','load','нагрузка')}} {{n(u.load*100,1)}}%</small></div>
          <div v-if="kkt.lambda_kg_per_t!==null" class="algo-lambda"><span>λ</span><strong>{{n(kkt.lambda_kg_per_t,2)}}</strong><small>kg/t</small></div>
        </div>
      </div>
      <p class="algo-foot">{{p('所有算法使用同一套假设的效率曲线；节省量是模型计算结果，不是现场实测。','All algorithms use the same assumed efficiency curves; savings are model results, not measured plant savings.','Все алгоритмы используют одни и те же принятые кривые КПД; экономия — результат модели, не замер.')}}</p>
    </template>
  </section>
</template>

<style scoped>
.algo-panel{padding-bottom:18px}
.algo-details{margin:0 20px}.algo-details>summary{cursor:pointer;min-height:44px;display:flex;align-items:center;font-size:14px;color:var(--text-secondary,#c2c6cb)}.algo-details>summary:hover{color:var(--text-primary,#eceef0)}.algo-details .algo-local{margin-inline:0}
.algo-status{padding:24px 20px;margin:0;color:var(--muted);font-size:14px}
.algo-verdict{margin:0 20px 14px;padding:14px 16px;border-radius:8px;background:var(--surface-inset,#1b1d20);border:1px solid var(--border,#373a3e)}
.algo-verdict-main{margin:0;font-size:16px;line-height:1.6;color:var(--text-primary,#eceef0);font-weight:500}
.algo-verdict-sub{margin:4px 0 0;font-size:13px;color:var(--text-secondary,#c2c6cb)}
.algo-table td,.algo-table th{white-space:nowrap}
.algo-table .num{font-variant-numeric:tabular-nums;text-align:right}
.algo-table td.algo-note{white-space:normal;min-width:260px;color:var(--text-secondary,#c2c6cb);font-size:13px;line-height:1.6}
.algo-table tr.algo-adopted td{background:#22324a55}
.algo-family{display:inline-block;padding:2px 8px;border-radius:4px;font-size:var(--fs-meta);border:1px solid var(--border,#373a3e);color:var(--text-secondary,#c2c6cb)}
.algo-family.global{border-color:#3e5f8f;color:#a9caff}
.algo-ok{color:var(--ok,#3dbe8b);font-weight:500}
.algo-gap{color:var(--warn,#f0a43a);font-weight:500}
.algo-local{margin:14px 20px 0;font-size:13px;line-height:1.7;color:var(--text-secondary,#c2c6cb)}
.algo-kkt{margin:16px 20px 0;padding:14px 16px;border-radius:8px;border:1px solid var(--border,#373a3e)}
.algo-kkt-head{display:flex;justify-content:space-between;align-items:baseline;gap:12px;flex-wrap:wrap}
.algo-kkt h3{margin:0;font-size:15px;font-weight:600}
.algo-kkt p{margin:8px 0 12px;font-size:13px;line-height:1.7;color:var(--text-secondary,#c2c6cb)}
.algo-kkt-units{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.algo-kkt-units>div{display:flex;flex-direction:column;gap:2px;padding:10px 12px;border-radius:6px;background:var(--surface-inset,#1b1d20)}
.algo-kkt-units span{font-size:var(--fs-meta);color:var(--muted,#a9aeb5)}
.algo-kkt-units strong{font-size:20px;font-weight:600;font-variant-numeric:tabular-nums}
.algo-kkt-units small{font-size:var(--fs-meta);color:var(--muted,#a9aeb5)}
.algo-kkt-units .algo-lambda{border:1px solid #3e5f8f}
.algo-foot{margin:14px 20px 0;font-size:var(--fs-meta);color:var(--muted,#a9aeb5)}
@media(max-width:760px){.algo-verdict,.algo-local,.algo-kkt,.algo-foot{margin-left:14px;margin-right:14px}}
</style>
