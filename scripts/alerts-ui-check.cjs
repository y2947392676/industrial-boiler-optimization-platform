// Read-only verification against the local application; never changes rules or acknowledges records.
const {chromium,launchOptions}=require('./browser-runtime.cjs');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),out=path.join(root,'docs/assets/alerts-2026-10-09');
const evidence=path.join(root,'docs/research/2026-10-09/alerts');
fs.mkdirSync(out,{recursive:true});fs.mkdirSync(evidence,{recursive:true});
(async()=>{
 const browser=await chromium.launch(launchOptions());
 const proof={scope:'Read-only main MySQL warning page; public historical records only',checks:[],errors:[]};
 try{
  for(const locale of ['zh','en','ru'])for(const width of [1440,375]){
   const context=await browser.newContext({viewport:{width,height:1000},reducedMotion:'reduce'});
   await context.addInitScript(lang=>localStorage.setItem('steamlab-language',lang),locale);
   const page=await context.newPage();page.on('pageerror',e=>proof.errors.push(e.message));
   await page.goto('http://127.0.0.1:8000/legacy/#/workspace/events');
   const panel=page.locator('[data-equipment-warnings]');await panel.waitFor();
   await page.waitForFunction(()=>document.querySelectorAll('[data-warning-episode]').length===2);
   assert.equal(await panel.locator('[data-warning-episode]').count(),2);
   await panel.locator('[data-warning-episode]').first().click();
   await panel.locator('.warning-facts').waitFor();
   assert((await panel.locator('.warning-facts').innerText()).includes('desuperheating_water_flow'));
   assert((await panel.locator('.warning-facts').innerText()).includes('#45670'));
   assert((await panel.locator('.warning-facts').innerText()).includes('#45672'));
   assert.equal(await panel.locator('.warning-action-form').count(),0);
   const filters=panel.locator('.warning-filters select');
   await filters.nth(1).selectOption('zhejiang_boiler_2025');
   await filters.nth(2).selectOption('steam_pressure');
   await panel.locator('.warning-empty').waitFor();
   await filters.nth(2).selectOption('desuperheating_water_flow');
   await page.waitForFunction(()=>document.querySelectorAll('[data-warning-episode]').length===2);
   await filters.nth(3).selectOption('active');
   await panel.locator('.warning-empty').waitFor();
   await filters.nth(3).selectOption('all');
   await page.waitForFunction(()=>document.querySelectorAll('[data-warning-episode]').length===2);
   await panel.locator('[data-warning-episode]').first().click();
   await panel.locator('.warning-facts').waitFor();
   await panel.locator('.warning-rules > summary').click();
   assert.equal(await panel.locator('.warning-rule-list > li').count(),1);
   assert.equal(await panel.locator('.warning-rule-form').count(),0);
   const dimensions=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));
   assert(dimensions.document<=dimensions.viewport+1,JSON.stringify(dimensions));
   await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0)});
   await page.screenshot({path:path.join(out,`warnings-${locale}-${width}.png`),fullPage:true});
   proof.checks.push({locale,width,episodes:2,trigger_sample:45670,recovery_sample:45672,filtering:true,guest_read_only:true,no_horizontal_overflow:true});
   await context.close();
  }
  assert.deepEqual(proof.errors,[]);proof.status='passed';
 }finally{
  await browser.close();fs.writeFileSync(path.join(evidence,'ui-validation.json'),JSON.stringify(proof,null,2));
 }
 console.log(JSON.stringify(proof,null,2));
})().catch(error=>{console.error(error);process.exit(1)});
