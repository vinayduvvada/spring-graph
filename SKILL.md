---
name: spring-graph
description: Answer factual questions about a Spring Boot codebase by querying a deterministic, local knowledge graph built from its source. Use when the user asks what an endpoint does, which tables code touches, who uses a bean, whether an endpoint is public, what a Spring Data derived query method reads, what runs on a schedule, what listens for an event, or who consumes a Kafka topic.
---

# spring-graph

spring-graph turns a Spring Boot codebase into a queryable knowledge graph
that lives in a local SQLite database. It scans Java source, configuration,
and Flyway migrations, and records endpoints, methods, repositories,
entities, tables, beans, security rules, derived queries, scheduled
jobs, event and Kafka listeners, topics, and migrations as nodes and edges.

## When to use it

Use spring-graph whenever a question about a Spring Boot codebase can only
be answered from the code itself. Examples: which endpoints touch a table,
what a single endpoint does end to end, who injects a bean, whether an
endpoint is public, how the schema evolved. Do not use it for questions
about runtime behavior, live traffic, or production data. It describes the
code as written, not the system as running.

## Workflow

1. Scan first. Run `spring-graph scan <path-to-repo>` to build the graph
   database. The default location is `<repo>/.springgraph/springgraph.db`.
   If a query fails because no database exists, scan first and then retry.
2. Query the graph. Answer only from what the tools return. Never guess
   a handler, a table, or a security rule from a name or from memory.
3. Chain tools. Start broad (list or search), then narrow (trace or find),
   then confirm (security rules). Say which tool each fact came from when
   the user asks how you know.
4. Re-scan after the code changes. The graph is a snapshot. If the user
   edited the code since the last scan, scan again before answering.

## Question to tool mapping

| Question | Tool |
| --- | --- |
| What endpoints does the app expose? | `list_endpoints` |
| What endpoints touch table X? | `list_endpoints` with `table` set to X |
| Which tables does endpoint METHOD PATH touch? | `trace_endpoint` |
| Which code reads or writes table X? | `find_table_users` |
| What beans exist? | `list_beans` |
| Who injects bean X? | `find_bean_injectors` |
| Which classes map to which tables? | `list_entities` |
| Is endpoint METHOD PATH public, and which role does it need? | `security_rules` plus `trace_endpoint` |
| What does derived query method X read, and which columns does it touch? | `list_derived_queries` |
| Which derived queries touch table X? | `list_derived_queries` with `table` set to X |
| What scheduled jobs exist? | `list_jobs` with `kind` set to `scheduled` |
| Who listens for event X? | `list_jobs` with `event` set to X |
| Who consumes Kafka topic X? | `list_jobs` with `topic` set to X |
| Which migrations created the schema? | `list_migrations` |
| Where is class, method, or bean X? | `search_graph` |
| How big is this codebase, and what is in it? | `graph_stats` |
| Show me the graph visually | Run `spring-graph ui --open` in a terminal; it exports one offline HTML viewer |

## Worked example

The demo app is a small bookstore: `com.example.bookstore`. It has
Customer, Order, OrderItem, and Product entities, an OrderService, an
OrderController, and one Flyway migration that creates the customers,
products, orders, and order_items tables.

Scan it:

```text
spring-graph scan tests/fixtures/demo-app
```

Trace what GET /api/orders touches:

```text
trace_endpoint(method="GET", path="/api/orders")
```

The trace goes from OrderController.listOrders through
OrderService.findAll and OrderRepository.findAll to the orders table. The
endpoint reads orders and nothing else. It does not write.

Check whether it is public:

```text
security_rules()
```

The rules are: `/api/public/**` is permitAll, POST `/api/orders/**`
needs role ADMIN, and every other request must be authenticated. GET
/api/orders matches none of the first two rules, so it falls through to
the authenticated fallback. It is not public. POST /api/orders needs the
ADMIN role, both in the security configuration and in the
`@PreAuthorize("hasRole('ADMIN')")` annotation on the handler.

## Install

Install the skill into the agent skill directories:

```text
spring-graph install
```

That copies this file to `.claude/skills/spring-graph/SKILL.md`,
`.cursor/skills/spring-graph/SKILL.md`,
`.codex/skills/spring-graph/SKILL.md`, and
`.gemini/skills/spring-graph/SKILL.md` under your home directory.

Add the MCP server to your agent configuration:

```json
{
  "mcpServers": {
    "spring-graph": {
      "command": "spring-graph",
      "args": ["mcp"]
    }
  }
}
```

Or with the Claude Code CLI:

```text
claude mcp add spring-graph -- spring-graph mcp
```

The server reads the database from the `SPRING_GRAPH_DB` environment
variable when set, and otherwise auto-discovers
`.springgraph/springgraph.db` from the current directory, a parent
directory, or a single scanned subfolder. Point it at the database of
the repo you are asking about, or pass the `db` argument to a tool call.

## How it works

spring-graph is deterministic and runs locally. It parses source code and
records facts. It makes no LLM calls, calls no remote service, and uses
no vector store. The agent does the language understanding: it turns the
user's question into tool calls and turns the tool results into an answer.
The MCP tools only return facts from the graph, so every claim in an
answer can be traced back to a node or an edge in the database.
