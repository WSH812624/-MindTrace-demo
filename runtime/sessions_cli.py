"""Local multi-session administration. No model calls; explicit migration and destructive actions."""
import argparse
import json
import sqlite3
from pathlib import Path
from src.multisession import MultiSessionService

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "workspace/profiles.sqlite3")
    parser.add_argument("--user", default="local")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for cmd in ("close-theme", "reopen-theme"):
        sub.add_parser(cmd).add_argument("--theme", required=True)
    create = sub.add_parser("create-theme")
    create.add_argument("--title", required=True); create.add_argument("--source-text", required=True)
    rename = sub.add_parser("rename-theme")
    rename.add_argument("--theme", required=True); rename.add_argument("--title", required=True)
    rename.add_argument("--source-text", required=True)
    delete = sub.add_parser("delete-theme")
    delete.add_argument("--theme", required=True); delete.add_argument("--confirm", action="store_true")
    recall = sub.add_parser("confirm-digest")
    recall.add_argument("--theme", required=True); recall.add_argument("--source-text", required=True)
    recall.add_argument("--confirm", action="store_true")
    imp = sub.add_parser("import-json"); imp.add_argument("--source", type=Path, required=True)
    export = sub.add_parser("export-original")
    export.add_argument("--thread", required=True); export.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    service = MultiSessionService(args.db, None, enabled=True)
    try:
        if args.command == "list":
            result = service.archive(args.user)
        elif args.command in ("close-theme", "reopen-theme"):
            status = "closed" if args.command == "close-theme" else "open"
            service.set_theme_status(args.user, args.theme, status); result = {"status": status}
        elif args.command == "create-theme":
            result = {"theme_id": service.create_theme(args.user, args.title, source_text=args.source_text)}
        elif args.command == "rename-theme":
            service.rename_theme(args.user, args.theme, args.title, source_text=args.source_text)
            result = {"renamed": True}
        elif args.command == "delete-theme":
            if not args.confirm:
                parser.error("删除事线及其会话需要 --confirm")
            service.delete_theme(args.user, args.theme); result = {"deleted": True}
        elif args.command == "confirm-digest":
            service.confirm_digest(args.user, args.theme, source_text=args.source_text, consented=args.confirm)
            result = {"source": "recalled", "evidence_added": False}
        elif args.command == "import-json":
            sources = sorted(args.source.glob("*.json")) if args.source.is_dir() else [args.source]
            if not sources:
                parser.error("没有可导入的JSON")
            result = {"imported": [{"thread": p.stem, "sha256": service.import_json(args.user, p)} for p in sources]}
        else:
            raw = service.export_original(args.user, args.thread)
            with args.output.open("xb") as stream:
                stream.write(raw)
            result = {"exported": True}
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error("操作未完成：" + type(exc).__name__)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
