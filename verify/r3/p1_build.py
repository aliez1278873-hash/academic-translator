"""Create an isolated unpacked QA build, retaining the original R2 runtime."""
from pathlib import Path
import hashlib,json,shutil,subprocess,sys
from run_manager import sha
repo=Path(__file__).resolve().parents[2]
front=repo/'academic-translator/frontend'
old=repo/'run-tmp/R2/final/win-unpacked'
parent=repo/'run-tmp/R3/P1'
out=(parent/sys.argv[1]).resolve()
if out.parent!=parent.resolve():raise ValueError('build name')
out.mkdir()
dest=out/'win-unpacked'
renderer=dest/'resources/backend/frontend'
def exclude(path,names):
    if Path(path)==old/'resources/backend':return ['frontend']
    if Path(path)==old/'resources':return ['app.asar']
    return []
shutil.copytree(old,dest,ignore=exclude)
shell="""
const asar=require('@electron/asar'),fs=require('node:fs'),path=require('node:path');
const [original,stage,output]=process.argv.slice(1);
asar.extractAll(original,stage);
const file=path.join(stage,'main.js'),main=fs.readFileSync(file,'utf8');
const anchor="const fs = require('node:fs');";
if(main.split(anchor).length!==2) throw Error('shell changed');
fs.writeFileSync(file,main.replace(anchor,anchor+~
const isolated=app.commandLine.getSwitchValue('user-data-dir')||path.resolve(process.resourcesPath,'../../P1-test-data');
fs.mkdirSync(isolated,{recursive:true});
app.setPath('userData',isolated);
app.setPath('sessionData',isolated);
Object.assign(process.env,{KEY_STORE_FILE:path.join(isolated,'qa-keys.json'),PERSIST_API_KEY:'0',
    DEEPSEEK_API_KEY:'',DEEPSEEK_BASE_URL:'http://127.0.0.1:1',AT_DIAG_LOG:path.join(isolated,'qa.log')});
~));
asar.createPackage(stage,output).catch(e=>{console.error(e);process.exitCode=1});
""".replace('~',chr(96))
subprocess.run(['node','-e',shell,old/'resources/app.asar',out/'shell',dest/'resources/app.asar'],
               cwd=front.parent/'desktop',check=True)
with (out/'build.log').open('w',encoding='utf8') as log:
    for cmd in [['typescript/bin/tsc','--noEmit','-p','tsconfig.app.json'],
                ['vite/bin/vite.js','build','--outDir',renderer]]:
        subprocess.run(['node','node_modules/'+cmd[0],*cmd[1:]],cwd=front,stdout=log,stderr=subprocess.STDOUT,check=True)
assert (renderer/'index.html').is_file()
files={f.relative_to(out).as_posix():sha(f) for f in sorted(dest.rglob('*')) if f.is_file()}
for name,h in files.items():
    if name.startswith('win-unpacked/resources/backend/frontend/') or name.endswith('/app.asar'):continue
    assert h==sha(old.parent/name)
data=dict(id=out.name,commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=repo,text=True).strip(),
          layout=sha(front/'src/services/pageLayout.ts'),builder=sha(Path(__file__)),baseShell=sha(old/'resources/app.asar'),
          sha256=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(),files=files)
(out/'package.json').write_text(json.dumps(data,ensure_ascii=False,indent=1),'utf8')
print(data['id'],data['sha256'])
