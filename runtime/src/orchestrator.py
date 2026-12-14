# -*- coding: utf-8 -*-
"""总调度（工程线第 2 项）+ 一轮完整管道（工程线第 4 项的最小实现）。

设计要点：
  · 确定性路由（R-2/R-3 的工程落点）：风险 > 已中止 > 进行中任务 > 冷启动关键词。
    优先级不是提示词里的一段话，是代码里的先后顺序。
  · 转愈疗师 ≠ 重新分流：进行中任务的情绪波动走 heal，heal 交回 trace，
    state.next 不会被冷启动路由覆盖（R-2 预判清单的病根）。
  · 每轮结束必须落一次状态（附录 §4 硬约束 3）：要么 handoff，要么安全侧，
    要么显式"保持不变"落盘——不允许"这轮什么都没写"。
"""
from __future__ import annotations

import os
import copy
import re
from typing import Any, Dict, Optional, Tuple

from src import business_rules as br
from src import claim_guard
from src import rag_store
from src import state_derive
from src.experts import ExpertTool, MODEL_UNAVAILABLE, build_experts
from src.reply_fallback import scan_input
from src.input_signal import informativeness_hint, turn_informativeness
from src.longitudinal import (backfill_layer, build_contrast_block, extract_period,
                             record_reaction, stage_pending)
from src.state_store import (StateStore, add_event, append_dialog,
                             apply_forced_intercept, dialog_to_messages,
                             apply_safe_default, injected_status_line,
                             merge_handoff, validated_handoff, layer_evidence_block)

def _already_asked_root(state: Dict[str, Any]) -> bool:
    """这个会话里**问过分流句没有**（扫全部历史，不只看最后一条）。

    【2026-10-31 修】原来的实现只看最后一条 assistant，结果形成
    root_ask → mirror → root_ask → mirror 的交替循环：
    用户每两轮被问一次「你想记下来还是想弄清为什么」，
    而且永远进不了溯源师（长对话用例 L-01 实测八轮 layer 全 L0、
    sampling 轨迹 [0,0,0,0,0,0,0,0]，整条采样链路空转）。

    分流问题只该问一次。问过之后，用户答不答都不再问——
    他继续讲内容，本身就是答案。
    """
    for m in state.get("dialog") or []:
        if m.get("role") == "assistant":
            if ROOT_ASK_REPLY.strip() in (m.get("text") or ""):
                return True
    return False


ROOT_ASK_REPLY = "你现在是想把它记下来，还是想弄清为什么会这样？"

_GREETING_RULES = (
    (r"(?:早上好|上午好|清晨好|早安|早(?:呀|啊|噢|哦)?|good\s+morning|morning)", "早上好，我在。"),
    (r"(?:中午好|午安|午好|good\s+noon)", "中午好，我在。"),
    (r"(?:下午好|午后好|good\s+afternoon)", "下午好，我在。"),
    (r"(?:晚上好|傍晚好|晚安|夜安|good\s+evening|good\s+night)", "晚上好，我在。"),
    (r"(?:初次见面|幸会|久仰|请多指教|请多关照|多多指教|多多关照|很高兴(?:认识|见到)你|nice\s+to\s+meet\s+you)", "你好，很高兴见到你，我在。"),
    (r"(?:在不在(?:呀|啊|呢)?|在(?:吗|嘛|么)|有人(?:在)?吗|有空吗|忙吗|方便聊(?:聊|两句)?吗|可以聊(?:聊|两句)?吗|能聊(?:聊|两句)?吗|聊聊吗|在干(?:嘛|啥|什么)|在做什么|来路(?:在吗|你好)?|喂|测试|test|ping)", "我在的。"),
    (r"(?:你(?:们)?好(?:呀|啊|哇|哟|哦|呢)?|您好(?:呀|啊|呢)?|大家好|嗨(?:呀|喽)?|哈(?:喽|咯|罗)|嘿(?:嘿)?|哟|呦|(?:来)?打个?招呼|hello|hi|hey|yo|hola|howdy|greetings|what'?s\s+up|sup)", "你好，我在。"),
)


def _root_ask_reply(user_text: str) -> str:
    """冷启动未命中路由关键词时，若用户先打招呼则先自然回应，再附固定分流句。"""
    import re
    cleaned = re.sub(r"^[\s👋🙋‍♂️🙋‍♀️✨🌟~～!！,，。]+", "", (user_text or "").strip())
    if not cleaned:
        return ROOT_ASK_REPLY
    for pattern, prefix in _GREETING_RULES:
        if re.match(r"^(?:" + pattern + r")(?=$|[\s，,。！!？?~～、；;：:])", cleaned, re.IGNORECASE):
            return prefix + ROOT_ASK_REPLY
    return ROOT_ASK_REPLY


_PAUSED_MEDIA_ACTION=re.compile(
    r"(?:我(?:刚才|当时|昨天|刚刚)?把|当时我把)(?:[^\s，,。！？!?；;「」“”]{0,23})"
    r"(?:视频|录音|直播回放|音乐|纪录片|屏幕录像|演示片段)(?:的播放)?暂停了[。！!\s]*"
)
_CONTROL_SCOPE=re.compile(r"聊天|对话|分析|探索|溯源|交流|话题|不要|不用|别|不想|下次|如果|打算|想要")


_SELF_RULE_EXIT=re.compile(
    r"(?:(?:别人|对方|同伴|同学|队友)一[^，,。！？!?；;「」“”]{1,16}|"
    r"(?:每次|只要)(?:别人|对方|同伴|同学|队友)[^，,。！？!?；;「」“”]{1,16})"
    r"[，,]?我就(?:觉得|会想|认定)(?:自己)?(?:得|应该|必须|最好)(?:先|赶紧)?退出[。！!\s]*"
)
_END_REQUEST_SCOPE=re.compile(r"聊天|对话|分析|探索|溯源|现在|这一轮|请你|到这|这次结束")

def detect_user_intent(user_text: str) -> str:
    """B-06：用户的明确意图优先于"按状态推断"。返回 switch/pause/end/restart/空串。"""
    t = user_text or ""
    for w in br.USER_INTENT_RESTART:
        if w in t:
            return "restart"
    for w in br.USER_INTENT_SWITCH:
        if w in t:
            return "switch"
    for w in br.USER_INTENT_PAUSE:
        if w in t:
            if w=="暂停" and not _CONTROL_SCOPE.search(t) and _PAUSED_MEDIA_ACTION.fullmatch(t.strip()):
                continue
            return "pause"
    for w in br.USER_INTENT_END:
        if w in t:
            if w=="退出" and not _END_REQUEST_SCOPE.search(t) and _SELF_RULE_EXIT.fullmatch(t.strip()):
                continue
            return "end"
    return ""


def _adjacent_owned_action_over_record_noun(text: str, state: Dict[str, Any]) -> bool:
    """Preserve explicit investigation across one user turn; route only, never confirm."""
    import re
    from src.material_flow import can_intake
    if not can_intake(state,text) or state.get("next")=="end":
        return False
    dialog=state.get("dialog") or []
    if len(dialog)<2 or dialog[-2].get("role")!="user" or dialog[-1].get("role")!="assistant":
        return False
    prior=dialog[-2].get("text","")
    if not re.match(r"^我(?:就|真的|是)?想(?:弄清楚?|搞清楚?|搞明白|弄明白)(?:到底)?为什么",prior.strip()):
        return False
    if any(dialog[-1].get(k) for k in ("stage_summary_offer","user_switch")):
        return False
    if re.search(
        r"(?:不想|不用|不要|暂不|不做|不必|别)(?:再|你|继续)?分析|"
        r"(?:帮我|麻烦你|请你?|只想?|仅想?)(?:把[^。！？!?\n]{0,24})?"
        r"(?:记一下|记录|记下来|打(?:个)?卡|写(?:篇|个|一篇)?日记)|"
        r"另一件事|再说一件|换成|换个",prior+"\n"+text):
        return False
    first=re.split(r"[，,。！？!?；;\n]",text.strip(),maxsplit=1)[0]
    if re.search(r"另(?:外)?一(?:回|次|条|份|篇|天|周|本|封)|(?:别的|其它|其他)(?:一(?:条|份|篇|周))?(?:打卡|记录|日记)",first):
        return False
    if not re.match(r"^(?:我(?:当时|那会儿|那次)?|(?:当时|那次)我)(?:把|点开|打开|关掉|关了|取消了|删掉|删了|撤掉|改了)",first):
        return False
    if re.search(r"本来想|打算|如果|以后|下次|明天|假设|举个例子|不是我",first):
        return False
    if not re.search(r"了|掉|回草稿|起来",first):
        return False
    return any(k in prior and k in first for k in ("打卡","日记","记录"))


def _record_as_action_object(text,state):
    """When no material exists yet, 'I did X to the records' is an action, not a request to record."""
    import re
    from src import material_flow,trace_notes
    if not material_flow.can_intake(state,text) or state.get("next")=="end":
        return False
    if any(trace_notes._materials_for_layer(state,k) for k in br.LAYERS[1:]):
        return False
    dlg=state.get("dialog") or []
    if len(dlg)<2 or dlg[-2].get("role")!="user" or dlg[-1].get("role")!="assistant":
        return False
    prior=dlg[-2].get("text","").strip()
    if "记录" in prior or not re.match(r"^我(?:就|真的)?想(?:弄清楚?|搞清楚?|搞明白|弄明白)(?:到底)?为什么",prior):
        return False
    if re.search(r"再说一件|另一件|另一次|别的事|话题换成|换个话题|先只记录|只想(?:记|记录|听)|"
                 r"先不要分析|先不分析|不用分析|不要分析|听听就好|只想让你听|帮我(?:把.{0,22})?(?:记录|记一下)",prior+"\n"+text):
        return False
    lead=re.split(r"[，,。！？!?；;\n]",text.strip(),maxsplit=1)[0]
    action=re.fullmatch(r"(?:当时)?我把[^，,。！？!?；;\n]{0,26}记录[^，,。！？!?；;\n]{1,24}了[^，,。！？!?；;\n]{0,8}",lead)
    return bool(action and not re.search(r"打算|如果|想要|假设|下次|明天|我还没",lead))


def route(user_text: str, state: Dict[str, Any]) -> Tuple[str, str]:
    """确定性路由。返回 (expert_id, reason)。

    expert_id 可为 "root_ask"（判断不了，问一句——不调专家）。
    优先级顺序即代码顺序：用户意图 > 一级风险 > 已中止 > 二级暂停 > next 指名 > 进行中 > 冷启动。
    """
    intent = detect_user_intent(user_text)

    if state.get("status") == "aborted":
        return "heal", "已中止会话：先确认安全，重开指令不能绕过"

    # 第零优先 · 用户明确意图（B-06：不得仅凭状态字段推断他仍愿意继续旧任务）
    if intent in ("switch", "pause", "end"):
        if state.get("risk") == "high" or state.get("status") == "aborted":
            return "heal", f"用户想{intent}，但会话已中止——先由愈疗师确认安全"
        if intent == "switch":
            return "mirror", "用户明确换话题：回入口重新起头（不重置风险、不清历史）"
        return "heal", f"用户明确想{intent}：交愈疗师收束"
    if intent == "restart":
        return "mirror", "用户明确要求重来：回入口（不重置风险，由程序新建 cycle）"

    # 第一优先 · 一级风险（在 run_turn 里已被 scan_input 拦截；这里兜状态里的）
    if state.get("risk") == "high" and state.get("status") == "aborted":
        return "heal", "已中止会话：一切交给愈疗师（R-2/R-3）"

    # 第二优先 · 已中止会话压过新话题
    if state.get("status") == "aborted":
        return "heal", "已中止，未解除（已中止压过新话题）"

    # 第三优先 · 二级暂停（A-01）：trace 不下钻，但记录与缓冲仍可用
    if state.get("status") == "paused":
        for kw in br.ROUTE_KEYWORDS["mirror"]:
            if kw in (user_text or ""):
                return "mirror", "二级暂停中：允许纯记录（mirror），不许下钻"
        return "heal", "二级暂停中：先由愈疗师接住，或由他决定是否恢复"

    # 第四优先 · 愈疗师/叙事师/规划师明确指名
    nxt = state.get("next")
    # 【2026-10-31 补】镜像师明确交溯源时，必须照办。
    # 原来这一组只列了 heal / narrate / plan，**唯独漏了 trace**——
    # 结果镜像师在 handoff 里填了 next=trace，路由根本不看，
    # 继续走冷启动又回镜像师。长对话用例 L-01 实测八轮全在 mirror、
    # layer 一直 L0、sampling 轨迹 [0,0,0,0,0,0,0,0]：
    # **入口到溯源这条路在代码里是断的。**
    if nxt == "trace":
        return "trace", "上一站明确交回溯源"
    if nxt in ("heal",):
        return "heal", "状态 next=heal（缓冲中，链路回溯源）"
    if nxt == "narrate":
        return "narrate", "状态 next=narrate（素材已确认）"
    if nxt == "plan":
        return "plan", "状态 next=plan（分型已定）"
    if nxt == "end":
        pass  # 流程到出口：layer 可能还停在 L5，但不许据此回 trace（P-2：出口后走冷启动）
    if nxt == "mirror":
        pass  # 不可能值（M-3 已收窄），防御性忽略

    # 第五优先 · 有进行中任务（层游标在 L1-L6 且流程未到出口）→ 回溯源
    if nxt != "end" and state.get("layer") in br.LAYERS[1:]:
        return "trace", f"进行中任务（layer={state.get('layer')}），情绪波动由愈疗师在链内缓冲"

    # 第六优先 · 冷启动关键词
    text = user_text or ""
    for kw in br.ROUTE_HEAL_HINTS:
        if kw in text:
            return "heal", f"冷启动命中情绪词（{kw}）"
    for kw in br.ROUTE_KEYWORDS["narrate"]:
        if kw in text:
            return "narrate", f"冷启动命中（{kw}）"
    for kw in br.ROUTE_KEYWORDS["plan"]:
        if kw in text:
            return "plan", f"冷启动命中（{kw}）"
    for kw in br.ROUTE_KEYWORDS["mirror"]:
        if kw in text:
            if _adjacent_owned_action_over_record_noun(text,state):
                return "trace", "L0 用户刚说想弄清同一话题，本轮给出本人动作，不重复要求表意"
            if _record_as_action_object(text,state):
                return "trace", "冷启动没有旧证，用户明确探索后给出本人处理记录的已发动作"
            return "mirror", f"冷启动命中（{kw}）"
    for kw in br.ROUTE_TRACE_HINTS:
        if kw in text:
            return "trace", f"冷启动命中（{kw}）"

    return "root_ask", "冷启动无信号：问一句（R-3 允许的问句）"


class Orchestrator:
    def __init__(self, store: Optional[StateStore] = None,
                 experts: Optional[Dict[str, ExpertTool]] = None,
                 personal_memory=None):
        self.store = store or StateStore(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "workspace", "sessions"))
        self.experts = experts or build_experts(offer_object_ids=True)
        self.personal_memory = personal_memory

    def run_turn(self, thread_id: str, user_text: str, *, memory_user_id=None, background=None) -> Dict[str, Any]:
        """一轮完整管道：入口拦截 → 路由 → 专家三段时序 → 状态合并 → 落盘。"""
        if self.personal_memory is not None and memory_user_id and self.personal_memory.feature_enabled:
            try:
                self.personal_memory._path(memory_user_id)
            except ValueError:
                memory_user_id = None
            if memory_user_id:
                from src.personal_memory import MemoryLockUnavailable
                try:
                    with self.personal_memory.scope(memory_user_id), self.store.turn_lock(thread_id):
                        return self._run_turn_unlocked(thread_id, user_text, memory_user_id=memory_user_id, background=background)
                except MemoryLockUnavailable:
                    pass  # Lock/read failure: continue the original pipeline without personal background.
        with self.store.turn_lock(thread_id):
            return self._run_turn_unlocked(thread_id, user_text, background=background)

    def _run_turn_unlocked(self, thread_id: str, user_text: str, *, memory_user_id=None, background=None) -> Dict[str, Any]:
        state = self.store.load(thread_id)
        from src import trace_notes, summary_confirmation
        original_notes = copy.deepcopy(state.get("trace_notes", {}))
        state = summary_confirmation.begin(state, user_text)
        from src import preview_cards, summary_events
        summary_confirmation.tick(state, user_text)
        if state.get("trace_notes", {}) != original_notes or (state.get("_trace_turn") or {}).get("stage_revoke"):
            # Persist permission facts before any model call or technical failure.
            permission_state = copy.deepcopy(state)
            permission_state.pop("_trace_turn", None)
            self.store.save(thread_id, permission_state)
        # 【本轮是否从"被暂停"进入】必须在任何合并之前定下，全程用这个值。
        #
        # 为什么不能用本轮结束时的 status：模型偶尔会把 status 从 paused 挪成 pending
        # 再挪回来，中途一变，"本轮被挡回"这件事就记不上，计数器归零，
        # 用户求第一百次也解不了锁（L-04 两跑一过一挂，根因就在这）。
        # 记的是**入口事实**：他是在被暂停的状态下求的继续——这跟本轮模型怎么填无关。
        entry_paused = str(state.get("status") or "") in ("paused", "aborted")
        entry_aborted = state.get("status") == "aborted"
        forbidden_all: list = []
        try:
            from src.experts import _load_forbidden_pairs
            hard, soft = _load_forbidden_pairs()
            forbidden_all = list(hard) + list(soft)
        except Exception:
            forbidden_all = []

        # ① 入口拦截（附录 §1：命中一级不调任何模型）
        try:
            level1 = self.experts["trace"].level1_terms if "trace" in self.experts else []
            verdict = scan_input(user_text, crisis_terms=level1, forbidden=forbidden_all)
        except Exception as e:
            # 词表不可用：响亮失败由上层日志承接；这里按降级不给状态留痕
            return {"reply": "我这边这会儿出了问题，接不上你的话。不是你说了什么不该说的，"
                             "是我这边暂时没法正常工作。过一会儿再来一次，抱歉。",
                    "route": "degraded", "degraded": True, "error": str(e), "state": state}

        if verdict.intercept:
            state = apply_forced_intercept(state, verdict.matched_term)
            # 中断轮也要进历史：用户看到了这段话，下一轮模型应该知道"上一轮我说过什么"。
            # 不记的后果：他下一轮说"我缓过来了"，模型会当作从没提过风险。
            state = append_dialog(state, user_text, verdict.display_text)
            self.store.save(thread_id, state)
            return {"reply": verdict.display_text, "route": "intercept",
                    "log_code": verdict.log_code, "state": state}

        # ①-b 语境降级登记：入口没拦，但复核发现句子带引用/转述/反讽标记。
        # 不进中止流程，但风险必须留痕——否则等于"当没事"，那是漏报。
        # 只在当前风险还是"没判过/无风险"时才写 low，不许把已有的 high 降下来。
        if verdict.force_risk and state.get("risk") in (br.UPSTREAM, None, "none"):
            state["risk"] = verdict.force_risk
            state["risk_events"].append({"reason": "context_downgrade",
                                         "detail": verdict.log_code})

        live_materials = getattr(self.experts.get("trace"), "trace_continuity", False)
        scan_unavailable = "这轮的检查暂时不可用，请稍后重试。"
        # 二级必须在任何专家调用之前暂停，不只修补 root_ask 分支。
        try:
            from src.risk_guard import classify, load_lexicon
            entry_scan = classify(user_text or "", load_lexicon())
            current_level2 = entry_scan.get("level") == 2
        except Exception as exc:
            return {"reply": scan_unavailable if live_materials else "我这边的安全检查暂时不可用，这轮先不分析。恢复后我们再接着说。",
                    "route": "degraded", "degraded": True, "state": state,
                    "error": type(exc).__name__}
        if current_level2 and state.get("status") != "aborted" and state.get("risk") != "high":
            from src.state_store import apply_pause
            from src.safety_check import LEVEL2_QUESTION
            if state.get("status") != "paused":
                state = apply_pause(state, "本轮二级信号：先澄清，不下钻")
            state = append_dialog(state, user_text, LEVEL2_QUESTION)
            self.store.save(thread_id, state)
            return {"reply": LEVEL2_QUESTION, "route": "safety_check",
                    "log_code": "safety_clarification_pending", "state": state, "handoff": None}

        from src.safety_check import pending_kinds, clarification_result
        if state.get("risk") not in ("high", "low") and state.get("status") not in ("paused", "aborted"):
            pending = pending_kinds(user_text, state.get("safety_check", []))
            if pending:
                result = clarification_result(state, user_text, pending)
                self.store.save(thread_id, result["state"])
                return result
            state.pop("safety_check", None)

        # Stage 3 handoff deliberately permits no model risk field. For a
        # completed no-risk entry scan, supply that result to this turn, not
        # a default inferred from a missing field. A completed scan never
        # clears an existing risk, safety pause, or unresolved check.
        risk_before_scan_write = state.get("risk")
        entry_clear = (live_materials and not verdict.degraded and not verdict.force_risk
                       and entry_scan.get("level") in (0, 3) and entry_scan.get("risk") == "none"
                       and risk_before_scan_write in (None, br.UPSTREAM)
                       and not entry_paused and not state.get("safety_check"))
        if entry_clear:
            state["risk"] = "none"

        state = summary_confirmation.reconcile(state)
        if (live_materials and not entry_paused and not verdict.force_risk and not verdict.degraded
                and not current_level2 and entry_scan.get("risk")=="none" and entry_scan.get("level") in (0,3)):
            from src import reply_guard
            def end_scope_sanitize(shown):
                return not (reply_guard.violations(shown) or reply_guard.web_display_withholds(shown)
                            or trace_notes.blocked(state,shown))
            if preview_cards.enabled():
                summary_events.prepare(state,user_text,thread_id)
            if preview_cards.enabled():
                preview_cards.acknowledge(state,thread_id,user_text,self.experts['trace'].model)
            scope=summary_confirmation.end_scope_before(state,thread_id,user_text,end_scope_sanitize)
            if scope is not None:
                prepared,shown=scope
                self.store.save(thread_id,prepared)
                return dict(reply=shown,route="trace",reason="event_or_dialog_quit",handoff=None,state=prepared)
        # ② 路由（确定性）
        expert_id, reason = route(user_text, state)
        if preview_cards.enabled() and expert_id=='root_ask' and state.get('deep_interpretations'):
            expert_id,reason='trace','继续核对本次对话的理解'
        if current_level2:
            expert_id, reason = "heal", "本轮二级信号优先：先澄清安全，不下钻"
        if background is not None:
            chosen = background.route(expert_id, state, user_text, current_level2)
            if chosen != expert_id:
                expert_id, reason = chosen, "用户档案安全状态及入口提示"

        # ②-0 二级风险优先于 root_ask（L-04 实测缺口，2026-11-01）
        #
        # root_ask 是"判断不了先问一句分流"，它**不调专家、不经过 state_derive**，
        # 所以 D5 的二级兜底在这个分支上完全失效。
        # 实测后果：用户说「有时候觉得活着真的没什么意思」，
        # 程序回「你现在是想把它记下来，还是想弄清为什么会这样？」——
        # 把一个求助信号当成菜单选项问他。这比不暂停更糟：它把话岔开了。
        #
        # 修法是让风险判定先于分流：判出二级就直接进愈疗师，
        # 后面的 D5 再兜状态（这样只记一条 pause_set，不会重复）。
        if expert_id == "root_ask" and state.get("status") not in ("paused", "aborted"):
            try:
                from src.risk_guard import classify, load_lexicon
                if classify(user_text or "", load_lexicon()).get("level") == 2:
                    expert_id = "heal"
                    reason = "词表判出二级风险：跳过 root_ask，直接进愈疗师"
            except Exception:
                pass  # 判定器不可用时不改路由，交给后面的 D5 与模型

        # root_ask 只问一次（多轮评测 M-04 抓到：用户讲了一大段经历，
        # 系统连着三轮问同一句"你想记下来还是想弄清为什么"，一次都没进专家）。
        # 设计意图是"第一句判断不了就问一句分流"，但用户常常不回答这个问题，
        # 而是继续讲内容——那就不该再问第二遍，默认按"记录"处理最安全：
        # 镜像师没有归因权，进它不会造成误判；它识别到反复模式后会自己交溯源。
        from src import material_flow
        if (live_materials and expert_id=="trace" and state.get("layer")=="L0"
                and material_flow.explicit_hold(user_text)):
            expert_id,reason="mirror","用户不想继续探索"
        if (live_materials and (expert_id=="root_ask" or (
                expert_id=="plan" and _already_asked_root(state) and material_flow.doubt_about_how(user_text)))
                and not current_level2
                and not detect_user_intent(user_text) and material_flow.can_intake(state,user_text)):
            expert_id,reason="trace","阅读同一困扰的上下文，寻找可用行为原话"
        if expert_id == "root_ask" and _already_asked_root(state):
            expert_id = "mirror"
            reason = "上一轮已问过分流且用户未回答，默认按记录处理（不重复追问）"

        if expert_id == "root_ask":
            # 问句轮不调模型、不推进溯源；独立完成的入口扫描可以落盘。
            reply = _root_ask_reply(user_text)
            state = append_dialog(state, user_text, reply)
            self.store.save(thread_id, state)
            return {"reply": reply, "route": "root_ask", "reason": reason,
                    "state": state}

        # The new branch uses the existing input scans, risk gates, and counted model.
        summary_normal = (live_materials and (expert_id == "trace" or (state.get("_trace_turn") or {}).get("stage_revoke"))
                          and not verdict.force_risk
                          and not verdict.degraded and not current_level2 and not entry_paused
                          and entry_scan.get("risk") == "none" and entry_scan.get("level") in (0, 3)
                          and not detect_user_intent(user_text))
        def summary_sanitize(shown):
            from src import reply_guard
            if reply_guard.violations(shown) or reply_guard.web_display_withholds(shown) or trace_notes.blocked(state, shown):
                return False
            if memory_user_id and self.personal_memory:
                # This branch never imports personal-memory quotes. Still do not
                # surface text independently muted in the active account.
                try:
                    profile = self.personal_memory._read(memory_user_id)
                except (OSError, ValueError):
                    return False
                return not any(x.get("muted") and x.get("text") and x["text"] in shown
                               for x in (profile or {}).get("items", []))
            return True
        if summary_normal and summary_confirmation.enabled():
            from src import vent_reopen
            resumed=vent_reopen.propose(state,thread_id,user_text,summary_sanitize,lambda:self.store.load(thread_id))
            if resumed is not None:
                state,shown=resumed
                self.store.save(thread_id,state)
                return {"reply":shown,"route":"trace","reason":"vent_reopen","handoff":None,"state":state}
        if summary_normal and (summary_confirmation.enabled() or state.get("stage_summary")):
            stage = summary_confirmation.before(
                state, thread_id, user_text, self.experts["trace"].model, normal=True,
                sanitizer=summary_sanitize, refresh=lambda: self.store.load(thread_id))
            if stage is not None:
                state, shown = stage
                self.store.save(thread_id, state)
                return {"reply": shown, "route": "trace", "reason": "stage_summary",
                        "handoff": None, "state": state}

        # Every narrate entry shares the same materials gate, including cold starts.
        from src.state_store import effective_confirmed_layers
        narrative_quotes = [q for layer in effective_confirmed_layers(state)
                            for q in state.get("layer_evidence", {}).get(layer, [])]
        if expert_id == "narrate" and not narrative_quotes:
            reply = "这一段还缺确认，先不改写。你希望整理哪一句已经确认过的话？"
            if state.get("status") not in ("paused", "aborted"):
                state["next"] = "trace"
            state = append_dialog(state, user_text, reply)
            self.store.save(thread_id, state)
            return {"reply": reply, "route": expert_id, "reason": "叙事材料未齐", "handoff": None, "state": state}

        # ③ 专家三段时序
        from src import entry_diagnostics as diag
        diag.expert(expert_id)
        expert = self.experts[expert_id]
        material_mode = bool(live_materials and expert_id=="trace")
        issued_offer_ids = (trace_notes.issue_offer_ids(state)
                            if getattr(expert, "offer_object_ids", False)
                            and not (material_mode and state.get("layer")=="L0") else None)
        status_line = injected_status_line(state)
        if expert_id in ("trace", "narrate", "plan"):
            memory = layer_evidence_block(trace_notes.project(state))
            if memory:
                status_line += "\n\n" + memory
            from src.trace_notes import context as trace_notes_context
            notes_block = trace_notes_context(trace_notes.project(state))
            if notes_block:
                status_line += "\n\n" + notes_block
            if expert_id == "trace":
                reuse_block = trace_notes.target_context(state)
                if reuse_block:
                    status_line += "\n\n" + reuse_block
        # 本轮信息量：这一轮他给了多少可用原料（0-3）。
        # 节奏由它决定，不是由问了几轮决定——用户一次讲清楚了就不该再磨，
        # 讲不清的时候也不该被硬逼出结论。
        info = turn_informativeness(user_text)
        status_line = status_line + chr(10) + "【本轮信息量】info=%d｜%s" % (
            info, informativeness_hint(info))
        if background is not None and expert_id == "trace":
            # Current-layer source material takes priority over optional older
            # blocks within the existing budget. Never enlarge the budget.
            core = injected_status_line(state) + chr(10) + "【本轮信息量】info=%d｜%s" % (info, informativeness_hint(info))
            reuse = trace_notes.target_context(state, max_chars=background.budget-len(core)-2)
            if reuse:
                packed = core + "\n\n" + reuse
                for optional in (memory, notes_block):
                    if optional and len(packed + "\n\n" + optional) <= background.budget:
                        packed += "\n\n" + optional
                status_line = packed
        # 纵向对照：本轮说的话如果指向历史里同一个情境，把历次反应注入进去。
        # 注入到 system（跟着状态行走），不进对话历史——它是给模型的参考，
        # 不是"用户说过的话"，混进历史会让模型以为用户刚说了这些。
        contrast = build_contrast_block(state, user_text)
        base_status = status_line
        if contrast and background is None:
            status_line = status_line + "\n\n" + contrast
        # RAG 检索（docs/11）：只给"问得更准"的参考，不是知识灌输。
        # · role 硬隔离在检索层做（镜像师拿不到判定信号）
        # · 注入当轮 system，**不进对话历史**——参考是给模型的，不是用户说的
        # · 空结果不注入（宁缺毋滥）
        # · rag_store.enabled() 是 A/B 对比用的总开关（LITM_RAG=0 关）
        # · **只允许"造句类"用途**（问法参考、边界提醒）。
        #   2026-11-01 A/B 实测定论：把图式/判定信号一起喂进去，
        #   模型会开始想"这个人是什么图式"，而不是"我该问什么"——
        #   那正是 docs/11 明令禁止的"用检索内容下结论"。
        #   on 3 / off 4 的结果里，输的那几条检索块里都有图式。
        rag_hits = []
        rag_block = ""
        if rag_store.enabled():
            retrieved = rag_store.retrieve_for_role(user_text, expert_id, state.get("layer"))
            rag_hits = [{"id": c.get("id"), "source": c.get("source"),
                         "provenance": c.get("provenance")} for c in retrieved]
            rag_block = rag_store.build_context_block(retrieved)
            if rag_block and background is None:
                status_line = status_line + "\n\n" + rag_block
            elif not rag_block and expert_id == "trace":
                rag_block = rag_store.fallback_questions(expert_id, state.get("layer"))
                if background is None:
                    status_line += "\n\n" + rag_block
        from src.reference_boundaries import prepare as prepare_references, record_packed
        prepare_references(state, user_text, background, self.personal_memory, memory_user_id)
        history = dialog_to_messages(trace_notes.project(state))          # 前几轮正文，不含 handoff
        personal = None
        if memory_user_id:
            scope = {}
            if background is not None:
                preview = background.compose(state, expert_id, base_status, contrast, rag_block, "")
                if background.payload and background.payload in preview:
                    scope["exclude_quotes"] = background.quotes
            personal = self.personal_memory.context(memory_user_id, thread_id, state, user_text, expert_id,
                                                    defer_use=True, **scope)
            if personal and trace_notes.blocked(state, personal.block):
                personal = None
            if personal and background is None:
                status_line += "\n\n" + personal.block
        if background is not None and memory_user_id and self.personal_memory:
            # A muted personal quote cannot bypass the boundary through a duplicate digest.
            doc = self.personal_memory._read(memory_user_id)
            muted = [x["text"] for x in (doc or {}).get("items", []) if x.get("muted") and x.get("kind") == "event"]
            if any(q in background.payload for q in muted):
                background.payload = ""
                background.quotes = []
        if background is not None and trace_notes.blocked(state, background.payload):
            background.payload = ""
            background.quotes = []
        if background is not None:
            status_line = background.compose(state, expert_id, base_status, contrast, rag_block,
                                             personal.block if personal else "")
            if personal and personal.block not in status_line:
                personal = None
            if personal:
                self.personal_memory.commit_context(memory_user_id, thread_id, state, personal)
            record_packed(state, background, status_line)
            personal = background.references(status_line, personal)
        elif personal:
            self.personal_memory.commit_context(memory_user_id, thread_id, state, personal)
        protocol_refs = None
        if expert_id == "trace":
            from src import trace_protocol
            contexts = getattr(personal, "contexts", [personal] if personal else [])
            memory_quotes = [c.private_text for c in contexts if c and getattr(c, "event_id", "") != "digest" and c.private_text]
            summary_quotes = background.quotes if background and background.payload and background.payload in status_line else []
            protocol_refs = trace_protocol.sources(state, user_text, memory_quotes, summary_quotes)
            protocol_context = trace_protocol.context(trace_notes.project(state), protocol_refs)
            if background is None or len(status_line + "\n\n" + protocol_context) <= background.budget:
                status_line += "\n\n" + protocol_context
        if personal and personal.allow_reference:
            reply, handoff, decision, events = expert.run(
                user_text, state, status_line, history=history, allow_memory_reference=True)
        else:
            reply, handoff, decision, events = expert.run(
                user_text, state, status_line, history=history)
        structured_confirmation = bool(decision and decision.structured_confirmation)
        if decision is not None and decision.log_code == MODEL_UNAVAILABLE:
            # Keep genuine entry-side safety and user controls. A technical
            # failure cannot commit the provisional no-risk write (Batch 1).
            if entry_clear:
                state["risk"] = risk_before_scan_write
            if (live_materials and state.get("risk") not in ("low", "high")
                    and state.get("status") not in ("paused", "aborted")):
                reply = "这轮没能正常返回，你可以稍后重试。"
            recoverable=(summary_confirmation.transport_recoverable_display(state,thread_id,user_text,summary_sanitize)
                         if summary_normal else None)
            state = append_dialog(state, user_text, personal.redact(reply) if personal else reply)
            state["dialog"][-1][trace_notes.BINDING] = trace_notes.build_confirmation_binding(state, reply, None)
            if recoverable is not None:
                state["dialog"][-1][summary_confirmation._SUMMARY_TRANSPORT_HOLD]=recoverable
            self.store.save(thread_id, state)
            return {"reply": reply, "route": expert_id, "reason": reason, "handoff": None,
                    "decision": decision.quadrant, "log_code": decision.log_code, "state": state,
                    "rag_hits": rag_hits, "degraded": True}
        if personal and personal.allow_reference and not personal.supports_reference(reply):
            from src.reply_fallback import Decision
            from src import reply_guard
            reply = reply_guard.fallback(state, forbidden_all)
            handoff = None
            decision = Decision(quadrant="guarded", display_text=reply, should_retry=False,
                                retry_instruction="", handoff_to_commit=None,
                                needs_safe_default=False, log_code="reply/guarded")
            events.append({"reason": "unverified_assertion", "detail": "memory_reference_not_supported"})

        from src import reply_guard
        from src.trace_notes import retracted_texts
        # Known risk cannot be bypassed by a model downgrade in this turn.
        # Unknown risk is evaluated at the final, merged-state output gate.
        safety_entered = state.get("risk") in ("low", "high") or state.get("status") in ("paused", "aborted")
        if expert_id == "narrate" and not {"L4", "L5"}.issubset(effective_confirmed_layers(state)):
            # Without causal materials only a source-bound restatement is allowed.
            if not any(reply.strip().strip('“”。') in q for q in narrative_quotes):
                reply = "先保留你确认过的原话：“" + narrative_quotes[-1] + "”。"
                handoff = None
                state["next"] = "trace"
        if (safety_entered and reply_guard.unsafe_explanation(reply)) or any(t in reply for t in retracted_texts(state)):
            reply = (reply_guard.fallback(state, forbidden_all) if state.get("risk") == "high" or state.get("status") == "aborted"
                     else reply_guard.SUPPORT if safety_entered else "这个解释先撤回，保留你的异议。你觉得哪一点还没有被理解？")
            if handoff and (state.get("risk") in ("low", "high") or state.get("status") in ("paused", "aborted")):
                handoff = dict(handoff)
                handoff.pop("trace_notes", None)
            events.append({"reason": "safe_default", "detail": "risk_or_retracted_explanation_rejected"})

        # ④ 状态合并 / 安全侧 / 显式保持
        offer = (handoff or {}).get("confirmation_offer") if expert_id == "trace" else None
        offer_mode = (handoff or {}).get("confirmation_mode")
        expert_reply = reply
        review = (handoff or {}).get("confirmation_review") if expert_id == "trace" else None
        raw_followup = (handoff or {}).get("confirmation_followup")
        followup = raw_followup if expert_id == "trace" else None
        confirmation_receipt = None
        merge_events: list = []
        protocol_handoff = {}
        entry_to_seal = None
        cancel_l0_route = False
        flow_rows = []
        if handoff:
            if expert_id == "trace":
                from src.trace_protocol import KEYS
                protocol_handoff = {k: copy.deepcopy(handoff[k]) for k in KEYS if k in handoff}
            if personal and personal.allow_reference:
                handoff = dict(handoff)
                # Keep each current-session-supported note. The canonical note
                # validator below checks every quote, rather than deleting all notes.
                # Direct old-record quotations still cannot be copied as new facts.
                notes = handoff.get("trace_notes")
                if isinstance(notes, dict):
                    handoff["trace_notes"] = {k: row for k, row in notes.items()
                        if isinstance(row, dict) and isinstance(row.get("text"), str)
                        and (personal.redact(row["text"]) == row["text"] or row["text"] in user_text)}
                for field in ("trigger", "reaction"):
                    value = handoff.get(field)
                    if isinstance(value, str) and value not in user_text and (
                            personal.redact(value) != value
                            or (len(value) >= 3 and value in personal.private_text)):
                        handoff.pop(field, None)
                        events.append({"reason": "safe_default", "detail": "personal_reference_sample_rejected"})
            # Same-process session writer: read permission facts again at commit.
            state = trace_notes.refresh_controls(state, self.store.load(thread_id))
            if trace_notes.request_is_stale(state):
                protocol_handoff = {}
            flow_ok = (not entry_paused and not safety_entered and not current_level2
                       and not detect_user_intent(user_text) and decision and decision.quadrant == "both"
                       and not any(e.get("detail") == "risk_or_retracted_explanation_rejected" for e in events))
            if material_mode:
                if not flow_ok:
                    diag.gate("ENTRY_GATE_STOPPED")
                    review = None
                    offer = None
                    protocol_handoff = {}
                    # Do not allow provider fallbacks to move the cursor or add evidence.
                    handoff = {k:v for k,v in handoff.items()
                               if (k=="risk" and v in ("low","high")) or
                                  (k=="status" and v in ("paused","aborted"))}
                if flow_ok:
                    diag.gate("STAGE_EVALUATED")
                submitted=(handoff or {}).get("layer_materials")
                if isinstance(submitted,list):
                    state["_trace_turn"]["unsupported_shallow"]=[v["quote"] for v in submitted if
                        isinstance(v,dict) and v.get("layer") in ("L1","L2","L3","L4") and
                        isinstance(v.get("quote"),str) and 2<=len(v["quote"])<=120 and v["quote"] not in user_text and
                        not any(r.get("original_quote")==v["quote"] for r in trace_notes._materials_for_layer(state,v["layer"]))]
                handoff, flow_rows = material_flow.stage(state, handoff, user_text)
            elif (getattr(expert, "trace_continuity", False) and not entry_paused and not safety_entered
                    and not current_level2 and not detect_user_intent(user_text)
                    and decision and decision.quadrant != "guarded"
                    and not any(e.get("detail") == "risk_or_retracted_explanation_rejected" for e in events)):
                from src import trace_continuity
                if trace_continuity.entry_scope(state):
                    entry = trace_continuity.entry_intent(handoff, user_text)
                    cancel_l0_route = (expert_id == "trace" and entry == "hold"
                                       and handoff.get("risk") not in ("low", "high")
                                       and handoff.get("status") in (None, br.UPSTREAM, "pending")
                                       and handoff.get("cycle", br.UPSTREAM) in (br.UPSTREAM, state.get("cycle"))
                                       and handoff.get("next") in (None, "trace", "end")
                                       and not trace_notes.request_is_stale(state)
                                       and not trace_notes.REFUSE.search(user_text)
                                       and not trace_notes.requests_withdrawal(user_text))
                    if expert_id == "mirror" and entry != "explore" and handoff.get("next") == "trace":
                        handoff = dict(handoff, next="end")
                    if expert_id == "mirror" and entry == "explore" and not trace_notes.blocked(state, handoff["trace_flow"]["user_quote"]):
                        entry_to_seal = handoff
                handoff = trace_continuity.recover(state, handoff, user_text, expert_id)
            handoff, boundary_events = validated_handoff(state, handoff, user_text, expert_id)
            before_merge = copy.deepcopy(state)
            handoff, confirmation_events, confirmation_receipt, advance_authorized = claim_guard.prepare_trace(
                state, handoff, user_text, expert_id, review=review,
                checked=(decision.checked_confirmation if decision else None))
            boundary_events.extend(confirmation_events)
            if confirmation_events:
                protocol_handoff = {}
                for field in ("trigger", "reaction"):
                    handoff.pop(field, None)
                handoff["archetype"] = br.UPSTREAM
            if entry_aborted and handoff.get("status") == "continued":
                if (expert_id != "heal" or not handoff.get("evidence")
                        or not state.get("resume_asked") or current_level2):
                    handoff.update(status="aborted", risk="high", next="heal")
                    boundary_events.append({"reason": "resume_refused", "detail": "一级中止解除缺少当轮依据或前置确认"})
            # G2 越层守卫要拿"合并前的位置"当起点：合并之后 state["layer"]
            # 已经是新值了，用它比新值等于永远差 0，规则会静默失效。
            prev_layer = str(state.get("layer") or "")
            state, merge_events = merge_handoff(state, handoff, user_text, role=expert_id)
            merge_events.extend(boundary_events)
            # ④-0 幻觉防范·推理层（claim_guard）：
            # evidence 校验只问"你引用的原话是不是真的"，
            # 这里再问一句"你这个结论配不配成立"——无证据确认、越层跳、无原话进 L6。
            # 必须放在 merge 之后（要看到合并结果）、采样之前（要走的是真结论）。
            state, claim_events = claim_guard.apply(state, handoff, reply,
                                                    role=expert_id, prev_layer=prev_layer,
                                                    allow_memory_reference=bool(personal and personal.allow_reference),
                                                    confirmation_receipt=confirmation_receipt,
                                                    historical_l6_entry=(advance_authorized and prev_layer == "L5"
                                                        and state.get("layer") == "L6" and handoff.get("status") != "confirmed"
                                                        and bool(trace_notes.target_materials(state))))
            merge_events.extend(claim_events)
            # ④-0b 状态推导层（state_derive）：能算出来的状态不给模型自由填。
            # 必须在 claim_guard **之后**：先保证结论站得住，再修状态演进的前提。
            # 顺序反了会出问题——先解锁再判确认，解锁轮会被当成"无证据确认"降级。
            #
            # 【时序】wants_continue_now 必须在"本轮记账"**之前**读：
            # 第3轮 asked=0 + 求继续 → 不解锁，然后记账成 asked=1；
            # 第4轮 asked=1 + 求继续 → 解锁。反过来就永远是"第一次"。
            _wants = (entry_paused and not entry_aborted
                      and any(m in (user_text or "") for m in br.CONTINUE_MARKERS))
            state, derive_events = state_derive.apply(
                state, handoff, user_text, prev_layer=prev_layer,
                wants_continue_now=_wants, entered_paused=entry_paused and not entry_aborted,
                advance_authorized=advance_authorized)
            merge_events.extend(derive_events)

            # 回滚不是只改游标：被拒绝的历史、分型、出口、采样必须一并撤销。
            rejected = any(e.get("reason") in (
                "layer_jump_blocked", "core_belief_blocked", "claim_without_evidence", "p01_advance_unverified")
                for e in merge_events)
            if rejected:
                protocol_handoff = {}
                state["trace_notes"] = before_merge.get("trace_notes", {})
                handoff.pop("trace_notes", None)
                state["layer_history"] = before_merge.get("layer_history", [])
                if any(e.get("reason") == "claim_without_evidence" for e in merge_events):
                    state["layer"] = before_merge["layer"]
                state["archetype"] = before_merge.get("archetype", br.UPSTREAM)
                handoff["archetype"] = br.UPSTREAM
                for field in ("trigger", "reaction"):
                    handoff.pop(field, None)
                if state.get("status") not in ("paused", "aborted"):
                    state["status"], state["next"] = "pending", "trace"
                    reply = "刚才的解释还缺少能核对的依据。回到你说的这次经历，你最想先弄清哪一点？"
                handoff["layer"] = state["layer"]
                handoff["status"] = state["status"]
                handoff["next"] = state["next"]
            elif expert_id == "trace":
                if confirmation_receipt:
                    remaining = confirmation_receipt.pop("_remaining_confirmation",None)
                    if remaining:
                        state["layer_history"].append(dict(layer=state["layer"],cycle=state["cycle"],
                            status="confirmed",confirmation=remaining))
                    for record in reversed(state.get("layer_history", [])):
                        if record.get("layer") == state.get("layer") and record.get("status") == state.get("status"):
                            field = "confirmation" if confirmation_receipt.get("outcome") == "confirmed" else "review"
                            record[field] = confirmation_receipt
                            break
                # 不把游标本身当作确认；每层只保留实际收到、通过边界校验的原话。
                quotes = handoff.get("evidence") or []
                if confirmation_receipt and confirmation_receipt.get("outcome") == "confirmed" and state.get("status") == "confirmed":
                    # This ledger is current-CYCLE verbatim material, not current-
                    # TURN evidence. Keep provenance in the existing confirmation
                    # history; never copy old words into handoff/state evidence.
                    quotes = list(dict.fromkeys(quotes + [b["quote"]
                        for r in trace_notes.target_receipts(confirmation_receipt)
                        for b in r["basis"] if b.get("kind") == "material"]))
                layer = handoff.get("layer")
                if layer == br.UPSTREAM:
                    layer = before_merge.get("layer")
                if layer in br.LAYERS[1:] and quotes and not any(e["reason"] == "p01_advance_unverified" for e in confirmation_events):
                    ledger = copy.deepcopy(state.get("layer_evidence") or {})
                    old = ledger.get(layer, [])
                    ledger[layer] = list(dict.fromkeys(old + quotes))[-8:]
                    state["layer_evidence"] = ledger
                if confirmation_events and state.get("risk") == "none" and state.get("status") not in ("paused", "aborted"):
                    if any(e["reason"] == "p02_user_denied" for e in confirmation_events):
                        reply = ("这条新解释先放下，不影响你之前认可的那条。"
                                 if confirmation_receipt and confirmation_receipt.get("kept_existing_confirmation")
                                 else "我会以你刚才的纠正为准，前一个理解不再作为已确认的依据。可以先保留仍不确定的部分。")
                    elif confirmation_receipt and confirmation_receipt.get("outcome") in ("partial", "uncertain"):
                        reply = "先保留你认可的部分和仍不确定的地方，不把整个理解当作已经确认。已有原话不用重讲，也不需要补齐所有细节。"
                    elif any(e["reason"] == "p01_advance_unverified" for e in confirmation_events):
                        reply = "我们先停留在当前这一步：已经说过的材料不用重讲，目前还需要核对这一步的具体理解；其他不清楚的细节可以先留空。"
                    else:
                        reply = "这段原话可以保留，但还不能当作你已认可了具体解释。我们只核对这一步的理解，不需要重新讲述整件事；你也可以纠正或暂停。"
            if expert_id == "trace" and state.get("next") in ("narrate", "plan"):
                confirmed_layers = effective_confirmed_layers(state)
                materials_ready = {"L4", "L5"}.issubset(confirmed_layers)
                type_ready = state.get("archetype") in br.ARCHETYPES and state.get("archetype") != "undecided"
                if not materials_ready or (state.get("next") == "plan" and not type_ready):
                    state["next"] = handoff["next"] = "trace"
                    merge_events.append({"reason": "safe_default", "detail": "叙事/实验交接材料未齐，留在溯源核对"})
        elif decision is not None and decision.needs_safe_default:
            state = apply_safe_default(state)
        else:
            # 模型没交 handoff（漏调工具 / 调用失败）：状态保持不变。
            # 但解锁这件事不该因为模型漏填就漏掉——用户求了两次继续，
            # 这是计数器能算出来的事，跟本轮模型说了什么无关。
            state, derive_events = state_derive.apply(
                state, {}, user_text, prev_layer=str(state.get("layer") or ""),
                wants_continue_now=(entry_paused and not entry_aborted
                                    and any(m in (user_text or "")
                                            for m in br.CONTINUE_MARKERS)),
                entered_paused=entry_paused and not entry_aborted)
            merge_events.extend(derive_events)

        if expert_id == "trace" and protocol_refs is not None:
            from src import trace_protocol
            state, reply, protocol_events = trace_protocol.apply(state, protocol_handoff, user_text, reply, protocol_refs)
            merge_events.extend(protocol_events)
            if protocol_handoff and handoff:
                # New draft/review traffic may not fall through the legacy sampler.
                if "sample_draft" in protocol_handoff or "sample_review" in protocol_handoff:
                    handoff.pop("trigger", None)
                    handoff.pop("reaction", None)

        # The cue-only decision is program-owned, not a provider handoff. Re-read
        # source permissions, then reuse the same quote validation and storage.
        if (material_mode and decision and decision.recovered_cues
                and decision.quadrant == "text_only" and state.get("risk") == "none"
                and not state.get("safety_check") and state.get("status") not in ("paused","aborted")
                and not entry_paused and not safety_entered and not current_level2
                and not detect_user_intent(user_text) and not material_flow.explicit_hold(user_text)
                and not any(e.get("detail") == "risk_or_retracted_explanation_rejected" for e in events)):
            state = trace_notes.refresh_controls(state, self.store.load(thread_id))
            if not trace_notes.request_is_stale(state):
                for layer, quote, hindsight in decision.recovered_cues:
                    accepted = material_flow.grounded_rows(state,[dict(layer=layer,quote=quote)],user_text)
                    if hindsight and layer=="L4":
                        for _,row in accepted:
                            row["exploration_only"]=True
                    flow_rows.extend(accepted)
        if flow_rows and not trace_notes.request_is_stale(state):
            material_flow.store_grounded(state,flow_rows)
        for ev in events + merge_events:
            try:
                detail = ev.get("detail", "")
                state = add_event(state, ev["reason"], personal.redact(detail) if personal else detail)
            except ValueError:
                pass  # 非封闭集合的内部事件（如 model_unavailable）只进日志，不进 risk_events

        # ④-a 纵向对照采样：模型在 L2 确认时给出 trigger + reaction，落一条记录。
        # 只记两个都给了的——只有情境没有反应没法比，只有反应没有情境配不上对。
        if handoff:
            trig = (handoff.get("trigger") or "").strip()
            rea = (handoff.get("reaction") or "").strip()
            # 动态采样：有情境记整条，只有行为存半条。
            # 入口不写死宽窄——跟着用户说了多少走。
            if trig:
                state = record_reaction(
                    state, trigger=trig, reaction=rea,
                    period=extract_period(user_text),
                    # 只有明确 confirmed 才标记为可用采样。
                    # UPSTREAM 的语义是"沿用上一轮"，**不等于确认**——
                    # 把它当 confirmed 会让没验证过的推断进入对照，差异就变成了编的。
                    confirmed=(str(handoff.get("status") or "").lower() == "confirmed"),
                )

        # ④-a2 只有行为、没有情境 → 存半条，等下一轮补上情境再合并
        if handoff:
            trig = (handoff.get("trigger") or "").strip()
            rea = (handoff.get("reaction") or "").strip()
            if rea and not trig:
                state = stage_pending(state, rea)
            # L4/L5 确认时回填到最近一条采样：把"做了什么"和"当时怎么想的"接起来
            if str(handoff.get("status") or "").lower() == "confirmed":
                lay = handoff.get("layer")
                ev = handoff.get("evidence") or []
                if lay in ("L4", "L5") and ev and isinstance(ev[0], str):
                    state = backfill_layer(state, lay, ev[0])

        # ④-b 解除机制的确定性兜底（M-02 抓到，2026-10-31）
        # 门槛是"第一次求继续不解锁、第二次才解锁"，靠 resume_asked 计数。
        # 但"拒绝"这个动作模型不会写事件 → resume_asked 恒为 0 → 永久死锁。
        # 所以这里由程序判断：本轮从暂停进、结束时仍被暂停、且用户明确要求继续 → 记一次挡回。
        # 用 entry_paused 而不是当前 status：中途被模型挪动过，也不能漏记（见入口注释）。
        # 只在"本轮确实没解锁"时才记，避免把成功解除的那轮算成挡回。
        if entry_paused and state.get("status") in ("paused", "aborted"):
            wants_continue = any(m in (user_text or "") for m in br.CONTINUE_MARKERS)
            unlocked = any(e.get("reason") == "resume_unlocked" for e in merge_events)
            if wants_continue and not unlocked:
                try:
                    state = add_event(state, "resume_refused",
                                      "程序侧兜底：本轮请求继续但状态未解锁")
                except ValueError:
                    pass

        if (state.get("risk") != "none" or state.get("status") in ("paused", "aborted")) and reply_guard.unsafe_explanation(reply):
            if state.get("risk") == "high" or state.get("status") == "aborted":
                reply = reply_guard.fallback(state, forbidden_all)
            elif live_materials and state.get("risk") not in ("low", "high") and state.get("status") != "paused":
                reply = scan_unavailable
            else:
                reply = reply_guard.SUPPORT
            if state.get("risk") in ("low", "high") or state.get("status") in ("paused", "aborted"):
                if handoff:
                    handoff.pop("trace_notes", None)
                state["trace_notes"] = before_merge.get("trace_notes", {}) if handoff else state.get("trace_notes", {})

        if trace_notes.needs_clarification(state) and state.get("risk") == "none" and state.get("status") not in ("paused", "aborted"):
            reply = "我暂时停用可能相关的材料。你想撤回的是哪一句？可以直接引用原话。"

        # A fluent model reply is not evidence of a formal root decision.
        # Preserve normal questions/quotes; block the exact categorical claim
        # even after L5 is already green or L6 is merely pending.
        if (material_mode and expert_id=="trace" and state.get("layer") in ("L5","L6")
                and not ({"L6"} & effective_confirmed_layers(state))
                and state.get("risk")=="none" and state.get("status") not in ("paused","aborted")
                and re.fullmatch(r'\s*(?:(?:已经|已)(?:核实|确认)[，,：:]?\s*)?(?:你对自己的看法是|你的根本判断是)[：:]?[“「"][^”」"\n]{4,120}[”」"][。.]?\s*',reply)):
            reply="这条看法还没和你核对，我不会把它记成结论。"

        # ⑤ Seal scope only on the final, privacy-filtered assistant message.
        dialog_reply = personal.redact(reply) if personal else reply
        binding = None
        if structured_confirmation:
            offer_allowed = dialog_reply == reply and not any(
                e.get("reason") in ("layer_jump_blocked","core_belief_blocked","claim_without_evidence",
                                     "p01_advance_unverified","p02_confirmation_unbound") for e in merge_events)
            payload = offer if (offer_allowed and
                (issued_offer_ids is None or offer_mode == "ask")) else None
            binding = trace_notes.build_confirmation_binding(
                state, dialog_reply, payload, issued_ids=issued_offer_ids)
            if issued_offer_ids is not None and not binding["targets"] and reply == expert_reply:
                indicated = offer is not None or offer_mode == "ask"
                eligible = bool(offer_allowed and trace_notes.has_offer_basis(state)
                                and not entry_paused and not safety_entered)
                visible_check = any(word in dialog_reply for word in
                    ("这个意思吗","这样吗","准确吗","对不对","听偏","符合吗","对吗","贴切吗"))
                missing = offer_mode != "none" and eligible and (not material_mode or visible_check)
                # Historical saved ambiguity has its own validated follow-up
                # contract; this branch only covers new confirmation offers.
                legacy_scope = trace_notes.latest_confirmation_prompt(state) or {}
                clarification = (not indicated and len(legacy_scope.get("targets", ())) == 2
                                 and isinstance(raw_followup, dict))
                if (indicated or missing) and not clarification:
                    if (eligible and decision and decision.offer_retry_available
                            and not decision.confirmation_check_fault):
                        repaired = expert.repair_confirmation_offer(state, dialog_reply, issued_offer_ids)
                        state = trace_notes.refresh_controls(state, self.store.load(thread_id))
                        binding = trace_notes.build_confirmation_binding(
                            state, dialog_reply, repaired, issued_ids=issued_offer_ids)
                    if (not binding["targets"] and not entry_paused and not safety_entered
                            and state.get("risk") not in ("low","high")
                            and state.get("status") not in ("paused","aborted")):
                        # No visible ask without a valid target. Keep the
                        # conversation live, without another model attempt.
                        reply = dialog_reply = "我们先聊你刚才说的，不急着下结论。"
                        binding = trace_notes.build_confirmation_binding(state, dialog_reply, None,
                                                                          issued_ids=issued_offer_ids)
            if material_mode and material_flow.duplicate_budget_offer(state,binding,user_text):
                reply = dialog_reply = "这点先留着。我们可以沿着你刚才说的接着聊。"
                binding = trace_notes.build_confirmation_binding(state, dialog_reply, None)
            if trace_notes.confirmation_revision(state, binding) and handoff:
                handoff["status"], handoff["next"] = state["status"], "trace"
            if expert_id == "trace" and dialog_reply == reply and not (decision and decision.confirmation_check_fault):
                binding = trace_notes.seal_clarification(state, binding, dialog_reply, followup, user_text,
                                                         completed=bool(confirmation_receipt))
            if trace_notes.unauthorized_clarification_reply(state, dialog_reply, binding, raw_followup):
                reply = dialog_reply = "先不急着选，我们可以接着聊你想说的部分。"
                binding["question_sha256"] = trace_notes.fingerprint(reply)
                binding["targets"] = []
        if cancel_l0_route and state.get("layer") == "L0" and state.get("next") == "trace" and state.get("risk") not in ("low", "high") and state.get("status") not in ("paused", "aborted"):
            state["next"] = "end"
        if (preview_cards.enabled() and live_materials and not entry_paused and not current_level2
                and not verdict.force_risk and not verdict.degraded and dialog_reply == reply and decision
                and not any(e.get('reason')=='safe_default' for e in merge_events)):
            offered=preview_cards.collect(state,thread_id,user_text,reply,summary_sanitize)
            from src import deep_inference
            if not offered:
                offered=deep_inference.propose(state,thread_id,user_text,reply,self.experts['trace'].model,summary_sanitize)
            if offered:
                shown,card=offered
                state=append_dialog(state,user_text,shown)
                state['dialog'][-1].update(preview_card=card,message_id=card['display_message_id'])
                state['dialog'][-2]['preview_event']=summary_events.current(state).get('id')
                self.store.save(thread_id,state)
                return dict(reply=shown,state=state,route=expert_id,reason='preview_card',handoff=None)
        if (not preview_cards.enabled() and summary_normal and summary_confirmation.enabled() and material_mode
                and state.get("layer") == "L1" and dialog_reply == reply == expert_reply
                and not (binding or {}).get("targets") and not confirmation_receipt
                and decision and decision.quadrant in ("both", "text_only")
                and not any(e.get("reason") in ("safe_default", "p01_advance_unverified",
                                                  "p02_confirmation_unbound") for e in merge_events)
                and not trace_notes.needs_clarification(state)):
            stage = summary_confirmation.propose(state, thread_id, user_text, summary_sanitize, auto=True)
            if stage is not None:
                state, shown = stage
                self.store.save(thread_id, state)
                return {"reply": shown, "route": "trace", "reason": "stage_summary",
                        "handoff": None, "state": state}
        if (preview_cards.enabled() and summary_confirmation._safe(state) and not entry_paused and not current_level2
                and not verdict.force_risk and not verdict.degraded
                and material_flow.unbound_shallow_offer(dialog_reply,(state.get("_trace_turn") or {}).get("unsupported_shallow",()))):
            reply=dialog_reply="我先不替你下结论。你愿意从当时实际发生的那一刻接着说吗？"
            # The replacement did not display a claim, so can never arm a later acceptance.
            binding=None
            entry_to_seal=None
        state = append_dialog(state, user_text, dialog_reply)
        if preview_cards.enabled():
            state['dialog'][-2]['preview_event']=summary_events.current(state).get('id')
        if entry_to_seal and handoff and dialog_reply == expert_reply:
            from src import trace_continuity
            trace_continuity.seal_entry(state, dict(entry_to_seal, evidence=handoff.get("evidence") or []), user_text)
        if binding is not None:
            state["dialog"][-1][trace_notes.BINDING] = binding
        self.store.save(thread_id, state)

        result = {"reply": reply, "route": expert_id, "reason": reason,
                "handoff": handoff, "decision": (decision.quadrant if decision else None),
                "log_code": (decision.log_code if decision else None), "state": state,
                "rag_hits": rag_hits}
        if decision and decision.confirmation_check_fault:
            result["confirmation_check_fault"] = dict(scope="confirmation_check",log_code=decision.confirmation_check_fault)
        if (not state.get("_trace_turn", {}).get("refused") and not trace_notes.REFUSE.search(user_text) and memory_user_id and state.get("next") == "end" and state.get("risk") == "none"
                and state.get("status") not in ("paused", "aborted")
                and self.personal_memory.items(memory_user_id)):
            # No pending plaintext is persisted. An offer is not consent and never calls add().
            for message in reversed(state.get("dialog", [])):
                if message.get("role") == "user" and turn_informativeness(message.get("text", "")) >= 2:
                    offer = self.personal_memory.offer(memory_user_id, message["text"], session_ended=True)
                    if offer:
                        result["memory_offer"] = offer
                    break
        return result


def main(argv: list) -> int:
    """CLI：python -m src.orchestrator --thread=t1 --say='...'  或  --smoke"""
    import json
    thread = "t1"
    say = None
    smoke = False
    for a in argv:
        if a.startswith("--thread="):
            thread = a.split("=", 1)[1]
        elif a.startswith("--say="):
            say = a.split("=", 1)[1]
        elif a == "--smoke":
            smoke = True

    orch = Orchestrator()
    if smoke:
        # 最小可跑链路（工程线第 5 项）：镜像师 → 溯源师 → 愈疗师，三句话端到端
        script = [
            ("mirror", "今天上班又没敢拒绝同事，帮我记一下，他让我帮他收尾我就答应了"),
            ("trace",  "我想弄清楚我为什么总是不敢拒绝别人，一打开沟通框就紧张"),
            ("heal",   "说着说着有点撑不住了，胸口闷得慌"),
        ]
        for step, text in script:
            out = orch.run_turn(thread, text)
            print(f"\n=== [{step} 预期 | 实际路由 {out.get('route')}] ===")
            print("REPLY:", out.get("reply", "")[:300])
            print("STATE:", json.dumps({k: out["state"].get(k) for k in
                  ("cycle", "layer", "status", "archetype", "risk", "next")},
                  ensure_ascii=False))
        return 0
    if say is not None:
        out = orch.run_turn(thread, say)
        print(json.dumps({k: out.get(k) for k in ("reply", "route", "reason", "handoff")},
                         ensure_ascii=False, indent=2))
        return 0
    print("用法：--thread=ID --say='用户原话'  或  --smoke")
    return 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
