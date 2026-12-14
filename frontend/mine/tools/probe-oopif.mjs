/**
 * probe-oopif.mjs —— 挂到沙箱 iframe（OOPIF 独立 target）上取证：
 * 控制台报错、异常、资源加载、__DIAG 状态。
 *
 * 沙箱 iframe 在 Chromium 里是独立进程的 target，父 target 里拿不到它的
 * JS 上下文，必须 Target.setAutoAttach({flatten:true}) 之后带 sessionId 操作。
 */
import { launch, sleep } from './cdp.mjs';

const PAGE = process.argv[2] || 'http://127.0.0.1:8134/mine/.verify/embed.html';

(async () => {
    const { cdp, kill } = await launch(PAGE);
    const out = { page: PAGE, sessions: [], logs: [], exceptions: [] };
    try {
        const attached = [];
        cdp.on((msg) => {
            if (msg.method === 'Target.attachedToTarget') {
                attached.push({ sessionId: msg.params.sessionId, info: msg.params.targetInfo });
            }
            if (msg.method === 'Runtime.consoleAPICalled') {
                out.logs.push({
                    session: msg.sessionId || 'main',
                    type: msg.params.type,
                    text: (msg.params.args || []).map(a => a.value ?? a.description ?? a.type).join(' ').slice(0, 400),
                });
            }
            if (msg.method === 'Runtime.exceptionThrown') {
                const d = msg.params.exceptionDetails;
                out.exceptions.push({
                    session: msg.sessionId || 'main',
                    text: (String(d.text || '') + ' ' + String(d.exception?.description || '')).slice(0, 500),
                });
            }
            if (msg.method === 'Log.entryAdded') {
                out.logs.push({ session: 'log', type: 'log.' + msg.params.entry.level, text: String(msg.params.entry.text || '').slice(0, 300) });
            }
        });

        await cdp.send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: false, flatten: true });
        await cdp.send('Runtime.enable');
        await cdp.send('Log.enable');
        await sleep(3000);

        // 给每个 attached 的 iframe target 开 Runtime / Log
        const iframes = attached.filter(a => a.info.type === 'iframe' || a.info.type === 'page');
        for (const s of iframes) {
            out.sessions.push({ sessionId: s.sessionId, type: s.info.type, url: s.info.url, targetId: s.info.targetId });
            await cdp.send('Runtime.enable', {}, 15000, s.sessionId).catch(() => {});
            await cdp.send('Log.enable', {}, 15000, s.sessionId).catch(() => {});
        }
        await sleep(3500);

        const evalIn = async (sessionId, expr) => {
            try {
                const r = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true }, 30000, sessionId);
                if (r.exceptionDetails) return { __err: String(r.exceptionDetails.text) };
                return r.result?.value;
            } catch (e) { return { __err: String(e.message) }; }
        };

        for (const s of out.sessions) {
            const key = s.type + '_' + (s.url || '').replace(/[^a-z0-9]/gi, '_').slice(0, 30);
            out[key] = {
                href: await evalIn(s.sessionId, 'location.href'),
                readyState: await evalIn(s.sessionId, 'document.readyState'),
                diag: await evalIn(s.sessionId, 'window.__DIAG ? JSON.stringify(window.__DIAG) : null'),
                hasNeural: await evalIn(s.sessionId, 'typeof window.__neural'),
                resources: await evalIn(s.sessionId,
                    `JSON.stringify((performance.getEntriesByType('resource')||[]).map(e => ({ n: e.name.replace('http://127.0.0.1:8134',''), size: e.transferSize, dur: Math.round(e.duration), initiator: e.initiatorType })))`),
                canvases: await evalIn(s.sessionId, 'document.querySelectorAll("canvas").length'),
            };
        }
    } catch (e) {
        out.error = String(e.message || e);
    } finally {
        kill();
        console.log(JSON.stringify(out, null, 2));
        process.exit(0);
    }
})();
