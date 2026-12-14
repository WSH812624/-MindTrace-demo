"""Explicit, budgeted single-turn entry point. No network in the default check mode."""
from pathlib import Path
import argparse
import json
import os
import sys
import uuid

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="explicitly enable real model requests")
    parser.add_argument("--say")
    parser.add_argument("--thread", default=None)
    parser.add_argument("--memory-user", default=None, help="explicit local personal-memory owner; disabled by default")
    parser.add_argument("--user", default="local", help="local multi-session owner; not authentication")
    parser.add_argument("--theme", default=None)
    parser.add_argument("--entry", choices=["new", "continue", "record", "archive"], default="new")
    parser.add_argument("--json", action="store_true", help="trusted local debugging, includes private state")
    args = parser.parse_args()
    if args.say is not None and not args.live:
        parser.error("分析文本需要显式 --live；默认只检查配置，零模型调用")
    if args.live and not (os.environ.get("MT_API_KEY") or "").strip():
        parser.error("MT_API_KEY 未配置；未调用模型，也未创建会话")
    if args.live and not (args.say or "").strip():
        parser.error("--live 需要 --say 文本")

    # Pin code and assets to this copy; never import the embedded visual-reference agent.
    os.environ["MT_WORK_ROOT"] = str(ROOT)
    os.environ["MT_PROMPT_DIR"] = str(ROOT / "spec/prompts")
    os.environ["MT_LEXICON"] = str(ROOT / "docs/asset-risk-lexicon.yaml")
    from src.experts import build_experts
    experts = build_experts()
    if not args.live:
        for expert in experts.values():
            expert.system_prompt("configuration check")
            if not expert.level1_terms:
                raise RuntimeError("风险词表为空")
        print(json.dumps({"mode": "offline_check", "model_calls": 0,
                          "source_root": str(ROOT), "roles": list(experts),
                          "key_configured": bool(os.environ.get("MT_API_KEY")),
                          "rag_enabled": os.environ.get("LITM_RAG", "0") in ("1", "true", "on")},
                         ensure_ascii=False, indent=2))
        return 0

    from src.model_client import ModelClient
    from src.orchestrator import Orchestrator
    from src.state_store import StateStore

    class BudgetedClient(ModelClient):
        calls = 0

        def call(self, *args, **kwargs):
            from src.model_client import ModelUnavailable
            if self.calls >= 2:
                raise ModelUnavailable("本次进程已达到2次模型请求上限")
            self.calls += 1
            return super().call(*args, **kwargs)

    client = BudgetedClient()
    thread = args.thread or uuid.uuid4().hex
    memory = None
    if args.memory_user:
        from src.personal_memory import PersonalMemoryStore
        memory = PersonalMemoryStore(ROOT / "workspace/personal_memories", allow_cross_session=False, allow_edit=False)
    engine = Orchestrator(StateStore(str(ROOT / "workspace/sessions")), build_experts(client, offer_object_ids=True), personal_memory=memory)
    from src.multisession import MultiSessionService
    service = MultiSessionService(ROOT / "workspace/profiles.sqlite3", engine, allow_theme_recall=False)
    if service.feature_enabled:
        # The legacy single-user directory must not silently lose its existing risk flags on opt-in.
        service.import_legacy_directory(args.user, ROOT / "workspace/sessions")
    result = service.run_turn(args.user, thread, args.say, memory_user_id=args.memory_user,
                              theme_id=args.theme, entry_type=args.entry)
    for notice in result.get("notices", []):
        print("提示：" + notice, file=sys.stderr)
    if args.json:
        print(json.dumps(dict(result, mode="live", model_calls=client.calls, thread_id=thread), ensure_ascii=False, indent=2))
    else:
        print(result["reply"])
        if result.get("memory_offer"):
            print(result["memory_offer"]["question"])
        print(f"会话 {thread}；本轮模型请求 {client.calls}/2", file=sys.stderr)
    return 1 if result.get("log_code") == "model/unavailable" or result.get("degraded") else 0


if __name__ == "__main__":
    raise SystemExit(main())
