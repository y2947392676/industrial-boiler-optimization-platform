<script setup lang="ts">
import {computed,nextTick,onBeforeUnmount,ref,useId,watch} from 'vue'
import {ApiError,request,language} from '../workbench'
import {parseSession,type Session} from '../runtime'
import {authCopy,authError} from './auth-copy'
import Icon from './AppIcon.vue'

type Mode='login'|'register'|'setup'
type Field='username'|'password'|'password-confirm'
const props=defineProps<{mode:Mode;session:Session|null;sessionLoading:boolean;sessionError:string;locale:string}>()
const emit=defineEmits<{authenticated:[session:Session];navigate:[mode:Mode];guest:[];retry:[];language:[locale:string]}>()
const c=computed(()=>authCopy(props.locale)),creating=computed(()=>props.mode!=='login')
const username=ref(''),password=ref(''),confirmation=ref(''),showPassword=ref(false),showConfirmation=ref(false),capsLock=ref(false),busy=ref(false),submitted=ref(false)
const touched=ref<Record<Field,boolean>>({username:false,password:false,'password-confirm':false})
const serverFields=ref<Record<string,string[]>>({}),errorCode=ref(''),retryAfter=ref<number|null>(null)
const usernameInput=ref<HTMLInputElement|null>(null),passwordInput=ref<HTMLInputElement|null>(null),confirmInput=ref<HTMLInputElement|null>(null),errorBox=ref<HTMLElement|null>(null)
const uid='auth-'+useId().replace(/[^a-z0-9]/gi,'')
let generation=0,controller:AbortController|null=null
const blocked=computed(()=>busy.value||props.sessionLoading||!props.session||!!props.sessionError)
const title=computed(()=>props.mode==='login'?c.value.loginTitle:props.mode==='register'?c.value.registerTitle:c.value.setupTitle)
const intro=computed(()=>props.mode==='login'?c.value.loginIntro:props.mode==='register'?c.value.registerIntro:c.value.setupIntro)
const submitLabel=computed(()=>busy.value?c.value.submitting:props.mode==='login'?c.value.loginSubmit:props.mode==='register'?c.value.registerSubmit:c.value.setupSubmit)
const needsSetup=computed(()=>props.session?.setup_required&&props.mode!=='setup')
const setupComplete=computed(()=>props.mode==='setup'&&props.session&&!props.session.setup_required&&!props.session.user)
const isSessionIssue=computed(()=>['csrf_failed','already_authenticated','request_timeout'].includes(errorCode.value))
const confirmationMatches=computed(()=>creating.value&&confirmation.value.length>0&&confirmation.value===password.value)
function errors(field:Field):string[]{
  const codes=(serverFields.value[field]??[]).map(code=>field==='password'&&code==='max_length'?'password_too_long':code)
  if(submitted.value||touched.value[field]||(field==='password-confirm'&&confirmation.value.length>0)){
    const value=field==='username'?username.value.trim():field==='password'?password.value:confirmation.value
    if(!value&&submitted.value)codes.push('required')
    else if(value&&field==='password'&&creating.value&&value.length<10)codes.push('password_too_short')
    else if(value&&field==='password-confirm'&&value!==password.value)codes.push('password_mismatch')
  }
  return [...new Set(codes)].map(code=>authError(code,props.locale))
}
function edited(field:Field){delete serverFields.value[field];errorCode.value='';retryAfter.value=null}
function checkCaps(event:KeyboardEvent){capsLock.value=event.getModifierState('CapsLock')}
function navigate(mode:Mode){if(!busy.value)emit('navigate',mode)}
function retry(){errorCode.value='';retryAfter.value=null;emit('retry')}
async function focusError(){await nextTick();const first:Field|undefined=(['username','password',...(creating.value?['password-confirm']:[])] as Field[]).find(field=>errors(field).length>0);if(first==='username')usernameInput.value?.focus();else if(first==='password')passwordInput.value?.focus();else if(first==='password-confirm')confirmInput.value?.focus();else errorBox.value?.focus()}
async function submit(){
  if(blocked.value||props.session?.user||needsSetup.value||setupComplete.value)return
  submitted.value=true;serverFields.value={};errorCode.value='';retryAfter.value=null
  if(errors('username').length||errors('password').length||(creating.value&&errors('password-confirm').length)){await focusError();return}
  const current=++generation;busy.value=true;controller=new AbortController()
  try{
    // Confirmation is local validation; the server accepts only username and password.
    const result=parseSession(await request<unknown>(`ops/${props.mode}/`,{username:username.value.trim(),password:password.value},{signal:controller.signal}))
    if(current!==generation)return
    if(!result.user)throw new Error('No authenticated user in response')
    password.value='';confirmation.value='';emit('authenticated',result)
  }catch(error){
    if(current!==generation)return
    if(error instanceof ApiError){
      errorCode.value=error.code??'generic'
      if(error.fieldErrors)for(const field of ['username','password']){const codes=error.fieldErrors[field];if(Array.isArray(codes))serverFields.value[field]=codes.filter((code):code is string=>typeof code==='string')}
      if(typeof error.retryAfterSeconds==='number'&&Number.isFinite(error.retryAfterSeconds))retryAfter.value=Math.max(1,Math.ceil(error.retryAfterSeconds))
    }else errorCode.value='generic'
    busy.value=false
    await focusError()
  }finally{if(current===generation){busy.value=false;controller=null}}
}
watch(()=>props.mode,async()=>{generation++;controller?.abort();controller=null;busy.value=false;password.value='';confirmation.value='';showPassword.value=false;showConfirmation.value=false;capsLock.value=false;submitted.value=false;serverFields.value={};errorCode.value='';retryAfter.value=null;touched.value={username:false,password:false,'password-confirm':false};await nextTick();usernameInput.value?.focus()})
onBeforeUnmount(()=>{generation++;controller?.abort();password.value='';confirmation.value=''})
</script>

<template>
  <main class="auth-page" data-auth-page :data-auth-mode="mode" :lang="language(locale)">
    <header class="auth-topbar">
      <div class="auth-brand"><strong>STEAM<span>LAB</span></strong><span class="auth-brand-divider"></span><span class="auth-product">{{c.product}}</span></div>
      <div class="auth-languages" :aria-label="c.language"><Icon name="globe" :size="17"/><button v-for="item in [{key:'zh',label:'中文'},{key:'en',label:'EN'},{key:'ru',label:'RU'}]" :key="item.key" :data-auth-language="item.key" :lang="item.key" :aria-pressed="language(locale)===item.key" :class="{selected:language(locale)===item.key}" @click="emit('language',item.key)">{{item.label}}</button></div>
    </header>

    <div class="auth-layout">
      <aside class="auth-context" :aria-label="c.product">
        <div class="auth-context-head"><span class="auth-eyebrow">{{c.workspace}}</span><h1>{{c.headline}}</h1><p>{{c.intro}}</p></div>
        <ol class="auth-modules">
          <li><Icon name="data" :size="20"/><div><b>{{c.featureOne}}</b><p>{{c.featureOneDetail}}</p></div></li>
          <li><Icon name="control" :size="20"/><div><b>{{c.featureTwo}}</b><p>{{c.featureTwoDetail}}</p></div></li>
          <li><Icon name="experiments" :size="20"/><div><b>{{c.featureThree}}</b><p>{{c.featureThreeDetail}}</p></div></li>
        </ol>
        <div class="auth-environment"><span>{{c.environment}}</span><strong>{{c.environmentName}}</strong><p>{{c.boundary}}</p></div>
      </aside>

      <section class="auth-entry" :aria-label="title">
        <div class="auth-card">
          <div v-if="session?.user" class="auth-gate" data-auth-signed-in>
            <div class="auth-symbol"><Icon name="check" :size="22"/></div><h2>{{c.signedIn}}</h2><strong class="auth-account-name">{{session.user.username}}</strong><p>{{c.signedInIntro}}</p><button class="auth-submit" data-auth-return @click="emit('authenticated',session)">{{c.returnWorkspace}}<Icon name="arrow" :size="18"/></button>
          </div>
          <template v-else>
            <div v-if="needsSetup" class="auth-gate" data-auth-setup-required>
              <span class="auth-kicker">{{c.firstUse}}</span><h2>{{c.setupTitle}}</h2><p>{{c.firstUseIntro}}</p>
              <div class="auth-access-note"><Icon name="info" :size="18"/><p>{{c.setupIntro}}</p></div>
              <button class="auth-submit" data-auth-navigate="setup" :disabled="blocked" @click="navigate('setup')">{{c.setup}}<Icon name="arrow" :size="18"/></button>
            </div>
            <div v-else-if="setupComplete" class="auth-gate" data-auth-setup-complete>
              <span class="auth-kicker">STEAMLAB</span><h2>{{c.setupComplete}}</h2><p>{{c.setupCompleteIntro}}</p><button class="auth-submit" data-auth-navigate="login" @click="navigate('login')">{{c.backToLogin}}<Icon name="arrow" :size="18"/></button>
            </div>
            <template v-else>
              <button v-if="mode!=='login'" class="auth-back" data-auth-navigate="login" :disabled="busy" @click="navigate('login')"><span aria-hidden="true">←</span> {{c.backToLogin}}</button>
              <div class="auth-card-heading"><span class="auth-kicker">{{mode==='login'?c.access:mode==='register'?c.viewerAccess:c.firstUse}}</span><h2>{{title}}</h2><p>{{intro}}</p></div>
              <div v-if="mode==='register'" class="auth-access-note" data-auth-viewer-note><Icon name="info" :size="18"/><p>{{c.viewerNote}}</p></div>
            <form data-auth-form novalidate :aria-busy="busy" @submit.prevent="submit">
              <div class="auth-field"><label :for="uid+'-username'">{{c.username}}</label><div class="auth-input-wrap" :class="{invalid:errors('username').length}"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8" r="3.5"/><path d="M5 21v-3a7 7 0 0 1 14 0v3"/></svg><input :id="uid+'-username'" ref="usernameInput" v-model="username" name="username" autocomplete="username" autocapitalize="none" spellcheck="false" maxlength="150" :disabled="blocked" :placeholder="c.usernamePlaceholder" :aria-invalid="errors('username').length>0" :aria-describedby="uid+'-username-messages'" @input="edited('username')" @blur="touched.username=true"/></div><div :id="uid+'-username-messages'"><p v-if="creating&&!errors('username').length" class="auth-field-hint">{{c.usernameHint}}</p><p v-for="error in errors('username')" :key="error" class="auth-field-error" data-auth-field-error="username">{{error}}</p></div></div>
              <div class="auth-field"><label :for="uid+'-password'">{{c.password}}</label><div class="auth-input-wrap" :class="{invalid:errors('password').length}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5z"/></svg><input :id="uid+'-password'" ref="passwordInput" v-model="password" name="password" maxlength="512" :type="showPassword?'text':'password'" :autocomplete="creating?'new-password':'current-password'" :disabled="blocked" :placeholder="creating?c.newPasswordPlaceholder:c.passwordPlaceholder" :aria-invalid="errors('password').length>0" :aria-describedby="uid+'-password-messages'" @input="edited('password')" @blur="touched.password=true;capsLock=false" @keydown="checkCaps" @keyup="checkCaps"/><button type="button" data-auth-password-toggle :disabled="blocked" :aria-label="showPassword?c.hidePassword:c.showPassword" :aria-pressed="showPassword" @pointerdown.prevent @click="showPassword=!showPassword"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path v-if="showPassword" d="m3 3 18 18"/></svg></button></div><div :id="uid+'-password-messages'"><p v-if="creating&&!errors('password').length" class="auth-field-hint">{{c.passwordHint}}</p><p v-for="error in errors('password')" :key="error" class="auth-field-error" data-auth-field-error="password">{{error}}</p><p v-if="capsLock" class="auth-caps" role="status">⇪ {{c.caps}}</p></div></div>
              <div v-if="creating" class="auth-field"><label :for="uid+'-confirm'">{{c.confirm}}</label><div class="auth-input-wrap" :class="{invalid:errors('password-confirm').length,matched:confirmationMatches}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 10V7a5 5 0 0 1 10 0v3M5 10h14v11H5z"/></svg><input :id="uid+'-confirm'" ref="confirmInput" v-model="confirmation" name="password-confirm" maxlength="512" :type="showConfirmation?'text':'password'" autocomplete="new-password" :disabled="blocked" :placeholder="c.confirmPlaceholder" :aria-invalid="errors('password-confirm').length>0" :aria-describedby="uid+'-confirm-messages'" @input="edited('password-confirm')" @blur="touched['password-confirm']=true;capsLock=false" @keydown="checkCaps" @keyup="checkCaps"/><button type="button" data-auth-confirm-toggle :disabled="blocked" :aria-label="showConfirmation?c.hideConfirm:c.showConfirm" :aria-pressed="showConfirmation" @pointerdown.prevent @click="showConfirmation=!showConfirmation"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path v-if="showConfirmation" d="m3 3 18 18"/></svg></button></div><div :id="uid+'-confirm-messages'" aria-live="polite"><p v-for="error in errors('password-confirm')" :key="error" class="auth-field-error" data-auth-field-error="password-confirm">{{error}}</p><p v-if="confirmationMatches&&!errors('password-confirm').length" class="auth-match">✓ {{c.matched}}</p></div></div>
              <div v-if="errorCode" ref="errorBox" class="auth-error" data-auth-error role="alert" tabindex="-1"><b>{{c.errorTitle}}</b><p>{{authError(errorCode,locale)}}</p><p v-if="retryAfter">{{c.retryAfter}} · {{retryAfter}} {{c.seconds}}</p><button v-if="isSessionIssue" type="button" data-auth-retry :disabled="busy||sessionLoading" @click="retry">{{c.sessionRetry}} →</button><button v-if="errorCode==='setup_required'" type="button" data-auth-navigate="setup" @click="navigate('setup')">{{c.setup}} →</button><button v-if="errorCode==='setup_already_completed'" type="button" data-auth-navigate="login" @click="navigate('login');emit('retry')">{{c.backToLogin}} →</button></div>
              <button class="auth-submit" data-auth-submit type="submit" :disabled="blocked"><span v-if="busy" class="auth-spinner" aria-hidden="true"></span>{{submitLabel}}<Icon v-if="!busy" name="arrow" :size="18"/></button>
            </form>
              <p class="auth-switch">{{mode==='login'?c.noAccount:c.haveAccount}} <button :data-auth-navigate="mode==='login'?'register':'login'" :disabled="busy" @click="navigate(mode==='login'?'register':'login')">{{mode==='login'?c.register:c.login}}</button></p>
              <details v-if="mode==='login'" class="auth-help" data-auth-help><summary>{{c.helpTitle}}</summary><p>{{c.helpBody}}</p></details>
            </template>
            <div v-if="sessionLoading" class="auth-connection" role="status"><span class="auth-spinner" aria-hidden="true"></span>{{c.checking}}</div>
            <div v-else-if="sessionError" class="auth-error" data-auth-session-error role="alert"><p>{{c.serviceError}}</p><button data-auth-retry @click="retry">{{c.retry}} →</button></div>
            <div class="auth-guest"><button data-auth-guest :disabled="busy" @click="emit('guest')">{{c.guest}}<Icon name="arrow" :size="16"/></button><p>{{c.guestHint}}</p></div>
          </template>
        </div>
      </section>
    </div>
    <footer class="auth-footer"><span>STEAMLAB</span><p>{{c.accountBoundary}}</p></footer>
  </main>
</template>

<style scoped>
.auth-page,.auth-page *{box-sizing:border-box}.auth-page :where(h1,h2,h3,p,ol){margin:0}.auth-page :where(button){border:0;background:none;color:inherit;font:inherit}.auth-page button{cursor:pointer}.auth-page button:disabled{cursor:default;opacity:.5}.auth-page button:focus-visible,.auth-page summary:focus-visible{outline:2px solid #08387f;outline-offset:4px}
.auth-page{min-height:100svh;display:flex;flex-direction:column;background:#f1f4f6;color:#292b2f;font-family:var(--font-sans);color-scheme:light;-webkit-font-smoothing:antialiased}
.auth-topbar{height:82px;flex-shrink:0;display:flex;align-items:center;justify-content:space-between;gap:20px;max-width:1280px;width:100%;margin:0 auto;padding:0 48px}.auth-brand{display:flex;align-items:center;gap:19px;min-width:0}.auth-brand strong{font-size:22px;letter-spacing:-.7px;color:#26282c;white-space:nowrap}.auth-brand strong span{color:#08377e;font-weight:500}.auth-brand-divider{width:1px;height:20px;background:#d4d5d8}.auth-product{font-size:var(--fs-meta);color:#636569}.auth-languages{display:flex;align-items:center;gap:3px;color:#696b6e;flex-shrink:0}.auth-languages>svg{margin-right:8px}.auth-languages button{min-height:36px;min-width:35px;border-radius:5px;padding:6px 8px;font-size:var(--fs-meta)}.auth-languages button:hover{background:#e8e9eb}.auth-languages button.selected{background:#e4e5e7;color:#092f69;font-weight:600}
.auth-layout{width:calc(100% - 80px);max-width:980px;display:grid;grid-template-columns:320px minmax(0,1fr);margin:auto;align-items:stretch;background:#fff;border:1px solid #e0e1e3;border-radius:14px;box-shadow:0 15px 45px #26282c09;overflow:hidden}.auth-context{display:flex;flex-direction:column;min-width:0;padding:42px 34px 32px;background:#212327;color:#ecedee}.auth-eyebrow{font-size:var(--fs-meta);letter-spacing:.13em;color:#8da3c5;font-weight:600}.auth-context h1{font-size:29px;line-height:1.5;letter-spacing:-.02em;font-weight:600;margin-top:17px;white-space:pre-line}.auth-context-head>p{font-size:13px;line-height:1.9;color:#bdbfc3;margin-top:16px}.auth-modules{list-style:none;padding:0;margin:35px 0!important}.auth-modules li{display:flex;gap:14px;padding:19px 0;border-top:1px solid #3d3f43}.auth-modules svg{color:#84a2cf;margin-top:3px;flex-shrink:0}.auth-modules b{display:block;font-size:13px;line-height:1.5;font-weight:500;color:#e3e4e7}.auth-modules p{font-size:var(--fs-meta);line-height:1.75;color:#b2b4b7;margin-top:5px}.auth-environment{margin-top:auto;padding-top:24px;border-top:1px solid #3d3f43}.auth-environment>span{display:block;font-size:var(--fs-meta);color:#aeb0b4;margin-bottom:9px}.auth-environment strong{font-size:13px;font-weight:500;color:#dddfe2}.auth-environment p{font-size:var(--fs-meta);color:#afb1b5;line-height:1.65;margin-top:7px}
.auth-entry{display:flex;align-items:center;min-width:0;padding:42px 54px}.auth-card{width:100%;max-width:420px;margin:0 auto}.auth-kicker{display:block;color:#08367a;font-size:var(--fs-meta);font-weight:600;letter-spacing:.08em;line-height:1.5;margin-bottom:10px}.auth-card h2{font-size:28px;line-height:1.4;font-weight:600;letter-spacing:-.035em;color:#282a2d;overflow-wrap:anywhere}.auth-card-heading{margin-bottom:28px}.auth-card-heading>p,.auth-gate>p{font-size:13px;color:#6e7073;line-height:1.8;margin-top:10px}.auth-gate{padding-block:14px}.auth-symbol{width:42px;height:42px;border:1px solid #c5d1e3;border-radius:10px;display:grid;place-items:center;color:#083477;background:#f1f2f3;margin-bottom:20px}.auth-account-name{display:block;margin-top:15px;font-size:18px;color:#08367a;overflow-wrap:anywhere}.auth-access-note{display:flex;align-items:flex-start;gap:10px;background:#f2f3f4;border:1px solid #e1e2e5;border-radius:6px;padding:11px 12px;margin-bottom:23px;color:#455164}.auth-access-note svg{flex-shrink:0;color:#315385;margin-top:1px}.auth-access-note p{font-size:var(--fs-meta);line-height:1.75}.auth-gate .auth-access-note{margin-top:22px}
.auth-field{margin-bottom:18px}.auth-field>label{display:block;font-size:13px;font-weight:600;line-height:1.6;margin-bottom:7px;color:#44464a}.auth-input-wrap{display:flex;align-items:center;min-height:47px;border:1px solid #ced0d3;border-radius:6px;background:#fff;padding-left:13px;gap:9px;transition:box-shadow .15s,border-color .15s}.auth-input-wrap:focus-within{border-color:#14448c;box-shadow:0 0 0 3px #14448c14}.auth-input-wrap.invalid{border-color:#bd4a5a}.auth-input-wrap.matched:not(:focus-within){border-color:#587197}.auth-input-wrap>svg{width:17px;height:17px;stroke:#8f9195;fill:none;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round;flex-shrink:0}.auth-input-wrap input{color:#333539;background:transparent;border:0;outline:none!important;box-shadow:none!important;min-width:0;width:100%;flex:1;min-height:45px;padding:11px 10px 11px 0;font:inherit;font-size:14px}.auth-input-wrap input::placeholder{color:#6e7074;opacity:1}.auth-input-wrap input:-webkit-autofill{-webkit-text-fill-color:#333539;box-shadow:0 0 0 1000px #fff inset!important}.auth-input-wrap>button{align-self:stretch;min-width:44px;min-height:44px;display:grid;place-items:center;color:#808285;border-radius:0 5px 5px 0}.auth-input-wrap>button:hover{background:#f2f3f4;color:#123a77}.auth-input-wrap>button svg{width:18px;height:18px;fill:none;stroke:currentColor;stroke-width:1.5;stroke-linecap:round;stroke-linejoin:round}.auth-field-hint,.auth-field-error,.auth-match,.auth-caps{font-size:var(--fs-meta);line-height:1.75;margin-top:6px!important}.auth-field-hint{color:#6e7073}.auth-field-error{color:#af3049}.auth-match{color:#274879}.auth-caps{color:#93640d}.auth-submit{width:100%;min-height:47px;border-radius:6px;background:#08377e!important;color:#fff!important;display:flex;align-items:center;justify-content:center;gap:13px;padding:12px 16px!important;font-size:13px!important;font-weight:600!important;line-height:1.6;margin-top:24px;box-shadow:0 2px 3px #22242710}.auth-submit:hover:not(:disabled){background:#062d67!important}.auth-submit>svg{flex-shrink:0}.auth-switch{font-size:var(--fs-meta);line-height:1.8;text-align:center;color:#74767a;margin-top:19px!important}.auth-switch button{color:#08316e;font-weight:600;font-size:var(--fs-meta);padding:4px 5px;text-decoration:underline;text-decoration-color:#b1bed1;text-underline-offset:4px}.auth-back{display:flex;align-items:center;gap:9px;font-size:var(--fs-meta)!important;color:#727477!important;min-height:28px;padding:0!important;margin-bottom:22px}.auth-back:hover{color:#08367a!important}.auth-help{margin-top:13px;text-align:center;font-size:var(--fs-meta);color:#6e7073}.auth-help summary{cursor:pointer;list-style-position:inside;padding:5px}.auth-help p{font-size:var(--fs-meta);line-height:1.8;text-align:left;background:#f5f7f8;border:1px solid #e8e8e9;border-radius:5px;padding:11px 13px;margin-top:7px}.auth-guest{border-top:1px solid #e6e7e8;margin-top:25px;padding-top:17px;text-align:center}.auth-guest>button{display:flex;align-items:center;justify-content:center;gap:10px;min-height:35px;width:100%;font-size:var(--fs-meta);color:#395073}.auth-guest>button:hover{color:#083477}.auth-guest>p{font-size:var(--fs-meta);line-height:1.75;color:#6e7073;max-width:350px;margin:6px auto 0!important}.auth-error{background:#fcf2f3;border:1px solid #eccad0;border-radius:6px;padding:12px 13px;margin-top:15px;font-size:var(--fs-meta);line-height:1.8;color:#a1324b;overflow-wrap:anywhere}.auth-error b{font-size:var(--fs-meta);font-weight:600}.auth-error>button{font-size:var(--fs-meta);text-decoration:underline;text-underline-offset:3px;padding:5px 0 0}.auth-connection{display:flex;gap:10px;align-items:center;color:#77797d;font-size:var(--fs-meta);line-height:1.7;margin-top:16px}.auth-spinner{width:15px;height:15px;border:1.5px solid currentColor;border-right-color:transparent;display:inline-block;flex:0 0 15px;border-radius:50%;animation:auth-spin .8s linear infinite}.auth-footer{width:calc(100% - 80px);max-width:980px;display:flex;justify-content:space-between;gap:20px;padding:22px 0 27px;margin:0 auto;color:#696b6e;font-size:var(--fs-meta);line-height:1.7}.auth-footer>span{font-size:var(--fs-meta);font-weight:600;letter-spacing:.13em;flex-shrink:0}.auth-footer p{text-align:right}
@keyframes auth-spin{to{transform:rotate(360deg)}}
@media(min-height:850px) and (min-width:761px){.auth-layout{margin-top:auto;margin-bottom:auto}.auth-footer{padding-top:32px}}
@media(max-width:1050px){.auth-layout{grid-template-columns:280px minmax(0,1fr)}.auth-context{padding:34px 28px}.auth-context h1{font-size:25px}.auth-entry{padding:34px 35px}.auth-card h2{font-size:25px}}
@media(max-width:760px){.auth-topbar{height:75px;padding:0 24px}.auth-product,.auth-brand-divider{display:none}.auth-context{display:none}.auth-layout{width:calc(100% - 40px);max-width:490px;display:block;margin:16px auto 24px;overflow:visible;border-radius:12px}.auth-entry{padding:32px 28px}.auth-card h2{font-size:26px}.auth-footer{margin-top:auto;width:calc(100% - 48px);max-width:470px;padding:0 0 22px;display:block;text-align:center}.auth-footer>span{display:none}.auth-footer p{text-align:center}.auth-input-wrap input{font-size:16px}.auth-card-heading{margin-bottom:25px}.auth-languages>svg{display:none}.auth-languages button{min-width:32px;padding:6px}.auth-guest{margin-top:23px}.auth-context-head{display:none}}
@media(max-width:400px){.auth-topbar{padding:0 20px}.auth-brand strong{font-size:21px}.auth-layout{width:calc(100% - 28px)}.auth-entry{padding:28px 23px}.auth-card h2{font-size:24px}.auth-field-hint{font-size:var(--fs-meta)}.auth-card-heading>p{font-size:var(--fs-meta)}.auth-footer{font-size:var(--fs-meta)}}
@media(max-height:800px) and (min-width:761px){.auth-topbar{height:68px}.auth-layout{margin:16px auto}.auth-entry{padding-top:28px;padding-bottom:28px}.auth-context{padding-top:32px}.auth-modules{margin-top:24px!important;margin-bottom:24px!important}.auth-footer{padding-block:16px 22px}}
@media(prefers-reduced-motion:reduce){.auth-spinner{animation:none}.auth-input-wrap{transition:none}}
</style>
