# 来路 MindTrace · 01+B 决赛交付版

用于个人反思的六层认知溯源 DEMO，不作临床诊断。  
遵循赛事「作品包不放代码文件、全部源码与可运行包统一托管至 GitHub」要求，本仓库集中托管完整源码、文档及 Windows 一键便携体验包。

## 给评委：方式一 · Windows 便携体验包（推荐，免配环境）

直接前往正式发布页 **[GitHub Release · `v1.0.0-finals`](https://github.com/WSH812624/-MindTrace-demo/releases/tag/v1.0.0-finals)** 下载：
- 便携体验包：**[`MindTrace-Finals-Windows-x64.zip`](https://github.com/WSH812624/-MindTrace-demo/releases/download/v1.0.0-finals/MindTrace-Finals-Windows-x64.zip)**（138 MB，内置 Node.js 24、Python 3.14、Python 3.12 与 PyYAML 6.0.3，无需另装任何运行环境或 Docker）
- 校验文件：**[`SHA256.txt`](https://github.com/WSH812624/-MindTrace-demo/releases/download/v1.0.0-finals/SHA256.txt)**（SHA-256 `5229fbccafa8363327c531048669fd785c3df17a78498d8ea14235fd755730d2`）

1. **完整解压**到一个短的、本机可写的新目录（如 `C:\MT`），不要在压缩包预览窗口里点脚本。
2. 进入解压后的 `MindTrace` 目录，**双击「双击开始演示.cmd」**，保持黑色启动窗口开启，等待浏览器自动进入体验页（未自动打开时复制窗口中的本机 `url`）。
3. **只看页面与离线自检不需要 Key**；体验真实对话时，在页面「模型设置」填入自己的 Moonshot 中国站 **Kimi K3.1 Pro Highspeed** 密钥并点击「应用设置」。

## 给评委：方式二 · 源码快照手动部署 / Docker 运行

[下载 2026-12-22 决赛修订核心源码快照（`cda08d0` / `v1.0.0-finals`）](https://codeload.github.com/WSH812624/-MindTrace-demo/zip/cda08d08bff194ac5a16cdd279d7f5897ace287d) 或 [最新 `main` 源码 ZIP](https://github.com/WSH812624/-MindTrace-demo/archive/refs/heads/main.zip)（仅含源码，不含便携运行时）。

1. 完整解压 ZIP 到新的本地目录，不要在压缩包预览里点脚本。
2. 确认已装 [Node.js 24.x](https://nodejs.org/en/download) 和 [Python 3.14](https://www.python.org/downloads/windows/)，另装一个 [Python 3.12](https://www.python.org/downloads/release/python-31210/) 供生态 B 使用。安装到当前用户即可；正常发现 Node 和 Python 时不需要再装 npm 包，也不需要单独运行 pip。
3. **双击「双击开始演示.cmd」**（请勿用「01-启动稳定版」替代评委入口）；或使用仓库内 `Dockerfile` / `Dockerfile.eco`（已内置 `MT_WEB_HOST=0.0.0.0` 与 `EXPOSE 50980`，支持 `docker run --rm -p 127.0.0.1:50980:50980 <镜像>`）。
4. 页面「模型设置」使用 Moonshot 中国站 **Kimi K3.1 Pro Highspeed**（主对话走 `/anthropic/v1/messages`，辅助结构化抽取/核验共用同一密钥走 `/v1/chat/completions`），不接受非 ASCII / 空白字符密钥，不声称支持其他模型；详见[部署说明](docs/评委版部署与回滚.md)。

## 这版的默认行为

- **不设模型请求次数上限**，不是 12 次请求，也不是 12 轮聊天。供应商自己的余额/限流照常生效。
- **可以新建、查看和切换会话，且安全风控与右侧个人记忆列表均按会话隔离。** 原会话触发高风险拦截后跨重启持续保留（网络超时时左下角「模型设置」会自动展开并提示「恢复连接」，仅在后端空闲后允许恢复，不清除安全状态），新会话不受污染；同机仍可切回旧会话（风控/记忆列表隔离≠隐私隔离），多人体验建议使用虚构案例。新会话不读取旧会话记忆，编辑既有记忆仍关闭。
- 关闭原文诊断，开启生态 B。启动时实际加载原 RAG 索引；只有健康状态 `active` 且有正式放行才算 B 生效，`degraded` 是原库降级，不算通过。没有对话内容、Key 或模型调用参与自检。
- 核心业务源码（提交 `cda08d0`）与 Release [`v1.0.0-finals`](https://github.com/WSH812624/-MindTrace-demo/releases/tag/v1.0.0-finals) 中的 Windows 便携包 `MindTrace-Finals-Windows-x64.zip`（SHA-256 `5229fbcc...`）完全一致；真实模型在线长跑与全新物理机体验以实际现场验收为准。

## 配套文档索引

- [系统架构设计](docs/architecture.md)
- [技术方案与详细部署](docs/technical-and-deployment.md)
- [生态使用与第三方来源](docs/ecosystem-report.md)
- [生态贡献说明（11 件 Hub 公开资产 + 9 个上游 PR / 6 个已合入）](docs/ecosystem-contributions.md)
- [评委版部署与回滚](docs/评委版部署与回滚.md)
- [第三方许可与署名边界](THIRD_PARTY/内容与许可证边界.md)
- [生态 B 权限模块](portable/eco/README.md)

项目自研代码采用 [Apache-2.0](LICENSE)。
