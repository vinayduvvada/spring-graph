"""Tests for the Java parser, Spring extractor, and migration scanner."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from spring_graph import java_parser as jp
from spring_graph.migrations import scan_migrations
from spring_graph.spring_extract import ant_match, scan_repository

FIXTURE = Path(__file__).parent / "fixtures" / "demo-app"


def node_id(kind: str, qualified_name: str) -> str:
    """Return the expected node id for a kind and qualified name."""
    return hashlib.sha1(f"{kind}:{qualified_name}".encode()).hexdigest()


def find_node(result: dict, kind: str, qualified_name: str):
    """Return the node with the given kind and qualified name, or None."""
    for node in result["nodes"]:
        if node["kind"] == kind and node["qualified_name"] == qualified_name:
            return node
    return None


def has_edge(result: dict, src: str, dst: str, kind: str, extra=None) -> bool:
    """Return True when an edge with the given shape exists."""
    for edge in result["edges"]:
        if edge["src"] == src and edge["dst"] == dst and edge["kind"] == kind:
            if extra is None or edge["extra"] == extra:
                return True
    return False


def write_repo(root: Path, files: dict[str, str]) -> Path:
    """Write a small repo tree from relative paths to contents."""
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return root


@pytest.fixture(scope="module")
def scanned():
    """Scan the demo fixture once for the fixture based tests."""
    return scan_repository(FIXTURE)


def test_node_id_is_sha1_of_kind_and_qualified_name():
    assert node_id("class", "com.example.Foo") == hashlib.sha1(
        b"class:com.example.Foo").hexdigest()


def test_files_list_is_sorted_and_complete(scanned):
    assert scanned["files"] == sorted(scanned["files"])
    assert len(scanned["files"]) == 15
    assert "pom.xml" in scanned["files"]
    assert "src/main/java/com/example/bookstore/service/OrderService.java" in scanned["files"]
    assert "src/main/resources/db/migration/V1__create_customers_orders.sql" in scanned["files"]


def test_output_is_sorted(scanned):
    qualified = [(node["qualified_name"], node["kind"]) for node in scanned["nodes"]]
    assert qualified == sorted(qualified)
    keys = [(edge["src"], edge["dst"], edge["kind"]) for edge in scanned["edges"]]
    assert keys == sorted(keys)


def test_deterministic_scan_twice():
    first = scan_repository(FIXTURE)
    second = scan_repository(FIXTURE)
    assert first == second


def test_classes_and_annotations(scanned):
    service = find_node(scanned, "class", "com.example.bookstore.service.OrderService")
    assert service is not None
    assert "Service" in service["extra"]["annotations"]
    controller = find_node(scanned, "class", "com.example.bookstore.web.OrderController")
    assert controller is not None
    assert "RestController" in controller["extra"]["annotations"]
    config = find_node(scanned, "class", "com.example.bookstore.config.SecurityConfig")
    assert config is not None
    assert "EnableWebSecurity" in config["extra"]["annotations"]
    assert "Configuration" in config["extra"]["annotations"]
    entity_class = find_node(scanned, "class", "com.example.bookstore.model.Customer")
    assert entity_class is not None
    assert "Entity" in entity_class["extra"]["annotations"]


def test_endpoints(scanned):
    base = "com.example.bookstore.web.OrderController"
    list_endpoint = find_node(scanned, "endpoint", f"{base}.listOrders:GET:/api/orders")
    assert list_endpoint is not None
    assert list_endpoint["extra"]["http_method"] == "GET"
    assert list_endpoint["extra"]["path"] == "/api/orders"
    assert list_endpoint["extra"]["path_vars"] == []
    assert list_endpoint["extra"]["params"] == []
    get_endpoint = find_node(scanned, "endpoint", f"{base}.getOrder:GET:/api/orders/{{id}}")
    assert get_endpoint is not None
    assert get_endpoint["extra"]["path_vars"] == ["id"]
    search_endpoint = find_node(scanned, "endpoint", f"{base}.searchOrders:GET:/api/orders/search")
    assert search_endpoint is not None
    assert search_endpoint["extra"]["params"] == ["status"]
    create_endpoint = find_node(scanned, "endpoint", f"{base}.createOrder:POST:/api/orders")
    assert create_endpoint is not None
    assert create_endpoint["extra"]["pre_authorize"] == "hasRole('ADMIN')"
    assert create_endpoint["extra"]["params"] == ["customerId"]
    public_endpoint = find_node(
        scanned, "endpoint",
        "com.example.bookstore.web.PublicController.publicInfo:GET:/api/public/info")
    assert public_endpoint is not None
    assert len([node for node in scanned["nodes"] if node["kind"] == "endpoint"]) == 5


def test_handles_edges(scanned):
    base = "com.example.bookstore.web.OrderController"
    assert has_edge(scanned,
                     node_id("endpoint", f"{base}.listOrders:GET:/api/orders"),
                     node_id("method", f"{base}.listOrders"), "handles")
    assert has_edge(scanned,
                     node_id("endpoint", f"{base}.createOrder:POST:/api/orders"),
                     node_id("method", f"{base}.createOrder"), "handles")


def test_constructor_injection(scanned):
    service = node_id("class", "com.example.bookstore.service.OrderService")
    assert has_edge(scanned, service,
                     node_id("class", "com.example.bookstore.repository.OrderRepository"),
                     "injects")
    assert has_edge(scanned, service,
                     node_id("class", "com.example.bookstore.repository.CustomerRepository"),
                     "injects")
    controller = node_id("class", "com.example.bookstore.web.OrderController")
    assert has_edge(scanned, controller, service, "injects")


def test_calls(scanned):
    service = "com.example.bookstore.service.OrderService"
    repo = "com.example.bookstore.repository.OrderRepository"
    assert has_edge(scanned, node_id("method", f"{service}.findAll"),
                     node_id("method", f"{repo}.findAll"), "calls")
    assert has_edge(scanned, node_id("method", f"{service}.findById"),
                     node_id("method", f"{repo}.findById"), "calls")
    assert has_edge(scanned, node_id("method", f"{service}.placeOrder"),
                     node_id("method", f"{repo}.save"), "calls")
    assert has_edge(scanned, node_id("method", f"{service}.placeOrder"),
                     node_id("method", "com.example.bookstore.model.Order.setCustomer"),
                     "calls")
    assert has_edge(scanned, node_id("method", f"{service}.nightlyReport"),
                     node_id("method", f"{repo}.count"), "calls")
    controller = "com.example.bookstore.web.OrderController"
    assert has_edge(scanned, node_id("method", f"{controller}.listOrders"),
                     node_id("method", f"{service}.findAll"), "calls")
    assert has_edge(scanned, node_id("method", f"{controller}.createOrder"),
                     node_id("method", f"{service}.placeOrder"), "calls")


def test_repositories(scanned):
    order_repo = find_node(scanned, "repository",
                           "com.example.bookstore.repository.OrderRepository")
    assert order_repo is not None
    assert order_repo["extra"]["entity"] == "com.example.bookstore.model.Order"
    assert has_edge(scanned, order_repo["id"],
                     node_id("entity", "com.example.bookstore.model.Order"), "manages")
    customer_repo = find_node(scanned, "repository",
                              "com.example.bookstore.repository.CustomerRepository")
    assert customer_repo is not None
    assert customer_repo["extra"]["entity"] == "com.example.bookstore.model.Customer"


def test_query_tables(scanned):
    method = node_id("method",
                     "com.example.bookstore.repository.OrderRepository.findByCustomerEmail")
    assert has_edge(scanned, method, node_id("table", "orders"),
                     "queries_table", {"weak": True})
    assert has_edge(scanned, method, node_id("table", "customers"),
                     "queries_table", {"weak": True})


def test_entities_tables_and_relations(scanned):
    customer = find_node(scanned, "entity", "com.example.bookstore.model.Customer")
    assert customer is not None
    assert customer["extra"]["table"] == "customers"
    assert has_edge(scanned, customer["id"], node_id("table", "customers"), "maps_to")
    order = find_node(scanned, "entity", "com.example.bookstore.model.Order")
    assert has_edge(scanned, order["id"], node_id("table", "orders"), "maps_to")
    assert has_edge(scanned, customer["id"],
                     node_id("entity", "com.example.bookstore.model.Order"),
                     "relates_to", {"relation": "OneToMany"})
    assert has_edge(scanned, order["id"],
                     node_id("entity", "com.example.bookstore.model.Customer"),
                     "relates_to", {"relation": "ManyToOne"})
    assert has_edge(scanned, order["id"],
                     node_id("entity", "com.example.bookstore.model.OrderItem"),
                     "relates_to", {"relation": "OneToMany"})
    customers_table = find_node(scanned, "table", "customers")
    assert customers_table is not None
    assert set(customers_table["extra"]["columns"]) == {"id", "name", "email"}
    orders_table = find_node(scanned, "table", "orders")
    assert set(orders_table["extra"]["columns"]) == {"id", "customer_id", "status", "total"}


def test_beans(scanned):
    config = "com.example.bookstore.config.AppConfig"
    bean = find_node(scanned, "bean", f"{config}.objectMapper")
    assert bean is not None
    assert bean["extra"]["type"] == "ObjectMapper"
    assert bean["extra"]["config_class"] == config
    assert has_edge(scanned, node_id("class", config), bean["id"], "defines_bean")
    security = "com.example.bookstore.config.SecurityConfig"
    filter_bean = find_node(scanned, "bean", f"{security}.filterChain")
    assert filter_bean is not None
    assert filter_bean["extra"]["type"] == "SecurityFilterChain"
    encoder_bean = find_node(scanned, "bean", f"{security}.passwordEncoder")
    assert encoder_bean is not None
    assert encoder_bean["extra"]["type"] == "PasswordEncoder"


def test_transactional_and_job(scanned):
    place = find_node(scanned, "method",
                      "com.example.bookstore.service.OrderService.placeOrder")
    assert place is not None
    assert place["extra"]["transactional"] is True
    find_all = find_node(scanned, "method",
                         "com.example.bookstore.service.OrderService.findAll")
    assert find_all["extra"]["transactional"] is False
    job = find_node(scanned, "job",
                    "com.example.bookstore.service.OrderService.nightlyReport")
    assert job is not None
    assert job["extra"]["schedule"] == "0 0 2 * * *"
    assert job["extra"]["kind"] == "scheduled"


def test_security_rules(scanned):
    public_rule = find_node(scanned, "security_rule", "* /api/public/**:permitAll")
    assert public_rule is not None
    assert public_rule["extra"]["pattern"] == "/api/public/**"
    assert public_rule["extra"]["action"] == "permitAll"
    assert public_rule["extra"]["methods"] == ["*"]
    post_rule = find_node(scanned, "security_rule",
                          "POST /api/orders/**:hasRole('ADMIN')")
    assert post_rule is not None
    assert post_rule["extra"]["action"] == "hasRole('ADMIN')"
    assert post_rule["extra"]["methods"] == ["POST"]
    any_rule = find_node(scanned, "security_rule", "* /**:authenticated")
    assert any_rule is not None
    assert any_rule["extra"]["pattern"] == "/**"
    assert len([node for node in scanned["nodes"]
                if node["kind"] == "security_rule"]) == 3


def test_secured_by_edges(scanned):
    base = "com.example.bookstore.web.OrderController"
    public_endpoint = node_id(
        "endpoint", "com.example.bookstore.web.PublicController.publicInfo:GET:/api/public/info")
    assert has_edge(scanned, public_endpoint,
                     node_id("security_rule", "* /api/public/**:permitAll"), "secured_by")
    create_endpoint = node_id("endpoint", f"{base}.createOrder:POST:/api/orders")
    assert has_edge(scanned, create_endpoint,
                     node_id("security_rule", "POST /api/orders/**:hasRole('ADMIN')"),
                     "secured_by")
    assert has_edge(scanned, create_endpoint,
                     node_id("security_rule", "* /**:authenticated"), "secured_by")
    list_endpoint = node_id("endpoint", f"{base}.listOrders:GET:/api/orders")
    assert has_edge(scanned, list_endpoint,
                     node_id("security_rule", "* /**:authenticated"), "secured_by")
    assert not has_edge(scanned, list_endpoint,
                         node_id("security_rule",
                                 "POST /api/orders/**:hasRole('ADMIN')"),
                         "secured_by")


@pytest.mark.parametrize("pattern,path,expected", [
    ("/api/public/**", "/api/public/info", True),
    ("/api/public/**", "/api/public", True),
    ("/api/public/**", "/api/orders", False),
    ("/api/orders/*", "/api/orders/5", True),
    ("/api/orders/*", "/api/orders/5/items", False),
    ("/api/orders/{id}", "/api/orders/5", True),
    ("/api/orders/{id}", "/api/orders", False),
    ("/api/**", "/api/a/b/c", True),
    ("/api/*/info", "/api/orders/info", True),
    ("/api/*/info", "/api/orders/x/info", False),
])
def test_ant_match(pattern, path, expected):
    assert ant_match(pattern, path) is expected


def test_config_properties(scanned):
    name = find_node(scanned, "config", "spring.application.name")
    assert name is not None
    assert name["extra"]["value"] == "bookstore-demo"
    port = find_node(scanned, "config", "server.port")
    assert port["extra"]["value"] == "8080"
    url = find_node(scanned, "config", "spring.datasource.url")
    assert url["extra"]["value"] == "jdbc:h2:mem:bookstoredb"
    flyway = find_node(scanned, "config", "spring.flyway.enabled")
    assert flyway["extra"]["value"] == "true"
    jpa = find_node(scanned, "config", "spring.jpa.hibernate.ddl-auto")
    assert jpa["extra"]["value"] == "validate"
    password = find_node(scanned, "config", "spring.datasource.password")
    assert password is not None
    assert password["extra"]["value"] == "<redacted>"


def test_build_pom(scanned):
    group = find_node(scanned, "config", "build.groupId")
    assert group["extra"]["value"] == "com.example"
    assert find_node(scanned, "config", "build.artifactId")["extra"]["value"] == "bookstore-demo"
    assert find_node(scanned, "config", "build.version")["extra"]["value"] == "0.1.0"
    assert find_node(scanned, "config", "build.springBootVersion")["extra"]["value"] == "3.2.5"
    assert find_node(scanned, "config", "build.javaVersion")["extra"]["value"] == "21"
    web = find_node(scanned, "config", "build.dependency.spring-boot-starter-web")
    assert web["extra"]["value"] == "org.springframework.boot:spring-boot-starter-web"


def test_flyway_migration(scanned):
    migration = find_node(scanned, "migration", "V1__create_customers_orders")
    assert migration is not None
    assert migration["extra"]["version"] == "1"
    assert migration["extra"]["kind"] == "flyway"
    assert migration["extra"]["changeset"] is None
    assert migration["extra"]["order"] == 1
    for table in ("customers", "products", "orders", "order_items"):
        assert has_edge(scanned, migration["id"], node_id("table", table), "creates")


def test_scan_migrations_flyway_alter_and_drop(tmp_path):
    write_repo(tmp_path, {
        "src/main/resources/db/migration/V1__init.sql": (
            "CREATE TABLE widgets (id BIGINT PRIMARY KEY, label VARCHAR(255));\n"),
        "src/main/resources/db/migration/V2__change.sql": (
            "ALTER TABLE widgets ADD COLUMN color VARCHAR(50);\n"
            "DROP TABLE old_widgets;\n"),
    })
    nodes, edges = scan_migrations(tmp_path)
    by_qn = {(node["kind"], node["qualified_name"]): node for node in nodes}
    assert by_qn[("migration", "V2__change")]["extra"]["order"] == 2
    assert by_qn[("migration", "V2__change")]["extra"]["version"] == "2"
    v2 = by_qn[("migration", "V2__change")]["id"]
    assert (v2, node_id("table", "widgets"), "alters") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]
    assert (v2, node_id("table", "old_widgets"), "drops") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]


def test_liquibase_xml_changelog(tmp_path):
    write_repo(tmp_path, {
        "src/main/resources/db/changelog.xml": """<?xml version="1.0" encoding="UTF-8"?>
<databaseChangeLog xmlns="http://www.liquibase.org/xml/ns/dbchangelog">
  <changeSet id="1" author="test">
    <createTable tableName="widgets">
      <column name="id" type="BIGINT"/>
      <column name="label" type="VARCHAR(255)"/>
    </createTable>
  </changeSet>
  <changeSet id="2" author="test">
    <addColumn tableName="widgets">
      <column name="color" type="VARCHAR(50)"/>
    </addColumn>
  </changeSet>
  <changeSet id="3" author="test">
    <dropTable tableName="old_widgets"/>
  </changeSet>
  <changeSet id="4" author="test">
    <createIndex tableName="widgets" indexName="idx_widgets_label">
      <column name="label"/>
    </createIndex>
  </changeSet>
</databaseChangeLog>
""",
    })
    nodes, edges = scan_migrations(tmp_path)
    by_qn = {(node["kind"], node["qualified_name"]): node for node in nodes}
    first = by_qn[("migration", "changelog:1")]
    assert first["extra"]["kind"] == "liquibase"
    assert first["extra"]["changeset"] == "1"
    assert first["extra"]["version"] == "1"
    assert by_qn[("migration", "changelog:2")]["extra"]["order"] > first["extra"]["order"]
    assert (first["id"], node_id("table", "widgets"), "creates") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]
    second = by_qn[("migration", "changelog:2")]["id"]
    assert (second, node_id("table", "widgets"), "alters") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]
    third = by_qn[("migration", "changelog:3")]["id"]
    assert (third, node_id("table", "old_widgets"), "drops") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]
    widgets = by_qn[("table", "widgets")]
    assert set(widgets["extra"]["columns"]) == {"id", "label", "color"}


def test_liquibase_yaml_changelog(tmp_path):
    write_repo(tmp_path, {
        "src/main/resources/db/changelog.yaml": """databaseChangeLog:
  - changeSet:
      id: "1"
      author: test
      changes:
        - createTable:
            tableName: gadgets
            columns:
              - column: {name: id, type: BIGINT}
              - column: {name: name, type: VARCHAR(255)}
  - changeSet:
      id: "2"
      author: test
      changes:
        - addColumn:
            tableName: gadgets
            columns:
              - column: {name: color, type: VARCHAR(50)}
""",
    })
    nodes, edges = scan_migrations(tmp_path)
    by_qn = {(node["kind"], node["qualified_name"]): node for node in nodes}
    assert by_qn[("migration", "changelog:1")]["extra"]["kind"] == "liquibase"
    assert by_qn[("table", "gadgets")]["extra"]["columns"] == ["id", "name", "color"]
    first = by_qn[("migration", "changelog:1")]["id"]
    assert (first, node_id("table", "gadgets"), "creates") in [
        (edge["src"], edge["dst"], edge["kind"]) for edge in edges]


def test_application_yaml_parsing(tmp_path):
    write_repo(tmp_path, {
        "src/main/resources/application.yml": """spring:
  application:
    name: yaml-demo
  datasource:
    url: jdbc:postgresql://db.example.com:5432/shop?user=app&password=hunter2
    password: hunter2
server:
  port: 9090
""",
    })
    result = scan_repository(tmp_path)
    name = find_node(result, "config", "spring.application.name")
    assert name["extra"]["value"] == "yaml-demo"
    assert find_node(result, "config", "server.port")["extra"]["value"] == "9090"
    url = find_node(result, "config", "spring.datasource.url")
    assert url["extra"]["value"] == "jdbc:postgresql://db.example.com:5432/shop"
    assert "hunter2" not in url["extra"]["value"]
    password = find_node(result, "config", "spring.datasource.password")
    assert password["extra"]["value"] == "<redacted>"


def test_build_gradle_parsing(tmp_path):
    write_repo(tmp_path, {
        "build.gradle": """plugins {
    id 'org.springframework.boot' version '3.3.0'
}
group = 'com.example'
version = '1.2.3'
java {
    toolchain {
        languageVersion = JavaLanguageVersion.of(21)
    }
}
dependencies {
    implementation 'org.springframework.boot:spring-boot-starter-web'
    implementation 'com.example:other-lib:2.0.0'
}
""",
    })
    result = scan_repository(tmp_path)
    assert find_node(result, "config", "build.groupId")["extra"]["value"] == "com.example"
    assert find_node(result, "config", "build.version")["extra"]["value"] == "1.2.3"
    assert find_node(result, "config", "build.springBootVersion")["extra"]["value"] == "3.3.0"
    assert find_node(result, "config", "build.javaVersion")["extra"]["value"] == "21"
    web = find_node(result, "config", "build.dependency.spring-boot-starter-web")
    assert web["extra"]["value"] == "org.springframework.boot:spring-boot-starter-web"


def test_controller_advice_and_event_listener(tmp_path):
    write_repo(tmp_path, {
        "src/main/java/com/example/demo/Advice.java": """package com.example.demo;
import org.springframework.web.bind.annotation.ControllerAdvice;
import org.springframework.web.bind.annotation.ExceptionHandler;
@ControllerAdvice
public class Advice {
    @ExceptionHandler(RuntimeException.class)
    public String handle(RuntimeException error) {
        return "error";
    }
}
""",
        "src/main/java/com/example/demo/Listener.java": """package com.example.demo;
import org.springframework.context.event.EventListener;
import org.springframework.stereotype.Service;
@Service
public class Listener {
    @EventListener
    public void onEvent(String event) {
    }
}
""",
    })
    result = scan_repository(tmp_path)
    advice = find_node(result, "class", "com.example.demo.Advice")
    assert advice is not None
    assert "ControllerAdvice" in advice["extra"]["annotations"]
    assert find_node(result, "method", "com.example.demo.Advice.handle") is not None
    job = find_node(result, "job", "com.example.demo.Listener.onEvent")
    assert job is not None
    assert job["extra"]["kind"] == "listener"
    assert job["extra"]["schedule"] is None


def test_unresolved_injection_and_calls(tmp_path):
    write_repo(tmp_path, {
        "src/main/java/com/example/demo/WidgetService.java": """package com.example.demo;
import org.springframework.stereotype.Service;
@Service
public class WidgetService {
    private final UnknownThing unknown;
    public WidgetService(UnknownThing unknown) {
        this.unknown = unknown;
    }
    public void run() {
        unknown.doThing();
    }
}
""",
    })
    result = scan_repository(tmp_path)
    service = node_id("class", "com.example.demo.WidgetService")
    assert has_edge(result, service, node_id("class", "UnknownThing"),
                     "injects", {"unresolved": True})
    assert has_edge(result, node_id("method", "com.example.demo.WidgetService.run"),
                     node_id("method", "UnknownThing.doThing"),
                     "calls", {"unresolved": True, "callee": "UnknownThing.doThing"})


def test_inherited_repository_methods(scanned):
    repo_qn = "com.example.bookstore.repository.OrderRepository"
    find_all = find_node(scanned, "method", f"{repo_qn}.findAll")
    assert find_all is not None
    assert find_all["extra"]["inherited"] is True
    assert find_all["extra"]["declared_in"] == "JpaRepository"
    assert find_all["extra"]["annotations"] == []
    for name in ("findById", "save", "count"):
        node = find_node(scanned, "method", f"{repo_qn}.{name}")
        assert node is not None
        assert node["extra"]["inherited"] is True
        assert node["extra"]["declared_in"] == "JpaRepository"
    assert has_edge(scanned, find_all["id"], node_id("repository", repo_qn),
                     "member_of")
    customer_find = find_node(
        scanned, "method",
        "com.example.bookstore.repository.CustomerRepository.findById")
    assert customer_find is not None
    assert customer_find["extra"]["inherited"] is True
    assert has_edge(scanned, customer_find["id"],
                     node_id("repository",
                             "com.example.bookstore.repository.CustomerRepository"),
                     "member_of")
    assert has_edge(scanned,
                     node_id("method", "com.example.bookstore.service.OrderService.findAll"),
                     node_id("method", f"{repo_qn}.findAll"),
                     "calls", {"callee": f"{repo_qn}.findAll"})
    assert has_edge(scanned,
                     node_id("method", "com.example.bookstore.service.OrderService.placeOrder"),
                     node_id("method", f"{repo_qn}.save"),
                     "calls", {"callee": f"{repo_qn}.save"})
    declared = find_node(scanned, "method", f"{repo_qn}.findByStatus")
    assert declared is not None
    assert "inherited" not in declared["extra"]


def test_redaction_of_secret_values(tmp_path):
    write_repo(tmp_path, {
        "src/main/resources/application.properties": (
            "spring.application.name=secret-demo\n"
            "api.secret.token=abc123\n"
            "my.api.key=key-456\n"
            "service.password=hunter2\n"
            "plain.value=visible\n"),
    })
    result = scan_repository(tmp_path)
    assert find_node(result, "config", "api.secret.token")["extra"]["value"] == "<redacted>"
    assert find_node(result, "config", "my.api.key")["extra"]["value"] == "<redacted>"
    assert find_node(result, "config", "service.password")["extra"]["value"] == "<redacted>"
    assert find_node(result, "config", "plain.value")["extra"]["value"] == "visible"
    raw = str(result)
    assert "abc123" not in raw
    assert "hunter2" not in raw


def test_skipped_directories(tmp_path):
    write_repo(tmp_path, {
        "src/main/java/com/example/demo/Real.java": """package com.example.demo;
import org.springframework.stereotype.Service;
@Service
public class Real {
}
""",
        "target/generated/Real.java": """package com.example.demo;
import org.springframework.stereotype.Service;
@Service
public class Real {
}
""",
    })
    result = scan_repository(tmp_path)
    assert "target/generated/Real.java" not in result["files"]
    assert "src/main/java/com/example/demo/Real.java" in result["files"]


def test_java_parser_primitives():
    path = FIXTURE / "src/main/java/com/example/bookstore/service/OrderService.java"
    tree, source = jp.parse_file(path)
    assert jp.get_package(tree.root_node, source) == "com.example.bookstore.service"
    imports = jp.get_imports(tree.root_node, source)
    assert "com.example.bookstore.repository.OrderRepository" in imports
    classes = jp.find_class_nodes(tree.root_node)
    assert len(classes) == 1
    info = jp.class_info(classes[0], source)
    assert info["name"] == "OrderService"
    assert "Service" in info["annotation_names"]
    methods = jp.find_methods(classes[0], source)
    names = [jp.method_info(item, source)["name"] for item in methods]
    assert "placeOrder" in names
    assert "nightlyReport" in names
    text = jp.node_text(classes[0], source)
    assert "OrderService" in text


def test_autowired_field_injection(tmp_path):
    write_repo(tmp_path, {
        "src/main/java/com/example/demo/Helper.java": """package com.example.demo;
import org.springframework.stereotype.Component;
@Component
public class Helper {
    public void help() {
    }
}
""",
        "src/main/java/com/example/demo/Worker.java": """package com.example.demo;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
@Service
public class Worker {
    @Autowired
    private Helper helper;
    public void work() {
        helper.help();
    }
}
""",
    })
    result = scan_repository(tmp_path)
    worker = node_id("class", "com.example.demo.Worker")
    assert has_edge(result, worker, node_id("class", "com.example.demo.Helper"), "injects")
    assert has_edge(result, node_id("method", "com.example.demo.Worker.work"),
                     node_id("method", "com.example.demo.Helper.help"), "calls")
