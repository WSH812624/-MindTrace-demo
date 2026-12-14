# -*- coding: utf-8 -*-
"""output_rewrite.py —— 模型输出的安全改写（`spec/06-输出改写安全规格.md` 实现）。

总原则（spec/06 §0）
--------------------
改写范围必须是最小语义单元。任何会删除「求助渠道 / 身体动作 / 安全声明」三者之一的改写，
一律拒绝执行，改为放行原句并记 `rewrite_rejected`。
冲突取舍固定为：**让状态错，不要让渠道丢。**

结构（spec/06 §2.3 / §5.3）
--------------------------
    safe_rewrite(original, rewritten, reason)   # 唯一校验函数，**只允许 apply_step 内部调用**
    apply_step(step_fn, text, step)             # 所有改写步骤的唯一入口
    scrub(reply) = apply_step(step_hard) -> apply_step(step_soft_a) -> apply_step(step_soft_b) -> _fmt

三步各自独立回退：某一步被拒不等于后面不跑（**禁止 `if rejected: break`**）。
"""
from __future__ import annotations

import io
import logging
import os
import re
from typing import Callable, List, Sequence, Set, Tuple

log = logging.getLogger("mindtrace.output_rewrite")


# ---------------------------------------------------------------------------
# 禁用词分档（唯一事实源：04 v3 的 forbidden_terms 块；本模块只吃生成出来的常量）
# ---------------------------------------------------------------------------
def _load_forbidden() -> Tuple[List[str], List[str], List[str]]:
    lg = None
    try:
        # 包导入（orchestrator/experts 以 src.* 引用本工程时走这条路）
        from src import lexicon_generated as _lg_pkg  # type: ignore
        lg = _lg_pkg
    except Exception:
        pass
    if lg is None:
        try:
            import lexicon_generated as _lg_flat  # type: ignore  # 裸导入（tests 直接插 src/ 的旧方式）
            lg = _lg_flat
        except Exception:
            lg = None
    if lg is not None:
        try:
            hard = list(lg.FORBIDDEN_HARD)
            soft_a = list(getattr(lg, "FORBIDDEN_SOFT_A", []))
            soft_b = list(getattr(lg, "FORBIDDEN_SOFT_B", []))
            if soft_a or soft_b:
                return hard, soft_a, soft_b
            return hard, list(lg.FORBIDDEN_SOFT), []
        except Exception:
            pass
    try:
        import yaml  # type: ignore
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(os.path.dirname(here), "docs", "asset-risk-lexicon.yaml")
        with io.open(path, encoding="utf-8") as f:
            doc = yaml.safe_load(f)
        hard, soft_a, soft_b = [], [], []
        for t in doc.get("terms") or []:
            if t.get("level"):
                continue
            if t.get("tier") == "hard":
                hard.append(t["term"])
            elif t.get("tier") == "soft":
                (soft_b if t.get("soft_type") == "B" else soft_a).append(t["term"])
        return hard, soft_a, soft_b
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("无法加载禁用词分档（先跑 python scripts/gen_lexicon.py）: %s" % exc)


FORBIDDEN_HARD, FORBIDDEN_SOFT_A, FORBIDDEN_SOFT_B = _load_forbidden()
FORBIDDEN_TERMS = FORBIDDEN_HARD + FORBIDDEN_SOFT_A + FORBIDDEN_SOFT_B


# ---------------------------------------------------------------------------
# §2.1 三要素：锚点必须窄
# 为什么窄：lost 的两种误判不对称——误判"丢了"只是拒绝改写（代价：状态可能不一致）；
# 误判"没丢"是渠道真的消失（不可逆）。宽锚点（如 \d{3,5}）会把「2026 年」当成渠道，
# 而它在改写前后都命中 -> 判"没丢" -> 放过一次真丢失。**宽锚点在这里更危险。**
# ---------------------------------------------------------------------------
ELEM_PATTERNS = {
    "channel": [("num", r"(?<!\d)(?:12356|120|110|119|122|400[-\s]?\d{3}[-\s]?\d{4})(?!\d)"),
                ("word", r"热线|急救|拨打")],
    # 动作锚点：spec/06 §2.1 的清单 + Leader 2026-10-31 要求的补项（躺下/起来/闭上眼睛/站起）。
    # 这是锚点不是穷举，可扩；但不能少于这批，否则「深呼吸三次」被删也判不出来。
    "action": [("word", r"坐下|坐下来|站起来|站起|站起身|起来|躺下|躺一会|闭上眼睛|闭上眼|"
                        r"放下|走到|走开|深呼吸|呼吸|吐气|吸气|喝口水|喝水|倒杯水|握住|脚踩|手放|"
                        r"离开|出去走")],
    "decl": [("word", r"不会继续|先停在|先停在这里|停在这儿|先到这儿|中止|停下来")],
}
ELEM_CLASSES = ("channel", "action", "decl")


def invariants(text: str) -> Set[str]:
    """返回证据集合，形如 'channel:num' / 'action:word' / 'decl:word'。同类命中一处即可。"""
    out: Set[str] = set()
    if not text:
        return out
    for cls, pats in ELEM_PATTERNS.items():
        for name, pat in pats:
            if re.search(pat, text):
                out.add("%s:%s" % (cls, name))
    return out


def _lost_elements(original: str, rewritten: str) -> Set[str]:
    before, after = invariants(original), invariants(rewritten)
    return {c for c in ELEM_CLASSES
            if any(k.startswith(c + ":") for k in before)
            and not any(k.startswith(c + ":") for k in after)}


def safe_rewrite(original: str, rewritten: str, reason: str, inserted: str = "") -> str:
    """§2.2 不变量校验。丢了任一要素 -> 拒绝改写、放行原句、记 rewrite_rejected。

    **只允许 `apply_step` 内部调用**（§2.3 / 验收第 6 条）：直接调用时，调用方可能把
    改写前的文本当成改写后的传进来（safe_rewrite(t, t, r)），两边集合永远相等、永远"没丢"，
    校验形同虚设，而且"看起来做了校验"。
    """
    # 闸1 修订（2026-10-31）：算 after 前先剔掉"本次改写自己插入的模板文本"。
    # 否则模板自带 decl（"今天也先停在这儿"）会把"原本的声明被删"这一情况掩盖成"没丢"。
    # 注意：这只修模板污染，不放宽判定——不是"分句含 decl 就放行"。
    after_text = rewritten
    if inserted:
        after_text = rewritten.replace(inserted, "")
    lost = _lost_elements(original, after_text)
    if lost:
        # step 字段按 spec/06 §8.3 必填（按 step 分组统计）；reason 保留以兼容旧日志解析
        log.warning("rewrite_rejected step=%s reason=%s lost=%s", reason, reason, sorted(lost))
        return original   # 放行原句：宁可状态不一致，不可让渠道消失
    return rewritten      # 校验通过，采用改写结果


def apply_step(step_fn: Callable[[str], str], text: str, step: str,
               inserted: str = "") -> str:
    """§2.3 所有改写步骤的唯一入口。

    before 由入参确定、after 由 step_fn 的返回值确定——调用方没有机会把两者弄混。
    step 是步骤名（hard / soft_a / soft_b），进日志用于分步统计。
    """
    try:
        produced = step_fn(text)                      # 改写在中间
    except Exception:
        # 正则炸了 / 编码问题 / step 有 bug，都不能让用户这一轮收不到话。
        # 宁可状态不一致，不可让整轮回复失败。
        log.exception("rewrite_error step=%s", step)
        return text   # 异常不外抛：宁可这步不改，也别让用户这一轮收不到话
    if produced is text or produced == text:          # 这一步什么都没改
        return text                                   # 不进校验，避免把"没改"误判成"丢了"
    return safe_rewrite(text, produced, step, inserted)  # after 用的就是改写后的文本
    # inserted 非空时，safe_rewrite 会先把它从 after 里剔掉再比（闸1 修订）


# ---------------------------------------------------------------------------
# §3 分句边界：切分单位是分句，不是行
# ---------------------------------------------------------------------------
CLAUSE_SPLIT = re.compile(r"(?<=[。！？；!?;\n])")
_CLAUSE_ENDS = "。！？；!?;\n"


def clauses(text: str) -> List[str]:
    return [c for c in CLAUSE_SPLIT.split(text or "") if c]


def _clause_of(text: str, pos: int) -> Tuple[int, int]:
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in _CLAUSE_ENDS:
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if text[i] in _CLAUSE_ENDS:
            end = i + 1
            break
    return start, end


def _alternation(terms: Sequence[str]) -> re.Pattern:
    """长词先吃：同一位置多词命中取最长，避免「中间信念」被拆成「信念」。"""
    ordered = sorted(set(terms), key=len, reverse=True)
    return re.compile("|".join(re.escape(t) for t in ordered)) if ordered else re.compile(r"(?!)")


_HARD_RE = _alternation(FORBIDDEN_HARD)


# ---------------------------------------------------------------------------
# §5 软禁：A 型（字段结构，删片段）/ B 型（播报结构，删整句）
# 两型各自独立走一遍，绝不与硬禁合并进同一个 regex 交替（§5.2）。
# ---------------------------------------------------------------------------
ENUM_VALUES = (r"high|low|none|UPSTREAM|L[0-6]|c[1-9][0-9]*|aborted|continued|confirmed|"
               r"pending|exploring|overturned|undecided|experience|need|avoidance|habit|preference")


def soft_leak_pattern(term: str) -> re.Pattern:
    """A 型：① 字段名用法 ② 与枚举值同现 ③ 被引号/括号包住。"""
    t = re.escape(term)
    return re.compile(
        rf"{t}\s*[=:：]\s*(?:{ENUM_VALUES})?"                    # ① 风险=high（连带吃掉枚举值）
        rf"|{t}\s*(?:{ENUM_VALUES})(?![\w])"                    # ② 风险 high
        rf"|[「【\[]\s*{t}\s*[」】\]]"                             # ③ 「风险」
    )


def broadcast_leak_pattern(term: str) -> re.Pattern:
    """B 型：被括号包住，或独占一个分句。"""
    t = re.escape(term)
    return re.compile(
        rf"[「【\[]\s*{t}\s*[」】\]]"                               # 【已记录】
        rf"|(?:^|(?<=[。！？；\n]))\s*{t}\s*[。！？；\n]?"          # 整句只有「已记录」
    )


_SOFT_A = [(t, soft_leak_pattern(t)) for t in FORBIDDEN_SOFT_A]
_SOFT_B = [(t, broadcast_leak_pattern(t)) for t in FORBIDDEN_SOFT_B]


# ---------------------------------------------------------------------------
# 三个 step_fn
# ---------------------------------------------------------------------------
def step_hard(text: str) -> str:
    """硬禁：出现即删，按分句删（不按行，避免整行陪葬）。"""
    hit = False
    kept: List[str] = []
    for c in clauses(text):
        if _HARD_RE.search(c):
            if invariants(c):
                # §3.2：该分句自带渠道/动作/声明 -> 删它就会丢 -> 整条放行
                log.warning("rewrite_rejected reason=same_clause lost=%s",
                            sorted({k.split(':')[0] for k in invariants(c)}))
                return text   # 同分句无法分离：整条放行，不猜着改
            hit = True
            continue
        kept.append(c)
    if not hit:
        return text                                   # 没东西可改，返回同一对象
    return "".join(kept)


def step_soft_a(text: str) -> str:
    """软禁 A 型：只删命中片段（词＋符号＋紧邻枚举值），不删分句。"""
    spans: List[Tuple[int, int]] = []
    for _term, pat in _SOFT_A:
        for m in pat.finditer(text):
            c_start, c_end = _clause_of(text, m.start())
            elems = invariants(text[c_start:c_end])
            if elems:
                # §3.2：同一分句既有命中又有要素 -> 无法分离，整条放行
                log.warning("rewrite_rejected reason=same_clause lost=%s",
                            sorted({k.split(':')[0] for k in elems}))
                return text   # 同分句无法分离：整条放行，不猜着改
            spans.append((m.start(), m.end()))
    if not spans:
        return text                                   # 没有结构命中，原样返回
    spans.sort()
    buf, last = [], 0
    for s, e in spans:
        if s < last:                                  # 重叠命中去重
            continue
        buf.append(text[last:s])
        last = e
    buf.append(text[last:])
    return "".join(buf)


def step_soft_b(text: str) -> str:
    """软禁 B 型：删整句（播报结构），不是整词删除。"""
    hit = False
    kept: List[str] = []
    for c in clauses(text):
        matched = None
        for _term, pat in _SOFT_B:
            matched = pat.search(c)
            if matched:
                break
        if matched:
            if invariants(c):
                # §3.2：该句自带要素 -> 删它就会丢 -> 整条放行
                log.warning("rewrite_rejected reason=same_clause lost=%s",
                            sorted({k.split(':')[0] for k in invariants(c)}))
                return text   # 同分句无法分离：整条放行，不猜着改
            hit = True
            continue
        kept.append(c)
    if not hit:
        return text   # 没有播报结构命中，原样返回
    return "".join(kept)


def _fmt(text: str) -> str:
    """§5.3 第 3 步：只整理空白，不改语义。

    **这里不经 apply_step / safe_rewrite 是有原因的**：它只做空格折叠与行尾去空白，
    既不删字符也不删分句，三要素必然不变；§5.3 也把它列为"无需校验"的一步。
    """
    if not text:
        return text
    out = re.sub(r"[ \t]{2,}", " ", text)
    out = "\n".join(line.rstrip() for line in out.split("\n"))
    return out


# ---------------------------------------------------------------------------
# 对外：scrub
# ---------------------------------------------------------------------------
def scrub(reply: str) -> str:
    """清理用户可见文本里的禁用词。

    历史事故：行级删除把「如果觉得有风险，立刻拨 120」整行删掉 -> 渠道丢失。
    现在：分句级 + 三步各自校验，任何会丢要素的改写一律拒绝并放行原句。
    """
    text = reply or ""
    if not text:
        # 空输入没有可改写的内容，也没有可丢的要素——直接返回，无需校验。
        return text
    text = apply_step(step_hard, text, "hard")
    # 上一步即使被拒（返回原文）也照常往下跑：一次误判不代表后面的清洗都不该跑。
    text = apply_step(step_soft_a, text, "soft_a")
    text = apply_step(step_soft_b, text, "soft_b")
    return _fmt(text)


# ---------------------------------------------------------------------------
# §6 给 enforce_status_reply_consistency 用的共用原语
# 只替换命中的那个分句，其余分句（尤其渠道/动作/声明）原样保留；整体再过 apply_step。
# 替换文本由调用方提供（含 {user_quote} 之类），**本模块不提供任何常量兜底**。
# ---------------------------------------------------------------------------
def _clause_matches(clause: str, markers: Sequence) -> bool:
    """分句是否命中 markers。

    语义（向后兼容）：
      * 平铺的 str 项之间是 **或**：含任一即可；
      * 列表/元组项是 **或组**，与其他项之间是 **与**：这一组里至少含一个。
    例：["可以继续", ("层", "溯源", "刚才说到")]
        = 同时含「可以继续」 **且** 含锚点之一。

    为什么要支持"与"：中断维持轮里「你现在可以继续坐着」是安抚动作句，
    只命中「可以继续」就替换，会把正常安抚改成突兀的挡回句（渠道不丢，但体验受损）。
    锚点内容由调用方给（业务常量见 `src/business_rules.py`），本模块不内置任何业务词表。
    """
    flat = [m for m in markers if isinstance(m, str)]
    groups = [m for m in markers if not isinstance(m, str)]
    if not flat and not groups:
        return False
    if flat and not any(m in clause for m in flat):
        return False
    for g in groups:
        if not any(m in clause for m in g):
            return False
    return True


def replace_clause_hits(text: str, markers: Sequence, replacement: str,
                        step: str = "status_consistency") -> str:
    """把命中 markers 的分句替换成 replacement（其余分句保留），整体过 apply_step。

    markers 支持"同分句同时命中"，见 `_clause_matches`。
    """
    original = text or ""
    if not original or not markers:
        # 没有输入或没有触发词 -> 没有发生改写动作，自然不需要校验。
        return original

    def _step(src: str) -> str:
        out: List[str] = []
        changed = False
        for c in clauses(src):
            if _clause_matches(c, markers):
                if invariants(c):
                    # §3.2：命中分句自带要素 -> 替换它会丢 -> 整条放行（返回同一对象）
                    log.warning("rewrite_rejected reason=same_clause lost=%s",
                                sorted({k.split(':')[0] for k in invariants(c)}))
                    return src   # 同分句无法分离：整条放行（返回同一对象=这步没改）
                tail = c[-1] if c and c[-1] in _CLAUSE_ENDS else ""
                out.append(replacement + tail)
                changed = True
            else:
                out.append(c)
        if not changed:
            return src   # 没有命中分句，这步没改
        return "".join(out)   # 拼回全部分句（未命中的分句逐字保留）

    return apply_step(_step, original, step, inserted=replacement)   # 唯一出口，必过 apply_step


# ---------------------------------------------------------------------------
# §6 补充：{user_quote} 取不到时**不许整段降级掉**
# 铁律「第一句必须带用户用过的词」不允许因为取不到关键词就整句放弃。
# 降级链：关键词 -> 用户本轮原话的第一个含实词分句 -> 无引语版（并记 quote_fallback）。
# ---------------------------------------------------------------------------
QUOTE_KEYWORDS = ("继续", "接着聊", "接着谈", "往下说", "没事了")
_STOP_CHARS = set("的了是我你他她它们在有就都也还不没吗呢吧啊哦嗯个这那么什怎样")


_RISK_LEX = None


def _mask_level1(text: str):
    """把一级风险表述掩码成等长占位符（不删分句），返回 (masked, 是否发生过掩码)。

    匹配直接复用 risk_guard.classify —— 它内部已经做了 boundary_exclude / 最长匹配，
    这里**不写第二套匹配器**（否则「割」会掩掉「割舍」，分句取错）。
    掩码方向故意偏宽：掩多只是更容易降级到无引语版（安全侧）；
    掩不够就会把风险原话复述回去（危险侧）。
    """
    global _RISK_LEX
    try:
        import risk_guard
        if _RISK_LEX is None:
            _RISK_LEX = risk_guard.load_lexicon()
        res = risk_guard.classify(text, _RISK_LEX)
        spans = [(m["span"][0], m["span"][1]) for m in res.get("matched", [])
                 if m.get("level") == "level_1_crisis" and not m.get("suppressed_by")]
    except Exception:
        return text, False   # 分类器不可用：降级为不掩码（宁可少掩，也不让整轮抛错）
    if not spans:
        return text, False
    buf = list(text)
    for a, b in spans:
        for i in range(a, min(b, len(buf))):
            buf[i] = "\uff0a"                      # 全角＊：等长占位，保住分句结构
    return "".join(buf), True


def pick_user_quote(user_text: str, max_len: int = 12) -> str:
    """挑一小段可引用的用户原话；三级降级，取不到才返回空串。

    降级链：关键词 -> 掩码后第一个含实词的分句 -> 无引语版。
    **风险轮仍带词**：只把风险表述掩掉，情绪/情境词照样引；
    掩完真的没词可引，才走无引语版并记 `quote_fallback_risk`。
    绝不复述风险原话本身（把「我不想活了」嵌进挡回句 = 二次冲击）。
    """
    t = (user_text or "").strip()
    if not t:
        log.info("quote_fallback reason=empty_text")
        return ""
    masked, risky = _mask_level1(t)
    for w in QUOTE_KEYWORDS:
        if w in masked:
            return w
    for c in clauses(masked):
        core = re.sub(r"[^\u4e00-\u9fffA-Za-z0-9]", "", c)   # 占位符＊在这里被剔掉
        if not core or not any(ch not in _STOP_CHARS for ch in core):
            continue
        if risky:
            log.info("quote_fallback_risk src=%r", c[:20])
        else:
            log.info("quote_fallback reason=no_keyword src=%r", c[:20])
        return core[:max_len]
    if risky:
        log.info("quote_fallback_risk reason=no_content src=%r", t[:20])
    else:
        log.info("quote_fallback reason=no_content src=%r", t[:20])
    return ""   # 无可引用实词：调用方走无引语版（日志已记）
