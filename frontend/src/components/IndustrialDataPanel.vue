<script setup lang="ts">
import { industrialPointLabel, replaySourceLabel, replayNatureLabel } from '../industrial-point-labels'
import {computed,onMounted,onUnmounted,ref,watch} from 'vue'
import TrendChart from './TrendChart.vue'
import InfoHint from './InfoHint.vue'
import {phrase,number,request} from '../workbench'
import {fieldLabel,formatFieldUnit} from '../data-fields'
const props=defineProps<{locale:string}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
const n=(value:unknown,digits=0)=>number(value,props.locale,digits)
const expanded=ref(false),sources=ref<any[]>([]),points=ref<any[]>([]),rows=ref<any[]>([])
const source=ref(''),point=ref(''),offset=ref(0),total=ref(0),database=ref('')
const loading=ref(false),error=ref(''),sourceError=ref('')
let generation=0,sourceGeneration=0
let controller:AbortController|undefined,sourceController:AbortController|undefined
const selectedSource=computed(()=>sources.value.find(item=>item.key===source.value))
const selectedPoint=computed(()=>points.value.find(item=>item.key===point.value))
const unit=computed(()=>formatFieldUnit(selectedPoint.value?.unit,props.locale))
const pointTitle=(key:string)=>industrialPointLabel(points.value.find(item=>item.key===key)??{key},props.locale,selectedSource.value?.key,selectedSource.value?.metadata)
const sourceTitle=(item:any)=>replaySourceLabel(item, props.locale) ?? (item.key==='zhejiang_boiler_2025'?p('浙江化工厂锅炉 · 公开实测','Zhejiang chemical plant boiler · public measurements','Котёл химзавода в Чжэцзяне · открытые измерения'):item.name)
const nature=(value:string)=>value === 'replay' ? replayNatureLabel(props.locale) : value==='live'?p('现场接入','Live connection','Подключение объекта'):value==='public_measured'?p('公开工业实测','Public industrial measurements','Открытые промышленные измерения'):p('仿真数据','Simulation','Моделирование')
const quality=(value:string)=>value==='missing'?p('缺失','Missing','Пропуск'):value==='good'?p('源值有效','Source value present','Значение присутствует'):value==='bad'?p('无效质量','Bad quality','Недостоверно'):p('不确定','Uncertain','Неопределённо')
const series=computed(()=>[{name:pointTitle(point.value),values:rows.value.map(row=>row.quality==='good'?row.value:null),color:'#e6e8eb'}])
const labels=computed(()=>rows.value.map(row=>row.raw_time||row.observed_at||`#${row.sample_index}`))
const xValues=computed(()=>rows.value.map((row,index)=>row.sample_index??offset.value+index))
const liveSources=computed(()=>sources.value.filter(item=>item.nature==='live').length)
async function refreshSources(){
 const token=++sourceGeneration;sourceController?.abort();sourceController=new AbortController();sourceError.value=''
 try{const result=await request('industrial/sources/',undefined,{signal:sourceController.signal});if(token!==sourceGeneration)return;sources.value=result.sources;database.value=result.database?.vendor??result.storage??'';if(!sources.value.some(item=>item.key===source.value))source.value=sources.value[0]?.key??''}
 catch(e){if(token===sourceGeneration)sourceError.value=String(e)}
}
async function load(resetPoints=false){
 const token=++generation;controller?.abort();controller=new AbortController();rows.value=[];total.value=0;error.value=''
 if(!expanded.value||!source.value){loading.value=false;return}
 loading.value=true
 try{
  if(resetPoints){points.value=[];const result=await request(`industrial/points/?source=${encodeURIComponent(source.value)}`,undefined,{signal:controller.signal});if(token!==generation)return;points.value=result.points;point.value=points.value[0]?.key??'';offset.value=0}
  if(!point.value)return
  const result=await request(`industrial/observations/?source=${encodeURIComponent(source.value)}&point=${encodeURIComponent(point.value)}&offset=${offset.value}&limit=200`,undefined,{signal:controller.signal})
  if(token!==generation)return
  rows.value=result.observations??result.rows??[];total.value=result.total
 }catch(e){if(token===generation)error.value=String(e)}finally{if(token===generation)loading.value=false}
}
function selectPoint(){offset.value=0;load()}
function page(next:number){offset.value=next;load()}
watch([expanded,source],()=>load(true))
onMounted(refreshSources)
onUnmounted(()=>{generation++;sourceGeneration++;controller?.abort();sourceController?.abort()})
</script>
<template>
 <section class="panel industrial-data" data-industrial-data>
  <div class="panel-head"><div class="info-hint-row"><h2>{{p('数据库与现场接入','Database & plant data','База данных и данные объекта')}}</h2><InfoHint :label="p('说明','About this','Пояснение')">{{p('已入库的历史测量与现场数据源，分别保留来源。','Stored historical measurements and plant sources retain separate provenance.','Архивные измерения и источники объекта сохраняются раздельно.')}}</InfoHint></div><button class="quiet-button" :aria-expanded="expanded" aria-controls="industrial-records" @click="expanded=!expanded">{{expanded?p('收起记录','Hide records','Скрыть записи'):p('查看入库数据','Explore stored data','Посмотреть данные')}}</button></div>
  <div v-if="sourceError" class="industrial-error" role="alert">{{p('无法读取数据库数据源。','Could not load database sources.','Не удалось загрузить источники.')}} <button class="quiet-button" @click="refreshSources">{{p('重试','Retry','Повторить')}}</button></div>
  <div v-else-if="!database" class="industrial-summary" role="status" aria-busy="true"><span>{{p('正在读取数据库…','Reading the database…','Чтение базы данных…')}}</span><span>— {{p('个数据源','sources','источников')}}</span><span>— {{p('个测点','measurement points','точек измерения')}}</span><span>— {{p('条观测','observations','измерений')}}</span></div>
  <div v-else class="industrial-summary" role="status"><span>{{database==='mysql'?'MySQL':database==='sqlite'?'SQLite':database}}</span><span>{{n(sources.length)}} {{p('个数据源','sources','источников')}}</span><span>{{n(sources.reduce((sum,item)=>sum+item.point_count,0))}} {{p('个测点','measurement points','точек измерения')}}</span><span>{{n(sources.reduce((sum,item)=>sum+item.observation_count,0))}} {{p('条观测','observations','измерений')}}</span><span>{{liveSources?p('已配置现场接入','Plant connection configured','Подключение объекта настроено'):p('现场设备尚未接入','No plant equipment connected','Оборудование ещё не подключено')}}</span></div>
  <div v-if="expanded" id="industrial-records" class="industrial-records">
   <p v-if="!source&& !sourceError" class="panel-note">{{p('尚未导入工业数据。','No industrial data has been imported.','Промышленные данные ещё не импортированы.')}}</p>
   <div v-if="source" class="industrial-selectors">
    <label>{{p('数据源','Source','Источник')}}<select v-model="source"><option v-for="item in sources" :key="item.key" :value="item.key">{{sourceTitle(item)}}</option></select></label>
    <label>{{p('测点','Measurement point','Точка измерения')}}<select v-model="point" :disabled="!points.length||loading" @change="selectPoint"><option v-for="item in points" :key="item.key" :value="item.key">{{pointTitle(item.key)}} · {{formatFieldUnit(item.unit,locale)}}</option></select></label>
   </div>
   <p v-if="selectedSource" class="industrial-scope"><strong>{{nature(selectedSource.nature)}}</strong> · {{selectedSource.license}}<br>{{selectedSource.nature==='replay'?p('历史数据按原始顺序回放；不是现场实时数据。注入标注如有显示，均为合成。','Historical records replayed in source order; not live plant data. Any injection labels are synthetic.','Архив в исходном порядке; не текущие данные объекта. Метки инъекций синтетические.'):selectedSource.nature==='public_measured'?p('原工厂历史数据，不代表本系统 3D 设备的现场工况。原始时间未注明时区时，保留源时间和样本序号。','Historical measurements from the source factory, not live readings of the 3D equipment. Unspecified timezones remain unspecified.','Архив исходного предприятия, не текущие показания 3D-оборудования. Неуказанный часовой пояс не подменяется.'):p('接收数据不代表已验证设备标定；有效值标记不等于工况正常。','Received data does not establish equipment calibration; valid values do not imply normal operation.','Приём данных не подтверждает калибровку; наличие значения не означает нормальный режим.')}} <a v-if="selectedSource.origin_url" :href="selectedSource.origin_url" target="_blank" rel="noopener noreferrer">{{p('原始来源','Original source','Первичный источник')}} ↗</a></p>
   <p v-if="loading" class="panel-note" role="status">{{p('正在读取数据库…','Reading database…','Чтение базы данных…')}}</p>
   <div v-if="error" class="industrial-error" role="alert">{{p('本次记录未载入。','Records could not be loaded.','Записи не загружены.')}} <button class="quiet-button" @click="load(!points.length)">{{p('重试','Retry','Повторить')}}</button></div>
   <template v-if="rows.length">
    <TrendChart :series="series" :labels="labels" :x-values="xValues" :unit="unit" :locale="locale" :height="280" :x-label="p('样本序号','Sample index','Номер отсчёта')"/>
    <p class="panel-note">{{p('每次显示连续 200 条记录；缺失或质量不确定的读数不连线。','Each page shows 200 consecutive records. Missing or uncertain readings break the line.','На странице 200 последовательных записей. Пропуски и неопределённые значения разрывают линию.')}}</p>
    <div class="table-scroll"><table class="result-table"><thead><tr><th>{{p('样本','Sample','Отсчёт')}}</th><th>{{p('原始时间','Source time','Время источника')}}</th><th>{{pointTitle(point)}} · {{unit}}</th><th>{{p('数据质量','Data quality','Качество данных')}}</th></tr></thead><tbody><tr v-for="(row,index) in rows.slice(0,8)" :key="row.id??index"><td>{{row.sample_index??'—'}}</td><td>{{row.raw_time||row.observed_at||'—'}}</td><td>{{n(row.value,4)}}</td><td>{{quality(row.quality)}}</td></tr></tbody></table></div>
    <div class="industrial-pagination"><span>{{n(offset+1)}}–{{n(offset+rows.length)}} / {{n(total)}} {{p('条观测；表格预览前 8 条','observations; table previews the first 8','измерений; в таблице первые 8')}}</span><div class="button-row"><button class="quiet-button" :disabled="offset===0||loading" @click="page(0)">{{p('首页','First','Начало')}}</button><button class="quiet-button" :disabled="offset===0||loading" @click="page(Math.max(0,offset-200))">{{p('上一段','Previous','Назад')}}</button><button class="quiet-button" :disabled="offset+200>=total||loading" @click="page(offset+200)">{{p('下一段','Next','Далее')}}</button><button class="quiet-button" :disabled="offset+200>=total||loading" @click="page(Math.floor((total-1)/200)*200)">{{p('末页','Last','Конец')}}</button></div></div>
   </template>
   <p v-else-if="!loading&&!error&&source" class="panel-note">{{p('该测点尚无观测记录。','No observations for this point yet.','Для этой точки пока нет измерений.')}}</p>
  </div>
 </section>
</template>
<style scoped>
.industrial-summary{display:flex;flex-wrap:wrap;gap:12px 24px;margin:0 20px 20px;padding:12px 16px;background:var(--bg);border:1px solid var(--border);border-radius:8px;font-size:14px;color:var(--muted)}.industrial-summary span:first-child{color:var(--cyan);font-weight:600}.industrial-selectors{display:grid;grid-template-columns:1.4fr 1fr;gap:16px;padding:0 20px}.industrial-selectors label{display:grid;gap:8px;font-size:14px;color:var(--muted);min-width:0}.industrial-selectors select{min-width:0;width:100%;min-height:44px}.industrial-scope{margin:16px 20px;line-height:1.8;font-size:14px;color:var(--muted);overflow-wrap:anywhere}.industrial-scope strong,.industrial-scope a{color:var(--cyan)}.industrial-scope a{margin-left:8px}.industrial-pagination{padding:16px 20px;display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;font-size:13px;color:var(--muted)}.industrial-pagination button{min-height:44px}.industrial-error{margin:0 20px 20px;color:var(--text);line-height:1.8}.industrial-error button{margin-left:12px}.industrial-data .panel-head{flex-wrap:wrap;gap:16px}.industrial-data .panel-head>div{min-width:0}.industrial-data .panel-head>button{min-height:44px}.industrial-data .table-scroll{max-width:100%}@media(max-width:700px){.industrial-selectors{grid-template-columns:1fr;padding:0 16px}.industrial-summary,.industrial-scope{margin-left:16px;margin-right:16px}.industrial-pagination{padding:16px}.industrial-pagination .button-row{flex-wrap:wrap}}
</style>
