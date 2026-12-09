"""Tests for the read-only queries in spring_graph.query."""

from spring_graph.graph import build_db, node_id, open_db
from spring_graph.query import (
    ant_match,
    ask,
    find_bean_injectors,
    find_table_users,
    graph_stats,
    list_beans,
    list_endpoints,
    list_entities,
    list_migrations,
    search_graph,
    security_rules,
    trace_endpoint,
)


def _trace_skeleton():
    """Base nodes for a minimal endpoint -> service -> repository trace."""
    repo_qn = "com.example.bookstore.repository.OrderRepository"
    svc_qn = "com.example.bookstore.service.OrderService"
    ctrl_qn = "com.example.bookstore.web.OrderController"

    def node(kind, qn, name, file, line, extra=None):
        return {"id": node_id(kind, qn), "kind": kind, "name": name,
                "qualified_name": qn, "file": file, "line": line,
                "extra": extra or {}}

    repo = node("repository", repo_qn, "OrderRepository",
                "OrderRepository.java", 10, {"entity": "Order"})
    entity = node("entity", "com.example.bookstore.model.Order", "Order",
                  "Order.java", 10, {"table": "orders"})
    table = node("table", "orders", "orders", "V1.sql", 1,
                 {"columns": ["id"]})
    handler = node("method", f"{ctrl_qn}.listOrders", "listOrders",
                   "OrderController.java", 20)
    service_method = node("method", f"{svc_qn}.findAll", "findAll",
                          "OrderService.java", 18)
    endpoint = node(
        "endpoint", f"{ctrl_qn}.listOrders:GET:/api/orders", "listOrders",
        "OrderController.java", 20,
        {"http_method": "GET", "path": "/api/orders",
         "method": "listOrders", "class": ctrl_qn,
         "path_vars": [], "params": [], "pre_authorize": None})
    edges = [
        {"src": endpoint["id"], "dst": handler["id"], "kind": "handles",
         "extra": {}},
        {"src": handler["id"], "dst": service_method["id"],
         "kind": "calls", "extra": {"callee": f"{svc_qn}.findAll"}},
        {"src": repo["id"], "dst": entity["id"], "kind": "manages",
         "extra": {}},
        {"src": entity["id"], "dst": table["id"], "kind": "maps_to",
         "extra": {}},
    ]
    nodes = [repo, entity, table, handler, service_method, endpoint]
    return {"repo_qn": repo_qn, "svc_qn": svc_qn, "nodes": nodes,
            "edges": edges, "repo": repo,
            "service_method": service_method}


def test_trace_follows_member_of(tmp_path):
    """A repository method reached only through a member_of edge still
    leads the trace to its repository and table, even when the method
    qualified name carries no declaring class to derive."""
    parts = _trace_skeleton()
    repo_method = {
        "id": node_id("method", "findAll"), "kind": "method",
        "name": "findAll", "qualified_name": "findAll",
        "file": "OrderRepository.java", "line": 10,
        "extra": {"annotations": [], "transactional": False,
                  "inherited": True},
    }
    parts["nodes"].append(repo_method)
    parts["edges"].append(
        {"src": parts["service_method"]["id"], "dst": repo_method["id"],
         "kind": "calls", "extra": {"callee": "findAll"}})
    parts["edges"].append(
        {"src": repo_method["id"], "dst": parts["repo"]["id"],
         "kind": "member_of", "extra": {}})
    conn = open_db(build_db(tmp_path / "member.db", parts["nodes"],
                            parts["edges"]))
    try:
        trace = trace_endpoint(conn, "GET", "/api/orders")
        assert "orders" in trace["tables"]
        assert any(node["name"] == "findAll" for node in trace["calls"])
        assert "OrderRepository -> Order -> table orders" in trace["path"][0]
    finally:
        conn.close()


def test_trace_recovers_missing_callee(tmp_path):
    """A calls edge whose target node is missing is recovered from the
    edge callee extra: the declaring class is looked up and the walk
    continues from it. findByEmail is not a known Spring Data method,
    so only the callee can resolve it."""
    parts = _trace_skeleton()
    dangling = node_id("method", f"{parts['repo_qn']}.findByEmail")
    parts["edges"].append(
        {"src": parts["service_method"]["id"], "dst": dangling,
         "kind": "calls",
         "extra": {"callee": f"{parts['repo_qn']}.findByEmail"}})
    conn = open_db(build_db(tmp_path / "callee.db", parts["nodes"],
                            parts["edges"]))
    try:
        trace = trace_endpoint(conn, "GET", "/api/orders")
        assert "orders" in trace["tables"]
        recovered = [node for node in trace["calls"]
                     if node["name"] == "findByEmail"]
        assert len(recovered) == 1
        assert recovered[0]["qualified_name"] == \
            f"{parts['repo_qn']}.findByEmail"
        assert "OrderRepository.findByEmail" in trace["path"][0]
    finally:
        conn.close()


def test_ant_match():
    assert ant_match("/api/public/**", "/api/public/info")
    assert ant_match("/api/orders/**", "/api/orders/123")
    assert ant_match("/api/orders/{id}", "/api/orders/42")
    assert ant_match("/api/orders/*", "/api/orders/42")
    assert ant_match("**", "/anything/at/all")
    assert ant_match("/**", "/api/orders")
    assert not ant_match("/api/orders/**", "/api/public/info")
    assert not ant_match("/api/orders/*", "/api/orders/42/extra")
    assert not ant_match("/api/orders/{id}", "/api/orders")


def test_trace_resolves_inherited_repo_methods(tmp_path):
    """Calls edges to inherited repo methods (findAll, save) point at
    ids with no method node; the trace still resolves them to the
    repository and its tables."""
    from spring_graph.graph import build_db, node_id, open_db

    nodes, edges = [], []
    repo_qn = "com.example.bookstore.repository.OrderRepository"
    svc_qn = "com.example.bookstore.service.OrderService"
    ctrl_qn = "com.example.bookstore.web.OrderController"
    repo = {
        "id": node_id("repository", repo_qn), "kind": "repository",
        "name": "OrderRepository", "qualified_name": repo_qn,
        "file": "OrderRepository.java", "line": 10,
        "extra": {"entity": "Order"},
    }
    entity = {
        "id": node_id("entity", "com.example.bookstore.model.Order"),
        "kind": "entity", "name": "Order",
        "qualified_name": "com.example.bookstore.model.Order",
        "file": "Order.java", "line": 10, "extra": {"table": "orders"},
    }
    table = {
        "id": node_id("table", "orders"), "kind": "table",
        "name": "orders", "qualified_name": "orders",
        "file": "V1.sql", "line": 1, "extra": {"columns": ["id"]},
    }
    handler = {
        "id": node_id("method", f"{ctrl_qn}.listOrders"),
        "kind": "method", "name": "listOrders",
        "qualified_name": f"{ctrl_qn}.listOrders",
        "file": "OrderController.java", "line": 20, "extra": {},
    }
    service_method = {
        "id": node_id("method", f"{svc_qn}.findAll"),
        "kind": "method", "name": "findAll",
        "qualified_name": f"{svc_qn}.findAll",
        "file": "OrderService.java", "line": 18, "extra": {},
    }
    endpoint = {
        "id": node_id("endpoint", f"{ctrl_qn}.listOrders:GET:/api/orders"),
        "kind": "endpoint", "name": "listOrders",
        "qualified_name": f"{ctrl_qn}.listOrders:GET:/api/orders",
        "file": "OrderController.java", "line": 20,
        "extra": {"http_method": "GET", "path": "/api/orders",
                  "method": "listOrders", "class": ctrl_qn,
                  "path_vars": [], "params": [], "pre_authorize": None},
    }
    nodes.extend([repo, entity, table, handler, service_method, endpoint])
    dangling = node_id("method", f"{repo_qn}.findAll")
    edges.extend([
        {"src": endpoint["id"], "dst": handler["id"], "kind": "handles",
         "extra": {}},
        {"src": handler["id"], "dst": service_method["id"],
         "kind": "calls", "extra": {}},
        {"src": service_method["id"], "dst": dangling,
         "kind": "calls", "extra": {}},
        {"src": repo["id"], "dst": entity["id"], "kind": "manages",
         "extra": {}},
        {"src": entity["id"], "dst": table["id"], "kind": "maps_to",
         "extra": {}},
    ])
    db_path = build_db(tmp_path / "dangling.db", nodes, edges)
    conn = open_db(db_path)
    try:
        trace = trace_endpoint(conn, "GET", "/api/orders")
        assert "orders" in trace["tables"]
        assert any(node["name"] == "findAll"
                   and node["qualified_name"] == f"{repo_qn}.findAll"
                   for node in trace["calls"])
    finally:
        conn.close()


def test_trace_get_orders_reaches_orders(literal_graph):
    trace = trace_endpoint(literal_graph, "GET", "/api/orders")
    assert trace["endpoint"] is not None
    assert trace["endpoint"]["http_method"] == "GET"
    assert trace["endpoint"]["path"] == "/api/orders"
    assert trace["method"] is not None
    assert trace["method"]["name"] == "listOrders"
    assert "orders" in trace["tables"]
    assert trace["path"]
    assert "GET /api/orders" in trace["path"][0]
    assert "OrderController.listOrders" in trace["path"][0]
    assert "OrderService.findAll -> OrderRepository.findAll" \
        in trace["path"][0]
    assert "OrderRepository -> Order -> table orders" in trace["path"][0]


def test_trace_post_orders_reaches_orders(literal_graph):
    trace = trace_endpoint(literal_graph, "POST", "/api/orders")
    assert trace["endpoint"] is not None
    assert "orders" in trace["tables"]
    assert "customers" in trace["tables"]
    called = {node["name"] for node in trace["calls"]}
    assert {"placeOrder", "save"} <= called


def test_trace_get_order_with_path_var(literal_graph):
    trace = trace_endpoint(literal_graph, "GET", "/api/orders/42")
    assert trace["endpoint"] is not None
    assert trace["endpoint"]["method"] == "getOrder"
    assert "orders" in trace["tables"]


def test_trace_public_info_reaches_no_table(literal_graph):
    trace = trace_endpoint(literal_graph, "GET", "/api/public/info")
    assert trace["endpoint"] is not None
    assert trace["tables"] == []
    assert trace["calls"] == []


def test_trace_unknown_endpoint(literal_graph):
    trace = trace_endpoint(literal_graph, "DELETE", "/api/nope")
    assert trace["endpoint"] is None
    assert trace["tables"] == []
    assert trace["path"] == []


def test_trace_is_cycle_safe(literal_graph):
    trace = trace_endpoint(literal_graph, "GET", "/api/orders")
    assert len(trace["calls"]) == len({node["id"] for node in trace["calls"]})


def test_table_users_orders(literal_graph):
    users = find_table_users(literal_graph, "orders")
    paths = {(u["endpoint"]["http_method"], u["endpoint"]["path"])
             for u in users}
    assert ("GET", "/api/orders") in paths
    assert ("POST", "/api/orders") in paths
    assert ("GET", "/api/orders/{id}") in paths
    assert ("GET", "/api/orders/search") in paths
    assert all("GET /api/public/info" not in
               f"{u['endpoint']['http_method']} {u['endpoint']['path']}"
               for u in users)
    post = next(u for u in users
                if u["endpoint"]["http_method"] == "POST")
    assert any("placeOrder" in name for name in post["via"])


def test_table_users_customers(literal_graph):
    users = find_table_users(literal_graph, "customers")
    assert len(users) == 1
    assert users[0]["endpoint"]["http_method"] == "POST"


def test_list_endpoints_with_table_filter(literal_graph):
    endpoints = list_endpoints(literal_graph, table="orders")
    assert len(endpoints) == 4
    assert list_endpoints(literal_graph, table="nope") == []
    assert len(list_endpoints(literal_graph)) == 5


def test_beans(literal_graph):
    beans = list_beans(literal_graph)
    names = {bean["name"] for bean in beans}
    assert names == {"objectMapper", "passwordEncoder"}
    mapper = next(b for b in beans if b["name"] == "objectMapper")
    assert mapper["type"] == "ObjectMapper"
    assert mapper["config_class"] == "AppConfig"
    assert [b["name"] for b in list_beans(literal_graph, name="password")] \
        == ["passwordEncoder"]
    assert list_beans(literal_graph, name="nope") == []


def test_find_bean_injectors(literal_graph):
    injectors = find_bean_injectors(literal_graph, "OrderService")
    assert len(injectors) == 1
    assert injectors[0]["class"]["name"] == "OrderController"
    assert injectors[0]["bean"]["name"] == "OrderService"
    assert find_bean_injectors(literal_graph, "orderservice")
    assert find_bean_injectors(literal_graph, "Order") != []
    assert find_bean_injectors(literal_graph, "NoSuchBean") == []


def test_entities(literal_graph):
    entities = list_entities(literal_graph)
    by_name = {entity["name"]: entity["table"] for entity in entities}
    assert by_name == {
        "Customer": "customers",
        "Order": "orders",
        "OrderItem": "order_items",
        "Product": "products",
    }


def test_security_rules(literal_graph):
    rules = security_rules(literal_graph)
    assert len(rules) == 3
    public = next(r for r in rules if r["action"] == "permitAll")
    assert public["public"] is True
    assert public["pattern"] == "/api/public/**"
    public_paths = {(e["http_method"], e["path"])
                    for e in public["endpoints"]}
    assert ("GET", "/api/public/info") in public_paths
    admin = next(r for r in rules if r["action"] == "hasRole('ADMIN')")
    assert admin["public"] is False
    assert admin["methods"] == ["POST"]
    admin_paths = {(e["http_method"], e["path"])
                   for e in admin["endpoints"]}
    assert ("POST", "/api/orders") in admin_paths
    assert ("GET", "/api/orders") not in admin_paths
    seen = [(e["http_method"], e["path"]) for r in rules
            for e in r["endpoints"]]
    assert len(seen) == len(set(seen))


def test_migrations(literal_graph):
    migrations = list_migrations(literal_graph)
    assert len(migrations) == 1
    migration = migrations[0]
    assert migration["name"] == "V1__create_customers_orders"
    assert migration["version"] == "V1"
    assert migration["creates"] == [
        "customers", "order_items", "orders", "products"]
    assert migration["alters"] == []
    assert migration["drops"] == []


def test_graph_stats(literal_graph):
    stats = graph_stats(literal_graph)
    assert stats["endpoints"] == 5
    assert stats["entities"] == 4
    assert stats["tables"] == 4
    assert stats["beans"] == 2
    assert stats["security_rules"] == 3
    assert stats["migrations"] == 1
    assert stats["files"] == 13
    assert stats["nodes"] == 45
    assert stats["edges"] == 56


def test_search(literal_graph):
    results = search_graph(literal_graph, "OrderService")
    assert any(node["name"] == "OrderService" for node in results)
    assert len(search_graph(literal_graph, "OrderService")) <= 50


def test_ask_endpoints_for_table(literal_graph):
    result = ask(literal_graph, "which endpoints touch table orders?")
    assert result["intent"] == "endpoints_for_table"
    assert len(result["data"]) == 4
    assert result["command"] == "spring-graph endpoints --table orders"
    assert "orders" in result["answer"]


def test_ask_tables_for_endpoint(literal_graph):
    result = ask(literal_graph,
                 "which tables does endpoint GET /api/orders touch?")
    assert result["intent"] == "tables_for_endpoint"
    assert "orders" in result["data"]["tables"]
    assert result["command"] == "spring-graph trace GET /api/orders"


def test_ask_bean_injectors(literal_graph):
    result = ask(literal_graph, "who injects bean OrderService?")
    assert result["intent"] == "bean_injectors"
    assert len(result["data"]) == 1
    assert result["data"][0]["class"]["name"] == "OrderController"
    assert "OrderController" in result["answer"]


def test_ask_is_public_yes(literal_graph):
    result = ask(literal_graph, "is endpoint GET /api/public/info public?")
    assert result["intent"] == "endpoint_public"
    assert result["data"]["public"] is True
    assert result["answer"].startswith("Yes")


def test_ask_is_public_no(literal_graph):
    result = ask(literal_graph, "is endpoint POST /api/orders public?")
    assert result["intent"] == "endpoint_public"
    assert result["data"]["public"] is False
    assert result["answer"].startswith("No")
    assert result["data"]["rule"]["action"] == "hasRole('ADMIN')"


def test_ask_list_intents(literal_graph):
    assert ask(literal_graph, "list endpoints")["intent"] == "list_endpoints"
    assert ask(literal_graph, "list entities")["intent"] == "list_entities"
    assert ask(literal_graph, "list migrations")["intent"] == "list_migrations"
    assert ask(literal_graph, "list beans")["intent"] == "list_beans"
    assert len(ask(literal_graph, "list endpoints")["data"]) == 5


def test_ask_unknown(literal_graph):
    result = ask(literal_graph, "what is the weather today?")
    assert result["intent"] == "unknown"
    assert result["data"] is None
    assert result["answer"].startswith("I could not match")
    assert result["command"] == "spring-graph endpoints"


# Integration assertions against the real fixture app. These only run
# once the parser module exists; the literal tests above cover the same
# behaviour when it does not.

def test_demo_trace_get_orders(demo_graph):
    trace = trace_endpoint(demo_graph, "GET", "/api/orders")
    assert trace["endpoint"] is not None
    assert "orders" in trace["tables"]


def test_demo_trace_post_orders(demo_graph):
    trace = trace_endpoint(demo_graph, "POST", "/api/orders")
    assert "orders" in trace["tables"]


def test_demo_trace_public_info_no_table(demo_graph):
    trace = trace_endpoint(demo_graph, "GET", "/api/public/info")
    assert trace["endpoint"] is not None
    assert trace["tables"] == []


def test_demo_table_users_orders(demo_graph):
    users = find_table_users(demo_graph, "orders")
    paths = {(u["endpoint"]["http_method"], u["endpoint"]["path"])
             for u in users}
    assert ("GET", "/api/orders") in paths
    assert ("POST", "/api/orders") in paths


def test_demo_beans(demo_graph):
    names = {bean["name"] for bean in list_beans(demo_graph)}
    assert {"objectMapper", "passwordEncoder"} <= names


def test_demo_injectors_of_order_service(demo_graph):
    injectors = find_bean_injectors(demo_graph, "OrderService")
    assert any(item["class"]["name"] == "OrderController"
               for item in injectors)


def test_demo_entities(demo_graph):
    names = {entity["name"] for entity in list_entities(demo_graph)}
    assert {"Customer", "Order", "OrderItem", "Product"} <= names


def test_demo_security(demo_graph):
    rules = security_rules(demo_graph)
    public = [r for r in rules if r["action"] == "permitAll"]
    assert public
    assert any(("GET", "/api/public/info") in
               {(e["http_method"], e["path"]) for e in r["endpoints"]}
               for r in public)
    admin = [r for r in rules if r["action"].startswith("hasRole")
             and r["pattern"] == "/api/orders/**"]
    assert admin
    assert "ADMIN" in admin[0]["action"]
    assert admin[0]["methods"] == ["POST"]
    assert any(("POST", "/api/orders") in
               {(e["http_method"], e["path"]) for e in r["endpoints"]}
               for r in admin)
    seen = [(e["http_method"], e["path"]) for r in rules
            for e in r["endpoints"]]
    assert len(seen) == len(set(seen))


def test_demo_migrations(demo_graph):
    migrations = list_migrations(demo_graph)
    assert migrations
    created = set()
    for migration in migrations:
        created.update(migration["creates"])
    assert {"customers", "products", "orders", "order_items"} <= created


def test_demo_stats(demo_graph):
    stats = graph_stats(demo_graph)
    assert stats["endpoints"] >= 5
    assert stats["entities"] >= 4
    assert stats["tables"] >= 4
    assert stats["migrations"] >= 1
