# 来路 MindTrace｜生态使用说明

项目仓库：[WSH812624/-MindTrace-demo](https://github.com/WSH812624/-MindTrace-demo)。本文验收数据对应本地 01+B 交付版（SHA-256 `4c7a0700eb07920a08c7774ab2459bc2f7976bec03c28025d801c64eb8448e45`），不是公开仓下载后的验收。

## 交付版实际使用的 openJiuwen 能力

交付版在本地 RAG 索引首次加载前，使用 [openJiuwen agent-core 0.1.22](https://github.com/openJiuwen-ai/agent-core) 的 PermissionEngine、FileGuard 和文件工具规格，裁定固定知识文件的只读权限。对话编排、证据确认、安全流程和六层状态仍是团队自研；权限组件不生成答案，不管理会话，不修改或重排知识库，也不是完整系统沙箱。

调用链：首次需要 RAG → `runtime/src/rag_store.py` → `runtime/src/eco_rag_gate.py` 规范化包根相对路径 → 独立 Python 3.12 进程 `portable/eco/permission_worker.py` → 真实的官方权限引擎 → 允许、拒绝或降级 → 原知识索引。白名单为 `runtime/data/rag_chunks.jsonl`，明确越界则拒绝；只有对这一个原库，在组件关闭、超时或无法裁定时才降级并记原因。辅助进程不联网、不接收用户原话、知识正文、提示词或 Key。热态不重新启动进程。普通档默认关，演示档默认开。健康页 `/api/mine/bridge-health?eco=1` 的 `not_checked` 或降级不算官方放行，须用实际读取后的 `active` 与放行计数核验。

## 接入前后对照

- Windows/Linux 离线验证原库仍是 92 条；官方允许清单内路径，拒绝清单外路径。历史 Windows 试用见到允许 1 次、降级 0 次。
- 原 01、B 关闭、B 开启各跑 200 场离线测试，均为 152 通过、23 失败、25 未到达；1,600 轮可见回复、灯态、账本语义无差异。这是 B 母版对照，不是最终包重跑 200 场。
- Linux 冷加载中位数约 1.5 ms → 353.4 ms（每档 7 次），多一个独立 Python 和约 9.05 MiB 部件。不是对话延迟或模型成本，热态不再开进程。最终版 Windows 前端离线旧测 43/43。Docker 容器和评委环境未验证；本轮真模型调用为 0。

## 研发工具，非交付版依赖

| 能力 | 实际用途及证据 |
|---|---|
| `jiuwen-dev` + [JiuwenSwarm](https://github.com/openJiuwen-ai/jiuwenswarm) 0.2.9 | 用官方工作流拆成先检查、再验证；2026-12-04 离线替身跑出两段回执和 8 条进度事件，0 次付费调用。不宣称已完成多专家真实模型协作。 |
| [DeepSearch](https://github.com/openJiuwen-ai/deepsearch) 片段匹配 | 隔离运行 `classify_and_match` 定位引文，发现字面匹配可能命中否定句，不当作语义支持；未使用完整流水线，也不是已运行的 Skill。 |
| agent-core QueryRewriter | 在上游固定版本做口语查询改写对照：历史 4 次真实改写当轮 0 采用，离线复播未证实整体提升，未合并。 |

LangWatch、rank_bm25 和 AI 辅助评审只是研发方法，不算 openJiuwen Skill。交付版未接检查点恢复、卷宗工具或 52180；生态贡献另交，不将使用等同于贡献。

## 旧脑图：复用、参考与自研

| 分类 | 实际内容 |
|---|---|
| 直接复用：网格 | 左右半球 `lh.pial.obj`、`rh.pial.obj` 来自 Anderson M. Winkler / Brainder 的 [Brain for Blender](https://brainder.org/research/brain-for-blender/)，经 [NeuroSphere](https://github.com/digin1/brain-threejs/blob/main/README.md#data-attribution-and-licenses) 分发。仅作为三维外壳，非自建模型，也非用户脑活动测量。按 [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/) 署名。 |
| 直接复用：渲染库 | [Three.js r160](https://github.com/mrdoob/three.js/tree/r160) 的 11 个库文件负责 WebGL、轨道控制、OBJ 加载和后处理，保留 MIT。 |
| 参考并改造：活动传播 | `frontend/mine/js/engine.js` 注明参考上游 `RegionalActivity` 思路；MindTrace 改成配置驱动并输出连线脉冲事件，保留上游代码 MIT 署名。不能把整个旧脑图说成上游代码，也不能说所有代码均从零写。 |
| 团队自研：业务可视化 | 对话事件接入、六层进度与语义亮灯、路径时间线、证据展示及联动不是上游提供。代表实现包括 `bridge.js`、`path-timeline.js`、`evidence.js` 和 `shared/semantic-lighting.mjs`。 |

两份 OBJ 统一成 LF 后与上游大小和 Git blob SHA-1 一致。左：10,822,439 字节 / `3f2406489d55c068b0a0ea0879112f8de027a15b`；右：10,725,544 字节 / `61d8a56e4cb9fcb36a25dd6d776b50f80fba72f4`。未发现网格内容变更。

PyYAML 6.0.3 保留 MIT；openJiuwen agent-core 保留 Apache 2.0；运行环境为 Node.js、CPython、SQLite，模型是外部 Kimi API。各组件许可单独标注。赛事 30% 计算口径未核实，本说明不宣称达标。
