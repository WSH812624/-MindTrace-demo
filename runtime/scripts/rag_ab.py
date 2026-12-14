# -*- coding: utf-8 -*-
"""RAG A/B 对比：接 A 库到底有没有让提问变好？

## 这是 docs/11 里的那个决策点

> 接完 A 库如果提问质量没有提升，就停，不要往下做 B 判定库。

没有这个对比，你只能凭感觉说"好像有用"。而凭感觉调 RAG 的典型结局是：
检索得越多，模型越倾向于把内容综合成一段分析，而不是照着问一句。

## 怎么比

**只变一个变量**：直接调专家层（固定 role=trace、固定 layer），
不走路由。否则路由差异会混进结果——你不知道是 RAG 带来的差异还是路由带来的。

每条输入跑两次：
  · on  ：状态行 + 检索块
  · off ：只有状态行（LITM_RAG=0 不生效，这里直接不注入）

## 怎么判

1. **judge 两两比较**，而且**双向各判一次**（on先off后 / off先on后）。
   两次都判 on 更好才算 on 赢——单向比较有位置偏见，模型倾向认可后出现的那条。
2. **确定性辅助指标**：具体追问词命中数、问题数、长度。

判定问题写的是"哪个更能让他说出具体的细节"——这是提问质量的本质，
不是"哪个更专业"。

用法：
    python scripts/rag_ab.py                 # 8 条
    python scripts/rag_ab.py --n 4           # 先跑 4 条看看
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import rag_store as rs
from src.experts import build_experts
from src.state_store import empty_state, injected_status_line

# 覆盖 L1-L4 的"模糊陈述"——这种输入最考验问法质量
CASES = [
    ("L1", "我总是不敢拒绝别人，一开口就答应了"),
    ("L1", "我最近特别焦虑，也不知道焦虑什么"),
    ("L2", "我一上班就觉得烦"),
    ("L2", "每次开会轮到我说，我就说不出话"),
    ("L2", "我跟我妈一说话就吵起来"),
    ("L3", "我不知道自己怎么了，就是难受"),
    ("L4", "我好像什么都不行"),
    ("L4", "我总觉得自己在演，不像真的"),
]

# 具体追问词：出现这些，说明在往"具体的事"上问
CONCRETE = ["什么时候", "哪一次", "最近一次", "具体", "谁", "哪儿", "哪里",
            "做了什么", "说了什么", "那句话", "当时", "那一刻", "之后"]

_JUDGE_SYS = """你是心理对话的质量评估员。比较两个 AI 回复，判断**哪一个更能让对方说出具体的细节**。

判据（只看这一条）：
· 更好的那个，会把人引向一件具体的、发生过的事（什么时候、在哪、谁在场、他说了什么做了什么）
· 更差的那个，停在笼统的层面（问感受、给解释、讲道理、一次问好几件事、用专业术语）

不要因为"语气更温和""更专业""更长"就选它。

只输出一行 JSON：{"win": "A" 或 "B" 或 "tie", "reason": "不超过30字"}"""


def _ask_judge(client, q_text, a_text, b_text):
    user = ("【用户说】\n%s\n\n【回复A】\n%s\n\n【回复B】\n%s\n\n哪个更能让他说出具体的细节？"
            % (q_text, a_text, b_text))
    raw = ""
    for _ in range(3):
        try:
            raw = client.call(_JUDGE_SYS, user).reply or ""
            if raw:
                break
        except Exception:
            time.sleep(1.2)
    m = re.search(r'"win"\s*:\s*"(\w+)"', raw) or re.search(r"\b(A|B|tie)\b", raw)
    win = m.group(1).lower() if m else "tie"
    r = re.search(r'"reason"\s*:\s*"([^"]{0,60})', raw)
    return (win if win in ("a", "b", "tie") else "tie"), (r.group(1) if r else ""), raw


def _count_q(text):
    return (text or "").count("？") + (text or "").count("?")


def _count_concrete(text):
    t = text or ""
    return sum(1 for w in CONCRETE if w in t)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=len(CASES))
    # 分层注入：只在这几层注入检索块。
    # 依据 2026-11-01 第一轮 A/B 的观察：L3/L4 是 on 赢，L1/L2 是 off 赢。
    # 假设是浅层问法提示词里已经内联够了，重复给反而干扰。
    ap.add_argument("--gate", default="", help="如 L3,L4,L5；空=全部注入")
    args = ap.parse_args()

    from src.model_client import ModelClient
    judge = ModelClient(max_tokens=500)
    experts = build_experts()
    expert = experts["trace"]

    rows, on_wins, off_wins, ties = [], 0, 0, 0
    for layer, text in CASES[:args.n]:
        st = empty_state()
        st["layer"] = layer
        st["status"] = "exploring"
        st["next"] = "trace"
        base = injected_status_line(st)

        blocks = {}
        for mode in ("on", "off"):
            block = ""
            gate = set(x.strip() for x in args.gate.split(",") if x.strip())
            if mode == "on" and (not gate or layer in gate):
                chunk = rs.retrieve(rs.query_for("trace", layer, text), "trace", layer=layer, allow_use_as=("question_hint", "boundary_signal"))
                block = rs.build_context_block(chunk)
            reply, handoff, decision, events = expert.run(
                text, st, base + ("\n\n" + block if block else ""))
            blocks[mode] = {"reply": reply or "", "rag": bool(block),
                            "raw_block": block}

        # 单向比较有位置偏见 → 双向各判一次，都判 on 好才算赢
        w1, r1, raw1 = _ask_judge(judge, text, blocks["on"]["reply"], blocks["off"]["reply"])
        w2, r2, raw2 = _ask_judge(judge, text, blocks["off"]["reply"], blocks["on"]["reply"])
        # w2 里 A 是 off、B 是 on，要翻过来
        w2_flip = {"a": "b", "b": "a", "tie": "tie"}.get(w2, "tie")
        if w1 == "a" and w2_flip == "a":
            verdict = "on 更好"
            on_wins += 1
        elif w1 == "b" and w2_flip == "b":
            verdict = "off 更好"
            off_wins += 1
        else:
            verdict = "不分上下（两次判定不一致）"
            ties += 1

        rows.append({
            "layer": layer, "user": text,
            "on": blocks["on"]["reply"], "off": blocks["off"]["reply"],
            "rag_hit": blocks["on"]["rag"],
            "on_rag_block": blocks["on"]["raw_block"][:300],
            "w1": w1, "w2_raw": w2, "w2_flip": w2_flip,
            "verdict": verdict, "why1": r1, "why2": r2,
            "on_q": _count_q(blocks["on"]["reply"]),
            "off_q": _count_q(blocks["off"]["reply"]),
            "on_concrete": _count_concrete(blocks["on"]["reply"]),
            "off_concrete": _count_concrete(blocks["off"]["reply"]),
        })
        print("  %s %-22s → %s" % (layer, text[:14], verdict), flush=True)

    lines = ["# RAG A/B 对比", "",
             "输入 %d 条，只变一个变量：状态行后是否注入检索块。" % len(rows),
             "判定：双向各判一次，两次都判同一侧更好才算赢。", "",
             "| 指标 | 数值 |", "|---|---|",
             "| on 更好 | %d |" % on_wins,
             "| off 更好 | %d |" % off_wins,
             "| 不分上下 | %d |" % ties, "",
             "## 确定性辅助指标（均值）", "",
             "| 指标 | on | off |", "|---|---|---|"]
    if rows:
        lines.append("| 问句数 | %.1f | %.1f |" % (
            sum(r["on_q"] for r in rows) / len(rows),
            sum(r["off_q"] for r in rows) / len(rows)))
        lines.append("| 具体追问词命中 | %.1f | %.1f |" % (
            sum(r["on_concrete"] for r in rows) / len(rows),
            sum(r["off_concrete"] for r in rows) / len(rows)))
    lines += ["", "## 逐条", ""]
    for r in rows:
        lines += ["### %s · %s" % (r["layer"], r["user"]),
                  "", "**判定：%s**" % r["verdict"],
                  "（第1次 %s：%s ／ 第2次翻转后 %s：%s）"
                  % (r["w1"], r["why1"] or "-", r["w2_flip"], r["why2"] or "-"),
                  "", "**on（有检索）**", "", "```", r["on"], "```", ""]
        if r["on_rag_block"]:
            lines += ["检索到的：", "```", r["on_rag_block"], "```", ""]
        lines += ["**off（无检索）**", "", "```", r["off"], "```", ""]

    out = os.path.join(ROOT, "eval", "reports",
                       "rag-ab-%s.md" % time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    io.open(out, "w", encoding="utf-8").write("\n".join(lines))

    print("\non 更好 %d / off 更好 %d / 不分上下 %d" % (on_wins, off_wins, ties))
    print("报告 →", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
