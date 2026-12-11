// Browser queries actual isolated records. The offline routing itself is scripted.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,launchOptions,isolatedConfig}=require('./browser-runtime.cjs');
const {base,out}=isolatedConfig();
const report={fixture_only:true,checks:[],screenshots:[],runs:[],errors:[],externalRequests:[]};
function check(name,value){assert.ok(value,name);report.checks.push(name);console.log('PASS '+name)}
(async()=>{
 const browser=await chromium.launch(launchOptions());let page;
 try{
  for(const lang of ['zh','en','ru']){
   const context=await browser.newContext({viewport:{width:1440,height:1000}});
   await context.route('**/*',route=>{if(new URL(route.request().url()).origin!==new URL(base).origin){report.externalRequests.push(route.request().url());return route.abort()}return route.continue()});
   page=await context.newPage();page.on('pageerror',error=>report.errors.push(error.message));
   await page.addInitScript(value=>localStorage.setItem('steamlab-language',value),lang);
   await page.goto(base+'/legacy/#/login?next=data');
   await page.locator('input[name="username"]').fill('fixture-operator');
   await page.locator('input[name="password"]').fill('Agent-Offline-2026!');
   await page.locator('[data-auth-submit]').click();await page.waitForURL('**/#/workspace/data');
   await page.locator('[data-workspace="data"]').waitFor();
   await page.locator('[data-agent-launcher]').click();
   const chat=page.locator('[data-agent-chat]'),input=chat.locator('[data-agent-question]');
   await page.waitForFunction(()=>document.querySelector('[data-agent-chat] [data-agent-question]')&&!document.querySelector('[data-agent-chat] [data-agent-question]').disabled);
   const cases={zh:[['为什么预测没更新？','暂停状态'],['查看近期错误摘要','错误类别']],
    en:[['Why is the forecast not updating?','task is paused'],['Show recent error summary','error category']],
    ru:[['Почему прогноз не обновляется?','приостановлена'],['Покажи сводку недавних ошибок','Категория']]}[lang];
   for(const [question,expected] of cases){
    await input.fill(question);
    const submitted=page.waitForResponse(r=>r.url().endsWith('/api/assistant/agent/runs/')&&r.request().method()==='POST');
    await chat.locator('[data-agent-send]').click();
    const response=await submitted;check('question accepted '+lang+' '+question,response.status()===202);
    const initial=await response.json();let row;
    for(let i=0;i<130;i++){
     row=await(await context.request.get(base+`/api/assistant/agent/runs/${initial.id}/`)).json();
     if(!['queued','running'].includes(row.status))break;
     await new Promise(resolve=>setTimeout(resolve,150));
    }
    check('runtime answer succeeded '+lang+' '+question,row.status==='succeeded');
    const names=row.steps.filter(s=>s.kind==='tool'&&s.status==='succeeded').map(s=>s.tool_name);
    const diagnostic=question===cases[0][0];
    check('actual allowed query route '+lang+' '+question,
      diagnostic?['get_system_status','get_forecast_status','get_measurements','get_error_summary'].every(name=>names.includes(name)):names.join()==='get_error_summary');
    await page.waitForFunction(q=>document.querySelector('[data-agent-chat] [data-current-turn] .agent-user-message p')?.textContent===q,question);
    await page.waitForFunction(text=>document.querySelector('[data-agent-chat] [data-current-turn] [data-agent-answer]')?.textContent.includes(text),expected);
    check('localized answer visible '+lang+' '+question,true);
    const step=row.steps.find(s=>s.tool_name===(diagnostic?'get_system_status':'get_error_summary'));
    const evidence=await(await context.request.get(base+`/api/assistant/agent/evidence/${step.evidence_id}/`)).json();
    if(diagnostic){
     const data=evidence.payload.data;
     check('paused task read from DB '+lang,data.points[0].forecast_tasks[0].enabled===false&&data.points[0].forecast_task_count===1);
     check('missing model read from DB '+lang,data.points[0].forecast_tasks[0].model_id===null);
     check('missing monitor heartbeat stays unknown '+lang,data.services.monitor.status==='unavailable');
     const errorStep=row.steps.find(s=>s.tool_name==='get_error_summary');
     const errorEvidence=await(await context.request.get(base+`/api/assistant/agent/evidence/${errorStep.evidence_id}/`)).json();
     check('training failure category read from DB '+lang,errorEvidence.payload.data.records.some(r=>r.code==='insufficient_contiguous_data'));
     const answer=await chat.locator('[data-current-turn] [data-agent-answer]').innerText();
     check('answer does not assert stopped process '+lang,answer.includes({zh:'尚不能断定',en:'not proven stopped',ru:'остановка процесса не доказана'}[lang]));
    }else{
     check('recent saved failures read '+lang,evidence.payload.data.records.some(r=>r.code==='calculation_failed'));
     check('raw error messages absent '+lang,!JSON.stringify(evidence.payload).includes('Synthetic isolated failure'));
    }
    await chat.locator('[data-current-turn] [data-agent-answer] button').first().click();
    await chat.locator('[data-current-turn] .agent-evidence pre').waitFor();
    check('runtime evidence opens '+lang+' '+question,(await chat.locator('[data-current-turn] .agent-evidence pre').innerText()).includes('sha256'));
    report.runs.push({id:row.id,language:lang,question,tools:names,evidence_sha256:evidence.sha256});
    if(diagnostic){await page.screenshot({path:path.join(out,'runtime-'+lang+'.png')});report.screenshots.push('runtime-'+lang+'.png')}
   }
   await context.close();page=null;
  }
  check('no page errors',report.errors.length===0);check('no external requests',report.externalRequests.length===0);
 }catch(error){report.failure=String(error);if(page)await page.screenshot({path:path.join(out,'failure.png'),fullPage:true});throw error}
 finally{fs.writeFileSync(path.join(out,'verification.json'),JSON.stringify(report,null,2));await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
