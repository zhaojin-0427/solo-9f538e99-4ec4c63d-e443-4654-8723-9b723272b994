# -*- coding: utf-8 -*-
"""SQLite 表结构与初始化。"""

SCHEMA = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    rows INTEGER NOT NULL DEFAULT 2,
    cols INTEGER NOT NULL DEFAULT 2,
    check_open INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS blocks (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    slots_per_edge INTEGER NOT NULL DEFAULT 3,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS connectors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id TEXT NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
    edge TEXT NOT NULL CHECK (edge IN ('N','E','S','W')),
    slot INTEGER NOT NULL,
    UNIQUE (block_id, edge, slot)
);

CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id TEXT NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
    loc_code TEXT NOT NULL,
    label TEXT NOT NULL,
    UNIQUE (block_id, loc_code)
);

CREATE TABLE IF NOT EXISTS lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    block_id TEXT NOT NULL REFERENCES blocks(id) ON DELETE CASCADE,
    label TEXT NOT NULL,
    endpoint1_kind TEXT NOT NULL CHECK (endpoint1_kind IN ('connector','location')),
    endpoint1_ref TEXT NOT NULL,
    endpoint2_kind TEXT NOT NULL CHECK (endpoint2_kind IN ('connector','location')),
    endpoint2_ref TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS req_groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    members TEXT NOT NULL  -- JSON 数组，元素为 块id@地点code
);

CREATE TABLE IF NOT EXISTS cells (
    row INTEGER NOT NULL,
    col INTEGER NOT NULL,
    block_id TEXT REFERENCES blocks(id) ON DELETE SET NULL,
    rotation INTEGER NOT NULL DEFAULT 0 CHECK (rotation IN (0,1,2,3)),
    PRIMARY KEY (row, col)
);

CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    result TEXT NOT NULL CHECK (result IN ('issued','rejected')),
    note TEXT NOT NULL DEFAULT '',
    error_count INTEGER NOT NULL,
    warning_count INTEGER NOT NULL,
    problems TEXT NOT NULL,   -- JSON
    warnings_json TEXT NOT NULL,
    components TEXT NOT NULL, -- JSON
    snapshot TEXT NOT NULL,   -- JSON：入账时的摆法与建模数据
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""
