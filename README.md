# 来路 MindTrace · 01+B Windows 评委演示候选

用于个人反思的六层认知溯源 DEMO，不作临床诊断。

## 给评委：打开本地网页

[下载最新 01+B 源码快照（main 分支）](https://github.com/WSH812624/-MindTrace-demo/archive/refs/heads/main.zip)。这是源码 ZIP，不是自带 Node.js 和 Python 的 Windows 便携包。

1. 完整解压 ZIP 到新的本地目录，不要在压缩包预览里点脚本。
2. 确认已装 [Node.js 24.x](https://nodejs.org/en/download) 和 [Python 3.14](https://www.python.org/downloads/windows/)，另装一个 [Python 3.12](https://www.python.org/downloads/release/python-31210/) 供生态 B 使用。安装到当前用户即可；正常发现 Node 和 Python 时不需要再装 npm 包，也不需要单独运行 pip。
3. **双击「双击开始演示.cmd」。** 保持黑色窗口开启。它校验整包、在本包内准备 Python 依赖，自动选择两个空闲的本机端口，等健康检查通过后打开默认浏览器。若浏览器未自动打开，复制窗口 JSON 的 `url`。请勿用「01-启动稳定版」替代评委入口。
4. 页面能打开不需要 Key。做真实对话时，在页面模型设置填写自己的 **Kimi K3.1 Pro Highspeed** Key。本版使用 Moonshot 中国站 Kimi K3.1 Pro Highspeed（主对话走 `/anthropic/v1/messages`，辅助结构化抽取/核验共用同一密钥走 `/v1/chat/completions`），不接受非 ASCII / 空白字符密钥，不声称支持其他模型；详见[部署说明](docs/评委版部署与回滚.md)。

## 这版的默认行为

- **不设模型请求次数上限**，不是 12 次请求，也不是 12 轮聊天。供应商自己的余额/限流照常生效。
- **可以新建、查看和切换会话，且安全风控与右侧个人记忆列表均按会话隔离。** 原会话触发高风险拦截后跨重启持续保留（网络超时时左下角「模型设置」会自动展开并提示「恢复连接」，仅在后端空闲后允许恢复，不清除安全状态），新会话不受污染；同机仍可切回旧会话（风控/记忆列表隔离≠隐私隔离），多人体验建议使用虚构案例。新会话不读取旧会话记忆，编辑既有记忆仍关闭。
- 关闭原文诊断，开启生态 B。启动时实际加载原 RAG 索引；只有健康状态 `active` 且有正式放行才算 B 生效，`degraded` 是原库降级，不算通过。没有对话内容、Key 或模型调用参与自检。`Dockerfile` / `Dockerfile.eco` 已内置 `MT_WEB_HOST=0.0.0.0` 与 `EXPOSE 50980`，支持 `docker run --rm -p 127.0.0.1:50980:50980`。
- 本版（2026-12-22 决赛修订）核心源码与随材料分发的 Windows 便携包 `5229fbcc...` 保持一致；真实模型在线长跑与全新物理机体验以实际现场验收为准。

- [系统架构设计](docs/architecture.md)
- [技术方案与详细部署](docs/technical-and-deployment.md)
- [生态使用与第三方来源](docs/ecosystem-report.md)
- [评委版部署与回滚](docs/评委版部署与回滚.md)
- [第三方许可与署名边界](THIRD_PARTY/内容与许可证边界.md)
- [生态 B 权限模块](portable/eco/README.md)

项目自研代码采用 [Apache-2.0](LICENSE)。
