/* Browser regression for exact axes and playback updates. Uses isolated local fixtures. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
  const root = path.resolve(__dirname, '..');
  const baseline = process.argv.includes('--baseline');
  const output = path.join(root, 'tmp/system-review-2026-10-04/chart-regression');
  fs.mkdirSync(output, { recursive: true });
  const { build } = await import(pathToFileURL(path.join(root, 'frontend/node_modules/vite/dist/node/index.js')).href);
  const vue = (await import(pathToFileURL(path.join(root, 'frontend/node_modules/@vitejs/plugin-vue/dist/index.mjs')).href)).default;
  const { chromium } = require('C:/Users/hywu/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
  const source = JSON.parse(fs.readFileSync(path.join(root, 'data/models/public_baselines_report.json'), 'utf8'));
  const importPath = suffix => JSON.stringify(path.join(root, suffix).replaceAll('\\', '/'));
  const entry = `
    import { createApp, h, ref, nextTick } from ${importPath('frontend/node_modules/vue/dist/vue.runtime.esm-bundler.js')};
    import { getInstanceByDom } from ${importPath('frontend/node_modules/echarts/core.js')};
    import TrendChart from ${importPath('frontend/src/components/TrendChart.vue')};
    import ForecastWorkspace from ${importPath('frontend/src/components/ForecastWorkspace.vue')};
    const cursor = ref(0), extreme = ref(false), eventEnd=ref(2), bound=ref(8);
    const series = [{name:'Reference',values:[0,1,9,10],color:'#5ed6c5'},{name:'Estimate',values:[0,null,8,9],color:'#79aef6',dashed:true}];
    window.fixture = {cursor,extreme,eventEnd,bound,tick:nextTick,getChart:i=>getInstanceByDom(document.querySelectorAll('.trend-canvas')[i])};
    createApp({setup:()=>()=>h('div',[
      h(TrendChart,{series:extreme.value?[{name:'Long series',values:Array.from({length:150000},(_,i)=>Math.sin(i/100)),color:'#5ed6c5'}]:series,
        xValues:extreme.value?undefined:[0,1,9,10],labels:extreme.value?undefined:['0 min','1 min','9 min','10 min'],breaks:[2],
        bounds:[2,bound.value],events:[{start:1,end:eventEnd.value,label:'Event'}],unit:'bar(a)',height:260,locale:'en',cursor:cursor.value}),
      h(ForecastWorkspace,{boot:{public_baselines:${JSON.stringify(source)}},locale:'en'})
    ])}).mount('#app');
  `;
  const entryPath = path.join(output, 'entry.ts'); fs.writeFileSync(entryPath, entry);
  await build({ configFile:false,root:path.join(root,'frontend'),plugins:[vue()],logLevel:'error',define:{'process.env.NODE_ENV':'"production"',__VUE_OPTIONS_API__:false,__VUE_PROD_DEVTOOLS__:false,__VUE_PROD_HYDRATION_MISMATCH_DETAILS__:false},build:{outDir:path.join(output,'build'),emptyOutDir:true,minify:false,cssCodeSplit:false,lib:{entry:entryPath,name:'RegressionFixture',formats:['iife'],fileName:()=> 'fixture.js'},rollupOptions:{output:{inlineDynamicImports:true}}} });
  const built=path.join(output,'build'), css=fs.readdirSync(built).filter(f=>f.endsWith('.css')).map(f=>fs.readFileSync(path.join(built,f),'utf8')).join('\n');
  const html=`<!doctype html><html><head><meta charset="utf-8"><style>body{background:#0b131e;color:#dce8f0;font:14px Segoe UI;margin:24px}#app{max-width:1200px;margin:auto}.panel{background:#111f2c;border:1px solid #294354;border-radius:10px}.forecast-workspace{margin-top:30px}*{box-sizing:border-box}${css}</style></head><body><div id="app"></div><script>${fs.readFileSync(path.join(built,'fixture.js'),'utf8').replaceAll('</script','<\\/script')}</script></body></html>`;
  const htmlPath=path.join(output,'index.html'); fs.writeFileSync(htmlPath,html);
  const browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});
  const checks=[],results={};
  try {
    const page=await browser.newPage({viewport:{width:1440,height:1000}}),errors=[];
    page.on('pageerror',error=>errors.push(String(error)));
    await page.goto(pathToFileURL(htmlPath).href);await page.waitForFunction(()=>window.fixture?.getChart(2));
    results.numericTick=await page.evaluate(()=>window.fixture.getChart(0).getOption().xAxis[0].axisLabel.formatter(5));
    if(!baseline) {assert.equal(results.numericTick,'5');checks.push('numeric ticks label their own coordinate, not a nearby observation');}
    await page.evaluate(()=>{
      const f=window.fixture,c=f.getChart(0), original=c.setOption.bind(c);
      f.optionCalls={full:0,cursor:0,milliseconds:0};
      c.setOption=(option,...args)=>{const start=performance.now();const value=original(option,...args);f.optionCalls.milliseconds+=performance.now()-start;f.optionCalls[option.series?'full':'cursor']++;return value};
      c.dispatchAction({type:'dataZoom',start:20,end:80});
    });
    await page.locator('.trend-legend button').first().click();
    await page.evaluate(async()=>{
      window.fixture.optionCalls={full:0,cursor:0,milliseconds:0};
      for(let i=1;i<=20;i++){window.fixture.cursor.value=i%4;await window.fixture.tick();await new Promise(requestAnimationFrame);await new Promise(requestAnimationFrame)}
    });
    results.playback=await page.evaluate(()=>({...window.fixture.optionCalls,range:window.fixture.getChart(0).getOption().dataZoom[0].start,hidden:window.fixture.getChart(0).getOption().legend[0].selected.Reference}));
    if(!baseline){assert.equal(results.playback.full,0);assert.equal(results.playback.cursor,0);assert.equal(results.playback.range,20);assert.equal(results.playback.hidden,false);checks.push('20 cursor updates with recreated annotations cause no ECharts rebuild and preserve zoom/legend');}
    await page.evaluate(async()=>{window.fixture.eventEnd.value=3;window.fixture.bound.value=12;await window.fixture.tick()});
    results.annotation=await page.evaluate(()=>{const s=window.fixture.getChart(0).getOption().series.find(s=>s.id==='trend-annotations');return {bound:s.markLine.data.at(-1).yAxis,eventEnd:s.markArea.data[0][1].xAxis}});
    assert.equal(results.annotation.bound,12);assert.equal(results.annotation.eventEnd,10);checks.push('changed limits and event boundaries still reach the plot');
    if(!baseline){
      await page.evaluate(async()=>{const f=window.fixture;f.getChart(0).dispatchAction({type:'dataZoom',start:0,end:100});f.cursor.value=2;await f.tick()});
      const cursorAligned=()=>{const chart=window.fixture.getChart(0),line=document.querySelector('.trend-playback-cursor');return line&&Math.abs(parseFloat(line.style.left)-chart.convertToPixel({xAxisIndex:0},9))<.1};
      await page.waitForFunction(cursorAligned);
      await page.evaluate(()=>window.fixture.getChart(0).dispatchAction({type:'dataZoom',start:40,end:100}));await page.waitForFunction(cursorAligned);
      await page.setViewportSize({width:960,height:1000});await page.waitForFunction(cursorAligned);
      const exportEvent=page.waitForEvent('download');await page.locator('.trend-toolbar button[aria-label="Export plot"]').first().click();const download=await exportEvent;
      const imagePath=path.join(output,'cursor-export.png');await download.saveAs(imagePath);
      const png=fs.readFileSync(imagePath);assert.equal(png.subarray(1,4).toString(),'PNG');
      const cursorPixels=await page.evaluate(async data=>{
        const image=new Image();image.src=data;await image.decode();const canvas=document.createElement('canvas');canvas.width=image.width;canvas.height=image.height;const ctx=canvas.getContext('2d');ctx.drawImage(image,0,0);
        const line=document.querySelector('.trend-playback-cursor'),x=Math.round(parseFloat(line.style.left)*2),header=35;
        const pixels=ctx.getImageData(x-2,Math.round((header+parseFloat(line.style.top))*2),5,Math.floor(parseFloat(line.style.height)*2)).data;
        let count=0;for(let i=0;i<pixels.length;i+=4)if(pixels[i]>160&&pixels[i+1]>180&&pixels[i+2]>190)count++;return count;
      },`data:image/png;base64,${png.toString('base64')}`);
      assert.ok(cursorPixels>20,`Cursor was not present in export: ${cursorPixels} light pixels`);
      checks.push('cursor stays on its physical coordinate after zoom/resize and is preserved in exported PNG');
      await page.setViewportSize({width:1440,height:1000});
    }
    await page.locator('[data-forecast-dataset="demand"]').click();
    results.calendarTick=await page.evaluate(()=>window.fixture.getChart(1).getOption().xAxis[0].axisLabel.formatter(Date.UTC(2021,11,17,6)));
    if(!baseline){assert.match(results.calendarTick,/06:00/);checks.push('calendar ticks show the actual wall-clock coordinate between sparse samples');}
    await page.evaluate(()=>{const f=window.fixture;f.getChart(1).dispatchAction({type:'dataZoom',start:20,end:30})});
    await page.waitForFunction(()=>window.fixture.getChart(2).getOption().dataZoom[0].end===30);
    const first=page.locator('.forecast-analysis .trend-canvas').first();await first.focus();await page.keyboard.press('Home');await page.keyboard.press('ArrowRight');
    assert.equal(await page.locator('.forecast-samples tr.located').count(),1);checks.push('linked forecast zoom and keyboard table selection remain usable');
    if(!baseline){
      await page.evaluate(async()=>{window.fixture.extreme.value=true;await window.fixture.tick()});
      await page.waitForFunction(()=>window.fixture.getChart(0).getOption().series[0].data.length===150001,null,{timeout:20000});
      checks.push('150,000 points retain their explicit segment boundary without argument-stack overflow');
      assert.deepEqual(errors,[]);
    }
    results.errors=errors;
  } finally {await browser.close()}
  const helpers=await import(pathToFileURL(path.join(root,'frontend/src/components/forecast-data.ts')).href);
  results.invalidDate=helpers.forecastTime('2021-02-30T04:00:00');
  if(!baseline){
    assert.equal(results.invalidDate,null);assert.equal(helpers.forecastTime('2020-02-29T04:00:00'),Date.UTC(2020,1,29,4));
    assert.equal(helpers.forecastTime('2021-12-17T24:00:00'),null);
    assert.equal(helpers.forecastPreview({holdout_preview:[{time:1},{time:'2021-12-17T04:00:00'}]}).timed,false);
    checks.push('invalid calendar dates, 24:00 and mixed seconds/calendar coordinates cannot become a trustworthy time axis');
  }
  const result={status:baseline?'baseline':'passed',checks,results};fs.writeFileSync(path.join(output,baseline?'baseline.json':'validation.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));
})().catch(error=>{console.error(error);process.exitCode=1});
