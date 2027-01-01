"""Tests for the spring-graph MCP server and skill installer.

The tests build a small graph database with plain sqlite3 using the
documented schema, and call the plain tool functions directly. A stub
query module stands in for spring_graph.query, which is built in parallel,
so these tests do not depend on it. One stdio test calls a real tool over
the MCP protocol, and it is skipped until the real query module exists.
"""

import importlib.util
import json
import os
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from spring_graph import mcp_server, skill

NODES = [
    (
        "endpoint:GET:/api/orders",
        "endpoint",
        "GET /api/orders",
        "GET /api/orders",
        "OrderController.java",
        21,
        {"method": "GET", "path": "/api/orders",
         "handler": "com.example.bookstore.web.OrderController.listOrders"},
    ),
    (
        "endpoint:GET:/api/public/info",
        "endpoint",
        "GET /api/public/info",
        "GET /api/public/info",
        "PublicController.java",
        12,
        {"method": "GET", "path": "/api/public/info",
         "handler": "com.example.bookstore.web.PublicController.publicInfo"},
    ),
    (
        "method:OrderService.findAll",
        "method",
        "findAll",
        "com.example.bookstore.service.OrderService.findAll",
        "OrderService.java",
        18,
        {},
    ),
    (
        "repository:OrderRepository",
        "repository",
        "OrderRepository",
        "com.example.bookstore.repository.OrderRepository",
        "OrderRepository.java",
        10,
        {},
    ),
    (
        "entity:Order",
        "entity",
        "Order",
        "com.example.bookstore.model.Order",
        "Order.java",
        15,
        {"table": "orders"},
    ),
    (
        "table:orders",
        "table",
        "orders",
        "orders",
        "V1__create_customers_orders.sql",
        10,
        {},
    ),
    (
        "table:customers",
        "table",
        "customers",
        "customers",
        "V1__create_customers_orders.sql",
        1,
        {},
    ),
    (
        "bean:objectMapper",
        "bean",
        "objectMapper",
        "com.example.bookstore.config.AppConfig.objectMapper",
        "AppConfig.java",
        10,
        {"type": "com.fasterxml.jackson.databind.ObjectMapper"},
    ),
    (
        "bean:orderRepository",
        "bean",
        "orderRepository",
        "com.example.bookstore.repository.OrderRepository",
        "OrderRepository.java",
        10,
        {"type": "com.example.bookstore.repository.OrderRepository"},
    ),
    (
        "class:OrderService",
        "class",
        "OrderService",
        "com.example.bookstore.service.OrderService",
        "OrderService.java",
        12,
        {},
    ),
    (
        "class:AppConfig",
        "class",
        "AppConfig",
        "com.example.bookstore.config.AppConfig",
        "AppConfig.java",
        8,
        {},
    ),
    (
        "security:/api/public/**",
        "security_rule",
        "permitAll /api/public/**",
        "/api/public/**",
        "SecurityConfig.java",
        20,
        {"pattern": "/api/public/**", "access": "permitAll"},
    ),
    (
        "security:POST:/api/orders/**",
        "security_rule",
        "hasRole ADMIN POST /api/orders/**",
        "POST /api/orders/**",
        "SecurityConfig.java",
        21,
        {"pattern": "/api/orders/**", "method": "POST",
         "access": "hasRole('ADMIN')"},
    ),
    (
        "migration:V1",
        "migration",
        "V1__create_customers_orders",
        "V1__create_customers_orders",
        "V1__create_customers_orders.sql",
        1,
        {"version": "V1", "description": "create customers orders"},
    ),
]

EDGES = [
    ("endpoint:GET:/api/orders", "method:OrderService.findAll", "CALLS", {}),
    ("method:OrderService.findAll", "repository:OrderRepository", "CALLS", {}),
    ("repository:OrderRepository", "table:orders", "USES_TABLE", {}),
    ("entity:Order", "table:orders", "MAPS_TO", {}),
    ("class:OrderService", "bean:orderRepository", "INJECTS", {}),
    ("class:AppConfig", "bean:objectMapper", "DEFINES", {}),
    ("migration:V1", "table:orders", "CREATES", {}),
    ("migration:V1", "table:customers", "CREATES", {}),
]


def build_test_db(path):
    """Create a graph database with the documented schema and test data."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE nodes ("
        "id TEXT PRIMARY KEY, kind TEXT, name TEXT, qualified_name TEXT, "
        "file TEXT, line INTEGER, extra TEXT)"
    )
    conn.execute(
        "CREATE TABLE edges (src TEXT, dst TEXT, kind TEXT, extra TEXT, "
        "PRIMARY KEY (src, dst, kind))"
    )
    conn.execute(
        "CREATE VIRTUAL TABLE node_fts USING fts5(id, name, qualified_name)"
    )
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    for node in NODES:
        node_id, kind, name, qualified, file, line, extra = node
        conn.execute(
            "INSERT INTO nodes VALUES (?, ?, ?, ?, ?, ?, ?)",
            (node_id, kind, name, qualified, file, line, json.dumps(extra)),
        )
        conn.execute(
            "INSERT INTO node_fts VALUES (?, ?, ?)",
            (node_id, name, qualified),
        )
    for src, dst, kind, extra in EDGES:
        conn.execute(
            "INSERT INTO edges VALUES (?, ?, ?, ?)",
            (src, dst, kind, json.dumps(extra)),
        )
    conn.execute("INSERT INTO meta VALUES ('schema_version', '1')")
    conn.commit()
    conn.close()


def _rows(conn):
    """Read all nodes and edges into plain dicts."""
    conn.row_factory = sqlite3.Row
    nodes = {}
    for row in conn.execute("SELECT * FROM nodes"):
        item = dict(row)
        item["extra"] = json.loads(item["extra"] or "{}")
        nodes[item["id"]] = item
    edges = [dict(r) for r in conn.execute("SELECT * FROM edges")]
    return nodes, edges


def _walk(nodes, edges, start, forward=True):
    """Return the ids reachable from start following edges one way."""
    seen = set()
    frontier = [start]
    while frontier:
        current = frontier.pop()
        for edge in edges:
            nxt = edge["dst"] if forward else edge["src"]
            other = edge["src"] if forward else edge["dst"]
            if other == current and nxt not in seen:
                seen.add(nxt)
                frontier.append(nxt)
    return seen


def _public(node):
    """Keep the fields a query result exposes for one node."""
    return {
        "id": node["id"],
        "kind": node["kind"],
        "name": node["name"],
        "qualified_name": node["qualified_name"],
    }


# Stub query module: minimal implementations of the shared contract over
# the test graph, used only so the MCP layer can be tested on its own.
def _stub_list_endpoints(conn, table=None):
    nodes, edges = _rows(conn)
    result = []
    for node in nodes.values():
        if node["kind"] != "endpoint":
            continue
        if table is not None:
            reached = _walk(nodes, edges, node["id"])
            if f"table:{table}" not in reached:
                continue
        result.append(
            {
                "method": node["extra"]["method"],
                "path": node["extra"]["path"],
                "handler": node["extra"]["handler"],
                "file": node["file"],
                "line": node["line"],
            }
        )
    return sorted(result, key=lambda e: e["path"])


def _stub_trace_endpoint(conn, method, path):
    nodes, edges = _rows(conn)
    target = None
    for node in nodes.values():
        if (
            node["kind"] == "endpoint"
            and node["extra"].get("method") == method
            and node["extra"].get("path") == path
        ):
            target = node
            break
    if target is None:
        return {"method": method, "path": path, "found": False,
                "tables": [], "steps": []}
    reached = _walk(nodes, edges, target["id"])
    steps = [_public(nodes[i]) for i in sorted(reached)]
    tables = sorted(n["name"] for n in nodes.values()
                    if n["id"] in reached and n["kind"] == "table")
    return {
        "method": method,
        "path": path,
        "found": True,
        "handler": target["extra"]["handler"],
        "tables": tables,
        "steps": steps,
    }


def _stub_find_table_users(conn, table):
    nodes, edges = _rows(conn)
    reached = _walk(nodes, edges, f"table:{table}", forward=False)
    users = [_public(nodes[i]) for i in sorted(reached)
             if i in nodes and nodes[i]["kind"] != "table"]
    return sorted(users, key=lambda u: (u["kind"], u["name"]))


def _stub_list_beans(conn, name=None):
    nodes, _ = _rows(conn)
    beans = []
    for node in nodes.values():
        if node["kind"] != "bean":
            continue
        if name is not None and name not in node["name"]:
            continue
        beans.append(
            {
                "name": node["name"],
                "qualified_name": node["qualified_name"],
                "type": node["extra"].get("type"),
                "file": node["file"],
            }
        )
    return sorted(beans, key=lambda b: b["name"])


def _stub_find_bean_injectors(conn, bean):
    nodes, edges = _rows(conn)
    bean_ids = {n["id"] for n in nodes.values()
                if n["kind"] == "bean"
                and (n["name"] == bean or n["id"] == bean)}
    injectors = []
    for edge in edges:
        if edge["kind"] == "INJECTS" and edge["dst"] in bean_ids:
            injectors.append(_public(nodes[edge["src"]]))
    return sorted(injectors, key=lambda u: u["name"])


def _stub_list_entities(conn):
    nodes, _ = _rows(conn)
    return sorted(
        (
            {
                "name": n["name"],
                "qualified_name": n["qualified_name"],
                "table": n["extra"].get("table"),
            }
            for n in nodes.values()
            if n["kind"] == "entity"
        ),
        key=lambda e: e["name"],
    )


def _stub_security_rules(conn):
    nodes, _ = _rows(conn)
    return sorted(
        (
            {
                "pattern": n["extra"].get("pattern"),
                "method": n["extra"].get("method"),
                "access": n["extra"].get("access"),
            }
            for n in nodes.values()
            if n["kind"] == "security_rule"
        ),
        key=lambda r: (r["pattern"] or "", r["method"] or ""),
    )


def _stub_list_migrations(conn):
    nodes, _ = _rows(conn)
    return sorted(
        (
            {
                "version": n["extra"].get("version"),
                "description": n["extra"].get("description"),
                "name": n["name"],
            }
            for n in nodes.values()
            if n["kind"] == "migration"
        ),
        key=lambda m: m["version"] or "",
    )


def _stub_search_graph(conn, query):
    nodes, _ = _rows(conn)
    needle = query.lower()
    return sorted(
        (
            _public(n)
            for n in nodes.values()
            if needle in n["name"].lower()
            or needle in n["qualified_name"].lower()
        ),
        key=lambda r: r["name"],
    )


def _stub_graph_stats(conn):
    nodes, edges = _rows(conn)
    by_kind = {}
    for node in nodes.values():
        by_kind[node["kind"]] = by_kind.get(node["kind"], 0) + 1
    return {"nodes": len(nodes), "edges": len(edges), "by_kind": by_kind}


def _stub_list_derived_queries(conn, repository=None, table=None):
    return []


STUB_QUERY = SimpleNamespace(
    list_endpoints=_stub_list_endpoints,
    trace_endpoint=_stub_trace_endpoint,
    find_table_users=_stub_find_table_users,
    list_beans=_stub_list_beans,
    find_bean_injectors=_stub_find_bean_injectors,
    list_entities=_stub_list_entities,
    security_rules=_stub_security_rules,
    list_derived_queries=_stub_list_derived_queries,
    list_migrations=_stub_list_migrations,
    search_graph=_stub_search_graph,
    graph_stats=_stub_graph_stats,
)

EXPECTED_TOOLS = [
    "list_endpoints",
    "trace_endpoint",
    "find_table_users",
    "list_beans",
    "find_bean_injectors",
    "list_entities",
    "security_rules",
    "list_derived_queries",
    "list_jobs",
    "list_migrations",
    "search_graph",
    "graph_stats",
]


@pytest.fixture
def test_db(tmp_path):
    """Build the test graph database and return its path."""
    path = tmp_path / "springgraph.db"
    build_test_db(path)
    return path


@pytest.fixture
def stubbed_query(monkeypatch):
    """Route the lazy query import to the stub query module."""
    monkeypatch.setattr(mcp_server, "_load_query", lambda: STUB_QUERY)
    monkeypatch.delenv("SPRING_GRAPH_DB", raising=False)
    return STUB_QUERY


def test_list_endpoints_returns_both_endpoints(test_db, stubbed_query):
    result = mcp_server.list_endpoints_tool(db=str(test_db))
    paths = [(item["method"], item["path"]) for item in result]
    assert ("GET", "/api/orders") in paths
    assert ("GET", "/api/public/info") in paths
    assert json.dumps(result) is not None


def test_list_endpoints_filtered_by_table(test_db, stubbed_query):
    result = mcp_server.list_endpoints_tool(db=str(test_db), table="orders")
    assert [(item["method"], item["path"]) for item in result] == [
        ("GET", "/api/orders")
    ]
    assert mcp_server.list_endpoints_tool(
        db=str(test_db), table="customers"
    ) == []


def test_trace_endpoint_to_orders_table(test_db, stubbed_query):
    result = mcp_server.trace_endpoint_tool(
        db=str(test_db), method="GET", path="/api/orders"
    )
    assert result["found"] is True
    assert result["tables"] == ["orders"]
    assert result["handler"].endswith("OrderController.listOrders")
    names = {step["name"] for step in result["steps"]}
    assert {"findAll", "OrderRepository"} <= names


def test_trace_endpoint_unknown_returns_not_found(test_db, stubbed_query):
    result = mcp_server.trace_endpoint_tool(
        db=str(test_db), method="DELETE", path="/api/nope"
    )
    assert result["found"] is False
    assert result["tables"] == []


def test_find_table_users_orders(test_db, stubbed_query):
    result = mcp_server.find_table_users_tool(db=str(test_db), table="orders")
    names = {(item["kind"], item["name"]) for item in result}
    assert ("endpoint", "GET /api/orders") in names
    assert ("repository", "OrderRepository") in names
    assert ("entity", "Order") in names


def test_list_beans_and_name_filter(test_db, stubbed_query):
    result = mcp_server.list_beans_tool(db=str(test_db))
    assert {bean["name"] for bean in result} == {
        "objectMapper",
        "orderRepository",
    }
    filtered = mcp_server.list_beans_tool(db=str(test_db), name="object")
    assert [bean["name"] for bean in filtered] == ["objectMapper"]


def test_find_bean_injectors(test_db, stubbed_query):
    result = mcp_server.find_bean_injectors_tool(
        db=str(test_db), bean="orderRepository"
    )
    assert [item["name"] for item in result] == ["OrderService"]
    assert mcp_server.find_bean_injectors_tool(
        db=str(test_db), bean="objectMapper"
    ) == []


def test_list_entities(test_db, stubbed_query):
    result = mcp_server.list_entities_tool(db=str(test_db))
    assert result == [
        {
            "name": "Order",
            "qualified_name": "com.example.bookstore.model.Order",
            "table": "orders",
        }
    ]


def test_security_rules(test_db, stubbed_query):
    result = mcp_server.security_rules_tool(db=str(test_db))
    by_pattern = {rule["pattern"]: rule["access"] for rule in result}
    assert by_pattern["/api/public/**"] == "permitAll"
    assert by_pattern["/api/orders/**"] == "hasRole('ADMIN')"


def test_list_migrations(test_db, stubbed_query):
    result = mcp_server.list_migrations_tool(db=str(test_db))
    assert result == [
        {
            "version": "V1",
            "description": "create customers orders",
            "name": "V1__create_customers_orders",
        }
    ]


def test_search_graph(test_db, stubbed_query):
    result = mcp_server.search_graph_tool(db=str(test_db), query="Order")
    names = {item["name"] for item in result}
    assert {"GET /api/orders", "OrderRepository", "Order"} <= names
    assert mcp_server.search_graph_tool(db=str(test_db), query="zzz") == []


def test_graph_stats(test_db, stubbed_query):
    result = mcp_server.graph_stats_tool(db=str(test_db))
    assert result["nodes"] == len(NODES)
    assert result["edges"] == len(EDGES)
    assert result["by_kind"]["endpoint"] == 2
    assert result["by_kind"]["table"] == 2


def test_missing_db_raises_clear_error(tmp_path, stubbed_query):
    missing = tmp_path / "nope.db"
    with pytest.raises(FileNotFoundError, match="spring-graph scan"):
        mcp_server.list_endpoints_tool(db=str(missing))
    with pytest.raises(FileNotFoundError, match="spring-graph scan"):
        mcp_server.graph_stats_tool(db=str(missing))


def test_db_resolution_prefers_explicit_over_env(
    test_db, stubbed_query, monkeypatch, tmp_path
):
    monkeypatch.setenv("SPRING_GRAPH_DB", str(tmp_path / "missing.db"))
    result = mcp_server.list_endpoints_tool(db=str(test_db))
    assert len(result) == 2


def test_db_resolution_uses_env_var(test_db, stubbed_query, monkeypatch):
    monkeypatch.setenv("SPRING_GRAPH_DB", str(test_db))
    result = mcp_server.list_beans_tool()
    assert len(result) == 2


def test_db_resolution_defaults_to_cwd(
    test_db, stubbed_query, monkeypatch, tmp_path
):
    target_dir = tmp_path / ".springgraph"
    target_dir.mkdir()
    import shutil

    shutil.copyfile(test_db, target_dir / "springgraph.db")
    monkeypatch.chdir(tmp_path)
    result = mcp_server.list_entities_tool()
    assert len(result) == 1


def test_run_sets_env_and_starts_server(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(
        mcp_server.mcp, "run", lambda *a, **k: calls.append((a, k))
    )
    mcp_server.run(db=str(tmp_path / "x.db"))
    assert os.environ["SPRING_GRAPH_DB"] == str(tmp_path / "x.db")
    assert len(calls) == 1


def test_run_accepts_path_db(monkeypatch, tmp_path):
    # Regression: cli passes a Path, os.environ needs a str.
    calls = []
    monkeypatch.setattr(
        mcp_server.mcp, "run", lambda *a, **k: calls.append((a, k))
    )
    mcp_server.run(db=tmp_path / "x.db")
    assert os.environ["SPRING_GRAPH_DB"] == str(tmp_path / "x.db")
    assert len(calls) == 1


def test_mcp_tools_registered():
    import anyio

    async def _list():
        return await mcp_server.mcp.list_tools()

    tools = anyio.run(_list)
    assert sorted(tool.name for tool in tools) == sorted(EXPECTED_TOOLS)
    descriptions = {tool.name: tool.description for tool in tools}
    assert all(descriptions[name] for name in EXPECTED_TOOLS)


def _stdio_env(test_db):
    env = dict(os.environ)
    env["SPRING_GRAPH_DB"] = str(test_db)
    return env


def test_stdio_tools_list(test_db):
    """Smoke test: the server answers initialize and tools/list over stdio."""
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "spring_graph.mcp_server"],
        env=_stdio_env(test_db),
    )

    async def _run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = await session.list_tools()
                return [tool.name for tool in tools.tools]

    names = anyio.run(_run)
    assert sorted(names) == sorted(EXPECTED_TOOLS)


def test_stdio_tool_call_returns_result(test_db):
    """Smoke test: one tools/call over stdio returns a valid result.

    Needs the real query module in the server subprocess, so it is
    skipped while that module is still being built in parallel.
    """
    if importlib.util.find_spec("spring_graph.query") is None:
        pytest.skip("spring_graph.query is not importable yet")
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "spring_graph.mcp_server"],
        env=_stdio_env(test_db),
    )

    async def _run():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                return await session.call_tool(
                    "list_endpoints", {"db": str(test_db)}
                )

    result = anyio.run(_run)
    assert result.is_error is False
    # MCP SDK 2.x splits a list return into one text block per element.
    payload = [json.loads(block.text) for block in result.content]
    assert any(item["path"] == "/api/orders" for item in payload)


@pytest.fixture
def scanned_db(tmp_path):
    """Scan the demo fixture with the real scanner and return the db path.

    Skipped while the scanner or query modules are still being built.
    Unlike test_db, this database follows the real scanner conventions,
    so the tests below exercise the real query module end to end.
    """
    if importlib.util.find_spec("spring_graph.spring_extract") is None:
        pytest.skip("spring_graph.spring_extract is not importable yet")
    if importlib.util.find_spec("spring_graph.query") is None:
        pytest.skip("spring_graph.query is not importable yet")
    from spring_graph.graph import build_db
    from spring_graph.spring_extract import scan_repository

    fixture_root = Path(__file__).resolve().parent / "fixtures" / "demo-app"
    result = scan_repository(fixture_root)
    db_path = tmp_path / "scanned.db"
    build_db(
        db_path,
        result.get("nodes", []),
        result.get("edges", []),
        files=result.get("files"),
    )
    return db_path


def test_real_list_endpoints(scanned_db):
    result = mcp_server.list_endpoints_tool(db=str(scanned_db))
    assert {(item["http_method"], item["path"]) for item in result} == {
        ("GET", "/api/orders"),
        ("POST", "/api/orders"),
        ("GET", "/api/orders/search"),
        ("GET", "/api/orders/{id}"),
        ("GET", "/api/public/info"),
    }


def test_real_trace_orders_handler_and_calls(scanned_db):
    result = mcp_server.trace_endpoint_tool(
        db=str(scanned_db), method="GET", path="/api/orders"
    )
    assert result["endpoint"] is not None
    assert result["method"]["qualified_name"] == (
        "com.example.bookstore.web.OrderController.listOrders"
    )
    assert (
        "com.example.bookstore.service.OrderService.findAll"
        in [node["qualified_name"] for node in result["calls"]]
    )


def test_real_find_table_users_orders(scanned_db):
    result = mcp_server.find_table_users_tool(db=str(scanned_db), table="orders")
    assert ("GET", "/api/orders/search") in [
        (user["endpoint"]["http_method"], user["endpoint"]["path"])
        for user in result
    ]


def test_real_find_bean_injectors(scanned_db):
    result = mcp_server.find_bean_injectors_tool(
        db=str(scanned_db), bean="orderRepository"
    )
    assert [(item["class"]["name"], item["bean"]["name"]) for item in result] == [
        ("OrderService", "OrderRepository")
    ]


def test_real_list_entities(scanned_db):
    result = mcp_server.list_entities_tool(db=str(scanned_db))
    assert {(item["name"], item["table"]) for item in result} == {
        ("Customer", "customers"),
        ("Order", "orders"),
        ("OrderItem", "order_items"),
        ("Product", "products"),
    }


def test_real_security_rules(scanned_db):
    result = mcp_server.security_rules_tool(db=str(scanned_db))
    by_pattern = {rule["pattern"]: rule for rule in result}
    public_rule = by_pattern["/api/public/**"]
    assert public_rule["action"] == "permitAll"
    assert public_rule["public"] is True
    orders_rule = by_pattern["/api/orders/**"]
    assert orders_rule["action"] == "hasRole('ADMIN')"
    assert orders_rule["public"] is False


def test_real_list_migrations(scanned_db):
    result = mcp_server.list_migrations_tool(db=str(scanned_db))
    assert len(result) == 1
    assert result[0]["version"] == "1"
    assert set(result[0]["creates"]) == {
        "customers",
        "products",
        "orders",
        "order_items",
    }


def test_real_search_graph(scanned_db):
    result = mcp_server.search_graph_tool(db=str(scanned_db), query="OrderService")
    assert "com.example.bookstore.service.OrderService" in [
        item["qualified_name"] for item in result
    ]


def test_real_graph_stats(scanned_db):
    result = mcp_server.graph_stats_tool(db=str(scanned_db))
    assert result["nodes"] == 92
    assert result["edges"] == 61
    assert result["jobs"] == 1
    assert result["derived_queries"] == 1
    assert result["endpoints"] == 5
    assert result["tables"] == 4


def test_install_skill_writes_all_targets(tmp_path):
    home = tmp_path / "home"
    result = skill.install_skill(home=home)
    assert "errors" not in result
    assert len(result["installed"]) == 4
    source = skill.skill_source_path()
    for target in result["installed"]:
        assert Path(target).read_text() == source.read_text()
    assert result["mcp_config"] == {
        "mcpServers": {
            "spring-graph": {"command": "spring-graph", "args": ["mcp"]}
        }
    }
    assert (
        result["claude_command"]
        == "claude mcp add spring-graph -- spring-graph mcp"
    )


def test_skill_source_path_is_repo_root_skill_md():
    source = skill.skill_source_path()
    assert source.name == "SKILL.md"
    assert source.is_file()
    assert "spring-graph" in source.read_text()
