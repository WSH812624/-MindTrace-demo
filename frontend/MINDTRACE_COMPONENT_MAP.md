# MindTrace 组件与源码归属

> 最新需求覆盖此前双视图设计：当前产品只保留解剖示意，认知溯源页面及切换入口已移除。旧页面地址跳转到唯一保留页面；后端对话和 SSE 接口保持。以下双视图描述为本轮前一阶段记录。


2026-11-27 更新：用户确认 **http://127.0.0.1:8135/** 为最新页面。现已将统一事件服务接入 8135；保留 8134 工程模式。

| 入口/组件 | 作用 | 归属与当前状态 |
|---|---|---|
| mind.html / mind.css / mind.js | 8135 最新脑图叠层对话与响应式布局 | Codex；接手快照 4b72914，已整合真实事件与认知/解剖模式 |
| mine/js/review-panel.js | 8135 新增右侧历程、对照、回放、显示参数 | 用户确认由 Codex 独占接手；补来源与确认状态 |
| preview-server.mjs | 8135 /api/chat、/api/settings；启动 8171 包装 Bridge | 已复用 server.mjs；统一 SSE 与回调目的地 |
| mtbridge/preview_bridge.py | 8171、本机令牌校验、内存模型设置 | Python 归 Claude；只读检查 |
| path-inference.mjs | brain-anatomy 的本地推测与模型路径校验 | 解释性示意，不是执行埋点 |
| server.mjs | 8134 主事件服务；本轮已补统一 SSE、关联、去重、同源 Bridge 转发 | Codex；已通过隔离确定性测试 |
| launch.mjs | 8134 一体启动、缺 Key 拒绝 live、端口冲突检查 | 默认启动最新 8135/8171；--engineering 保留 8134/8170 |
| mine/index.html / css/app.css / js/main.js | 8134 用户历程、回复、笔记、导出、回放 | 工程界面修复保留，适用修复已整合进最新界面 |
| mine/js/bridge.js | /api/mine/stream、轮询、ID 去重、重连补发 | 8135 已导入并通过真实事件核验 |
| mine/js/evidence.js | 用户站点白名单、core 精确证据与确认、内部回复过滤 | 两页面已复用；不产生推测 |
| mine/js/scene3d.js | 原 Three.js r160、脑壳、相机、模型载入 | 两页面共用，未修改 |
| mine/js/network.js | 两页面共用球体/脉冲；本轮仅 user-mind 模式降低未激活节点亮度 | 解剖配置行为保持 |
| mine/js/engine.js | 原活动引擎 | 未改；8134 用户视图传入 spread=0 |
| shared/infer-core.mjs / region-match.mjs | 本地推断工具 | 未改 |
| mtbridge/bridge.py / agent/src | 后端状态机、智能体、风险、采样、模型调用 | Claude；与回滚基线 SHA256 一致 |
| mine/serve.mjs | 原独立服务入口 | 当前转发 server.mjs；原版本在 Git a94a24c 与完整备份中 |
| mine/tools/probe-*.mjs | 既有六类探针 | 保留原文件；旧断言失败如实记录 |
| mine/tools/probe-competition.mjs | 新增真实确定性链路、显示与隔离验收 | 明确测试事件夹具；非 live 验收 |
| tests/*.test.mjs | Node 内置单元与 HTTP 契约回归 | 无第三方依赖；测试状态独立目录 |

比赛版本以用户确认的 8135 为默认入口，通信实现已统一；工程入口显式保留。不要把 `.verify/runtime`（隔离测试副本）或 `MindTrace-回滚基线-20261127`（备份）当正式源码编辑。

最新组件：mine/js/custom-memory.js 负责独立的浏览器自定义记忆；产品页已移除历史案例和分组筛选，review-panel 不再拉取评测。后台数据文件/API 仍保留。记忆不会进入当前 /api/chat 请求。

新增 mine/js/conversations.js：浏览器对话列表、消息、草稿和快照归档；mind.js 负责线程切换和安全恢复；与独立自定义记忆分开保存。当前产品头部在新对话左侧提供选择入口。
