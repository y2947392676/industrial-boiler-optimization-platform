const fs=require('node:fs'),path=require('node:path');
const {chromium,launchOptions}=require('./browser-runtime.cjs');
const root=path.resolve(__dirname,'..');
const out=path.resolve(process.env.SHARE_TEST_OUTPUT||path.join(root,'docs/research/2026-10-15/temporary-share'));
(async()=>{
 const session=JSON.parse(fs.readFileSync(path.join(root,'tmp/share/session.json'),'utf8'));
 if(session.status!=='ready'||!/^https:\/\/[a-z0-9-]+\.(?:lhr\.life|tunnl\.gg|tunnelhunt\.ru)$/.test(session.url))throw Error('Temporary URL is not ready');
 fs.mkdirSync(out,{recursive:true});
 const browser=await chromium.launch({...launchOptions(),...(process.env.SHARE_TEST_PROXY?{proxy:{server:process.env.SHARE_TEST_PROXY}}:{})});
 const context=await browser.newContext({viewport:{width:1440,height:960}});
 const page=await context.newPage();
 const errors=[],badResponses=[],failedRequests=[];
 page.on('pageerror',error=>errors.push(error.message));
 page.on('response',response=>{if(response.status()>=400)badResponses.push({url:response.url(),status:response.status()})});
 page.on('requestfailed',request=>failedRequests.push({url:request.url(),reason:request.failure()?.errorText}));
 const checks=[];
 try{
  await page.goto(session.url+'/legacy/#/workspace/overview',{waitUntil:'domcontentloaded',timeout:30000});
  if(!await page.locator('#app').count()){
   fs.writeFileSync(path.join(out,'provider-first-visit.txt'),await page.locator('body').innerText());
   const proceed=page.getByRole('button',{name:/continue|visit|proceed|继续|продолж/i}).or(page.getByRole('link',{name:/continue|visit|proceed|继续|продолж/i}));
   if(await proceed.count())await proceed.first().click();
  }
  await page.waitForFunction(()=>['ready','failed'].includes(document.querySelector('[data-plant-loader]')?.getAttribute('data-state')),{},{timeout:75000});
  if(await page.locator('[data-plant-load-error]').count())throw Error('3D failed: '+await page.locator('[data-plant-load-error]').textContent());
  await page.locator('.plant-cover').waitFor({state:'hidden',timeout:120000});
  await page.waitForTimeout(2000);
  checks.push({route:'overview',title:await page.title(),text:(await page.locator('body').innerText()).slice(0,650),canvas:await page.locator('canvas').count()});
  await page.screenshot({path:path.join(out,'public-overview.png'),fullPage:true});
  for(const route of (process.argv.includes('--overview-only')?[]:['events','data','forecast','optimize','control','experiments','tasks','settings'])){
   await page.goto(session.url+'/legacy/#/workspace/'+route,{waitUntil:'domcontentloaded',timeout:30000});
   await page.waitForTimeout(1200);
   checks.push({route,text:(await page.locator('body').innerText()).slice(0,260)});
  }
  const report={base:session.url,checks,errors,badResponses,failedRequests};
  fs.writeFileSync(path.join(out,process.argv.includes('--overview-only')?'final-public-overview-check.json':'public-browser-checks.json'),JSON.stringify(report,null,2));
  console.log(JSON.stringify(report));
  if(errors.length||badResponses.length||await page.locator('.error-banner').count())process.exitCode=1;
 }catch(error){fs.writeFileSync(path.join(out,'browser-failure.txt'),String(error)+'\n'+await page.locator('body').innerText().catch(()=>''));fs.writeFileSync(path.join(out,'failure-network.json'),JSON.stringify({errors,badResponses,failedRequests},null,2));await page.screenshot({path:path.join(out,'browser-failure.png')}).catch(()=>{});throw error}
 finally{await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
