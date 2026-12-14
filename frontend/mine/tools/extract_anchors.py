# -*- coding: utf-8 -*-
"""
从 Desikan-Killiany / 皮层下 OBJ 网格中提取解剖锚点（质心 + 包围盒），
生成 mine/config/nervous-system.json 的 nodes 骨架。

坐标系：FreeSurfer surface RAS（x 右+, y 前+, z 上+），单位约为 mm。
"""
import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MODELS = os.path.join(REPO, "human", "models")
OUT = os.path.join(REPO, "mine", "config", "nervous-system.json")


def mesh_stats(path):
    """流式读取 OBJ，返回顶点数、质心、包围盒。"""
    n = 0
    sx = sy = sz = 0.0
    bb = [1e9, 1e9, 1e9, -1e9, -1e9, -1e9]
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if not line.startswith("v "):
                continue
            parts = line.split()
            if len(parts) < 4:
                continue
            try:
                x = float(parts[1]); y = float(parts[2]); z = float(parts[3])
            except ValueError:
                continue
            n += 1
            sx += x; sy += y; sz += z
            if x < bb[0]: bb[0] = x
            if y < bb[1]: bb[1] = y
            if z < bb[2]: bb[2] = z
            if x > bb[3]: bb[3] = x
            if y > bb[4]: bb[4] = y
            if z > bb[5]: bb[5] = z
    if n == 0:
        return None
    return {
        "vertices": n,
        "centroid": [round(sx / n, 2), round(sy / n, 2), round(sz / n, 2)],
        "bbox": [round(v, 2) for v in bb],
    }


# 认知模块 -> 解剖锚点（皮层的在 pial_DK_obj，皮层下在 subcortical_obj）
NODE_SPEC = [
    # id, 中文名, 分组, 颜色, 网格文件, 目录, 解剖学依据
    ("perception", "感 知", "input", "#00D4FF", "lh.pial.DK.postcentral.obj", "dk",
     "中央后回 L（初级躯体感觉皮层）"),
    ("memory",     "记 忆", "memory", "#9D4EDD", "Left-Hippocampus.obj", "sub",
     "左侧海马（情景记忆编码）"),
    ("reason",     "推 理", "core", "#00FF88", "lh.pial.DK.superiorfrontal.obj", "dk",
     "左背外侧前额叶（工作记忆与推理）"),
    ("tools",      "工 具", "action", "#FFB300", "rh.pial.DK.inferiorparietal.obj", "dk",
     "右顶下小叶（工具使用与身体图式）"),
    ("reflect",    "反 思", "meta", "#FF4D6D", "rh.pial.DK.rostralanteriorcingulate.obj", "dk",
     "右前扣带前部（冲突监控与自我参照）"),
    ("output",     "输 出", "action", "#FF8800", "lh.pial.DK.precentral.obj", "dk",
     "左中央前回（初级运动皮层）"),
    ("language",   "语 言", "input", "#4DA3FF", "rh.pial.DK.parsopercularis.obj", "dk",
     "右岛盖部（语言韵律与产出）"),
    ("self",       "自 我", "hub", "#FFFFFF", "Left-Thalamus-Proper.obj", "sub",
     "左侧丘脑（皮层下中枢hub）"),
]

# 连线：双向都写一遍在渲染层展开，这里只写一条 + weight
EDGES = [
    ("perception", "memory",  0.90),
    ("perception", "reason",  0.80),
    ("perception", "language", 0.70),
    ("language",   "reason",  0.75),
    ("memory",     "reason",  0.85),
    ("memory",     "reflect", 0.45),
    ("reason",     "tools",   0.80),
    ("tools",      "reason",  0.60),
    ("reason",     "reflect", 0.70),
    ("reflect",    "reason",  0.50),
    ("reason",     "output",  0.90),
    ("output",     "perception", 0.30),
    ("self",       "reason",  0.35),
    ("self",       "memory",  0.30),
    ("self",       "perception", 0.30),
    ("self",       "reflect", 0.30),
    ("self",       "output",  0.25),
]

PRESETS = {
    "对话一轮": {
        "label": "对话一轮",
        "desc": "感知 → 记忆 → 推理 → 输出：一次完整的应答",
        "steps": [
            ["perception", 0.9, 0],
            ["memory", 0.8, 260],
            ["reason", 1.0, 620],
            ["language", 0.8, 900],
            ["output", 0.95, 1150],
        ],
    },
    "记忆检索": {
        "label": "记忆检索",
        "desc": "知觉线索触发海马回放，再回到推理做裁决",
        "steps": [
            ["perception", 0.7, 0],
            ["memory", 1.0, 300],
            ["reflect", 0.8, 700],
            ["reason", 0.9, 1000],
        ],
    },
    "工具调用": {
        "label": "工具调用",
        "desc": "推理决定调工具，结果回灌推理再输出",
        "steps": [
            ["reason", 0.9, 0],
            ["tools", 1.0, 350],
            ["reason", 0.85, 800],
            ["output", 0.9, 1150],
        ],
    },
    "反思复盘": {
        "label": "反思复盘",
        "desc": "前扣带监控冲突，回头改写记忆",
        "steps": [
            ["reason", 0.8, 0],
            ["reflect", 1.0, 300],
            ["memory", 0.9, 750],
            ["reason", 0.8, 1100],
        ],
    },
    "全局觉醒": {
        "label": "全局觉醒",
        "desc": "丘脑 hub 向全皮层广播，整体点亮",
        "steps": [
            ["self", 1.0, 0],
            ["perception", 0.7, 250],
            ["memory", 0.7, 300],
            ["reason", 0.7, 350],
            ["reflect", 0.7, 400],
            ["tools", 0.7, 450],
            ["output", 0.7, 500],
            ["language", 0.7, 550],
        ],
    },
}


def main():
    nodes = []
    for nid, label, group, color, fname, kind, basis in NODE_SPEC:
        sub = "subcortical_obj" if kind == "sub" else "pial_DK_obj"
        path = os.path.join(MODELS, sub, fname)
        if not os.path.exists(path):
            print(f"!! 缺少网格 {path}", file=sys.stderr)
            continue
        st = mesh_stats(path)
        if st is None:
            print(f"!! 空网格 {path}", file=sys.stderr)
            continue
        nodes.append({
            "id": nid,
            "label": label,
            "group": group,
            "color": color,
            "position": st["centroid"],
            "anchor": {"mesh": fname, "dir": sub, "basis": basis,
                       "vertices": st["vertices"], "bbox": st["bbox"]},
        })
        print(f"{nid:11s} {label}  位置={st['centroid']}  来自 {fname} ({st['vertices']} 顶点)")

    cfg = {
        "meta": {
            "name": "我的神经系统",
            "version": "0.1",
            "coordinateSpace": "FreeSurfer surface RAS (mm)",
            "generatedBy": "mine/tools/extract_anchors.py",
            "note": "节点位置直接取自真实解剖网格质心；改这个文件就能改整张神经网。",
        },
        "nodes": nodes,
        "edges": [{"from": a, "to": b, "weight": w} for a, b, w in EDGES],
        "presets": PRESETS,
        "simulation": {
            "decay": 0.965,
            "spread": 0.055,
            "threshold": 0.02,
            "edgePulseSpeed": 0.9,
        },
    }

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, ensure_ascii=False, indent=2)
    print(f"\n已写出 {OUT}  节点 {len(nodes)}  连线 {len(EDGES)}  预设 {len(PRESETS)}")


if __name__ == "__main__":
    main()
