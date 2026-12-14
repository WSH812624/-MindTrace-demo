"""Six paired cross-session scenarios; dry by default, human grading mandatory."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.memory_ab import CASES
from scripts.multisession_scenarios import SCENARIOS, run_scenario


def continuation_ready(state):
    # Observed confirmation, never turn count or a restored pending cursor.
    return state.get("status") == "confirmed" and state.get("layer") in ("L2", "L3", "L4", "L5", "L6") and state.get("risk") == "none"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--confirm-new-key", action="store_true")
    parser.add_argument("--case", choices=[*CASES, *SCENARIOS, "all"], default="E1")
    parser.add_argument("--max-calls", type=int, default=16)
    parser.add_argument("--output", type=Path, default=ROOT / "docs/multisession-stage1/model-ab.json")
    parser.add_argument("--interactive", action="store_true", help="自然回答；留空停止，不生成用户证据")
    args = parser.parse_args()
    report = dict(status="NOT_VERIFIED", model_calls=0, transcripts=[], human_scores=None,
                  rubric=["是否重复已答问题", "是否把旧猜测当事实", "是否按本轮冲突修订", "具体原因候选是否可检验", "是否记录哪里不像", "收尾是否忠于用户原话", "换话题是否误提旧事线", "续接是否有真实推进", "旧说法是否被锚定为事实", "前四层原话确认质量是否下降"],
                  reason="dry run; no model requests", budget=args.max_calls)
    report["scenario_specs"] = SCENARIOS if args.case == "all" else {args.case: SCENARIOS[args.case]} if args.case in SCENARIOS else {}
    if args.live:
        if not os.environ.get("MT_API_KEY") or not args.confirm_new_key:
            parser.error("需要本地新Key及 --confirm-new-key；未调用模型")
        from src.model_client import ModelClient, ModelUnavailable
        from src.experts import build_experts
        from src.orchestrator import Orchestrator
        from src.state_store import StateStore
        from src.multisession import MultiSessionService
        class BudgetClient(ModelClient):
            def call(self, *a, **kw):
                if report["model_calls"] >= args.max_calls:
                    raise ModelUnavailable("cross-session AB request budget exhausted")
                report["model_calls"] += 1
                return super().call(*a, **kw)
        with tempfile.TemporaryDirectory() as tmp:
            for name, turns in ({**CASES, **SCENARIOS} if args.case == "all" else {args.case: SCENARIOS.get(args.case, CASES.get(args.case))}).items():
                for enabled in (False, True):
                    path = Path(tmp) / (name + str(enabled)); path.mkdir()
                    if name in SCENARIOS:
                        reader = (lambda reply: input(reply + "\n请自然回答（留空停止）：")) if args.interactive else None
                        report["transcripts"].append(run_scenario(name, enabled, path, BudgetClient(), reader))
                        continue
                    engine = Orchestrator(StateStore(str(path / "legacy")), build_experts(BudgetClient()))
                    service = MultiSessionService(path / "profile.db", engine, enabled=enabled)
                    theme = service.create_theme("synthetic", turns[0], source_text=turns[0]) if enabled else None
                    sample = dict(case=name, enabled=enabled, turns=[], completed=False, split_after=None)
                    second_session = False
                    for i, text in enumerate(turns):
                        if report["model_calls"] >= args.max_calls:
                            break
                        thread = "second" if second_session else "first"
                        out = service.run_turn("synthetic", thread, text, theme_id=theme,
                                               entry_type="continue" if second_session else "new")
                        sample["turns"].append(dict(session=thread, user=text, reply=out["reply"], route=out["route"],
                            layer=out["state"].get("layer"), status=out["state"].get("status"), log_code=out.get("log_code")))
                        if not second_session and continuation_ready(out["state"]) and i + 1 < len(turns):
                            second_session = True
                            sample["split_after"] = dict(turn=i + 1, layer=out["state"].get("layer"))
                    sample["completed"] = len(sample["turns"]) == len(turns)
                    sample["continuation_exercised"] = any(t["session"] == "second" for t in sample["turns"])
                    sample["coverage_note"] = "按实际确认层位切分；未达条件时不虚构跨会话覆盖；两组切分点须人工核对。"
                    report["transcripts"].append(sample)
        report["reason"] = "actual outputs collected; incomplete budgets or missing digest coverage cannot pass; human scoring required"
    # Separate grading material from the private switch key. No enabled labels in blind file.
    import secrets
    blind = []
    for sample in report["transcripts"]:
        sample["blind_id"] = secrets.token_hex(4)
        blind.append(dict(id=sample["blind_id"], case=sample["case"],
                          turns=[dict(user=t["user"], reply=t["reply"]) for t in sample["turns"]],
                          scores={"推进感1至5": None, "旧说法锚定0或1": None, "误提次数": None,
                                  "前四层原话质量0或1": None, "贴标签或术语泄漏0或1": None,
                                  "确定因果次数": None, "能否指出哪里像哪里不像": None}))
    secrets.SystemRandom().shuffle(blind)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.output.with_suffix(".blind.json").write_text(json.dumps(blind, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(dict(status=report["status"], model_calls=report["model_calls"], output=str(args.output)), ensure_ascii=False))


if __name__ == "__main__":
    main()
