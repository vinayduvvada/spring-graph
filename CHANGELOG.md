# Changelog

All notable changes to spring-graph are recorded here. The format follows Keep a Changelog, and the project uses semantic versioning.

## [Unreleased]

## [0.4.0] - 2026-12-29

### Added

- Scheduled jobs and event listeners as first class graph nodes. `@Scheduled` methods record cron, zone, fixed rate or delay, initial delay, and time unit, `@EventListener` and `@TransactionalEventListener` methods record their event types, SpEL condition, and transaction phase, and `@KafkaListener` consumers record topics, topic pattern, consumer group, and concurrency. Class-level `@KafkaListener` applies to its `@KafkaHandler` methods, and `@Schedules` and `@KafkaListeners` containers expand to one job per nested annotation. Jobs link to their containing bean, event type, and Kafka topics, which are nodes of their own. Surfaced in the new `jobs` CLI command (with `--kind`, `--topic`, and `--event` filters), the `ask` router, graph stats, the graph UI, and the new `list_jobs` MCP tool, which brings the server to twelve tools.
- Graph database auto-discovery. Query commands and the MCP server find `.springgraph/springgraph.db` in the current directory, then parent directories, then a single scanned subfolder, so scanning a subfolder and then running `spring-graph ui` from its parent works without `--db`. When nothing is found, or two scanned subfolders make the choice ambiguous, the error lists every location searched. `--db` and `SPRING_GRAPH_DB` still win, and the CLI now honors `SPRING_GRAPH_DB` as documented.

## [0.3.0] - 2026-12-22

### Added

- Interactive graph UI export. `spring-graph ui [--db path] [--out file] [--open]` writes one self-contained offline HTML file from a scanned graph, with layered columns for endpoints, controllers, services, repositories, derived queries, entities, tables, beans, components, security rules, migrations, jobs, config, methods, and classes. It supports click-for-details, endpoint trace highlighting, layer filters, search, pan, zoom, node dragging, and a legend with counts. Output is deterministic, embedded data is escaped, and the file makes no network calls. The viewer shell has view tabs for planned UML, component, sequence, and lifecycle views, documented in `docs/ui-views.md`.

## [0.2.0] - 2026-12-22

### Added

- Spring Data derived query parsing. Repository methods such as `findByEmailAndStatus` and `findDistinctTop3ByStatusOrderByCreatedAtDesc` are parsed into conditions, operators, sort order, and limits, and resolved to the entity fields and table columns they touch, including nested paths like `customer.email`, embedded and superclass properties, and collection traversal. Surfaced in the new `derived-queries` CLI command (with `--repository` and `--table` filters), the `ask` router, graph stats, and the new `list_derived_queries` MCP tool, which brings the server to eleven tools. Methods carrying `@Query` and default methods are not derived queries, and unresolved properties are marked instead of guessed.
- Repository detection now also covers `ListCrudRepository`, `ListPagingAndSortingRepository`, and the marker `Repository` interface, and a repository that extends several interfaces resolves to its Spring Data base.

### Fixed

- Graph edges that share source, target, and kind but carry different extra data are all stored instead of colliding on the edges primary key. Identical edges are still deduplicated.

## [0.1.2] - 2026-12-15

### Fixed

- MCP server no longer crashes on startup. `spring-graph mcp` passed a `Path` where a string was assigned to `os.environ`, so every MCP client launch failed with `TypeError: str expected, not PosixPath`.

### Added

- `spring-graph demo`: zero-setup demo on a bundled sample app. No install step beyond `uvx spring-graph demo`, no repo needed.
- Documentation folder (`docs/`) with getting started, CLI reference, MCP reference, and architecture pages.

## [0.1.1] - 2026-12-08

### Fixed

- Security rules inside an if/else branch, such as a prod/dev split on `environment.matchesProfiles("prod")`, no longer look like overlapping rules. Each rule now records its branch condition (for example `prod only` or `not prod`), and the `security` command, the `security_rules` MCP tool, and the `ask` answer show it next to the rule.

## [0.1.0] - 2026-12-07

### Added

- First release.
- Deterministic tree-sitter Java parser for Spring Boot codebases: classes, endpoints, injection, calls, repositories, entities, beans, security rules, config, and migrations.
- Flyway SQL and Liquibase XML/YAML migration parsing.
- SQLite graph store with FTS5 search.
- CLI: scan, endpoints, trace, table, beans, entities, security, migrations, stats, search, ask, mcp, install.
- MCP server with ten tools, over stdio.
- Agent skill (SKILL.md) with question-to-tool mapping and a worked example.
- Synthetic bookstore demo app under tests/fixtures/demo-app/ used by all tests.
