// Read-only browser checks for shared replay, event navigation and data semantics.
// Local fixture responses only; no simulation creation or external writes.
const {chromium}=require(process.env.STEAMLAB_PLAYWRIGHT || 'C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),out=path.join(root,'docs/research/2026-10-03/updated');
const url=process.env.STEAMLAB_URL||'http://127.0.0.1:8000';
assert.ok(['127.0.0.1','localhost'].includes(new URL(url).hostname));fs.mkdirSync(out,{recursive:true});
const report={passed:false,checks:[],browserErrors:[],externalRequests:[],captures:[]};
(async()=>{
const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
try{
 const page=await browser.newPage({viewport:{width:1600,height:1000},deviceScaleFactor:1,reducedMotion:'reduce'});
 await page.addInitScript(()=>{localStorage.setItem('steamlab-language','zh');localStorage.setItem('steamlab-scene','2d')});
 await page.route('**/*',r=>{const request=r.request();if(!request.url().startsWith(url)){report.externalRequests.push(request.url());return r.abort()}if(!['GET','HEAD'].includes(request.method()))return r.abort();return r.continue()});
 page.on('pageerror',e=>report.browserErrors.push(e.message));
 const responsePromise=page.waitForResponse(r=>r.url().endsWith('/api/bootstrap/'));
 await page.goto(url+'/legacy/',{waitUntil:'networkidle'});const boot=await(await responsePromise).json();
 await page.locator('.boiler-scene').waitFor();await page.locator('.play-toggle').click();
 async function seek(frame){await page.locator('.timeline').evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}))},frame);await page.waitForTimeout(120)}
 async function snap(name){await page.screenshot({path:path.join(out,name+'.png'),fullPage:true,animations:'disabled'});report.captures.push(name+'.png')}
 await seek(45);await snap('01-overview-zh');
 let text=await page.locator('main').innerText();const row=boot.simulation.timesteps[45];
 assert.ok(text.includes('现场未接入'));assert.ok(text.includes('模拟回放'));
 for(const value of [row.delivered,row.demand,row.supply])assert.ok(text.includes(value.toFixed(1)),`Current-frame value missing: ${value}`);
 assert.ok(text.includes(row.unserved.toFixed(2)), 'Shortfall matches the API to the displayed precision');
 assert.ok(await page.locator('.boiler-scene').innerText().then(s=>s.includes('kPa(a)')));
 report.checks.push('Frame 45 delivery, production, request and shortfall match the API; absolute pressure and simulation source are explicit');
 await page.locator('.scene-switch button').nth(2).click();
 text=await page.locator('main').innerText();assert.ok(text.includes('水位'));assert.ok(text.includes('温度'));
 for(const key of ['water_level','temperature']){const missing=page.locator('.op-point-table tbody tr').filter({hasText:key});assert.equal(await missing.count(),1);assert.equal(await missing.locator('td').nth(1).innerText(),'—');assert.ok((await missing.innerText()).includes('未提供'))}
 await snap('02-readings-zh');report.checks.push('Readings preserve missing water level and temperature');
 await page.locator('.scene-switch button').nth(3).click();await snap('03-events-zh');
 const event=page.locator('[data-frame]').first();const target=await event.getAttribute('data-frame');assert.ok(target!==null);await event.click();
 assert.equal(await page.locator('.timeline').inputValue(),target);await page.waitForTimeout(450);assert.equal(await page.locator('.timeline').inputValue(),target);
 report.checks.push('Event selection pauses and positions the shared replay at the event start');
 for(const language of ['EN','RU','中文']){await page.getByRole('button',{name:language,exact:true}).click();assert.equal(await page.locator('.timeline').inputValue(),target)}
 report.checks.push('Three languages preserve event and replay context');
 await seek(45);await page.locator('.scene-switch button').nth(1).click();await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
 await page.locator('.allocation-row').nth(1).click();await snap('04-3d-zh');report.checks.push('3D asset view and boiler selection work at the same replay frame');
 await page.getByRole('button',{name:'RU',exact:true}).click();await page.setViewportSize({width:1366,height:768});await snap('05-overview-ru-1366');
 await page.getByRole('button',{name:'中文',exact:true}).click();await page.setViewportSize({width:390,height:844});await page.locator('.scene-switch button').nth(0).click();await snap('06-mobile-zh');
 assert.equal(await page.evaluate(()=>Math.max(document.documentElement.scrollWidth,document.body.scrollWidth)>innerWidth+2),false,'Mobile horizontal overflow');
 report.checks.push('390px mobile layout has no document horizontal overflow');
 // Replay an explicitly labelled legacy fixture in the browser only.
 const legacy=structuredClone(boot);legacy.simulation.metadata={};
 for(const step of legacy.simulation.timesteps){delete step.delivered;delete step.unserved;delete step.events;step.boilers=[step.boilers[2],step.boilers[0],step.boilers[1]]}
 await page.route('**/api/bootstrap/',r=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(legacy)}));
 await page.setViewportSize({width:1600,height:1000});await page.reload({waitUntil:'networkidle'});await page.locator('.boiler-scene').waitFor();
 assert.ok((await page.locator('.op-kpi').nth(0).locator('.op-value').innerText()).includes('—'));
 assert.ok((await page.locator('.op-kpi').nth(3).locator('.op-value').innerText()).includes('—'));
 report.checks.push('Legacy fixture does not replace missing delivered steam with production');
 assert.equal(await page.locator('.boiler-scene .boiler-id').first().textContent(),'B3');
 await page.locator('.boiler-scene .boiler-control').first().click();
 assert.ok((await page.locator('.allocation-row.selected').innerText()).includes('B3'));
 report.checks.push('Reordered boiler records retain actual asset IDs in the diagram and selection');
 const failure=await browser.newPage({viewport:{width:1366,height:768},reducedMotion:'reduce'});
 await failure.addInitScript(()=>{localStorage.setItem('steamlab-language','zh');localStorage.setItem('steamlab-scene','3d')});
 await failure.route('**/*',r=>{if(!r.request().url().startsWith(url)||!['GET','HEAD'].includes(r.request().method()))return r.abort();if(/\.glb(?:\?|$)/.test(r.request().url()))return r.fulfill({status:503,body:'Intentional local test: 3D asset unavailable'});return r.continue()});
 await failure.goto(url+'/legacy/',{waitUntil:'networkidle'});await failure.locator('.boiler-scene').waitFor();
 assert.equal(await failure.locator('.error-banner').count(),0);await failure.close();
 report.checks.push('A deliberately failed GLB load falls back to the process view');
 assert.deepEqual(report.browserErrors,[]);assert.deepEqual(report.externalRequests,[]);report.passed=true;
}finally{fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await browser.close()}
console.log(JSON.stringify(report));
})().catch(e=>{console.error(e);process.exitCode=1});
