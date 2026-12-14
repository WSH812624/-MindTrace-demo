/** Latest UI entry. Shares the event/API service with the existing engineering view. */
import {spawn,spawnSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import path from 'node:path';
import net from 'node:net';
import {fileURLToPath} from 'node:url';
const root=path.dirname(fileURLToPath(import.meta.url));
const port=Number(process.env.MT_PORT || 8135),bridgePort=8171;
async function occupied(port){return new Promise(resolve=>{const s=net.createConnection({host:'127.0.0.1',port});s.setTimeout(500);s.once('connect',()=>{s.destroy();resolve(true);});s.once('error',()=>resolve(false));s.once('timeout',()=>{s.destroy();resolve(false);});});}
for(const p of [port,bridgePort])if(await occupied(p)){console.error(`端口 ${p} 已占用，请关闭旧服务后再启动，避免连接到其他副本。`);process.exit(1);}
const python=[process.env.MT_PYTHON,path.join(process.env.LOCALAPPDATA || '', 'Python','bin','python.exe'),'python','python3','py'].filter(Boolean).find(p=>spawnSync(p,['--version'],{windowsHide:true,stdio:'ignore',timeout:5000}).status===0);
if(!python){console.error('未找到 Python，请设置 MT_PYTHON。');process.exit(1);}
const token=randomUUID();
process.argv[2]=String(port);process.env.MT_UI_ENTRY='/mind.html';
process.env.MT_BRIDGE_URL=`http://127.0.0.1:${bridgePort}`;process.env.MT_BRIDGE_TOKEN=token;
const bridge=spawn(python,['-B','mtbridge/preview_bridge.py'],{cwd:root,env:{...process.env,MT_LOCAL_TOKEN:token,MT_UI:`http://127.0.0.1:${port}`,MT_MODE:process.env.MT_API_KEY?'live':'deterministic'},windowsHide:true,stdio:['ignore','ignore','pipe']});
bridge.stderr.on('data',()=>console.error('Python Bridge 发生错误，请检查本机环境。'));
const {server}=await import('./server.mjs');
let stopping=false;
function close(code=0){if(stopping)return;stopping=true;bridge.kill();server.close();process.exitCode=code;setTimeout(()=>process.exit(code),200).unref();}
bridge.on('error',()=>{console.error('Python Bridge 无法启动。');close(1);});
bridge.on('exit',()=>{if(!stopping){console.error('Python Bridge 已退出。');close(1);}});
server.on('error',()=>close(1));
process.on('SIGINT',()=>close());process.on('SIGTERM',()=>close());process.on('exit',()=>bridge.kill());
console.log(`最新页面：http://127.0.0.1:${port}/ | ${process.env.MT_API_KEY?'live 已配置':'确定性规则（未调用模型），可在页面配置 Key'}`);
