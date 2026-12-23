"""Parse Spring Data derived query method names.

A derived query encodes its predicate in the method name, as in
findByEmailAndStatus or findTop3ByStatusOrderByCreatedAtDesc. This
module turns such a name into structured conditions. When the caller
passes the entity property tree, property paths are resolved against
real fields, including nested paths like customer.email, so names
that merely contain operator or connector words (brand, login,
origin) still parse correctly. Without a property tree, or when a
property does not resolve, the parse falls back to camel-case
heuristics and marks the condition unresolved instead of guessing.
"""

from __future__ import annotations

import re

# Verbs that start a derived query, mapped to the normalized action.
VERBS = {
    "find": "find",
    "read": "find",
    "get": "find",
    "query": "find",
    "search": "find",
    "stream": "find",
    "count": "count",
    "exists": "exists",
    "delete": "delete",
    "remove": "delete",
}

# Methods inherited from the Spring Data base interfaces. These are
# never derived queries, even when a repository redeclares them.
INHERITED_METHODS = {
    "findAll", "findById", "findAllById", "existsById", "count",
    "deleteById", "delete", "deleteAll", "deleteAllById",
    "deleteAllInBatch", "deleteAllByIdInBatch", "save", "saveAll",
    "saveAndFlush", "saveAllAndFlush", "flush", "getReferenceById",
    "getById", "getOne", "findOne",
}

# Operator suffixes, longest first so IsNotNull wins over Not and Null.
# Each entry is (suffix, operator name, parameter count).
OPERATORS = [
    ("GreaterThanEqual", "greater_than_equal", 1),
    ("LessThanEqual", "less_than_equal", 1),
    ("IsNotEmpty", "is_not_empty", 0),
    ("StartingWith", "starting_with", 1),
    ("GreaterThan", "greater_than", 1),
    ("EndingWith", "ending_with", 1),
    ("Containing", "containing", 1),
    ("IsNotNull", "is_not_null", 0),
    ("LessThan", "less_than", 1),
    ("StartsWith", "starting_with", 1),
    ("EndsWith", "ending_with", 1),
    ("NotContaining", "not_containing", 1),
    ("NotLike", "not_like", 1),
    ("NotNull", "is_not_null", 0),
    ("Between", "between", 2),
    ("IsEmpty", "is_empty", 0),
    ("IsFalse", "is_false", 0),
    ("Contains", "containing", 1),
    ("IsTrue", "is_true", 0),
    ("IsNull", "is_null", 0),
    ("Before", "before", 1),
    ("After", "after", 1),
    ("NotIn", "not_in", 1),
    ("Regex", "regex", 1),
    ("Within", "within", 1),
    ("False", "is_false", 0),
    ("Like", "like", 1),
    ("Near", "near", 1),
    ("True", "is_true", 0),
    ("IsNot", "not_equals", 1),
    ("Equals", "equals", 1),
    ("Equal", "equals", 1),
    ("Exists", "exists", 0),
    ("Empty", "is_empty", 0),
    ("Null", "is_null", 0),
    ("Not", "not_equals", 1),
    ("In", "in", 1),
    ("Is", "equals", 1),
]

# Parameter types Spring Data fills in itself, never bound to a condition.
NON_BINDING_PARAMETER_TYPES = {
    "Pageable", "Sort", "Limit", "ScrollPosition", "PageRequest",
}

OPERATOR_LABELS = {
    "equals": "=",
    "not_equals": "!=",
    "less_than": "<",
    "less_than_equal": "<=",
    "greater_than": ">",
    "greater_than_equal": ">=",
    "between": "between",
    "after": "after",
    "before": "before",
    "is_null": "is null",
    "is_not_null": "is not null",
    "like": "like",
    "not_like": "not like",
    "containing": "containing",
    "not_containing": "not containing",
    "starting_with": "starting with",
    "ending_with": "ending with",
    "in": "in",
    "not_in": "not in",
    "is_true": "is true",
    "is_false": "is false",
    "is_empty": "is empty",
    "is_not_empty": "is not empty",
    "near": "near",
    "within": "within",
    "regex": "matches regex",
    "exists": "exists",
}

_SUBJECT_RE = re.compile(
    r"^(find|read|get|query|search|stream|count|exists|delete|remove)"
    r"(.*?)By(?=[A-Z_]|$)"
)
_LIMIT_RE = re.compile(r"(?:Top|First)(\d*)")
_CONNECTOR_RE = re.compile(r"(?<=[a-z0-9])(And|Or)(?=[A-Z])")


def _capitalized(name: str) -> str:
    """Return a property name as it appears inside a method name."""
    if not name:
        return name
    if len(name) > 1 and name[1].isupper():
        return name
    return name[0].upper() + name[1:]


def _decapitalized(name: str) -> str:
    """Return a method-name fragment as a property name."""
    if len(name) > 1 and name[0].isupper() and name[1].isupper():
        return name
    return name[0].lower() + name[1:] if name else name


def _property_matches(text: str, pos: int, fields: dict, prefix: tuple):
    """Yield (end pos, path, leaf) for each property path matching at pos.

    Every prefix path is yielded, so the caller can backtrack: for
    CustomerEmail both the direct customerEmail field and the nested
    customer.email path are candidates when both exist. An underscore
    forces traversal into the next segment, as in Customer_Email.
    """
    for name, field in fields.items():
        token = _capitalized(name)
        if not text.startswith(token, pos):
            continue
        end = pos + len(token)
        path = prefix + (name,)
        yield end, path, field
        children = field.get("children") or {}
        if not children:
            continue
        child_pos = end
        forced = False
        if child_pos < len(text) and text[child_pos] == "_":
            child_pos += 1
            forced = True
        if forced or (child_pos < len(text) and text[child_pos].isupper()):
            yield from _property_matches(text, child_pos, children, path)


def _operator_matches(text: str, pos: int):
    """Yield (end pos, operator, parameter count, ignore_case) options."""
    ignore_case = False
    start = pos
    if text.startswith("IgnoreCase", pos):
        ignore_case = True
        pos += len("IgnoreCase")
    matched = False
    for suffix, operator, param_count in OPERATORS:
        if text.startswith(suffix, pos):
            matched = True
            end = pos + len(suffix)
            yield end, operator, param_count, ignore_case
            if text.startswith("IgnoreCase", end):
                yield (end + len("IgnoreCase"), operator, param_count, True)
    if not matched or ignore_case:
        yield pos, "equals", 1, ignore_case
    if start != pos and not matched:
        yield start, "equals", 1, False


def _condition(path, leaf, operator, param_count, ignore_case,
               connector, resolved):
    """Build one condition dict from a matched property path."""
    return {
        "property_path": ".".join(path),
        "fields": list(path),
        "operator": operator,
        "parameter_count": param_count,
        "ignore_case": ignore_case,
        "connector": connector,
        "resolved": resolved,
        "entity": leaf.get("entity") if leaf else None,
        "table": leaf.get("table") if leaf else None,
        "column": leaf.get("column") if leaf else None,
    }


def _parse_order_by(text: str, pos: int, fields: dict | None):
    """Parse the sort clause after OrderBy, or return None.

    Returns (order_by list, resolved count) where each entry carries
    the property path, direction, and leaf table and column.
    """
    if pos >= len(text):
        return None
    results = []

    def walk(current: int, entries: list, resolved_count: int):
        if current == len(text):
            results.append((list(entries), resolved_count))
            return
        if fields:
            matched_any = False
            for end, path, leaf in _property_matches(text, current,
                                                     fields, ()):
                matched_any = True
                for direction, width in (("desc", 4), ("asc", 3), ("asc", 0)):
                    if width and not text.startswith(
                            direction.capitalize(), end):
                        continue
                    entry = {
                        "property_path": ".".join(path),
                        "fields": list(path),
                        "direction": direction,
                        "resolved": True,
                        "entity": leaf.get("entity"),
                        "table": leaf.get("table"),
                        "column": leaf.get("column"),
                    }
                    walk(end + width, entries + [entry],
                         resolved_count + 1)
                    if width:
                        break
            if matched_any:
                return
        # Heuristic fallback for one sort property.
        rest = text[current:]
        direction = "asc"
        for suffix, value in (("Desc", "desc"), ("Asc", "asc")):
            if rest.endswith(suffix) and len(rest) > len(suffix):
                direction = value
                rest = rest[: -len(suffix)]
                break
        if not rest or not rest[0].isupper():
            return
        path = [_decapitalized(part) for part in rest.split("_") if part]
        entries.append({
            "property_path": ".".join(path),
            "fields": path,
            "direction": direction,
            "resolved": False,
            "entity": None,
            "table": None,
            "column": None,
        })
        results.append((entries, resolved_count))

    walk(pos, [], 0)
    if not results:
        return None
    def order_score(item):
        entries, resolved_count = item
        letters = sum(len(name) for entry in entries
                      for name in entry["fields"])
        return (-letters, len(entries), -resolved_count)

    results.sort(key=order_score)
    return results[0]


def _fallback_condition(text: str, pos: int, connector):
    """Consume one unresolved condition up to the next boundary.

    Returns (end pos, condition) or None when nothing usable remains.
    The boundary scan looks for And, Or, OrderBy, or AllIgnoreCase
    starting at a capital letter, so a property like brand survives.
    """
    end = len(text)
    for marker in ("OrderBy", "AllIgnoreCase"):
        index = text.find(marker, pos + 1)
        if index != -1:
            end = min(end, index)
    match = _CONNECTOR_RE.search(text, pos + 1)
    if match is not None:
        end = min(end, match.start())
    fragment = text[pos:end]
    if not fragment or not fragment[0].isupper():
        return None
    ignore_case = False
    if fragment.endswith("IgnoreCase"):
        ignore_case = True
        fragment = fragment[: -len("IgnoreCase")]
    operator, param_count = "equals", 1
    for suffix, name, count in OPERATORS:
        if fragment.endswith(suffix) and len(fragment) > len(suffix):
            operator, param_count = name, count
            fragment = fragment[: -len(suffix)]
            break
    if fragment.endswith("IgnoreCase"):
        ignore_case = True
        fragment = fragment[: -len("IgnoreCase")]
    if not fragment:
        return None
    path = tuple(_decapitalized(part)
                 for part in fragment.split("_") if part)
    if not path:
        return None
    condition = _condition(path, None, operator, param_count,
                           ignore_case, connector, False)
    return end, condition


def _parse_predicate(text: str, fields: dict | None):
    """Parse a predicate into (conditions, order_by, all_ignore_case).

    Backtracking search over property paths, operators, and
    connectors. Complete parses are scored by how many conditions
    resolved against real fields, then by fewer path segments, which
    prefers a direct field over a nested path of the same length.
    Returns None when the text is not a usable predicate.
    """
    best = []

    def score(conditions, order_by):
        resolved = sum(1 for item in conditions if item["resolved"])
        resolved += sum(1 for item in order_by if item["resolved"])
        segments = sum(len(item["fields"]) for item in conditions)
        segments += sum(len(item["fields"]) for item in order_by)
        letters = sum(len(name) for item in conditions
                      for name in item["fields"])
        letters += sum(len(name) for item in order_by
                       for name in item["fields"])
        return (resolved, letters, -segments, -len(conditions))

    visited: dict[int, tuple] = {}

    def finish(conditions, order_by, all_ignore_case):
        candidate = (score(conditions, order_by), conditions, order_by,
                     all_ignore_case)
        if not best or candidate[0] > best[0][0]:
            best[:] = [candidate]

    def walk(pos, connector, conditions, all_ignore_case):
        prefix_score = score(conditions, [])
        if visited.get(pos, None) is not None \
                and visited[pos] >= prefix_score:
            return
        visited[pos] = prefix_score
        if pos == len(text):
            if conditions:
                finish(conditions, [], all_ignore_case)
            return
        if text.startswith("AllIgnoreCase", pos):
            rest = pos + len("AllIgnoreCase")
            if rest == len(text) and conditions:
                finish(conditions, [], True)
            elif text.startswith("OrderBy", rest) and conditions:
                parsed = _parse_order_by(text, rest + len("OrderBy"),
                                         fields)
                if parsed is not None:
                    finish(conditions, parsed[0], True)
            return
        if text.startswith("OrderBy", pos):
            parsed = _parse_order_by(text, pos + len("OrderBy"), fields)
            if parsed is not None:
                finish(conditions, parsed[0], all_ignore_case)
            return
        options = []
        if fields:
            for end, path, leaf in _property_matches(text, pos, fields, ()):
                for op_end, operator, count, ignore in _operator_matches(
                        text, end):
                    options.append((op_end, _condition(
                        path, leaf, operator, count, ignore, connector,
                        True)))
        fallback = _fallback_condition(text, pos, connector)
        if fallback is not None:
            options.append(fallback)
        for end, condition in options:
            if end == len(text):
                finish(conditions + [condition], [], all_ignore_case)
            elif text.startswith("AllIgnoreCase", end):
                walk(end, connector, conditions + [condition],
                     all_ignore_case)
            elif text.startswith("OrderBy", end):
                walk(end, connector, conditions + [condition],
                     all_ignore_case)
            elif text.startswith("And", end) and end + 3 < len(text):
                walk(end + 3, "and", conditions + [condition],
                     all_ignore_case)
            elif text.startswith("Or", end) and end + 2 < len(text):
                walk(end + 2, "or", conditions + [condition],
                     all_ignore_case)

    walk(0, None, [], False)
    if not best:
        return None
    _, conditions, order_by, all_ignore_case = best[0]
    group = 0
    for index, condition in enumerate(conditions):
        if index and condition["connector"] == "or":
            group += 1
        condition["or_group"] = group
        if all_ignore_case:
            condition["ignore_case"] = True
    return conditions, order_by, all_ignore_case


def parse_derived_query(method_name: str, fields: dict | None = None,
                        parameters: list | None = None):
    """Parse a derived query method name, or return None.

    fields is the entity property tree: a dict of property name to a
    dict with entity, table, column, and children keys. parameters is
    the declared method parameter list of {"name", "type"} dicts;
    condition parameters are bound in declaration order, skipping the
    types Spring Data fills in itself.
    """
    if not method_name or method_name in INHERITED_METHODS:
        return None
    match = _SUBJECT_RE.match(method_name)
    if match is None:
        return None
    verb, subject = match.group(1), match.group(2)
    predicate = method_name[match.end():]
    if not predicate:
        return None
    parsed = _parse_predicate(predicate, fields)
    if parsed is None:
        return None
    conditions, order_by, all_ignore_case = parsed
    if not conditions and not order_by:
        return None
    limit = None
    limit_match = _LIMIT_RE.search(subject)
    if limit_match is not None:
        limit = int(limit_match.group(1)) if limit_match.group(1) else 1
    result = {
        "method": method_name,
        "verb": verb,
        "action": VERBS[verb],
        "distinct": "Distinct" in subject,
        "limit": limit,
        "conditions": conditions,
        "order_by": order_by,
        "all_ignore_case": all_ignore_case,
        "resolved": all(item["resolved"] for item in conditions),
    }
    if parameters is not None:
        bindable = [item for item in parameters
                    if item.get("type", "").split("<")[0].split(".")[-1]
                    not in NON_BINDING_PARAMETER_TYPES]
        cursor = 0
        for condition in conditions:
            bound = bindable[cursor:cursor + condition["parameter_count"]]
            condition["parameters"] = [item.get("name") for item in bound]
            cursor += condition["parameter_count"]
        result["expected_parameters"] = cursor
        result["parameter_mismatch"] = cursor != len(bindable)
    return result


def describe_derived_query(query: dict) -> str:
    """Render a parsed derived query as one readable sentence."""
    action = query.get("action") or "find"
    entity = query.get("entity_name") or query.get("entity") or "rows"
    if isinstance(entity, str) and "." in entity:
        entity = entity.rsplit(".", 1)[-1]
    parts = [action]
    if query.get("distinct"):
        parts.append("distinct")
    if query.get("limit"):
        parts.append(f"top {query['limit']}")
    parts.append(str(entity))
    conditions = query.get("conditions") or []
    if conditions:
        rendered = []
        for index, condition in enumerate(conditions):
            label = OPERATOR_LABELS.get(condition["operator"],
                                        condition["operator"])
            text = f"{condition['property_path']} {label}"
            if condition["parameter_count"]:
                names = condition.get("parameters") or []
                joiner = " and " if condition["operator"] == "between" \
                    else ", "
                placeholders = joiner.join(
                    f":{name}" if name else "?"
                    for name in names) or "?"
                if condition["operator"] == "between" and len(names) < 2:
                    placeholders = "? and ?"
                text += f" {placeholders}"
            if condition.get("ignore_case"):
                text += " (ignore case)"
            if index:
                connector = condition.get("connector") or "and"
                text = f"{connector} {text}"
            rendered.append(text)
        parts.append("where " + " ".join(rendered))
    order_by = query.get("order_by") or []
    if order_by:
        parts.append("order by " + ", ".join(
            f"{item['property_path']} {item['direction']}"
            for item in order_by))
    columns = query.get("columns") or []
    sentence = " ".join(parts)
    if columns:
        sentence += f" (columns: {', '.join(columns)})"
    if not query.get("resolved", True):
        sentence += " [unresolved property]"
    return sentence
