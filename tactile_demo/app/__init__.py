# -*- coding: utf-8 -*-
"""Flask 应用：方块建模录入、摆法登记、核查与验收单。"""
import os

from flask import (Flask, abort, flash, redirect, render_template, request,
                   url_for)

from . import db
from .engine import EDGES, evaluate

app = Flask(__name__)
app.secret_key = os.environ.get("TACTILE_SECRET", "tactile-demo-secret")


def current_evaluation(conn):
    blocks = db.blocks_index(conn)
    settings = db.get_settings(conn)
    cells = db.get_cells(conn)
    groups = db.list_groups(conn)
    result = evaluate(blocks, cells, settings["rows"], settings["cols"], groups)
    return result, settings, blocks, cells, groups


# ---------------- 首页 / 总览 ----------------

@app.route("/")
def index():
    conn = db.get_db()
    try:
        result, settings, blocks, cells, groups = current_evaluation(conn)
        certs = db.list_certificates(conn)[:5]
        return render_template("index.html", result=result, settings=settings,
                               blocks=list(blocks.values()), cells=cells,
                               groups=groups, certs=certs)
    finally:
        conn.close()


# ---------------- 方块建模 ----------------

@app.route("/blocks")
def blocks_page():
    conn = db.get_db()
    try:
        blocks = []
        for row in conn.execute(
                "SELECT b.*, "
                "(SELECT COUNT(*) FROM connectors c WHERE c.block_id=b.id) AS connector_count, "
                "(SELECT COUNT(*) FROM locations l WHERE l.block_id=b.id) AS location_count, "
                "(SELECT COUNT(*) FROM lines n WHERE n.block_id=b.id) AS line_count "
                "FROM blocks b ORDER BY b.id").fetchall():
            blocks.append(dict(row))
        return render_template("blocks.html", blocks=blocks)
    finally:
        conn.close()


def _parse_block_form(form):
    block_id = form.get("block_id", "").strip()
    label = form.get("label", "").strip()
    slots = int(form.get("slots_per_edge", 3))
    connectors = []
    for edge in EDGES:
        for slot in range(slots):
            if form.get(f"conn_{edge}_{slot}"):
                connectors.append((edge, slot))
    loc_codes = [v.strip() for v in form.getlist("loc_code") if v.strip()]
    loc_labels = [v.strip() for v in form.getlist("loc_label")]
    locations = list(zip(loc_codes, loc_labels))
    lines = []
    labels = form.getlist("line_label")
    k1s = form.getlist("line_ep1_kind")
    r1s = form.getlist("line_ep1_ref")
    k2s = form.getlist("line_ep2_kind")
    r2s = form.getlist("line_ep2_ref")
    for i, line_label in enumerate(labels):
        if not line_label.strip():
            continue
        lines.append((line_label.strip(), (k1s[i], r1s[i]), (k2s[i], r2s[i])))
    return {"id": block_id, "label": label, "slots_per_edge": slots,
            "connectors": connectors, "locations": locations, "lines": lines}


@app.route("/blocks/new", methods=["GET", "POST"])
def block_new():
    conn = db.get_db()
    try:
        if request.method == "POST":
            payload = _parse_block_form(request.form)
            errors = db.validate_block(payload)
            if conn.execute("SELECT 1 FROM blocks WHERE id=?",
                            (payload["id"],)).fetchone():
                errors.append(f"方块代号 {payload['id']} 已存在")
            if errors:
                for e in errors:
                    flash(e, "error")
                return render_template("block_edit.html", block=payload,
                                       is_new=True)
            db.save_block(conn, payload["id"], payload["label"],
                          payload["slots_per_edge"], payload["connectors"],
                          payload["locations"], payload["lines"])
            flash(f"方块 {payload['id']} 已录入", "ok")
            return redirect(url_for("blocks_page"))
        blank = {"id": "", "label": "", "slots_per_edge": 3,
                 "connectors": [], "locations": [], "lines": []}
        return render_template("block_edit.html", block=blank, is_new=True)
    finally:
        conn.close()


@app.route("/blocks/<block_id>")
def block_detail(block_id):
    conn = db.get_db()
    try:
        block = db.get_block(conn, block_id)
        if block is None:
            abort(404)
        return render_template("block_detail.html", block=block)
    finally:
        conn.close()


@app.route("/blocks/<block_id>/edit", methods=["GET", "POST"])
def block_edit(block_id):
    conn = db.get_db()
    try:
        existing = db.get_block(conn, block_id)
        if existing is None:
            abort(404)
        if request.method == "POST":
            payload = _parse_block_form(request.form)
            payload["id"] = block_id
            errors = db.validate_block(payload)
            if errors:
                for e in errors:
                    flash(e, "error")
                return render_template("block_edit.html", block=payload,
                                       is_new=False)
            db.save_block(conn, block_id, payload["label"],
                          payload["slots_per_edge"], payload["connectors"],
                          payload["locations"], payload["lines"])
            flash(f"方块 {block_id} 已更新", "ok")
            return redirect(url_for("block_detail", block_id=block_id))
        # 用编辑页需要的形态
        view = {
            "id": existing["id"], "label": existing["label"],
            "slots_per_edge": existing["slots_per_edge"],
            "connectors": [(c["edge"], c["slot"]) for c in existing["connectors"]],
            "locations": [(l["loc_code"], l["label"]) for l in existing["locations"]],
            "lines": [(l["label"],
                       (l["endpoint1_kind"], l["endpoint1_ref"]),
                       (l["endpoint2_kind"], l["endpoint2_ref"]))
                      for l in existing["lines"]],
        }
        return render_template("block_edit.html", block=view, is_new=False)
    finally:
        conn.close()


@app.route("/blocks/<block_id>/delete", methods=["POST"])
def block_delete(block_id):
    conn = db.get_db()
    try:
        db.delete_block(conn, block_id)
        flash(f"方块 {block_id} 已删除，相关格位已清空", "ok")
        return redirect(url_for("blocks_page"))
    finally:
        conn.close()


# ---------------- 要求互通组 ----------------

@app.route("/groups", methods=["GET", "POST"])
def groups_page():
    conn = db.get_db()
    try:
        if request.method == "POST":
            name = request.form.get("name", "").strip()
            members = [m.strip() for m in request.form.get("members", "").split()
                       if m.strip()]
            if not name:
                flash("组名不能为空", "error")
            elif len(members) < 2:
                flash("每组至少填写两个地点（块代号@地点代号）", "error")
            else:
                bad = [m for m in members if "@" not in m]
                if bad:
                    flash(f"地点格式错误：{ '、'.join(bad) }，应为 块代号@地点代号",
                          "error")
                else:
                    db.save_group(conn, name, members)
                    flash(f"要求组「{name}」已保存", "ok")
            return redirect(url_for("groups_page"))
        return render_template("groups.html", groups=db.list_groups(conn),
                               blocks=db.blocks_index(conn).values())
    finally:
        conn.close()


@app.route("/groups/<int:group_id>/delete", methods=["POST"])
def group_delete(group_id):
    conn = db.get_db()
    try:
        db.delete_group(conn, group_id)
        flash("要求组已删除", "ok")
        return redirect(url_for("groups_page"))
    finally:
        conn.close()


# ---------------- 摆法 ----------------

@app.route("/layout", methods=["GET", "POST"])
def layout_page():
    conn = db.get_db()
    try:
        settings = db.get_settings(conn)
        if request.method == "POST":
            if "resize" in request.form:
                try:
                    db.set_grid_size(conn, request.form["rows"],
                                     request.form["cols"])
                    flash("网格尺寸已更新", "ok")
                except ValueError as exc:
                    flash(str(exc), "error")
            elif "assign" in request.form:
                row, col = int(request.form["row"]), int(request.form["col"])
                if not (0 <= row < settings["rows"] and 0 <= col < settings["cols"]):
                    abort(400)
                db.set_cell(conn, row, col, request.form.get("block_id", ""),
                            request.form.get("rotation", 0))
                flash(f"格 ({row},{col}) 摆法已登记", "ok")
            return redirect(url_for("layout_page"))
        blocks = db.list_blocks(conn)
        cells = db.get_cells(conn)
        return render_template("layout.html", settings=settings,
                               blocks=blocks, cells=cells)
    finally:
        conn.close()


@app.route("/layout/rotate", methods=["POST"])
def layout_rotate():
    """逐块登记朝向：每次顺时针转 90 度。核查未结束也可登记。"""
    conn = db.get_db()
    try:
        row, col = int(request.form["row"]), int(request.form["col"])
        rotation = db.rotate_cell(conn, row, col)
        if rotation is None:
            flash("空格无法旋转，请先登记方块", "error")
        else:
            flash(f"格 ({row},{col}) 已顺时针转 90 度，当前朝向 {rotation}", "ok")
        return redirect(request.referrer or url_for("layout_page"))
    finally:
        conn.close()


# ---------------- 核查 ----------------

@app.route("/check", methods=["GET", "POST"])
def check_page():
    conn = db.get_db()
    try:
        if request.method == "POST":
            db.set_check_open(conn, request.form.get("action") == "open")
            flash("核查状态已更新（核查期间仍可随时登记/调整朝向）", "ok")
            return redirect(url_for("check_page"))
        result, settings, blocks, cells, groups = current_evaluation(conn)
        return render_template("check.html", result=result, settings=settings,
                               blocks=list(blocks.values()), cells=cells,
                               groups=groups)
    finally:
        conn.close()


# ---------------- 验收单 ----------------

def _build_snapshot(conn, settings, blocks, cells):
    """入账快照：固定当时的网格、每块朝向与建模数据。"""
    block_snapshot = {}
    for bid, block in blocks.items():
        block_snapshot[bid] = {
            "id": bid, "label": block["label"],
            "slots_per_edge": block["slots_per_edge"],
            "connectors": block["connectors"],
            "locations": block["locations"],
            "lines": block["lines"],
        }
    return {"rows": settings["rows"], "cols": settings["cols"],
            "cells": {f"{r},{c}": v for (r, c), v in cells.items()},
            "blocks": block_snapshot,
            "groups": db.list_groups(conn)}


@app.route("/certificates", methods=["POST"])
def certificate_create():
    conn = db.get_db()
    try:
        result, settings, blocks, cells, groups = current_evaluation(conn)
        note = request.form.get("note", "").strip()
        snapshot = _build_snapshot(conn, settings, blocks, cells)
        if result["passed"]:
            cert_id = db.insert_certificate(conn, "issued", note, result, snapshot)
            flash(f"验收通过，验收单 #{cert_id} 已签发（按入账摆法）", "ok")
        else:
            cert_id = db.insert_certificate(conn, "rejected", note, result, snapshot)
            flash(f"验收退回，退回单 #{cert_id} 已留存，问题见单据", "error")
        return redirect(url_for("certificate_detail", cert_id=cert_id))
    finally:
        conn.close()


@app.route("/certificates")
def certificates_page():
    conn = db.get_db()
    try:
        return render_template("certificates.html",
                               certs=db.list_certificates(conn))
    finally:
        conn.close()


@app.route("/certificates/<int:cert_id>")
def certificate_detail(cert_id):
    conn = db.get_db()
    try:
        cert = db.get_certificate(conn, cert_id)
        if cert is None:
            abort(404)
        recheck = None
        if request.args.get("recompute"):
            snap = cert["snapshot"]
            blocks = snap["blocks"]
            cells = {tuple(map(int, k.split(","))): v
                     for k, v in snap["cells"].items()}
            recheck = evaluate(blocks, cells, snap["rows"], snap["cols"],
                               snap["groups"])
        return render_template("certificate_detail.html", cert=cert,
                               recheck=recheck)
    finally:
        conn.close()


@app.errorhandler(404)
def not_found(_):
    return render_template("error.html", message="页面或单据不存在"), 404


def create_app():
    db.init_db(seed=True)
    return app
