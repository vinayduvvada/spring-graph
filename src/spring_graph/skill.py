"""Install the spring-graph agent skill into agent skill directories."""

import shutil
from pathlib import Path

SKILL_DIRS = (
    ".claude/skills/spring-graph",
    ".cursor/skills/spring-graph",
    ".codex/skills/spring-graph",
    ".gemini/skills/spring-graph",
)


def skill_source_path() -> Path:
    """Return the path of the repo-root SKILL.md file."""
    return Path(__file__).resolve().parents[2] / "SKILL.md"


def install_skill(home: Path | None = None) -> dict:
    """Copy SKILL.md into each supported agent skill directory.

    Returns a dict with the paths written, the MCP config snippet, and the
    ``claude mcp add`` command. One failed target does not stop the rest.
    """
    home = home or Path.home()
    source = skill_source_path()
    installed = []
    errors = {}
    for rel_dir in SKILL_DIRS:
        target = home / rel_dir / "SKILL.md"
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            installed.append(str(target))
        except OSError as exc:
            errors[str(target)] = str(exc)
    result = {
        "installed": installed,
        "mcp_config": {
            "mcpServers": {
                "spring-graph": {"command": "spring-graph", "args": ["mcp"]}
            }
        },
        "claude_command": "claude mcp add spring-graph -- spring-graph mcp",
    }
    if errors:
        result["errors"] = errors
    return result
