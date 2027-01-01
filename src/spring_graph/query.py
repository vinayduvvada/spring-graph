"""Read-only queries over an open spring-graph database.

Every function here returns JSON-serializable plain data. The query layer
only reads the store built by spring_graph.graph; it never writes.
"""

import json
import re
import sqlite3

from spring_graph.graph import (
    get_edges,
    get_nodes,
    node_by_id,
    node_by_qn,
    node_id,
)

_HTTP_METHODS = {"GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"}

# Spring Data methods inherited from JpaRepository/CrudRepository. The
# parser emits calls edges to these method ids without creating method
# nodes for them, so a trace resolves them back from the id.
_SPRING_DATA_METHODS = (
    "findAll", "findById", "save", "saveAll", "saveAndFlush", "count",
    "deleteById", "delete", "deleteAll", "deleteAllById",
    "deleteAllInBatch", "existsById", "findAllById", "getReferenceById",
    "flush",
)

try:
    from spring_graph.spring_extract import ant_match as _imported_ant_match
except (ImportError, AttributeError):
    _imported_ant_match = None


def _split_segments(value: str) -> list[str]:
    return [seg for seg in value.strip("/").split("/") if seg != ""]


def _segment_match(pattern_seg: str, path_seg: str) -> bool:
    """Match one path segment; * and {var} match a whole segment."""
    if pattern_seg in ("*",) or (
        pattern_seg.startswith("{") and pattern_seg.endswith("}")
    ):
        return True
    regex = re.escape(pattern_seg).replace(r"\*", "[^/]*")
    return re.fullmatch(regex, path_seg) is not None


def _ant_match_fallback(pattern: str, path: str) -> bool:
    """Ant-style match with **, *, and {var} segments."""
    pattern_segs = _split_segments(pattern)
    path_segs = _split_segments(path)
    return _match_segments(pattern_segs, path_segs)


def _match_segments(pattern_segs: list[str], path_segs: list[str]) -> bool:
    if not pattern_segs:
        return not path_segs
    head = pattern_segs[0]
    if head == "**":
        for skip in range(len(path_segs) + 1):
            if _match_segments(pattern_segs[1:], path_segs[skip:]):
                return True
        return False
    if not path_segs:
        return False
    if not _segment_match(head, path_segs[0]):
        return False
    return _match_segments(pattern_segs[1:], path_segs[1:])


def ant_match(pattern: str, path: str) -> bool:
    """Match a path against an Ant-style pattern, using the parser's own
    matcher when it is available and a local equivalent otherwise."""
    if _imported_ant_match is not None:
        return bool(_imported_ant_match(pattern, path))
    return _ant_match_fallback(pattern, path)


def _endpoint_view(node: dict) -> dict:
    """Return an endpoint node dict with its HTTP fields flattened."""
    extra = node.get("extra") or {}
    http_method = extra.get("http_method")
    method_name = extra.get("method")
    class_name = extra.get("class")
    if http_method is None and isinstance(method_name, str) \
            and method_name.upper() in _HTTP_METHODS:
        http_method = method_name.upper()
        method_name = None
    if class_name is None and method_name is None:
        handler = extra.get("handler") or ""
        if "." in handler:
            class_name, method_name = handler.rsplit(".", 1)
    view = dict(node)
    view["http_method"] = http_method
    view["path"] = extra.get("path")
    view["method"] = method_name
    view["class"] = class_name
    view["path_vars"] = extra.get("path_vars") or []
    view["params"] = extra.get("params") or []
    view["pre_authorize"] = extra.get("pre_authorize")
    return view


def _display_method(node: dict) -> str:
    """Short display name for a method node, like OrderService.placeOrder."""
    qn = node.get("qualified_name") or node.get("name") or ""
    parts = qn.split(".")
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return qn


# Packages whose methods are noise in a call chain: JDK, framework, and
# common library types. A trace still walks through them, but the human
# readable path only shows methods that belong to the scanned codebase.
_NOISY_PREFIXES = (
    "java.", "javax.", "jakarta.", "org.springframework.",
    "org.slf4j.", "org.apache.", "com.fasterxml.", "org.hibernate.",
    "kotlin.", "scala.", "com.google.",
)

_ACCESSOR_RE = re.compile(r"^(get|set|is)[A-Z]")


def _is_display_method(conn: sqlite3.Connection, node: dict) -> bool:
    """Decide whether a called method belongs in the readable trace path.

    Kept: methods on types defined in the scanned repo. Dropped: calls
    into framework and JDK types, calls whose declaring type is not in
    the repo at all, and simple property accessors on entities (the
    entity itself still appears in the path through the table trail).
    """
    qn = node.get("qualified_name") or ""
    if qn.startswith(_NOISY_PREFIXES):
        return False
    owner_qn = qn.rsplit(".", 1)[0] if "." in qn else ""
    if not owner_qn:
        return False
    kinds = [row[0] for row in conn.execute(
        "SELECT kind FROM nodes WHERE qualified_name = ?", (owner_qn,))]
    if not any(kind in ("class", "repository", "entity")
               for kind in kinds):
        return False
    if "entity" in kinds and _ACCESSOR_RE.match(node.get("name") or ""):
        return False
    return True


def _path_matches(template: str, concrete: str) -> bool:
    """Match an endpoint path template against a concrete or template path.

    A {var} segment on either side matches any single segment.
    """
    template_segs = _split_segments(template or "")
    concrete_segs = _split_segments(concrete or "")
    if len(template_segs) != len(concrete_segs):
        return False
    for left, right in zip(template_segs, concrete_segs):
        if left.startswith("{") and left.endswith("}"):
            continue
        if right.startswith("{") and right.endswith("}"):
            continue
        if left != right:
            return False
    return True


def _find_endpoint(conn: sqlite3.Connection, method: str,
                   path: str) -> dict | None:
    """Find an endpoint node by HTTP method and path, preferring an exact
    path match over a template match."""
    wanted = (method or "").upper()
    candidates = []
    for node in get_nodes(conn, kind="endpoint"):
        extra = node.get("extra") or {}
        if (extra.get("http_method") or "").upper() != wanted:
            continue
        node_path = extra.get("path") or ""
        if node_path == path:
            return _endpoint_view(node)
        if _path_matches(node_path, path):
            var_count = node_path.count("{")
            candidates.append((var_count, node))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0])
    return _endpoint_view(candidates[0][1])


def _trace_tables(conn: sqlite3.Connection, method_nodes: list[dict],
                  owner_nodes: list[dict] | None = None) -> tuple:
    """Collect table names reachable from the given method nodes.

    Returns (tables, trail): the table names in discovery order, and the
    human readable steps that led to them, such as a repository name
    followed by its entity name.
    """
    tables: list[str] = []
    trail: list[str] = []

    def add_table(table_node: dict | None, via: list[str]) -> None:
        if table_node is None:
            return
        name = table_node.get("name")
        if name and name not in tables:
            tables.append(name)
        for step in via:
            if step and step not in trail:
                trail.append(step)

    def tables_via_repository(owner: dict | None) -> None:
        if owner is None or owner.get("kind") != "repository":
            return
        for edge in get_edges(conn, kind="manages", src=owner["id"]):
            entity = node_by_id(conn, edge["dst"])
            if entity is None:
                continue
            for map_edge in get_edges(conn, kind="maps_to",
                                      src=entity["id"]):
                add_table(node_by_id(conn, map_edge["dst"]),
                          [owner.get("name"), entity.get("name")])

    for node in method_nodes:
        for edge in get_edges(conn, kind="queries_table", src=node["id"]):
            add_table(node_by_id(conn, edge["dst"]), [])
        for edge in get_edges(conn, kind="member_of", src=node["id"]):
            tables_via_repository(node_by_id(conn, edge["dst"]))
        qn = node.get("qualified_name") or ""
        owner_qn = qn.rsplit(".", 1)[0] if "." in qn else ""
        if owner_qn:
            owner = node_by_qn(conn, owner_qn)
            if owner is not None and owner.get("kind") == "repository":
                tables_via_repository(owner)
    for owner in owner_nodes or []:
        tables_via_repository(owner)
    return tables, trail


def _synthetic_repo_methods(conn: sqlite3.Connection) -> dict:
    """Map node ids of inherited Spring Data methods to synthetic nodes.

    The parser emits calls edges to ids for methods like findAll and
    save that repositories inherit and never declare, so no method node
    exists for them. The id is a hash of the qualified name, so it can
    be rebuilt from each repository and the known method names.
    """
    synthetic = {}
    for repo in get_nodes(conn, kind="repository"):
        repo_qn = repo.get("qualified_name") or ""
        if not repo_qn:
            continue
        for name in _SPRING_DATA_METHODS:
            qn = f"{repo_qn}.{name}"
            synthetic[node_id("method", qn)] = {
                "id": node_id("method", qn),
                "kind": "method",
                "name": name,
                "qualified_name": qn,
                "file": repo.get("file"),
                "line": repo.get("line"),
                "extra": {"annotations": [], "transactional": False},
            }
    return synthetic


def _recover_callee(conn: sqlite3.Connection,
                    edge: dict) -> tuple:
    """Recover a called method from a calls edge whose target node is
    missing, using the edge extra callee qualified name.

    Returns (method node, declaring class node), either of which may be
    None when the callee is absent or its class is not in the graph.
    """
    callee = (edge.get("extra") or {}).get("callee")
    if not callee or "." not in callee:
        return None, None
    method_name = callee.rsplit(".", 1)[1]
    owner_qn = callee.rsplit(".", 1)[0]
    owner = node_by_qn(conn, owner_qn)
    method_node = {
        "id": edge["dst"],
        "kind": "method",
        "name": method_name,
        "qualified_name": callee,
        "file": owner.get("file") if owner is not None else None,
        "line": owner.get("line") if owner is not None else None,
        "extra": {"annotations": [], "transactional": False,
                  "inherited": True},
    }
    return method_node, owner


def _walk_calls(conn: sqlite3.Connection,
                start_ids: list[str]) -> tuple:
    """Breadth-first walk of calls edges from the given node ids.

    Follows member_of edges from each reached method to its declaring
    class or repository, and recovers a missing calls target from the
    edge callee extra. Returns (reached methods, declaring class nodes)
    in traversal order, deduplicated, with a visited set guarding
    against cycles.
    """
    synthetic = _synthetic_repo_methods(conn)
    visited = set(start_ids)
    queue = list(start_ids)
    reached: list[dict] = []
    owners: list[dict] = []

    def add_owner(owner: dict | None) -> None:
        if owner is None:
            return
        if owner["id"] not in visited:
            visited.add(owner["id"])
            queue.append(owner["id"])
        if all(item["id"] != owner["id"] for item in owners):
            owners.append(owner)

    while queue:
        current_id = queue.pop(0)
        for edge in get_edges(conn, kind="member_of", src=current_id):
            add_owner(node_by_id(conn, edge["dst"]))
        for edge in get_edges(conn, kind="calls", src=current_id):
            target = node_by_id(conn, edge["dst"])
            owner = None
            if target is None:
                target, owner = _recover_callee(conn, edge)
            if target is None:
                target = synthetic.get(edge["dst"])
                if target is not None:
                    owner_qn = target["qualified_name"].rsplit(".", 1)[0]
                    owner = node_by_qn(conn, owner_qn)
            if target is None or target["id"] in visited:
                continue
            visited.add(target["id"])
            queue.append(target["id"])
            if owner is not None:
                add_owner(owner)
            if target.get("kind") == "method":
                reached.append(target)
    return reached, owners


def trace_endpoint(conn: sqlite3.Connection, method: str,
                   path: str) -> dict:
    """Trace an endpoint through its handler and calls to the tables it
    touches. Returns endpoint, handler method, called methods, table
    names, and a human readable path chain."""
    endpoint = _find_endpoint(conn, method, path)
    if endpoint is None:
        return {
            "endpoint": None,
            "method": None,
            "calls": [],
            "tables": [],
            "path": [],
        }
    handler = None
    for edge in get_edges(conn, kind="handles", src=endpoint["id"]):
        target = node_by_id(conn, edge["dst"])
        if target is None:
            continue
        if target.get("kind") == "method":
            handler = target
            break
        if handler is None:
            handler = target
    start_ids = [endpoint["id"]]
    if handler is not None:
        start_ids.append(handler["id"])
    calls, owners = _walk_calls(conn, start_ids)
    chain_nodes = ([handler] if handler is not None else []) + calls
    tables, trail = _trace_tables(conn, chain_nodes, owners)
    steps = [f"{(method or '').upper()} {path}"]
    steps.extend(_display_method(node) for node in chain_nodes
                 if _is_display_method(conn, node))
    steps.extend(trail)
    steps.extend(f"table {name}" for name in tables)
    return {
        "endpoint": endpoint,
        "method": handler,
        "calls": calls,
        "tables": tables,
        "path": [" -> ".join(steps)],
    }


def list_endpoints(conn: sqlite3.Connection,
                   table: str | None = None) -> list[dict]:
    """List endpoint nodes; when a table is given, only endpoints whose
    trace reaches that table."""
    endpoints = [_endpoint_view(n) for n in get_nodes(conn, kind="endpoint")]
    endpoints.sort(key=lambda e: (e.get("path") or "", e.get("http_method") or ""))
    if table is None:
        return endpoints
    return [entry["endpoint"] for entry in find_table_users(conn, table)]


def find_table_users(conn: sqlite3.Connection, table: str) -> list[dict]:
    """Return endpoints whose trace reaches the table, with the methods
    on the way there."""
    wanted = table.lower()
    users = []
    for endpoint in list_endpoints(conn):
        trace = trace_endpoint(conn, endpoint["http_method"],
                               endpoint["path"])
        if wanted not in [name.lower() for name in trace["tables"]]:
            continue
        via: list[str] = []
        if trace["method"] is not None:
            via.append(_display_method(trace["method"]))
        for node in trace["calls"]:
            if not _is_display_method(conn, node):
                continue
            name = _display_method(node)
            if name not in via:
                via.append(name)
        users.append({"endpoint": endpoint, "via": via})
    return users


def list_beans(conn: sqlite3.Connection,
               name: str | None = None) -> list[dict]:
    """List bean nodes, optionally filtered by a case-insensitive
    substring of the bean name or qualified name."""
    beans = []
    for node in get_nodes(conn, kind="bean"):
        extra = node.get("extra") or {}
        view = dict(node)
        view["type"] = extra.get("type")
        view["config_class"] = extra.get("config_class")
        if name is not None:
            needle = name.lower()
            haystack = f"{node['name']} {node['qualified_name']}".lower()
            if needle not in haystack:
                continue
        beans.append(view)
    return beans


def find_bean_injectors(conn: sqlite3.Connection, bean: str) -> list[dict]:
    """Return classes with an injects edge to the named bean.

    The name matches a bean or class node by name or qualified name; a
    case-insensitive substring match on the name is allowed.
    """
    needle = bean.lower()
    targets = []
    for node in get_nodes(conn):
        if node.get("kind") not in ("bean", "class"):
            continue
        if (node["name"].lower() == needle
                or node["qualified_name"].lower() == needle
                or needle in node["name"].lower()):
            targets.append(node)
    target_ids = {node["id"] for node in targets}
    by_id = {node["id"]: node for node in targets}
    injectors = []
    seen = set()
    for edge in get_edges(conn, kind="injects"):
        if edge["dst"] not in target_ids:
            continue
        source = node_by_id(conn, edge["src"])
        if source is None:
            continue
        key = (source["id"], edge["dst"])
        if key in seen:
            continue
        seen.add(key)
        injectors.append({"class": source, "bean": by_id[edge["dst"]]})
    injectors.sort(key=lambda item: item["class"]["qualified_name"])
    return injectors


def list_entities(conn: sqlite3.Connection) -> list[dict]:
    """List entity nodes with the table each one maps to."""
    entities = []
    for node in get_nodes(conn, kind="entity"):
        extra = node.get("extra") or {}
        view = dict(node)
        table = extra.get("table")
        if table is None:
            for edge in get_edges(conn, kind="maps_to", src=node["id"]):
                target = node_by_id(conn, edge["dst"])
                if target is not None:
                    table = target.get("name")
                    break
        view["table"] = table
        entities.append(view)
    return entities


def _condition_part(condition: dict) -> str:
    """Render one stored condition dict as a short phrase."""
    if condition.get("kind") == "profile":
        profiles = condition.get("profiles") or []
        if len(profiles) == 1:
            text = profiles[0]
        else:
            text = " or ".join(profiles)
        if condition.get("negated"):
            if len(profiles) == 1:
                return f"not {text}"
            return f"not ({text})"
        return f"{text} only"
    text = condition.get("text") or ""
    if condition.get("negated"):
        return f"not ({text})"
    return text


def condition_label(conditions) -> str | None:
    """Render stored conditions as a short phrase, or None when empty."""
    if not conditions:
        return None
    return " and ".join(_condition_part(item) for item in conditions)


def _rule_matches_endpoint(rule: dict, endpoint: dict) -> bool:
    """Check whether a security rule applies to an endpoint."""
    extra = rule.get("extra") or {}
    pattern = extra.get("pattern") or ""
    if pattern in ("**", "/**", "*", "anyRequest", "any"):
        method_ok = True
    else:
        method_ok = ant_match(pattern, endpoint.get("path") or "")
    if not method_ok:
        return False
    methods = extra.get("methods") or []
    if not methods or "*" in methods:
        return True
    wanted = (endpoint.get("http_method") or "").upper()
    return wanted in [str(m).upper() for m in methods]


def _rule_specificity(pattern: str) -> int:
    """Length of the literal part of a pattern; longer means more
    specific, so a public rule for one path beats a catch-all rule."""
    return len(pattern.replace("**", "").replace("*", "")
               .replace("{", "").replace("}", ""))


def security_rules(conn: sqlite3.Connection) -> list[dict]:
    """List security rules with the endpoints each one effectively governs.

    An endpoint is listed under its most specific matching rule only, which
    mirrors how Spring Security applies the first matching rule: a narrow
    permitAll rule beats the authenticated catch-all, so a public endpoint
    never also shows up as secured.
    """
    endpoints = list_endpoints(conn)
    rules = []
    for node in get_nodes(conn, kind="security_rule"):
        extra = node.get("extra") or {}
        view = dict(node)
        view["pattern"] = extra.get("pattern")
        view["action"] = extra.get("action")
        view["methods"] = extra.get("methods") or []
        view["public"] = extra.get("action") == "permitAll"
        view["conditions"] = extra.get("conditions") or []
        view["condition"] = condition_label(view["conditions"])
        view["endpoints"] = []
        rules.append(view)
    for endpoint in endpoints:
        matching = [r for r in rules if _rule_matches_endpoint(r, endpoint)]
        if not matching:
            continue
        matching.sort(
            key=lambda r: _rule_specificity(r.get("pattern") or ""),
            reverse=True,
        )
        matching[0]["endpoints"].append(endpoint)
    return rules


def list_migrations(conn: sqlite3.Connection) -> list[dict]:
    """List migration nodes ordered by their migration order, each with
    the tables it creates, alters, and drops."""
    migrations = []
    for node in get_nodes(conn, kind="migration"):
        extra = node.get("extra") or {}
        view = dict(node)
        view["version"] = extra.get("version")
        view["migration_kind"] = extra.get("kind")
        view["changeset"] = extra.get("changeset")
        view["order"] = extra.get("order")
        for edge_kind, key in (("creates", "creates"), ("alters", "alters"),
                               ("drops", "drops")):
            names = []
            for edge in get_edges(conn, kind=edge_kind, src=node["id"]):
                target = node_by_id(conn, edge["dst"])
                if target is not None and target.get("name") not in names:
                    names.append(target.get("name"))
            view[key] = sorted(names)
        migrations.append(view)
    migrations.sort(key=lambda m: (m.get("order") is None,
                                   m.get("order") or 0,
                                   m.get("qualified_name") or ""))
    return migrations


def list_derived_queries(conn: sqlite3.Connection,
                         repository: str | None = None,
                         table: str | None = None) -> list[dict]:
    """List Spring Data derived queries with their parsed conditions.

    Each entry carries the repository, entity, action, conditions
    with the entity fields and table columns they touch, sort order,
    and a readable description. The repository filter matches a
    repository name or qualified name, case-insensitively, as a
    substring. The table filter keeps queries touching that table.
    """
    queries = []
    for node in get_nodes(conn, kind="derived_query"):
        extra = node.get("extra") or {}
        view = dict(node)
        view.update(extra)
        if repository is not None:
            needle = repository.lower()
            haystack = (f"{extra.get('repository_name') or ''} "
                        f"{extra.get('repository') or ''}").lower()
            if needle not in haystack:
                continue
        if table is not None:
            tables = [name.lower() for name in extra.get("tables") or []]
            if table.lower() not in tables:
                continue
        queries.append(view)
    queries.sort(key=lambda item: (item.get("repository") or "",
                                   item.get("name") or ""))
    return queries


_JOB_KIND_ALIASES = {
    "scheduled": "scheduled",
    "schedule": "scheduled",
    "cron": "scheduled",
    "listener": "listener",
    "event": "listener",
    "event_listener": "listener",
    "transactional": "transactional_listener",
    "transactional_listener": "transactional_listener",
    "kafka": "kafka_listener",
    "kafka_listener": "kafka_listener",
}


def list_jobs(conn: sqlite3.Connection, kind: str | None = None,
              topic: str | None = None,
              event: str | None = None) -> list[dict]:
    """List scheduled jobs and event or Kafka listeners.

    Each entry carries the job kind, containing class and method, and
    the kind specific facts: cron or rate for scheduled jobs, event
    type and condition for listeners, topics and group for Kafka
    consumers. The kind filter accepts aliases such as kafka, cron,
    and event. The topic filter matches a consumed topic or topic
    pattern, and the event filter matches an event type name, both
    case-insensitively as substrings.
    """
    wanted_kind = None
    if kind is not None:
        wanted_kind = _JOB_KIND_ALIASES.get(
            kind.strip().lower().replace("-", "_").replace(" ", "_"))
        if wanted_kind is None:
            return []
    jobs = []
    for node in get_nodes(conn, kind="job"):
        extra = node.get("extra") or {}
        view = dict(node)
        view.update(extra)
        if wanted_kind is not None and extra.get("kind") != wanted_kind:
            continue
        if topic is not None:
            needle = topic.lower()
            haystack = " ".join(
                list(extra.get("topics") or [])
                + [extra.get("topic_pattern") or ""]).lower()
            if needle not in haystack:
                continue
        if event is not None:
            needle = event.lower()
            haystack = " ".join(
                list(extra.get("event_types") or [])
                + [extra.get("event_type_qn") or ""]).lower()
            if needle not in haystack:
                continue
        jobs.append(view)
    jobs.sort(key=lambda item: (item.get("kind") or "",
                                item.get("class") or "",
                                item.get("name") or ""))
    return jobs


def search_graph(conn: sqlite3.Connection, query: str) -> list[dict]:
    """Full-text search over node names, qualified names, and files,
    ordered by rank and capped at 50 results."""
    tokens = re.findall(r"[A-Za-z0-9_]+", query or "")
    if not tokens:
        return []
    fts_query = " OR ".join(f'"{token}"*' for token in tokens)
    try:
        rows = conn.execute(
            "SELECT n.id, n.kind, n.name, n.qualified_name, n.file, "
            "n.line, n.extra FROM nodes AS n "
            "JOIN node_fts ON node_fts.rowid = n.rowid "
            "WHERE node_fts MATCH ? ORDER BY rank LIMIT 50",
            (fts_query,),
        ).fetchall()
    except sqlite3.OperationalError:
        pattern = "%" + "%".join(tokens) + "%"
        rows = conn.execute(
            "SELECT * FROM nodes WHERE name LIKE ? OR qualified_name "
            "LIKE ? OR file LIKE ? ORDER BY qualified_name LIMIT 50",
            (pattern, pattern, pattern),
        ).fetchall()
    nodes = []
    for row in rows:
        node = dict(row)
        node["extra"] = json.loads(node["extra"]) if node["extra"] else {}
        nodes.append(node)
    return nodes


def graph_stats(conn: sqlite3.Connection) -> dict:
    """Return graph counts, from the meta table when present, otherwise
    computed from the nodes and edges tables."""
    stats = {}
    try:
        rows = conn.execute("SELECT key, value FROM meta").fetchall()
        for row in rows:
            stats[row["key"]] = int(row["value"])
    except sqlite3.OperationalError:
        stats = {}
    if stats:
        stats.setdefault("derived_queries", 0)
        stats.setdefault("jobs", 0)
    if not stats:
        nodes = get_nodes(conn)
        edges = get_edges(conn)
        kind_counts = {}
        for node in nodes:
            kind_counts[node["kind"]] = kind_counts.get(node["kind"], 0) + 1
        stats = {
            "files": len({n["file"] for n in nodes}),
            "nodes": len(nodes),
            "edges": len(edges),
            "endpoints": kind_counts.get("endpoint", 0),
            "entities": kind_counts.get("entity", 0),
            "tables": kind_counts.get("table", 0),
            "beans": kind_counts.get("bean", 0),
            "security_rules": kind_counts.get("security_rule", 0),
            "migrations": kind_counts.get("migration", 0),
            "derived_queries": kind_counts.get("derived_query", 0),
            "jobs": kind_counts.get("job", 0),
        }
    return stats


def _extract_method_path(question: str) -> tuple[str, str] | None:
    """Pull a METHOD and /path pair out of a question, if present."""
    match = re.search(r"(GET|POST|PUT|DELETE|PATCH)\s+(/\S+)",
                      question, re.IGNORECASE)
    if match is None:
        return None
    return match.group(1).upper(), match.group(2).rstrip("?.,")


def ask(conn: sqlite3.Connection, question: str) -> dict:
    """Route a plain-language question to the matching query.

    Returns intent, a one or two sentence answer, the structured data,
    and the equivalent spring-graph CLI command.
    """
    lowered = question.lower()

    method_path = _extract_method_path(question)
    if method_path is not None and "public" in lowered:
        http_method, path = method_path
        trace = trace_endpoint(conn, http_method, path)
        endpoint = trace["endpoint"]
        if endpoint is None:
            return {
                "intent": "endpoint_public",
                "answer": f"I could not find endpoint {http_method} {path}.",
                "data": {"public": False, "rule": None, "endpoint": None},
                "command": "spring-graph security",
            }
        matching = []
        for rule in security_rules(conn):
            if any(ep["id"] == endpoint["id"]
                   for ep in rule["endpoints"]):
                matching.append(rule)
        matching.sort(
            key=lambda r: _rule_specificity(r.get("pattern") or ""),
            reverse=True,
        )
        rule = matching[0] if matching else None
        is_public = bool(rule and rule.get("public"))
        if rule is None:
            answer = (f"No, {http_method} {path} is not public. "
                      "No security rule matches it.")
        elif is_public:
            answer = (f"Yes, {http_method} {path} is public. "
                      f"It matches the rule for {rule['pattern']}.")
        else:
            answer = (f"No, {http_method} {path} is not public. "
                      f"It is secured by the rule for {rule['pattern']} "
                      f"({rule['action']}).")
        if rule is not None and rule.get("condition"):
            answer += f" [{rule['condition']}]"
        return {
            "intent": "endpoint_public",
            "answer": answer,
            "data": {"public": is_public, "rule": rule,
                     "endpoint": endpoint},
            "command": "spring-graph security",
        }

    if method_path is not None and "table" in lowered:
        http_method, path = method_path
        trace = trace_endpoint(conn, http_method, path)
        if trace["endpoint"] is None:
            return {
                "intent": "tables_for_endpoint",
                "answer": f"I could not find endpoint {http_method} {path}.",
                "data": trace,
                "command": f"spring-graph trace {http_method} {path}",
            }
        tables = trace["tables"]
        if tables:
            answer = (f"{http_method} {path} touches "
                      f"{len(tables)} table(s): {', '.join(tables)}.")
        else:
            answer = f"{http_method} {path} touches no tables."
        return {
            "intent": "tables_for_endpoint",
            "answer": answer,
            "data": trace,
            "command": f"spring-graph trace {http_method} {path}",
        }

    if "endpoint" in lowered and "table" in lowered:
        match = re.search(r"table\s+([A-Za-z0-9_]+)", lowered)
        if match is None:
            match = re.search(
                r"(?:touch|use|access|hit|query|read|write)\s+"
                r"([A-Za-z0-9_]+)", lowered)
        if match is not None:
            table = match.group(1)
            users = find_table_users(conn, table)
            if users:
                answer = (f"{len(users)} endpoint(s) touch table {table}: "
                          + ", ".join(
                              f"{u['endpoint']['http_method']} "
                              f"{u['endpoint']['path']}" for u in users)
                          + ".")
            else:
                answer = f"No endpoints touch table {table}."
            return {
                "intent": "endpoints_for_table",
                "answer": answer,
                "data": users,
                "command": f"spring-graph endpoints --table {table}",
            }

    inject_match = re.search(
        r"who injects?\s+(?:bean\s+)?([A-Za-z0-9_.]+)", lowered)
    if inject_match is None:
        inject_match = re.search(r"injectors?\s+of\s+([A-Za-z0-9_.]+)",
                                 lowered)
    if inject_match is not None:
        bean = inject_match.group(1).rstrip("?.,")
        injectors = find_bean_injectors(conn, bean)
        if injectors:
            answer = (", ".join(
                i["class"]["name"] for i in injectors)
                + f" inject(s) {bean}.")
        else:
            answer = f"Nothing injects {bean}."
        return {
            "intent": "bean_injectors",
            "answer": answer,
            "data": injectors,
            "command": f"spring-graph beans --name {bean}",
        }

    job_kind = None
    job_topic = None
    job_event = None
    if "kafka" in lowered or re.search(r"\btopic\b", lowered):
        job_kind = "kafka"
        topic_match = re.search(r"topic\s+([A-Za-z0-9_.\-]+)", lowered)
        if topic_match is not None and topic_match.group(1) not in (
                "listeners", "listener", "consumers", "consumer"):
            job_topic = topic_match.group(1).rstrip("?.,")
    elif "transactional" in lowered and "listener" in lowered:
        job_kind = "transactional"
    elif "scheduled" in lowered or "cron" in lowered:
        job_kind = "scheduled"
    elif "event listener" in lowered or "listens" in lowered \
            or "listen" in lowered:
        job_kind = "event"
        event_match = re.search(
            r"listen(?:s|ing)?\s+(?:to|for)\s+([A-Za-z0-9_.]+)",
            question, re.IGNORECASE)
        if event_match is not None:
            job_event = event_match.group(1).rstrip("?.,")
    elif re.search(r"\bjobs\b", lowered) or "listeners" in lowered:
        job_kind = None
        job_topic = ""
    if job_kind is not None or job_topic == "":
        data = list_jobs(conn, kind=job_kind,
                         topic=job_topic or None, event=job_event)
        label = {"scheduled": "scheduled job", "event": "event listener",
                 "transactional": "transactional event listener",
                 "kafka": "Kafka listener"}.get(job_kind, "job or listener")
        if data:
            answer = (f"Found {len(data)} {label}"
                      f"{'s' if len(data) != 1 else ''}: "
                      + "; ".join(
                          f"{item.get('class_name')}.{item['name']} "
                          f"({item.get('description')})" for item in data)
                      + ".")
        else:
            answer = f"No {label}s found."
        command = "spring-graph jobs"
        if job_kind:
            command += f" --kind {job_kind}"
        if job_topic:
            command += f" --topic {job_topic}"
        if job_event:
            command += f" --event {job_event}"
        return {
            "intent": "list_jobs",
            "answer": answer,
            "data": data,
            "command": command,
        }

    derived = list_derived_queries(conn)
    if derived:
        mentioned = [item for item in derived
                     if item["name"] in question
                     or item["name"].lower() in lowered]
        if mentioned and ("derived" in lowered or "query" in lowered
                          or "queries" in lowered
                          or "what does" in lowered
                          or "column" in lowered or "table" in lowered):
            item = mentioned[0]
            return {
                "intent": "derived_query",
                "answer": (f"{item.get('repository_name')}.{item['name']}: "
                           f"{item.get('description')}."),
                "data": item,
                "command": "spring-graph derived-queries",
            }
    if "derived" in lowered:
        table_match = re.search(r"table\s+([A-Za-z0-9_]+)", lowered)
        table = table_match.group(1) if table_match else None
        data = list_derived_queries(conn, table=table)
        if data:
            answer = (f"Found {len(data)} derived quer"
                      f"{'y' if len(data) == 1 else 'ies'}: "
                      + "; ".join(
                          f"{item.get('repository_name')}.{item['name']} "
                          f"({item.get('description')})" for item in data)
                      + ".")
        elif table:
            answer = f"No derived queries touch table {table}."
        else:
            answer = "No derived queries found."
        command = "spring-graph derived-queries"
        if table:
            command += f" --table {table}"
        return {
            "intent": "list_derived_queries",
            "answer": answer,
            "data": data,
            "command": command,
        }

    list_match = re.search(
        r"\blist\b.*\b(endpoints|entities|migrations|beans)\b", lowered)
    if list_match is not None:
        kind = list_match.group(1)
        if kind == "endpoints":
            data = list_endpoints(conn)
            command = "spring-graph endpoints"
        elif kind == "entities":
            data = list_entities(conn)
            command = "spring-graph entities"
        elif kind == "migrations":
            data = list_migrations(conn)
            command = "spring-graph migrations"
        else:
            data = list_beans(conn)
            command = "spring-graph beans"
        return {
            "intent": f"list_{kind}",
            "answer": f"Found {len(data)} {kind}.",
            "data": data,
            "command": command,
        }

    return {
        "intent": "unknown",
        "answer": "I could not match that question. Try one of these:",
        "data": None,
        "command": "spring-graph endpoints",
    }
