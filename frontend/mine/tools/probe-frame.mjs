/**
 * probe-frame.mjs —— 构图检查：把脑壳包围盒与 8 个节点投影到屏幕坐标，
 * 量出「脑壳占画面多大」「节点是否都在视野内」「节点是否落在脑壳投影范围内」。
 *
 * 用法： node mine/tools/probe-frame.mjs
 */
import { writeFile, mkdir } from 'node:fs/promises';
import path from 'node:path';
import { launch, waitReady } from './cdp.mjs';

const URL_TARGET = process.argv[2] || 'http://127.0.0.1:8134/mine/';
const OUT = 'D:/NeuroSphere/mine/.verify';

const FRAME_EVAL = `(() => {
  const s = window.__neural.state;
  const THREE = window.__THREE;
  const sg = s.scene3d.shellGroup;
  sg.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(sg);
  const cam = s.scene3d.camera;
  const w = window.innerWidth, h = window.innerHeight;

  const proj = (v) => { const p = v.clone().project(cam); return { x: (p.x*0.5+0.5)*w, y: (-p.y*0.5+0.5)*h, z: p.z }; };

  const corners = [];
  for (const x of [box.min.x, box.max.x])
    for (const y of [box.min.y, box.max.y])
      for (const z of [box.min.z, box.max.z])
        corners.push(proj(new THREE.Vector3(x, y, z)));
  const xs = corners.map(p => p.x), ys = corners.map(p => p.y);

  const nodes = [...s.net.nodes.entries()].map(([id, n]) => {
    const p = proj(n.pos);
    return { id, x: Math.round(p.x), y: Math.round(p.y), depth: +p.z.toFixed(3) };
  });

  return JSON.stringify({
    viewport: { w, h },
    shellBoxWorld: { min: box.min.toArray().map(v=>+v.toFixed(1)), max: box.max.toArray().map(v=>+v.toFixed(1)) },
    shellScreenRect: {
      x0: Math.round(Math.min(...xs)), x1: Math.round(Math.max(...xs)),
      y0: Math.round(Math.min(...ys)), y1: Math.round(Math.max(...ys)),
    },
    shellCoverage: {
      w: +((Math.max(...xs) - Math.min(...xs)) / w).toFixed(3),
      h: +((Math.max(...ys) - Math.min(...ys)) / h).toFixed(3),
    },
    camera: cam.position.toArray().map(v=>+v.toFixed(1)),
    nodes,
    nodesInsideViewport: nodes.filter(n => n.x >= 0 && n.x <= w && n.y >= 0 && n.y <= h).length,
    nodesInsideShellRect: nodes.filter(n =>
      n.x >= Math.min(...xs) && n.x <= Math.max(...xs) &&
      n.y >= Math.min(...ys) && n.y <= Math.max(...ys)).length,
    nodesInsideShellBox3D: [...s.net.nodes.entries()].filter(([, n]) => box.containsPoint(n.pos)).length,
  });
})()`;

(async () => {
    await mkdir(OUT, { recursive: true });
    const { cdp, kill } = await launch(URL_TARGET);
    const report = {};
    try {
        await cdp.send('Runtime.enable');
        await cdp.send('Page.enable');
        report.diag = await waitReady(cdp);
        if (report.diag?.status !== 'ready') throw new Error('页面没到 ready: ' + JSON.stringify(report.diag));

        report.frame = JSON.parse(await cdp.eval(FRAME_EVAL));

        // 脑壳开/关各抓一张，靠像素差证明脑壳真的画出来了
        const shoot = async (name) => {
            const r = await cdp.send('Page.captureScreenshot', { format: 'png' });
            const f = path.join(OUT, name);
            await writeFile(f, Buffer.from(r.data, 'base64'));
            return f;
        };
        report.shotShellOn = await shoot('frame-shell-on.png');
        await cdp.eval(`window.__neural.state.scene3d.setShellVisible(false); 'ok'`);
        await new Promise(r => setTimeout(r, 400));
        report.shotShellOff = await shoot('frame-shell-off.png');
        await cdp.eval(`window.__neural.state.scene3d.setShellVisible(true); 'ok'`);

        // 标签打开再抓一张
        await cdp.eval(`window.__neural.state.net.setLabelsVisible(true); 'ok'`);
        await new Promise(r => setTimeout(r, 400));
        report.shotLabels = await shoot('frame-labels.png');

        report.ok = true;
    } catch (e) {
        report.error = String(e.message || e);
        report.ok = false;
    } finally {
        kill();
        await writeFile(path.join(OUT, 'frame-report.json'), JSON.stringify(report, null, 2), 'utf8');
        console.log(JSON.stringify(report, null, 2));
        process.exit(report.ok ? 0 : 1);
    }
})();
