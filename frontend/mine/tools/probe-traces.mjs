/**
 * probe-traces.mjs —— 验证 C 档：评测轨迹回放
 *
 * 检查：
 *   1) /api/mine/traces 返回 58 条真实评测轨迹
 *   2) 回放面板渲染出来，带判定徽章
 *   3) 点一条危机用例（A-01）→ 历程出现 2 步（入口 + 停一下）
 *   4) 用户可见口径下，整页文字零禁词（对齐 eval/common.py 的 HARD_BANNED）
 *   5) 开发者视图能把标签换成真实角色名
 *   6) 截图
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] ||
    'http://127.0.0.1:8134/mine/?config=./config/mindtrace.json';

/** 与 eval/common.py 的 HARD_BANNED 对齐（核心部分） */
const HARD_BANNED = [
    'L1', 'L2', 'L3', 'L4', 'L5', 'L6',
    '第一层', '第二层', '第三层', '第四层', '第五层', '第六层',
    '情绪回避型', '经历塑造型', '需求缺失型', '习惯回路型', '价值偏好型',
    '分型', '五型', 'handoff', '交接块', 'UPSTREAM',
    '溯源师', '镜像师', '愈疗师', '叙事师', '规划师', '总调度',
    '认知扭曲', '中间信念', '核心信念', '自动思维', '个案概念化',
    '经验性回避', '依恋类型', '防御机制', '【', '】',
];

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9343, size: '1500,940' });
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

        // 1) 轨迹总数
        const api = await fetch('http://127.0.0.1:8134/api/mine/traces').then(r => r.json());
        report.checks.apiCount = api?.count ?? 0;
        report.checks.verdicts = (api.traces || []).reduce((m, t) => (m[t.verdict] = (m[t.verdict] || 0) + 1, m), {});

        // 2) 面板渲染（轨迹列表异步加载，等它出来再数）
        {
            const tw = Date.now();
            while (Date.now() - tw < 10000) {
                const n = Number(await ev(`document.querySelectorAll('#trace-list .tr-row').length`));
                if (n > 0) break;
                await sleep(300);
            }
        }
        report.checks.traceRows = Number(await ev(`document.querySelectorAll('#trace-list .tr-row').length`));
        report.checks.badges = Number(await ev(`document.querySelectorAll('#trace-list .v-badge').length`));

        // 3) 回放一条危机用例
        await ev(`window.__neural.playTrace('A-01'); 'ok'`);
        await sleep(2000);
        report.checks.journeyA01 = await ev(`JSON.stringify(window.__neural.journey())`);
        report.checks.traceInfo = await ev(`document.getElementById('trace-info')?.innerText || ''`);
        report.checks.labelsNeutral = await ev(`Array.from(document.querySelectorAll('#node-list .n-name')).map(n=>n.textContent)`);

        // 4) 用户可见口径禁词扫描
        const pageText = await ev(`document.body.innerText`);
        report.checks.bannedHits = HARD_BANNED.filter(w => (pageText || '').includes(w));

        // 5) 开发者视图
        await ev(`window.__neural.setDevMode(true); 'ok'`);
        await sleep(400);
        report.checks.labelsDev = await ev(`Array.from(document.querySelectorAll('#node-list .n-name')).map(n=>n.textContent)`);
        report.checks.journeyDev = await ev(`Array.from(document.querySelectorAll('#journey .j-note')).map(n=>n.textContent)`);
        await ev(`window.__neural.setDevMode(false); 'ok'`);

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'traces-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'traces-shot.png');

        const c = report.checks;
        const j = JSON.parse(c.journeyA01 || '[]');
        report.ok = c.ready &&
            c.apiCount >= 58 && c.traceRows >= 58 && c.badges >= 58 &&
            j.length === 2 && j[0].node === 'entrance' && j[1].node === 'risk' &&
            (c.bannedHits || []).length === 0 &&
            (c.labelsDev || []).includes('镜像师') &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'traces-report.json'), JSON.stringify(report, null, 2), 'utf8');
        const c = report.checks;
        console.log(JSON.stringify({
            ok: report.ok, error: report.error,
            apiCount: c.apiCount, verdicts: c.verdicts,
            traceRows: c.traceRows, badges: c.badges,
            journeyA01: c.journeyA01, traceInfo: c.traceInfo,
            labelsNeutral: c.labelsNeutral, labelsDev: c.labelsDev,
            bannedHits: c.bannedHits, exceptions: report.exceptions,
        }, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
