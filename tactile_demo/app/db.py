# -*- coding: utf-8 -*-
"""SQLite 连接与数据访问。"""
import json
import os
import sqlite3

from .schema import SCHEMA

DB_PATH = os.environ.get(
    "TACTILE_DB",
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                 "data", "tactile.db"))


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(seed=True):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = get_db()
    try:
        conn.executescript(SCHEMA)
        conn.execute(
            "INSERT OR IGNORE INTO settings(id, rows, cols, check_open) "
            "VALUES (1, 2, 2, 0)")
        conn.commit()
        if seed and conn.execute("SELECT COUNT(*) FROM blocks").fetchone()[0] == 0:
            from .seed import load_seed
            load_seed(conn)
            conn.commit()
    finally:
        conn.close()


def reset_to_seed(conn):
    """清空全部业务数据并重新载入演示种子（供测试隔离使用）。"""
    conn.execute("BEGIN")
    for table in ("certificates", "cells", "req_groups", "lines",
                  "locations", "connectors", "blocks"):
        conn.execute(f"DELETE FROM {table}")
    conn.execute("UPDATE settings SET rows=2, cols=2, check_open=0, "
                 "updated_at=datetime('now','localtime') WHERE id=1")
    conn.execute("DELETE FROM sqlite_sequence")
    conn.commit()
    from .seed import load_seed
    load_seed(conn)
    conn.commit()


# ---------- 方块建模 ----------

def list_blocks(conn):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM blocks ORDER BY id").fetchall()]


def get_block(conn, block_id):
    row = conn.execute("SELECT * FROM blocks WHERE id=?", (block_id,)).fetchone()
    if row is None:
        return None
    block = dict(row)
    block["connectors"] = [dict(r) for r in conn.execute(
        "SELECT * FROM connectors WHERE block_id=? ORDER BY edge, slot",
        (block_id,)).fetchall()]
    block["locations"] = [dict(r) for r in conn.execute(
        "SELECT * FROM locations WHERE block_id=? ORDER BY id",
        (block_id,)).fetchall()]
    block["lines"] = [dict(r) for r in conn.execute(
        "SELECT * FROM lines WHERE block_id=? ORDER BY id",
        (block_id,)).fetchall()]
    # 归一化出引擎使用的 endpoints 结构
    for line in block["lines"]:
        line["endpoints"] = [
            {"kind": line["endpoint1_kind"], "ref": line["endpoint1_ref"]},
            {"kind": line["endpoint2_kind"], "ref": line["endpoint2_ref"]},
        ]
    return block


def blocks_index(conn):
    return {b["id"]: get_block(conn, b["id"]) for b in list_blocks(conn)}


def delete_block(conn, block_id):
    conn.execute("DELETE FROM blocks WHERE id=?", (block_id,))
    # 引用该方块的格位清空
    conn.execute("UPDATE cells SET block_id=NULL WHERE block_id=?", (block_id,))
    conn.commit()


def save_block(conn, block_id, label, slots, connectors, locations, lines):
    """整块覆盖写入。connectors: [(edge, slot)]；locations: [(code, label)]；
    lines: [(label, (kind, ref), (kind, ref))]。

    覆盖期间保留该方块在网格上的格位与朝向登记。
    """
    # 先记下引用该方块的格位（外键 SET NULL 会清空 block_id）
    placed = [(r["row"], r["col"], r["rotation"]) for r in conn.execute(
        "SELECT row, col, rotation FROM cells WHERE block_id=?",
        (block_id,)).fetchall()]
    conn.execute("BEGIN")
    conn.execute("DELETE FROM blocks WHERE id=?", (block_id,))
    conn.execute(
        "INSERT INTO blocks(id, label, slots_per_edge) VALUES (?,?,?)",
        (block_id, label, slots))
    for edge, slot in connectors:
        conn.execute(
            "INSERT INTO connectors(block_id, edge, slot) VALUES (?,?,?)",
            (block_id, edge, int(slot)))
    for code, loc_label in locations:
        conn.execute(
            "INSERT INTO locations(block_id, loc_code, label) VALUES (?,?,?)",
            (block_id, code, loc_label))
    for line_label, (k1, r1), (k2, r2) in lines:
        conn.execute(
            "INSERT INTO lines(block_id, label, endpoint1_kind, endpoint1_ref, "
            "endpoint2_kind, endpoint2_ref) VALUES (?,?,?,?,?,?)",
            (block_id, line_label, k1, str(r1), k2, str(r2)))
    for row, col, rotation in placed:
        conn.execute(
            "UPDATE cells SET block_id=?, rotation=? WHERE row=? AND col=?",
            (block_id, rotation, row, col))
    conn.commit()


def block_endpoint_refs(block):
    refs = set()
    # 接点引用统一使用“边+槽”格号，如 E0、S2（与录入表单一致）
    for edge, slot in block["connectors"]:
        refs.add(("connector", f"{edge}{slot}"))
    for code, _ in block["locations"]:
        refs.add(("location", code))
    return refs


def validate_block(block):
    """返回错误信息列表；空列表表示通过。"""
    errors = []
    if not block["id"].strip() or not block["label"].strip():
        errors.append("方块代号与名称不能为空")
    if not (1 <= block["slots_per_edge"] <= 9):
        errors.append("每边接点数应在 1..9 之间")
    seen = set()
    for edge, slot in block["connectors"]:
        if edge not in ("N", "E", "S", "W"):
            errors.append(f"接点边 {edge} 非法")
        if not (0 <= slot < block["slots_per_edge"]):
            errors.append(f"接点 {edge}{slot} 超出槽位范围")
        if (edge, slot) in seen:
            errors.append(f"接点 {edge}{slot} 重复")
        seen.add((edge, slot))
    loc_codes = set()
    for code, _ in block["locations"]:
        if code in loc_codes:
            errors.append(f"地点代号 {code} 重复")
        loc_codes.add(code)
    refs = block_endpoint_refs(block)
    line_names = set()
    for label, ep1, ep2 in block["lines"]:
        if not label:
            errors.append("存在未命名的凸线")
        if label in line_names:
            errors.append(f"凸线代号 {label} 重复")
        line_names.add(label)
        for ep in (ep1, ep2):
            if ep not in refs:
                errors.append(f"凸线 {label} 引用了不存在的端点 {ep[0]}:{ep[1]}")
    return errors


# ---------- 要求互通组 ----------

def list_groups(conn):
    rows = conn.execute("SELECT * FROM req_groups ORDER BY id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["members"] = json.loads(d["members"])
        out.append(d)
    return out


def save_group(conn, name, members):
    conn.execute(
        "INSERT INTO req_groups(name, members) VALUES (?,?) "
        "ON CONFLICT(name) DO UPDATE SET members=excluded.members",
        (name, json.dumps(members, ensure_ascii=False)))
    conn.commit()


def delete_group(conn, group_id):
    conn.execute("DELETE FROM req_groups WHERE id=?", (group_id,))
    conn.commit()


# ---------- 网格与摆法 ----------

def get_settings(conn):
    return dict(conn.execute("SELECT * FROM settings WHERE id=1").fetchone())


def set_grid_size(conn, rows, cols):
    rows, cols = int(rows), int(cols)
    if not (1 <= rows <= 8 and 1 <= cols <= 8):
        raise ValueError("行列数应在 1..8 之间")
    conn.execute("UPDATE settings SET rows=?, cols=?, updated_at=datetime('now','localtime')",
                 (rows, cols))
    # 落在新范围外的格位删除
    conn.execute("DELETE FROM cells WHERE row>=? OR col>=?", (rows, cols))
    conn.commit()


def set_check_open(conn, flag):
    conn.execute("UPDATE settings SET check_open=?, updated_at=datetime('now','localtime')",
                 (1 if flag else 0,))
    conn.commit()


def get_cells(conn):
    return {(r["row"], r["col"]): {"block_id": r["block_id"],
                                   "rotation": r["rotation"]}
            for r in conn.execute("SELECT * FROM cells").fetchall()}


def set_cell(conn, row, col, block_id, rotation):
    if block_id == "":
        conn.execute("DELETE FROM cells WHERE row=? AND col=?", (row, col))
    else:
        conn.execute(
            "INSERT INTO cells(row, col, block_id, rotation) VALUES (?,?,?,?) "
            "ON CONFLICT(row,col) DO UPDATE SET block_id=excluded.block_id, "
            "rotation=excluded.rotation",
            (row, col, block_id, int(rotation) % 4))
    conn.commit()


def rotate_cell(conn, row, col):
    """登记朝向：每次转 90 度（顺时针），返回新朝向；空格返回 None。"""
    conn.execute(
        "UPDATE cells SET rotation=(rotation+1)%4 WHERE row=? AND col=? "
        "AND block_id IS NOT NULL", (row, col))
    conn.commit()
    r = conn.execute("SELECT rotation FROM cells WHERE row=? AND col=?",
                     (row, col)).fetchone()
    return None if r is None else r["rotation"]


# ---------- 验收单 ----------

def insert_certificate(conn, result, note, evaluation, snapshot):
    cur = conn.execute(
        "INSERT INTO certificates(result, note, error_count, warning_count, "
        "problems, warnings_json, components, snapshot) VALUES (?,?,?,?,?,?,?,?)",
        (result, note, evaluation["error_count"], evaluation["warning_count"],
         json.dumps(evaluation["problems"], ensure_ascii=False),
         json.dumps(evaluation["warnings"], ensure_ascii=False),
         json.dumps(evaluation["components"], ensure_ascii=False),
         json.dumps(snapshot, ensure_ascii=False)))
    conn.commit()
    return cur.lastrowid


def list_certificates(conn):
    return [dict(r) for r in conn.execute(
        "SELECT id, result, note, error_count, warning_count, created_at "
        "FROM certificates ORDER BY id DESC").fetchall()]


def get_certificate(conn, cert_id):
    row = conn.execute("SELECT * FROM certificates WHERE id=?",
                       (cert_id,)).fetchone()
    if row is None:
        return None
    d = dict(row)
    for key in ("problems", "warnings_json", "components", "snapshot"):
        d[key] = json.loads(d[key])
    return d
