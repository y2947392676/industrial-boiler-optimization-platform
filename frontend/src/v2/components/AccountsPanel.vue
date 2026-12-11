<script setup lang="ts">
// Administrator account management (moved from the original interface, 2026-11-08): list accounts, add an account,
// change a role, enable or disable. The server keeps the rules (at least one active administrator; every change is
// written to the audit log); this panel mirrors them so the protected actions are shown as unavailable up front.
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ApiError, request } from '../../workbench'
import { authError } from '../../components/auth-copy'
import { state, loadSession, type Role } from '../state'
import PasswordForm from './PasswordForm.vue'
import Explain from './Explain.vue'

type Account = { id: number; username: string; role: Role; is_active: boolean }
type Change = { role?: Role; is_active?: boolean }
type Field = 'username' | 'password' | 'confirm'
const roles: Role[] = ['viewer', 'operator', 'admin']

const { t, locale } = useI18n()
const users = ref<Account[]>([]), loading = ref(false), loadFailed = ref(false), action = ref('')
const errorCode = ref(''), message = ref(''), search = ref(''), status = ref<'all' | 'active' | 'disabled'>('all')
const drafts = ref<Record<number, Role>>({}), pending = ref<{ user: Account; change: Change } | null>(null)
const resetting = ref<number | null>(null)
const showForm = ref(false), showPassword = ref(false), submitted = ref(false), form = ref<HTMLFormElement>()
const draft = ref({ username: '', password: '', confirm: '', role: 'viewer' as Role })
const serverFields = ref<Partial<Record<Field, string[]>>>({})
const busy = computed(() => loading.value || !!action.value)
const activeCount = computed(() => users.value.filter(user => user.is_active).length)
const activeAdmins = computed(() => users.value.filter(user => user.is_active && user.role === 'admin').length)
const shown = computed(() => {
  const term = search.value.trim().toLocaleLowerCase()
  return users.value.filter(user => (!term || user.username.toLocaleLowerCase().includes(term)) && (status.value === 'all' || user.is_active === (status.value === 'active')))
})
const own = (user: Account) => state.user?.id === user.id || state.user?.username === user.username
const lastAdmin = (user: Account) => user.is_active && user.role === 'admin' && activeAdmins.value === 1
const errorText = computed(() => {
  const known = ['last_admin_required', 'account_not_found', 'invalid_account_update', 'invalid_role']
  return known.includes(errorCode.value) ? t('accounts.errors.' + errorCode.value) : authError(errorCode.value, locale.value)
})
let alive = true

function capture(error: unknown) { errorCode.value = error instanceof ApiError ? error.code ?? 'generic' : 'generic' }

async function load() {
  loading.value = true
  try {
    const data = await request<{ users: Account[] }>('ops/users/')
    if (!alive) return
    users.value = data.users
    drafts.value = Object.fromEntries(data.users.map(user => [user.id, user.role]))
    loadFailed.value = false
  } catch (error) {
    if (!alive) return
    loadFailed.value = true; capture(error)
  } finally { loading.value = false }
}
async function refresh() { if (busy.value) return; errorCode.value = ''; message.value = ''; pending.value = null; await load() }

function fieldErrors(field: Field): string[] {
  const codes = [...(serverFields.value[field] ?? [])].map(code => field === 'password' && code === 'max_length' ? 'password_too_long' : code)
  if (submitted.value) {
    const value = field === 'username' ? draft.value.username.trim() : draft.value[field]
    if (!value) codes.push('required')
    else if (field === 'password' && value.length < 10) codes.push('password_too_short')
    else if (field === 'confirm' && value !== draft.value.password) codes.push('password_mismatch')
  }
  return [...new Set(codes)].map(code => authError(code, locale.value))
}
const invalid = (field: Field) => fieldErrors(field).length > 0
function clearForm() { draft.value = { username: '', password: '', confirm: '', role: 'viewer' }; serverFields.value = {}; submitted.value = false; showPassword.value = false }
async function toggleForm() {
  if (busy.value) return
  showForm.value = !showForm.value; clearForm(); errorCode.value = ''; message.value = ''
  if (showForm.value) { await nextTick(); form.value?.querySelector<HTMLInputElement>('input[name=new-username]')?.focus() }
}
async function create() {
  if (busy.value) return
  submitted.value = true; serverFields.value = {}; errorCode.value = ''; message.value = ''
  if ((['username', 'password', 'confirm'] as Field[]).some(invalid)) { await nextTick(); form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus(); return }
  const username = draft.value.username.normalize('NFKC').trim()
  action.value = 'create'
  try {
    await request('ops/users/', { username, password: draft.value.password, role: draft.value.role })
    if (!alive) return
    clearForm(); showForm.value = false; search.value = ''; status.value = 'all'
    message.value = t('accounts.created', { name: username })
    await load()
  } catch (error) {
    if (!alive) return
    if (error instanceof ApiError && error.fieldErrors) for (const field of ['username', 'password'] as const) if (error.fieldErrors[field]) serverFields.value[field] = error.fieldErrors[field]
    capture(error)
    if (errorCode.value === 'validation_error') errorCode.value = ''
    await nextTick(); form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  } finally { action.value = '' }
}

function saveRole(user: Account) {
  const role = drafts.value[user.id]
  if (busy.value || !role || role === user.role || lastAdmin(user)) return
  if (role === 'admin' || own(user)) { pending.value = { user, change: { role } }; return }
  void update(user, { role })
}
function resetDone(user: Account) {
  resetting.value = null; errorCode.value = ''
  message.value = t('password.resetDone', { name: user.username })
  if (own(user)) void loadSession()
}
function toggleActive(user: Account) {
  if (busy.value || lastAdmin(user)) return
  if (user.is_active) pending.value = { user, change: { is_active: false } }
  else void update(user, { is_active: true })
}
function confirmText(user: Account, change: Change) {
  if (change.is_active === false) return t('accounts.confirmDisable', { name: user.username })
  if (own(user)) return t('accounts.confirmOwn')
  return t('accounts.confirmAdmin', { name: user.username })
}
async function update(user: Account, change: Change) {
  if (busy.value) return
  action.value = 'update:' + user.id; errorCode.value = ''; message.value = ''
  try {
    await request(`ops/users/${user.id}/`, change)
    if (!alive) return
    pending.value = null
    message.value = t('accounts.updated', { name: user.username })
    // Changing one's own role can end administrator access: the panel then disappears with the new session.
    if (own(user)) await loadSession()
    if (state.user?.role === 'admin') await load()
  } catch (error) {
    if (!alive) return
    capture(error)
    if (errorCode.value === 'account_not_found' || errorCode.value === 'last_admin_required') { pending.value = null; await load() }
  } finally { action.value = '' }
}

onMounted(load)
onUnmounted(() => { alive = false; clearForm() })
</script>

<template>
  <section class="panel accounts" data-v2-accounts aria-labelledby="v2-accounts-title">
    <div class="panel-head">
      <h2 id="v2-accounts-title">{{ t('accounts.title') }}</h2>
      <span class="meta">{{ t('accounts.count', { n: users.length, a: activeCount }) }}</span>
      <button type="button" class="btn primary" :disabled="busy" :aria-expanded="showForm" aria-controls="v2-account-form" data-v2-account-add @click="toggleForm">
        {{ showForm ? t('accounts.closeForm') : t('accounts.add') }}
      </button>
    </div>
    <div class="panel-body intro">
      <Explain>
        <p>{{ t('accounts.note') }}</p>
        <p>{{ t('accounts.roleHelp') }}</p>
      </Explain>
    </div>

    <p v-if="errorCode" class="panel-body alert" role="alert" data-v2-account-error>{{ errorText }}
      <button v-if="loadFailed" type="button" class="btn" :disabled="busy" @click="refresh">{{ t('common.retry') }}</button>
    </p>
    <p v-if="message" class="panel-body ok" role="status" data-v2-account-message>{{ message }}</p>

    <form v-if="showForm" id="v2-account-form" ref="form" class="panel-body create" novalidate data-v2-account-form @submit.prevent="create">
      <h3>{{ t('accounts.createTitle') }}</h3>
      <p class="meta">{{ t('accounts.createNote') }}</p>
      <div class="grid">
        <div class="field-group">
          <label for="v2-new-username">{{ t('login.username') }}</label>
          <input id="v2-new-username" v-model="draft.username" class="field" name="new-username" autocomplete="off" autocapitalize="none" spellcheck="false" maxlength="150"
                 :disabled="busy" :aria-invalid="invalid('username')" aria-describedby="v2-new-username-msg" @input="delete serverFields.username" />
          <div id="v2-new-username-msg"><small v-if="!invalid('username')" class="hint">{{ t('login.usernameHint') }}</small>
            <small v-for="text in fieldErrors('username')" :key="text" class="error" data-v2-account-field-error="username">{{ text }}</small></div>
        </div>
        <div class="field-group">
          <label for="v2-new-role">{{ t('accounts.role') }}</label>
          <select id="v2-new-role" v-model="draft.role" class="field" :disabled="busy">
            <option v-for="role in roles" :key="role" :value="role">{{ t('header.roles.' + role) }}</option>
          </select>
        </div>
        <div class="field-group">
          <label for="v2-new-password">{{ t('accounts.initialPassword') }}</label>
          <div class="with-toggle">
            <input id="v2-new-password" v-model="draft.password" class="field" name="new-password" maxlength="512" :type="showPassword ? 'text' : 'password'" autocomplete="new-password"
                   :disabled="busy" :aria-invalid="invalid('password')" aria-describedby="v2-new-password-msg" @input="delete serverFields.password" />
            <button type="button" class="btn ghost toggle" :aria-pressed="showPassword" :aria-label="showPassword ? t('login.hide') : t('login.show')" :disabled="busy" @click="showPassword = !showPassword">
              <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path v-if="showPassword" d="m3 3 18 18"/></svg>
            </button>
          </div>
          <div id="v2-new-password-msg"><small v-if="!invalid('password')" class="hint">{{ t('login.passwordHint') }}</small>
            <small v-for="text in fieldErrors('password')" :key="text" class="error" data-v2-account-field-error="password">{{ text }}</small></div>
        </div>
        <div class="field-group">
          <label for="v2-new-confirm">{{ t('login.confirm') }}</label>
          <input id="v2-new-confirm" v-model="draft.confirm" class="field" name="new-password-confirm" maxlength="512" :type="showPassword ? 'text' : 'password'" autocomplete="new-password"
                 :disabled="busy" :aria-invalid="invalid('confirm')" aria-describedby="v2-new-confirm-msg" />
          <div id="v2-new-confirm-msg"><small v-for="text in fieldErrors('confirm')" :key="text" class="error" data-v2-account-field-error="confirm">{{ text }}</small></div>
        </div>
      </div>
      <div class="buttons">
        <button type="submit" class="btn primary" :disabled="busy" data-v2-account-create>{{ action === 'create' ? t('accounts.creating') : t('accounts.create') }}</button>
        <button type="button" class="btn ghost" :disabled="busy" @click="toggleForm">{{ t('login.cancel') }}</button>
      </div>
    </form>

    <div class="panel-body toolbar">
      <label class="search"><span class="sr-only">{{ t('accounts.search') }}</span>
        <input v-model="search" class="field" type="search" :placeholder="t('accounts.search')" data-v2-account-search />
      </label>
      <label><span class="sr-only">{{ t('accounts.status') }}</span>
        <select v-model="status" class="field" data-v2-account-filter>
          <option value="all">{{ t('accounts.all') }}</option><option value="active">{{ t('accounts.active') }}</option><option value="disabled">{{ t('accounts.disabled') }}</option>
        </select>
      </label>
      <button type="button" class="btn" :disabled="busy" @click="refresh">{{ t('accounts.refresh') }}</button>
      <span v-if="search || status !== 'all'" class="meta">{{ t('accounts.shown', { n: shown.length }) }}</span>
    </div>

    <p v-if="loading && !users.length" class="panel-body meta" role="status">{{ t('accounts.loading') }}</p>
    <p v-else-if="loadFailed && !users.length" class="panel-body meta">{{ t('accounts.loadFailed') }}</p>
    <p v-else-if="!shown.length" class="panel-body meta">{{ t('accounts.none') }}</p>
    <ul v-else class="rows">
      <li v-for="user in shown" :key="user.id" :class="{ off: !user.is_active }" :data-v2-account-row="user.username">
        <div class="main-row">
          <span class="who"><b>{{ user.username }}</b><small v-if="own(user)" class="tag">{{ t('accounts.you') }}</small></span>
          <span class="state" :class="{ active: user.is_active }"><span class="dot" aria-hidden="true"></span>{{ user.is_active ? t('accounts.active') : t('accounts.disabled') }}</span>
          <label class="role"><span class="sr-only">{{ t('accounts.roleOf', { name: user.username }) }}</span>
            <select v-model="drafts[user.id]" class="field" :disabled="busy || lastAdmin(user)" :data-v2-account-role="user.username"
                    :aria-describedby="lastAdmin(user) ? 'v2-last-admin-' + user.id : undefined" @change="pending = null">
              <option v-for="role in roles" :key="role" :value="role">{{ t('header.roles.' + role) }}</option>
            </select>
          </label>
          <span class="acts">
            <button type="button" class="btn" :disabled="busy || drafts[user.id] === user.role || lastAdmin(user)" :data-v2-account-save="user.username" @click="saveRole(user)">{{ t('accounts.saveRole') }}</button>
            <button type="button" class="btn" :disabled="busy" :aria-expanded="resetting === user.id" :data-v2-account-reset="user.username"
                    @click="resetting = resetting === user.id ? null : user.id; pending = null; message = ''">{{ t('password.reset') }}</button>
            <button type="button" class="btn" :class="{ danger: user.is_active }" :disabled="busy || lastAdmin(user)" :data-v2-account-toggle="user.username"
                    :aria-describedby="lastAdmin(user) ? 'v2-last-admin-' + user.id : undefined" @click="toggleActive(user)">{{ user.is_active ? t('accounts.disable') : t('accounts.enable') }}</button>
          </span>
        </div>
        <p v-if="lastAdmin(user)" :id="'v2-last-admin-' + user.id" class="meta protect" data-v2-last-admin>{{ t('accounts.lastAdmin') }}</p>
        <div v-if="resetting === user.id" class="confirm" data-v2-account-reset-form>
          <PasswordForm mode="reset" :user-id="user.id" :username="user.username"
                        @done="resetDone(user)" @cancel="resetting = null" />
        </div>
        <div v-if="pending?.user.id === user.id" class="confirm" role="group" :aria-label="t('accounts.confirmTitle')" data-v2-account-confirm>
          <p>{{ confirmText(user, pending.change) }}</p>
          <div class="buttons">
            <button type="button" class="btn primary" :disabled="busy" @click="update(user, pending!.change)">{{ t('accounts.confirm') }}</button>
            <button type="button" class="btn ghost" :disabled="busy" @click="pending = null; drafts[user.id] = user.role">{{ t('login.cancel') }}</button>
          </div>
        </div>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.accounts { grid-column: 1 / -1; }
.intro { display: grid; gap: 4px; }
.alert { color: var(--text); background: var(--alarm-high-soft); border-bottom: 1px solid var(--line); display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; }
.ok { background: var(--accent-soft); border-bottom: 1px solid var(--line); }
.create { display: grid; gap: 10px; background: var(--surface-2); border-bottom: 1px solid var(--line); }
.create h3 { font-size: var(--fs-h3); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 260px), 1fr)); gap: 12px 16px; }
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
.toolbar { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; border-bottom: 1px solid var(--line); }
.search { flex: 1 1 220px; }
.search .field { width: 100%; }
.rows { list-style: none; margin: 0; padding: 0; }
.rows li { padding: 10px 16px; border-bottom: 1px solid var(--line); display: grid; gap: 8px; }
.rows li.off .who b { color: var(--muted); }
.main-row { display: grid; grid-template-columns: minmax(120px, 1fr) 96px minmax(130px, 170px) auto; gap: 12px; align-items: center; }
.who { display: flex; align-items: center; gap: 8px; min-width: 0; overflow-wrap: anywhere; }
.who b { font-weight: 500; }
.tag { border: 1px solid var(--line-strong); border-radius: var(--radius-sm); padding: 0 6px; color: var(--text-2); }
.state { display: inline-flex; align-items: center; gap: 6px; font-size: var(--fs-meta); color: var(--muted); }
.dot { width: 8px; height: 8px; border-radius: 50%; border: 1.5px dashed var(--stale); }
.state.active { color: var(--text-2); }
.state.active .dot { border: 0; background: var(--accent); }
.role .field { width: 100%; }
.acts { display: flex; gap: 8px; justify-content: flex-end; flex-wrap: wrap; }
.btn.danger { color: var(--alarm-high); }
.protect { margin: 0; }
.confirm { display: grid; gap: 8px; background: var(--surface-2); border: 1px solid var(--line-strong); border-radius: var(--radius); padding: 10px 12px; }
.confirm p { margin: 0; }
@media (max-width: 640px) {
  .main-row { grid-template-columns: minmax(0, 1fr) auto; }
  .role, .acts { grid-column: 1 / -1; }
  .acts { justify-content: flex-start; }
  .acts .btn { min-height: 44px; }
}
</style>
