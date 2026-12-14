"""Reuse one immediately preceding action only after an explicit same-event reopen."""
import copy
import datetime as dt
import re
import uuid

from src import claim_guard, material_flow as flow, summary_confirmation as stage, trace_notes as n
from src.state_store import effective_confirmed_layers, merge_handoff

_CHOICE = re.compile(
    r"^(?:现在我|我(?:现在)?)(?:想|愿意)(?:接着|继续|再)?"
    r"(?:弄清楚?|弄明白|搞清楚?|接着探索)"
    r"(?:刚才(?:说的)?(?:那件事|这件事|那段话)|这件事)(?:了|吧)?[。！!]?$"
)
_LISTEN = re.compile(
    r"^(?:我(?:现在|这会儿)?(?:只|就)想(?:先)?(?:说说|吐槽一下|聊聊|发泄一下)|(?:你)?先听我说说)"
    r"[，,](?:先)?(?:不用|不要|别|不想)(?:再)?分析[。！!]$"
)
_DONE = re.compile(
    r"我(?:当时|刚才|那会儿)?(?:把|将)[\u3400-\u9fff]{2,24}"
    r"(?:(?:关上了|合上了|放下了|收起来了|收好了|挪开了)|"
    r"(?:放回了|放进了|塞进了|挪到了|推回了)[\u3400-\u9fff]{2,16})"
)
_UNCLEAR = re.compile(
    r"好像|似乎|可能|据说|听说|转述|原话|别人|他说|她说|假设|设想|想象|模拟|梦里|编的|没做|"
    r"小说|戏里|剧情|剧本|比喻|话题|关系的门|心门|记忆里的|假装|"
    r"打算|准备|想把|如果|以后|明天|下次|另一件事|另外|在小说里|不许|不要记|不许留"
)
_UNUSABLE_REPLY = re.compile(r"安全|危机|暂时不可用|没能正常返回|没有收到|断开|没拿到完整")


def _scope(state):
    return (stage._safe(state) and state.get("layer")=="L0" and not effective_confirmed_layers(state)
            and not (n.latest_confirmation_prompt(state) or {}).get("targets")
            and not n._materials_for_layer(state,"L1"))


def _action(raw):
    if not isinstance(raw,str) or not 10<=len(raw)<=180 or _UNCLEAR.search(raw) or n.REFUSE.search(raw) or n.WITHDRAW.search(raw):
        return None
    lead=re.match(r"^[^。！？!?\r\n]+[。！!]",raw)
    if not lead or not _LISTEN.fullmatch(lead.group()):
        return None
    answer=raw[lead.end():].strip().rstrip("。！!")
    if re.search(r"(?:又|再|顺手|然后|接着)(?:继续)?(?:我)?(?:把|将|关|开|拿|丢|推)",answer):
        return None
    return answer if _DONE.fullmatch(answer) else None


def propose(state,thread,text,sanitize,refresh):
    if not stage.enabled() or not _CHOICE.fullmatch(text.strip()) or flow.explicit_hold(text) or not _scope(state):
        return None
    authority=refresh()
    if (any(authority.get(k)!=state.get(k) for k in ("dialog","cycle","layer","status","risk"))
            or n.controls(authority).get("generation",0)!=n.controls(state).get("generation",0)):
        return None
    state=n.refresh_controls(state,authority)
    if not _scope(state):
        return None
    try:
        age=(dt.datetime.now()-dt.datetime.fromisoformat(authority["last_active"])).total_seconds()
    except (KeyError,ValueError,TypeError,OverflowError):
        return None
    if not 0<=age<=min(300,stage.TTL):
        return None
    tail=(state.get("dialog") or [])[-2:]
    if len(tail)!=2 or [m.get("role") for m in tail]!=["user","assistant"]:
        return None
    original,reply=tail
    if any(reply.get(k) for k in ("stage_summary_offer","user_switch")) or _UNUSABLE_REPLY.search(reply.get("text","")):
        return None
    raw=original.get("text","")
    quote=_action(raw)
    if quote is None or raw.count(quote)!=1 or n.blocked(state,quote):
        return None
    # The transcript already kept the prior user message. A source id may be
    # attached now, after the user explicitly opted back into this exploration.
    # Never assign a new id to bypass a restricted old id.
    new=copy.deepcopy(state)
    source=new["dialog"][-2]
    sid=source.get("message_id")
    if sid is not None and (not isinstance(sid,str) or not sid):
        return None
    if sid and sid in n.controls(new).get("blocked_sources",[]):
        return None
    if sid is None:
        sid="u_"+uuid.uuid4().hex
        source["message_id"]=sid
    historical=copy.deepcopy(new)
    historical["_trace_turn"]=dict(message_id=sid,text=raw,generation=n.controls(new).get("generation",0))
    rows=flow.grounded_rows(historical,[dict(layer="L1",quote=quote)],raw)
    if len(rows)!=1:
        return None
    flow.store_grounded(new,rows)
    request=dict(layer="L1",status="pending",next="trace",evidence=[])
    h,errs,receipt,allowed=claim_guard.prepare_trace(new,request,text,"trace")
    if errs or receipt or not allowed:
        return None
    new,errs=merge_handoff(new,h,"",role="trace")
    if errs or new.get("layer")!="L1" or new.get("status")!="pending" or effective_confirmed_layers(new):
        return None
    items=[stage._item("L1",rows[0][1])]
    shown=stage._render(new,items)
    if not shown or not sanitize(shown):
        return None
    return stage._offer(new,thread,text,items)
