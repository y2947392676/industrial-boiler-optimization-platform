// Actual administrator forms, restricted to an isolated non-production service.
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const {base,out}=isolatedConfig(),proof={scope:'Synthetic fixture and fresh isolated SQLite; actual administrator browser forms',checks:[],errors:[]};
(async()=>{
 const browser=await chromium.launch(launchOptions()),context=await browser.newContext({viewport:{width:1440,height:1000}}),page=await context.newPage();
 await context.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
 page.on('pageerror',e=>proof.errors.push(e.message));
 const check=(name,value=true)=>{assert.ok(value,name);proof.checks.push(name)};
 const api=async(route,data)=>page.evaluate(async({route,data})=>{
  const session=await fetch('/api/ops/session/').then(r=>r.json());
  const response=await fetch('/api/'+route,{method:data===undefined?'GET':'POST',headers:{'Content-Type':'application/json','X-CSRFToken':session.csrf_token},...(data===undefined?{}:{body:JSON.stringify(data)})});
  return {status:response.status,body:await response.json()};
 },{route,data});
 const waitTask=async(predicate)=>{
  const deadline=Date.now()+60000;
  while(Date.now()<deadline){const value=(await api('forecasting/summary/')).body.tasks[0];if(predicate(value))return value;await new Promise(r=>setTimeout(r,250))}
  throw Error('Task state did not become ready');
 };
 try{
  await page.goto(base+'/legacy/#/setup?next=forecast');
  await page.locator('[name="username"]').fill('forecast-form-owner');
  const secret=crypto.randomBytes(24).toString('base64url');
  await page.locator('[name="password"]').fill(secret);
  await page.locator('[name="password-confirm"]').fill(secret);
  await page.locator('[data-auth-submit]').click();
  const panel=page.locator('[data-auto-forecast]');await panel.waitFor();
  await panel.locator('[data-forecast-create]').click();
  await panel.locator('input[id$="-name"]').fill('Isolated browser forecast');
  await panel.locator('select[id$="-point_key"]').selectOption('browser-flow');
  await panel.locator('input[id$="-check_interval_seconds"]').fill('5');
  await panel.getByText('模型与判断参数',{exact:true}).click();
  await panel.locator('input[id$="-window_samples"]').fill('480');
  await panel.getByRole('button',{name:'保存预测任务',exact:true}).click();
  await page.waitForFunction(()=>document.querySelector('.auto-task-directory')?.textContent.includes('Isolated browser forecast'));
  check('Administrator creates a point-specific task through the actual form');
  const first=await waitTask(t=>!!t?.latest_model&&t.train_status==='succeeded');
  proof.first_task={id:first.id,train_status:first.train_status,latest_training:first.latest_training,model_id:first.current_model_id};
  check('Form creation automatically queues and completes training',first.train_status==='succeeded');
  await panel.getByRole('button',{name:'刷新',exact:true}).click();
  await panel.locator('.auto-future-chart').waitFor({timeout:30000});
  const before=(await api(`forecasting/tasks/${first.id}/`)).body;
  check('Trained task produces a saved future forecast',before.latest_forecast_run.forecast.length===12);
  await panel.getByRole('button',{name:'编辑',exact:true}).click();
  await panel.locator('input[id$="-horizon_samples"]').fill('6');
  await panel.getByRole('button',{name:'保存预测任务',exact:true}).click();
  await waitTask(t=>t?.revision===2&&t.latest_model?.revision===2&&t.train_status==='succeeded');
  await panel.getByRole('button',{name:'刷新',exact:true}).click();
  await panel.locator('.auto-future-chart').waitFor();
  const after=(await api(`forecasting/tasks/${first.id}/`)).body;
  check('Editing the horizon automatically trains and publishes the new configuration',after.revision===2&&after.latest_model.revision===2);
  check('New configuration forecast has six steps and current model identity',after.latest_forecast_run.forecast.length===6&&after.latest_forecast_run.model_id===after.current_model_id);
  check('Older checks remain available after the configuration changes',(await api(`forecasting/runs/?task=${first.id}`)).body.runs.length>0);
  await panel.getByRole('button',{name:'暂停',exact:true}).click();
  await waitTask(t=>!t?.enabled);
  check('Administrator pauses automatic checks through the form');
  await page.screenshot({path:path.join(out,'forecast-admin.png'),fullPage:false});
  check('No page JavaScript errors',proof.errors.length===0);proof.status='passed';
 }catch(e){proof.status='failed';proof.failure=e.stack;throw e}
 finally{fs.writeFileSync(path.join(out,'forecast-admin-browser.json'),JSON.stringify(proof,null,2));await browser.close()}
})().catch(e=>{console.error(e.message);process.exitCode=1});
