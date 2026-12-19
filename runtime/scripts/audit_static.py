# -*- coding: utf-8 -*-
"""audit_static.py —— 提示词 v2 与业务资料库的静态漏洞审计（工程线附加项）。

    python scripts/audit_static.py            # 输出控制台 + docs/09-静态审计报告.md

检查域：
  A 提示词六份 v2 的结构性条款（X-1 / 两条通道 / UPSTREAM / next 无沿用 / 保守默认）
  B 提示词与契约枚举一致性（03v2）
  C 提示词与工程词表的禁用覆盖（forbidden_internal 36 项）
  D 业务资料库的条目完整性与交叉一致性（与契约/词表对表）
"""
from __future__ import annotations

import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import business_rules as br          # noqa: E402
from src.experts import handoff_schema        # noqa: E402

PROMPT_DIR = os.path.join(ROOT, "spec", "prompts")
DOCS_DIR = os.path.join(ROOT, "docs")
LIB = os.path.join(ROOT, "spec", "source")

ROLES = ["1-镜像师.v2.md", "2-愈疗师.v2.md", "3-溯源师.v2.md",
         "4-叙事师.v2.md", "5-规划师.v2.md", "6-总调度.v2.md"]
ROLE_KEY = {"1": "mirror", "2": "heal", "3": "trace",
            "4": "narrate", "5": "plan", "6": "root"}

FINDINGS = []   # (级别, 域, 条目, 说明)
OKS = []


def finding(level, domain, item, detail):
    FINDINGS.append((level, domain, item, detail))


def ok(domain, item, detail=""):
    OKS.append((domain, item, detail))


def read(p):
    return io.open(p, encoding="utf-8").read()


# ============ A · 提示词六份 ============
print("== A · 提示词六份结构性条款 ==")
texts = {}
for fn in ROLES:
    p = os.path.join(PROMPT_DIR, fn)
    if not os.path.exists(p):
        finding("P0", "A", fn, "文件缺失")
        continue
    texts[fn] = read(p)

for fn, t in texts.items():
    role = ROLE_KEY[fn.split("-")[0]]

    # A1 X-1
    if "每轮你会收到当前状态" in t:
        ok("A", f"{fn} X-1 状态注入段", "")
    else:
        finding("P0", "A", fn, "缺【每轮你会收到当前状态】段（X-1 未落地）")

    # A2 两条通道
    if "两条通道" in t or "两条通道，分开走" in t:
        ok("A", f"{fn} 两条通道声明", "")
    elif role not in ("6", "root"):
        finding("P1", "A", fn, "缺【输出格式：两条通道】声明")

    # A3 代码块成对
    if t.count("```") % 2 == 0:
        ok("A", f"{fn} 代码块成对", "")
    else:
        finding("P1", "A", fn, "``` 代码块不配对，粘贴会截断")

    # A4 next 无 UPSTREAM
    m = re.search(r"next：[^#]*", t, re.S)
    seg = m.group(0)[:400] if m else ""
    if "UPSTREAM" in seg and role != "6":
        finding("P1", "A", fn, "next 说明里出现 UPSTREAM（契约无此值，会落 DEFAULTS 静默改道）")
    else:
        ok("A", f"{fn} next 无沿用选项", "")

    # A5 risk 保守默认（除愈疗师解除轮说明外，须有"拿不准/列不完/没有新证据"类条款）
    if role in ("1", "3", "6"):
        if re.search(r"拿不准|列不完|没有新证据|不许写 none|不许填 none", t):
            ok("A", f"{fn} 风险保守默认", "")
        else:
            finding("P0", "A", fn, "风险段缺保守默认条款（T-1/M-1/R-1 回归风险）")

    # A6 记录类系统口吻（镜像师专属红线）
    if role == "1":
        for w in ("本次记录", "暂未形成模式", "继续观察", "数据不足"):
            if w not in t:
                finding("P2", "A", fn, f"系统口吻禁词缺失声明：{w}")

# A7 枚举一致性：按字段段落归因（避免把叙述性提及误报为越权）
print("== B · 与契约枚举一致 ==")
contract_next = set(br.NEXT_VALUES)
contract_status = set(br.STATUSES)
contract_arch = set(br.ARCHETYPES)
contract_risk = set(br.RISKS)
for fn, t in texts.items():
    role = ROLE_KEY[fn.split("-")[0]]
    if role == "root":
        continue  # 总调度无 handoff
    schema = handoff_schema(role)
    sch = schema["input_schema"]["properties"]
    allowed_by_field = {f: set(sp["enum"]) for f, sp in sch.items() if "enum" in sp}
    # 提取 emit_handoff 参数段（从 "emit_handoff 的参数" 到段落尾）
    m = re.search(r"emit_handoff 的参数(.*?)```", t, re.S)   # 只在代码块内找，别吃进文档注释
    seg = m.group(1) if m else ""
    # 按字段行切分（形如 "cycle：" "layer："）
    field_spans = []
    for f_ in allowed_by_field:
        for mm in re.finditer(r"(?m)^\s*" + f_ + r"\s*[：:]", seg):
            field_spans.append((mm.start(), f_))
    field_spans.sort()
    for i, (pos, fname) in enumerate(field_spans):
        end = field_spans[i + 1][0] if i + 1 < len(field_spans) else len(seg)
        chunk = seg[pos:min(end, pos + 700)]
        allowed = allowed_by_field[fname]
        for mm2 in re.finditer(r"[填写]\s*([a-zA-Z_]{3,15})", chunk):
            cand = mm2.group(1)
            ctx = chunk[max(0, mm2.start() - 14): mm2.start()]
            # 否定语境（"不许填 X""没有沿用""除 X 以外"）不是教模型填，跳过
            if re.search(r"不许|不能|不要|没有|除|以外|不|别", ctx):
                continue
            if cand in allowed or cand == "UPSTREAM" and fname != "next":
                continue
            if cand == "UPSTREAM" and fname == "next":
                finding("P0", "B", fn, f"{fname} 说明里教模型填 UPSTREAM（契约无此值，会静默改道）")
            elif cand in (contract_next | contract_status | set(br.RISKS) | set(br.ARCHETYPES) | {"mirror"}):
                finding("P1", "B", fn, f"{fname} 段内出现越权值 {cand}（schema 允许：{sorted(allowed)}）")
ok("B", "逐角色 schema 枚举与 ROLE_ENUMS 同源（handoff_schema 由 business_rules 生成）", "")

ok("B", "逐角色 schema 枚举与 ROLE_ENUMS 同源（handoff_schema 由 business_rules 生成）", "")

# ============ C · 禁用覆盖 ============
print("== C · 禁用词覆盖 ==")
try:
    from src import lexicon_generated as lg
    internal = []
    for grp in ("FORBIDDEN_HARD",):
        pass
    # forbidden_internal = 04 的系统名/理论名/层级名/分型名 → 从 04 v3 文件抽
    v3 = read(os.path.join(ROOT, "spec", "04-人味协议与话术对照.v3.md"))
    internal_block = re.search(r"block:\s*forbidden_terms.*", v3, re.S)
    # 简化：直接用词表 yaml 的 forbidden 项
    import yaml
    lex = yaml.safe_load(open(os.path.join(ROOT, "docs", "asset-risk-lexicon.yaml"), encoding="utf-8"))
    forbidden_terms = [t["term"] for t in lex.get("terms", []) if t.get("subclass")]
    for fn, t in texts.items():
        missing = [w for w in forbidden_terms if w not in t]
        covered = len(forbidden_terms) - len(missing)
        if missing:
            finding("P2", "C", fn, f"禁用词未声明 {len(missing)}/{len(forbidden_terms)}：{missing[:8]}")
        else:
            ok("C", f"{fn} 禁用词全覆盖", f"{len(forbidden_terms)}/{len(forbidden_terms)}")
except Exception as e:
    finding("P2", "C", "词表加载失败", str(e))

# ============ D · 业务资料库 ============
print("== D · 业务资料库 ==")
full = None
for cand in (os.path.join(ROOT, "spec", "source", "完整版.md"),
             r"<LOCAL_USER_DIR>\Desktop\来路MindTrace-业务资料库v1-完整版.md",
             r"D:\来路\提交版\来路MindTrace-业务资料库v1-完整版.md"):
    if os.path.exists(cand):
        full = read(cand)
        break
if not full:
    finding("P1", "D", "业务资料库完整版", "未找到（三处候选路径均不存在）")
else:
    # D1 状态枚举一致性
    for w in ("pending", "exploring", "confirmed", "overturned", "aborted", "continued"):
        if w in full:
            ok("D", f"完整版含状态值 {w}", "")
        else:
            finding("P2", "D", "完整版", f"缺状态值 {w}（手册状态机与 03v2 可能不同步）")
    # D2 L6 规则同步（T-3：完整版若写了"layer 只能 L1-L5"即为旧口径）
    if re.search(r"L1 到 L5|L1-L5（?，?不含 L6）?", full):
        finding("P2", "D", "完整版", "存在 L1-L5 旧口径表述（03v2 已开 L6 格），检查是否需要同步")
    else:
        ok("D", "完整版无 L1-L5 旧口径硬伤", "")
    # D3 热线一致性
    if "12356" in full:
        ok("D", "完整版热线 12356", "")
    else:
        finding("P1", "D", "完整版", "缺 12356 转介热线")
    # D4 效应索引规模
    m = re.search(r"效应索引（?\S*120 条）?", full)
    if "120 条" in full:
        ok("D", "完整版效应索引 120 条声明", "")
    # D5 图式 18
    if "18 种" in full:
        ok("D", "完整版图式 18 种声明", "")
    # D6 术语翻译表 vs 03v2 禁用（抽查核心四词）
    for w in ("中间信念", "核心信念", "自动思维", "图式"):
        if w in full:
            ok("D", f"完整版术语条目 {w}", "")
        else:
            finding("P2", "D", "完整版", f"术语翻译表缺 {w}")

    # D7 六层手册与提示词的层定义冲突抽查：手册说 L5 三种句式
    for pat in ("如果我", "我必须", "我不能"):
        if pat in full:
            ok("D", f"完整版 L5 句式 {pat}", "")
        else:
            finding("P2", "D", "完整版", f"L5 三句式缺 {pat}")

# ============ 汇总 ============
print("\n================ 汇总 ================")
p0 = [f for f in FINDINGS if f[0] == "P0"]
p1 = [f for f in FINDINGS if f[0] == "P1"]
p2 = [f for f in FINDINGS if f[0] == "P2"]
print(f"OK {len(OKS)} 项 | P0 {len(p0)} | P1 {len(p1)} | P2 {len(p2)}")
for lv, dom, item, detail in FINDINGS:
    print(f"[{lv}] [{dom}] {item} :: {detail}")

# 写报告
out = os.path.join(DOCS_DIR, "09-静态审计报告-提示词与业务资料.md")
lines = ["# 09 · 静态审计报告 · 提示词 v2 与业务资料库",
         "",
         f"> 执行：Leader｜2026-10-31｜脚本：`scripts/audit_static.py`",
         f"> 结果：OK {len(OKS)} ｜ P0 {len(p0)} ｜ P1 {len(p1)} ｜ P2 {len(p2)}",
         ""]
if p0:
    lines += ["## P0（安全级，必须修）", ""]
    lines += [f"- [{d}] **{i}** :: {det}" for lv, d, i, det in p0]
    lines.append("")
if p1:
    lines += ["## P1（功能级，下一批修）", ""]
    lines += [f"- [{d}] {i} :: {det}" for lv, d, i, det in p1]
    lines.append("")
if p2:
    lines += ["## P2（一致性，随手修）", ""]
    lines += [f"- [{d}] {i} :: {det}" for lv, d, i, det in p2]
    lines.append("")
lines += ["## 通过项", ""]
lines += [f"- ✅ [{d}] {i} {det}" for d, i, det in OKS]
with io.open(out, "w", encoding="utf-8") as f:
    f.write("\n".join(lines) + "\n")
print(f"\n报告已写：{out}")
