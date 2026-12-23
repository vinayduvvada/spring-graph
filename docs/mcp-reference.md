# MCP reference

The MCP server speaks MCP over stdio and exposes eleven tools, each returning JSON. Run `spring-graph scan` first, then start the server in the same directory. The server reads the graph from `.springgraph/springgraph.db` in the current directory, or from the path in `SPRING_GRAPH_DB`.

```bash
spring-graph scan .
spring-graph mcp
```

## Tools

| Tool | Parameters | Answers |
| --- | --- | --- |
| `list_endpoints` | `table` (optional) | Which endpoints exist, optionally those touching a table |
| `trace_endpoint` | `method`, `path` | Which tables an endpoint touches, with the call chain |
| `find_table_users` | `table` | Which endpoints touch a table |
| `list_beans` | `name` (optional) | Which beans exist, optionally filtered by name |
| `find_bean_injectors` | `bean` | Which classes inject a bean |
| `list_entities` | none | Which entities exist and their tables |
| `security_rules` | none | Which endpoints are public and which are secured |
| `list_derived_queries` | `repository`, `table` (both optional) | Which Spring Data derived queries exist, the conditions they encode, and the entity fields and table columns they touch |
| `list_migrations` | none | Which migrations exist and what they change |
| `search_graph` | `query` | Full-text search over the graph |
| `graph_stats` | none | Overview counts |

Each tool returns the same JSON the equivalent CLI command returns with `--json`. For example, `trace_endpoint` with `method: "GET"` and `path: "/api/orders"` returns an object with `endpoint`, `method`, `calls`, `tables`, and `path`, where `path` is the readable chain:

```json
{
  "tables": ["orders"],
  "path": ["GET /api/orders -> OrderController.listOrders -> OrderService.findAll -> OrderRepository.findAll -> OrderRepository -> Order -> table orders"]
}
```

## Claude Code

```bash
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

## Cursor, Codex, Gemini CLI

Use the same `mcpServers` block in the MCP config for your agent. The server is transport-agnostic stdio, so any MCP-capable client can use it.

## Agent skill

```bash
spring-graph install
```

This copies `SKILL.md` into the skill directories for Claude Code, Cursor, Codex, and Gemini CLI, and prints the MCP config and the `claude mcp add` command. The skill tells the agent the workflow (scan first, then query), maps common questions to the right MCP tool, and includes a worked example.

## Notes

- The server reads the graph from the current directory. Start the agent in the scanned repo, or set `SPRING_GRAPH_DB` to the database path.
- The tool is deterministic: it returns what the code says, and the agent does the language understanding.
- There is no per-project discovery beyond the current directory and `SPRING_GRAPH_DB`.
