/**
 * probe-embed.mjs —— 验证「应用能在 DSH 预览面板的 URL 标签里跑」
 *
 * 面板 URL 标签用 sandbox="allow-scripts allow-forms allow-popups" 加载 iframe
 * （脚本可用、opaque origin、storage 被禁）。这种跨源沙箱 iframe 在 Chromium 里
 * 是独立进程的 OOPIF target，必须 setAutoAttach + sessionId 才能操作。
 *
 * 验证链路：ready -> 外部 POST /api/event -> 沙箱内 SSE 收到 -> 节点点亮 -> 截图。
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { launch, sleep } from './cdp.mjs';

const OUT = 'D:/NeuroSphere/mine/.verify';
const PAGE = process.argv[2] || 'http://127.0.0.1:8134/mine/.verify/embed.html';
const API = 'http://127.0.0.1:8134/api/event';

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(PAGE);
    const report = { page: PAGE, ok: false, steps: [] };
    const step = (name, data) => { report.steps.push({ name, ...data }); };

    try {
        const attached = [];
        cdp.on((msg) => {
            if (msg.method === 'Target.attachedToTarget') attached.push(msg.params);
            if (msg.method === 'Runtime.exceptionThrown') {
                (report.exceptions ||= []).push(String(msg.params.exceptionDetails?.text || ''));
            }
        });

        await cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
        await cdp.send('Runtime.enable');
        await sleep(2500);

        const frame = attached.find(a => a.targetInfo.type === 'iframe' && a.targetInfo.url.includes('/mine/'));
        if (!frame) throw new Error('没找到应用 iframe 的 OOPIF target');
        const sid = frame.sessionId;
        report.iframe = { url: frame.targetInfo.url, targetId: frame.targetInfo.targetId };
        step('iframe 已挂上', { sessionId: sid });

        await cdp.send('Runtime.enable', {}, 15000, sid).catch(() => {});
        const evalIn = async (expr) => {
            const r = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, 30000, sid);
            if (r.exceptionDetails) throw new Error('eval: ' + r.exceptionDetails.text);
            return r.result?.value;
        };

        // 1) 等 ready
        const t0 = Date.now();
        let diag = null;
        while (Date.now() - t0 < 90000) {
            diag = JSON.parse(await evalIn('JSON.stringify(window.__DIAG || {})'));
            if (['ready', 'error', 'no-module'].includes(diag.status)) break;
            await sleep(500);
        }
        report.diag = diag;
        report.readyMs = Date.now() - t0;
        step('应用启动', { status: diag.status, nodes: diag.nodes, edges: diag.edges, shellVerts: diag.shellVerts });

        if (diag.status !== 'ready') throw new Error('应用没 ready: ' + diag.status);

        // 2) 外部 POST（模拟智能体）
        const post = await fetch(API, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node: 'reflect', intensity: 1.0, source: 'probe-embed' }),
        }).then(r => r.json()).catch(e => ({ error: String(e) }));
        report.postEvent = post;
        step('外部事件已推送', post);

        await sleep(1300);

        // 3) 沙箱内是否收到
        report.bridgeText = await evalIn(`document.getElementById('bridge-state')?.textContent || ''`);
        report.snapshot = JSON.parse(await evalIn('JSON.stringify(window.__neural.snapshot())'));
        report.reflectActive = (report.snapshot.active || []).some(a => a.id === 'reflect' && a.v > 0.1);
        step('沙箱内收到事件', {
            bridge: report.bridgeText,
            reflectActive: report.reflectActive,
            active: report.snapshot.active?.map(a => a.id),
        });

        // 4) 截图（整页，含 iframe）
        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'embed-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'embed-shot.png');

        report.ok = report.reflectActive && (report.bridgeText || '').includes('已连接') &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'embed-report.json'), JSON.stringify(report, null, 2), 'utf8');
        console.log(JSON.stringify(report, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
