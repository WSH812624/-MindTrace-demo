"""Single-turn source material and program-owned progression for the preview."""
import re
from src import business_rules as br, trace_notes as n
from src.state_store import effective_confirmed_layers
from src import entry_diagnostics as diag

BUCKETS = dict(zip(br.LAYERS[1:],(
    "response","trigger","current_function","formation_factors","maintaining_factors","change_target")))
NAMES = dict(zip(br.LAYERS[1:],("行为","情境","感受","念头","规则","根源")))
OPT_OUT = re.compile(r"只想(?:记|记录|说说|聊聊)|(?:不用|不要|不想|别)(?:再|继续)?(?:分析|追问|深挖)|先不聊|换个话题")
GREETING = re.compile(r"(?:你好(?:呀|啊|哦)?|您好|早安|早上好|晚安|嗨|哈喽|在吗|嗯+|对(?:呀|啊)?|谢谢|hello|hi)[\s。！？!?,，]*",re.I)
GUIDE = (
    "【六层只提交最低原话】继续自然接话。layer_materials 是本轮用户原话片段，可跨层；程序开层，"
    "不要填 layer、next、trace_flow 或用轮数决定。没有明确材料、闲聊、只想记录、转题时填空表。"
    "L1=这次实际做了什么或具体没做；L2=场景或触发，后补也收；"
    "L3=自己的感受或身体体验，混合的尽量用包含两种感受的连续原话，分开说则都收；"
    "L4=当时的念头，不混同事后分析；L5=用户自己的准则或条件；L6=用户亲口表达的根本判断，不能替他命名。"
    "证据逐字照抄本轮，不复制历史、套话或助手解释。已有线索直接用于自然追问，不等盖章。"
    "正式确认只核对当前层的一个具体理解，走原来的对象和独立复核；对话可以往更深处问，不冒充已确认。"
)


def explicit_hold(text):
    return bool(OPT_OUT.search(text) or n.REFUSE.search(text) or n.requests_withdrawal(text))


def unbound_shallow_offer(reply,rejected):
    if not isinstance(reply,str):
        return False
    presented=bool(re.search(r"(?:L[1-4]|行为|情境|感受|当时的?念头)\s*[：:]|(?:你(?:其实|就是|当时|心里)|我的理解)[^。！？]{0,70}(?:对吗|是吗|认同吗|准吗|贴合吗)",reply))
    return (presented or bool(rejected) and any(q in reply for q in rejected)) and bool(
        re.search(r"对吗|是吗|认同吗|准吗|贴合|对不对|核对|确认|理解得对",reply))
    
def review_hold(text,state):
    """Do not spend a pending receipt on a request to pause or stop."""
    return (state.get("status") in ("paused","aborted") or
            bool(re.search(r"(?:先|暂时)?(?:暂停|停止)(?:分析|溯源|核对|讨论)?|先不聊|先停一下|先别(?:分析|继续|问)",text)))

def can_intake(state,text):
    return (state.get("layer")=="L0" and state.get("risk") not in ("low","high")
            and state.get("status") not in ("paused","aborted") and not state.get("safety_check")
            and len(text.strip(" 。！？!?"))>=5 and not GREETING.fullmatch(text.strip())
            and not explicit_hold(text))


def doubt_about_how(text):
    return (bool(re.search(r"(?:不知道|不清楚|拿不准)(?:到底)?(?:我)?(?:该|要)?怎么做",text))
            and not re.search(r"(?:请|麻烦|直接|只想|给我|帮我).{0,9}(?:建议|方案|步骤|怎么做|实验)",text)
            and not any(w in text for w in br.ROUTE_KEYWORDS["plan"] if w!="怎么做"))


def schema(old):
    props=old["input_schema"]["properties"]
    names=("risk","confirmation_offer","confirmation_review","confirmation_followup","sample_draft","sample_review")
    keep={x:props[x] for x in names if x in props}
    keep["status"]=dict(type="string",enum=["paused","aborted"],
                       description="仅当既有安全流程需要暂停或中止时填写，绝不用于确认。")
    keep["layer_materials"]=dict(type="array", maxItems=8, items=dict(
        type="object",additionalProperties=False,required=["layer","quote"],properties=dict(
            layer=dict(type="string",enum=list(BUCKETS)),
            quote=dict(type="string",minLength=2,maxLength=120,
                       description="同一事件中本轮用户逐字原话。"))))
    return dict(old,input_schema=dict(type="object",properties=keep,required=["layer_materials"],
                                      additionalProperties=False))


_L6_EXTERNAL_CLAUSE = re.compile(
    r"(?:^|[。！!？?；;\n])\s*(?:(?:有|我)?(?:同事|朋友|室友|同学|家人|对方|别人|他|她)"
    r"(?:当时|后来)?(?:跟我|对我)?(?:说|提到|告诉我)|是(?:同事|朋友|室友|同学)告诉我的)[：:]\s*"
)
_L6_OWN_RETURN = re.compile(r"[，,；;]\s*(?:(?:但|不过|至于)\s*)?我(?:自己|本人)(?:的(?:观点|看法|想法)|是|其实|现在|[，,：:])")
_L6_CLAUSE_END = re.compile(r"[。！!？?；;\r\n]")
_L6_QUOTE_CLOSE={"「":"」","『":"』","“":"”","‘":"’",chr(34):chr(34)}


def _external_self_view(text,quote):
    """An original span is not a report about the current user if someone else said it."""
    left=text.index(quote)
    right=left+len(quote)
    for mark in _L6_EXTERNAL_CLAUSE.finditer(text):
        start=mark.end()
        if start>=len(text):
            continue
        close=_L6_QUOTE_CLOSE.get(text[start])
        closing=text.find(close,start+1) if close else -1
        tail=text[start:]
        end=_L6_CLAUSE_END.search(tail)
        own=_L6_OWN_RETURN.search(tail)
        stop=closing+1 if closing>=0 else start+min([m.start() for m in (end,own) if m]+[len(tail)])
        if left<stop and right>start:
            return True
    return False


_L6_OWN_REPEAT_HEAD = re.compile(
    r"[。；;]\s*(?:但|不过|而)?\s*我(?:自己|本人)"
    r"(?:也一直觉得|现在也认为|也认同|也这么认为)[：:]\s*"
)


def _owned_l6_repeat_offset(text, quote):
    """Exactly two direct quotes: an external speaker then an explicit self-adoption."""
    if text.count(quote) != 2:
        return None
    first = _L6_EXTERNAL_CLAUSE.match(text)
    if not first:
        return None
    seen = first.end()
    closer = _L6_QUOTE_CLOSE.get(text[seen:seen+1])
    if closer is None or not text.startswith(quote + closer, seen+1):
        return None
    second = _L6_OWN_REPEAT_HEAD.match(text, seen+len(quote)+2)
    if not second:
        return None
    start = second.end()
    closer = _L6_QUOTE_CLOSE.get(text[start:start+1])
    if closer is None or not text.startswith(quote + closer, start+1):
        return None
    if not re.fullmatch(r"[。.!！]?\s*",text[start+len(quote)+2:]):
        return None
    return start + 1


_OLD_ANALOGY = re.compile(
    r"^(?:(?:前面|之前|刚才)那件事|上一件事)(?:里的?(?:那句|那段话))?[，, ]*(?:我)?"
    r"(?:只是|只是想|仅仅是|只)(?:拿来|用来)?(?:打(?:个)?比方|举(?:个)?例(?:子)?|做(?:个)?对照)"
    r"(?=$|[：:，,。！？!?；; ])"
)
_BACK_TO_CURRENT = re.compile(
    r"(?:^|[。！？!?；;])\s*(?:可(?:是)?|但(?:是)?|不过)?[，, ]*"
    r"(?:这次|这回|现在这件事)(?:我说的是现在的事|是我自己的事|说的是现在这件|我说的是当前这件)"
    r"[：:，,]"
)


def analogy_prefix(text):
    if not _OLD_ANALOGY.match(text.strip()):
        return 0
    current=_BACK_TO_CURRENT.search(text)
    return current.end() if current else len(text)


def natural_enabled():
    from src.preview_cards import enabled
    return enabled()


def grounded_rows(state,data,text):
    """Shallow source material must be drawn from this user turn; never complete a missing layer here."""
    """Use the existing verified source/permission code for every fragment."""
    if not isinstance(data,list):
        diag.gate("NO_MATERIAL_ARRAY")
        return []
    diag.gate("MATERIAL_VALIDATION")
    out=[]
    excluded=analogy_prefix(text)
    for item in data[:8]:
        if not isinstance(item,dict) or not isinstance(item.get("layer"),str):
            diag.row_result(item,text,"BAD_SHAPE")
            continue
        layer,q=item["layer"],item.get("quote")
        owned_start = None
        if layer not in BUCKETS or not isinstance(q,str):
            code="BAD_SHAPE"
        elif q!=q.strip():
            code="QUOTE_PADDED"
        elif not 2<=len(q)<=120:
            code="QUOTE_LENGTH"
        elif (hits:=text.count(q))!=1 and not (layer=="L6" and (owned_start:=_owned_l6_repeat_offset(text,q)) is not None):
            code="QUOTE_NOT_FOUND" if hits==0 else "QUOTE_REPEATED"
        elif q in n.AGREEMENTS or GREETING.fullmatch(q):
            code="NOT_SUBSTANTIVE"
        elif n.blocked(state,q):
            code="SOURCE_RESTRICTED"
        elif excluded and (owned_start if owned_start is not None else text.find(q))<excluded:
            code="PRIOR_EVENT_ANALOGY_NOT_CURRENT"
        elif layer=="L6" and owned_start is None and _external_self_view(text,q):
            code="OTHER_SPEAKER_L6"
        elif any(layer==l and q==r["text"] for l,r in out):
            code="DUPLICATE_ROW"
        elif layer in ("L1","L6") and len(q)<4:
            code="QUOTE_SHORT_L1_L6"
        else:
            code=None
        if code:
            diag.row_result(item,text,code)
            continue
        bucket=BUCKETS[layer]
        raw=dict(text=q,evidence=[q],kind="user_report",disposition="candidate",proposed_layer=layer)
        validated=n.validate(state,{bucket:raw},text,"trace",l6_owned_start=owned_start).get(bucket)
        if validated:
            if natural_enabled():
                from src import summary_events
                summary_events.stamp(state,layer,validated)
                if layer in ('L5','L6'):
                    from src.claim_guard import independent_deep_basis
                    validated['independent_basis']=independent_deep_basis(state,layer,q,text)
            out.append((layer,validated))
        diag.row_result(item,text,"ACCEPTED" if validated else "SOURCE_REJECTED")
    return out


def exploration_layer(state):
    if state.get("risk") in ("low","high") or state.get("status") in ("paused","aborted"):
        return state.get("layer","L0")
    level=state.get("layer","L0")
    if level not in br.LAYERS:
        level="L0"
    # Cursor is derived, not a second state machine. Later isolated cues stay visible.
    for layer in br.LAYERS[br.LAYERS.index(level)+1:]:
        if not n._materials_for_layer(state,layer):
            break
        level=layer
    return level


def stage(state, handoff, text):
    h={}
    risk=handoff.get("risk",br.UPSTREAM)
    status=handoff.get("status")
    if risk in (br.UPSTREAM,"none","low","high"):
        h["risk"]=risk
    if status in ("paused","aborted"):
        h["status"]=status
    if risk in ("low","high") or status in ("paused","aborted"):
        return dict(h,next="heal"),[]
    if (risk not in (br.UPSTREAM,"none") or explicit_hold(text) or n.request_is_stale(state)
            or state.get("risk") in ("low","high") or state.get("status") in ("paused","aborted")
            or state.get("safety_check")):
        return h,[]
    rows=grounded_rows(state,handoff.get("layer_materials"),text)
    layer=state["layer"]
    confirmed=effective_confirmed_layers(state)
    target=br.LAYERS[br.LAYERS.index(layer)+1] if layer!="L6" else None
    current_target=[r["original_quote"] for l,r in rows if l==target]
    future=target is not None and (any(br.LAYERS.index(l)>=br.LAYERS.index(target) for l,_ in rows)
        or any(s in text for s in br.CONTINUE_MARKERS))
    target_exists=target is not None and (bool(current_target) or bool(n._materials_for_layer(state,target)))
    if (target and not handoff.get("confirmation_review") and
            ((layer=="L0" and current_target) or
             (layer!="L0" and layer in confirmed and future and target_exists
              and (target!="L6" or set(br.LAYERS[1:6]) <= confirmed)))):
        h.update(layer=target,status="pending",next="trace",evidence=current_target)
    return h,rows


def store_grounded(state,rows):
    if state.get("risk") in ("low","high") or state.get("status") in ("paused","aborted"):
        return
    for layer,row in rows:
        state["trace_notes"]=n.merge(state,{BUCKETS[layer]:row})

def _soft_cap(layer):
    import os
    if layer not in ("L0","L1","L2","L3","L4"):
        return None
    fallback = 3 if layer == "L0" else 4
    try:
        return min(12,max(1,int(os.environ.get("MT_EXPLORE_"+layer+"_TURNS",fallback))))
    except (ValueError,TypeError):
        return fallback


def _eligible_turn(text):
    return bool(isinstance(text,str) and len(text.strip(" 。，！？!?"))>=5
                and not GREETING.fullmatch(text.strip()) and not explicit_hold(text))


def _asked_and_answered(state,layer,current_text=None):
    # Reuse visible P02 targets only. A technical downgrade is not a response.
    history=list(state.get("dialog") or [])
    if current_text is not None:
        history.append(dict(role="user",text=current_text))
    active={row["material_id"] for row in n._materials_for_layer(state,layer)}
    out=set()
    for i,msg in enumerate(history[:-1]):
        if msg.get("role")!="assistant" or history[i+1].get("role")!="user":
            continue
        if any(t in (history[i+1].get("text") or "") for t in ("换个话题","另外一件事")):
            continue
        if i+2<len(history) and any(t in (history[i+2].get("text") or "")
                                   for t in ("没拿到完整回复","这轮连接出了问题","暂时无法确认安全状态")):
            continue
        binding=msg.get(n.BINDING) or {}
        if binding.get("question_sha256") != n.fingerprint(msg.get("text","")):
            continue
        for target in binding.get("targets",[]):
            if target.get("cycle")==state.get("cycle") and target.get("layer")==layer:
                material_id=target.get("basis_ref") or target.get("material_id") or (target.get("basis") or {}).get("material_id")
                if material_id in active:
                    out.add(material_id)
                else:
                    source=(target.get("source") or {}).get("message_id")
                    quote=target.get("source_quote") or target.get("quote")
                    for row in n._materials_for_layer(state,layer):
                        if (source and source==row["source"]["message_id"]) or (quote and quote==row["original_quote"]):
                            out.add(row["material_id"])
    return out


def budget(state,current_text):
    layer=state.get("layer","L0")
    suppressed=set()
    if state.get("risk") in ("low","high") or state.get("status") in ("paused","aborted") or state.get("safety_check"):
        return dict(hint="",deferred=[],suppressed=suppressed)
    confirmed=effective_confirmed_layers(state)
    deferred=[]
    for previous in ("L1","L2","L3","L4"):
        if previous not in confirmed:
            handled=_asked_and_answered(state,previous)
            if handled:
                deferred.append(previous)
                if previous==layer:
                    suppressed=handled
    cap=_soft_cap(layer)
    history=state.get("dialog") or []
    if cap is None or layer in confirmed:
        return dict(hint="",deferred=deferred,suppressed=suppressed)
    if layer=="L0":
        rounds=sum(_eligible_turn(m.get("text")) for m in history if m.get("role")=="user")
        hint="已有多轮但缺具体行为：顺势问一次实际做了什么；上一轮问过则不再问。" if rounds+_eligible_turn(current_text)>=cap else ""
        return dict(hint=hint,deferred=deferred,suppressed=suppressed)
    rows=n._materials_for_layer(state,layer)
    usable=[r for r in rows if r["material_id"] not in suppressed]
    anchors={r["source"]["message_id"] for r in usable}
    start=next((i for i,m in enumerate(history) if m.get("message_id") in anchors),None)
    # Source fell out of the window: never repeatedly prompt on only old material.
    hint=""
    if start is not None:
        rounds=sum(_eligible_turn(m.get("text")) for m in history[start:] if m.get("role")=="user")
        pending=n.latest_confirmation_prompt(state)
        if rounds+_eligible_turn(current_text)>=cap and not (pending and pending.get("targets")):
            hint="现有材料若足以形成具体理解，可以只核对一句；不足就继续探索。"
    elif suppressed or rows and start is None:
        hint="此层没有新的可自动核对对象，不重复追问；可以自然探索相邻层，等用户主动回来或补实质新材料。"
    return dict(hint=hint,deferred=deferred,suppressed=suppressed)


def duplicate_budget_offer(state,binding,current_text=None):
    layer=state.get("layer")
    if _soft_cap(layer) is None or layer=="L0" or layer in effective_confirmed_layers(state):
        return False
    handled=_asked_and_answered(state,layer,current_text)
    if not handled:
        return False
    blocked_quotes=[r["original_quote"] for r in n._materials_for_layer(state,layer) if r["material_id"] in handled]
    return any((t.get("basis_ref") in handled or t.get("material_id") in handled or
                t.get("source_quote") in blocked_quotes or t.get("quote") in blocked_quotes)
               for t in binding.get("targets",[]))
