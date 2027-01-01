"""Tests for scheduled jobs, listeners, Kafka consumers, and db discovery."""

import json
import shutil
from pathlib import Path

import pytest

from spring_graph.cli import main
from spring_graph.graph import build_db, discover_db, node_id, open_db
from spring_graph.query import ask, graph_stats, list_jobs
from spring_graph.spring_extract import scan_repository

JOBS_ROOT = Path(__file__).parent / "fixtures" / "jobs-app"
ORDER_JOBS = "com.example.jobs.jobs.OrderJobs"


@pytest.fixture(scope="module")
def scanned():
    return scan_repository(JOBS_ROOT)


@pytest.fixture
def jobs_db(tmp_path, scanned):
    db_path = tmp_path / ".springgraph" / "springgraph.db"
    build_db(db_path, scanned["nodes"], scanned["edges"],
             files=scanned["files"])
    return db_path


def _jobs(scanned):
    return [node for node in scanned["nodes"] if node["kind"] == "job"]


def _job(scanned, name, kind=None):
    matches = [node for node in _jobs(scanned)
               if node["name"] == name
               and (kind is None or node["extra"]["kind"] == kind)]
    assert len(matches) == 1, (name, kind, matches)
    return matches[0]


def _has_edge(scanned, src, dst, kind):
    return any(edge["src"] == src and edge["dst"] == dst
               and edge["kind"] == kind for edge in scanned["edges"])


def test_all_job_kinds_extracted(scanned):
    kinds = [node["extra"]["kind"] for node in _jobs(scanned)]
    assert kinds.count("scheduled") == 4
    assert kinds.count("listener") == 2
    assert kinds.count("transactional_listener") == 1
    assert kinds.count("kafka_listener") == 4


def test_scheduled_cron_and_zone(scanned):
    job = _job(scanned, "nightlyReport", "scheduled")
    assert job["qualified_name"] == f"{ORDER_JOBS}.nightlyReport"
    assert job["extra"]["cron"] == "0 0 2 * * *"
    assert job["extra"]["zone"] == "UTC"
    assert job["extra"]["schedule"] == "0 0 2 * * *"
    assert job["extra"]["class"] == ORDER_JOBS
    assert "zone UTC" in job["extra"]["description"]


def test_scheduled_fixed_rate_and_placeholders(scanned):
    job = _job(scanned, "pollOrders", "scheduled")
    assert job["extra"]["fixed_rate"] == 5000
    assert job["extra"]["initial_delay"] == "${app.warmup:1000}"
    assert job["extra"]["time_unit"] == "SECONDS"
    assert job["extra"]["description"].startswith("every 5000 seconds")


def test_schedules_container_expands(scanned):
    cleanup = [node for node in _jobs(scanned) if node["name"] == "cleanup"]
    assert len(cleanup) == 2
    descriptions = {node["extra"]["description"] for node in cleanup}
    assert "cron '0 0 3 * * *'" in descriptions
    assert any("cleanup-delay" in text for text in descriptions)
    qualified = {node["qualified_name"] for node in cleanup}
    assert len(qualified) == 2


def test_event_listener_classes_and_condition(scanned):
    job = _job(scanned, "onOrderEvent", "listener")
    assert job["extra"]["event_types"] == ["OrderPlaced", "OrderCancelled"]
    assert job["extra"]["event_type"] == "OrderPlaced"
    assert job["extra"]["event_type_qn"] == \
        "com.example.jobs.event.OrderPlaced"
    assert job["extra"]["condition"] == "#event.total > 100"
    for event in ("OrderPlaced", "OrderCancelled"):
        assert _has_edge(
            scanned, job["id"],
            node_id("class", f"com.example.jobs.event.{event}"),
            "listens_to")
    class_names = {node["qualified_name"] for node in scanned["nodes"]
                   if node["kind"] == "class"}
    assert "com.example.jobs.event.OrderCancelled" in class_names


def test_transactional_listener_phase(scanned):
    job = _job(scanned, "onOrderPlaced", "transactional_listener")
    assert job["extra"]["phase"] == "AFTER_ROLLBACK"
    assert job["extra"]["fallback_execution"] is True
    assert job["extra"]["event_type"] == "OrderPlaced"
    assert "after rollback" in job["extra"]["description"]


def test_kafka_topics_group_and_concurrency(scanned):
    job = _job(scanned, "onOrderMessage", "kafka_listener")
    assert job["extra"]["topics"] == ["orders", "order-updates"]
    assert job["extra"]["group_id"] == "${app.group:orders-app}"
    assert job["extra"]["concurrency"] == "3"
    topics = {node["name"] for node in scanned["nodes"]
              if node["kind"] == "topic"}
    assert {"orders", "order-updates", "payments"} <= topics
    assert _has_edge(scanned, job["id"], node_id("topic", "orders"),
                     "consumes")


def test_kafka_topic_pattern(scanned):
    job = _job(scanned, "onOrderPattern", "kafka_listener")
    assert job["extra"]["topics"] == []
    assert job["extra"]["topic_pattern"] == "orders-.*"
    assert job["extra"]["group_id"] == "orders-pattern"


def test_class_level_kafka_listener_handlers(scanned):
    for name in ("onPayment", "onOther"):
        job = _job(scanned, name, "kafka_listener")
        assert job["extra"]["topics"] == ["payments"]
        assert job["extra"]["group_id"] == "payments-app"
        assert job["extra"]["class_level"] is True


def test_external_event_type_is_unresolved(scanned):
    job = _job(scanned, "onReady", "listener")
    assert job["extra"]["event_type"] == "ApplicationReadyEvent"
    assert job["extra"]["event_type_qn"] is None
    edges = [edge for edge in scanned["edges"]
             if edge["src"] == job["id"] and edge["kind"] == "listens_to"]
    assert len(edges) == 1
    assert edges[0]["extra"].get("unresolved") is True


def test_job_edges_to_method_and_bean(scanned):
    job = _job(scanned, "nightlyReport", "scheduled")
    assert _has_edge(scanned, node_id("method", f"{ORDER_JOBS}.nightlyReport"),
                     job["id"], "has_job")
    assert _has_edge(scanned, job["id"], node_id("class", ORDER_JOBS),
                     "declared_in")


def test_list_jobs_filters(jobs_db):
    conn = open_db(jobs_db)
    try:
        assert len(list_jobs(conn)) == 11
        assert len(list_jobs(conn, kind="scheduled")) == 4
        assert len(list_jobs(conn, kind="kafka")) == 4
        assert len(list_jobs(conn, kind="event")) == 2
        assert len(list_jobs(conn, kind="transactional")) == 1
        assert list_jobs(conn, kind="nonsense") == []
        by_topic = list_jobs(conn, topic="payments")
        assert {job["name"] for job in by_topic} == {"onPayment", "onOther"}
        by_event = list_jobs(conn, event="OrderCancelled")
        assert [job["name"] for job in by_event] == ["onOrderEvent"]
        assert graph_stats(conn)["jobs"] == 11
    finally:
        conn.close()


def test_ask_jobs_questions(jobs_db):
    conn = open_db(jobs_db)
    try:
        result = ask(conn, "what scheduled jobs are there?")
        assert result["intent"] == "list_jobs"
        assert "nightlyReport" in result["answer"]
        assert result["command"] == "spring-graph jobs --kind scheduled"
        result = ask(conn, "who consumes topic payments?")
        assert {job["name"] for job in result["data"]} == \
            {"onPayment", "onOther"}
        result = ask(conn, "who listens to OrderCancelled?")
        assert [job["name"] for job in result["data"]] == ["onOrderEvent"]
    finally:
        conn.close()


def test_cli_jobs_command(jobs_db, monkeypatch, capsys):
    monkeypatch.chdir(jobs_db.parent.parent)
    assert main(["jobs"]) == 0
    out = capsys.readouterr().out
    assert "OrderJobs.nightlyReport [scheduled]" in out
    assert "consumes topics orders, order-updates" in out
    assert main(["jobs", "--kind", "kafka", "--topic", "payments",
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {job["name"] for job in data} == {"onPayment", "onOther"}
    assert main(["stats"]) == 0
    assert "jobs: 11" in capsys.readouterr().out


def test_mcp_list_jobs_tool(jobs_db):
    from spring_graph import mcp_server

    result = mcp_server.list_jobs_tool(db=str(jobs_db), kind="kafka",
                                       topic="orders")
    names = {job["name"] for job in result}
    assert "onOrderMessage" in names
    assert "onPayment" not in names


def test_ui_topic_layer_and_job_label(jobs_db):
    from spring_graph.ui import build_view_data

    conn = open_db(jobs_db)
    try:
        data = build_view_data(conn)
    finally:
        conn.close()
    layers = {layer["name"] for layer in data["layers"]}
    assert "job" in layers
    assert "topic" in layers
    labels = [node["label"] for node in data["nodes"]
              if node["kind"] == "job"]
    assert any("nightlyReport (cron" in label for label in labels)


def _write_db(directory):
    db_path = Path(directory) / ".springgraph" / "springgraph.db"
    build_db(db_path, [], [])
    return db_path


def test_discover_db_child_scan_root(tmp_path):
    db_path = _write_db(tmp_path / "app")
    found, searched = discover_db(tmp_path)
    assert found == db_path.resolve()
    assert db_path.resolve() in searched


def test_discover_db_prefers_cwd_then_parent(tmp_path):
    child_db = _write_db(tmp_path / "app")
    parent_db = _write_db(tmp_path)
    found, _searched = discover_db(tmp_path)
    assert found == parent_db.resolve()
    assert found != child_db.resolve()
    nested = tmp_path / "app" / "src" / "main"
    nested.mkdir(parents=True)
    found, _searched = discover_db(nested)
    assert found == child_db.resolve()


def test_discover_db_ambiguous_children(tmp_path):
    _write_db(tmp_path / "app-one")
    _write_db(tmp_path / "app-two")
    found, searched = discover_db(tmp_path)
    assert found is None
    existing = [path for path in searched if path.is_file()]
    assert len(existing) == 2


def test_scan_subfolder_then_ui_from_parent(tmp_path, monkeypatch, capsys):
    app = tmp_path / "jobs-app"
    shutil.copytree(JOBS_ROOT, app)
    monkeypatch.chdir(tmp_path)
    assert main(["scan", str(app)]) == 0
    capsys.readouterr()
    assert main(["ui"]) == 0
    out = capsys.readouterr().out
    assert "UI written to" in out
    assert (app / ".springgraph" / "spring-graph.html").exists()
    assert main(["jobs", "--kind", "scheduled"]) == 0
    assert "nightlyReport" in capsys.readouterr().out


def test_missing_db_error_lists_searched(tmp_path, monkeypatch, capsys):
    (tmp_path / "app").mkdir()
    monkeypatch.chdir(tmp_path)
    assert main(["endpoints"]) == 1
    err = capsys.readouterr().err
    assert "Searched:" in err
    assert str(tmp_path / ".springgraph" / "springgraph.db") in err
    assert str(tmp_path / "app" / ".springgraph"
               / "springgraph.db") in err
    assert "spring-graph scan" in err


def test_ambiguous_child_dbs_error(tmp_path, monkeypatch, capsys):
    _write_db(tmp_path / "app-one")
    _write_db(tmp_path / "app-two")
    monkeypatch.chdir(tmp_path)
    assert main(["endpoints"]) == 1
    err = capsys.readouterr().err
    assert "More than one child scan root" in err
    assert "app-one" in err
    assert "app-two" in err


def test_explicit_db_and_env_beat_discovery(tmp_path, monkeypatch, capsys):
    _write_db(tmp_path / "app")
    explicit = _write_db(tmp_path / "elsewhere")
    monkeypatch.chdir(tmp_path)
    assert main(["stats", "--db", str(explicit)]) == 0
    capsys.readouterr()
    monkeypatch.setenv("SPRING_GRAPH_DB", str(explicit))
    assert main(["stats"]) == 0
    capsys.readouterr()


def test_positional_event_class_and_constant_topic(tmp_path):
    source = tmp_path / "src" / "main" / "java" / "com" / "example" / "x"
    source.mkdir(parents=True)
    (source / "X.java").write_text(
        "package com.example.x;\n"
        "import org.springframework.context.event.EventListener;\n"
        "import org.springframework.kafka.annotation.KafkaListener;\n"
        "import org.springframework.kafka.annotation.KafkaListeners;\n"
        "import org.springframework.stereotype.Component;\n"
        "@Component\n"
        "class X {\n"
        "    @EventListener(OrderPlaced.class)\n"
        "    void onEvent(OrderPlaced event) {}\n"
        "    @KafkaListener(topics = Topics.ORDERS, groupId = \"g\")\n"
        "    void onMessage(String message) {}\n"
        "    @KafkaListeners({"
        "@KafkaListener(topics = \"a\", groupId = \"g\"), "
        "@KafkaListener(topics = \"b\", groupId = \"g\")})\n"
        "    void onBoth(String message) {}\n"
        "}\n"
        "class OrderPlaced {}\n",
        encoding="utf-8")
    result = scan_repository(tmp_path)
    jobs = [node for node in result["nodes"] if node["kind"] == "job"]
    by_name = {}
    for job in jobs:
        by_name.setdefault(job["name"], []).append(job)
    assert by_name["onEvent"][0]["extra"]["event_types"] == ["OrderPlaced"]
    kafka = by_name["onMessage"][0]
    assert kafka["extra"]["topics"] == []
    assert kafka["extra"]["topic_refs"] == ["Topics.ORDERS"]
    assert "Topics.ORDERS" in kafka["extra"]["description"]
    assert len(by_name["onBoth"]) == 2
    topics = {node["name"] for node in result["nodes"]
              if node["kind"] == "topic"}
    assert topics == {"a", "b"}
