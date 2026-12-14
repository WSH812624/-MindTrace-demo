"""Event-bound preview cards with separate displayed material and response provenance."""
import copy
import os
import re
import time
import uuid

from src import deep_entry_extract as deep, summary_confirmation as summary, summary_events as events
from src import trace_notes as notes
from src.state_store import effective_confirmed_layers

TITLES = dict(zip(("L1","L2","L3","L4","L5","L6"), (*summary.TITLES, "你在用的规矩", "你对自己的看法")))
REQUEST = re.compile(r"总结|小结|分析|建议|梳理|怎么办|捋一捋")

def enabled():
    return os.getenv("MT_NATURAL_SIX") == "1" and summary.enabled()

def deep_enabled():
    return enabled() and os.getenv("MT_DEEP_INDEPENDENT") == "1"

def collect(state, thread, text, reply, sanitizer):
    from src.material_flow import review_hold
    if not enabled() or not summary._safe(state) or review_hold(text,state) or (state.get("_trace_turn") or {}).get("preview_disputed"):
        return None
    scope = events.current(state).get("id")
    if not scope or (state.get("_trace_turn") or {}).get("summary_mixed"):
        return None
    confirmed = effective_confirmed_layers(state)
    rows = {}
    for layer in TITLES:
        if layer in confirmed:
            continue
        for row in reversed(notes._materials_for_layer(state, layer)):
            if row.get(events.ROW) == scope:
                if layer in deep.CATEGORY and not row.get("independent_basis"):
                    continue
                rows[layer] = row
                break
    request = REQUEST.search(text) and not re.search(r"不要|不用|不想|先别",text)
    shallow = []
    for layer in summary.LAYERS:
        if layer in confirmed:
            continue
        if layer not in rows:
            break
        shallow.append(layer)
    if shallow and (request or set(summary.LAYERS) <= confirmed.union(shallow)):
        layers = shallow
    elif deep_enabled():
        layers = [layer for layer in ("L5","L6") if layer in rows][:1]
    else:
        layers = []
    if not layers:
        return None
    items = [summary._item(layer, rows[layer]) for layer in layers]
    key = [item["material"] for item in items]
    if key in state.get("preview_offered", []):
        return None
    parts = [TITLES[layer]+"：「"+rows[layer]["original_quote"]+"」" for layer in layers]
    if request and layers[0] in summary.LAYERS:
        advice = "".join(piece for piece in re.findall(r"[^。！？?!]+[。！？?!]?",reply) if not piece.endswith(("？","?"))).strip()
        if not advice:
            advice = "可以先把这次发生的事和当时的念头分开记下来，看看哪一步最影响你。"
        if advice and sanitizer(advice):
            parts.append(advice)
    shown = "\n\n".join(parts+["我这样理解，准吗？"])
    if not sanitizer(shown):
        return None
    mark = dict(id=uuid.uuid4().hex, version=1, items=items, hash=notes.fingerprint(shown),
                thread=thread,cycle=state["cycle"],event=scope,expires=time.time()+summary.TTL,
                generation=notes.controls(state).get("generation",0),display_message_id="a_"+uuid.uuid4().hex)
    state.setdefault("preview_offered",[]).append(key)
    return shown,mark

def acknowledge(state,thread,text,model):
    last=(state.get("dialog") or [{}])[-1]
    mark=last.get("preview_card")
    from src.material_flow import review_hold
    if not enabled() or not mark or not summary._safe(state) or review_hold(text,state):
        return
    if (last.get("message_id")!=mark["display_message_id"] or notes.fingerprint(last["text"])!=mark["hash"]
            or mark["thread"]!=thread or mark["cycle"]!=state["cycle"] or mark["expires"]<=time.time()
            or mark["generation"]!=notes.controls(state).get("generation",0)
            or any(not summary._row(state,item) for item in mark["items"])):
        return
    clauses=summary.number_reply(text)
    shallow=all(i["layer"] in summary.LAYERS for i in mark["items"])
    payload=dict(non_objection=not shallow,object_id=mark["id"],version=1,clauses=clauses,
                 items=[dict(id=i["id"],quote=summary._raw(summary._row(state,i))) for i in mark["items"]])
    from src.model_client import ModelUnavailable
    try:
        verdict=summary.validate_review(payload,model.call("","",summary_review=payload).tool_use)
    except ModelUnavailable:
        return
    if not verdict or mark["expires"]<=time.time():
        return
    if verdict["replacement_clause"] is not None or verdict["disputed"] or any(x["label"]=="contradict" for x in verdict["labels"]):
        state["_trace_turn"]["preview_disputed"]=True
        from src.deep_inference import row_for
        for item in mark["items"]:
            row=row_for(state,item) if item.get("inference") else None
            if row:
                row["revoked"]=True
        return
    if shallow and not ("accept" in {r["label"] for r in verdict["labels"]}
                        and all(r["label"] in summary.PASS_LABELS for r in verdict["labels"])):
        return
    if not summary._safe(state) or any(not summary._row(state,i) for i in mark["items"]):
        return
    turn=state["_trace_turn"]
    for item in mark["items"]:
        layer=item["layer"]
        receipt=dict(version=summary.VERSION,id=uuid.uuid4().hex,outcome="confirmed",cycle=state["cycle"],
                     layer=layer,object_id=item["id"],summary_id=mark["id"],summary_version=1,
                     display_message_id=mark["display_message_id"],question_sha256=mark["hash"],item=copy.deepcopy(item),
                     response=text,response_source=turn["message_id"],acceptance="affirmation" if shallow else "no_objection",
                     response_provenance=dict(message_id=turn["message_id"],start=0,end=len(text),message_sha256=notes.fingerprint(text)))
        receipt["response_kind"]=("explicit_assent" if any(c["label"]=="accept" for c in verdict["labels"]) else "not_disputed")
        receipt["claim_origin"]="assistant_inference" if item.get("inference") else "user_quote"
        receipt["card_binding"]=dict(thread=thread,event=mark["event"],card_id=mark["id"],
                                     item_id=item["id"],card_version=mark["version"])
        if item.get("inference"):
            from src import deep_inference
            row=deep_inference.row_for(state,item)
            row.update(card_binding=copy.deepcopy(receipt["card_binding"]),display_message_id=mark["display_message_id"],display_hash=mark["hash"])
            receipt["version"]=deep_inference.VERSION
        state["layer_history"].append(dict(layer=layer,status="confirmed",cycle=state["cycle"],confirmation=receipt))
        if item.get("inference"):
            continue
        quotes=state.setdefault("layer_evidence",{}).setdefault(layer,[])
        quote=summary._raw(summary._row(state,item))
        if quote not in quotes:
            quotes.append(quote)
    if state["layer"] in effective_confirmed_layers(state):
        state["status"]="confirmed"
    active = effective_confirmed_layers(state)
    for layer in TITLES:
        if layer not in active:
            break
        state.update(layer=layer,status="confirmed")
