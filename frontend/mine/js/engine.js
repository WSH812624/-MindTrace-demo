/**
 * engine.js —— 神经活动传播引擎（纯逻辑，不依赖 three.js，便于单独测试）
 *
 * 模型：每个节点持有 0..1 的活动量；每帧先按 decay 指数衰减，
 * 再沿有向加权边把活动扩散给下游（spread × weight）。
 * 与父项目 RegionalActivity 的思路一致，但改成配置驱动 + 返回边脉冲事件。
 */

export class ActivityEngine {
    /**
     * @param {object} cfg 配置对象
     * @param {Array<{id:string}>} cfg.nodes
     * @param {Array<{from:string,to:string,weight:number}>} cfg.edges
     * @param {object} [sim] {decay, spread, threshold}
     */
    constructor(cfg, sim = {}) {
        this.decay = sim.decay ?? 0.965;
        this.spread = sim.spread ?? 0.055;
        this.threshold = sim.threshold ?? 0.02;
        this.timeScale = 1;

        this.ids = cfg.nodes.map(n => n.id);
        this.activity = new Map(this.ids.map(id => [id, 0]));

        // 邻接表：from -> [{to, weight}]
        this.adj = new Map(this.ids.map(id => [id, []]));
        this.edges = [];
        for (const e of cfg.edges) {
            if (!this.adj.has(e.from) || !this.activity.has(e.to)) continue;
            this.adj.get(e.from).push({ to: e.to, weight: e.weight });
            this.edges.push({ from: e.from, to: e.to, weight: e.weight });
        }

        this.frameCount = 0;
        this.peak = new Map(this.ids.map(id => [id, 0]));
    }

    /** 触发一次放电 */
    activate(id, intensity = 1.0) {
        if (!this.activity.has(id)) return false;
        const cur = this.activity.get(id);
        this.activity.set(id, Math.min(1.0, cur + intensity));
        return true;
    }

    /** 直接设定活动量（用于"状态快照"型输入，而非脉冲型事件） */
    setActivity(id, value) {
        if (!this.activity.has(id)) return false;
        const v = Number(value);
        if (Number.isNaN(v)) return false;
        this.activity.set(id, Math.max(0, Math.min(1.0, v)));
        if (this.activity.get(id) > (this.peak.get(id) || 0)) this.peak.set(id, this.activity.get(id));
        return true;
    }

    get(id) { return this.activity.get(id) || 0; }

    /** 当前最活跃的节点（用于状态栏 / 自动化检查） */
    top(n = 3) {
        return [...this.activity.entries()]
            .sort((a, b) => b[1] - a[1])
            .slice(0, n)
            .map(([id, v]) => ({ id, activity: Number(v.toFixed(3)) }));
    }

    total() {
        let sum = 0;
        for (const v of this.activity.values()) sum += v;
        return sum;
    }

    /**
     * 推进一步
     * @param {number} dt 秒
     * @returns {Array<{from:string,to:string,amount:number}>} 本帧需要发出脉冲的边
     */
    update(dt) {
        const scaled = dt * this.timeScale;
        if (scaled <= 0) return [];
        // 以 60fps 为基准归一化，保证不同帧率下衰减手感一致
        const f = Math.min(scaled * 60, 4);

        const decayF = Math.pow(this.decay, f);

        // 1) 衰减
        for (const [id, v] of this.activity) {
            let a = v * decayF;
            if (a < this.threshold) a = 0;
            this.activity.set(id, a);
        }

        // 2) 收集扩散
        const pending = new Map();
        const pulses = [];
        for (const [from, targets] of this.adj) {
            const src = this.activity.get(from);
            if (src <= 0.001) continue;
            for (const { to, weight } of targets) {
                const amount = src * weight * this.spread * f;
                if (amount <= 0) continue;
                pending.set(to, (pending.get(to) || 0) + amount);
                if (amount > 0.0045) pulses.push({ from, to, amount });
            }
        }

        // 3) 加上汇入活动
        for (const [id, add] of pending) {
            const v = Math.min(1.0, this.activity.get(id) + add);
            this.activity.set(id, v);
            if (v > (this.peak.get(id) || 0)) this.peak.set(id, v);
        }

        this.frameCount++;
        return pulses;
    }

    reset() {
        for (const id of this.ids) this.activity.set(id, 0);
    }

    setSpeed(x) { this.timeScale = Math.max(0.05, Math.min(5, x)); }
    setDecay(d) { this.decay = Math.max(0.5, Math.min(0.9999, d)); }
    setSpread(s) { this.spread = Math.max(0, Math.min(0.5, s)); }

    /** 快照，给自动化检查用 */
    snapshot() {
        return {
            frames: this.frameCount,
            total: Number(this.total().toFixed(3)),
            active: [...this.activity.entries()]
                .filter(([, v]) => v >= 0.08)
                .map(([id, v]) => ({ id, v: Number(v.toFixed(3)) }))
                .sort((a, b) => b.v - a.v),
        };
    }
}
