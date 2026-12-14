# 来路 MindTrace｜技术方案与部署说明

本文适用本地 01+B 交付版。MindTrace 面向个人反思，不作临床诊断。脑图只展示探索过程，不测量真实脑活动。

## 整体架构

浏览器负责对话、核对卡、认知档案和 3D 表现。Node.js 本地服务托管网页并代理 Python 桥；桥负责会话、模型配置和任务入口。总调度根据需要选择镜像、情绪支持、溯源、叙事或规划能力，不要求每轮调用所有专家。后台将用户提供的线索、候选解释和正式确认分开，写入 SQLite 会话账本并回显流程状态。需要 RAG 时，本地索引首次读取先由 openJiuwen 权限引擎检查固定只读文件。详见[生态使用说明](ecosystem-report.md)。

## 一轮怎样运行

1. 用户从一件具体经历说起，系统承接当前意图。后续阶段的线索可先收下，正式确认仍必须校验来源和状态。
2. 模型可以给出待核对解释，不能把推断记成用户原话。程序绑定展示对象和反馈；确认、纠正与撤回保留证据。
3. RAG 是知识参考，不是用户证词。安全流程可暂停普通探索；服务故障单独提示。
4. 界面展示可见回复、卡片和进度。最终交付版关闭跨会话召回和修改既有记忆；原会话记录与多会话能力保留。

初赛已有六层、多专家、本地桥和脑图。复赛完善跨轮证据和 SQLite 状态、独立部署与对照测试，新增生态 B。最终版 Windows 离线冷启和前端旧测 43/43 已验证；Docker 容器、正式评委环境连续 30 分钟和真实调用费用尚未验证。历史离线回归不能当作真正用户的完成率。

## 本机运行（已有完整源码时）

要求 Node.js 24.x、Python 3.14.x + PyYAML 6.0.3 和支持 WebGL 的浏览器。生态 B 用独立的 Python 3.12，不必安装整套 JiuwenSwarm，也无额外 npm 运行依赖。

[评委快速部署](评委版部署与回滚.md)：Windows 优先双击根目录 `双击开始演示.cmd`。以下为手动启动备用流程。

Windows PowerShell，在项目根目录执行：

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r portable\requirements.lock.txt
$env:MT_ECO_PYTHON = "C:\实际路径\Python312\python.exe"
.\portable\start.cmd --demo --web-port 52880 --bridge-port 52881
```

Linux：用 Python 3.14 创建项目虚拟环境并安装相同锁定依赖；执行 `sh portable/start.sh --demo --web-port 52880 --bridge-port 52881`。端口占用时可选其他两个空闲端口，不终止其他服务。

打开 `http://127.0.0.1:52880/mind.html`，在页面模型设置填写自己的 Kimi Highspeed Key。Key 不进文档或源码。先用虚构事件体验，再自然确认或纠正一项解释。演示档默认开启 B、关闭原文诊断、不设模型请求次数上限；普通档默认关闭 B。无 Key 可用 `--demo --smoke` 离线检查网页和桥接，命令不会调用模型。健康路径 `/api/mine/bridge-health?eco=1` 的 `not_checked` 不算失败；首次实际走 RAG 后检查 `active` 和允许计数。

127.0.0.1 仅供本机体验，不能作为对评委的在线网址。本仓已包含启动文件。首次下载后仍需按本文准备运行环境。
