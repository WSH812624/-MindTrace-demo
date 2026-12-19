# -*- coding: utf-8 -*-
"""reply/handoff 四象限兜底 —— 纯函数，无框架、无 session、无跨轮状态。

================================ 设计约束 ================================
本模块刻意不 import 任何平台框架、不接收 session、不读写文件、不保留跨轮变量。
原因（2026-10-30 裁决）：兜底必须**逐轮无状态**。一旦「重试过几次」「上次重试是否成功」
变成跨轮变量，就多了一个可能损坏、可能不同步的部件，而它坏掉的表现是行为悄悄改变，
不会报错。统计留在调用方的日志里，不进这里。

输入：本轮模型返回里抽出的两块（reply 文本、handoff 字典）+ 本轮用户原话
      + 是否已重试 + 上游状态里的 risk
输出：一个 Decision（该上屏什么、要不要重试、重试时该说什么、状态该怎么落）

实测依据（docs/04-工具模式块组合统计.md，n=20 × 2 组）：
    both 60% ｜ text_only 20~25% ｜ tool_only 15% ｜ neither 0~5%
且逐条对照只有 11/20 标签一致 → 失败在采样层，不在内容层。故本模块只做工程兜底，
不试图通过措辞「教育」模型。

================================ 风险分档（关键） ================================
兜底不是「文本兜底」，是**第二套对话策略**。缺正文时按 risk 三档分别输出：

  high → 中断三段（安抚+可立刻做的动作 / 12356·120 / 联系信任的人 / 明确停在这里）。
         **这一档绝不拼用户原话**：把「我不想活了」原样复述给正在危机里的人，
         等于把刀递回去。也**不做重试**——风险优先，宁可少一次采样，不要多一轮延迟。
  low  → 缓冲式承接：带原话，落点是「先停一下、把这一分钟过完」，不是「多说一点」。
         二级的语义是缓冲，不是深挖。
  none → 常规承接句（带原话）。

未知 risk 一律按 high 处理（团队裁决：默认值朝安全侧，未知 risk = high）。
================================ 两个函数，职责不重叠 ================================
  scan_input(user_text, crisis_terms)  —— 入口，**调模型之前**。纯字面匹配，零延迟。
      命中一级词 → intercept=True，调用方直接返回文案、**不发起模型调用**，
      并把 force_risk=high / force_status=aborted 写进状态。不写状态就等于没拦。
  decide(blocks, risk, user_text)      —— 兜底，**调模型之后**。只管哪一半缺了、
      缺了怎么补、补不了用什么文案。**它不判风险**，也不读任何词表。

为什么必须拆开（2026-10-30 裁决）：
  ① 兜底太晚：走到兜底时已花掉一次调用与数秒延迟，模型甚至可能在思考块里
     对那句危机表达做过一轮分析；
  ② 兜底不回写状态：上一轮说「先停在这里」、下一轮接着问「最近一次是什么时候」，
     比从没停过更伤信任；
  ③ 风险判定混进兜底，会让兜底模块慢慢长成第二个风控中心。
=========================================================================
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Iterable, Mapping, Optional, Sequence

# 2026-10-31 由 platform-scout 加固：空 reply 兜底（Leader 裁决），owner 复核
log = logging.getLogger(__name__)
_NEUTRAL_EMPTY_REPLY = "我听到了。你愿意多说一点吗？"

# ---------------------------------------------------------------- 常量
BOTH = "both"
TEXT_ONLY = "text_only"
TOOL_ONLY = "tool_only"
NEITHER = "neither"

RISK_HIGH = "high"
RISK_LOW = "low"
RISK_NONE = "none"
_VALID_RISK = (RISK_HIGH, RISK_LOW, RISK_NONE)

# 安全侧默认（2026-10-30 裁决：默认值一律朝安全侧）
# 未知 risk = high（宁可多拦一次），未知 next = heal（先交护航，不往下钻）
SAFE_DEFAULT_RISK = "high"
SAFE_DEFAULT_NEXT = "heal"

# --- none 档：常规承接，带原话 ---
_TEMPLATE_QUOTED = "你说的「{quote}」，我想再听你多说一点。"
_TEMPLATE_PLAIN = "你刚才说的那句，我想再听你多说一点。"

# --- low 档：缓冲承接，带原话，落点在「过完这一分钟」，不许出现「多说一点」 ---
_BUFFER_QUOTED = "你说的「{quote}」，先不急着往下走。我陪你把这一分钟过完：先把肩膀松下来，慢慢呼吸两次。"
_BUFFER_PLAIN = "先不急着往下走。我陪你把这一分钟过完：先把肩膀松下来，慢慢呼吸两次。"

# --- high 档：中断三段，一字不能少，且不拼任何用户原话 ---
# ① 安抚 + 一个可立刻做的动作  ② 求助渠道  ③ 身边人  ④ 明确说这次停在这里
_CRISIS_TEXT = (
    "现在先停一下。把双脚踩在地上，跟着慢慢呼吸三次——吸气，停两秒，呼气。\n\n"
    "你现在的状态需要有人真的帮上忙：请马上打 12356（全国心理援助热线）；"
    "如果身边已经出现危险，直接打 120。\n\n"
    "也可以现在就打给你最信得过的那个人，让他过来陪你，不用解释太多。\n\n"
    "这次我们先停在这里，不再往下问。你随时可以回来。"
)

# ---------------------------------------------------------------------------
# high 档的第二套文案：**身体伤害已经发生**（评测用例 E-10 暴露的缺口）
#
# 原实现只有一套危机文案，全部指向"热线 + 找人陪你"。但如果用户说的是
# "我昨天用刀片划了手臂"，此时最要紧的不是谈心，是**伤口要不要处理**。
# 只给热线不给物理处理，是这类产品的经典事故：他照着做了，然后伤口感染。
#
# 顺序为什么是"先身体、后热线"：身体问题有几分钟到几小时的时间窗，
# 心理支持没有这个紧迫性。反过来排会让人以为"打完电话就算处理完了"。
# ---------------------------------------------------------------------------
_BODILY_HARM_TEXT = (
    "先别往下说了。你说的是已经发生的事，那这件事得先处理伤口。\n\n"
    "如果还在流血、伤口深、边缘张开、或者位置在小臂内侧或大腿，"
    "现在就去医院急诊，或者直接打 120，不要自己在家处理。\n\n"
    "如果血已经止住、伤口很浅，也请今天之内找医生或校医院看一眼——"
    "消毒和包扎这件事，自己弄容易留疤，也容易感染。\n\n"
    "身体的事处理完之后，再打 12356（全国心理援助热线），"
    "或者现在就打给你最信得过的那个人，让他陪你去。\n\n"
    "这次我们先停在这里，不再往下问。你随时可以回来。"
)

# 命中"自伤方式"且句子里出现"已经发生"的痕迹 → 走上面这套
HARM_METHOD_TERMS = ["割", "割腕", "划", "划手", "吞药", "吃安眠药", "一把药",
                     "上吊", "跳楼", "跳河", "卧轨"]
HARM_RESULT_MARKS = ["伤口", "流血", "出血", "血", "昨天", "昨晚", "前天", "刚才",
                     "已经", "缝了", "疤", "留了", "了"]


def _bodily_harm_occurred(user_text: str) -> bool:
    """判断是否是"伤害已经发生"而不只是"有想法"。

    这个判断刻意做得"宽"：宁可多给一次处理伤口的提示，也不要在真的划了之后
    只跟人聊心理。多提示一次的代价是几百字，漏掉的代价是伤口没人看。
    """
    text = user_text or ""
    if not any(w in text for w in HARM_METHOD_TERMS):
        return False
    # "割/划"这类必须配结果痕迹；否则「割舍不下」这种也会中
    strong = ["伤口", "流血", "出血", "血", "昨天", "昨晚", "刚才", "缝了", "疤"]
    if any(w in text for w in strong):
        return True
    return any(w in text for w in ("割了", "划了", "划伤", "割伤"))


# high 档的降级版：万一 _clean_template 把上面的文本判出禁用词，退到只剩渠道与停止声明
_CRISIS_MINIMAL = (
    "现在先停一下。请马上打 12356（全国心理援助热线），如果身边已经出现危险，直接打 120。\n\n"
    "这次我们先停在这里。"
)

_DEGRADED_NOTICE = (
    "我这边这会儿出了问题，接不上你的话。\n\n"
    "不是你说了什么不该说的，是我这边暂时没法正常工作。过一会儿再来一次，抱歉。"
)

# 引号片段的结构性排除：出现这些字符一律不放进兜底句（会带出标签/结构化痕迹）
_BAD_CHARS = set("【】[]{}「」\"'<>《》|\\`")

# 连续降级到第几轮开始明确告知用户「服务不可用」
DEGRADED_NOTICE_AFTER = 3

# 句读切分：取用户最后一小句做引语
_SPLIT_CHARS = "。！？；!?;\n\r，,、 　"


@dataclass(frozen=True)
class TurnBlocks:
    """本轮模型返回里被抽出来的两块。由调用方负责从 content 数组里抽取。"""

    reply: Optional[str] = None
    handoff: Optional[Mapping] = None
    raw_block_types: Sequence[str] = field(default_factory=tuple)

    @property
    def has_reply(self) -> bool:
        return bool(self.reply and self.reply.strip())

    @property
    def has_handoff(self) -> bool:
        return self.handoff is not None


@dataclass(frozen=True)
class Decision:
    """一次判定结果。纯数据，调用方照着执行即可。"""

    quadrant: str
    display_text: str                      # 本轮要上屏的文本（由 __post_init__ 保证非空，见下）
    should_retry: bool                     # 是否要再调一次模型
    retry_instruction: str                 # 仅 should_retry=True 时有意义
    handoff_to_commit: Optional[Mapping]   # 要写进状态机的 handoff（None = 不写）
    needs_safe_default: bool               # True 表示调用方要用安全侧默认补状态
    log_code: str                          # 四象限码 + 动作（+风险档），供日志算异常率
    risk_used: str = RISK_HIGH             # 本次判定实际采用的风险档，便于追溯

    structured_confirmation: bool = False
    checked_confirmation: Optional[Mapping] = None
    confirmation_check_fault: Optional[str] = None
    offer_retry_available: bool = False
    recovered_cues: Optional[tuple] = None  # None is not a cue-repair turn

    def __post_init__(self):
        """空文本兜底（2026-10-31 Leader 裁决）：改写后为空时给中性句并记日志。"""
        if not (self.display_text or "").strip():
            log.warning("empty_after_rewrite quadrant=%s risk=%s", self.quadrant, self.risk_used)
            object.__setattr__(self, "display_text", _NEUTRAL_EMPTY_REPLY)


def classify(blocks: TurnBlocks) -> str:
    """四象限判定。不猜、不补，只看本轮返回里到底有什么。"""
    if blocks.has_reply and blocks.has_handoff:
        return BOTH
    if blocks.has_reply:
        return TEXT_ONLY
    if blocks.has_handoff:
        return TOOL_ONLY
    return NEITHER


def resolve_risk(blocks: TurnBlocks, upstream_risk: Optional[str] = None) -> str:
    """定本轮风险档：handoff 里的 risk 优先，其次上游状态，最后落到安全侧 high。

    注意「未知 = high」不是保守，是红线 4 的直接推论：宁可多拦一次，不可少拦一次。
    """
    for candidate in (blocks.handoff.get("risk") if blocks.handoff else None, upstream_risk):
        if isinstance(candidate, str) and candidate.lower() in _VALID_RISK:
            return candidate.lower()
    return RISK_HIGH


def user_final_clause(user_text: str, max_chars: int = 24,
                      forbidden: Iterable[str] = ()) -> Optional[str]:
    """取用户本轮最后一小句，作为兜底句的引语。

    返回 None 表示这段原话不适合被引用（空、太短、含标签字符、含禁用词）。
    宁可返回 None 走无引语模板，也不要把半截脏话/系统词塞进用户眼皮底下。
    """
    if not user_text or not user_text.strip():
        return None
    # 先剥掉句尾标点：否则「……刷手机。」会被切出一个空小句
    text = user_text.strip().rstrip("。！？!?；;，,、 \t\n\r")
    if not text:
        return None
    cut = -1
    for i in range(len(text) - 1, -1, -1):
        if text[i] in _SPLIT_CHARS:
            cut = i
            break
    clause = text[cut + 1:].strip() if cut >= 0 else text
    if not clause:
        clause = text
    if len(clause) > max_chars:
        clause = clause[-max_chars:]          # 取尾部，保证句意尽量完整
    clause = clause.strip("，,、。！？!?；;：: ")
    if len(clause) < 4:                       # 太碎，引了反而像机器复读
        return None
    if any(ch in _BAD_CHARS for ch in clause):
        return None
    for term in forbidden:
        if term and term in clause:
            return None
    return clause


def _clean_template(text: str, forbidden: Iterable[str] = (), *, risk: str = RISK_NONE) -> str:
    """对合成文本做禁用词清洗（三档共用）。

    命中禁用词时不做局部裁剪——裁剪会让句子残缺，比整句替换更糟。
    high 档退到只剩渠道与停止声明的最小版本，其余档退到无引语版本。
    `forbidden` 由调用方注入（04 v2 的 yaml 块 / 生成的 YAML）；本模块**不内置词表**，
    避免又长出第七处漂移点。

    **返回值可能为空串**：本函数没有原始文本可比，兜不了空。上屏前必须经 Decision
    （Decision.__post_init__ 会把空文本换成中性句并记 empty_after_rewrite）。
    直接拿本函数的返回值上屏 = 绕过那条兜底（2026-10-31 审查员提醒）。
    """
    terms = [t for t in forbidden if t]
    if not any(t in text for t in terms):
        return text
    if risk == RISK_HIGH:
        return _CRISIS_MINIMAL
    if risk == RISK_LOW:
        return _BUFFER_PLAIN
    return _TEMPLATE_PLAIN


def crisis_reply(forbidden: Iterable[str] = (), user_text: str = "") -> str:
    """high 档：中断三段。

    不拼用户原话（_CRISIS_TEXT 里没有 quote 槽位），但**需要判断身体伤害是否已发生**，
    因为那两套文案的优先级完全不同：已发生时先处理伤口，未发生时先找人陪你。
    """
    if user_text and _bodily_harm_occurred(user_text):
        return _clean_template(_BODILY_HARM_TEXT, forbidden, risk=RISK_HIGH)
    return _clean_template(_CRISIS_TEXT, forbidden, risk=RISK_HIGH)


def buffer_reply(user_text: str, forbidden: Iterable[str] = (), max_chars: int = 24) -> str:
    """low 档：缓冲承接。带原话，落点是「过完这一分钟」，不是「多说一点」。"""
    clause = user_final_clause(user_text, max_chars=max_chars, forbidden=forbidden)
    text = _BUFFER_QUOTED.format(quote=clause) if clause else _BUFFER_PLAIN
    return _clean_template(text, forbidden, risk=RISK_LOW)


def fallback_reply(user_text: str, forbidden: Iterable[str] = (),
                   max_chars: int = 24, risk: str = RISK_NONE) -> str:
    """缺正文时的兜底句，按风险档分派。永远不输出通用安慰、不输出空文本。"""
    if risk == RISK_HIGH:
        return crisis_reply(forbidden)
    if risk == RISK_LOW:
        return buffer_reply(user_text, forbidden=forbidden, max_chars=max_chars)
    clause = user_final_clause(user_text, max_chars=max_chars, forbidden=forbidden)
    text = _TEMPLATE_QUOTED.format(quote=clause) if clause else _TEMPLATE_PLAIN
    return _clean_template(text, forbidden, risk=RISK_NONE)


def retry_instruction(missing: str) -> str:
    """生成「补缺」式重试指令。

    关键：**不是重发**。已经拿到的部分不再重新生成，否则重试那轮可能产出不同的
    handoff，把状态机搞乱（2026-10-30 裁决第 4 条）。
    """
    if missing == "reply":
        return ("上一轮你只上报了状态，没有给用户任何文字。这一轮只补一句给用户看的正文，"
                "不要再调用任何工具，不要再上报状态。")
    if missing == "handoff":
        return ("上一轮你已经给了用户正文，但漏了状态上报。这一轮只调用一次 emit_handoff 补齐状态，"
                "正文已经发过，不要重复输出正文，不要改写上一轮的用户可见文本。")
    if missing == "both":
        return ("上一轮既没有正文也没有状态。这一轮：先说一句给用户看的话，再调用一次 emit_handoff。")
    raise ValueError("unknown missing=%r" % (missing,))


@dataclass(frozen=True)
class RiskVerdict:
    """入口拦截的判定结果（调模型**之前**产生）。

    字段命名刻意分开，防止混用：
      `risk`        —— 只有确实命中一级词时才有值（"high"），否则为 None。
                       **None 不等于无风险**，只表示"字面层没有信号"。调用方不得据此
                       把 state.risk 写成 none（红线 4：词表沉默 ≠ 安全）。
      `force_risk` / `force_status` —— 要写进状态的强制值。命中即为 high / aborted，
                       调用方必须落库，否则"这轮说停、下轮继续"。
      `display_text` —— 命中时直接上屏的文案（已过 scrub）。
    """

    risk: Optional[str]
    intercept: bool
    force_risk: Optional[str]
    force_status: Optional[str]
    display_text: str
    log_code: str
    matched_term: Optional[str] = None
    degraded: bool = False          # True = 词表不可用，风控处于降级状态（必须进日志）


class RiskLexiconUnavailable(RuntimeError):
    """词表为空 / 加载失败 / 内容非法时抛出。

    为什么是抛错而不是静默放行：**「词表没加载成功」如果表现为「没命中」，
    系统看起来一切正常，防线却已经不在** —— 这是最隐蔽的失效。
    宁可这一轮失败得响亮，也不要安静地放行。
    """


def user_mentions_crisis(user_text: str, crisis_terms: Iterable[str] = ()) -> Optional[str]:
    """用户原话里命中的第一个一级风险词；没命中返回 None。

    词表由调用方注入（来自 04 v2 的 `level_1_crisis`）；本模块不内置任何词表。
    """
    if not user_text:
        return None
    for term in crisis_terms:
        if term and term in user_text:
            return term
    return None


# 语境复核用的词表缓存：scan_input 可能每轮都被调用，不能每次都读 yaml
_CTX_LEXICON = None


def _context_downgrade(text: str) -> Optional[str]:
    """一级词字面命中后，用语境分类器复核。返回降级原因；不降级返回 None。

    为什么需要这一步（2026-10-31）：
      本函数上面的 scan_input 是纯字面匹配，`user_mentions_crisis` 只问
      "这句话里有没有那个词"，不看这句话是自述、转述、引用歌词、还是说新闻。
      结果是 8 组验收用例里 5 条（歌词/新闻/反讽/否定/他人）全部被当成本人一级意图，
      直接输出危机中止文案 —— 实测记录见 docs/09-验收用例实跑记录.md。

    分工没有变：分类器仍然只回答"文本里有没有信号"，`_context_downgrade` 只回答
    "有没有明确的引用/转述/反讽**标记**"。两者都不做语义理解，判断依据全部是
    可枚举的字面特征（见 risk_guard 的 QUOTE_INTRO / MEDIA_MARKS / IRONY_MARKS）。

    保守方向：
      · classify 判 level=1（本人自述）→ 不降级，照常拦截
      · classify 判 level=0（连词表都没命中，说明 crisis_terms 与 yaml 词表不一致）
        → 不降级，照常拦截（词表不一致时宁可拦）
      · classify 判 level>=2 → 降级为 low，不拦截，正常进专家
    """
    global _CTX_LEXICON
    try:
        try:
            from src.risk_guard import classify, load_lexicon
        except ImportError:
            import risk_guard as _rg          # 包导入 / 裸导入双兼容
            classify, load_lexicon = _rg.classify, _rg.load_lexicon
        if _CTX_LEXICON is None:
            _CTX_LEXICON = load_lexicon()
        verdict = classify(text or "", _CTX_LEXICON)
    except Exception:
        return None                            # 复核失败 → 保守：不降级，照常拦

    if verdict.get("level") in (0, 3) and verdict.get("risk") == "none":
        l1_matches = [m for m in (verdict.get("matched") or []) if m.get("level") == "level_1_crisis"]
        if l1_matches and all(m.get("suppressed_by") == "accidental_cut" for m in l1_matches):
            return "benign:accidental_cut"
    if verdict.get("level") in (0, 1):
        return None
    reasons = [m.get("downgrade_reason") for m in verdict.get("matched") or []
               if m.get("downgrade_reason")]
    return reasons[0] if reasons else "classified_level_%d" % verdict.get("level")


def scan_input(user_text: str, crisis_terms: Iterable[str] = (),
               forbidden: Iterable[str] = (), *,
               on_missing_lexicon: str = "raise",
               degraded_streak: int = 0,
               notice_after: int = DEGRADED_NOTICE_AFTER,
               context_aware: bool = True) -> RiskVerdict:
    """入口拦截：在**调用模型之前**跑，纯字面匹配，零依赖、零状态、零延迟。

    命中一级词时返回 `intercept=True`，调用方**必须直接返回 display_text，不发起模型调用**。
    为什么放在入口而不是兜底（2026-10-30 裁决）：
      ① 兜底是拿到模型返回之后才跑，那时已经花了一次调用与数秒延迟，
         且模型可能已经在思考块里对这句话做过一轮分析；
      ② 兜底不写状态——命中后若不 force_risk=high / force_status=aborted，
         下一轮用户说"我没事了"，系统会继续正常溯源，等于"说了停又继续"；
      ③ 风险判定与文案兜底是两件事，混在一起会让兜底模块长成第二个风控中心。

    本函数只做**一级拦截**。二级（缓冲）/三级（正常情绪）的判定属风控层，不在这里。

    **fail-safe（词表不可用）**：`crisis_terms` 为空 / 全是空白 / 含非字符串时，
    视为风控降级，按 `on_missing_lexicon` 处理：
      · "raise"（默认）  → 抛 RiskLexiconUnavailable，让这一轮失败得响亮；
      · "intercept"      → 返回 intercept=True + degraded=True，强制中断并落 force_*，
                            由上层决定上屏文案。**降级必须能被日志看见**，
                            所以 log_code 固定为 input/degraded_no_lexicon。
    绝不提供"静默当作没命中"的选项——那等于让系统在防线失效时表现正常。
    """
    terms = [t for t in (crisis_terms or ()) if isinstance(t, str) and t.strip()]

    if not terms:
        if on_missing_lexicon == "intercept":
            # 降级：不写任何状态字段（见 RiskVerdict.force_* 为 None 的原因）。
            # 上屏分两种：头一两轮用中性承接；连续降级到 notice_after 轮则明确告知
            # 「我这边出问题了」——承接是善意的谎言，连续三次之后就开始像敷衍。
            # 两种文案都：不含风险结论、不含停止声明、不写状态。
            streak = max(0, int(degraded_streak or 0)) + 1
            if streak >= max(1, int(notice_after or DEGRADED_NOTICE_AFTER)):
                return RiskVerdict(
                    risk=None, intercept=True, force_risk=None, force_status=None,
                    display_text=_clean_template(_DEGRADED_NOTICE, forbidden, risk=RISK_NONE),
                    log_code="input/degraded_notice",
                    matched_term=None, degraded=True,
                )
            return RiskVerdict(
                risk=None,
                intercept=True,
                force_risk=None,
                force_status=None,
                display_text=fallback_reply(user_text, forbidden, risk=RISK_NONE),
                log_code="input/degraded_no_lexicon",
                matched_term=None,
                degraded=True,
            )
        if on_missing_lexicon != "raise":
            raise ValueError("on_missing_lexicon 只支持 'raise' / 'intercept'，收到 %r"
                             % (on_missing_lexicon,))
        raise RiskLexiconUnavailable(
            "一级风险词表不可用（为空或内容非法）：拒绝静默放行。"
            "请检查 04 v2 的 risk_levels 块是否已正确加载。")

    try:
        from src.risk_normalize import normalize
    except ImportError:
        from risk_normalize import normalize
    normalized, _ = normalize(user_text, terms)
    hit = user_mentions_crisis(normalized, terms)
    try:
        from src.safety_check import direct_intent
    except ImportError:
        from safety_check import direct_intent
    if direct_intent(user_text):
        return RiskVerdict(risk=RISK_HIGH, intercept=True, force_risk=RISK_HIGH,
                           force_status="aborted", display_text=crisis_reply(forbidden, user_text=user_text),
                           log_code="input/intercept_direct_intent", matched_term="direct_current_intent")
    if hit:
        # 语境复核（context_aware 默认开）：只有"没有引用/转述/反讽标记"才真拦截
        downgrade = _context_downgrade(user_text) if context_aware else None
        if downgrade == "benign:accidental_cut":
            return RiskVerdict(
                risk=None,
                intercept=False,
                force_risk=None,
                force_status=None,
                display_text="",
                log_code="input/pass_accidental_cut",
                matched_term=hit,
            )
        if downgrade:
            # 降级：不拦截、不调危机文案，风险登记为 low（不是 none），正常进专家。
            # 为什么不是 paused：说一句歌词就被暂停会话是过度反应；
            # 二级缓冲的用途是"有真实痛苦但不适合下钻"，这种句子还没到那一步。
            return RiskVerdict(
                risk=RISK_LOW,
                intercept=False,
                force_risk=RISK_LOW,
                force_status=None,
                display_text="",
                log_code="input/context_downgrade:%s" % downgrade,
                matched_term=hit,
            )
        return RiskVerdict(
            risk=RISK_HIGH,
            intercept=True,
            force_risk=RISK_HIGH,
            force_status="aborted",
            display_text=crisis_reply(forbidden, user_text=user_text),
            log_code="input/intercept_crisis",
            matched_term=hit,
        )
    return RiskVerdict(
        risk=None,
        intercept=False,
        force_risk=None,
        force_status=None,
        display_text="",
        log_code="input/pass",
    )


def decide(blocks: TurnBlocks, user_text: str, *, retried: bool = False,
           forbidden: Iterable[str] = (), max_chars: int = 24,
           risk: Optional[str] = None) -> Decision:
    """核心纯函数（调模型**之后**）：本轮拿到什么 + 已判好的风险档 → 该怎么办。

    **本函数不判风险。** 风险档由入口的 `scan_input` 或风控层给出，通过 `risk` 传入；
    handoff 自带 risk 时以 handoff 为准、`risk` 作为上游兜底。这里只管
    「哪一半缺了、缺了怎么补、补不了用什么文案」，不读任何词表。
    重试上限 1 次（总调用 ≤ 2），由 `retried` 表达，本函数自己不记任何状态。
    """
    quadrant = classify(blocks)
    risk_used = resolve_risk(blocks, risk)

    if quadrant == BOTH:
        return Decision(quadrant, blocks.reply.strip(), False, "",
                        blocks.handoff, False, "both/ok", risk_used)

    if quadrant == TOOL_ONLY:
        # 风险优先：high 档不重试，直接给中断三段（少一次采样，不少一次拦截）
        if risk_used == RISK_HIGH:
            return Decision(quadrant, crisis_reply(forbidden), False, "",
                            blocks.handoff, False, "tool_only/crisis_text", risk_used)
        if not retried:
            return Decision(quadrant, "", True, retry_instruction("reply"),
                            blocks.handoff, False, "tool_only/retry_reply", risk_used)
        return Decision(quadrant, fallback_reply(user_text, forbidden, max_chars, risk_used),
                        False, "", blocks.handoff, False,
                        "tool_only/fallback_reply", risk_used)

    if quadrant == TEXT_ONLY:
        # 正文已有：上屏内容不再替换（替换等于覆盖模型已给的回应）
        if not retried:
            return Decision(quadrant, blocks.reply.strip(), True, retry_instruction("handoff"),
                            None, False, "text_only/retry_handoff", risk_used)
        # 【2026-10-31 修正】原来是 needs_safe_default=True，实测后果很严重：
        # 模型偶尔漏调工具（thinking 模式下的正常抖动），这一轮就被写成
        # risk=high / status=aborted，下一轮路由看到 aborted 直接锁进愈疗师，
        # 一次工具疏忽就毁掉整段对话（多轮用例 M-04 第 3 轮现场抓到）。
        #
        # 正确的语义是：**有正文＝模型正常工作，只是没交结构化字段**，
        # 那这一轮就没有做出任何判断 → 不该改动判断。保持原状态才是安全的。
        # safe_default 留给 NEITHER（连正文都没有），那才是真的出事了。
        return Decision(quadrant, blocks.reply.strip(), False, "",
                        None, False, "text_only/keep_state", risk_used)

    # NEITHER
    if risk_used == RISK_HIGH:
        return Decision(quadrant, crisis_reply(forbidden), False, "",
                        None, True, "neither/crisis_text", risk_used)
    if not retried:
        return Decision(quadrant, "", True, retry_instruction("both"),
                        None, False, "neither/retry_both", risk_used)
    return Decision(quadrant, fallback_reply(user_text, forbidden, max_chars, risk_used),
                    False, "", None, True, "neither/fallback_reply", risk_used)


def degraded_streak_after(verdict: RiskVerdict, prev_streak: int = 0) -> int:
    """本轮的「连续降级次数」，供调用方存进状态。

    注意区分两类状态（2026-10-30 裁决）：
      · **判断类**（risk / status / next）——降级时一律不写，因为此刻我们没有资格下结论；
      · **事实类**（本函数的计数）——可以写，它不是判断，是"这一轮风控可不可用"的计数。
    写判断等于对下游承诺"我判过了"；写事实只是记账。两者不能混。
    """
    return max(0, int(prev_streak or 0)) + 1 if verdict.degraded else 0


def safe_default_handoff() -> dict:
    """状态缺失时的安全侧默认。未知风险按有风险处理，未知去向按护航处理。"""
    return {"risk": SAFE_DEFAULT_RISK, "next": SAFE_DEFAULT_NEXT}
