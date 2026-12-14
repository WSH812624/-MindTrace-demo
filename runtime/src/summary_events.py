"""Server-owned conversational event scopes for cross-turn stage summaries.

An event ID records uninterrupted conversation, not an inferred identity or a
claim of semantic certainty. Observed boundaries and mixed-event turns fail
closed. Neither the model nor a client can stamp a source row with this ID.
"""
import os
import re
import uuid

from src import business_rules as br

STATE = "stage_summary_event"
ROW = "summary_event"
_BREAK = re.compile(
    r"换(?:个|一个|一下)?(?:话题|例子)|聊点别的|先不说这个|不聊这个|说点别的|聊别的|"
    r"另(?:外)?一(?:次|件事|个例子|个场景|段经历)|另(?:一)?个话题|"
    r"(?:下|新|不同)(?:的)?一?(?:件事|个例子|个场景)|回到(?:上一次|上一件事|另一个话题)|"
    r"重新开始|从头说"
)
_CONFIRMED_SAME = re.compile(
    r"(?:这些|这几(?:条|层|句|段)|刚才这些|上面这些)(?:原话|线索|材料|内容|话)?"
    r"(?:说的|记录的)?(?:确实|其实)?(?:都|全都)?(?:是|属于|说的是|在说|来自)(?:刚才的?)?同一件事"
)
_SPECIAL_START = ("我想","我想换","咱们","我们","先","接下来","现在","要不","嗯","对","可以","不过","但是")


_RETURN_REQUEST = re.compile(
    r"(?:我(?:想|要)|咱们|我们|能不能|可以)?(?:先)?(?:回到|接着聊|继续说)"
    r"(?:上一件事|刚才那件事|上个话题|前一件事)(?:[，,]就是[^？！?]+)?[。？！?吧]*"
)

def return_request(text):
    return bool(_RETURN_REQUEST.fullmatch((text or "").strip()))


def event_break(text):
    return bool(_BREAK.search(text or "") or any(x in (text or "") for x in (*br.USER_INTENT_SWITCH,*br.USER_INTENT_RESTART)))


def _mixed_at(text,match):
    if not match:
        return False
    before=text[:match.start()].strip(" ，、。？！；：")
    if len(before)>10 or (len(before)>5 and not before.startswith(_SPECIAL_START)):
        return True
    tail=text[match.end():]
    extra=_BREAK.search(tail)
    return bool(extra and len(tail[:extra.start()].strip(" ，、。？！；："))>8)


def current(state):
    scope=state.get(STATE)
    if isinstance(scope,dict) and scope.get("cycle")==state.get("cycle") and isinstance(scope.get("id"),str):
        return scope
    return {}


def prepare(state,text,thread):
    """Called once on the original user message, before any model or fallback."""
    if os.getenv("MT_STAGE_SUMMARY_CONFIRM")!="1" and STATE not in state:
        return
    scope=current(state)
    match=_BREAK.search(text)
    from src.material_flow import natural_enabled
    is_break=event_break(text) and not (natural_enabled() and scope and return_request(text))
    if not scope or scope.get("thread")!=thread or is_break:
        # Old, ungrouped evidence is only eligible for the explicit migration
        # path if we have not actually observed a boundary or session mismatch.
        visible_clean=not any(event_break(m.get("text","")) for m in state.get("dialog",[])
                              if m.get("role")=="user")
        fresh=dict(cycle=state.get("cycle"),thread=thread,id="event_"+uuid.uuid4().hex,
                   legacy_allowed=bool(visible_clean and not is_break and not state.get(STATE)))
        state[STATE]=fresh
        scope=fresh
    turn=state.get("_trace_turn")
    if isinstance(turn,dict):
        # A single user message can mention two incidents. Do not attach any
        # extracted quotes from that ambiguous message to the active scope.
        turn["summary_mixed"]=_mixed_at(text,match)
        if not turn["summary_mixed"]:
            turn["summary_event"]=scope["id"]


def stamp(state,layer,row):
    if layer not in ("L1","L2","L3","L4"):
        from src.material_flow import natural_enabled
        if not natural_enabled() or layer not in ("L5","L6"):
            return
    scope=current(state)
    turn=state.get("_trace_turn") or {}
    source=row.get("source") or {}
    if (scope and turn.get("summary_event")==scope["id"]
            and turn.get("message_id") and source.get("message_id")==turn["message_id"]):
        row[ROW]=scope["id"]


def legacy_attested(text):
    return bool(_CONFIRMED_SAME.search(text or "") and not event_break(text)
                and not re.search(r"不是|不都|不全|不一定|不确定|吗[？?]?",text))


def new_event(state,text,thread):
    import copy
    from src import trace_notes
    newer=copy.deepcopy(state)
    current_cycle=state.get("cycle","c1")
    number=int(current_cycle[1:]) if current_cycle.startswith("c") and current_cycle[1:].isdigit() else 1
    newer.update(cycle="c"+str(number+1),layer="L0",status=br.UPSTREAM,next=br.UPSTREAM,
                 evidence=[],layer_evidence={},archetype=br.UPSTREAM,counter_examples=[])
    newer.pop("pending_reaction",None)
    newer=trace_notes.begin_turn(newer,text)
    prepare(newer,text,thread)
    return newer
