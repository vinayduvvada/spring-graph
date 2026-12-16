# Changelog

All notable changes to spring-graph are recorded here. The format follows Keep a Changelog, and the project uses semantic versioning.

## [Unreleased]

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
