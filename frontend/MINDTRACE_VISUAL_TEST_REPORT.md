# MindTrace 可视化测试报告

## 最新调整验收：对话选择与页面精简

- `node --test tests/*.test.mjs`：19 PASS、0 FAIL。新增会话分离、首条提问命名、活动会话/草稿/快照刷新恢复、损坏存储与未知 ID 保护检查。
- `node mine/tools/probe-conversations.mjs`：8 PASS、0 FAIL。验证指定说明与重复按钮删除、对话选择位于新对话左边、第一条提问命名、新建保留旧记录、消息/草稿/原线程恢复、刷新恢复、回复中防误切换、HTML 历史安全与手机宽度。
- 对话浏览器测试使用独立配置与拦截的 UI 回复夹具，没有运行真实模型，也未写入实际用户历史；不作为模型或 Bridge 质量验收。
- `node mine/tools/probe-latest.mjs`：原 13 项解剖页面与自定义记忆检查全部通过。
- 本轮未改 Python、Node 接口或模型设置；对话记录仅在同一浏览器来源保存，从本次更新开始积累。产物 `conversations-report.json` 与 `conversation-picker.png` 位于 `.verify`。

## 最新调整验收：隐藏评测入口与自定义记忆

- `node --test tests/*.test.mjs`：16 PASS、0 FAIL；新增事件/原话的新增、持久化、编辑、删除、输入验证、损坏数据保护和保存失败提示检查。
- `node mine/tools/probe-latest.mjs`：13 PASS、0 FAIL；历史案例/分组控件不存在且未拉取评测接口；真实浏览器验证记忆新增、编辑、取消编辑、HTML 安全、刷新/新对话后保留、删除后刷新仍生效及移动端输入框布局。
- 自定义记忆测试使用独立无头浏览器配置，仅写测试夹具；未发送聊天、未改变实际用户记忆。
- 后端 API、Python 和模型调用逻辑未改。记忆仅保存在当前浏览器，后续智能体接入尚未实现。
- 下面包含前一阶段的历史验收，当前页面不再展示历史评测按钮与筛选框。

## 最新调整验收：只保留解剖示意

用户最新要求覆盖此前双视图。根页面固定 16 个脑区，认知视图切换与分支已删除，旧 mine/index.html 页面内容移除并跳转到唯一保留页面。

- `node --test tests/*.test.mjs`：13 PASS、0 FAIL，后端与共享保护逻辑未回退。
- `node mine/tools/probe-anatomy-only.mjs`：10 PASS、0 FAIL。覆盖默认 16 节点、无切换入口、三个预设、重播/停止、历史分组筛选与回放、笔记 16 个选项、旧认知查询参数、旧页面跳转、移动端溢出与无启动错误。
- `probe-latest.mjs` 现转发至上述现行探针。产物 `mine/.verify/anatomy-only-report.json`；修改前失败证据保存在 `anatomy-only-before.json`。
- 本次页面测试没有发送对话、创建会话数据或笔记。模型 Key、Python、接口和真实事件通道未改。live 验收仍未完成。
- 以下 14 项双视图浏览器结果及 17 项工程页结果为前一阶段历史记录，不代表当前保留了认知页面。

日期：2026-11-27。Node v24.19.0、Python 3.14.7、已有 Edge 无头浏览器/CDP、内置 Three.js r160。没有安装/升级依赖。

## 最新版本验收

| 检查 | 命令/证据 | 实际结果 |
|---|---|---|
| 单元与 HTTP 回归 | `node --test tests/*.test.mjs` | 13 PASS，0 FAIL；含 HTTP 契约夹具，不等于模型测试 |
| 最新叠层页面（候选 8136/8172） | `MT_TEST_BASE=http://127.0.0.1:8136 node mine/tools/probe-latest.mjs`（PowerShell 先设环境变量） | 14 PASS，真实 Python deterministic，未调用模型 |
| 最新正式 8135/8171 | `node mine/tools/probe-latest.mjs` | 14 PASS，0 FAIL；真实 8171 Python 回调经 8135 SSE 到页面；独立核对 1/1 |
| 工程页面（隔离 8134/8170） | `node mine/tools/probe-competition.mjs` | 17 PASS，真实 Python deterministic；SSE 独立核对 1/1 |
| 模式健康 | `GET :8135/api/mine/bridge-health` | ok=true、mode=deterministic、hasKey=false、busy=false、legacyQuarantined=false |
| live 缺 Key | `node launch.mjs --live --no-browser`（未配置时） | 拒绝启动并明确说明需要 MT_API_KEY；未调用模型 |
| Python 源码未改 | 与完整回滚副本逐文件 SHA256 对比 | agent 变更 0；bridge.py 哈希一致；最终复核见验证产物 |

最新版浏览器检查：默认认知视图 8 站点、保留原布局；后端响应前不播放推测路径；无 Key 真正调用规则后端；真实 SSE 与 reply 可读；未确认 core 不发光；来源/模式可见；HTML 输入不执行；笔记不变成确认；导出含真实记录与来源；新会话清空；aborted 中性展示；用户口径无内部字段；390px 无横向溢出；解剖示意 16 节点仍可切换；页面无错误。

重连、重复 ID、同毫秒多事件、轮询去重、跨线程过滤、重复提交、晚到回调超时隔离等由 Node 回归与工程浏览器探针分别覆盖。只保证有限缓存和去重窗口，非永久 exactly-once。

## 已有六个探针（原文件保持）

以下命令均实际运行过；失败不计通过：

| 命令 | 结果 | 证据与解释 |
|---|---|---|
| `node mine/tools/probe-anatomy.mjs` | PASS，exit 0 | 16 节点、原本地关键词示意、声明、基础加载 |
| `node mine/tools/probe-usermind.mjs` | FAIL，exit 1 | 旧用例期望手写 DEMO-1 的 7 步，实际保留 6 步；无确认 core 被按纪律过滤；无禁词 |
| `node mine/tools/probe-traces.mjs` | FAIL，exit 1 | 59 条文件与回放事件存在；旧断言期望无 debug=1 直接开启开发者标签；不为绿灯开放普通用户调试标签 |
| `node mine/tools/probe-contrast.mjs` | FAIL，exit 1 | 依赖 seed_contrast 的 6 条人工采样；本轮未 seed，实际 0 条。真实历史采样能力标 NOT_VERIFIED |
| `node mine/tools/probe-bridge.mjs` | FAIL，exit 1 | 页面 ready；报告抓取的第二轮 journey 尚为空/旧状态，随后 pageText 已显示实际四条事件。旧等待时序不可靠；不篡改报告；新增探针直接 await 完整请求并核对 SSE ID |
| `node mine/tools/probe-v3.mjs` | FAIL，exit 1 | 原用例硬编码 reason 节点与全局笔记，并期望人工演示写服务端 runs；最新版改为会话笔记与本地演示，不回退数据纪律 |

现有轨迹统计（历史文件自带标记）：59 条，其中 PASS 28、KNOWN_GAP 1、UNRUN 28、NOCHECK 2。这是历史文件元数据，不是本轮执行的 59 个测试；本轮没有把 UNRUN/NOCHECK 算通过，也没复跑全部模型评测。

## 限制、夹具与清理

- 注入事件、个人笔记样例和 HTTP 上游延迟服务均为**明确测试夹具**，只验证界面/协议行为，不冒充用户数据或模型执行。
- 原工程审计前没有可采信的当前截图。本轮截图来自浏览器实际渲染，先观察再调整；未发光节点测试曾复现 FAIL，修复后 PASS。
- 个人笔记保存检查初次 500ms 固定等待失败；检查实际落盘已成功后改为等待保存条件，未放宽保存断言。
- 最初复现旧服务器时，旧代码忽略 MT_MARKS_FILE，写入了一条明确测试笔记；已精确删除该记录并核实 marks.jsonl 与回滚基线同为 SHA256 空文件。后续测试均使用隔离目录或按报告 testThreads 精确清理。
- 正式浏览器验收产生的会话/笔记使用报告 testThreads 单独识别，不能展示为真实用户历史。
- 未跑 live 模型；未验证五专家参与、完整六层确认、真实确认历史对照或长时稳定性/多用户并发。状态为 NOT_VERIFIED，不能宣布比赛端到端全通过。

最终完整性结果：`mine/.verify/final-integrity.json` 中 protectedSourceChanges=[]。正式验收的 3 个会话已精确移至 `.verify/formal-session-fixtures`，1 条测试笔记从正式 marks 中移入同一归档；保留报告 testThreads 可追溯。最终 8135 健康检查 ok=true，deterministic，hasKey=false。

产物：`mine/.verify/latest-report.json`、`latest-desktop.png`、`latest-mobile.png`、`competition-report.json`、`legacy-summary.json` 与原六类 `*-report.json`。测试产物默认 Git 忽略，按需导出给评审。
