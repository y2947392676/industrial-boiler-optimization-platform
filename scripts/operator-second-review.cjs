// Browser-only regression fixtures: no persisted runs, POSTs or external calls.
const {chromium}=require(process.env.STEAMLAB_PLAYWRIGHT || 'C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..'),out=path.join(root,'tmp/second-review-2026-10-04/ux');
const url=process.env.STEAMLAB_URL||'http://127.0.0.1:8000';
assert.ok(['127.0.0.1','localhost'].includes(new URL(url).hostname));fs.mkdirSync(out,{recursive:true});
const report={passed:false,checks:[],browserErrors:[],captures:[],overflows:[]};
const check=(name,value)=>{assert.ok(value,name);report.checks.push(name)};
(async()=>{
 const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1536,height:960},deviceScaleFactor:1,reducedMotion:'reduce'});
  await page.addInitScript(()=>localStorage.setItem('steamlab-language','ru'));
  await page.route('**/*',r=>{if(!r.request().url().startsWith(url)||!['GET','HEAD'].includes(r.request().method()))return r.abort();return r.continue()});
  page.on('pageerror',e=>report.browserErrors.push(e.message));
  const responsePromise=page.waitForResponse(r=>r.url().endsWith('/api/bootstrap/'));
  await page.goto(url+'/legacy/',{waitUntil:'networkidle'});const boot=await(await responsePromise).json();
  await page.locator('.boiler-scene').waitFor();
  async function snap(name){await page.evaluate(()=>window.scrollTo(0,0));await page.waitForTimeout(60);await page.screenshot({path:path.join(out,name+'.png'),fullPage:true,animations:'disabled'});report.captures.push(name+'.png')}
  async function seek(frame){await page.locator('.timeline').evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}))},frame);await page.waitForTimeout(60)}
  async function dimensions(name){const value=await page.evaluate(()=>({width:innerWidth,scroll:Math.max(document.documentElement.scrollWidth,document.body.scrollWidth)}));check(name+' has no horizontal page overflow',value.scroll<=value.width+2)}
  for(const width of [1536,1024,390]){await page.setViewportSize({width,height:width===390?844:960});await snap('overview-ru-'+width);await dimensions('Russian overview '+width)}
  if(process.env.STEAMLAB_CAPTURE_ONLY==='1'){report.passed=true;return}
  await page.locator('.play-toggle').click();await page.waitForTimeout(420);check('Replay advances while playing',Number(await page.locator('.timeline').inputValue())>0);
  const event=page.locator('.op-lane-track [data-frame]').first(),target=await event.getAttribute('data-frame');await event.click();
  check('Event pauses at its first frame',await page.locator('.timeline').inputValue()===target);await page.waitForTimeout(440);check('Event seek stays paused',await page.locator('.timeline').inputValue()===target);
  await page.locator('.op-view-tabs button[data-view="process"]').focus();await page.keyboard.press('End');check('Tab keyboard navigation reaches events',await page.locator('.op-view-tabs button[data-view="events"]').getAttribute('aria-selected')==='true');
  await page.getByRole('button',{name:'EN',exact:true}).click();await seek(20);await page.getByRole('button',{name:'中文',exact:true}).click();check('Language change preserves replay cursor',await page.locator('.timeline').inputValue()==='20');
  await page.locator('.op-scenarios button').first().click();check('Selecting a scenario marks configuration pending',await page.locator('.op-pending').isVisible());check('Selecting a scenario keeps existing replay position',await page.locator('.timeline').inputValue()==='20');
  check('Recorded scenario stays distinct from pending scenario',(await page.locator('.op-record-context').innerText()).includes('需求突增'));
  check('Recorded duration and seed are visible',(await page.locator('.op-record-context').innerText()).includes('120')&&(await page.locator('.op-record-context').innerText()).includes('42'));
  await page.locator('.op-view-tabs button[data-view="process"]').click();await page.locator('.boiler-control').nth(2).click();check('Process selection updates device inspector',(await page.locator('.op-selected-title').innerText()).includes('B3'));
  await page.locator('.op-view-tabs button[data-view="3d"]').click();await page.locator('.boiler-scene-3d[aria-busy="false"]').waitFor();
  check('3D detail retains selected asset',(await page.locator('.scene-3d-heading strong').innerText()).includes('B3'));check('3D detail retains replay position',await page.locator('.timeline').inputValue()==='20');await snap('3d-zh-390');
  await page.getByRole('button',{name:'RU',exact:true}).click();await page.locator('.nav-item').nth(4).click();await page.locator('[data-workspace="control"]').waitFor();
  for(const width of [1024,390]){await page.setViewportSize({width,height:width===390?844:960});await snap('control-ru-'+width);await dimensions('Russian control '+width)}
  // Partial records retain trustworthy values while missing fields remain unknown.
  const fixture=structuredClone(boot);fixture.simulation.timesteps[0].boilers[0].load=null;fixture.simulation.timesteps[0].boilers[0].steam=null;fixture.simulation.timesteps[0].boilers[1].load=0;fixture.simulation.timesteps[0].boilers[2].steam=0;fixture.simulation.timesteps[0].delivered=null;fixture.simulation.timesteps[0].unserved=null;
  fixture.simulation.timesteps[1]=null;fixture.simulation.baseline.timesteps.shift();
  await page.route('**/api/bootstrap/',r=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(fixture)}));
  await page.setViewportSize({width:1024,height:960});await page.reload({waitUntil:'networkidle'});
  await page.locator('.boiler-scene').waitFor();check('Partial load data does not hide the process view',await page.locator('.boiler-control').count()===3);
  check('Missing load is unknown',(await page.locator('.boiler-control').first().innerText()).includes('—'));
  check('A recorded zero load remains zero',(await page.locator('.boiler-control').nth(1).innerText()).includes('0%'));
  check('Missing delivery stays unknown',(await page.locator('[data-metric="delivered"] .op-value').innerText()).includes('—'));
  check('Unknown production has no flow animation',await page.locator('.boiler-flow[data-boiler="B1"].has-flow').count()===0);
  check('Stored-heat production can flow at zero firing demand',await page.locator('.boiler-flow[data-boiler="B2"].has-flow').count()===1);
  check('Zero production has no flow animation',await page.locator('.boiler-flow[data-boiler="B3"].has-flow').count()===0);
  check('Unknown delivery has no flow animation',await page.locator('.delivery-link .has-flow').count()===0);
  const overviewFlow=page.locator('.op-trends [data-trend-chart]').first();await overviewFlow.locator('[aria-expanded]').click();
  check('Missing baseline instant is a gap, not next-row PI data',(await overviewFlow.locator('.trend-reading dl>div').last().locator('dd').innerText()).includes('—'));
  await snap('partial-overview-ru');
  await seek(1);check('Malformed frame remains a gap in replay',(await page.locator('.op-timecode').innerText()).includes('—'));
  await page.locator('.nav-item').nth(4).click();await page.locator('[data-workspace="control"]').waitFor();await snap('partial-control-ru');
  check('Control replay tolerates a missing frame',await page.locator('.playback-dock').isVisible());
  check('Missing time uses a labeled index axis',(await page.locator('[data-workspace="control"]').innerText()).includes('номера примеров'));
  // Replay a real saved advanced run using GET only; never generate a new run.
  const advancedResponse=await page.request.get(url+'/api/experiments/'+(process.env.STEAMLAB_ADVANCED_RUN||'20')+'/');assert.ok(advancedResponse.ok(),'A recorded advanced run is required for the stale-measurement regression');
  const advancedRun=await advancedResponse.json(),staleFrame=advancedRun.timesteps.findIndex(r=>r.control_diagnostics?.fallback_reason==='stale_measurement_hold'),plannedFrame=advancedRun.timesteps.findIndex(r=>Array.isArray(r.control_diagnostics?.planned_loads));
  assert.ok(staleFrame>0&&plannedFrame>=0,'Recorded run contains both holding and planning decisions');
  report.advancedReplay={experiment_id:advancedRun.experiment_id,source:'GET experiment detail; browser-only bootstrap substitution',stale_frame:staleFrame,stale_minute:advancedRun.timesteps[staleFrame].minute,planned_frame:plannedFrame};
  await page.route('**/api/bootstrap/',r=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify({...boot,simulation:advancedRun})}));
  await page.reload({waitUntil:'networkidle'});await page.locator('.timeline').waitFor();await seek(staleFrame);await page.locator('.nav-item').nth(4).click();
  check('Stale measurement explicitly reports held command',(await page.locator('[data-control-plan]').innerText()).includes('удерживается предыдущее задание'));
  check('Stale measurement has no fabricated plan chart or axis warning',await page.locator('[data-control-plan] [data-trend-chart], [data-control-plan] .trend-axis-warning').count()===0);
  check('Stale step retains all four tracking, pressure, command and heat charts',await page.locator('[data-workspace="control"] .two-column [data-trend-chart]').count()===4);
  check('The recorded advanced run has no spurious time-axis warning',await page.locator('[data-workspace="control"] .trend-axis-warning').count()===0);
  check('Held-command text agrees with recorded applied commands',JSON.stringify(advancedRun.timesteps[staleFrame].boilers.map(b=>b.control))===JSON.stringify(advancedRun.timesteps[staleFrame-1].boilers.map(b=>b.control)));
  await snap('advanced-stale-ru-1024');
  await page.locator('.panel:has([data-control-plan])').screenshot({path:path.join(out,'advanced-stale-decision-ru.png')});report.captures.push('advanced-stale-decision-ru.png');
  for(const [label,expected] of [['中文','未求解新的预测计划'],['EN','No new predictive plan was solved'],['RU','Новый прогнозный план не рассчитывался']]){await page.getByRole('button',{name:label,exact:true}).click();check('Stale-plan explanation is localized: '+label,(await page.locator('[data-control-plan]').innerText()).includes(expected));}
  await page.locator('.playback-dock input[type="range"]').evaluate((el,v)=>{el.value=String(v);el.dispatchEvent(new Event('input',{bubbles:true}))},plannedFrame);
  check('A recorded plan reappears at a solved step',await page.locator('[data-control-plan] [data-trend-chart]').count()===1);await snap('advanced-plan-ru-1024');
  await page.locator('.panel:has([data-control-plan])').screenshot({path:path.join(out,'advanced-solved-decision-ru.png')});report.captures.push('advanced-solved-decision-ru.png');
  const failure=await browser.newPage({viewport:{width:1024,height:960},reducedMotion:'reduce'});failure.on('pageerror',e=>report.browserErrors.push(e.message));
  await failure.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
  await failure.route('**/*',r=>{if(!r.request().url().startsWith(url)||!['GET','HEAD'].includes(r.request().method()))return r.abort();if(/\.glb(?:\?|$)/.test(r.request().url()))return r.fulfill({status:503,body:'Intentional local test: 3D asset unavailable'});return r.continue()});
  await failure.goto(url+'/legacy/',{waitUntil:'networkidle'});await failure.locator('.boiler-scene').waitFor();await failure.locator('.op-view-tabs button[data-view="3d"]').click();await failure.locator('.op-scene-warning').waitFor();
  check('Failed 3D asset falls back to usable process view',await failure.locator('.boiler-scene').isVisible());await failure.evaluate(()=>window.scrollTo(0,0));await failure.screenshot({path:path.join(out,'3d-fallback-zh.png'),fullPage:true});report.captures.push('3d-fallback-zh.png');await failure.close();
  check('No browser render errors',report.browserErrors.length===0);
  report.passed=true;
 }finally{fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await browser.close();console.log(JSON.stringify(report))}
})().catch(e=>{console.error(e);process.exitCode=1});
