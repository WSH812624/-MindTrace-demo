/** Serve the maintained frontend in place; import no bundled legacy agent. */
import {spawn,spawnSync} from 'node:child_process';
import {randomUUID} from 'node:crypto';
import {existsSync} from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
const runtime=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const workspace=path.resolve(runtime,'../..');
const siblingFrontend=path.resolve(runtime,'../frontend');
const frontend=process.env.MT_FRONTEND_ROOT || (existsSync(path.join(siblingFrontend,'mind.html'))
    ? siblingFrontend : path.join(workspace,'来路MindTrace-开发版','来路心智可视化-交付包'));
const port=Number(process.env.MT_WEB_PORT || 8136), bridgePort=Number(process.env.MT_BRIDGE_PORT || 8172);
if(!existsSync(path.join(frontend,'mind.html')))throw new Error('找不到指定网页，请设置 MT_FRONTEND_ROOT');
async function occupied(p){return new Promise(resolve=>{const s=net.createConnection({host:'127.0.0.1',port:p});s.once('connect',()=>{s.destroy();resolve(true)});s.once('error',()=>resolve(false));});}
for(const p of [port,bridgePort])if(await occupied(p))throw new Error(`端口 ${p} 已占用，不会覆盖其他聊天的服务`);
const python=process.env.MT_PYTHON || spawnSync('py',['-3.14','-c','import sys;print(sys.executable)'],{encoding:'utf8',windowsHide:true}).stdout?.trim();
if(!python)throw new Error('未找到 Python 3.14');
const token=randomUUID();
delete process.env.MT_API_KEY; // Never inherit a previously exposed/unknown key.
// Common Kimi preview/delivery entry. A supplied 0 (or blank value) is an explicit opt-out.
process.env.MT_TRACE_FIRST_HANDOFF ??= '1';
process.env.MT_KIMI_ALL_TURNS_LOW ??= '1';
// This independent development candidate defaults to the owner-tested repair profile.
process.env.MT_L0_ENTRY_EXTRACT ??= '1';
process.env.MT_TRACE_CUE_EXTRACT_LAYERS ??= 'L1,L2,L3,L4';
process.env.MT_MODEL ||= 'kimi-k3.1-pro-highspeed';
process.env.MT_URL ||= 'https://api.moonshot.cn/anthropic/v1/messages';
process.env.MT_UI_ENTRY='/mind.html';process.env.MT_BRIDGE_URL=`http://127.0.0.1:${bridgePort}`;
process.env.MT_BRIDGE_TOKEN=token;process.argv[2]=String(port);
const child=spawn(python,['-B',path.join(runtime,'scripts/web_bridge.py')],{
    cwd:runtime,windowsHide:true,stdio:['ignore','ignore','pipe'],
    env:{...process.env,MT_UI:`http://127.0.0.1:${port}`,MT_BRIDGE_PORT:String(bridgePort),MT_WEB_MAX_CALLS:'unlimited'},
});
child.stderr.on('data',()=>console.error('智能体 Bridge 发生错误，详细异常未输出到网页。'));
let server,closing=false;
function close(code=0){if(closing)return;closing=true;child.kill();server?.close();setTimeout(()=>process.exit(code),300).unref();}
child.on('error',()=>close(1));child.on('exit',()=>{if(!closing)close(1)});
process.on('SIGINT',()=>close());process.on('SIGTERM',()=>close());process.on('exit',()=>child.kill());
let ready=false;
for(let i=0;i<80;i++){
    try{const h=await fetch(process.env.MT_BRIDGE_URL+'/health');if(h.ok){ready=true;break}}catch{}
    await new Promise(r=>setTimeout(r,100));
}
if(!ready){close(1);throw new Error('Bridge 启动失败');}
({server}=await import(pathToFileURL(path.join(frontend,'server.mjs')).href));
console.log(`优化版智能体网页：http://127.0.0.1:${port}/mind.html`);
console.log('请在网页设置中输入未泄露的 Key。累计请求次数不限；单轮重试限制仍保留。');
