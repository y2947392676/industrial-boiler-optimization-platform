/* Real server pagination with synthetic records in the runner's disposable DB only. */
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),{spawnSync}=require('node:child_process');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs'),{base,out}=isolatedConfig();
const root=path.resolve(__dirname,'..'),db=process.env.STEAMLAB_TEST_DATABASE,python=process.env.STEAMLAB_TEST_PYTHON;
if(!db||!python||path.resolve(db)===path.join(root,'backend/db.sqlite3')||!path.isAbsolute(db)||path.basename(db)!=='isolated.sqlite3')throw Error('Explicit isolated test database and Python are required');
const fixture=String.raw`
import os,json,datetime,pathlib
os.environ['DJANGO_SETTINGS_MODULE']='config.settings'
import django; django.setup()
from django.conf import settings
from django.contrib.auth import get_user_model
from api.models import Experiment
from jobs.models import Job
assert pathlib.Path(settings.DATABASES['default']['NAME']).resolve()==pathlib.Path(os.environ['STEAMLAB_TEST_DATABASE']).resolve()
owner=get_user_model().objects.create(username='history-fixture-owner');owner.set_unusable_password();owner.save()
rows=[{'minute':i+1,'demand':40.,'supply':40.,'pressure':10.,'fuel':2000.,'efficiency':.9,'boilers':[{'id':'B1','name':'Fixture boiler','load':.7,'steam':40.,'fuel':2000.,'available':True}]} for i in range(30)]
config={'scenario':'steady','strategy':'balanced','horizon':30,'seed':123,'demand_scale':1.}
kpis={'fuel_kg':1000.,'steam_t':20.,'tracking_mae':0.,'pressure_min':10.,'pressure_max':10.,'mean_efficiency':.9}
record={'configuration':config,'timesteps':rows,'kpis':kpis,'boilers':[{'id':'B1','name':'Fixture boiler','capacity':60.}], 'baseline':{'timesteps':rows,'kpis':kpis,'strategy':'fixture'},'comparison':{},'metadata':{'kind':'synthetic_history_test','fixture':True,'units':{'pressure':'bar'},'assumptions':['Synthetic history pagination fixture, not physical evidence.']}}
start=datetime.datetime(2026,9,1,0,0,tzinfo=datetime.timezone.utc);ids=[]
for i in range(65):
 c={**config,'scenario':['steady','surge','derating'][i%3]};r={**record,'configuration':c}
 e=Experiment.objects.create(configuration=c,kpis=kpis,metadata=record['metadata'],result=r);Experiment.objects.filter(pk=e.pk).update(created_at=start+datetime.timedelta(minutes=i));ids.append(e.id)
for i in range(125):
 c={**config,'scenario':['steady','surge','derating'][i%3]}
 j=Job.objects.create(owner=owner,kind='simulation',status='succeeded',configuration=c,idempotency_key='history-'+str(i),payload_sha256='0'*64,result={**record,'configuration':c},finished_at=start+datetime.timedelta(minutes=i+1))
 Job.objects.filter(pk=j.pk).update(created_at=start+datetime.timedelta(minutes=i))
print(json.dumps({'experiments':65,'jobs':125,'oldest_id':ids[0]}))
`;
const created=spawnSync(python,['-c',fixture],{cwd:path.join(root,'backend'),env:process.env,encoding:'utf8',windowsHide:true});
if(created.status!==0)throw Error(created.stderr||created.stdout);const seeded=JSON.parse(created.stdout.trim());
const checks=[],errors=[];function check(name,value=true){assert.ok(value,name);checks.push({name,passed:true})}
(async()=>{
 const browser=await chromium.launch(launchOptions()),context=await browser.newContext({viewport:{width:1536,height:960}}),page=await context.newPage();
 page.on('pageerror',e=>errors.push(e.message));await page.addInitScript(()=>localStorage.setItem('steamlab-language','zh'));
 const api=async url=>{const r=await context.request.get(base+'/api/'+url);assert.equal(r.status(),200);return r.json()};
 try{
  const all=await api('experiments/?page_size=20');check('Server exposes complete total beyond previous 50 cap',all.total>=65&&all.experiments.length===20&&all.total_pages>=4);
  const last=await api('experiments/?page=9999&page_size=20');check('Stable last page reaches oldest saved experiment',last.experiments.at(-1).id===seeded.oldest_id&&!last.has_next);
  check('Summary excludes full trajectory payload',all.experiments.every(e=>e.result===undefined&&e.timesteps===undefined));
  const tasks=await api('jobs/?page_size=20');check('Task total exceeds previous 100 cap with real pagination',tasks.total>=125&&tasks.jobs.length===20&&tasks.total_pages>=7);
  await page.goto(base+'/legacy/#/workspace/overview',{waitUntil:'networkidle'});await page.locator('.operator-workspace').waitFor();
  await page.locator('[data-nav="experiments"]').click();const work=page.locator('[data-workspace="experiments"]');await work.locator('tbody tr').first().waitFor();
  const initialId=await work.locator('tbody tr input[type=checkbox]').first().getAttribute('aria-label');await work.locator('tbody tr input[type=checkbox]').first().check();
  await work.getByRole('button',{name:'末页',exact:true}).click();await page.waitForFunction(id=>Array.from(document.querySelectorAll('[data-workspace="experiments"] .result-table tbody tr strong')).some(x=>x.textContent==='#'+id),seeded.oldest_id);
  const oldest=work.locator('.result-table tbody tr').filter({has:page.locator('strong',{hasText:new RegExp('^#'+seeded.oldest_id+'$')})}).first();await oldest.locator('input').check();
  await work.locator('.comparison-status').waitFor();check('Comparison selection survives server page change',await work.locator('input:checked').count()===1&&await work.locator('.comparison-status').isVisible()&&!!initialId);
  await page.screenshot({path:path.join(out,'history-older-records.png')});
  await oldest.getByRole('button',{name:/打开回放/}).click();await page.locator('[data-workspace="control"]').waitFor();
  const run=await api(`experiments/${seeded.oldest_id}/`);check('Legacy record replays without fabricating delivered data',!Object.hasOwn(run.timesteps[0],'delivered')&&await page.locator('[data-workspace="control"]').isVisible());
  await page.locator('[data-nav="experiments"]').click();await work.locator('[data-history-filters]').waitFor();
  await work.locator('[data-history-filters] select').selectOption('derating');await work.locator('input[type=date]').nth(0).fill('2026-09-01');await work.locator('input[type=date]').nth(1).fill('2026-09-01');
  await work.getByRole('button',{name:'应用筛选',exact:true}).click();await page.waitForFunction(()=>document.querySelector('[data-workspace="experiments"] [data-pagination]')?.textContent?.includes('21 条记录'));
  check('Combined scenario/date filters search all history',await work.locator('[data-pagination]').innerText().then(x=>x.includes('21 条记录')));await page.screenshot({path:path.join(out,'history-filtered.png')});
  await page.locator('[data-operations-open]').click();await page.locator('[data-ops-tab="tasks"]').click();const ops=page.locator('[data-operations-center]');await ops.locator('.job-card').first().waitFor();
  await ops.getByRole('button',{name:'末页',exact:true}).click();await page.waitForFunction(()=>document.querySelector('[data-operations-center] [data-page-next]')?.disabled===true);check('Task UI reaches records beyond first 100',await ops.locator('.job-card').count()>0);await page.screenshot({path:path.join(out,'tasks-paginated.png')});
  await page.keyboard.press('Escape');
  for(const locale of ['ru','en','zh']){
   await page.locator('.header-language select').selectOption(locale);await page.setViewportSize({width:390,height:844});await page.waitForTimeout(250);
   check(`History filters and paging fit 390px in ${locale}`,await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await page.screenshot({path:path.join(out,`history-${locale}-390.png`)});
  }
  check('No browser runtime errors',errors.length===0);
  fs.writeFileSync(path.join(out,'history-verification.json'),JSON.stringify({passed:true,fixture_kind:'synthetic records in isolated SQLite via real API',seeded,checks,errors},null,2));console.log(JSON.stringify({passed:true,checks:checks.length}));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
