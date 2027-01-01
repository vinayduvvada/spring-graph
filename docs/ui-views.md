# UI views

`spring-graph ui` exports one self-contained HTML file from a scanned
graph. Open it in any browser. It needs no server, no network, and no
account, and the same graph always produces the same file.

```bash
spring-graph scan .
spring-graph ui --open
spring-graph ui --out graph.html
```

The graph view shows endpoints, controllers, services, repositories,
derived queries, entities, tables, beans, components, security rules,
migrations, jobs, Kafka topics, config, methods, and classes as layered columns.
Click a node for its file, qualified name, connections, and graph
data. Use search, layer filters, pan, and zoom to narrow a large
graph. Choose an endpoint in the trace picker to highlight its path
through handlers, calls, injections, repositories, entities, and
tables. Methods and config start hidden so the main
Spring layers stay readable; tick them in the layer list to show them.

## Roadmap: future views

The viewer shell has view tabs so new views plug into the same file,
the same embedded data, and the same offline rules. These views are
planned, not built yet. The tabs are visible and disabled so the
direction is clear without pretending the work exists.

- UML class diagram: classes, interfaces, fields, methods,
  inheritance, and relations, grouped by package, with the same
  click-for-details panel.
- Component diagram: controllers, services, repositories, config,
  beans, and external systems as components, with injection and call
  edges rolled up to component level.
- Sequence and trace diagram: one endpoint as a vertical sequence,
  controller to service to repository to table, with security rules
  and derived queries shown on the steps they affect.
- Bean lifecycle: bean definitions, injection order where statically
  visible, configuration classes, and conditional beans with their
  profile conditions.
- Request lifecycle: filters, security rules, handler mapping,
  controller, service calls, transactions, and response path for one
  endpoint.
- Startup and migration lifecycle: application entry points, config
  loading, bean creation, and Flyway or Liquibase migrations in
  order, with the tables each migration creates, alters, or drops.

Each future view keeps the current rules: deterministic output from
the scanned graph, no network calls, no invented runtime facts, and
unresolved items marked instead of guessed.
