"""幻觉防范 · 推理层守卫（2026-10-31）

## 为什么必须有这一层

`state_store._validate_evidence_items` 只回答一个问题：

> 你引用的这句话，用户真的说过吗？

它**不回答**更要紧的那个问题：

> 你这个结论，有没有证据支撑？

这两件事差得很远。模型完全可以一条证据都不交，就宣布「L5 已确认」——
字段全合法（status=confirmed 在枚举里），schema 挑不出任何毛病，
但那个结论是凭空来的。

它还可以从 L1（行为）一步跳到 L5（中间信念），跳过 L2 情境、L3 情绪、
L4 自动思维——而这四步恰好是六层因果链的全部价值所在。
跳过它们得出的因果，是最典型的 AI 编造：听起来很完整，每一层都说得通，
但中间没有一步是用户亲口确认过的。

它还可以在 L6 替用户命名核心信念。这是产品红线 2（不主动命名），
以前只写在提示词里，代码层没有拦——提示词写过的东西实测经常不生效
（risk=none 那次就是）。

## 三条规则的设计方向

一律往**安全侧**判：
  · 该确认但没证据 → 降级回 pending（不是判它错，是判它"还没到时候"）
  · 想跳层 → 停在原层（不是清空进度，是要求逐层走）
  · 想命名核心信念 → 拒绝（这一层只能用户自己走到）

**不判语义。** 三条规则全部只看"有没有留下可核对的痕迹"，
不看"这个结论对不对"——后者代码判不了，硬判只会制造假阳性。

## 与 reply 侧的分工

本模块只管 handoff（机器通道）。reply（给人看的话）里的断言句式
由 `scan_assertion` 记 flag，**不修改文本**——改写会破坏语感，
而语感是这个产品最贵的东西。flag 进 risk_events，供评测与人工审计。

## 已知做不到的

「用户说错归因、模型顺着走」这类幻觉，代码判不了：
模型完全可以在有证据、逐层推进的情况下，跟用户一起得出一个错误结论。
那属于输入层的认知偏差，只能靠红队用例测，不能靠守卫拦。
详见 docs/13-幻觉防范三层设计.md 的"边界"一节。
"""

from typing import Any, Dict, List, Tuple

from src import business_rules as br
import copy
import re


def _prepare_bound_review(state, h, user_text, review, checked):
    from src import trace_notes
    from src.state_store import _now_iso
    from src.state_store import effective_confirmed_layers
    proposed_claim = h.get("status") == "confirmed"
    current = state.get("layer")
    active_receipts = trace_notes.active_confirmation_receipts(state,current)
    active = current in effective_confirmed_layers(state)
    recovery_quotes = checked.get("_recovery_quotes") if not review and checked else None
    if recovery_quotes:
        trusted = {k:v for k,v in checked.items() if k != "_recovery_quotes"}
        value, target = trace_notes.confirmation_review(state, trusted, user_text, source_partial=True)
        if (not value or value["outcome"] != "partial" or any(
                q not in trace_notes.answer_clauses(user_text) or trace_notes.blocked(state, q)
                for q in recovery_quotes)):
            return None
        checked = trusted
    else:
        value, target = trace_notes.confirmation_review(state, review, user_text)

    def keep_pending():
        # An unverified response may leave a new candidate pending, but cannot
        # overwrite a separate, still-valid receipt for the current layer.
        h.update(layer=br.UPSTREAM if active else current,
                 status=br.UPSTREAM if active else "pending", next="trace")
    if not value or (value["outcome"] in ("confirmed", "partial") and value != checked):
        if proposed_claim or isinstance(review, dict) and review.get("outcome") in ("confirmed", "partial"):
            keep_pending()
            return h, [{"reason":"p02_confirmation_unbound", "detail":"核对对象、用户原话或独立核验未通过"}], None, False
        return None
    outcome = value["outcome"]
    if outcome not in ("confirmed", "partial", "denied"):
        if proposed_claim:
            keep_pending()
            return h, [{"reason":"p02_confirmation_unbound", "detail":"没有认可具体解释"}], None, False
        return None
    turn = state.get("_trace_turn") or {}
    raw = turn.get("text") or ""
    response = value["response"]
    if raw.strip() != response or not turn.get("message_id"):
        h.update(layer=state.get("layer"), status="pending", next="trace")
        return h, [{"reason":"p02_confirmation_unbound","detail":"本轮原话来源缺失"}], None, False
    start = raw.index(response)
    basis = trace_notes._target_basis(state, target)
    if not basis:
        h.update(layer=state.get("layer"), status="pending", next="trace")
        return h, [{"reason":"p02_confirmation_unbound","detail":"已绑定来源无效"}], None, False
    previous = trace_notes.latest_confirmation_prompt(state)
    receipt = dict(version="P02-v1", outcome=outcome, cycle=target["cycle"],layer=target["layer"],
                   target=target["claim"], binding=copy.deepcopy(target), response=response,
                   response_source=turn["message_id"], recorded_at=_now_iso(), basis=basis,
                   question_sha256=trace_notes.fingerprint(previous["question"]),
                   response_provenance=dict(message_id=turn["message_id"],start=start,end=start+len(response),
                                            message_sha256=trace_notes.fingerprint(raw)))
    state_for_outcome = dict(confirmed="confirmed",partial="pending",denied="overturned")
    if outcome != "confirmed":
        remaining = [r for r in active_receipts if r.get("binding") and
                     r["binding"]["target_id"] != target["target_id"]]
    else:
        remaining = []
    if remaining:
        h.update(layer=br.UPSTREAM, status=br.UPSTREAM, next="trace")
        receipt["kept_existing_confirmation"] = True
        if len(remaining) < len(active_receipts):
            receipt["_remaining_confirmation"] = trace_notes.aggregate_receipts(remaining)
    else:
        h.update(layer=target["layer"], status=state_for_outcome[outcome], next="trace")
    if outcome == "confirmed":
        if value.get("target_ids"):
            by_id = {t["target_id"]:t for t in previous["targets"]}
            parts = []
            for tid in value["target_ids"]:
                bound = by_id[tid]
                bound_basis = trace_notes._target_basis(state,bound)
                if not bound_basis:
                    keep_pending()
                    return h, [{"reason":"p02_confirmation_unbound","detail":"并列对象中至少一项来源无效"}], None, False
                parts.append(dict(receipt,target=bound["claim"],binding=copy.deepcopy(bound),basis=bound_basis))
            receipt = trace_notes.aggregate_receipts(parts)
        elif len(active_receipts)==2 and any((r.get("binding") or {}).get("target_id")==target["target_id"]
                                             for r in active_receipts):
            receipt = trace_notes.aggregate_receipts([
                receipt if r["binding"]["target_id"] == target["target_id"] else r for r in active_receipts])
        return h, [], receipt, False
    if outcome == "partial":
        receipt["accepted_quotes"] = recovery_quotes or [value["accepted_segment"]]
        if recovery_quotes:
            receipt["primary_verdict"] = "unreadable"
    return h, [{"reason":"p02_user_"+outcome, "detail":"已按具体对象保留用户核对结果"}], receipt, False

def independent_deep_basis(state, layer, quote, original):
    from src import deep_entry_extract, preview_cards, trace_notes
    return (preview_cards.deep_enabled() and trace_notes._safe_confirmation(state)
            and layer in ("L5", "L6") and deep_entry_extract.matches(layer, quote, original))


def prepare_trace(state, handoff, user_text, role, *, review=None, checked=None):
    """P01/P02: bind real responses before the existing merge/guard pipeline.

    No new confirmation ledger: successful receipts annotate layer_history.
    Unknown auxiliary facts are deliberately not examined here.
    """
    from src import trace_notes
    from src.state_store import effective_confirmed_layers, _now_iso
    h, events, receipt = copy.deepcopy(handoff), [], None
    forward_ok = False
    if (role != "trace" or state.get("risk") in ("low", "high") or h.get("risk") in ("low", "high")
            or state.get("status") in ("paused", "aborted") or h.get("status") in ("paused", "aborted")):
        return h, events, receipt, forward_ok
    current = state.get("layer")
    proposed = h.get("layer", br.UPSTREAM)
    target = current if proposed == br.UPSTREAM else proposed
    same_cycle = h.get("cycle", br.UPSTREAM) in (br.UPSTREAM, state.get("cycle"))
    rows = trace_notes.target_materials(state) if same_cycle else []
    old_basis = [q for q in (state.get("layer_evidence") or {}).get(current, [])
                 if isinstance(q, str) and q and not trace_notes.blocked(state, q)] if same_cycle else []
    history_receipts = [r.get("confirmation") for r in state.get("layer_history", [])
                        if r.get("cycle", "c1") == state.get("cycle") and r.get("layer") == current]
    receipt_basis = [b for r in history_receipts[-1:] if r and r.get("version") == "P02-v1"
                     for b in r.get("basis", []) if b.get("quote") and not trace_notes.blocked(state, b["quote"])]
    bound_scope = trace_notes.latest_confirmation_prompt(state)
    structured = bound_scope is not None or review is not None
    if same_cycle and structured and current in br.LAYERS[1:]:
        prepared = _prepare_bound_review(state, h, user_text, review, checked)
        if prepared is not None:
            return prepared
    # An adjacent cursor move starts the next stage; it cannot also certify it.
    if proposed in br.LAYERS and current in br.LAYERS and br.LAYERS.index(proposed) > br.LAYERS.index(current):
        forward_ok = (same_cycle and br.LAYERS.index(proposed) == br.LAYERS.index(current)+1
                      and (current == "L0" or (current in effective_confirmed_layers(state)
                           and bool(old_basis or rows or receipt_basis))))
        if not forward_ok:
            h.update(layer=current, status="pending", next="trace")
            events.append({"reason": "p01_advance_unverified", "detail": "当前层核心依据/有效确认未齐或非相邻推进"})
        elif h.get("status") == "confirmed":
            if current == "L0" and h.get("evidence"):
                h["status"] = "pending"  # starting L1 is not claiming L1 is complete
            else:
                h.update(layer=current, status="pending", next="trace")
                forward_ok = False
            events.append({"reason": "p02_confirmation_unbound", "detail": "下一层刚开始，不能借前层回应确认新层"})
        return h, events, receipt, forward_ok
    if not same_cycle or target not in br.LAYERS[1:]:
        if h.get("status") == "confirmed":
            h["status"] = "pending"
            events.append({"reason": "p02_confirmation_unbound", "detail": "新周期或无具体层级，不继承旧确认"})
        return h, events, receipt, forward_ok
    if structured:
        return h, events, receipt, forward_ok
    prior = state.get("dialog", [])[-1:]  # legacy unmarked message only
    question = prior[0].get("text", "") if prior and prior[0].get("role") == "assistant" else ""
    asking = bool(re.search(r"对吗|是这样吗|符合吗|贴切吗|准确吗|理解得对|是否|确认|哪里不|哪里像|是不是", question))
    candidates = list(dict.fromkeys(re.findall(r'[“「\"]([^”」\"]{2,180})[”」\"]', question))) if asking else []
    # Common unquoted checks are supported, without inventing a hidden target.
    if asking and not candidates:
        match = re.search(r"(?:也就是说|我的理解是|你的意思是|你刚才说)([^。！？?]{2,180}?)[，,]?\s*(?:对吗|是这样吗|符合吗|准确吗)[？?]", question)
        if match:
            candidates = [match.group(1).strip(" ，,：:")]
    text = (user_text or "").strip()
    turn = state.get("_trace_turn", {})
    raw_text = turn.get("text", user_text or "")
    start = raw_text.find(text)
    response_provenance = dict(message_id=turn.get("message_id"), start=start, end=start+len(text),
                               message_sha256=trace_notes.fingerprint(raw_text))
    stance = text
    for candidate in candidates:
        stance = stance.replace(candidate, "")  # a negative quoted belief is not a negative response
    partial = bool(re.search(r"一部分|一半|[前后]半句|部分(?:准确|符合|认可|同意)|不完全|不全是|只有.{0,8}(?:是|对|符合)|有些.{0,8}(?:对|符合)|有点像但", stance))
    uncertain = bool(re.search(r"不确定|说不准|也许|可能吧|拿不准|不好说|不太确定|说不清|大概吧|好像吧|差不多吧|算吧|应该是吧|勉强吧", re.sub(r"(?:身体|感受|强度|细节|位置|程度)(?:[和与及、](?:身体|感受|强度|细节|位置|程度))*(?:我)?说不清", "", stance)))
    denial = bool(re.search(r"不是|不对|不符合|不准确|不同意|不认可|不认同|不贴切|理解错|并非|没那么|撤回|撤销", stance))
    question_like = bool(re.search(r"[？?]|(?:吗|呢)\s*$|真的吗|是吗|对吗|是这样吗", stance))
    hedged = bool(re.search(r"但是|不过|倒不是|其实不|未必|不全|不都", stance))
    quote_only = bool(re.search(r"(?:只是|只|仅)(?:确认|认可|同意)?.{0,8}(?:说过|原话)|说过.{0,12}(?:不代表|不等于)", text))
    quote_only = quote_only or (bool(re.search(r"说过|原话", stance)) and not bool(re.search(r"理解.{0,6}(?:准确|符合)|解释.{0,6}(?:准确|认可)|表达.{0,10}(?:看法|想法|意思)", stance)))
    quote_question = bool(re.search(r"说过|曾说|原话是", question)) and not bool(re.search(r"解释|理解|想法|信念|看法|意思|意味着", question))
    affirmative = (
        not question_like and not hedged and bool(re.match(
            r"^(?:(?:嗯+|噢|哦|啊)[，,\s]*)?"
            r"(?:对(?:的|呀|啊|哒|滴|嘛|极了)?|对对(?:对)?|是(?:的|呀|啊|哒|的呢|的呀|的啊)|"
            r"是这样(?:的|没错|的呀|的啊)?|没错(?:的|呀|啊)?|确实(?:是|如此|这样|是这样|呀|啊)?|"
            r"正是(?:这样)?|就是(?:这样|这个(?:意思|想法|感觉|理解|看法)|这回事|这么回事|如此)|"
            r"就(?:是)?这样|可以这么说|完全(?:同意|认可|认同|符合|准确|是这样)|"
            r"(?:挺|很|太)(?:准|准确|贴切|符合|对)(?:的|了)?|"
            r"说(?:得|的)(?:很|挺|太)?(?:对|准|准确|贴切|符合|没错|到点子上了)(?:的|了)?|"
            r"我(?:确认|认可|认同|同意)|"
            r"这个(?:理解|解释|说法|意思)(?:很|挺|蛮)?(?:准确|符合|贴切|对|到位))"
            r"(?=$|[，,。！!~～：:\s]|就是|这个|这点|你|刚才|当时|说得|说的|我当时|那时候)",
            text,
        ))
    )
    specific = [t for t in candidates if t in text]
    bound = specific[0] if len(specific) == 1 else (candidates[0] if len(candidates) == 1 else "")
    if bound and (partial or uncertain or denial):
        outcome = "partial" if partial else ("uncertain" if uncertain else "denied")
        h.update(layer=current, status="overturned" if outcome == "denied" else "pending", next="trace")
        receipt = dict(version="P02-v1", outcome=outcome, kind=outcome, cycle=state.get("cycle"), layer=current,
                       target=bound, response=text, response_source=state.get("_trace_turn", {}).get("message_id"),
                       response_provenance=response_provenance, recorded_at=_now_iso(),
                       question_sha256=trace_notes.fingerprint(question),
                       accepted_quotes=[q for q in re.findall(r'[“「\"]([^”」\"]+)[”」\"]', text) if q in bound] if partial else [])
        events.append({"reason": "p02_user_" + outcome, "detail": "保留用户核对结果，不把部分认可或不确定升级为整层确认"})
        return h, events, receipt, forward_ok
    if h.get("status") != "confirmed":
        return h, events, receipt, forward_ok
    basis = [dict(quote=q, kind="current_evidence", source=dict(message_id=turn.get("message_id"),
                  message_sha256=trace_notes.fingerprint(raw_text))) for q in h.get("evidence", [])
             if q in text and not trace_notes.blocked(state, q)]
    basis += [dict(quote=q, kind="layer_evidence") for q in old_basis]
    basis += [dict(quote=r["original_quote"], kind="material", material_id=r["material_id"], source=r["source"])
              for r in rows]
    permitted = (bound and affirmative and not denial and not quote_only and not quote_question and basis
                 and not trace_notes.blocked(state, bound)
                 and not state.get("_trace_turn", {}).get("refused")
                 and not trace_notes.request_is_stale(state))
    if current == "L6" and not h.get("evidence"):
        # The historical path requires an actual, still valid material identity;
        # legacy layer ledgers and generic memories cannot substitute for it.
        basis = [b for b in basis if b.get("kind") == "material" and b["quote"] in question]
        permitted = permitted and bool(basis)
    if not permitted:
        h["status"], h["next"] = "pending", "trace"
        events.append({"reason": "p02_confirmation_unbound", "detail": "原话存在不等于用户已核对具体表达；保留候选"})
    else:
        receipt = dict(version="P02-v1", outcome="confirmed", cycle=state.get("cycle"), layer=current, target=bound,
                       question_sha256=trace_notes.fingerprint(question), response=text,
                       response_provenance=response_provenance, recorded_at=_now_iso(),
                       response_source=state.get("_trace_turn", {}).get("message_id"), basis=basis)
    return h, events, receipt, forward_ok


# ---------------------------------------------------------------------------
# G1 · 无证据确认
# ---------------------------------------------------------------------------

def _has_any_evidence(state: Dict[str, Any], handoff: Dict[str, Any]) -> bool:
    """本轮已校验证据或当前层原话底稿；别层的旧证据不替代本层。"""
    for e in handoff.get("evidence") or []:
        if isinstance(e, str) and e.strip():
            return True
    layer = handoff.get("layer")
    if layer not in br.LAYERS:
        layer = state.get("layer")
    for e in (state.get("layer_evidence") or {}).get(layer, []):
        if isinstance(e, str) and e.strip():
            return True
    return False


def guard_confirmed_without_evidence(state: Dict[str, Any],
                                     handoff: Dict[str, Any]) -> Tuple[str, str]:
    """G1：宣布确认，但本轮/同层底稿无原话 → 降回 pending。

    为什么看"同层底稿"而不是"只看本轮"：
      逐层推进的正常流程里，L2 确认那一轮可能只是回一句"对"，
      证据在前一轮同层就留过了。别层的证据不能拿来确认这一层。

    为什么降成 pending 而不是 overturned：
      overturned 意味着"用户说了不是"，会触发重判流程。
      这里的事实是"我们还没拿到能核对的东西"，不是"用户否定了"。
      方向判错会让系统跑去重判一个根本还没成立的东西。
    """
    if str(handoff.get("status") or "").lower() != "confirmed":
        return "", ""
    if _has_any_evidence(state, handoff):
        return "", ""
    return "pending", "宣布确认但本轮及同层底稿无用户原话支撑，降回 pending"


# ---------------------------------------------------------------------------
# G2 · 越层无桥
# ---------------------------------------------------------------------------

def guard_layer_jump(state: Dict[str, Any],
                     handoff: Dict[str, Any],
                     prev_layer: str = "") -> Tuple[str, str]:
    """G2：一次跳 2 层以上，且中间层从没在历史里出现过 → 拒绝这一跳。

    **必须传 prev_layer（合并前的层）。** 这一点是单测 catch 出来的真 bug：
      本守卫跑在 merge_handoff 之后，那时 state["layer"] 已经是新值，
      拿它当 old_layer 等于拿新值比新值——差永远是 0，规则永不触发。
      守卫看着在岗位上，实际上从来没拦过任何一次跳层。

    为什么是"跳 2 层以上"：
      L1→L2 是相邻推进，正常。L1→L3 就已经跳过了一层（情绪没问），
      但考虑到用户可能一句话里同时讲清情境和情绪，相邻 +1 层不拦。

    为什么看 layer_history 而不是看 status：
      layer_history 是层游标的真实轨迹，中间层在不在里面，是客观事实。
      而 status 是一轮一轮写的，回看时已经分不清哪一轮确认了什么。

    **这条规则是整个推理层的核心。** 六层因果链的价值就是"每一步都可核对"。
    一次跳四层得出的因果，每一层听起来都对，但没有一层是用户确认过的——
    那正是 AI 幻觉最像真的样子。
    """
    new_layer = str(handoff.get("layer") or "").strip()
    old_layer = str(prev_layer or state.get("layer") or "").strip()
    if new_layer not in br.LAYERS or old_layer not in br.LAYERS:
        return "", ""
    old_i, new_i = br.LAYERS.index(old_layer), br.LAYERS.index(new_layer)
    if new_i - old_i <= 1:
        return "", ""            # 相邻推进，正常

    visited = {str(h.get("layer") or "") for h in (state.get("layer_history") or [])}
    visited.add(old_layer)
    missing = [br.LAYERS[i] for i in range(old_i + 1, new_i) if br.LAYERS[i] not in visited]
    if not missing:
        return "", ""            # 中间层都走过（可能是重判回退后再推进）

    return old_layer, ("想从 %s 直接推进到 %s，但 %s 没有走过（越层即无桥，推论不成立）"
                       % (old_layer, new_layer, "/".join(missing)))


# ---------------------------------------------------------------------------
# G3 · 核心信念红线
# ---------------------------------------------------------------------------

def guard_core_belief(state: Dict[str, Any],
                      handoff: Dict[str, Any],
                      prev_layer: str = "") -> Tuple[str, str]:
    """G3：进 L6 但没有本轮原话 → 拒绝。

    L6 是产品红线 2（不主动命名核心信念）。以前只在提示词里写，
    代码层没有任何拦——而提示词写过的东西实测经常不生效。

    判定条件刻意收得很紧：**只要求本轮有 evidence**，不要求 evidence 内容像核心信念。
    因为"像不像核心信念"是语义判断，代码判不了；
    但"这一层必须由他自己说出来"是可核对的——他说的那句话就在 evidence 里。

    **退回哪一层必须用 prev_layer，不能用 state["layer"]。** 这一点同样是单测
    抓出来的真 bug：本守卫跑在 merge 之后，state["layer"] 已经是 L6 了，
    拿它当"退回的目标"等于退回 L6——拒绝了个寂寞，日志里写"已拒绝"，
    实际进度照样停在 L6。
    """
    if str(handoff.get("layer") or "").strip() != "L6":
        return "", ""
    has_this_turn = any(isinstance(e, str) and e.strip() for e in (handoff.get("evidence") or []))
    if has_this_turn:
        return "", ""
    fallback = str(prev_layer or "").strip()
    if fallback not in br.LAYERS or fallback == "L6":
        fallback = "L5"          # 兜底：核心信念的上一层就是中间信念
    return fallback, "进 L6 但没有本轮原话，拒绝（核心信念只能他本人说出来）"


# ---------------------------------------------------------------------------
# reply 侧 · 断言句式（只记 flag，不改文本）
# ---------------------------------------------------------------------------

# 把假设说成事实的句式。这些词本身没错，错在**没有证据时用它**。
# 只收"下判断"的句式，不收内容词（比如「缺爱」「回避」）——
# 内容词在提问里是正常的（「你是不是觉得自己缺爱？」），收进来只会满屏噪声。
ASSERTION_MARKS = [
    "你就是因为", "你就是", "你之所以", "说明你", "可以看出你", "看得出你",
    "根本原因就是", "根源在于", "本质上是", "你的问题是",
    "从小就被", "从很早以前就学会", "一定是小时候",
]


def scan_assertion(reply: str, handoff: Dict[str, Any], allow_memory_reference: bool = False) -> List[str]:
    """reply 里出现强断言句式，且本轮没有任何证据 → 返回命中列表。

    **只记 flag，不改文本。** 理由：
      改写会破坏语感，而语感是这个产品最贵的东西（人味协议里最硬的一条）。
      真要靠正则去重写"你之所以…"，改出来的句子会生硬到用户一眼看出是机器。

    这个 flag 有两个用途：
      ① 进 risk_events，评测时能统计"模型有没有在编"
      ② 给 judge 抽查提供靶子——不用通读全部对话，只看有 flag 的轮次

    注意：有证据时也可能出现这些词，那是正常的叙述（"你说的那句话，
    说明你当时是这么想的"）。所以只在**无证据**时记，避免满屏噪声。
    """
    text = reply or ""
    if not text:
        return []
    from src.reply_guard import violations
    deterministic = violations(text, allow_memory_reference=allow_memory_reference)
    if deterministic:
        return deterministic
    if _has_any_evidence({}, handoff):
        return []
    return [m for m in ASSERTION_MARKS if m in text]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def apply(state: Dict[str, Any], handoff: Dict[str, Any], reply: str,
          role: str, prev_layer: str = "", allow_memory_reference: bool = False,
          confirmation_receipt=None, historical_l6_entry: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """对一份已合并的 state 施加推理层守卫。返回 (new_state, events)。

    参数 state 是 merge_handoff **之后**的状态——守卫要看到合并后的结果，
    因为它判的是"这次提交造成的结论站不站得住"。
    参数 prev_layer 是 merge_handoff **之前**的层——G2 判"跳了几层"要拿它当起点，
    用合并后的 state["layer"] 会永远比出 0。

    **会就地修正 handoff 的 status / layer。** 这一点很重要，不是顺手：
      下游的纵向对照采样按 `handoff["status"] == "confirmed"` 决定这条记录
      能不能进对照。如果守卫把确认降成了 pending、却不改 handoff，
      那条没有证据的推断照样会以"已确认"的身份进入"以前的我 vs 现在的我"，
      于是算出来的差异全是编的——而它看起来会非常可信。
      守卫拦下了门，却忘了把钥匙收回来，和没拦一样。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    h = handoff or {}
    if not h:
        return new, events

    # 记住模型"想去的层"，后面 G3 要用它判。
    # G2 会把 h["layer"] 改回原层，如果 G3 读被改过的值，就看不到"它本来想去 L6"。
    requested_layer = str(h.get("layer") or "").strip()

    # G1 无证据确认
    new_status, why = guard_confirmed_without_evidence(new, h)
    dual_source = bool(confirmation_receipt and confirmation_receipt.get("outcome") == "confirmed"
                       and confirmation_receipt.get("version") == "P02-v1" and confirmation_receipt.get("basis"))
    if dual_source:
        new_status, why = "", ""  # old sourced quotes are not relabelled as current evidence
    if new_status:
        new["status"] = new_status
        h["status"] = new_status          # 同步：别让降级过的确认流向采样
        events.append({"reason": "claim_without_evidence", "detail": why})

    # G2 越层无桥
    back_layer, why = guard_layer_jump(new, h, prev_layer=prev_layer or h.get("_prev_layer", ""))
    if back_layer:
        new["layer"] = back_layer
        h["layer"] = back_layer           # 同步：下游看到的是真实停在哪一层
        events.append({"reason": "layer_jump_blocked", "detail": why})

    # G3 核心信念红线（用 requested_layer，不看被 G2 改过的值）
    probe = dict(h)
    probe["layer"] = requested_layer
    back_layer, why = guard_core_belief(new, probe, prev_layer=prev_layer)
    historical_confirm = (dual_source and confirmation_receipt.get("layer") == "L6" and prev_layer == "L6"
                          and any(b.get("kind") == "material" for b in confirmation_receipt["basis"]))
    correction_only = (confirmation_receipt and confirmation_receipt.get("outcome") in ("partial", "uncertain", "denied")
                       and prev_layer == "L6" and new.get("layer") == "L6")
    if historical_confirm or historical_l6_entry or correction_only:
        back_layer, why = "", ""  # scoped provenance path; original G3 function is unchanged
    if back_layer:
        new["layer"] = back_layer
        h["layer"] = back_layer
        events.append({"reason": "core_belief_blocked", "detail": why})

    # reply 断言句式（只记，不改）
    hits = scan_assertion(reply, h, allow_memory_reference=allow_memory_reference)
    if hits:
        events.append({"reason": "unverified_assertion",
                       "detail": "正文含强断言且无证据：%s" % "/".join(hits)})

    return new, events


def assistant_interpretation_allowed(state, layer, sources):
    from src import deep_inference, trace_notes
    return (deep_inference.enabled() and trace_notes._safe_confirmation(state)
            and not trace_notes.needs_clarification(state) and layer in deep_inference.ELIGIBLE and bool(sources)
            and all(deep_inference.source_valid(state, source) for source in sources))
