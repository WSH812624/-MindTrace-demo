/**
 * probe-v3.mjs —— 验证 v3 加的四样东西
 *   1) 问一句话 -> 历程逐条出现
 *   2) 重播这次 -> 皮层重新亮起来
 *   3) 节点标记 -> 落盘 marks.jsonl，界面显示
 *   4) 与上次对比 -> 第二次问句后出现差异 chip
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] || 'http://127.0.0.1:8134/mine/';

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9341, size: '1500,940' });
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
        if (!report.checks.ready) throw new Error('页面没到 ready');

        // 保留旧功能？确认第一版的面板还在
        report.checks.legacyPanels = {
            nodeList: await ev(`document.querySelectorAll('#node-list li').length`),
            presets: await ev(`document.querySelectorAll('.preset-btn').length`),
            sliders: await ev(`document.querySelectorAll('.ctrl-row input[type=range]').length`),
            toggles: await ev(`document.querySelectorAll('.tgl').length`),
            log: await ev(`!!document.getElementById('log-list')`),
        };

        // 1) 问一句话（演示模式）
        await ev(`window.__neural.ask('我为什么一开口就想先道歉？', 'demo'); 'ok'`);
        await sleep(2600);
        report.checks.journey1 = await ev(`window.__neural.journey().length`);
        report.checks.rows1 = await ev(`document.querySelectorAll('#j-list .j-row, #journey .j-row').length`);
        report.checks.questionShown = await ev(`window.__neural.state.question`);
        report.checks.topAfterAsk = JSON.parse(await ev(`JSON.stringify(window.__neural.state.engine.top(3))`));

        // 2) 重播
        await ev(`window.__neural.state.engine.reset(); 'ok'`);
        await sleep(200);
        const beforeReplay = Number(await ev(`window.__neural.snapshot().total`));
        await ev(`document.getElementById('j-replay').click(); 'ok'`);
        await sleep(1200);
        const afterReplay = Number(await ev(`window.__neural.snapshot().total`));
        report.checks.replay = { before: beforeReplay, after: afterReplay, worked: afterReplay > beforeReplay + 0.05 };

        // 3) 标记
        const marks = await ev(`(async () => { await window.__neural.mark('reason', '我当时其实在想：说了也没人听'); return JSON.stringify(window.__neural.marks()); })()`);
        report.checks.marksInUI = JSON.parse(marks);
        report.checks.markedClass = await ev(`!!document.querySelector('#node-list li.marked')`);
        const saved = await fetch('http://127.0.0.1:8134/api/mine/marks').then(r => r.json());
        report.checks.marksOnDisk = saved.marks?.length || 0;
        report.checks.markText = saved.marks?.[saved.marks.length - 1]?.text || '';

        // 4) 再问一次 -> 应出现与上次的差异
        await ev(`window.__neural.ask('第二个问题：为什么我总在最后才说真话？', 'demo'); 'ok'`);
        await sleep(2600);
        report.checks.diffChips = await ev(`document.querySelectorAll('#diff .d-chip').length`);
        report.checks.diffHtml = await ev(`document.getElementById('diff').textContent.slice(0, 120)`);
        report.checks.runs = await fetch('http://127.0.0.1:8134/api/mine/runs').then(r => r.json()).then(j => ({
            current: j.current?.count, previous: j.previous?.count,
        })).catch(() => null);

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'v3-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'v3-shot.png');

        const c = report.checks;
        report.ok = c.ready &&
            c.legacyPanels.nodeList >= 8 && c.legacyPanels.presets >= 3 && c.legacyPanels.sliders >= 4 &&
            c.journey1 >= 5 && c.rows1 >= 5 &&
            c.replay.worked &&
            Object.keys(c.marksInUI || {}).length >= 1 && c.markedClass && c.marksOnDisk >= 1 &&
            c.diffChips >= 1 &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'v3-report.json'), JSON.stringify(report, null, 2), 'utf8');
        console.log(JSON.stringify(report, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
