# MindTrace 01 · 生态 B：RAG 只读白名单

- 主程序仍是 Node 24、Python 3.14 和原 SQLite。辅助进程只对固定 RAG 读取作一次官方 PermissionEngine＋文件守卫判断，不收知识内容、用户原话和 Key，不发网络请求。
- MT_ECO_MODULE：普通档默认 off；--demo 默认 rag_guard；明确设 off 可关闭演示档的 B。旧 LITM_RAG、诊断、原文诊断、模型、请求数开关均未改。MT_ECO_PYTHON：Python 3.12 绝对路径；未设置时尝试 PATH 的 python3.12（Windows 也可用 py -3.12）。
- 唯一包根相对白名单：runtime/data/rag_chunks.jsonl。Windows 路径经本机规范化，统一比较相对键。只有官方允许且路径匹配才记 SDK 放行。对唯一原库，ASK、默认、引擎关闭、结果不明、不符、不可用、超时、崩溃均降级原路径，不弹窗。明确不在白名单的文件照样拒绝。索引热态无 SDK 调用。
- /api/mine/bridge-health?eco=1 可查询；开启时默认健康页也显示 ecosystem.ragGuard。not_checked 不算 SDK 已生效；实际加载后看 active、allowed，或 degraded / denied。降级只记原因码，不记输入、回复、路径参数或 Key。
- 原封官方 openjiuwen 0.1.22 wheel，SHA-256 57ae5b77fae757d1ef7091a6e0dccc460a265bdfc457bc8320a3ee0f7b9ec9ea，Apache 2.0；PyYAML 6.0.3 辅助 ZIP 保留纯 Python 原文件及原许可证。仅在独立解释器 -I -S 中加载，不跑 pip、不启整套 Swarm。
- Windows 试用仅在新解压目录：先设 MT_ECO_PYTHON 指向现成 Python 3.12，再执行 portable\start.cmd --demo --web-port 52880 --bridge-port 52881。普通档去掉 --demo。不要连接已有试用页、不要复用原会话数据。
- Linux / Docker：保留原 Dockerfile；Dockerfile.eco 复制独立 Python 3.12，不带旧 SQLite、日志、会话或 Key。命令 docker build -f Dockerfile.eco -t mindtrace-eco-b . 。实际验收状态见报告。
- 回滚：禁用本批开关，或停新副本直接启动未动过的原 01。无原库迁移、无删除，也不把候选数据倒回旧库。
