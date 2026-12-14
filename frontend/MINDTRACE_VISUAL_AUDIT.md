# MindTrace 可视化工程审计

审计日期：2026-11-27。阶段一为静态审查；后续运行结果另见 MINDTRACE_VISUAL_TEST_REPORT.md。没有把代码存在视为运行通过。

## 源码与版本

实际开发目录：`第二次开发/来路MindTrace-开发版/来路心智可视化-交付包`。初检没有 Git 仓库。修改前完整复制至同级上两层的 `MindTrace-回滚基线-20261127`。

逐文件 SHA256 对比可视化 ZIP：113 个文件一致；`mine/marks.jsonl`、`mtbridge/agent/src/model_client.py` 不同；ZIP 中 13 个会话文件在工作区缺失，不恢复个人数据。工作区另有 `mind.html/css/js`、`preview-server.mjs`、`path-inference.mjs`、`mtbridge/preview_bridge.py` 与 2026-11-26 实施计划，属于新增的 8135/8171 预览分支，不得覆盖。核心 ZIP 为迁移资料包，包含独立核心源码；不能认定内嵌 agent 副本已与 Claude 的正式工程同步。

## 已检查组件

| 文件 | 静态事实 | 状态 |
|---|---|---|
| server.mjs | 8134、静态资源、ask/event/stream/state/mark/marks/runs/traces | 已实现，待运行 |
| mine/serve.mjs | 同端口另一入口、短 API 路径 | 已实现，入口冲突 |
| preview-server.mjs | 8135，另起 8171 preview_bridge，带独立解剖路径推测 | 独立预览，非本轮主链 |
| mine/index.html/css/app.css | 全屏脑壳、左右固定窄面板、底部日志 | 已实现，窄屏阅读受挤压 |
| mine/js/main.js | UI 装配、提问、历程、标记、回放、对照 | 部分实现 |
| mine/js/scene3d.js | 本地 OBJLoader、OrbitControls、Bloom、RAS 变换 | 已实现，待浏览器验证 |
| mine/js/network.js | 球体、标签、预设连线、对象池脉冲 | 已实现；预设边不等于实际因果 |
| mine/js/engine.js | 衰减与向邻接节点扩散 | 用户模式存在数据真实性风险 |
| mine/js/bridge.js | SSE 与轮询 | 路径与主服务不一致 |
| mine/config/brain-anatomy.json | 16 节点、本地关键词映射 | 非测量；须保留声明 |
| mine/config/user-mind.json | hear + 六层映射 + memory，共 8 节点 | 主用户视图；core 需本人证据 |
| mine/config/mindtrace.json | 内部系统站点 | 仅内部排查 |
| shared/region-match.mjs / infer-core.mjs | 本地规则与状态推断 | 不可包装为模型或脑活动 |
| mtbridge/bridge.py | live/deterministic、状态映射、HTTP 推送 | 有实现，但非原生执行追踪 |
| mtbridge/agent/src/longitudinal.py | confirmed 采样与情境匹配 | 前端只能消费，不推测变化原因 |
| mine/tools/probe-*.mjs | 现有六类探针等 | 未运行不能计 PASS |

Three.js 为内置 r160，保持版本。左右 OBJ 分别为 11,255,905 / 11,160,753 字节；首次载入约 22.4 MB，解析与线框性能需实测。未发现现有截图/报告足以证明当前工作区运行状态。

## 问题与修缮顺序

1. P0：`bridge.js openSSE/startPolling/send` 使用短路径；`server.mjs` 与 Python 使用 `/api/mine/*`。question/mark 还被 SSE 前端过滤掉。
2. P0：`main.js submitToBridge` 没有展示 reply，直接显示 route/reason；日志 pushLog 把输入/事件字符串写入 innerHTML，存在注入入口。
3. P0：`engine.js update` 向没有事件的节点传播；用户预设边可能被误读为因果。需让用户模式只响应收到的站点事件，默认隐藏预设边。
4. P0：`bridge.py _turn_live` 无 handoff 时从用户/模型文本猜测站点；带层号的 trace/risk/cycle 事件仍可能发往用户视角。当前事件无证据确认与会话标识，无法证明 core 由本人提供。归 Claude 修复，前端明确标注未确认映射并挡住无证据 core 与系统节点。
5. P1：演示 runDemo 生成预设站点并写入真实 event 接口；配 Bridge 时可能先调用后端再加人工事件。保留功能但独立本地演示、常驻来源标签，不能污染服务历程。
6. P1：Node 将事件归到 runs[0]；无线程过滤、事件 ID 或重连游标，时间戳去重会漏掉同毫秒事件。补 Node 事件序号、客户端去重与短期重连补发；旧 Python 无元数据时仅支持串行本机调用。
7. P1：三个启动脚本入口和视图不一致，Python 路径写死；默认页面还是 nervous-system。
8. P1：回放混有评测与手写示例，用户界面需明确来源；标记不是六层确认；累计强度对比不是心理变化结论。

限制：此审计未检查/改写五个专家、RAG、路由与状态机；未验证 live 模型质量。比赛上线结论必须等待端到端验证和 Python 契约补全。
