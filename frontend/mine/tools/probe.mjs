/**
 * probe.mjs —— 无头验证探针（CDP，不依赖第三方库，用 Node 内置 WebSocket）
 *
 * 用途：我看不见画面，所以让浏览器自己汇报——控制台报错、页面状态、
 * 交互后的活动快照，外加一张截图交给 python 做像素统计。
 *
 * 用法： node mine/tools/probe.mjs [url] [outdir]
 */
import { spawn } from 'node:child_process';
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';

const URL_TARGET = process.argv[2] || 'http://127.0.0.1:8134/mine/?selftest=1';
const OUT = process.argv[3] || 'D:/NeuroSphere/mine/.verify';
const EDGE = 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe';
const DEBUG_PORT = 9333;

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function waitForTarget(timeoutMs = 20000) {
    const t0 = Date.now();
    while (Date.now() - t0 < timeoutMs) {
        try {
            const list = await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/list`).then(r => r.json());
            const page = list.find(t => t.type === 'page' && t.webSocketDebuggerUrl);
            if (page) return page;
        } catch { /* 还没起来 */ }
        await sleep(300);
    }
    throw new Error('CDP 目标没出现');
}

class CDP {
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
    send(method, params = {}) {
        const id = ++this.id;
        this.ws.send(JSON.stringify({ id, method, params }));
        return new Promise((resolve, reject) => {
            this.pending.set(id, { resolve, reject });
            setTimeout(() => {
                if (this.pending.has(id)) {
                    this.pending.delete(id);
                    reject(new Error(`CDP 超时: ${method}`));
                }
            }, 60000);
        });
    }
    on(fn) { this.listeners.push(fn); }
    async eval(expression, awaitPromise = false) {
        const r = await this.send('Runtime.evaluate', {
            expression, returnByValue: true, awaitPromise,
        });
        if (r.exceptionDetails) throw new Error('eval 报错: ' + JSON.stringify(r.exceptionDetails.text || r.exceptionDetails));
        return r.result?.value;
    }
}

(async () => {
    await mkdir(OUT, { recursive: true });
    const profile = path.join(process.env.TEMP || '/tmp', 'edgeprof_probe_' + Date.now());

    const child = spawn(EDGE, [
        '--headless=new',
        '--disable-gpu',
        '--enable-unsafe-swiftshader',
        '--no-sandbox',
        '--no-first-run',
        '--disable-extensions',
        `--remote-debugging-port=${DEBUG_PORT}`,
        `--user-data-dir=${profile}`,
        '--window-size=1440,900',
        URL_TARGET,
    ], { stdio: 'ignore', detached: false });

    const report = { url: URL_TARGET, console: [], exceptions: [], ok: false };

    try {
        const target = await waitForTarget();
        const ws = new WebSocket(target.webSocketDebuggerUrl);
        await new Promise((res, rej) => {
            ws.addEventListener('open', res);
            ws.addEventListener('error', () => rej(new Error('WebSocket 连接失败')));
        });
        const cdp = new CDP(ws);

        cdp.on((msg) => {
            if (msg.method === 'Runtime.consoleAPICalled') {
                const text = (msg.params.args || [])
                    .map(a => a.value ?? a.description ?? a.type).join(' ');
                report.console.push({ type: msg.params.type, text: String(text).slice(0, 400) });
            }
            if (msg.method === 'Runtime.exceptionThrown') {
                report.exceptions.push(String(msg.params.exceptionDetails?.text || '') + ' ' +
                    String(msg.params.exceptionDetails?.exception?.description || '').slice(0, 400));
            }
        });

        await cdp.send('Runtime.enable');
        await cdp.send('Page.enable');

        // 等页面 ready（最多 90s：21MB 脑壳在软件渲染下解析较慢）
        const t0 = Date.now();
        let diag = null;
        while (Date.now() - t0 < 90000) {
            diag = await cdp.eval('JSON.stringify(window.__DIAG || {})').catch(() => null);
            const d = diag ? JSON.parse(diag) : {};
            if (d.status === 'ready' || d.status === 'error' || d.status === 'no-module') break;
            await sleep(500);
        }
        report.diag = diag ? JSON.parse(diag) : null;
        report.readyMs = Date.now() - t0;

        if (report.diag?.status === 'ready') {
            // 交互 1：跑一条回路
            await cdp.eval(`window.__neural.runPreset('工具调用'); 'ok'`);
            await sleep(1500);
            report.snapshotAfterPreset = JSON.parse(await cdp.eval('JSON.stringify(window.__neural.snapshot())'));

            // 交互 2：模拟智能体推送事件（走真实 HTTP 链路）
            const post = await fetch('http://127.0.0.1:8134/api/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ node: 'memory', intensity: 0.95, source: 'probe' }),
            }).then(r => r.json()).catch(e => ({ error: String(e) }));
            report.postEvent = post;
            await sleep(900);
            report.snapshotAfterExternal = JSON.parse(await cdp.eval('JSON.stringify(window.__neural.snapshot())'));
            report.bridgeState = await cdp.eval(`document.getElementById('bridge-state')?.textContent || ''`);

            // 截图
            const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
            await writeFile(path.join(OUT, 'shot.png'), Buffer.from(shot.data, 'base64'));
            report.screenshot = path.join(OUT, 'shot.png');

            report.selftest = await cdp.eval(`document.getElementById('selftest')?.textContent || ''`);
            report.ok = (report.snapshotAfterPreset?.total || 0) > 0.1 &&
                (report.exceptions || []).length === 0;
        } else {
            report.ok = false;
        }

        await cdp.send('Page.captureScreenshot', { format: 'png' })
            .then(async (shot) => {
                if (!report.screenshot) {
                    await writeFile(path.join(OUT, 'shot.png'), Buffer.from(shot.data, 'base64'));
                    report.screenshot = path.join(OUT, 'shot.png');
                }
            }).catch(() => {});

        ws.close();
    } catch (err) {
        report.fatal = String(err && err.stack || err);
    } finally {
        try { child.kill(); } catch {}
        await writeFile(path.join(OUT, 'report.json'), JSON.stringify(report, null, 2), 'utf8');
        console.log(JSON.stringify(report, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
