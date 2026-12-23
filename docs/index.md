# spring-graph documentation

spring-graph is a deterministic, local-only knowledge graph for Spring Boot codebases. Point it at a repo, scan it once, then ask questions about endpoints, tables, beans, security rules, and migrations, from the command line, from an MCP client, or through the agent skill.

## Pages

- [Getting started](getting-started.md): install spring-graph, run your first scan, ask your first questions.
- [CLI reference](cli-reference.md): every command, with flags and real example output.
- [MCP reference](mcp-reference.md): the eleven MCP tools, their parameters, and client setup.
- [Architecture](architecture.md): how the parser, graph store, and query layer fit together, and what the graph contains.
- [UI views](ui-views.md): the offline HTML graph viewer and the future UML and lifecycle view roadmap.

## Shortcuts

- The [README](../README.md) has the quickstart and a worked example on the demo app.
- The agent skill is [SKILL.md](../SKILL.md). Run `spring-graph install` to copy it into your coding agents.
- `CONTRIBUTING.md` has the ground rules for changes and tests.
- `CHANGELOG.md` records each release.
