/** Additional 50980 local / container deployment entry; no service is killed, no dotenv is loaded. */
import path from 'node:path';
import fs from 'node:fs';
import os from 'node:os';
import net from 'node:net';
import {randomUUID} from 'node:crypto';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {spawn,spawnSync} from 'node:child_process';
const here=path.dirname(fileURLToPath(import.meta.url)),root=path.dirname(here), runtime=path.join(root,'runtime'),frontend=path.join(root,'frontend');
const argv=process.argv.slice(2), allowed=new Set(['--check','--smoke','--demo','--judge','--web-port','--bridge-port','--data','--budget']);
const flags=new Set(), values={};
for(let i=0;i<argv.length;i++){const a=argv[i];if(!allowed.has(a)||flags.has(a))throw Error('Unknown or duplicate argument: '+a);flags.add(a);if(['--web-port','--bridge-port','--data','--budget'].includes(a)){const value=argv[++i];if(!value||value.startsWith('--'))throw Error('Missing value for '+a);values[a]=value;}}
const judge=flags.has('--judge'),demo=judge||flags.has('--demo'),smoke=flags.has('--smoke');
if(flags.has('--budget')&&(!demo||judge))throw Error('A numeric budget is an explicit non-judge demo-only option.');
if(smoke&&flags.has('--data'))throw Error('Smoke always uses a new empty data directory, never an existing one.');
function n(s,fallback){const num=Number(s??fallback);if(!Number.isSafeInteger(num)||num<1||num>65535)throw Error('Invalid positive number');return num}
const profile=JSON.parse(fs.readFileSync(path.join(here,'profile.json'),'utf8'));
const candidatePython=process.env.MT_PORTABLE_PYTHON,systemLocal=process.env.LOCALAPPDATA;
const ecoRequested=process.env.MT_ECO_MODULE,ecoPython=process.env.MT_ECO_PYTHON,requestedWebHost=process.env.MT_WEB_HOST;
for(const name of Object.keys(process.env)){if(/^(MT_|LITM_|PYTHONPATH$|PYTHONHOME$|PYTHONSTARTUP$|NODE_OPTIONS$)/i.test(name))delete process.env[name];}
Object.assign(process.env,profile,{PYTHONUTF8:'1',PYTHONDONTWRITEBYTECODE:'1',PYTHONNOUSERSITE:'1',PYTHONPATH:''});
if(demo){process.env.MT_ENTRY_DIAG_RAW='0';process.env.MT_ENTRY_DIAG_RAW_THREAD='';}

const ecoMode=judge?'rag_guard':ecoRequested===undefined?(demo?'rag_guard':'off'):ecoRequested;
if(!['off','rag_guard'].includes(ecoMode))throw Error('MT_ECO_MODULE must be off or rag_guard.');
if(ecoMode==='rag_guard'){process.env.MT_ECO_MODULE=ecoMode;if(ecoPython)process.env.MT_ECO_PYTHON=ecoPython;}
if(Number(process.versions.node.split('.')[0])!==24)throw Error('This distribution requires Node 24.x.');
const must=['frontend/mind.html','frontend/server.mjs','runtime/scripts/web_bridge.py','runtime/docs/asset-risk-lexicon.yaml','runtime/src/lexicon_generated.py','runtime/data/rag_chunks.jsonl','runtime/spec/prompts/1-镜像师.v2.md','runtime/spec/prompts/2-愈疗师.v2.md','runtime/spec/prompts/3-溯源师.v2.md','runtime/spec/prompts/4-叙事师.v2.md','runtime/spec/prompts/5-规划师.v2.md','runtime/spec/prompts/6-总调度.v2.md'];
for(const rel of must){const file=path.join(root,rel);if(!fs.existsSync(file)||!fs.statSync(file).isFile())throw Error('Package resource missing: '+rel);const r=path.relative(fs.realpathSync(root),fs.realpathSync(file));if(r.startsWith('..'+path.sep)||path.isAbsolute(r))throw Error('Resource points outside package: '+rel);}
const interpreters=candidatePython?[[candidatePython,[]]]:process.platform==='win32'?[[path.join(root,'.venv','Scripts','python.exe'),[]],['py',['-3.14']],...(systemLocal?[[path.join(systemLocal,'Python','pythoncore-3.14-64','python.exe'),[]]]:[]),['python',[]]]:[[path.join(root,'.venv','bin','python'),[]],['python3.14',[]],['python3',[]]];
let py;
for(const [p,pre] of interpreters){const r=spawnSync(p,[...pre,'-B','-c','import sys,yaml;assert sys.version_info[:2]==(3,14) and yaml.__version__=="6.0.3";print(sys.executable)'],{encoding:'utf8',windowsHide:true,timeout:10000});if(r.status===0&&r.stdout.trim()) {py=r.stdout.trim();break;}}
if(!py)throw Error('Missing Python 3.14 + PyYAML 6.0.3. Use a package-local .venv or MT_PORTABLE_PYTHON.');
const manifest=path.join(here,'package.sha256.json');
if(!fs.existsSync(manifest))throw Error('Package manifest missing: portable/package.sha256.json');
const verified=spawnSync(py,['-B',path.join(here,'integrity.py'),'verify'],{encoding:'utf8',windowsHide:true,timeout:90000});
if(verified.status!==0)throw Error('Package verification failed: '+(verified.stderr||verified.stdout||verified.error?.message||'unknown').slice(0,300));
function clearPort(p){return new Promise((ok,no)=>{const s=net.createServer();s.unref();s.once('error',no);s.listen(p,'127.0.0.1',()=>{const chosen=s.address().port;s.close(()=>ok(chosen));});});}
async function preferredPort(p){try{return await clearPort(p);}catch{return clearPort(0);}}
const automatic=smoke||judge;
const port=smoke&&!values['--web-port']?await clearPort(0):judge&&!values['--web-port']?await preferredPort(50980):n(values['--web-port'],50980);
let bridgePort=smoke&&!values['--bridge-port']?await clearPort(0):judge&&!values['--bridge-port']?await preferredPort(50981):n(values['--bridge-port'],50981);
while(automatic&&!values['--bridge-port']&&port===bridgePort)bridgePort=await clearPort(0);
if(port===bridgePort)throw Error('Two distinct ports required.');
const budget=values['--budget']===undefined?null:n(values['--budget']);
if(judge||!flags.has('--check')){await clearPort(port);await clearPort(bridgePort);}
if(flags.has('--check')){console.log(JSON.stringify({preflight:'PASS',node:process.version,python:'3.14.x',pyyaml:'6.0.3',manifest:'verified',profile:demo?'demo':'50980',web:port,bridge:bridgePort,budget}));process.exit(0);}
const data=smoke?fs.mkdtempSync(path.join(os.tmpdir(),'mindtrace-offline-health-')):values['--data']?path.resolve(values['--data']):path.join(root,'workdata',...(judge?['judge']:[]));
const session=path.join(data,'sessions');process.env.LOCALAPPDATA=data;
Object.assign(process.env,{NO_PROXY:'127.0.0.1,localhost',no_proxy:'127.0.0.1,localhost',MT_WEB_PORT:String(port),MT_BRIDGE_PORT:String(bridgePort),MT_FRONTEND_ROOT:frontend,MT_WEB_STORAGE:session,MT_MARKS_FILE:path.join(data,'marks','marks.jsonl'),MT_TRACE_DIR:path.join(data,'traces'),MT_DIAG_DIR:path.join(data,'diagnostics'),MT_UI_ENTRY:'/mind.html',MT_UI:'http://127.0.0.1:'+port,MT_BRIDGE_URL:'http://127.0.0.1:'+bridgePort,MT_WEB_MAX_CALLS:budget===null?'unlimited':String(budget),MT_BRIDGE_TOKEN:randomUUID()});
process.argv[2]=String(port);
const child=spawn(py,['-B',path.join(runtime,'scripts','web_bridge.py')],{cwd:runtime,windowsHide:true,stdio:['ignore','ignore','pipe'],env:process.env});
let bridgeError=false,bridgeStderr='';child.stderr.on('data',d=>{bridgeError=true;if(bridgeStderr.length<2000)bridgeStderr+=d.toString('utf8');});let server,shutting=false;
function cleanSmokeData(){if(smoke&&data.startsWith(os.tmpdir())){try{fs.rmSync(data,{recursive:true,force:true});}catch{}}}
function safeErrTail(){return bridgeStderr.replace(/sk-[A-Za-z0-9_-]{6,}/g,'sk-***').trim().slice(-400);}
function close(code=0){if(shutting)return;shutting=true;server?.close();if(child.exitCode===null)child.kill();cleanSmokeData();setTimeout(()=>process.exit(code),250).unref();}
child.on('error',e=>{console.error('Bridge process error: '+e.message);close(1);});child.on('exit',c=>{if(!shutting){if(c)console.error('Bridge exited unexpectedly ('+c+'): '+safeErrTail());close(1);}});process.on('SIGTERM',()=>close());process.on('SIGINT',()=>close());process.on('exit',()=>{if(child.exitCode===null)child.kill();cleanSmokeData();});
try{
 let health;
 for(let i=0;i<120;i++){try{const res=await fetch(process.env.MT_BRIDGE_URL+'/health',{signal:AbortSignal.timeout(600)});if(res.ok){health=await res.json();break;}}catch{}await new Promise(resolve=>setTimeout(resolve,100));}
 if(!health)throw Error('Bridge failed to start'+(bridgeError?' ('+safeErrTail()+')':''));
 const webHostEnv=requestedWebHost;
 if(webHostEnv==='0.0.0.0')process.env.MT_WEB_HOST='0.0.0.0';
 ({server}=await import(pathToFileURL(path.join(frontend,'server.mjs')).href));if(!server.listening)await new Promise((ok,no)=>{server.once('listening',ok);server.once('error',no);});
 if(judge){
  const base=process.env.MT_UI,url=base+'/mind.html', proxy=await fetch(base+'/api/mine/bridge-health',{signal:AbortSignal.timeout(2500)}), page=await fetch(url,{signal:AbortSignal.timeout(2500)});
  const h=await proxy.json(), f=h.features, g=h.ecosystem?.ragGuard;
  if(!proxy.ok||!page.ok||!h.ok||h.hasKey!==false||h.entryRawEnabled!==false||health.requestUsage?.limit!==null||health.requestUsage?.used!==0||!f?.multiSession||f.crossSessionMemory!==false||f.memoryEdit!==false)throw Error('Judge safety/profile checks failed; browser not opened.');
  console.log(JSON.stringify({judge:'ready',url,rawDiagnostics:false,modelRequests:0,requestLimit:null,multiSession:true,crossSessionMemory:false,memoryEdit:false,ragGuard:g}));
  if(g?.status==='degraded'||g?.status==='denied')console.warn('RAG guard did not pass its check. Do not report ecosystem B as active. See the deployment guide.');
  if(!smoke&&process.platform==='win32'){
   const open=spawn('explorer.exe',[url],{stdio:'ignore',windowsHide:true,detached:true});
   open.on('error',()=>console.warn('Open this address in your browser: '+url));open.unref();
  }
 }
 if(smoke){const base=process.env.MT_UI,h=await (await fetch(base+'/api/health')).json(),proxied=await (await fetch(base+'/api/mine/bridge-health')).json(),page=await fetch(base+'/mind.html');
 const stack=[health],all={};while(stack.length){const o=stack.pop();for(const [k,v] of Object.entries(o)){if(v&&typeof v==='object'&&!Array.isArray(v))stack.push(v);else all[k]=v;}}
 if(!h.ok||!page.ok||!proxied.ok||all.entryDiagnosticEnabled!==true||all.entryRawEnabled!==!demo||all.used!==0||all.limit!==budget)throw Error('Smoke: web, bridge proxy, raw diagnostics or request-budget check failed.');
 console.log(JSON.stringify({smoke:'PASS',offline:true,modelCalls:0,web:port,bridge:bridgePort,page:page.status,frontend:h.ok,proxied:proxied.ok,basicDiagnostic:all.entryDiagnosticEnabled,raw:all.entryRawEnabled,limit:budget,data}));close(0);}
 else console.log('MindTrace: '+process.env.MT_UI+'/mind.html (manual key, no automatic model calls)');
}catch(e){console.error(e.message);close(1);}
