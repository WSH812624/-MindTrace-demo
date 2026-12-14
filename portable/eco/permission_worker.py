"""Offline, one-operation adapter to the unmodified openJiuwen 0.1.22 wheel."""
import hashlib
import json
import sys
from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent
WHEEL = "openjiuwen-0.1.22-py3-none-any.whl"
YAML = "pyyaml-6.0.3-pure.zip"
WHEEL_SHA = "57ae5b77fae757d1ef7091a6e0dccc460a265bdfc457bc8320a3ee0f7b9ec9ea"
YAML_SHA = "cca3d0d07169c2e7a0d9b7199cb717aa8a18425492e5673d91bfe106ac02e771"
ALLOWED = "runtime/data/rag_chunks.jsonl"
TOOL = "mindtrace_rag_read"


def main():
    if sys.version_info[:2] != (3, 12):
        raise RuntimeError("interpreter")
    for name, digest in ((WHEEL, WHEEL_SHA), (YAML, YAML_SHA)):
        p = DIRECTORY / name
        with p.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != digest:
                raise RuntimeError("dependency_integrity")
    sys.path[:0] = [str(DIRECTORY / WHEEL), str(DIRECTORY / YAML)]
    from openjiuwen.harness.security.permission_engine.core import PermissionEngine
    from openjiuwen.harness.security.permission_engine.fileguard.file_tool_specs import (
        FileToolSpec, register_file_tool,
    )

    # The only allowed manifest entry is relative to the package. Bind it to
    # the actual package on this machine for the SDK's native path comparison.
    package_root = DIRECTORY.parents[1].resolve()
    raw = sys.stdin.buffer.readline(4097)
    if len(raw) > 4096:
        raise RuntimeError("oversize")
    env = json.loads(raw)
    rel = env.get("relative")
    if set(env) != {"relative"} or not isinstance(rel, str) or len(rel) > 512:
        raise RuntimeError("arguments")
    register_file_tool(FileToolSpec(TOOL, "path", "read"))
    config = {
        "enabled": True,
        "package_builtin_rules": False,
        "tools": {TOOL: "allow"},
        "file_guard": {
            "enabled": True,
            "paths": [{"path": str(package_root / ALLOWED), "match": "prefix",
                       "read": "allow", "write": "deny", "exec": "deny"}],
            "defaults": {"read": "deny", "write": "deny", "exec": "deny"},
        },
    }
    engine = PermissionEngine(config=config, workspace_root=package_root)
    guard = engine.get_config() if hasattr(engine, "get_config") else engine.config
    if guard.get("enabled") is not True or not guard.get("file_guard", {}).get("enabled"):
        return {"status": "disabled"}
    # An in-memory negative control makes a tool-level default ALLOW
    # insufficient. The worker never opens or receives knowledge contents.
    test, _ = engine.evaluate_global_policy_directly(TOOL, {"path": ALLOWED + ".unlisted"})
    if test is None or test.value != "deny":
        return {"status": "default"}
    decision, matched = engine.evaluate_global_policy_directly(TOOL, {"path": rel})
    status = decision.value if decision is not None else "default"
    if status == "allow" and (rel != ALLOWED or not matched):
        status = "default"
    return {"status": status}


if __name__ == "__main__":
    try:
        result = main()
    except (Exception, SystemExit):
        # No path, exception content, user bytes, inherited secrets or logs.
        result = {"status": "worker_error"}
    print(json.dumps(result, ensure_ascii=True, separators=(",", ":")))
