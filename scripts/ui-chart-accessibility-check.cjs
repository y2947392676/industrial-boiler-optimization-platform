/* UI-only fixtures. No server, database, downloaded data, or frontend/dist writes. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium, launchOptions } = require('./browser-runtime.cjs');

(async () => {
  const root = path.resolve(__dirname, '..');
  const output = path.join(root, 'tmp', 'ui-chart-accessibility', String(Date.now()));
  fs.mkdirSync(output, { recursive: true });
  const modulePath = file => JSON.stringify(path.join(root, file).replaceAll('\\', '/'));
  const { build } = await import(pathToFileURL(path.join(root, 'frontend/node_modules/vite/dist/node/index.js')).href);
  const vue = (await import(pathToFileURL(path.join(root, 'frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs')).href)).default;
  const entry = `
    import {createApp,h,ref,nextTick} from ${modulePath('frontend/node_modules/vue/dist/vue.runtime.esm-bundler.js')};
    import {getInstanceByDom} from ${modulePath('frontend/node_modules/echarts/core.js')};
    import TrendChart from ${modulePath('frontend/src/components/TrendChart.vue')};
    import ParetoChart from ${modulePath('frontend/src/components/ParetoChart.vue')};
    const locale=ref('en'), selected=ref(0), cursor=ref(0), mode=ref('normal'), trendSelected=ref(-1), ranges=[];
    const series=[{name:'Reference',values:[0,1,9,10],color:'#64dfc5'},{name:'Estimate',values:[0,null,8,9],color:'#9fb7dd',dashed:true}];
    const points=[
      {id:'balanced',fuel:10,unmet:0,oversupply:0,solver_success:true},
      {id:'shortfall',fuel:20,unmet:2,oversupply:0,solver_success:true},
      {id:'oversupply',fuel:30,unmet:0,oversupply:1.5,solver_success:true},
      {id:'failed',fuel:40,unmet:4,oversupply:0,solver_success:false},
      {id:'unknown',fuel:50,unmet:3},
      {id:'invalid',fuel:NaN,unmet:1,solver_success:true},
    ];
    window.fixture={locale,selected,cursor,mode,trendSelected,ranges,tick:nextTick,getChart:i=>getInstanceByDom(document.querySelectorAll('.trend-canvas')[i])};
    const options=()=>({series:mode.value==='normal'?series:[{name:'Empty',values:mode.value==='single'?[4]:[null,null],color:'#64dfc5'}],
      xValues:mode.value==='normal'?[0,1,9,10]:undefined,labels:mode.value==='normal'?['0 min','1 min','9 min','10 min']:undefined,
      breaks:[2],bounds:[2,8],events:[{start:1,end:2,label:'Fixture event'}],unit:'bar(a)',height:220,locale:locale.value,
      group:'accessibility-fixture',cursor:cursor.value,xFormatter:value=>value+' min',onSelect:i=>trendSelected.value=i,onRange:r=>ranges.push(r)});
    createApp({setup:()=>()=>h('main',[
      h('section',{class:'trend-fixtures'},[h(TrendChart,options()),h(TrendChart,options())]),
      h(ParetoChart,{points,selected:selected.value,locale:locale.value,fuelLabel:'Fuel',unmetLabel:'Shortfall',selectedLabel:'Solution',onSelect:i=>selected.value=i}),
    ])}).mount('#app');
  `;
  const entryPath = path.join(output, 'entry.ts');
  fs.writeFileSync(entryPath, entry);
  await build({ configFile: false, root: path.join(root, 'frontend'), plugins: [vue()], logLevel: 'error',
    define: { 'process.env.NODE_ENV': '"production"', __VUE_OPTIONS_API__: false, __VUE_PROD_DEVTOOLS__: false, __VUE_PROD_HYDRATION_MISMATCH_DETAILS__: false },
    build: { outDir: path.join(output, 'build'), emptyOutDir: false, minify: false, cssCodeSplit: false,
      lib: { entry: entryPath, name: 'ChartAccessibilityFixture', formats: ['iife'], fileName: () => 'fixture.js' }, rollupOptions: { output: { inlineDynamicImports: true } } } });
  const built = path.join(output, 'build');
  const css = fs.readdirSync(built).filter(f => f.endsWith('.css')).map(f => fs.readFileSync(path.join(built, f), 'utf8')).join('\n');
  const htmlPath = path.join(output, 'index.html');
  fs.writeFileSync(htmlPath, `<!doctype html><html><head><meta charset="utf-8"><style>*{box-sizing:border-box}body{margin:16px;background:#0c1723;color:#e4edf5;font:14px 'Segoe UI',sans-serif}main{max-width:1100px;margin:auto}.trend-chart,.pareto-chart{border:1px solid #304657;border-radius:10px;background:#112330;margin:16px 0}.pareto-chart{height:360px}${css}</style></head><body><div id="app"></div><script>${fs.readFileSync(path.join(built, 'fixture.js'), 'utf8').replaceAll('</script', '<\\/script')}</script></body></html>`);
  const checks = [], errors = [], network = [];
  const check = (name, result = true) => { assert.ok(result, name); checks.push(name); };
  const browser = await chromium.launch(launchOptions());
  const page = await browser.newPage({ viewport: { width: 1200, height: 1100 }, reducedMotion: 'reduce', acceptDownloads: true });
  page.on('pageerror', e => errors.push(e.message));
  page.on('request', request => { if (/^https?:/.test(request.url())) network.push(request.url()); });
  try {
    await page.goto(pathToFileURL(htmlPath).href);
    await page.waitForFunction(() => window.fixture?.getChart(1));
    const first = page.locator('[data-trend-chart]').first();
    const original = await page.evaluate(() => window.fixture.getChart(0).getOption().series[0].data);
    await first.locator('[data-trend-zoom="in"]').focus();
    await page.keyboard.press('Enter');
    await page.waitForFunction(() => window.fixture.getChart(1).getOption().dataZoom[0].start === 25);
    check('Keyboard zoom updates both linked charts to the physical middle half', await page.evaluate(() => [0,1].every(i => {
      const range = window.fixture.getChart(i).getOption().dataZoom[0]; return range.start === 25 && range.end === 75;
    })));
    check('Range text describes actual endpoints between sparse observations', (await first.locator('[data-trend-range]').textContent()).includes('2.5 min — 7.5 min'));
    assert.deepEqual(await page.evaluate(() => window.fixture.getChart(0).getOption().series[0].data), original);
    check('Zoom retains all original points, nulls, segment breaks and annotations', await page.evaluate(() => {
      const option = window.fixture.getChart(0).getOption(), annotation = option.series.find(s => s.id === 'trend-annotations');
      return option.series[0].data.some(p => p[0] === 5 && p[1] === null) && option.series[1].data.some(p => p[0] === 1 && p[1] === null)
        && annotation.markLine.data.length === 2 && annotation.markArea.data[0][1].xAxis === 9 && window.fixture.ranges.some(r => r[0] === 25 && r[1] === 75);
    }));
    await first.locator('.trend-legend button').first().click();
    await first.locator('[data-trend-zoom="out"]').click();
    check('Zoom out restores full range without changing a hidden series', await page.evaluate(() => {
      const option = window.fixture.getChart(0).getOption();return option.dataZoom[0].start === 0 && option.dataZoom[0].end === 100 && option.legend[0].selected.Reference === false;
    }));
    check('Zoom-out control is disabled at full range', await first.locator('[data-trend-zoom="out"]').isDisabled());
    for (let index = 0; index < 7; index++) if (await first.locator('[data-trend-zoom="in"]').isEnabled()) await first.locator('[data-trend-zoom="in"]').click();
    check('Repeated zoom stops at its finite minimum', await first.locator('[data-trend-zoom="in"]').isDisabled());
    await first.getByRole('button', { name: 'Full range', exact: true }).click();
    await first.locator('.trend-canvas').focus();
    await page.keyboard.press('Home');await page.keyboard.press('ArrowRight');
    check('Existing keyboard point selection still publishes the original index', await page.evaluate(() => window.fixture.trendSelected.value === 1));
    const downloadEvent = page.waitForEvent('download');
    await first.getByRole('button', { name: 'Export plot', exact: true }).click();
    await (await downloadEvent).saveAs(path.join(output, 'trend.png'));
    check('Existing PNG export still produces an image', fs.readFileSync(path.join(output, 'trend.png')).subarray(1,4).toString() === 'PNG');
    check('Pareto omits invalid points while retaining five original choices', await page.locator('.pareto-point').count() === 5);
    const states = await page.locator('.pareto-point').evaluateAll(nodes => nodes.map(node => ({state:node.dataset.pointStatus,label:node.getAttribute('aria-label'),marker:node.querySelector('.pareto-marker').tagName})));
    assert.deepEqual(states.map(s => s.state), ['balanced','shortfall','oversupply','solver','solver']);
    check('Circle, triangle, diamond and cross encode status beyond color', states[0].marker === 'circle' && states.slice(1).every(s => s.marker === 'path') && await page.locator('.pareto-status-legend>span').count() === 4);
    check('Accessible labels include oversupply, failed and unconfirmed solver states', states[2].label.includes('Oversupply 1.5 t/h') && states[3].label.includes('Solver failed') && states[4].label.includes('Solver unconfirmed'));
    await page.locator('.pareto-point').nth(2).focus();await page.keyboard.press('Space');
    check('Keyboard selection retains the original Pareto index and selection ring', await page.evaluate(() => window.fixture.selected.value === 2) && await page.locator('.pareto-point.is-selected[aria-pressed="true"]').count() === 1);
    await page.locator('.pareto-point').nth(1).click();
    check('Pointer selection still selects the requested solution', await page.evaluate(() => window.fixture.selected.value === 1));
    for (const locale of ['zh','en','ru']) {
      await page.evaluate(async locale => {window.fixture.locale.value=locale;await window.fixture.tick();}, locale);
      await page.setViewportSize({width:390,height:844});
      await page.waitForFunction(() => document.querySelector('.pareto-plot').clientWidth < 400);
      check(`${locale}: mobile layout has no page or chart-controls overflow`, await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth+1 && [...document.querySelectorAll('.trend-toolbar,.trend-reading,.pareto-status-legend')].every(el => el.scrollWidth <= el.clientWidth+1)));
      check(`${locale}: mobile buttons and Pareto targets are at least 44px tall`, await page.evaluate(() => [...document.querySelectorAll('.trend-chart button,.pareto-hit')].every(el => el.getBoundingClientRect().height >= 43.9)));
      await page.screenshot({path:path.join(output,`${locale}-390.png`),fullPage:true});
    }
    await page.evaluate(async () => {window.fixture.mode.value='empty';await window.fixture.tick();});
    check('Empty data disable viewport zoom and preserve the empty-state message', await first.locator('[data-trend-zoom="in"]').isDisabled() && await first.locator('.trend-empty').isVisible());
    await page.evaluate(async () => {window.fixture.mode.value='single';await window.fixture.tick();});
    check('A single observation cannot imply a zoomable time interval', await first.locator('[data-trend-zoom="in"]').isDisabled() && await first.locator('[data-trend-zoom="out"]').isDisabled());
    check('The fixture made no HTTP requests or runtime errors', errors.length === 0 && network.length === 0);
    const result = {status:'passed',scope:'Synthetic component fixtures only; no server or database',checks,errors,network,output};
    fs.writeFileSync(path.join(output,'verification.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
  } catch (error) {
    await page.screenshot({path:path.join(output,'failure.png'),fullPage:true}).catch(()=>{});
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error);process.exitCode=1; });
