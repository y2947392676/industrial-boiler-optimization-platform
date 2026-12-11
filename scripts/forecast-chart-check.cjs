/* Source-backed checks for forecast presentation. No server or model retraining. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
  const root = path.resolve(__dirname, '..');
  const helpers = await import(pathToFileURL(path.join(root, 'frontend/src/components/forecast-data.ts')).href);
  const report = JSON.parse(fs.readFileSync(path.join(root, 'data/models/public_baselines_report.json'), 'utf8'));
  const cases = [];
  const check = (name, test) => { test(); cases.push(name); };
  check('saved validation choices are honored, not chosen again using test scores', () => {
    assert.equal(helpers.selectedForecastModel(report.datasets.steamgen), 'ridge');
    assert.equal(helpers.selectedForecastModel(report.datasets.demand), 'persistence');
    const altered = structuredClone(report.datasets.demand);
    altered.models.residual_mlp.test.steam_klb_h.mae = 0;
    assert.equal(helpers.selectedForecastModel(altered), 'persistence');
    assert.equal(helpers.selectedForecastModel({ selection: { selected_for_forecasting: 'ridge' } }), null);
  });
  check('full-test metrics come from the selected model and target, never from preview averages', () => {
    const actual = report.datasets.steamgen;
    for (const model of helpers.forecastModels) {
      for (const target of actual.definition.targets) {
        const metrics = helpers.forecastMetrics(actual, model, target);
        assert.equal(metrics.testMae, actual.models[model].test[target].mae);
        assert.equal(metrics.testRmse, actual.models[model].test[target].rmse);
        assert.equal(metrics.validationMae, actual.models[model].validation[target].mae);
      }
    }
    assert.equal(helpers.forecastMetrics({}, 'ridge', 'pressure_psi').testMae, null);
  });
  check('SteamGen sparse preview retains its unequal physical time intervals', () => {
    const { rows, timed } = helpers.forecastPreview(report.datasets.steamgen);
    assert.equal(timed, true); assert.equal(rows.length, 220);
    assert.equal(rows[1].x - rows[0].x, 18); assert.equal(rows[2].x - rows[1].x, 21);
    assert.equal(rows.at(-1).x, 28797);
    assert.notEqual(rows.length, report.datasets.steamgen.split.test_samples);
  });
  check('historical wall-clock spacing is independent of the browser timezone and preserves large gaps', () => {
    const { rows, timed } = helpers.forecastPreview(report.datasets.demand);
    assert.equal(timed, true);
    assert.equal(rows[0].x, Date.UTC(2021, 11, 17, 4));
    assert.equal(rows[1].x - rows[0].x, 4.25 * 3600000);
    assert.equal(rows[2].x - rows[1].x, 4.5 * 3600000);
    assert.equal(helpers.forecastTime('2021-12-17T04:00:00+03:00'), Date.UTC(2021, 11, 17, 1));
    assert.equal(helpers.forecastTime('not a timestamp'), null);
  });
  check('zoom-filtered data use the physical x interval instead of sample percentages', () => {
    const { rows } = helpers.forecastPreview({ holdout_preview: [0, 1, 90, 100].map(time => ({ time, actual: time, ridge: time })) });
    assert.deepEqual(helpers.rangeForecastRows(rows, [0, 50]).map(row => row.time), [0, 1]);
    assert.deepEqual(helpers.rangeForecastRows(rows, [50, 100]).map(row => row.time), [90, 100]);
    assert.deepEqual(helpers.rangeForecastRows(rows, [51, 89]), []);
  });
  check('residual sign and missing values cannot be mistaken for zero errors', () => {
    assert.equal(helpers.forecastResidual(100, 105), 5);
    assert.equal(helpers.forecastResidual(100, 95), -5);
    assert.equal(helpers.forecastResidual(0, 0), 0);
    for (const bad of [null, undefined, NaN, Infinity, '0']) {
      assert.equal(helpers.forecastResidual(bad, 0), null);
      assert.equal(helpers.forecastResidual(0, bad), null);
    }
  });
  check('invalid or unordered times are explicitly flagged as index-only, not silently called time', () => {
    const result = helpers.forecastPreview({ holdout_preview: [{ time: 20, actual: 0 }, { time: 10, actual: null }] });
    assert.equal(result.timed, false); assert.deepEqual(result.rows.map(row => row.x), [0, 1]);
    assert.equal(result.rows[0].actual, 0); assert.equal(result.rows[1].actual, null);
    assert.equal(result.rows[0].ridge, null);
  });
  if (process.argv.includes('--browser')) {
    const { build } = await import(pathToFileURL(path.join(root, 'frontend/node_modules/vite/dist/node/index.js')).href);
    const vue = (await import(pathToFileURL(path.join(root, 'frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs')).href)).default;
    const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
    const fixtureRoot = path.join(root, 'tmp/redesign-2026-10-04/chart-fixture');
    fs.mkdirSync(fixtureRoot, { recursive: true });
    const importPath = suffix => JSON.stringify(path.join(root, suffix).replaceAll('\\', '/'));
    const entry = `
      import { createApp, h, ref, nextTick } from ${importPath('frontend/node_modules/vue/dist/vue.runtime.esm-bundler.js')};
      import { getInstanceByDom } from ${importPath('frontend/node_modules/echarts/core.js')};
      import TrendChart from ${importPath('frontend/src/components/TrendChart.vue')};
      import ForecastWorkspace from ${importPath('frontend/src/components/ForecastWorkspace.vue')};
      const source = ${JSON.stringify(report)};
      const series = ref([{name:'Measured',values:[0,1,9,10],color:'#5ed6c5'},{name:'Command',values:[1,1,null,3],color:'#79aef6',step:'end'}]);
      const locale = ref('zh'), selected = ref(-1), range = ref([0,100]), version=ref(0);
      const options = () => ({series:series.value,xValues:[0,1,9,10],breaks:[2],bounds:[2,8],unit:'bar(a)',height:240,locale:locale.value,group:'fixture-group',events:[{start:1,end:2,label:'Event',color:'#ed8b93'}],onSelect:index=>selected.value=index,onRange:value=>range.value=value});
      window.chartFixture = {series,locale,selected,range,version,getChart:index=>getInstanceByDom(document.querySelectorAll('.trend-canvas')[index]),tick:nextTick};
      createApp({setup:()=>()=>h('div',[
        h('section',{class:'fixture-charts'},[h(TrendChart,options()),h(TrendChart,options())]),
        h(ForecastWorkspace,{boot:{public_baselines:source},locale:locale.value,onMethod:topic=>window.methodTopic=topic})
      ])}).mount('#app');
    `;
    const entryPath = path.join(fixtureRoot, 'entry.ts'); fs.writeFileSync(entryPath, entry);
    await build({ configFile: false, root: path.join(root, 'frontend'), plugins: [vue()], logLevel: 'error', define: { 'process.env.NODE_ENV': '"production"', __VUE_OPTIONS_API__: false, __VUE_PROD_DEVTOOLS__: false, __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false }, build: { outDir: path.join(fixtureRoot, 'build'), emptyOutDir: true, minify: false, cssCodeSplit: false, lib: { entry: entryPath, name: 'ChartFixture', formats: ['iife'], fileName: () => 'fixture.js' }, rollupOptions: { output: { inlineDynamicImports: true } } } });
    const built = path.join(fixtureRoot, 'build'), cssFile = fs.readdirSync(built).find(file => file.endsWith('.css'));
    const html = `<!doctype html><html><head><meta charset="utf-8"><style>html{color-scheme:dark}body{margin:0;background:#091722;color:#dce8f0;font:14px Segoe UI,sans-serif}#app{max-width:1320px;margin:auto;padding:24px}.panel{border:1px solid #294354;border-radius:10px;background:#122432}.quiet-button{border:1px solid #365468;background:#102431;color:#d2e5ef;padding:8px 12px;border-radius:6px;cursor:pointer}.fixture-charts{display:grid;grid-template-columns:1fr 1fr;gap:20px;margin-bottom:30px}.forecast-workspace{margin-top:30px}*{box-sizing:border-box}button,select{font:inherit}${cssFile ? fs.readFileSync(path.join(built, cssFile), 'utf8') : ''}</style></head><body><div id="app"></div><script>${fs.readFileSync(path.join(built, 'fixture.js'), 'utf8').replaceAll('</script', '<\\/script')}</script></body></html>`;
    const htmlPath = path.join(fixtureRoot, 'index.html'); fs.writeFileSync(htmlPath, html);
    const browser = await chromium.launch({ executablePath: 'C:/Program Files/Google/Chrome/Application/chrome.exe', headless: true });
    try {
      const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
      const errors = []; page.on('pageerror', error => errors.push(String(error)));
      await page.goto(pathToFileURL(htmlPath).href); await page.waitForFunction(() => window.chartFixture?.getChart(3),null,{timeout:10000}).catch(async error=>{throw new Error(`${error.message}; browser: ${JSON.stringify(errors)}; body: ${(await page.locator('body').innerText()).slice(0,1000)}`)});
      const initial = await page.evaluate(() => {
        const chart = window.chartFixture.getChart(0), option = chart.getOption();
        return { data: option.series[0].data, step: option.series[1].step, ratio: (chart.convertToPixel({xAxisIndex:0},9)-chart.convertToPixel({xAxisIndex:0},1))/(chart.convertToPixel({xAxisIndex:0},1)-chart.convertToPixel({xAxisIndex:0},0)), opacity: option.series.at(-1).markArea.data[0][0].itemStyle.opacity };
      });
      check('rendered chart retains irregular spacing, a missing boundary point, and unsmoothed step actions', () => {
        assert.ok(Math.abs(initial.ratio-8)<1e-9); assert.deepEqual(initial.data, [[0,0],[1,1],[5,null],[9,9],[10,10]]); assert.equal(initial.step, 'end'); assert.ok(initial.opacity < .15);
      });
      await page.evaluate(() => window.chartFixture.getChart(0).dispatchAction({type:'dataZoom',start:20,end:80}));
      await page.waitForFunction(() => window.chartFixture.getChart(1).getOption().dataZoom[0].start === 20);
      cases.push('zoom synchronizes only the explicitly grouped charts');
      await page.locator('.fixture-charts .trend-legend button').first().click();
      await page.evaluate(async () => { window.chartFixture.series.value = window.chartFixture.series.value.map(series=>({...series,values:series.values.map(v=>v===null?null:v+1)})); await window.chartFixture.tick(); });
      const preserved = await page.evaluate(() => { const option=window.chartFixture.getChart(0).getOption(); return {range:option.dataZoom[0].start,hidden:option.legend[0].selected.Measured,annotation:option.series.find(s=>s.id==='trend-annotations').markLine.data.length,otherHidden:window.chartFixture.getChart(1).getOption().legend[0].selected.Measured}; });
      check('data updates retain user zoom and legend choice while limits stay visible and other legends remain independent', () => { assert.equal(preserved.range,20); assert.equal(preserved.hidden,false); assert.equal(preserved.otherHidden,true); assert.equal(preserved.annotation,2); });
      await page.locator('.fixture-charts .trend-canvas').first().focus(); await page.keyboard.press('End');
      assert.equal(await page.evaluate(() => window.chartFixture.selected.value),3);
      assert.match(await page.locator('.fixture-charts .trend-reading').first().innerText(),/4 \/ 4/);
      cases.push('keyboard selection publishes an index and exposes accessible values');
      const downloadEvent = page.waitForEvent('download'); await page.locator('.fixture-charts .trend-toolbar button[aria-label="导出图"]').first().click(); const download = await downloadEvent;
      assert.equal(download.suggestedFilename(),'STEAMLAB-trend.png'); await download.saveAs(path.join(fixtureRoot,'trend-export.png')); cases.push('PNG chart export produces a downloadable image');
      assert.equal(await page.locator('[data-forecast-selected]').innerText(),'Ridge\n预测跨度 · 3 秒');
      assert.match(await page.locator('[data-forecast-mae]').innerText(),/0\.604/);
      await page.locator('[data-forecast-model]').selectOption('residual_mlp'); assert.match(await page.locator('[data-forecast-mae]').innerText(),/0\.632/);
      await page.locator('[data-forecast-dataset="demand"]').click(); assert.match(await page.locator('[data-forecast-selected]').innerText(),/持续值基线/); assert.match(await page.locator('[data-forecast-mae]').innerText(),/10\.657/);
      cases.push('forecast cards follow the saved validation choice and the actual model currently viewed');
      await page.evaluate(() => window.chartFixture.getChart(2).dispatchAction({type:'dataZoom',start:20,end:30}));
      await page.waitForFunction(() => window.chartFixture.getChart(3).getOption().dataZoom[0].end === 30);
      assert.ok(await page.locator('.forecast-samples tbody tr').count() <= 8);
      const count = await page.locator('.forecast-samples h2').innerText(); assert.ok(!count.includes('220 / 220'));
      cases.push('forecast residual zoom and the sample table share the selected physical time interval');
      for (const locale of ['zh','en','ru']) { await page.evaluate(locale => window.chartFixture.locale.value=locale,locale); await page.locator('[data-forecast-workspace]').screenshot({path:path.join(fixtureRoot,`forecast-${locale}.png`)}); }
      assert.deepEqual(errors,[]); cases.push('all three languages render without browser errors');
    } finally { await browser.close(); }
  }
  if (process.argv.includes('--live')) {
    const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
    const output = path.join(root, 'tmp/frontend-rebuild-2026-10-04/qa-forecast'); fs.mkdirSync(output, {recursive:true});
    const browser = await chromium.launch({ executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true });
    const records=[];
    try {
      for (const locale of ['zh','en','ru']) for (const width of [1536,390]) {
        const page = await browser.newPage({viewport:{width,height:width===390?844:960}}),errors=[];
        page.on('pageerror',error=>errors.push(String(error)));
        await page.addInitScript(locale=>{localStorage.setItem('steamlab-language',locale);localStorage.setItem('steamlab-scene','2d')},locale);
        await page.goto('http://127.0.0.1:8000/legacy/'); await page.locator('.nav-item').nth(2).click(); await page.locator('[data-forecast-workspace]').waitFor(); await page.locator('[data-forecast-mae]').waitFor();
        const parseMetric = async()=>Number((await page.locator('[data-forecast-mae]').innerText()).replace(/\s|psi/g,'').replace(',','.'));
        assert.equal(await parseMetric(),.604);
        await page.locator('[data-forecast-model]').selectOption('residual_mlp'); assert.equal(await parseMetric(),.632);
        await page.locator('.forecast-checkbox input').check(); assert.equal(await page.locator('.forecast-analysis .trend-legend').first().locator('button').count(),4);
        await page.locator('[data-forecast-model]').selectOption('ridge'); await page.locator('.forecast-checkbox input').uncheck();
        const overflow=await page.evaluate(()=>({document:document.documentElement.scrollWidth>window.innerWidth+2,panels:[...document.querySelectorAll('.forecast-workspace .panel')].some(el=>el.getBoundingClientRect().right>innerWidth+2)}));
        assert.equal(overflow.document,false); assert.equal(overflow.panels,false);
        await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0)}); await page.screenshot({path:path.join(output,`forecast-${locale}-${width}-process.png`),fullPage:true});
        await page.locator('[data-forecast-dataset="demand"]').click(); assert.equal(await page.locator('[data-forecast-model]').inputValue(),'persistence');
        const demandValue=Number((await page.locator('[data-forecast-mae]').innerText()).replace(/\s|klb\/h/g,'').replace(',','.')); assert.equal(demandValue,10.657);
        const first=page.locator('.forecast-analysis .trend-canvas').first(); await first.scrollIntoViewIfNeeded();
        await page.evaluate(()=>window.beforeResidual=document.querySelectorAll('.forecast-analysis .trend-canvas canvas')[1].toDataURL());
        const box=await first.boundingBox(); await page.mouse.move(box.x+62,box.y+box.height-13); await page.mouse.down(); await page.mouse.move(box.x+62+(box.width-80)*.24,box.y+box.height-13,{steps:12}); await page.mouse.up();
        await page.waitForFunction(()=>!document.querySelector('.forecast-samples h2').textContent.includes('220 / 220'),null,{timeout:5000}).catch(async error=>{await page.screenshot({path:path.join(output,'zoom-debug.png')});throw new Error(`${error.message}; box=${JSON.stringify(box)}; table=${await page.locator('.forecast-samples h2').innerText()}; pixels=${JSON.stringify(await first.evaluate(el=>{const canvas=el.querySelector('canvas'),ctx=canvas.getContext('2d'),y=canvas.height-14; const data=ctx.getImageData(0,y,canvas.width,1).data;return Array.from({length:canvas.width},(_,x)=>x).filter(x=>data[x*4+1]>180&&data[x*4+2]>140&&data[x*4]<170)}))}`)});
        assert.equal(await page.evaluate(()=>window.beforeResidual!==document.querySelectorAll('.forecast-analysis .trend-canvas canvas')[1].toDataURL()),true);
        await first.focus(); await page.keyboard.press('Home'); await page.keyboard.press('ArrowRight');
        assert.equal(await page.locator('.forecast-samples tr.located').count(),1);
        await page.evaluate(()=>{document.activeElement?.blur();window.scrollTo(0,0)}); await page.screenshot({path:path.join(output,`forecast-${locale}-${width}-demand.png`),fullPage:true});
        if(locale==='zh'&&width===1536){const downloadEvent=page.waitForEvent('download');await page.locator('.forecast-analysis .trend-toolbar button[aria-label]').first().click();const download=await downloadEvent;await download.saveAs(path.join(output,'forecast-export.png'));}
        await page.locator('.forecast-toolbar-actions button').click(); await page.locator('[data-method-topic="prediction"][aria-selected="true"]').waitFor();
        assert.deepEqual(errors,[]); records.push({locale,width,status:'passed',checks:['source metrics','model change','all-model overlay','responsive overflow','demand selection','linked zoom','keyboard/table selection','prediction theory route']});
        await page.close();
      }
    } finally {await browser.close()}
    fs.writeFileSync(path.join(output,'validation.json'),JSON.stringify({status:'passed',cases:records},null,2)); cases.push('live application: three languages × desktop/mobile forecasting workflow');
  }
  console.log(JSON.stringify({ status: 'passed', count: cases.length, checks: cases }, null, 2));
})().catch(error => { console.error(error); process.exitCode = 1; });
