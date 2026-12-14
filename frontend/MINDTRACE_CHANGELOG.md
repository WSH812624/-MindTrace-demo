# MindTrace 本轮交付记录

日期：2026-11-27。以用户最终确认的 **8135 最新页面** 为产品入口，所有开发、候选与备份均位于 `第二次开发` 内。保留 8134 工程视图。

| 修改文件 | 修改原因与结果 |
|---|---|
| mind.html / mind.css / mind.js | 保留脑图叠层对话布局；新增认知/解剖视图选择、真实 SSE 消费、来源/模式提示、个人笔记、导出、小屏可读性、安全回复、请求锁和新会话隔离 |
| mine/js/review-panel.js | 保留历程/回放/参数；标明证据与确认、评测来源、取消用户模式系统站点到脑区的臆造映射；预设为本地示例 |
| preview-server.mjs | 最新 8135 启动包装；复用 server.mjs；发现可用 Python；回调正确指向 8135；保留 8171 令牌与页面内存 Key 设置；移除单独模型路径请求 |
| server.mjs | 统一 API 实现；新增 /api/chat 和 /api/settings 兼容最新版；同源 /turn/contrast/health 转发、线程/历程关联、事件 ID/序号、去重、补发、心跳清理、请求限制、错误码、并发锁与超时隔离；限制静态文件范围 |
| mine/js/bridge.js | 全部使用 /api/mine/*；消费 question/event/state/mark；ID 去重；轮询和 SSE 共享游标；断开清理 |
| mine/js/evidence.js（新增） | 用户站点白名单、精确原话与 confirmed 约束、无证据 core 屏蔽、内部回复暂缓展示；不产生推断 |
| mine/js/network.js | 仅 user-mind：未收到事件的节点不发光，降低未激活球体亮度；原解剖模式保持 |
| mine/index.html / mine/css/app.css / mine/js/main.js | 保留工程界面；修复回复正文、安全日志、模式提示、无扩散、导出、回放隔离与响应式布局 |
| mine/serve.mjs | 兼容入口转发统一服务，旧实现可从 Git 基线恢复，不继续维护两套 API |
| launch.mjs（新增）、启动.bat、启动新版.bat | 默认启动最新 8135/8171；工程模式可显式选择；检测端口、Python 和缺 Key；不静默冒充 live |
| mine/启动服务.bat、mtbridge/启动桥.bat | 保留工程单服务入口，避免写死 Python 路径和误开系统视图 |
| tests/bridge/evidence/server/turn.test.mjs | 13 项 Node 内置回归：同毫秒事件、去重、线程、重连、静态边界、笔记隔离、重复 turn、旧回调关联、超时隔离、无 Key chat 真正调用 Bridge |
| mine/tools/probe-competition.mjs、probe-latest.mjs | 真实 Python deterministic 的两代页面验收，HTML 安全、core、笔记、导出、暂停、小屏与模式边界 |
| README.md、00-先读我.md、八份 MINDTRACE 文档与实施计划 | 正式目录、唯一入口、已实现事实、实际测试、失败与未验收项、Python 协作事项 |

没有修改：`mtbridge/bridge.py`、`mtbridge/preview_bridge.py`、agent 源码/提示词/RAG/风险词表、Three.js vendor、模型、原配置与已有六个探针。未恢复 ZIP 中的个人会话，未删除旧完整副本，未安装依赖或发布公网。

回滚：完整初始副本 + Git `a94a24c`（原工程）与 `4b72914`（最新 8135 接手快照）。本轮改动已保存为本地 Git 提交，可与接手快照比较审阅。

影响 Python：未改实现；通过环境 MT_UI 纠正回调目的地，原 /turn、/settings 及包装令牌继续使用。旧 Bridge 缺 run/thread/evidence/origin 字段的限制由前端明确标识并保护；下一步须 Claude 补齐契约后共同验证 live。

实际测试命令与全部结果见 MINDTRACE_VISUAL_TEST_REPORT.md；未解决问题及下一步见 MINDTRACE_COMPETITION_READINESS.md。不将已完成前端等同于完整智能体质量通过。


## 后续调整：只保留解剖示意（用户最新要求）

- mind.html / mind.js / mind.css：删除认知视图切换与渲染分支，根入口固定为 16 个解剖示意节点；保留对话、SSE、笔记、报告和原布局。
- mine/index.html：移除旧认知页面内容，旧地址跳转到唯一保留页面；原实现可从 Git 恢复。
- mine/js/review-panel.js：仅保留三个解剖主题预设与解剖回放映射，添加控件说明。
- README：更新唯一页面和参数区上方按钮说明。
- probe-anatomy-only.mjs：验证默认视图、旧地址、三个预设、重播/停止、历史筛选/回放、笔记选项及移动端；不创建对话或个人数据。probe-latest.mjs 转发至现行验收。
- 对另一模块影响：没有改 Python、接口、Key 或模型设置；只移除前端认知页面。既有 live 与真实采样未验收事项仍保留。

## 后续调整：移除评测入口，新增自定义记忆

- mind.html：移除“全部组”和 A-01 等历史案例区域；停止动画按钮移到本次历程旁；右侧新增可展开的自定义记忆框。
- mine/js/review-panel.js：移除历史评测拉取与渲染；后台轨迹文件和 API 保留，不再由产品页加载。保留预设、重播、停止、参数与对照。
- mine/js/custom-memory.js（新增）：浏览器本地保存/读取/编辑/删除；记录事件或原话，安全文本渲染，保存失败明确提示，不发送给智能体。
- mind.js / mind.css：绑定与样式；记忆独立于会话，刷新和新对话后保留。
- 测试：新增 custom-memory.test.mjs；更新现行页面检查覆盖无历史入口、记忆持久化和编辑/取消/删除/安全渲染/移动端。
- 对 Python 和接口无修改。当前记忆为浏览器本地数据，后续智能体联动未实现，也未标为已实现。

## 后续调整：精简说明和重复按钮，新增对话选择

- mind.html / mind.js：删除左侧 RAS 代表坐标复核说明及右下角重复自动转动，保留右侧自转控制；在新对话左边新增对话选择。
- mine/js/conversations.js（新增）：独立浏览器会话归档，按首条提问命名；保存消息、活动会话、草稿与展示快照，支持切换和刷新恢复；损坏或存储失败时提示且不覆盖原记录。
- mind.js：复用对话 ID 作为原 threadId；新建保留旧历史，切换重连正确 SSE；请求期间禁止误切换；安全文本恢复历史。
- mine/js/review-panel.js：保留每段对话展示的对照快照。
- mind.css：桌面/手机对话选择布局与真实存储错误提示。
- tests/conversations.test.mjs、mine/tools/probe-conversations.mjs：新增存储单元检查与独立浏览器 UI 夹具检查；浏览器模拟回复不作为实际模型执行证据。
- Python、Node 接口与 Key 未改。旧功能上线前没有归档的浏览器聊天不会自动出现；新增归档从本次更新开始积累。下一步仍为真实 Key/live 联调。
