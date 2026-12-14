# 来路 MindTrace

心知队的六层认知溯源 DEMO：沿一段具体经历梳理线索，区分用户原话与助手推断，展示探索进度。用于个人反思，不作临床诊断。

这是 **01+B 可运行源码初版**。从新目录运行，不用已有会话、真实日志、数据库或私有配置。当前未发布在线体验地址。

1. 安装 Node.js 24、Python 3.14；演示档另需独立 Python 3.12。用主 Python 在项目里建立虚拟环境并按 `portable/requirements.lock.txt` 安装 PyYAML。
2. 在 Windows 运行 `portable\start.cmd --demo`，在 Linux 运行 `sh portable/start.sh --demo`。若不能自动发现 Python 3.12，设置 `MT_ECO_PYTHON`。打开 `http://127.0.0.1:50980/mind.html`。
3. 页面检查不需要凭据，真聊天需在网页中自填兼容模型服务的 API Key。演示档开启 B、关闭原文诊断，默认累计 12 次模型请求。本版未将 Key 或真实用户记录写入源码。

- [技术方案与详细部署](docs/technical-and-deployment.md)
- [生态使用、测试证据与第三方来源](docs/ecosystem-report.md)
- [第三方许可与署名边界](THIRD_PARTY/内容与许可证边界.md)
- [生态 B 权限模块](portable/eco/README.md)

项目自研代码采用 [Apache-2.0](LICENSE)。第三方代码与两份脑网格保留各自的许可证，不因本仓许可而改变。Docker 和评委干净 Windows 环境未验收。
