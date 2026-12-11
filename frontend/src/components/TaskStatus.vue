<script setup lang="ts">
import {phrase} from '../workbench'
import {activeStatus,jobLabel,jobError,type Job} from '../runtime'
const props=defineProps<{job:Job|null,locale:string,connectionError:string}>()
const emit=defineEmits<{open:[],cancel:[],reconnect:[]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
</script>
<template>
  <section v-if="job||connectionError" class="task-status" aria-live="polite" data-task-status>
    <div><span class="task-dot" :class="{active:job&&activeStatus(job.status)}"/><b v-if="job">{{jobLabel(job.status,locale)}}</b><b v-else>{{p('任务连接待恢复','Task connection unavailable','Связь с задачами недоступна')}}</b><span v-if="job">{{job.kind==='simulation'?p('动态仿真','Dynamic simulation','Динамическая модель'):p('优化计算','Optimization','Оптимизация')}} · {{job.id.slice(0,8)}}</span></div>
    <p v-if="connectionError">{{p('暂时无法查询任务。计算可能仍在后台继续，恢复连接后再确认结果。','Task status is unavailable. Calculation may continue on the server; reconnect to confirm the result.','Статус недоступен. Расчёт может продолжаться на сервере; восстановите связь для проверки.')}}</p>
    <p v-else-if="job&&activeStatus(job.status)">{{job.cancel_requested?p('正在结束计算，等待后台确认取消。','Stopping calculation; waiting for cancellation confirmation.','Расчёт останавливается; ожидается подтверждение отмены.'):p('任务已保存，可离开页面；在任务记录中查看进度与结果。','Task saved. You can leave this page and find its status and result in task history.','Задача сохранена. Статус и результат доступны в истории после выхода со страницы.')}}</p>
    <p v-else-if="job&&job.status!=='succeeded'">{{jobError(job)||p('没有生成新实验结果，原记录仍保留。','No new experiment was produced. The previous record is preserved.','Новый результат не создан. Предыдущая запись сохранена.')}}</p>
    <div class="task-actions"><button v-if="connectionError" class="quiet-button" @click="emit('reconnect')">{{p('恢复查询','Reconnect','Восстановить связь')}}</button><button v-if="job?.can_cancel" class="quiet-button" @click="emit('cancel')">{{p('取消任务','Cancel task','Отменить задачу')}}</button><button class="text-button" @click="emit('open')">{{p('查看任务记录','Task history','История задач')}} ↗</button></div>
  </section>
</template>
<style scoped>
.task-status{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:8px 20px;padding:14px 18px;border:1px solid #45474a;background:#1c1e22;border-radius:10px;margin-bottom:18px;font-size:var(--fs-meta)}.task-status>div:first-child{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.task-status p{grid-column:1;color:#b5b7ba;font-size:var(--fs-meta);line-height:1.6;overflow-wrap:anywhere}.task-status span{color:#b4b6ba}.task-actions{grid-column:2;grid-row:1/3;display:flex;align-items:center;gap:12px}.task-dot{width:7px;height:7px;border-radius:50%;background:#a2a4a7}.task-dot.active{background:#6899e2;box-shadow:0 0 0 4px #6899e21a}@media(max-width:760px){.task-status{grid-template-columns:1fr}.task-actions{grid-column:1;grid-row:auto;flex-wrap:wrap}}
</style>
