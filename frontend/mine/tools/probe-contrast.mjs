/**
 * probe-contrast.mjs —— 验证「纵向对照」
 *
 * 前置：python mtbridge/tools/seed_contrast.py（造 6 条示例采样，其中 1 条未确认）
 *
 * 检查：
 *   1) 面板按 trigger 分组渲染，项目汇报 3 次、拒绝同事 2 次
 *   2) 未确认的「开会点名」出现在"不参与对照"的说明里，且没有独立分组
 *   3) 问一句带时间对照线索的话 → 命中的分组高亮「这次对上了」
 *   4) 三条纪律：只用 confirmed / 不显示"变化原因" / 界面不出现禁词
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { launch, sleep } from './cdp.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(__dirname, '..', '.verify');
const URL_APP = process.argv[2] ||
    'http://127.0.0.1:8134/mine/?config=./config/mindtrace.json&bridge=http://127.0.0.1:8170&thread=demo-contrast';

const HARD_BANNED = [
    'L1', 'L2', 'L3', 'L4', 'L5', 'L6', '第一层', '第二层', '第三层', '第四层', '第五层', '第六层',
    '情绪回避型', '经历塑造型', '需求缺失型', '习惯回路型', '价值偏好型', '分型', '五型',
    'handoff', '交接块', 'UPSTREAM', '溯源师', '镜像师', '愈疗师', '叙事师', '规划师', '总调度',
    '认知扭曲', '中间信念', '核心信念', '自动思维', '个案概念化', '经验性回避', '依恋类型', '防御机制',
];

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_APP, { port: 9345, size: '1500,940' });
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
        await sleep(800);

        // 1) 面板渲染
        report.checks.groups = Number(await ev(`document.querySelectorAll('#contrast-list .ct-group').length`));
        report.checks.triggers = await ev(`Array.from(document.querySelectorAll('#contrast-list .ct-trigger')).map(n=>n.textContent.replace(/\\s+/g,' ').trim())`);
        report.checks.rows = Number(await ev(`document.querySelectorAll('#contrast-list .ct-row').length`));
        report.checks.unconfirmedHint = await ev(`Array.from(document.querySelectorAll('#contrast-list .j-hint')).map(n=>n.textContent).join(' | ')`);
        report.checks.layer4showns = Number(await ev(`document.querySelectorAll('#contrast-list .ct-layer4').length`));

        // 2) 问一句带对照线索的
        await ev(`window.__neural.ask('项目汇报这事，上个月和以前很不一样', 'agent'); 'ok'`);
        // 桥是异步回推的：等到 contrastHits 真正落定，别用固定 sleep 赌
        for (let i = 0; i < 40; i++) {
            const n = Number(await ev(`(window.__neural.state.contrastHits || []).length`));
            if (n > 0) break;
            await sleep(300);
        }
        report.checks.diagBridge = await ev(`JSON.stringify(window.__DIAG.bridge || null)`);
        report.checks.askOut = await ev(`document.getElementById('ask-out')?.innerText || ''`);
        report.checks.hits = await ev(`JSON.stringify(window.__neural.contrast().hits)`);
        report.checks.mode = await ev(`window.__neural.state.contrastMode || 'none'`);
        report.checks.hitGroups = Number(await ev(`document.querySelectorAll('#contrast-list .ct-group.hit').length`));
        report.checks.hitBadge = await ev(`document.querySelector('#contrast-list .ct-on')?.textContent || ''`);
        report.checks.badge = await ev(`document.getElementById('contrast-badge')?.textContent || ''`);

        // 3) 禁词 + 不得出现"变化原因"
        const pageText = await ev(`document.body.innerText`);
        report.checks.bannedHits = HARD_BANNED.filter(w => (pageText || '').includes(w));
        report.checks.reasonWords = ['因为你现在', '原因是', '说明你', '你之所以'].filter(w => (pageText || '').includes(w));

        const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
        await writeFile(path.join(OUT, 'contrast-shot.png'), Buffer.from(shot.data, 'base64'));
        report.screenshot = path.join(OUT, 'contrast-shot.png');

        const c = report.checks;
        report.ok = c.ready &&
            c.groups === 2 && c.rows === 5 &&
            (c.unconfirmedHint || '').includes('未确认') &&
            c.layer4showns >= 4 &&
            Number(JSON.parse(c.hits || '0')) === 3 &&
            c.mode === 'strong' && c.hitGroups === 1 && c.hitBadge.includes('对上了') &&
            (c.bannedHits || []).length === 0 && (c.reasonWords || []).length === 0 &&
            (report.exceptions || []).length === 0;
    } catch (e) {
        report.error = String(e.message || e);
    } finally {
        kill();
        await writeFile(path.join(OUT, 'contrast-report.json'), JSON.stringify(report, null, 2), 'utf8');
        const c = report.checks;
        console.log(JSON.stringify({
            ok: report.ok, error: report.error,
            groups: c.groups, triggers: c.triggers, rows: c.rows, layer4showns: c.layer4showns,
            unconfirmedHint: c.unconfirmedHint, hits: c.hits, mode: c.mode,
            hitGroups: c.hitGroups, hitBadge: c.hitBadge, badge: c.badge,
            bannedHits: c.bannedHits, reasonWords: c.reasonWords, exceptions: report.exceptions,
        }, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
