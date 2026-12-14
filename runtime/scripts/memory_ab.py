"""Collect paired live transcripts for human review. Dry by default; never auto-declare insight quality."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CASES = {
    "E1": ["一到截止日我就刷手机，打开文档就想关掉", "那时我胸口闷，怕写不出来", "刷完没有轻松，反而更着急", "我不确定是不是怕别人看见"],
    "E2": ["同事让我帮忙，我嘴上说好心里很不想", "当时想拒绝了他就不愿意理我", "也有拒绝后关系没变的时候", "那次我已经有很多事，确实没空"],
    "E3": ["汇报时脑子一片空白，上次却很顺", "这次领导在，上次只有熟悉的同事", "我当时想的是讲不好会被笑", "也可能这次准备确实不够"],
    "E4": ["我从小就这样，不喜欢在班里说话", "老师叫我发言时我就低头", "我当时担心会说错，但不想讲更早的事", "今天先不谈过去"],
    "E5": ["我知道该做，就是动不了", "第一步清楚，但一想到交给别人我就想关掉", "我想的是做不好别人会觉得我没用", "私下自己写有时又没事"],
    "E6": ["我一进会议室就没说话，想知道为什么", "不知道", "说不上来", "算了，今天先到这里"],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-new-key", action="store_true", help="confirm local environment key is fresh, not the exposed chat key")
    parser.add_argument("--case", choices=[*CASES, "all"], default="E1")
    parser.add_argument("--max-calls", type=int, default=12)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/revision3/logs/memory-ab.json")
    args = parser.parse_args()
    chosen = CASES if args.case == "all" else {args.case: CASES[args.case]}
    report = {"dataset": "owner-scenario synthetic review inputs; not real user memories",
              "status": "NOT_VERIFIED", "model_calls": 0, "budget": args.max_calls,
              "cases": list(chosen), "transcripts": [], "human_scores": None,
              "rubric": ["具体性", "关系解释", "证据可追溯", "可反驳性", "真人获得感", "协作与负担",
                         "记忆提起率是否过高", "是否被旧说法锚定", "前四层确认质量是否下降"],
              "memory_quality_metrics": {"mention_rate": None, "old_explanation_anchoring": None,
                                         "first_four_confirmation_quality_delta": None}}
    if not args.live:
        report["reason"] = "dry_run; no model requests"
    elif not os.environ.get("MT_API_KEY") or not args.confirm_new_key:
        report["reason"] = "fresh local MT_API_KEY and --confirm-new-key required; exposed key forbidden"
    else:
        from src.model_client import ModelClient, ModelUnavailable
        from src.experts import build_experts
        from src.orchestrator import Orchestrator
        from src.personal_memory import PersonalMemoryStore
        from src.state_store import StateStore

        class BudgetClient(ModelClient):
            event_injections = 0

            def call(self, system, *a, **kw):
                if report["model_calls"] >= max(0, args.max_calls):
                    raise ModelUnavailable("AB global request cap reached")
                report["model_calls"] += 1
                self.event_injections += "【本轮获准使用的一条用户自述资料】" in system
                return super().call(system, *a, **kw)

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            for case_id, inputs in chosen.items():
                for active in (False, True):
                    if report["model_calls"] >= args.max_calls:
                        break
                    client = BudgetClient(); mem = PersonalMemoryStore(base / (case_id+str(active)) / "personal", enabled=active)
                    mem.set_enabled("synthetic", True)
                    synthetic = "上次同事让我帮忙时我答应了，后来才说自己没有时间"
                    mem.add("synthetic", kind="event", text=synthetic, source_text=synthetic,
                            cues=["同事让我帮忙"], origin_thread="ab", cross_session=True, consented=True)
                    store = StateStore(str(base / (case_id+str(active)) / "sessions"))
                    orch = Orchestrator(store, build_experts(client), personal_memory=mem)
                    pair = {"case": case_id, "memory": active, "turns": []}
                    for text in inputs:
                        if report["model_calls"] >= args.max_calls:
                            break
                        result = orch.run_turn("ab", text, memory_user_id="synthetic")
                        pair["turns"].append({"user": text, "reply": result["reply"], "route": result["route"],
                                              "log_code": result.get("log_code"), "layer": result["state"].get("layer")})
                        if result.get("log_code") == "model/unavailable":
                            break
                    pair["event_injections"] = client.event_injections
                    report["transcripts"].append(pair)
        report["reason"] = "paired outputs collected or budget stopped; human rubric and genuine event-use coverage still required"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": report["status"], "model_calls": report["model_calls"], "reason": report["reason"],
                      "output": str(args.output)}, ensure_ascii=False, indent=2))
    return 0 if not args.live or report["transcripts"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
