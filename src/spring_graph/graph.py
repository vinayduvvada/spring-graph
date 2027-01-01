"""SQLite store for the spring-graph knowledge graph.

The store is rebuilt deterministically from node and edge dicts: rows are
inserted in sorted order, extra payloads are stored as JSON with sorted
keys, and a small meta table records the counts the stats command needs.
"""

import hashlib
import json
import sqlite3
from pathlib import Path

META_KEYS = (
    "files",
    "nodes",
    "edges",
    "endpoints",
    "entities",
    "tables",
    "beans",
    "security_rules",
    "migrations",
    "derived_queries",
    "jobs",
)

_KIND_TO_META = {
    "endpoint": "endpoints",
    "entity": "entities",
    "table": "tables",
    "bean": "beans",
    "security_rule": "security_rules",
    "migration": "migrations",
    "derived_query": "derived_queries",
    "job": "jobs",
}

DB_RELATIVE_PATH = Path(".springgraph") / "springgraph.db"


def discover_db(start: Path | None = None) -> tuple[Path | None, list[Path]]:
    """Find the nearest graph database, or report what was searched.

    Search order: the start directory, then each parent directory,
    then the immediate child directories of the start directory. The
    child step only succeeds when exactly one child holds a database,
    so scanning a subfolder and then running a query from the parent
    works, while two scanned subfolders stay ambiguous instead of
    silently picking one. Returns (path, searched) where path is None
    when nothing was found or the child step was ambiguous, and
    searched lists every candidate checked plus any ambiguous child
    databases that were found.
    """
    start = Path(start) if start is not None else Path.cwd()
    start = start.resolve()
    searched: list[Path] = []
    for directory in (start, *start.parents):
        candidate = directory / DB_RELATIVE_PATH
        searched.append(candidate)
        if candidate.is_file():
            return candidate, searched
    child_dbs: list[Path] = []
    try:
        children = sorted(
            (child for child in start.iterdir() if child.is_dir()),
            key=lambda child: child.name)
    except OSError:
        children = []
    for child in children:
        if child.name == ".springgraph":
            continue
        candidate = child / DB_RELATIVE_PATH
        searched.append(candidate)
        if candidate.is_file():
            child_dbs.append(candidate)
    if len(child_dbs) == 1:
        return child_dbs[0], searched
    return None, searched


def node_id(kind: str, qualified_name: str) -> str:
    """Return the deterministic id for a node."""
    return hashlib.sha1(f"{kind}:{qualified_name}".encode("utf-8")).hexdigest()


def build_db(db_path: Path, nodes: list[dict], edges: list[dict],
             files: list | None = None) -> Path:
    """Build a fresh graph database from nodes and edges.

    Any existing database file is deleted first. Nodes are inserted sorted
    by id and edges sorted by (src, dst, kind), so the same input always
    produces the same rows. The optional files list records how many files
    were scanned; without it the file count falls back to the distinct
    files referenced by the nodes.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE nodes ("
            "id TEXT PRIMARY KEY, kind TEXT, name TEXT, "
            "qualified_name TEXT, file TEXT, line INTEGER, extra TEXT)"
        )
        conn.execute(
            "CREATE TABLE edges ("
            "src TEXT, dst TEXT, kind TEXT, extra TEXT, "
            "PRIMARY KEY (src, dst, kind, extra))"
        )
        conn.execute(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)"
        )
        conn.execute(
            "CREATE VIRTUAL TABLE node_fts USING fts5("
            "name, qualified_name, file, "
            "content='nodes', content_rowid='rowid')"
        )
        sorted_nodes = sorted(nodes, key=lambda n: n["id"])
        for node in sorted_nodes:
            conn.execute(
                "INSERT INTO nodes "
                "(id, kind, name, qualified_name, file, line, extra) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    node["id"],
                    node["kind"],
                    node["name"],
                    node["qualified_name"],
                    node["file"],
                    node["line"],
                    json.dumps(node.get("extra") or {}, sort_keys=True),
                ),
            )
        for node in sorted_nodes:
            conn.execute(
                "INSERT INTO node_fts (rowid, name, qualified_name, file) "
                "SELECT rowid, name, qualified_name, file FROM nodes "
                "WHERE id = ?",
                (node["id"],),
            )
        unique_edges = {}
        for edge in edges:
            key = (edge["src"], edge["dst"], edge["kind"],
                   json.dumps(edge.get("extra") or {}, sort_keys=True))
            unique_edges[key] = edge
        sorted_edges = sorted(
            unique_edges.values(),
            key=lambda e: (e["src"], e["dst"], e["kind"],
                           json.dumps(e.get("extra") or {},
                                      sort_keys=True)),
        )
        for edge in sorted_edges:
            conn.execute(
                "INSERT INTO edges (src, dst, kind, extra) "
                "VALUES (?, ?, ?, ?)",
                (
                    edge["src"],
                    edge["dst"],
                    edge["kind"],
                    json.dumps(edge.get("extra") or {}, sort_keys=True),
                ),
            )
        if files is not None:
            file_count = len(files)
        else:
            file_count = len({n["file"] for n in nodes})
        counts = {key: 0 for key in META_KEYS}
        counts["files"] = file_count
        counts["nodes"] = len(nodes)
        counts["edges"] = len(sorted_edges)
        for node in nodes:
            meta_key = _KIND_TO_META.get(node["kind"])
            if meta_key is not None:
                counts[meta_key] += 1
        for key in META_KEYS:
            conn.execute(
                "INSERT INTO meta (key, value) VALUES (?, ?)",
                (key, str(counts[key])),
            )
        conn.commit()
    finally:
        conn.close()
    return db_path


def open_db(db_path: Path) -> sqlite3.Connection:
    """Open an existing graph database for reading."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def _node_to_dict(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "name": row["name"],
        "qualified_name": row["qualified_name"],
        "file": row["file"],
        "line": row["line"],
        "extra": json.loads(row["extra"]) if row["extra"] else {},
    }


def _edge_to_dict(row: sqlite3.Row) -> dict:
    return {
        "src": row["src"],
        "dst": row["dst"],
        "kind": row["kind"],
        "extra": json.loads(row["extra"]) if row["extra"] else {},
    }


def get_nodes(conn: sqlite3.Connection, kind: str | None = None) -> list[dict]:
    """Return all nodes, optionally filtered by kind, as plain dicts."""
    if kind is None:
        rows = conn.execute(
            "SELECT * FROM nodes ORDER BY qualified_name"
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM nodes WHERE kind = ? ORDER BY qualified_name",
            (kind,),
        ).fetchall()
    return [_node_to_dict(row) for row in rows]


def get_edges(conn: sqlite3.Connection, kind: str | None = None,
              src: str | None = None, dst: str | None = None) -> list[dict]:
    """Return edges, optionally filtered by kind, src, or dst."""
    clauses = []
    params: list = []
    if kind is not None:
        clauses.append("kind = ?")
        params.append(kind)
    if src is not None:
        clauses.append("src = ?")
        params.append(src)
    if dst is not None:
        clauses.append("dst = ?")
        params.append(dst)
    sql = "SELECT * FROM edges"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY src, dst, kind"
    rows = conn.execute(sql, params).fetchall()
    return [_edge_to_dict(row) for row in rows]


def node_by_id(conn: sqlite3.Connection, node_id: str) -> dict | None:
    """Return the node with the given id, or None."""
    row = conn.execute(
        "SELECT * FROM nodes WHERE id = ?", (node_id,)
    ).fetchone()
    return _node_to_dict(row) if row is not None else None


def node_by_qn(conn: sqlite3.Connection, qualified_name: str) -> dict | None:
    """Return the node with the given qualified name, or None."""
    row = conn.execute(
        "SELECT * FROM nodes WHERE qualified_name = ?",
        (qualified_name,),
    ).fetchone()
    return _node_to_dict(row) if row is not None else None
