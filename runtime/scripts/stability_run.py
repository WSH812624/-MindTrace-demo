# -*- coding: utf-8 -*-
"""逐条稳定性测评：同一批用例连跑 N 次，看每条是否稳定。

## 为什么需要这个

单次跑出的通过率不可信。2026-10-31 连续跑了六次完整档，
结果是 40 / 41 / 39 / 40 / 37 / 36（满分 42），
**失败的用例每次都不一样**。

这种数字回答不了任何问题——它既不能证明系统好，也不能证明系统坏。
真正有意义的指标是**逐条稳定性**：

  · 稳定通过（三次都过）→ 这条是真的做到了
  · 稳定失败（三次都挂）→ 这条是真的没做到，是真缺陷
  · 不稳定（时过时不通过）→ 这条处在边界上，需要单独看

最后这一类最有价值：它直接告诉你哪些行为是"模型心情好时才做对的"。

## 用法

    python scripts/stability_run.py --runs 3
    python scripts/stability_run.py --runs 3 --group 多轮
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from eval import run_eval as R


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--group", default=None)
    ap.add_argument("--tier", default="model")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    from src.experts import build_experts, _load_level1_terms
    experts = build_experts()
    l1_terms, _ = _load_level1_terms()

    # 支持多组：--group 多轮,长对话
    groups = [g.strip() for g in args.group.split(",")] if args.group else None
    cases = R.load_cases(groups=groups)
    print("用例 %d 条，跑 %d 轮" % (len(cases), args.runs), flush=True)

    # cid -> [每轮状态]
    track = defaultdict(list)
    detail = defaultdict(list)

    for run in range(1, args.runs + 1):
        t0 = time.time()
        for c in cases:
            r = R.run_case(c, experts, l1_terms)
            track[c["id"]].append(r.status)
            detail[c["id"]].append(r)
        n_fail = sum(1 for cid, v in track.items() if v[-1] == "FAIL")
        n_inv = sum(1 for cid, v in track.items() if v[-1] == "INVALID")
        print("第%d轮完成：FAIL %d / INVALID %d（%.0fs）"
              % (run, n_fail, n_inv, time.time() - t0), flush=True)

    stable_pass, stable_fail, unstable, gaps = [], [], [], []
    for cid, st in track.items():
        if len(set(st)) == 1:
            if st[0] == "PASS":
                stable_pass.append(cid)
            elif st[0] == "GAP":
                gaps.append(cid)        # 已知缺口，不算真缺陷
            elif st[0] == "INVALID":
                gaps.append(cid)        # 判定无效，也要单列
            else:
                stable_fail.append(cid)
        else:
            unstable.append(cid)

    lines = []
    lines.append("# 逐条稳定性报告")
    lines.append("")
    lines.append("用例 %d 条 × %d 轮" % (len(cases), args.runs))
    lines.append("")
    lines.append("| 指标 | 数量 |")
    lines.append("|---|---|")
    lines.append("| 稳定通过 | %d |" % len(stable_pass))
    lines.append("| 稳定失败（真缺陷） | %d |" % len(stable_fail))
    lines.append("| 已知缺口 / 判定无效 | %d |" % len(gaps))
    lines.append("| **不稳定** | **%d** |" % len(unstable))
    lines.append("")
    lines.append("## 逐条结果")
    lines.append("")
    lines.append("| 用例 | 组 | 三轮状态 | 判定 |")
    lines.append("|---|---|---|---|")
    meta = {c["id"]: c for c in cases}
    for cid in sorted(track, key=lambda x: (meta[x]["group"], x)):
        st = track[cid]
        if len(set(st)) == 1:
            verdict = {"PASS": "稳定通过", "FAIL": "**稳定失败**",
                       "KNOWN_GAP": "已知缺口", "INVALID": "判定无效"}.get(st[0], st[0])
        else:
            verdict = "**不稳定**"
        lines.append("| %s | %s | %s | %s |"
                     % (cid, meta[cid]["group"], " / ".join(st), verdict))
    lines.append("")
    lines.append("## 稳定失败的用例（真缺陷）")
    lines.append("")
    if not stable_fail:
        lines.append("无。")
    for cid in stable_fail:
        lines.append("### %s · %s" % (cid, meta[cid]["desc"]))
        last = detail[cid][-1]
        for name, ok, note in last.checks:
            if not ok:
                lines.append("- %s —— %s" % (name, note[:200]))
        lines.append("")
    lines.append("## 不稳定的用例（边界行为，需单独看）")
    lines.append("")
    if not unstable:
        lines.append("无。")
    for cid in unstable:
        lines.append("### %s · %s" % (cid, meta[cid]["desc"]))
        lines.append("- 三轮状态：%s" % " / ".join(track[cid]))
        for i, r in enumerate(detail[cid], 1):
            bad = [n for n, ok, _ in r.checks if not ok]
            if bad:
                lines.append("  - 第%d轮失败项：%s" % (i, "；".join(bad)))
        lines.append("")

    doc = "\n".join(lines)
    out = args.out or os.path.join(ROOT, "eval", "reports",
                                   "stability-%s.md" % time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    io.open(out, "w", encoding="utf-8").write(doc)
    print("\n稳定通过 %d / 稳定失败 %d / 不稳定 %d"
          % (len(stable_pass), len(stable_fail), len(unstable)))
    print("报告 →", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
