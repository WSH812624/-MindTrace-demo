/**
 * agent-demo.mjs —— 模拟一个智能体跑任务，实时点亮神经系统
 *
 * 它演示的是「未来真智能体要做的事」：在每一步打一个点。
 * 跑起来之后看浏览器（或 DSH 预览面板）里的节点依次亮、连线发光、脉冲点流动。
 *
 * 用法： node mine/tools/agent-demo.mjs [端口]
 */
const PORT = Number(process.argv[2] || 8134);
const API = `http://127.0.0.1:${PORT}/api/event`;

const sleep = (ms) => new Promise(r => setTimeout(r, ms));

async function fire(node, intensity, note) {
    try {
        const r = await fetch(API, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ node, intensity, source: 'agent-demo' }),
        }).then(r => r.json());
        console.log(`  ${node.padEnd(11)} ${String(intensity).padEnd(4)} ${note}  ->  ${r.ok ? '已推送' : JSON.stringify(r)}`);
    } catch (e) {
        console.error(`  ${node} 推送失败: ${e.message}`);
        process.exitCode = 1;
    }
}

async function main() {
    console.log(`\n向 ${API} 推送演示事件\n`);

    // 检查服务活着
    try {
        const h = await fetch(`http://127.0.0.1:${PORT}/api/health`).then(r => r.json());
        console.log(`服务在线，当前订阅页面 ${h.clients} 个\n`);
        if (h.clients === 0) console.log('提示：页面还没打开，事件会进入历史缓冲，打开后会补发最新 40 条。\n');
    } catch {
        console.error(`连不上 http://127.0.0.1:${PORT} —— 先跑「启动服务.bat」`);
        process.exit(1);
    }

    // 一轮完整任务
    console.log('【第 1 轮：回答一个需要查资料的问题】');
    await fire('self', 0.9, '会话唤醒');
    await sleep(200);
    await fire('perception', 0.95, '收到用户提问');
    await sleep(300);
    await fire('language', 0.7, '解析意图');
    await sleep(300);
    await fire('memory', 0.9, '检索历史上下文');
    await sleep(400);
    await fire('reason', 1.0, '规划回答路径');
    await sleep(400);
    await fire('tools', 0.95, '调用检索工具');
    await sleep(600);
    await fire('reason', 0.85, '整理工具返回');
    await sleep(350);
    await fire('reflect', 0.7, '自查结论是否靠谱');
    await sleep(300);
    await fire('output', 0.95, '生成最终回答');
    console.log('  ---- 一轮结束 ----\n');

    await sleep(1400);

    // 第二轮：一次纠错
    console.log('【第 2 轮：发现错误并改正】');
    await fire('perception', 0.8, '用户指出答案有误');
    await sleep(250);
    await fire('reflect', 1.0, '冲突监控拉响');
    await sleep(350);
    await fire('memory', 0.85, '回查原始资料');
    await sleep(350);
    await fire('reason', 0.9, '重新推理');
    await sleep(300);
    await fire('output', 0.9, '给出修正答案');
    console.log('  ---- 演示完成 ----\n');

    console.log('浏览器里应该能看到：节点由暗转青→绿→黄，连线发亮，脉冲点沿边流动数秒后自然衰减。');
}

main();
