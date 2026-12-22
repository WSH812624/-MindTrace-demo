/** Local competition service: static assets, scoped event stream, existing Python Bridge. */
import http from 'node:http';
import { readFile, stat, appendFile, writeFile, mkdir, readdir } from 'node:fs/promises';
import { createReadStream } from 'node:fs';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = path.dirname(fileURLToPath(import.meta.url));
const PORT = Number(process.argv[2] || process.env.PORT || 8134);
const BIND_HOST = process.env.MT_WEB_HOST === '0.0.0.0' ? '0.0.0.0' : '127.0.0.1';
const BRIDGE = process.env.MT_BRIDGE_URL || 'http://127.0.0.1:8170';
const TURN_TIMEOUT = Number(process.env.MT_BRIDGE_TIMEOUT_MS || 150000);
if (!Number.isInteger(TURN_TIMEOUT) || TURN_TIMEOUT < 100 || TURN_TIMEOUT > 150000) throw new Error('Invalid Bridge timeout');
if (!/^http:\/\/(127\.0\.0\.1|localhost):\d+$/.test(BRIDGE)) throw new Error('Bridge must be a local HTTP service');
const UI_ENTRY=process.env.MT_UI_ENTRY || '/mine/index.html';
let configuredKey=!!process.env.MT_API_KEY, settingsBusy=false;
let modelURL=process.env.MT_URL || 'https://api.deepseek.com/anthropic/v1/messages', modelName=process.env.MT_MODEL || 'deepseek-flash';
const MARKS_FILE = process.env.MT_MARKS_FILE || path.join(ROOT, 'mine', 'marks.jsonl');
const TRACE_DIR = process.env.MT_TRACE_DIR || path.join(ROOT, 'mtbridge', 'traces');
const MAX_RECENT = 1000;
const epoch = randomUUID();
let seq = 0, activeTurn = null, legacyQuarantined = false;
const clients = new Set(), recent = [], runs = [], upstreamIds = new Set();
const MIME = { '.html':'text/html', '.js':'text/javascript', '.mjs':'text/javascript', '.css':'text/css', '.json':'application/json', '.obj':'text/plain', '.png':'image/png', '.svg':'image/svg+xml', '.jpg':'image/jpeg' };
const validThread = t => typeof t === 'string' && /^[\w-]{1,64}$/.test(t);
const threadOf = url => url.searchParams.get('threadId') || 'ui-default';

function json(res, code, obj) {
    const body = JSON.stringify(obj);
    res.writeHead(code, { 'Content-Type':'application/json; charset=utf-8', 'Content-Length':Buffer.byteLength(body), 'Cache-Control':'no-store' });
    res.end(body);
}
async function readBody(req) {
    let size = 0; const chunks = [];
    for await (const c of req) {
        size += c.length;
        if (size > 400000) throw Object.assign(new Error('请求内容过大'), { status:413 });
        chunks.push(c);
    }
    try {
        const obj = JSON.parse(Buffer.concat(chunks).toString('utf8') || '{}');
        if (!obj || typeof obj !== 'object' || Array.isArray(obj)) throw new Error();
        return obj;
    } catch { throw Object.assign(new Error('请求 JSON 格式无效'), { status:400 }); }
}
function frame(e) { return `id: ${e.eventId}\ndata: ${JSON.stringify(e)}\n\n`; }
function broadcast(obj) {
    const evt = { ...obj, seq: ++seq, eventId: `${epoch}:${seq}` };
    recent.push(evt); if (recent.length > MAX_RECENT) recent.shift();
    for (const c of clients) if (c.threadId === evt.threadId) {
        try { c.res.write(frame(evt)); } catch { clients.delete(c); }
    }
    return evt;
}
function buffered(threadId, cursor = '') {
    const all = recent.filter(e => e.threadId === threadId);
    if (!cursor) return { recent:all, gap:false };
    const i = recent.findIndex(e => e.eventId === cursor);
    return { recent:i < 0 ? all : recent.slice(i+1).filter(e => e.threadId === threadId), gap:i < 0 };
}
function startRun(question, source, threadId) {
    const run = { runId:'run-'+randomUUID(), question:question.slice(0,6000), source, threadId, startedAt:Date.now(), events:[] };
    runs.unshift(run); if (runs.length > 100) runs.pop();
    broadcast({type:'question',runId:run.runId,threadId,question:run.question,source,ts:run.startedAt});
    return run;
}
function runSummary(run) {
    if (!run) return null;
    const totals = {};
    for (const e of run.events) if (e.node) totals[e.node] = (totals[e.node] || 0)+e.intensity;
    return {runId:run.runId,question:run.question,startedAt:run.startedAt,count:run.events.length,nodes:Object.keys(totals).length,totals,order:run.events.map(e=>e.node)};
}
async function bridgeCall(route, body, timeout = TURN_TIMEOUT) {
    const r = await fetch(BRIDGE+route, {
        ...(body ? { method:'POST',headers:{'Content-Type':'application/json',...(process.env.MT_BRIDGE_TOKEN ? {'X-Local-Token':process.env.MT_BRIDGE_TOKEN} : {})},body:JSON.stringify(body) } : {}),
        signal:AbortSignal.timeout(timeout),
    });
    if (!r.ok) {
        let msg = 'Bridge 请求失败';
        try {
            const payload = await r.json();
            if (typeof payload?.error === 'string' && payload.error.trim()) msg = payload.error.trim();
        } catch {}
        throw Object.assign(new Error(msg), { status: r.status >= 400 && r.status < 500 ? r.status : 502, bridgeResponded: true });
    }
    return r.json();
}

async function runTurn(run,view) {
    if(activeTurn || settingsBusy || run.submitted)throw Object.assign(new Error('本轮已提交或服务正在处理'),{status:409});
    if(legacyQuarantined)throw Object.assign(new Error('上一轮连接超时，请先恢复或重启本地服务后重试'),{status:503});
    activeTurn=run;run.submitted=true;
    try {
        const out=await bridgeCall('/turn',{text:run.question,threadId:run.threadId,runId:run.runId,view:view==='system' ? 'system' : 'user',deadlineMs:Math.max(10000, TURN_TIMEOUT - 10000)});
        const events=run.events.filter(e=>e.type==='event');
        return {...out,runId:run.runId,live:out.mode==='live' && out.route!=='degraded',
            streamEvents:events.length,streamEventIds:events.map(e=>e.eventId),eventOrigin:'bridge_result_mapping'};
    }catch (err) {
        if (err?.bridgeResponded) {
            throw Object.assign(new Error(err.message || '智能体本轮处理失败，请重试'),{status:err.status || 502});
        }
        legacyQuarantined=true;
        throw Object.assign(new Error('智能体连接失败或超时，本轮不补造结果；请点击「恢复连接」或重启服务'),{status:502});
    }finally{activeTurn=null;}
}

export const server = http.createServer(async (req,res) => {
    try {
        const ownOrigin = `http://${req.headers.host}`;
        const hostAllowed = [`127.0.0.1:${PORT}`,`localhost:${PORT}`].includes(req.headers.host)
            || (BIND_HOST === '0.0.0.0' && /^(127\.0\.0\.1|localhost)(:\d+)?$/.test(req.headers.host || ''));
        if (!hostAllowed
            || (req.headers.origin && req.headers.origin !== ownOrigin)) return json(res,403,{ok:false,error:'请求来源不允许'});
        const url = new URL(req.url,ownOrigin);
        const pathname = decodeURIComponent(url.pathname);
        if (req.method === 'OPTIONS') { res.writeHead(204,{'Access-Control-Allow-Methods':'GET, POST, OPTIONS','Access-Control-Allow-Headers':'Content-Type'}); return res.end(); }
        if (pathname === '/api/health') return json(res,200,{ok:!legacyQuarantined,port:PORT,clients:clients.size,epoch,busy:!!activeTurn,legacyQuarantined});
        if (pathname === '/api/reset-quarantine' && req.method === 'POST') {
            if (activeTurn || settingsBusy) return json(res,409,{ok:false,error:'请在本轮结束后恢复连接'});
            try {
                const h = await bridgeCall('/health', null, 2000);
                if (h.busy) return json(res,409,{ok:false,error:'后台上一轮仍在收尾，请等待数秒后再点「恢复连接」'});
            } catch {
                return json(res,503,{ok:false,error:'智能体后端暂未就绪，请检查启动窗口或重启服务'});
            }
            legacyQuarantined = false;
            return json(res,200,{ok:true,legacyQuarantined:false});
        }
        if (pathname === '/api/memory' && req.method === 'POST') {
            if(activeTurn || settingsBusy)return json(res,409,{ok:false,error:'请在本轮对话结束后操作记忆'});
            const body=await readBody(req);
            settingsBusy=true;
            try {
                const r=await fetch(BRIDGE+'/memory',{method:'POST',headers:{'Content-Type':'application/json','X-Local-Token':process.env.MT_BRIDGE_TOKEN || ''},body:JSON.stringify(body),signal:AbortSignal.timeout(10000)});
                return json(res,r.status,await r.json());
            }catch{return json(res,503,{ok:false,error:'暂时无法确认操作结果，请先刷新记忆列表。'});}
            finally{settingsBusy=false;}
        }

        if (pathname === '/api/mine/bridge-health' && req.method === 'GET') {
            try {
                const h = await bridgeCall(url.searchParams.get('eco')==='1'?'/health?eco=1':'/health',null,3000);
                return json(res,200,{version:h.version,features:h.features,entryDiagnosticEnabled:h.entryDiagnosticEnabled,entryRawEnabled:h.entryRawEnabled,traceFirstHandoff:h.traceFirstHandoff,kimiAllTurnsLow:h.kimiAllTurnsLow,stageSummary:h.stageSummary,l0EntryExtract:h.l0EntryExtract,l5EntryExtract:h.l5EntryExtract,l6EntryExtract:h.l6EntryExtract,traceCueExtractLayers:h.traceCueExtractLayers,ok:h.ok,mode:h.mode,hasKey:!!h.hasKey,busy:!!activeTurn,legacyQuarantined,...(h.ecosystem?{ecosystem:h.ecosystem}:{})});
            } catch { return json(res,503,{ok:false,error:'智能体服务未连接，请启动 Python Bridge'}); }
        }
        if (pathname === '/api/mine/progress' && req.method === 'GET') {
            const threadId = url.searchParams.get('threadId');
            if (!validThread(threadId)) return json(res,400,{ok:false,error:'无效会话'});
            try { return json(res,200,await bridgeCall('/progress',{threadId},5000)); }
            catch { return json(res,503,{ok:false,error:'暂时无法读取对话卷宗'}); }
        }
        if (pathname === '/api/mine/contrast' && req.method === 'GET') {
            const tid = threadOf(url);
            if (!validThread(tid)) return json(res,400,{ok:false,error:'无效线程'});
            try { return json(res,200,await bridgeCall('/contrast',{threadId:tid},5000)); }
            catch { return json(res,503,{ok:false,error:'暂时无法读取历史采样'}); }
        }
        if (pathname === '/api/mine/ask' && req.method === 'POST') {
            const b = await readBody(req), text = typeof (b.text ?? b.question) === 'string' ? (b.text ?? b.question).trim() : '';
            const tid = b.threadId || 'ui-default';
            if (!text || text.length > 6000 || !validThread(tid)) return json(res,400,{ok:false,error:'请输入有效消息和线程'});
            if (activeTurn || settingsBusy) return json(res,409,{ok:false,error:'上一轮/上一位体验者的回复或设置仍在处理中，请稍候'});
            const run = startRun(text,b.source || 'ui',tid);
            return json(res,200,{ok:true,runId:run.runId,clients:clients.size,quarantined:legacyQuarantined});
        }
        if (pathname === '/api/mine/turn' && req.method === 'POST') {
            const b=await readBody(req);
            const run=runs.find(r=>r.runId===b.runId && r.threadId===b.threadId);
            if(!run || b.text!==run.question || !validThread(b.threadId))return json(res,400,{ok:false,error:'请先记录本轮问题'});
            return json(res,200,await runTurn(run,b.view));
        }
        if(pathname==='/api/chat' && req.method==='POST') {
            const b=await readBody(req);
            if(typeof b.text!=='string' || !b.text.trim() || b.text.length>6000 || !validThread(b.threadId))
                return json(res,400,{ok:false,error:'请输入有效消息和线程'});
            if(activeTurn || settingsBusy)return json(res,409,{ok:false,error:'上一轮仍在处理中'});
            const run=startRun(b.text.trim(),'ui',b.threadId);
            return json(res,200,await runTurn(run,'user'));
        }
        if(pathname==='/api/settings' && req.method==='GET')
            return json(res,200,{hasKey:configuredKey,url:modelURL,model:modelName});
        if(pathname==='/api/settings' && req.method==='POST') {
            const b=await readBody(req);
            let nextURL;
            try {nextURL=new URL(b.url);}catch{return json(res,400,{ok:false,error:'请填写有效的 HTTPS 模型接口'});}
            if(nextURL.protocol!=='https:' || nextURL.username || nextURL.password || typeof b.key!=='string' ||
                b.key.length>4000 || typeof b.model!=='string' || !b.model.trim() || b.model.length>200)
                return json(res,400,{ok:false,error:'请检查接口、Key 和模型名称'});
            const trimmedKey = b.key.trim();
            if (trimmedKey && !/^[\x21-\x7E]+$/.test(trimmedKey))
                return json(res,400,{ok:false,error:'API Key 只能包含可见英文、数字或符号，请检查是否误粘了中文、空格或零宽字符'});
            const normalizedUrl = nextURL.href.replace(/\/+$/, '');
            if(normalizedUrl !== 'https://api.moonshot.cn/anthropic/v1/messages' || b.model.trim() !== 'kimi-k3.1-pro-highspeed')return json(res,400,{ok:false,error:'此试用版仅允许 Kimi Highspeed'}); if(activeTurn || settingsBusy)return json(res,409,{ok:false,error:'请在本轮结束后修改设置'});
            settingsBusy=true;
            try {
                await bridgeCall('/settings',{key:trimmedKey,url:normalizedUrl,model:b.model.trim()},10000);
                configuredKey=!!trimmedKey;modelURL=normalizedUrl;modelName=b.model.trim();
                return json(res,200,{hasKey:configuredKey});
            } catch {return json(res,502,{ok:false,error:'模型设置未应用，请检查本机 Bridge'});}
            finally {settingsBusy=false;}
        }
        if (pathname === '/api/mine/event' && req.method === 'POST') {
            if (process.env.MT_BRIDGE_TOKEN && req.headers['x-local-token'] !== process.env.MT_BRIDGE_TOKEN) {
                return json(res,403,{ok:false,error:'事件来源未授权'});
            }
            const b = await readBody(req);
            const list = Array.isArray(b.events) ? b.events : [b];
            let accepted = 0, duplicates = 0, runId = null;
            for (const raw of list) {
                if (!raw || typeof raw !== 'object') continue;
                const explicitRun = raw.runId || b.runId;
                const run = explicitRun ? runs.find(r=>r.runId === explicitRun && r.threadId === (raw.threadId || b.threadId)) : (!legacyQuarantined ? activeTurn : null);
                if (!run) return json(res,409,{ok:false,error:'事件缺少可关联的线程和历程'});
                const upstreamId = raw.eventId ? `${run.threadId}:${run.runId}:${raw.eventId}` : null;
                if (upstreamId && upstreamIds.has(upstreamId)) { duplicates++; runId=run.runId; continue; }
                const node = raw.stage ?? raw.node ?? raw.id ?? raw.region;
                const isState = raw.state && typeof raw.state === 'object' && !Array.isArray(raw.state);
                if (!isState && (typeof node !== 'string' || !node || node.length > 80)) continue;
                const value = raw.intensity ?? raw.value ?? raw.activity ?? 1;
                if (!isState && (typeof value !== 'number' || !Number.isFinite(value))) continue;
                const common = {runId:run.runId,threadId:run.threadId,ts:Date.now(),source:String(raw.source || b.source || 'agent').slice(0,80)};
                const evt = broadcast(isState ? {...common,type:'state',state:raw.state} : {
                    ...common,type:'event',node,intensity:Math.max(0,Math.min(1,value)),
                    note:String(raw.note ?? raw.text ?? '').slice(0,500),
                    origin:raw.origin || 'legacy_mapping',
                    evidence:Array.isArray(raw.evidence) ? raw.evidence.filter(e=>typeof e==='string').slice(0,10) : [],
                    confirmed:raw.confirmed === true,
                });
                if (upstreamId) { upstreamIds.add(upstreamId); if(upstreamIds.size > 4000) upstreamIds.delete(upstreamIds.values().next().value); }
                run.events.push(evt); if (run.events.length > 400) run.events.shift();
                runId=run.runId; accepted++;
            }
            return json(res,accepted || duplicates ? 200 : 400,{ok:!!(accepted || duplicates),accepted,duplicates,runId,clients:clients.size});
        }
        if (pathname === '/api/mine/stream' && req.method === 'GET') {
            const tid=threadOf(url);
            if (!validThread(tid)) return json(res,400,{ok:false,error:'无效线程'});
            res.writeHead(200,{'Content-Type':'text/event-stream; charset=utf-8','Cache-Control':'no-cache, no-transform',Connection:'keep-alive','X-Accel-Buffering':'no'});
            res.write(': connected\n\n');
            const batch=buffered(tid,req.headers['last-event-id'] || url.searchParams.get('after') || '');
            if (batch.gap) res.write('event: gap\ndata: {}\n\n');
            for (const e of batch.recent) res.write(frame(e));
            const c={res,threadId:tid}; clients.add(c);
            const hb=setInterval(()=>res.write(': ping\n\n'),15000);
            res.on('close',()=>{clearInterval(hb);clients.delete(c);});
            return;
        }
        if (pathname === '/api/mine/state' && req.method === 'GET') {
            const tid=threadOf(url);
            if (!validThread(tid)) return json(res,400,{ok:false,error:'无效线程'});
            return json(res,200,{ok:true,epoch,...buffered(tid,url.searchParams.get('after') || '')});
        }
        if (pathname === '/api/mine/runs' && req.method === 'GET') {
            const tid=threadOf(url);
            if (!validThread(tid)) return json(res,400,{ok:false,error:'无效线程'});
            const own=runs.filter(r=>r.threadId === tid);
            return json(res,200,{ok:true,current:runSummary(own[0]),previous:runSummary(own[1]),total:own.length});
        }
        if (pathname === '/api/mine/marks' && req.method === 'GET') {
            const tid=threadOf(url);
            if (!validThread(tid)) return json(res,400,{ok:false,error:'无效线程'});
            let marks=[];
            try { marks=(await readFile(MARKS_FILE,'utf8')).split(/\r?\n/).filter(Boolean).flatMap(l=>{try{return [JSON.parse(l)];}catch{return [];}}); } catch {}
            return json(res,200,{ok:true,marks:marks.filter(m=>m.threadId === tid)});
        }
        if (pathname === '/api/mine/mark' && req.method === 'POST') {
            const b=await readBody(req);
            if (!validThread(b.threadId) || typeof b.node!=='string' || !b.node || typeof b.text!=='string' || !b.text.trim()) return json(res,400,{ok:false,error:'需要节点、笔记和线程'});
            const run=runs.find(r=>r.runId===b.runId && r.threadId===b.threadId);
            const rec={node:b.node.slice(0,80),text:b.text.trim().slice(0,300),threadId:b.threadId,runId:run?.runId || null,question:run?.question || '',ts:Date.now()};
            await mkdir(path.dirname(MARKS_FILE),{recursive:true}); await appendFile(MARKS_FILE,JSON.stringify(rec)+'\n','utf8');
            try {
                const rawMarks = (await readFile(MARKS_FILE,'utf8')).split(/\r?\n/).filter(Boolean);
                if (rawMarks.length > 600) await writeFile(MARKS_FILE, rawMarks.slice(-500).join('\n')+'\n', 'utf8');
            } catch {}
            broadcast({type:'mark',...rec}); return json(res,200,{ok:true,mark:rec});
        }
        if (pathname === '/api/mine/traces' && req.method === 'GET') {
            const rows=[];
            try {
                for (const f of (await readdir(TRACE_DIR)).filter(f=>f.endsWith('.jsonl'))) {
                    for (const line of (await readFile(path.join(TRACE_DIR,f),'utf8')).split(/\r?\n/).filter(Boolean)) {
                        try {
                            const r=JSON.parse(line);
                            rows.push({traceId:r.traceId,caseId:r.caseId,group:r.group,desc:r.desc,descDev:r.descDev || r.desc,
                                tier:r.tier,runner:r.runner,text:r.text,route:r.route,verdict:r.verdict || 'NOCHECK',partial:!!r.partial,
                                state:r.state,checks:r.checks || [],provenance:/demo/i.test(f) ? '手写示例回放' : '历史评测回放',
                                events:(r.events || []).map(e=>({stage:e.stage,intensity:e.intensity,note:e.note,noteDev:e.noteDev || ''}))});
                        } catch {}
                    }
                }
                return json(res,200,{ok:true,count:rows.length,traces:rows});
            } catch { return json(res,200,{ok:false,count:0,traces:[],error:'还没有轨迹'}); }
        }
        if (req.method !== 'GET' && req.method !== 'HEAD') return json(res,405,{ok:false,error:'不支持此操作'});
        const rel=pathname==='/' ? UI_ENTRY : pathname==='/mine' || pathname==='/mine/' ? '/mine/index.html' : pathname;
        if (!/^\/(mind\.(html|css|js)|path-inference\.mjs|mine\/(index\.html|css\/[\w.-]+\.css|js\/[\w.-]+\.js|config\/[\w.-]+\.json|vendor\/.+\.js)|shared\/[\w.-]+\.mjs|human\/models\/.+\.obj)$/.test(rel)) return json(res,404,{ok:false,error:'资源不存在'});
        const full=path.resolve(ROOT,'.'+rel);
        if (!full.startsWith(ROOT+path.sep)) return json(res,403,{ok:false,error:'路径不允许'});
        const st=await stat(full);
        if (!st.isFile()) return json(res,404,{ok:false,error:'资源不存在'});
        res.writeHead(200,{'Content-Type':(MIME[path.extname(full)] || 'application/octet-stream')+'; charset=utf-8','Content-Length':st.size,'Cache-Control':'no-cache','X-Content-Type-Options':'nosniff'});
        if (req.method === 'HEAD') return res.end();
        createReadStream(full).on('error',()=>res.destroy()).pipe(res);
    } catch (err) {
        if (res.headersSent) return res.destroy();
        json(res,err.status || (err.code === 'ENOENT' ? 404 : err instanceof URIError ? 400 : 500),{ok:false,error:err.status ? err.message : '服务暂时无法处理此请求'});
    }
});
server.listen(PORT,BIND_HOST,()=>console.log(`MindTrace http://127.0.0.1:${PORT}/mind.html | Bridge ${BRIDGE}`));
server.on('error',err=>{console.error(`服务无法启动：${err.code || 'unknown'}`);process.exitCode=1;});
function close() { for(const c of clients)c.res.end(); server.close(()=>process.exit()); }
process.on('SIGINT',close); process.on('SIGTERM',close);
