const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.resolve(__dirname, '..');
(async () => {
  const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
  const page = await browser.newPage({ viewport: { width: 1512, height: 1100 }, deviceScaleFactor: 1 });
  // This suite retains the process-diagram coverage. ui-3d-smoke covers 3D.
  await page.addInitScript(()=>localStorage.setItem('steamlab-scene','2d'));
  const errors=[], externalRequests=[];
  await page.route('**/*',route=>{const url=new URL(route.request().url());if(['127.0.0.1','localhost'].includes(url.hostname))return route.continue();externalRequests.push(url.href);return route.abort();});
  page.on('pageerror',e=>errors.push(e.message));
  page.on('console',m=>{ if(m.type()==='error')errors.push(m.text()); });
  const out=path.join(root,'tmp','ui');fs.mkdirSync(out,{recursive:true});
  try {
    await page.goto((process.env.STEAMLAB_URL || 'http://127.0.0.1:8000')+'/legacy/',{waitUntil:'networkidle'});
    await page.locator('.boiler-scene').waitFor();
    await page.locator('.play-toggle').click();
    await page.screenshot({path:path.join(out,'overview-ru.png'),fullPage:true,animations:'disabled'});
    const pausedFrame=await page.locator('.timeline').inputValue();
    for(const language of ['EN','中文','RU']){
      await page.getByRole('button',{name:language,exact:true}).click();
      assert.equal(await page.locator('.language-switch button.selected').textContent(),language);
      assert.equal(await page.locator('.boiler-scene').count(),1);
      assert.equal(await page.locator('.timeline').inputValue(),pausedFrame);
    }
    await page.getByRole('button',{name:'中文',exact:true}).click();
    for(const title of ['公开数据','预测分析','优化工作台','控制实验','实验记录']){
      await page.locator('.nav-item').filter({hasText:title}).click();
      await page.waitForTimeout(800);
      assert.equal(await page.locator('.error-banner').count(),0,title);
      if(title==='公开数据'){
        assert.ok(await page.locator('.data-table tbody tr').count()>0);
        await page.locator('.source-card').nth(2).click();
        await page.waitForTimeout(500);
      }
      if(title==='预测分析'){
        await page.locator('.segmented button').nth(1).click();
        await page.screenshot({path:path.join(out,'forecast-zh.png'),fullPage:true,animations:'disabled'});
      }
      if(title==='优化工作台'){
        assert.ok(await page.locator('.pareto-point').count()>0);
        await page.locator('.pareto-point').nth(2).click();
        await page.screenshot({path:path.join(out,'optimization-zh.png'),fullPage:true,animations:'disabled'});
      }
    }
    await page.locator('.nav-item').filter({hasText:'运行总览'}).click();
    await page.locator('.scenario-tabs button').nth(2).click();
    await page.locator('.scenario-toolbar .primary-button').click();
    await page.waitForFunction(()=>!document.querySelector('.scenario-toolbar .primary-button')?.disabled);
    await page.locator('.play-toggle').click();
    await page.locator('.timeline').evaluate(el=>{el.value=el.max;el.dispatchEvent(new Event('input',{bubbles:true}));});
    await page.locator('.allocation-row').nth(2).click();
    await page.screenshot({path:path.join(out,'overview-zh.png'),fullPage:true,animations:'disabled'});
    await page.locator('.nav-item').filter({hasText:'实验记录'}).click();
    await page.waitForTimeout(500);
    assert.ok(await page.locator('.result-table tbody tr').count()>0);
    await page.locator('.table-button').first().click();
    await page.waitForTimeout(700);
    assert.equal(await page.locator('.control-grid').count(),1);
    const downloadPromise=page.waitForEvent('download');
    await page.getByRole('button',{name:'导出报告',exact:true}).click();
    const download=await downloadPromise;
    await download.saveAs(path.join(out,'exported-report.json'));
    const report=JSON.parse(fs.readFileSync(path.join(out,'exported-report.json'),'utf8'));
    assert.equal(report.language,'zh');assert.ok(report.experiment.timesteps.length>0);
    await page.setViewportSize({width:390,height:844});
    await page.locator('.nav-item').filter({hasText:'运行总览'}).click();
    await page.evaluate(()=>window.scrollTo(0,0));
    await page.waitForTimeout(300);
    await page.screenshot({path:path.join(out,'mobile-zh.png'),fullPage:true,animations:'disabled'});
    const overflow=await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+2);
    assert.equal(overflow,false,'mobile horizontal overflow');
    assert.deepEqual(errors,[]);assert.deepEqual(externalRequests,[]);
    const result={passed:true,pages:6,languages:3,scenario:'derating',checks:['public data loads','forecast chart','Pareto interaction','simulation run','saved experiment replay','report export','390px layout'],browser_errors:errors,external_requests:externalRequests,offline_assets:true,screenshots:out};
    fs.writeFileSync(path.join(out,'ui-test-results.json'),JSON.stringify(result,null,2));
    console.log(JSON.stringify(result));
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
