<script setup lang="ts">
import {phrase} from '../workbench'
import type {PageInfo} from '../contracts'
const props=defineProps<{locale:string;pagination:PageInfo;busy?:boolean}>()
const emit=defineEmits<{page:[value:number]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
</script>
<template><nav class="history-pagination" data-pagination :aria-label="p('记录分页','Record pagination','Страницы записей')"><span aria-live="polite">{{pagination.total}} {{p('条记录','records','записей')}} · {{pagination.page}} / {{pagination.total_pages}}</span><div><button class="quiet-button" :disabled="busy||!pagination.has_previous" @click="emit('page',1)">{{p('首页','First','Первая')}}</button><button class="quiet-button" :disabled="busy||!pagination.has_previous" data-page-previous @click="emit('page',pagination.page-1)">{{p('上一页','Previous','Назад')}}</button><button class="quiet-button" :disabled="busy||!pagination.has_next" data-page-next @click="emit('page',pagination.page+1)">{{p('下一页','Next','Далее')}}</button><button class="quiet-button" :disabled="busy||!pagination.has_next" @click="emit('page',pagination.total_pages)">{{p('末页','Last','Последняя')}}</button></div></nav></template>
<style scoped>.history-pagination{display:flex;gap:12px;justify-content:space-between;align-items:center;flex-wrap:wrap;padding:18px 20px;border-top:1px solid var(--border);color:var(--muted);font-size:var(--fs-meta)}.history-pagination>div{display:flex;gap:6px;flex-wrap:wrap}.history-pagination button{font-size:var(--fs-meta);min-height:38px}</style>
