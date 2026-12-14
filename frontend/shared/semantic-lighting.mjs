/** Dual-track semantic theme lighting: backend visualHints + local wording fallback.
 * Strictly honors refusal / withdrawal / denial / safety suppression and never claims neural measurement.
 */
import { inferPath } from '../path-inference.mjs';

const TIER_INTENSITY = { confirmed: 1.0, cue: 0.65, semantic: 0.58, local: 0.52, generic: 0.42 };
const TIER_PROVENANCE = {
    confirmed: '已核对确认层级示意 · 非脑测量',
    cue: '已留存线索示意（待核对）· 非脑测量',
    semantic: '本轮语义主题示意 · 非脑测量',
    local: '本地措辞规则 · 非脑测量',
    generic: '通用表达示意 · 未判断具体主题',
};

export function buildVisualPath(text, visualHints = null) {
    const suppressed = visualHints?.suppressedReason || null;
    if (suppressed === 'refused') {
        return {
            source: '已按拒记要求不展示本轮内容 · 非脑测量',
            note: '你要求不记录的内容不会用于脑图点亮。',
            suppressedReason: 'refused',
            steps: [],
        };
    }
    if (suppressed === 'withdrawn') {
        return {
            source: '已按撤回要求清除旧依据展示 · 非脑测量',
            note: '已撤回的材料不再在脑图上保留点亮。',
            suppressedReason: 'withdrawn',
            steps: [],
        };
    }
    if (suppressed === 'overturned') {
        return {
            source: '已按你的纠正撤销原理解展示 · 非脑测量',
            note: '旧理解已取消点亮，等待以你的纠正重新核对。',
            suppressedReason: 'overturned',
            steps: [],
        };
    }
    if (suppressed === 'safety_pause') {
        return {
            source: '安全缓冲/暂停状态 · 暂停脑图路径展示',
            note: '先照顾当下，不继续展开认知路径。',
            suppressedReason: 'safety_pause',
            steps: [],
        };
    }

    const steps = [];
    const seen = new Set();
    const topics = Array.isArray(visualHints?.topics) ? visualHints.topics : [];

    for (const t of topics) {
        if (!t || typeof t.id !== 'string' || seen.has(t.id)) continue;
        seen.add(t.id);
        const tier = TIER_INTENSITY[t.tier] ? t.tier : 'semantic';
        steps.push({
            id: t.id,
            tier,
            intensity: TIER_INTENSITY[tier],
            reason: String(t.reason || '语义主题概念示意，非脑测量。'),
            provenance: TIER_PROVENANCE[tier],
        });
    }

    // Local wording fallback (skip for pure opening greeting to avoid fabricating cognitive paths)
    if (visualHints?.stage !== 'opening') {
        const local = inferPath(text);
        for (const s of local.steps) {
            if (seen.has(s.id) || steps.length >= 6) continue;
            seen.add(s.id);
            steps.push({
                ...s,
                tier: 'local',
                intensity: TIER_INTENSITY.local,
                provenance: TIER_PROVENANCE.local,
            });
        }
    }

    if (!steps.length && String(text ?? '').trim()) {
        steps.push({
            id: 'broca',
            tier: 'generic',
            intensity: TIER_INTENSITY.generic,
            reason: visualHints?.stage === 'opening'
                ? '开场问候或初步表达，尚未展开具体主题；仅为通用语言表达示意。'
                : '这一步仅表示已用语言表达；是固定的通用展示，不是对你实际脑活动的判断。',
            provenance: TIER_PROVENANCE.generic,
        });
    }

    const hasConfirmed = steps.some(s => s.tier === 'confirmed');
    const hasSemantic = steps.some(s => s.tier === 'cue' || s.tier === 'semantic');
    const source = hasConfirmed
        ? '已确认层级 + 语义主题示意 · 非脑测量'
        : hasSemantic
            ? '双轨语义主题示意 · 非脑测量'
            : '本地近似示意 · 非脑测量';
    const note = hasConfirmed
        ? '高亮节点对应已与你核对确认的层级；其余为概念示意，非脑测量。'
        : hasSemantic
            ? '节点按本轮语义线索与措辞做概念示意（尚未确认），连线仅为展示顺序。'
            : '未识别具体主题，仅显示通用语言表达示意。';

    return { source, note, suppressedReason: null, steps };
}
