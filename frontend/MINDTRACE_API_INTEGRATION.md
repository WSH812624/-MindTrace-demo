# MindTrace 已实现接口与待确认契约

2026-11-27。**最新正式入口为 8135，已复用统一 server.mjs 与 SSE 实现。** 本文不是双方已确认的 Python 新协议。

## 统一链路（8135 默认；8134 为工程模式）

1. 浏览器 POST `/api/mine/ask`：text、threadId、source → runId。
2. 浏览器 POST `/api/mine/turn`：text、threadId、runId、view(user/system)。Node 串行转发最新 Python 包装服务 8171（带原 X-Local-Token），工程模式可用 8170 `/turn`。
3. Python 原 push POST `/api/mine/event`。旧 Python 无身份字段时，仅归属当前 Node 转发的请求。
4. Node 为接收事件加 threadId、runId、eventId、seq、ts，广播到同线程 `/api/mine/stream?threadId=...&after=...`。
5. 前端消费真实 SSE；/turn 返回的 events 仅用于核对，不再重放。`streamEventIds` 与消费集合独立核验。

eventId 为本次 Node 进程 UUID 加递增序号。同毫秒事件仍分别消费；提供相同上游 eventId 的重试在有限去重窗口内忽略。没有上游 ID 时不能判断两次 HTTP 请求是否同一事件，不用文本相同猜测去重。

GET `/api/mine/state?threadId=&after=` 是轮询降级；最多缓存最近 1000 条，缓存溢出或服务重启以 gap 告知不完整，不承诺永久 exactly-once。SSE 提供 id、心跳、Last-Event-ID 恢复，并清理断开后的心跳。

其他接口：`GET /api/mine/bridge-health`（同源代理健康状态）；`GET /api/mine/contrast?threadId=`（只读后端采样）；`GET /api/mine/runs?threadId=`；`GET /api/mine/marks?threadId=`；`POST /api/mine/mark`（node,text,threadId,runId）；`GET /api/mine/traces`（历史评测/示例来源）。

错误：400 无效字段/JSON；403 非同源网页；409 并发/重复提交/无关联事件；413 请求过大；502 Bridge 连接失败或超时；503 后端不可用或超时隔离。超时后拒绝无身份回调与后续 turn，重启 Node 与 Python 后恢复，避免晚到事件串入下一轮。

静态托管仅开放界面、配置、vendor、shared 与 OBJ；不公开 Python 源码、密钥、会话与 marks 文件。仅监听 127.0.0.1。线程过滤属于本机展示隔离，不能当作公网认证体系。

## 8135 初始审计快照（改造前）

- GET `/api/settings` → hasKey,url,model，不返回 Key。当前实测 hasKey=false。
- POST `/api/settings` → key,url,model，转发 8171 `/settings`，内存持有 Key。
- POST `/api/chat` → text,threadId,history；有 Key 时调用 8171 `/turn`，同时另调 modelPath；无 Key 返回本地 inferPath 与固定预览提示，不运行确定性智能体。
- 8171 包装服务要求 `X-Local-Token`，继承原 Bridge Handler。当前 Node 未设置 MT_UI，Python 原回调仍指向默认 8134，8135 页面未订阅 SSE。
- `mind.js send` 在 HTTP 返回前执行 `play(inferPath(text))`；不能称作模型已执行或真实站点事件。

## 给 Claude 的待确认字段

Python push：eventId、threadId、runId、origin(execution/state_mapping/rule_inference)、evidence（精确用户原话）、confirmed、ts。Python /turn 需接收/透传 runId 并按真实来源标识事件。core 不能从层号直接推定用户已表达；实时执行状态需要 Orchestrator 埋点，不能从输出文本反推。回调认证与请求取消也需双方共同实现。

Codex 没有修改 bridge.py、preview_bridge.py 或 agent。当前旧接口无法证明完整执行来源、已确认六层路径或专家参与过程；文档不会将这些列为已验收。

## 8135 最终实现

launch.mjs 默认启动 preview-server.mjs，后者启动原 8171 包装 Bridge 并导入同一 server.mjs。环境 MT_UI 指向 8135；不再向错误的 8134 发回调。原 Python 文件未改。

POST /api/chat（text,threadId）统一创建 run 并调用 runTurn，无 Key 也运行确定性后端，不返回预设分析。返回真实 reply、mode、events、state、contrast、runId、streamEventIds；浏览器只消费 SSE，不重放响应 events。GET/POST /api/settings 保留页面配置，Key 不回显；设置与 turn 互斥。取消独立 modelPath 调用。

认知视图消费真实映射，默认无扩散和因果边。解剖视图只能在显式切换后展示本地概念示意，不将用户认知站点强行映射为真实脑区活动。正式 8135 已完成 14 项浏览器检查与 SSE 1/1 独立核验。live 与原生执行追踪仍未验收。

自定义记忆：本轮仅浏览器 localStorage（mindtrace.custom-memories.v1），不新增 HTTP 接口、不改 Python、不自动附加至 /api/chat 或 /turn。version=1；memories 每条 id/kind/title/content/origin/createdAt/updatedAt，origin=user_entered。后续接入与 confirmed 采样须另外确认契约。

对话选择：仅新增浏览器归档 mindtrace.conversations.v1，不新增 HTTP 接口。每段会话的 id 即原 threadId，切换时重连相同线程的 SSE。聊天请求仍只有 text/threadId，不把其他对话或自定义记忆自动注入。历史展示与实时结果分别标示。
