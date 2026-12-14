/** Display policy, not an inference engine. Never invent evidence or confirmation. */
const USER_NODES = new Set(['hear','act','scene','memory','feel','thought','rule','core']);
const INTERNAL = /\b(?:L[0-6]|handoff|archetype|UPSTREAM)\b|五型|图式|镜像师|溯源师|愈疗师|叙事师|规划师|总调度|第[一二三四五六]层/iu;
export function publicReply(reply, publicInfo=false) {
    const text = typeof reply === 'string' ? reply : '';
    const inspected = publicInfo ? text.replace(/镜像师|溯源师|愈疗师|叙事师|规划师/g,'') : text;
    return INTERNAL.test(inspected) ? '本轮回复含内部字段，已暂缓展示。请重试或联系维护者。' : text;
}
export function userEvent(evt, userText = '') {
    if (!USER_NODES.has(evt?.node)) return null;
    const evidence = (Array.isArray(evt.evidence) ? evt.evidence : [])
        .filter(e => typeof e === 'string' && e.trim() && userText.includes(e));
    const confirmed = evt.confirmed === true && evidence.length > 0;
    if (evt.node === 'core' && !confirmed) return null;
    const origin = evt.origin || 'legacy_mapping';
    const provenance = origin === 'preset_demo' ? '预设演示 · 无模型调用'
        : origin === 'evaluation' ? '历史评测回放'
        : confirmed ? '用户原话 · 后端已确认'
        : origin === 'rule_inference' ? '规则推测 · 未确认' : 'Bridge 映射 · 未确认';
    const note = INTERNAL.test(evt.note || '') ? '' : String(evt.note || '');
    return { ...evt, note, evidence, confirmed, origin, provenance };
}
