<script setup lang="ts">
// Secondary explanations stay one click away instead of filling the first screen (UI polish 2026-10-24).
import {ref,useId} from 'vue'
import Icon from './AppIcon.vue'
defineProps<{label:string;caption?:string}>()
const open=ref(false),id=useId()
</script>
<template>
 <span class="info-hint" :class="{'is-open':open}"><button type="button" class="info-hint-toggle" :aria-expanded="open" :aria-controls="id" :aria-label="caption?undefined:label" :title="label" data-info-hint @click="open=!open"><Icon name="info" :size="16"/><span v-if="caption" class="info-hint-caption">{{caption}}</span></button><span v-if="open" :id="id" class="info-hint-text" role="note"><slot/></span></span>
</template>
<style scoped>
.info-hint{display:inline;vertical-align:middle}.info-hint-toggle{display:inline-flex;align-items:center;justify-content:center;width:32px;height:32px;margin-left:4px;padding:0;border:0;border-radius:6px;background:transparent;color:var(--muted,#a9aeb5);cursor:pointer;vertical-align:middle}.info-hint-toggle:has(.info-hint-caption){width:auto;gap:6px;padding:0 8px;font:inherit;font-size:var(--fs-meta)}.info-hint-toggle:hover,.is-open .info-hint-toggle{color:var(--text-primary,#eceef0);background:var(--surface-raised,#2a2c30)}.info-hint-toggle:focus-visible{outline:2px solid var(--focus,#a9caff);outline-offset:2px}.info-hint-text{display:block;margin-top:6px;font-size:var(--fs-meta);font-weight:400;line-height:1.6;color:var(--text-secondary,#c2c6cb);letter-spacing:0}@media(max-width:900px){.info-hint-toggle{width:44px;height:44px}}
</style>
