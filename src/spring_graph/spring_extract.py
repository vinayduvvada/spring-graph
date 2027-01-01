"""Extract a deterministic knowledge graph from a Spring Boot repository."""

from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import yaml

from spring_graph import java_parser as jp
from spring_graph.derived_queries import (
    describe_derived_query,
    parse_derived_query,
)
from spring_graph.migrations import scan_migrations

SKIP_DIRS = {"target", "build", "node_modules", ".git", ".springgraph"}
INTERESTING_ANNOTATIONS = {
    "RestController", "Controller", "Service", "Repository", "Component",
    "Configuration", "Entity", "Embeddable", "ControllerAdvice",
    "EnableWebSecurity",
}
MAPPING_ANNOTATIONS = {
    "GetMapping": "GET", "PostMapping": "POST", "PutMapping": "PUT",
    "DeleteMapping": "DELETE", "PatchMapping": "PATCH", "RequestMapping": None,
}
RELATION_ANNOTATIONS = {"OneToMany", "ManyToOne", "ManyToMany", "OneToOne"}
REPOSITORY_BASES = {
    "JpaRepository", "CrudRepository", "PagingAndSortingRepository",
    "ListCrudRepository", "ListPagingAndSortingRepository", "Repository",
}
JOB_ANNOTATIONS = {
    "Scheduled": "scheduled",
    "EventListener": "listener",
    "TransactionalEventListener": "transactional_listener",
    "KafkaListener": "kafka_listener",
}
JOB_CONTAINER_ANNOTATIONS = {
    "Schedules": "Scheduled",
    "KafkaListeners": "KafkaListener",
}
SECURITY_ACTIONS = {
    "permitAll", "authenticated", "denyAll", "hasRole", "hasAuthority",
    "hasAnyRole", "hasAnyAuthority", "anonymous", "fullyAuthenticated",
    "rememberMe",
}
PRIMITIVE_TYPES = {
    "String", "Long", "Integer", "int", "long", "boolean", "Boolean",
    "double", "Double", "float", "Float", "byte", "Byte", "short", "Short",
    "char", "Character", "void", "Object", "Class",
}
COLLECTION_TYPES = {"List", "Set", "Collection", "Map", "Optional", "Iterable"}
SENSITIVE_KEY_PARTS = ("password", "secret", "key", "token")
CONDITION_TEXT_LIMIT = 120


def _node_contains(ancestor, node) -> bool:
    """Return True when the node sits inside the ancestor's byte range."""
    return (ancestor.start_byte <= node.start_byte
            and node.end_byte <= ancestor.end_byte)


def _profile_condition_from_call(call, source):
    """Return a profile condition for a matchesProfiles call, or None."""
    name_node = call.child_by_field_name("name")
    if name_node is None:
        return None
    if jp.node_text(name_node, source) != "matchesProfiles":
        return None
    profiles = []
    args_node = jp.child_by_type(call, "argument_list")
    if args_node is not None:
        for child in args_node.children:
            if child.type == "string_literal":
                profiles.append(jp.node_text(child, source).strip('"'))
    if not profiles:
        return None
    return {"kind": "profile", "profiles": profiles, "negated": False}


def _parse_condition_expr(expr, source):
    """Turn one if condition expression into a condition dict."""
    negated = False
    node = expr
    if node.type == "parenthesized_expression":
        named = [child for child in node.children if child.is_named]
        if named:
            node = named[0]
    if node.type == "unary_expression":
        children = node.children
        if children and jp.node_text(children[0], source) == "!":
            negated = True
            named = [child for child in children if child.is_named]
            if named:
                node = named[0]
    if node.type == "method_invocation":
        parsed = _profile_condition_from_call(node, source)
        if parsed is not None:
            parsed["negated"] = negated
            return parsed
    text = jp.node_text(node, source).strip()
    if len(text) > CONDITION_TEXT_LIMIT:
        text = text[:CONDITION_TEXT_LIMIT].rstrip() + "..."
    return {"kind": "text", "text": text, "negated": negated}


def _resolve_profile_variable(name, method_body, source):
    """Resolve a boolean local assigned from matchesProfiles, or None."""
    if method_body is None:
        return None
    for declarator in jp.find_all(method_body, "variable_declarator"):
        name_node = declarator.child_by_field_name("name")
        if name_node is None:
            continue
        if jp.node_text(name_node, source) != name:
            continue
        value = declarator.child_by_field_name("value")
        if value is None:
            continue
        parsed = _parse_condition_expr(value, source)
        if parsed.get("kind") == "profile":
            return parsed
        return None
    return None


def _enclosing_conditions(node, method_body, source):
    """Return condition dicts for each if enclosing the node.

    Conditions run outermost first. A rule in the else branch gets the
    condition negated, so if (prod) records prod for the then branch
    and not prod for the else branch.
    """
    conditions = []
    current = node.parent
    chain = []
    while current is not None:
        chain.append(current)
        current = current.parent
    for ancestor in reversed(chain):
        if ancestor.type != "if_statement":
            continue
        condition_node = ancestor.child_by_field_name("condition")
        consequence = ancestor.child_by_field_name("consequence")
        alternative = ancestor.child_by_field_name("alternative")
        in_consequence = (consequence is not None
                          and _node_contains(consequence, node))
        in_alternative = (alternative is not None
                          and _node_contains(alternative, node))
        if not in_consequence and not in_alternative:
            continue
        if condition_node is None:
            continue
        inner = None
        for child in condition_node.children:
            if child.is_named:
                inner = child
                break
        if inner is None:
            continue
        if inner.type == "identifier":
            resolved = _resolve_profile_variable(
                jp.node_text(inner, source), method_body, source)
            if resolved is not None:
                parsed = resolved
            else:
                parsed = _parse_condition_expr(inner, source)
        else:
            parsed = _parse_condition_expr(inner, source)
        if in_alternative:
            parsed = dict(parsed)
            parsed["negated"] = not parsed.get("negated", False)
        conditions.append(parsed)
    return conditions


def _node_id(kind: str, qualified_name: str) -> str:
    """Return the deterministic node id for a kind and qualified name."""
    return hashlib.sha1(f"{kind}:{qualified_name}".encode("utf-8")).hexdigest()


def _local(tag: str) -> str:
    """Strip any XML namespace from a tag name."""
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def ant_match(pattern: str, path: str) -> bool:
    """Match a path against an Ant style pattern with **, * and {var}."""
    pattern_parts = [part for part in pattern.split("/") if part != ""]
    path_parts = [part for part in path.split("/") if part != ""]
    if pattern == "/":
        return path == "/"
    if not pattern.startswith("/") and path.startswith("/"):
        pattern_parts = [part for part in pattern.split("/") if part != ""]
    memo: dict[tuple[int, int], bool] = {}

    def segment_match(pattern_seg: str, path_seg: str) -> bool:
        regex = ""
        index = 0
        while index < len(pattern_seg):
            char = pattern_seg[index]
            if char == "{":
                end = pattern_seg.find("}", index)
                if end == -1:
                    regex += re.escape(char)
                    index += 1
                else:
                    regex += "[^/]+"
                    index = end + 1
            elif char == "*":
                regex += "[^/]*"
                index += 1
            elif char == "?":
                regex += "[^/]"
                index += 1
            else:
                regex += re.escape(char)
                index += 1
        return re.fullmatch(regex, path_seg) is not None

    def match(pattern_index: int, path_index: int) -> bool:
        key = (pattern_index, path_index)
        if key in memo:
            return memo[key]
        if pattern_index == len(pattern_parts):
            result = path_index == len(path_parts)
        elif pattern_parts[pattern_index] == "**":
            result = False
            for skip in range(path_index, len(path_parts) + 1):
                if match(pattern_index + 1, skip):
                    result = True
                    break
        elif path_index >= len(path_parts):
            result = False
        elif segment_match(pattern_parts[pattern_index], path_parts[path_index]):
            result = match(pattern_index + 1, path_index + 1)
        else:
            result = False
        memo[key] = result
        return result

    return match(0, 0)


def _join_paths(base: str, method_path: str) -> str:
    """Join a class level path and a method level path."""
    base = (base or "").strip()
    method_path = (method_path or "").strip()
    if not base and not method_path:
        return "/"
    if not base:
        return method_path if method_path.startswith("/") else "/" + method_path
    if not method_path:
        return base if base.startswith("/") else "/" + base
    combined = base.rstrip("/") + "/" + method_path.lstrip("/")
    return combined if combined.startswith("/") else "/" + combined


def _string_literals(text: str) -> list[str]:
    """Return the string literal contents found in a text fragment."""
    return re.findall(r'"((?:[^"\\]|\\.)*)"', text)


def _mapping_paths(annotation: dict, node, source: bytes) -> list[str]:
    """Return the path strings carried by a mapping annotation."""
    named = annotation.get("named", {})
    for key in ("value", "path"):
        value = named.get(key)
        if isinstance(value, str):
            return [value]
    positional = annotation.get("positional", [])
    if positional and isinstance(positional[0], str):
        return [positional[0]]
    return _string_literals(jp.node_text(node, source))


def _annotation_node(decl_node, source: bytes, name: str):
    """Return the tree-sitter annotation node with the given name, or None."""
    modifiers = jp.child_by_type(decl_node, "modifiers")
    if modifiers is None:
        return None
    for child in modifiers.children:
        if child.type in ("annotation", "marker_annotation"):
            if jp._annotation_name(child, source) == name:
                return child
    return None


def _redact(key: str, value: str) -> str:
    """Replace the value with a marker when the key names a secret."""
    lowered = key.lower()
    if any(part in lowered for part in SENSITIVE_KEY_PARTS):
        return "<redacted>"
    return value


def _sanitize_datasource_url(value: str) -> str:
    """Keep only the host and database part of a JDBC URL."""
    url = value.split("?", 1)[0].split(";", 1)[0].strip()
    url = re.sub(r"://[^/@]+@", "://", url)
    return url


def _flatten_yaml(data, prefix: str, out: dict):
    """Flatten nested YAML mappings into dotted keys."""
    if isinstance(data, dict):
        for key, value in data.items():
            child_prefix = f"{prefix}.{key}" if prefix else str(key)
            _flatten_yaml(value, child_prefix, out)
    elif isinstance(data, list):
        scalars = [item for item in data if not isinstance(item, (dict, list))]
        if scalars and len(scalars) == len(data):
            out[prefix] = ", ".join(_scalar_text(item) for item in scalars)
        else:
            for index, item in enumerate(data):
                _flatten_yaml(item, f"{prefix}[{index}]", out)
    else:
        out[prefix] = _scalar_text(data)


def _scalar_text(value) -> str:
    """Render a YAML scalar as a plain string."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _find_line_for_key(lines: list[str], key: str) -> int:
    """Find the line mentioning the last segment of a dotted key."""
    segment = key.split(".")[-1].strip("[]0123456789")
    for index, line in enumerate(lines):
        if segment and segment in line:
            return index + 1
    return 1


class _Graph:
    """Mutable node and edge store with deterministic merging."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.edges: dict[tuple, dict] = {}

    def add_node(self, kind, qualified_name, name, rel_file, line, extra):
        """Add a node, merging table columns when the node already exists."""
        node = {
            "id": _node_id(kind, qualified_name),
            "kind": kind,
            "name": name,
            "qualified_name": qualified_name,
            "file": rel_file,
            "line": line,
            "extra": extra,
        }
        existing = self.nodes.get(node["id"])
        if existing is not None:
            if kind == "table":
                merged = list(existing["extra"].get("columns", []))
                for column in extra.get("columns", []):
                    if column not in merged:
                        merged.append(column)
                existing["extra"]["columns"] = merged
            return existing
        self.nodes[node["id"]] = node
        return node

    def add_edge(self, src, dst, kind, extra=None):
        """Add an edge, deduplicated on source, target, kind and extra."""
        extra = extra or {}
        key = (src, dst, kind, json.dumps(extra, sort_keys=True))
        if key not in self.edges:
            self.edges[key] = {"src": src, "dst": dst, "kind": kind, "extra": extra}

    def sorted_nodes(self):
        """Return nodes sorted by qualified name, then kind, then id."""
        return sorted(self.nodes.values(),
                      key=lambda item: (item["qualified_name"], item["kind"], item["id"]))

    def sorted_edges(self):
        """Return edges sorted by source, target, kind, then extra."""
        return sorted(self.edges.values(),
                      key=lambda item: (item["src"], item["dst"], item["kind"],
                                        json.dumps(item["extra"], sort_keys=True)))


class _ClassInfo:
    """Parsed facts about one Java class or interface."""

    def __init__(self, path: Path, rel: str, node, source: bytes):
        self.path = path
        self.rel = rel
        self.node = node
        self.source = source
        self.info = jp.class_info(node, source)
        self.simple = self.info["name"]
        self.package = ""
        self.annotations = self.info["annotation_names"]
        self.methods: list[dict] = []
        self.constructors: list[dict] = []
        self.fields: dict[str, dict] = {}
        self.field_order: list[str] = []


def _collect_java_files(root: Path) -> list[Path]:
    """Return the sorted list of Java files under a root, skipping build dirs."""
    files = []
    for path in sorted(root.rglob("*.java")):
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        files.append(path)
    return files


def _collect_files(root: Path) -> list[str]:
    """Return the sorted repo-relative paths of every scanned file."""
    allowed = {".java", ".properties", ".yml", ".yaml", ".xml", ".sql"}
    found = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        if path.name in ("pom.xml", "build.gradle"):
            found.append(path.relative_to(root).as_posix())
        elif path.suffix.lower() in allowed:
            found.append(path.relative_to(root).as_posix())
    return sorted(found)


def _repository_entity(class_node, source: bytes):
    """Return (base name, entity simple name) for a repository interface.

    Every extended interface is checked, so a repository that also
    extends a specification or fragment interface still resolves to
    its Spring Data base and entity type.
    """
    fallback = (None, None)
    for child in class_node.children:
        if child.type != "extends_interfaces":
            continue
        type_list = jp.child_by_type(child, "type_list")
        items = type_list.children if type_list is not None else child.children
        for item in items:
            if item.type == "generic_type":
                base_node = jp.child_by_type(item, "type_identifier")
                base = jp.node_text(base_node, source) \
                    if base_node is not None else ""
                entity = ""
                args_node = jp.child_by_type(item, "type_arguments")
                if args_node is not None:
                    for arg in args_node.children:
                        if arg.type in ("type_identifier",
                                        "scoped_type_identifier"):
                            entity = jp.node_text(arg, source).split(".")[-1]
                            break
                if base in REPOSITORY_BASES:
                    return base, entity
                if fallback[0] is None:
                    fallback = (base, entity)
            elif item.type == "type_identifier":
                base = jp.node_text(item, source)
                if base in REPOSITORY_BASES:
                    return base, ""
                if fallback[0] is None:
                    fallback = (base, "")
    return fallback


def _snake_case(name: str) -> str:
    """Convert a camel-case property name to a snake-case column name."""
    step = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", step).lower()


def _annotation_string(annotations, name, key="name"):
    """Return a string value from an annotation dict list, or None."""
    for item in annotations:
        if item["name"] != name:
            continue
        value = item["named"].get(key)
        if value is None and item["positional"]:
            value = item["positional"][0]
        return value if isinstance(value, str) and value else None
    return None


def _expand_job_annotations(annotations, decl_node, source: bytes):
    """Return job annotation dicts, expanding container annotations.

    Repeatable containers such as @Schedules and @KafkaListeners hold
    nested annotations that the flat annotation list does not surface,
    so each nested annotation becomes its own job entry.
    """
    expanded = []
    for annotation in annotations:
        name = annotation["name"]
        if name in JOB_ANNOTATIONS:
            expanded.append(annotation)
        elif name in JOB_CONTAINER_ANNOTATIONS:
            inner_name = JOB_CONTAINER_ANNOTATIONS[name]
            container = _annotation_node(decl_node, source, name)
            if container is None:
                continue
            for nested in jp.find_all(container, "annotation"):
                if nested is container:
                    continue
                if jp._annotation_name(nested, source) != inner_name:
                    continue
                args = jp.annotation_arguments(nested, source)
                expanded.append({"name": inner_name,
                                 "named": args["named"],
                                 "positional": args["positional"]})
    return expanded


def _annotation_values(annotation: dict, *keys: str) -> list:
    """Return raw values for the first present key, or positional values."""
    named = annotation.get("named", {})
    for key in keys:
        if key in named:
            return [named[key]]
    return list(annotation.get("positional", []))


def _string_values(value) -> list[str]:
    """Return string contents from a scalar or array annotation value."""
    if isinstance(value, str):
        literals = _string_literals("{" + value + "}") \
            if value.strip().startswith("{") else None
        if literals is not None:
            return literals
        return [value] if value else []
    if value is None or isinstance(value, bool):
        return []
    return [str(value)]


def _class_literal_names(value) -> list[str]:
    """Return simple class names from class literal annotation values."""
    names = []
    items = value if isinstance(value, list) else [value]
    for item in items:
        for match in re.findall(r"([\w.]+)\.class\b", str(item)):
            names.append(match.split(".")[-1])
    return names


def _is_constant_ref(value: str) -> bool:
    """Return True for a constant reference like Topics.ORDERS."""
    return bool(re.fullmatch(r"[A-Za-z_][\w]*(\.[A-Z_][\w]*)+", value)) \
        and "${" not in value


def _rate_text(value, time_unit) -> str:
    """Render a rate or delay, with a unit only for plain numbers."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        unit = (time_unit or "ms").lower()
        return f"{value} {unit}"
    return str(value)


def _job_description(extra: dict) -> str:
    """Return a one line human description of a job node."""
    kind = extra["kind"]
    if kind == "scheduled":
        if extra.get("cron"):
            text = f"cron '{extra['cron']}'"
            if extra.get("zone"):
                text += f" zone {extra['zone']}"
        elif extra.get("fixed_rate") is not None:
            text = "every " + _rate_text(extra["fixed_rate"],
                                         extra.get("time_unit"))
        elif extra.get("fixed_delay") is not None:
            text = (_rate_text(extra["fixed_delay"],
                               extra.get("time_unit"))
                    + " after the previous run finishes")
        else:
            text = "scheduled"
        if extra.get("initial_delay") is not None:
            text += f", first run after {extra['initial_delay']}"
        return text
    if kind in ("listener", "transactional_listener"):
        events = extra.get("event_types") or []
        text = "listens for " + (", ".join(events) if events else "events")
        if kind == "transactional_listener":
            phase = (extra.get("phase") or "AFTER_COMMIT").lower() \
                .replace("_", " ")
            text += f" ({phase})"
        if extra.get("condition"):
            text += f" when {extra['condition']}"
        return text
    if kind == "kafka_listener":
        if extra.get("topics") or extra.get("topic_refs"):
            names = list(extra.get("topics") or []) + \
                list(extra.get("topic_refs") or [])
            text = "consumes topics " + ", ".join(names)
        elif extra.get("topic_pattern"):
            text = f"consumes topics matching {extra['topic_pattern']}"
        else:
            text = "consumes Kafka topics"
        details = []
        if extra.get("group_id"):
            details.append(f"group {extra['group_id']}")
        if extra.get("concurrency"):
            details.append(f"concurrency {extra['concurrency']}")
        if details:
            text += " (" + ", ".join(details) + ")"
        return text
    return kind


def _parse_pom(path: Path, rel: str, graph: _Graph):
    """Record build coordinates from a pom.xml file."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return
    children = { _local(child.tag): child for child in root }
    values: dict[str, str] = {}
    if "groupId" in children and children["groupId"].text:
        values["build.groupId"] = children["groupId"].text.strip()
    if "artifactId" in children and children["artifactId"].text:
        values["build.artifactId"] = children["artifactId"].text.strip()
    if "version" in children and children["version"].text:
        values["build.version"] = children["version"].text.strip()
    parent = children.get("parent")
    if parent is not None:
        parent_children = {_local(child.tag): child for child in parent}
        artifact = parent_children.get("artifactId")
        version = parent_children.get("version")
        if artifact is not None and artifact.text == "spring-boot-starter-parent":
            if version is not None and version.text:
                values["build.springBootVersion"] = version.text.strip()
    properties = children.get("properties")
    if properties is not None:
        for child in properties:
            name = _local(child.tag)
            if name in ("java.version", "maven.compiler.release",
                        "maven.compiler.source") and child.text:
                values["build.javaVersion"] = child.text.strip()
    dependencies = children.get("dependencies")
    if dependencies is not None:
        for dependency in dependencies:
            if _local(dependency.tag) != "dependency":
                continue
            parts = {_local(child.tag): (child.text or "").strip()
                     for child in dependency}
            artifact = parts.get("artifactId", "")
            if not artifact:
                continue
            coordinate = parts.get("groupId", "")
            coordinate = f"{coordinate}:{artifact}" if coordinate else artifact
            if parts.get("version"):
                coordinate = f"{coordinate}:{parts['version']}"
            values[f"build.dependency.{artifact}"] = coordinate
    for key, value in values.items():
        graph.add_node("config", key, key, rel, 1,
                       {"value": value, "source": rel})


def _parse_gradle(path: Path, rel: str, graph: _Graph):
    """Record build coordinates from a build.gradle file with regexes."""
    text = path.read_text(encoding="utf-8", errors="replace")
    values: dict[str, str] = {}
    group = re.search(r"^\s*group\s*=\s*['\"]([^'\"]+)['\"]", text, flags=re.M)
    if group:
        values["build.groupId"] = group.group(1)
    version = re.search(r"^\s*version\s*=\s*['\"]([^'\"]+)['\"]", text, flags=re.M)
    if version:
        values["build.version"] = version.group(1)
    boot = re.search(
        r"id\s*\(?\s*['\"]org\.springframework\.boot['\"]\s*\)?\s*"
        r"version\s+['\"]([^'\"]+)['\"]", text)
    if boot:
        values["build.springBootVersion"] = boot.group(1)
    java_version = re.search(
        r"languageVersion\s*=\s*JavaLanguageVersion\.of\(\s*(\d+)\s*\)", text)
    if not java_version:
        java_version = re.search(
            r"sourceCompatibility\s*=\s*['\"]?(?:JavaVersion\.VERSION_|1\.)?(\d+)['\"]?",
            text)
    if java_version:
        values["build.javaVersion"] = java_version.group(1)
    for match in re.finditer(
            r"(?:implementation|api|compileOnly|runtimeOnly|testImplementation)"
            r"\s*\(?\s*['\"]([^'\"]+)['\"]", text):
        coordinate = match.group(1)
        parts = coordinate.split(":")
        if len(parts) >= 2:
            values[f"build.dependency.{parts[1]}"] = coordinate
    for key, value in values.items():
        graph.add_node("config", key, key, rel, 1,
                       {"value": value, "source": rel})


def _parse_properties(path: Path, rel: str, graph: _Graph):
    """Record config nodes from an application properties file."""
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for index, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        key = key.strip()
        value = value.strip()
        if key == "spring.datasource.url":
            value = _sanitize_datasource_url(value)
        value = _redact(key, value)
        graph.add_node("config", key, key, rel, index + 1,
                       {"value": value, "source": rel})


def _parse_yaml_config(path: Path, rel: str, graph: _Graph):
    """Record config nodes from an application YAML file."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
    except yaml.YAMLError:
        return
    if not isinstance(data, dict):
        return
    flat: dict[str, str] = {}
    _flatten_yaml(data, "", flat)
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    for key, value in flat.items():
        if key == "spring.datasource.url":
            value = _sanitize_datasource_url(value)
        value = _redact(key, value)
        line = _find_line_for_key(lines, key)
        graph.add_node("config", key, key, rel, line,
                       {"value": value, "source": rel})


def scan_repository(root: Path) -> dict:
    """Scan a repository root and return nodes, edges, and files."""
    root = Path(root)
    graph = _Graph()
    files = _collect_files(root)

    java_files = _collect_java_files(root)
    classes: list[_ClassInfo] = []
    by_qn: dict[str, _ClassInfo] = {}
    by_simple: dict[str, list[str]] = {}
    for path in java_files:
        rel = path.relative_to(root).as_posix()
        tree, source = jp.parse_file(path)
        package = jp.get_package(tree.root_node, source)
        imports = jp.get_imports(tree.root_node, source)
        import_map: dict[str, str] = {}
        for item in imports:
            if item.endswith(".*"):
                continue
            import_map[item.split(".")[-1]] = item
        for class_node in jp.find_class_nodes(tree.root_node):
            info = _ClassInfo(path, rel, class_node, source)
            info.package = package
            info.import_map = import_map  # type: ignore[attr-defined]
            qualified = f"{package}.{info.simple}" if package else info.simple
            info.qualified_name = qualified  # type: ignore[attr-defined]
            for method_node in jp.find_methods(class_node, source):
                if method_node.type == "constructor_declaration":
                    params = jp.get_parameters(method_node, source)
                    info.constructors.append({
                        "node": method_node, "parameters": params,
                        "line": jp.node_line(method_node),
                    })
                else:
                    method = jp.method_info(method_node, source)
                    method["node"] = method_node
                    method["qualified_name"] = f"{qualified}.{method['name']}"
                    info.methods.append(method)
            for field_node in jp.find_fields(class_node, source):
                for entry in jp.field_info(field_node, source):
                    info.fields[entry["name"]] = entry
                    info.field_order.append(entry["name"])
            classes.append(info)
            by_qn[qualified] = info
            by_simple.setdefault(info.simple, []).append(qualified)

    def resolve_type(simple: str, info: _ClassInfo):
        """Resolve a simple type name to a qualified name in the repo."""
        if not simple:
            return None
        if simple in PRIMITIVE_TYPES:
            return None
        if simple in info.import_map:
            candidate = info.import_map[simple]
            if candidate in by_qn:
                return candidate
        same_package = f"{info.package}.{simple}" if info.package else simple
        if same_package in by_qn:
            return same_package
        candidates = by_simple.get(simple, [])
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            for candidate in candidates:
                if candidate.startswith(info.package + "."):
                    return candidate
            return candidates[0]
        return None

    def resolve_simple(simple: str, package: str, import_map: dict):
        """Resolve a simple name using a package and import map."""
        if not simple or simple in PRIMITIVE_TYPES:
            return None
        if simple in import_map and import_map[simple] in by_qn:
            return import_map[simple]
        same_package = f"{package}.{simple}" if package else simple
        if same_package in by_qn:
            return same_package
        candidates = by_simple.get(simple, [])
        return candidates[0] if len(candidates) == 1 else None

    def entity_table(info):
        """Return the table an entity class maps to."""
        table_ann = jp.get_annotation(info.node, info.source, "Table")
        if table_ann is not None:
            name = table_ann["named"].get("name") or (
                table_ann["positional"][0] if table_ann["positional"]
                else None)
            if isinstance(name, str) and name:
                return name
        return info.simple

    def property_tree(qualified_name, table_override=None, depth=0,
                      seen=()):
        """Build the resolvable property tree for an entity class.

        Each property records the entity that declares it, the table
        and column it maps to when it is the leaf of a path, and its
        child properties for nested paths like customer.email.
        Superclass properties are inherited, embedded properties keep
        the owning table, and relation properties resolve into the
        target entity. Cycles stop at the repeated class.
        """
        info = by_qn.get(qualified_name)
        if info is None or qualified_name in seen:
            return {}
        own_table = table_override
        if own_table is None and "Entity" in info.annotations:
            own_table = entity_table(info)
        properties: dict[str, dict] = {}
        if info.info["superclass"]:
            superclass_qn = resolve_type(info.info["superclass"], info)
            if superclass_qn is not None:
                properties.update(property_tree(
                    superclass_qn, table_override=own_table, depth=depth,
                    seen=seen + (qualified_name,)))

        def add_property(name, type_text, annotations):
            """Record one field or getter property in the tree."""
            annotation_names = {item["name"] for item in annotations}
            if "Transient" in annotation_names:
                return
            raw_type = jp.type_base(type_text or "")
            is_collection = raw_type in COLLECTION_TYPES
            target_simple = raw_type
            if is_collection:
                target_simple = jp.type_base(
                    jp.generic_argument(type_text or ""))
            target_qn = resolve_type(target_simple, info)
            target_info = by_qn.get(target_qn) if target_qn else None
            target_is_entity = bool(
                target_info and "Entity" in target_info.annotations)
            is_embedded = "Embedded" in annotation_names
            children = {}
            if target_qn is not None and depth < 4:
                child_table = own_table if (
                    is_embedded or not target_is_entity) else None
                children = property_tree(
                    target_qn, table_override=child_table,
                    depth=depth + 1, seen=seen + (qualified_name,))
            column = _annotation_string(annotations, "Column") or \
                _annotation_string(annotations, "JoinColumn")
            if column is None:
                if is_collection or is_embedded:
                    column = None
                elif target_is_entity:
                    column = _snake_case(name) + "_id"
                elif children:
                    column = None
                else:
                    column = _snake_case(name)
            if is_collection and target_is_entity:
                leaf_table = entity_table(target_info)
            else:
                leaf_table = own_table
            properties[name] = {
                "entity": qualified_name,
                "table": leaf_table,
                "column": column,
                "children": children,
                "type": type_text,
                "relation": bool(
                    annotation_names & RELATION_ANNOTATIONS
                    or target_is_entity),
            }

        for field_node in jp.find_fields(info.node, info.source):
            modifiers = jp.child_by_type(field_node, "modifiers")
            modifier_text = jp.node_text(modifiers, info.source) \
                if modifiers is not None else ""
            if re.search(r"\b(static|transient)\b", modifier_text):
                continue
            for entry in jp.field_info(field_node, info.source):
                add_property(entry["name"], entry["type"],
                             entry["annotations"])
        for method in info.methods:
            if method["parameters"] or not method.get("return_type"):
                continue
            name = method["name"]
            if name.startswith("get") and len(name) > 3 and name != "getClass":
                property_name = name[3:]
            elif name.startswith("is") and len(name) > 2:
                property_name = name[2:]
            else:
                continue
            if len(property_name) > 1 and property_name[1].isupper():
                pass
            else:
                property_name = (property_name[0].lower()
                                 + property_name[1:])
            if property_name not in properties:
                add_property(property_name, method["return_type"],
                             method["annotations"])
        return properties

    derived_fields_cache: dict[str, dict] = {}

    def repository_info(info, seen=()):
        """Return (is_repository, entity qualified name) for an interface.

        A custom base interface in the repo that itself extends a
        Spring Data base counts, so a repository extending
        BaseRepository<Order, Long> still resolves to Order.
        """
        if not info.info["is_interface"]:
            return False, None
        base, entity_simple = _repository_entity(info.node, info.source)
        if base in REPOSITORY_BASES:
            entity_qn = resolve_type(entity_simple, info) \
                if entity_simple else None
            return True, entity_qn
        if base and base not in seen:
            base_qn = resolve_type(base, info)
            base_info = by_qn.get(base_qn) if base_qn else None
            if base_info is not None and base_info is not info:
                inner_is_repo, inner_entity = repository_info(
                    base_info, seen + (base,))
                if inner_is_repo:
                    entity_qn = resolve_type(entity_simple, info) \
                        if entity_simple else None
                    return True, entity_qn or inner_entity
        return False, None

    def add_job(info, method_name, method_qn, line, annotation,
                parameters, class_level=False, total_on_method=1,
                index=0):
        """Add one job node with edges to its bean, event, and topics."""
        qualified = info.qualified_name
        name = annotation["name"]
        kind = JOB_ANNOTATIONS[name]
        named = annotation.get("named", {})
        extra = {
            "kind": kind,
            "annotation": name,
            "class": qualified,
            "class_name": info.simple,
            "method": method_name,
            "schedule": None,
            "event_type": None,
            "event_types": [],
            "event_type_qn": None,
            "topics": [],
            "topic_pattern": None,
            "group_id": None,
            "condition": None,
            "phase": None,
        }
        if class_level:
            extra["class_level"] = True
        event_names: list[str] = []
        if kind == "scheduled":
            def sched_value(*keys):
                for key in keys:
                    if key in named:
                        return named[key]
                return None

            extra["cron"] = sched_value("cron")
            extra["zone"] = sched_value("zone")
            extra["fixed_rate"] = sched_value("fixedRate",
                                              "fixedRateString")
            extra["fixed_delay"] = sched_value("fixedDelay",
                                               "fixedDelayString")
            extra["initial_delay"] = sched_value("initialDelay",
                                                 "initialDelayString")
            time_unit = sched_value("timeUnit")
            extra["time_unit"] = str(time_unit).split(".")[-1] \
                if time_unit else None
            for key in ("cron", "fixed_rate", "fixed_delay"):
                if extra[key] is not None:
                    extra["schedule"] = str(extra[key])
                    break
        elif kind in ("listener", "transactional_listener"):
            for value in _annotation_values(annotation, "classes",
                                            "value"):
                event_names.extend(_class_literal_names(value))
            if not event_names and parameters:
                param_type = jp.type_base(parameters[0]["type"])
                if param_type:
                    event_names.append(param_type)
            extra["condition"] = named.get("condition") or None
            if kind == "transactional_listener":
                phase = named.get("phase")
                extra["phase"] = str(phase).split(".")[-1] \
                    if phase else "AFTER_COMMIT"
                extra["fallback_execution"] = bool(
                    named.get("fallbackExecution", False))
        elif kind == "kafka_listener":
            topics: list[str] = []
            topic_refs: list[str] = []
            for value in _annotation_values(annotation, "topics",
                                            "value"):
                for topic in _string_values(value):
                    if _is_constant_ref(topic):
                        topic_refs.append(topic)
                    elif topic not in topics:
                        topics.append(topic)
            extra["topics"] = topics
            if topic_refs:
                extra["topic_refs"] = topic_refs
            pattern = named.get("topicPattern")
            extra["topic_pattern"] = str(pattern) if pattern else None
            group_id = named.get("groupId")
            extra["group_id"] = str(group_id) if group_id else None
            for key, field in (("id", "listener_id"),
                               ("concurrency", "concurrency"),
                               ("containerFactory", "container_factory"),
                               ("clientIdPrefix", "client_id_prefix")):
                if named.get(key) is not None:
                    extra[field] = str(named[key])
            if parameters:
                extra["payload_type"] = parameters[0]["type"] or None
        if event_names:
            extra["event_types"] = event_names
            extra["event_type"] = event_names[0]
            resolved = resolve_type(event_names[0], info)
            extra["event_type_qn"] = resolved
        extra["description"] = _job_description(extra)
        job_qn = method_qn if total_on_method == 1 else \
            f"{method_qn}#{name}[{index}]"
        job_node = graph.add_node("job", job_qn, method_name, info.rel,
                                  line, extra)
        job_id = job_node["id"]
        if method_qn != qualified:
            graph.add_edge(_node_id("method", method_qn), job_id,
                           "has_job")
        graph.add_edge(job_id, _node_id("class", qualified),
                       "declared_in")
        for event_name in event_names:
            event_qn = resolve_type(event_name, info)
            if event_qn is not None:
                event_info = by_qn.get(event_qn)
                if event_info is not None:
                    event_classes_pending[event_qn] = event_info
                graph.add_edge(job_id, _node_id("class", event_qn),
                               "listens_to", {"event": event_name})
            else:
                target = info.import_map.get(event_name, event_name)
                graph.add_edge(job_id, _node_id("class", target),
                               "listens_to",
                               {"event": event_name, "unresolved": True})
        for topic in extra["topics"]:
            graph.add_node("topic", topic, topic, info.rel, line,
                           {"placeholder": "${" in topic})
            graph.add_edge(job_id, _node_id("topic", topic), "consumes")
        return job_node

    endpoints: list[dict] = []
    security_rules: list[dict] = []
    calls_pending: list[tuple] = []
    event_classes_pending: dict[str, _ClassInfo] = {}

    for info in classes:
        source = info.source
        qualified = info.qualified_name
        is_repo, repo_entity_qn = repository_info(info)
        class_annotations = set(info.annotations)
        class_transactional = "Transactional" in class_annotations
        has_endpoint = any(
            any(name in MAPPING_ANNOTATIONS for name in method["annotation_names"])
            for method in info.methods)
        class_job_annotations = _expand_job_annotations(
            info.info["annotations"], info.node, source)
        class_kafka = [item for item in class_job_annotations
                       if item["name"] == "KafkaListener"]
        has_job = bool(class_kafka) or any(
            any(name in JOB_ANNOTATIONS
                or name in JOB_CONTAINER_ANNOTATIONS
                or name == "KafkaHandler"
                for name in method["annotation_names"])
            for method in info.methods)
        has_bean = any("Bean" in method["annotation_names"]
                       for method in info.methods)
        emit_class = bool(class_annotations & INTERESTING_ANNOTATIONS) or is_repo \
            or has_endpoint or has_job or has_bean or class_transactional
        if not emit_class:
            continue
        superclass_qn = None
        if info.info["superclass"]:
            superclass_qn = resolve_type(info.info["superclass"], info) \
                or info.info["superclass"]
        interface_qns = []
        for interface_name in info.info["interfaces"]:
            interface_qns.append(resolve_type(interface_name, info)
                                 or interface_name)
        class_node = graph.add_node(
            "class", qualified, info.simple, info.rel, info.info["line"],
            {"annotations": list(info.annotations),
             "superclass": superclass_qn,
             "interfaces": interface_qns,
             "transactional": class_transactional})
        class_id = class_node["id"]
        if superclass_qn and superclass_qn in by_qn:
            graph.add_edge(class_id, _node_id("class", superclass_qn), "extends")
        for interface_qn in interface_qns:
            if interface_qn in by_qn:
                graph.add_edge(class_id, _node_id("class", interface_qn),
                               "implements")

        class_mapping_path = ""
        class_mapping = None
        for annotation in info.info["annotations"]:
            if annotation["name"] == "RequestMapping":
                class_mapping = annotation
                break
        if class_mapping is not None:
            paths = _mapping_paths(class_mapping,
                                   _annotation_node(info.node, source,
                                                    "RequestMapping"), source)
            if paths:
                class_mapping_path = paths[0]

        entity_node = None
        entity_id = None
        table_name = None
        if "Entity" in class_annotations:
            table_ann = jp.get_annotation(info.node, source, "Table")
            if table_ann is not None:
                table_name = table_ann["named"].get("name") \
                    or (table_ann["positional"][0]
                        if table_ann["positional"] else None)
            table_name = table_name or info.simple
            entity_node = graph.add_node(
                "entity", qualified, info.simple, info.rel, info.info["line"],
                {"table": table_name})
            entity_id = entity_node["id"]
            columns: list[str] = []
            for field_name in info.field_order:
                field = info.fields[field_name]
                field_annotations = {item["name"]: item
                                     for item in field["annotations"]}
                column_ann = field_annotations.get("Column")
                if column_ann is not None:
                    column_name = column_ann["named"].get("name") \
                        or (column_ann["positional"][0]
                            if column_ann["positional"] else None)
                    if column_name:
                        columns.append(column_name)
            graph.add_node("table", table_name, table_name, info.rel,
                           info.info["line"], {"columns": columns})
            graph.add_edge(entity_id, _node_id("table", table_name), "maps_to")
            for field_name in info.field_order:
                field = info.fields[field_name]
                for item in field["annotations"]:
                    if item["name"] in RELATION_ANNOTATIONS:
                        raw_type = jp.type_base(field["type"])
                        target_simple = raw_type
                        if raw_type in COLLECTION_TYPES:
                            target_simple = jp.type_base(
                                jp.generic_argument(field["type"]))
                        target_qn = resolve_type(target_simple, info)
                        if target_qn is not None:
                            graph.add_edge(
                                entity_id, _node_id("entity", target_qn),
                                "relates_to", {"relation": item["name"]})
                        break

        if is_repo:
            repo_node = graph.add_node(
                "repository", qualified, info.simple, info.rel,
                info.info["line"], {"entity": repo_entity_qn})
            if repo_entity_qn is not None:
                graph.add_edge(repo_node["id"],
                               _node_id("entity", repo_entity_qn), "manages")

        for method in info.methods:
            method_qn = method["qualified_name"]
            method_annotations = method["annotation_names"]
            transactional = "Transactional" in method_annotations \
                or class_transactional
            derived = None
            if is_repo and method.get("body") is None \
                    and "Query" not in method_annotations:
                fields = None
                if repo_entity_qn is not None:
                    if repo_entity_qn not in derived_fields_cache:
                        derived_fields_cache[repo_entity_qn] = \
                            property_tree(repo_entity_qn)
                    fields = derived_fields_cache[repo_entity_qn] or None
                derived = parse_derived_query(
                    method["name"], fields, method["parameters"])
                if derived is not None:
                    entity_info = by_qn.get(repo_entity_qn) \
                        if repo_entity_qn else None
                    derived["repository"] = qualified
                    derived["repository_name"] = info.simple
                    derived["entity"] = repo_entity_qn
                    derived["entity_name"] = entity_info.simple \
                        if entity_info is not None else None
                    derived["return_type"] = method.get("return_type")
                    tables = []
                    if entity_info is not None \
                            and "Entity" in entity_info.annotations:
                        tables.append(entity_table(entity_info))
                    columns = []
                    for item in derived["conditions"] \
                            + derived["order_by"]:
                        if item.get("table") and \
                                item["table"] not in tables:
                            tables.append(item["table"])
                        if item.get("table") and item.get("column"):
                            label = f"{item['table']}.{item['column']}"
                            if label not in columns:
                                columns.append(label)
                    derived["tables"] = sorted(tables)
                    derived["columns"] = sorted(columns)
                    derived["description"] = describe_derived_query(derived)
            method_extra = {"annotations": list(method_annotations),
                            "transactional": transactional}
            if derived is not None:
                method_extra["derived_query"] = {
                    "action": derived["action"],
                    "distinct": derived["distinct"],
                    "limit": derived["limit"],
                    "conditions": derived["conditions"],
                    "order_by": derived["order_by"],
                    "tables": derived["tables"],
                    "columns": derived["columns"],
                    "resolved": derived["resolved"],
                    "description": derived["description"],
                }
            method_node = graph.add_node(
                "method", method_qn, method["name"], info.rel, method["line"],
                method_extra)
            method_id = method_node["id"]

            mapping_name = None
            mapping_ann = None
            for annotation in method["annotations"]:
                if annotation["name"] in MAPPING_ANNOTATIONS:
                    mapping_name = annotation["name"]
                    mapping_ann = annotation
                    break
            if mapping_name is not None:
                http_method = MAPPING_ANNOTATIONS[mapping_name]
                if mapping_name == "RequestMapping":
                    named = mapping_ann["named"]
                    raw_method = named.get("method")
                    if isinstance(raw_method, str) and "." in raw_method:
                        http_method = raw_method.split(".")[-1]
                    elif isinstance(raw_method, str):
                        http_method = raw_method
                    else:
                        http_method = "GET"
                ann_node = _annotation_node(method["node"], source, mapping_name)
                paths = _mapping_paths(mapping_ann, ann_node, source) \
                    if ann_node is not None else []
                method_path = paths[0] if paths else ""
                full_path = _join_paths(class_mapping_path, method_path)
                path_vars: list[str] = []
                params: list[str] = []
                for param in method["parameters"]:
                    param_annotations = {item["name"]: item
                                         for item in param["annotations"]}
                    if "PathVariable" in param_annotations:
                        ann = param_annotations["PathVariable"]
                        name = ann["named"].get("value") \
                            or ann["named"].get("name") \
                            or (ann["positional"][0]
                                if ann["positional"] else None) \
                            or param["name"]
                        path_vars.append(name)
                    if "RequestParam" in param_annotations:
                        ann = param_annotations["RequestParam"]
                        name = ann["named"].get("value") \
                            or ann["named"].get("name") \
                            or (ann["positional"][0]
                                if ann["positional"] else None) \
                            or param["name"]
                        params.append(name)
                pre_authorize = None
                pre_ann = jp.get_annotation(method["node"], source, "PreAuthorize")
                if pre_ann is not None:
                    if pre_ann["positional"]:
                        pre_authorize = str(pre_ann["positional"][0])
                    elif pre_ann["named"].get("value"):
                        pre_authorize = str(pre_ann["named"]["value"])
                endpoint_qn = f"{method_qn}:{http_method}:{full_path}"
                endpoint_node = graph.add_node(
                    "endpoint", endpoint_qn, method["name"], info.rel,
                    method["line"],
                    {"http_method": http_method, "path": full_path,
                     "method": method["name"], "class": qualified,
                     "path_vars": path_vars, "params": params,
                     "pre_authorize": pre_authorize})
                endpoints.append({
                    "id": endpoint_node["id"], "http_method": http_method,
                    "path": full_path,
                })
                graph.add_edge(endpoint_node["id"], method_id, "handles")

            job_annotations = _expand_job_annotations(
                method["annotations"], method["node"], source)
            if class_kafka and "KafkaHandler" in method_annotations \
                    and not any(item["name"] == "KafkaListener"
                                for item in job_annotations):
                job_annotations = job_annotations + class_kafka
                for index, annotation in enumerate(job_annotations):
                    add_job(info, method["name"], method_qn,
                            method["line"], annotation,
                            method["parameters"],
                            class_level=annotation in class_kafka,
                            total_on_method=len(job_annotations),
                            index=index)
            else:
                for index, annotation in enumerate(job_annotations):
                    add_job(info, method["name"], method_qn,
                            method["line"], annotation,
                            method["parameters"],
                            total_on_method=len(job_annotations),
                            index=index)

            if "Bean" in method_annotations and "Configuration" in class_annotations:
                bean_ann = jp.get_annotation(method["node"], source, "Bean")
                bean_name = method["name"]
                if bean_ann is not None:
                    named = bean_ann["named"]
                    bean_name = named.get("name") or named.get("value") \
                        or (bean_ann["positional"][0]
                            if bean_ann["positional"] else None) \
                        or method["name"]
                    bean_name = str(bean_name)
                bean_qn = f"{qualified}.{bean_name}"
                return_type = method.get("return_type") or ""
                bean_type = jp.type_base(return_type)
                bean_node = graph.add_node(
                    "bean", bean_qn, bean_name, info.rel, method["line"],
                    {"type": bean_type, "config_class": qualified})
                graph.add_edge(class_id, bean_node["id"], "defines_bean")
                type_qn = resolve_type(bean_type, info)
                if type_qn is not None:
                    graph.add_edge(bean_node["id"],
                                   _node_id("class", type_qn), "of_type")

            query_ann = jp.get_annotation(method["node"], source, "Query")
            if query_ann is not None:
                sql = query_ann["named"].get("value") \
                    or (query_ann["positional"][0]
                        if query_ann["positional"] else None)
                if isinstance(sql, str):
                    for table in re.findall(
                            r"\b(?:FROM|JOIN)\s+\"?([\w]+)\"?",
                            sql, flags=re.I):
                        graph.add_node("table", table, table, info.rel,
                                       method["line"], {"columns": []})
                        graph.add_edge(method_id, _node_id("table", table),
                                       "queries_table", {"weak": True})

            if derived is not None:
                signature = ",".join(
                    param["type"] for param in method["parameters"])
                derived_node = graph.add_node(
                    "derived_query", f"{method_qn}({signature})",
                    method["name"], info.rel, method["line"], derived)
                graph.add_edge(method_id, derived_node["id"],
                               "has_derived_query")
                graph.add_edge(derived_node["id"],
                               _node_id("repository", qualified),
                               "declared_in")
                if repo_entity_qn is not None:
                    graph.add_edge(derived_node["id"],
                                   _node_id("entity", repo_entity_qn),
                                   "queries_entity")
                for table in derived["tables"]:
                    table_columns = [
                        label.split(".", 1)[1]
                        for label in derived["columns"]
                        if label.startswith(table + ".")]
                    graph.add_node("table", table, table, info.rel,
                                   method["line"],
                                   {"columns": table_columns})
                    graph.add_edge(derived_node["id"],
                                   _node_id("table", table),
                                   "queries_table")
                    graph.add_edge(method_id, _node_id("table", table),
                                   "queries_table",
                                   {"derived_query": method["name"]})

        if class_kafka and not any(
                "KafkaHandler" in method["annotation_names"]
                or "KafkaListener" in method["annotation_names"]
                for method in info.methods):
            for index, annotation in enumerate(class_kafka):
                add_job(info, info.simple, qualified, info.info["line"],
                        annotation, [], class_level=True,
                        total_on_method=len(class_kafka), index=index)

        for constructor in info.constructors:
            for param in constructor["parameters"]:
                raw_type = jp.type_base(param["type"])
                if raw_type in COLLECTION_TYPES:
                    raw_type = jp.type_base(jp.generic_argument(param["type"]))
                if not raw_type or raw_type in PRIMITIVE_TYPES:
                    continue
                target_qn = resolve_type(raw_type, info)
                if target_qn is not None:
                    graph.add_edge(class_id, _node_id("class", target_qn),
                                   "injects")
                else:
                    graph.add_edge(class_id, _node_id("class", raw_type),
                                   "injects", {"unresolved": True})
        for field_name in info.field_order:
            field = info.fields[field_name]
            if not any(item["name"] == "Autowired"
                       for item in field["annotations"]):
                continue
            raw_type = jp.type_base(field["type"])
            if raw_type in COLLECTION_TYPES:
                raw_type = jp.type_base(jp.generic_argument(field["type"]))
            if not raw_type or raw_type in PRIMITIVE_TYPES:
                continue
            target_qn = resolve_type(raw_type, info)
            if target_qn is not None:
                graph.add_edge(class_id, _node_id("class", target_qn), "injects")
            else:
                graph.add_edge(class_id, _node_id("class", raw_type),
                               "injects", {"unresolved": True})

        for method in info.methods:
            body = method.get("body")
            if body is None:
                continue
            var_types: dict[str, str] = {}
            for field_name, field in info.fields.items():
                var_types[field_name] = jp.type_base(field["type"])
            for constructor in info.constructors:
                for param in constructor["parameters"]:
                    var_types[param["name"]] = jp.type_base(param["type"])
            for param in method["parameters"]:
                var_types[param["name"]] = jp.type_base(param["type"])
            for local in jp.find_all(body, "local_variable_declaration"):
                local_type = ""
                local_name = ""
                for child in local.children:
                    if child.type in ("type_identifier", "generic_type",
                                      "array_type", "scoped_type_identifier",
                                      "integral_type", "floating_point_type",
                                      "boolean_type"):
                        local_type = jp.node_text(child, source)
                    elif child.type == "variable_declarator":
                        ident = jp.child_by_type(child, "identifier")
                        if ident is not None:
                            local_name = jp.node_text(ident, source)
                if local_name:
                    var_types[local_name] = jp.type_base(local_type)
            caller_id = _node_id("method", method["qualified_name"])
            for invocation in jp.find_all(body, "method_invocation"):
                name_node = invocation.child_by_field_name("name")
                if name_node is None:
                    continue
                callee_name = jp.node_text(name_node, source)
                object_node = invocation.child_by_field_name("object")
                if object_node is None:
                    if any(item["name"] == callee_name
                           for item in info.methods):
                        calls_pending.append(
                            (caller_id, qualified, callee_name))
                    continue
                if object_node.type == "method_invocation":
                    continue
                target_qn = None
                unresolved_label = None
                if object_node.type == "identifier":
                    object_text = jp.node_text(object_node, source)
                    if object_text in var_types:
                        type_simple = var_types[object_text]
                        if type_simple in COLLECTION_TYPES:
                            unresolved_label = object_text
                        else:
                            target_qn = resolve_type(type_simple, info)
                            if target_qn is None:
                                unresolved_label = type_simple
                    elif object_text in by_simple:
                        target_qn = by_simple[object_text][0] \
                            if len(by_simple[object_text]) == 1 else None
                        if target_qn is None:
                            unresolved_label = object_text
                    else:
                        unresolved_label = object_text
                elif object_node.type == "field_access":
                    object_text = jp.node_text(object_node, source)
                    parts = object_text.split(".")
                    if parts[0] == "this" and len(parts) >= 2 \
                            and parts[1] in var_types:
                        type_simple = var_types[parts[1]]
                        target_qn = resolve_type(type_simple, info)
                        if target_qn is None:
                            unresolved_label = type_simple
                    elif parts[0] in var_types:
                        type_simple = var_types[parts[0]]
                        target_qn = resolve_type(type_simple, info)
                        if target_qn is None:
                            unresolved_label = type_simple
                    elif parts[0] in by_simple:
                        target_qn = by_simple[parts[0]][0]
                    else:
                        unresolved_label = object_text
                elif object_node.type == "object_creation_expression":
                    created = None
                    for item in jp.walk(object_node):
                        if item.type in ("type_identifier",
                                         "scoped_type_identifier"):
                            created = jp.node_text(item, source).split(".")[-1]
                            break
                    if created:
                        target_qn = resolve_type(created, info)
                        if target_qn is None:
                            unresolved_label = created
                    else:
                        continue
                else:
                    continue
                if target_qn is not None:
                    calls_pending.append((caller_id, target_qn, callee_name))
                elif unresolved_label:
                    graph.add_edge(
                        caller_id,
                        _node_id("method",
                                 f"{unresolved_label}.{callee_name}"),
                        "calls", {"unresolved": True,
                                  "callee": f"{unresolved_label}.{callee_name}"})

        is_security = "EnableWebSecurity" in class_annotations or any(
            method.get("return_type") and "SecurityFilterChain" in method["return_type"]
            for method in info.methods)
        if is_security:
            for method in info.methods:
                body = method.get("body")
                if body is None:
                    continue
                for invocation in jp.find_all(body, "method_invocation"):
                    name_node = invocation.child_by_field_name("name")
                    if name_node is None:
                        continue
                    invoked = jp.node_text(name_node, source)
                    if invoked not in ("requestMatchers", "anyRequest"):
                        continue
                    patterns: list[str] = []
                    methods: list[str] = []
                    if invoked == "anyRequest":
                        patterns = ["/**"]
                    else:
                        args_node = jp.child_by_type(invocation, "argument_list")
                        if args_node is not None:
                            for child in args_node.children:
                                if child.type == "string_literal":
                                    patterns.append(
                                        jp.node_text(child, source).strip('"'))
                                elif child.type == "field_access":
                                    field_text = jp.node_text(child, source)
                                    if "." in field_text:
                                        methods.append(field_text.split(".")[-1])
                    parent = invocation.parent
                    action = None
                    if parent is not None and parent.type == "method_invocation":
                        action_node = parent.child_by_field_name("name")
                        if action_node is not None:
                            candidate = jp.node_text(action_node, source)
                            if candidate in SECURITY_ACTIONS:
                                action = candidate
                                args_node = jp.child_by_type(
                                    parent, "argument_list")
                                args = []
                                if args_node is not None:
                                    for child in args_node.children:
                                        if child.type == "string_literal":
                                            args.append(
                                                jp.node_text(child, source)
                                                .strip('"'))
                                if args:
                                    quoted = ", ".join(
                                        f"'{arg}'" for arg in args)
                                    action = f"{candidate}({quoted})"
                    if action is None:
                        continue
                    conditions = _enclosing_conditions(invocation, body, source)
                    if not methods:
                        methods = ["*"]
                    for pattern in patterns:
                        method_part = methods[0] if methods else "*"
                        rule_qn = f"{method_part} {pattern}:{action}"
                        rule_node = graph.add_node(
                            "security_rule", rule_qn, rule_qn, info.rel,
                            jp.node_line(invocation),
                            {"pattern": pattern, "action": action,
                             "methods": methods,
                             "conditions": conditions})
                        security_rules.append({
                            "id": rule_node["id"], "pattern": pattern,
                            "methods": methods,
                        })

    for event_qn in sorted(event_classes_pending):
        event_info = event_classes_pending[event_qn]
        graph.add_node(
            "class", event_qn, event_info.simple, event_info.rel,
            event_info.info["line"],
            {"annotations": list(event_info.annotations),
             "superclass": resolve_type(event_info.info["superclass"],
                                        event_info)
             if event_info.info["superclass"] else None,
             "interfaces": [resolve_type(name, event_info) or name
                            for name in event_info.info["interfaces"]],
             "transactional": "Transactional" in event_info.annotations})

    for caller_id, target_qn, callee_name in calls_pending:
        callee_qn = f"{target_qn}.{callee_name}"
        callee_id = _node_id("method", callee_qn)
        if callee_id not in graph.nodes:
            owner = by_qn.get(target_qn)
            rel = owner.rel if owner is not None else ""
            line = owner.info["line"] if owner is not None else 1
            declared_in = None
            if owner is not None:
                declared_in = owner.info["superclass"] or (
                    owner.info["interfaces"][0]
                    if owner.info["interfaces"] else None)
            graph.add_node("method", callee_qn, callee_name, rel, line,
                           {"inherited": True, "declared_in": declared_in,
                            "annotations": []})
            if owner is not None:
                owner_is_repo, _entity = repository_info(owner)
                owner_kind = "repository" if owner_is_repo else "class"
                owner_id = _node_id(owner_kind, target_qn)
                if owner_id in graph.nodes:
                    graph.add_edge(callee_id, owner_id, "member_of")
        graph.add_edge(caller_id, callee_id, "calls", {"callee": callee_qn})

    for endpoint in endpoints:
        for rule in security_rules:
            if rule["methods"] and "*" not in rule["methods"] \
                    and endpoint["http_method"] not in rule["methods"]:
                continue
            if ant_match(rule["pattern"], endpoint["path"]):
                graph.add_edge(endpoint["id"], rule["id"], "secured_by")

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        rel = path.relative_to(root).as_posix()
        if path.name == "pom.xml":
            _parse_pom(path, rel, graph)
        elif path.name == "build.gradle":
            _parse_gradle(path, rel, graph)
        elif path.name.startswith("application") \
                and path.suffix.lower() == ".properties":
            _parse_properties(path, rel, graph)
        elif path.name.startswith("application") \
                and path.suffix.lower() in (".yml", ".yaml"):
            _parse_yaml_config(path, rel, graph)

    migration_nodes, migration_edges = scan_migrations(root)
    for node in migration_nodes:
        graph.add_node(node["kind"], node["qualified_name"], node["name"],
                       node["file"], node["line"], node["extra"])
    for edge in migration_edges:
        graph.add_edge(edge["src"], edge["dst"], edge["kind"], edge["extra"])

    for node in graph.nodes.values():
        if node["kind"] == "table":
            node["extra"]["columns"] = sorted(node["extra"].get("columns", []))

    return {"nodes": graph.sorted_nodes(), "edges": graph.sorted_edges(),
            "files": files}
