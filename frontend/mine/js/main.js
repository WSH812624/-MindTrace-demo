/**
 * main.js —— 总装：配置 -> 场景 -> 神经网 -> 引擎 -> 界面 -> 事件桥 -> 渲染循环
 */
import * as THREE from 'three';
import { Scene3D } from './scene3d.js';
import { NetworkView, GROUP_LABEL } from './network.js';
import { ActivityEngine } from './engine.js';
import { EventBridge } from './bridge.js';
import { userEvent, publicReply } from './evidence.js';
// 与研究管线（l1/infer）共用同一套推断实现，避免"界面上的数"和"报告里的数"不是一回事
import { stateFromText, hasEnoughSignal } from '/shared/infer-core.mjs';
// 解剖视图：一句话碰到了哪些脑区
import { matchRegions } from '/shared/region-match.mjs';

const $ = (id) => document.getElementById(id);
const DIAG = window.__DIAG || (window.__DIAG = { status: 'boot', errors: [] });
const params = new URLSearchParams(location.search);
const SELFTEST = params.get('selftest') === '1';
/** 可选的 MindTrace 桥地址，例如 ?bridge=http://127.0.0.1:8170 */
const BRIDGE = '/api/mine';
const DEBUG = params.get('debug') === '1';

const state = {
    cfg: null,
    scene3d: null,
    net: null,
    engine: null,
    bridge: null,
    log: [],
    presetTimers: [],
    activePreset: null,
    fps: 0,
    frames: 0,
    hovered: null,
    clock: new THREE.Clock(),
    // v3：一次历程 + 标记
    journey: [],
    runStart: 0,
    runId: null,
    question: '',
    prevTotals: null,
    marks: new Map(),
    markTarget: null,
    replayTimers: [],
    // MindTrace 桥：一条溯源线程一个 threadId，换线程才不会串状态
    threadId: params.get('thread') || ('ui-' + Date.now().toString(36)),
    // C 档：评测轨迹回放
    devMode: false,
    traces: [],
    activeTrace: null,
    // 纵向对照
    contrast: null,
    contrastHits: [],
    contrastMode: 'none',
    busy:false, lastResult:null, displaySource:'实时连接 · 等待输入',
};

// 模块已加载（看门狗据此判断，别再误报）
diag({ moduleStarted: true, status: 'booting' });

/* ------------------------------------------------------------------ 工具 */

function diag(patch) {
    Object.assign(DIAG, patch);
    if (window.__renderDiag) window.__renderDiag();
}

function setStatus(s) {
    diag({ status: s });
}

function setProgress(p, text) {
    const bar = $('load-bar');
    const tx = $('load-text');
    if (bar) bar.style.width = `${Math.round(p * 100)}%`;
    if (tx && text) tx.textContent = text;
}

function hideLoading() {
    const el = $('loading');
    if (!el) return;
    el.classList.add('done');
    setTimeout(() => { el.style.display = 'none'; }, 700);
}

function pushLog(text, type = 'local') {
    const list = $('log-list');
    if (!list) return;
    const t = new Date();
    const hh = String(t.getHours()).padStart(2, '0');
    const mm = String(t.getMinutes()).padStart(2, '0');
    const ss = String(t.getSeconds()).padStart(2, '0');
    const el = document.createElement('div');
    el.className = `log-item ${type === 'ext' ? 'ext' : ''}`;
    el.textContent = `${hh}:${mm}:${ss} ${String(text).replace(/<\/?b>/g, '')}`;
    list.prepend(el);
    while (list.children.length > 14) list.lastChild.remove();
    state.log.unshift({ t: t.getTime(), text, type });
    if (state.log.length > 200) state.log.pop();
}

function nodeLabel(id) {
    const n = state.cfg?.nodes.find(x => x.id === id);
    return n ? n.label : id;
}

/* ------------------------------------------------------------------ UI */

function buildNodeList() {
    const ul = $('node-list');
    ul.innerHTML = '';
    for (const n of state.cfg.nodes) {
        const li = document.createElement('li');
        li.dataset.id = n.id;
        const label = (state.devMode && n.labelDev) ? n.labelDev : n.label;
        li.innerHTML = `
            <span class="n-dot" style="background:${escapeHtml(n.color)};box-shadow:0 0 9px ${escapeHtml(n.color)}"></span>
            <span class="n-name">${escapeHtml(label)}${n.sub ? `<span class="n-sub">${escapeHtml(n.sub)}</span>` : ''}</span>
            <span class="n-bar"><i></i></span>
            <button class="mk-btn" type="button" title="写一句标记">✎</button>`;
        li.addEventListener('click', () => trigger(n.id, 1.0, 'click'));
        li.querySelector('.mk-btn').addEventListener('click', (e) => {
            e.stopPropagation();
            openMarkEditor(n.id);
        });
        ul.appendChild(li);
    }
    applyMarksToNodeList();
}

function buildLegend() {
    const ul = $('group-legend');
    ul.innerHTML = '';
    const seen = new Map();
    for (const n of state.cfg.nodes) {
        if (!seen.has(n.group)) seen.set(n.group, n.color);
    }
    for (const [g, color] of seen) {
        const li = document.createElement('li');
        li.innerHTML = `<i style="background:${color}"></i>${escapeHtml(GROUP_LABEL[g] || g)}`;
        ul.appendChild(li);
    }
}

function buildPresets() {
    const box = $('preset-list');
    box.innerHTML = '';
    for (const [key, p] of Object.entries(state.cfg.presets || {})) {
        const btn = document.createElement('button');
        btn.className = 'preset-btn';
        btn.dataset.preset = key;
        btn.innerHTML = `<b>${escapeHtml(p.label || key)}</b><span>${escapeHtml(p.desc || '')}</span>`;
        btn.addEventListener('click', () => runPreset(key));
        box.appendChild(btn);
    }
}

function bindControls() {
    const decay = $('s-decay'), spread = $('s-spread'), speed = $('s-speed'), blum = $('s-blum');

    decay?.addEventListener('input', (e) => {
        const v = parseFloat(e.target.value);
        state.engine.setDecay(v);
        $('v-decay').textContent = v.toFixed(3);
    });
    spread?.addEventListener('input', (e) => {
        const v = parseFloat(e.target.value);
        state.engine.setSpread(state.cfg.meta?.mode === 'user-mind' ? 0 : v);
        $('v-spread').textContent = v.toFixed(3);
    });
    speed?.addEventListener('input', (e) => {
        const v = parseFloat(e.target.value);
        state.engine.setSpeed(v);
        $('v-speed').textContent = `${v.toFixed(1)}×`;
    });
    blum?.addEventListener('input', (e) => {
        const v = parseFloat(e.target.value);
        state.scene3d.setBloom(v);
        $('v-blum').textContent = v.toFixed(2);
    });

    document.querySelectorAll('.tgl').forEach(btn => {
        btn.addEventListener('click', () => {
            const key = btn.dataset.toggle;
            const on = !btn.classList.contains('active');
            btn.classList.toggle('active', on);
            if (key === 'shell') state.scene3d.setShellVisible(on);
            if (key === 'edges') state.net.setEdgesVisible(on);
            if (key === 'labels') state.net.setLabelsVisible(on);
            if (key === 'rotate') state.scene3d.setAutoRotate(on);
            if (key === 'dev') {
                state.devMode = DEBUG && on;
                buildNodeList();
                rerenderJourney();
                pushLog(on
                    ? '开发者视图：显示真实角色名与层号，<b>仅内部使用</b>'
                    : '已切回用户可见口径（不含角色名/层号）');
            }
        });
    });

    window.addEventListener('keydown', (e) => {
        if (e.target.matches('input,textarea,select,[contenteditable]')) return;
        const i = parseInt(e.key, 10);
        if (i >= 1 && i <= state.cfg.nodes.length) {
            trigger(state.cfg.nodes[i - 1].id, 1.0, 'keys');
        }
        if (e.key === 'r' || e.key === 'R') state.scene3d.resetView();
    });

    // 鼠标悬停拾取
    const ray = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    state.scene3d.renderer.domElement.addEventListener('pointermove', (e) => {
        const rect=state.scene3d.renderer.domElement.getBoundingClientRect();
        ndc.x=((e.clientX-rect.left)/rect.width)*2-1;
        ndc.y=-((e.clientY-rect.top)/rect.height)*2+1;
        ray.setFromCamera(ndc, state.scene3d.camera);
        const id = state.net.raycast(ray);
        if (state.hovered && state.hovered !== id) state.net.setNodeHover(state.hovered, false);
        state.hovered = id;
        const tip = $('tooltip');
        if (id) {
            state.net.setNodeHover(id, true);
            const node = state.cfg.nodes.find(n => n.id === id);
            tip.innerHTML = `<div class="tt-name">${escapeHtml(node.label)}</div>
                <div class="tt-meta">${escapeHtml(GROUP_LABEL[node.group] || node.group)} · ${escapeHtml(node.anchor?.basis || '')}</div>
                <div class="tt-meta">活动 ${state.engine.get(id).toFixed(2)}</div>`;
            tip.style.left = `${e.clientX + 16}px`;
            tip.style.top = `${e.clientY + 14}px`;
            tip.classList.add('show');
            state.scene3d.renderer.domElement.style.cursor = 'pointer';
        } else {
            tip.classList.remove('show');
            state.scene3d.renderer.domElement.style.cursor = 'grab';
        }
    });

    state.scene3d.renderer.domElement.addEventListener('click', (e) => {
        if (state.hovered) trigger(state.hovered, 1.0, 'click');
    });
}

/* ------------------------------------------------------------- 触发与回路 */

function trigger(id, intensity = 1.0, source = 'local') {
    if (!state.engine || state.busy) return;
    if (state.cfg.meta?.mode === 'user-mind' && state.displaySource !== '预设演示 · 无模型调用') { pushLog('节点仅供查看，实时路径只由后端事件驱动'); return; }
    state.engine.activate(id, intensity);
    pushLog(`<b>${nodeLabel(id)}</b> 显示反馈 · 强度 ${intensity.toFixed(2)}`, source === 'ext' ? 'ext' : 'local');
    diag({ lastTrigger: { id, intensity, source, at: Date.now() } });
}

function clearPresetTimers() {
    state.presetTimers.forEach(t => clearTimeout(t));
    state.presetTimers = [];
    state.activePreset = null;
    document.querySelectorAll('.preset-btn').forEach(b => b.classList.remove('active'));
}

function runPreset(key) {
    const preset = state.cfg.presets?.[key];
    if (!preset || state.busy) return;
    stopTrace(); state.activeTrace=null; setSource('预设演示 · 无模型调用');
    clearPresetTimers();
    state.activePreset = key;
    const btn = document.querySelector(`.preset-btn[data-preset="${key}"]`);
    btn?.classList.add('active');
    pushLog(`回路 <b>${preset.label || key}</b> 启动`);

    const maxDelay = Math.max(...preset.steps.map(s => s[2] || 0));
    for (const [id, intensity, delay] of preset.steps) {
        const t = setTimeout(() => {
            state.engine.activate(id, intensity);
            diag({ lastTrigger: { id, intensity, source: 'preset', preset: key, at: Date.now() } });
        }, delay || 0);
        state.presetTimers.push(t);
    }
    // 循环：等回路跑完再重来一遍（保持画面持续活跃）
    const loop = setTimeout(() => {
        if (state.activePreset === key) runPreset(key);
    }, maxDelay + 2600);
    state.presetTimers.push(loop);
}

function handleEvent(evt) {
    if (evt?.threadId && evt.threadId !== state.threadId) return;
    if (state.activeTrace || state.displaySource === '预设演示 · 无模型调用') return;
    // 一次新的历程开始
    if (evt && evt.type === 'question') {
        if (evt.runId !== state.runId && evt.question !== state.question) {
            clearJourney();
            state.question = evt.question || '';
        }
        state.runId = evt.runId || state.runId;
        state.runStart = evt.ts || Date.now();
        pushLog('已记录本轮表达');
        return;
    }

    // 标记（可能来自别处写入）
    if (evt && evt.type === 'mark' && evt.node && evt.text) {
        state.marks.set(evt.node, evt.text);
        applyMarksToNodeList();
        return;
    }

    // 历程事件（你的智能体推来的阶段/反应）
    if (evt && evt.type === 'event' && evt.node) {
        if (evt.runId && state.runId && evt.runId !== state.runId) return;
        if (state.cfg.meta?.mode === 'user-mind') {
            evt=userEvent(evt,state.question);
            if (!evt) { diag({withheldEvents:(DIAG.withheldEvents || 0)+1}); return; }
        }
        if (!state.runStart) state.runStart = evt.ts || Date.now();
        const node = nodeMeta(evt.node);
        if (node) state.engine.activate(node.id, evt.intensity);
        else {
            diag({ lastUnknown: evt.node });
            pushLog(`未知节点 <b>${evt.node}</b>（配置里没有，仍记入历程）`, 'ext');
        }
        pushJourneyRow({
            ...evt,
            node: evt.node,
            intensity: typeof evt.intensity === 'number' ? evt.intensity : 1,
            note: evt.note || '',
            source: evt.source || 'agent',
            ts: evt.ts || Date.now(),
        });
        pushLog(`<b>${labelOf(evt.node)}</b> · ${(evt.intensity ?? 1).toFixed(2)}${evt.note ? ' — ' + evt.note : ''}`,
            evt.source === 'demo' ? 'local' : 'ext');
        diag({ lastJourneyEvent: { node: evt.node, intensity: evt.intensity, source: evt.source } });
        return;
    }

    // 状态快照型事件（L1 推断输出）：按 config.stateMap 映射到节点上
    if (evt && evt.type === 'state' && evt.state) {
        applyState(evt.state);
        return;
    }
    if (!evt?.node) return;
    const intensity = typeof evt.intensity === 'number' ? evt.intensity : 1.0;
    if (!state.engine.activity.has(evt.node)) {
        pushLog(`收到未知节点 <b>${evt.node}</b>（配置里没有）`, 'ext');
        return;
    }
    state.engine.activate(evt.node, intensity);
    pushLog(`外部事件 <b>${nodeLabel(evt.node)}</b> · ${intensity.toFixed(2)}`, 'ext');
    diag({ lastExternal: { ...evt, at: Date.now() } });
}

/**
 * 应用一个"状态快照"：把推断出的心理状态按 stateMap 映射成节点活动。
 * 与脉冲型事件的区别：这是赋值（快照），不是累加。
 */
function applyState(st) {
    const map = state.cfg?.stateMap || [];
    if (!map.length) {
        pushLog('收到状态事件，但当前配置没有 <b>stateMap</b>', 'ext');
        return;
    }
    const acc = new Map();
    for (const m of map) {
        const raw = st[m.from];
        if (typeof raw !== 'number' || Number.isNaN(raw)) continue;
        const v = Math.max(0, Math.min(1, (m.offset || 0) + (m.scale ?? 1) * raw));
        acc.set(m.node, (acc.get(m.node) || 0) + v);
    }
    for (const [node, v] of acc) state.engine.setActivity(node, v);

    const top = [...acc.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 3)
        .map(([k, v]) => `${nodeLabel(k)} ${v.toFixed(2)}`)
        .join(' · ');
    pushLog(`推断状态 → <b>${top}</b>`, 'ext');
    diag({ lastState: { ...st, at: Date.now() } });
}

function setBridgeState(s) {
    const el = $('bridge-state');
    if (!el) return;
    const map = {
        connecting: ['SSE：连接中…', false],
        connected: ['SSE：已连接（智能体可推送）', true],
        disconnected: ['SSE：断开，改用轮询', false],
        polling: ['轮询中（1.5s）', true],
        unsupported: ['浏览器不支持 SSE，改用轮询', false],
        gap:['旧事件已超出缓存期限，历程可能不完整',false],
        'event-error':['事件处理异常，请查看检查报告',false],
    };
    const [text, on] = map[s] || [s, false];
    el.textContent = text;
    if ($('stream-summary')) $('stream-summary').textContent = text;
    el.classList.toggle('on', !!on);
    diag({ bridge: s });
}

/* ------------------------------------------------------------- 语言推演 */

/**
 * 输入一段话 -> 本地推断心理状态 -> 按 stateMap 点亮皮层网络。
 * 全部在浏览器里算，不调用任何模型或接口。
 */
function bindTextInfer() {
    const box = $('textinfer');
    if (!box) return;

    const input = $('ti-input');
    const out = $('ti-out');

    const run = () => {
        const text = (input?.value || '').trim();
        if (!hasEnoughSignal(text)) {
            if (out) out.innerHTML = '<span class="ti-warn">再多写几个字（至少 4 个字符）</span>';
            return null;
        }
        const st = stateFromText(text);
        applyState(st);

        const ev = Object.keys(st.evidence || {});
        const evText = ev.length
            ? ev.map(k => `${k}:${st.evidence[k].join('/')}`).join('　')
            : '没有命中任何线索词（推断会落在基线附近）';

        if (out) {
            out.innerHTML =
                `<div class="ti-line"><b>效价</b> ${st.valence.toFixed(2)}　<b>负荷</b> ${st.load.toFixed(2)}　<b>投入</b> ${st.engagement.toFixed(2)}　<b>确定</b> ${st.certainty.toFixed(2)}</div>` +
                `<div class="ti-line ti-ev">线索：${escapeHtml(evText)}</div>` +
                `<div class="ti-line ti-note">推断表达 · 非脑测量</div>`;
        }
        diag({
            lastTextInfer: {
                chars: st.features.chars,
                state: { valence: st.valence, load: st.load, engagement: st.engagement, certainty: st.certainty },
                evidence: st.evidence,
            },
        });
        return st;
    };

    $('ti-go')?.addEventListener('click', run);
    $('ti-reset')?.addEventListener('click', () => {
        if (input) input.value = '';
        if (out) out.innerHTML = '';
        state.engine.reset();
        pushLog('状态已归零');
    });
    input?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) {
            e.preventDefault();
            run();
        }
    });

    state.runTextInfer = run;
}

/* ------------------------------------------------- 一次历程（问一句 → 反应） */

function nodeMeta(id) {
    return state.cfg?.nodes.find(n => n.id === id) || null;
}
function labelOf(id) {
    const n = nodeMeta(id);
    if (!n) return id;
    return (state.devMode && n.labelDev) ? n.labelDev : n.label;
}
function colorOf(id) {
    const n = nodeMeta(id);
    return n ? n.color : '#7d8899';
}

function clearJourney() {
    state.journey = [];
    state.runStart = 0;
    state.question = '';
    state.runId = null;
    state.replayTimers.forEach(t => clearTimeout(t));
    state.replayTimers = [];
    const ol = $('journey');
    if (ol) ol.innerHTML = '';
    const empty = $('journey-empty');
    if (empty) empty.hidden = false;
    const foot = $('journey-foot');
    if (foot) foot.hidden = true;
    renderDiff();
}

/** 一条事件落进历程面板 */
function pushJourneyRow(evt) {
    state.journey.push(evt);
    if (state.journey.length > 80) state.journey.shift();
    appendJourneyRow(evt);
    $('j-meta').textContent = `${state.journey.length} 条 · ${state.question ? '本次' : '未提问'}`;
    renderDiff();
}

/** 只画一行（不碰 state.journey）；rerender 时复用 */
function appendJourneyRow(evt) {
    const ol = $('journey');
    if (!ol) return;
    $('journey-empty').hidden = true;
    $('journey-foot').hidden = false;

    const elapsed = state.runStart ? Math.max(0, evt.ts - state.runStart) : 0;
    const li = document.createElement('li');
    li.className = 'j-row';
    li.dataset.node = evt.node;
    li.title = '点一下：让这个节点再亮一次';

    const t = document.createElement('span');
    t.className = 'j-t';
    t.textContent = elapsed < 1000 ? `${elapsed}ms` : `${(elapsed / 1000).toFixed(1)}s`;

    const body = document.createElement('div');
    body.className = 'j-body';
    const nm = document.createElement('div');
    nm.className = 'j-nm';
    nm.style.color = colorOf(evt.node);
    const dot = document.createElement('i');
    nm.append(dot, document.createTextNode(labelOf(evt.node)));
    body.append(nm);
    const noteText = state.devMode ? (evt.noteDev || evt.note) : evt.note;
    if (evt.provenance) {
        const origin=document.createElement('div'); origin.className='j-provenance';
        origin.textContent=evt.provenance; body.append(origin);
    }
    for (const quote of evt.evidence || []) {
        const q=document.createElement('blockquote'); q.className='j-evidence'; q.textContent=quote; body.append(q);
    }
    if (noteText) {
        const note = document.createElement('div');
        note.className = 'j-note';
        note.textContent = noteText;
        note.title = noteText;
        body.append(note);
    }

    const bar = document.createElement('div');
    bar.className = 'j-bar';
    const fill = document.createElement('b');
    bar.append(fill);

    li.append(t, body, bar);
    li.addEventListener('click', () => {
        state.engine.activate(evt.node, evt.intensity);
        pushLog(`重放 <b>${labelOf(evt.node)}</b> · ${evt.intensity.toFixed(2)}`);
    });
    ol.append(li);
    requestAnimationFrame(() => { fill.style.width = `${Math.round(evt.intensity * 100)}%`; });
}

/** 切换口径后重画历程（不改数据，只换文案） */
function rerenderJourney() {
    const ol = $('journey');
    if (!ol) return;
    ol.innerHTML = '';
    for (const evt of state.journey) appendJourneyRow(evt);
    $('journey-empty').hidden = state.journey.length > 0;
}

/** 重播整段历程：按原始相对时间差回放 */
function replayJourney() {
    if (!state.journey.length) return;
    state.replayTimers.forEach(t => clearTimeout(t));
    state.replayTimers = [];
    state.engine.reset();

    const base = state.journey[0].ts;
    const span = (state.journey[state.journey.length - 1].ts - base) || 1;
    const scale = Math.min(1, 3600 / span);   // 最长压到 3.6 秒

    state.journey.forEach((evt) => {
        const delay = (evt.ts - base) * scale;
        const t = setTimeout(() => {
            state.engine.activate(evt.node, evt.intensity);
        }, delay);
        state.replayTimers.push(t);
    });
    pushLog(`重播本次历程 · ${state.journey.length} 条`);
}

/** 与上一次的差异（按节点累计强度） */
function renderDiff() {
    const box = $('diff');
    if (!box) return;
    const prev = state.prevTotals;
    if (!prev || !Object.keys(prev).length) {
        box.innerHTML = '<span class="j-hint">还没有上一次可比</span>';
        return;
    }
    const cur = {};
    for (const e of state.journey) cur[e.node] = (cur[e.node] || 0) + e.intensity;

    const ids = new Set([...Object.keys(prev), ...Object.keys(cur)]);
    const chips = [];
    for (const id of ids) {
        const a = prev[id] || 0;
        const b = cur[id] || 0;
        const d = Number((b - a).toFixed(2));
        if (Math.abs(d) < 0.05) continue;
        chips.push({ id, d, cls: d > 0 ? 'up' : 'down' });
    }
    if (!chips.length) {
        box.innerHTML = '<span class="j-hint">与上次基本一致</span>';
        return;
    }
    chips.sort((x, y) => Math.abs(y.d) - Math.abs(x.d));
    box.innerHTML = chips.slice(0, 6).map(c =>
        `<span class="d-chip ${c.cls}">${escapeHtml(labelOf(c.id))} ${c.d > 0 ? '▲' : '▼'}${Math.abs(c.d).toFixed(2)}</span>`
    ).join('');
}

/* --------------------------------------------------------- 问一句话 */

async function askQuestion(text, mode='agent') {
    const q=String(text || '').trim();
    if (!q || state.busy) return null;
    stopTrace(); clearPresetTimers(); state.activeTrace=null; clearJourney();
    state.question=q; state.runStart=Date.now(); state.engine.reset(); state.lastResult=null;
    $('reply-text').textContent=''; $('event-proof').textContent='';
    if (mode==='demo') { runDemo(q); return {ok:true,source:'preset_demo'}; }
    setSource(state.cfg.meta?.mode==='anatomy' ? '本地关键词映射 · 非测量' : '实时 Bridge 结果映射');
    state.busy=true;
    ['ask-go','ask-demo','ask-new','report-export'].forEach(id=>{if($(id))$(id).disabled=true;});
    try {
        const response=await fetch('/api/mine/ask',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({text:q,source:mode,threadId:state.threadId}),signal:AbortSignal.timeout(10000)});
        const r=await response.json();
        if (!response.ok || !r.ok) throw new Error(r.error || '提交失败');
        state.runId=r.runId; pushLog('已提交本轮表达');
        const runs=await fetch('/api/mine/runs?threadId='+encodeURIComponent(state.threadId)).then(r=>r.json()).catch(()=>null);
        state.prevTotals=runs?.previous?.totals || null; renderDiff();
        if (state.cfg.meta?.mode==='anatomy') {runRegionMatch(q);return r;}
        await submitToBridge(q); return r;
    } catch(e) {$('ask-out').textContent='提交失败：'+e.message;return null;}
    finally {
        state.busy=false;
        ['ask-go','ask-demo','ask-new','report-export'].forEach(id=>{if($(id))$(id).disabled=false;});
    }
}
function setSource(text) {state.displaySource=text;if($('source-badge'))$('source-badge').textContent=text;}
async function checkAgent() {
    try {
        const h=await fetch('/api/mine/bridge-health',{signal:AbortSignal.timeout(5000)}).then(r=>r.json());
        $('agent-state').textContent=!h.ok ? '智能体未连接' : h.legacyQuarantined ? '连接异常，请重启服务'
            : h.mode==='live' && h.hasKey ? 'live 后端已就绪'
            : h.mode==='live' ? 'live 缺少 Key · 将退回规则' : '确定性规则 · 未调用模型';
    } catch {$('agent-state').textContent='智能体未连接';}
}
function exportReport() {
    const text=['# 来路 MindTrace · 本次记录','来源：'+state.displaySource,
        '内容为对话与认知线索，不是脑测量或诊断。','','## 你的表达',state.question || '（无）',
        '','## 回复',publicReply(state.lastResult?.reply) || '（无回复正文）','','## 按接收顺序记录的站点',
        ...state.journey.map((e,i)=>[(i+1)+'. '+labelOf(e.node)+' · '+(e.provenance || '来源未确认'),
            e.note || '',...(e.evidence || []).map(q=>'原话：'+q)].join('\n')),
        '','未出现的站点不补齐；笔记不代表后端确认；无证据的映射不作为已确认事实。'].join('\n');
    const url=URL.createObjectURL(new Blob([text],{type:'text/markdown;charset=utf-8'}));
    const a=document.createElement('a');a.href=url;a.download='MindTrace-本次记录.md';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
}

/**
 * 解剖视图：这句话碰到了哪些区域，就依次点亮。
 * 说明文字写命中的原词——让"为什么亮"是可核对的，不是给个分数。
 */
function runRegionMatch(text) {
    const matches = matchRegions(text);
    const real = matches.filter(m => !m.baseline);

    if ($('ask-out')) {
        $('ask-out').innerHTML = real.length
            ? `<div>这句话碰到 <b>${real.length}</b> 个部位</div>` +
              `<div class="ti-note">` +
              real.slice(0, 5).map(m => `${escapeHtml(labelOf(m.id))}（${escapeHtml(m.hits.slice(0, 3).join('、'))}）`).join('　') +
              `</div>`
            : '<div class="ti-note">这句话没碰到具体部位，只有「听懂」这一层</div>';
    }

    matches.forEach((m, i) => {
        const t = setTimeout(() => {
            state.engine.activate(m.id, m.intensity);
            pushJourneyRow({
                node: m.id,
                intensity: m.intensity,
                note: m.baseline ? '每句话都会先到这儿（听懂）' : `命中：${m.hits.join('、')}`,
                noteDev: '',
                ts: Date.now(),
            });
        }, 170 * i);
        state.replayTimers.push(t);
    });

    pushLog(`匹配到 ${real.length} 个部位：${real.slice(0, 4).map(m => labelOf(m.id)).join('、') || '（只有基线）'}`);
    diag({ lastRegionMatch: { text, matched: real.map(m => ({ id: m.id, hits: m.hits })) } });
    return matches;
}

/** 交给 MindTrace 桥处理（旁挂：不改变本地历程的开启方式） */
async function submitToBridge(q) {
    $('ask-out').textContent='MindTrace 处理中…';
    try {
        const response=await fetch('/api/mine/turn',{method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({text:q,threadId:state.threadId,runId:state.runId,
                view:state.cfg.meta?.mode==='stations' ? 'system' : 'user'}),signal:AbortSignal.timeout(160000)});
        const j=await response.json();
        if (!response.ok || !j.ok) throw new Error(j.error || '本轮未完成');
        state.lastResult=j;
        $('reply-text').textContent=publicReply(j.reply) || '本轮没有回复正文。';
        const mode=j.mode==='live' ? (j.route==='degraded' ? '模型连接降级' : 'live 后端返回 · 本轮模型调用需执行记录核实')
            : '确定性规则 · 未调用模型';
        $('ask-out').textContent=(j.state?.status==='aborted' ? '已暂停溯源，先照顾当下。' : '本轮已返回。')+' '+mode;
        setSource(mode);
        diag({bridge:{route:j.route,state:j.state,mode:j.mode,events:j.events?.length || 0},streamEvents:j.streamEvents});
        const expected=j.streamEventIds || [],deadline=Date.now()+6000;
        while(expected.some(id=>!state.bridge.seen.has(id)) && Date.now()<deadline) await new Promise(r=>setTimeout(r,100));
        const received=expected.filter(id=>state.bridge.seen.has(id)).length;
        $('event-proof').textContent=expected.length ? '事件通道已收到 '+received+'/'+expected.length+' 条；内部站点和无证据内容会被过滤。'
            : '本轮没有可核对的事件推送，不补造路径。';
        if ((j.events || []).some(e=>e.delivered===false) || received!==expected.length) $('event-proof').textContent+=' 传输不完整，请检查连接。';
        diag({sseProof:{expected:expected.length,received}});
        state.contrastHits=j.contrast?.hits || [];state.contrastMode=j.contrast?.mode || 'none';
        await loadContrast();await checkAgent();return j;
    } catch(e) {
        $('ask-out').textContent='本轮未完成：'+e.message;
        $('event-proof').textContent='未取得完整结果，已有事件不代表分析完成。';
        await checkAgent();return null;
    }
}
async function newThread() {
    if (state.busy) return state.threadId;
    stopTrace();clearPresetTimers();state.activeTrace=null;state.bridge?.disconnect();
    state.threadId='ui-'+crypto.randomUUID();clearJourney();state.engine.reset();
    state.marks.clear();applyMarksToNodeList();state.lastResult=null;state.contrast=null;
    state.contrastHits=[];state.contrastMode='none';state.prevTotals=null;
    $('reply-text').textContent='';$('event-proof').textContent='';
    state.bridge=new EventBridge(handleEvent,setBridgeState,{threadId:state.threadId});state.bridge.connect();
    setSource('实时连接 · 等待输入');await loadContrast();return state.threadId;
}

/** 演示：按真实链路（POST /api/mine/event）依次推 6 步，方便没接智能体时看效果 */
function runDemo(question) {
    setSource('预设演示 · 无模型调用');
    const plan=Object.values(state.cfg.presets || {})[0]?.steps ||
        state.cfg.nodes.filter(n=>n.id!=='core').slice(0,4).map((n,i)=>[n.id,0.6,i*500]);
    plan.filter(([id])=>id!=='core').forEach(([node,intensity,delay])=>{
        state.replayTimers.push(setTimeout(()=>{
            state.engine.activate(node,intensity);
            pushJourneyRow({node,intensity,note:'人工预设，仅用于查看交互效果',provenance:'预设演示 · 无模型调用',source:'demo',ts:Date.now()});
        },delay || 0));
    });
    $('ask-out').textContent='本地预设演示；没有调用智能体，不是对这句话的分析。';
}

function bindAsk() {
    const input = $('ask-input');
    const go = $('ask-go');
    const demo = $('ask-demo');
    const replay = $('j-replay');

    const submit = () => {
        const q = input?.value || '';
        if (!q.trim()) {
            if ($('ask-out')) $('ask-out').innerHTML = '<span class="ti-warn">先写一句</span>';
            return;
        }
        askQuestion(q, 'agent');
    };

    go?.addEventListener('click', submit);
    demo?.addEventListener('click', () => askQuestion(input?.value || '我为什么一开口就想先道歉？', 'demo'));
    $('report-export')?.addEventListener('click',exportReport);
    $('ask-new')?.addEventListener('click', async () => {
        await newThread();
        if ($('ask-out')) $('ask-out').innerHTML = '<div>已开新线程，历史记录独立保存</div>';
    });
    input?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); submit(); }
    });
    replay?.addEventListener('click', replayJourney);
}

/* --------------------------------------------------------- 节点标记 */

function applyMarksToNodeList() {
    document.querySelectorAll('#node-list li').forEach(li => {
        const m = state.marks.get(li.dataset.id);
        li.classList.toggle('marked', !!m);
        const btn = li.querySelector('.mk-btn');
        if (btn) btn.title = m ? `标记：${m}` : '写一句标记';
    });
}

function openMarkEditor(nodeId) {
    state.markTarget = nodeId;
    const box = $('mark-editor');
    if (!box) return;
    box.hidden = false;
    $('mk-node').textContent = labelOf(nodeId);
    const inp = $('mk-text');
    inp.value = state.marks.get(nodeId) || '';
    inp.focus();
    inp.select();
}

function closeMarkEditor() {
    state.markTarget = null;
    const box = $('mark-editor');
    if (box) box.hidden = true;
}

async function saveMark() {
    const node = state.markTarget;
    const text = ($('mk-text')?.value || '').trim();
    if (!node || !text) { closeMarkEditor(); return; }
    const r = await fetch('/api/mine/mark', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ node, text, runId: state.runId, threadId:state.threadId }),
    }).then(r => r.json()).catch(e => ({ ok: false, error: String(e) }));
    if (!r.ok) {
        pushLog(`标记保存失败：${r.error || ''}`);
        return;
    }
    state.marks.set(node, text);
    applyMarksToNodeList();
    closeMarkEditor();
    pushLog(`标记「${labelOf(node)}」：${text}`);
    diag({ lastMark: { node, text } });
}

async function loadMarks() {
    const r = await fetch('/api/mine/marks?threadId='+encodeURIComponent(state.threadId)).then(r => r.json()).catch(() => null);
    if (!r?.ok) return;
    state.marks.clear();
    for (const m of r.marks) state.marks.set(m.node, m.text);  // 后写的覆盖前面的
    applyMarksToNodeList();
}

function bindMarks() {
    $('mk-save')?.addEventListener('click', saveMark);
    $('mk-cancel')?.addEventListener('click', closeMarkEditor);
    $('mk-text')?.addEventListener('keydown', (e) => {
        if (e.key === 'Enter') saveMark();
        if (e.key === 'Escape') closeMarkEditor();
    });
}

/* --------------------------------------------- 纵向对照（同一情境） */

/**
 * 数据来自 MindTrace 的 state.reaction_log（经桥的 /contrast 暴露）。
 * 纪律：只用 confirmed 的采样；**不显示"变化原因"**——原因得在对话里问出来。
 */
async function loadContrast() {
    if (!BRIDGE) {
        const box = $('contrast-list');
        if (box) box.innerHTML = '<span class="j-hint">没配 bridge，对不了照。加 ?bridge=http://127.0.0.1:8170</span>';
        return null;
    }
    const r = await fetch(`${BRIDGE}/contrast?threadId=${encodeURIComponent(state.threadId)}`)
        .then(x => x.json()).catch(() => null);
    if (!r || !r.ok) {
        state.contrast=null;
        const box = $('contrast-list');
        if (box) box.innerHTML = '<span class="j-hint">桥没连上，读不到采样</span>';
        return null;
    }
    state.contrast = r;
    renderContrast();
    diag({ contrast: { records: r.records.length, mode: r.mode, cue: r.cue } });
    return r;
}

function renderContrast() {
    const box = $('contrast-list');
    if (!box) return;
    const c = state.contrast;
    if (!c || !(c.records || []).length) {
        box.innerHTML = '<span class="j-hint">还没有采样。真实使用时会自动累积。</span>';
        $('contrast-badge').textContent = '';
        return;
    }

    const confirmed = c.records.filter(r => r.confirmed);
    const unconfirmed = c.records.length - confirmed.length;
    const hitTriggers = new Set((state.contrastHits || []).map(h => h.trigger));

    // 按 trigger 分组（同一情境的历次反应放一起，这才是"对照"）
    const groups = new Map();
    for (const r of confirmed) {
        if (!groups.has(r.trigger)) groups.set(r.trigger, []);
        groups.get(r.trigger).push(r);
    }

    const html = [...groups.entries()].map(([trigger, rows]) => {
        const hit = hitTriggers.has(trigger);
        return `<div class="ct-group${hit ? ' hit' : ''}">
            <div class="ct-trigger">${escapeHtml(trigger)}
                <span class="ct-count">${rows.length} 次</span>
                ${hit ? '<span class="ct-on">这次对上了</span>' : ''}
            </div>
            ${rows.map(r => `<div class="ct-row">
                <span class="ct-period">${escapeHtml(r.period || '时间不详')}</span>
                <span class="ct-react">${escapeHtml(r.reaction || '')}</span>
                ${r.layer4 ? `<span class="ct-layer4">${escapeHtml(r.layer4)}</span>` : ''}
            </div>`).join('')}
        </div>`;
    }).join('');

    box.innerHTML = html +
        (unconfirmed
            ? `<div class="j-hint">另有 ${unconfirmed} 条未确认的采样，不参与对照（未确认的是系统的猜测）</div>`
            : '') +
        `<div class="j-hint">两次之间不一样在哪，得你自己说——系统不替你解释</div>`;

    const mode = state.contrastMode || c.mode;
    $('contrast-badge').textContent = mode === 'strong'
        ? '强对照'
        : mode === 'weak' ? '弱对照（先确认是不是同一件事）' : '';
}

/* --------------------------------------------- C 档：评测轨迹回放 */

const VERDICT_LABEL = { PASS: '通过', KNOWN_GAP: '已知缺口', FAIL: '未通过', UNRUN: '模型档未跑', NOCHECK: '无自动判定' };
const VERDICT_CLASS = { PASS: 'v-pass', KNOWN_GAP: 'v-gap', FAIL: 'v-fail', UNRUN: 'v-unrun', NOCHECK: 'v-unrun' };

async function loadTraces() {
    const r = await fetch('/api/mine/traces').then(r => r.json()).catch(() => null);
    if (!r || !r.ok) {
        $('trace-count').textContent = r?.error ? '（无）' : '（无）';
        return;
    }
    state.traces = r.traces || [];
    const groups = [...new Set(state.traces.map(t => t.group).filter(Boolean))];
    const sel = $('trace-group');
    if (sel) {
        sel.innerHTML = '<option value="">全部组</option>' +
            groups.map(g => `<option value="${escapeHtml(g)}">${escapeHtml(g)}</option>`).join('');
    }
    renderTraceList();
    diag({ traces: state.traces.length });
}

function renderTraceList() {
    const ul = $('trace-list');
    if (!ul) return;
    const g = $('trace-group')?.value || '';
    const rows = g ? state.traces.filter(t => t.group === g) : state.traces;
    $('trace-count').textContent = `${rows.length} 条`;
    ul.innerHTML = rows.map(t => `
        <li class="tr-row${state.activeTrace === t.traceId ? ' on' : ''}" data-id="${escapeHtml(t.traceId)}">
            <span class="tr-name">${escapeHtml(t.caseId)} · ${escapeHtml((state.devMode && t.descDev) ? t.descDev : (t.desc || ''))}</span>
            <span class="v-badge ${VERDICT_CLASS[t.verdict] || 'v-unrun'}">${escapeHtml(VERDICT_LABEL[t.verdict] || t.verdict)}</span>
            <span class="tr-id">${(t.events || []).length} 步${t.partial ? ' · 仅确定性段' : ''}</span>
        </li>`).join('');
    ul.querySelectorAll('.tr-row').forEach(li => {
        li.addEventListener('click', () => {
            const t = state.traces.find(x => x.traceId === li.dataset.id);
            if (t) playTrace(t);
        });
    });
}

function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/** 回放一条轨迹：清空历程，再按固定节奏把事件打进去 */
function playTrace(t) {
    if(state.busy)return;
    stopTrace();clearPresetTimers();clearJourney();
    setSource(t.provenance || '历史回放 · 非实时分析');
    state.activeTrace = t.traceId;
    state.runStart = Date.now();
    state.question = '';
    renderTraceList();

    const checks = (t.checks || []);
    const okN = checks.filter(c => c.ok).length;
    const info = $('trace-info');
    if (info) {
        info.hidden = false;
        // 用户可见口径：只说结论与原文；状态字段（status/risk/layer）只在开发者视图出现
        const devLine = state.devMode
            ? `<div>状态：${t.state?.status ?? '—'} / 风险 ${t.state?.risk ?? '—'} / ${t.state?.layer ?? '—'}</div>`
            : `<div>结论：<b>${escapeHtml(VERDICT_LABEL[t.verdict] || t.verdict)}</b>${t.partial ? '（只跑了不需要模型的部分）' : ''}</div>`;
        info.innerHTML =
            `<div><b>${escapeHtml(t.caseId)}</b> · ${escapeHtml(t.group || '')}</div>` +
            (state.devMode && t.text ? `<div class="tr-quote">「${escapeHtml(t.text)}」</div>` : '') +
            (state.devMode ? `<div>落点：<b>${escapeHtml(labelOf(t.route))}</b></div>` : '') +
            devLine +
            (checks.length ? `<div>断言：${okN}/${checks.length} 通过</div>` : '<div class="tr-note">该组无自动判定（只看回复正文）</div>') +
            `<div class="tr-note">节奏为示意：确定性轨迹本身没有时间戳</div>`;
    }

    const events = t.events || [];
    events.forEach((e, i) => {
        const timer = setTimeout(() => {
            let evt={node:e.stage,intensity:e.intensity,note:e.note,ts:Date.now(),origin:'evaluation',provenance:t.provenance || '历史评测回放'};
            if(state.cfg.meta?.mode==='user-mind')evt=userEvent(evt,t.text || '');
            if(!evt)return;
            state.engine.activate(evt.node,evt.intensity);pushJourneyRow(evt);
        }, 620 * i);
        state.replayTimers.push(timer);
    });
    pushLog(`回放 <b>${escapeHtml(t.caseId)}</b> · ${events.length} 步`);
    diag({ lastTrace: { caseId: t.caseId, steps: events.length, verdict: t.verdict } });
}

function stopTrace() {
    state.replayTimers.forEach(x => clearTimeout(x));
    state.replayTimers = [];
}

function bindTraces() {
    $('trace-group')?.addEventListener('change', renderTraceList);
    $('trace-stop')?.addEventListener('click', () => {
        stopTrace();
        pushLog('已停止回放');
    });
}

/* -------------------------------------------------------------- 渲染循环 */

function animate() {
    requestAnimationFrame(animate);
    const dt = Math.min(state.clock.getDelta(), 0.1);

    const pulses = state.engine.update(dt);
    for (const p of pulses) state.net.spawnPulse(p.from, p.to, p.amount);
    state.net.applyActivity(state.engine);
    state.net.update(dt);
    state.scene3d.render();

    // 界面上的活动条（低频刷新，省 CPU）
    state.frames++;
    if (state.frames % 6 === 0) {
        const list = $('node-list');
        if (list) {
            for (const li of list.children) {
                const id = li.dataset.id;
                const bar = li.querySelector('.n-bar i');
                if (bar) bar.style.width = `${Math.round(state.engine.get(id) * 100)}%`;
            }
        }
    }
    // FPS
    state.fpsAcc = (state.fpsAcc || 0) + dt;
    state.fpsN = (state.fpsN || 0) + 1;
    if (state.fpsAcc >= 1) {
        state.fps = Math.round(state.fpsN / state.fpsAcc);
        state.fpsAcc = 0; state.fpsN = 0;
        diag({ fps: state.fps, frames: state.frames, engine: state.engine.snapshot() });
    }
}

/* ------------------------------------------------------------------ 启动 */

async function boot() {
    try {
        setProgress(0.02, '读取神经系统配置…');
        const cfgUrl = params.get('config') || './config/user-mind.json';
        const cfg = await fetch(cfgUrl).then(r => {
            if (!r.ok) throw new Error(`配置读取失败 HTTP ${r.status} (${cfgUrl})`);
            return r.json();
        });
        state.cfg = cfg;
        document.title='来路 MindTrace · 认知溯源';
        document.querySelector('[data-toggle="dev"]').hidden=!DEBUG;
        document.querySelector('.brand h1').textContent='来路 MindTrace';
        diag({
            stage: 'config',
            status: 'loading-shell',
            config: cfgUrl,
            mode: cfg.meta?.mode || 'simulation',
            nodes: cfg.nodes.length,
            edges: cfg.edges.length,
            presets: Object.keys(cfg.presets || {}).length,
        });

        // 推断模式：界面上必须常驻「非测量」声明，不能只写在文档里
        if (cfg.meta?.disclaimer) {
            const d = document.getElementById('disclaimer');
            if (d) {
                d.textContent = cfg.meta.disclaimer;
                d.hidden = false;
                d.title = cfg.meta.note || '';
            }
        }
        const sub = document.getElementById('brand-sub');
        if (sub && cfg.meta?.name) sub.textContent = cfg.meta.name;

        state.scene3d = new Scene3D($('viewport'));
        const shell = await state.scene3d.loadShell((p, text) => setProgress(0.02 + p * 0.9, text));
        diag({ shellVerts: shell.verts, shellLoadMs: shell.ms });

        setProgress(0.95, '构建神经网络…');
        state.net = new NetworkView(state.scene3d.scene, cfg, shell.matrix);
        state.engine = new ActivityEngine(cfg,{...cfg.simulation,...(cfg.meta?.mode==='user-mind' ? {spread:0} : {})});
        if(cfg.meta?.mode==='user-mind') {
            state.net.setEdgesVisible(false);
            document.querySelector('[data-toggle="edges"]').classList.remove('active');
            $('s-spread').value=0;$('s-spread').disabled=true;$('v-spread').textContent='0（仅事件驱动）';
            $('disclaimer').textContent='认知线索可视化 · 不是脑成像或诊断 · 未确认映射不作为事实';
            $('disclaimer').hidden=false;
        }

        buildNodeList();
        buildLegend();
        buildPresets();
        bindControls();
        bindAsk();
        bindMarks();
        loadMarks();
        bindTraces();
        loadTraces();
        loadContrast();

        // 推断模式（配置带 stateMap）才显示语言推演框
        if (Array.isArray(cfg.stateMap) && cfg.stateMap.length) {
            const ti = document.getElementById('textinfer');
            if (ti) ti.hidden = false;
            bindTextInfer();
        }

        state.bridge = new EventBridge(handleEvent, setBridgeState, {threadId:state.threadId});
        state.bridge.connect();
        checkAgent();

        setProgress(1, '就绪');
        hideLoading();
        setStatus('ready');
        diag({
            stage: 'ready',
            readyAt: Date.now(),
            bootMs: Date.now() - (DIAG.startedAt || Date.now()),
            canvas: {
                w: state.scene3d.renderer.domElement.width,
                h: state.scene3d.renderer.domElement.height,
            },
        });
        pushLog('界面已就绪 · '+cfg.nodes.length+' 个展示节点');

        animate();

        // 自动化自检：触发一条回路，稍后把状态写进 #selftest
        if (SELFTEST) {
            setTimeout(() => runPreset('工具调用'), 200);
            setTimeout(() => {
                const snap = state.engine.snapshot();
                const res = {
                    ok: snap.total > 0.15 && snap.active.length >= 2 && DIAG.errors.length === 0,
                    snapshot: snap,
                    frames: state.frames,
                    fps: state.fps,
                    loadMs: shell.ms,
                    shellVerts: shell.verts,
                    bridge: DIAG.bridge,
                    errors: DIAG.errors,
                };
                document.getElementById('selftest').textContent = JSON.stringify(res);
                document.title = `SELFTEST ${res.ok ? 'PASS' : 'FAIL'}`;
                diag({ selftest: res });
            }, 2200);
        }

        // 暴露给调试/智能体脚本
        window.__neural = {
            trigger,
            runPreset,
            snapshot: () => state.engine.snapshot(),
            state,
            // v3：一次历程 + 标记
            ask: askQuestion,
            replay: replayJourney,
            journey: () => state.journey.map(e => ({ node: e.node, intensity: e.intensity, note: e.note })),
            clearJourney,
            marks: () => Object.fromEntries(state.marks),
            mark: async (node, text) => {
                state.markTarget = node;
                const inp = document.getElementById('mk-text');
                if (inp) inp.value = text;
                await saveMark();
                return Object.fromEntries(state.marks);
            },
            // 解剖视图：直接喂一句话
            regionMatch: (t) => runRegionMatch(t),
            // C 档：轨迹回放
            traces: () => state.traces.map(t => ({ caseId: t.caseId, verdict: t.verdict, steps: (t.events || []).length })),
            playTrace: (caseId) => {
                const t = state.traces.find(x => x.caseId === caseId);
                if (!t) return null;
                playTrace(t);
                return { caseId: t.caseId, steps: (t.events || []).length };
            },
            contrast: () => ({ records: (state.contrast?.records || []).length, hits: (state.contrastHits || []).length, mode: state.contrast?.mode }),
            reloadContrast: loadContrast,
            setDevMode: (on) => { state.devMode = DEBUG && !!on; buildNodeList(); rerenderJourney(); },
        };
        window.__THREE = THREE;
        // 探针用：直接喂文本
        window.__neural.textInfer = (text) => {
            const input = document.getElementById('ti-input');
            if (input) input.value = text;
            return state.runTextInfer ? state.runTextInfer() : null;
        };
    } catch (err) {
        console.error(err);
        DIAG.errors.push('boot: ' + (err && err.message ? err.message : String(err)));
        setStatus('error');
        diag({ stage: 'failed' });
        const tx = document.getElementById('load-text');
        if (tx) tx.textContent = '启动失败：' + (err?.message || err);
    }
}

boot();


window.addEventListener('pagehide',()=>{state.bridge?.disconnect();stopTrace();clearPresetTimers();});
