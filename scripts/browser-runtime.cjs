// Project-local Playwright and explicit system-browser discovery, no personal paths.
const fs=require('node:fs'),path=require('node:path'),{createRequire}=require('node:module');
const root=path.resolve(__dirname,'..');
const localRequire=createRequire(path.join(root,'frontend','package.json'));
let playwright;
try{playwright=process.env.PLAYWRIGHT_MODULE?require(process.env.PLAYWRIGHT_MODULE):localRequire('playwright')}
catch{throw Error('Playwright is missing. Run pnpm --dir frontend install --frozen-lockfile. PLAYWRIGHT_MODULE is an optional explicit override.')}
function browserPath(){
 const candidates=[];
 if(process.env.CHROME_PATH){if(!fs.existsSync(process.env.CHROME_PATH))throw Error('CHROME_PATH does not exist');return process.env.CHROME_PATH}
 candidates.push(playwright.chromium.executablePath());
 for(const directory of [process.env.PROGRAMFILES,process.env['PROGRAMFILES(X86)'],process.env.LOCALAPPDATA].filter(Boolean)){
  candidates.push(path.join(directory,'Google/Chrome/Application/chrome.exe'),path.join(directory,'Microsoft/Edge/Application/msedge.exe'));
 }
 candidates.push('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome','/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge');
 for(const directory of (process.env.PATH||'').split(path.delimiter))for(const name of ['chromium','chromium-browser','google-chrome','google-chrome-stable','msedge'])candidates.push(path.join(directory,name));
 const found=candidates.find(file=>fs.existsSync(file)&&fs.statSync(file).isFile());
 if(!found)throw Error('No Chromium browser found. Run pnpm --dir frontend exec playwright install chromium, or set CHROME_PATH.');
 return found;
}
function isolatedConfig(){
 const base=(process.env.STEAMLAB_TEST_URL||'').replace(/\/$/,'');
 const url=new URL(base||'http://invalid');
 if(process.env.STEAMLAB_TEST_ISOLATED!=='1'||!['127.0.0.1','localhost'].includes(url.hostname)||!url.port||url.port==='8000')throw Error('Mutating checks require the isolated verify runner and a non-production loopback test port.');
 const out=path.resolve(process.env.STEAMLAB_TEST_OUTPUT||path.join(root,'tmp/auth-2026-10-04/browser'));
 fs.mkdirSync(out,{recursive:true});
 return {base,out};
}
module.exports={chromium:playwright.chromium,launchOptions:()=>({headless:true,executablePath:browserPath()}),isolatedConfig};
if(require.main===module)console.log(JSON.stringify({playwright:localRequire('playwright/package.json').version,browser:browserPath()}));
