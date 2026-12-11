const fs=require('node:fs'),path=require('node:path'),{spawnSync}=require('node:child_process');
const root=path.resolve(__dirname,'..');
const local=path.join(root,'.venv',process.platform==='win32'?'Scripts/python.exe':'bin/python');
const python=process.env.STEAMLAB_PYTHON||(fs.existsSync(local)?local:process.platform==='win32'?'python':'python3');
const result=spawnSync(python,[path.join(root,'scripts','verify_system.py'),...process.argv.slice(2)],{cwd:root,stdio:'inherit',env:{...process.env,STEAMLAB_NODE:process.execPath},windowsHide:true});
if(result.error){console.error(result.error.message);process.exitCode=1}else process.exitCode=result.status??1;
