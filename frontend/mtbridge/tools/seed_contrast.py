#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
seed_contrast.py —— 给纵向对照面板造一份**示例数据**（仅用于看界面效果）

为什么要这个：`record_reaction()` 只有拿到 handoff 才会写，
而 handoff 要调模型。没 key 时对照面板永远是空的，看不出功能。

注意 这里的三条采样是**编的**，界面上必须标「示例数据」。
    你自己真实使用（live 模式）时，采样会由溯源师的 handoff 自动写入。

用法：
  python mtbridge/tools/seed_contrast.py                   # 写进线程 demo-contrast
  python mtbridge/tools/seed_contrast.py --thread 我的实验
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
MTB = os.path.dirname(HERE)
AGENT = os.path.join(MTB, "agent")
sys.path.insert(0, AGENT)

from src.state_store import empty_state, StateStore            # noqa: E402
from src.longitudinal import record_reaction                   # noqa: E402

# 同一情境 × 三个时期（这就是"从前 vs 现在"能成立的最小材料）
SAMPLES = [
    # trigger, reaction, layer4(当时脑子里那句), period
    ("项目汇报", "汇报前一天通宵改 PPT，讲的时候手一直在抖", "我会被看出准备不足", "去年"),
    ("项目汇报", "临到汇报就请假，说自己身体不舒服", "反正讲了也是被挑错", "上个月"),
    ("项目汇报", "提前两天准备，讲完主动问了反馈", "这次我想知道哪里还能更好", "前几天"),
    ("拒绝同事", "答应下来了，然后自己加班到十一点", "拒绝了他会不会觉得我不合群", "去年"),
    ("拒绝同事", "说这次排不开，把手上的事列给他看了", "", "上周"),
]

# 一条未确认的采样：用来验证"只用 confirmed"这条纪律真的生效
UNCONFIRMED = ("开会点名", "被点名就低头，假装在记笔记", "去年")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thread", default="demo-contrast")
    ap.add_argument("--dir", default=os.path.join(AGENT, "workspace", "sessions"))
    args = ap.parse_args(argv)

    store = StateStore(args.dir)
    state = empty_state()

    for trigger, reaction, layer4, period in SAMPLES:
        state = record_reaction(state, trigger=trigger, reaction=reaction,
                                layer4=layer4, period=period, confirmed=True)

    trig, rea, period = UNCONFIRMED
    state = record_reaction(state, trigger=trig, reaction=rea, period=period, confirmed=False)

    store.save(args.thread, state)

    log = state.get("reaction_log") or []
    print("已写入线程 %r，共 %d 条采样（其中 %d 条未确认）"
          % (args.thread, len(log), sum(1 for r in log if not r.get("confirmed"))))
    for r in log:
        print("  [%s] %-8s %s%s" % (
            "已确认" if r.get("confirmed") else "未确认",
            r.get("period") or "时间不详",
            r.get("reaction"),
            "  ← 脑子里那句：%s" % r.get("layer4") if r.get("layer4") else ""))
    print("\n界面地址（带 thread 参数才能对上这份数据）：")
    print("  http://127.0.0.1:8134/mine/?config=./config/mindtrace.json"
          "&bridge=http://127.0.0.1:8170&thread=%s" % args.thread)
    print("\n注意：这些是示例数据，界面上会标出来。真实使用请走 live 模式让 handoff 自动写入。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

