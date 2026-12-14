# MindTrace 接口集成审计

2026-11-27；初始静态证据。修复后的契约见 MINDTRACE_API_INTEGRATION.md，实测见测试报告。

```mermaid
flowchart LR
  UI[浏览器 mine/main.js] -->|ask| Node[server.mjs :8134]
  UI -->|turn / contrast| Python[bridge.py :8170]
  Python --> Orch[内嵌 Orchestrator]
  Python -->|POST /api/mine/event| Node
  Node -->|/api/mine/stream| UI
```

初始前端实际上监听 `/api/stream`，与图中主服务推送路径不一致。

| 服务 | 方法与路径 | 输入/输出与证据 |
|---|---|---|
| Node | GET /api/health | ok,port,root,clients；server.mjs 接口段 |
| Node | POST /api/mine/ask | text/question,source → ok,runId,clients；startRun |
| Node | POST /api/mine/event | stage/node/id/region,intensity,note 或 state/events → accepted；附加到最新 run |
| Node | GET /api/mine/stream | SSE；初始无 id、无补发，心跳关闭时没有清除 interval |
| Node | GET /api/mine/state | recent 最近 40 条；浏览器按 ts 去重可能丢事件 |
| Node | GET /api/mine/runs | current,previous,total；累计强度不是变化原因 |
| Node | GET /api/mine/marks；POST /api/mine/mark | 标记落 mine/marks.jsonl；初始无会话隔离 |
| Node | GET /api/mine/traces | 读取 mtbridge/traces/*.jsonl，包含手写示例与评测 |
| Python | GET /health | ok,mode,hasKey,ui 等；Handler.do_GET |
| Python | POST /turn | text,threadId,view → ok,mode,route,reason,reply,events,state,contrast（部分分支无 contrast） |
| Python | GET /contrast?threadId= | confirmed 记录与对照；contrast_of |
| Python | POST /reset | threadId；写会话状态 |

初始服务均为本机 HTTP；通配 CORS 不是用户认证。Python 持久化目录 `mtbridge/agent/workspace/sessions`；Node 历程和事件在内存，重启丢失。Node 标记单独落盘。无 API Key 暴露浏览器的必要。

## 事件真实性

- deterministic 确实运行入口、分类、路由和派生规则，不是完整模型分析。
- live 调用 `Orchestrator.run_turn` 后，Bridge 才从返回状态/handoff/文本构造事件；不是模型内部的实时 token/专家执行埋点。
- `station_from_user`、`station_from_question` 为规则推测；不能称真实已确认的认知站点。
- 原 push 没有 eventId/threadId/runId、原文证据或确认字段；`delivered` 只是 HTTP 成功，不代表浏览器消费成功。
- 现有 /turn 响应 events 不应再由浏览器重复喂入；必须独立观察 SSE 到达。

## 实施约束与 Python 协作请求

Codex 不修改 Python 文件。Node 可同源转发 /turn，串行接收旧 Bridge 回调并关联当前 run/thread；它只能保证经过此 Node 入口的本机串行调用。直接调用 Python、另一实例回调、Python 超时后晚到事件的身份识别，仍需 Python 提供元数据。超时后 Node 应停止接受无身份回调，直到服务重启，避免误归属下一轮。

建议双方确认下一版 Python 事件：eventId、threadId、runId、origin（execution/state_mapping/rule_inference）、evidence（用户原话精确引用）、confirmed、ts。core 至少须 confirmed 与用户原话精确证据；不能从返回层号直接点亮。没有对方确认前文档标为待确认，不宣称双方已达成协议。

初始问题：P0 路径不一致与用户口径泄漏；P1 无事件身份/会话隔离/重连恢复/超时保护；P1 三套入口并存。所有运行结论初始为 NOT_VERIFIED。
