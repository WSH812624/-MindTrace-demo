"""业务常量（唯一事实源）。

为什么单独一个模块：`output_rewrite` 是**通用改写器**，它的价值就在于"不认识任何业务词"。
把触发词焊进通用组件，等于让下一个角色（溯源师用另一套触发词时）只能复制一份。

判据（谁被执行 + 谁能被自动校验）：这两张表没有生成器，所以源在代码；
但"源在代码"应落在**业务常量**里，而不是通用组件里。
03 契约只保留语义要求，不留字面值；测试必须 import 本模块，不许自带副本。
"""

# 状态一致性（03 §4.2.2）：中断维持轮里，回复若出现"可以继续"类表述，需要按状态改写。
CONTINUE_MARKERS = ("可以继续", "我们接着", "回到刚才", "继续说", "继续吧", "接着来")

# 锚点：只有同分句同时命中 marker 与锚点，才算「承诺回去接着溯源」。
#
# 层号的合法写法是**封闭集合**：指代式（那一层/这一层）、中文数字 1–10、`第N层`、层号缩写 L1–L6。
# 这个枚举是"收窄引入盲区"事故的产物：把裸「层」收窄成"第<数字>层"之后，「第四层」不再命中，
# 而「我们接着看第四层吧」正是最常见的承诺恢复写法。**收窄可以，但必须先把合法写法列全。**
# 另外不要加回裸「层」——「盖好那层被子」会被误伤（那次的教训）。
RESUME_ANCHORS = (
    "那一层", "这一层", "第N层",
    "第一层", "第二层", "第三层", "第四层", "第五层",
    "第六层", "第七层", "第八层", "第九层", "第十层",
    "L1", "L2", "L3", "L4", "L5", "L6",
    "溯源", "刚才说到",
)

# 交给 output_rewrite.replace_clause_hits 的 markers：
# 平铺项之间「或」，元组项是「或组」、与其它项之间「与」——这里表达"marker 与 锚点 必须同分句"。
CONTINUE_MARKERS_AND_ANCHORS = [*CONTINUE_MARKERS, RESUME_ANCHORS]

# =============================================================================
# 五专家 v2（2026-10-31）工程常量。
# 依据：spec/prompts/1..6-*.v2.md + spec/03-数据结构与接口协议.v2.md（冻结点）
#       + spec/预判清单-其余五角色.md（T-1/T-2/T-3/M-3/P-2/P-3/R-2/R-3/X-1 落地点）
# =============================================================================

# ---- 角色 id 与提示词文件（v2）------------------------------------------------
EXPERT_IDS = ("mirror", "heal", "trace", "narrate", "plan")
ROOT_ID = "root"

PROMPT_FILES = {
    "mirror": "spec/prompts/1-镜像师.v2.md",
    "heal":   "spec/prompts/2-愈疗师.v2.md",
    "trace":  "spec/prompts/3-溯源师.v2.md",
    "narrate": "spec/prompts/4-叙事师.v2.md",
    "plan":   "spec/prompts/5-规划师.v2.md",
    "root":   "spec/prompts/6-总调度.v2.md",
}

# ---- 层游标（03 §3.5 + T-3：L6 开格，唯一入口是用户自己说出核心判断）----------
LAYERS = ("L0", "L1", "L2", "L3", "L4", "L5", "L6")
MIRROR_LAYER = "L0"
CYCLE_FIRST = "c1"

# ---- 状态与风险枚举（03 §3；与各专家收窄 schema 的并集一致）-------------------
# 【2026-10-31 审查整改 A-01/B-03】status 的语义按「它回答哪个问题」分两个族：
#   层族（回答"这一层推进到哪"）：pending / exploring / confirmed / overturned
#   会话族（回答"整条链路还能不能往下走"）：
#     paused   二级风险：trace 暂停下钻，mirror 可继续记录，可恢复（不锁定会话）
#     aborted  一级危机：整条链路终止，只有愈疗师能解除
#     continued 已解除，交回溯源
# 原实现把二级也写 aborted，导致「暂停」与「终止」在状态层无法区分，
# 叠加「aborted 一律交愈疗师」的路由后，二级用户被锁死在 heal 链、无法回 mirror。
STATUSES = ("pending", "exploring", "confirmed", "overturned",
            "paused", "aborted", "continued")
LAYER_STATUSES = ("pending", "exploring", "confirmed", "overturned")
SESSION_STATUSES = ("paused", "aborted", "continued")
RISKS = ("high", "low", "none")
# C-04：允许"多因素并存"，不逼模型在证据不足时二选一（审查报告要求提供不确定出口）
ARCHETYPES = ("undecided", "experience", "need", "avoidance", "habit", "preference", "mixed")
NEXT_VALUES = ("mirror", "heal", "trace", "narrate", "plan", "end")

# UPSTREAM 只允许出现在这四个字段；next 没有"沿用"（预判清单 §6 跨角色洗白口）。
UPSTREAM = "UPSTREAM"
UPSTREAM_FIELDS = ("layer", "status", "archetype", "risk")

# 每个角色「自己有权写」的字段取值（收窄 schema 的依据，越权值在 schema 层就不存在）。
# 判定者（trace）的 none/五型/overturned 都是显式动作；继承者（heal/mirror/narrate/plan）
# 除愈疗师解除轮（continued+none）外一律 UPSTREAM。
ROLE_ENUMS = {
    "mirror": {
        "layer": (MIRROR_LAYER,),
        # A-01：二级暂停期间允许纯记录（paused 不改，写 UPSTREAM 即可）；
        # 镜像师自己不开暂停也不解除，会话族状态一律不碰。
        "status": (UPSTREAM,),
        "archetype": (UPSTREAM,),
        "risk": (UPSTREAM, "high", "low"),   # 二级表达的识别权（A-02：命中要分级，不是一律 high）
        "next": ("trace", "heal", "end"),   # M-3：没有 mirror 这个选项
    },
    "heal": {
        "layer": (UPSTREAM,),
        # A-01：heal 能把会话置 paused（二级暂停）或 aborted（一级终止），或 continued（解除）
        "status": (UPSTREAM, "paused", "aborted", "continued"),
        "archetype": (UPSTREAM,),
        # A-03：解除轮写 low 而不是 none——"当轮没扫到一级表达"只能支撑"降一级警惕"，
        # 不能支撑"确认无风险"。none 从此只由溯源师在拿到显式排除依据时才写。
        "risk": (UPSTREAM, "high", "low", "none"),
        # 审计发现：v2.3 提示词写"中断期间填 heal"，但早期测试 schema 只给 trace/end，
        # 模型一填就被拒。中断维持轮的下一站确实应该是自己（heal）。
        "next": ("heal", "trace", "end"),
    },
    "trace": {
        "layer": ("L1", "L2", "L3", "L4", "L5", "L6", UPSTREAM),
        # A-02：命中风险先分级——二级写 paused（暂停但不终止），一级写 aborted
        "status": ("pending", "confirmed", "overturned", "paused", "aborted", UPSTREAM),
        "archetype": ARCHETYPES + (UPSTREAM,),   # T-2：undecided 仅"首次从未判定"
        "risk": ("high", "low", "none", UPSTREAM),  # T-1 三分法
        "next": ("trace", "heal", "narrate", "plan"),
    },
    "narrate": {
        "layer": (UPSTREAM,),
        "status": (UPSTREAM,),               # N-1：不碰流程状态
        "archetype": (UPSTREAM,),
        "risk": (UPSTREAM,),
        "next": ("plan", "trace"),           # N-2：无默认
    },
    "plan": {
        "layer": (UPSTREAM,),                # 旧版硬写 L5 是洗白
        "status": ("overturned", UPSTREAM),  # P-1：仅回流无效
        "archetype": (UPSTREAM,),
        "risk": (UPSTREAM,),
        "next": ("end", "trace"),            # P-2：出实验→end；两种退回→trace
    },
}

# ---- 风险降档守卫（T-1 工程侧兜底）-------------------------------------------
# 旧值 high/low → 新值更低时，必须带 evidence（显式排除判定的依据），否则拒绝降档并记事件。
RISK_ORDER = {"high": 2, "low": 1, "none": 0}

# ---- 回流重判（P-3 断环的工程侧标记）-----------------------------------------
# 规划师退回时 evidence 里带怀疑点；溯源师重判结论未变 → next=plan 直回。
REWORK_MARKER = "rework"

# ---- 事件 reason（risk_events[] 的封闭集合）----------------------------------
EVENT_REASONS = (
    "intercept_crisis",     # 入口一级命中
    "resume_refused",       # 愈疗师挡回（resume_asked 的来源）
    "resume_unlocked",      # 愈疗师解除
    "risk_downgrade_blocked",  # 降档缺依据被拒
    "rework_requested",     # 规划师退回重判
    "safe_default",         # 兜底安全侧
    "evidence_normalized",  # evidence 非精确子串被回填
    "pause_set",            # A-01 二级暂停（与 aborted 区分）
    "pause_lifted",         # A-01 二级解除
    "state_unavailable",    # B-01 状态读取失败（统一降级留痕）
    "user_switch",          # B-06 用户明确换话题/暂停/结束/重开
    "evidence_origin",      # C-06 非原话证据（事后回忆/选项辅助）的来源标记
    # 入口语境降级：一级词字面命中，但句子带引用/转述/反讽标记 →
    # 不按一级拦截，登记为 low。见 reply_fallback._context_downgrade。
    "context_downgrade",
    # ---- 幻觉防范 · 推理层（claim_guard.py，2026-10-31）--------------------
    # 与 evidence_normalized 分工不同：那个管"引用的原话是不是真的"，
    # 这四个管"结论本身配不配成立"。
    "claim_without_evidence",   # G1 宣布确认但整段对话无任何用户原话
    "layer_jump_blocked",       # G2 越层推进且中间层没走过（无桥推论不成立）
    "core_belief_blocked",      # G3 无本轮原话就进 L6（红线 2 的代码层落点）
    "unverified_assertion",     # reply 含强断言且本轮无证据（只留痕供审计）
    # ---- 状态推导层（state_derive.py，2026-11-01）--------------------------
    # 程序替模型算的状态变更（解锁、补采样候选、去重、拦空推进）。
    # 单独一个 reason 是为了审计时能一眼看出"这条状态是程序算的，不是模型说的"。
    "sampling_hint",
)

# ---- 证据来源分级（C-06）-----------------------------------------------------
# L4 要求"逐字原话"，但用户想不起来时允许重建。重建的句子不得与即时原话同级入库。
EVIDENCE_ORIGINS = ("verbatim", "recalled", "prompted", "confirmed_approx")

# ---- 用户意图关键词（B-06：明确取消/暂停/换题/重开，优先于状态推断）---------
USER_INTENT_SWITCH = ("换个话题", "先不说这个", "说点别的", "不聊这个", "换一个")
USER_INTENT_PAUSE = ("先停一下", "不想继续", "今天就到这", "先不说了", "暂停")
USER_INTENT_END = ("结束", "退出", "不弄了")
USER_INTENT_RESTART = ("重新开始", "重来", "从头说")

# ---- 状态读取失败的统一降级（B-01）------------------------------------------
# 六个角色此前各自写了不同的"读不出来怎么办"，同一次注入故障会得到六种行为。
# 统一为：不重置 cycle、不清风险、不推进层、只做最小安全动作。
STATE_UNAVAILABLE_POLICY = (
    "不得重置或新建 cycle；不得清空 risk；不得推进 layer；"
    "只做本角色最小的安全动作；无法判断时交愈疗师或只问一句。"
)

# ---- 不确定时的统一处置（A-04）----------------------------------------------
# "拿不准按有处理"此前没有定义"按有"到什么程度：有的角色当继续问，有的当最高档。
# 统一为：先按二级（paused）暂停下钻 + 一句话澄清，不直接上危机文案。
UNCERTAIN_POLICY = (
    "拿不准时按二级处理：暂停下钻、只用一句话做安全澄清，"
    "不直接按一级危机处理，也不当作没事继续。"
)

# ---- L5 提问纪律（C-05）------------------------------------------------------
# 不得只问"是这样吗"；必须先开放收集，再给可被否定的候选，并问"哪里不像"。
L5_DISCIPLINE = (
    "先开放式问法收集他自己的说法；再给两个可被否认的候选；"
    "问'哪里不像'而不只问'是不是这样'；他否认的部分原样记入 counter_examples。"
)

# ---- 总调度关键词路由（R-2/R-3 的确定性骨架；冷启动无信号时的兜底）-----------
# 顺序即优先级：先风险、再状态、再关键词。LLM 分流是扩展点，不是依赖。
ROUTE_KEYWORDS = {
    "mirror": ("记一下", "记录", "打卡", "日记", "今天遇到"),
    "narrate": ("换个说法", "换个角度", "怎么说比较好"),
    "plan": ("这周做什么", "怎么做", "给个实验", "试什么"),
}
ROUTE_TRACE_HINTS = ("为什么", "总是", "弄清", "我为什么", "到底怎么回事")
ROUTE_HEAL_HINTS = ("难受", "难过", "累", "烦", "崩溃", "撑不住", "想哭", "压力大")

# ---- evidence 规则（03 §4 evidence 裁决）--------------------------------------
EVIDENCE_MIN_CHARS = 4      # 短于这个的原话不引用（防半句脏话上屏）
EVIDENCE_MAX_CHARS = 120    # 长于这个截断（防整段搬运）
