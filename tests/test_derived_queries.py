"""Tests for Spring Data derived query parsing and surfacing."""

import json
from pathlib import Path

import pytest

from spring_graph import mcp_server
from spring_graph.cli import main
from spring_graph.derived_queries import (
    describe_derived_query,
    parse_derived_query,
)
from spring_graph.graph import build_db, get_edges, node_id, open_db
from spring_graph.query import ask, graph_stats, list_derived_queries
from spring_graph.spring_extract import scan_repository

FIXTURE_ROOT = Path(__file__).parent / "fixtures" / "derived-query-app"
DEMO_ROOT = Path(__file__).parent / "fixtures" / "demo-app"


def _field(table, column, children=None, entity="com.example.Order"):
    return {"entity": entity, "table": table, "column": column,
            "children": children or {}}


FIELDS = {
    "email": _field("customers", "email", entity="com.example.Customer"),
    "status": _field("orders", "status"),
    "brand": _field("orders", "brand"),
    "login": _field("orders", "login"),
    "origin": _field("orders", "origin"),
    "name": _field("orders", "name"),
    "total": _field("orders", "total"),
    "active": _field("orders", "active"),
    "createdAt": _field("orders", "created_at"),
    "customer": _field("orders", "customer_id", children={
        "email": _field("customers", "email",
                        entity="com.example.Customer"),
        "name": _field("customers", "name",
                       entity="com.example.Customer"),
    }),
    "customerEmail": _field("orders", "customer_email"),
}


def _conditions(query):
    return [(item["property_path"], item["operator"], item["connector"])
            for item in query["conditions"]]


def test_basic_and_or_conditions():
    query = parse_derived_query("findByEmailAndStatusOrName", FIELDS)
    assert query["action"] == "find"
    assert _conditions(query) == [
        ("email", "equals", None),
        ("status", "equals", "and"),
        ("name", "equals", "or"),
    ]
    assert [item["or_group"] for item in query["conditions"]] == [0, 0, 1]
    assert query["conditions"][0]["table"] == "customers"
    assert query["conditions"][0]["column"] == "email"
    assert query["resolved"] is True


@pytest.mark.parametrize("method,operator,count", [
    ("findByTotalLessThan", "less_than", 1),
    ("findByTotalLessThanEqual", "less_than_equal", 1),
    ("findByTotalGreaterThan", "greater_than", 1),
    ("findByTotalGreaterThanEqual", "greater_than_equal", 1),
    ("findByTotalBetween", "between", 2),
    ("findByCreatedAtAfter", "after", 1),
    ("findByCreatedAtBefore", "before", 1),
    ("findByNameIsNull", "is_null", 0),
    ("findByNameIsNotNull", "is_not_null", 0),
    ("findByNameLike", "like", 1),
    ("findByNameNotLike", "not_like", 1),
    ("findByNameContaining", "containing", 1),
    ("findByNameStartingWith", "starting_with", 1),
    ("findByNameEndingWith", "ending_with", 1),
    ("findByStatusIn", "in", 1),
    ("findByStatusNotIn", "not_in", 1),
    ("findByActiveTrue", "is_true", 0),
    ("findByActiveFalse", "is_false", 0),
    ("findByStatusNot", "not_equals", 1),
    ("findByStatusIs", "equals", 1),
])
def test_operators(method, operator, count):
    query = parse_derived_query(method, FIELDS)
    assert query["conditions"][0]["operator"] == operator
    assert query["conditions"][0]["parameter_count"] == count


def test_distinct_limit_and_descriptive_subject():
    query = parse_derived_query(
        "findDistinctTop3ByStatusOrderByCreatedAtDesc", FIELDS)
    assert query["distinct"] is True
    assert query["limit"] == 3
    assert query["order_by"] == [{
        "property_path": "createdAt", "fields": ["createdAt"],
        "direction": "desc", "resolved": True,
        "entity": "com.example.Order", "table": "orders",
        "column": "created_at",
    }]
    assert parse_derived_query("findFirstByStatus", FIELDS)["limit"] == 1
    assert parse_derived_query("findOrdersByStatus", FIELDS) is not None
    assert parse_derived_query("findAllByStatus", FIELDS) is not None
    assert parse_derived_query("streamByStatus", FIELDS)["verb"] == "stream"


def test_count_exists_delete_actions():
    assert parse_derived_query("countByStatus", FIELDS)["action"] == "count"
    assert parse_derived_query("existsByEmail", FIELDS)["action"] == "exists"
    assert parse_derived_query(
        "deleteByCreatedAtBefore", FIELDS)["action"] == "delete"
    assert parse_derived_query(
        "removeByStatus", FIELDS)["action"] == "delete"


def test_ignore_case_variants():
    query = parse_derived_query("findByNameContainingIgnoreCase", FIELDS)
    assert query["conditions"][0]["ignore_case"] is True
    query = parse_derived_query("findByEmailAndStatusAllIgnoreCase", FIELDS)
    assert query["all_ignore_case"] is True
    assert all(item["ignore_case"] for item in query["conditions"])


def test_property_names_containing_connector_and_operator_words():
    query = parse_derived_query("findByBrandAndLogin", FIELDS)
    assert _conditions(query) == [
        ("brand", "equals", None), ("login", "equals", "and")]
    query = parse_derived_query("findByOriginOrStatus", FIELDS)
    assert _conditions(query) == [
        ("origin", "equals", None), ("status", "equals", "or")]


def test_nested_path_and_direct_field_preference():
    query = parse_derived_query("findByCustomerName", FIELDS)
    assert query["conditions"][0]["property_path"] == "customer.name"
    assert query["conditions"][0]["table"] == "customers"
    # The direct customerEmail field wins over customer.email, and an
    # underscore forces the nested path.
    query = parse_derived_query("findByCustomerEmail", FIELDS)
    assert query["conditions"][0]["property_path"] == "customerEmail"
    query = parse_derived_query("findByCustomer_Email", FIELDS)
    assert query["conditions"][0]["property_path"] == "customer.email"
    assert query["conditions"][0]["column"] == "email"


def test_order_by_multiple_properties():
    query = parse_derived_query(
        "findByStatusOrderByCustomerNameAscCreatedAtDesc", FIELDS)
    assert [(item["property_path"], item["direction"])
            for item in query["order_by"]] == [
                ("customer.name", "asc"), ("createdAt", "desc")]


def test_ignore_case_before_operator_and_all_ignore_case_sort():
    query = parse_derived_query("findByNameIgnoreCaseContaining", FIELDS)
    assert query["conditions"][0]["operator"] == "containing"
    assert query["conditions"][0]["ignore_case"] is True
    query = parse_derived_query(
        "findByNameOrEmailAllIgnoreCaseOrderByNameAsc", FIELDS)
    assert query["all_ignore_case"] is True
    assert query["order_by"][0]["property_path"] == "name"


def test_sort_only_query():
    query = parse_derived_query("findByOrderByCreatedAtDesc", FIELDS)
    assert query["conditions"] == []
    assert query["order_by"][0]["property_path"] == "createdAt"


def test_unresolved_property_is_marked_not_guessed():
    query = parse_derived_query("findByStatusAndBogusThing", FIELDS)
    assert query["resolved"] is False
    assert query["conditions"][0]["resolved"] is True
    assert query["conditions"][1]["property_path"] == "bogusThing"
    assert query["conditions"][1]["table"] is None


def test_heuristic_parse_without_fields():
    query = parse_derived_query("findByEmailAddressAndStatusIn")
    assert _conditions(query) == [
        ("emailAddress", "equals", None), ("status", "in", "and")]
    assert query["resolved"] is False


@pytest.mark.parametrize("method", [
    "findAll", "findById", "existsById", "deleteById", "count",
    "save", "searchOrders", "customMethod", "findBy", "find",
])
def test_non_derived_methods_return_none(method):
    assert parse_derived_query(method, FIELDS) is None


def test_parameter_binding_skips_pageable_and_flags_mismatch():
    query = parse_derived_query(
        "findByTotalBetweenAndStatus", FIELDS,
        [{"name": "low", "type": "BigDecimal"},
         {"name": "high", "type": "BigDecimal"},
         {"name": "status", "type": "String"},
         {"name": "pageable", "type": "Pageable"}])
    assert query["conditions"][0]["parameters"] == ["low", "high"]
    assert query["conditions"][1]["parameters"] == ["status"]
    assert query["parameter_mismatch"] is False
    query = parse_derived_query(
        "findByStatusAndName", FIELDS,
        [{"name": "status", "type": "String"}])
    assert query["parameter_mismatch"] is True


def test_describe_derived_query():
    query = parse_derived_query(
        "findByEmailAndStatus", FIELDS,
        [{"name": "email", "type": "String"},
         {"name": "status", "type": "String"}])
    query["entity_name"] = "Customer"
    query["columns"] = ["customers.email", "orders.status"]
    text = describe_derived_query(query)
    assert text == ("find Customer where email = :email and "
                    "status = :status "
                    "(columns: customers.email, orders.status)")


@pytest.fixture(scope="module")
def fixture_scan():
    return scan_repository(FIXTURE_ROOT)


def _derived_nodes(scan):
    return {node["name"]: node for node in scan["nodes"]
            if node["kind"] == "derived_query"}


def test_fixture_derived_queries_extracted(fixture_scan):
    nodes = _derived_nodes(fixture_scan)
    assert len(nodes) == 20
    # @Query methods, default methods, and plain custom methods are
    # not derived queries.
    assert "findByCustomerName" not in nodes
    assert "findByStatusOrTotalAmountLessThan" not in nodes
    assert "searchOrders" not in nodes
    assert all(node["extra"]["resolved"] for node in nodes.values())
    assert not any(node["extra"]["parameter_mismatch"]
                   for node in nodes.values())


def test_fixture_nested_embedded_and_superclass_columns(fixture_scan):
    nodes = _derived_nodes(fixture_scan)
    nested = nodes["findByCustomerEmailAddress"]["extra"]
    assert nested["conditions"][0]["property_path"] == "customer.emailAddress"
    assert nested["columns"] == ["customers.email_address"]
    assert nested["tables"] == ["customers", "orders"]
    embedded = nodes["findByAddressCityAndActiveTrue"]["extra"]
    assert embedded["columns"] == ["customers.active", "customers.city"]
    superclass = nodes["findByCreatedBy"]["extra"]
    assert superclass["columns"] == ["customers.created_by"]
    collection = nodes["findByItemsQuantityGreaterThan"]["extra"]
    assert collection["columns"] == ["order_items.quantity"]
    assert collection["tables"] == ["order_items", "orders"]
    # The marker Repository base interface is a repository too.
    assert nodes["findBySku"]["extra"]["repository_name"] == \
        "ProductRepository"
    # A custom base interface extending JpaRepository counts as well.
    audit = nodes["findByActionAndOccurredAtAfter"]["extra"]
    assert audit["entity_name"] == "AuditLog"
    assert audit["columns"] == ["audit_logs.action",
                                 "audit_logs.occurred_at"]


def test_fixture_edges_and_table_columns(fixture_scan):
    nodes = _derived_nodes(fixture_scan)
    node = nodes["findByCustomerEmailAddress"]
    edge_kinds = {(edge["src"], edge["kind"]) for edge in fixture_scan["edges"]}
    assert (node["id"], "declared_in") in edge_kinds
    assert (node["id"], "queries_entity") in edge_kinds
    assert (node["id"], "queries_table") in edge_kinds
    method_id = node_id(
        "method",
        "com.example.shop.repository.OrderRepository."
        "findByCustomerEmailAddress")
    assert (method_id, "has_derived_query") in edge_kinds
    assert (method_id, "queries_table") in edge_kinds
    tables = {item["name"]: item["extra"]["columns"]
              for item in fixture_scan["nodes"] if item["kind"] == "table"}
    assert "total_amount" in tables["orders"]
    assert "email_address" in tables["customers"]


def test_demo_app_only_derived_method_is_find_by_status():
    scan = scan_repository(DEMO_ROOT)
    nodes = _derived_nodes(scan)
    # findByCustomerEmail carries @Query, so it is not derived.
    assert list(nodes) == ["findByStatus"]
    assert nodes["findByStatus"]["extra"]["columns"] == ["orders.status"]


@pytest.fixture
def fixture_db(tmp_path, fixture_scan):
    db_path = build_db(tmp_path / "shop.db", fixture_scan["nodes"],
                       fixture_scan["edges"], files=fixture_scan["files"])
    conn = open_db(db_path)
    yield conn, db_path
    conn.close()


def test_list_derived_queries_filters(fixture_db):
    conn, _ = fixture_db
    assert len(list_derived_queries(conn)) == 20
    orders = list_derived_queries(conn, repository="OrderRepository")
    assert len(orders) == 9
    customers = list_derived_queries(conn, table="customers")
    assert {item["repository_name"] for item in customers} == {
        "CustomerRepository", "OrderRepository"}
    assert list_derived_queries(conn, table="nope") == []
    assert graph_stats(conn)["derived_queries"] == 20


def test_ask_derived_queries(fixture_db):
    conn, _ = fixture_db
    result = ask(conn, "list derived queries")
    assert result["intent"] == "list_derived_queries"
    assert len(result["data"]) == 20
    result = ask(conn, "what does findByCustomerEmailAddress query")
    assert result["intent"] == "derived_query"
    assert "customers.email_address" in result["answer"]
    result = ask(conn, "which derived queries touch table order_items")
    assert result["intent"] == "list_derived_queries"
    assert [item["name"] for item in result["data"]] == [
        "findByItemsQuantityGreaterThan"]


def test_cli_derived_queries(fixture_db, capsys):
    _, db_path = fixture_db
    assert main(["derived-queries", "--db", str(db_path),
                 "--repository", "CustomerRepository"]) == 0
    out = capsys.readouterr().out
    assert "CustomerRepository.findByBrandAndLogin" in out
    assert "brand = :brand and login = :login" in out
    assert main(["derived-queries", "--db", str(db_path),
                 "--table", "products", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert {item["name"] for item in data} == {
        "findBySku", "findByPriceLessThanEqualOrderByPriceAsc"}
    assert main(["stats", "--db", str(db_path)]) == 0
    assert "derived_queries: 20" in capsys.readouterr().out


def test_mcp_list_derived_queries(fixture_db):
    _, db_path = fixture_db
    result = mcp_server.list_derived_queries_tool(
        db=str(db_path), table="orders")
    assert result
    assert all("orders" in item["tables"] for item in result)
    names = {item["name"] for item in result}
    assert "findDistinctTop3ByStatusAndTotalAmountGreaterThan" \
        "OrderByCreatedAtDesc" in names


def test_graph_keeps_edge_variants_and_deduplicates_identical(tmp_path):
    node = {"id": node_id("method", "a.B.c"), "kind": "method",
            "name": "c", "qualified_name": "a.B.c", "file": "B.java",
            "line": 1, "extra": {}}
    table = {"id": node_id("table", "orders"), "kind": "table",
             "name": "orders", "qualified_name": "orders",
             "file": "B.java", "line": 1, "extra": {"columns": []}}
    edges = [
        {"src": node["id"], "dst": table["id"], "kind": "queries_table",
         "extra": {"weak": True}},
        {"src": node["id"], "dst": table["id"], "kind": "queries_table",
         "extra": {"derived_query": "findByStatus"}},
        {"src": node["id"], "dst": table["id"], "kind": "queries_table",
         "extra": {"weak": True}},
    ]
    db_path = build_db(tmp_path / "edges.db", [node, table], edges)
    conn = open_db(db_path)
    try:
        stored = get_edges(conn, kind="queries_table")
        assert len(stored) == 2
        assert graph_stats(conn)["edges"] == 2
    finally:
        conn.close()


def test_overloaded_derived_methods_are_distinct_nodes(tmp_path):
    repo = tmp_path / "src/main/java/com/example/x"
    repo.mkdir(parents=True)
    (repo / "Thing.java").write_text(
        "package com.example.x;\n"
        "import jakarta.persistence.*;\n"
        "@Entity @Table(name = \"things\")\n"
        "public class Thing {\n"
        "    @Id private Long id;\n"
        "    private String label;\n"
        "}\n")
    (repo / "ThingRepository.java").write_text(
        "package com.example.x;\n"
        "import java.util.List;\n"
        "import org.springframework.data.domain.Pageable;\n"
        "import org.springframework.data.jpa.repository.JpaRepository;\n"
        "public interface ThingRepository"
        " extends JpaRepository<Thing, Long> {\n"
        "    List<Thing> findByLabel(String label);\n"
        "    List<Thing> findByLabel(String label, Pageable pageable);\n"
        "}\n")
    scan = scan_repository(tmp_path)
    nodes = [node for node in scan["nodes"]
             if node["kind"] == "derived_query"]
    assert len(nodes) == 2
    assert len({node["qualified_name"] for node in nodes}) == 2
