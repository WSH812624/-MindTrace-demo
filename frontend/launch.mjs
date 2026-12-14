/** One local entry point. No dependency installation or silent live fallback. */
import { spawn, spawnSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root=path.dirname(fileURLToPath(import.meta.url));
const args=process.argv.slice(2);
const mode=args.includes('--live') ? 'live' : 'deterministic';
const nodeOnly=args.includes('--node-only'), bridgeOnly=args.includes('--bridge-only');
if(args.includes('--kimi-highspeed')) {
    if(args.includes('--engineering') || nodeOnly || bridgeOnly) {
        throw new Error('--kimi-highspeed 不与旧工程或单服务入口混用');
    }
    await import('../runtime/scripts/web_local.mjs');
} else {
if(mode==='live' && !process.env.MT_API_KEY) {
    console.error('live 需要在当前终端设置 MT_API_KEY；没有 Key 不启动，也不冒充模型分析。');process.exit(1);
}
if(!args.includes('--engineering') && !nodeOnly && !bridgeOnly) {
    await import('./preview-server.mjs');
    if(!args.includes('--no-browser')) {
        for(let i=0;i<60;i++) {
            try {if((await fetch('http://127.0.0.1:8135/api/health',{signal:AbortSignal.timeout(600)})).ok)break;}catch{}
            await new Promise(r=>setTimeout(r,250));
        }
        spawn('explorer.exe',['http://127.0.0.1:8135/'],{windowsHide:true,stdio:'ignore'}).on('error',()=>{});
    }
} else {
const candidates=[process.env.MT_PYTHON, path.join(process.env.LOCALAPPDATA || '', 'Python','bin','python.exe'), 'python', 'python3', 'py'].filter(Boolean);
const python=nodeOnly ? null : candidates.find(p=>spawnSync(p,['--version'],{windowsHide:true,stdio:'ignore',timeout:5000}).status === 0);
if(!nodeOnly && !python) {console.error('未找到可用 Python。请安装 Python 或设置 MT_PYTHON 为解释器路径。');process.exit(1);}
const children=[];
let stopping=false;
function stop(code=0) {if(stopping)return;stopping=true;for(const c of children)c.kill();process.exitCode=code;}
async function occupied(port) {
    const net=await import('node:net');
    return new Promise(resolve=>{const s=net.createConnection({host:'127.0.0.1',port});s.setTimeout(700);s.once('connect',()=>{s.destroy();resolve(true);});s.once('error',()=>resolve(false));s.once('timeout',()=>{s.destroy();resolve(false);});});
}
for(const port of [...(!bridgeOnly ? [8134] : []),...(!nodeOnly ? [8170] : [])]) {
    if(await occupied(port)) {console.error(`端口 ${port} 已占用。请先关闭对应旧服务，避免连错工程。`);process.exit(1);}
}
function start(command,args) {
    const child=spawn(command,args,{cwd:root,env:{...process.env,MT_BRIDGE_URL:'http://127.0.0.1:8170'},windowsHide:true,stdio:'inherit'});
    children.push(child);
    child.on('error',()=>{console.error('子服务无法启动，请检查运行环境。');stop(1);});
    child.on('exit',code=>{if(!stopping){console.error('子服务已退出，停止本次启动的其他服务。');stop(code || 1);}});
}
if(!bridgeOnly)start(process.execPath,['server.mjs','8134']);
if(!nodeOnly)start(python,['-B','mtbridge/bridge.py','--port','8170','--ui','http://127.0.0.1:8134','--mode',mode]);
async function wait(url) {
    for(let i=0;i<80 && !stopping;i++) {
        try {const r=await fetch(url,{signal:AbortSignal.timeout(700)});if(r.ok)return;}catch{}
        await new Promise(r=>setTimeout(r,250));
    }
    throw new Error('服务未能就绪');
}
try {
    if(!bridgeOnly)await wait('http://127.0.0.1:8134/api/health');
    if(!nodeOnly)await wait('http://127.0.0.1:8170/health');
    const url='http://127.0.0.1:8134/mine/?config=./config/user-mind.json';
    console.log(`\n模式：${mode==='live' ? 'live（调用情况以每轮结果为准）' : '确定性规则 · 未调用模型'}\n用户入口：${url}\nCtrl+C 停止本次启动的服务。`);
    if(!bridgeOnly && !args.includes('--no-browser'))spawn('explorer.exe',[url],{windowsHide:true,stdio:'ignore'}).on('error',()=>{});
}catch(e){console.error(e.message);stop(1);}
process.on('SIGINT',()=>stop());process.on('SIGTERM',()=>stop());

}
}
