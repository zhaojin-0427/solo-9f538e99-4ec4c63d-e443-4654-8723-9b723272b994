# -*- coding: utf-8 -*-
"""演示数据：2x2 网格、五块方块，每边 3 个槽位。

全通过摆法（rotation 均为 0）：
    +-------+-------+
    |   A   |   B   |
    +-------+-------+
    |   C   |   D   |
    +-------+-------+

四条要求组各占独立路径（槽位互不冲突，故四个连通分量彼此隔离）：
  G1 只过 AB 缝槽0：A.E0 -- B.W0
  G2 走 AC 缝槽1 入 C、经块内 N1-E1、过 CD 缝槽1：A.S1 -- C -- D.W1
  G3 只过 CD 缝槽0：C.E0 -- D.W0
  G4 走 BD 缝槽1 入 D、经块内 N1-W2、过 CD 缝槽2：B.S1 -- D -- C.E2

方块 CX 与 C 接点完全相同（接缝仍对齐），但在块内把 L1、L2 用凸线接通，
使 G3 与 G4 串接到同一连通分量，用于演示“串接”核查。
"""
from .db import save_block, save_group, set_cell, set_grid_size


def _c(edge, slot):
    return (edge, slot)


def _line(label, a, b):
    return (label, a, b)


BLOCKS = {
    "A": {
        "label": "西北块A", "slots": 3,
        "connectors": [_c("E", 0), _c("S", 1)],
        "locations": [("L1", "A-入口"), ("L2", "A-服务台")],
        "lines": [
            _line("A1", ("connector", "E0"), ("location", "L1")),
            _line("A2", ("connector", "S1"), ("location", "L2")),
        ],
    },
    "B": {
        "label": "东北块B", "slots": 3,
        "connectors": [_c("W", 0), _c("S", 1)],
        "locations": [("L1", "B-电梯厅"), ("L2", "B-饮水处")],
        "lines": [
            _line("B1", ("connector", "W0"), ("location", "L1")),
            _line("B2", ("connector", "S1"), ("location", "L2")),
        ],
    },
    "C": {
        "label": "西南块C", "slots": 3,
        "connectors": [_c("N", 1), _c("E", 0), _c("E", 1), _c("E", 2)],
        "locations": [("L1", "C-坡道"), ("L2", "C-卫生间")],
        "lines": [
            _line("C1", ("connector", "N1"), ("connector", "E1")),
            _line("C2", ("connector", "E0"), ("location", "L1")),
            _line("C3", ("connector", "E2"), ("location", "L2")),
        ],
    },
    "D": {
        "label": "东南块D", "slots": 3,
        "connectors": [_c("W", 0), _c("W", 1), _c("W", 2), _c("N", 1)],
        "locations": [("L1", "D-出口"), ("L2", "D-咨询台")],
        "lines": [
            _line("D1", ("connector", "W0"), ("location", "L1")),
            _line("D2", ("connector", "W1"), ("location", "L2")),
            _line("D3", ("connector", "N1"), ("connector", "W2")),
        ],
    },
    "CX": {
        "label": "西南块C-串接样件", "slots": 3,
        # 接点与 C 完全相同，保证接缝仍对齐
        "connectors": [_c("N", 1), _c("E", 0), _c("E", 1), _c("E", 2)],
        "locations": [("L1", "CX-坡道"), ("L2", "CX-卫生间")],
        "lines": [
            _line("X1", ("connector", "N1"), ("connector", "E1")),
            _line("X2", ("connector", "E0"), ("location", "L1")),
            # 关键区别：L1 与 L2 块内直连，G3、G4 被串接
            _line("X3", ("location", "L1"), ("location", "L2")),
            _line("X4", ("location", "L2"), ("connector", "E2")),
        ],
    },
}

GROUPS = [
    ("G1 入口-电梯厅", ["A@L1", "B@L1"]),
    ("G2 服务台-咨询台", ["A@L2", "D@L2"]),
    ("G3 坡道-出口", ["C@L1", "D@L1"]),
    ("G4 饮水处-卫生间", ["B@L2", "C@L2"]),
]


def load_seed(conn):
    for bid, spec in BLOCKS.items():
        save_block(conn, bid, spec["label"], spec["slots"],
                   spec["connectors"], spec["locations"], spec["lines"])
    for name, members in GROUPS:
        save_group(conn, name, members)
    set_grid_size(conn, 2, 2)
    set_cell(conn, 0, 0, "A", 0)
    set_cell(conn, 0, 1, "B", 0)
    set_cell(conn, 1, 0, "C", 0)
    set_cell(conn, 1, 1, "D", 0)
