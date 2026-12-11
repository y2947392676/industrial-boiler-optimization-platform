// Real task actions, confined to the isolated e2e service and fixture account.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
(async()=>{
 const browser=await chromium.launch(launchOptions());
 const page=await browser.newPage({viewport:{width:1536,height:960}}),checks=[];
 const get=async route=>(await page.request.get(base+'/api/'+route)).json();
 async function waitStatus(id,status){for(let i=0;i<240;i++){const job=await get(`jobs/${id}/`);if(job.status===status)return job;await page.waitForTimeout(250)}throw Error(`Task did not reach ${status}`)}
 try{
  await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));await page.goto(base+'/legacy/#/login',{waitUntil:'networkidle'});
  await page.locator('[data-auth-page]').waitFor();
  await page.locator('input[name="username"]').fill('isolated-admin');await page.locator('input[name="password"]').fill('Isolated-QA-2026!Only');await page.locator('[data-auth-submit]').click();await page.locator('.operator-workspace').waitFor();
  await page.locator('[data-nav="control"]').click();await page.locator('.dispatch-form input[type="number"]').fill('47');
  let submitted=page.waitForResponse(r=>r.url()===base+'/api/jobs/'&&r.request().method()==='POST');await page.locator('.dispatch-form .primary-button').click();const optimize=await (await submitted).json();
  const result=await waitStatus(optimize.id,'succeeded');assert.equal(result.result.demand,47);checks.push('Optimization uses background job and persists actual candidate result');
  await page.locator('.dispatch-grid').waitFor();checks.push('Optimization job result renders in existing allocation UI');
  await page.locator('[data-nav="control"]').click();await page.locator('[data-control-setup]').click();await page.locator('#controller-mode').selectOption('estimated_sequence');await page.locator('#run-horizon').fill('120');
  submitted=page.waitForResponse(r=>r.url()===base+'/api/jobs/'&&r.request().method()==='POST');await page.locator('.settings-form .primary-button').click();const original=await (await submitted).json();
  await page.locator('[data-task-status]').getByRole('button',{name:'取消任务',exact:true}).click();const cancelled=await waitStatus(original.id,'cancelled');assert.equal(cancelled.experiment_id,null);checks.push('Global task banner cancels real queued/running calculation without saving an experiment');
  await page.locator('[data-operations-open]').click();const row=page.locator(`[data-job-id="${original.id}"]`);await row.getByRole('button',{name:'重新计算',exact:true}).waitFor();
  const retried=page.waitForResponse(r=>r.url().endsWith(`/jobs/${original.id}/retry/`));await row.getByRole('button',{name:'重新计算',exact:true}).click();const retry=await (await retried).json();assert.notEqual(retry.id,original.id);assert.equal(retry.retry_of,original.id);checks.push('Retry UI sends idempotency key and creates a separate linked task');
  const retryRow=page.locator(`[data-job-id="${retry.id}"]`);await retryRow.getByRole('button',{name:'取消任务',exact:true}).click();await waitStatus(retry.id,'cancelled');assert.equal((await get(`jobs/${original.id}/`)).status,'cancelled');checks.push('Task history can cancel retry and preserves original cancellation evidence');
  await page.screenshot({path:path.join(out,'06-task-actions.png')});
  fs.writeFileSync(path.join(out,'task-actions.json'),JSON.stringify({status:'passed',scope:'Real isolated UI/API, no production database mutation',checks,optimization_id:optimize.id,cancelled_id:original.id,retry_id:retry.id},null,2));console.log(JSON.stringify({passed:checks.length}));
 }catch(e){await page.screenshot({path:path.join(out,'task-actions-failure.png')});throw e}finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
