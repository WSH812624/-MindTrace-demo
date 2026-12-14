/** Pure status, companion-view, and runtime-mode formatting helpers (WEB-01 / WEB-03 / F2). */
export const DEFAULT_LAYER_NAMES = ['行为', '情境', '感受', '念头', '规则', '根源'];

export function layerStateOf(row, data) {
    if (row?.confirmed === true) return 'confirmed';
    if (row?.state && ['confirmed', 'overturned', 'cue', 'unseen'].includes(row.state)) return row.state;
    if (row?.id && row.id === data?.current && data?.status === 'overturned') return 'overturned';
    if (row?.hasCue === true) return 'cue';
    return 'unseen';
}

export function formatLayerStatus(data, layerNames = DEFAULT_LAYER_NAMES) {
    const layers = Array.isArray(data?.layers) ? data.layers : [];
    const confirmedCount = layers.filter(row => row?.confirmed === true).length;
    const cueCount = layers.filter(row => layerStateOf(row, data) === 'cue').length;
    const currentIndex = layers.findIndex(row => row?.id === data?.current);
    const cueSuffix = cueCount > 0 ? ` · 待核对线索 ${cueCount} 层` : '';
    if (currentIndex < 0) {
        return `尚未进入探索 · 已确认 ${confirmedCount}/6 层${cueSuffix}`;
    }
    const currentConfirmed = layers[currentIndex]?.confirmed === true;
    const stateLabel = currentConfirmed
        ? '已确认'
        : (data?.status === 'overturned' ? '已纠正·未确认' : '待确认');
    return `当前卷宗位置 · ${layerNames[currentIndex]}（${stateLabel}）· 已确认 ${confirmedCount}/6 层${cueSuffix}`;
}

export function formatCompanionStatus(data) {
    const layers = Array.isArray(data?.layers) ? data.layers : [];
    const confirmedCount = layers.filter(row => row?.confirmed === true).length;
    const cueCount = layers.filter(row => layerStateOf(row, data) === 'cue').length;
    const currentIndex = layers.findIndex(row => row?.id === data?.current);

    if (data?.status === 'overturned' && confirmedCount === 0) {
        return '已按你的纠正调整理解，可以接着说说你的真实想法';
    }
    if (confirmedCount > 0) {
        return cueCount > 0
            ? `已有 ${confirmedCount} 处和你核对一致，另留存 ${cueCount} 处线索待核对`
            : `已有 ${confirmedCount} 处和你核对一致`;
    }
    if (cueCount > 0) {
        return `正在倾听与整理 · 已留存 ${cueCount} 处线索待后续核对`;
    }
    if ((data?.revokedCount || 0) > 0 && currentIndex >= 0) {
        return '已按你的要求撤回旧依据，可以随时重新说说看';
    }
    if ((data?.refusedCount || 0) > 0) {
        return '已按你的要求不记录刚才的内容，我们按你的节奏继续';
    }
    if (currentIndex < 0) {
        return '随时可以开始聊，按你的节奏慢慢说';
    }
    return '正在倾听与整理中，不用急着下结论';
}

export function formatRuntimeMode(result) {
    const mode = result?.mode;
    const calls = typeof result?.modelCalls === 'number' ? result.modelCalls : null;
    if (mode === 'scripted' || mode === 'contract_fixture') {
        return '离线脚本回包 · 非真实模型（未调用外部模型）';
    }
    if (mode === 'live') {
        if (result?.route === 'degraded') return '模型连接降级 · 未完成外部调用';
        if (calls === 0) return 'HTTP 后端规则返回 · 本轮未调用外部模型';
        if (calls !== null && calls > 0) return `真实模型后端返回 · 本轮调用 ${calls} 次`;
        return 'HTTP 后端返回 · 模型调用次数未知';
    }
    return '确定性规则 · 未调用模型';
}
