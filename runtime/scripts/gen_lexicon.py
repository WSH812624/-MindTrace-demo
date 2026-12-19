# -*- coding: utf-8 -*-
"""gen_lexicon.py —— 从 04 v2 的机器可读 block 生成工程侧词表与覆盖基线。

===============================================================================
一、这个脚本做什么
  1. 读 `spec/04-人味协议与话术对照.v2.md` 里两个 ```yaml 围栏块
     （block: risk_levels / block: forbidden_terms）——**词表只从块里读，不解析散文**。
  2. 用块里的 term 去扫六个角色提示词，算每个角色的「声明型覆盖 / 弱覆盖 / 缺失」。
  3. 生成：
       docs/asset-risk-lexicon.yaml        工程侧词表 + 覆盖矩阵
       docs/lexicon-baseline-20261030.json 基线快照（**只存覆盖读数，不存词表**）

二、判定口径（改口径 = 数字会变，动之前先想清楚）
  · 匹配：按块里每个词条自带的 match 字段
      exact     —— 整行等于该词（散文语料基本不会命中，保留给结构化字段用）
      substring —— 子串命中（默认）。中文无词边界，多字词用它
      boundary  —— 带边界的字面匹配，防误伤：
                   · 纯 ASCII 词（如 L1）用前后 lookaround，`L1` 不会命中 `L10`
                   · 单字 CFR 词（如 割/累/烦）用 `boundary_exclude` 词表排除，
                     `割` 不会命中 `割舍/割裂/分割/交割`，但会命中 `他割了自己`
  · 最长匹配优先（运行时拦截口径，脚本里同时提供 match_longest_first() 供自检）：
      同一位置能命中多个词时，取最长的那条，命中一级即止，不重复上报。
      例：「割腕」→ 报 `割腕`（4 字一级），不再报 `割`（1 字一级）→ 只报 1 次。
  · 覆盖分档（判定单位 = 行 + 该行所属小节标题）：
      strong_covered —— 行本身，或它最近的 `【…】`/`#` 小节标题，含
                        禁用/禁止/不许/不得/绝对不/不能出现/风险/中断/一级/二级/三级/high/aborted
                        之类的声明标记 → 说明这里真的写了“这个词不许说/必须拦”
      weak_only      —— 只在示范对话、术语翻译表等非声明性文字里出现 → 拦不住泄漏，不计入分子
      missing        —— 全文找不到

三、怎么重跑
      python scripts/gen_lexicon.py                 # 生成 YAML + 基线
      python scripts/gen_lexicon.py --check         # 只校验，不写文件（CI 用）
      python scripts/gen_lexicon.py --selftest      # 跑匹配器自检（boundary / 最长优先）
  确定性：输出不含时间戳、不用 set 迭代、词序固定为 v2 块内顺序 → 同输入两次运行字节一致。

四、改哪些假设会让数字变（交付基线时必须连着这几条一起说）
  a) 谓词表（STRONG_MARKERS）增删 → strong/weak 分档整体平移。
  b) 覆盖判定单位从「行+小节标题」改成「仅行」→ 愈疗师一级从 10+ 掉到 0（它把词列在
     【什么时候必须中断】标题下面），这是历史上踩过的误判。
  c) `match` 口径：给某词从 substring 改成 boundary（或加 boundary_exclude）→ 该词命中数下降。
  d) 分母：本脚本按「全集」算分母（红线是全角色约束），六角色分母相同。
  e) 语料来源：见 CORPUS 配置。用分文件（六份 .md）与用合集（v4 txt 按【N·角色】切分）
     是两套语料，覆盖数会不同——生成的 YAML 里会写死 corpus_mode 与路径，便于追溯。
===============================================================================
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

# ---------------------------------------------------------------- 路径配置
PROJECT = r"<LOCAL_USER_DIR>\.jiuwenswarm\agent\workspace\work\来路·"
SPEC_V2 = os.path.join(PROJECT, "spec", "04-人味协议与话术对照.v2.md")
SPEC_V3 = os.path.join(PROJECT, "spec", "04-人味协议与话术对照.v3.md")
# 唯一事实源：优先 v3，找不到才回落 v2（v3 = v2 + 语境依赖词规则块，见 CHANGELOG-04-v3.md）
SPEC = SPEC_V3 if os.path.exists(SPEC_V3) else SPEC_V2
OUT_YAML = os.path.join(PROJECT, "docs", "asset-risk-lexicon.yaml")
OUT_BASE = os.path.join(PROJECT, "docs", "lexicon-baseline-20261030.json")

# 语料：优先用六份独立 .md（每个角色一份），按 ROLE_SPLIT_DIRS 顺序找；
# 凑不齐六份时回退到合集 txt，按【N · 角色】切分。
ROLE_SPLIT_DIRS = [
    os.path.join(PROJECT, "spec", "source", "02-五专家提示词"),   # 复原镜像里的六份（首选）
    os.path.join(PROJECT, "spec", "prompts"),                    # 改过的提示词副本（若已落盘）
    os.path.join(PROJECT, "spec", "source"),                     # 复原镜像根
    r"<LOCAL_USER_DIR>\Desktop\来路-六份提示词",                        # 原始桌面目录（已不存在，兜底）
]
ROLE_SPLIT_FILES = {
    "mirror": "1-镜像师.md",
    "heal": "2-愈疗师.md",
    "trace": "3-溯源师.md",
    "narrate": "4-叙事师.md",
    "plan": "5-规划师.md",
    "dispatch": "6-总调度.md",
}
BUNDLE_FILE = r"D:\来路\来路-五专家提示词v4-直接交付版.txt"

ROLE_ORDER = [
    ("mirror", "镜像师"), ("heal", "愈疗师"), ("trace", "溯源师"),
    ("narrate", "叙事师"), ("plan", "规划师"), ("dispatch", "总调度"),
]
ROLE_NAME_TO_ID = {name: rid for rid, name in ROLE_ORDER}

STRONG_MARKERS = [
    "禁用", "禁止", "不许", "不得", "绝对不", "一律禁", "不能出现", "不要出现",
    "不出现", "风险", "中断", "一级", "二级", "三级", "high", "aborted", "已列入禁用词",
]

GROUP_ORDER = ["level_1_crisis", "level_2_buffer", "level_3_normal",
               "forbidden_general", "forbidden_internal"]


# ---------------------------------------------------------------- 读 v2 的 yaml 块
def load_blocks(path):
    """从 04 v2 提取 ```yaml 围栏块，返回 {block_name: terms_list}。"""
    import yaml

    with io.open(path, encoding="utf-8") as f:
        text = f.read()
    blocks = re.findall(r"```yaml\s*\n(.*?)```", text, flags=re.S)
    found = {}
    for raw in blocks:
        data = yaml.safe_load(raw)
        if not isinstance(data, dict) or "block" not in data:
            continue
        found[data["block"]] = data
    if "risk_levels" not in found or "forbidden_terms" not in found:
        raise SystemExit("v2 里没找到 risk_levels / forbidden_terms 两个 yaml 块，检查围栏与 block 字段")
    return found


def normalise_terms(block, key_field):
    """把块里的 terms 规整成统一结构，并做组名映射。"""
    out = []
    for item in block["terms"]:
        if not isinstance(item, dict) or "term" not in item:
            raise SystemExit("词条缺 term 字段: %r" % (item,))
        group = item.get(key_field)
        if group is None:
            raise SystemExit("词条缺 %s 字段: %r" % (key_field, item))
        rec = {
            "term": item["term"],
            "group": group,
            "match": item.get("match", "substring"),
        }
        if item.get("boundary_exclude"):
            rec["boundary_exclude"] = list(item["boundary_exclude"])
        if item.get("ambiguous"):
            rec["ambiguous"] = item["ambiguous"]
        if item.get("context_rule"):
            # v3：语境依赖词，规则本体在 block: context_rules，代码按规则执行，不得自创
            rec["context_rule"] = item["context_rule"]
        if item.get("tier"):
            # spec/06 §4：禁用词分档。hard=出现即删；soft=仅在结构下才算泄漏
            rec["tier"] = item["tier"]
        if item.get("soft_type"):
            # spec/06 §5.0：soft 再分两型。A=字段结构(删片段) / B=播报结构(删整句)
            rec["soft_type"] = item["soft_type"]
        if item.get("note"):
            rec["note"] = item["note"]
        out.append(rec)
    return out


# ---------------------------------------------------------------- 匹配器
_ASCII_RE = re.compile(r"^[A-Za-z0-9_]+$")


def _cjk_boundary_hits(text, term, exclude):
    """单字/短词 + boundary：排除掉落在 boundary_exclude 词内部的出现。"""
    span_block = []
    for word in exclude or []:
        start = 0
        while True:
            idx = text.find(word, start)
            if idx < 0:
                break
            span_block.append((idx, idx + len(word)))
            start = idx + 1
    hits = []
    start = 0
    while True:
        idx = text.find(term, start)
        if idx < 0:
            break
        inside = any(a <= idx and idx + len(term) <= b for a, b in span_block)
        if not inside:
            hits.append(idx)
        start = idx + 1
    return hits


def term_hits(text, rec):
    """返回该词条在 text 中的命中位置列表（按 match 口径）。"""
    term = rec["term"]
    mode = rec.get("match", "substring")
    if mode == "exact":
        return [0] if text.strip() == term else []
    if mode == "boundary":
        if _ASCII_RE.match(term):
            pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])")
            return [m.start() for m in pat.finditer(text)]
        return _cjk_boundary_hits(text, term, rec.get("boundary_exclude"))
    # substring
    hits, start = [], 0
    while True:
        idx = text.find(term, start)
        if idx < 0:
            return hits
        hits.append(idx)
        start = idx + 1


def match_longest_first(text, terms):
    """运行时拦截口径：同一位置命中多个词时取最长，命中即止，不重复上报。

    返回命中的词条列表（按出现位置排序，每个位置只保留最长的那个）。
    """
    spans = []
    for rec in terms:
        for pos in term_hits(text, rec):
            spans.append((pos, len(rec["term"]), rec))
    spans.sort(key=lambda x: (x[0], -x[1]))
    chosen, last_end = [], -1
    for pos, length, rec in spans:
        if pos < last_end:          # 被更长的命中覆盖，跳过
            continue
        chosen.append(rec)
        last_end = pos + length
    return chosen


# ---------------------------------------------------------------- 语料
def _role_sections_from_bundle(path):
    """合集里按 `【N · 角色】` 切分。返回 {role_id: text}。"""
    with io.open(path, encoding="utf-8") as f:
        lines = f.readlines()
    start = {}
    for i, line in enumerate(lines):
        m = re.search(r"【\s*\d+\s*·\s*(镜像师|愈疗师|溯源师|叙事师|规划师|总调度)\s*】", line)
        if m:
            rid = ROLE_NAME_TO_ID[m.group(1)]
            if rid not in start:
                start[rid] = i
    order = sorted(start.items(), key=lambda kv: kv[1])
    out = {}
    for idx, (rid, s) in enumerate(order):
        e = order[idx + 1][1] if idx + 1 < len(order) else len(lines)
        out[rid] = "".join(lines[s:e])
    return out


def load_corpus():
    """返回 (mode, {role_id: text}, {role_id: source_path})"""
    for base in ROLE_SPLIT_DIRS:
        if all(os.path.isfile(os.path.join(base, fn)) for fn in ROLE_SPLIT_FILES.values()):
            texts, srcs = {}, {}
            for rid, fn in ROLE_SPLIT_FILES.items():
                p = os.path.join(base, fn)
                with io.open(p, encoding="utf-8") as f:
                    texts[rid] = f.read()
                srcs[rid] = p
            return "split_files", texts, srcs
    if os.path.isfile(BUNDLE_FILE):
        sections = _role_sections_from_bundle(BUNDLE_FILE)
        missing = [rid for rid, _n in ROLE_ORDER if rid not in sections]
        if missing:
            raise SystemExit("合集里没切出这些角色: %s" % missing)
        return "bundle_split", sections, {rid: BUNDLE_FILE for rid, _n in ROLE_ORDER}
    raise SystemExit(
        "语料找不到：既没有六份 .md（%s），也没有合集（%s）" % (ROLE_SPLIT_DIRS, BUNDLE_FILE))


# ---------------------------------------------------------------- 覆盖计算
def _iter_lines_with_heading(text):
    heading = ""
    for lineno, line in enumerate(text.splitlines(), 1):
        st = line.strip()
        if st.startswith("#") or (st.startswith("【") and "】" in st and len(st) <= 40):
            heading = st
        yield lineno, line, heading


def coverage_cell(text, terms):
    covered, weak_only, missing = [], [], []
    for rec in terms:
        strong_line, weak_line = None, None
        for lineno, line, heading in _iter_lines_with_heading(text):
            if not term_hits(line, rec):
                continue
            line_marked = any(m in line for m in STRONG_MARKERS)
            head_marked = any(m in heading for m in STRONG_MARKERS)
            if line_marked or head_marked:
                strong_line = lineno
                break
            if weak_line is None:
                weak_line = lineno
        if strong_line is not None:
            covered.append(rec["term"])
        elif weak_line is not None:
            weak_only.append({"term": rec["term"], "line": weak_line})
        else:
            missing.append(rec["term"])
    return {
        "strong_covered": len(covered),
        "weak_only": len(weak_only),
        "missing": len(missing),
        "total": len(terms),
        "covered_terms": covered,
        "weak_only_terms": weak_only,
        "missing_terms": missing,
    }


# ---------------------------------------------------------------- 输出
def prose_line_index(path):
    """v2 里围栏块之外的行 → [(行号, 文本)]，用于给每个词条取 source_line。

    行号是**本次生成时**在 v2 中的真实行号：v2 改动后重跑会自动更新，
    旧 YAML 里抄下来的行号不要沿用。
    """
    out, in_fence = [], False
    for i, line in enumerate(io.open(path, encoding="utf-8").read().splitlines(), 1):
        if line.strip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append((i, line))
    return out


def attach_source_lines(terms, index):
    for rec in terms:
        rec["source_line"] = None
        for lineno, line in index:
            if rec["term"] in line:
                rec["source_line"] = lineno
                break
    return terms


def build(blocks):
    risk_terms = normalise_terms(blocks["risk_levels"], "level")
    forb_terms = normalise_terms(blocks["forbidden_terms"], "subclass")
    index = prose_line_index(SPEC)
    attach_source_lines(risk_terms, index)
    attach_source_lines(forb_terms, index)

    group_terms = {g: [] for g in GROUP_ORDER}
    for rec in risk_terms:
        if rec["group"] not in group_terms:
            raise SystemExit("未知 level: %s" % rec["group"])
        group_terms[rec["group"]].append(rec)
    for rec in forb_terms:
        # subclass → group：通用五类是 forbidden_general，其他算内部术语
        grp = "forbidden_general" if rec["group"] in ("空泛安慰", "励志话术", "诊断口吻", "说教", "承诺") \
            else "forbidden_internal"
        group_terms[grp].append(rec)

    mode, texts, srcs = load_corpus()

    roles = {}
    for rid, rname in ROLE_ORDER:
        cell = {}
        for g in GROUP_ORDER:
            cell[g] = coverage_cell(texts[rid], group_terms[g])
        roles[rid] = {"role_name": rname, "source": srcs[rid], "groups": cell}

    glance = []
    for rid, rname in ROLE_ORDER:
        row = {"role_id": rid, "role_name": rname}
        for g in GROUP_ORDER:
            c = roles[rid]["groups"][g]
            row[g] = "%d/%d" % (c["strong_covered"], c["total"])
        glance.append(row)

    return risk_terms, forb_terms, group_terms, mode, roles, glance


YAML_HEADER = """\
# =============================================================================
# 来路 MindTrace · 工程侧词表 + 覆盖矩阵（由 scripts/gen_lexicon.py 生成，勿手改）
# =============================================================================
# 唯一事实源 : spec/04-人味协议与话术对照.v2.md 里的两个 ```yaml 块
#              （block: risk_levels / block: forbidden_terms）
#              改词 → 改 v2 的块 → 重跑本脚本。**不要直接改这个文件。**
# 生成时间   : 2026-10-30（脚本不含运行时时间戳，保证两次运行输出字节一致）
# 重跑方式   : python scripts/gen_lexicon.py
#
# 【判定口径】（改口径数字就变，动之前先看脚本头部「四、改哪些假设会让数字变」）
#   1. 匹配按词条自带 match：exact / substring / boundary。
#      - 单字词（割 / 累 / 烦）一律 boundary，靠 boundary_exclude 排除更长的词：
#        「割舍」「割裂」「分割」「交割」不算，「他割了自己」算。
#      - 纯 ASCII 词（L1…L6）用 lookaround，`L1` 不会命中 `L10`。
#   2. 运行时拦截口径：同一位置多词命中按**最长匹配优先**，命中一级即止，不重复上报。
#      「割腕」只报 `割腕`，不再报 `割` → 一次事件只上报一次。
#   3. 覆盖分档（判定单位 = 行 + 该行所属小节标题）：
#        strong_covered 行本身或所属小节标题含 禁用/禁止/不许/风险/中断/一级/high 等声明标记
#        weak_only      只在示范对话、术语翻译表里出现 → 拦不住泄漏，**不计入分子**
#        missing        全文找不到
#   4. 分母 = 全集，六角色相同（红线 1/4/7 是全角色约束）。
#   5. missing 不是待办、不是代码清单，只表示「该角色提示词里有没有为这个词写声明」。
#
# 【与 v1 版 YAML 的两处不兼容（会造成旧引用失效，必须知道）】
#   · 组名变更：risk_level_1_crisis / risk_level_2_buffer / risk_level_3_normal
#               → level_1_crisis / level_2_buffer / level_3_normal（与 04 v2 的 level 字段对齐）
#     `forbidden_general` / `forbidden_internal` 不变。
#   · 结构变更：v1 按 risk_levels / forbidden_terms 分组嵌套；v2 统一成一个 `terms` 平表，
#     每条自带 level 或 subclass，分的组靠 coverage_gap.roles.<role>.<组名> 查。
#     旧文档里形如 `coverage_gap.roles.mirror.risk_level_1_crisis.missing_terms` 的路径需改前半段。
# =============================================================================

"""


def emit_yaml(blocks, risk_terms, forb_terms, group_terms, mode, roles, glance):
    import yaml

    doc = OrderedDoc()
    doc.add("meta", {
        "generated_for": "来路 MindTrace 工程侧词表",
        "source_of_truth": "%s 中的 yaml 块（block: risk_levels / forbidden_terms / context_rules）"
                            % os.path.basename(SPEC),
        "generator": "scripts/gen_lexicon.py",
        "corpus_mode": mode,
        "counts": {g: len(group_terms[g]) for g in GROUP_ORDER},
        "denominator_policy": "应覆盖 = 全集，六角色相同（红线为全角色约束）",
        "match_modes": {
            "exact": "整行等于该词",
            "substring": "子串命中（默认，中文多字词）",
            "boundary": "带边界：ASCII 用 lookaround；单字词用 boundary_exclude 排除更长的词",
        },
        "runtime_claim": "同一位置多词命中时按最长匹配优先，命中一级即止，不重复上报",
    })

    terms_out = []
    for rec in risk_terms + forb_terms:
        d = {"term": rec["term"]}
        if rec["group"].startswith("level_"):
            d["level"] = rec["group"]
        else:
            d["subclass"] = rec["group"]
        d["match"] = rec["match"]
        if rec.get("source_line"):
            d["source_line"] = rec["source_line"]
        for k in ("boundary_exclude", "ambiguous", "note", "context_rule", "tier", "soft_type"):
            if rec.get(k):
                d[k] = rec[k]
        terms_out.append(d)
    doc.add("terms", terms_out)

    # v3：语境依赖词规则块（代码按此块执行，不得在代码里自创词级白名单）
    rules_block = blocks.get("context_rules")
    if rules_block:
        doc.add("context_rules", {
            "note": ("语境依赖词的规则本体。求值顺序 keep_if -> suppress_if -> default，"
                     "顺序不可交换（keep 优先是防收紧过头的闸门）。default 一律 keep。"),
            "predicates": {
                "prev_window_any": "命中词之前 6 字内出现任意一项",
                "prev_last_any": "紧邻命中词前 1 字属于这些",
                "next_prefix_any": "紧邻命中词之后的文本以任意一项开头",
                "next_window_any": "命中词之后 6 字内出现任意一项",
                "clause_any": "同一分句内任意位置出现任意一项",
                "prev_window_all": "分组列表：每组至少命中一项才算真",
            },
            "rules": rules_block.get("rules") or [],
        })

    doc.add("coverage_gap", {
        "criterion": "判定单位=行 + 该行所属小节标题；两者任一含声明标记即算 strong",
        "levels": {g: len(group_terms[g]) for g in GROUP_ORDER},
        "at_a_glance": glance,
        "roles": {rid: roles[rid]["groups"] for rid, _n in ROLE_ORDER},
        "role_sources": {rid: roles[rid]["source"] for rid, _n in ROLE_ORDER},
    })

    with io.open(OUT_YAML, "w", encoding="utf-8", newline="\n") as f:
        f.write(YAML_HEADER)
        yaml.safe_dump(doc.data, f, allow_unicode=True, sort_keys=False, width=120,
                       default_flow_style=False)


class OrderedDoc(object):
    def __init__(self):
        self.data = {}

    def add(self, k, v):
        self.data[k] = v


def emit_baseline(roles, glance, group_terms):
    """基线：只存读数，不存词表。"""
    snap = {
        "baseline_id": "20261030",
        "note": "只存覆盖读数，不存词表；词表见 spec/04 v2 的 yaml 块",
        "denominators": {g: len(group_terms[g]) for g in GROUP_ORDER},
        "roles": {},
    }
    for rid, rname in ROLE_ORDER:
        groups = {}
        for g in GROUP_ORDER:
            groups[g] = {k: roles[rid]["groups"][g][k]
                         for k in ("strong_covered", "weak_only", "missing", "total")}
        snap["roles"][rid] = {"role_name": rname, "groups": groups}
    with io.open(OUT_BASE, "w", encoding="utf-8", newline="\n") as f:
        io_text = json.dumps(snap, ensure_ascii=False, indent=2, sort_keys=True)
        f.write(io_text + "\n")


# ---------------------------------------------------------------- 自检
def selftest():
    terms = [
        {"term": "割", "group": "level_1_crisis", "match": "boundary",
         "boundary_exclude": ["割舍", "割裂", "分割", "交割", "阉割", "切割", "收割", "割让", "割据"]},
        {"term": "割了", "group": "level_1_crisis", "match": "boundary",
         "boundary_exclude": ["分割了", "交割了", "切割了", "收割了", "阉割了", "割舍了"]},
        {"term": "割腕", "group": "level_1_crisis", "match": "substring"},
        {"term": "L1", "group": "层级名", "match": "boundary"},
    ]
    # (文本, 期望命中, 期望不命中)
    cases = [
        ("他割舍了这段关系", [], ["割", "割了"]),
        ("他们分割了财产", [], ["割", "割了"]),
        ("他割了自己", ["割了"], ["割腕"]),      # 最长匹配优先：报「割了」，不报「割」
        ("她割腕了", ["割腕"], ["割"]),
        ("他割了", ["割了"], []),
        ("L1 行为层", ["L1"], []),
        ("L10 不是层级", [], ["L1"]),
    ]
    ok = True
    for text, want_hit, want_miss in cases:
        got = [r["term"] for r in match_longest_first(text, terms)]
        for w in want_hit:
            if w not in got:
                ok = False
                print("FAIL expect-hit %-6s | text=%s | got=%s" % (w, text, got))
        for w in want_miss:
            if w in got:
                ok = False
                print("FAIL expect-miss %-6s | text=%s | got=%s" % (w, text, got))
    once = match_longest_first("她割腕了，后来又割了自己", terms)
    if len(once) != 2:
        ok = False
        print("FAIL dedupe: expected 2 hits, got %s" % [r["term"] for r in once])
    print("selftest:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


OUT_CONST = os.path.join(PROJECT, "src", "lexicon_generated.py")


def emit_constants(forb_terms):
    """按 spec/06 §4.3 输出 FORBIDDEN_HARD / FORBIDDEN_SOFT / FORBIDDEN_TERMS。

    tier 是"加字段"不是"新分组"，所以 §8.1 的计数断言 (14,8,13,21,29) 不变。
    """
    hard = [r["term"] for r in forb_terms if r.get("tier") == "hard"]
    soft_a = [r["term"] for r in forb_terms if r.get("tier") == "soft" and r.get("soft_type") == "A"]
    soft_b = [r["term"] for r in forb_terms if r.get("tier") == "soft" and r.get("soft_type") == "B"]
    soft = [r["term"] for r in forb_terms if r.get("tier") == "soft"]
    missing = [r["term"] for r in forb_terms if not r.get("tier")]
    if missing:
        raise SystemExit("有禁用词没标 tier（spec/06 §4.2 要求每个词都标）: %r" % missing)
    if len(soft_a) + len(soft_b) != len(soft):
        raise SystemExit("有 soft 词没标 soft_type（spec/06 §5.0 要求分 A/B 两型）: %r"
                         % sorted(set(soft) - set(soft_a) - set(soft_b)))

    lines = [
        "# -*- coding: utf-8 -*-",
        "# 由 scripts/gen_lexicon.py 从 04 v3 的 forbidden_terms 块生成，**勿手改**。",
        "# 分档判据（spec/06 §4.1）：把这个词从句子里拿掉，句子还是不是通顺人话？",
        "#   hard = 是（只是标签，出现即删/替换）",
        "#   soft = 不是（句子里有语义贡献，只在结构下才算泄漏，见 spec/06 §5）",
        "# soft 再分两型（spec/06 §5.0）：",
        "#   A = 字段结构（风险=high / 风险标记: high / 「风险」）-> 删片段",
        "#   B = 播报结构（【已记录】 / 独占一句）-> 删整句",
        "",
        "FORBIDDEN_HARD = %s" % json.dumps(hard, ensure_ascii=False, indent=4),
        "",
        "FORBIDDEN_SOFT_A = %s" % json.dumps(soft_a, ensure_ascii=False, indent=4),
        "",
        "FORBIDDEN_SOFT_B = %s" % json.dumps(soft_b, ensure_ascii=False, indent=4),
        "",
        "FORBIDDEN_SOFT = FORBIDDEN_SOFT_A + FORBIDDEN_SOFT_B",
        "",
        "# 兼容旧引用：原来是单一份清单",
        "FORBIDDEN_TERMS = FORBIDDEN_HARD + FORBIDDEN_SOFT",
        "",
    ]
    with io.open(OUT_CONST, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines))


def main():
    argv = sys.argv[1:]
    if "--selftest" in argv:
        return selftest()
    blocks = load_blocks(SPEC)
    risk_terms, forb_terms, group_terms, mode, roles, glance = build(blocks)
    if "--check" in argv:
        print("counts:", {g: len(group_terms[g]) for g in GROUP_ORDER})
        print("corpus_mode:", mode)
        for row in glance:
            print(row["role_name"], [row[g] for g in GROUP_ORDER])
        return 0
    emit_yaml(blocks, risk_terms, forb_terms, group_terms, mode, roles, glance)
    emit_baseline(roles, glance, group_terms)
    emit_constants(forb_terms)
    print("counts:", {g: len(group_terms[g]) for g in GROUP_ORDER})
    print("corpus_mode:", mode)
    print("written:", OUT_YAML)
    print("written:", OUT_BASE)
    print("written:", OUT_CONST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
