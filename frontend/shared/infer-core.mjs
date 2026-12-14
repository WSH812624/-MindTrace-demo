/**
 * infer-core.mjs —— 状态推断的**唯一实现**（浏览器与 Node 共用）
 *
 * 为什么要共用：界面上的实时推断必须和研究管线（l1/infer）算的是同一套东西。
 * 如果两边各写一份，界面上"效价 0.62"和报告里的推断值就不是一回事——
 * 那不是工程问题，是这整套证据的可信度问题。
 *
 * 纪律：词表与权重是**先验设定**，不看自评数据、不拟合（见 l1/preregistration.md 第 6 节）。
 */

/** 词表：每一项都写清楚想捕捉什么，方便被质疑时逐条辩护 */
export const LEX = {
    // 放弃 / 挫败信号
    frustrate: ['算了', '不做了', '不搞了', '太麻烦', '浪费时间', '没用', '放弃', '烦', '服了', '受不了', '白搭', '完全不行'],
    // 明确表达没懂 / 要求重述
    clarify: ['是不是', '你的意思', '再说一遍', '没听懂', '什么意思', '不太明白', '没明白', '没看懂', '看不懂', '哪里', '怎么理解', '也就是说', '等一下'],
    // 困惑的短促反应
    confusion: ['嗯？', '啊？', '？？', '啥', '什么鬼'],
    // 指出对方错了
    correction: ['不对', '不是这样', '错了', '说错', '根本不是', '你搞错'],
    // 正向确认 / 满意
    positive: ['谢谢', '太棒', '厉害', '明白了', '清楚了', '有用', '不错', '可以', '好的', '正好', '有道理', '太好了'],
    // 主动深化：追问、延伸、自我修正
    followup: ['那如果', '那是不是', '还有', '所以', '我下次', '那我', '能不能', '怎么知道', '为什么', '可不可以'],
    // 自我表露
    disclose: ['我觉得', '我想', '我怕', '我被', '我最近', '我小时候', '我以前', '我一直', '我发现', '我自己'],
    // 技术/抽象词密度（暗示信息负荷）
    tech: ['智能体', '提示词', '部署', '接口', '参数', '数据集', '模型', '算法', '向量', 'embedding', 'rerank', 'api', 'prompt', '上下文'],
    // 强烈标点
    strongPunct: ['！', '!'],
};

function countHits(text, words) {
    let n = 0;
    for (const w of words) {
        let idx = 0;
        while ((idx = text.indexOf(w, idx)) !== -1) {
            n += 1;
            idx += w.length;
        }
    }
    return n;
}

export const clamp01 = (x) => Math.max(0, Math.min(1, x));
const sigmoid = (x) => 1 / (1 + Math.exp(-x));

/** 把各种输入形态统一成「用户发言文本数组」 */
function toUserText(input) {
    if (typeof input === 'string') return [input];
    if (input && Array.isArray(input.turns)) {
        return input.turns.filter(t => t && t.role === 'user').map(t => String(t.text || ''));
    }
    if (input && Array.isArray(input.turns) === false && typeof input.text === 'string') return [input.text];
    return [];
}

/**
 * 特征提取
 * @param {string|{turns:Array<{role:string,text:string}>}} input
 */
export function extractFeatures(input) {
    const texts = toUserText(input);
    const userText = texts.join('\n');
    const nUserTurns = Math.max(1, texts.length);
    const chars = userText.replace(/\s/g, '').length;

    const qMarks = (userText.match(/[？?]/g) || []).length;
    const strongPunct = countHits(userText, LEX.strongPunct);

    const counts = {
        frustrate: countHits(userText, LEX.frustrate),
        clarify: countHits(userText, LEX.clarify),
        confusion: countHits(userText, LEX.confusion),
        correction: countHits(userText, LEX.correction),
        positive: countHits(userText, LEX.positive),
        followup: countHits(userText, LEX.followup),
        disclose: countHits(userText, LEX.disclose),
        tech: countHits(userText.toLowerCase(), LEX.tech),
        qMarks,
        strongPunct,
    };

    const perTurn = {};
    for (const [k, v] of Object.entries(counts)) perTurn[k] = v / nUserTurns;

    const avgTurnChars = chars / nUserTurns;
    const lengthNorm = clamp01(avgTurnChars / 60);
    const techDensity = chars > 0 ? clamp01((counts.tech / chars) * 100 / 4) : 0;

    return {
        counts,
        nUserTurns,
        chars,
        avgTurnChars: Number(avgTurnChars.toFixed(1)),
        lengthNorm: Number(lengthNorm.toFixed(3)),
        techDensity: Number(techDensity.toFixed(3)),
        perTurn,
    };
}

/**
 * 特征 → 状态向量。每个维度的权重都是先验判断，注释里写清理由。
 * 返回 uncertainty 为「不确定度」（越高越困惑），external 用它反推确定度。
 */
export function inferState(f) {
    const p = f.perTurn;

    // 效价 -1..1：满意信号拉高；挫败权重更高（放弃类词一出现，倾向性很强）
    const valRaw = 0.9 * p.positive - 1.2 * p.frustrate - 0.4 * p.correction - 0.3 * p.confusion;
    const valence = Math.tanh(valRaw * 0.9);

    // 唤醒 0..1：情绪强度（感叹号、问号、挫败、纠错都会抬）
    const arousal = sigmoid(-0.6 + 0.8 * p.strongPunct + 0.35 * p.qMarks + 0.9 * p.frustrate + 0.5 * p.correction);

    // 认知负荷 0..1：技术密度 + 长句 + 澄清 + 纠错（越要解释越说明前面没消化）
    const load = sigmoid(-1.0 + 1.4 * f.techDensity + 0.9 * f.lengthNorm + 0.7 * p.clarify + 0.5 * p.correction);

    // 投入 0..1：主动追问 + 自我表露 + 发言量，放弃类信号压低
    const engagement = sigmoid(-0.9 + 0.9 * p.followup + 0.7 * p.disclose + 0.8 * f.lengthNorm + 0.3 * f.nUserTurns - 1.0 * p.frustrate);

    // 不确定度 0..1：澄清 + 困惑 + 问号 - 正向确认
    const uncertainty = sigmoid(-0.8 + 1.1 * p.clarify + 1.0 * p.confusion + 0.4 * p.qMarks - 0.6 * p.positive);

    const r3 = (x) => Number(x.toFixed(3));
    return {
        valence: r3(valence),
        arousal: r3(clamp01(arousal)),
        load: r3(clamp01(load)),
        engagement: r3(clamp01(engagement)),
        uncertainty: r3(clamp01(uncertainty)),
    };
}

/** 命中的词，用于人工核查（避免黑箱分数） */
export function evidence(input) {
    const text = toUserText(input).join('\n').toLowerCase();
    const hits = {};
    for (const [key, words] of Object.entries(LEX)) {
        const found = words.filter(w => text.includes(w));
        if (found.length) hits[key] = found;
    }
    return hits;
}

/**
 * 一步到位：文本 → 可直接喂给可视化 stateMap 的状态
 * @param {string|{turns:Array}} input
 */
export function stateFromText(input) {
    const f = extractFeatures(input);
    const s = inferState(f);
    return {
        ...s,
        valence01: Number(clamp01((s.valence + 1) / 2).toFixed(3)),
        certainty: Number((1 - s.uncertainty).toFixed(3)),
        features: {
            chars: f.chars,
            avgTurnChars: f.avgTurnChars,
            lengthNorm: f.lengthNorm,
            techDensity: f.techDensity,
            counts: f.counts,
        },
        evidence: evidence(input),
    };
}

/** 当前文本是否"有足够信息"推演（否则提示用户多写一点） */
export function hasEnoughSignal(input) {
    const f = extractFeatures(input);
    return f.chars >= 4;
}
