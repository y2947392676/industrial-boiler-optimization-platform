// Account management checks against the verify runner's isolated database only.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
const ADMIN={username:'isolated-admin',password:'Isolated-QA-2026!Only'};
const VIEWER={username:'auth-viewer',password:'Lunar!87-Willow-Cobalt'};
const CREATED={username:'account-qa-created',password:'Orchard!92-Copper-Maple'};
const report={status:'running',scope:'Real account UI and API in the runner-created temporary database. No main-service or real-factory writes.',checks:[],captures:[],errors:[],writes:[]};
function check(name,value=true){assert.ok(value,name);report.checks.push({name,passed:true})}
(async()=>{
 const browser=await chromium.launch(launchOptions()),context=await browser.newContext({viewport:{width:1536,height:960},reducedMotion:'reduce'}),page=await context.newPage();
 page.on('pageerror',error=>report.errors.push(error.message));
 page.on('request',request=>{if(request.method()==='POST')report.writes.push(new URL(request.url()).pathname)});
 await page.addInitScript(()=>{if(!localStorage.getItem('steamlab-language'))localStorage.setItem('steamlab-language','zh')});
 const api=async(route,data)=>page.evaluate(async({route,data})=>{
  const csrf=document.cookie.split(';').map(value=>value.trim()).find(value=>value.startsWith('csrftoken='))?.slice(10);
  const response=await fetch('/api/'+route,{method:data===undefined?'GET':'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':decodeURIComponent(csrf||'')},...(data===undefined?{}:{body:JSON.stringify(data)})});
  return {status:response.status,body:await response.json()};
 },{route,data});
 const users=async()=>(await api('ops/users/')).body.users;
 async function openAccount(){await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="account"]').click();await page.locator('[data-account-profile]').waitFor();await page.locator('[data-auth-logout]').waitFor();await page.waitForTimeout(100)}
 async function capture(name){await page.locator('.toast-message').waitFor({state:'hidden',timeout:8000});await page.evaluate(async()=>{await document.fonts.ready;await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))});const file=name+'.png';await page.screenshot({path:path.join(out,file),fullPage:false});report.captures.push(file)}
 async function signIn(account){await page.goto(base+'/legacy/#/login',{waitUntil:'networkidle'});await page.locator('[name="username"]').fill(account.username);await page.locator('[name="password"]').fill(account.password);const result=await postClick(page.locator('[data-auth-submit]'),'ops/login/');assert.equal(result.status(),200);await page.locator('.operator-workspace').waitFor();await openAccount()}
 async function changeLanguage(locale){await page.evaluate(value=>localStorage.setItem('steamlab-language',value),locale);await page.reload({waitUntil:'networkidle'});await page.locator('.operator-workspace').waitFor();await openAccount()}
 async function postClick(locator,route){const response=page.waitForResponse(r=>r.url()===base+'/api/'+route&&r.request().method()==='POST');await locator.click();return response}
 async function mobile(role){await page.setViewportSize({width:390,height:844});for(const locale of ['zh','en','ru']){await changeLanguage(locale);check(`${role}/${locale}: account view has no horizontal overflow at 390px`,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await capture(`${role}-390-${locale}`)}await page.setViewportSize({width:1536,height:960});await changeLanguage('zh')}
 try{
  await signIn(ADMIN);
  const originalUsers=await users(),admin=originalUsers.find(user=>user.username===ADMIN.username);
  check('The management entry is available to the administrator',await page.locator('[data-account-create-toggle]').isVisible());
  check('Account creation is collapsed on initial entry',!await page.locator('[data-account-create-form]').isVisible());
  check('The unique active administrator cannot change their own role in the UI',await page.locator(`[data-account-role="${admin.id}"]`).isDisabled());
  check('The unique active administrator cannot be disabled in the UI',await page.locator(`[data-account-status="${admin.id}"]`).isDisabled());
  check('The unique administrator restriction has a visible explanation',await page.locator('[data-account-protection]').isVisible());
  const desktopRow=await page.locator(`[data-account-row="${admin.id}"]`).evaluate(row=>{const clip=document.querySelector('.modal-body').getBoundingClientRect();return [...row.querySelectorAll('[data-account-role],[data-account-save],[data-account-status]')].every(element=>{const bounds=element.getBoundingClientRect();return bounds.top>=clip.top&&bounds.bottom<=Math.min(innerHeight,clip.bottom)})});check('The first account row actions fit in the initial desktop modal viewport',desktopRow);
  const protectedRole=await api(`ops/users/${admin.id}/`,{role:'viewer'}),protectedStatus=await api(`ops/users/${admin.id}/`,{is_active:false});
  check('Server rejects bypassing the last-administrator protections',protectedRole.status===409&&protectedStatus.status===409&&protectedRole.body.error==='last_admin_required'&&protectedStatus.body.error==='last_admin_required');
  await capture('admin-1536');await mobile('admin');
  await page.setViewportSize({width:700,height:900});await changeLanguage('ru');await page.locator('[data-account-row]').first().scrollIntoViewIfNeeded();
  check('Account directory at 700px keeps Russian controls inside the modal',await page.locator('[data-account-access]').evaluate(element=>{const clip=document.querySelector('.modal-body').getBoundingClientRect();return element.scrollWidth<=element.clientWidth+1&&[...element.querySelectorAll('[data-account-role],[data-account-save],[data-account-status]')].every(item=>{const r=item.getBoundingClientRect();return r.left>=clip.left&&r.right<=Math.min(innerWidth,clip.right)})}));await capture('admin-700-ru');await page.setViewportSize({width:1536,height:960});await changeLanguage('zh');
  await page.locator('[data-account-create-toggle]').focus();await page.keyboard.press('Enter');await page.locator('[data-account-create-form]').waitFor();
  check('The creation form can be opened with the keyboard',await page.locator('[name="new-username"]').isVisible());
  await page.waitForFunction(()=>document.activeElement?.getAttribute('name')==='new-username');check('Opening account creation reveals its heading and focused first field',await page.locator('[data-account-create-form]').evaluate(form=>{const clip=document.querySelector('.modal-body').getBoundingClientRect(),heading=form.querySelector('header').getBoundingClientRect(),field=form.querySelector('[name="new-username"]').getBoundingClientRect();return heading.top>=clip.top&&heading.bottom<=clip.bottom&&field.bottom<=clip.bottom}));
  await capture('admin-create-1536');
  await page.locator('[name="new-username"]').fill(CREATED.username);await page.locator('[name="new-password"]').fill('1234567890');await page.locator('[name="new-password-confirm"]').fill('1234567890');
  const weak=await postClick(page.locator('[data-account-create-submit]'),'ops/users/');await page.locator('[data-account-field-error="password"]').waitFor();
  check('Account creation displays real server password validation',weak.status()===400&&(await users()).length===originalUsers.length);
  await page.waitForFunction(()=>document.activeElement?.getAttribute('name')==='new-password');check('Server password error focuses the enabled field and retains the username',await page.locator('[name="new-username"]').inputValue()===CREATED.username);
  await page.locator('[name="new-username"]').fill(CREATED.username);await page.locator('[name="new-password"]').fill(CREATED.password);await page.locator('[name="new-password-confirm"]').fill('Different!92-Copper-Maple');
  const beforeMismatch=report.writes.length,create=page.locator('[data-account-create-submit]');if(!await create.isDisabled())await create.click();
  check('Administrator password confirmation mismatch sends no request',report.writes.length===beforeMismatch&&(await users()).length===originalUsers.length);
  await page.locator('[name="new-password-confirm"]').fill(CREATED.password);const createdResponse=await postClick(create,'ops/users/');
  check('Administrator can create a real account from the form',createdResponse.status()===201);
  const created=(await users()).find(user=>user.username===CREATED.username);check('New accounts default to viewer access',created?.role==='viewer'&&created.is_active===true);
  await page.waitForFunction(()=>!document.querySelector('[data-account-create-form]')||document.querySelector('[data-account-create-form]').getBoundingClientRect().height===0);
  check('Successful creation closes the form and shows the new account',await page.locator(`[data-account-row="${created.id}"]`).isVisible());
  const role=page.locator(`[data-account-role="${created.id}"]`),beforeDraft=report.writes.length;
  await role.selectOption('operator');check('Selecting a role only edits a draft',report.writes.length===beforeDraft&&(await users()).find(user=>user.id===created.id).role==='viewer');
  const roleSaved=await postClick(page.locator(`[data-account-save="${created.id}"]`),`ops/users/${created.id}/`);check('An explicit save changes the real account role',roleSaved.status()===200&&(await users()).find(user=>user.id===created.id).role==='operator');
  const filter=page.locator('[data-account-filter]');if(await filter.count()){if(await filter.evaluate(element=>element.tagName)==='SELECT')await filter.selectOption('all');else await page.locator('[data-account-filter="all"]').click()}
  const status=page.locator(`[data-account-status="${created.id}"]`),beforeStatus=report.writes.length;
  await status.click();await page.locator(`[data-account-confirm="${created.id}"]`).waitFor();
  check('Disabling an account asks for confirmation before writing',report.writes.length===beforeStatus&&(await users()).find(user=>user.id===created.id).is_active===true);
  await page.locator(`[data-account-cancel="${created.id}"]`).click();check('Cancelling a disable leaves the account active',report.writes.length===beforeStatus&&(await users()).find(user=>user.id===created.id).is_active===true);
  await status.click();const disabled=await postClick(page.locator(`[data-account-confirm="${created.id}"]`),`ops/users/${created.id}/`);
  check('Confirmed disable is persisted',disabled.status()===200&&(await users()).find(user=>user.id===created.id).is_active===false);
  const probe=await browser.newContext(),probePage=await probe.newPage();await probePage.goto(base+'/legacy/#/login',{waitUntil:'networkidle'});const denied=await probePage.evaluate(async account=>{const csrf=document.cookie.split(';').map(value=>value.trim()).find(value=>value.startsWith('csrftoken='))?.slice(10);const response=await fetch('/api/ops/login/',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':decodeURIComponent(csrf||'')},body:JSON.stringify(account)});return response.status},CREATED);await probe.close();check('The disabled account cannot authenticate',denied===401);
  const enabled=await postClick(page.locator(`[data-account-status="${created.id}"]`),`ops/users/${created.id}/`);check('Administrator can re-enable the same account',enabled.status()===200&&(await users()).find(user=>user.id===created.id).is_active===true);
  await page.locator('[data-account-search]').fill(CREATED.username);check('Search finds the intended account',await page.locator('[data-account-row]').count()===1&&await page.locator(`[data-account-row="${created.id}"]`).isVisible());
  await page.locator('[data-account-search]').fill('absent-account-qa');check('Search can distinguish no matching account',await page.locator('[data-account-row]').count()===0);await page.locator('[data-account-search]').fill('');
  await page.locator('[data-account-create-toggle]').click();await page.locator('[name="new-username"]').fill(CREATED.username);await page.locator('[name="new-password"]').fill(CREATED.password);await page.locator('[name="new-password-confirm"]').fill(CREATED.password);
  const duplicate=await postClick(page.locator('[data-account-create-submit]'),'ops/users/');await page.locator('[data-account-field-error="username"]').waitFor();
  check('Duplicate account creation produces a real username field error',duplicate.status()===400);
  await page.waitForFunction(()=>document.activeElement?.getAttribute('name')==='new-username');check('Duplicate account error focuses the username field without discarding the draft',await page.locator('[name="new-username"]').inputValue()===CREATED.username);await page.locator('[data-account-create-toggle]').click();
  await page.locator('[data-auth-logout]').click();await page.locator('[data-auth-page]').waitFor();await signIn(VIEWER);
  check('Viewer sees their own identity',(await page.locator('[data-account-profile]').innerText()).includes(VIEWER.username));
  check('Viewer has no account management controls',await page.locator('[data-account-create-toggle],[data-account-search],[data-account-role],[data-account-status]').count()===0);
  check('Viewer cannot access management through the API',(await api('ops/users/')).status===403);
  await capture('viewer-1536');await mobile('viewer');
  check('No uncaught browser errors',report.errors.length===0);report.status='passed';
 }catch(error){report.status='failed';report.error=String(error);await capture('failure').catch(()=>{});throw error}
 finally{fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await browser.close();console.log(JSON.stringify({status:report.status,checks:report.checks.length,report:path.join(out,'verification.json')}))}
})().catch(error=>{console.error(error);process.exitCode=1});
