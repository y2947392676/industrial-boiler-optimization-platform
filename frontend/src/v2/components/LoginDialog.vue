<script setup lang="ts">
// Sign in, register a viewer account, or create the first administrator (moved from the original interface, 2026-11-08).
// The server decides everything: registration only gives viewer access, and the first administrator can only be
// created from the computer running the platform (loopback). Error codes are shown in the interface language.
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ApiError, request } from '../../workbench'
import { authError } from '../../components/auth-copy'
import { phrase } from '../../workbench'
import { state, loadSession, type AuthMode } from '../state'

type Field = 'username' | 'password' | 'confirm'
const { t, locale } = useI18n()
const dialog = ref<HTMLDialogElement>(), form = ref<HTMLFormElement>()
const username = ref(''), password = ref(''), confirmation = ref(''), show = ref(false), caps = ref(false)
const busy = ref(false), submitted = ref(false), code = ref(''), retryAfter = ref<number | null>(null)
const serverFields = ref<Partial<Record<Field, string[]>>>({})
const mode = computed(() => state.authMode)
const creating = computed(() => mode.value !== 'login')
// After the first administrator exists, the setup form is replaced by a pointer to sign in.
const setupDone = computed(() => mode.value === 'setup' && state.sessionLoaded && !state.setupRequired)
const title = computed(() => t(mode.value === 'login' ? 'login.title' : mode.value === 'register' ? 'login.registerTitle' : 'login.setupTitle'))
const submitLabel = computed(() => busy.value ? t('login.busy') : t(mode.value === 'login' ? 'login.submit' : mode.value === 'register' ? 'login.registerSubmit' : 'login.setupSubmit'))
let controller: AbortController | null = null

function fieldErrors(field: Field): string[] {
  const codes = [...(serverFields.value[field] ?? [])].map(item => field === 'password' && item === 'max_length' ? 'password_too_long' : item)
  if (submitted.value) {
    const value = field === 'username' ? username.value.trim() : field === 'password' ? password.value : confirmation.value
    if (!value) codes.push('required')
    else if (field === 'password' && creating.value && value.length < 10) codes.push('password_too_short')
    else if (field === 'confirm' && value !== password.value) codes.push('password_mismatch')
  }
  return [...new Set(codes)].map(item => authError(item, locale.value))
}
const invalid = (field: Field) => fieldErrors(field).length > 0
const matched = computed(() => creating.value && confirmation.value.length > 0 && confirmation.value === password.value)
const message = computed(() => {
  if (!code.value || code.value === 'validation_error') return ''
  if (code.value === 'setup_loopback_only') return t('login.loopbackOnly')
  if (code.value === 'invalid_credentials') return t('login.failed')
  return authError(code.value, locale.value)
})

function edited(field: Field) { delete serverFields.value[field]; code.value = ''; retryAfter.value = null }
function checkCaps(event: KeyboardEvent) { caps.value = event.getModifierState?.('CapsLock') ?? false }
function reset() {
  controller?.abort(); controller = null
  password.value = ''; confirmation.value = ''; show.value = false; caps.value = false
  busy.value = false; submitted.value = false; code.value = ''; retryAfter.value = null; serverFields.value = {}
}
function switchTo(next: AuthMode) { if (!busy.value) state.authMode = next }
async function focusFirstError() {
  await nextTick()
  form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
}

async function submit() {
  if (busy.value || setupDone.value) return
  submitted.value = true; serverFields.value = {}; code.value = ''; retryAfter.value = null
  const fields: Field[] = creating.value ? ['username', 'password', 'confirm'] : ['username', 'password']
  if (fields.some(invalid)) { await focusFirstError(); return }
  busy.value = true
  controller = new AbortController()
  try {
    await request('ops/session/')  // ensures the CSRF cookie exists before the POST
    // The confirmation is checked here only; the server accepts username and password.
    await request(`ops/${mode.value}/`, { username: username.value.trim(), password: password.value }, { signal: controller.signal })
    await loadSession()
    state.desktopLoginFailed = false
    close()
  } catch (error) {
    if (error instanceof ApiError) {
      code.value = error.code ?? 'generic'
      for (const field of ['username', 'password'] as const) if (error.fieldErrors?.[field]) serverFields.value[field] = error.fieldErrors[field]
      if (typeof error.retryAfterSeconds === 'number') retryAfter.value = Math.max(1, Math.ceil(error.retryAfterSeconds))
      if (code.value === 'setup_already_completed' || code.value === 'setup_required') await loadSession()
    } else code.value = 'generic'
    busy.value = false
    await focusFirstError()
  } finally {
    busy.value = false; controller = null
  }
}
function close() { reset(); dialog.value?.close(); state.loginOpen = false }

watch(mode, async () => { reset(); await nextTick(); form.value?.querySelector<HTMLInputElement>('input[name=username]')?.focus() })
onMounted(() => dialog.value?.showModal())
onBeforeUnmount(() => { controller?.abort(); password.value = ''; confirmation.value = '' })
</script>

<template>
  <dialog ref="dialog" class="login" aria-labelledby="v2-login-title" :data-v2-auth="mode" @close="close">
    <form ref="form" novalidate :aria-busy="busy" @submit.prevent="submit">
      <h2 id="v2-login-title">{{ title }}</h2>
      <p v-if="state.desktopLoginFailed" class="note" role="alert" data-desktop-login-error>{{ phrase(locale, '桌面自动登录未完成。请手动登录，或重新双击“启动锅炉平台”。', 'Desktop sign-in did not complete. Sign in here, or launch the platform again.', 'Автоматический вход не выполнен. Войдите здесь или снова запустите платформу.') }}</p>
      <p v-if="mode === 'register'" class="note" data-v2-auth-note>{{ t('login.registerNote') }}</p>
      <p v-if="mode === 'setup' && !setupDone" class="note" data-v2-auth-note>{{ t('login.setupNote') }}</p>

      <template v-if="setupDone">
        <p class="note" role="status" data-v2-setup-done>{{ t('login.setupDone') }}</p>
        <div class="row">
          <button type="button" class="btn ghost" @click="close">{{ t('login.cancel') }}</button>
          <button type="button" class="btn primary" @click="switchTo('login')">{{ t('login.submit') }}</button>
        </div>
      </template>

      <template v-else>
        <div class="field-group">
          <label for="v2-auth-username">{{ t('login.username') }}</label>
          <input id="v2-auth-username" v-model="username" class="field" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="150"
                 :disabled="busy" :aria-invalid="invalid('username')" aria-describedby="v2-auth-username-msg" @input="edited('username')" />
          <div id="v2-auth-username-msg">
            <small v-if="creating && !invalid('username')" class="hint">{{ t('login.usernameHint') }}</small>
            <small v-for="text in fieldErrors('username')" :key="text" class="error" data-v2-auth-field-error="username">{{ text }}</small>
          </div>
        </div>

        <div class="field-group">
          <label for="v2-auth-password">{{ t('login.password') }}</label>
          <div class="with-toggle">
            <input id="v2-auth-password" v-model="password" class="field" name="password" maxlength="512" :type="show ? 'text' : 'password'"
                   :autocomplete="creating ? 'new-password' : 'current-password'" :disabled="busy" :aria-invalid="invalid('password')" aria-describedby="v2-auth-password-msg"
                   @input="edited('password')" @keydown="checkCaps" @keyup="checkCaps" @blur="caps = false" />
            <button type="button" class="btn ghost toggle" :aria-pressed="show" :aria-label="show ? t('login.hide') : t('login.show')" :disabled="busy" @click="show = !show">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path v-if="show" d="m3 3 18 18"/></svg>
            </button>
          </div>
          <div id="v2-auth-password-msg">
            <small v-if="creating && !invalid('password')" class="hint">{{ t('login.passwordHint') }}</small>
            <small v-for="text in fieldErrors('password')" :key="text" class="error" data-v2-auth-field-error="password">{{ text }}</small>
            <small v-if="caps" class="caps" role="status">⇪ {{ t('login.caps') }}</small>
          </div>
        </div>

        <div v-if="creating" class="field-group">
          <label for="v2-auth-confirm">{{ t('login.confirm') }}</label>
          <input id="v2-auth-confirm" v-model="confirmation" class="field" name="password-confirm" maxlength="512" :type="show ? 'text' : 'password'" autocomplete="new-password"
                 :disabled="busy" :aria-invalid="invalid('confirm')" aria-describedby="v2-auth-confirm-msg" @input="edited('confirm')" @keydown="checkCaps" @keyup="checkCaps" />
          <div id="v2-auth-confirm-msg" aria-live="polite">
            <small v-for="text in fieldErrors('confirm')" :key="text" class="error" data-v2-auth-field-error="confirm">{{ text }}</small>
            <small v-if="matched && !invalid('confirm')" class="hint">✓ {{ t('login.matched') }}</small>
          </div>
        </div>

        <div v-if="message" class="alert" role="alert" data-v2-auth-error>
          <p>{{ message }}</p>
          <p v-if="retryAfter">{{ t('login.retryAfter', { n: retryAfter }) }}</p>
          <button v-if="code === 'setup_required'" type="button" class="link" @click="switchTo('setup')">{{ t('login.setupTitle') }}</button>
          <button v-if="code === 'setup_already_completed'" type="button" class="link" @click="switchTo('login')">{{ t('login.toLogin') }}</button>
        </div>

        <div class="row">
          <button type="button" class="btn ghost" :disabled="busy" @click="close">{{ t('login.cancel') }}</button>
          <button type="submit" class="btn primary" :disabled="busy" data-v2-auth-submit>{{ submitLabel }}</button>
        </div>

        <p v-if="mode !== 'setup' || !state.setupRequired" class="switch">
          <button v-if="mode === 'login' && state.setupRequired" type="button" class="link" :disabled="busy" data-v2-auth-switch="setup" @click="switchTo('setup')">{{ t('setup.open') }}</button>
          <button v-else-if="mode === 'login'" type="button" class="link" :disabled="busy" data-v2-auth-switch="register" @click="switchTo('register')">{{ t('login.toRegister') }}</button>
          <button v-else type="button" class="link" :disabled="busy" data-v2-auth-switch="login" @click="switchTo('login')">{{ t('login.toLogin') }}</button>
        </p>
      </template>
    </form>
  </dialog>
</template>

<style scoped>
.login { border: 1px solid var(--line-strong); border-radius: var(--radius); background: var(--surface); color: var(--text); padding: 0; width: min(420px, calc(100vw - 32px)); max-height: calc(100vh - 32px); }
.login::backdrop { background: var(--scrim); }
form { display: grid; gap: 14px; padding: 20px; }
.note { font-size: var(--fs-meta); color: var(--text-2); background: var(--surface-2); border-radius: var(--radius); padding: 8px 10px; }
.field-group { display: grid; gap: 6px; }
.field-group > label { font-size: var(--fs-meta); color: var(--text-2); }
.field-group .field { min-height: 44px; width: 100%; }
.field-group > div:last-child { display: grid; gap: 2px; }
.with-toggle { position: relative; }
.with-toggle .field { padding-right: 48px; }
.toggle { position: absolute; top: 1px; right: 1px; bottom: 1px; min-height: 0; width: 44px; padding: 0; color: var(--text-2); }
small { font-size: var(--fs-caption); line-height: 1.5; }
.hint { color: var(--muted); }
.error { color: var(--alarm-high); }
.caps { color: var(--alarm-medium); }
[aria-invalid="true"] { border-color: var(--alarm-high); }
.alert { border: 1px solid var(--alarm-high); background: var(--alarm-high-soft); border-radius: var(--radius); padding: 8px 10px; font-size: var(--fs-meta); display: grid; gap: 4px; }
.row { display: flex; justify-content: flex-end; gap: 8px; flex-wrap: wrap; }
.switch { text-align: center; margin: 0; }
.link { background: none; border: 0; padding: 6px 4px; min-height: 32px; color: var(--accent); cursor: pointer; text-decoration: underline; text-underline-offset: 3px; font-size: var(--fs-meta); justify-self: start; }
.link:disabled { opacity: .55; cursor: not-allowed; }
</style>
