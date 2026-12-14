"""Explicit local memory management. Never invokes a model or automatically captures content."""
import argparse
import json
from pathlib import Path
from src.personal_memory import PersonalMemoryStore

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "workspace/personal_memories")
    parser.add_argument("--user", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("on", "off", "list"):
        sub.add_parser(command)
    for command in ("delete", "mute", "unmute", "cross-on", "cross-off"):
        action = sub.add_parser(command); action.add_argument("--id", required=True)
    for command in ("add-event", "add-preference", "edit", "offer"):
        action = sub.add_parser(command)
        action.add_argument("--text", required=True)
        if command != "offer":
            action.add_argument("--source-text", required=True)
            action.add_argument("--confirm", action="store_true", help="explicit user consent")
        if command in ("add-event", "add-preference"):
            action.add_argument("--thread", required=True)
            action.add_argument("--cross-session", action="store_true")
        if command == "add-event":
            action.add_argument("--cue", action="append", required=True)
            action.add_argument("--layer", action="append", choices=["L4", "L5", "L6"])
        if command == "add-preference":
            action.add_argument("--preference", choices=["concise", "no_metaphors"], required=True)
        if command == "edit":
            action.add_argument("--id", required=True)
            action.add_argument("--cue", action="append")
            action.add_argument("--preference", choices=["concise", "no_metaphors"])
        if command == "offer": action.add_argument("--ended", action="store_true")
    args = parser.parse_args(); store = PersonalMemoryStore(args.root, allow_cross_session=False, allow_edit=False)
    try:
        if args.command in ("on", "off"):
            store.set_enabled(args.user, args.command == "on"); result = {"enabled": args.command == "on"}
        elif args.command == "list": result = store.items(args.user)
        elif args.command == "delete": result = {"deleted": store.delete(args.user, args.id)}
        elif args.command in ("mute", "unmute"):
            store.set_muted(args.user, args.id, args.command == "mute"); result = {"muted": args.command == "mute"}
        elif args.command in ("cross-on", "cross-off"):
            store.set_cross_session(args.user, args.id, args.command == "cross-on"); result = {"cross_session": args.command == "cross-on"}
        elif args.command == "offer": result = store.offer(args.user, args.text, session_ended=args.ended)
        elif args.command == "edit":
            item = store.edit(args.user, args.id, text=args.text, source_text=args.source_text,
                              consented=args.confirm, cues=args.cue, preference=args.preference)
            result = {"id": item["id"], "updated": True}
        else:
            kw = dict(kind="event" if args.command == "add-event" else "preference", text=args.text,
                      source_text=args.source_text, origin_thread=args.thread, consented=args.confirm,
                      cross_session=args.cross_session)
            if args.command == "add-event": kw.update(cues=args.cue, layers=args.layer or ["L4", "L5"])
            else: kw["preference"] = args.preference
            item = store.add(args.user, **kw); result = {"id": item["id"], "stored": True}
    except (ValueError, OSError):
        parser.error("操作未完成：检查同意、原话、条目类型、标识与本地文件；未记录内容日志")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
