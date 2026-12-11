/* Read-only checks of the user's existing local service; never submits work. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),Module=require('node:module');
const {chromium,launchOptions}=require('./browser-runtime.cjs');
const root=path.resolve(__dirname,'..'),base=process.env.STEAMLAB_TEST_URL||process.env.STEAMLAB_URL||'http://127.0.0.1:8000',out=process.env.STEAMLAB_TEST_OUTPUT||path.join(root,'tmp/auth-2026-10-04/live');
assert.ok(['127.0.0.1','localhost'].includes(new URL(base).hostname));fs.mkdirSync(out,{recursive:true});
const ts=Module.createRequire(path.join(root,'frontend/package.json'))('typescript'),file=path.join(root,'frontend/src/contracts.ts'),compiled=new Module(file,module);
compiled._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const {parseExperiment,parseBootstrap,parseExperimentPage}=compiled.exports,checks=[],errors=[],writes=[];
function check(name,value=true){assert.ok(value,name);checks.push({name,passed:true})}
async function api(route){const r=await fetch(base+'/api/'+route);assert.equal(r.status,200);return r.json()}
(async()=>{
 const health=await api('ops/health/');check('Web database and worker are ready',health.status==='ready');
 const boot=parseBootstrap(await api('bootstrap/'));check('Current bootstrap satisfies read contract',boot.simulation.timesteps.length===120);
 const first=parseExperimentPage(await api('experiments/'));let runs=[...first.experiments];for(let i=2;i<=first.total_pages;i++)runs.push(...parseExperimentPage(await api('experiments/?page='+i)).experiments);
 check('Every existing record is reachable through paginated API',runs.length===first.total&&new Set(runs.map(x=>x.id)).size===runs.length);
 let legacy=0;for(const summary of runs){const raw=await api(`experiments/${summary.id}/`),serialized=JSON.stringify(raw),parsed=parseExperiment(raw);assert.equal(parsed.experiment_id,summary.id);assert.equal(JSON.stringify(parsed),serialized);if(parsed.timesteps[0].delivered===undefined)legacy++}
 check('All original result formats pass without rewriting or fabricating fields');
 const evidence=await api('engineering/');check('Model/control evidence still matches installed scientific code',evidence.source_hashes_valid===true);
 const browser=await chromium.launch(launchOptions()),page=await browser.newPage({viewport:{width:1536,height:960},reducedMotion:'reduce'});page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/api/**',route=>{if(route.request().method()!=='GET'){writes.push(route.request().url());return route.abort()}return route.continue()});
 await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
 try{
  await page.goto(base+'/legacy/',{waitUntil:'networkidle'});await page.locator('[data-auth-page]').waitFor();
  check('Anonymous entry shows independent login with a guest option',await page.locator('[data-auth-guest]').isVisible());
  await page.screenshot({path:path.join(out,'login-1536.png')});
  await page.locator('[data-auth-guest]').click();await page.locator('.operator-workspace').waitFor();
  check('Review defaults to collapsed details',!(await page.locator('[data-review-expanded]').isVisible()));
  await page.screenshot({path:path.join(out,'overview-1536.png')});
  await page.setViewportSize({width:1366,height:768});await page.screenshot({path:path.join(out,'overview-1366.png')});
  const workspaceSelectors={1:'[data-workspace="data"]',2:'[data-forecast-workspace]',3:'[data-workspace="optimize"]',4:'[data-workspace="control"]',5:'[data-workspace="experiments"]'};
  for(const index of [1,2,3,4,5]){await page.locator('.nav-item').nth(index).click();await page.locator(workspaceSelectors[index]).waitFor();await page.waitForTimeout(150);check(`Workspace ${index+1} renders without global error`,await page.locator('.console-main>.error-banner').count()===0)}
  await page.screenshot({path:path.join(out,'experiments.png')});
  await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="health"]').click();await page.locator('.health-grid').waitFor();await page.screenshot({path:path.join(out,'service-status.png')});
  check('Health page exposes historical verification meaning',await page.locator('.backup-card').innerText().then(s=>s.includes('文件元数据')));
  check('No mutations requested by the read-only smoke',writes.length===0);check('No browser runtime errors',errors.length===0);
  const report={status:'passed',scope:'Actual main service, GET-only. No authentication, job, review or backup write.',checks,errors,writes,records_validated:runs.length,legacy_records_with_absent_delivery:legacy,last_backup:health.last_backup.status,model_evidence_status:evidence.status};
  fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));console.log(JSON.stringify(report));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
