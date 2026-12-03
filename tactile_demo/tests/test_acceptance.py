# -*- coding: utf-8 -*-
"""端到端核查：通过 Flask 测试客户端跑完整业务流程。

运行：python -I tests/test_acceptance.py
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 必须在导入应用前指定临时数据库
_TMP = tempfile.mkdtemp(prefix="tactile-test-")
os.environ["TACTILE_DB"] = os.path.join(_TMP, "test.db")

from app import create_app  # noqa: E402
from app import db           # noqa: E402
from app.engine import evaluate  # noqa: E402


class AcceptanceFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = cls.app.test_client()

    def setUp(self):
        """每个用例前回到演示种子，避免状态互相污染。"""
        conn = db.get_db()
        try:
            db.reset_to_seed(conn)
        finally:
            conn.close()

    def _eval(self):
        conn = db.get_db()
        try:
            blocks = db.blocks_index(conn)
            settings = db.get_settings(conn)
            cells = db.get_cells(conn)
            groups = db.list_groups(conn)
            return evaluate(blocks, cells, settings["rows"],
                            settings["cols"], groups), conn
        finally:
            conn.close()

    def test_01_seed_layout_passes(self):
        """种子 2x2 摆法：接缝全对齐、四组各自互通。"""
        result, _ = self._eval()
        self.assertTrue(result["passed"], msg=str(result["problems"]))
        self.assertEqual(result["error_count"], 0)
        # 四个要求组 -> 四个连通分量
        self.assertEqual(len(result["components"]), 4)

    def test_02_rotate_breaks_seams_then_fix_back(self):
        """核查中把 A 转 90 度 -> 接缝报错；再转三次回到原朝向 -> 恢复通过。"""
        # 开始核查
        resp = self.client.post("/check", data={"action": "open"})
        self.assertEqual(resp.status_code, 302)

        resp = self.client.post("/layout/rotate",
                                data={"row": 0, "col": 0})  # A 顺时针 90
        self.assertEqual(resp.status_code, 302)
        result, _ = self._eval()
        self.assertFalse(result["passed"])
        seam_errors = [p for p in result["problems"]
                       if p["type"] == "seam_mismatch"]
        self.assertTrue(seam_errors, "旋转后应出现接缝对不齐")
        # 问题要点名接不上的凸线（缝两侧任一块的凸线均可）
        self.assertTrue(
            any("A1" in p["message"] or "B1" in p["message"]
                for p in seam_errors))
        # 核查状态仍是进行中（核查没结束也能登记朝向）
        conn = db.get_db()
        self.assertEqual(db.get_settings(conn)["check_open"], 1)
        conn.close()

        # 再转三次回到 0
        for _ in range(3):
            self.client.post("/layout/rotate", data={"row": 0, "col": 0})
        result, _ = self._eval()
        self.assertTrue(result["passed"], msg=str(result["problems"]))

    def test_03_reject_certificate_snapshots_bad_orientation(self):
        """故意转坏后出退回单，单据记录问题且快照保留当时朝向。"""
        self.client.post("/layout/rotate", data={"row": 1, "col": 1})  # D 转 90
        result_before, _ = self._eval()
        self.assertFalse(result_before["passed"])

        resp = self.client.post("/certificates",
                                data={"note": "故意转坏做退回演示"},
                                follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("已退回", resp.get_data(as_text=True))

        conn = db.get_db()
        try:
            certs = db.list_certificates(conn)
            self.assertEqual(certs[0]["result"], "rejected")
            cert_id = certs[0]["id"]
            cert = db.get_certificate(conn, cert_id)
            # 快照里 D 朝向必须是 1
            self.assertEqual(cert["snapshot"]["cells"]["1,1"]["rotation"], 1)
            self.assertGreater(cert["error_count"], 0)
            # 退回单指出的问题含接缝类
            self.assertTrue(any(p["type"] == "seam_mismatch"
                                for p in cert["problems"]))
        finally:
            conn.close()

        # 把 D 转回去，当前摆法恢复，但历史单据快照不变
        for _ in range(3):
            self.client.post("/layout/rotate", data={"row": 1, "col": 1})
        result, _ = self._eval()
        self.assertTrue(result["passed"])
        conn = db.get_db()
        try:
            cert = db.get_certificate(conn, cert_id)
            self.assertEqual(cert["snapshot"]["cells"]["1,1"]["rotation"], 1)
        finally:
            conn.close()

    def test_04_cross_connection_with_cx(self):
        """换上 CX 串接样件：接缝仍对齐，但 G3 与 G4 串接 -> 报错。"""
        conn = db.get_db()
        try:
            db.set_cell(conn, 1, 0, "CX", 0)
        finally:
            conn.close()
        result, _ = self._eval()
        # 接缝不应有错误
        self.assertFalse(any(p["type"] == "seam_mismatch"
                             for p in result["problems"]))
        cross = [p for p in result["problems"]
                 if p["type"] == "cross_connection"]
        self.assertTrue(cross, "CX 应造成 G3/G4 串接")
        joined = " ".join(p["message"] for p in cross)
        self.assertIn("G3", joined)
        self.assertIn("G4", joined)

    def test_05_restore_and_issue_certificate(self):
        """恢复 C 后签发验收单，并验证快照可复算通过。"""
        conn = db.get_db()
        try:
            db.set_cell(conn, 1, 0, "C", 0)
        finally:
            conn.close()
        result, _ = self._eval()
        self.assertTrue(result["passed"])

        resp = self.client.post("/certificates",
                                data={"note": "正式验收通过"},
                                follow_redirects=True)
        text = resp.get_data(as_text=True)
        self.assertIn("已签发", text)

        conn = db.get_db()
        try:
            cert_id = db.list_certificates(conn)[0]["id"]
            cert = db.get_certificate(conn, cert_id)
            self.assertEqual(cert["result"], "issued")
            self.assertEqual(cert["error_count"], 0)
            # 用快照重算，结论可复现
            snap = cert["snapshot"]
            cells = {tuple(map(int, k.split(","))): v
                     for k, v in snap["cells"].items()}
            recheck = evaluate(snap["blocks"], cells, snap["rows"],
                               snap["cols"], snap["groups"])
            self.assertTrue(recheck["passed"])
        finally:
            conn.close()

    def test_06_missing_connection_when_line_cut(self):
        """切断 G1 路径：把 B 的 B1 凸线改到不相关地点，G1 同组被拆两段（漏接）。"""
        conn = db.get_db()
        try:
            block = db.get_block(conn, "B")
            lines = [(l["label"],
                      (l["endpoint1_kind"], l["endpoint1_ref"]),
                      (l["endpoint2_kind"], l["endpoint2_ref"]))
                     for l in block["lines"]]
            # B1 原本 W0--L1，改成 W0--新增地点 L9，L1 变成孤立点
            lines = [ln for ln in lines if ln[0] != "B1"]
            lines.append(("B1", ("connector", "W0"), ("location", "L9")))
            db.save_block(
                conn, "B", block["label"], block["slots_per_edge"],
                [(c["edge"], c["slot"]) for c in block["connectors"]],
                [(l["loc_code"], l["label"]) for l in block["locations"]]
                + [("L9", "B-孤立点")],
                lines)
        finally:
            conn.close()
        result, _ = self._eval()
        missing = [p for p in result["problems"]
                   if p["type"] == "missing_connection"]
        self.assertTrue(missing, msg=str(result["problems"]))
        self.assertIn("G1", missing[0]["message"])

    def test_07_pages_render(self):
        # 先出一张单，确保验收单详情页可渲染（单号取自实际自增值）
        self.client.post("/certificates", data={"note": "页面渲染测试"})
        conn = db.get_db()
        cert_id = db.list_certificates(conn)[0]["id"]
        conn.close()
        for url in ["/", "/blocks", "/groups", "/layout", "/check",
                    "/certificates", f"/certificates/{cert_id}", "/blocks/A",
                    "/blocks/A/edit", "/blocks/new"]:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, msg=url)

    def test_08_empty_cell_rotation_rejected(self):
        conn = db.get_db()
        try:
            db.set_grid_size(conn, 3, 3)  # 产生空格 (2,2)
        finally:
            conn.close()
        resp = self.client.post("/layout/rotate", data={"row": 2, "col": 2},
                                follow_redirects=True)
        self.assertIn("空格无法旋转", resp.get_data(as_text=True))
        conn = db.get_db()
        try:
            db.set_grid_size(conn, 2, 2)
        finally:
            conn.close()

    def test_09_block_form_entry_and_validation(self):
        """通过真实表单录入新方块，并验证非法引用被拒。"""
        form = {
            "block_id": "T1", "label": "表单测试块", "slots_per_edge": "2",
            "conn_N_0": "on", "conn_S_1": "on",
            "loc_code": ["L1"], "loc_label": ["地点一"],
            "line_label": ["T1a"],
            "line_ep1_kind": ["connector"], "line_ep1_ref": ["N0"],
            "line_ep2_kind": ["location"], "line_ep2_ref": ["L1"],
        }
        resp = self.client.post("/blocks/new", data=form,
                                follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        self.assertIn("T1", resp.get_data(as_text=True))
        conn = db.get_db()
        try:
            block = db.get_block(conn, "T1")
            self.assertIsNotNone(block)
            self.assertEqual(len(block["connectors"]), 2)
            self.assertEqual(block["lines"][0]["endpoints"][0]["ref"], "N0")
        finally:
            conn.close()

        # 非法凸线引用必须被拦下
        bad = dict(form)
        bad["block_id"] = "T2"
        bad["line_ep1_ref"] = ["W9"]
        resp = self.client.post("/blocks/new", data=bad,
                                follow_redirects=True)
        self.assertIn("引用了不存在的端点", resp.get_data(as_text=True))

    def test_10_groups_and_resize_forms(self):
        """要求组表单与网格调整表单可用。"""
        resp = self.client.post("/groups", data={
            "name": "G9 临时组", "members": "A@L1 B@L1"},
            follow_redirects=True)
        self.assertIn("G9 临时组", resp.get_data(as_text=True))

        resp = self.client.post("/layout", data={
            "resize": "1", "rows": "3", "cols": "3"},
            follow_redirects=True)
        self.assertEqual(resp.status_code, 200)
        conn = db.get_db()
        try:
            self.assertEqual(db.get_settings(conn)["rows"], 3)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
