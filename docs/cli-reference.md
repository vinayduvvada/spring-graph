# CLI reference

All commands run against the graph named by `--db <path>` or `SPRING_GRAPH_DB` when either is set. Otherwise the database is auto-discovered: `.springgraph/springgraph.db` in the current directory, then in parent directories, then in a single scanned subfolder. Scanning a subfolder and then running a query from its parent works with no `--db`. When nothing is found, or two scanned subfolders make the choice ambiguous, the error lists every location searched. Every command accepts `--json` for machine-readable output.

```text
spring-graph [--db <path>] <command> [options]
spring-graph --version
```

The examples below use the demo app under `tests/fixtures/demo-app/`. Run `spring-graph scan tests/fixtures/demo-app` first.

## scan

```bash
spring-graph scan <path> [--db <path>]
```

Scan a repo and build the graph. Scans are deterministic and rebuild from scratch, so running scan again after a code change is always safe.

```text
$ spring-graph scan tests/fixtures/demo-app
Scanned 15 files.
Graph written to tests/fixtures/demo-app/.springgraph/springgraph.db
Nodes: 92, edges: 61
Endpoints: 5, entities: 4, tables: 4, beans: 3
Security rules: 3, migrations: 1, derived queries: 1, jobs: 1
```

## endpoints

```bash
spring-graph endpoints [--table <name>]
```

List endpoints, with their handler and any `@PreAuthorize` role. With `--table`, list only the endpoints that touch that table.

```text
$ spring-graph endpoints
GET /api/orders -> OrderController.listOrders
POST /api/orders -> OrderController.createOrder [hasRole('ADMIN')]
GET /api/orders/search -> OrderController.searchOrders
GET /api/orders/{id} -> OrderController.getOrder
GET /api/public/info -> PublicController.publicInfo
```

## trace

```bash
spring-graph trace <METHOD> <PATH>
```

Trace an endpoint through its call chain to the tables it touches. The readable path shows only methods on in-repo types, skipping framework and JDK calls. The full call list stays complete in `--json` output.

```text
$ spring-graph trace GET /api/orders
GET /api/orders -> OrderController.listOrders -> OrderService.findAll
  -> OrderRepository.findAll -> OrderRepository -> Order -> table orders
Tables: orders
```

With `--json`, the result has `endpoint`, `method`, `calls`, `tables`, and `path` fields. The `calls` list includes inherited Spring Data methods (marked `inherited: true`), so traces through `findAll` and `save` reach the repository.

## table

```bash
spring-graph table <name>
```

List the endpoints that touch a table, with the call chain behind each one.

```text
$ spring-graph table orders
GET /api/orders via OrderController.listOrders, OrderService.findAll, OrderRepository.findAll
POST /api/orders via OrderController.createOrder, OrderService.placeOrder,
  CustomerRepository.findById, OrderRepository.save
GET /api/orders/search via OrderController.searchOrders, OrderService.findByStatus,
  OrderRepository.findByStatus
GET /api/orders/{id} via OrderController.getOrder, OrderService.findById,
  OrderRepository.findById
```

## beans

```bash
spring-graph beans [--name <name>]
```

List beans with their type and defining config class. With `--name`, filter to one bean.

```text
$ spring-graph beans
objectMapper (ObjectMapper) defined in com.example.bookstore.config.AppConfig
filterChain (SecurityFilterChain) defined in com.example.bookstore.config.SecurityConfig
passwordEncoder (PasswordEncoder) defined in com.example.bookstore.config.SecurityConfig
```

## entities

```bash
spring-graph entities
```

List entities and the table each one maps to.

```text
$ spring-graph entities
Customer -> customers
Order -> orders
OrderItem -> order_items
Product -> products
```

## security

```bash
spring-graph security
```

List security rules and the endpoints under each one. Each endpoint appears under its most specific matching rule only, which mirrors how Spring applies the first matching rule.

```text
$ spring-graph security
* /** -> authenticated
  GET /api/orders
  GET /api/orders/search
  GET /api/orders/{id}
* /api/public/** -> permitAll (public)
  GET /api/public/info
POST /api/orders/** -> hasRole('ADMIN')
  POST /api/orders
```

Rules inside an if/else branch, such as a prod/dev split on `environment.matchesProfiles("prod")`, carry the branch condition next to the rule, so the two branches never look like overlapping rules. The condition is shown in brackets, for example `hasRole('ADMIN') [prod only]` for the then branch and `permitAll (public) [not prod]` for the else branch. Rules with no enclosing if have no condition. The same condition appears in `--json` output and in the `security_rules` MCP tool.

## migrations

```bash
spring-graph migrations
```

List migrations in version order, with the tables each one creates, alters, or drops.

```text
$ spring-graph migrations
V1__create_customers_orders: creates customers, order_items, orders, products
```

## derived-queries

```bash
spring-graph derived-queries [--repository <name>] [--table <name>]
```

List Spring Data derived queries: repository methods whose name encodes the query, such as `findByEmailAndStatus`. Each entry shows the parsed conditions, the entity fields and table columns they touch, sort order, and limits. Nested property paths resolve through relations, so `findByCustomerEmailAddress` reports `customer.emailAddress` and the `customers.email_address` column. Methods carrying `@Query` and default methods are not derived queries. A property that does not resolve against the entity is marked unresolved. With `--json`, each entry carries the full condition list with operators, bound parameter names, tables, and columns.

```text
$ spring-graph derived-queries
OrderRepository.findByStatus
  find Order where status = :status (columns: orders.status)
  src/main/java/com/example/bookstore/repository/OrderRepository.java:13
```

## jobs

```bash
spring-graph jobs [--kind <kind>] [--topic <name>] [--event <name>]
```

List scheduled jobs and listeners: `@Scheduled` methods with cron, zone, fixed rate or delay, and initial delay, `@EventListener` and `@TransactionalEventListener` methods with their event types, condition, and transaction phase, and `@KafkaListener` consumers with topics, topic pattern, and consumer group. Class-level `@KafkaListener` applies to its `@KafkaHandler` methods, and `@Schedules` or `@KafkaListeners` containers expand to one entry per nested annotation. The `--kind` filter accepts `scheduled`, `event`, `transactional`, and `kafka`. With `--json`, each entry carries the full structured fields, such as `cron`, `event_types`, `topics`, and `group_id`.

```text
$ spring-graph jobs
OrderService.nightlyReport [scheduled]
  cron '0 0 2 * * *'
  src/main/java/com/example/bookstore/service/OrderService.java:42
```

## ui

```bash
spring-graph ui [--db <path>] [--out <file>] [--open]
```

Export an interactive graph viewer as one self-contained HTML file. Without `--out`, the file is written next to the graph database as `spring-graph.html`. The viewer works offline: layered columns by Spring role, click a node for file and connection details, filter layers, search, pan and zoom, and choose an endpoint to highlight its trace to tables. See [UI views](ui-views.md) for the future UML, component, sequence, and lifecycle view roadmap.

```text
$ spring-graph ui --open
UI written to .springgraph/spring-graph.html
Nodes: 92, edges: 58, layers: 15
Open the file in a browser. It works offline.
```

## stats

```bash
spring-graph stats
```

Counts for the graph: files scanned, nodes, edges, endpoints, entities, tables, beans, security rules, migrations, derived queries, jobs.

```text
$ spring-graph stats
files: 15
nodes: 92
edges: 61
endpoints: 5
entities: 4
tables: 4
beans: 3
security_rules: 3
migrations: 1
derived_queries: 1
jobs: 1
```

## search

```bash
spring-graph search <text>
```

Full-text search over the graph (FTS5). Results show node kind, name, qualified name, file, and line.

```text
$ spring-graph search orders
class OrderService (com.example.bookstore.service.OrderService) src/main/java/com/example/bookstore/service/OrderService.java:12
table orders (orders) src/main/java/com/example/bookstore/model/Order.java:16
method findAll (com.example.bookstore.service.OrderService.findAll) src/main/java/com/example/bookstore/service/OrderService.java:23
endpoint listOrders (com.example.bookstore.web.OrderController.listOrders:GET:/api/orders) src/main/java/com/example/bookstore/web/OrderController.java:25
```

## ask

```bash
spring-graph ask "<question>"
```

Answer a common question in plain language. `ask` is a keyword router, not language understanding: it matches a handful of question shapes, and the agent does the language understanding through the MCP tools. When no shape matches, it prints the structured command to run instead.

Questions it answers:

- Is an endpoint public: `spring-graph ask "is GET /api/public/info public"` (answer: `Yes, GET /api/public/info is public. It matches the rule for /api/public/**.`)
- Which tables an endpoint touches: `spring-graph ask "which tables does GET /api/orders touch"`
- Which endpoints touch a table: `spring-graph ask "which endpoints touch table orders"` (answer: `4 endpoint(s) touch table orders: GET /api/orders, POST /api/orders, GET /api/orders/search, GET /api/orders/{id}.`)
- Who injects a bean: `spring-graph ask "who injects passwordEncoder"`
- List something: `spring-graph ask "list migrations"`, `spring-graph ask "list beans"`
- Derived queries: `spring-graph ask "list derived queries"`, `spring-graph ask "what does findByStatus query"`, `spring-graph ask "which derived queries touch table orders"`
- Jobs and listeners: `spring-graph ask "what scheduled jobs are there"`, `spring-graph ask "who consumes topic orders"`, `spring-graph ask "who listens to OrderPlaced"`

## mcp

```bash
spring-graph mcp [--db <path>]
```

Start the MCP server on stdio. See [MCP reference](mcp-reference.md).

## install

```bash
spring-graph install
```

Copy `SKILL.md` into the skill directories for Claude Code, Cursor, Codex, and Gemini CLI, and print the MCP config JSON plus the `claude mcp add` command. See [MCP reference](mcp-reference.md).
