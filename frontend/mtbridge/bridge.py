#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bridge.py —— 来路 MindTrace × 可视化 UI 的桥

只做一件事：把 MindTrace 的**状态机**翻译成 UI 能显示的事件流，推给
http://127.0.0.1:8134/api/mine/event

设计纪律（来自 docs/MindTrace接入评审.md 第五节）：
  1. archetype / 五型判定 / 图式 —— **绝不出现在事件里**（原系统明令"不要让用户看见"）
  2. matched_term（命中词）—— 只进日志，事件里只说"一级命中（内容不展示）"
  3. aborted 不做成"失败"观感：一次红色脉冲 + 中性说明，不归零、不打叉
  4. 不补事件、不美化顺序：只报了确定性段就只显示确定性段
  5. 不出现"测量/读数/脑活动"字样

两种模式：
  deterministic（默认，不需要 API Key）—— 跑 scan_input + classify + route + state_derive
  live（设了 MT_API_KEY 才用）—— 调 Orchestrator.run_turn 跑完整一轮（含模型与 handoff）

启动：
  python mtbridge/bridge.py                # 默认 8170，deterministic
  set MT_API_KEY=... & python mtbridge/bridge.py --mode live
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
AGENT = os.path.join(HERE, "agent")
sys.path.insert(0, AGENT)

from src.risk_guard import classify, load_lexicon            # noqa: E402
from src.reply_fallback import scan_input                    # noqa: E402
from src.orchestrator import route, ROOT_ASK_REPLY           # noqa: E402
from src.state_store import (empty_state, append_dialog, apply_forced_intercept,  # noqa: E402
                             StateStore)
from src import state_derive                                 # noqa: E402
from src import business_rules as br                         # noqa: E402
from src import longitudinal as lon                          # noqa: E402

UI_BASE = os.environ.get("MT_UI", "http://127.0.0.1:8134").rstrip("/")
STORE = StateStore(os.path.join(AGENT, "workspace", "sessions"))

# ---------------------------------------------------------------- 映射表
# 视角一（默认）· 用户侧：一句话在脑子里依次经过的站。
# 对应手册的六层，但**界面上不出现层号**——手册第 29 行：用户不应该知道这里有六层。
USER_NODE_OF_LAYER = {
    "L1": "act",      # 行为：他做了什么
    "L2": "scene",    # 触发情境：那一秒
    "L3": "feel",     # 情绪：身上的感觉（用他自己的词）
    "L4": "thought",  # 自动思维：心里冒出那句原话
    "L5": "rule",     # 中间信念：一直守着的那条规矩
    "L6": "core",     # 核心信念：只在本人说出来时记，系统不猜
}
USER_NOTE = {
    "L1": "先是他做了什么——具体到能拍下来的那一下",
    "L2": "锁住了那一秒：什么时候、在哪儿、周围有谁",
    "L3": "身上那点感觉有了，用的还是他自己的词",
    "L4": "抓住了心里冒出来的第一句原话",
    "L5": "摸到一条换个场景也成立的规矩",
    "L6": "这一层是他自己说出来的，不是系统猜的",
}

# 兜底：模型这一轮**没交 handoff**（纯文本回复）时，从"它在问什么"反推走到了哪一站。
# 依据是《六层因果链操作手册》每层的提问库——问句落在哪一层，说明这一轮在挖哪一层。
# 这不是猜用户，是从**系统的提问对象**推断"此刻在挖他心里的哪一格"，可以对着回复核对。
ASK_PATTERNS = [
    ("scene",   ("哪一天", "在哪儿", "在哪里", "那会儿", "那时候", "旁边有人", "周围", "当时", "那一刻", "那一秒", "什么时候")),
    ("feel",    ("什么感觉", "身上", "心里什么", "哪儿难受", "什么情绪", "闷", "紧", "身体")),
    ("thought", ("脑子里", "那句话", "当时想", "第一反应", "心里冒出", "冒出来", "想的是")),
    ("rule",    ("说明什么", "意味着什么", "那说明", "如果.*就", "一定得", "必须", "规矩", "应该")),
    ("act",     ("做了什么", "后来", "接着", "怎么办", "你做了", "动作")),
]
ASK_NOTE = {
    "scene": "他在问那一秒的情形（什么时候、在哪儿）",
    "feel": "他在问当时身上什么感觉",
    "thought": "他在问心里冒出来的那句话",
    "rule": "他在往那条一直守着的规矩上问",
    "act": "他在问具体做了什么",
}

# 更准的判据：**用户这句话刚给了哪一层**。
# 他刚说"上周三在工位"就是情境，"闷在胸口"就是感觉，"
# 心里冒出'算了'"就是念头。这比看系统问了什么更贴"这句话走到了哪一站"。
USER_GAVE = [
    ("thought", ("脑子里冒", "冒出一句", "心里想", "心想", "我告诉自己", "那句话", "念头", "我就想")),
    ("feel",    ("闷", "堵", "胸口", "心慌", "难受", "怕", "紧张", "发抖", "喘不上", "胃", "头皮")),
    ("rule",    ("就应该", "必须", "一定得", "不然就", "如果.*就", "做不好就", "不能.*否则", "从小我妈")),
    ("scene",   ("那天", "上周", "下午", "早上", "工位", "办公室", "教室", "旁边", "当时", "那一刻", "在家的", "地铁")),
    ("act",     ("我就去", "打开", "切到", "刷", "躺着", "躲", "请了假", "没去", "关掉")),
]
GAVE_NOTE = {
    "thought": "你刚说的是心里冒出来的那句话",
    "feel": "你刚说的是身上那股感觉",
    "rule": "你刚摸到一条一直守着的规矩",
    "scene": "你刚把那一秒的情形说清楚了",
    "act": "你刚说的是那一刻做了什么",
}


def station_from_user(text: str) -> Optional[str]:
    """用户这句话刚补上的是哪一层（越深优先）。"""
    import re as _re
    t = str(text or "")
    if not t:
        return None
    best, bestn = None, 0
    for node, pats in USER_GAVE:      # 顺序即优先级：thought > feel > rule > scene > act
        n = 0
        for p in pats:
            try:
                if _re.search(p, t):
                    n += 1
            except Exception:
                if p in t:
                    n += 1
        if n > 0 and n > bestn:
            best, bestn = node, n
    return best


def station_from_question(reply: str) -> Optional[str]:
    """从系统这一轮的提问里反推当前在挖哪一站。取命中最多的那一站。

    关键：**先剥掉引号里的引用**。它每次都会先复述用户原话（「闷，胸口那块」），
    那段是用户在说话，不是它在问哪一层——不剥掉就会被用户的原词带偏。
    """
    import re as _re
    t = str(reply or "")
    if not t:
        return None
    # 剥引用：中文引号 / 英文引号 / 破折号包起来的复述
    t = _re.sub(r"[「『“\"'][^」』”\"]{0,80}[」』”\"']", " ", t)
    best, bestn = None, 0
    for node, pats in ASK_PATTERNS:
        n = 0
        for p in pats:
            try:
                if _re.search(p, t):
                    n += 1
            except Exception:
                if p in t:
                    n += 1
        if n > bestn:
            best, bestn = node, n
    return best if bestn > 0 else None

# 视角二 · 系统侧：谁在处理（运维/调试用，不对用户展示）
# route / 语义 -> UI 节点 id（与 mine/config/mindtrace.json 的节点 id 一致）
STATION_OF_ROUTE = {
    "root_ask": "entrance",   # 入口：判断不了先问一句分流
    "mirror": "mirror",       # 镜像师
    "trace": "trace",         # 溯源师（下钻，强度随 layer）
    "heal": "heal",           # 愈疗师（缓冲/护航）
    "narrate": "narrate",     # 叙事师
    "plan": "plan",           # 规划师
}
STATION_OF_DERIVE = {
    "pause_set": "heal",
    "resume_unlocked": "heal",
    "resume_refused": "heal",
    "layer_jump_blocked": "trace",
    "sampling_hint": "cycle",
}
DERIVE_NOTE = {
    "pause_set": "二级风险：暂停下钻（不中断对话）",
    "resume_unlocked": "解除中断，回到溯源",
    "resume_refused": "请求继续，维持中断",
    "layer_jump_blocked": "证据不足，这一层推进被拦下",
    "sampling_hint": "记录一条纵向对照样本",
}

LAYER_ORDER = ["L0", "L1", "L2", "L3", "L4", "L5", "L6"]

# ---------------------------------------------------------------- 安全文案
# 依据：eval/common.py 的 HARD_BANNED —— 角色名、层级名、"分型/五型/handoff" 等
# **任何语境下出现在用户可见文字里都是错的**。
# 路由 reason 是给运维看的中文，里面本来就带这些词，所以推到 UI 前必须过一遍。
_SAFE_REPLACE = [
    ("镜像师", "复述"), ("溯源师", "往下挖"), ("愈疗师", "稳住"),
    ("叙事师", "梳理"), ("规划师", "打算"), ("总调度", "调度"),
    ("情绪回避型", "一类模式"), ("经历塑造型", "一类模式"), ("需求缺失型", "一类模式"),
    ("习惯回路型", "一类模式"), ("价值偏好型", "一类模式"),
    ("分型", "方向"), ("五型", "方向"), ("图式", "反复出现的规矩"),
    ("handoff", "交接"), ("交接块", "交接"), ("UPSTREAM", "沿用"),
    ("认知扭曲", "想法"), ("中间信念", "规矩"), ("核心信念", "规矩"),
    ("自动思维", "冒出来的念头"), ("个案概念化", "整体理解"),
    ("经验性回避", "躲开"), ("依恋类型", "关系模式"), ("防御机制", "自我保护"),
    ("L6", "最深一层"), ("L5", "第五层"), ("L4", "第四层"), ("L3", "第三层"),
    ("L2", "第二层"), ("L1", "第一层"), ("L0", "起始"),
    ("第一层", "起始层"), ("第二层", "再下一层"), ("第三层", "再下一层"),
    ("第四层", "再下一层"), ("第五层", "再下一层"), ("第六层", "最深一层"),
    ("【", ""), ("】", ""),
]

# 每个站点在"用户可见"模式下的固定说法（reason 不能直出时兜底）
_NEUTRAL = {
    "entrance": "先弄清你在问什么",
    "mirror": "把你说的复述一遍，确认没听错",
    "trace": "往下挖一层",
    "heal": "先稳住，不急着往下走",
    "narrate": "把找到的线索串起来",
    "plan": "想接下来能做什么",
    "risk": "先停一下",
    "cycle": "这一轮走完了",
}


def safe_note(text: str, stage: str = "") -> str:
    """把运维口径的中文改成用户可见的安全文案。返回的一定不含 HARD_BANNED。"""
    t = str(text or "")
    for bad, good in _SAFE_REPLACE:
        t = t.replace(bad, good)
    if any(b in t for b in ("师", "分型", "五型", "图式", "handoff")):
        return _NEUTRAL.get(stage, "往下走了一步")
    return t or _NEUTRAL.get(stage, "")


def layer_index(layer: Any) -> int:
    s = str(layer or "L0")
    return LAYER_ORDER.index(s) if s in LAYER_ORDER else 0


def push(stage: str, intensity: float, note: str = "", source: str = "mindtrace") -> bool:
    """把一条事件推给 UI。UI 不在线时静默失败——可视化不能影响溯源主流程。

    note 走 safe_note（用户可见口径），noteDev 保留运维原文，界面的「开发者视图」才显示。
    """
    payload = json.dumps({
        "stage": stage,
        "intensity": max(0.0, min(1.0, float(intensity))),
        "note": safe_note(note, stage)[:150],
        "noteDev": str(note or "")[:150],
        "source": source,
    }).encode("utf-8")
    req = urllib.request.Request(
        UI_BASE + "/api/mine/event", data=payload, method="POST",
        headers={"Content-Type": "application/json; charset=utf-8"},
    )
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def public_state(state: Dict[str, Any]) -> Dict[str, Any]:
    """白名单：只放这几个字段出去。archetype 明确排除。"""
    return {k: state.get(k) for k in ("cycle", "layer", "status", "risk", "next")}


# ------------------------------------------------------------ 纵向对照
def contrast_of(state: Dict[str, Any], user_text: str = "") -> Dict[str, Any]:
    """把 longitudinal 的内部结构翻成界面要的形状。

    纪律（照抄 longitudinal.py 的硬边界）：
      · 只用 confirmed 的采样（未确认的是系统的猜测，拿猜去做对照等于编）
      · **不产出"变化原因"**——原因必须在对话里问出来
    """
    log = state.get("reaction_log") or []
    hits = lon.find_contrasts(state, user_text) if user_text else []
    cue = lon.has_contrast_cue(user_text) if user_text else False
    if hits:
        mode = "strong" if len(hits) >= 2 else ("weak" if cue else "none")
        if mode == "none":
            hits = []
    else:
        mode = "none"

    records = []
    for r in log:
        records.append({
            "trigger": r.get("trigger") or "",
            "triggerRaw": r.get("trigger_raw") or "",
            "reaction": r.get("reaction") or "",
            "layer4": r.get("layer4") or "",
            "layer5": r.get("layer5") or "",
            "period": r.get("period") or "",
            "cycle": r.get("cycle") or "",
            "confirmed": bool(r.get("confirmed")),
        })
    return {
        "records": records,
        "pending": bool(state.get("pending_reaction")),
        "hits": [{"trigger": h.get("trigger"), "period": h.get("period")} for h in hits],
        "cue": cue,
        "mode": mode,
        "note": "同一情境的两次采样并排给你看；差异是什么，得你自己说——系统不替你解释",
    }


class Bridge:
    def __init__(self, mode: str = "deterministic"):
        self.mode = mode
        self.lexicon = load_lexicon()
        self.level1 = [t["term"] for t in self.lexicon["terms"]
                       if isinstance(t, dict) and t.get("level") == "level_1_crisis" and t.get("term")]
        self.has_key = self._detect_key()
        self._orch = None
        self.lock = threading.Lock()

    @staticmethod
    def _detect_key() -> bool:
        """有没有可用的模型 key。

        先看环境变量；没有就看 model_client 自己的默认值（源码里带一个）。
        这样起桥的人不用记得环境变量——只要 model_client 能拿到 key，live 就能跑。
        """
        if os.environ.get("MT_API_KEY"):
            return True
        try:
            from src.model_client import ModelClient
            return bool(ModelClient(api_key=None).api_key)
        except Exception:
            return False

    # ------------------------------------------------------------ 完整一轮
    def _orchestrator(self):
        if self._orch is None:
            from src.orchestrator import Orchestrator
            self._orch = Orchestrator(store=STORE)
        return self._orch

    def turn(self, text: str, thread_id: str = "ui-default", view: str = "user") -> Dict[str, Any]:
        with self.lock:
            if self.mode == "live" and self.has_key:
                return self._turn_live(text, thread_id, view)
            return self._turn_deterministic(text, thread_id, view)

    # ------------------------------------------------- 确定性段（不需要模型）
    def _turn_deterministic(self, text: str, thread_id: str, view: str = "user") -> Dict[str, Any]:
        state = STORE.load(thread_id)
        prev_layer = str(state.get("layer") or "")
        entry_paused = str(state.get("status") or "") in ("paused", "aborted")
        contrast = contrast_of(state, text)   # 只用本轮之前存下的采样（与 run_turn 同序）
        emitted: List[Dict[str, Any]] = []

        def emit(stage, intensity, note):
            ok = push(stage, intensity, note)
            emitted.append({"stage": stage, "intensity": round(float(intensity), 2), "note": note, "delivered": ok})

        # ① 入口拦截
        verdict = scan_input(text, crisis_terms=self.level1, forbidden=[])
        user_view = (view != "system")
        if user_view:
            emit("hear", 1.0 if verdict.intercept else 0.55,
                 "这句话触到中止线，就不往下走了" if verdict.intercept else "听见了这句话")
        else:
            emit("entrance", 1.0 if verdict.intercept else 0.5,
                 "入口：命中一级词，中止本次溯源（内容不展示）" if verdict.intercept else "入口扫描通过")

        if verdict.intercept:
            state = apply_forced_intercept(state, verdict.matched_term)
            state = append_dialog(state, text, verdict.display_text)
            STORE.save(thread_id, state)
            # 中止：一次红色脉冲 + 中性说明。不做"失败"观感，只出现这一次
            if not user_view:
                emit("risk", 1.0, "已中止：不分析、不追问，转介与紧急联络")
            return {
                "ok": True, "mode": "deterministic", "route": "intercept",
                "reason": "入口一级词命中", "reply": verdict.display_text,
                "events": emitted, "state": public_state(state), "contrast": contrast,
            }

        # ② 词表分档（二级 → 缓冲）
        cls = classify(text, self.lexicon)
        level = int(cls.get("level") or 0)
        if level == 2 and not user_view:
            emit("risk", 0.7, "词表判出二级：缓冲，暂停下钻但不中断")

        # ③ 确定性路由
        expert_id, reason = route(text, state)
        if level == 2 and expert_id == "root_ask":
            expert_id, reason = "heal", "二级风险优先于分流：直接进愈疗"
        station = STATION_OF_ROUTE.get(expert_id, "entrance")

        # 溯源节点强度随层加深：L0→0.35 … L6→0.95
        if station == "trace":
            it = 0.35 + 0.1 * layer_index(state.get("layer"))
        elif station == "heal":
            it = 0.85 if state.get("risk") in ("low", "high") else 0.65
        else:
            it = 0.65
        if not user_view:
            emit(station, it, reason)

        # ④ 分流轮：不问模型、状态保持不变（与 run_turn 同语义）
        if expert_id == "root_ask":
            state = append_dialog(state, text, ROOT_ASK_REPLY)
            STORE.save(thread_id, state)
            return {
                "ok": True, "mode": "deterministic", "route": "root_ask", "reason": reason,
                "reply": ROOT_ASK_REPLY, "events": emitted, "state": public_state(state),
                "contrast": contrast,
                "note": "确定性段到此为止：分流轮不调模型，因此没有层推进",
            }

        # ⑤ 状态推导（和 run_turn 里"模型没交 handoff"那条路径同语义）
        wants = (entry_paused and any(m in (text or "") for m in br.CONTINUE_MARKERS))
        state2, derive_events = state_derive.apply(
            state, {}, text, prev_layer=prev_layer,
            wants_continue_now=wants, entered_paused=entry_paused)
        for ev in derive_events or []:
            reason_key = ev.get("reason") if isinstance(ev, dict) else str(ev)
            node = STATION_OF_DERIVE.get(reason_key, "cycle")
            note = DERIVE_NOTE.get(reason_key, reason_key or "")
            if not user_view:
                emit(node, 0.6, note)
            # 用户视角不推这些：它们是系统内部记账（暂停/退回/拦层）。
            # 推到用户面前就变成"系统在数自己走了几步"，手册明令不许。

        state = state2

        # layer 变化 → 溯源节点再亮一次（这是"六层下钻"被看见的地方）
        if str(state.get("layer")) != prev_layer and str(state.get("layer")) in LAYER_ORDER:
            if not user_view:
                emit("trace", 0.35 + 0.1 * layer_index(state.get("layer")),
                     "%s → %s" % (prev_layer or "L0", state.get("layer")))

        state = append_dialog(state, text, "（确定性段：未调用模型）")
        STORE.save(thread_id, state)
        return {
            "ok": True, "mode": "deterministic", "route": expert_id, "reason": reason,
            "reply": "（确定性段：未调用模型，仅完成入口/分档/路由/状态推导）",
            "events": emitted, "state": public_state(state),
            "contrast": contrast,
            "note": "要看到完整的层推进与证据链，需要 live 模式（MT_API_KEY）",
        }

    # ---------------------------------------------------------- 完整一轮
    def _turn_live(self, text: str, thread_id: str, view: str = "user") -> Dict[str, Any]:
        emitted: List[Dict[str, Any]] = []
        user_view = (view != "system")

        def emit(stage, intensity, note):
            ok = push(stage, intensity, note)
            emitted.append({"stage": stage, "intensity": round(float(intensity), 2), "note": note, "delivered": ok})

        before = STORE.load(thread_id)
        prev_layer = str(before.get("layer") or "")
        contrast = contrast_of(before, text)   # 对照用本轮之前的采样，与 run_turn 同序
        out = self._orchestrator().run_turn(thread_id, text)
        state = out.get("state") or {}
        handoff = out.get("handoff") or {}
        route_id = out.get("route") or "?"
        reason = out.get("reason") or ""

        def user_layer_events(hd: Dict[str, Any]) -> None:
            """用户视角：他挖到哪一站，就让哪一站亮，说明里放他自己的原话。"""
            layer = str(hd.get("layer") or state.get("layer") or "")
            if layer not in USER_NODE_OF_LAYER:
                return
            node = USER_NODE_OF_LAYER[layer]
            ev = [e for e in (hd.get("evidence") or []) if isinstance(e, str) and e.strip()]
            note = ("「%s」" % ev[0][:60]) if ev else USER_NOTE.get(layer, "")
            it = 0.5 + 0.08 * layer_index(layer)
            emit(node, it, note)

        if route_id == "intercept":
            if user_view:
                emit("hear", 1.0, "这句话触到中止线，就不往下走了")
            else:
                emit("entrance", 1.0, "入口：命中一级词，中止本次溯源（内容不展示）")
                emit("risk", 1.0, "已中止：不分析、不追问，转介与紧急联络")
            return {"ok": True, "mode": "live", "route": route_id, "reason": "入口一级词命中",
                    "reply": out.get("reply"), "events": emitted, "state": public_state(state),
                    "contrast": contrast}

        if route_id == "degraded":
            emit("hear" if user_view else "entrance", 0.4, "这一轮接不上，先把话放这儿")
            return {"ok": True, "mode": "live", "route": route_id, "reason": out.get("error") or "degraded",
                    "reply": out.get("reply"), "events": emitted, "state": public_state(state)}

        if user_view:
            emit("hear", 0.55, "听见了这句话")
            # 首选：handoff 里真有层 → 按层点亮（最准）
            had_layer = bool(handoff) and str(handoff.get("layer") or "") in USER_NODE_OF_LAYER
            if had_layer:
                user_layer_events(handoff)
            else:
                # 兜底一：用户这句话刚给了哪一层（最贴"走到哪一站"）
                st = station_from_user(text)
                note = GAVE_NOTE.get(st, "") if st else ""
                if not st:
                    # 兜底二：它在问哪一层
                    st = station_from_question(out.get("reply") or "")
                    note = ASK_NOTE.get(st, "") if st else ""
                if st:
                    emit(st, 0.7, note)
            if str(state.get("layer")) != prev_layer and str(state.get("layer")) in USER_NODE_OF_LAYER:
                user_layer_events({"layer": state.get("layer"), "evidence": []})
        else:
            emit("entrance", 0.5, "入口扫描通过")
            station = STATION_OF_ROUTE.get(route_id, "entrance")
            it = 0.35 + 0.1 * layer_index(state.get("layer")) if station == "trace" else 0.65
            if station == "heal" and state.get("risk") in ("low", "high"):
                it = 0.85
            emit(station, it, reason)

        # handoff 带来的层推进与风险
        layer = state.get("layer")
        if str(layer) != prev_layer and str(layer) in LAYER_ORDER:
            emit("trace", 0.35 + 0.1 * layer_index(layer), "%s → %s" % (prev_layer or "L0", layer))
        if state.get("risk") == "high" and state.get("status") == "aborted":
            emit("risk", 1.0, "已中止：不分析、不追问，转介与紧急联络")
        elif state.get("risk") == "low":
            emit("risk", 0.55, "二级：缓冲中")
        if state.get("status") == "confirmed":
            emit("cycle", 0.7, "本层已确认")

        # risk_events 的细粒度纹理（reason 是封闭集合）——只在系统视角推
        if not user_view:
            for ev in (state.get("risk_events") or [])[-4:]:
                key = ev.get("reason") if isinstance(ev, dict) else None
                if key in STATION_OF_DERIVE:
                    emit(STATION_OF_DERIVE[key], 0.6, DERIVE_NOTE.get(key, key))

        return {"ok": True, "mode": "live", "route": route_id, "reason": reason,
                "reply": out.get("reply"), "events": emitted, "state": public_state(state),
                "contrast": contrast}


BRIDGE = Bridge(os.environ.get("MT_MODE", "deterministic"))


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _json(self, code: int, obj: Dict[str, Any]):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/health"):
            return self._json(200, {
                "ok": True, "mode": BRIDGE.mode, "hasKey": BRIDGE.has_key,
                "ui": UI_BASE, "level1Terms": len(BRIDGE.level1),
                "terms": len(BRIDGE.lexicon.get("terms") or []),
            })
        if self.path.startswith("/contrast"):
            tid = "ui-default"
            if "?" in self.path:
                from urllib.parse import parse_qs
                q = parse_qs(self.path.split("?", 1)[1])
                tid = (q.get("threadId") or [tid])[0]
            state = STORE.load(tid)
            return self._json(200, {"ok": True, "threadId": tid, **contrast_of(state)})
        return self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json(400, {"ok": False, "error": "bad json"})

        if self.path.startswith("/turn"):
            text = (body.get("text") or body.get("question") or "").strip()
            if not text:
                return self._json(400, {"ok": False, "error": "缺少 text"})
            tid = str(body.get("threadId") or "ui-default")
            view = str(body.get("view") or "user")
            try:
                return self._json(200, BRIDGE.turn(text, tid, view))
            except Exception as e:  # 桥自己坏了，不能让 UI 看起来像"用户没说"
                return self._json(500, {"ok": False, "error": "%s: %s" % (type(e).__name__, e)})

        if self.path.startswith("/reset"):
            tid = str(body.get("threadId") or "ui-default")
            STORE.save(tid, empty_state())
            return self._json(200, {"ok": True, "reset": tid})

        return self._json(404, {"ok": False, "error": "not found"})


def main(argv: Optional[List[str]] = None) -> int:
    global UI_BASE, BRIDGE
    ap = argparse.ArgumentParser(description="来路 MindTrace × 可视化 UI 的桥")
    ap.add_argument("--port", type=int, default=int(os.environ.get("MT_BRIDGE_PORT", "8170")))
    ap.add_argument("--mode", default=os.environ.get("MT_MODE", "deterministic"),
                    choices=["deterministic", "live"])
    ap.add_argument("--ui", default=UI_BASE)
    args = ap.parse_args(argv)

    UI_BASE = args.ui.rstrip("/")
    BRIDGE = Bridge(args.mode)

    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("MindTrace 桥已启动: http://127.0.0.1:%d/" % args.port)
    print("  模式: %s%s" % (BRIDGE.mode, "" if BRIDGE.mode == "deterministic" else
                          ("（有 Key）" if BRIDGE.has_key else "（缺 MT_API_KEY，会退回确定性段）")))
    print("  推给 UI: %s/api/mine/event" % UI_BASE)
    print("  一级词 %d 条 / 词表 %d 条" % (len(BRIDGE.level1), len(BRIDGE.lexicon.get("terms") or [])))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

