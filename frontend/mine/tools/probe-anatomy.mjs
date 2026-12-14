/**
 * probe-anatomy.mjs —— 验证「一句话碰到哪些脑区」
 *
 * 检查：
 *   1) 节点沿用原项目的解剖区域（海马体/杏仁核/岛叶…），位置是真实质心
 *   2) 说一句涉及记忆的话 → 海马体亮，并写明命中的原词
 *   3) 每句话都有「听懂」基线，不会出现"什么都没亮"
 *   4) 整页零禁词
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] || 'http://127.0.0.1:8134/mine/?config=./config/brain-anatomy.json';

const HARD_BANNED = [
    'L1', 'L2', 'L3', 'L4', 'L5', 'L6', '第一层', '第二层', '第三层', '第四层', '第五层', '第六层',
    '情绪回避型', '经历塑造型', '需求缺失型', '习惯回路型', '价值偏好型', '分型', '五型',
    'handoff', '交接块', 'UPSTREAM', '溯源师', '镜像师', '愈疗师', '叙事师', '规划师', '总调度',
    '认知扭曲', '中间信念', '核心信念', '自动思维', '个案概念化', '经验性回避', '依恋类型', '防御机制',
];

const CASES = [
    { text: '我一想到以前那次汇报就胸闷，怕别人觉得我不行', expect: ['hippocampus', 'insula', 'amygdala'] },
    { text: '我总是忍不住刷手机，一刷两小时', expect: ['visual', 'putamen', 'accumbens'] },
    { text: '明天要跟老师说明情况，我该怎么开口', expect: ['broca'] },
    { text: '嗯', expect: [] },   // 只有基线
];

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9349, size: '1500,940' });
    const report = { url: URL_APP, ok: false, checks: {}, cases: [] };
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

        report.checks.labels = await ev(`Array.from(document.querySelectorAll('#node-list .n-name')).map(n=>n.textContent.replace(/\\s+/g,'').trim())`);
        report.checks.nodeCount = await ev(`document.querySelectorAll('#node-list li').length`);

        for (const c of CASES) {
            await ev(`window.__neural.ask(${JSON.stringify(c.text)}, 'agent'); 'ok'`);
            // 等流程稳下来
            for (let i = 0; i < 40; i++) {
                const n = Number(await ev(`window.__neural.journey().length`));
                if (n > 0) break;
                await sleep(150);
            }
            await sleep(900);
            const journey = JSON.parse(await ev(`JSON.stringify(window.__neural.journey())`));
            const nodes = journey.map(e => e.node);
            const notes = journey.map(e => e.note);
            report.cases.push({
                text: c.text,
                nodes,
                notes,
                hitExpect: c.expect.every(x => nodes.includes(x)),
                askOut: await ev(`document.getElementById('ask-out')?.innerText || ''`),
            });
        }

        const pageText = await ev(`document.body.innerText`);
        report.checks.bannedHits = HARD_BANNED.filter(w => (pageText || '').includes(w));

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'anatomy-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'anatomy-shot.png');

        const c = report.checks;
        report.ok = c.ready && c.nodeCount === 16 &&
            c.labels.some(l => l.startsWith('海马体')) && c.labels.some(l => l.startsWith('杏仁核')) &&
            report.cases.slice(0, 3).every(x => x.hitExpect) &&
            report.cases[3].nodes.length >= 1 &&               // 只有基线也要亮一条
            report.cases[0].notes.some(n => n.includes('命中')) &&
            (c.bannedHits || []).length === 0 &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'anatomy-report.json'), JSON.stringify(report, null, 2), 'utf8');
        const c = report.checks;
        console.log(JSON.stringify({
            ok: report.ok, error: report.error,
            nodeCount: c.nodeCount, labels: c.labels, bannedHits: c.bannedHits,
            cases: report.cases, exceptions: report.exceptions,
        }, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
