// Read-only browser verification against the running local MySQL application.
const {chromium,launchOptions}=require('./browser-runtime.cjs');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),out=path.join(root,'docs/assets/mysql-2026-10-09');
fs.mkdirSync(out,{recursive:true});
(async()=>{
 const browser=await chromium.launch(launchOptions()),proof={scope:'Read-only public data browser checks; no accounts, tasks or measurements written',checks:[],errors:[]};
 try{
  for(const locale of ['zh','en','ru'])for(const width of [1440,375]){
   const context=await browser.newContext({viewport:{width,height:1000},reducedMotion:'reduce'});
   await context.addInitScript(lang=>localStorage.setItem('steamlab-language',lang),locale);
   const page=await context.newPage();page.on('pageerror',e=>proof.errors.push(e.message));
   await page.goto('http://127.0.0.1:8000/legacy/#/workspace/data');
   const panel=page.locator('[data-industrial-data]');await panel.waitFor();
   await page.waitForFunction(()=>document.querySelector('.industrial-summary')?.textContent.includes('MySQL'));
   assert((await panel.innerText()).includes('864'));
   await panel.locator('.panel-head button').click();
   await panel.locator('tbody tr').first().waitFor();
   assert.equal(await panel.locator('select').nth(1).locator('option').count(),10);
   assert.equal((await panel.locator('tbody tr').first().locator('td').first().innerText()).trim(),'0');
   await panel.locator('.industrial-pagination button').nth(2).click();
   await page.waitForFunction(()=>document.querySelector('[data-industrial-data] tbody td')?.textContent==='200');
   await panel.locator('.industrial-pagination button').first().click();
   await page.waitForFunction(()=>document.querySelector('[data-industrial-data] tbody td')?.textContent==='0');
   await panel.locator('select').nth(1).selectOption('steam_pressure');
   await panel.locator('tbody tr').first().waitFor();
   const dimensions=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));
   assert(dimensions.document<=dimensions.viewport+1,JSON.stringify(dimensions));
   await page.screenshot({path:path.join(out,`industrial-${locale}-${width}.png`),fullPage:false});
   proof.checks.push({locale,width,engine:'mysql',points:10,observations:864000,pagination:true,point_selection:true,no_horizontal_overflow:true});
   await context.close();
  }
  assert.deepEqual(proof.errors,[]);
  proof.status='passed';
 }finally{
  await browser.close();
  fs.writeFileSync(path.join(root,'docs/research/2026-10-09/database/ui-validation.json'),JSON.stringify(proof,null,2));
 }
 console.log(JSON.stringify(proof,null,2));
})().catch(error=>{console.error(error);process.exit(1)});
