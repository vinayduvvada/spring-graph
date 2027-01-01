"""Command line interface for spring-graph.

Every data command reads the SQLite graph built by `scan` and prints
either human readable output or JSON with --json. The mcp and install
commands delegate to modules owned by other builders, imported lazily
so the rest of the CLI keeps working without them.
"""

import argparse
import inspect
import os
import json
import shutil
import signal
import sys
import tempfile
from importlib.resources import files
from pathlib import Path

from spring_graph.graph import build_db, discover_db, open_db
from spring_graph.query import (
    ask,
    find_table_users,
    graph_stats,
    list_beans,
    list_derived_queries,
    list_endpoints,
    list_entities,
    list_jobs,
    list_migrations,
    search_graph,
    security_rules,
    trace_endpoint,
)

VERSION = "0.4.0"


def _default_db() -> Path:
    return Path.cwd() / ".springgraph" / "springgraph.db"


def _explicit_db(args: argparse.Namespace) -> Path | None:
    """Return the database named by --db or SPRING_GRAPH_DB, if any."""
    db = getattr(args, "db", None) or getattr(args, "global_db", None) \
        or os.environ.get("SPRING_GRAPH_DB")
    return Path(db) if db else None


def _resolve_db(args: argparse.Namespace) -> Path:
    explicit = _explicit_db(args)
    if explicit is not None:
        return explicit
    discovered, _searched = discover_db()
    return discovered if discovered is not None else _default_db()


def _require_db(db_path: Path, args: argparse.Namespace | None = None):
    """Open the database, or print the scan-first error and return None.

    When no database was named explicitly, the error lists every
    location auto-discovery searched, including ambiguous child scan
    roots, so the fix is obvious: scan, cd, or pass --db.
    """
    if not db_path.exists():
        if args is not None and _explicit_db(args) is None:
            _found, searched = discover_db()
            ambiguous = [str(path) for path in searched if path.is_file()]
            print("error: no graph database found. Searched:",
                  file=sys.stderr)
            for path in searched:
                print(f"  {path}", file=sys.stderr)
            if ambiguous:
                print("More than one child scan root has a database; "
                      "pass --db with one of:", file=sys.stderr)
                for path in ambiguous:
                    print(f"  {path}", file=sys.stderr)
            print("Run `spring-graph scan <path>` first to build one, "
                  "or pass --db <path>.", file=sys.stderr)
        else:
            print(
                f"error: no graph database found at {db_path}. "
                "Run `spring-graph scan <path>` first to build one.",
                file=sys.stderr,
            )
        return None
    return open_db(db_path)


def _emit(data, args: argparse.Namespace) -> int:
    """Print structured data as JSON when --json was given."""
    if getattr(args, "json", False):
        print(json.dumps(data, indent=2, default=str))
        return 0
    return -1


def _cmd_scan(args: argparse.Namespace) -> int:
    try:
        from spring_graph.spring_extract import scan_repository
    except ImportError:
        print(
            "error: the scanner module spring_graph.spring_extract "
            "is not available yet.",
            file=sys.stderr,
        )
        return 1
    root = Path(args.path)
    if not root.exists():
        print(f"error: path does not exist: {root}", file=sys.stderr)
        return 1
    result = scan_repository(root)
    explicit = _explicit_db(args)
    db_path = explicit if explicit is not None else \
        root / ".springgraph" / "springgraph.db"
    build_db(db_path, result.get("nodes", []), result.get("edges", []),
             files=result.get("files"))
    conn = open_db(db_path)
    try:
        stats = graph_stats(conn)
    finally:
        conn.close()
    print(f"Scanned {stats['files']} files.")
    print(f"Graph written to {db_path}")
    print(f"Nodes: {stats['nodes']}, edges: {stats['edges']}")
    print(f"Endpoints: {stats['endpoints']}, entities: {stats['entities']}, "
          f"tables: {stats['tables']}, beans: {stats['beans']}")
    print(f"Security rules: {stats['security_rules']}, "
          f"migrations: {stats['migrations']}, "
          f"derived queries: {stats.get('derived_queries', 0)}, "
          f"jobs: {stats.get('jobs', 0)}")
    return 0


_DEMO_NEXT_STEPS = [
    "pipx install spring-graph  (or: uvx spring-graph demo)",
    "cd your-spring-boot-app && spring-graph scan .",
    "spring-graph ask \"which endpoints touch table orders\"",
    "claude mcp add spring-graph -- spring-graph mcp",
]


def _demo_data() -> dict:
    """Scan the bundled demo app in a temp dir and collect sample answers.

    The demo app ships inside the package, so this needs no setup, no
    network, and no real repository. Everything happens in a temporary
    directory that is removed when the demo finishes.
    """
    from spring_graph.spring_extract import scan_repository

    source = files("spring_graph") / "demo_app"
    with tempfile.TemporaryDirectory(prefix="spring-graph-demo-") as tmp:
        root = Path(tmp) / "demo-app"
        shutil.copytree(str(source), root)
        result = scan_repository(root)
        db_path = Path(tmp) / "springgraph.db"
        build_db(db_path, result.get("nodes", []), result.get("edges", []),
                 files=result.get("files"))
        conn = open_db(db_path)
        try:
            return {
                "demo": "bookstore",
                "stats": graph_stats(conn),
                "trace": trace_endpoint(conn, "GET", "/api/orders"),
                "security_rules": security_rules(conn),
                "ask": ask(conn, "which endpoints touch table orders"),
                "next_steps": _DEMO_NEXT_STEPS,
            }
        finally:
            conn.close()


def _cmd_demo(args: argparse.Namespace) -> int:
    try:
        data = _demo_data()
    except Exception as exc:  # noqa: BLE001 - first run should not traceback
        print(f"error: demo failed: {exc}", file=sys.stderr)
        return 1
    if _emit(data, args) == 0:
        return 0
    stats = data["stats"]
    print("spring-graph demo")
    print("A tiny bookstore app, scanned live. No setup, no network, "
          "no LLM calls.")
    print()
    print(f"Scanned {stats['files']} files.")
    print(f"Nodes: {stats['nodes']}, edges: {stats['edges']}")
    print(f"Endpoints: {stats['endpoints']}, entities: {stats['entities']}, "
          f"tables: {stats['tables']}, beans: {stats['beans']}")
    print(f"Security rules: {stats['security_rules']}, "
          f"migrations: {stats['migrations']}")
    print()
    print("It is 2 a.m. and orders are failing. Which table does this "
          "endpoint touch?")
    print("$ spring-graph trace GET /api/orders")
    for step in data["trace"]["path"]:
        print(step)
    if data["trace"]["tables"]:
        print("Tables: " + ", ".join(data["trace"]["tables"]))
    print()
    print("And which endpoints are public?")
    print("$ spring-graph security")
    for rule in data["security_rules"]:
        methods = ", ".join(rule.get("methods") or ["*"])
        line = (f"{methods} {rule['pattern']} -> {rule['action']}"
                + (" (public)" if rule["public"] else ""))
        if rule.get("condition"):
            line += f" [{rule['condition']}]"
        print(line)
        for endpoint in rule["endpoints"]:
            print(f"  {endpoint['http_method']} {endpoint['path']}")
    print()
    print("Ask in plain language:")
    print("$ spring-graph ask \"which endpoints touch table orders\"")
    print(data["ask"]["answer"])
    print()
    print("Try it on your own Spring Boot app:")
    for step in data["next_steps"]:
        print(f"  {step}")
    return 0


def _cmd_endpoints(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        endpoints = list_endpoints(conn, table=args.table)
        if _emit(endpoints, args) == 0:
            return 0
        if not endpoints:
            print("No endpoints found.")
            return 0
        for endpoint in endpoints:
            class_name = (endpoint["class"] or "").rsplit(".", 1)[-1]
            line = (f"{endpoint['http_method']} {endpoint['path']} -> "
                    f"{class_name}.{endpoint['method']}")
            if endpoint.get("pre_authorize"):
                line += f" [{endpoint['pre_authorize']}]"
            print(line)
        return 0
    finally:
        conn.close()


def _cmd_trace(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        result = trace_endpoint(conn, args.method, args.path)
        if result["endpoint"] is None:
            print(
                f"error: no endpoint found for {args.method.upper()} "
                f"{args.path}.",
                file=sys.stderr,
            )
            return 1
        if _emit(result, args) == 0:
            return 0
        for step in result["path"]:
            print(step)
        if result["tables"]:
            print("Tables: " + ", ".join(result["tables"]))
        else:
            print("Tables: none")
        return 0
    finally:
        conn.close()


def _cmd_table(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        users = find_table_users(conn, args.name)
        if _emit(users, args) == 0:
            return 0
        if not users:
            print(f"No endpoints touch table {args.name}.")
            return 0
        for entry in users:
            endpoint = entry["endpoint"]
            print(f"{endpoint['http_method']} {endpoint['path']} "
                  f"via {', '.join(entry['via'])}")
        return 0
    finally:
        conn.close()


def _cmd_beans(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        beans = list_beans(conn, name=args.name)
        if _emit(beans, args) == 0:
            return 0
        if not beans:
            print("No beans found.")
            return 0
        for bean in beans:
            print(f"{bean['name']} ({bean.get('type')}) "
                  f"defined in {bean.get('config_class')}")
        return 0
    finally:
        conn.close()


def _cmd_entities(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        entities = list_entities(conn)
        if _emit(entities, args) == 0:
            return 0
        if not entities:
            print("No entities found.")
            return 0
        for entity in entities:
            print(f"{entity['name']} -> {entity.get('table')}")
        return 0
    finally:
        conn.close()


def _cmd_security(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        rules = security_rules(conn)
        if _emit(rules, args) == 0:
            return 0
        if not rules:
            print("No security rules found.")
            return 0
        for rule in rules:
            methods = ", ".join(rule.get("methods") or ["*"])
            line = (f"{methods} {rule['pattern']} -> {rule['action']}"
                    + (" (public)" if rule["public"] else ""))
            if rule.get("condition"):
                line += f" [{rule['condition']}]"
            print(line)
            for endpoint in rule["endpoints"]:
                print(f"  {endpoint['http_method']} {endpoint['path']}")
        return 0
    finally:
        conn.close()


def _cmd_migrations(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        migrations = list_migrations(conn)
        if _emit(migrations, args) == 0:
            return 0
        if not migrations:
            print("No migrations found.")
            return 0
        for migration in migrations:
            parts = []
            if migration.get("creates"):
                parts.append("creates " + ", ".join(migration["creates"]))
            if migration.get("alters"):
                parts.append("alters " + ", ".join(migration["alters"]))
            if migration.get("drops"):
                parts.append("drops " + ", ".join(migration["drops"]))
            print(f"{migration['name']}: " + "; ".join(parts))
        return 0
    finally:
        conn.close()


def _cmd_derived_queries(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        queries = list_derived_queries(conn, repository=args.repository,
                                       table=args.table)
        if _emit(queries, args) == 0:
            return 0
        if not queries:
            print("No derived queries found.")
            return 0
        for item in queries:
            repository = item.get("repository_name") or "Repository"
            print(f"{repository}.{item['name']}")
            print(f"  {item.get('description')}")
            if item.get("parameter_mismatch"):
                print("  warning: parameter count does not match the "
                      "conditions in the method name")
            if item.get("file"):
                print(f"  {item['file']}:{item['line']}")
        return 0
    finally:
        conn.close()


_JOB_KIND_LABELS = {
    "scheduled": "scheduled",
    "listener": "event listener",
    "transactional_listener": "transactional event listener",
    "kafka_listener": "Kafka listener",
}


def _cmd_jobs(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        jobs = list_jobs(conn, kind=args.kind, topic=args.topic,
                         event=args.event)
        if _emit(jobs, args) == 0:
            return 0
        if not jobs:
            print("No jobs or listeners found.")
            return 0
        for job in jobs:
            label = _JOB_KIND_LABELS.get(job.get("kind"), job.get("kind"))
            print(f"{job.get('class_name')}.{job['name']} [{label}]")
            if job.get("description"):
                print(f"  {job['description']}")
            if job.get("file"):
                print(f"  {job['file']}:{job['line']}")
        return 0
    finally:
        conn.close()


def _cmd_stats(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        stats = graph_stats(conn)
        if _emit(stats, args) == 0:
            return 0
        for key in ("files", "nodes", "edges", "endpoints", "entities",
                    "tables", "beans", "security_rules", "migrations",
                    "derived_queries", "jobs"):
            print(f"{key}: {stats.get(key, 0)}")
        return 0
    finally:
        conn.close()


def _cmd_search(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        results = search_graph(conn, args.text)
        if _emit(results, args) == 0:
            return 0
        if not results:
            print(f"No matches for {args.text!r}.")
            return 0
        for node in results:
            print(f"{node['kind']} {node['name']} "
                  f"({node['qualified_name']}) "
                  f"{node['file']}:{node['line']}")
        return 0
    finally:
        conn.close()


def _cmd_ask(args: argparse.Namespace) -> int:
    conn = _require_db(_resolve_db(args), args)
    if conn is None:
        return 1
    try:
        result = ask(conn, args.question)
        if _emit(result, args) == 0:
            return 0
        print(result["answer"])
        print(f"Equivalent command: {result['command']}")
        return 0
    finally:
        conn.close()


def _cmd_ui(args: argparse.Namespace) -> int:
    from spring_graph.ui import export_ui

    db_path = _resolve_db(args)
    conn = _require_db(db_path, args)
    if conn is None:
        return 1
    try:
        out = Path(args.out) if args.out else \
            db_path.parent / "spring-graph.html"
        report = export_ui(conn, out)
    except OSError as exc:
        print(f"error: could not write UI file: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"UI written to {report['path']}")
    print(f"Nodes: {report['nodes']}, edges: {report['edges']}, "
          f"layers: {report['layers']}")
    print("Open the file in a browser. It works offline.")
    if args.open:
        import webbrowser

        webbrowser.open(Path(report["path"]).resolve().as_uri())
    return 0


def _cmd_mcp(args: argparse.Namespace) -> int:
    try:
        from spring_graph.mcp_server import run
    except ImportError:
        print(
            "error: the MCP server module spring_graph.mcp_server "
            "is not available yet.",
            file=sys.stderr,
        )
        return 1
    # Pin only a named or discovered database. With neither, leave the
    # server unpinned so each tool call auto-discovers, which also
    # picks up a scan that happens after the server starts.
    db_path = _explicit_db(args)
    if db_path is None:
        db_path, _searched = discover_db()
    try:
        params = inspect.signature(run).parameters
    except (TypeError, ValueError):
        params = {}
    if "db" in params:
        outcome = run(db=db_path)
    elif "db_path" in params:
        outcome = run(db_path=db_path)
    else:
        outcome = run()
    if inspect.isawaitable(outcome):
        import asyncio

        outcome = asyncio.run(outcome)
    if isinstance(outcome, int):
        return outcome
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    try:
        from spring_graph.skill import install_skill
    except ImportError:
        print(
            "error: the skill module spring_graph.skill "
            "is not available yet.",
            file=sys.stderr,
        )
        return 1
    report = install_skill()
    if isinstance(report, dict):
        print(json.dumps(report, indent=2, default=str))
    else:
        print(report)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser for the spring-graph CLI."""
    parser = argparse.ArgumentParser(
        prog="spring-graph",
        description="Query a Spring Boot codebase as a knowledge graph.",
    )
    parser.add_argument(
        "--version", action="version", version=f"spring-graph {VERSION}"
    )
    parser.add_argument(
        "--db", dest="global_db", default=None,
        help="path to the graph database (default: .springgraph/springgraph.db)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="scan a repository and build the graph")
    scan.add_argument("path", help="path to the repository to scan")
    scan.add_argument("--db", default=None, help="path to the graph database")
    scan.set_defaults(func=_cmd_scan)

    demo = sub.add_parser(
        "demo", help="run a zero-setup demo on a bundled sample app")
    demo.add_argument("--json", action="store_true",
                      help="print JSON instead of human readable output")
    demo.set_defaults(func=_cmd_demo)

    endpoints = sub.add_parser("endpoints", help="list endpoints")
    endpoints.add_argument("--table", default=None,
                           help="only endpoints touching this table")
    endpoints.add_argument("--db", default=None,
                           help="path to the graph database")
    endpoints.add_argument("--json", action="store_true",
                           help="print JSON instead of human readable output")
    endpoints.set_defaults(func=_cmd_endpoints)

    trace = sub.add_parser("trace", help="trace an endpoint to its tables")
    trace.add_argument("method", help="HTTP method, e.g. GET")
    trace.add_argument("path", help="endpoint path, e.g. /api/orders")
    trace.add_argument("--db", default=None, help="path to the graph database")
    trace.add_argument("--json", action="store_true",
                       help="print JSON instead of human readable output")
    trace.set_defaults(func=_cmd_trace)

    table = sub.add_parser("table", help="list endpoints touching a table")
    table.add_argument("name", help="table name")
    table.add_argument("--db", default=None, help="path to the graph database")
    table.add_argument("--json", action="store_true",
                       help="print JSON instead of human readable output")
    table.set_defaults(func=_cmd_table)

    beans = sub.add_parser("beans", help="list beans")
    beans.add_argument("--name", default=None, help="filter by bean name")
    beans.add_argument("--db", default=None, help="path to the graph database")
    beans.add_argument("--json", action="store_true",
                       help="print JSON instead of human readable output")
    beans.set_defaults(func=_cmd_beans)

    entities = sub.add_parser("entities", help="list entities")
    entities.add_argument("--db", default=None,
                          help="path to the graph database")
    entities.add_argument("--json", action="store_true",
                          help="print JSON instead of human readable output")
    entities.set_defaults(func=_cmd_entities)

    security = sub.add_parser("security", help="list security rules")
    security.add_argument("--db", default=None,
                          help="path to the graph database")
    security.add_argument("--json", action="store_true",
                          help="print JSON instead of human readable output")
    security.set_defaults(func=_cmd_security)

    migrations = sub.add_parser("migrations", help="list migrations")
    migrations.add_argument("--db", default=None,
                           help="path to the graph database")
    migrations.add_argument("--json", action="store_true",
                           help="print JSON instead of human readable output")
    migrations.set_defaults(func=_cmd_migrations)

    derived = sub.add_parser(
        "derived-queries",
        help="list Spring Data derived queries and the columns they touch")
    derived.add_argument("--repository", default=None,
                         help="only queries declared in this repository")
    derived.add_argument("--table", default=None,
                         help="only queries touching this table")
    derived.add_argument("--db", default=None,
                         help="path to the graph database")
    derived.add_argument("--json", action="store_true",
                         help="print JSON instead of human readable output")
    derived.set_defaults(func=_cmd_derived_queries)

    jobs = sub.add_parser(
        "jobs",
        help="list scheduled jobs and event or Kafka listeners")
    jobs.add_argument(
        "--kind", default=None,
        help="only this kind: scheduled, event, transactional, or kafka")
    jobs.add_argument("--topic", default=None,
                      help="only Kafka listeners consuming this topic")
    jobs.add_argument("--event", default=None,
                      help="only listeners for this event type")
    jobs.add_argument("--db", default=None,
                      help="path to the graph database")
    jobs.add_argument("--json", action="store_true",
                      help="print JSON instead of human readable output")
    jobs.set_defaults(func=_cmd_jobs)

    stats = sub.add_parser("stats", help="show graph statistics")
    stats.add_argument("--db", default=None, help="path to the graph database")
    stats.add_argument("--json", action="store_true",
                       help="print JSON instead of human readable output")
    stats.set_defaults(func=_cmd_stats)

    search = sub.add_parser("search", help="full-text search the graph")
    search.add_argument("text", help="search text")
    search.add_argument("--db", default=None, help="path to the graph database")
    search.add_argument("--json", action="store_true",
                        help="print JSON instead of human readable output")
    search.set_defaults(func=_cmd_search)

    ask_cmd = sub.add_parser("ask", help="ask a question in plain language")
    ask_cmd.add_argument("question", help="the question to answer")
    ask_cmd.add_argument("--db", default=None,
                         help="path to the graph database")
    ask_cmd.add_argument("--json", action="store_true",
                         help="print JSON instead of human readable output")
    ask_cmd.set_defaults(func=_cmd_ask)

    ui = sub.add_parser(
        "ui", help="export an interactive offline HTML graph viewer")
    ui.add_argument("--db", default=None, help="path to the graph database")
    ui.add_argument("--out", default=None,
                    help="output HTML file (default: next to the database)")
    ui.add_argument("--open", action="store_true",
                    help="open the exported file in a browser")
    ui.set_defaults(func=_cmd_ui)

    mcp = sub.add_parser("mcp", help="start the MCP server")
    mcp.add_argument("--db", default=None, help="path to the graph database")
    mcp.set_defaults(func=_cmd_mcp)

    install = sub.add_parser("install", help="install the agent skill")
    install.set_defaults(func=_cmd_install)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point for the spring-graph command."""
    try:
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    except (AttributeError, ValueError, OSError):
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)
