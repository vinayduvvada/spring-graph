<!-- mcp-name: io.github.vinayduvvada/spring-graph -->

# spring-graph

[![CI](https://github.com/vinayduvvada/spring-graph/actions/workflows/ci.yml/badge.svg)](https://github.com/vinayduvvada/spring-graph/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/spring-graph.svg)](https://pypi.org/project/spring-graph/)
[![PyPI downloads](https://img.shields.io/pypi/dm/spring-graph.svg)](https://pypi.org/project/spring-graph/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![MCP](https://img.shields.io/badge/MCP-stdio-10B981.svg)](docs/mcp-reference.md)
[![spring-graph MCP server](https://glama.ai/mcp/servers/vinayduvvada/spring-graph/badges/score.svg)](https://glama.ai/mcp/servers/vinayduvvada/spring-graph)
[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-vinayduvvada-spring-graph-91497ad1/badge.svg)](https://www.tensorblock.co/mcp/servers/github-vinayduvvada-spring-graph-91497ad1)
[![Listed on mcpservers.org](https://mcpservers.org/badge.svg)](https://mcpservers.org/servers/vinayduvvada/spring-graph)
[![M8ven Verified Publisher](https://m8ven.ai/badge/mcp/vinayduvvada/spring-graph?variant=verified)](https://m8ven.ai/mcp/vinayduvvada/spring-graph?s=readme)

**Install from PyPI:** https://pypi.org/project/spring-graph/ (`pipx install spring-graph` or `uvx spring-graph demo`)

A deterministic, local-only knowledge graph for Spring Boot codebases, with a CLI, an MCP server, and an agent skill.

Point it at a Spring Boot repo and ask questions like "which endpoints touch the payments table?" or "is this endpoint public?" and get answers with the exact call chain behind them. No LLM calls, no network at runtime, no vector store. The graph is built by parsing code with tree-sitter, stored in SQLite, and queried deterministically.

## Why

Coding agents are good at reading code, but they start every session from zero: they re-read files, re-derive the same architecture, and guess at which tables an endpoint touches. A knowledge graph gives them the facts up front.

Existing tools in this space solve a different problem. Graphify builds a generic graph from any codebase with AST parsing, but it has no Spring semantics: it does not know what a bean is, which table an entity maps to, or whether an endpoint is public. jQAssistant can model Spring code in Neo4j, but it is a heavyweight governance tool built around a graph database server and Cypher queries, not something a coding agent can install in one line and query in plain language.

spring-graph is the Spring-specific middle: it understands controllers, services, repositories, entities, beans, security rules, and migrations, and it ships as a skill and an MCP server so an agent can query it directly.

## Try it in 10 seconds

No install and no repo needed. The demo scans a small bundled bookstore app and answers real questions about it:

```bash
uvx spring-graph demo
```

You will see the scan summary, a trace from `GET /api/orders` to the `orders` table, the security rules with the public endpoint, and a plain language answer. Add `--json` if you want the same output as JSON.

## Quickstart

```bash
pipx install spring-graph
cd your-spring-boot-app
spring-graph scan .
spring-graph ask "which endpoints touch table payments"
spring-graph ui --open
```

The `ui` command exports one self-contained HTML file with an interactive layered graph: click nodes for details, filter by layer, search, and trace an endpoint to its tables. It works offline with no server. See [UI views](docs/ui-views.md), including the roadmap for UML, component, sequence, and lifecycle views.

Scan once, then query as much as you like. The graph lives at `.springgraph/springgraph.db` inside the scanned repo. Query commands find it automatically from the scanned directory, a parent directory, or a parent of a single scanned subfolder, so scanning a subfolder and then running `spring-graph ui` from its parent works without `--db`.

## Documentation

Full docs live in [`docs/`](docs/index.md):

- [Getting started](docs/getting-started.md): install, first scan, first questions.
- [CLI reference](docs/cli-reference.md): every command, with flags and real example output.
- [MCP reference](docs/mcp-reference.md): the twelve MCP tools, their parameters, and client setup.
- [Architecture](docs/architecture.md): how the parser, graph store, and query layer fit together.
- [UI views](docs/ui-views.md): the offline HTML graph viewer and the future UML and lifecycle view roadmap.

## Example

The repo ships a small synthetic bookstore app under `tests/fixtures/demo-app/`. Scanning it looks like this:

```text
$ spring-graph scan tests/fixtures/demo-app
Scanned 15 files.
Graph written to tests/fixtures/demo-app/.springgraph/springgraph.db
Nodes: 92, edges: 61
Endpoints: 5, entities: 4, tables: 4, beans: 3
Security rules: 3, migrations: 1, derived queries: 1, jobs: 1
```

Ask questions:

```text
$ spring-graph trace GET /api/orders
GET /api/orders -> OrderController.listOrders -> OrderService.findAll
  -> OrderRepository.findAll -> OrderRepository -> Order -> table orders
Tables: orders

$ spring-graph table orders
GET /api/orders via OrderController.listOrders, OrderService.findAll, OrderRepository.findAll
POST /api/orders via OrderController.createOrder, OrderService.placeOrder,
  CustomerRepository.findById, OrderRepository.save
GET /api/orders/search via OrderController.searchOrders, OrderService.findByStatus,
  OrderRepository.findByStatus
GET /api/orders/{id} via OrderController.getOrder, OrderService.findById,
  OrderRepository.findById

$ spring-graph security
* /** -> authenticated
  GET /api/orders
  GET /api/orders/search
  GET /api/orders/{id}
* /api/public/** -> permitAll (public)
  GET /api/public/info
POST /api/orders/** -> hasRole('ADMIN')
  POST /api/orders

$ spring-graph ask "which endpoints touch table orders"
4 endpoint(s) touch table orders: GET /api/orders, POST /api/orders,
  GET /api/orders/search, GET /api/orders/{id}.
Equivalent command: spring-graph endpoints --table orders

$ spring-graph ask "is GET /api/public/info public"
Yes, GET /api/public/info is public. It matches the rule for /api/public/**.
Equivalent command: spring-graph security
```

Every command also supports `--json` for scripts and agents.

## What the graph contains

The parser is deterministic tree-sitter Java, plus config and migration parsing:

- **Classes** with Spring annotations: `@RestController`, `@Controller`, `@Service`, `@Repository`, `@Component`, `@Configuration`, `@Entity`, `@Embeddable`, `@ControllerAdvice`, `@EnableWebSecurity`.
- **Endpoints**: HTTP method, full path (class plus method mapping), path variables, request params, `@PreAuthorize` values.
- **Injection**: constructor parameters and `@Autowired` fields, resolved to in-repo types when possible, otherwise recorded as unresolved, never guessed.
- **Calls**: method calls resolved through fields, parameters, and locals where possible. Calls to inherited Spring Data methods (`findAll`, `save`, `findById`) are recorded as inherited method nodes so traces reach the repository.
- **Repositories**: interfaces extending `JpaRepository` and friends, linked to their entity. Native `@Query` SQL is scanned for table names as weak edges.
- **Derived queries**: Spring Data method names such as `findByEmailAndStatus` and `findDistinctTop3ByStatusOrderByCreatedAtDesc`, parsed into conditions, operators, sort order, and limits, and resolved to the entity fields and table columns they touch, including nested paths like `customer.email`. Methods carrying `@Query` and default methods are not derived queries, and a property that does not resolve is marked unresolved rather than guessed.
- **Entities**: `@Table` and `@Column` mappings, relationships (`@OneToMany`, `@ManyToOne`, and the rest) as entity to entity edges.
- **Beans**: `@Bean` methods in `@Configuration` classes, linked to their config class and return type.
- **Security**: `SecurityFilterChain` beans with `requestMatchers` chains (including the lambda style), `@PreAuthorize` and `@Secured` on methods. Rules are matched to endpoints with Ant-style patterns, and each endpoint is shown under its most specific matching rule, which mirrors how Spring applies the first matching rule. Rules inside an if/else branch record the branch condition, so a prod/dev split on `matchesProfiles("prod")` shows as `prod only` for the then branch and `not prod` for the else branch.
- **Config**: `application.properties` and `application.yml`, including profile variants. Secret values (any key containing password, secret, key, or token) are stored as `<redacted>`.
- **Migrations**: Flyway SQL (`CREATE TABLE`, `ALTER TABLE`, `CREATE INDEX`, `DROP TABLE`) and Liquibase XML/YAML changelogs (`createTable`, `addColumn`, `dropTable`), in version order.
- **Jobs and listeners**: `@Scheduled` methods with cron, zone, fixed rate or delay, and initial delay (including `@Schedules`), `@EventListener` and `@TransactionalEventListener` methods with their event types, condition, and transaction phase, and `@KafkaListener` consumers with topics, topic pattern, and consumer group, including class-level listeners with `@KafkaHandler` methods. Each job links to its containing bean, its event type, and its Kafka topics.
- **Build**: `pom.xml` and `build.gradle` (group, artifact, version, Spring Boot version, Java version, key dependencies).

## CLI reference

```text
spring-graph demo [--json]          zero-setup demo on a bundled sample app
spring-graph scan <path> [--db]     scan a repo and build the graph
spring-graph endpoints [--table X]  list endpoints, optionally those touching a table
spring-graph trace <METHOD> <PATH>  trace an endpoint to the tables it touches
spring-graph table <name>          list endpoints touching a table
spring-graph beans [--name X]      list beans, optionally filtered by name
spring-graph entities              list entities and their tables
spring-graph security              list security rules and their endpoints
spring-graph migrations            list migrations and the tables they change
spring-graph derived-queries       list derived queries and the columns they touch
spring-graph jobs [--kind K]       list scheduled jobs and event or Kafka listeners
spring-graph stats                 counts: files, nodes, edges, endpoints, tables
spring-graph search <text>         full-text search over the graph
spring-graph ask "<question>"      answer a common question in plain language
spring-graph ui [--out F] [--open]  export an interactive offline HTML graph viewer
spring-graph mcp [--db]            start the MCP server on stdio
spring-graph install               install the skill into your coding agents
spring-graph --version             print the version
```

`ask` is a keyword router for common questions. It is not language understanding: the tool is deterministic, and the agent does the language understanding through the MCP tools. When `ask` cannot match a question, it prints the structured command to run instead.

## MCP server

The server speaks MCP over stdio and exposes twelve tools, each returning JSON:

| Tool | Answers |
| --- | --- |
| `list_endpoints` | Which endpoints exist, optionally those touching a table |
| `trace_endpoint` | Which tables an endpoint touches, with the call chain |
| `find_table_users` | Which endpoints touch a table |
| `list_beans` | Which beans exist |
| `find_bean_injectors` | Who injects a bean |
| `list_entities` | Which entities exist and their tables |
| `security_rules` | Which endpoints are public and which are secured |
| `list_derived_queries` | Which derived queries exist and which columns they touch |
| `list_jobs` | Which scheduled jobs, event listeners, and Kafka consumers exist |
| `list_migrations` | Which migrations exist and what they change |
| `search_graph` | Full-text search over the graph |
| `graph_stats` | Overview counts |

### Claude Code

```bash
spring-graph scan .
claude mcp add spring-graph -- spring-graph mcp
```

Or add this to your MCP config:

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

The server uses the graph named by `SPRING_GRAPH_DB` when set, and otherwise auto-discovers `.springgraph/springgraph.db` from the current directory, a parent directory, or a single scanned subfolder. Run `spring-graph scan` first.

### Cursor, Codex, Gemini CLI

Use the same `mcpServers` block in the MCP config for your agent. The server is transport-agnostic stdio, so any MCP-capable client can use it.

## Agent skill

```bash
spring-graph install
```

This copies `SKILL.md` into the skill directories for Claude Code, Cursor, Codex, and Gemini CLI, and prints the MCP config and the `claude mcp add` command. The skill tells the agent the workflow (scan first, then query), maps common questions to the right MCP tool, and includes a worked example.

## Architecture

```text
Spring Boot repo
    |
    v
spring_extract (tree-sitter Java + config + migrations)
    |  nodes and edges, deterministic ids
    v
graph (SQLite + FTS5, .springgraph/springgraph.db)
    |
    +--> query (trace, table users, security, ask)
    |       |
    |       +--> cli (spring-graph)
    |       |
    |       +--> mcp_server (FastMCP, stdio, 12 tools)
    |
    +--> skill (SKILL.md, installed per agent)
```

The graph is rebuilt from scratch on every scan, so it never drifts from the code. Node ids are a hash of kind plus qualified name, which keeps scans deterministic.

## How it differs

- **Graphify**: generic AST graph for any language, no Spring semantics, no security rules, no migration awareness. spring-graph trades breadth for Spring depth.
- **jQAssistant**: Neo4j-backed architecture governance with Cypher queries, aimed at humans enforcing rules. spring-graph is a local SQLite file aimed at agents asking questions.
- **Spring Actuator / runtime tools**: those show a running app. spring-graph is static: it works on code that has never run.

## Known limitations

- Call resolution is best effort. Calls through reflection, lambdas passed as arguments, and dynamic proxies are recorded as unresolved, not guessed.
- Security rule matching uses the most specific matching rule, which approximates Spring declaration order. In the usual case (a narrow rule plus a catch-all) the result is the same.
- Liquibase YAML parsing covers the common changelog shapes (`changeSet`, `createTable`, `addColumn`, `dropTable`, `createIndex`). Unusual YAML constructs are skipped rather than misread.
- The graph is a static picture. It does not know runtime profiles, conditional beans, or which code actually runs. The one exception is security rules, which record the branch condition of an enclosing if, such as a Spring profile check.
- Derived query parsing resolves properties against entity fields and getters, including embedded and superclass properties. `@AttributeOverride` column renames and custom repository fragment implementations are not modeled, and a property that does not resolve is reported as unresolved.
- SQLite is single-writer. That fits a local tool, but do not point two writers at one database file.

## Development

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

Tests use only the synthetic bookstore app under `tests/fixtures/demo-app/`, the derived query fixture under `tests/fixtures/derived-query-app/`, and inline temp files. See `CONTRIBUTING.md` for the ground rules.

## License

Apache License, Version 2.0. See `LICENSE`.
