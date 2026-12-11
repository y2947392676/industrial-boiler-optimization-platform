// Read-only checks on the user-facing local service. Never creates an account or task.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const out=path.resolve(__dirname,'../tmp/reliability-2026-10-04/live');fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch({executablePath:process.env.CHROME_PATH||'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 const page=await browser.newPage({viewport:{width:1536,height:960}}),errors=[],mutations=[],checks=[];
 page.on('pageerror',error=>errors.push(error.message));page.on('request',r=>{if(r.method()==='POST')mutations.push(r.url())});
 try{
  await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
  await page.goto('http://127.0.0.1:8000/legacy/',{waitUntil:'networkidle'});await page.locator('.operator-workspace').waitFor();
  await page.screenshot({path:path.join(out,'overview-zh.png'),fullPage:true});
  for(let i=0;i<6;i++){await page.locator('.nav-item').nth(i).click();await page.waitForTimeout(200);assert.equal(await page.locator('.error-banner').count(),0);checks.push(`workspace ${i+1} readable`)}
  await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="health"]').click();await page.locator('.health-grid').waitFor();
  const health=await(await page.request.get('http://127.0.0.1:8000/api/ops/health/')).json();assert.equal(health.status,'ready');checks.push('web database worker health ready');
  await page.screenshot({path:path.join(out,'runtime-zh.png')});
  await page.locator('[data-ops-tab="account"]').click();await page.locator('input[name="password-confirm"]').waitFor();checks.push('first administrator setup ready without predefined credentials');
  await page.screenshot({path:path.join(out,'first-account-zh.png')});
  await page.keyboard.press('Escape');await page.locator('[role="dialog"]').waitFor({state:'detached'});checks.push('dialog closes by keyboard');
  assert.equal(mutations.length,0);assert.equal(errors.length,0);checks.push('no POST and no uncaught JavaScript errors');
  fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify({status:'passed',checks,errors,mutations,health},null,2));console.log(JSON.stringify({passed:checks.length}));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
