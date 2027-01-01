"""MCP server for spring-graph.

Exposes the query functions over the Model Context Protocol so an agent
can ask factual questions about a scanned Spring Boot codebase. Every tool
reads a graph database built by ``spring-graph scan`` and returns plain
JSON data. The server makes no LLM calls and performs no inference.
"""

import os
import sqlite3
from pathlib import Path

from spring_graph import __version__

try:
    from mcp.server.fastmcp import FastMCP
except ImportError:  # pragma: no cover - SDK renamed FastMCP in its 2.x line
    from mcp.server.mcpserver import MCPServer as FastMCP

DEFAULT_DB_NAME = "springgraph.db"
ENV_DB = "SPRING_GRAPH_DB"

try:
    mcp = FastMCP(
        "spring-graph",
        title="spring-graph",
        description=(
            "Deterministic Spring Boot codebase graph: endpoints, beans, "
            "entities, tables, and security rules, queryable by agents."
        ),
        website_url="https://github.com/vinayduvvada/spring-graph",
        version=__version__,
    )
except TypeError:  # mcp 1.x FastMCP takes no version or metadata arguments
    mcp = FastMCP("spring-graph")


def resolve_db_path(db: str | None = None) -> Path:
    """Resolve the graph database path.

    Order: explicit argument, SPRING_GRAPH_DB, auto-discovery (the
    current directory, its parents, then a single child scan root),
    and finally the current directory default so the error message
    names the expected location.
    """
    if db:
        return Path(db)
    env_db = os.environ.get(ENV_DB)
    if env_db:
        return Path(env_db)
    from spring_graph.graph import discover_db

    discovered, _searched = discover_db()
    if discovered is not None:
        return discovered
    return Path.cwd() / ".springgraph" / DEFAULT_DB_NAME


def open_db(db: str | None = None) -> sqlite3.Connection:
    """Open the graph database read-only, or raise a clear error if missing."""
    path = resolve_db_path(db)
    if not path.is_file():
        message = (
            f"No spring-graph database found at {path}. "
            "Run `spring-graph scan <path>` first to build one."
        )
        if not db and not os.environ.get(ENV_DB):
            from spring_graph.graph import discover_db

            _found, searched = discover_db()
            message += " Searched: " + ", ".join(
                str(item) for item in searched) + "."
        raise FileNotFoundError(message)
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_query():
    """Import the query module lazily so this module imports without it."""
    from spring_graph import query

    return query


def _call(db, func_name, *args, **kwargs):
    """Open the db, run one query function, close the connection."""
    query = _load_query()
    func = getattr(query, func_name)
    conn = open_db(db)
    try:
        return func(conn, *args, **kwargs)
    finally:
        conn.close()


@mcp.tool(
    name="list_endpoints",
    description=(
        "List the HTTP endpoints in the scanned codebase, each with its "
        "method, path, handler, and file. Pass table to keep only the "
        "endpoints that touch that database table. Use this first when "
        "the question is about what the API exposes."
    ),
)
def list_endpoints_tool(db: str | None = None, table: str | None = None) -> list:
    """List HTTP endpoints, optionally filtered to one database table."""
    return _call(db, "list_endpoints", table)


@mcp.tool(
    name="trace_endpoint",
    description=(
        "Trace one HTTP endpoint from its controller method through the "
        "service and repository layers to the database tables it touches. "
        "Give method (for example GET) and path (for example /api/orders). "
        "Prefer this over list_endpoints when the question names one "
        "endpoint and asks what it does or which tables it reads or writes."
    ),
)
def trace_endpoint_tool(
    db: str | None = None, method: str = "GET", path: str = ""
) -> dict:
    """Trace a single endpoint to the tables it touches."""
    return _call(db, "trace_endpoint", method, path)


@mcp.tool(
    name="find_table_users",
    description=(
        "Find everything that uses one database table: the endpoints, "
        "methods, and repositories that read or write it. Give the table "
        "name, for example orders. Prefer this when the question starts "
        "from a table and asks who touches it, which is the reverse of "
        "trace_endpoint."
    ),
)
def find_table_users_tool(db: str | None = None, table: str = "") -> list:
    """Find the code that reads or writes one database table."""
    return _call(db, "find_table_users", table)


@mcp.tool(
    name="list_beans",
    description=(
        "List the Spring beans in the scanned codebase, each with its name, "
        "type, and defining class or method. Pass name to filter to beans "
        "whose name contains that text. Use this to see what the "
        "application context provides before asking who injects a bean."
    ),
)
def list_beans_tool(db: str | None = None, name: str | None = None) -> list:
    """List Spring beans, optionally filtered by name."""
    return _call(db, "list_beans", name)


@mcp.tool(
    name="find_bean_injectors",
    description=(
        "Find the classes that inject one Spring bean, by constructor or "
        "field injection. Give the bean name, for example objectMapper. "
        "Prefer this over list_beans when the question asks who depends "
        "on a bean or what breaks if the bean changes."
    ),
)
def find_bean_injectors_tool(db: str | None = None, bean: str = "") -> list:
    """Find the classes that inject one Spring bean."""
    return _call(db, "find_bean_injectors", bean)


@mcp.tool(
    name="list_entities",
    description=(
        "List the JPA entities in the scanned codebase, each with its "
        "class and the database table it maps to. Use this when the "
        "question is about the domain model or which classes map to "
        "which tables."
    ),
)
def list_entities_tool(db: str | None = None) -> list:
    """List JPA entities and the tables they map to."""
    return _call(db, "list_entities")


@mcp.tool(
    name="security_rules",
    description=(
        "List the HTTP security rules in the scanned codebase: which URL "
        "patterns are public, which need a role, and the fallback rule. "
        "Rules that only apply under a condition, such as a Spring "
        "profile, carry that condition. "
        "Use this, together with trace_endpoint, when the question asks "
        "whether an endpoint is public or which role it requires."
    ),
)
def security_rules_tool(db: str | None = None) -> list:
    """List the HTTP security rules from the security configuration."""
    return _call(db, "security_rules")


@mcp.tool(
    name="list_derived_queries",
    description=(
        "List the Spring Data derived queries in the scanned codebase: "
        "repository methods like findByEmailAndStatus, parsed into the "
        "conditions, entity fields, and table columns they touch, with "
        "sort order and limits. Pass repository to filter to one "
        "repository, or table to keep only queries touching that table. "
        "Use this when the question is about what a repository method "
        "queries or which columns a derived query reads."
    ),
)
def list_derived_queries_tool(
    db: str | None = None, repository: str | None = None,
    table: str | None = None,
) -> list:
    """List Spring Data derived queries and the columns they touch."""
    return _call(db, "list_derived_queries", repository, table)


@mcp.tool(
    name="list_jobs",
    description=(
        "List the scheduled jobs and listeners in the scanned "
        "codebase: @Scheduled methods with their cron or rate, "
        "@EventListener and @TransactionalEventListener methods with "
        "the event type they handle, and @KafkaListener consumers "
        "with their topics and consumer group. Pass kind (scheduled, "
        "event, transactional, or kafka) to keep one kind, topic to "
        "keep Kafka listeners consuming that topic, or event to keep "
        "listeners for that event type. Use this when the question is "
        "about what runs on a schedule, what reacts to an event, or "
        "who consumes a Kafka topic."
    ),
)
def list_jobs_tool(
    db: str | None = None, kind: str | None = None,
    topic: str | None = None, event: str | None = None,
) -> list:
    """List scheduled jobs and event or Kafka listeners."""
    return _call(db, "list_jobs", kind, topic, event)


@mcp.tool(
    name="list_migrations",
    description=(
        "List the database migrations in the scanned codebase, in version "
        "order, each with its version and description. Use this when the "
        "question is about how the schema evolved or which migration "
        "created a table."
    ),
)
def list_migrations_tool(db: str | None = None) -> list:
    """List database migrations in version order."""
    return _call(db, "list_migrations")


@mcp.tool(
    name="search_graph",
    description=(
        "Full-text search over the graph: class names, method names, "
        "endpoint paths, table names, and bean names. Give a short search "
        "query, for example OrderService. Prefer this for open-ended "
        "lookup questions; use the specific tools above once the search "
        "has identified the exact endpoint, table, or bean."
    ),
)
def search_graph_tool(db: str | None = None, query: str = "") -> list:
    """Full-text search over names in the graph."""
    return _call(db, "search_graph", query)


@mcp.tool(
    name="graph_stats",
    description=(
        "Return an overview of the scanned codebase: counts of endpoints, "
        "entities, beans, tables, and other node kinds, plus total nodes "
        "and edges. Use this first when the question asks for a general "
        "overview or how big the codebase is."
    ),
)
def graph_stats_tool(db: str | None = None) -> dict:
    """Return overview counts for the scanned codebase."""
    return _call(db, "graph_stats")


def run(db: str | Path | None = None) -> None:
    """Run the MCP server on stdio, optionally pinning the database path."""
    if db is not None:
        os.environ[ENV_DB] = str(db)
    mcp.run()


if __name__ == "__main__":
    run()
