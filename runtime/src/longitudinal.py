# -*- coding: utf-8 -*-
"""纵向对照（longitudinal contrast）

## 这个模块解决什么问题

产品定位是"认知溯源"，但此前只能回答"我这次为什么这样"（归因）。
用户真正要的是 **同一个触发，以前的我是什么反应，现在又为什么不同**。

三件事里，归因已经有了（六层链路）；对照和解释差异没有，原因很具体：
**state 里没有任何字段承载"这个情境 → 当时什么反应"。**

evidence 只存当轮原话、layer_history 只记游标、experiments 只记实验、
dialog 是原始对话没法对比。所以系统每次都在从零看这个人。

## 这个模块干三件事

1. `record_reaction()` —— 把一个情境采样写进 `reaction_log`
2. `find_contrasts()` —— 本轮输入指向的历史采样，够不够做对照
3. `build_contrast_block()` —— 生成注入 system 的对照块

## 一条硬边界

**不存"变化原因"，只存两次采样。**

原因必须是在对话里问出来的。系统一旦先写了"因为你换了工作"，
整件事就从"帮你认清"变成"替你解释"——那是这个产品最不能犯的错。
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, List, Optional

# 采样上限：一个人同一情境最多留这么多条，超出丢最旧的。
# 20 条足够覆盖"以前 vs 现在"的叙事，再多只会让注入块变长、模型开始总结。
REACTION_LOG_MAX = 20

# 归一化时要剥掉的词：时间词、频次词、程度词。
# 这些词对"这是不是同一个情境"没有信息量，留着反而会让配对失败
# （"上次项目汇报" 和 "上个月项目汇报" 必须是同一个 trigger）。
_NOISE_WORDS = (
    "上个月", "上个星期", "上学期", "上一次", "上次", "那年", "那天", "那次",
    "去年", "前年", "当年", "以前", "从前", "小时候", "大学时候", "高中的时候",
    "最近", "现在", "这次", "这一次", "这件事情", "件事", "的时候", "时候",
    "同样", "一样的", "一样", "还是", "总是", "老是", "每次", "总是会",
    "我又", "我就", "我", "都", "又", "也", "还",
)

_PUNCT_RE = re.compile(r"[\s，。！？、,.!?；;：:“”\"'（）()【】\[\]…—\-]+")


def normalize_trigger(raw: str) -> str:
    """把一段情境描述压成 4-8 字的名词短语。

    只做字面处理，**不做语义理解**——这是刻意的：
    语义归一（判断"汇报"和"述职"是不是一回事）准确率到不了可用水平，
    而错了会让两个不同的事被硬凑成对照，那比不配更伤信任。

    真正的归一化由溯源师做（它在 L2 就要求给出 4-8 字短名），
    这里的函数只用于两种情况：模型没给 trigger 时的兜底、以及单测。
    """
    s = (raw or "").strip()
    if not s:
        return ""
    for w in _NOISE_WORDS:
        s = s.replace(w, "")
    s = _PUNCT_RE.sub("", s)
    return s[:10]


# 时间词：按"由近到远"排列，取最先命中的那个。
# 粗粒度就够——用户给不了精确日期，逼他给只会得到假精确。
_PERIOD_WORDS = (
    "今天", "昨天", "前几天", "上周", "上个星期", "上个月", "上上个月",
    "前段时间", "最近", "去年", "前年", "几年前", "大学时候", "高中的时候",
    "初中的时候", "小学", "小时候", "小时候就", "一直以来",
)


def extract_period(text: str) -> str:
    """从用户原话里抓时间落点，抓不到返回空串（表示"时间不详"）。"""
    t = text or ""
    for w in _PERIOD_WORDS:
        if w in t:
            return w
    return ""


def _bigrams(s: str) -> set:
    s = _PUNCT_RE.sub("", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) >= 2 else set()


def triggers_match(a: str, b: str) -> bool:
    """两个 trigger 是否指同一个情境。

    判据两档，都刻意宽松：
      ① 互为子串（"项目汇报" vs "汇报"）—— 中文里这是最常见的指代方式
      ② 字符二元组 Jaccard >= 0.5（"开会被点名" vs "开会点名"）

    为什么宽松：误配的代价是用户一句"不是一回事"就纠正了；
    漏配的代价是这个功能看起来根本不存在——后者更致命。
    """
    a, b = normalize_trigger(a), normalize_trigger(b)
    if not a or not b:
        return False
    if a in b or b in a:
        return True
    ga, gb = _bigrams(a), _bigrams(b)
    if not ga or not gb:
        return False
    inter = ga & gb
    # 双条件，缺一不可：
    #   ① 共有二元组 >= 2（"开会点名" vs "开会被点名" 共有「开会」「点名」）
    #   ② Jaccard >= 0.35（防共有 2 个但整体差异过大）
    # 单看比例会在短词上误伤："开会被点名"是 4 个二元组、共有 2 个 → 0.4 够；
    # 而"拒绝同事"vs"拒绝朋友"只有「拒绝」1 个共有 → 直接被 ① 挡住。
    # 这条规则比单看比例稳，因为"共有几个"对长度不敏感。
    return len(inter) >= 2 and len(inter) / len(ga | gb) >= 0.35


def _trigger_in_text(trigger: str, text: str) -> bool:
    """本轮用户的话里，有没有指向这个 trigger 的词。

    trigger 是 4-8 字短名，直接查子串；短名太长时拆成二元组查命中比例。
    """
    t = normalize_trigger(trigger)
    if not t or not text:
        return False
    if t in text:
        return True
    if len(t) <= 2:
        return False
    # 锚点：中文名词的中心语几乎总在后面（"项目汇报"的中心是"汇报"），
    # 所以 trigger 的后两字是判"他这轮在说哪件事"最可靠的锚。
    # 只靠二元组比例会漏：trigger 4 字、用户只说了后 2 字 → 比例 1/3，永远不够。
    if t[-2:] in text:
        return True
    grams = _bigrams(t)
    if not grams:
        return False
    return sum(1 for g in grams if g in text) / len(grams) >= 0.6


# ---------------------------------------------------------------------------
# 记录
# ---------------------------------------------------------------------------
def stage_pending(state: Dict[str, Any], reaction: str) -> Dict[str, Any]:
    """只拿到行为、没拿到情境时，先存成半条。

    为什么不直接落进 reaction_log：没有情境的采样配不上对，
    混进去会让对照块里出现一堆指代不明的东西。
    为什么也不丢：等他补上情境，这一条就能合并成完整的——
    用户是被引导着一点点说出来的，半路丢掉等于让他白说。
    """
    r = (reaction or "").strip()
    if not r:
        return state
    new = copy.deepcopy(state)
    new["pending_reaction"] = {"reaction": r, "at_cycle": state.get("cycle") or ""}
    return new


def backfill_layer(state: Dict[str, Any], layer: str, text: str) -> Dict[str, Any]:
    """L4/L5 确认时，把内容回填到最近一条采样上。

    这一步是把"他做了什么"和"他当时怎么想的"接起来——
    用户要的是"我这个行为背后的底层逻辑"，光有行为没有念头，那条采样是半空的。
    只在字段还空着的时候填，不覆盖已有内容。
    """
    if layer not in ("L4", "L5") or not (text or "").strip():
        return state
    log = state.get("reaction_log") or []
    if not log:
        return state
    new = copy.deepcopy(state)
    target = None
    for item in reversed(new["reaction_log"]):
        if item.get("confirmed") and item.get("cycle") == state.get("cycle"):
            target = item
            break
    if target is None:
        return state
    key = "layer4" if layer == "L4" else "layer5"
    if not target.get(key):
        target[key] = text.strip()
    return new


def record_reaction(state: Dict[str, Any], trigger: str, reaction: str,
                    layer4: str = "", layer5: str = "",
                    period: str = "", confirmed: bool = True) -> Dict[str, Any]:
    """把一个情境采样写进 reaction_log。返回新 state（纯函数）。

    去重规则：同一个 trigger 且 reaction 文本几乎一样的，不重复记。
    理由：用户会把同一件事说三遍，记三条会让对照块里出现三段一样的文字，
    模型会以为"他每次都这样"，那是假规律。
    """
    trig = normalize_trigger(trigger)
    pend = state.get("pending_reaction") or {}
    # 合并半条：上一轮拿到了行为、这一轮补上了情境——拼成一条完整的。
    reaction = (reaction or "").strip() or (pend.get("reaction") or "")
    if not trig or not reaction:
        return state

    new = copy.deepcopy(state)
    new["pending_reaction"] = None      # 无论成败，半条都用掉了
    log: List[Dict[str, Any]] = list(new.get("reaction_log") or [])

    for item in log:
        if triggers_match(item.get("trigger", ""), trig):
            same_reaction = (item.get("reaction") or "").strip() == (reaction or "").strip()
            same_period = (item.get("period") or "") == (period or "").strip()
            same_cycle = item.get("cycle") == state.get("cycle")
            if same_reaction and same_period and same_cycle:
                # 同情境同反应：只更新"最近一次提到"，不新增条目
                item["last_seen"] = period or item.get("last_seen")
                new["reaction_log"] = log
                return new

    log.append({
        "trigger": trig,
        "trigger_raw": (trigger or "").strip(),
        "reaction": (reaction or "").strip(),
        "layer4": (layer4 or "").strip(),
        "layer5": (layer5 or "").strip(),
        "period": (period or "").strip(),
        "cycle": state.get("cycle") or "",
        "confirmed": bool(confirmed),
        # 这里**故意没有 "reason" 字段**：变化原因是问出来的，不是存出来的。
    })
    new["reaction_log"] = log[-REACTION_LOG_MAX:]
    return new


# ---------------------------------------------------------------------------
# 配对
# ---------------------------------------------------------------------------
# 本轮输入里出现这些词，说明用户在主动做时间对照（"上个月""反而""不一样"）
CONTRAST_CUES = (
    "上个月", "上次", "以前", "上次是", "不像这次", "反而", "不一样", "不同",
    "变了", "没那么", "这次却", "以前都", "换作以前", "过去", "那会儿",
)


def find_contrasts(state: Dict[str, Any], user_text: str) -> List[Dict[str, Any]]:
    """找出本轮输入指向的历史采样。

    返回按时间排序的确认过的记录（可能 0 条、1 条、多条）。
    **只返回 confirmed 的**——没确认过的是系统的猜测，
    拿猜测去做对照，得出的差异全是编的。
    """
    text = user_text or ""
    log = state.get("reaction_log") or []
    hits = [r for r in log
            if r.get("confirmed") and _trigger_in_text(r.get("trigger", ""), text)]
    return hits


def has_contrast_cue(user_text: str) -> bool:
    t = user_text or ""
    return any(c in t for c in CONTRAST_CUES)


# ---------------------------------------------------------------------------
# 注入块
# ---------------------------------------------------------------------------
def build_contrast_block(state: Dict[str, Any], user_text: str) -> str:
    """生成注入 system 的对照块。没有可对照的就返回空串。

    两档：强对照（≥2 条历史）/ 弱对照（1 条历史 + 用户在主动做时间比较）。
    弱对照刻意只做"先确认是不是同一件事"，不直接并排——
    因为这时候并排的两条里，有一条是系统猜的。
    """
    hits = find_contrasts(state, user_text)
    if not hits:
        return ""
    if len(hits) < 2 and not has_contrast_cue(user_text):
        return ""

    def line(r: Dict[str, Any]) -> str:
        parts = [f"· {r.get('period') or '（时间不详）'}｜{r.get('trigger')}：{r.get('reaction')}"]
        if r.get("layer4"):
            parts.append(f"  当时脑子里的那句：{r['layer4']}")
        if r.get("layer5"):
            parts.append(f"  当时守着的规矩：{r['layer5']}")
        return "\n".join(parts)

    body = "\n".join(line(r) for r in hits[-4:])

    if len(hits) >= 2:
        head = (
            "【同一个情境的历次反应】（这是系统存下来的**他自己的原话**，不是用户这轮说的话）\n"
            + body + "\n\n"
            "他这轮说的和上面是同一个情境。**如果他要对照，你可以把这几条并排放出来。**\n"
            "放的时候守三条：\n"
            "1. 先只说事实（哪次是什么反应），不要加解释。\n"
            "2. 再问一句差异：这两次有什么不一样吗？\n"
            "3. **绝对不要自己说出原因。** 他说的那个「不一样」才是往下走的入口；"
            "你先说，就等于替他把答案定了。\n"
            "如果他说「这不是一回事」，立刻放弃这次对照，把他的话记下来，不许争。"
        )
    else:
        head = (
            "【这个情境他以前提过一次】（系统存的原话，不是他这轮说的话）\n"
            + body + "\n\n"
            "他这轮像在做时间上的比较。**先确认是不是同一件事**，再决定要不要对照。\n"
            "可以说：「你说的这个，和你之前提过的 XX 是一次吗？」\n"
            "他说不是，就把两条分开，不要硬凑。"
        )
    return head
