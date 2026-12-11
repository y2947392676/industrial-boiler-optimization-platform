/* Portable contract checks; fixtures below are synthetic, not plant evidence. */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),Module=require('node:module');
const root=path.resolve(__dirname,'..'),local=Module.createRequire(path.join(root,'frontend/package.json')),ts=local('typescript');
function load(file){const filename=path.join(root,file),m=new Module(filename,module);m.filename=filename;m.paths=module.paths;m._compile(ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText,filename);return m.exports}
const c=load('frontend/src/contracts.ts');let checks=0;
function check(name,fn){fn();checks++;console.log('PASS '+name)}
const frame={minute:1,demand:43,supply:42,pressure:10,fuel:2000,boilers:[{id:'B1',load:.5,available:true}]};
const legacy={experiment_id:1,configuration:{scenario:'surge',strategy:'balanced',demand_scale:1,horizon:1,seed:42},timesteps:[frame],kpis:{fuel_kg:33},baseline:{timesteps:[frame],kpis:{fuel_kg:34}}};
const clone=x=>JSON.parse(JSON.stringify(x));
check('Legacy read preserves absent delivery/events/provenance without filling facts',()=>{const raw=clone(legacy);assert.equal(c.parseExperiment(raw),raw);assert.equal(raw.timesteps[0].delivered,undefined);assert.equal(raw.metadata,undefined);assert.equal(raw.timesteps[0].boilers[0].available,true)});
check('Retains unknown scientific extensions losslessly',()=>{const raw={...clone(legacy),audit_extension:{original:'kept'}};assert.equal(c.parseExperiment(raw).audit_extension.original,'kept')});
check('Rejects numeric strings in actual process values',()=>{const raw=clone(legacy);raw.timesteps[0].pressure='10';assert.throws(()=>c.parseExperiment(raw),c.ContractError)});
check('Rejects nonfinite data',()=>{const raw=clone(legacy);raw.timesteps[0].fuel=NaN;assert.throws(()=>c.parseExperiment(raw),c.ContractError)});
check('Rejects nonmonotone time before plotting',()=>{const raw=clone(legacy);raw.timesteps.push(clone(frame));assert.throws(()=>c.parseExperiment(raw),c.ContractError)});
check('Rejects duplicate boiler identity',()=>{const raw=clone(legacy);raw.timesteps[0].boilers.push({id:'B1'});assert.throws(()=>c.parseExperiment(raw),c.ContractError)});
check('Nullable optional delivery remains unavailable',()=>{const raw=clone(legacy);raw.timesteps[0].delivered=null;assert.equal(c.parseExperiment(raw).timesteps[0].delivered,null)});
check('Rejects malformed event list',()=>{const raw=clone(legacy);raw.timesteps[0].events=[42];assert.throws(()=>c.parseExperiment(raw),c.ContractError)});
const point={id:0,steam:40,fuel:2000,unmet:3,solver_success:true,allocations:[{id:'B1',load:.7}]};
const optimization={demand:43,strategy:'balanced',pareto:[point],selected:point,allocations:point.allocations};
check('Accepts optimizer result and retained extensions',()=>assert.equal(c.parseOptimization(optimization),optimization));
check('Rejects optimizer selection outside returned frontier',()=>{const raw=clone(optimization);raw.selected.id=99;assert.throws(()=>c.parseOptimization(raw),c.ContractError)});
check('Rejects optimizer result with ambiguous boolean success',()=>{const raw=clone(optimization);raw.pareto[0].solver_success='true';assert.throws(()=>c.parseOptimization(raw),c.ContractError)});
const page={page:2,page_size:20,total:21,total_pages:2,has_next:false,has_previous:true,experiments:[{id:1,created_at:'2026-10-01T12:00:00Z',configuration:legacy.configuration,kpis:{}}]};
check('Accepts paged historical summaries',()=>assert.equal(c.parseExperimentPage(page),page));
check('Rejects silently truncated nonpaged response',()=>assert.throws(()=>c.parseExperimentPage({experiments:[]}),c.ContractError));
check('Rejects impossible page range',()=>assert.throws(()=>c.parseExperimentPage({...page,page:4}),c.ContractError));
check('Query serializes filters without interpolating delimiters',()=>assert.equal(new URLSearchParams(c.historyQuery(3,{scenario:'surge',date_from:'2026-10-01'})).get('page'),'3'));
console.log(JSON.stringify({suite:'frontend-contracts',fixture_kind:'synthetic',checks,passed:true}));
