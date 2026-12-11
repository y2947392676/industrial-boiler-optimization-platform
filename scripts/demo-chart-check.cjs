const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),Module=require('node:module');
const root=path.resolve(__dirname,'..'),ts=Module.createRequire(path.join(root,'frontend/package.json'))('typescript');
const file=path.join(root,'frontend/src/demo-chart.ts'),m=new Module(file,module);
m._compile(ts.transpileModule(fs.readFileSync(file,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,file);
const {demoChartData}=m.exports;
const value={series:Array.from({length:40},(_,i)=>({sample_index:43213+i,value:9.4,quality:'good'})),
 forecast:{point_key:'steam_pressure',data_position:{sample_index:43236},forecast:Array.from({length:12},(_,i)=>({sample_index:43237+i,predicted:9.5}))}};
const fault={point_key:'steam_pressure',stage:'ended',start_index:43237,end_index:43248};
let view=demoChartData(value,'steam_pressure',[fault]);
assert.equal(view.received,43252);assert.equal(view.measured.at(-1)[0],43252);assert.equal(view.future.length,0);assert.equal(view.historical.length,12);assert.equal(view.windows.length,1);
value.forecast.data_position.sample_index=43248;value.forecast.forecast=Array.from({length:12},(_,i)=>({sample_index:43249+i,predicted:9.5}));
view=demoChartData(value,'steam_pressure',[fault]);assert.equal(view.future.length,8);assert.ok(view.future.every(row=>row.sample_index>43252));assert.equal(view.historical.length,4);
value.series.at(-1).quality='missing';view=demoChartData(value,'steam_pressure',[fault]);assert.equal(view.measured.at(-1)[0],43252);assert.equal(view.measured.at(-1)[1],null);
assert.equal(demoChartData(value,'steam_flow').rows.length,0);
console.log(JSON.stringify({passed:true,checks:['outdated forecasts are historical; latest actual and fault retained','future forecasts strictly follow received sample','missing latest reading retains its timestamp','another point forecast is rejected']}));
