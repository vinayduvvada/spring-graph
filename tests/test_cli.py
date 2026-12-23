"""Tests for the spring-graph CLI, via main() and the module entry."""

import json
import shutil
import subprocess
import sys

import pytest

from spring_graph.cli import main
from spring_graph.graph import build_db

from conftest import build_literal_data


@pytest.fixture
def cli_db(tmp_path, monkeypatch):
    """Build a literal graph db at the default location and cd there."""
    monkeypatch.chdir(tmp_path)
    nodes, edges = build_literal_data()
    db_path = tmp_path / ".springgraph" / "springgraph.db"
    build_db(db_path, nodes, edges)
    return db_path


def _run(argv):
    return main(argv)


def test_version(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert "spring-graph 0.3.0" in capsys.readouterr().out


def test_version_via_module_entry(tmp_path):
    result = subprocess.run(
        [sys.executable, "-m", "spring_graph", "--version"],
        capture_output=True, text=True, cwd=str(tmp_path),
    )
    assert result.returncode == 0
    assert "spring-graph 0.3.0" in result.stdout


def test_demo_human(tmp_path, monkeypatch, capsys):
    # Demo needs no scan first and leaves nothing behind in the cwd.
    monkeypatch.chdir(tmp_path)
    assert main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "spring-graph demo" in out
    assert "Scanned 15 files." in out
    assert "Endpoints: 5" in out
    assert "GET /api/orders" in out
    assert "table orders" in out
    assert "Tables: orders" in out
    assert "/api/public/** -> permitAll (public)" in out
    assert "GET /api/public/info" in out
    assert "which endpoints touch table orders" in out
    assert "claude mcp add spring-graph" in out
    assert not (tmp_path / ".springgraph").exists()


def test_demo_json(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["demo", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["demo"] == "bookstore"
    assert data["stats"]["files"] == 15
    assert data["stats"]["endpoints"] == 5
    assert data["trace"]["tables"] == ["orders"]
    assert data["trace"]["endpoint"]["path"] == "/api/orders"
    public = next(item for item in data["security_rules"]
                  if item["action"] == "permitAll")
    assert public["public"] is True
    assert "orders" in data["ask"]["answer"]
    assert data["next_steps"]


def test_missing_db_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["endpoints"]) == 1
    err = capsys.readouterr().err
    assert "scan" in err
    assert "spring-graph scan" in err


def test_endpoints_human(cli_db, capsys):
    assert main(["endpoints"]) == 0
    out = capsys.readouterr().out
    assert "GET /api/orders" in out
    assert "POST /api/orders" in out
    assert "GET /api/public/info" in out


def test_endpoints_json(cli_db, capsys):
    assert main(["endpoints", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 5
    assert {item["path"] for item in data} == {
        "/api/orders", "/api/orders/{id}", "/api/orders/search",
        "/api/public/info",
    }


def test_endpoints_table_filter(cli_db, capsys):
    assert main(["endpoints", "--table", "orders", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 4
    assert main(["endpoints", "--table", "customers"]) == 0
    assert "POST /api/orders" in capsys.readouterr().out


def test_global_db_option(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    nodes, edges = build_literal_data()
    db_path = tmp_path / "elsewhere.db"
    build_db(db_path, nodes, edges)
    assert main(["--db", str(db_path), "entities"]) == 0
    assert "Order -> orders" in capsys.readouterr().out


def test_trace_human_and_json(cli_db, capsys):
    assert main(["trace", "GET", "/api/orders"]) == 0
    out = capsys.readouterr().out
    assert "GET /api/orders" in out
    assert "table orders" in out
    assert main(["trace", "GET", "/api/orders", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "orders" in data["tables"]
    assert data["endpoint"]["path"] == "/api/orders"


def test_trace_path_var(cli_db, capsys):
    assert main(["trace", "GET", "/api/orders/42", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["endpoint"]["method"] == "getOrder"


def test_trace_unknown_endpoint(cli_db, capsys):
    assert main(["trace", "DELETE", "/api/nope"]) == 1
    assert "no endpoint" in capsys.readouterr().err


def test_trace_public_no_table(cli_db, capsys):
    assert main(["trace", "GET", "/api/public/info"]) == 0
    assert "Tables: none" in capsys.readouterr().out


def test_table_command(cli_db, capsys):
    assert main(["table", "orders"]) == 0
    out = capsys.readouterr().out
    assert "GET /api/orders" in out
    assert "POST /api/orders" in out
    assert main(["table", "orders", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 4
    assert all("via" in item for item in data)
    assert main(["table", "nope"]) == 0
    assert "No endpoints" in capsys.readouterr().out


def test_beans_command(cli_db, capsys):
    assert main(["beans"]) == 0
    out = capsys.readouterr().out
    assert "objectMapper" in out
    assert "passwordEncoder" in out
    assert main(["beans", "--name", "objectMapper", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 1
    assert data[0]["type"] == "ObjectMapper"


def test_entities_command(cli_db, capsys):
    assert main(["entities", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {item["name"] for item in data} == {
        "Customer", "Order", "OrderItem", "Product"}
    assert main(["entities"]) == 0
    assert "Order -> orders" in capsys.readouterr().out


def test_security_command(cli_db, capsys):
    assert main(["security"]) == 0
    out = capsys.readouterr().out
    assert "permitAll" in out
    assert "hasRole('ADMIN')" in out
    assert "/api/public/info" in out
    assert main(["security", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 3
    public = next(item for item in data if item["action"] == "permitAll")
    assert public["public"] is True


def test_migrations_command(cli_db, capsys):
    assert main(["migrations"]) == 0
    out = capsys.readouterr().out
    assert "V1__create_customers_orders" in out
    assert "customers" in out
    assert main(["migrations", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["creates"] == [
        "customers", "order_items", "orders", "products"]


def test_stats_command(cli_db, capsys):
    assert main(["stats"]) == 0
    out = capsys.readouterr().out
    assert "endpoints: 5" in out
    assert "entities: 4" in out
    assert main(["stats", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["endpoints"] == 5
    assert data["tables"] == 4


def test_search_command(cli_db, capsys):
    assert main(["search", "OrderController"]) == 0
    assert "OrderController" in capsys.readouterr().out
    assert main(["search", "OrderController", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data
    assert main(["search", "zzzznothinghere"]) == 0
    assert "No matches" in capsys.readouterr().out


def test_ask_command(cli_db, capsys):
    assert main(["ask", "which endpoints touch table orders?"]) == 0
    out = capsys.readouterr().out
    assert "orders" in out
    assert "spring-graph endpoints --table orders" in out
    assert main(["ask", "is endpoint GET /api/public/info public?",
                 "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["intent"] == "endpoint_public"
    assert data["data"]["public"] is True
    assert main(["ask", "what is the weather today?"]) == 0
    assert "could not match" in capsys.readouterr().out


def test_scan_writes_db_and_prints_summary(tmp_path, monkeypatch, capsys):
    try:
        from spring_graph import spring_extract  # noqa: F401
    except ImportError:
        pytest.skip("spring_graph.spring_extract is not available yet")
    from conftest import FIXTURE_ROOT

    monkeypatch.chdir(tmp_path)
    repo_copy = tmp_path / "demo-app"
    shutil.copytree(FIXTURE_ROOT, repo_copy)
    assert main(["scan", str(repo_copy)]) == 0
    out = capsys.readouterr().out
    assert "Scanned" in out
    assert "Endpoints:" in out
    db_path = repo_copy / ".springgraph" / "springgraph.db"
    assert db_path.exists()
    assert main(["endpoints", "--db", str(db_path), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) >= 5


def test_mcp_without_module(cli_db, capsys):
    try:
        from spring_graph import mcp_server  # noqa: F401
    except ImportError:
        assert main(["mcp"]) == 1
        assert "not available" in capsys.readouterr().err
        return
    pytest.skip("mcp_server module exists; covered by its own tests")


def test_install_without_module(cli_db, capsys):
    try:
        from spring_graph import skill  # noqa: F401
    except ImportError:
        assert main(["install"]) == 1
        assert "not available" in capsys.readouterr().err
        return
    pytest.skip("skill module exists; covered by its own tests")
