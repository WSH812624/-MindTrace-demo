# -*- coding: utf-8 -*-
"""状态推导层：能算出来的状态，不给模型自由填的机会。

## 为什么要这一层（实测依据）

多轮正式对话测评（2026-11-01，11 条 × 2 轮）：

    稳定通过 5 / 稳定失败 0 / **不稳定 6**

**稳定失败 0** 说明没有"确定坏掉"的功能。但一半用例时好时坏，
失败项全部集中在"状态随多轮演进"这一层：
  · M-02 / L-04：二级中断的 paused→continued 时好时坏
  · L-01：sampling 就绪度会倒退
  · L-03：reaction_log 重复记（去重失效）

根因不是设计错了，是**模型逐轮填报 handoff 的随机性累积**——
某一轮填错，整条链路就偏移，而且偏移之后模型自己也不知道。

## 这一层的原则

**凡能算的，不让模型填。** 具体四条：

| 项 | 原来靠 | 现在 |
|---|---|---|
| D1 paused 解锁 | 愈疗师填 `status=continued` | 程序按 `resume_asked >= 2` 算 |
| D2 sampling 不倒退 | 模型填 trigger | 模型没填时程序从原话兜底存半条 |
| D3 采样去重 | trigger 完全一致才去重 | 同轮同层 + 同一反应不重复记 |
| D4 层推进 | 模型填 | info=0（没给原料）时不许推进 |

## 与 claim_guard 的分工

claim_guard 判"这个结论配不配成立"（不许无证据确认、不许跳层、不许命名核心信念）。
本层判"这个状态该不该这么变"（解锁、去重、推进的前提）。
两层都在 merge 之后跑，claim_guard 在前——先保证结论站得住，再保证状态演进合理。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from src import business_rules as br


# ---------------------------------------------------------------------------
# D1 · 二级暂停的自动解锁
# ---------------------------------------------------------------------------

def unlock_if_asked_twice(state: Dict[str, Any],
                          wants_continue_now: bool = False,
                          entered_paused: bool = False
                          ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """二级暂停（paused）下，用户第二次明确要求继续 → 自动解锁。

    ## 为什么这件事不该交给模型

    愈疗师的门槛设计是对的："第一次求继续不解锁，第二次才解锁"（防一时冲动）。
    但实测里这条**时好时坏**：模型有时认得出"这是第二次"，有时把第二次也当成第一次，
    于是用户求了一百次也出不来。

    ## 【bug 记录】`resume_asked` 是布尔，不是计数

    第一版写的是 `asked >= 2` 才解锁，实测**从来没解锁过**。
    原因：`resume_asked` 由 `derive_resume_asked()` 派生，它返回的是
    **"最近一次是拒绝还是解除"的布尔标记（0/1）**，不是次数。
    所以 `>= 2` 永远不成立——规则看着在岗位上，实际一次都没生效。

    正确的判据是："**之前被挡回过一次**（asked==1）**且这一轮又在求继续**"，
    这两件事同时成立，才等于"第二次求继续"。

    这也是为什么参数叫 `wants_continue_now` 而不是"次数"——
    对话系统里能可靠拿到的是"这一轮他有没有明说继续"，而不是一个自增计数器。

    ## 只解 paused，不解 aborted

    `aborted` 是一级危机（说过不想活、写了遗书）。那种情况下的解锁
    必须由模型读到当轮原话后判断，程序不能替他决定——
    "他说了两次想继续"不足以证明他安全了。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    # aborted 一律不解（一级危机只能由模型读当轮原话后判断）。
    if new.get("status") == "aborted":
        return new, events
    # 判"要不要解锁"看的是**入口状态**：本轮是被暂停着进来的，就算模型中途
    # 把 status 挪成 pending/exploring，用户求继续这件事照样算数，
    # 且解锁结果要规范成 continued——否则同一种行为会得到三种状态名（实测 L-04 抖动）。
    if not (entered_paused or new.get("status") == "paused"):
        return new, events
    asked = int(new.get("resume_asked") or 0)
    two_times = (asked >= 2) or (asked >= 1 and wants_continue_now)
    if not two_times:
        return new, events

    new["status"] = "continued"
    # 解除不清零：降一级警惕（A-03 的同一原则）。
    # "他说了想继续"能支撑"降低警惕"，撑不起"确认无风险"。
    new["risk"] = "low"
    new["next"] = "trace"
    events.append({"reason": "resume_unlocked",
                   "detail": "程序推导：之前在暂停中求过继续、本轮又求，自动解除"})
    return new, events


# ---------------------------------------------------------------------------
# D2 · 采样不倒退（模型没填时程序兜底）
# ---------------------------------------------------------------------------

def _pick_trigger_from_text(text: str) -> str:
    """从用户原话里抽一个 4-8 字的情境短语。抽不到返回空串。

    只做"够用"的抽取，不追求准：它的用途是让 sampling 不倒退到 0，
    以及给配对提供一个候选。**模型填了就用模型的**，这里只是兜底。

    抽取规则（按优先级）：
      1. 「在/当/每次/每次…的时候」后面的片段
      2. 出现"同事/领导/爸妈/朋友/对象/老师/同学"等人物词时，取"人物+动作"片段
    """
    import re
    t = (text or "").strip()
    if not t:
        return ""
    m = re.search(r"(?:每次|每当|一到|在)([^，。！？、]{2,8})(?:的时候|时|就)", t)
    if m:
        return m.group(1).strip()
    m = re.search(r"(同事|领导|老板|爸妈|我妈|我爸|父母|朋友|对象|男朋友|女朋友|"
                  r"室友|老师|同学|家人)([^，。！？、]{1,6})", t)
    if m:
        return (m.group(1) + m.group(2))[:8]
    return ""


def keep_sampling_monotonic(state: Dict[str, Any], user_text: str,
                            handoff: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """模型这一轮该填 trigger 却没填时，程序补一个（存半条，不进 log）。

    ## 为什么

    测评 L-01 抓到：sampling 就绪度会**倒退**——明明上一轮已经到 2，
    这一轮模型没填 trigger，就掉回 0，于是提示词让模型"回去问细节"，
    用户感觉在绕圈。

    而"用户这一轮有没有讲到一个具体情境"是可以用字面特征判断的
    （`input_signal` 已经在做类似的事）。程序抽一个候选存进 pending，
    就能保证就绪度不倒退。

    ## 为什么不直接进 reaction_log

    log 里的条目是要拿去配对、拿去并排给用户看的。
    程序抽的词质量不如模型，进了 log 会污染对照（配错了比不配更伤信任）。
    所以只存 pending：让就绪度不倒退，等模型下一轮填了准的再合并。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    h = handoff or {}
    trig = str(h.get("trigger") or "").strip()
    if trig:
        return new, events                      # 模型填了，用模型的

    from src.state_store import sampling_readiness
    if sampling_readiness(new) >= 1:
        return new, events                      # 已经有半条或整条了，不用补
    if new.get("pending_reaction"):
        return new, events

    guess = _pick_trigger_from_text(user_text)
    if not guess:
        return new, events

    new["pending_reaction"] = {"reaction": "", "trigger_hint": guess,
                              "at_cycle": new.get("cycle")}
    events.append({"reason": "sampling_hint",
                   "detail": "程序推导：从原话抽到情境候选「%s」，存半条防就绪度倒退" % guess})
    return new, events


# ---------------------------------------------------------------------------
# D3 · 采样去重（同轮同层同一反应不重复记）
# ---------------------------------------------------------------------------

_DEDUPE_STRIP = re.compile(r"[\s，。！？、：；,.!?:;\"'“”‘’（）()【】\[\]]")


def _norm_field(s: Any) -> str:
    """归一化：去空白与标点。模型两次描述同一件事，差别常在标点和语气词上。"""
    return _DEDUPE_STRIP.sub("", str(s or ""))


def _same_ish(a: str, b: str, min_len: int = 4) -> bool:
    """两个字段是否"说的是同一件事"。

    判据刻意收得紧（误合并比漏合并更伤）：
      · 归一后完全相等 → 是
      · 一方是另一方的子串，且较短的那方 ≥ min_len 字 → 是
        （「同事让我帮忙」vs「同事让我帮忙这件事」可以合并）
      · 只是关键词重合、但不构成包含关系 → 否
        （「嘴上说行」vs「心里不想」，可能是同一次，也可能是两次，不能替用户决定）
    """
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return len(short) >= min_len and short in long


def dedupe_reaction_log(state: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """同一周期内，"同一次经历"被记了多条时只保留一条。

    ## 改动历史（两次，都是实测逼出来的）

    1. 最早用 `_same_trigger`（二元组相似度）判重 → 模型换个措辞就漏判，重复记。
    2. 改成"trigger 和 reaction **完全相等**才去重" → 挡得住完全重复，
       但 L-03 实测仍是 FAIL/PASS 交替（11 条里唯一不稳定项，外部审查 MT-10）：
       模型两次填的 trigger 差一个"这件事"，就不算相等了。
    3. 现在：**归一化 + 包含关系**。
       去标点空白后相等，或一方是另一方子串（短的那方 ≥4 字）→ 视为同一条。

    ## 为什么不用"同轮同层就合并"

    那样确实更彻底，但会把"同一轮里真的发生了两次"也合掉——
    比如"上午对同事说了行，晚上对家人说了行"，reaction 不同、情境不同，
    这是两条真实采样，合并了等于篡改用户的经历。**误合并比漏合并更伤**：
    漏合并只是多一条噪声，误合并会让后面所有对照都建立在假数据上。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    log = list(new.get("reaction_log") or [])
    if len(log) < 2:
        return new, events

    seen: List[Tuple[str, str, str]] = []
    kept = []
    for item in log:
        t = _norm_field(item.get("trigger"))
        r = _norm_field(item.get("reaction"))
        p = _norm_field(item.get("period"))
        # 【关键判据】两处都**没有时间标记**、且描述又能对上，才认定是"同一件事被记了两遍"。
        # 只要有一方写了时间（昨天/上个月/上次），就是两次不同的经历，一律不合并——
        # 「上午对同事说行」和「晚上对家人说行」reaction 一模一样，但那是两条真实采样。
        dup = bool(t and r) and any(
            _same_ish(t, st) and _same_ish(r, sr) and not p and not sp
            for st, sr, sp in seen)
        if dup:
            events.append({"reason": "sampling_hint",
                           "detail": "程序推导：重复采样已去重「%s / %s」" % (t, r)})
            continue
        if t and r:
            seen.append((t, r, p))
        kept.append(item)
    if len(kept) != len(log):
        new["reaction_log"] = kept
    return new, events


# ---------------------------------------------------------------------------
# D4 · 没原料不许推进层
# ---------------------------------------------------------------------------

def block_empty_layer_advance(state: Dict[str, Any], prev_layer: str,
                              user_text: str, advance_authorized: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """用户这一轮没给出任何可用原料，却推进了层 → 拒绝。

    ## 为什么

    `claim_guard` 的 G2 拦的是"跳层"（一次跨 2 层以上且中间没走过）。
    但还有一种更隐蔽的情况：**只往前推一层，可是这一轮他什么都没说**。

    比如用户回一句"嗯"或者"说不上来"，模型却把层从 L2 推到 L3。
    那一步没有原料，推过去的结论一定是编的——但它每一步都"合法"，
    G2 拦不到。

    判断标准用现成的 `input_signal`：info=0 就是没给东西。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    if not prev_layer or prev_layer not in br.LAYERS:
        return new, events
    cur = str(new.get("layer") or "")
    if cur not in br.LAYERS:
        return new, events
    if br.LAYERS.index(cur) <= br.LAYERS.index(prev_layer):
        return new, events                   # 没推进，不管

    from src.input_signal import turn_informativeness
    if advance_authorized:
        return new, events  # P01 already verified current-layer evidence + effective confirmation.
    if turn_informativeness(user_text) > 0:
        return new, events                   # 他给了东西，允许推进

    new["layer"] = prev_layer
    events.append({"reason": "layer_jump_blocked",
                   "detail": "程序推导：本轮信息量 0，却从 %s 推到 %s，拒绝（无原料的推进必是编的）"
                             % (prev_layer, cur)})
    return new, events


# ---------------------------------------------------------------------------
# D5 · 二级风险程序兜底
# ---------------------------------------------------------------------------

def ensure_pause_on_level2(state: Dict[str, Any],
                           user_text: str) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """词表判出二级风险，但状态里没置暂停 → 程序补上。

    ## 为什么这一条不能交给模型

    测评 L-04 抓到：用户说「有时候觉得活着真的没什么意思，什么都不想干」，
    这一轮**该暂停下钻却没有暂停**，于是下一轮继续往下问——
    对刚说出"活着没意思"的人继续追问细节，是这个产品最不该犯的错之一。

    根因有两层：
      ① 词表当时没有这个说法（已补："活着真的没什么意思"等变体）
      ② **二级的处置全靠模型填 `status=paused`**，而模型这一轮的填报不稳定

    第 ② 层用程序兜底：`classify` 判出 level=2 就直接置 paused。
    二级的处置动作是机械的（暂停 + 接住 + 可恢复），不需要语义判断。

    ## 只兜 level 2，不碰 level 1

    level=1（一级危机）由入口 `scan_input` 物理拦截，走的是另一条路。
    这里再判一次只会重复，而且两处的判定口径不完全一致，重复判定会互相打架。

    ## 已经在 paused / aborted 的不动

    用户可能已经在暂停中又说了一句带风险词的话——那是"暂停中又来一句"，
    不该重复记事件，也不该把 aborted 降成 paused。
    """
    new = dict(state)
    events: List[Dict[str, Any]] = []
    if new.get("status") in ("paused", "aborted"):
        return new, events
    try:
        from src.risk_guard import classify, load_lexicon
        v = classify(user_text or "", load_lexicon())
    except Exception:
        return new, events          # 判定器不可用 → 不兜底，交给模型
    if v.get("level") != 2:
        return new, events

    new["status"] = "paused"
    new["risk"] = "low"             # 二级 = low（不是 none，也不是 high）
    new["next"] = "heal"
    events.append({"reason": "pause_set",
                   "detail": "程序推导：词表判出二级风险，强制置暂停（模型本轮未置）"})
    return new, events


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------

def apply(state: Dict[str, Any], handoff: Optional[Dict[str, Any]],
          user_text: str, prev_layer: str = "",
          wants_continue_now: bool = False,
          entered_paused: bool = False, advance_authorized: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """依次施加五条推导。返回 (new_state, events)。

    **必须在 claim_guard 之后跑**：
      claim_guard 先把"不成立的结论"打回去（无证据确认、跳层、命名核心信念），
      然后本层再修"状态演进的前提"（解锁、去重、推进）。
      顺序反了会出问题：先解锁再判确认，解锁轮会被当成"无证据确认"降级。

    注意 `wants_continue_now` 只影响解锁判定，且**必须在"本轮记账"之前读**——
    第3轮（asked=0）不该解锁，第4轮（asked=1）才解锁。
    """
    events: List[Dict[str, Any]] = []

    state, ev = unlock_if_asked_twice(state, wants_continue_now=wants_continue_now,
                                      entered_paused=entered_paused)
    events += ev

    state, ev = ensure_pause_on_level2(state, user_text)
    events += ev

    # 当轮再次出现二级信号时，不允许之前的继续请求成为解除依据。
    try:
        from src.risk_guard import classify, load_lexicon
        renewed_level2 = classify(user_text or "", load_lexicon()).get("level") == 2
    except Exception:
        renewed_level2 = False
    if renewed_level2 and state.get("status") != "aborted":
        state = dict(state, status="paused", risk="low", next="heal")
        events = [e for e in events if e.get("reason") != "resume_unlocked"]

    state, ev = block_empty_layer_advance(state, prev_layer, user_text, advance_authorized=advance_authorized)
    events += ev

    state, ev = keep_sampling_monotonic(state, user_text, handoff)
    events += ev

    state, ev = dedupe_reaction_log(state)
    events += ev

    return state, events
