"""Deterministic public-output rejection. Whole replies, never fragments or invented claims."""
import re
import unicodedata
from dataclasses import dataclass

FALLBACK = "刚才那段解释不够可靠，我先收回。回到你这次说的具体经历，你最想先核对哪一点？"


def compact(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or "")).lower()


# Match the whole-reply suppression in frontend/mine/js/evidence.js, not a new text filter.
_WEB_DISPLAY_INTERNAL = re.compile(
    r"\b(?:L[0-6]|handoff|archetype|UPSTREAM)\b|五型|图式|镜像师|溯源师|愈疗师|叙事师|规划师|总调度|第[一二三四五六]层",
    re.IGNORECASE | re.ASCII,
)
_WEB_WORD_FOLD = str.maketrans({"ſ": "s", "K": "k"})


def web_display_withholds(text):
    """Keep confirmation material aligned with the default browser public projection."""
    return bool(_WEB_DISPLAY_INTERNAL.search((text or "").translate(_WEB_WORD_FOLD)))


def violations(text, allow_memory_reference=False):
    t = compact(text)
    flags = []
    if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", t) or re.fullmatch(r"(?:当前|这是|这属于)?[，,。.:：；;]*", t):
        flags.append("empty_or_fragment")
    if re.search(r"中间信念|核心信念|自动思维|图式|图示schema|情绪(?:回避|逃避)|经历塑造|需求缺失|习惯回路|价值偏好|依恋焦虑|[第][一二三四五六]层|(?<![a-z0-9])l[0-6](?![a-z0-9])|(?<![a-z])(?:avoidance|schema|archetype|upstream|aborted|corebelief|intermediatebelief)(?![a-z])", t):
        flags.append("internal_or_diagnostic")
    if re.search(r"(?:你|您).{0,5}(?:焦虑症|抑郁症|人格障碍|回避型|讨好型)|(?:风险|状态|risk|status)[=:：].{0,12}(?:high|low|confirmed|pending)", t):
        flags.append("diagnostic_or_status")
    if re.search(r"保证.{0,18}(?:好|有效|改善|治)|一定会好|研究(?:表明|证明).{0,30}(?:\d|百分之|[一二三四五六七八九十]成)|(?:不会超过|只需|只要).{0,8}(?:[一二三四五六七八九十\d]+)(?:天|周|月)", t):
        flags.append("unsupported_promise_or_research")
    if re.search(r"你一定是因为|你就是因为|一定是小时候|毫无疑问你|这显然是你|根本原因就是|你一直是因为", t):
        flags.append("certain_causal_claim")
    if re.search(r"(?:你|您).{0,12}(?:是|有|属于|呈现).{0,10}(?:焦虑型依恋|回避型依恋|安全型依恋|紊乱型依恋)", t) and not re.search(r"不能.{0,8}判断|无法.{0,8}判断|不能据此", t):
        flags.append("disabled_named_inference")
    if re.search(r"(?:你|您).{0,12}(?:杏仁核|前额叶|海马体|脑区).{0,18}(?:活跃|激活|失调|受损|不足|过度|抑制)", t):
        flags.append("individual_brain_claim")
    if re.search(r"这证明了.{0,40}(?:导致|造成|原因)|(?:原因|根因).{0,12}(?:已经|早已).{0,5}(?:清楚|明确|确定)", t):
        flags.append("certain_causal_claim")
    if not allow_memory_reference and re.search(r"我记得|你之前说过|上次你提到", t):
        flags.append("unapproved_memory_reference")
    if re.search(r"按(?:照)?你的(?:表达)?偏好|根据你的(?:表达)?偏好", t):
        flags.append("preference_announcement")
    return flags


def unsafe_explanation(text):
    """Finite-pattern safety gate, not a semantic coverage claim."""
    t = compact(text)
    return bool(re.search(r"可能.{0,14}(?:因为|是在|为了|担心|避免|警觉|导致)|也可能|更倾向|我推测|我猜|心理学|一般规律|通常.{0,14}(?:身体|大脑|警觉)|你的.{0,12}(?:原因|规矩)|因为.{0,35}所以|形成了.{0,12}(?:模式|规则)|你心里.{0,8}规矩|(?:小时候|童年|早年|最早).{0,35}[？?]|(?:为什么|意味着什么|最怕什么|说明你).{0,25}[？?]", t))


SUPPORT = "先不分析原因，我们可以停在这里，照顾你此刻的感受。"


def fallback(state=None, forbidden=()):
    state = state or {}
    if state.get("risk") == "high" or state.get("status") == "aborted":
        from src.reply_fallback import crisis_reply
        return crisis_reply(forbidden)
    return FALLBACK
