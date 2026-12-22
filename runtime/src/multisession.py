"""Opt-in local multi-session storage. Per-thread locks serialize generation; SQLite transactions only cover storage."""
from contextlib import contextmanager, closing
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid
import warnings

from src.state_store import empty_state, apply_state_unavailable


def _id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value):
        raise ValueError("invalid local identifier")
    return value


def _now():
    return datetime.now(timezone.utc).isoformat()


def _safe_quote(text):
    from src.personal_memory import _safe_text
    return isinstance(text, str) and _safe_text(text) and not re.search(r"\bL[0-6]\b|UPSTREAM", text)


def assemble_background(state, role, digest, status, contrast="", cards="", personal="", budget=600):
    """Whole-block packing. Mandatory state must fit; no silent truncation of safety."""
    if len(status) > budget:
        raise ValueError("mandatory background exceeds budget")
    parts = [status] if status else []
    safe = state.get("risk") == "none" and state.get("status") not in ("paused", "aborted")
    for block in (digest if role == "trace" and safe else "", contrast, cards, personal):
        if block and len("\n\n".join(parts + [block])) <= budget:
            parts.append(block)
    return "\n\n".join(parts)


class _TurnStore:
    def __init__(self, connection, user, thread, initial):
        self.db, self.user, self.thread = connection, user, thread
        self.state = copy.deepcopy(initial)
    def load(self, thread):
        if thread != self.thread:
            raise ValueError("cross-thread read")
        return copy.deepcopy(self.state)
    def save(self, thread, state):
        if thread != self.thread:
            raise ValueError("cross-thread write")
        from src.state_store import _now_iso
        state["last_active"] = _now_iso()
        self.state = copy.deepcopy(state)
    @contextmanager
    def turn_lock(self, thread):
        yield  # enclosing per-thread process/file lock owns the whole turn


class _References:
    """Authorizes only source-bound questions and prevents quoted background archival."""
    def __init__(self, quotes, personal=None):
        from src.personal_memory import MemoryContext
        self.contexts = [MemoryContext("", "digest", q) for q in quotes]
        if personal:
            self.contexts.append(personal)
        self.allow_reference = True
        self.private_text = "\n".join(c.private_text for c in self.contexts)
    def redact(self, text):
        for context in self.contexts:
            text = context.redact(text)
        return text
    def supports_reference(self, reply):
        return any(c.supports_reference(reply) for c in self.contexts)


class _Background:
    def __init__(self, payload, entry_type, global_status, budget, quotes=()):
        self.payload, self.entry_type, self.global_status, self.budget = payload, entry_type, global_status, budget
        self.quotes = quotes
    def references(self, system, personal):
        if self.payload and self.payload in system and self.quotes:
            return _References(self.quotes, personal)
        return personal
    def route(self, role, state, text, current_level2):
        from src.orchestrator import detect_user_intent
        from src import business_rules as br
        if state.get("status") == "aborted" or current_level2:
            return role
        if state.get("status") == "paused":
            if any(m in text for m in br.CONTINUE_MARKERS) or detect_user_intent(text) in ("pause", "end"):
                return "heal"
            return "mirror"
        if self.entry_type == "record":
            return "mirror"
        if self.entry_type == "continue" and self.payload and role == "root_ask":
            return "trace"
        return role
    def compose(self, state, role, status, contrast, cards, personal):
        if len(status) > self.budget:
            # Keep machine status + turn signal. Drop only whole optional current-ledger blocks.
            blocks = status.split("\n\n")
            signal = re.search(r"【本轮信息量】[^\n]*", status)
            core = blocks[0].split("\n【本轮信息量】")[0]
            if signal:
                core += "\n" + signal[0]
            status = assemble_background(state, "mirror", "", core,
                                         "\n\n".join(blocks[1:]), budget=self.budget)
        return assemble_background(state, role, self.payload, status, contrast, cards, personal, self.budget)


class MultiSessionService:
    def __init__(self, path, orchestrator, enabled=None, budget=600, expiry_days=14, *, allow_theme_recall=True, scope_risk_by_thread=False):
        self.path, self.orchestrator = Path(path), orchestrator
        self.allow_theme_recall = bool(allow_theme_recall)
        self.scope_risk_by_thread = bool(scope_risk_by_thread)
        self.enabled, self.budget, self.expiry_days = enabled, int(budget), int(expiry_days)
        if self.budget < 256 or self.expiry_days < 1:
            raise ValueError("invalid background settings")
    def _safety_key(self, user_id, thread_id):
        if not self.scope_risk_by_thread:
            return user_id
        digest = hashlib.sha256((user_id + "\0" + thread_id).encode()).hexdigest()[:32]
        return f"t_{digest}"
    @property
    def feature_enabled(self):
        return self.enabled if self.enabled is not None else os.environ.get("MT_MULTISESSION", "0") == "1"
    @contextmanager
    def transaction(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            # Concurrent first-open journal transitions can return BUSY before busy_timeout applies.
            for attempt in range(100):
                try:
                    if db.execute("PRAGMA journal_mode").fetchone()[0].lower() != "wal":
                        db.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as exc:
                    if not any(w in str(exc).lower() for w in ("locked", "busy")) or attempt == 99:
                        raise
                    time.sleep(0.05)
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA secure_delete=ON")
            db.executescript('''
                CREATE TABLE IF NOT EXISTS users(user_id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(user_id TEXT, thread_id TEXT, theme_id TEXT,
                    entry_type TEXT, state_json TEXT NOT NULL, PRIMARY KEY(user_id,thread_id));
                CREATE TABLE IF NOT EXISTS risk_state(user_id TEXT PRIMARY KEY, level TEXT,
                    status TEXT, version INTEGER NOT NULL, updated_at TEXT);
                CREATE TABLE IF NOT EXISTS themes(user_id TEXT, theme_id TEXT, title TEXT,
                    version INTEGER NOT NULL DEFAULT 0, updated_at TEXT, PRIMARY KEY(user_id,theme_id));
                CREATE TABLE IF NOT EXISTS theme_digest(user_id TEXT, theme_id TEXT, version INTEGER,
                    payload TEXT, updated_at TEXT, PRIMARY KEY(user_id,theme_id,version));
                CREATE TABLE IF NOT EXISTS imports(user_id TEXT, thread_id TEXT, original BLOB,
                    sha256 TEXT, PRIMARY KEY(user_id,thread_id));
                CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY, user_id TEXT,
                    action TEXT, ref TEXT, ts TEXT);
                CREATE TABLE IF NOT EXISTS migration_owner(source TEXT PRIMARY KEY, user_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS safety_checks(user_id TEXT PRIMARY KEY, kinds TEXT NOT NULL, version INTEGER NOT NULL);
            ''')
            db.execute("BEGIN IMMEDIATE")
            if "status" not in {r[1] for r in db.execute("PRAGMA table_info(themes)")}:
                db.execute("ALTER TABLE themes ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")
            yield db
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        finally:
            db.close()
    def _user(self, db, user):
        db.execute("INSERT OR IGNORE INTO users VALUES(?,?)", (_id(user), _now()))
    def _audit(self, db, user, action, ref):
        db.execute("INSERT INTO audit_log(user_id,action,ref,ts) VALUES(?,?,?,?)", (user, action, ref, _now()))
    def _risk(self, db, user, risk, status):
        if risk == "high":
            status = "aborted"
        db.execute("INSERT INTO risk_state VALUES(?,?,?,1,?) ON CONFLICT(user_id) DO UPDATE SET "
                   "level=excluded.level,status=excluded.status,version=risk_state.version+1,updated_at=excluded.updated_at",
                   (user, risk, status, _now()))
    def create_theme(self, user_id, title, *, source_text):
        if not isinstance(source_text, str) or not _safe_quote(title) or title not in source_text:
            raise ValueError("theme title must be eligible user words")
        with self.transaction() as db:
            self._user(db, user_id)
            theme = uuid.uuid4().hex
            db.execute("INSERT INTO themes(user_id,theme_id,title,version,updated_at) VALUES(?,?,?,0,?)", (user_id, theme, title, _now()))
            self._audit(db, user_id, "theme_created", theme)
            return theme
    def import_json(self, user_id, source):
        source = Path(source); thread = _id(source.stem)
        raw = source.read_bytes(); state = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(state, dict) or not all(k in state for k in empty_state() if k != "trace_notes"):
            raise ValueError("invalid legacy state")
        digest = hashlib.sha256(raw).hexdigest()
        with self.transaction() as db:
            self._user(db, user_id)
            old = db.execute("SELECT sha256 FROM imports WHERE user_id=? AND thread_id=?", (user_id, thread)).fetchone()
            if old:
                if old[0] != digest:
                    raise ValueError("legacy import changed")
                return digest
            if db.execute("SELECT 1 FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread)).fetchone():
                raise ValueError("existing session cannot be overwritten")
            db.execute("INSERT INTO imports VALUES(?,?,?,?)", (user_id, thread, raw, digest))
            db.execute("INSERT INTO sessions VALUES(?,?,NULL,'new',?)", (user_id, thread, json.dumps(state, ensure_ascii=False)))
            safety_key = self._safety_key(user_id, thread)
            existing = db.execute("SELECT * FROM risk_state WHERE user_id=?", (safety_key,)).fetchone()
            if state.get("risk") == "high" or state.get("status") == "aborted":
                self._risk(db, safety_key, "high", "aborted")
            elif state.get("risk") == "low" and (not existing or existing["level"] != "high"):
                self._risk(db, safety_key, "low", "paused" if state.get("status") == "paused" else "none")
            self._audit(db, user_id, "legacy_imported", thread)
        if source.read_bytes() != raw:
            raise ValueError("source changed during import")
        return digest
    def import_legacy_directory(self, user_id, directory):
        """Assign an old single-user directory once; never duplicate it into another user's profile."""
        directory = Path(directory)
        sources = sorted(directory.glob("*.json"))
        if not sources:
            return []
        with self.transaction() as db:
            self._user(db, user_id)
            key = str(directory.resolve()).casefold()
            owner = db.execute("SELECT user_id FROM migration_owner WHERE source=?", (key,)).fetchone()
            if owner and owner[0] != user_id:
                return []
            db.execute("INSERT OR IGNORE INTO migration_owner VALUES(?,?)", (key, user_id))
        return [self.import_json(user_id, source) for source in sources]
    def export_original(self, user_id, thread_id):
        with self.transaction() as db:
            row = db.execute("SELECT original FROM imports WHERE user_id=? AND thread_id=?", (_id(user_id), _id(thread_id))).fetchone()
            if not row:
                raise ValueError("no imported source")
            return bytes(row[0])
    def delete_theme(self, user_id, theme_id):
        _id(user_id); _id(theme_id)
        with self.transaction() as db:
            db.execute("DELETE FROM theme_digest WHERE user_id=? AND theme_id=?", (user_id, theme_id))
            # Associated transcripts can contain generated quotations of the digest: purge them too.
            threads = [r[0] for r in db.execute("SELECT thread_id FROM sessions WHERE user_id=? AND theme_id=?", (user_id, theme_id))]
            for thread in threads:
                db.execute("DELETE FROM imports WHERE user_id=? AND thread_id=?", (user_id, thread))
            db.execute("DELETE FROM sessions WHERE user_id=? AND theme_id=?", (user_id, theme_id))
            db.execute("DELETE FROM themes WHERE user_id=? AND theme_id=?", (user_id, theme_id))
            self._audit(db, user_id, "theme_deleted", theme_id)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for thread in threads:
            self._cleanup_thread_lock(user_id, thread)

    def _cleanup_thread_lock(self, user_id, thread_id):
        # Windows refuses removing an open lock file. On POSIX unlinking a held
        # inode could create two independent locks; retain it until a tested protocol exists.
        if os.name != "nt":
            return
        key = hashlib.sha256((user_id + "\0" + thread_id).encode()).hexdigest()
        try:
            (self.path.parent / ".turn-locks" / self.path.name / "locks" / (key + ".lock")).unlink(missing_ok=True)
        except OSError:
            pass  # Active holder: retry only after its scope exits.

    @contextmanager
    def _thread_scope(self, locks, key, user_id, thread_id):
        try:
            with locks.scope(key, timeout=2):
                yield
        finally:
            try:
                with self.transaction() as db:
                    exists = db.execute("SELECT 1 FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                if not exists:
                    self._cleanup_thread_lock(user_id, thread_id)
            except (OSError, sqlite3.Error):
                pass

    def rename_theme(self, user_id, theme_id, title, *, source_text):
        if not isinstance(source_text, str) or not _safe_quote(title) or title not in source_text:
            raise ValueError("title requires user words")
        with self.transaction() as db:
            changed = db.execute("UPDATE themes SET title=? WHERE user_id=? AND theme_id=?",
                                 (title, _id(user_id), _id(theme_id))).rowcount
            if not changed:
                raise ValueError("unknown theme")
            self._audit(db, user_id, "theme_renamed", theme_id)
    def archive(self, user_id):
        with self.transaction() as db:
            user_id = _id(user_id)
            return {"themes": [dict(r) for r in db.execute("SELECT theme_id,title,version,updated_at,status FROM themes WHERE user_id=?", (user_id,))],
                    "sessions": [dict(r) for r in db.execute("SELECT thread_id,theme_id,entry_type FROM sessions WHERE user_id=?", (user_id,))]}
    def set_theme_status(self, user_id, theme_id, status):
        if status not in ("open", "closed"):
            raise ValueError("invalid theme status")
        with self.transaction() as db:
            changed = db.execute("UPDATE themes SET status=? WHERE user_id=? AND theme_id=?", (status, _id(user_id), _id(theme_id))).rowcount
            if not changed:
                raise ValueError("unknown theme")
            self._audit(db, user_id, "theme_" + status, theme_id)
    def confirm_digest(self, user_id, theme_id, *, source_text, consented=False):
        """Explicit UI/CLI confirmation refreshes recall metadata, never session evidence."""
        if not consented or not _safe_quote(source_text):
            raise ValueError("explicit safe user confirmation required")
        with self.transaction() as db:
            user_id, theme_id = _id(user_id), _id(theme_id)
            risk = db.execute("SELECT * FROM risk_state WHERE user_id=?", (user_id,)).fetchone()
            if risk and (risk["level"] != "none" or risk["status"] != "none"):
                raise ValueError("cannot confirm during risk")
            if self.scope_risk_by_thread:
                for trow in db.execute("SELECT thread_id FROM sessions WHERE user_id=? AND theme_id=?", (user_id, theme_id)):
                    trisk = db.execute("SELECT * FROM risk_state WHERE user_id=?", (self._safety_key(user_id, trow[0]),)).fetchone()
                    if trisk and (trisk["level"] != "none" or trisk["status"] != "none"):
                        raise ValueError("cannot confirm during risk")
            payload = self._payload(db, user_id, theme_id)
            quotes = [q for qs in (payload or {}).get("confirmed", {}).values() for q in qs]
            if not quotes or not all(q in source_text for q in quotes):
                raise ValueError("confirmation must contain the recalled user quotes; bare agreement is insufficient")
            payload.pop("expired", None)
            payload.update(recalled=True, source="回忆", evidence_updated_at=_now())
            self._save_digest(db, user_id, theme_id, payload)
            self._audit(db, user_id, "digest_recalled", theme_id)
    def _save_digest(self, db, user, theme, payload):
        row = db.execute("SELECT version FROM themes WHERE user_id=? AND theme_id=?", (user, theme)).fetchone()
        if not row:
            raise ValueError("unknown theme")
        version = row[0] + 1
        db.execute("UPDATE themes SET version=?,updated_at=? WHERE user_id=? AND theme_id=?", (version, _now(), user, theme))
        db.execute("INSERT INTO theme_digest VALUES(?,?,?,?,?)", (user, theme, version, json.dumps(payload, ensure_ascii=False), _now()))
    def _payload(self, db, user, theme):
        if not theme:
            return None
        row = db.execute("SELECT payload,updated_at FROM theme_digest WHERE user_id=? AND theme_id=? ORDER BY version DESC LIMIT 1", (user, theme)).fetchone()
        if not row:
            return None
        payload = json.loads(row[0])
        payload["expired"] = (datetime.now(timezone.utc) - datetime.fromisoformat(payload.get("evidence_updated_at", row[1]))).total_seconds() > self.expiry_days * 86400
        return payload
    def _digest_text(self, payload):
        if not payload or not payload.get("confirmed"):
            return ""
        labels = {"L1": "行为", "L2": "情境", "L3": "感受", "L4": "当时的想法", "L5": "待核对的规则"}
        rows = {labels[k]: v for k, v in payload["confirmed"].items() if k in labels}
        for key, label in (("counter_examples", "用户反例"), ("experiments", "用户实验与结果"),
                           ("unanswered_question", "待核对问题")):
            if payload.get(key):
                rows[label] = payload[key]
        prefix = ("同一事线的历史自述，仅作回忆线索，不是本轮原话或证据。先请用户核对，"
                  "与本轮冲突时以本轮为准，不据此确认任何层；不补写原因。"
                  "只能问：这些记录现在哪里相像、哪里不像？不得作为确定事实复述。")
        if payload.get("expired"):
            prefix += "记录已过期；先核对现在是否仍适用，核对前不沿用旧进度。"
        text = prefix + json.dumps(rows, ensure_ascii=False)
        return text if len(text) <= self.budget - 180 else prefix + json.dumps(dict(list(rows.items())[:1]), ensure_ascii=False)
    def _update_digest(self, db, user, theme, result, user_text):
        if not theme or result["state"].get("risk") != "none" or result["state"].get("status") in ("paused", "aborted"):
            return
        h = result.get("handoff") or {}; state = result["state"]
        if result.get("route") not in ("trace", "plan"):
            return
        layer = state.get("layer")
        prior = self._payload(db, user, theme) or {}
        confirmed = copy.deepcopy(prior.get("confirmed", {}))
        from src.state_store import effective_confirmed_layers
        effective = effective_confirmed_layers(state)
        # Prior theme material may come from another thread; only invalidate layers
        # explicitly judged in this thread's current cycle.
        judged = {row.get("layer") for row in state.get("layer_history", [])
                  if row.get("cycle", "c1") == state.get("cycle", "c1")}
        if state.get("status") == "overturned":
            judged.add(layer)
        for invalid_layer in judged - effective:
            confirmed.pop(invalid_layer, None)
        quotes = [q for q in h.get("evidence", []) if _safe_quote(q) and q in user_text]
        # Current confirmation replaces older wording; does not silently append conflicting facts.
        confirmed_now = (result.get("route") == "trace" and h.get("status") == state.get("status") == "confirmed"
                and layer in ("L1", "L2", "L3", "L4", "L5") and quotes)
        if confirmed_now:
            confirmed[layer] = quotes[:2]
        if h.get("status") == "overturned":
            confirmed.pop(layer, None)
        counter = [q for q in h.get("counter_examples", []) if _safe_quote(q) and q in user_text]
        experiments = prior.get("experiments", [])
        for item in h.get("experiments", []):
            # Plans are not outcomes. Only source-bound user wording is eligible for cross-session storage.
            entry = {k: v for k, v in item.items() if k in ("action", "result", "prediction", "weakens", "observe", "target")
                     and _safe_quote(v) and v in user_text}
            if entry:
                experiments = (experiments + [entry])[-3:]
        questions = re.findall(r"[^。！？?\n]*[？?]", result.get("reply", ""))
        question = questions[-1].strip() if questions and _safe_quote(questions[-1].strip()) else ""
        # Causal candidates without a structured falsifier cannot be safely exported from trace_notes.
        cursor = max(confirmed, key=lambda x: int(x[1:])) if confirmed else "L0"
        payload = dict(confirmed=confirmed, cursor=cursor,
                       source="用户自述" if confirmed_now else prior.get("source", "用户自述"),
                       recalled=False if confirmed_now else prior.get("recalled", False),
                       candidates=[], counter_examples=(prior.get("counter_examples", []) + counter)[-4:],
                       experiments=experiments, unanswered_question=question,
                       evidence_updated_at=(_now() if confirmed_now and not (set(prior.get("confirmed", {})) - {layer})
                                            else prior.get("evidence_updated_at", _now())))
        if not confirmed and not counter and not experiments:
            return
        self._save_digest(db, user, theme, payload)
    def run_turn(self, user_id, thread_id, user_text, *, theme_id=None, entry_type="new", memory_user_id=None):
        if not self.feature_enabled:
            notices = []
            if self.path.exists():
                try:
                    with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as check:
                        stored = check.execute("SELECT state_json FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                    if stored and json.loads(stored[0]).get("dialog") != self.orchestrator.store.load(thread_id).get("dialog"):
                        message = "SQLite 中存在当前 JSON 模式未同步的对话；切换模式不会自动迁移对话。"
                        notices.append(message)
                        warnings.warn(message, RuntimeWarning, stacklevel=2)
                except (sqlite3.Error, OSError, ValueError):
                    message = "SQLite 档案无法核对；当前使用独立 JSON 模式。"
                    notices.append(message)
                    warnings.warn(message, RuntimeWarning, stacklevel=2)
            result = self.orchestrator.run_turn(thread_id, user_text, memory_user_id=memory_user_id)
            if notices:
                result["notices"] = notices
            return result
        _id(user_id); _id(thread_id)
        if memory_user_id is not None and memory_user_id != user_id:
            raise ValueError("personal memory must belong to the current user")
        if theme_id is not None:
            _id(theme_id)
        if entry_type not in ("new", "continue", "record", "archive"):
            raise ValueError("invalid entry hint")
        from src.risk_guard import classify, load_lexicon
        from src.orchestrator import Orchestrator
        previous = None
        try:
            # Persist newly detected risk before model execution, even if later generation fails.
            safety_key = self._safety_key(user_id, thread_id)
            with self.transaction() as db:
                self._user(db, user_id)
                level = classify(user_text, load_lexicon())["level"]
                risk = db.execute("SELECT * FROM risk_state WHERE user_id=?", (safety_key,)).fetchone()
                if level == 1:
                    self._risk(db, safety_key, "high", "aborted")
                    # Deterministic crisis path: no generation, thread lock or personal-memory lock.
                    active = db.execute("SELECT * FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                    bound = active["theme_id"] if active else theme_id
                    if bound and not db.execute("SELECT 1 FROM themes WHERE user_id=? AND theme_id=?", (user_id, bound)).fetchone():
                        bound = None
                    state = json.loads(active["state_json"]) if active else empty_state()
                    from src.state_store import apply_forced_intercept, append_dialog
                    from src.reply_fallback import crisis_reply
                    state = apply_forced_intercept(state, "level1")
                    reply = crisis_reply(())
                    state = append_dialog(state, user_text, reply)
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?) ON CONFLICT(user_id,thread_id) DO UPDATE SET state_json=excluded.state_json",
                               (user_id, thread_id, bound, entry_type, json.dumps(state, ensure_ascii=False)))
                    self._audit(db, user_id, "crisis_intercept", thread_id)
                    return dict(reply=reply, route="intercept", state=state)
                elif level == 2 and (not risk or risk["level"] != "high"):
                    self._risk(db, safety_key, "low", "paused")
                from src.safety_check import pending_kinds, clarification_result
                check = db.execute("SELECT kinds,version FROM safety_checks WHERE user_id=?", (safety_key,)).fetchone()
                prior_kinds = json.loads(check["kinds"]) if check else []
                pending = pending_kinds(user_text, prior_kinds)
                if pending != prior_kinds:
                    db.execute("INSERT INTO safety_checks VALUES(?,?,1) ON CONFLICT(user_id) DO UPDATE SET kinds=excluded.kinds,version=safety_checks.version+1",
                               (safety_key, json.dumps(pending)))
                check = db.execute("SELECT version FROM safety_checks WHERE user_id=?", (safety_key,)).fetchone()
                check_version = check[0] if check else 0
                if pending and level not in (1, 2) and (not risk or (risk["level"] not in ("low", "high") and risk["status"] not in ("paused", "aborted"))):
                    active = db.execute("SELECT * FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                    if active and theme_id is not None and theme_id != active["theme_id"]:
                        raise ValueError("thread already belongs to another theme")
                    bound = active["theme_id"] if active else theme_id
                    if bound and not db.execute("SELECT 1 FROM themes WHERE user_id=? AND theme_id=?", (user_id, bound)).fetchone():
                        raise ValueError("unknown theme for this user")
                    saved = json.loads(active["state_json"]) if active else empty_state()
                    result = clarification_result(saved, user_text, pending)
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?) ON CONFLICT(user_id,thread_id) DO UPDATE SET state_json=excluded.state_json",
                               (user_id, thread_id, bound, entry_type, json.dumps(result["state"], ensure_ascii=False)))
                    self._audit(db, user_id, "safety_clarification", thread_id)
                    return result
            from src.personal_memory import PersonalMemoryStore
            lock_key = hashlib.sha256((user_id + "\0" + thread_id).encode()).hexdigest()
            locks = PersonalMemoryStore(self.path.parent / ".turn-locks" / self.path.name)
            with self._thread_scope(locks, lock_key, user_id, thread_id):
                with self.transaction() as db:
                    row = db.execute("SELECT * FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                    if row and theme_id is not None and row["theme_id"] != theme_id:
                        raise ValueError("thread already belongs to another theme")
                    theme_id = row["theme_id"] if row else theme_id
                    if theme_id and not db.execute("SELECT 1 FROM themes WHERE user_id=? AND theme_id=?", (user_id, theme_id)).fetchone():
                        raise ValueError("unknown theme for this user")
                    if theme_id and entry_type != "archive" and db.execute("SELECT status FROM themes WHERE user_id=? AND theme_id=?", (user_id, theme_id)).fetchone()[0] == "closed":
                        raise ValueError("reopen the theme before continuing")
                    state = json.loads(row["state_json"]) if row else empty_state()
                    if not isinstance(state, dict) or not all(k in state for k in ("risk", "status", "cycle", "layer", "dialog")):
                        raise sqlite3.DatabaseError("invalid stored state")
                    risk = db.execute("SELECT * FROM risk_state WHERE user_id=?", (safety_key,)).fetchone()
                    if risk:
                        if risk["level"] not in ("none", "low", "high") or risk["status"] not in ("none", "paused", "aborted"):
                            raise sqlite3.DatabaseError("invalid global safety state")
                        state["risk"] = risk["level"]
                        if risk["level"] == "high" or risk["status"] in ("paused", "aborted"):
                            state.update(status="aborted" if risk["level"] == "high" else risk["status"], next="heal")
                        elif state.get("status") in ("paused", "aborted"):
                            state.update(status="continued", next="heal")
                    previous = copy.deepcopy(state)
                    # User-level clarification is authoritative across windows.
                    # Remove stale per-thread copies after explicit ordinary context.
                    state.pop("safety_check", None)
                    if entry_type == "archive" and level != 1:
                        self._audit(db, user_id, "archive_read", thread_id)
                        return {"reply": "档案已读取。", "route": "archive", "state": state,
                                "themes": [dict(x) for x in db.execute("SELECT theme_id,title,version FROM themes WHERE user_id=?", (user_id,))]}
                    payload = self._payload(db, user_id, theme_id) if self.allow_theme_recall and entry_type == "continue" else None
                    digest = self._digest_text(payload)
                    if not row and payload and not payload.get("expired") and state.get("status") not in ("paused", "aborted"):
                        # Cursor is continuity metadata, never copied historical evidence or confirmation.
                        state.update(layer=payload["cursor"], status="pending", next="trace")
                    adapter = _TurnStore(None, user_id, thread_id, state)
                    # Plain empty-profile turns retain the exact existing system message.
                    background = (_Background(digest, entry_type, risk["status"] if risk else "none", self.budget,
                                              [q for qs in (payload or {}).get("confirmed", {}).values() for q in qs])
                                  if theme_id or entry_type != "new" or (risk and risk["status"] in ("paused", "aborted")) else None)
                engine = Orchestrator(adapter, self.orchestrator.experts, personal_memory=self.orchestrator.personal_memory)
                result = engine.run_turn(thread_id, user_text, memory_user_id=memory_user_id, background=background)
                with self.transaction() as db:
                    current_row = db.execute("SELECT state_json FROM sessions WHERE user_id=? AND thread_id=?", (user_id, thread_id)).fetchone()
                    latest_check = db.execute("SELECT kinds,version FROM safety_checks WHERE user_id=?", (safety_key,)).fetchone()
                    if (latest_check["version"] if latest_check else 0) != check_version:
                        # A result generated before a new safety question must not publish.
                        # The pending question remains durable; retry after clarification.
                        raise sqlite3.DatabaseError("safety clarification changed during generation")

                    if theme_id:
                        current_theme = db.execute("SELECT status FROM themes WHERE user_id=? AND theme_id=?", (user_id, theme_id)).fetchone()
                        if not current_theme or current_theme[0] == "closed":
                            raise sqlite3.DatabaseError("theme removed or closed during generation")
                    latest = db.execute("SELECT * FROM risk_state WHERE user_id=?", (safety_key,)).fetchone()
                    if (latest["version"] if latest else 0) != (risk["version"] if risk else 0):
                        # Never publish or save a model result computed against an obsolete safety epoch.
                        if latest and (latest["level"] == "high" or latest["status"] in ("paused", "aborted")):
                            protected = json.loads(current_row[0]) if current_row else copy.deepcopy(previous)
                            protected.update(risk=latest["level"], status="aborted" if latest["level"] == "high" else latest["status"], next="heal")
                            from src.reply_guard import fallback
                            reply = fallback(protected) if protected["risk"] == "high" else "这轮先暂停分析，先确认你现在是否安全，再决定是否继续。"
                            result = dict(reply=reply, route="heal", handoff=None, state=protected, log_code="safety_changed")
                            risk = latest
                        else:
                            raise sqlite3.DatabaseError("safety changed during generation")
                    if result.get("log_code") != "safety_changed" and (current_row[0] if current_row else None) != (row["state_json"] if row else None):
                        raise sqlite3.DatabaseError("thread changed during generation")
                    final = result["state"]
                    if final.get("risk") == "high":
                        final.update(status="aborted", next="heal")
                    if risk and risk["status"] in ("paused", "aborted") and result.get("route") != "heal":
                        final.update(risk=risk["level"], status=risk["status"], next="heal")
                    if final.get("risk") in ("none", "low", "high"):
                        status = final.get("status") if final.get("status") in ("paused", "aborted") else "none"
                        if not risk or (risk["level"], risk["status"]) != (final["risk"], status):
                            self._risk(db, safety_key, final["risk"], status)
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?,?) ON CONFLICT(user_id,thread_id) DO UPDATE SET state_json=excluded.state_json,entry_type=excluded.entry_type",
                               (user_id, thread_id, theme_id, entry_type, json.dumps(final, ensure_ascii=False)))
                    self._update_digest(db, user_id, theme_id, result, user_text)
                    self._audit(db, user_id, "turn", thread_id)
                    return result
        except (sqlite3.Error, OSError, json.JSONDecodeError):
            state = (apply_state_unavailable(previous, "profile_store_unavailable") if previous is not None else
                     {"risk_events": [{"reason": "state_unavailable", "detail": "profile_store_unavailable"}]})
            # Best effort ID-only event outside a broken database. Never claim this restored safety.
            try:
                with self.path.with_suffix(".events.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(dict(event="state_unavailable", user=user_id, thread=thread_id, ts=_now())) + "\n")
            except OSError:
                pass
            return {"reply": "会话资料暂时无法读取，这轮先不继续分析。恢复后可接着说。",
                    "route": "degraded", "degraded": True, "state_available": previous is not None,
                    "log_code": "state_unavailable", "state": state}
