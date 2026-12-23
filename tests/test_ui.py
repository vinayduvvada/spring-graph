"""Tests for the offline HTML graph viewer export."""

import json
import re

from spring_graph.cli import main
from spring_graph.graph import build_db, node_id, open_db
from spring_graph.ui import build_view_data, export_ui, node_layer, render_html


def _node(kind, qn, name, extra=None):
    return {"id": node_id(kind, qn), "kind": kind, "name": name,
            "qualified_name": qn, "file": "src/App.java", "line": 7,
            "extra": extra or {}}


def _sample_db(tmp_path):
    nodes = [
        _node("endpoint", "GET /api/orders", "listOrders",
              {"http_method": "GET", "path": "/api/orders"}),
        _node("class", "com.example.OrderController", "OrderController",
              {"annotations": ["RestController"]}),
        _node("class", "com.example.OrderService", "OrderService",
              {"annotations": ["Service"]}),
        _node("repository", "com.example.OrderRepository", "OrderRepository"),
        _node("entity", "com.example.Order", "Order", {"table": "orders"}),
        _node("table", "orders", "orders", {"columns": ["id", "total"]}),
        _node("derived_query", "com.example.OrderRepository.findByStatus",
              "findByStatus"),
        _node("security_rule", "/api/**", "/api/**"),
        _node("migration", "V1__orders.sql", "V1__orders.sql"),
        _node("bean", "dataSource", "dataSource"),
    ]
    by_qn = {(n["kind"], n["qualified_name"]): n["id"] for n in nodes}
    edges = [
        {"src": by_qn[("endpoint", "GET /api/orders")],
         "dst": by_qn[("class", "com.example.OrderController")],
         "kind": "handles", "extra": {}},
        {"src": by_qn[("class", "com.example.OrderController")],
         "dst": by_qn[("class", "com.example.OrderService")],
         "kind": "injects", "extra": {}},
        {"src": by_qn[("repository", "com.example.OrderRepository")],
         "dst": by_qn[("entity", "com.example.Order")],
         "kind": "manages", "extra": {}},
        {"src": by_qn[("entity", "com.example.Order")],
         "dst": by_qn[("table", "orders")],
         "kind": "maps_to", "extra": {}},
        {"src": "missing", "dst": by_qn[("table", "orders")],
         "kind": "calls", "extra": {}},
    ]
    db_path = tmp_path / "graph.db"
    build_db(db_path, nodes, edges, files=["src/App.java"])
    return db_path


def test_node_layer_classifies_spring_classes():
    assert node_layer({"kind": "class",
                       "extra": {"annotations": ["RestController"]}}) == \
        "controller"
    assert node_layer({"kind": "class",
                       "extra": {"annotations": ["Service"]}}) == "service"
    assert node_layer({"kind": "class",
                       "extra": {"annotations": ["Configuration"]}}) == \
        "component"
    assert node_layer({"kind": "table", "extra": {}}) == "table"
    assert node_layer({"kind": "mystery", "extra": {}}) == "other"


def test_view_data_layers_layout_and_dangling_edges(tmp_path):
    conn = open_db(_sample_db(tmp_path))
    try:
        data = build_view_data(conn)
    finally:
        conn.close()
    layers = {layer["name"]: layer["count"] for layer in data["layers"]}
    assert layers["controller"] == 1
    assert layers["service"] == 1
    assert layers["endpoint"] == 1
    assert len(data["edges"]) == 4
    xs = {node["layer"]: node["x"] for node in data["nodes"]}
    assert xs["endpoint"] < xs["controller"] < xs["service"]
    assert xs["repository"] < xs["entity"] < xs["table"]
    endpoint = [n for n in data["nodes"] if n["layer"] == "endpoint"][0]
    assert endpoint["label"] == "GET /api/orders"


def test_render_is_deterministic_offline_and_escaped(tmp_path):
    conn = open_db(_sample_db(tmp_path))
    try:
        data = build_view_data(conn)
    finally:
        conn.close()
    data["nodes"][0]["label"] = "</script><script>alert(1)</script>"
    first = render_html(data, title="demo <b>")
    second = render_html(data, title="demo <b>")
    assert first == second
    assert "</script><script>alert(1)" not in first
    assert "\\u003c/script\\u003e" in first
    assert "demo &lt;b&gt;" in first
    assert "http://" not in first.replace(
        "http://www.w3.org/2000/svg", "")
    assert "https://" not in first
    assert "Trace endpoint" in first
    assert "UML" in first and "Lifecycle" in first
    match = re.search(r"const DATA=(\{.*?\});\nconst byId", first, re.S)
    assert match is not None
    parsed = json.loads(match.group(1))
    assert parsed["nodes"][0]["label"].startswith("</script>")


def test_export_ui_writes_file_and_creates_parents(tmp_path):
    conn = open_db(_sample_db(tmp_path))
    out = tmp_path / "nested" / "graph.html"
    try:
        report = export_ui(conn, out)
    finally:
        conn.close()
    assert report["nodes"] == 10
    assert report["edges"] == 4
    assert out.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")


def test_cli_ui_default_out_next_to_db(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    db_path = tmp_path / ".springgraph" / "springgraph.db"
    db_path.parent.mkdir(parents=True)
    sample = _sample_db(tmp_path)
    db_path.write_bytes(sample.read_bytes())
    assert main(["ui"]) == 0
    out = capsys.readouterr().out
    assert "UI written to" in out
    assert (db_path.parent / "spring-graph.html").exists()


def test_cli_ui_missing_db_errors(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["ui"]) == 1
    assert "scan" in capsys.readouterr().err
