/**
 * network.js —— 神经系统可视化层：节点（核心球 + 光晕 + 标签）、连线、沿边脉冲
 * 位置来自 config 的解剖坐标，经 rasToWorldMatrix 映射到世界坐标。
 */
import * as THREE from 'three';

const NODE_RADIUS = 4.2;

const GRADIENT = [
    [0.00, new THREE.Color('#1a1a2e')],
    [0.15, new THREE.Color('#2a4a6e')],
    [0.30, new THREE.Color('#00aaff')],
    [0.50, new THREE.Color('#00ff88')],
    [0.70, new THREE.Color('#ffff00')],
    [0.85, new THREE.Color('#ff8800')],
    [1.00, new THREE.Color('#ff2200')],
];

const GROUP_LABEL = {
    input: '输入',
    memory: '记忆',
    core: '核心',
    action: '行动',
    meta: '元认知',
    hub: '中枢',
};

function activityColor(a) {
    const t = Math.max(0, Math.min(1, a));
    for (let i = 0; i < GRADIENT.length - 1; i++) {
        const [t1, c1] = GRADIENT[i];
        const [t2, c2] = GRADIENT[i + 1];
        if (t >= t1 && t <= t2) {
            const k = (t - t1) / (t2 - t1 || 1);
            return c1.clone().lerp(c2, k);
        }
    }
    return GRADIENT[GRADIENT.length - 1][1].clone();
}

/** 径向渐变贴图，用作光晕 / 脉冲 */
function glowTexture(size = 128) {
    const cv = document.createElement('canvas');
    cv.width = cv.height = size;
    const ctx = cv.getContext('2d');
    const g = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
    g.addColorStop(0.0, 'rgba(255,255,255,1)');
    g.addColorStop(0.25, 'rgba(255,255,255,0.65)');
    g.addColorStop(0.55, 'rgba(255,255,255,0.18)');
    g.addColorStop(1.0, 'rgba(255,255,255,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, size, size);
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    return tex;
}

/** 中文字标签贴图 */
function labelTexture(text, color) {
    const pad = 16;
    const cv = document.createElement('canvas');
    const ctx = cv.getContext('2d');
    const font = 'bold 52px "Microsoft YaHei", "PingFang SC", sans-serif';
    ctx.font = font;
    const w = Math.ceil(ctx.measureText(text).width) + pad * 2;
    const h = 76;
    cv.width = w;
    cv.height = h;
    const c2 = cv.getContext('2d');
    c2.font = font;
    c2.textAlign = 'center';
    c2.textBaseline = 'middle';
    c2.shadowColor = color;
    c2.shadowBlur = 18;
    c2.fillStyle = color;
    c2.fillText(text, w / 2, h / 2);
    c2.shadowBlur = 0;
    c2.fillStyle = 'rgba(255,255,255,0.92)';
    c2.fillText(text, w / 2, h / 2);
    const tex = new THREE.CanvasTexture(cv);
    tex.colorSpace = THREE.SRGBColorSpace;
    return { tex, aspect: w / h };
}

export class NetworkView {
    /**
     * @param {THREE.Scene} scene
     * @param {object} cfg 神经系统配置
     * @param {THREE.Matrix4} matrix RAS->world
     */
    constructor(scene, cfg, matrix) {
        this.scene = scene;
        this.cfg = cfg;
        this.matrix = matrix;

        this.group = new THREE.Group();
        scene.add(this.group);

        this.nodes = new Map();
        this.edgeList = [];
        this.pulses = [];
        this.pulsePool = [];
        this.labelsVisible = false;
        this.edgesVisible = true;
        this.glowSpread = .055;

        this.glowTex = glowTexture();
        this.build();
    }

    build() {
        // ---- 节点 ----
        const coreGeo = new THREE.SphereGeometry(NODE_RADIUS, 22, 16);
        for (const n of this.cfg.nodes) {
            const pos = new THREE.Vector3(n.position[0], n.position[1], n.position[2])
                .applyMatrix4(this.matrix);
            const base = new THREE.Color(n.color || '#00d4ff');

            const core = new THREE.Mesh(coreGeo, new THREE.MeshBasicMaterial({
                color: base.clone(),
                toneMapped: false,
            }));
            core.position.copy(pos);
            core.userData.nodeId = n.id;
            this.group.add(core);

            const halo = new THREE.Sprite(new THREE.SpriteMaterial({
                map: this.glowTex,
                color: base.clone(),
                transparent: true,
                opacity: 0.45,
                blending: THREE.AdditiveBlending,
                depthWrite: false,
                depthTest: false,
                toneMapped: false,
            }));
            halo.position.copy(pos);
            halo.scale.setScalar(26);
            this.group.add(halo);

            const lb = labelTexture(n.label, n.color || '#00d4ff');
            const label = new THREE.Sprite(new THREE.SpriteMaterial({
                map: lb.tex,
                transparent: true,
                opacity: 0.9,
                depthWrite: false,
                depthTest: false,
                toneMapped: false,
            }));
            const lh = 13;
            label.scale.set(lh * lb.aspect, lh, 1);
            label.position.copy(pos).add(new THREE.Vector3(0, NODE_RADIUS + 11, 0));
            label.visible = false;
            this.group.add(label);

            this.nodes.set(n.id, {
                cfg: n,
                base,
                pos,
                core,
                halo,
                label,
                activity: 0,
                hover: false,
            });
        }

        // ---- 连线 ----
        for (const e of this.cfg.edges) {
            const a = this.nodes.get(e.from);
            const b = this.nodes.get(e.to);
            if (!a || !b) continue;
            const geo = new THREE.BufferGeometry().setFromPoints([a.pos.clone(), b.pos.clone()]);
            const mat = new THREE.LineBasicMaterial({
                color: 0x2a5d8a,
                transparent: true,
                opacity: 0.22,
                blending: THREE.AdditiveBlending,
                depthWrite: false,
                toneMapped: false,
            });
            const line = new THREE.Line(geo, mat);
            this.group.add(line);
            this.edgeList.push({ from: e.from, to: e.to, weight: e.weight, line, mat, a, b });
        }
    }

    /** 每帧按活动量刷新节点与连线外观 */
    applyActivity(engine) {
        for (const [id, node] of this.nodes) {
            const a = engine.get(id);
            node.activity = a;

            const col = activityColor(a);
            node.core.material.color.copy(node.base).lerp(col, Math.min(1, a * 1.15));
            if (this.cfg.meta?.mode === 'anatomy')
                node.core.material.color.multiplyScalar(.25 + .75 * a + (node.hover ? .15 : 0));
            if (this.cfg.meta?.mode === 'user-mind' && a === 0)
                node.core.material.color.multiplyScalar(node.hover ? 0.3 : 0.18);
            const s = 1 + a * 0.85 + (node.hover ? 0.35 : 0);
            node.core.scale.setScalar(s);

            node.halo.material.color.copy(node.base).lerp(col, Math.min(1, a * 1.3));
            node.halo.material.opacity = 0.30 + a * 0.62 + (node.hover ? 0.2 : 0);
            if (this.cfg.meta?.mode === 'anatomy')
                node.halo.material.opacity = .035 + a * .85 + (node.hover ? .12 : 0);
            if (this.cfg.meta?.mode === 'user-mind')
                node.halo.material.opacity = a * 0.62 + (node.hover ? 0.08 : 0);
            node.halo.scale.setScalar(24 + a * (24 + this.glowSpread * 360) + (node.hover ? 10 : 0));
        }

        for (const e of this.edgeList) {
            const a = Math.max(e.a.activity, e.b.activity);
            e.mat.opacity = this.edgesVisible ? (0.10 + a * 0.72) : 0;
            e.mat.color.copy(new THREE.Color(0x2a5d8a)).lerp(activityColor(a), Math.min(1, a * 1.2));
        }
    }

    /** 沿边发射一颗脉冲光点 */
    spawnPulse(from, to, amount = 1, duration = .42) {
        const A = this.nodes.get(from);
        const B = this.nodes.get(to);
        if (!A || !B) return null;

        let sprite = this.pulsePool.pop();
        if (!sprite) {
            sprite = new THREE.Sprite(new THREE.SpriteMaterial({
                map: this.glowTex,
                transparent: true,
                blending: THREE.AdditiveBlending,
                depthWrite: false,
                depthTest: false,
                toneMapped: false,
            }));
            this.group.add(sprite);
            sprite.userData.trail=Array.from({length:4},()=>{
                const tail=new THREE.Sprite(sprite.material.clone());
                this.group.add(tail);return tail;
            });
        }
        sprite.visible = this.edgesVisible;
        sprite.material.opacity = 0.9;
        sprite.material.color.copy(activityColor(Math.min(1, amount * 12 + 0.45)));
        sprite.scale.setScalar(7 + Math.min(9, amount * 40));
        sprite.position.copy(A.pos);

        const p = { sprite, trail:sprite.userData.trail, from: A.pos, to: B.pos, t: 0, dur: duration, amount };
        p.trail.forEach(t=>{t.visible=false;t.material.color.copy(sprite.material.color);});
        this.pulses.push(p);
        if (this.pulses.length > 260) {
            const old = this.pulses.shift();
            this.recyclePulse(old);
        }
        return p;
    }

    update(dt) {
        // 脉冲推进
        for (let i = this.pulses.length - 1; i >= 0; i--) {
            const p = this.pulses[i];
            p.t += dt / p.dur;
            if (p.t >= 1) {
                this.recyclePulse(p);
                this.pulses.splice(i, 1);
                continue;
            }
            const k = p.t * p.t * (3 - 2 * p.t); // smoothstep
            p.sprite.position.lerpVectors(p.from, p.to, k);
            p.sprite.material.opacity = 0.95 * (1 - Math.abs(k - 0.5) * 1.2);
            p.trail.forEach((tail,j)=>{
                const t=p.t-(j+1)*.045;
                tail.visible=this.edgesVisible && t>0;
                tail.position.lerpVectors(p.from,p.to,Math.max(0,t*t*(3-2*t)));
                tail.scale.setScalar(12-j*1.6);
                tail.material.opacity=.55-j*.1;
            });
        }
    }

    recyclePulse(p){
        p.sprite.visible=false;p.trail.forEach(t=>t.visible=false);
        this.pulsePool.push(p.sprite);
    }

    clearPulses(){this.pulses.forEach(p=>this.recyclePulse(p));this.pulses=[];}

    setLabelsVisible(v) {
        this.labelsVisible = v;
        for (const { label } of this.nodes.values()) label.visible = v;
    }

    setEdgesVisible(v) {
        this.edgesVisible = v;
        for(const p of this.pulses){p.sprite.visible=v;p.trail.forEach((t,j)=>t.visible=v && p.t>(j+1)*.045);}
        for (const e of this.edgeList) {
            e.line.visible = v;
            if (!v) e.mat.opacity = 0;
        }
    }

    setNodeHover(id, on) {
        const n = this.nodes.get(id);
        if (n) n.hover = on;
    }

    /** 拾取：返回命中的 nodeId */
    raycast(raycaster) {
        const cores = [...this.nodes.values()]
            .filter(n => true)
            .map(n => n.core);
        const hit = raycaster.intersectObjects(cores, false)[0];
        return hit ? hit.object.userData.nodeId : null;
    }

    /** 节点在屏幕上的位置（用于 HTML 提示框跟随） */
    projectToScreen(id, camera) {
        const n = this.nodes.get(id);
        if (!n) return null;
        const v = n.pos.clone().project(camera);
        return {
            x: (v.x * 0.5 + 0.5) * window.innerWidth,
            y: (-v.y * 0.5 + 0.5) * window.innerHeight,
        };
    }

    groupNameOf(id) {
        const n = this.nodes.get(id);
        return n ? (GROUP_LABEL[n.cfg.group] || n.cfg.group) : '';
    }
}

export { GROUP_LABEL, activityColor };
