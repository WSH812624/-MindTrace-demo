# -*- coding: utf-8 -*-
"""RAG 检索层（docs/11 的实现）。

## 设计定位（先读这个再动代码）

**RAG 是增益，不是依赖。** 提示词已内联六层手册核心，不接检索也能跑。
所以这一层只做一件事：让 AI **问得更准**，不是让它懂得更多。

## 三条硬规矩（docs/11 定死的）

1. **role 硬隔离**：检索层强制过滤。镜像师永远拿不到 B 库的判定信号——
   它不需要，拿到了只会开始给用户归类。
2. **top-3 而不是 top-8**：返回越多，模型越倾向于把检索结果综合成一段分析。
   三条刚好够"照着问"，八条就变成"读了一遍资料"。
3. **低于阈值返回空，不凑数**：没有相关内容就返回空列表。
   凑数的后果是模型被无关内容带偏——宁可不给，不能给错。

## 为什么 BM25 而不是向量检索

第一版用 BM25（纯 Python，无外部依赖）：
  · chunk 总量小（79 条），BM25 足够
  · chunk 是"可执行单元"（一句问法），不是长文档，语义相似度优势不明显
  · 零依赖 = 零安装问题，评委复现成本最低
等 A 库验证有效、chunk 涨到几百条之后，再考虑换向量。

## 检索词怎么构造

query 不是用户原话，而是「用户原话 + 当前层 + 角色意图」。
比如溯源师在 L2 时，query 会带上"触发情境 场合"——
否则用户说"我就是不太想说话"，按字面匹配什么都不会命中。
"""
from __future__ import annotations

import io
import json
import math
import os
import re
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "..", "data", "rag_chunks.jsonl")

# use_as 的中文标签（注入给模型时用中文，不暴露内部枚举）
USE_AS_LABEL = {
    "question_hint": "问法参考",
    "hypothesis_candidate": "判定信号参考",
    "pattern_hint": "模式参考",
    "boundary_signal": "边界提醒",
}

TOP_K = 3
MIN_SCORE = 0.9          # 低于此分不返回（宁缺毋滥）


def enabled() -> bool:
    """RAG 总开关。**默认关**（2026-11-01 A/B 之后改的）。

    ## 为什么从"默认开"改成"默认关"

    三轮 A/B 对比（`scripts/rag_ab.py`，8 条输入 × 3 种配置）：

        全量注入（A+B+C）     on 3 / off 4 / tie 1
        只给造句类           on 3 / off 3 / tie 2
        只给造句类 + L3 以上  on 4 / off 2 / tie 2
        合计                on 10 / off 9 / tie 5

    **在噪声范围内，没有测出提升。**

    而且这次实验本身不足以判定——同一个用例在"不注入"的情况下
    跑两次，两次回复就不一样（模型生成有随机性），judge 再在这个差异上判优劣。
    **生成方差 + judge 噪声 > RAG 的效应量**，所以测不出来。

    ## 所以按 docs/11 的决策点走保守路线

    > 接完 A 库如果提问质量没有提升，就停，不要往下做 B 判定库。

    - A 库：代码和数据保留，**默认不接入生产**。等有了更靠谱的评测方法
      （温度 0 + 每侧多次生成 + 多数票，或人工盲评）再重测。
    - B 判定库（图式 / 五型信号）：**不接**。第一轮全量注入时漏得很明显——
      检索块里出现"图式「缺陷/羞耻」"，模型就开始想"他是什么图式"，
      而不是"我该问什么"。那正是 docs/11 明令禁止的"用检索内容下结论"。

    环境变量 LITM_RAG=1 打开（做实验时用）。
    """
    return os.environ.get("LITM_RAG", "0") in ("1", "true", "on")


def _bigrams(s: str) -> List[str]:
    s = re.sub(r"[\s，。！？、：；""''（）【】]", "", s or "")
    if len(s) < 2:
        return [s] if s else []
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _load() -> List[Dict[str, Any]]:
    """读 chunk 文件。**文件不存在时返回空，不抛异常。**

    【2026-11-01 外部审查 MT-02 修】原来这里直接 open()，
    而模块导入时又无条件调用，于是"RAG 关着"也要求文件存在。
    按迁移包跑测指南组装（没有 data/ 目录）时，导入 orchestrator 就 FileNotFoundError——
    一个默认关闭的功能，把整个服务卡死了。

    关闭时就该什么都不依赖；开着但没数据，应该降级成"检不出东西"，
    而不是让进程起不来。缺文件只在第一次加载时警告一次，不刷屏。
    """
    if not os.path.isfile(DATA):
        import sys as _sys
        _sys.stderr.write(
            "[rag_store] 未找到 %s，RAG 索引为空（不影响未启用 RAG 的链路）\n" % DATA)
        return []
    source = DATA
    if os.environ.get("MT_ECO_MODULE", "off") == "rag_guard":
        from src import eco_rag_gate
        source = eco_rag_gate.checked_path(DATA)
        if source is None:
            return []
    out = []
    try:
        with io.open(source, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    out.append(json.loads(line))
    except Exception as e:
        import sys as _sys
        _sys.stderr.write("[rag_store] chunk 文件读取失败（%s），索引为空\n" % e)
        return []
    return out


# ---- 索引：**惰性构建**（不 import 就构建）--------------------------------
# 原来这两块是模块级立即执行：_CHUNKS = _load() + 一堆循环。
# 现在收进 _IDX，第一次真正检索时才建。enabled() 为 False 时永远不建。
_IDX: Dict[str, Any] = {"done": False, "chunks": [], "terms": [],
                        "df": {}, "n": 0, "avgdl": 1.0}


def _ensure() -> None:
    """建索引（幂等）。chunk 缺失时建出空索引，检索返回空列表。"""
    if _IDX["done"]:
        return
    chunks = _load()
    terms: List[List[str]] = []
    for c in chunks:
        terms.append(_bigrams(c.get("text") or "")
                     + _bigrams(" ".join(c.get("keys") or [])))
    df: Dict[str, int] = {}
    for ts in terms:
        for t in set(ts):
            df[t] = df.get(t, 0) + 1
    _IDX.update({"done": True, "chunks": chunks, "terms": terms, "df": df,
                 "n": len(chunks),
                 "avgdl": (sum(len(x) for x in terms) / len(chunks)) if chunks else 1.0})


def chunks() -> List[Dict[str, Any]]:
    """当前索引里的 chunk（公开访问口，测试与审计用）。"""
    _ensure()
    return _IDX["chunks"]


def __getattr__(name: str):
    """兼容旧的模块级私有名（`_CHUNKS` / `_DOC_TERMS`）。

    测试和历史脚本里有 `rs._CHUNKS` 这种写法，惰性改造后仍要能用。
    用 PEP 562 的模块 __getattr__：只有属性确实不存在时才走这里。
    """
    if name == "_CHUNKS":
        _ensure()
        return _IDX["chunks"]
    if name == "_DOC_TERMS":
        _ensure()
        return _IDX["terms"]
    raise AttributeError("module %r has no attribute %r" % (__name__, name))

_K1, _B = 1.5, 0.75


def _bm25(query_terms: List[str], doc_terms: List[str]) -> float:
    score = 0.0
    dl = len(doc_terms)
    if not dl:
        return 0.0
    _ensure()
    df, n, avgdl = _IDX["df"], _IDX["n"], _IDX["avgdl"]
    counts: Dict[str, int] = {}
    for t in doc_terms:
        counts[t] = counts.get(t, 0) + 1
    for t in query_terms:
        if t not in counts:
            continue
        idf = math.log(1 + (n - df.get(t, 0) + 0.5) / (df.get(t, 0) + 0.5))
        tf = counts[t]
        score += idf * (tf * (_K1 + 1)) / (tf + _K1 * (1 - _B + _B * dl / avgdl))
    return score


def retrieve(query: str, role: str, layer: Optional[str] = None,
             top: int = TOP_K, min_score: float = MIN_SCORE,
             allow_use_as: Optional[tuple] = None,
             allow_libs: Optional[tuple] = None,
             reviewed_only: bool = False) -> List[Dict[str, Any]]:
    """检索。返回按相关度排序的 chunk 列表，可能为空。

    role 过滤是**硬隔离**：即使某条 chunk 分数再高，role 不对就不出现。
    layer 过滤只对 A 库生效（提问范式按当前层取）。

    allow_use_as：只允许返回这些用途的 chunk。
    **这是 A/B 对比之后加的**（2026-11-01）：实测把图式（pattern_hint）
    和判定信号（hypothesis_candidate）一起喂进去，模型会开始想
    "这个人是什么图式"，而不是"我该问什么"——
    正是 docs/11 说的"检索到的内容只准用来造句，不准用来下结论"。
    默认不过滤（单测要能验全量），生产链路只允许造句类。
    """
    q_terms = _bigrams(query)
    top = max(0, min(TOP_K, int(top)))
    if not q_terms or top == 0:
        return []
    _ensure()
    scored = []
    for c, terms in zip(_IDX["chunks"], _IDX["terms"]):
        if role not in (c.get("role") or []):
            continue
        if allow_libs is not None and c.get("lib") not in allow_libs:
            continue
        if reviewed_only and c.get("review_status") != "approved":
            continue
        if allow_use_as is not None and c.get("use_as") not in allow_use_as:
            continue
        if layer and c["lib"] == "A" and c.get("layer") and c["layer"] != layer:
            continue
        s = _bm25(q_terms, terms)
        if s >= min_score:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:top]]


def retrieve_for_role(user_text: str, role: str, layer: Optional[str] = None) -> List[Dict[str, Any]]:
    """Production boundary: raw user relevance plus library, purpose, role and review gates.

    Layer keywords are deliberately excluded: they are workflow context, not user relevance.
    B remains available only to explicit offline audit via retrieve().
    """
    if role == "root":
        return []
    return retrieve(user_text, role, layer, allow_libs=("A", "C") if role == "trace" else ("C",),
                    allow_use_as=("question_hint", "boundary_signal"), reviewed_only=True)


def fallback_questions(role: str, layer: Optional[str] = None) -> str:
    """Generic workflow fallback, explicitly not a relevance hit and never counted in rag_hits."""
    if role != "trace":
        return ""
    questions = {
        "L0": "最近一次这样，发生了什么？", "L1": "那次具体做了什么？",
        "L2": "那件事发生前，周围是什么情况？", "L3": "当时你能注意到什么感受？说不清也可以。",
        "L4": "这句话当时就有，还是现在回头想到的？", "L5": "有没有相似情形，你的反应不同？",
    }
    q = questions.get(layer)
    return ("【通用备用问法·未检索到相关条目，不是本人的线索】已有材料不重问；只在合适时选用：" + q) if q else ""


def build_context_block(chunks: List[Dict[str, Any]]) -> str:
    """把检索结果拼成注入 system 的文本块。

    防泄漏闸：
      · 只输出 text 和中文标签，**不输出 id / lib / 内部枚举值**
      · 明确告诉模型这是"参考"，不是"用户说的"
      · 明确禁止把参考内容复述给用户
    """
    if not chunks:
        return ""
    lines = ["【检索到的参考（这是给你看的资料，不是用户说的话；"
             "不许把下面任何一条原样复述给用户）】"]
    seen = set()
    for c in chunks:
        label = USE_AS_LABEL.get(c.get("use_as"), "参考")
        if c["text"] in seen:
            continue
        seen.add(c["text"])
        lines.append("· [%s] %s" % (label, c["text"]))
    return "\n".join(lines)


def query_for(role: str, layer: Optional[str], user_text: str) -> str:
    """构造检索 query：用户原话 + 层语境词。

    为什么不是纯用户原话：用户说"我就是不太想说话"，
    按字面匹配命不中任何问法。加上层语境词（"场合 触发"）才能召回 L2 的问法。
    """
    layer_words = {
        "L1": "行为 具体做了什么",
        "L2": "触发情境 场合 什么时候",
        "L3": "情绪 什么感觉",
        "L4": "脑子里冒出来的话 念头",
        "L5": "规矩 意味着什么",
        "L6": "",
    }.get(layer or "", "")
    return (user_text or "") + " " + layer_words
