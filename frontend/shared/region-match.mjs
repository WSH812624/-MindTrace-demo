/**
 * region-match.mjs —— 一句话碰到哪些脑区
 *
 * 规则很直白：**这句话提到了什么，就点亮对应的区域**。
 * 每个区域有一小张词表；命中几个词，强度就上去；同时把命中的词原样带出来，
 * 让界面上写清"为什么这块亮了"，而不是给一个没法核对的分数。
 *
 * 纪律：
 *   - 这是**文本线索 → 解剖位置**的映射，不是脑成像，不声称测量
 *   - 每句话都必然经过"听懂"，所以颞上回有一个固定的基线，不代表别的
 *   - 词表是中文口语先验，书面语/方言会漏
 */

/** 每个区域的触发词（按"这句话里提到这件事"来写，不追求心理学术语） */
export const LEXICON = {
    hippocampus: ['记得', '忘了', '想不起', '回忆', '以前', '从前', '小时候', '那年', '那次', '当年', '曾经', '上次', '那次', '童年', '一直记得', '印象'],
    amygdala: ['怕', '害怕', '紧张', '焦虑', '担心', '慌', '恐惧', '生气', '愤怒', '吓', '不安', '发怵', '压力', '受不了', '威胁'],
    insula: ['胸闷', '胸口', '心慌', '胃', '头疼', '头晕', '手抖', '出汗', '喘不上', '身体', '恶心', '发麻', '发紧', '打颤'],
    acc: ['纠结', '矛盾', '两难', '忍着', '忍下来', '忍了', '难受', '别扭', '不甘', '冲突', '取舍', '放不下', '过不去', '咽不下'],
    vmPFC: ['值得', '应该', '重要', '意义', '在乎', '值不值', '底线', '原则', '想要什么', '在乎什么'],
    dlPFC: ['计划', '安排', '怎么办', '决定', '选择', '考虑', '分析', '规划', '步骤', '解决', '要不要', '该不该'],
    broca: ['说', '讲', '开口', '表达', '解释', '告诉', '沟通', '怼', '拒绝', '开口讲', '说不出口'],
    wernicke: ['听懂', '意思', '理解', '明白', '没懂', '话里', '弦外之音', '解读', '他说'],
    precuneus: ['我这个人', '我是谁', '自己', '反思', '回想', '内心', '真实的', '看待自己', '我到底'],
    somatosensory: ['摸', '碰', '接触', '手指', '皮肤', '冷', '热', '抱', '碰一下'],
    motor: ['做', '动手', '走', '跑', '拿', '抓', '站起来', '行动', '练', '去做'],
    visual: ['看', '看见', '盯着', '画面', '屏幕', '刷视频', '刷手机', '刷', '看到'],
    parietal: ['注意', '集中', '分心', '专注', '走神', '注意力', '位置', '找不到'],
    putamen: ['总是', '每次', '习惯', '不知不觉', '下意识', '手就', '自动', '一直', '老是'],
    accumbens: ['想要', '喜欢', '上瘾', '奖励', '忍不住', '停不下来', '再来', '想要更多'],
    thalamus: ['累', '睡不着', '睡不好', '没力气', '疲惫', '困', '提不起', '醒了'],
};

/** 每句话都会有的基线：任何一句话，总得先"听懂" */
const BASELINE = { wernicke: 0.38 };

const clamp01 = (x) => Math.max(0, Math.min(1, x));

/**
 * 一句话 → 被碰到的区域
 * @param {string} text
 * @returns {{id:string, intensity:number, hits:string[], baseline?:boolean}[]} 按强度降序
 */
export function matchRegions(text) {
    const t = String(text || '');
    const out = [];
    if (!t.trim()) return out;

    // 基线
    for (const [id, v] of Object.entries(BASELINE)) {
        out.push({ id, intensity: v, hits: [], baseline: true });
    }

    for (const [id, words] of Object.entries(LEXICON)) {
        const hits = [];
        for (const w of words) {
            if (t.includes(w) && !hits.includes(w)) hits.push(w);
        }
        if (!hits.length) continue;
        // 一个词 → 0.55；每多一个 +0.15；封顶 1.0
        const base = BASELINE[id] || 0;
        const intensity = clamp01(Math.max(base, 0.55 + 0.15 * (hits.length - 1)));
        const exist = out.find(x => x.id === id);
        if (exist) {
            exist.intensity = Math.max(exist.intensity, intensity);
            exist.hits = hits;
            exist.baseline = false;
        } else {
            out.push({ id, intensity, hits, baseline: false });
        }
    }

    return out.sort((a, b) => b.intensity - a.intensity);
}

/** 给界面用的一句话说明："碰到了 3 个地方"，并列最主要的几个 */
export function summarize(matches) {
    const real = matches.filter(m => !m.baseline);
    if (!real.length) return '这句话没碰到具体的部位（只有"听懂"这一层）';
    const top = real.slice(0, 3).map(m => m.id);
    return `碰到 ${real.length} 个地方：${top.join(' / ')}`;
}
