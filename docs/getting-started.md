# Getting started

## Install

With pipx (recommended, keeps the tool out of your project environment):

```bash
pipx install spring-graph
```

With pip:

```bash
pip install spring-graph
```

From source, for development:

```bash
git clone https://github.com/vinayduvvada/spring-graph.git
cd spring-graph
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

You need Python 3.11 or newer. No Java, no database server, no network at runtime.

## Scan a codebase

```bash
cd your-spring-boot-app
spring-graph scan .
```

This walks the repo, parses the Java, config, and migration files, and writes the graph to `.springgraph/springgraph.db` inside the scanned repo. Scan again after the code changes. The graph is rebuilt from scratch on every scan, so it never drifts from the code.

To keep the database somewhere else, pass `--db`:

```bash
spring-graph scan . --db /tmp/myapp.db
spring-graph --db /tmp/myapp.db endpoints
```

Every query command accepts the same global `--db` flag, and `SPRING_GRAPH_DB` names the database for both the CLI and the MCP server. Without either, query commands auto-discover `.springgraph/springgraph.db` from the current directory, then parent directories, then a single scanned subfolder. If two subfolders were scanned, the command lists both and asks for `--db` instead of guessing.

## Ask your first questions

```bash
spring-graph endpoints
spring-graph trace GET /api/orders
spring-graph table orders
spring-graph security
spring-graph jobs
spring-graph ask "which endpoints touch table orders"
```

Every command supports `--json` for scripts and agents.

## Try the demo app

The repo ships a small synthetic bookstore app under `tests/fixtures/demo-app/`. It is the fastest way to see what the tool reports:

```bash
spring-graph scan tests/fixtures/demo-app
spring-graph trace GET /api/orders
```

Expected output:

```text
Scanned 15 files.
Graph written to tests/fixtures/demo-app/.springgraph/springgraph.db
Nodes: 92, edges: 61
Endpoints: 5, entities: 4, tables: 4, beans: 3
Security rules: 3, migrations: 1, derived queries: 1, jobs: 1
```

```text
GET /api/orders -> OrderController.listOrders -> OrderService.findAll
  -> OrderRepository.findAll -> OrderRepository -> Order -> table orders
Tables: orders
```

## What to read next

- [CLI reference](cli-reference.md) for every command.
- [MCP reference](mcp-reference.md) to query the graph from a coding agent.
- [Architecture](architecture.md) for what the graph contains and how it is built.
