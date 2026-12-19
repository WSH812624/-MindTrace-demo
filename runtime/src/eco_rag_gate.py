"""Optional RAG file-open guard. OFF preserves the original loader path."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import threading

_ROOT = Path(__file__).resolve().parents[2]
_ALLOWED = "runtime/data/rag_chunks.jsonl"
_LOG = logging.getLogger("mindtrace.eco_rag")
_TIMEOUT = 5.0
_LOCK = threading.Lock()
_LAST = "not_checked"
_COUNTS = {"allowed": 0, "denied": 0, "fallback": 0}


def enabled():
    return os.getenv("MT_ECO_MODULE", "off") == "rag_guard"


def _worker_args():
    override = os.getenv("MT_ECO_PYTHON")
    if override:
        path = Path(override)
        if path.is_absolute() and path.is_file():
            return [str(path)]
        return None
    direct = shutil.which("python3.12")
    if direct:
        return [direct]
    launcher = shutil.which("py") if os.name == "nt" else None
    return [launcher, "-3.12"] if launcher else None


def _transport(relative):
    args = _worker_args()
    if not args:
        return "unavailable"
    worker = _ROOT / "portable" / "eco" / "permission_worker.py"
    if not worker.is_file():
        return "unavailable"
    # Never inherit provider keys, account data variables, credentials or proxy settings.
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "SystemRoot", "PATH")
           if k in os.environ}
    try:
        result = subprocess.run(
            [*args, "-I", "-S", "-B", str(worker)],
            input=(json.dumps({"relative": relative}, ensure_ascii=True) + "\n").encode("ascii"),
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, cwd=_ROOT,
            timeout=_TIMEOUT, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired:
        return "timeout"
    except OSError:
        return "unavailable"
    if result.returncode:
        return "worker_error"
    if not result.stdout or len(result.stdout) > 200:
        return "invalid_reply"
    try:
        out = json.loads(result.stdout)
        status = out.get("status") if isinstance(out, dict) and set(out) == {"status"} else None
    except (ValueError, TypeError):
        return "invalid_reply"
    return status if status in ("allow", "deny", "ask", "default", "disabled", "worker_error") else "invalid_reply"


def _note(bucket, reason):
    global _LAST
    with _LOCK:
        _COUNTS[bucket] += 1
        _LAST = reason
    if bucket == "allowed":
        return
    _LOG.warning("eco_rag %s %s", bucket, reason)
    # Operational reason code only. It does not depend on raw entry logging.
    directory = os.getenv("MT_DIAG_DIR")
    if not directory:
        return
    try:
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        with (target / "eco-rag-status.log").open("a", encoding="utf-8") as f:
            f.write(f"{bucket} {reason}\n")
    except OSError:
        pass  # Logging is not part of the loader's authorization.


def checked_path(data):
    """Return the approved package file, the original file on safe fallback, or None."""
    # Caller invokes only when enabled. Raw path is never sent or logged.
    root = _ROOT.resolve()
    try:
        path = Path(data).resolve()
        relative = path.relative_to(root).as_posix()
    except ValueError:
        _note("denied", "outside_package")
        return None
    except (OSError, RuntimeError):
        # When we cannot establish identity, continue only for the one original
        # lexical package path; never expand fail-open to unrelated data.
        original = os.path.normcase(os.path.abspath(root / _ALLOWED))
        if os.path.normcase(os.path.abspath(data)) == original:
            _note("fallback", "path_unavailable")
            return data
        _note("denied", "outside_allowlist")
        return None
    if os.name == "nt":
        relative = relative.casefold()
    if relative != _ALLOWED:
        # Let the official engine give a real negative verdict for in-package
        # alternative paths; the host never permits a known unauthorized path
        # even if the worker is unavailable or broken.
        result = _transport(relative)
        _note("denied", "sdk_outside_allowlist" if result == "deny" else "outside_allowlist")
        return None
    result = _transport(relative)
    if result == "allow":
        _note("allowed", "sdk_allow")
        return path
    # No ASK UI and no policy escalation for the one original, trusted file.
    # A contradictory DENY on that file is a configuration failure.
    _note("fallback", "policy_mismatch" if result == "deny" else result)
    return path


def health():
    with _LOCK:
        if not enabled():
            return {"enabled": False, "status": "off"}
        counts = dict(_COUNTS)
        last = _LAST
    state = ("not_checked" if last == "not_checked" else
             "active" if last == "sdk_allow" else
             "denied" if last in ("outside_package", "outside_allowlist", "sdk_outside_allowlist")
             else "degraded")
    return {"enabled": True, "status": state, "lastDecision": last, "counts": counts}
