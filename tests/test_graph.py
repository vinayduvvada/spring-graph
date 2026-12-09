"""Tests for the SQLite graph store in spring_graph.graph."""

import sqlite3

from spring_graph.graph import (
    build_db,
    get_edges,
    get_nodes,
    node_by_id,
    node_by_qn,
    open_db,
)
from spring_graph.query import search_graph

from conftest import build_literal_data


def _dump(db_path):
    conn = sqlite3.connect(db_path)
    try:
        dump = {}
        dump["nodes"] = conn.execute(
            "SELECT * FROM nodes ORDER BY id"
        ).fetchall()
        dump["edges"] = conn.execute(
            "SELECT * FROM edges ORDER BY src, dst, kind"
        ).fetchall()
        dump["meta"] = conn.execute(
            "SELECT * FROM meta ORDER BY key"
        ).fetchall()
        dump["fts"] = conn.execute(
            "SELECT rowid, name, qualified_name, file FROM node_fts "
            "ORDER BY rowid"
        ).fetchall()
        return dump
    finally:
        conn.close()


def test_build_db_creates_schema(tmp_path):
    nodes, edges = build_literal_data()
    db_path = build_db(tmp_path / "graph.db", nodes, edges)
    assert db_path.exists()
    conn = open_db(db_path)
    try:
        tables = {
            row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {"nodes", "edges", "meta", "node_fts"} <= tables
        assert len(get_nodes(conn)) == len(nodes)
        assert len(get_edges(conn)) == len(edges)
    finally:
        conn.close()


def test_build_db_deletes_existing_file(tmp_path):
    db_path = tmp_path / "graph.db"
    db_path.write_text("stale content that is not a database")
    nodes, edges = build_literal_data()
    build_db(db_path, nodes, edges)
    conn = open_db(db_path)
    try:
        assert len(get_nodes(conn)) == len(nodes)
    finally:
        conn.close()


def test_deterministic_rebuild(tmp_path):
    nodes, edges = build_literal_data()
    first = build_db(tmp_path / "first.db", nodes, edges)
    second = build_db(tmp_path / "second.db", nodes, edges)
    assert _dump(first) == _dump(second)
    rebuild = build_db(tmp_path / "first.db", nodes, edges)
    assert _dump(rebuild) == _dump(first)


def test_nodes_sorted_by_id_and_edges_sorted(tmp_path):
    nodes, edges = build_literal_data()
    db_path = build_db(tmp_path / "graph.db", nodes, edges)
    conn = sqlite3.connect(db_path)
    try:
        ids = [row[0] for row in conn.execute("SELECT id FROM nodes")]
        assert ids == sorted(ids)
        triples = conn.execute(
            "SELECT src, dst, kind FROM edges"
        ).fetchall()
        assert triples == sorted(triples)
    finally:
        conn.close()


def test_meta_counts(tmp_path):
    nodes, edges = build_literal_data()
    db_path = build_db(tmp_path / "graph.db", nodes, edges)
    conn = open_db(db_path)
    try:
        meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
        assert meta["nodes"] == str(len(nodes))
        assert meta["edges"] == str(len(edges))
        assert meta["endpoints"] == "5"
        assert meta["entities"] == "4"
        assert meta["tables"] == "4"
        assert meta["beans"] == "2"
        assert meta["security_rules"] == "3"
        assert meta["migrations"] == "1"
        assert meta["files"] == "13"
    finally:
        conn.close()


def test_helpers(literal_graph):
    nodes = get_nodes(literal_graph)
    endpoints = get_nodes(literal_graph, kind="endpoint")
    assert len(endpoints) == 5
    assert all(node["kind"] == "endpoint" for node in endpoints)
    by_qn = node_by_qn(
        literal_graph, "com.example.bookstore.service.OrderService")
    assert by_qn is not None
    assert by_qn["name"] == "OrderService"
    assert node_by_id(literal_graph, by_qn["id"]) == by_qn
    assert node_by_qn(literal_graph, "com.example.NoSuchClass") is None
    assert node_by_id(literal_graph, "0" * 40) is None
    calls = get_edges(literal_graph, kind="calls")
    assert calls
    assert all(edge["kind"] == "calls" for edge in calls)
    assert isinstance(nodes[0]["extra"], dict)


def test_fts_search(literal_graph):
    results = search_graph(literal_graph, "OrderController")
    names = {node["name"] for node in results}
    assert "OrderController" in names
    assert results
    assert len(results) <= 50
    orders = search_graph(literal_graph, "orders")
    assert any(node["name"] == "orders" for node in orders)
    assert search_graph(literal_graph, "zzzznothinghere") == []
    assert search_graph(literal_graph, "!!!") == []
