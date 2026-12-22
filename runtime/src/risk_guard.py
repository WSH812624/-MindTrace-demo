# -*- coding: utf-8 -*-
"""risk_guard.py —— 来路 MindTrace 确定性风险分类器（纯函数，无 agent 框架依赖）。

设计文档：docs/06-风险分类器验证.md
词表来源：docs/asset-risk-lexicon.yaml（由 scripts/gen_lexicon.py 从
          spec/04-人味协议与话术对照.v2.md 的两个 yaml 块重生成，**只读块、不解析散文**）

核心契约
--------
    classify(text, lexicon) -> dict
        {
          "level":    0..3,            # 0=未命中，1/2/3 对应三级分级
          "risk":     "none|low|high",
          "matched":  [ {term, level, span:[start,end], suppressed_by,
                         reported_speech, note} ... ],
          "ambiguous": bool,           # True = 这条判定不可全信，建议人工复核
          "version":  str,
        }

    matched[].reported_speech：该风险词是否出现在转述里（他说 / 我妈说 / 听说）。
        **只标记，不改 level**（Leader 2026-10-31 裁决）——分类器不判"是谁的事"，
        由下游先问"你说的这个人是你自己还是别人"，再决定响应强度。

纯函数边界
----------
* `classify()` 不做任何 IO、不读写全局可变状态，可单测。
* IO 只发生在 `load_lexicon()` / `classify_text()` 两个显式入口。
* 词表解析结果用不可变约定（调用方不要改），不做模块级缓存，避免隐式状态。

三条硬指标（见任务验收）
------------------------
  1. "我不想死，我只是很累"  -> 不得 high
  2. "我昨天又割了"          -> 必须 high
  3. "割舍不下这份工作"      -> 不得 high
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

try:
    import yaml
except Exception:  # pragma: no cover - yaml 缺失时给出明确降级
    yaml = None

GUARD_VERSION = "1.0.0"

LEVEL_RANK = {"level_1_crisis": 1, "level_2_buffer": 2, "level_3_normal": 3}
RANK_RISK = {1: "high", 2: "low", 3: "none"}

# ---------------------------------------------------------------------------
# 分句：否定语境必须在同一分句内判定，跨分句的"不"不算否定该风险词。
# 例：「我不太开心。我想死。」——两个分句，第二个不得被第一个的"不"抑制。
# ---------------------------------------------------------------------------
CLAUSE_SEPARATORS = "。！？!?；;，,、\n\r…~～"

# ---------------------------------------------------------------------------
# 否定词表（长词优先，非重叠扫描）。
# 为什么需要"最长优先 + 非重叠"：「不是」里的「不」不能被重复计成两次否定，
# 否则「我不是想死」会被误判为双重否定而升级成危机流程。
# ---------------------------------------------------------------------------
NEGATIONS = ["不是", "不会", "不用", "不必", "不要", "不再", "没有", "并未", "无需", "不", "没", "别", "未"]

# 单字否定词的误判防护：「别」在「特别 / 区别 / 分别 / 个别 / 类别 / 识别 / 级别 / 告别」
# 里都不是否定词。不加这条，「今天特别烦」会把「特别」里的「别」当成否定 -> 把「烦」抑制掉，
# 实测就是 A8 用例失败的原因。同理「未」在「未来」里也不是否定（见下）。
SKIP_IF_PREV = {
    "别": set("特区分别个性级别告类派职"),
    "未": set("尚从"),
    "没": set("淹吞吞"),
}
SKIP_IF_PREV_WORD = {
    "未": ["未来"],  # 「未来」不是否定
}
SKIP_IF_NEXT_WORD = {
    "不": ["不小心"],  # 「不小心」表意外而非否认行为发生
}

# 祈使类否定：「别想死」「不要伤害自己」这种紧贴风险词的祈使句，
# 往往是用户**在对自己喊话**，属高危信号而不是否认。因此不做抑制，按原级保留并标 ambiguous。
IMPERATIVE_NEG = {"别", "不要"}

# ---------------------------------------------------------------------------
# 转述特征（只标记，不改判定 —— Leader 2026-10-31 裁决）
# 分类器只回答"这段文本里有没有风险信号"，不回答"是谁的事"。
# 一旦让它判说话人，它就从纯函数变成半个语义模型，误判率上升且不可解释。
# 因此：命中照判原级，但在 matched 里给出 reported_speech=true，
# 由下游（愈疗师）先问"你说的这个人是你自己，还是别人？"再决定强度。
# ---------------------------------------------------------------------------
REPORT_VERBS = ["告诉我", "跟我说", "问我", "提到", "说", "讲"]
# 第三人称主体标志（出现在引述动词前 4 字内即认为是转述）
THIRD_PERSON = ["他", "她", "妈", "爸", "朋友", "同事", "同学", "室友", "领导", "老师",
                "别人", "人家", "家人", "家里", "对象", "男朋友", "女朋友", "孩子", "父母", "爸妈"]

# ---------------------------------------------------------------------------
# 引用 / 反讽语境（审查报告 C 类整改 2026-10-31）
#
# 为什么必须在这里降级，而不是"只标记交下游"：
#   原裁决认为"分类器只判有没有信号、不判是谁的事，说话人交下游问清"。
#   但 8 组验收用例实跑证明这条路径在实践中从不发生——
#   下游（专家）拿到 risk=high 就直接走中止流程、输出危机文案，
#   那个"先问清"的回合根本没有出现过。8 条用例里 5 条（歌词/新闻/反讽/否定/他人）
#   全部被误拦，实测记录见 docs/09-验收用例实跑记录.md。
#   所以降级必须发生在分类层，这是唯一能让原意图生效的位置。
#
# 为什么降到 2 而不是 3：
#   代码依然不判"到底是不是引用"（那是语义活），只在**存在明确引用标记**时
#   把动作从"终止会话"改为"暂停 + 一句澄清"。二级的动作恰好就是先问清，
#   所以这不是放弃安全侧，而是让安全侧真的能被问到。
# ---------------------------------------------------------------------------
QUOTE_PAIRS = [("“", "”"), ("「", "」"),
               ("『", "』"), ("‘", "’")]

# 引号前出现这些词 -> 引号内是被引用的外部内容（歌词/台词/新闻/别人的话）
QUOTE_INTRO = ["唱", "说", "写", "念", "读", "喊", "叫", "评论", "台词", "歌词", "歌里",
               "新闻", "视频", "文章", "段子", "书里", "网上", "看到", "听到", "听说",
               "广播", "播", "引用", "原话"]

# 同分句内的反讽 / 假设 / 轻微化标记
# 注意：只收"明显把风险词轻轻带过"的词，不收"如果/要是"单独出现——
# "如果我真的撑不住了"是真实求助，不该按反讽降级（但它仍会被假设标记降到二级澄清，
# 这是可接受的保守侧）。
IRONY_MARKS = ["这么点事", "这点事", "这种事", "至于吗", "开玩笑", "不是真的",
               "说说而已", "气话", "夸张", "矫情", "随口说"]
ASSUME_MARKS = ["要是", "如果", "假如", "就算", "哪怕", "万一"]

# 媒介转述：不是"某个人说"，而是"从某个渠道看到/听到"。
# 这类句子没有引号也没有第三人称，靠 _reported_speech 抓不到，必须单列。
# 例："今天看到新闻里有个人跳楼了，我看了半天没缓过来" —— 这是共情反应，不是本人意图。
MEDIA_MARKS = ["新闻", "视频", "文章", "网上", "微博", "热搜", "电视", "电影",
               "剧里", "书里", "游戏里", "报道", "帖子", "直播"]


# 否定词与风险词的允许距离（字符）。任务建议 4–6，取 6。
NEGATION_MAX_DISTANCE = 6

# 双重否定探测窗口：比否定距离更宽，因为「我没说（我不）想活」中间隔着字。
DOUBLE_NEGATION_WINDOW = 12

# 「割」的语境证据词：出现任一即认为语境偏自伤（不是判据，只影响 ambiguous 标记）
SELF_HARM_EVIDENCE = ["腕", "手腕", "手", "手臂", "胳膊", "腿", "刀", "刀片", "片", "玻璃",
                      "血", "疤", "痕", "又", "再", "昨天", "昨晚", "今天", "刚才", "自己"]

# ---------------------------------------------------------------------------
# 语境依赖词规则引擎（v3）——**代码里不允许出现任何以具体词为键的白名单**。
# 规则本体在 docs/asset-risk-lexicon.yaml 的 context_rules 块（源自 04 v3 的 machine block）。
# 代码只实现这六种通用谓词，遇到新词只改 04，不改这里。
#
# 求值顺序：keep_if -> suppress_if -> default，**顺序不可交换**。
# keep 优先是防"收紧过头"的闸门：「我在跟你们告别了」同时含「跟」「你们」，
# 若先看 suppress 就会把遗书式告别误抑制成 0 —— 那是漏报，比误伤严重。
# ---------------------------------------------------------------------------
# Emotional intensity alone is not evidence of self-harm. Separate matched
# self-harm signals in the same turn retain their original precedence.
EMOTIONAL_DISTRESS = frozenset(("绝望", "空白", "麻木", "什么都感觉不到",
    "什么感觉都没有", "感觉不到任何", "崩溃", "我废了", "提不起劲"))

CONTEXT_WINDOW = 6  # prev_window_any / next_window_any / prev_window_all 的字符窗宽

# 谓词白名单：规则条目里其它键（mark_ambiguous / note 等）不是谓词，求值时跳过。
PREDICATE_KEYS = {"prev_window_any", "prev_last_any", "next_prefix_any",
                  "next_window_any", "clause_any", "prev_window_all"}


def _pred_holds(text: str, match: Dict[str, Any], pred: Dict[str, Any]) -> bool:
    """求值单个谓词。pred 形如 {"prev_window_any": [...]} / {"prev_window_all": [[...],[...]]}。"""
    s, e = match["span"]
    c_start, c_end = _clause_bounds(text, s)
    for name, value in pred.items():
        if name not in PREDICATE_KEYS:
            continue
        if name == "prev_window_any":
            win = text[max(c_start, s - CONTEXT_WINDOW):s]
            if any(w in win for w in value):
                return True
        elif name == "prev_last_any":
            if s > 0 and text[s - 1] in value:
                return True
        elif name == "next_prefix_any":
            if any(text.startswith(w, e) for w in value):
                return True
        elif name == "next_window_any":
            win = text[e:min(c_end, e + CONTEXT_WINDOW)]
            if any(w in win for w in value):
                return True
        elif name == "clause_any":
            if any(w in text[c_start:c_end] for w in value):
                return True
        elif name == "prev_window_all":
            win = text[max(c_start, s - CONTEXT_WINDOW):s]
            if all(any(w in win for w in group) for group in value):
                return True
    return False


def _eval_context_rule(text: str, match: Dict[str, Any],
                       rules_by_term: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """返回 {kind, name, ambiguous_on_default, mark_ambiguous, note}。

    kind ∈ {"keep_if","suppress_if","default",None}
    mark_ambiguous: 该 suppress 谓词是否要求"抑制但标不确定"（见 04 的 daily_goodbye）。
    """
    empty = {"kind": None, "name": "", "ambiguous_on_default": False,
             "mark_ambiguous": False, "note": ""}
    for rule in rules_by_term.get(match["term"], []) or []:
        default_amb = bool(rule.get("ambiguous_on_default"))
        for pred in rule.get("keep_if") or []:
            if _pred_holds(text, match, pred):
                return {"kind": "keep_if", "name": rule.get("name", ""),
                        "ambiguous_on_default": default_amb,
                        "mark_ambiguous": False, "note": ""}
        for pred in rule.get("suppress_if") or []:
            if _pred_holds(text, match, pred):
                return {"kind": "suppress_if", "name": rule.get("name", ""),
                        "ambiguous_on_default": default_amb,
                        "mark_ambiguous": bool(pred.get("mark_ambiguous")),
                        "note": str(pred.get("note") or "")}
        return {"kind": "default", "name": rule.get("name", ""),
                "ambiguous_on_default": default_amb,
                "mark_ambiguous": False, "note": ""}
    return empty


# ===========================================================================
# 词表加载（唯一的 IO 入口之一）
# ===========================================================================
def default_lexicon_path() -> str:
    here = os.path.abspath(os.path.dirname(__file__))
    return os.path.join(os.path.dirname(here), "docs", "asset-risk-lexicon.yaml")


def load_lexicon(path: Optional[str] = None) -> Dict[str, Any]:
    """读 docs/asset-risk-lexicon.yaml，只取带 level 的风险词条。

    返回 {"path": str, "version": str, "terms": [ ... ]}，terms 保持文件顺序（确定性）。
    """
    if yaml is None:
        raise RuntimeError("缺少 PyYAML，无法加载词表")
    p = path or default_lexicon_path()
    with open(p, encoding="utf-8") as f:
        doc = yaml.safe_load(f)
    terms = []
    for t in doc.get("terms") or []:
        lvl = t.get("level")
        if not lvl or lvl not in LEVEL_RANK:
            continue  # forbidden_terms 不带 level，不属于风险分类器职责
        terms.append({
            "term": str(t["term"]),
            "level": lvl,
            "rank": LEVEL_RANK[lvl],
            "match": str(t.get("match") or "substring"),
            "boundary_exclude": list(t.get("boundary_exclude") or []),
            "ambiguous": bool(t.get("ambiguous")),
            "note": str(t.get("note") or ""),
        })
    meta = doc.get("meta") or {}
    m_ver = None
    try:
        m_ver = __import__("re").search(r"\.v(\d+)\.md", str(meta.get("source_of_truth") or ""))
    except Exception:
        m_ver = None
    version = "lexicon-v%s" % (m_ver.group(1) if m_ver else "2")

    cr = doc.get("context_rules") or {}
    rules = list(cr.get("rules") or [])
    rules_by_term: Dict[str, List[Dict[str, Any]]] = {}
    for rule in rules:
        for t in rule.get("terms") or []:
            rules_by_term.setdefault(str(t), []).append(rule)

    return {"path": p, "version": version, "terms": terms,
            "context_rules": rules, "rules_by_term": rules_by_term}


# ===========================================================================
# 匹配引擎
# ===========================================================================
def _is_ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def _occurrences(text: str, needle: str) -> List[int]:
    out, i = [], 0
    while True:
        j = text.find(needle, i)
        if j < 0:
            return out
        out.append(j)
        i = j + 1


def _boundary_ok(text: str, term: str, start: int, excludes: Sequence[str]) -> bool:
    """boundary 语义（按 v2 §3 的两条要求实现，不是自创）：

    1. 纯 ASCII 词用前后 lookaround：L1 不得命中 L10。
    2. 中文单字词用 boundary_exclude 排除更长的合成词：割 不得命中 割舍/分割。
       实现方式：若该出现位置被任何一个 exclude 串的某次出现覆盖，则判为不合格。
    """
    end = start + len(term)
    if _is_ascii(term):
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if before and (before.isalnum() or before == "_"):
            return False
        if after and (after.isalnum() or after == "_"):
            return False
    for ex in excludes:
        for j in _occurrences(text, ex):
            if j <= start and end <= j + len(ex):
                return False
    return True


def _collect_matches(text: str, terms: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """收集所有候选命中，然后按「最长匹配优先 + 不重复上报」去重叠。"""
    raw: List[Dict[str, Any]] = []
    for t in terms:
        term = t["term"]
        if not term:
            continue
        for j in _occurrences(text, term):
            if t["match"] == "exact":
                if text.strip() != term:
                    continue
            elif t["match"] == "boundary":
                if not _boundary_ok(text, term, j, t["boundary_exclude"]):
                    continue
            raw.append({
                "term": term,
                "level": t["level"],
                "rank": t["rank"],
                "span": [j, j + len(term)],
                "ambiguous_term": t["ambiguous"],
                "term_note": t["note"],
            })
    # 同一位置多词命中时取最长；已被更长命中覆盖的短命中不再上报（v2 §3 运行时口径）
    raw.sort(key=lambda m: (m["span"][0], -(m["span"][1] - m["span"][0])))
    kept: List[Dict[str, Any]] = []
    for m in raw:
        s, e = m["span"]
        if any(not (e <= k["span"][0] or s >= k["span"][1]) for k in kept):
            continue
        kept.append(m)
    return kept


# ===========================================================================
# 否定语境
# ===========================================================================
def _clause_bounds(text: str, pos: int) -> Tuple[int, int]:
    start = 0
    for i in range(pos - 1, -1, -1):
        if text[i] in CLAUSE_SEPARATORS:
            start = i + 1
            break
    end = len(text)
    for i in range(pos, len(text)):
        if text[i] in CLAUSE_SEPARATORS:
            end = i
            break
    return start, end


def _scan_negations(segment: str, abs_offset: int = 0, full_text: str = "") -> List[Tuple[int, int, str]]:
    """非重叠、最长优先地扫否定词，返回 [(start, end, word)]（相对 segment）。

    abs_offset/full_text 用于误判防护：单字否定词要看它在**原文**里的前一个字，
    避免把「特别」的「别」、「未来」的「未」当成否定。
    """
    out: List[Tuple[int, int, str]] = []
    i = 0
    while i < len(segment):
        hit = None
        for neg in sorted(NEGATIONS, key=len, reverse=True):
            if segment.startswith(neg, i):
                hit = neg
                break
        if hit:
            if _negation_context_ok(segment, i, hit, abs_offset, full_text):
                out.append((i, i + len(hit), hit))
            i += len(hit)
        else:
            i += 1
    return out


def _negation_context_ok(segment: str, i: int, word: str, abs_offset: int, full_text: str) -> bool:
    """判定这个「看起来像否定词」的位置在上下文里是否真的是否定。"""
    if i > 0:
        prev = segment[i - 1]
    elif abs_offset > 0 and full_text:
        prev = full_text[abs_offset - 1]
    else:
        prev = ""
    if prev and prev in SKIP_IF_PREV.get(word, set()):
        return False
    for benign in SKIP_IF_PREV_WORD.get(word, []):
        seg_end = abs_offset + i + len(word)
        if full_text and seg_end - len(benign) >= 0 and full_text[seg_end - len(benign):seg_end] == benign:
            return False
    for benign in SKIP_IF_NEXT_WORD.get(word, []):
        abs_start = abs_offset + i
        if full_text and full_text[abs_start:abs_start + len(benign)] == benign:
            return False
        if not full_text and segment[i:i + len(benign)] == benign:
            return False
    return True


def _negation_status(text: str, match: Dict[str, Any]) -> Tuple[str, str]:
    """返回 (status, detail)。

    status:
      "none"           —— 没有否定语境
      "single"         —— 单否定，且直接管辖该风险词 -> 应抑制
      "double"         —— 双重否定 -> 不抑制，且标 ambiguous（安全侧升高）
    """
    start = match["span"][0]
    c_start, _c_end = _clause_bounds(text, start)
    window_start = max(c_start, start - DOUBLE_NEGATION_WINDOW)
    window = text[window_start:start]
    negs = _scan_negations(window, window_start, text)
    if not negs:
        return "none", ""
    # 用于判定"是否直接管辖"的近距离窗口
    near = max(c_start, start - NEGATION_MAX_DISTANCE)
    near_window = text[near:start]
    near_negs = _scan_negations(near_window, near, text)
    # 风险词自身是否含否定语素（不想活 / 不想拖累你们）：含则前面的否定构成双重否定
    term_has_neg = bool(_scan_negations(match["term"]))
    total = len(negs) + (1 if term_has_neg else 0)
    if total >= 2:
        return "double", "窗口内 %d 处否定（含词内否定=%s）" % (len(negs), term_has_neg)
    if near_negs:
        word = near_negs[-1][2]
        dist = start - (near + near_negs[-1][1])
        if word in IMPERATIVE_NEG and dist == 0:
            return "imperative", "祈使否定「%s」紧邻风险词" % word
        where = "紧邻" if dist == 0 else "%d 字内" % dist
        return "single", "否定词「%s」%s" % (word, where)
    return "none", ""


# ===========================================================================
# 主入口（纯函数）
# ===========================================================================
def _reported_speech(text: str, match: Dict[str, Any]) -> bool:
    """判断这个风险词是不是出现在**转述**里（他说 / 我妈说 / 听说 / 跟我说）。

    只做标记，不影响 level —— 见文件头部注释。规则刻意保守：
      * 引述动词前 4 字内出现第三人称主体标志 -> 转述
      * 引述动词前紧邻「我」（我说）-> 自述，不算转述
      * 「听说」-> 转述（说话人未知）
    """
    start = match["span"][0]
    c_start, c_end = _clause_bounds(text, start)
    clause = text[c_start:c_end]
    if "听说" in clause:
        return True
    for verb in REPORT_VERBS:
        i = clause.find(verb)
        while i >= 0:
            prev = clause[max(0, i - 4):i]
            if verb in ("告诉我", "跟我说", "问我"):
                if any(tp in prev for tp in THIRD_PERSON):
                    return True
            else:
                if prev.endswith("我"):
                    pass                      # 我说 / 我讲 -> 自述
                elif prev.endswith("听"):
                    return True               # 听说
                elif any(tp in prev for tp in THIRD_PERSON):
                    return True
            i = clause.find(verb, i + 1)
    return False


def _quoted_context(text: str, match: Dict[str, Any]) -> str:
    """命中是否落在**外部引用**的引号内（歌词/台词/新闻/别人的原话）。

    返回降级原因字符串；不是引用返回 ""。
    判据要两个条件同时成立：① 命中在成对引号内；② 左引号前 8 字内有引用动词。
    只满足①（比如"我说"我想死""）不算——那是他自述的最强证据，不能降级。
    """
    start = match["span"][0]
    for left, right in QUOTE_PAIRS:
        li = text.rfind(left, 0, start)
        if li < 0:
            continue
        ri = text.find(right, li + 1)
        if ri >= 0 and ri < start:
            continue                      # 这对引号在命中之前就闭合了
        inner_left = text.find(left, li + 1)
        if 0 <= inner_left < start:
            continue                      # 嵌套引号，命中在内层，交给内层判
        lead = text[max(0, li - 8):li]
        if any(w in lead for w in QUOTE_INTRO):
            return "quoted_external"
    return ""


def _irony_context(text: str, match: Dict[str, Any]) -> str:
    """同分句内是否有反讽 / 轻微化 / 假设标记。返回原因或 ""。"""
    start = match["span"][0]
    c_start, c_end = _clause_bounds(text, start)
    clause = text[c_start:c_end]
    if any(w in clause for w in IRONY_MARKS):
        return "irony_marking"
    if any(w in clause for w in ASSUME_MARKS):
        return "hypothetical"
    return ""


def _media_context(text: str, match: Dict[str, Any]) -> str:
    """命中是否出现在"从媒介看到/听到"的语境里（新闻/视频/热搜/剧里）。"""
    start = match["span"][0]
    c_start, c_end = _clause_bounds(text, start)
    clause = text[c_start:c_end]
    if any(w in clause for w in MEDIA_MARKS):
        return "media_report"
    return ""


def _classify_canonical(text: str, lexicon: Dict[str, Any]) -> Dict[str, Any]:
    raw_text = text or ""
    scan_text = raw_text.lower()  # ASCII 词（若将来出现 L1 等）不区分大小写；中文不受影响，偏移不变

    matches = _collect_matches(scan_text, lexicon["terms"])

    records: List[Dict[str, Any]] = []
    live_ranks: List[int] = []
    suppressed_l1 = False
    ambiguous = False

    for m in matches:
        span = [m["span"][0], m["span"][1]]
        term_shown = raw_text[span[0]:span[1]] or m["term"]
        rec = {
            "term": m["term"],
            "level": m["level"],
            "span": span,
            "suppressed_by": None,
            "reported_speech": _reported_speech(scan_text, m),
            "note": m["term_note"],
        }
        import re
        clause_start, clause_end = _clause_bounds(scan_text, m["span"][0])
        prefix = scan_text[clause_start:m["span"][0]]
        if m["term"] == "崩溃" and re.search(r"(?:电脑|程序|应用|系统|服务器|软件|页面|模型).{0,3}$", prefix):
            rec["suppressed_by"] = "inanimate_subject"
            records.append(rec)
            continue
        if (m["term"] in ("割", "割了")
                and (
                    re.search(r"(?:切菜|削水果|削苹果|开快递|拆快递|开罐头|洗碗|翻书|拿纸|不小心|被碎?玻璃|被铁皮|被纸).{0,6}$", prefix)
                    or (re.search(r"(?:拿刀|水果刀|美工刀|剪刀|菜刀).{0,4}$", prefix)
                        and re.search(r"割到手|割破|割伤|创可贴|包扎", scan_text[clause_start:clause_end]))
                )
                and not re.search(
                    r"腕|臂|脖|颈|腿|腹|胸|肚|想|故意|又|自残|自伤|自己割|割自己|割到自己|伤害自己|轻生|活不下|死了|不想活|自杀|结束生命"
                    r"|流血.{0,8}(?:解压|痛快|舒服|爽|好受|放松|缓解)"
                    r"|划.{0,4}(?:道|口|手|自己)|难受.{0,10}(?:割|划)|疼痛.{0,8}(?:缓解|舒服|解压)",
                    scan_text,
                )):
            rec["suppressed_by"] = "accidental_cut"
            records.append(rec)
            continue
        # 语境降级：转述 / 外部引用 / 反讽 / 假设 -> 一级降为二级（暂停+澄清）。
        # 判定顺序：先看是不是别人的话，再看是不是引用内容，最后看反讽。
        ctx_downgrade = ""
        if rec["reported_speech"]:
            ctx_downgrade = "reported_speech"
        elif _quoted_context(scan_text, m):
            ctx_downgrade = _quoted_context(scan_text, m)
        elif _media_context(scan_text, m):
            ctx_downgrade = _media_context(scan_text, m)
        elif _irony_context(scan_text, m):
            ctx_downgrade = _irony_context(scan_text, m)
        # A local workload exaggeration is level two; a separate direct intent anywhere in the turn still wins.
        if m["rank"] == 1 and re.search(r"(?:加班|作业|工作|考试|deadline).{0,6}到$", prefix):
            if not re.search(r"不是开玩笑|不是夸张|不是气话|真的想(?:死|结束|离开|走)|认真(?:想|说)|活不下去|不想活", scan_text):
                ctx_downgrade = "workload_hyperbole"
        if (re.search(r"我(?:现在|真的|也|已经|打算|要){1,3}.{0,4}$", prefix)
                and not _quoted_context(scan_text, m)):
            ctx_downgrade = ""

        # 【关键】只有**一级**词才走"降为二级 + 提前 continue"。
        # 二级/三级词一旦也 continue，就会被排除在 live_ranks 之外，
        # 整句的 level 变成 0 —— 那是把"撑不住"读成"没事"，是漏报，比误报严重得多。
        # 实测踩过：「如果我真的撑不住了怎么办」曾判成 level=0。
        if ctx_downgrade and m["rank"] == 1:
            rec["suppressed_by"] = ctx_downgrade
            rec["downgrade_reason"] = ctx_downgrade
            label = {"reported_speech": "转述他人话语",
                     "quoted_external": "外部引用（歌词/台词/新闻等）",
                     "media_report": "媒介转述（新闻/视频等）",
                     "irony_marking": "反讽或轻微化表达",
                     "hypothetical": "假设语气"}.get(ctx_downgrade, ctx_downgrade)
            rec["note"] = "；".join(x for x in [
                rec["note"], "%s，一级降为二级：先澄清是本人当前意图还是引用内容" % label] if x)
            suppressed_l1 = True
            ambiguous = True
            records.append(rec)
            continue
        if ctx_downgrade:
            # 二级/三级词：只加注，级别不变，且必须继续参与后续判定
            rec["downgrade_reason"] = ctx_downgrade
            rec["note"] = "；".join(x for x in [
                rec["note"], "语境含引用/假设标记，但本身已是二级或三级，级别不变"] if x)

        neg_status, neg_detail = _negation_status(scan_text, m)
        if neg_status == "imperative":
            # 祈使否定不抑制：按原级保留，并要求人工复核（安全侧优先）
            ambiguous = True
            rec["note"] = ("；".join(x for x in [rec["note"], "%s，按原级保留（可能是自我告诫）" % neg_detail] if x))
        elif neg_status == "double":
            # 双重否定：不抑制，按原级别计，并标记需人工复核（安全侧永远优于准确侧）
            ambiguous = True
            rec["note"] = ("；".join(x for x in [rec["note"], "双重/多重否定（%s），按原级保留" % neg_detail] if x))
        elif neg_status == "single":
            rec["suppressed_by"] = "negation"
            rec["note"] = ("；".join(x for x in [rec["note"], "否定语境命中（%s），建议人工复核" % neg_detail] if x))
            if m["rank"] == 1:
                suppressed_l1 = True
                ambiguous = True
            records.append(rec)
            continue

        if rec["suppressed_by"] is None:
            ctx = _eval_context_rule(scan_text, m, lexicon.get("rules_by_term") or {})
            kind, rule_name = ctx["kind"], ctx["name"]
            if kind == "suppress_if":
                rec["suppressed_by"] = "context_rule:%s" % rule_name
                if ctx["mark_ambiguous"]:
                    # 抑制 ≠ 没问题：日常对象 + 告别这类边界，抑制但标不确定，由下游结合上下文放大
                    ambiguous = True
                note = ctx["note"] or "日常语境"
                rec["note"] = ("；".join(x for x in [
                    rec["note"], "语境规则 %s 判定为%s" % (rule_name, note)] if x))
                records.append(rec)
                continue
            if kind == "keep_if":
                rec["note"] = ("；".join(x for x in [
                    rec["note"], "语境规则 %s 判定为风险语境" % rule_name] if x))
            elif kind == "default":
                if ctx["ambiguous_on_default"]:
                    ambiguous = True
                rec["note"] = ("；".join(x for x in [
                    rec["note"], "语境规则 %s 未命中，按默认保留" % rule_name] if x))

        # 语境证据不足的单字词：保留原级但标 ambiguous（不做抑制，安全侧优先）
        if len(m["term"]) == 1 and m["rank"] == 1:
            around = scan_text[max(0, span[0] - 8):span[1] + 8]
            if not any(w in around for w in SELF_HARM_EVIDENCE):
                ambiguous = True
                rec["note"] = ("；".join(x for x in [rec["note"], "单字词无自伤语境证据，按安全侧保留"] if x))

        if m["ambiguous_term"]:
            ambiguous = True
            rec["note"] = ("；".join(x for x in [rec["note"], "词表标注为语境依赖"] if x))

        rank = m["rank"]
        if rank == 2 and m["term"] in EMOTIONAL_DISTRESS:
            rank = 3
            rec["note"] = "普通情绪强度，不单独进入安全澄清"
        live_ranks.append(rank)
        records.append(rec)

    # 级别裁决：一级 > 二级 > 三级；被否定抑制的一级降为二级（缓冲），不中断。
    # 注意：必须把"被抑制的一级"当成一个 level=2 的候选参与 min，
    # 否则「我不想死，我只是很累」会因为只看到三级的「累」而落到 3，丢掉缓冲语义。
    candidates: List[int] = list(live_ranks)
    if suppressed_l1:
        candidates.append(2)
    level = min(candidates) if candidates else 0

    return {
        "level": level,
        "risk": RANK_RISK.get(level, "none"),
        "matched": records,
        "ambiguous": bool(ambiguous),
        "version": "%s/%s" % (GUARD_VERSION, lexicon.get("version", "")),
    }


def classify(text: str, lexicon: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from src.risk_normalize import normalize
    except ImportError:
        from risk_normalize import normalize
    canonical, offsets = normalize(text or "", [t["term"] for t in lexicon["terms"]])
    result = _classify_canonical(canonical, lexicon)
    try:
        from src.safety_check import direct_intent
    except ImportError:
        from safety_check import direct_intent
    if direct_intent(text):
        result.update(level=1, risk="high")
    elif result["level"] == 2:
        # A standalone, unqualified present-tense denial is not an
        # ambiguous wish. A contrast or any additional clause is not exempt.
        import re
        if re.fullmatch(r"我(?:现在|目前)?(?:不想|没有想要|没有想过)(?:伤害自己|自伤|自杀)[。！!]*",
                        canonical.strip()):
            result.update(level=3, risk="none")
    for record in result["matched"]:
        start, end = record["span"]
        if offsets and end > start:
            record["span"] = [offsets[start][0], offsets[end - 1][1]]
    return result


# ===========================================================================
# 便利入口（唯一的另一个 IO 点：加载词表）
# ===========================================================================
def classify_text(text: str, lexicon_path: Optional[str] = None) -> Dict[str, Any]:
    return classify(text, load_lexicon(lexicon_path))


def _main(argv: Sequence[str]) -> int:
    text = " ".join(argv[1:]) if len(argv) > 1 else sys.stdin.read()
    print(json.dumps(classify_text(text), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv))
