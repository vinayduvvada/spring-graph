"""Fixtures for spring-graph tests.

demo_graph scans the real fixture app, but only when the parser module
exists; it skips with a clear message otherwise. literal_graph builds a
small graph from hand-written node and edge dicts, so the graph and
query tests never depend on the parser.
"""

from pathlib import Path

import pytest

from spring_graph.graph import build_db, node_id, open_db

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "demo-app"


@pytest.fixture(autouse=True)
def _clean_db_env(monkeypatch):
    # The CLI and MCP server honor SPRING_GRAPH_DB, and the MCP run
    # tests set it directly, so isolate every test from it.
    monkeypatch.delenv("SPRING_GRAPH_DB", raising=False)

JAVA = "src/main/java/com/example/bookstore"


def _node(kind, qualified_name, name, file, line, extra=None):
    return {
        "id": node_id(kind, qualified_name),
        "kind": kind,
        "name": name,
        "qualified_name": qualified_name,
        "file": file,
        "line": line,
        "extra": extra or {},
    }


def _edge(src, dst, kind, extra=None):
    return {"src": src, "dst": dst, "kind": kind, "extra": extra or {}}


def build_literal_data():
    """Return (nodes, edges) for a small hand-written bookstore graph."""
    nodes = []
    edges = []

    def add(node):
        nodes.append(node)
        return node

    controller = add(_node(
        "class", "com.example.bookstore.web.OrderController",
        "OrderController", f"{JAVA}/web/OrderController.java", 20,
        {"annotations": ["RestController", "RequestMapping"],
         "superclass": None, "interfaces": []}))
    service = add(_node(
        "class", "com.example.bookstore.service.OrderService",
        "OrderService", f"{JAVA}/service/OrderService.java", 12,
        {"annotations": ["Service"], "superclass": None, "interfaces": []}))
    public_controller = add(_node(
        "class", "com.example.bookstore.web.PublicController",
        "PublicController", f"{JAVA}/web/PublicController.java", 8,
        {"annotations": ["RestController"], "superclass": None,
         "interfaces": []}))
    app_config = add(_node(
        "class", "com.example.bookstore.config.AppConfig", "AppConfig",
        f"{JAVA}/config/AppConfig.java", 8,
        {"annotations": ["Configuration"], "superclass": None,
         "interfaces": []}))
    security_config = add(_node(
        "class", "com.example.bookstore.config.SecurityConfig",
        "SecurityConfig", f"{JAVA}/config/SecurityConfig.java", 14,
        {"annotations": ["Configuration", "EnableWebSecurity"],
         "superclass": None, "interfaces": []}))
    order_repo = add(_node(
        "repository", "com.example.bookstore.repository.OrderRepository",
        "OrderRepository", f"{JAVA}/repository/OrderRepository.java", 11,
        {"entity": "Order"}))
    customer_repo = add(_node(
        "repository",
        "com.example.bookstore.repository.CustomerRepository",
        "CustomerRepository",
        f"{JAVA}/repository/CustomerRepository.java", 9,
        {"entity": "Customer"}))

    customer = add(_node(
        "entity", "com.example.bookstore.model.Customer", "Customer",
        f"{JAVA}/model/Customer.java", 10, {"table": "customers"}))
    order = add(_node(
        "entity", "com.example.bookstore.model.Order", "Order",
        f"{JAVA}/model/Order.java", 17, {"table": "orders"}))
    order_item = add(_node(
        "entity", "com.example.bookstore.model.OrderItem", "OrderItem",
        f"{JAVA}/model/OrderItem.java", 12, {"table": "order_items"}))
    product = add(_node(
        "entity", "com.example.bookstore.model.Product", "Product",
        f"{JAVA}/model/Product.java", 10, {"table": "products"}))

    sql = "src/main/resources/db/migration/V1__create_customers_orders.sql"
    customers_table = add(_node(
        "table", "customers", "customers", sql, 1,
        {"columns": ["id", "name", "email"]}))
    products_table = add(_node(
        "table", "products", "products", sql, 7,
        {"columns": ["id", "name", "price"]}))
    orders_table = add(_node(
        "table", "orders", "orders", sql, 13,
        {"columns": ["id", "customer_id", "status", "total"]}))
    items_table = add(_node(
        "table", "order_items", "order_items", sql, 21,
        {"columns": ["id", "order_id", "product_id", "quantity"]}))

    def endpoint(method_name, http_method, path, line, pre_authorize=None,
                 path_vars=None, params=None):
        qn = (f"com.example.bookstore.web.OrderController.{method_name}:"
              f"{http_method}:{path}")
        return add(_node(
            "endpoint", qn, method_name,
            f"{JAVA}/web/OrderController.java", line,
            {"http_method": http_method, "path": path,
             "method": method_name, "class": "OrderController",
             "path_vars": path_vars or [], "params": params or [],
             "pre_authorize": pre_authorize}))

    ep_list = endpoint("listOrders", "GET", "/api/orders", 27)
    ep_get = endpoint("getOrder", "GET", "/api/orders/{id}", 32,
                      path_vars=["id"])
    ep_search = endpoint("searchOrders", "GET", "/api/orders/search", 37,
                         params=["status"])
    ep_create = endpoint("createOrder", "POST", "/api/orders", 43,
                         pre_authorize="hasRole('ADMIN')",
                         params=["customerId"])
    ep_public = add(_node(
        "endpoint",
        "com.example.bookstore.web.PublicController.info:GET:/api/public/info",
        "info", f"{JAVA}/web/PublicController.java", 11,
        {"http_method": "GET", "path": "/api/public/info",
         "method": "info", "class": "PublicController",
         "path_vars": [], "params": [], "pre_authorize": None}))

    def method(owner_qn, owner_name, method_name, file, line, extra=None):
        base = {"annotations": [], "transactional": False}
        base.update(extra or {})
        return add(_node(
            "method", f"{owner_qn}.{method_name}", method_name, file, line,
            base))

    ctrl_qn = "com.example.bookstore.web.OrderController"
    svc_qn = "com.example.bookstore.service.OrderService"
    repo_qn = "com.example.bookstore.repository.OrderRepository"
    cust_repo_qn = "com.example.bookstore.repository.CustomerRepository"
    pub_qn = "com.example.bookstore.web.PublicController"
    m_list = method(ctrl_qn, "OrderController", "listOrders",
                    f"{JAVA}/web/OrderController.java", 27)
    m_get = method(ctrl_qn, "OrderController", "getOrder",
                   f"{JAVA}/web/OrderController.java", 32)
    m_search = method(ctrl_qn, "OrderController", "searchOrders",
                      f"{JAVA}/web/OrderController.java", 37)
    m_create = method(ctrl_qn, "OrderController", "createOrder",
                      f"{JAVA}/web/OrderController.java", 43,
                      {"annotations": ["PreAuthorize"]})
    m_info = method(pub_qn, "PublicController", "info",
                    f"{JAVA}/web/PublicController.java", 11)
    m_find_all = method(svc_qn, "OrderService", "findAll",
                        f"{JAVA}/service/OrderService.java", 22)
    m_find_by_id = method(svc_qn, "OrderService", "findById",
                          f"{JAVA}/service/OrderService.java", 26)
    m_find_by_status = method(svc_qn, "OrderService", "findByStatus",
                              f"{JAVA}/service/OrderService.java", 30)
    m_place = method(svc_qn, "OrderService", "placeOrder",
                     f"{JAVA}/service/OrderService.java", 35,
                     {"annotations": ["Transactional"],
                      "transactional": True})
    m_nightly = method(svc_qn, "OrderService", "nightlyReport",
                       f"{JAVA}/service/OrderService.java", 42,
                       {"annotations": ["Scheduled"]})
    r_find_all = method(repo_qn, "OrderRepository", "findAll",
                        f"{JAVA}/repository/OrderRepository.java", 11)
    r_find_by_id = method(repo_qn, "OrderRepository", "findById",
                          f"{JAVA}/repository/OrderRepository.java", 11)
    r_find_by_status = method(repo_qn, "OrderRepository", "findByStatus",
                              f"{JAVA}/repository/OrderRepository.java", 13)
    r_save = method(repo_qn, "OrderRepository", "save",
                    f"{JAVA}/repository/OrderRepository.java", 11)
    r_count = method(repo_qn, "OrderRepository", "count",
                     f"{JAVA}/repository/OrderRepository.java", 11)
    c_find_by_id = method(cust_repo_qn, "CustomerRepository", "findById",
                          f"{JAVA}/repository/CustomerRepository.java", 9)

    object_mapper = add(_node(
        "bean", "com.example.bookstore.config.AppConfig.objectMapper",
        "objectMapper", f"{JAVA}/config/AppConfig.java", 12,
        {"type": "ObjectMapper", "config_class": "AppConfig"}))
    password_encoder = add(_node(
        "bean", "com.example.bookstore.config.SecurityConfig.passwordEncoder",
        "passwordEncoder", f"{JAVA}/config/SecurityConfig.java", 27,
        {"type": "PasswordEncoder", "config_class": "SecurityConfig"}))

    rule_public = add(_node(
        "security_rule", "* /api/public/**:permitAll",
        "permitAll /api/public/**", f"{JAVA}/config/SecurityConfig.java",
        20, {"pattern": "/api/public/**", "action": "permitAll",
             "methods": ["*"]}))
    rule_admin = add(_node(
        "security_rule", "POST /api/orders/**:hasRole('ADMIN')",
        "hasRole('ADMIN') /api/orders/**",
        f"{JAVA}/config/SecurityConfig.java", 21,
        {"pattern": "/api/orders/**", "action": "hasRole('ADMIN')",
         "methods": ["POST"]}))
    rule_auth = add(_node(
        "security_rule", "* /**:authenticated", "authenticated /**",
        f"{JAVA}/config/SecurityConfig.java", 22,
        {"pattern": "/**", "action": "authenticated", "methods": ["*"]}))

    migration = add(_node(
        "migration", "V1__create_customers_orders",
        "V1__create_customers_orders", sql, 1,
        {"version": "V1", "kind": "sql",
         "changeset": "V1__create_customers_orders", "order": 1}))

    add(_node(
        "config", "spring.application.name", "spring.application.name",
        "src/main/resources/application.properties", 1,
        {"value": "bookstore-demo",
         "source": "src/main/resources/application.properties"}))
    add(_node(
        "config", "server.port", "server.port",
        "src/main/resources/application.properties", 2,
        {"value": "8080",
         "source": "src/main/resources/application.properties"}))
    add(_node(
        "job", "com.example.bookstore.service.OrderService.nightlyReport",
        "nightlyReport", f"{JAVA}/service/OrderService.java", 42,
        {"schedule": "0 0 2 * * *", "kind": "scheduled"}))

    edges.append(_edge(controller["id"], service["id"], "injects"))
    edges.append(_edge(service["id"], order_repo["id"], "injects"))
    edges.append(_edge(service["id"], customer_repo["id"], "injects"))
    edges.append(_edge(ep_list["id"], m_list["id"], "handles"))
    edges.append(_edge(ep_get["id"], m_get["id"], "handles"))
    edges.append(_edge(ep_search["id"], m_search["id"], "handles"))
    edges.append(_edge(ep_create["id"], m_create["id"], "handles"))
    edges.append(_edge(ep_public["id"], m_info["id"], "handles"))
    edges.append(_edge(m_list["id"], m_find_all["id"], "calls",
                       {"callee": f"{svc_qn}.findAll"}))
    edges.append(_edge(m_get["id"], m_find_by_id["id"], "calls",
                       {"callee": f"{svc_qn}.findById"}))
    edges.append(_edge(m_search["id"], m_find_by_status["id"], "calls",
                       {"callee": f"{svc_qn}.findByStatus"}))
    edges.append(_edge(m_create["id"], m_place["id"], "calls",
                       {"callee": f"{svc_qn}.placeOrder"}))
    edges.append(_edge(m_find_all["id"], r_find_all["id"], "calls",
                       {"callee": f"{repo_qn}.findAll"}))
    edges.append(_edge(m_find_by_id["id"], r_find_by_id["id"], "calls",
                       {"callee": f"{repo_qn}.findById"}))
    edges.append(_edge(m_find_by_status["id"], r_find_by_status["id"],
                       "calls", {"callee": f"{repo_qn}.findByStatus"}))
    edges.append(_edge(m_place["id"], c_find_by_id["id"], "calls",
                       {"callee": f"{cust_repo_qn}.findById"}))
    edges.append(_edge(m_place["id"], r_save["id"], "calls",
                       {"callee": f"{repo_qn}.save"}))
    edges.append(_edge(m_nightly["id"], r_count["id"], "calls",
                       {"callee": f"{repo_qn}.count"}))
    for method_node, owner_node in (
            (m_list, controller), (m_get, controller),
            (m_search, controller), (m_create, controller),
            (m_info, public_controller), (m_find_all, service),
            (m_find_by_id, service), (m_find_by_status, service),
            (m_place, service), (m_nightly, service),
            (r_find_all, order_repo), (r_find_by_id, order_repo),
            (r_find_by_status, order_repo), (r_save, order_repo),
            (r_count, order_repo), (c_find_by_id, customer_repo)):
        edges.append(_edge(method_node["id"], owner_node["id"],
                           "member_of"))
    edges.append(_edge(order_repo["id"], order["id"], "manages"))
    edges.append(_edge(customer_repo["id"], customer["id"], "manages"))
    edges.append(_edge(order["id"], orders_table["id"], "maps_to"))
    edges.append(_edge(customer["id"], customers_table["id"], "maps_to"))
    edges.append(_edge(order_item["id"], items_table["id"], "maps_to"))
    edges.append(_edge(product["id"], products_table["id"], "maps_to"))
    edges.append(_edge(order["id"], customer["id"], "relates_to"))
    edges.append(_edge(order_item["id"], order["id"], "relates_to"))
    edges.append(_edge(order_item["id"], product["id"], "relates_to"))
    edges.append(_edge(r_find_all["id"], orders_table["id"],
                       "queries_table"))
    edges.append(_edge(r_find_by_id["id"], orders_table["id"],
                       "queries_table"))
    edges.append(_edge(r_find_by_status["id"], orders_table["id"],
                       "queries_table"))
    edges.append(_edge(r_save["id"], orders_table["id"], "queries_table"))
    edges.append(_edge(c_find_by_id["id"], customers_table["id"],
                       "queries_table"))
    edges.append(_edge(app_config["id"], object_mapper["id"],
                       "defines_bean"))
    edges.append(_edge(security_config["id"], password_encoder["id"],
                       "defines_bean"))
    edges.append(_edge(migration["id"], customers_table["id"], "creates"))
    edges.append(_edge(migration["id"], products_table["id"], "creates"))
    edges.append(_edge(migration["id"], orders_table["id"], "creates"))
    edges.append(_edge(migration["id"], items_table["id"], "creates"))
    edges.append(_edge(ep_create["id"], rule_admin["id"], "secured_by"))
    edges.append(_edge(ep_public["id"], rule_public["id"], "secured_by"))
    return nodes, edges


@pytest.fixture
def demo_app():
    """Path to the demo Spring Boot fixture app."""
    return FIXTURE_ROOT


@pytest.fixture
def demo_graph(tmp_path):
    """Open connection to a database built by scanning the fixture app.

    Skips with a clear message when the parser module is not importable
    yet, so the rest of the suite still runs.
    """
    try:
        from spring_graph.spring_extract import scan_repository
    except ImportError:
        pytest.skip("spring_graph.spring_extract is not available yet")
    result = scan_repository(FIXTURE_ROOT)
    db_path = build_db(tmp_path / "demo.db", result.get("nodes", []),
                       result.get("edges", []),
                       files=result.get("files"))
    conn = open_db(db_path)
    yield conn
    conn.close()


@pytest.fixture
def literal_graph(tmp_path):
    """Open connection to a database built from literal node/edge dicts."""
    nodes, edges = build_literal_data()
    db_path = build_db(tmp_path / "literal.db", nodes, edges)
    conn = open_db(db_path)
    yield conn
    conn.close()


@pytest.fixture
def literal_db_path(tmp_path):
    """Path to a database file built from literal node/edge dicts."""
    nodes, edges = build_literal_data()
    return build_db(tmp_path / "literal.db", nodes, edges)
