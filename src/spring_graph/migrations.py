"""Flyway SQL and Liquibase changelog scanning for spring-graph."""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

SKIP_DIRS = {"target", "build", "node_modules", ".git", ".springgraph"}


def _node_id(kind: str, qualified_name: str) -> str:
    """Return the deterministic node id for a kind and qualified name."""
    return hashlib.sha1(f"{kind}:{qualified_name}".encode("utf-8")).hexdigest()


def _make_node(kind, qualified_name, name, rel_file, line, extra):
    """Build a node dict in the shared contract shape."""
    return {
        "id": _node_id(kind, qualified_name),
        "kind": kind,
        "name": name,
        "qualified_name": qualified_name,
        "file": rel_file,
        "line": line,
        "extra": extra,
    }


def _make_edge(src, dst, kind, extra=None):
    """Build an edge dict in the shared contract shape."""
    return {"src": src, "dst": dst, "kind": kind, "extra": extra or {}}


def _local(tag: str) -> str:
    """Strip any XML namespace from a tag name."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _split_top_level(text: str) -> list[str]:
    """Split on commas that are not nested inside parentheses."""
    parts = []
    depth = 0
    current = ""
    for char in text:
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        if char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        parts.append(current.strip())
    return parts


def _strip_sql_comments(text: str) -> str:
    """Remove line and block comments from SQL text."""
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    lines = []
    for line in text.splitlines():
        if "--" in line:
            line = line[:line.index("--")]
        lines.append(line)
    return "\n".join(lines)


def _flyway_version(stem: str):
    """Parse a Flyway stem like V1_2__name into (version, order)."""
    match = re.match(r"^V(\d+(?:[._]\d+)*)", stem)
    if not match:
        match = re.match(r"^R(.+)", stem)
        if match:
            return match.group(1).replace("_", "."), 999999
        return stem, 0
    raw = match.group(1)
    version = raw.replace("_", ".")
    try:
        order = int(raw.replace("_", "").replace(".", ""))
    except ValueError:
        order = 0
    return version, order


def _parse_flyway_sql(path: Path, rel: str, nodes: dict, edges: list):
    """Parse one Flyway SQL file, adding migration and table nodes."""
    stem = path.stem
    version, order = _flyway_version(stem)
    migration = _make_node("migration", stem, stem, rel, 1, {
        "version": version, "kind": "flyway", "changeset": None, "order": order,
    })
    nodes[migration["id"]] = migration
    text = _strip_sql_comments(path.read_text(encoding="utf-8", errors="replace"))
    table_columns: dict[str, list[str]] = {}
    ops: list[tuple[str, str, dict, int]] = []
    for match in re.finditer(
            r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r"(?:\"?([\w]+)\"?\.)?\"?([\w]+)\"?\s*\((.*?)\)\s*;",
            text, flags=re.I | re.S):
        table = match.group(2)
        table_line = text[:match.start()].count("\n") + 1
        columns = []
        for segment in _split_top_level(match.group(3)):
            tokens = segment.strip().split()
            if not tokens:
                continue
            first = tokens[0].strip('"').upper()
            if first in ("CONSTRAINT", "PRIMARY", "FOREIGN", "UNIQUE", "CHECK", "KEY"):
                continue
            columns.append(tokens[0].strip('"'))
        table_columns[table] = columns
        ops.append((table, "creates", {}, table_line))
    for match in re.finditer(
            r"ALTER\s+TABLE\s+(?:\"?([\w]+)\"?\.)?\"?([\w]+)\"?",
            text, flags=re.I):
        table = match.group(2)
        ops.append((table, "alters", {},
                    text[:match.start()].count("\n") + 1))
    for match in re.finditer(
            r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?"
            r"\"?([\w]+)\"?\s+ON\s+(?:\"?([\w]+)\"?\.)?\"?([\w]+)\"?",
            text, flags=re.I):
        index_name = match.group(1)
        table = match.group(3)
        ops.append((table, "creates", {"index": index_name},
                    text[:match.start()].count("\n") + 1))
    for match in re.finditer(
            r"DROP\s+TABLE\s+(?:IF\s+EXISTS\s+)?(?:\"?([\w]+)\"?\.)?\"?([\w]+)\"?",
            text, flags=re.I):
        table = match.group(2)
        ops.append((table, "drops", {},
                    text[:match.start()].count("\n") + 1))
    for table, kind, extra, table_line in ops:
        columns = table_columns.get(table, [])
        table_node = _make_node("table", table, table, rel, table_line,
                                {"columns": columns})
        if table_node["id"] in nodes:
            existing = nodes[table_node["id"]]["extra"].get("columns", [])
            merged = list(existing)
            for column in columns:
                if column not in merged:
                    merged.append(column)
            nodes[table_node["id"]]["extra"]["columns"] = merged
        else:
            nodes[table_node["id"]] = table_node
        edges.append(_make_edge(migration["id"], table_node["id"], kind, extra))


def _table_node(nodes: dict, table: str, rel: str, columns=None):
    """Return the table node for a name, creating or merging columns."""
    table_node = _make_node("table", table, table, rel, 1,
                            {"columns": list(columns or [])})
    if table_node["id"] in nodes:
        existing = nodes[table_node["id"]]["extra"].get("columns", [])
        merged = list(existing)
        for column in columns or []:
            if column not in merged:
                merged.append(column)
        nodes[table_node["id"]]["extra"]["columns"] = merged
        return nodes[table_node["id"]]
    nodes[table_node["id"]] = table_node
    return table_node


def _liquibase_ops_from_changes(changes) -> list[tuple[str, str, list[str]]]:
    """Turn Liquibase change dicts into (table, edge kind, columns) ops."""
    ops = []
    if not isinstance(changes, list):
        return ops
    for change in changes:
        if not isinstance(change, dict):
            continue
        for key, value in change.items():
            if not isinstance(value, dict):
                continue
            table = value.get("tableName")
            if not table:
                continue
            if key == "createTable":
                columns = []
                for entry in value.get("columns", []) or []:
                    if isinstance(entry, dict) and "column" in entry:
                        column = entry["column"]
                        if isinstance(column, dict) and column.get("name"):
                            columns.append(column["name"])
                    elif isinstance(entry, dict) and entry.get("name"):
                        columns.append(entry["name"])
                ops.append((table, "creates", columns))
            elif key == "addColumn":
                columns = []
                for entry in value.get("columns", []) or []:
                    if isinstance(entry, dict) and "column" in entry:
                        column = entry["column"]
                        if isinstance(column, dict) and column.get("name"):
                            columns.append(column["name"])
                    elif isinstance(entry, dict) and entry.get("name"):
                        columns.append(entry["name"])
                ops.append((table, "alters", columns))
            elif key == "dropTable":
                ops.append((table, "drops", []))
            elif key == "createIndex":
                ops.append((table, "creates", []))
    return ops


def _parse_liquibase_xml(path: Path, rel: str, order_start: int,
                        nodes: dict, edges: list) -> int:
    """Parse a Liquibase XML changelog, returning the next order value."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return order_start
    order = order_start
    change_sets = [item for item in root.iter() if _local(item.tag) == "changeSet"]
    if not change_sets:
        stem = path.stem
        migration = _make_node("migration", stem, stem, rel, 1, {
            "version": stem, "kind": "liquibase", "changeset": None, "order": order,
        })
        nodes[migration["id"]] = migration
        return order + 1
    for change_set in change_sets:
        changeset_id = change_set.get("id") or ""
        stem = path.stem
        qualified = f"{stem}:{changeset_id}" if changeset_id else stem
        migration = _make_node("migration", qualified, qualified, rel, 1, {
            "version": changeset_id, "kind": "liquibase",
            "changeset": changeset_id or None, "order": order,
        })
        order += 1
        nodes[migration["id"]] = migration
        for child in change_set:
            tag = _local(child.tag)
            table = child.get("tableName")
            if not table:
                continue
            columns = []
            if tag == "createTable":
                for column in child:
                    if _local(column.tag) == "column" and column.get("name"):
                        columns.append(column.get("name"))
                kind = "creates"
            elif tag == "addColumn":
                for column in child:
                    if _local(column.tag) == "column" and column.get("name"):
                        columns.append(column.get("name"))
                kind = "alters"
            elif tag == "dropTable":
                kind = "drops"
            elif tag == "createIndex":
                kind = "creates"
            else:
                continue
            table_node = _table_node(nodes, table, rel, columns)
            edges.append(_make_edge(migration["id"], table_node["id"], kind))
    return order


def _parse_liquibase_yaml(path: Path, rel: str, order_start: int,
                         nodes: dict, edges: list) -> int:
    """Parse a Liquibase YAML changelog, returning the next order value."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
    except yaml.YAMLError:
        return order_start
    if not isinstance(data, dict):
        return order_start
    entries = data.get("databaseChangeLog")
    if not isinstance(entries, list):
        return order_start
    order = order_start
    stem = path.stem
    for entry in entries:
        if not isinstance(entry, dict) or "changeSet" not in entry:
            continue
        change_set = entry["changeSet"]
        if not isinstance(change_set, dict):
            continue
        changeset_id = str(change_set.get("id", ""))
        qualified = f"{stem}:{changeset_id}" if changeset_id else stem
        migration = _make_node("migration", qualified, qualified, rel, 1, {
            "version": changeset_id, "kind": "liquibase",
            "changeset": changeset_id or None, "order": order,
        })
        order += 1
        nodes[migration["id"]] = migration
        ops = _liquibase_ops_from_changes(change_set.get("changes"))
        for table, kind, columns in ops:
            table_node = _table_node(nodes, table, rel, columns)
            edges.append(_make_edge(migration["id"], table_node["id"], kind))
    return order


def scan_migrations(root: Path) -> tuple[list[dict], list[dict]]:
    """Scan Flyway SQL and Liquibase changelogs under a repository root."""
    root = Path(root)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    flyway_files: list[Path] = []
    liquibase_files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        parts = path.relative_to(root).parts
        posix = path.relative_to(root).as_posix()
        if "db/migration" in posix and path.suffix.lower() == ".sql":
            flyway_files.append(path)
        elif "db/" in posix and path.suffix.lower() in (".xml", ".yaml", ".yml"):
            if "db/migration" in posix:
                continue
            liquibase_files.append(path)
    for path in flyway_files:
        rel = path.relative_to(root).as_posix()
        _parse_flyway_sql(path, rel, nodes, edges)
    max_order = 0
    for node in nodes.values():
        if node["kind"] == "migration":
            max_order = max(max_order, node["extra"].get("order", 0))
    order = max_order + 1 if nodes else 1
    for path in sorted(liquibase_files):
        rel = path.relative_to(root).as_posix()
        if path.suffix.lower() == ".xml":
            order = _parse_liquibase_xml(path, rel, order, nodes, edges)
        else:
            order = _parse_liquibase_yaml(path, rel, order, nodes, edges)
    sorted_nodes = sorted(nodes.values(),
                          key=lambda item: (item["qualified_name"], item["kind"]))
    seen = set()
    unique_edges = []
    for edge in sorted(edges, key=lambda item: (item["src"], item["dst"], item["kind"])):
        key = (edge["src"], edge["dst"], edge["kind"])
        if key in seen:
            continue
        seen.add(key)
        unique_edges.append(edge)
    return sorted_nodes, unique_edges
