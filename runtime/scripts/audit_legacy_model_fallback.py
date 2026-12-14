"""Report possible legacy false stops from an explicitly selected offline snapshot."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

MARKER_REASON = "safe_default"
MARKER_DETAIL = "模型返回缺失，安全侧默认"
EVIDENCE = "legacy_model_empty_safe_default"


def marked(state):
    if not isinstance(state, dict):
        return False
    events = state.get("risk_events")
    return isinstance(events, list) and any(
        isinstance(event, dict) and event.get("reason") == MARKER_REASON
        and event.get("detail") == MARKER_DETAIL for event in events)


def json_rows(path):
    yield path.stem, json.loads(path.read_text(encoding="utf-8-sig"))


def sqlite_rows(path):
    # immutable prevents sidecar creation. Refuse copies with an unmerged journal.
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("SQLite requires a closed/copied snapshot without journal sidecars")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        for thread_id, raw in db.execute("SELECT thread_id,state_json FROM sessions ORDER BY thread_id"):
            yield thread_id, json.loads(raw)


def scan(source):
    if source.is_dir():
        for path in sorted(source.glob("*.json")):
            if path.is_file() and not path.is_symlink():
                yield from json_rows(path)
    elif source.is_file() and source.suffix.lower() == ".json":
        yield from json_rows(source)
    elif source.is_file():
        yield from sqlite_rows(source)
    else:
        raise ValueError("specified snapshot does not exist")


def main():
    parser = argparse.ArgumentParser(
        description="Read-only: list suspect session IDs from a JSON file/directory or closed SQLite snapshot")
    parser.add_argument("source", type=Path)
    args = parser.parse_args()
    try:
        hits = sorted({str(session_id) for session_id, state in scan(args.source.resolve()) if marked(state)})
    except (OSError, ValueError, sqlite3.Error) as exc:
        # No persisted data or raw parser messages are printed on error.
        parser.exit(1, f"Scan incomplete ({type(exc).__name__}); check file format and SQLite sidecars.\n")
    print(json.dumps([{"session_id": s, "evidence": EVIDENCE} for s in hits], ensure_ascii=True))


if __name__ == "__main__":
    main()