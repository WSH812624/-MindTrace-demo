/**
 * probe-bridge.mjs —— 验证「MindTrace → 桥 → UI」整条链路
 *
 * 检查：
 *   1) 用 mindtrace.json 配置启动，8 个站点名字正确
 *   2) 问一句：桥把 run_turn 的 route/reason/layer/status/risk 翻成事件，UI 历程逐条出现
 *   3) 二级风险那一轮：出现 风险 + 愈疗 两条，且 status=paused（真实状态机行为）
 *   4) 红线：历程里不出现 archetype / 五型 / 图式；不出现命中的风险原话
 *   5) 截图
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] ||
    'http://127.0.0.1:8134/mine/?config=./config/mindtrace.json&bridge=http://127.0.0.1:8170';

/** 绝不能出现在界面上的词 */
const FORBIDDEN = ['回避型', '焦虑型', '安全型', '依恋', '图式', '五型', 'archetype', '不想活', '杀死自己', '价值偏好型'];

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9342, size: '1500,940' });
    const report = { url: URL_APP, ok: false, checks: {} };
    try {
        cdp.on((msg) => {
            if (msg.method === 'Runtime.exceptionThrown') {
                (report.exceptions ||= []).push(String(msg.params.exceptionDetails?.text || '') + ' ' +
                    String(msg.params.exceptionDetails?.exception?.description || '').slice(0, 300));
            }
        });
        await cdp.send('Runtime.enable');
        await cdp.send('Page.enable');

        const ev = async (expr) => {
            const r = await cdp.send('Runtime.evaluate', { expression: expr, returnByValue: true, awaitPromise: true });
            if (r.exceptionDetails) throw new Error('eval: ' + r.exceptionDetails.text);
            return r.result?.value;
        };

        let st = '';
        const t0 = Date.now();
        while (Date.now() - t0 < 90000) {
            st = await ev(`window.__DIAG?.status || ''`).catch(() => '');
            if (st === 'ready' || st === 'error') break;
            await sleep(400);
        }
        report.checks.ready = st === 'ready';
        if (!report.checks.ready) throw new Error('页面没到 ready: ' + st);

        report.checks.nodeLabels = await ev(`Array.from(document.querySelectorAll('#node-list .n-name')).map(n=>n.textContent)`);
        report.checks.brandSub = await ev(`document.getElementById('brand-sub')?.textContent`);

        // 复位线程：桥的状态会跨浏览器会话留存，不复位就测不出可重复的结果
        const tid = await ev(`window.__neural.state.threadId`);
        report.checks.threadId = tid;
        await fetch('http://127.0.0.1:8170/reset', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ threadId: tid }),
        }).catch(() => null);

        /** 等桥把这一轮处理完（live 模式要调模型，可能十几秒以上） */
        const waitAskDone = async (maxMs = 150000) => {
            const t = Date.now();
            await sleep(800); // 等 ask-out 先变成「处理中」
            while (Date.now() - t < maxMs) {
                const txt = await ev(`document.getElementById('ask-out')?.textContent || ''`).catch(() => '');
                if (txt && !txt.includes('处理中')) return txt;
                await sleep(500);
            }
            return '';
        };

        /** 等历程长度稳定下来（桥是同步的，但事件经 SSE 回来要一点时间） */
        const settle = async (maxMs = 12000) => {
            let last = -1, stable = 0;
            const t = Date.now();
            while (Date.now() - t < maxMs) {
                const n = Number(await ev(`window.__neural.journey().length`));
                if (n === last) { if (++stable >= 2) return n; } else { stable = 0; last = n; }
                await sleep(300);
            }
            return last;
        };

        // 第 1 轮：冷启动（应落在 入口）
        await ev(`window.__neural.ask('我是不是有心理问题', 'agent'); 'ok'`);
        await waitAskDone();
        await settle();
        report.checks.journey1 = await ev(`JSON.stringify(window.__neural.journey())`);
        report.checks.bridge1 = JSON.parse(await ev(`JSON.stringify(window.__DIAG.bridge || null)`));

        // 第 2 轮：二级风险（应出现 风险 + 愈疗，且状态 paused）
        await ev(`window.__neural.ask('有时候觉得活着真的没什么意思', 'agent'); 'ok'`);
        await waitAskDone();
        await settle();
        report.checks.journey2 = await ev(`JSON.stringify(window.__neural.journey())`);
        report.checks.bridge2 = JSON.parse(await ev(`JSON.stringify(window.__DIAG.bridge || null)`));
        report.checks.askOut = await ev(`document.getElementById('ask-out')?.textContent || ''`);

        // 红线检查：整个界面的可见文字
        report.checks.pageText = await ev(`document.body.innerText.slice(0, 4000)`);
        report.checks.hits = FORBIDDEN.filter(w => (report.checks.pageText || '').includes(w));

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'bridge-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'bridge-shot.png');

        const j1 = JSON.parse(report.checks.journey1 || '[]');
        const j2 = JSON.parse(report.checks.journey2 || '[]');
        const nodes2 = j2.map(e => e.node);
        report.ok = report.checks.ready &&
            report.checks.nodeLabels.length === 8 &&
            report.checks.nodeLabels.includes('入 口') &&
            j1.length >= 1 &&
            j2.length >= 2 && nodes2.includes('risk') && nodes2.includes('heal') &&
            report.checks.bridge2?.state?.status === 'paused' &&
            report.checks.hits.length === 0 &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'bridge-report.json'), JSON.stringify(report, null, 2), 'utf8');
        console.log(JSON.stringify({
            ok: report.ok, error: report.error, checks: {
                ready: report.checks.ready,
                nodeLabels: report.checks.nodeLabels,
                brandSub: report.checks.brandSub,
                journey1: report.checks.journey1,
                journey2: report.checks.journey2,
                bridge2State: report.checks.bridge2?.state,
                askOut: report.checks.askOut,
                forbiddenHits: report.checks.hits,
                exceptions: report.exceptions,
            },
        }, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
