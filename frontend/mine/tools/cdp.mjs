/**
 * cdp.mjs —— 极简 CDP 客户端（Node 内置 WebSocket，无第三方依赖）
 * 供 probe.mjs / probe-frame.mjs 共用。
 */
import { spawn } from 'node:child_process';

export const sleep = (ms) => new Promise(r => setTimeout(r, ms));

const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';

export class CDP {
    constructor(ws) {
        this.ws = ws;
        this.id = 0;
        this.pending = new Map();
        this.listeners = [];
        ws.addEventListener('message', (ev) => {
            const msg = JSON.parse(ev.data);
            if (msg.id && this.pending.has(msg.id)) {
                const { resolve, reject } = this.pending.get(msg.id);
                this.pending.delete(msg.id);
                msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result);
            } else if (msg.method) {
                for (const fn of this.listeners) fn(msg);
            }
        });
    }
    send(method, params = {}, timeoutMs = 60000, sessionId = null) {
        const id = ++this.id;
        const msg = { id, method, params };
        if (sessionId) msg.sessionId = sessionId;
        this.ws.send(JSON.stringify(msg));
        return new Promise((resolve, reject) => {
            this.pending.set(id, { resolve, reject });
            setTimeout(() => {
                if (this.pending.has(id)) {
                    this.pending.delete(id);
                    reject(new Error(`CDP 超时: ${method}`));
                }
            }, timeoutMs);
        });
    }
    on(fn) { this.listeners.push(fn); }
    async eval(expression, awaitPromise = false) {
        const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise });
        if (r.exceptionDetails) {
            throw new Error('eval 报错: ' + JSON.stringify(r.exceptionDetails.text || r.exceptionDetails));
        }
        return r.result?.value;
    }
    async evalJSON(expression) {
        return JSON.parse(await this.eval(`JSON.stringify(${expression})`));
    }
    close() { try { this.ws.close(); } catch {} }
}

/**
 * 起一个无头 Edge 并连上页面
 * @returns {Promise<{cdp:CDP, child:import('node:child_process').ChildProcess, kill:()=>void}>}
 */
export async function launch(url, { port = 9333, size = '1440,900', waitMs = 25000 } = {}) {
    const profile = (process.env.TEMP || '/tmp') + '/edgeprof_' + Date.now();
    const child = spawn(EDGE, [
        '--headless=new',
        '--disable-gpu',
        '--enable-unsafe-swiftshader',
        '--no-sandbox',
        '--no-first-run',
        '--disable-extensions',
        '--hide-scrollbars',
        `--remote-debugging-port=${port}`,
        `--user-data-dir=${profile}`,
        `--window-size=${size}`,
        url,
    ], { stdio: 'ignore' });

    const t0 = Date.now();
    let wsUrl = null;
    while (Date.now() - t0 < waitMs) {
        try {
            const list = await fetch(`http://127.0.0.1:${port}/json/list`).then(r => r.json());
            const page = list.find(t => t.type === 'page' && t.webSocketDebuggerUrl && !t.url.startsWith('devtools'));
            if (page) { wsUrl = page.webSocketDebuggerUrl; break; }
        } catch {}
        await sleep(300);
    }
    if (!wsUrl) { try { child.kill(); } catch {}; throw new Error('CDP 目标没出现'); }

    const ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => {
        ws.addEventListener('open', res);
        ws.addEventListener('error', () => rej(new Error('WebSocket 连接失败')));
    });
    const cdp = new CDP(ws);
    return { cdp, child, kill: () => { try { cdp.close(); } catch {} ; try { child.kill(); } catch {} } };
}

/** 等页面 __DIAG.status 变成 ready/error */
export async function waitReady(cdp, timeoutMs = 90000) {
    const t0 = Date.now();
    let diag = null;
    while (Date.now() - t0 < timeoutMs) {
        const raw = await cdp.eval('JSON.stringify(window.__DIAG || {})').catch(() => null);
        diag = raw ? JSON.parse(raw) : null;
        const s = diag?.status;
        if (s === 'ready' || s === 'error' || s === 'no-module') break;
        await sleep(400);
    }
    return diag;
}
