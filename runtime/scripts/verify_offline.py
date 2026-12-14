"""Run every shipped agent test and deterministic evaluation without credentials."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import hashlib
import json
import os
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    report_dir = ROOT.parent / "reports"
    report_dir.mkdir(exist_ok=True)
    env = dict(os.environ, MT_API_KEY="", LITM_RAG="0", PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    results = []
    commands = [(f.name, [sys.executable, str(f)]) for f in sorted((ROOT / "tests").glob("test_*.py"))]
    commands += [("deterministic-eval", [sys.executable, "eval/run_eval.py", "--tier", "deterministic"]),
                 ("entrypoint-check", [sys.executable, "run_agent.py"])]
    for name, command in commands:
        p = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
        output = p.stdout + "\n" + p.stderr
        log = report_dir / ("final-" + name.replace(".py", "") + ".log")
        log.write_text(output, encoding="utf-8")
        bad_assertions = bool(re.search(r"(?:^|\n)\s+(?:FAIL|FAIL:)\s", output))
        passed = p.returncode == 0 and not bad_assertions
        results.append(dict(name=name, command=command, exit_code=p.returncode, passed=passed, log=str(log)))
        print(("PASS " if passed else "FAIL ") + name)
        if not passed:
            print(output[-2500:])

    syntax_errors = []
    for f in (ROOT / "src").glob("*.py"):
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except SyntaxError as e:
            syntax_errors.append(str(e))

    source_hashes = {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest()
                     for base in [ROOT / "src", ROOT / "spec/prompts", ROOT / "data"]
                     for f in base.rglob("*") if f.is_file() and "__pycache__" not in f.parts}
    summary = dict(time=datetime.now(timezone(timedelta(hours=8))).isoformat(), mode="offline",
                   model_calls=0, checks=results, syntax_errors=syntax_errors, source_hashes=source_hashes,
                   limitations=["Known gaps are reported by original safety suites", "Live model and human insight quality NOT_VERIFIED"])
    (report_dir / "FINAL_VERIFICATION.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{sum(x['passed'] for x in results)}/{len(results)} commands passed; syntax errors={len(syntax_errors)}; model calls=0")
    return 0 if all(x["passed"] for x in results) and not syntax_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
