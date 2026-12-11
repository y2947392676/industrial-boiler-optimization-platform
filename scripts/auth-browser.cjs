// Real authentication UI/API checks. Only the unified runner's fresh DB is allowed.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
const ADMIN={username:'isolated-admin',password:'Isolated-QA-2026!Only'};
const VIEWER={username:'auth-viewer',password:'Lunar!87-Willow-Cobalt'};
const report={status:'running',scope:'Actual authentication UI and API on the runner-created isolated database; no main-service writes or factory-data claims.',checks:[],errors:[],captures:[]};
function check(name,value=true){assert.ok(value,name);report.checks.push({name,passed:true})}
(async()=>{
 const browser=await chromium.launch(launchOptions()),context=await browser.newContext({viewport:{width:1536,height:960},reducedMotion:'reduce'}),page=await context.newPage();
 page.on('pageerror',error=>report.errors.push(error.message));
 await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
 const writes=[],credentialKeys=[];page.on('request',request=>{if(request.method()==='POST'){const route=new URL(request.url()).pathname;writes.push(route);if(['/api/ops/setup/','/api/ops/register/','/api/ops/login/'].includes(route))credentialKeys.push(Object.keys(request.postDataJSON()).sort())}});
 const api=async(route,data)=>page.evaluate(async({route,data})=>{
  const csrf=document.cookie.split(';').map(v=>v.trim()).find(v=>v.startsWith('csrftoken='))?.slice(10);
  const response=await fetch('/api/'+route,{method:data===undefined?'GET':'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':decodeURIComponent(csrf||'')},...(data===undefined?{}:{body:JSON.stringify(data)})});
  return {status:response.status,body:await response.json()};
 },{route,data});
 async function fill(account,confirmation=account.password){
  await page.locator('[name="username"]').fill(account.username);await page.locator('[name="password"]').fill(account.password);
  const confirm=page.locator('[name="password-confirm"]');if(await confirm.count())await confirm.fill(confirmation);
 }
 async function postForm(endpoint){const response=page.waitForResponse(r=>r.url()===base+'/api/ops/'+endpoint+'/'&&r.request().method()==='POST');await page.locator('[data-auth-submit]').click();return response}
 async function logout(){await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="account"]').click();await page.locator('[data-auth-logout]').click();await page.locator('[data-auth-page]').waitFor();check('Logout returns to independent login without cancelling or submitting tasks',new URL(page.url()).hash.startsWith('#/login'))}
 async function capture(name,fullPage=true){
  await page.locator('.toast-message').waitFor({state:'hidden',timeout:8000});
  await page.evaluate(async()=>{await document.fonts.ready;await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))});
  const file=name+'.png',expected=await page.evaluate(full=>({width:innerWidth,height:full?Math.max(innerHeight,document.documentElement.scrollHeight):innerHeight}),fullPage),png=await page.screenshot({path:path.join(out,file),fullPage});
  const actual={width:png.readUInt32BE(16),height:png.readUInt32BE(20)};(report.captureMetrics??=[]).push({file,expected,actual});
  assert.ok(Math.abs(actual.width-expected.width)<=1&&Math.abs(actual.height-expected.height)<=1,`${name}: capture size matches settled page layout`);report.captures.push(file);
 }
 async function captureAccount(role){
  await page.locator('[data-operations-open]').click();
  await page.locator('[data-ops-tab="account"]').click();if(role==='admin')await page.locator('[data-account-role]').first().waitFor();
  await page.locator('[data-auth-logout]').waitFor();await page.waitForTimeout(150);await capture(`account-${role}-1536`,false);
  await page.setViewportSize({width:390,height:844});await page.waitForTimeout(150);await capture(`account-${role}-390`,false);
  if(role==='admin'){const toggle=page.locator('[data-account-create-toggle]');if(await toggle.count()&&!await page.locator('[name="new-password"]').isVisible())await toggle.click();await page.locator('[name="new-password"]').scrollIntoViewIfNeeded();await capture('account-admin-390-actions',false)}
  await page.keyboard.press('Escape');await page.locator('[data-auth-logout]').waitFor({state:'hidden'});await page.setViewportSize({width:1536,height:960});
 }
 async function mobile(mode){
  await page.setViewportSize({width:390,height:844});
  for(const language of ['ru','en','zh']){
   await page.locator(`[data-auth-language="${language}"]`).click();
   check(`${mode}/${language}: 390px viewport has no horizontal overflow`,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   check(`${mode}/${language}: visible form inputs have accessible labels`,await page.locator('[data-auth-form] input:not([type="hidden"])').evaluateAll(inputs=>inputs.every(input=>input.labels?.length||input.getAttribute('aria-label')||input.getAttribute('aria-labelledby'))));
   await capture(`${mode}-390-${language}`);
  }
  check(`${mode}: changing language does not mark untouched empty fields invalid`,await page.locator('[data-auth-field-error]').count()===0);
  await page.setViewportSize({width:1536,height:960});
 }
 try{
  await page.goto(base+'/legacy/',{waitUntil:'networkidle'});await page.locator('[data-auth-page]').waitFor();
  const initial=(await api('ops/session/')).body;
  check('Fresh installation defaults to login and reports explicit administrator setup',initial.user===null&&initial.setup_required&&new URL(page.url()).hash==='#/login');
  check('Authentication screen does not render invented operational metrics',await page.locator('.operator-workspace,[data-task-status],.kpi-grid').count()===0);
  check('Authentication form does not expose a privileged role selector',await page.locator('[data-auth-form] select[name="role"],input[name="role"]').count()===0);
  await capture('login-1536');
  const csrfDenied=await context.request.post(base+'/api/ops/setup/',{data:ADMIN});check('First-admin setup rejects a request without a CSRF token',csrfDenied.status()===403);
  await page.locator('[data-auth-guest]').click();await page.locator('.operator-workspace').waitFor();
  check('Guest entry preserves anonymous read-only access',(await api('ops/session/')).body.user===null);
  await page.locator('[data-nav="control"]').click();await page.locator('[data-entry-tab="control"]').click();await page.locator('[data-workspace="control"]').waitFor();
  await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="account"]').click();await page.locator('[data-account-login]').click();
  await page.locator('[data-auth-page]').waitFor();await page.locator('[data-auth-navigate="setup"]').click();
  await mobile('setup');await capture('setup-1536');
  await fill(ADMIN,'Different-QA-2026!Only');const beforeMismatch=writes.length;await page.locator('[data-auth-submit]').click();
  await page.locator('[data-auth-field-error="password-confirm"]').waitFor();
  check('Password confirmation mismatch stays local and creates no account',writes.length===beforeMismatch&&(await api('ops/session/')).body.setup_required);
  check('Confirmation error is programmatically associated with the field',await page.locator('[name="password-confirm"]').evaluate(input=>input.getAttribute('aria-invalid')==='true'&&!!input.getAttribute('aria-describedby')&&input.getAttribute('aria-describedby').split(' ').every(id=>document.getElementById(id))));
  await fill({username:ADMIN.username,password:'1234567890'});const weakSetup=await postForm('setup');
  check('First-admin setup enforces server-side password strength',weakSetup.status()===400&&(await api('ops/session/')).body.setup_required);
  await page.waitForFunction(()=>document.activeElement?.getAttribute('name')==='password');check('Server-side password error focuses its editable field');
  await fill(ADMIN);const created=await postForm('setup');await page.locator('[data-workspace="control"]').waitFor();
  check('First administrator is created only through explicit setup',created.status()===201&&(await api('ops/session/')).body.user.role==='admin');
  check('Successful setup returns to the original control workspace',new URL(page.url()).hash==='#/workspace/control');
  await page.reload({waitUntil:'networkidle'});await page.locator('[data-workspace="control"]').waitFor();
  check('Reload preserves server session and workspace',(await api('ops/session/')).body.user.username===ADMIN.username);
  await captureAccount('admin');
  await logout();
  await fill({...ADMIN,password:'Incorrect-QA-2026!Only'});const wrong=await postForm('login');await page.locator('[data-auth-error]').waitFor();
  check('Wrong password remains unauthenticated with visible feedback',wrong.status()===401&&(await api('ops/session/')).body.user===null);
  await fill(ADMIN);await page.locator('[data-auth-password-toggle]').click();check('Password visibility toggle is operable',await page.locator('[name="password"]').getAttribute('type')==='text');await page.locator('[data-auth-password-toggle]').click();
  const loginResponse=page.waitForResponse(r=>r.url()===base+'/api/ops/login/'&&r.request().method()==='POST');await page.locator('[name="password"]').focus();await page.keyboard.press('Enter');
  check('Keyboard Enter submits a valid login',(await loginResponse).status()===200);await page.locator('[data-workspace="control"]').waitFor();
  check('Sign-in returns to the previously opened workspace',new URL(page.url()).hash==='#/workspace/control');
  await logout();await page.locator('[data-auth-navigate="register"]').first().click();await mobile('register');await capture('register-1536');
  await page.setViewportSize({width:1024,height:600});check('Short desktop registration has no horizontal overflow',await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.locator('[data-auth-guest]').scrollIntoViewIfNeeded();const guestBounds=await page.locator('[data-auth-guest]').boundingBox();check('Short desktop registration can scroll to its final action',guestBounds&&guestBounds.y>=0&&guestBounds.y+guestBounds.height<=600);await capture('register-1024x600');await page.setViewportSize({width:1536,height:960});
  check('Password fields expose the server length boundary',await page.locator('[name="password"]').getAttribute('maxlength')==='512'&&await page.locator('[name="password-confirm"]').getAttribute('maxlength')==='512');
  await fill({username:VIEWER.username,password:'1234567890'});const weakRegistration=await postForm('register');
  check('Ordinary registration rejects a common numeric password',weakRegistration.status()===400&&(await api('ops/session/')).body.user===null);
  await fill(VIEWER,'Mismatch-QA-2026!Only');const beforeRegisterMismatch=writes.length;await page.locator('[data-auth-submit]').click();await page.locator('[data-auth-field-error="password-confirm"]').waitFor();check('Registration confirmation mismatch does not submit credentials',writes.length===beforeRegisterMismatch);
  await fill(VIEWER);const registered=await postForm('register');await page.locator('[data-workspace="control"]').waitFor();
  const viewer=(await api('ops/session/')).body.user;
  check('Ordinary registration creates and signs in a viewer',registered.status()===201&&viewer.username===VIEWER.username&&viewer.role==='viewer');
  check('Registered viewer cannot submit a calculation',(await api('jobs/',{kind:'optimization',configuration:{demand:46},idempotency_key:'auth-viewer-denied'})).status===403);
  check('Registered viewer cannot manage accounts',(await api('ops/users/',{username:'should-not-exist',password:VIEWER.password,role:'admin'})).status===403);
  await page.reload({waitUntil:'networkidle'});await page.locator('[data-workspace="control"]').waitFor();check('Registered viewer session survives refresh',(await api('ops/session/')).body.user.role==='viewer');
  await captureAccount('viewer');
  await logout();await page.locator('[data-auth-navigate="register"]').first().click();await fill(VIEWER);const duplicate=await postForm('register');await page.locator('[data-auth-field-error="username"]').waitFor();
  check('Duplicate username returns a field error without creating a session',duplicate.status()===400&&(await api('ops/session/')).body.user===null);
  await page.waitForFunction(()=>document.activeElement?.getAttribute('name')==='username');check('Duplicate username error focuses the username field');
  await page.locator('[data-auth-navigate="login"]').first().click();await mobile('login');
  check('Login has one primary action and no equal-weight registration tabs',await page.locator('.auth-submit').count()===1&&await page.locator('.auth-tabs').count()===0);
  const beforeHelp=writes.length;await page.locator('[data-auth-help] summary').click();check('Account help expands locally without submitting or inventing a reset endpoint',await page.locator('[data-auth-help]').evaluate(element=>element.open)&&writes.length===beforeHelp&&(await page.locator('[data-auth-help]').innerText()).length>25);await capture('login-help-1536');await page.locator('[data-auth-help] summary').click();
  await capture('login-final-1536');
  await fill(VIEWER);const viewerLogin=await postForm('login');await page.locator('[data-workspace="control"]').waitFor();check('Registered account can sign in again',viewerLogin.status()===200&&(await api('ops/session/')).body.user.username===VIEWER.username);
  check('Authentication routes never submit automatic calculation jobs',writes.filter(route=>route==='/api/jobs/').length===1); // One intentional denied viewer probe.
  check('Credential submissions contain only username and password, with no client role or confirmation payload',credentialKeys.length>0&&credentialKeys.every(keys=>JSON.stringify(keys)===JSON.stringify(['password','username'])));
  check('No uncaught browser runtime errors',report.errors.length===0);
  report.status='passed';fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));console.log(JSON.stringify({passed:report.checks.length,report:path.join(out,'verification.json')}));
 }catch(error){report.status='failed';report.error=String(error);fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await capture('failure').catch(()=>{});throw error}
 finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
