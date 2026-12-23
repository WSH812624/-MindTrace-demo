# 来路 MindTrace｜生态贡献说明

**统计截止：**2026-12-23 16:50 (UTC+8)（注：全部源码与 Windows 便携包统一托管于 GitHub 仓库及 Release [`v1.0.0-finals`](https://github.com/WSH812624/-MindTrace-demo/releases/tag/v1.0.0-finals)，SHA-256 见[《部署说明》](评委版部署与回滚.md)）  
**提交账号：**GitHub `WSH812624`｜openJiuwen Agentic Hub `gcw_1XyYWLaL`

**摘要：**本文档专门说明团队面向 openJiuwen 社区产出的**生态贡献**，与[《生态使用说明》](ecosystem-report.md)严格区分边界——[《生态使用说明》](ecosystem-report.md)只统计实际运行在交付包链路内的能力，本文档只统计已完成独立抽象、脱离 MindTrace 业务耦合、通过单测或官方加载器实测并公开提交的社区贡献。截至 2026-12-23 16:50，团队累计完成 **11 件 Agentic Hub + GitHub 独立开源生态资产**（10 个插件 Plugin + 1 个旗舰专家团 Expert Team `agent_group`，**11/11 全部正式过审并免登录公开上线**）、**9 个上游核心仓 PR**（横跨 `agent-core`、`agent-memory`、`agent-security`，全部签署 CLA，其中 **6 个已正式合入 `MERGED`**：`agent-memory #819/#840`、`agent-core #3442/#3443/#3458`、`agent-security #260`；3 个仍开放，其中 `agent-security #284` 全部 6 项 CI 门禁全绿 `ci-successful`）以及 **8 项上游 Issue 与复现证据**（横跨 `agent-core`、`agent-memory`、`jiuwenswarm`，其中 4 项已由团队 PR 合入闭环并正式关闭）。

> **口径与边界说明：**
> 1. **不混淆第三方复用：**交付包前端三维脑图所复用的 `Three.js`、`NeuroSphere / brain-threejs`、`Brainder` 人体脑网格属于第三方开源复用（见[《生态使用说明》](ecosystem-report.md)），不计入 openJiuwen 生态贡献；独立开源的第 11 件插件 `cognitive-pulse-3d-visualizer` 已彻底移除 `CC BY-SA 3.0` 外部脑网格，改用纯 Three.js 程序化双半球壳实现 100% 纯 MIT 合规。
> 2. **如实标注状态：**11 件 Agentic Hub 生态资产均已于 2026-12-23 实测免登录公开可访问；6 个已合入 PR 标注精确合入时间与合并提交号，其余 3 个仍开放的 `agent-security` PR 明确标注当前审查/CI 状态，不夸大为已合入。

---

## 1. 贡献总览与评审对齐

对照赛事「3.2 openJiuwen 生态资产贡献」及评审说明（质量优先、类型互补、拒绝文档空壳、独立可用可复用），团队围绕多轮可控 Agent 在研发与实测中暴露出的真实共性痛点，形成了「**上游修底层缺陷 + Hub 沉淀通用护栏、可视化与专家团**」双轨贡献：

| 贡献维度 | 资产 / 贡献类型 | 当前核验数量与状态 | 对齐五项核心要求（原创性 / 通用性 / 可用性 / 完整性 / 可复用性） |
|---|---|---|---|
| **Agentic Hub 生态资产** | 插件（Plugin / `AgentRail` + Tool / CLI） | **10 件（10/10 全部正式发布成功、免登录公开可访问）**；全部已有 GitHub 公开仓 + Release ZIP | 全部由团队原创抽离，面向通用多轮 Agent（不限于心理/认知场景）；全部附 `README`、`SKILL.md`、输入输出与示例；全部通过官方 `openjiuwen` `load_plugin_package` 真加载器与 `pytest` 实测（前 9 件 Apache-2.0，第 11 件 3D 可视化插件纯 MIT）。 |
| **Agentic Hub 生态资产** | 专家团（Expert Team / `agent_group`） | **1 件旗舰包 `v1.0.2`（正式发布成功、免登录公开可访问）**；GitHub Release 已发布 | 封装 1 总调度 + 5 领域专家协作架构及 7 个真实 Python 安全/HITL `AgentRail`，支持中英双语模板热加载（`cn`/`en` 0 告警），可直接复用到深度复盘与多角色协作场景。 |
| **上游代码贡献** | Bug Fix / Security / Feature / CI PR | **9 个**（横跨 3 大核心仓；全部 CLA 通过；**6 个已正式 MERGED**，完整覆盖 `agent-core` 3/3、`agent-memory` 2/2、`agent-security` 1/4；3 个仍开放，其中 **`agent-security #284` 全部 6 项 CI 全绿 `ci-successful`**） | 全部来自真实集成 `agent-core` / `agent-memory` / `agent-security` 过程中发现并复现的真问题，均附可复现单测与文档更新。 |
| **上游社区反馈** | Bug / Feature Issue & 复现评论 | **8 项**（横跨 3 大官方仓；其中 **4 项已由团队配套 PR 合入闭环并正式关闭**） | 均附最小复现脚本、实测调用栈或架构落地方案，避免空泛建议。 |

---

## 2. openJiuwen Agentic Hub 独立开源生态资产（11 件，11/11 全部正式公开）

11 件独立开源资产按通用 Agent 工程生命周期划分为五大能力层，全部脱离 MindTrace 私有代码耦合，可直接由官方 `openjiuwen` 加载器装载：

### 2.1 能力分层与跨场景复用价值

- **A. 多轮交互护栏与可控编排（3 件插件）**：解决多轮 Agent 擅自替用户拍板、大模型越权改业务状态、确认卡与证据脱节三大共性问题（`openjiuwen-conversational-guard-rails`、`deterministic-router-guard`、`provenance-bound-hitl-cards`）。
- **B. 安全风控、脱敏可观测与离线合规（4 件插件）**：解决中文场景风险误杀/漏拦、上游模型故障兜底、日志泄露用户原文以及交付包断网合规审计问题（`deterministic-cn-risk-and-safe-rewrite`、`stateless-dual-channel-fallback`、`privacy-safe-turn-diagnostics`、`offline-artifact-audit-gate`）。
- **C. 用户主权记忆与低成本受控评测（2 件插件）**：解决长期记忆“用户撤回后被摘要重新复活”及多模型回归测试失控烧钱问题（`consent-gated-personal-memory`、`guarded-multimodel-eval`）。
- **D. 实时认知可观测 3D 可视化（1 件纯 MIT 插件）**：提供通用 Agent 思维链路 3D 实时脉冲可视化、历程回放、双轮对比与安全抑制自动熄灯（`cognitive-pulse-3d-visualizer`）。
- **E. 多智能体协同专家团（1 件旗舰 `agent_group`）**：将 1 总调度 + 5 专家的协作编排与确定性守卫沉淀为双语可热加载专家团（`mindtrace-reflective-team`）。

### 2.2 资产清单与可核验链接

| # | 资产名称 | 类型 / 核心能力与跨场景通用价值 | GitHub 源码 & Release | Agentic Hub 公开详情页与当前状态 | 真加载器与单测验收证据 |
|---|---|---|---|---|---|
| 1 | `openjiuwen-conversational-guard-rails` | **插件（`AgentRail`）**：Confirmation Guard + Trace Provenance Kit。约束多轮确认对象绑定、区分明确/部分/否定回应、保护来源可溯源。 | [Repo](https://github.com/WSH812624/openjiuwen-conversational-guard-rails) · [v0.1.0](https://github.com/WSH812624/openjiuwen-conversational-guard-rails/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/skills/29c681d67ea6455f8d461c07c0d91338?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；SHA-256 `da131f8d...07079c51`；真 `load_plugin_package` 解析出 2 个 `AgentRail`；5/5 单测 |
| 2 | `guarded-multimodel-eval` | **插件 / CLI**：Guarded Eval Harness。支持多模型匿名对照、真实请求硬预算熔断、离线与真模型分层回归。 | [Repo](https://github.com/WSH812624/guarded-multimodel-eval) · [v0.1.0](https://github.com/WSH812624/guarded-multimodel-eval/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/skills/bf367edca2484c9192f8120518f7e5b8?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；SHA-256 `aecbab3b...5b632fbe`；真 `load_plugin_package` 通过；5/5 单测 + `--demo` |
| 3 | `deterministic-router-guard` | **插件（`AgentRail`）**：Deterministic Router Guard。隔离多智能体状态机控制权，阻止模型输出直接越权驱动状态迁移。 | [Repo](https://github.com/WSH812624/deterministic-router-guard) · [v0.1.0](https://github.com/WSH812624/deterministic-router-guard/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/skills/755c0af906364819ade788f52b3d09f8?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；SHA-256 `73d8c57d...2bd57b40`；真 `load_plugin_package` 解析出 `DeterministicRouterRail`；4/4 单测 |
| 4 | `offline-artifact-audit-gate` | **插件 / CLI**：零泄露离线加载指纹 & 发布包合规门禁。借助 `sys.addaudithook` 阻断离线加载期隐蔽外联并核验产物指纹。 | [Repo](https://github.com/WSH812624/offline-artifact-audit-gate) · [v0.1.0](https://github.com/WSH812624/offline-artifact-audit-gate/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/323f458a6e844dbaa7f777e559c6508a?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `3e00656`；SHA-256 `000acf61...dad82`；真 `load_plugin_package` 通过；10/10 单测 + `--demo` |
| 5 | `privacy-safe-turn-diagnostics` | **插件（`AgentRail`）**：脱敏非阻塞多轮诊断日志。在定位 HTTP 429/超时等故障的同时保证零用户原文落盘。 | [Repo](https://github.com/WSH812624/privacy-safe-turn-diagnostics) · [v0.1.0](https://github.com/WSH812624/privacy-safe-turn-diagnostics/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/759551ad71564b3e8966ffedea63c84e?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `55245bd`；SHA-256 `cc215297...cf10a`；真 `load_plugin_package` 解析出 `PrivacySafeDiagnosticsRail`；5/5 单测 + 11 用例零泄露 HTTP Demo |
| 6 | `deterministic-cn-risk-and-safe-rewrite` | **插件（`AgentRail` · `v0.2.0`）**：确定性中文风控 + 安全改写 + 4 领域多轮交叉审核回归集，适用于客服、教育、医疗咨询、情感支持等中文对话场景。 | [Repo](https://github.com/WSH812624/deterministic-cn-risk-and-safe-rewrite) · [v0.2.0](https://github.com/WSH812624/deterministic-cn-risk-and-safe-rewrite/releases/tag/v0.2.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/bf839e23721b49bda1abdd3ccbe45307?version=0.2.0)（`v0.2.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `69e4c2f`；SHA-256 `e72236c8...85a887`；真 `load_plugin_package` 解析出 `DeterministicCnRiskAndRewriteRail`；**169/169 pytest + 0/160 跨域串扰 + 760/760 蜕变检验** |
| 7 | `stateless-dual-channel-fallback` | **插件（`AgentRail`）**：双通道四象限无状态兜底引擎 & 4 领域策略。在上游模型故障或输出越界时提供确定性优雅降级。 | [Repo](https://github.com/WSH812624/stateless-dual-channel-fallback) · [v0.1.0](https://github.com/WSH812624/stateless-dual-channel-fallback/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/8d847b5009dd497b9501f37db94f0b21?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `9fa8679`；SHA-256 `c1804b76...1cf0b`；真 `load_plugin_package` 解析出 `StatelessDualChannelFallbackRail`；**31/31 pytest** |
| 8 | `consent-gated-personal-memory` | **插件 / CLI（`AgentRail`）**：用户主权授权记忆 + 防复活 SHA-256 墓碑。防止用户拒记或撤回内容在后续记忆抽取中被二次落盘（零原文留存）。 | [Repo](https://github.com/WSH812624/consent-gated-personal-memory) · [v0.1.0](https://github.com/WSH812624/consent-gated-personal-memory/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/d1aad848f42345c3ace96a5266775a18?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `909a4b3`；SHA-256 `087590c1...3c50c`；真 `load_plugin_package` 解析出 `ConsentGatedMemoryRail`；**7/7 pytest**（含 6 线程并发锁与零原文墓碑） |
| 9 | `provenance-bound-hitl-cards` | **插件（`AgentRail`）**：事件绑定 & 来源隔离人机确认卡协议。强制隔离 `user_quote`（用户原话）与 `assistant_inference`（助手推断），支持确认回执校验。 | [Repo](https://github.com/WSH812624/provenance-bound-hitl-cards) · [v0.1.0](https://github.com/WSH812624/provenance-bound-hitl-cards/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/5299fbebb73c42d5a44385f3f330036b?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `1ef4a5d`；SHA-256 `b59953be...5d25f`；真 `load_plugin_package` 解析出 `ProvenanceBoundHitlCardRail`；**5/5 pytest** |
| 10 | `mindtrace-reflective-team` | **旗舰专家团（`agent_group` · `v1.0.2`）**：1 总调度 + 5 专家（镜像/愈疗/溯源/叙事/规划），对齐自然六层与深层独立推断小通道，内置 7 个真实 Python 安全与 HITL Rails，中英双语。 | [Repo](https://github.com/WSH812624/mindtrace-reflective-team) · [v1.0.2](https://github.com/WSH812624/mindtrace-reflective-team/releases/tag/v1.0.2) | [公开详情页](https://agentichub.openjiuwen.com/assets/e2c4a39b799e4a16a3bbd43e1b5bc75d?version=1.0.2)（`v1.0.2 · 发布成功 · 免登录公开可访问`） | Apache-2.0；commit `66424f2`；SHA-256 `4ca52b69...06e01a`；真 `load_agent_group_package_bundle` + `resolve_agent_template_parts` 在 `cn`/`en` 双语环境 **0 告警**、6/6 成员热加载 & 实调 `before_invoke`/`after_invoke` 全通过；4/4 pytest |
| 11 | `cognitive-pulse-3d-visualizer` | **插件（1 `AgentRail` + 3 `Tool` · `v0.1.0`）**：智能体认知脉冲 3D 实时可视化器。零依赖本机 HTTP/SSE + 离线 Three.js 程序化双半球壳（零 CC BY-SA 网格夹带，保留 BYO `.obj` 槽位）+ 历程回放/对比/节点标记/安全抑制自动熄灯。 | [Repo](https://github.com/WSH812624/cognitive-pulse-3d-visualizer) · [v0.1.0](https://github.com/WSH812624/cognitive-pulse-3d-visualizer/releases/tag/v0.1.0) | [公开详情页](https://agentichub.openjiuwen.com/assets/efb2fdab4a324dc98409d6e4a3729ce2?version=0.1.0)（`v0.1.0 · 发布成功 · 免登录公开可访问`） | **纯 MIT**（保留 `digin1/brain-threejs` 与 `three.js` 版权声明，`324.3 KB`）；commit `5bfdf05`；SHA-256 `64539488...8c5116`；真 `load_plugin_package` + `resolve_plugin_parts` 实测通过；**6/6 pytest + 真实 Edge WebGL 3D 渲染与 SSE 脉冲/安全抑制 0 报错 E2E 验收** |

---

## 3. openJiuwen 上游核心仓库 PR 贡献（9 个，横跨 3 大核心仓，6 个已正式 MERGED）

在真实集成与审计 openJiuwen 框架源码的过程中，团队针对检索懒加载、检查点安全序列化、并发测试污染、零 LLM 记忆分类噪声、分块重叠越界、FileGuard 路径安全绕过、跨方言危险命令误报、网络工具策略一致性及 cgroup 异常处理等真实底层缺陷提交了 **9 个上游 PR**（全部签署 CLA，均附单元测试；截至 2026-12-23 **6 个已正式 MERGED，完整覆盖全部 3 大核心仓，3 个仍开放**）：

| # | 上游仓库 | PR 链接 | 关联 Issue | 类型 | 问题根因与修复内容 | 当前状态与实测记录 |
|---|---|---|---|---|---|---|
| 1 | `openJiuwen-ai/agent-core` | [#3443](https://github.com/openJiuwen-ai/agent-core/pull/3443) | Closes [#3409](https://github.com/openJiuwen-ai/agent-core/issues/3409) | **Feature（旗舰）** | 启用 `create_serializer("json")`，为 `PersistenceCheckpointer`、`GraphStore`、`AgentStepStorage` 提供可选明文 UTF-8 JSON 序列化、`InteractiveInput` 与 Pydantic 模型无损编码、`pickle ↔ json` 双向无损迁移、非破坏性自定义 `Serializer` 支持，并同步更新中英文公开 API 文档。 | **已正式 MERGED 入 `develop`**（2026-12-19 13:25，合并提交 `333549c`）；CI 全绿 `ci-successful`；Issue #3409 自动关闭 |
| 2 | `openJiuwen-ai/agent-core` | [#3442](https://github.com/openJiuwen-ai/agent-core/pull/3442) | Fixes [#3441](https://github.com/openJiuwen-ai/agent-core/issues/3441) | Bug Fix | 将 `DashscopeEmbedding` 从 `openjiuwen/core/retrieval/lazy_load.py` 的 `_LAZY_OPENAI` 拆出为独立 `_LAZY_DASHSCOPE` 桶，修复仅导入 `OpenAIEmbedding` 时强依赖 `dashscope` 报错。 | **已正式 MERGED 入 `develop`**（2026-12-15 13:16，合并提交 `8b02077`）；CI 全绿 + AI 审查未发现问题；Issue #3441 已关闭 |
| 3 | `openJiuwen-ai/agent-core` | [#3458](https://github.com/openJiuwen-ai/agent-core/pull/3458) | Fixes [#3457](https://github.com/openJiuwen-ai/agent-core/issues/3457) | Test / CI Bug Fix | 修复 `test_new_message_summary_offloader.py` 在模块导入期无条件 `sys.modules.setdefault` 劫持已安装依赖，导致 `pytest-xdist` 并行跑 `TestIntelliRouterDashScopeGeneration` 偶发 6 用例红灯的问题。 | **已正式 MERGED 入 `develop`**（2026-12-14 09:54，合并提交 `75908d0`）；CI 全绿 + AI 审查未发现问题；Issue #3457 自动关闭 |
| 4 | `openJiuwen-ai/agent-memory` | [#819](https://github.com/openJiuwen-ai/agent-memory/pull/819) | Fixes [#818](https://github.com/openJiuwen-ai/agent-memory/issues/818) | Bug Fix | 修复 `LLMClassifier._classify_batch` 在默认零 LLM 本地模式（`EchoLLM` 原样回显）下每次写入触发 JSON 解析失败并持续刷 `WARNING` 告警的问题，保持单测 `monkeypatch` 与默认重要度兼容。 | **已正式 MERGED 入 `mem2.0`**（2026-12-09 09:12，合并提交 `43ab56d`）；CI 全绿 + AI 审查未发现问题；Issue #818 已关闭 |
| 5 | `openJiuwen-ai/agent-memory` | [#840](https://github.com/openJiuwen-ai/agent-memory/pull/840) | Fixes [#807](https://github.com/openJiuwen-ai/agent-memory/issues/807) | Bug Fix | 将 `RecursiveChunker._build_chunks` 的 overlap 上限收紧为 `min(self._overlap, max(0, self._chunk_size - s_len))`，并校验原文偏移连续性，避免跨过纯空白片段导致索引偏移。 | **已正式 MERGED 入 `mem2.0`**（2026-12-17 19:38，合并提交 `79ec1d6`）；openLiBing 全项全绿；23/23 单测通过 |
| 6 | `openJiuwen-ai/agent-security` | [#260](https://github.com/openJiuwen-ai/agent-security/pull/260) | Fixes [#222](https://github.com/openJiuwen-ai/agent-security/issues/222) | Security Bug Fix | 为 `FileGuard` 补齐下载与进程重定向类命令的路径抽取（`iwr`/`irm`/`curl`/`wget`/`Start-BitsTransfer`/`Start-Process`/`certutil`/`bitsadmin`），新增 `download_extract.py` 精确区分读/写/执行轴，并扩展 `command_canonicalize.py` 剥离带值参数的嵌套 `powershell -Command`。 | **已正式 MERGED 入 `develop`**（2026-12-17 16:28，合并提交 `8b76527`）；全项 CI 全绿 + **64/64** 下载命令单测通过 |
| 7 | `openJiuwen-ai/agent-security` | [#284](https://github.com/openJiuwen-ai/agent-security/pull/284) | Fixes [#170](https://github.com/openJiuwen-ai/agent-security/issues/170) | Security Bug Fix | 将 `routing.py` 的 `NETWORK_TOOLS` 与 `canonical_tool_name` 暴露为单一事实源，使 `netguard/component.py` 的 `FETCH_TOOLS` 由其派生并统一 `runtime/grants.py` 对 `fetch`、`mcp_free_search`、`mcp_paid_search` 及大小写/路径变体的 URL 策略拦截。 | **CI 全部 6 项门禁全绿 `ci-successful`**（2026-12-21，commit `bbbf2e2`，已收口全部审稿意见）；**668/668** netguard 单测通过；CLA 通过；待维护者合入 |
| 8 | `openJiuwen-ai/agent-security` | [#279](https://github.com/openJiuwen-ai/agent-security/pull/279) | Fixes [#173](https://github.com/openJiuwen-ai/agent-security/issues/173) | Bug Fix | 修复 `jiuwenbox/supervisor/cgroup.py:_ensure_jiuwenbox_root_v2` 写入 `cgroup.subtree_control` 时异常判断恒真导致 `EBUSY` 容忍分支成死代码的问题，改为精确仅容忍 `errno.EBUSY`。 | commit `03cebfd`（静态检查 / UT / ruff / 防投毒 / 密钥扫描 / AI 审查全绿，仅同组织迁移开源合规误报待维护者确认）；CLA 通过 |
| 9 | `openJiuwen-ai/agent-security` | [#280](https://github.com/openJiuwen-ai/agent-security/pull/280) | Fixes [#194](https://github.com/openJiuwen-ai/agent-security/issues/194) | Security Bug Fix | 为 `DestructiveWarningComponent` 同步跨方言（`POSIX_SHELL`、`POWERSHELL`、`CMD`、`UNKNOWN`）命令位锚定规则，消除 `grep "Remove-Item -Force"` 等参数位误报，并接入嵌套启动器拆包。 | commit `11c50d8`（静态检查 / UT / ruff / 防投毒 / 密钥扫描 / AI 审查全绿，**86/86** 单测通过，已说明同组织迁移误报待维护者确认）；CLA 通过 |

---

## 4. openJiuwen 上游 Issue 与社区复现贡献（8 项，横跨 3 大官方仓）

| # | 上游仓库 | Issue / 评论链接 | 类型 | 主题与实测证据 | 闭环情况 |
|---|---|---|---|---|---|
| 1 | `openJiuwen-ai/agent-core` | [#3408](https://github.com/openJiuwen-ai/agent-core/issues/3408) + [调用栈证据](https://github.com/openJiuwen-ai/agent-core/issues/3408#issuecomment-7471531939) | Feature / 架构轻量化 | 建议拆分过重默认依赖为轻量核心 + extras，并补充 `Model.__init__` 拉入 `Runner → ResourceMgr → BaseTeam → LegacyBaseAgent → LongTermMemory → alembic` 的实测导入栈。 | 架构建议（含实测调用栈） |
| 2 | `openJiuwen-ai/agent-core` | [#3409](https://github.com/openJiuwen-ai/agent-core/issues/3409) | Feature / 安全与审计 | 建议 `PersistenceCheckpointer` 支持可选明文 JSON 序列化及按 `dump_type` 平滑迁移。 | **已由 PR [#3443](https://github.com/openJiuwen-ai/agent-core/pull/3443) 实现合入并关闭** |
| 3 | `openJiuwen-ai/agent-core` | [#3410](https://github.com/openJiuwen-ai/agent-core/issues/3410) | Feature / 交互工作流 | 建议 `SwarmFlow` `human()` 支持无状态 HTTP 挂起/恢复与 `raw_reply` 选项，降低 Web 对话应用接入门槛。 | 架构建议 |
| 4 | `openJiuwen-ai/agent-core` | [#3441](https://github.com/openJiuwen-ai/agent-core/issues/3441) | Bug | `retrieval/lazy_load.py:_load_openai()` 误硬导入 `DashscopeEmbedding`。 | **已由 PR [#3442](https://github.com/openJiuwen-ai/agent-core/pull/3442) 修复合入并关闭** |
| 5 | `openJiuwen-ai/agent-core` | [#3457](https://github.com/openJiuwen-ai/agent-core/issues/3457) | CI / Test Bug | `test_new_message_summary_offloader.py` 导入期污染 `sys.modules["dashscope"]` 引发 `pytest-xdist` 偶发红灯。 | **已由 PR [#3458](https://github.com/openJiuwen-ai/agent-core/pull/3458) 修复合入并关闭** |
| 6 | `openJiuwen-ai/agent-memory` | [#818](https://github.com/openJiuwen-ai/agent-memory/issues/818) | Bug | 默认 `EchoLLM` 零 LLM 模式下 `LLMClassifier` 每次写入误解析 JSON 刷 `WARNING` 告警。 | **已由 PR [#819](https://github.com/openJiuwen-ai/agent-memory/pull/819) 修复合入并关闭** |
| 7 | `openJiuwen-ai/agent-memory` | [#821](https://github.com/openJiuwen-ai/agent-memory/issues/821) | Feature / 隐私治理 | 建议为 `MemoryUnit` 与 `Evolver` 增加可选「防复活墓碑（anti-resurrection tombstone）」机制，防止用户拒记/撤回内容再次落盘。 | 隐私设计提案（已在团队插件 #8 中开源参考实现） |
| 8 | `openJiuwen-ai/jiuwenswarm` | [#5951 复现跟进](https://github.com/openJiuwen-ai/jiuwenswarm/issues/5951#issuecomment-7458572876) | Bug 复现证据 | 在 `develop` 提交 `7104ef6` 上稳定复现 Git LFS 缺失视频 404 导致默认 `git clone` 失败，并补充规避命令。 | 社区复现核验 |

---

## 5. 给评委的快速复核指引

1. **核验上游合入与门禁：**点击 `openJiuwen-ai/agent-core`（`#3443`、`#3442`、`#3458`）、`openJiuwen-ai/agent-memory`（`#819`、`#840`）与 `openJiuwen-ai/agent-security`（`#260`）共计 **6 个 PR** 均可直接查看官方 `MERGED` 记录；点击 `openJiuwen-ai/agent-security#284` 可查看全部 6 项 CI 门禁全绿结果；其余 2 个 PR（`#279`、`#280`）均可直接查看 diff、单测与 CLA 状态。
2. **核验独立资产可运行（非文档空壳）：**全部 **11 件**资产均已通过审核并在 Agentic Hub 正式公开，评委可直接免登录打开第 2 节全部公开详情页；同时任选一件经同列 GitHub 仓库与 Release ZIP 离线复现，在安装有 `openjiuwen` 的 Python 3.12 环境中直接运行 `pytest` 及 `load_plugin_package` / `load_agent_group_package_bundle` 即可验证（如 `deterministic-cn-risk-and-safe-rewrite v0.2.0` 单包含 169 项 pytest + 0/160 跨域串扰 + 760 项蜕变检验；`cognitive-pulse-3d-visualizer v0.1.0` 支持离线零依赖启动 WebGL 3D 实时脉冲视图）。
3. **核验生态使用与生态贡献分工：**交付包本体内的最小侵入式 `PermissionEngine` / `FileGuard` 接入及其对照实验见[《生态使用说明》](ecosystem-report.md)；本文档汇总的 11 件公开生态资产与 17 项上游 PR/Issue 均以开源组件与社区贡献形态独立沉淀，供 openJiuwen 社区直接复用。
