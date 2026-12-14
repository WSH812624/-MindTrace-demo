"""Local best-effort entry observations. Never needed for a turn to complete."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import wraps
import hashlib
import hmac
import json
import os
from pathlib import Path
import queue
import re
import secrets
import threading
import time

_ACTIVE = ContextVar("mindtrace_entry_diagnostics", default=None)
_ROUTES = {"trace","mirror","heal","narrate","plan","root_ask","safety_check","intercept","degraded"}
_LAYERS = {f"L{i}" for i in range(7)}
_STOPS = {"end_turn","tool_use","max_tokens","stop_sequence","pause_turn","refusal"}
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_FILE = re.compile(r"[0-9a-f]{24}\.json")
_DAY = re.compile(r"\d{4}-\d\d-\d\d")


def _quiet(fn):
    @wraps(fn)
    def call(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            return None
    return call


def _digest(key, text):
    return hmac.new(key,text.encode("utf-8","surrogatepass"),hashlib.sha256).hexdigest()[:24]


def _is_id(text):
    return isinstance(text,str) and _ID.fullmatch(text) is not None


def _number(n):
    return n if type(n) is int and 0 <= n < (1 << 40) else None


class Sink:
    def __init__(self, root, raw_thread=None, *, max_items=128, clock=time.time, start=True):
        self.root=Path(root).absolute()
        self.raw_thread=raw_thread if raw_thread=='*' or _is_id(raw_thread) else None
        self.key=secrets.token_bytes(32)
        self.clock=clock
        self.queue=queue.Queue(maxsize=max_items)
        self.dropped=0
        self.write_errors=0
        if start:
            threading.Thread(target=self._run,name="mindtrace-entry-diagnostics",daemon=True).start()

    def offer(self, item):
        try:
            self.queue.put_nowait(item)
        except queue.Full:
            self.dropped+=1

    def _directory(self, kind, utc_day=None):
        path=self.root/kind
        if utc_day is not None:
            path/=utc_day
        if path.resolve() != path:
            raise OSError("diagnostic path is not a direct directory")
        return path

    def _write(self, kind, data, now):
        day=datetime.fromtimestamp(now,timezone.utc).strftime("%Y-%m-%d")
        parent=self._directory(kind,day)
        parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        dest=parent/(secrets.token_hex(12)+".json")
        fd=os.open(dest,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as stream:
            json.dump(data,stream,ensure_ascii=True,separators=(",",":"))
        return dest

    def _prune(self, now):
        for kind,ttl in (("raw",86400),("turns",7*86400)):
            try:
                base=self._directory(kind)
                for day in base.iterdir():
                    if not _DAY.fullmatch(day.name) or not day.is_dir() or day.resolve()!=day:
                        continue
                    for p in day.iterdir():
                        if _FILE.fullmatch(p.name) and p.is_file() and p.resolve()==p:
                            try:
                                if now-p.stat().st_mtime >= ttl:
                                    p.unlink()
                            except OSError:
                                self.write_errors+=1
                    try:
                        day.rmdir()  # only empty directories
                    except OSError:
                        pass
            except FileNotFoundError:
                pass
            except Exception:
                self.write_errors+=1

    def _consume(self, item):
        try:
            row,raw=item
            now=self.clock()
            self._write("turns",row,now)
            if raw:
                self._write("raw",{"run":row["run"],"packets":[json.loads(v) for v in raw]},now)
        except Exception:
            self.write_errors+=1

    def _run(self):
        due=0
        while True:
            try:
                now=self.clock()
                if now >= due:
                    self._prune(now)
                    due=now+60
                try:
                    item=self.queue.get(timeout=60)
                except queue.Empty:
                    continue
                self._consume(item)
            except Exception:
                self.write_errors+=1
                time.sleep(1)


@_quiet
def from_env():
    if os.getenv("MT_ENTRY_DIAG") != "1" or not os.getenv("LOCALAPPDATA"):
        return None
    root=Path(os.environ.get("MT_DIAG_DIR",Path(os.environ["LOCALAPPDATA"])/"MindTrace"/"diagnostics"))
    raw=os.getenv("MT_ENTRY_DIAG_RAW_THREAD") if os.getenv("MT_ENTRY_DIAG_RAW")=="1" else None
    return Sink(root,raw_thread=raw)


@_quiet
def _start(sink,run,thread,text):
    if sink is None or not _is_id(run) or not _is_id(thread) or not isinstance(text,str) or len(text)>6000:
        return None
    row=dict(run=_digest(sink.key,run),thread=_digest(sink.key,thread),user_len=len(text),
             user_hash=_digest(sink.key,text),route="not_dispatched",expert=None,
             layer_before=None,layer_after=None,entry="NOT_EVALUATED",calls=[],validation=[])
    allow_raw=sink.raw_thread is not None and sink.raw_thread in ('*',thread)
    return _ACTIVE.set((sink,row,[],allow_raw,time.monotonic()))


@_quiet
def _end(token):
    if token is None:
        return
    sink,row,raw,_,start=_ACTIVE.get()
    _ACTIVE.reset(token)
    row["turn_ms"]=round((time.monotonic()-start)*1000,3)
    row["diagnostics_dropped_total"]=sink.dropped
    row["diagnostics_write_errors_total"]=sink.write_errors
    sink.offer((row,raw))


@contextmanager
def turn(sink,run,thread,text):
    token=_start(sink,run,thread,text)
    try:
        yield
    finally:
        _end(token)


def _quote(key,item,text):
    if not isinstance(item,dict):
        return dict(layer=None,quote_len=None,quote_hash=None,matches=None,shape_ok=False)
    layer,q=item.get("layer"),item.get("quote")
    clean_layer=layer if isinstance(layer,str) and layer in _LAYERS and layer!="L0" else None
    shape_ok=set(item)=={"layer","quote"} and clean_layer is not None and isinstance(q,str) and 2<=len(q)<=120
    return dict(layer=clean_layer,quote_len=len(q) if isinstance(q,str) else None,
                quote_hash=_digest(key,q) if isinstance(q,str) else None,
                matches=text.count(q) if isinstance(q,str) and q else None,shape_ok=shape_ok)


@_quiet
def packet(payload,ms,phase,text):
    active=_ACTIVE.get()
    if active is None:
        return
    sink,row,raw,allow_raw,_=active
    if len(row["calls"])>=12:
        return
    payload=payload if isinstance(payload,dict) else {}
    blocks=payload.get("content")
    valid_blocks=isinstance(blocks,list)
    blocks=blocks[:20] if valid_blocks else []
    # Select only the emit_handoff tool block, never text, reasoning, prompt or headers.
    emitted=[b for b in blocks if isinstance(b,dict) and b.get("type")=="tool_use" and b.get("name")=="emit_handoff"]
    first_tool=next((b for b in blocks if isinstance(b,dict) and b.get("type")=="tool_use"),None)
    tool=emitted[0] if emitted else None
    data=tool.get("input") if tool else None
    items=data.get("layer_materials") if isinstance(data,dict) else None
    items_ok=isinstance(items,list)
    quotes=[_quote(sink.key,item,text) for item in items[:8]] if items_ok else []
    usage=payload.get("usage")
    usage=usage if isinstance(usage,dict) else {}
    stop=payload.get("stop_reason")
    if not isinstance(stop,str) or stop not in _STOPS:
        stop=None
    outcome=("BAD_SHAPE" if not valid_blocks or (tool is not None and not isinstance(data,dict))
             else "NO_HANDOFF" if not emitted else "RECEIVED")
    l1_submitted=any(isinstance(i,dict) and i.get("layer")=="L1" and isinstance(i.get("quote"),str)
                     and bool(i["quote"]) for i in items[:8]) if items_ok else False
    row["calls"].append(dict(phase=phase,stop=stop,elapsed_ms=_number(ms),
        input_tokens=_number(usage.get("input_tokens")),output_tokens=_number(usage.get("output_tokens")),
        handoff=outcome, selected_emit_handoff=first_tool is not None and first_tool is tool,
        materials_shape_ok=items_ok and len(items)<=8 and all(q["shape_ok"] for q in quotes),
        layer_materials_count=len(items) if items_ok else None,
        l1_submitted=l1_submitted,
        l1_status="L1_SUBMITTED" if l1_submitted else "NO_L1_SUBMITTED",quotes=quotes))
    if allow_raw and tool is not None and len(raw)<6:
        captured=json.dumps(tool,ensure_ascii=True,separators=(",",":"))
        if len(captured)<=65536:
            raw.append(captured)


@_quiet
def entry_extract(code, ms, stop, usage, *, phase="l0_entry_extract"):
    active = _ACTIVE.get()
    if active is None or len(active[1]["calls"]) >= 12:
        return
    usage = usage if isinstance(usage, dict) else {}
    details = usage.get("prompt_tokens_details")
    details = details if isinstance(details, dict) else {}
    active[1]["calls"].append(dict(
        phase=phase, stop=stop if stop in ("stop","length","content_filter") else None,
        elapsed_ms=_number(ms), input_tokens=_number(usage.get("prompt_tokens")),
        output_tokens=_number(usage.get("completion_tokens")),
        cache_read_tokens=_number(details.get("cached_tokens")), extraction=code,
        handoff=None, quotes=[]))


@_quiet
def fault(code,ms,phase):
    active=_ACTIVE.get()
    if active is not None and len(active[1]["calls"])<12:
        active[1]["calls"].append(dict(phase=phase,stop=None,elapsed_ms=_number(ms),
            input_tokens=None,output_tokens=None,handoff=code,quotes=[]))


@_quiet
def expert(role):
    active=_ACTIVE.get()
    if active is not None and role in _ROUTES:
        active[1]["expert"]=role


@_quiet
def gate(code):
    active=_ACTIVE.get()
    if active is not None and active[1]["entry"]!="ENTRY_GATE_STOPPED":
        active[1]["entry"]=code


@_quiet
def row_result(item,text,code):
    active=_ACTIVE.get()
    if active is not None and len(active[1]["validation"])<8:
        active[1]["validation"].append(dict(_quote(active[0].key,item,text),code=code))


@_quiet
def outcome(before, after, result):
    active=_ACTIVE.get()
    if active is not None:
        row=active[1]
        route=result.get("route")
        row["route"]=route if route in _ROUTES else "unknown"
        row["layer_before"]=before if before in _LAYERS else None
        row["layer_after"]=after if after in _LAYERS else None

@_quiet
def phase(tools, tool_result):
    active=_ACTIVE.get()
    if active is None:
        return None
    name=tools[0].get("name") if tools and isinstance(tools[0],dict) else None
    if name in ("assess_confirmation","assess_partial_recovery","repair_confirmation_offer"):
        return name
    if tool_result:
        return "tool_result"
    if not active[1]["calls"]:
        return "first"
    return "retry"
