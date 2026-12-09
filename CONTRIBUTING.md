# Contributing to spring-graph

Thanks for your interest. spring-graph is a small, focused tool: a deterministic, local-only knowledge graph for Spring Boot codebases. Contributions that keep it that way are welcome.

## Ground rules

- Keep it deterministic. The same repo scanned twice must produce the same graph. No randomness, no timestamps in output, no network calls at runtime, no LLM calls anywhere.
- Keep it local. The tool must work fully offline after installation. A scan reads files and writes a SQLite database, nothing else.
- Keep it honest. When the parser cannot resolve something, record it as unresolved. Never guess a qualified name, a table, or a security rule.
- Keep it small. Prefer a well-tested narrow feature over a broad half-finished one. If a feature cannot be done well, leave it out and note it as a known limitation in the README.

## Development setup

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

Python 3.11 or newer is required.

## Tests

- Every new extractor or query needs a test. Parser tests use the synthetic app under `tests/fixtures/demo-app/` or inline temp files. Do not add tests that depend on a real private codebase.
- Run the full suite before opening a pull request: `.venv/bin/python -m pytest`.
- Keep tests deterministic: no network, no wall-clock dependence, no ordering dependence.

## Style

- Docs prose: write in a normal, user-formatted way. No em dashes in prose; use commas, colons, or short sentences instead.
- Code comments: keep each inline comment to a single line, and do not put version numbers in comments.
- Format Python with care for readability. There is no enforced formatter yet; match the surrounding code.

## Pull requests

- One change per pull request, with a clear description of what it does and why.
- Include tests for behavior changes and update the README or CHANGELOG when user-facing behavior changes.
- By contributing, you agree your contribution is licensed under the Apache License, Version 2.0.
