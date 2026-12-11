<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import Icon from './AppIcon.vue'
const props=defineProps<{title:string,closeLabel:string,compact?:boolean}>()
const emit=defineEmits<{close:[]}>(),panel=ref<HTMLElement>()
let previous:HTMLElement|null=null,previousOverflow=''
function keys(event:KeyboardEvent){
  if(event.key==='Escape'){event.preventDefault();event.stopPropagation();emit('close')}
  if(event.key==='Tab'){
    const nodes=Array.from(panel.value?.querySelectorAll<HTMLElement>('button:not(:disabled),a[href],input:not(:disabled),textarea:not(:disabled),select:not(:disabled),summary,[tabindex="0"]')??[]).filter(n=>n.getClientRects().length)
    const first=nodes[0],last=nodes[nodes.length-1]
    if(!first){event.preventDefault();panel.value?.focus();return}
    if(!panel.value?.contains(document.activeElement)){event.preventDefault();first.focus();return}
    if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus()}
    else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus()}
  }
}
onMounted(async()=>{previous=document.activeElement as HTMLElement;previousOverflow=document.body.style.overflow;document.body.style.overflow='hidden';window.addEventListener('keydown',keys);await nextTick();panel.value?.querySelector<HTMLElement>('button')?.focus()})
// Keep the original launcher as the return target when dialog content changes.
// The old child button may unmount, so move focus to the persistent close button.
watch(()=>props.title,async()=>{await nextTick();panel.value?.querySelector<HTMLElement>('button')?.focus()})
onUnmounted(()=>{window.removeEventListener('keydown',keys);document.body.style.overflow=previousOverflow;previous?.focus()})
</script>
<template><div class="modal-backdrop" @click.self="emit('close')"><section ref="panel" :class="['workbench-modal',{compact}]" role="dialog" aria-modal="true" :aria-label="title" tabindex="-1"><header class="modal-head"><h2>{{title}}</h2><button class="icon-button" :aria-label="closeLabel" @click="emit('close')"><Icon name="close"/></button></header><div class="modal-body"><slot/></div></section></div></template>
