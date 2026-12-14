"""Build complete reviewed operational units, never chapter prefixes. No model calls."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build(records, root=ROOT):
    out, ids = [], set()
    for raw in records:
        c = dict(raw)
        if not isinstance(c.get("id"), str) or c["id"] in ids:
            raise ValueError("Missing or duplicate chunk id")
        ids.add(c["id"])
        if c.get("lib") not in ("A", "B", "C") or c.get("use_as") not in (
                "question_hint", "boundary_signal", "pattern_hint", "hypothesis_candidate"):
            raise ValueError("Invalid library or purpose: " + c["id"])
        if (not isinstance(c.get("text"), str) or not 10 <= len(c["text"]) <= 220
                or "|" in c["text"] or "---" in c["text"]):
            raise ValueError("Split into complete units; do not truncate: " + c["id"])
        if not c.get("role") or c.get("review_status") not in ("approved", "archived"):
            raise ValueError("Missing permissions/review: " + c["id"])
        rel = c.pop("source_file", None)
        path = (root / rel).resolve() if isinstance(rel, str) else root
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise ValueError("Missing or out-of-root source: " + c["id"])
        source = path.read_text(encoding="utf-8")
        line = next((i for i, s in enumerate(source.splitlines(), 1) if c["text"] in s), None)
        c["provenance"] = dict(source_file=rel, source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                               match="exact" if line else "derived_excerpt", line=line,
                               authority="product_operational_reference", scientific_review="NOT_VERIFIED",
                               operational_review="B_APPROVED_2026-11-27" if c["review_status"] == "approved" else "ARCHIVED")
        out.append(c)
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    source = ROOT / "knowledge/curated/trace-b-units.jsonl"
    output = ROOT / "data/rag_chunks.jsonl"
    records = [json.loads(line) for line in source.read_text(encoding="utf-8").splitlines() if line.strip()]
    data = "".join(json.dumps(c, ensure_ascii=False) + "\n" for c in build(records)).encode("utf-8")
    if args.check:
        if not output.is_file() or output.read_bytes() != data:
            raise SystemExit("FAIL: corpus differs from reviewed sources; run scripts/build_rag_b.py")
        print("PASS: corpus matches reviewed units and current source hashes")
    else:
        output.write_bytes(data)
        print("Built %d complete units" % len(records))


if __name__ == "__main__":
    main()
