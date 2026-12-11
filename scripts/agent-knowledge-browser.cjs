// Actual chat + saved context checks. Offline script answers are not LLM quality.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
const knowledgeVersion=JSON.parse(fs.readFileSync(path.join(__dirname,'../backend/assistant/knowledge/manifest.json'),'utf8')).version;
const report={fixture_only:true,checks:[],screenshots:[],errors:[],externalRequests:[],runs:[]};
function check(name,value){assert.ok(value,name);report.checks.push(name);console.log('PASS '+name)}
(async()=>{
 const browser=await chromium.launch(launchOptions());
 let currentPage;
 try{
  for(const lang of ['zh','en','ru']){
   const context=await browser.newContext({viewport:{width:1440,height:1000}});
   await context.route('**/*',route=>{if(new URL(route.request().url()).origin!==new URL(base).origin){report.externalRequests.push(route.request().url());return route.abort()}return route.continue()});
   const page=await context.newPage();currentPage=page;
   page.on('pageerror',error=>report.errors.push(error.message));
   await page.addInitScript(value=>localStorage.setItem('steamlab-language',value),lang);
   await page.goto(base+'/legacy/#/login?next=data');
   await page.locator('input[name="username"]').fill('fixture-operator');
   await page.locator('input[name="password"]').fill('Agent-Offline-2026!');
   await page.locator('[data-auth-submit]').click();
   await page.waitForURL('**/#/workspace/data');
   await page.locator('[data-agent-launcher]').click();
   const chat=page.locator('[data-agent-chat]');
   const input=chat.locator('[data-agent-question]');
   await input.waitFor();
   await page.waitForFunction(()=>!document.querySelector('[data-agent-chat] [data-agent-question]').disabled);
   const cases={
    zh:[['这个系统做什么？','锅炉运行'],['预测数据从哪里来？','浙江'],['预测不更新应该查哪里？','后台服务状态']],
    en:[['What does this system do?','boiler operations'],['Where does the forecast data come from?','Zhejiang'],['Forecast is not updating, what should I check?','Service status']],
    ru:[['Что делает эта система?','котельной'],['Откуда данные для прогноза?','Чжэцзяна'],['Прогноз не обновляется, что проверить?','службы мониторинга']],
   }[lang];
   for(const [question,expected] of cases){
    await input.fill(question);
    const submitted=page.waitForResponse(r=>r.url().endsWith('/api/assistant/agent/runs/')&&r.request().method()==='POST');
    await chat.locator('[data-agent-send]').click();
    const response=await submitted;check('accepted '+lang+' '+question,response.status()===202);
    const submittedRow=await response.json();
    let row;
    for(let i=0;i<100;i++){
     row=await (await context.request.get(base+`/api/assistant/agent/runs/${submittedRow.id}/`)).json();
     if(!['queued','running'].includes(row.status))break;
     await new Promise(resolve=>setTimeout(resolve,150));
    }
    check('offline knowledge run succeeds '+lang+' '+question,row.status==='succeeded');
    check('no runtime tool calls invented '+lang+' '+question,row.tool_calls===0&&row.model_requests===1);
    const contextStep=row.steps.find(s=>s.kind==='context');
    check('context step saved '+lang+' '+question,contextStep?.tool_name==='platform_knowledge'&&!!contextStep.evidence_id);
    await chat.locator('[data-current-turn] [data-agent-answer]').waitFor();
    // The UI polls separately from the API; wait for this answer's source text.
    await page.waitForFunction(text=>document.querySelector('[data-current-turn] [data-agent-answer]')?.textContent.includes(text),expected);
    check('localized documentation shown '+lang+' '+question,true);
    await chat.locator('[data-current-turn] [data-agent-answer] button').first().click();
    await chat.locator('[data-current-turn] .agent-evidence pre').waitFor();
    check('knowledge citation opens saved version '+lang+' '+question,
        (await chat.locator('[data-current-turn] .agent-evidence pre').innerText()).includes(knowledgeVersion));
    const evidence=await (await context.request.get(base+`/api/assistant/agent/evidence/${contextStep.evidence_id}/`)).json();
    report.runs.push({id:row.id,language:lang,question,tool_calls:row.tool_calls,version:evidence.payload.data.version,context_sha256:evidence.sha256});
   }
   await page.screenshot({path:path.join(out,'knowledge-'+lang+'.png')});report.screenshots.push('knowledge-'+lang+'.png');
   await context.close();currentPage=null;
  }
  check('no browser errors',report.errors.length===0);
  check('no external requests',report.externalRequests.length===0);
 }catch(error){if(currentPage)await currentPage.screenshot({path:path.join(out,'failure.png'),fullPage:true});report.failure=String(error);throw error}
 finally{fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
