/**
 * probe-sniff.mjs —— 在沙箱 iframe 上下文里体检：资源是否加载、有没有报错、脚本有没有跑。
 * 用法： node mine/tools/probe-sniff.mjs
 */
import { launch, sleep } from './cdp.mjs';

const PAGE = 'http://127.0.0.1:8134/mine/.verify/embed.html';

(async () => {
    const { cdp, kill } = await launch(PAGE);
    const out = { logs: [], exceptions: [], contexts: [] };
    try {
        const ctx = [];
        cdp.on((msg) => {
            if (msg.method === 'Runtime.executionContextCreated') {
                ctx.push({ id: msg.params.context.id, origin: msg.params.context.origin, name: msg.params.context.name });
            }
            if (msg.method === 'Runtime.consoleAPICalled') {
                out.logs.push({
                    ctx: msg.params.executionContextId,
                    type: msg.params.type,
                    text: (msg.params.args || []).map(a => a.value ?? a.description ?? a.type).join(' ').slice(0, 300),
                });
            }
            if (msg.method === 'Runtime.exceptionThrown') {
                const d = msg.params.exceptionDetails;
                out.exceptions.push({
                    ctx: d.executionContextId,
                    text: String(d.text || '') + ' ' + String(d.exception?.description || '').slice(0, 400),
                });
            }
            if (msg.method === 'Log.entryAdded') {
                out.logs.push({ type: 'log.' + msg.params.entry.level, text: String(msg.params.entry.text || '').slice(0, 300) });
            }
        });
        await cdp.send('Runtime.enable');
        await cdp.send('Log.enable');
        await cdp.send('Page.enable');
        await sleep(4000);
        out.contexts = ctx;

        for (const c of ctx) {
            const ev = async (expr) => {
                try {
                    const r = await cdp.send('Runtime.evaluate', { expression: expr, contextId: c.id, returnByValue: true });
                    return r.exceptionDetails ? { __err: r.exceptionDetails.text } : r.result?.value;
                } catch (e) { return { __err: String(e.message) }; }
            };
            const probe = {
                ctx: c,
                href: await ev('location.href'),
                readyState: await ev('document.readyState'),
                title: await ev('document.title'),
                hasDiag: await ev('typeof window.__DIAG'),
                diag: await ev('window.__DIAG ? JSON.stringify(window.__DIAG) : null'),
                bodyLen: await ev('document.body ? document.body.innerHTML.length : -1'),
                resources: await ev(`JSON.stringify(performance.getEntriesByType('resource').map(e => ({ n: e.name.split('/').slice(-2).join('/'), size: e.transferSize, dur: Math.round(e.duration) })))`),
                importmap: await ev(`document.querySelector('script[type="importmap"]') ? document.querySelector('script[type="importmap"]').textContent.replace(/\\s+/g,'') : null`),
            };
            out['ctx' + c.id] = probe;
        }
    } catch (e) {
        out.error = String(e.message || e);
    } finally {
        kill();
        console.log(JSON.stringify(out, null, 2));
        process.exit(0);
    }
})();
