/**
 * probe-usermind.mjs —— 验证「用户视角」：一句话在脑子里走了一遍
 *
 * 检查：
 *   1) 用 user-mind.json 启动，节点是体验名（听 见 / 你做了什么 / 那一秒 / 身上的感觉 /
 *      心里冒出那句 / 一直守着的规矩 / 根），**不出现层号**
 *   2) 演示轨迹 DEMO-1 可回放：7 步依次亮，走完停在「一直守着的规矩」
 *   3) 用户可见文字零禁词（含 L1-L6 / 第一层 / 分型 等）
 *   4) 开发者视图才能看到层号
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] ||
    'http://127.0.0.1:8134/mine/?config=./config/user-mind.json&bridge=http://127.0.0.1:8170';

const HARD_BANNED = [
    'L1', 'L2', 'L3', 'L4', 'L5', 'L6', '第一层', '第二层', '第三层', '第四层', '第五层', '第六层',
    '情绪回避型', '经历塑造型', '需求缺失型', '习惯回路型', '价值偏好型', '分型', '五型',
    'handoff', '交接块', 'UPSTREAM', '溯源师', '镜像师', '愈疗师', '叙事师', '规划师', '总调度',
    '认知扭曲', '中间信念', '核心信念', '自动思维', '个案概念化', '经验性回避', '依恋类型', '防御机制',
];

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9348, size: '1500,940' });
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

        report.checks.brandSub = await ev(`document.getElementById('brand-sub')?.textContent || ''`);
        report.checks.labels = await ev(`Array.from(document.querySelectorAll('#node-list .n-name')).map(n=>n.textContent)`);

        // 回放演示轨迹
        await ev(`window.__neural.playTrace('DEMO-1'); 'ok'`);
        await sleep(5200);   // 7 步 × 620ms
        report.checks.journey = await ev(`JSON.stringify(window.__neural.journey())`);
        report.checks.steps = Number(await ev(`window.__neural.journey().length`));
        report.checks.info = await ev(`document.getElementById('trace-info')?.innerText || ''`);

        // 用户可见口径禁词
        const pageText = await ev(`document.body.innerText`);
        report.checks.bannedHits = HARD_BANNED.filter(w => (pageText || '').includes(w));

        // 开发者视图才应出现层号
        await ev(`window.__neural.setDevMode(true); 'ok'`);
        await sleep(500);
        const devText = await ev(`document.body.innerText`);
        report.checks.devShowsLayer = ['L1', 'L5'].some(w => (devText || '').includes(w));
        await ev(`window.__neural.setDevMode(false); 'ok'`);

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'usermind-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'usermind-shot.png');

        const c = report.checks;
        const j = JSON.parse(c.journey || '[]');
        const order = j.map(e => e.node);
        report.ok = c.ready &&
            c.labels.length === 8 && c.labels.includes('听 见') && c.labels.includes('一直守着的规矩') &&
            c.steps === 7 &&
            order[0] === 'hear' && order.includes('thought') && order.includes('rule') &&
            (c.bannedHits || []).length === 0 &&
            (report.exceptions || []).length === 0;
        report.order = order;
        report.devShowsLayer = c.devShowsLayer;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'usermind-report.json'), JSON.stringify(report, null, 2), 'utf8');
        const c = report.checks;
        console.log(JSON.stringify({
            ok: report.ok, error: report.error,
            brandSub: c.brandSub, labels: c.labels,
            steps: c.steps, order: report.order, info: c.info,
            bannedHits: c.bannedHits, devShowsLayer: report.devShowsLayer,
            exceptions: report.exceptions,
        }, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
