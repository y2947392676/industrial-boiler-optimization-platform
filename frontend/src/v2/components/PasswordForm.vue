<script setup lang="ts">
// Change one's own password (mode "own", any signed-in role) or set a new one for another account (mode "reset",
// administrators; 2026-11-24). The server checks the current password under the sign-in limits and ends the
// account's other sessions; this form only mirrors the length and match checks so errors appear next to the field.
import { computed, nextTick, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ApiError, request } from '../../workbench'
import { authError } from '../../components/auth-copy'

const props = defineProps<{ mode: 'own' | 'reset'; userId?: number; username?: string }>()
const emit = defineEmits<{ done: []; cancel: [] }>()
const { t, locale } = useI18n()
type Field = 'current' | 'password' | 'confirm'
const draft = ref({ current: '', password: '', confirm: '' })
const show = ref(false), busy = ref(false), submitted = ref(false), errorCode = ref(''), form = ref<HTMLFormElement>()
const serverFields = ref<Partial<Record<Field, string[]>>>({})
const fields = computed<Field[]>(() => props.mode === 'own' ? ['current', 'password', 'confirm'] : ['password', 'confirm'])
const ids = computed(() => 'v2-pw-' + props.mode + '-' + (props.userId ?? 'me'))

function fieldErrors(field: Field): string[] {
  const codes = [...(serverFields.value[field] ?? [])].map(code => code === 'max_length' ? 'password_too_long' : code)
  if (submitted.value) {
    const value = draft.value[field]
    if (!value) codes.push('required')
    else if (field === 'password' && value.length < 10) codes.push('password_too_short')
    else if (field === 'confirm' && value !== draft.value.password) codes.push('password_mismatch')
  }
  return [...new Set(codes)].map(code => authError(code, locale.value))
}
const invalid = (field: Field) => fieldErrors(field).length > 0

async function focusInvalid() { await nextTick(); form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus() }

async function submit() {
  if (busy.value) return
  submitted.value = true; serverFields.value = {}; errorCode.value = ''
  if (fields.value.some(invalid)) return focusInvalid()
  busy.value = true
  try {
    if (props.mode === 'own') await request('ops/password/', { current_password: draft.value.current, new_password: draft.value.password })
    else await request(`ops/users/${props.userId}/password/`, { password: draft.value.password })
    draft.value = { current: '', password: '', confirm: '' }; submitted.value = false
    emit('done')
  } catch (error) {
    if (error instanceof ApiError && error.fieldErrors) {
      const map: Record<string, Field> = { current_password: 'current', new_password: 'password', password: 'password' }
      for (const [key, codes] of Object.entries(error.fieldErrors)) if (map[key]) serverFields.value[map[key]] = codes
    }
    errorCode.value = error instanceof ApiError ? error.code ?? 'generic' : 'generic'
    if (errorCode.value === 'validation_error') errorCode.value = ''
    await focusInvalid()
  } finally { busy.value = false }
}

onMounted(async () => { await nextTick(); form.value?.querySelector<HTMLInputElement>('input')?.focus() })
</script>

<template>
  <form ref="form" class="pw" novalidate :data-v2-password-form="mode" @submit.prevent="submit">
    <p class="meta">{{ mode === 'own' ? t('password.ownNote') : t('password.resetNote', { name: username }) }}</p>
    <p v-if="errorCode" class="alert" role="alert" data-v2-password-error>{{ errorCode === 'account_not_found' ? t('accounts.errors.account_not_found') : authError(errorCode, locale) }}</p>
    <div class="grid">
      <div v-if="mode === 'own'" class="field-group">
        <label :for="ids + '-current'">{{ t('password.current') }}</label>
        <input :id="ids + '-current'" v-model="draft.current" class="field" name="current-password" maxlength="512" :type="show ? 'text' : 'password'" autocomplete="current-password"
               :disabled="busy" :aria-invalid="invalid('current')" :aria-describedby="ids + '-current-msg'" @input="delete serverFields.current" />
        <div :id="ids + '-current-msg'"><small v-for="text in fieldErrors('current')" :key="text" class="error" data-v2-password-field-error="current">{{ text }}</small></div>
      </div>
      <div class="field-group">
        <label :for="ids + '-new'">{{ t('password.new') }}</label>
        <div class="with-toggle">
          <input :id="ids + '-new'" v-model="draft.password" class="field" name="new-password" maxlength="512" :type="show ? 'text' : 'password'" autocomplete="new-password"
                 :disabled="busy" :aria-invalid="invalid('password')" :aria-describedby="ids + '-new-msg'" @input="delete serverFields.password" />
          <button type="button" class="btn ghost toggle" :aria-pressed="show" :aria-label="show ? t('login.hide') : t('login.show')" :disabled="busy" @click="show = !show">
            <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path v-if="show" d="m3 3 18 18"/></svg>
          </button>
        </div>
        <div :id="ids + '-new-msg'"><small v-if="!invalid('password')" class="hint">{{ t('login.passwordHint') }}</small>
          <small v-for="text in fieldErrors('password')" :key="text" class="error" data-v2-password-field-error="password">{{ text }}</small></div>
      </div>
      <div class="field-group">
        <label :for="ids + '-confirm'">{{ t('login.confirm') }}</label>
        <input :id="ids + '-confirm'" v-model="draft.confirm" class="field" name="new-password-confirm" maxlength="512" :type="show ? 'text' : 'password'" autocomplete="new-password"
               :disabled="busy" :aria-invalid="invalid('confirm')" :aria-describedby="ids + '-confirm-msg'" />
        <div :id="ids + '-confirm-msg'"><small v-for="text in fieldErrors('confirm')" :key="text" class="error" data-v2-password-field-error="confirm">{{ text }}</small></div>
      </div>
    </div>
    <div class="buttons">
      <button type="submit" class="btn primary" :disabled="busy" data-v2-password-submit>{{ busy ? t('password.saving') : mode === 'own' ? t('password.submit') : t('password.resetSubmit') }}</button>
      <button type="button" class="btn ghost" :disabled="busy" @click="emit('cancel')">{{ t('login.cancel') }}</button>
    </div>
  </form>
</template>

<style scoped>
.pw { display: grid; gap: 10px; }
.pw p { margin: 0; }
.alert { color: var(--text); background: var(--alarm-high-soft); border-radius: var(--radius); padding: 6px 10px; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 220px), 1fr)); gap: 12px 16px; }
.field-group { display: grid; gap: 6px; align-content: start; }
.field-group > label { font-size: var(--fs-meta); color: var(--text-2); }
.field-group .field { width: 100%; min-height: 44px; }
.field-group > div:last-child { display: grid; gap: 2px; }
.with-toggle { position: relative; }
.with-toggle .field { padding-right: 48px; }
.toggle { position: absolute; top: 1px; right: 1px; bottom: 1px; min-height: 0; width: 44px; padding: 0; color: var(--text-2); }
small { font-size: var(--fs-caption); line-height: 1.5; }
.hint { color: var(--muted); }
.error { color: var(--alarm-high); }
[aria-invalid="true"] { border-color: var(--alarm-high); }
.buttons { display: flex; gap: 8px; flex-wrap: wrap; }
.buttons .btn { min-height: 44px; }
</style>
