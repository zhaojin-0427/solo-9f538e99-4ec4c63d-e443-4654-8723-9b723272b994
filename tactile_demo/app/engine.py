# -*- coding: utf-8 -*-
"""核查引擎：凸线图建模、朝向旋转、接缝对齐、地点连通性核查。

约定
----
* 方块为等大方块，四面分别记为 N / E / S / W。
* 每面的接点用槽号 slot 标识（从该面外侧看，自左向右 0..slots-1）。
  采用该约定后，方块顺时针旋转 90 度时槽号不变，仅边按 N->E->S->W 轮换。
* 块内凸线两端为 (kind, ref)：kind 为 connector / location。
* 网格坐标 (row, col)，row 向下增大；行 r、列 c 的方块与 (r, c+1) 共 E/W 缝，
  与 (r+1, c) 共 S/N 缝。
"""

EDGES = ("N", "E", "S", "W")
EDGE_INDEX = {e: i for i, e in enumerate(EDGES)}
ROT = {"N": "E", "E": "S", "S": "W", "W": "N"}  # 顺时针 90 度
# 邻居方位与本块出面
NEIGHBORS = (("E", (0, 1)), ("S", (1, 0)), ("W", (0, -1)), ("N", (-1, 0)))


class DSU:
    """并查集，用于把对齐的接边与块内凸线合并为连通分量。"""

    def __init__(self):
        self.parent = {}

    def add(self, x):
        if x not in self.parent:
            self.parent[x] = x

    def find(self, x):
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != x:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a, b):
        self.add(a)
        self.add(b)
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def rotate_edge(edge, rotation):
    """边名按顺时针 rotation*90 度旋转（rotation 取 0..3）。"""
    return EDGES[(EDGE_INDEX[edge] + rotation) % 4]


def oriented_connectors(block, rotation):
    """返回方块按 rotation 摆好后 {(实际边, 槽号): 块定义内的接点 id}。"""
    out = {}
    for conn in block["connectors"]:
        out[(rotate_edge(conn["edge"], rotation), conn["slot"])] = conn["id"]
    return out


def endpoint_node(cell_key, rotation, block, endpoint):
    """把一条凸线端点换算成全局 DSU 节点。

    接点引用形如 "E0"（边名+槽号），地点引用为地点代号。
    """
    if endpoint["kind"] == "connector":
        ref = endpoint["ref"]
        edge, slot = ref[0], int(ref[1:])
        return ("conn", cell_key, rotate_edge(edge, rotation), slot)
    return ("loc", cell_key, endpoint["ref"])


def _collect_line_labels(block, connector_id=None, location_id=None):
    labels = []
    for line in block["lines"]:
        refs = [e["ref"] for e in line["endpoints"]]
        if connector_id is not None and connector_id in refs:
            labels.append(line["label"])
        if location_id is not None and location_id in refs:
            labels.append(line["label"])
    return labels


def evaluate(blocks_by_id, cells, rows, cols, groups):
    """按当前摆法核查整张图。

    参数
    ----
    blocks_by_id: {block_id: block 字典}
    cells:        {(row, col): {block_id, rotation}}（仅已铺格）
    rows, cols:   网格行列数
    groups:       [{"id", "name", "members": [loc_code, ...]}]
                  loc_code 形如 "B-A@L1"（块定义-地点）。

    返回 dict（可直接 JSON 序列化入库作为验收单快照）。
    """
    dsu = DSU()
    problems = []
    warnings = []

    # ---- 1. 每块：登记凸线两端节点并合并 ----
    cell_view = {}
    for (r, c), cell in cells.items():
        block = blocks_by_id.get(cell["block_id"])
        if block is None:
            problems.append({
                "type": "missing_block", "severity": "error",
                "message": f"格 ({r},{c}) 引用了不存在的方块 {cell['block_id']}",
            })
            continue
        rotation = cell["rotation"] % 4
        key = f"{r},{c}"
        cell_view[key] = {"row": r, "col": c, "block_id": block["id"],
                          "block_label": block["label"], "rotation": rotation}
        for line in block["lines"]:
            nodes = [endpoint_node(key, rotation, block, ep)
                     for ep in line["endpoints"]]
            for n in nodes:
                dsu.add(n)
            for n in nodes[1:]:
                dsu.union(nodes[0], n)

    # ---- 2. 接缝：接点逐一比对，对齐则合并，否则报错 ----
    # 内部接缝只从 E/S 两个方向核查一次；N/W 方向仅补边界悬空提示。
    seam_rows = []
    for r in range(rows):
        for c in range(cols):
            cur = cells.get((r, c))
            if cur is None:
                continue
            block = blocks_by_id.get(cur["block_id"])
            if block is None:
                continue
            rotation = cur["rotation"] % 4
            key = f"{r},{c}"
            cur_conns = oriented_connectors(block, rotation)
            for edge, (dr, dc) in NEIGHBORS:
                nr, nc = r + dr, c + dc
                outside = not (0 <= nr < rows and 0 <= nc < cols)
                nxt = None if outside else cells.get((nr, nc))
                opp = {"E": "W", "S": "N", "W": "E", "N": "S"}[edge]
                internal_seam = edge in ("E", "S") and nxt is not None
                slots = sorted({s for (e, s) in cur_conns if e == edge})
                nxt_conns = {}
                nxt_block = None
                nxt_rotation = 0
                if nxt is not None:
                    nxt_block = blocks_by_id.get(nxt["block_id"])
                    if nxt_block is not None:
                        nxt_rotation = nxt["rotation"] % 4
                        nxt_conns = oriented_connectors(nxt_block, nxt_rotation)
                nxt_slots = sorted({s for (e, s) in nxt_conns if e == opp})
                all_slots = sorted(set(slots) | set(nxt_slots))
                for slot in all_slots:
                    here = slot in slots
                    there = slot in nxt_slots
                    if here and there and internal_seam:
                        n1 = ("conn", key, edge, slot)
                        n2 = ("conn", f"{nr},{nc}", opp, slot)
                        dsu.union(n1, n2)
                        seam_rows.append({"pos": f"({r},{c}){edge}-({nr},{nc}){opp}",
                                          "slot": slot, "status": "aligned"})
                        continue
                    if not internal_seam:
                        # N/W 侧且邻居已铺：该缝由邻居的 S/E 核查过，直接跳过
                        if nxt is not None:
                            continue
                        if not here:
                            continue  # 本块该槽无接点，无需提示
                        ref = f"{edge}{slot}"
                        line_labels = _collect_line_labels(block, connector_id=ref)
                        reason = "图边界" if outside else "邻格未铺"
                        msg = (f"格 ({r},{c}) 方块 {block['label']} 的 {edge}{slot} "
                               f"接点悬空（{reason}），"
                               f"关联凸线 {', '.join(line_labels) or '无'}")
                        warnings.append({"type": "dangling_boundary",
                                         "severity": "warning", "message": msg})
                        seam_rows.append({"pos": f"({r},{c}){edge}", "slot": slot,
                                          "status": "boundary"})
                        continue
                    # 内部接缝对不齐
                    if here and not there:
                        ref = f"{edge}{slot}"
                        line_labels = _collect_line_labels(block, connector_id=ref)
                        problems.append({
                            "type": "seam_mismatch", "severity": "error",
                            "message": (f"接缝 ({r},{c}){edge} / ({nr},{nc}){opp} "
                                        f"槽 {slot}：{block['label']} 有接点而"
                                        f" {nxt_block['label'] if nxt_block else nxt['block_id']} 缺接点；"
                                        f"接不上的凸线：{', '.join(line_labels) or '无'}")})
                        seam_rows.append({"pos": f"({r},{c}){edge}-({nr},{nc}){opp}",
                                          "slot": slot, "status": "mismatch"})
                    else:
                        ref = f"{opp}{slot}"
                        line_labels = _collect_line_labels(nxt_block, connector_id=ref)
                        problems.append({
                            "type": "seam_mismatch", "severity": "error",
                            "message": (f"接缝 ({r},{c}){edge} / ({nr},{nc}){opp} "
                                        f"槽 {slot}：{nxt_block['label'] if nxt_block else nxt['block_id']} 有接点而"
                                        f" {block['label']} 缺接点；"
                                        f"接不上的凸线：{', '.join(line_labels) or '无'}")})
                        seam_rows.append({"pos": f"({r},{c}){edge}-({nr},{nc}){opp}",
                                          "slot": slot, "status": "mismatch"})

    # ---- 3. 地点连通性 vs 要求 ----
    def loc_node(loc_code):
        bid, lid = loc_code.split("@", 1)
        for (r, c), cell in cells.items():
            if cell["block_id"] == bid:
                b = blocks_by_id[bid]
                if any(l["loc_code"] == lid for l in b["locations"]):
                    return ("loc", f"{r},{c}", lid)
        return None

    # 每个实际连通分量 -> 落入哪些要求组
    root_groups = {}
    for group in groups:
        member_roots = {}
        for code in group["members"]:
            node = loc_node(code)
            if node is None:
                problems.append({
                    "type": "location_unpaved", "severity": "error",
                    "message": f"要求组「{group['name']}」成员 {code} 所在方块未铺到图上"})
                continue
            if node not in dsu.parent:
                # 地点已铺但没有任何凸线与它相连：必然漏接
                problems.append({
                    "type": "missing_connection", "severity": "error",
                    "message": f"要求组「{group['name']}」成员 {code} 没有任何凸线可达（孤立地点）"})
                continue
            root = dsu.find(node)
            member_roots[code] = root
            root_groups.setdefault(root, set()).add(group["id"])
        roots = set(member_roots.values())
        if len(roots) > 1:
            # 同组被拆到多个分量：漏接
            by_root = {}
            for code, root in member_roots.items():
                by_root.setdefault(root, []).append(code)
            detail = "；".join("、".join(v) for v in by_root.values())
            problems.append({
                "type": "missing_connection", "severity": "error",
                "message": f"要求组「{group['name']}」应互通却被拆成 {len(roots)} 段（漏接）：{detail}"})

    # 串接：同一分量出现两个及以上要求组
    for root, gids in root_groups.items():
        if len(gids) > 1:
            names = [g["name"] for g in groups if g["id"] in gids]
            problems.append({
                "type": "cross_connection", "severity": "error",
                "message": f"本不应互通的要求组被凸线串接：{ '、'.join(names) }"})

    # ---- 4. 汇总实际连通分量（仅含地点的分量，供页面展示） ----
    comps = {}
    for (r, c), cell in cells.items():
        block = blocks_by_id.get(cell["block_id"])
        if block is None:
            continue
        key = f"{r},{c}"
        for loc in block["locations"]:
            node = ("loc", key, loc["loc_code"])
            if node in dsu.parent:
                root = dsu.find(node)
                comps.setdefault(root, []).append(
                    f"{block['id']}-{loc['label']}@{key}")
    components = [sorted(v) for v in comps.values()]
    components.sort(key=lambda v: v[0])

    error_count = sum(1 for p in problems if p["severity"] == "error")
    return {
        "passed": error_count == 0,
        "problems": problems,
        "warnings": warnings,
        "components": components,
        "seams": seam_rows,
        "cell_view": cell_view,
        "error_count": error_count,
        "warning_count": len(warnings),
    }
