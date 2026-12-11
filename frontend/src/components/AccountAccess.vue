<script setup lang="ts">
import {computed,nextTick,onUnmounted,ref,watch} from 'vue'
import {ApiError,phrase,request} from '../workbench'
import {roleLabel,session as readSession,type Role,type Session} from '../runtime'
import type {AuthMode} from '../navigation'
import {authError} from './auth-copy'

const props=defineProps<{locale:string;session:Session|null}>()
const emit=defineEmits<{session:[value:Session];auth:[mode:AuthMode]}>()
const p=(zh:string,en:string,ru:string)=>phrase(props.locale,zh,en,ru)
interface Account{id:number;username:string;role:Role;is_active:boolean}
type Field='username'|'password'|'password-confirm'
type Changes={role?:Role;is_active?:boolean}
const roles:Role[]=['viewer','operator','admin']
const actor=computed(()=>props.session?.user)
const isAdmin=computed(()=>actor.value?.role==='admin')
const users=ref<Account[]>([]),loading=ref(false),action=ref(''),loadFailed=ref(false)
const busy=computed(()=>loading.value||Boolean(action.value))
const error=ref(''),message=ref(''),search=ref(''),statusFilter=ref('all')
const showCreate=ref(false),showPassword=ref(false),submitted=ref(false)
const userForm=ref({username:'',password:'',confirmation:'',role:'viewer' as Role})
const fieldErrors=ref<Partial<Record<Field,string[]>>>({})
const roleDrafts=ref<Record<number,Role>>({})
const confirmation=ref<{user:Account;changes:Changes}|null>(null)
const form=ref<HTMLFormElement|null>(null)
const activeCount=computed(()=>users.value.filter(user=>user.is_active).length)
const activeAdmins=computed(()=>users.value.filter(user=>user.is_active&&user.role==='admin').length)
const filteredUsers=computed(()=>users.value.filter(user=>(!search.value.trim()||user.username.toLocaleLowerCase().includes(search.value.trim().toLocaleLowerCase()))&&(statusFilter.value==='all'||user.is_active===(statusFilter.value==='active'))))
const avatar=computed(()=>Array.from(actor.value?.username??'?').slice(0,2).join('').toLocaleUpperCase())
const ownAccount=(user:Account)=>actor.value?.id===user.id||actor.value?.username===user.username
const lastAdmin=(user:Account)=>user.is_active&&user.role==='admin'&&activeAdmins.value===1
const grants=computed(()=>[
  {label:p('查看数据与实验','View data and experiments','Просмотр данных и опытов'),detail:p('浏览、回放、导出已有结果','Browse, replay and export existing results','Просмотр, воспроизведение и экспорт результатов'),allowed:true},
  {label:p('计算与复核','Calculations and reviews','Расчёты и проверки'),detail:p('提交计算、管理本人任务、记录复核','Submit calculations, manage own tasks and record reviews','Запуск расчётов, свои задачи и записи проверок'),allowed:actor.value?.role!=='viewer'},
  {label:p('系统管理','Administration','Администрирование'),detail:p('管理账号、全部任务、备份与审计','Manage accounts, all tasks, backups and audit','Пользователи, все задачи, копии и аудит'),allowed:isAdmin.value},
])
let alive=true,epoch=0
const controllers=new Set<AbortController>()
async function call<T>(path:string,body?:unknown){
  const controller=new AbortController();controllers.add(controller)
  try{return await request<T>(path,body,{signal:controller.signal})}finally{controllers.delete(controller)}
}
const errorText=computed(()=>{
  const labels:Record<string,[string,string,string]>={
    last_admin_required:['至少保留一名启用的管理员。请先指定其他管理员。','Keep at least one active administrator. Assign another administrator first.','Нужен хотя бы один активный администратор. Сначала назначьте другого.'],
    account_not_found:['账号已不存在，请刷新列表。','The account no longer exists. Refresh the list.','Учётная запись больше не существует. Обновите список.'],
    invalid_account_update:['账号变更未通过验证，请刷新列表后重试。','The account change was not accepted. Refresh the list and try again.','Изменение не принято. Обновите список и повторите попытку.'],
  }
  return labels[error.value]?phrase(props.locale,...labels[error.value]):authError(error.value,props.locale)
})
function captureError(value:unknown){error.value=value instanceof ApiError?value.code??'generic':'generic'}
function clearForm(){userForm.value={username:'',password:'',confirmation:'',role:'viewer'};fieldErrors.value={};showPassword.value=false;submitted.value=false}
function clearField(field:Field){delete fieldErrors.value[field]}
function fieldText(field:Field){return (fieldErrors.value[field]??[]).map(code=>authError(field==='password'&&code==='max_length'?'password_too_long':code,props.locale)).join(' ')}
async function focusError(){await nextTick();form.value?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()}
async function loadUsers(){
  if(!isAdmin.value)return
  const current=epoch;loading.value=true;loadFailed.value=false
  try{
    const result=await call<{users:Account[]}>('ops/users/')
    if(alive&&current===epoch){users.value=result.users;roleDrafts.value=Object.fromEntries(result.users.map(user=>[user.id,user.role]))}
  }catch(value){if(alive&&current===epoch){captureError(value);loadFailed.value=true}}
  finally{if(alive&&current===epoch)loading.value=false}
}
async function refresh(){if(busy.value)return;error.value='';message.value='';confirmation.value=null;await loadUsers()}
async function toggleCreate(){
  if(busy.value)return
  showCreate.value=!showCreate.value;clearForm();error.value='';message.value=''
  if(showCreate.value){
    await nextTick()
    form.value?.scrollIntoView({block:'start',behavior:'auto'})
    form.value?.querySelector<HTMLInputElement>('[name="new-username"]')?.focus({preventScroll:true})
  }
}
async function createUser(){
  if(busy.value||!isAdmin.value)return
  submitted.value=true;fieldErrors.value={};error.value='';message.value=''
  const username=userForm.value.username.normalize('NFKC').trim()
  if(!username)fieldErrors.value.username=['required']
  if(!userForm.value.password)fieldErrors.value.password=['required']
  else if(userForm.value.password.length<10)fieldErrors.value.password=['password_too_short']
  if(!userForm.value.confirmation)fieldErrors.value['password-confirm']=['required']
  else if(userForm.value.password!==userForm.value.confirmation)fieldErrors.value['password-confirm']=['password_mismatch']
  if(Object.keys(fieldErrors.value).length){await focusError();return}
  const current=epoch;action.value='create'
  try{
    await call('ops/users/',{username,password:userForm.value.password,role:userForm.value.role})
    if(!alive||current!==epoch)return
    clearForm();showCreate.value=false;search.value='';statusFilter.value='all'
    message.value=p(`已建立账号 ${username}。`,`Account ${username} created.`,`Учётная запись ${username} создана.`)
    await loadUsers()
  }catch(value){
    if(!alive||current!==epoch)return
    if(value instanceof ApiError&&value.fieldErrors){
      for(const field of ['username','password'] as const)if(value.fieldErrors[field])fieldErrors.value[field]=value.fieldErrors[field]
    }
    captureError(value)
  }finally{if(alive&&current===epoch){action.value='';if(Object.keys(fieldErrors.value).length)await focusError()}}
}
function saveRole(user:Account){
  const role=roleDrafts.value[user.id]
  if(busy.value||!role||role===user.role||lastAdmin(user))return
  if(role==='admin'||ownAccount(user)){confirmation.value={user,changes:{role}};return}
  void updateUser(user,{role})
}
function toggleStatus(user:Account){
  if(busy.value||lastAdmin(user))return
  if(user.is_active)confirmation.value={user,changes:{is_active:false}}
  else void updateUser(user,{is_active:true})
}
function confirmText(user:Account,changes:Changes){
  if(changes.is_active===false)return p(`停用 ${user.username} 后，该账号将无法继续访问。`,`Disabling ${user.username} removes access for this account.`,`После отключения ${user.username} потеряет доступ.`)
  if(changes.role==='admin')return p(`将 ${user.username} 设为管理员后，该账号可以管理其他账号、任务与备份。`,`Making ${user.username} an administrator grants account, task and backup management.`,`Администратор ${user.username} сможет управлять пользователями, задачами и копиями.`)
  return p('修改自己的角色后，你将离开账号管理。','After changing your own role, account administration will no longer be available.','После изменения своей роли управление пользователями станет недоступно.')
}
async function updateUser(user:Account,changes:Changes){
  if(busy.value||!isAdmin.value)return
  const current=epoch;action.value=`update:${user.id}`;error.value='';message.value=''
  try{
    await call(`ops/users/${user.id}/`,changes)
    if(!alive||current!==epoch)return
    confirmation.value=null
    const fresh=await readSession()
    if(!alive||current!==epoch)return
    if(fresh.user?.role==='admin')await loadUsers()
    if(!alive||current!==epoch)return
    message.value=p(`已更新 ${user.username} 的账号权限。`,`Access updated for ${user.username}.`,`Доступ для ${user.username} обновлён.`)
    emit('session',fresh)
  }catch(value){if(alive&&current===epoch)captureError(value)}
  finally{if(alive&&current===epoch)action.value=''}
}
async function signOut(){
  if(busy.value)return
  const current=epoch;action.value='logout';error.value='';message.value=''
  try{
    await call('ops/logout/',{})
    const fresh=await readSession()
    if(alive&&current===epoch){clearForm();users.value=[];emit('session',fresh)}
  }catch(value){if(alive&&current===epoch)captureError(value)}
  finally{if(alive&&current===epoch)action.value=''}
}
watch(()=>`${actor.value?.username??''}:${actor.value?.role??''}`,()=>{
  epoch++;controllers.forEach(controller=>controller.abort());users.value=[];roleDrafts.value={};action.value='';loading.value=false;error.value='';message.value='';confirmation.value=null;clearForm();showCreate.value=false
  void loadUsers()
},{immediate:true})
onUnmounted(()=>{alive=false;epoch++;controllers.forEach(controller=>controller.abort());clearForm()})
</script>

<template>
  <div class="account-access" data-account-access>
    <div v-if="error" class="account-notice error" role="alert" data-account-error>
      <div><b>{{p('操作未完成','Action incomplete','Действие не завершено')}}</b><p>{{errorText}}</p></div>
      <button v-if="loadFailed" class="quiet-button" :disabled="busy" @click="refresh">{{p('重新加载','Reload','Обновить')}}</button>
      <button v-if="error==='authentication_required'" class="quiet-button" @click="emit('auth','login')">{{p('重新登录','Sign in again','Войти снова')}}</button>
    </div>
    <p v-if="message" class="account-notice success" role="status" data-account-message>{{message}}</p>

    <article v-if="!actor" class="guest-access">
      <span class="account-avatar guest-avatar" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="12" cy="8" r="3.5"/><path d="M5 21v-3a7 7 0 0 1 14 0v3"/></svg></span>
      <div><span class="section-kicker">{{p('访客访问','GUEST ACCESS','ГОСТЕВОЙ ДОСТУП')}}</span><h3>{{p('登录后，使用分配给你的权限','Sign in to use your assigned access','Войдите для работы с вашими правами')}}</h3><p>{{p('当前可浏览与导出已有结果。运行计算、记录复核需要操作员或管理员账号。','You can browse and export existing results. Calculations and reviews require an operator or administrator account.','Доступны просмотр и экспорт результатов. Для расчётов и проверок нужны права оператора или администратора.')}}</p>
        <div class="account-buttons"><button class="primary-button" data-account-login @click="emit('auth','login')">{{p('登录账号','Sign in','Войти')}}</button><button class="text-button" data-account-register @click="emit('auth',session?.setup_required?'setup':'register')">{{session?.setup_required?p('设置首位管理员','Set up administrator','Создать администратора'):p('还没有账号？注册查看员','No account? Register as a viewer','Нет записи? Зарегистрироваться')}}</button></div>
      </div>
    </article>

    <template v-else>
      <article class="profile-card" data-account-profile>
        <div class="profile-identity"><span class="account-avatar" aria-hidden="true">{{avatar}}</span><div class="identity-text"><span class="section-kicker">{{p('我的账号','MY ACCOUNT','МОЯ УЧЁТНАЯ ЗАПИСЬ')}}</span><h3>{{actor.username}}</h3><div class="identity-meta"><span class="role-badge">{{roleLabel(actor.role,locale)}}</span><span class="signed-in"><i aria-hidden="true"/>{{p('已登录','Signed in','Вход выполнен')}}</span></div></div></div>
        <button class="quiet-button signout-button" :disabled="busy" data-auth-logout @click="signOut"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M10 4H5v16h5m5-12 4 4-4 4m-7-4h11"/></svg>{{p('退出登录','Sign out','Выйти')}}</button>
      </article>
      <section class="access-summary" aria-labelledby="current-access-title">
        <header class="section-heading"><div><h3 id="current-access-title">{{p('当前权限','Your access','Ваши права')}}</h3><p>{{p('操作身份会记录在任务与复核中。','Your identity is recorded with tasks and reviews.','Авторство сохраняется в задачах и проверках.')}}</p></div></header>
        <p v-if="actor.role==='viewer'" class="access-note"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v1"/></svg>{{p('新注册账号默认为查看员。如需运行计算或记录复核，请联系管理员分配操作员权限。','New registrations start as viewers. Ask an administrator for operator access to run calculations or record reviews.','Новые записи получают роль наблюдателя. Для расчётов и проверок попросите администратора назначить роль оператора.')}}</p>
        <details class="permission-details" data-account-permissions><summary>{{p('查看全部角色权限','Compare all roles','Сравнить роли')}}</summary><div class="permission-grid"><article v-for="grant in grants" :key="grant.label" :class="{unavailable:!grant.allowed}"><div class="permission-title"><span :class="['permission-indicator',{enabled:grant.allowed}]" aria-hidden="true">{{grant.allowed?'✓':'—'}}</span><h4>{{grant.label}}</h4></div><p>{{grant.detail}}</p><span class="permission-state">{{grant.allowed?p('已开放','Available','Доступно'):p('需要管理员分配权限','Ask an administrator for access','Права назначает администратор')}}</span></article></div><div class="role-comparison"><article v-for="role in roles" :key="role" :class="{current:role===actor.role}"><div><h4>{{roleLabel(role,locale)}}</h4><span v-if="role===actor.role">{{p('当前角色','Your role','Ваша роль')}}</span></div><p>{{role==='viewer'?p('查看、回放与导出已有结果。','View, replay and export existing results.','Просмотр, воспроизведение и экспорт результатов.'):role==='operator'?p('查看员权限，加上计算提交、本人任务管理与复核记录。','Viewer access, plus calculations, own task management and review records.','Права наблюдателя, запуск расчётов, свои задачи и записи проверок.'):p('操作员权限，加上账号、全部任务、备份与审计管理。','Operator access, plus accounts, all tasks, backups and audit.','Права оператора, управление пользователями, всеми задачами, копиями и аудитом.')}}</p></article></div></details>
      </section>

      <section v-if="isAdmin" class="directory" aria-labelledby="account-directory-title" data-account-directory>
        <header class="section-heading directory-heading"><div><h3 id="account-directory-title">{{p('账号管理','Account directory','Пользователи')}}</h3><p>{{p('注册账号先拥有查看权限，由你分配工作所需的角色。','Registered accounts start with viewing access. Assign the role needed for their work.','После регистрации доступен просмотр. Назначьте роль, необходимую для работы.')}}</p></div><button class="primary-button" :disabled="busy" :aria-expanded="showCreate" aria-controls="account-create-form" data-account-create-toggle @click="toggleCreate"><span aria-hidden="true">{{showCreate?'−':'+'}}</span>{{showCreate?p('收起表单','Close form','Закрыть форму'):p('新增账号','Add account','Добавить')}}</button></header>

        <form v-if="showCreate" id="account-create-form" ref="form" class="account-form" data-account-create-form novalidate @submit.prevent="createUser">
          <header><h4>{{p('建立新账号','Create an account','Новая учётная запись')}}</h4><p>{{p('填写初始凭据并分配角色。所有字段均为必填。','Set initial credentials and assign a role. All fields are required.','Задайте начальные данные и роль. Все поля обязательны.')}}</p></header>
          <div class="form-grid"><div class="account-field"><label for="account-new-username">{{p('用户名','Username','Имя пользователя')}}</label><input id="account-new-username" v-model="userForm.username" name="new-username" autocomplete="off" :disabled="busy" maxlength="150" :aria-invalid="Boolean(fieldErrors.username)" :aria-describedby="fieldErrors.username?'account-username-error':'account-username-hint'" @input="clearField('username')"><small id="account-username-hint">{{p('字母、数字及 @ . + - _，不含空格。','Letters, numbers and @ . + - _. No spaces.','Буквы, цифры и @ . + - _. Без пробелов.')}}</small><p v-if="fieldErrors.username" id="account-username-error" class="field-error" data-account-field-error="username">{{fieldText('username')}}</p></div>
            <div class="account-field"><label for="account-new-role">{{p('角色','Role','Роль')}}</label><select id="account-new-role" v-model="userForm.role" :disabled="busy"><option v-for="role in roles" :key="role" :value="role">{{roleLabel(role,locale)}}</option></select><small>{{p('按实际工作需要分配权限。','Assign access according to the work required.','Назначайте права согласно задачам пользователя.')}}</small></div>
            <div class="account-field"><label for="account-new-password">{{p('初始密码','Initial password','Начальный пароль')}}</label><div class="password-field"><input id="account-new-password" v-model="userForm.password" name="new-password" :type="showPassword?'text':'password'" autocomplete="new-password" :disabled="busy" maxlength="512" :aria-invalid="Boolean(fieldErrors.password)" :aria-describedby="fieldErrors.password?'account-password-error':'account-password-hint'" @input="clearField('password')"><button type="button" :disabled="busy" :aria-pressed="showPassword" :aria-label="showPassword?p('隐藏密码','Hide password','Скрыть пароль'):p('显示密码','Show password','Показать пароль')" data-account-password-toggle @click="showPassword=!showPassword"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M2 12s3.5-6 10-6 10 6 10 6-3.5 6-10 6S2 12 2 12Z"/><circle cx="12" cy="12" r="2.5"/><path v-if="showPassword" d="m3 3 18 18"/></svg></button></div><small id="account-password-hint">{{p('至少 10 位；避免常见密码、纯数字或与用户名相似。','At least 10 characters; avoid common, numeric or username-like passwords.','Не менее 10 символов. Избегайте частых паролей, только цифр или сходства с именем.')}}</small><p v-if="fieldErrors.password" id="account-password-error" class="field-error" data-account-field-error="password">{{fieldText('password')}}</p></div>
            <div class="account-field"><label for="account-new-password-confirm">{{p('确认初始密码','Confirm initial password','Подтвердите пароль')}}</label><input id="account-new-password-confirm" v-model="userForm.confirmation" name="new-password-confirm" :type="showPassword?'text':'password'" autocomplete="new-password" :disabled="busy" maxlength="512" :aria-invalid="Boolean(fieldErrors['password-confirm'])" :aria-describedby="fieldErrors['password-confirm']?'account-confirm-error':undefined" @input="clearField('password-confirm')"><p v-if="fieldErrors['password-confirm']" id="account-confirm-error" class="field-error" data-account-field-error="password-confirm">{{fieldText('password-confirm')}}</p></div></div>
          <footer class="account-buttons"><button type="submit" class="primary-button" :disabled="busy" data-account-create-submit>{{action==='create'?p('正在建立…','Creating…','Создание…'):p('建立账号','Create account','Создать')}}</button><button type="button" class="quiet-button" :disabled="busy" @click="toggleCreate">{{p('取消','Cancel','Отмена')}}</button></footer>
        </form>

        <div class="directory-toolbar"><label class="account-search"><span class="sr-only">{{p('搜索用户名','Search usernames','Поиск по имени')}}</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/></svg><input v-model="search" type="search" data-account-search :placeholder="p('搜索用户名','Search usernames','Найти пользователя')"></label><label class="status-filter"><span class="sr-only">{{p('账号状态','Account status','Статус записи')}}</span><select v-model="statusFilter" data-account-filter><option value="all">{{p('全部状态','All statuses','Все статусы')}}</option><option value="active">{{p('已启用','Active','Активные')}}</option><option value="disabled">{{p('已停用','Disabled','Отключённые')}}</option></select></label><button class="quiet-button refresh-button" :disabled="busy" @click="refresh">{{p('刷新','Refresh','Обновить')}}</button></div>
        <div class="directory-caption"><span>{{p(`${users.length} 个账号 · ${activeCount} 个启用`,`${users.length} accounts · ${activeCount} active`,`Записей: ${users.length} · Активных: ${activeCount}`)}}</span><span v-if="search||statusFilter!=='all'">{{p(`显示 ${filteredUsers.length} 个`,`${filteredUsers.length} shown`,`Показано: ${filteredUsers.length}`)}}</span></div>
        <p v-if="loading&&!users.length" class="directory-empty" role="status">{{p('正在加载账号…','Loading accounts…','Загрузка пользователей…')}}</p>
        <p v-else-if="!filteredUsers.length" class="directory-empty">{{loadFailed?p('账号列表加载失败，请重试。','Unable to load accounts. Please retry.','Не удалось загрузить список. Повторите попытку.'):p('没有符合条件的账号。','No accounts match these filters.','Нет записей по этим условиям.')}}</p>
        <div v-else class="account-list"><div class="directory-columns" aria-hidden="true"><span>{{p('账号','Account','Учётная запись')}}</span><span>{{p('状态','Status','Статус')}}</span><span>{{p('角色','Role','Роль')}}</span><span>{{p('操作','Actions','Действия')}}</span></div>
          <article v-for="user in filteredUsers" :key="user.id" class="account-row" :data-account-row="user.id"><div class="account-row-main"><div class="account-name"><b>{{user.username}}</b><span v-if="ownAccount(user)">{{p('你','You','Вы')}}</span></div><span :class="['account-state',{active:user.is_active}]"><i aria-hidden="true"/>{{user.is_active?p('已启用','Active','Активен'):p('已停用','Disabled','Отключён')}}</span><label class="role-select"><span class="sr-only">{{p(`${user.username} 的角色`,`Role for ${user.username}`,`Роль ${user.username}`)}}</span><select v-model="roleDrafts[user.id]" :data-account-role="user.id" :disabled="busy||lastAdmin(user)" :aria-describedby="lastAdmin(user)?`account-protection-${user.id}`:undefined" @change="confirmation=null"><option v-for="role in roles" :key="role" :value="role">{{roleLabel(role,locale)}}</option></select></label><div class="row-actions"><button class="quiet-button save-role" :data-account-save="user.id" :disabled="busy||roleDrafts[user.id]===user.role||lastAdmin(user)" @click="saveRole(user)">{{p('保存角色','Save role','Сохранить')}}</button><button :class="['text-button',{danger:user.is_active}]" :data-account-status="user.id" :disabled="busy||lastAdmin(user)" :aria-describedby="lastAdmin(user)?`account-protection-${user.id}`:undefined" @click="toggleStatus(user)">{{user.is_active?p('停用','Disable','Отключить'):p('启用','Enable','Включить')}}</button></div></div>
            <p v-if="lastAdmin(user)" :id="`account-protection-${user.id}`" class="row-note" data-account-protection>{{p('唯一启用的管理员。指定另一位管理员后，才可更改此角色或停用。','The only active administrator. Assign another before changing this role or disabling the account.','Единственный активный администратор. Сначала назначьте другого, затем меняйте роль или отключайте запись.')}}</p>
            <div v-if="confirmation?.user.id===user.id" class="row-confirmation" role="group" :aria-label="p('确认账号变更','Confirm account change','Подтвердить изменение')"><p>{{confirmText(user,confirmation.changes)}}</p><div class="account-buttons"><button class="quiet-button" :disabled="busy" :data-account-cancel="user.id" @click="confirmation=null">{{p('取消','Cancel','Отмена')}}</button><button class="primary-button" :disabled="busy" :data-account-confirm="user.id" @click="updateUser(user,confirmation!.changes)">{{p('确认变更','Confirm change','Подтвердить')}}</button></div></div>
          </article>
        </div>
      </section>
    </template>
  </div>
</template>

<style scoped>
.account-access{color:#e3e5e8;font-size:14px;line-height:1.6}.account-access *{min-width:0}.account-access h3,.account-access h4,.account-access p{margin:0}.account-access h3{font-size:18px;font-weight:600;line-height:1.45}.account-access h4{font-size:14px;font-weight:600;line-height:1.5}.account-access button,.account-access input,.account-access select{font:inherit}.account-access .quiet-button,.account-access .primary-button{font-size:13px;min-height:40px;padding:8px 14px}.account-access button:disabled{cursor:not-allowed}.account-access input,.account-access select{width:100%;min-height:44px;border:1px solid #4b4d51;border-radius:6px;background:#16181c;color:#ebecef;padding:10px 12px}.account-access input::placeholder{color:#949699}.account-access input:focus,.account-access select:focus{border-color:#6995d7;outline:2px solid #6995d740;outline-offset:1px}.account-access [aria-invalid=true]{border-color:#ef9a92}.account-access input:disabled,.account-access select:disabled{opacity:.58}.account-access svg{width:20px;height:20px;flex-shrink:0}.section-kicker{display:block;color:#a1a3a7;font-size:var(--fs-meta);letter-spacing:.1em;margin-bottom:5px}.profile-card{display:flex;gap:24px;align-items:center;justify-content:space-between;background:#222427;border:1px solid #494b4e;border-radius:10px;padding:24px}.profile-identity{display:flex;align-items:center;gap:18px;min-width:0}.account-avatar{width:56px;height:56px;flex-shrink:0;border-radius:14px;display:grid;place-items:center;background:#203048;border:1px solid #415777;color:#a0c0ef;font-size:19px;font-weight:600;letter-spacing:.03em}.identity-text h3{font-size:23px;overflow-wrap:anywhere;color:#f2f3f5}.identity-meta{display:flex;align-items:center;flex-wrap:wrap;gap:12px;margin-top:9px;font-size:var(--fs-meta)}.role-badge{border:1px solid #425571;border-radius:5px;padding:2px 9px;color:#d2d4d8;background:#303236}.signed-in{display:inline-flex;gap:7px;align-items:center;color:#b4b6ba}.signed-in i,.account-state i{width:6px;height:6px;border-radius:50%;background:#729ad7;flex-shrink:0}.signout-button{flex-shrink:0}.account-access .signout-button svg{width:17px;height:17px}.access-summary{margin:26px 0}.section-heading{display:flex;align-items:flex-start;justify-content:space-between;gap:20px;margin-bottom:16px}.section-heading p{font-size:13px;color:#a8aaae;max-width:700px;margin-top:5px}.permission-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.permission-grid article{border:1px solid #424448;border-radius:8px;padding:17px;background:#1e2024}.permission-grid article.unavailable{background:#1a1c20;border-color:#383a3e}.permission-title{display:flex;align-items:center;gap:9px;margin-bottom:9px}.permission-indicator{width:21px;height:21px;border:1px solid #4f5154;border-radius:50%;display:grid;place-items:center;color:#9b9da0;font-size:var(--fs-meta);flex-shrink:0}.permission-indicator.enabled{color:#8aace0;background:#243349;border-color:#3a4e6b}.permission-grid p{font-size:var(--fs-meta);color:#aaacb0;line-height:1.7}.permission-state{display:block;color:#8eacd8;font-size:var(--fs-meta);margin-top:13px}.unavailable .permission-state{color:#9d9fa3}.access-note{display:flex;align-items:flex-start;gap:9px;margin-top:15px!important;font-size:13px;color:#bbbdc0}.access-note svg{width:17px;height:17px;margin-top:2px}.permission-details{margin-top:18px}.permission-details summary{font-size:13px;color:#9bb0cf;cursor:pointer;min-height:34px;align-content:center}.role-comparison{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;padding:12px 0 0}.role-comparison article{padding:15px;border:1px solid #3e4044;border-radius:7px}.role-comparison article.current{border-color:#52627b}.role-comparison article>div{display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap}.role-comparison article>div span{font-size:var(--fs-meta);color:#8aaada}.role-comparison p{font-size:var(--fs-meta);color:#adafb2;line-height:1.7;margin-top:7px}.directory{border-top:1px solid #3f4144;padding-top:25px}.directory-heading .primary-button{flex-shrink:0}.directory-heading .primary-button>span{font-size:20px;font-weight:400;line-height:1}.directory-toolbar{display:flex;gap:10px;align-items:center;background:#1d1f23;padding:12px;border:1px solid #3f4144;border-radius:8px 8px 0 0}.account-search{position:relative;flex:1}.account-search svg{position:absolute;left:12px;top:13px;width:18px;height:18px;color:#9ea0a3}.account-search input{padding-left:39px}.status-filter{width:160px;flex-shrink:0}.refresh-button{flex-shrink:0}.directory-caption{display:flex;justify-content:space-between;gap:12px;font-size:var(--fs-meta);color:#a0a2a6;padding:11px 13px;border-left:1px solid #3f4144;border-right:1px solid #3f4144;background:#1c1e21}.account-list{border:1px solid #3f4144;border-radius:0 0 8px 8px;overflow:hidden}.directory-columns,.account-row-main{display:grid;grid-template-columns:minmax(140px,1fr) 92px minmax(140px,180px) minmax(190px,auto);gap:18px;align-items:center}.directory-columns{font-size:var(--fs-meta);color:#a2a4a7;background:#242629;padding:11px 15px}.account-row{padding:15px;border-top:1px solid #3b3d41;background:#1c1e21}.account-row:first-of-type{border-top:0}.account-row:hover{background:#222428}.account-name{display:flex;align-items:center;gap:9px;flex-wrap:wrap}.account-name b{font-size:14px;font-weight:500;overflow-wrap:anywhere}.account-name>span{font-size:var(--fs-meta);color:#b2b4b7;border:1px solid #4e5053;border-radius:4px;padding:0 5px}.account-state{display:flex;gap:6px;align-items:center;font-size:var(--fs-meta);color:#aaacaf}.account-state i{background:#7f8185}.account-state.active{color:#a2b8d9}.account-state.active i{background:#729ad7}.role-select select{font-size:13px;min-height:40px;padding:8px 10px}.row-actions{display:flex;align-items:center;justify-content:flex-end;gap:12px}.account-access .save-role{font-size:var(--fs-meta);padding:7px 11px;min-height:38px}.text-button{color:#8daedf;background:none;border:0;padding:8px 0;min-height:40px;cursor:pointer;text-align:left;font-size:13px!important}.text-button:hover:not(:disabled){color:#c7dcfc;text-decoration:underline}.text-button.danger{color:#e2aca5}.text-button.danger:hover:not(:disabled){color:#ffd3cb}.row-note{color:#b2b4b7;font-size:var(--fs-meta);border-top:1px dashed #3e4044;padding-top:10px;margin-top:12px!important}.row-confirmation{display:flex;gap:18px;align-items:center;justify-content:space-between;background:#292b2f;border:1px solid #545f70;border-radius:6px;padding:14px;margin-top:13px}.row-confirmation p{font-size:13px;max-width:580px;color:#d0d2d6}.row-confirmation .account-buttons{flex-shrink:0}.account-buttons{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.account-form{padding:22px;background:#222428;border:1px solid #585a5e;border-radius:9px;margin:0 0 18px}.account-form>header p{color:#aeb0b4;font-size:13px;margin-top:5px}.form-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:20px 24px;margin-top:21px}.account-field{display:flex;flex-direction:column;gap:7px}.account-field label{font-size:13px;color:#dadcdf}.account-field small{font-size:var(--fs-meta);color:#afb1b4;line-height:1.6}.account-access .field-error{font-size:var(--fs-meta);color:#ffb7ad;line-height:1.65}.account-form footer{border-top:1px solid #47494d;margin-top:22px;padding-top:18px}.password-field{position:relative}.password-field input{padding-right:46px}.password-field button{position:absolute;inset:1px 1px 1px auto;width:42px;display:grid;place-items:center;background:transparent;border:0;color:#babcbf;border-radius:5px}.password-field button:hover{background:#36383c}.account-notice{padding:14px 17px;border-radius:7px;margin-bottom:18px!important;display:flex;align-items:flex-start;justify-content:space-between;gap:16px;overflow-wrap:anywhere;font-size:13px}.account-notice.error{background:#3f282e;border:1px solid #7d535e;color:#ffcbc4}.account-notice.error p{margin-top:4px;color:#e5bab7;font-size:13px}.account-notice.success{background:#152338;border:1px solid #3c4f6c;color:#bcd1f0}.directory-empty{padding:26px 18px;text-align:center;border:1px solid #414346;border-radius:0 0 8px 8px;font-size:13px;color:#bdbfc3}.guest-access{padding:28px;background:#212326;border:1px solid #4e5054;border-radius:10px;display:flex;gap:22px;align-items:flex-start;max-width:860px}.guest-access h3{margin:2px 0 12px}.guest-access p{font-size:14px;line-height:1.8;color:#bcbec2;max-width:650px}.guest-access .account-buttons{margin-top:22px}.guest-avatar svg{width:27px;height:27px}.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap}
@media(min-width:681px){.profile-card{padding:16px 24px}.access-summary{margin:15px 0}.section-heading{margin-bottom:12px}.permission-grid article{padding:12px 17px}.permission-state{margin-top:5px}.permission-details{margin-top:8px}.directory{padding-top:17px}.directory-toolbar{padding:10px 12px}.directory-caption{padding:8px 13px}}
@media(max-width:850px){.directory-columns,.account-row-main{grid-template-columns:minmax(110px,1fr) 78px minmax(120px,145px) minmax(160px,auto);gap:10px}.row-actions{gap:10px}.row-confirmation{align-items:flex-start;flex-direction:column}.permission-grid{gap:8px}.permission-grid article{padding:14px}}
@media(max-width:680px){.profile-card{padding:19px;align-items:flex-start;gap:16px;flex-wrap:wrap}.profile-identity{gap:13px;width:100%}.account-avatar{width:48px;height:48px;border-radius:12px;font-size:17px}.identity-text h3{font-size:21px}.signout-button{margin-left:61px}.permission-grid,.role-comparison{grid-template-columns:1fr}.permission-grid article{padding:16px}.permission-grid p{font-size:13px}.permission-state{margin-top:9px}.directory-heading{flex-direction:column;gap:13px}.directory-toolbar{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:9px;padding:10px}.account-search{grid-column:1/-1}.status-filter{width:auto}.directory-columns{display:none}.account-row-main{grid-template-columns:minmax(0,1fr) auto;gap:13px 12px}.account-name{grid-column:1}.account-state{grid-column:2;justify-content:flex-end}.role-select{grid-column:1/-1}.row-actions{grid-column:1/-1;justify-content:flex-start;gap:20px}.account-access .save-role{font-size:13px}.row-note{font-size:var(--fs-meta)}.account-form{padding:18px 15px}.form-grid{grid-template-columns:1fr;gap:20px}.row-confirmation{padding:12px}.row-confirmation .account-buttons{width:100%;justify-content:flex-end}.guest-access{padding:21px;flex-direction:column;gap:18px}.guest-access .account-buttons{align-items:flex-start;flex-direction:column;gap:7px}.account-notice{flex-direction:column;gap:10px}}
</style>
