"""Recover model-omitted routing fields before the existing guards.

The semantic signal is optional; no inferred assent, risk writes, new
state, extra provider request, or new permission to move a cursor.
"""
from src import business_rules as br
from src import trace_notes
from src.state_store import effective_confirmed_layers


ENTRY_ANCHOR = "_trace_entry_anchor"


def entry_scope(state):
    return (state.get("layer") == "L0" and state.get("risk") not in ("low", "high")
            and state.get("status") not in ("paused", "aborted") and not state.get("safety_check"))


def entry_intent(handoff, user_text):
    flow = (handoff or {}).get("trace_flow")
    if (not isinstance(flow, dict) or set(flow) != {"intent", "target_layer", "user_quote"}
            or flow["target_layer"] != "L1" or flow["intent"] not in ("explore", "hold")):
        return None
    quote = flow["user_quote"]
    if flow["intent"] == "hold" and quote == "":
        return "hold"
    if isinstance(quote, str) and 2 <= len(quote.strip()) <= 180 and quote in user_text:
        return flow["intent"]
    return None


def seal_entry(state, handoff, text):
    # The exact action remains in the existing user message, not copied as new evidence.
    # Only the just-authorized turn may supply a historical action for this route.
    if (not entry_scope(state) or state.get("next") != "trace"
            or entry_intent(handoff, text) != "explore"):
        return
    message = state["dialog"][-2]
    original = message["text"]
    for q in (handoff or {}).get("evidence", []):
        if isinstance(q, str) and 4 <= len(q.strip()) <= 120 and q in original and not trace_notes.blocked(state, q):
            start = original.index(q)
            message[ENTRY_ANCHOR] = {"cycle":state["cycle"], "source":trace_notes.fingerprint(original),
                                    "start":start, "end":start+len(q)}
            break


def has_entry_anchor(state):
    dialog = state.get("dialog") or []
    if state.get("next") != "trace" or len(dialog) < 2 or dialog[-2].get("role") != "user":
        return False
    msg = dialog[-2]
    mark = msg.get(ENTRY_ANCHOR)
    text = msg.get("text", "")
    if (not isinstance(mark, dict) or mark.get("cycle") != state.get("cycle")
            or mark.get("source") != trace_notes.fingerprint(text)):
        return False
    start, end = mark.get("start"), mark.get("end")
    return (type(start) is int and type(end) is int and 0 <= start < end <= len(text)
            and 4 <= len(text[start:end].strip()) <= 120 and not trace_notes.blocked(state, text[start:end]))


def field():
    return {"type":"object","additionalProperties":False,
            "required":["intent","user_quote","target_layer"],
            "description":"可选交接信号，不是认可。explore 仅用于 L0：用户确实想弄明白或明确接着探索；"
                          "advance 仅用于当前层在本轮之前已有效确认且用户愿意自然往下走。"
                          "只讲经历、拒记、暂停、否定、转题、泛泛附和或语境不明，不得填 explore/advance。"
                          "按整句与上一句判断，不按固定词。引用本轮用户原话作为意愿依据。",
            "properties":{
                "intent":{"type":"string","enum":["explore","advance","hold"]},
                "user_quote":{"type":"string","minLength":0,"maxLength":180},
                "target_layer":{"type":"string","enum":list(br.LAYERS[1:])}
            }}


def hint(state, role):
    layer = state.get("layer")
    if state.get("risk") in ("low","high") or state.get("status") in ("paused","aborted"):
        return ""
    if layer == "L0":
        return ("【探索交接】emit_handoff 必填 trace_flow，target_layer 填 L1。看整句话和入口上一问的语境："
                "用户确实想理解或在继续同一件事的探索才填 explore，从本轮逐字摘取 user_quote；"
                "只记录、转话题、暂停或意愿不明填 hold，user_quote 可留空。不要按关键词决定。"
                "本轮用户已说出一项具体行为时，将动作的逐字原话作为 evidence 第一项；没有就不造。"
                "已有已核实的同次行为时，不要求重复原话。进入探索不等于正式确认。")
    if role != "trace" or layer not in br.LAYERS[1:]:
        return ""
    confirmed = layer in effective_confirmed_layers(state)
    if confirmed and layer != "L6":
        following = br.LAYERS[br.LAYERS.index(layer)+1]
        return (f"【相邻推进】{layer} 已有效确认。只有用户愿意继续且有依据，才提出到 {following} 的 trace_flow。"
                "不要重复核对已确认解释，不把本轮或上一层的认可借给下一层。")
    if not confirmed and trace_notes.has_offer_basis(state):
        return ("【核对机会】本层已有可引用的核实原话。如果材料已能支持一个具体解释，可用自然语言提出一个"
                "供用户核对的暂时理解，并交现有核对对象字段；不用补齐辅助细节。不够就继续聊，不强行确认。")
    return ""


def recover(state, handoff, user_text, role):
    """Translate a verified request to normal handoff fields; existing guards decide."""
    flow = handoff.get("trace_flow")
    if (not isinstance(flow,dict) or set(flow) != {"intent","user_quote","target_layer"}
            or state.get("risk") in ("low","high") or handoff.get("risk") in ("low","high")
            or state.get("status") in ("paused","aborted")
            or handoff.get("status") not in (None,br.UPSTREAM,"pending")
            or handoff.get("cycle",br.UPSTREAM) not in (br.UPSTREAM,state.get("cycle"))
            or state.get("safety_check") or trace_notes.request_is_stale(state)
            or trace_notes.REFUSE.search(user_text) or trace_notes.requests_withdrawal(user_text)):
        return handoff
    if state.get("layer") == "L0" and entry_intent(handoff, user_text) == "hold":
        if role == "trace" and handoff.get("next") in (None, "trace", "end"):
            return {k:v for k,v in handoff.items() if k not in ("next", "layer", "status")}
        return dict(handoff, next="end") if handoff.get("next") in (None, "trace", "end") else handoff
    quote = flow["user_quote"]
    if (not isinstance(quote,str) or not 2 <= len(quote) <= 180 or not quote.strip()
            or quote not in user_text or trace_notes.blocked(state,quote)):
        return handoff
    layer, intent, target = state.get("layer"), flow["intent"], flow["target_layer"]
    if role == "mirror":
        if layer == "L0" and intent == "explore" and target == "L1" and handoff.get("next") in (None,"end"):
            # Route only. Mirror still has no authority to change layer or status.
            return dict(handoff,next="trace")
        return handoff
    if (role != "trace" or layer not in br.LAYERS[:-1]
            or handoff.get("layer") not in (None,br.UPSTREAM,layer)
            or handoff.get("next") not in (None,"trace") or handoff.get("confirmation_review") is not None):
        return handoff
    if target != br.LAYERS[br.LAYERS.index(layer)+1]:
        return handoff
    if layer == "L0":
        evidence = handoff.get("evidence")
        current_action = isinstance(evidence, list) and any(
            isinstance(q, str) and 4 <= len(q.strip()) <= 120
            and q in user_text and not trace_notes.blocked(state, q) for q in evidence)
        if intent != "explore" or not (current_action or has_entry_anchor(state)):
            return handoff
    elif (intent != "advance" or state.get("risk") != "none"
            or layer not in effective_confirmed_layers(state)):
        return handoff
    return dict(handoff,layer=target,status="pending",next="trace")
