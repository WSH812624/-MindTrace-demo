/**
 * scene3d.js —— 场景 / 相机 / 辉光后处理 / 脑壳外壳
 *
 * 坐标处理：OBJ 是 FreeSurfer surface RAS（x右+ y前+ z上+，单位 mm）。
 * 为了做成 Y 轴朝上的常规三维场景，用旋转矩阵 R 把 RAS 映射到世界坐标：
 *     world.x = -ras.x   （左脑 -> 屏幕右，放射学习惯）
 *     world.y =  ras.z   （上 -> 上）
 *     world.z =  ras.y   （前 -> 朝向相机）
 * 再把整体平移到原点（绕脑壳包围盒中心）。
 * 节点坐标同样过这个矩阵，所以配置里写原始解剖坐标就行。
 */

import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { OBJLoader } from 'three/addons/loaders/OBJLoader.js';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';

const SHELL_FILES = [
    { url: '/human/models/pial_Full_obj/lh.pial.obj', label: '左半球' },
    { url: '/human/models/pial_Full_obj/rh.pial.obj', label: '右半球' },
];

/** RAS -> world 的旋转（行列式 +1，纯旋转，不镜像翻转大脑本身） */
export function rasToWorldMatrix(center) {
    const m = new THREE.Matrix4();
    // R
    m.set(
        -1, 0, 0, 0,
         0, 0, 1, 0,
         0, 1, 0, 0,
         0, 0, 0, 1
    );
    // T(-center) 后乘，即先平移再旋转
    const t = new THREE.Matrix4().makeTranslation(-center.x, -center.y, -center.z);
    return m.multiply(t);
}

async function fetchTextWithProgress(url, onBytes) {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`加载失败 ${url} (HTTP ${res.status})`);
    const total = Number(res.headers.get('content-length')) || 0;
    if (!res.body || !res.body.getReader) {
        const txt = await res.text();
        onBytes(txt.length, total || txt.length);
        return txt;
    }
    const reader = res.body.getReader();
    const chunks = [];
    let received = 0;
    for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        chunks.push(value);
        received += value.length;
        onBytes(received, total);
    }
    // 合并后一次性解码，避免多字节字符被切断
    const all = new Uint8Array(received);
    let off = 0;
    for (const c of chunks) { all.set(c, off); off += c.length; }
    return new TextDecoder('utf-8').decode(all);
}

export class Scene3D {
    constructor(container) {
        this.container = container;
        this.shellVisible = true;
        this.shellGroup = new THREE.Group();
        this.shellGroup.matrixAutoUpdate = false;

        this.scene = new THREE.Scene();
        this.scene.background = new THREE.Color(0x06070c);
        this.scene.fog = new THREE.FogExp2(0x06070c, 0.0016);

        const w = container.clientWidth || window.innerWidth;
        const h = container.clientHeight || window.innerHeight;

        this.camera = new THREE.PerspectiveCamera(38, w / h, 1, 4000);
        this.camera.position.set(57, 88, 298);
        this.camera.up.set(0, 1, 0);

        this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
        this.renderer.setSize(w, h);
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
        this.renderer.toneMappingExposure = 1.05;
        container.appendChild(this.renderer.domElement);

        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.06;
        this.controls.rotateSpeed = 0.55;
        this.controls.zoomSpeed = 0.8;
        this.controls.minDistance = 80;
        this.controls.maxDistance = 900;
        this.controls.autoRotateSpeed = 0.45;

        // 后处理：只加辉光，保证发光节点有光晕
        this.composer = new EffectComposer(this.renderer);
        this.composer.addPass(new RenderPass(this.scene, this.camera));
        this.bloom = new UnrealBloomPass(new THREE.Vector2(w, h), 0.75, 0.85, 0.22);
        this.composer.addPass(this.bloom);

        // 灯光（脑壳用 Phong 材质，需要一点方向光）
        this.scene.add(new THREE.AmbientLight(0x8899bb, 1.1));
        const key = new THREE.DirectionalLight(0xbfd8ff, 1.3);
        key.position.set(140, 180, 220);
        this.scene.add(key);
        const rim = new THREE.DirectionalLight(0x4a7dff, 0.7);
        rim.position.set(-180, -120, -160);
        this.scene.add(rim);

        this.scene.add(this.shellGroup);

        this.contextLost = false;
        this.renderer.domElement.addEventListener('webglcontextlost', (e) => {
            e.preventDefault();
            this.contextLost = true;
            this.onContextChange?.('lost');
        });
        this.renderer.domElement.addEventListener('webglcontextrestored', () => {
            this.contextLost = false;
            this.onContextChange?.('restored');
        });
        window.addEventListener('resize', () => this.resize());
    }

    resize() {
        const w = this.container.clientWidth || window.innerWidth;
        const h = this.container.clientHeight || window.innerHeight;
        if (w <= 0 || h <= 0) return;
        this.camera.aspect = w / h;
        this.camera.updateProjectionMatrix();
        this.renderer.setSize(w, h);
        this.composer.setSize(w, h);
        this.bloom.setSize(w, h);
    }

    /**
     * 载入脑壳网格，返回 {matrix, verts, ms}
     * @param {(p:number,text:string)=>void} onProgress
     */
    async loadShell(onProgress = () => {}) {
        const t0 = performance.now();
        const loader = new OBJLoader();
        const box = new THREE.Box3();
        let verts = 0;

        const byteProgress = new Map();
        const report = (label) => {
            let loaded = 0, total = 0;
            for (const v of byteProgress.values()) { loaded += v.loaded; total += v.total; }
            const p = total > 0 ? Math.min(1, loaded / total) : 0;
            onProgress(p * 0.95, `正在载入${label}… ${(loaded / 1048576).toFixed(1)} MB`);
            return p;
        };

        for (const f of SHELL_FILES) {
            byteProgress.set(f.url, { loaded: 0, total: 1 });
            const text = await fetchTextWithProgress(f.url, (loaded, total) => {
                byteProgress.set(f.url, { loaded, total: total || loaded || 1 });
                report(f.label);
            });
            const obj = loader.parse(text);
            obj.traverse((child) => {
                if (child.isMesh && child.geometry?.attributes?.position) {
                    verts += child.geometry.attributes.position.count;
                    child.geometry.computeBoundingBox();
                    box.union(child.geometry.boundingBox.clone().applyMatrix4(child.matrixWorld));
                    // 双层材质：极淡实体 + 线框，做“颅骨幽灵”效果
                    const solid = new THREE.MeshPhongMaterial({
                        color: 0x1b3358,
                        transparent: true,
                        opacity: 0.055,
                        depthWrite: false,
                        side: THREE.DoubleSide,
                        shininess: 12,
                    });
                    const wire = new THREE.MeshBasicMaterial({
                        color: 0x2b6fa8,
                        wireframe: true,
                        transparent: true,
                        opacity: 0.085,
                        depthWrite: false,
                    });
                    // OBJLoader 每个 mesh 只有一个材质，这里拆成「实体 + 线框」两个 mesh 叠放
                    const wireMesh = new THREE.Mesh(child.geometry, wire);
                    wireMesh.position.copy(child.position);
                    wireMesh.rotation.copy(child.rotation);
                    wireMesh.scale.copy(child.scale);
                    child.material = solid;
                    this.shellGroup.add(child);
                    this.shellGroup.add(wireMesh);
                }
            });
        }

        const center = box.getCenter(new THREE.Vector3());
        const size = box.getSize(new THREE.Vector3());
        const matrix = rasToWorldMatrix(center);
        this.shellGroup.matrix.copy(matrix);
        this.shellGroup.matrixWorldNeedsUpdate = true;

        this.centerRas = center;
        this.sizeRas = size;
        this.matrix = matrix;

        const ms = Math.round(performance.now() - t0);
        onProgress(1, `脑壳就绪 · ${verts.toLocaleString()} 顶点`);
        return { matrix, verts, ms, centerRas: center, sizeRas: size };
    }

    setShellVisible(v) {
        this.shellVisible = v;
        this.shellGroup.visible = v;
    }

    setAutoRotate(v) {
        this.controls.autoRotate = v;
    }

    setBloom(strength) {
        this.bloom.strength = strength;
    }

    resetView() {
        this.camera.position.set(57, 88, 298);
        this.controls.target.set(0, 0, 0);
        this.controls.update();
    }

    render() {
        if (this.contextLost) return;
        this.controls.update();
        this.composer.render();
    }
}
