# Architecture

## Pipeline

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

## Modules

| Module | Role |
| --- | --- |
| `java_parser.py` | tree-sitter Java parsing: classes, annotations, methods, fields, calls |
| `spring_extract.py` | Spring semantics on top of the parser: endpoints, injection, repositories, entities, beans, security |
| `derived_queries.py` | Spring Data derived query method name parsing: conditions, operators, sort, limits |
| `migrations.py` | Flyway SQL and Liquibase XML/YAML changelog parsing |
| `graph.py` | SQLite store: nodes, edges, FTS5 search |
| `query.py` | Trace, table users, security matching, bean injectors, `ask` router |
| `cli.py` | The `spring-graph` command line |
| `mcp_server.py` | MCP server over stdio, twelve tools |
| `skill.py` | Skill installation into agent skill directories |
| `ui.py` | Offline HTML graph viewer export with deterministic layered layout |

## What the graph contains

Node kinds include class, endpoint, method, repository, entity, table, bean, security_rule, migration, config, job (for `@Scheduled`, `@EventListener`, `@TransactionalEventListener`, and `@KafkaListener` methods), topic (for Kafka topics), and derived_query (for Spring Data derived query methods). Edge kinds include:

- `calls`: a method calls another method.
- `injects`: a class injects a bean, through a constructor parameter or an `@Autowired` field.
- `implements` and `extends`: interface and superclass links.
- `extends_interfaces`: a repository extends a Spring Data interface.
- `maps_to`: an entity maps to a table.
- `member_of`: an inherited Spring Data method belongs to a repository.
- `secured_by`: an endpoint is covered by a security rule.
- `creates`, `alters`, `drops`: a migration changes a table.
- `has_derived_query`: a repository method is a derived query.
- `declared_in`: a derived query is declared in a repository, and a job is declared in its containing bean class.
- `has_job`: a method carries a job or listener annotation.
- `listens_to`: an event listener handles an event type, unresolved when the event class is outside the repo.
- `consumes`: a Kafka listener consumes a topic.
- `queries_entity` and `queries_table`: a derived query reads an entity or table.

Injection edges resolve only when the target type is defined in the repo. Otherwise the edge is recorded as unresolved, never guessed. Method calls resolve through fields, parameters, and locals where possible. Calls through reflection, lambdas passed as arguments, and dynamic proxies are recorded as unresolved.

## Deterministic ids

Node ids are a hash of kind plus qualified name (for endpoints, method plus path). The same code always produces the same graph, and a scan is a full rebuild, so the graph never drifts from the code.

## Storage

The graph is two SQLite tables (`nodes`, `edges`) plus an FTS5 table for search. The default database is `.springgraph/springgraph.db` inside the scanned repo, overridable with `--db` or `SPRING_GRAPH_DB`. Query commands auto-discover it from the current directory, parent directories, or a single scanned subfolder, and list what was searched when none is found. SQLite is single-writer, which fits a local tool, but do not point two writers at one database file.

## Security matching

Security rules come from `SecurityFilterChain` beans and method annotations (`@PreAuthorize`, `@Secured`). Each endpoint is shown under its most specific matching rule only, which mirrors how Spring applies the first matching rule. In the usual case (a narrow rule plus a catch-all) the result is the same as Spring's declaration order. Rules inside an if/else branch record the branch condition: a `matchesProfiles("prod")` check becomes `prod only` for the then branch and `not prod` for the else branch, and any other condition is recorded as its source text. The condition is shown next to the rule in the `security` command, in `--json` output, and in the `security_rules` MCP tool.

## Derived queries

Repository methods without `@Query` and without a body are parsed as Spring Data derived queries. The subject carries the action (`find`, `count`, `exists`, `delete`, and their synonyms), `Distinct`, and `Top` or `First` limits. The predicate is resolved against the entity property tree, so nested paths (`customer.email`), embedded properties, superclass properties, and collection traversal resolve to real fields and columns, while property names that contain connector or operator words (`brand`, `login`, `origin`) still parse correctly. An underscore forces traversal, as in `findByCustomer_Email`. Operators, `IgnoreCase`, `AllIgnoreCase`, and `OrderBy` sort clauses are recorded, and method parameters are bound to conditions in declaration order, skipping `Pageable` and `Sort`. A property that does not resolve is marked unresolved instead of guessed.

## Jobs and listeners

`@Scheduled` methods record cron, zone, fixed rate or delay, initial delay, and time unit, with placeholder values kept as written. `@Schedules` and `@KafkaListeners` containers expand to one job per nested annotation. Event listeners record every event type from `classes` or `value`, or the parameter type when no class is named, plus the SpEL condition; transactional listeners also record the transaction phase (default `AFTER_COMMIT`) and `fallbackExecution`. Kafka listeners record topics as topic nodes, the topic pattern, consumer group, and concurrency; a class-level `@KafkaListener` applies to its `@KafkaHandler` methods. Constant references such as `Topics.ORDERS` are recorded as references, not resolved to a guessed topic name. Composed meta-annotations are not expanded.

## Config and secrets

`application.properties` and `application.yml` are parsed, including profile variants. Secret values (any key containing password, secret, key, or token) are stored as `<redacted>`, never as the real value. Only the datasource host and database name are kept; credentials are not stored.

## Known limitations

- Call resolution is best effort, as described above.
- Security matching uses the most specific rule, which approximates Spring declaration order.
- Liquibase YAML parsing covers the common changelog shapes (`changeSet`, `createTable`, `addColumn`, `dropTable`, `createIndex`). Unusual YAML constructs are skipped rather than misread.
- The graph is a static picture. It does not know runtime profiles, conditional beans, or which code actually runs. The one exception is security rules, which record the branch condition of an enclosing if, such as a Spring profile check.
