// Mutating end-to-end checks; the unified runner provisions a separate database.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
fs.mkdirSync(out,{recursive:true});
const checks=[],errors=[];
const check=(name,value=true)=>{assert.ok(value,name);checks.push({name,passed:true})};
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(fn,timeout=60000){const started=Date.now();while(Date.now()-started<timeout){const value=await fn();if(value)return value;await pause(250)}throw Error('Timed out waiting for test condition')}
(async()=>{
 const browser=await chromium.launch(launchOptions());
 const context=await browser.newContext({viewport:{width:1536,height:960}});
 const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
 async function openReview(){await page.locator('[data-nav="events"]').click();const history=page.locator('.simulation-event-history');await history.waitFor();if(!await history.evaluate(el=>el.open))await history.locator(':scope>summary').click();await page.locator('[data-review-all]').click()}
 const api=async(route,data)=>page.evaluate(async({route,data})=>{
  const csrf=document.cookie.split(';').map(v=>v.trim()).find(v=>v.startsWith('csrftoken='))?.slice(10);
  const res=await fetch('/api/'+route,{method:data===undefined?'GET':'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':decodeURIComponent(csrf||'')},...(data===undefined?{}:{body:JSON.stringify(data)})});return {status:res.status,body:await res.json()};
 },{route,data});
 try{
  await page.goto(base+'/legacy/#/workspace/overview',{waitUntil:'networkidle'});await page.locator('.operator-workspace').waitFor();
  check('anonymous overview and original experiments remain readable');
  const missingCsrf=await context.request.post(base+'/api/ops/setup/',{data:{username:'blocked',password:'fixture-only-pass'}});
  check('first setup rejects missing CSRF token',missingCsrf.status()===403);
  await page.goto(base+'/legacy/#/workspace/control');await page.locator('[data-workspace="control"] .workspace-toolbar .primary-button').click();await page.locator('[data-auth-page]').waitFor();
  check('guest run opens independent login instead of submitting calculation',await page.locator('[data-auth-form]').isVisible());
  await page.locator('input[name="username"]').fill('isolated-admin');
  await page.locator('input[name="password"]').fill('Isolated-QA-2026!Only');
  await page.locator('[data-auth-submit]').click();
  await page.locator('[data-workspace="control"]').waitFor();
  check('administrator login completes through independent actual UI');
  await page.screenshot({path:path.join(out,'01-account.png')});
  const admin=(await api('ops/session/')).body.user;
  const lastAdmin=await api(`ops/users/${admin.id}/`,{role:'viewer'});
  check('last administrator cannot be demoted',lastAdmin.status===409);
  await page.keyboard.press('Escape');await page.locator('[data-workspace="control"] [data-control-setup]').click();
  await page.locator('#run-horizon').fill('30');await page.locator('#run-seed').fill('404');
  const queuedPromise=page.waitForResponse(r=>r.url()===base+'/api/jobs/'&&r.request().method()==='POST');
  await page.locator('.settings-form .primary-button').click();const queuedResponse=await queuedPromise;const submitted=await queuedResponse.json();
  check('UI submits a persistent asynchronous task',queuedResponse.status()===202&&submitted.status==='queued');
  const beforeReload=(await api('jobs/')).body.jobs.length;
  await page.reload({waitUntil:'networkidle'});await page.locator('[data-workspace="control"]').waitFor();
  check('reload does not submit a duplicate task',(await api('jobs/')).body.jobs.length===beforeReload);
  const completed=await until(async()=>{const result=(await api(`jobs/${submitted.id}/`)).body;if(['failed','timed_out','interrupted'].includes(result.status))throw Error(JSON.stringify(result.error));return result.status==='succeeded'?result:false});
  check('background task completes and persists full simulation',completed.result.timesteps.length===30&&completed.result.configuration.seed===404&&completed.experiment_id);
  await page.locator('[data-operations-open]').click();await page.locator(`[data-job-id="${submitted.id}"] .primary-button`).click();
  await page.locator('.page-control').waitFor();
  check('completed task result can be reopened after reload');
  await openReview();
  const cases=page.locator('[data-review-event]');check('saved simulation provides genuine recorded event segments',await cases.count()>0);
  await cases.first().click();
  const key=await cases.first().getAttribute('data-review-event');
  await page.locator('[data-review-action="acknowledge"]').click();
  await until(async()=>((await api(`reviews/?experiment_id=${completed.experiment_id}`)).body.reviews.length===1));
  await page.locator('[data-review-note]').fill('核对该时刻的压力边界和后续记录；本次为独立测试库的仿真复核。');
  await page.locator('[data-review-action="resolve"]').click();
  const review=await until(async()=>{const r=(await api(`reviews/?experiment_id=${completed.experiment_id}`)).body.reviews.find(r=>r.event_key===key);return r?.status==='resolved'?r:false});
  check('review acknowledgement and reasoned closure persist with actor history',review.notes.length===2&&review.notes[1].actor==='isolated-admin');
  const stale=await api('reviews/',{experiment_id:completed.experiment_id,event_key:key,event_code:review.event_code,event_minute:review.event_minute,action:'note',note:'stale concurrent edit',expected_revision:1});
  check('stale concurrent review edit is rejected without overwrite',stale.status===409);
  const original=(await api(`experiments/${completed.experiment_id}/`)).body;
  check('human review does not rewrite simulation event evidence',JSON.stringify(original.timesteps)===JSON.stringify(completed.result.timesteps));
  await page.screenshot({path:path.join(out,'02-reviewed-event.png'),fullPage:true});
  await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="health"]').click();
  await page.getByRole('button',{name:'创建并校验备份',exact:true}).click();
  await until(async()=>(await api('ops/health/')).body.last_backup.status==='verified');
  check('administrator creates verified actual database backup');
  await page.screenshot({path:path.join(out,'03-service-health.png')});
  await page.locator('[data-ops-tab="audit"]').click();await page.locator('.audit-card').first().waitFor();
  const audit=(await api('ops/audit/')).body.events;
  check('audit links job completion review and backup to actors',['job.succeeded','review.resolve','backup.create'].every(action=>audit.some(row=>row.action===action)));
  await page.screenshot({path:path.join(out,'04-audit.png')});
  // Independent actual account checks; credentials only exist in this isolated test database.
  let create=await api('ops/users/',{username:'isolated-viewer',password:'Quasar!73-River-Glass',role:'viewer'});
  check('administrator can provision viewer account',create.status===201||(await api('ops/users/')).body.users.some(u=>u.username==='isolated-viewer'&&u.role==='viewer'));
  await page.locator('[data-ops-tab="account"]').click();await page.locator('[data-auth-logout]').click();
  await page.locator('[data-auth-page]').waitFor();
  await page.locator('input[name="username"]').fill('isolated-viewer');await page.locator('input[name="password"]').fill('Quasar!73-River-Glass');await page.locator('[data-auth-submit]').click();
  await page.locator('[data-auth-page]').waitFor({state:'hidden'});
  check('viewer sign-in works through real UI');
  check('viewer cannot submit task',(await api('jobs/',{kind:'optimization',configuration:{demand:46},idempotency_key:'viewer-denied'})).status===403);
  check('viewer cannot read administrator audit',(await api('ops/audit/')).status===403);
  await page.keyboard.press('Escape');await openReview();await page.locator('[data-review-event]').first().click();
  check('viewer has no review mutation controls',await page.locator('[data-review-note]').count()===0);
  for(const locale of ['zh','en','ru']){
   await page.locator('.header-language select').selectOption(locale);
   await page.setViewportSize({width:390,height:844});await page.locator('[data-operations-open]').click();
   await page.locator('.job-card').first().waitFor();
   check(`${locale} mobile operations has no document overflow`,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await page.screenshot({path:path.join(out,`05-mobile-${locale}.png`)});await page.keyboard.press('Escape');
  }
  check('browser has no uncaught JavaScript errors',errors.length===0);
  fs.writeFileSync(path.join(out,'browser-results.json'),JSON.stringify({status:'passed',scope:'Actual UI/API on a newly migrated isolated test database, never factory data or the main user database',checks,errors,experiment_id:completed.experiment_id,job_id:submitted.id},null,2));
  console.log(JSON.stringify({passed:checks.length,experiment_id:completed.experiment_id,output:path.join(out,'browser-results.json')}));
 }catch(e){fs.writeFileSync(path.join(out,'browser-failure.json'),JSON.stringify({checks,errors,error:String(e)},null,2));await page.screenshot({path:path.join(out,'failure.png'),fullPage:true}).catch(()=>{});throw e}
 finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
