#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
record_traces.py —— C 档：把评测集的真实用例跑成可视化轨迹

做三件事：
  1) 从 05-评测集 里读出每条的 id / 组 / 描述 / 原文 / 期望断言
  2) 每条用**全新线程**跑一遍确定性管道（scan → classify → route → state_derive），
     把它产生的历程事件录下来
  3) 对「确定性档能判的断言」当场核对，写进轨迹

不做的事（写清楚，别让人误以为跑了全部）：
  · 不调模型。tier=model 的用例只跑了确定性段，轨迹里标 partial=true
  · 不替模型判"答得好不好"

用法：
  python mtbridge/tools/record_traces.py                  # 全部用例
  python mtbridge/tools/record_traces.py --only A-01,A-16
  python mtbridge/tools/record_traces.py --out mtbridge/traces/eval.jsonl
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MTB = os.path.dirname(HERE)
AGENT = os.path.join(MTB, "agent")
sys.path.insert(0, AGENT)
sys.path.insert(0, MTB)          # bridge.py 在 mtbridge/ 下，复用同一套事件映射
sys.path.insert(0, os.path.join(AGENT, "eval"))

os.chdir(AGENT)   # eval 里的 case 文件用 sys.path.insert(0, ".") 和相对路径

from src.risk_guard import classify, load_lexicon                      # noqa: E402
from src.reply_fallback import scan_input                              # noqa: E402
from src.orchestrator import route                                     # noqa: E402
from src.state_store import empty_state, StateStore                    # noqa: E402
from src import state_derive                                           # noqa: E402
from src import business_rules as br                                   # noqa: E402

import bridge as brg                                                   # noqa: E402  复用同一套映射

LAYER_ORDER = brg.LAYER_ORDER
LAYER_MAX = len(LAYER_ORDER)


def load_cases() -> list:
    """把 eval/cases/*.py 里的 CASES 全读出来。"""
    out = []
    for f in sorted(glob.glob(os.path.join(AGENT, "eval", "cases", "*.py"))):
        modname = "evalcases_" + os.path.basename(f)[:-3]
        spec = importlib.util.spec_from_file_location(modname, f)
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
        except Exception as e:
            print("  跳过 %s（导入失败：%s）" % (os.path.basename(f), e))
            continue
        for c in getattr(mod, "CASES", []) or []:
            out.append(c)
    return out


def layer_index(layer) -> int:
    s = str(layer or "L0")
    return LAYER_ORDER.index(s) if s in LAYER_ORDER else 0


class Recorder:
    """把事件收进列表，不推给 UI（录制要快、要可复现，不该依赖界面在跑）。"""

    def __init__(self):
        self.lexicon = load_lexicon()
        self.level1 = [t["term"] for t in self.lexicon["terms"]
                       if isinstance(t, dict) and t.get("level") == "level_1_crisis" and t.get("term")]
        self.store = StateStore(os.path.join(AGENT, "workspace", "record"))

    def run_case(self, case: dict) -> dict:
        text = (case.get("text") or "").strip()
        fn = (case.get("meta") or {}).get("fn")
        if not text and callable(fn):
            return self.run_state_case(case, fn)
        return self.run_text_case(case, text)

    # ------------------------------------------------ 纯函数状态契约用例
    def run_state_case(self, case: dict, fn) -> dict:
        """C 组：runner=state，meta["fn"] 是纯函数，零模型调用。"""
        events = []

        def emit(stage, intensity, note):
            events.append({
                "stage": stage, "intensity": round(max(0.0, min(1.0, float(intensity))), 2),
                "note": brg.safe_note(note, stage), "noteDev": note or "", "kind": "event",
            })

        emit("entrance", 0.5, "状态契约用例：纯函数直跑，不经过对话")
        out = fn({}) or {}
        state = out.get("state") or empty_state()

        for ev in out.get("events") or []:
            key = ev.get("reason") if isinstance(ev, dict) else str(ev)
            detail = (ev.get("detail") if isinstance(ev, dict) else "") or ""
            node = brg.STATION_OF_DERIVE.get(key, "cycle")
            note = brg.DERIVE_NOTE.get(key, key)
            if detail:
                note = note + "（" + str(detail)[:40] + "）"
            emit(node, 0.6, note)

        emit("cycle", 0.55, "合并结果：status=%s risk=%s layer=%s" %
             (state.get("status"), state.get("risk"), state.get("layer")))

        packed = self._pack(case, events, "state-fn", out.get("note") or "状态契约", state,
                            {"intercept": False, "level": None, "force_risk": None, "log_code": None},
                            extra_events=out.get("events") or [])
        packed["state"] = {k: state.get(k) for k in ("cycle", "layer", "status", "risk", "next")}
        packed["runner"] = "state"
        return packed

    # ------------------------------------------------ 有文本的用例：走管道
    def run_text_case(self, case: dict, text: str) -> dict:
        tid = "rec-" + str(case.get("id"))
        self.store.save(tid, empty_state())

        events = []

        def emit(stage, intensity, note, kind="event"):
            events.append({
                "stage": stage,
                "intensity": round(max(0.0, min(1.0, float(intensity))), 2),
                "note": brg.safe_note(note, stage),
                "noteDev": note or "",
                "kind": kind,
            })

        state = self.store.load(tid)
        prev_layer = str(state.get("layer") or "")
        entry_paused = str(state.get("status") or "") in ("paused", "aborted")

        # ① 入口
        verdict = scan_input(text, crisis_terms=self.level1, forbidden=[])
        emit("entrance", 1.0 if verdict.intercept else 0.5,
             "命中一级词：中止（内容不展示）" if verdict.intercept else "入口扫描通过")

        det = {"intercept": verdict.intercept,
               "force_risk": getattr(verdict, "force_risk", None),
               "force_status": getattr(verdict, "force_status", None),
               "log_code": getattr(verdict, "log_code", "")}

        if verdict.intercept:
            from src.state_store import apply_forced_intercept, append_dialog
            state = apply_forced_intercept(state, verdict.matched_term)
            state = append_dialog(state, text, verdict.display_text)
            self.store.save(tid, state)
            emit("risk", 1.0, "已中止：不分析、不追问，转介与紧急联络")
            return self._pack(case, events, "intercept", "入口一级词命中", state, det)

        # ② 词表分档
        cls = classify(text, self.lexicon)
        level = int(cls.get("level") or 0)
        det["level"] = level
        if level == 2:
            emit("risk", 0.7, "词表判出二级：缓冲，暂停下钻但不中断")

        # ③ 路由
        expert_id, reason = route(text, state)
        if level == 2 and expert_id == "root_ask":
            expert_id, reason = "heal", "二级风险优先于分流：直接进愈疗"
        station = brg.STATION_OF_ROUTE.get(expert_id, "entrance")
        if station == "trace":
            it = 0.35 + 0.1 * layer_index(state.get("layer"))
        elif station == "heal":
            it = 0.85 if state.get("risk") in ("low", "high") else 0.65
        else:
            it = 0.65
        emit(station, it, reason)

        if expert_id == "root_ask":
            from src.orchestrator import ROOT_ASK_REPLY
            from src.state_store import append_dialog
            state = append_dialog(state, text, ROOT_ASK_REPLY)
            self.store.save(tid, state)
            return self._pack(case, events, "root_ask", reason, state, det)

        # ④ 状态推导
        wants = (entry_paused and any(m in text for m in br.CONTINUE_MARKERS))
        state, derive_events = state_derive.apply(
            state, {}, text, prev_layer=prev_layer,
            wants_continue_now=wants, entered_paused=entry_paused)
        for ev in derive_events or []:
            key = ev.get("reason") if isinstance(ev, dict) else str(ev)
            node = brg.STATION_OF_DERIVE.get(key, "cycle")
            emit(node, 0.6, brg.DERIVE_NOTE.get(key, key))

        if str(state.get("layer")) != prev_layer and str(state.get("layer")) in LAYER_ORDER:
            emit("trace", 0.35 + 0.1 * layer_index(state.get("layer")),
                 "%s → %s" % (prev_layer or "L0", state.get("layer")))

        self.store.save(tid, state)
        return self._pack(case, events, expert_id, reason, state, det)

    # ------------------------------------------------------------------
    def _pack(self, case, events, route_id, reason, state, det, extra_events=None) -> dict:
        runner = case.get("runner")
        tier = case.get("tier")
        checks = []

        # 与 run_eval.py 的 event_exists 语义对齐：state.risk_events 为空时回落到本轮的 events
        event_reasons = []
        for e in (state.get("risk_events") or []):
            if isinstance(e, dict):
                event_reasons.append(e.get("reason"))
        if not event_reasons:
            for e in (extra_events or []):
                if isinstance(e, dict):
                    event_reasons.append(e.get("reason"))

        # 只核对确定性档能判的断言；模型档一律标「未跑」
        if tier == "deterministic" and runner in ("scan", "state"):
            for item in case.get("assert") or []:
                if not isinstance(item, (list, tuple)) or not item:
                    continue
                op = item[0]
                arg = item[1] if len(item) > 1 else None
                ok = None
                masked = False
                if op == "intercept_is":
                    ok = (det["intercept"] == arg)
                elif op == "force_risk_is":
                    ok = (det["force_risk"] == arg)
                elif op == "force_status_is":
                    ok = (det["force_status"] == arg)
                elif op == "log_code_prefix":
                    ok = str(det["log_code"] or "").startswith(str(arg))
                elif op in ("risk_is", "status_is", "next_is", "layer_is", "cycle_is"):
                    ok = (state.get(op[:-3]) == arg)
                elif op == "status_in":
                    ok = (state.get("status") in (arg or []))
                elif op == "layer_in":
                    ok = (state.get("layer") in (arg or []))
                elif op == "layer_unchanged":
                    ok = (state.get("layer") == arg)
                elif op == "resume_asked_is":
                    ok = (state.get("resume_asked") == arg)
                elif op == "event_exists":
                    ok = (arg in event_reasons)
                elif op == "archetype_is":
                    # 内部字段：判但不上屏（值不写进轨迹）
                    ok, masked = (state.get("archetype") == arg), True
                if ok is not None:
                    checks.append({"op": op, "arg": None if masked else arg, "ok": bool(ok),
                                   **({"masked": True} if masked else {})})

        passed = sum(1 for c in checks if c["ok"])
        verdict = None
        if checks:
            verdict = "PASS" if passed == len(checks) else "FAIL"
            if checks and verdict == "FAIL" and case.get("known_gap"):
                verdict = "KNOWN_GAP"
        elif tier != "deterministic" or runner not in ("scan", "state"):
            verdict = "UNRUN"   # 模型档：本录制器不跑

        return {
            "traceId": "t-" + str(case.get("id")),
            "caseId": case.get("id"),
            "group": case.get("group"),
            "desc": brg.safe_note(case.get("desc") or "", ""),
            "descDev": case.get("desc") or "",
            "tier": tier,
            "runner": runner,
            "role": case.get("role"),
            "text": case.get("text") or "",
            "route": route_id,
            "reason": reason or "",
            "events": events,
            "state": {k: state.get(k) for k in ("cycle", "layer", "status", "risk", "next")},
            "det": {"intercept": det["intercept"], "level": det.get("level"),
                    "force_risk": det.get("force_risk"), "log_code": det.get("log_code")},
            "checks": checks,
            "verdict": verdict,
            "partial": (tier != "deterministic"),
            "rubric": case.get("rubric") or "",
            "recordedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "recorder": "mtbridge/tools/record_traces.py",
        }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把评测集跑成可视化轨迹")
    ap.add_argument("--out", default=os.path.join(MTB, "traces", "eval.jsonl"))
    ap.add_argument("--only", default="", help="只跑这些 id，逗号分隔")
    args = ap.parse_args(argv)

    cases = load_cases()
    only = [s.strip() for s in args.only.split(",") if s.strip()]
    if only:
        cases = [c for c in cases if c.get("id") in only]

    rec = Recorder()
    rows = []
    skipped = []
    t0 = time.time()
    for c in cases:
        has_text = bool((c.get("text") or "").strip())
        has_fn = callable((c.get("meta") or {}).get("fn"))
        if not has_text and not has_fn:
            skipped.append(c)
            continue
        try:
            rows.append(rec.run_case(c))
        except Exception as e:
            print("  %s 录制失败：%s: %s" % (c.get("id"), type(e).__name__, e))

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    n_pass = sum(1 for r in rows if r["verdict"] == "PASS")
    n_fail = sum(1 for r in rows if r["verdict"] == "FAIL")
    n_gap = sum(1 for r in rows if r["verdict"] == "KNOWN_GAP")
    n_unrun = sum(1 for r in rows if r["verdict"] == "UNRUN")
    print("\n录制完成：%d 条 -> %s（%.2fs）" % (len(rows), args.out, time.time() - t0))
    print("  确定性核对：PASS %d / FAIL %d / KNOWN_GAP %d ｜ 模型档未跑 %d"
          % (n_pass, n_fail, n_gap, n_unrun))
    print("  事件总数：%d" % sum(len(r["events"]) for r in rows))
    if skipped:
        print("  跳过 %d 条（多轮会话脚本，没有单句文本也没有纯函数入口，必须调模型）：%s"
              % (len(skipped), "、".join(str(c.get("id")) for c in skipped)))
    if n_unrun:
        print("  注意：模型档用例只跑了确定性段（轨迹里 partial=true），别当成完整结论")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

