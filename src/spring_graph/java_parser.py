"""Tree-sitter primitives for parsing Java sources."""

from __future__ import annotations

from pathlib import Path

import tree_sitter_java
from tree_sitter import Language, Parser

JAVA_LANGUAGE = Language(tree_sitter_java.language())


def get_parser() -> Parser:
    """Return a parser configured for Java."""
    return Parser(JAVA_LANGUAGE)


def parse_source(source: bytes) -> object:
    """Parse Java source bytes and return the tree."""
    return get_parser().parse(source)


def parse_file(path: str | Path) -> tuple[object, bytes]:
    """Parse a Java file and return (tree, source bytes)."""
    source = Path(path).read_bytes()
    return parse_source(source), source


def node_text(node, source: bytes) -> str:
    """Return the source text covered by a node."""
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def node_line(node) -> int:
    """Return the 1-based line where a node starts."""
    return node.start_point.row + 1


def walk(node):
    """Yield a node and every descendant in document order."""
    stack = [node]
    while stack:
        current = stack.pop(0)
        yield current
        stack = list(current.children) + stack


def find_all(node, node_type: str):
    """Return every descendant of node with the given type."""
    return [item for item in walk(node) if item.type == node_type]


def child_by_type(node, node_type: str):
    """Return the first direct child with the given type, or None."""
    for child in node.children:
        if child.type == node_type:
            return child
    return None


def children_by_type(node, node_type: str):
    """Return every direct child with the given type."""
    return [child for child in node.children if child.type == node_type]


def _literal_value(node, source: bytes):
    """Decode a literal node to a plain Python value when possible."""
    text = node_text(node, source).strip()
    if node.type == "string_literal":
        inner = text[1:-1] if len(text) >= 2 else ""
        return bytes(inner, "utf-8").decode("unicode_escape")
    if node.type in ("true", "false"):
        return text == "true"
    if node.type == "decimal_integer_literal":
        try:
            return int(text.replace("_", ""))
        except ValueError:
            return text
    if node.type in ("decimal_floating_point_literal", "hex_integer_literal"):
        return text
    return text


def _annotation_name(node, source: bytes) -> str:
    """Return the simple name of an annotation node."""
    for child in node.children:
        if child.type in ("identifier", "scoped_identifier"):
            return node_text(child, source).split(".")[-1]
    return ""


def annotation_arguments(node, source: bytes) -> dict:
    """Return annotation arguments as named and positional values."""
    named: dict = {}
    positional: list = []
    arg_list = child_by_type(node, "annotation_argument_list")
    if arg_list is None:
        return {"named": named, "positional": positional}
    for child in arg_list.children:
        if child.type == "element_value_pair":
            key_node = child_by_type(child, "identifier")
            value_node = None
            for item in child.children:
                if item.type not in ("identifier", "=", ","):
                    value_node = item
                    break
            if key_node is not None and value_node is not None:
                named[node_text(key_node, source)] = _literal_value(value_node, source)
        elif child.type == "element_value":
            inner = child.children[0] if child.children else child
            positional.append(_literal_value(inner, source))
        elif child.type in ("string_literal", "true", "false",
                            "decimal_integer_literal",
                            "decimal_floating_point_literal"):
            positional.append(_literal_value(child, source))
        elif child.type == "field_access":
            positional.append(node_text(child, source))
    return {"named": named, "positional": positional}


def get_annotations(node, source: bytes) -> list[dict]:
    """Return annotations on a declaration node as dicts."""
    result = []
    modifiers = child_by_type(node, "modifiers")
    if modifiers is None:
        return result
    for child in modifiers.children:
        if child.type in ("annotation", "marker_annotation"):
            args = annotation_arguments(child, source)
            result.append({
                "name": _annotation_name(child, source),
                "named": args["named"],
                "positional": args["positional"],
            })
    return result


def annotation_names(node, source: bytes) -> list[str]:
    """Return the simple names of annotations on a declaration node."""
    return [item["name"] for item in get_annotations(node, source)]


def get_annotation(node, source: bytes, name: str):
    """Return the first annotation dict with the given name, or None."""
    for item in get_annotations(node, source):
        if item["name"] == name:
            return item
    return None


def has_annotation(node, source: bytes, name: str) -> bool:
    """Return True when a declaration carries the named annotation."""
    return get_annotation(node, source, name) is not None


def get_package(root, source: bytes) -> str:
    """Return the package declared in a compilation unit, or empty string."""
    for child in root.children:
        if child.type == "package_declaration":
            for item in child.children:
                if item.type in ("scoped_identifier", "identifier"):
                    return node_text(item, source)
    return ""


def get_imports(root, source: bytes) -> list[str]:
    """Return the imported names in a compilation unit, in order."""
    imports = []
    for child in root.children:
        if child.type == "import_declaration":
            for item in child.children:
                if item.type in ("scoped_identifier", "identifier"):
                    imports.append(node_text(item, source))
                elif item.type == "asterisk":
                    imports.append(node_text(child, source).rstrip(";").strip())
    return imports


def find_class_nodes(root):
    """Return top level class and interface declaration nodes."""
    return [child for child in root.children
            if child.type in ("class_declaration", "interface_declaration",
                              "enum_declaration", "annotation_type_declaration")]


def find_all_class_nodes(root):
    """Return every class and interface declaration node in the tree."""
    return [item for item in walk(root)
            if item.type in ("class_declaration", "interface_declaration",
                             "enum_declaration", "annotation_type_declaration")]


def _type_base(type_text_value: str) -> str:
    """Strip generics and array markers and return the last name segment."""
    base = type_text_value.strip()
    if "<" in base:
        base = base[:base.index("<")]
    base = base.rstrip("[]").strip()
    return base.split(".")[-1] if base else ""


def _types_from_type_list(node, source: bytes) -> list[str]:
    """Return the base type names listed in a type list node."""
    names = []
    for item in walk(node):
        if item.type in ("type_identifier", "scoped_type_identifier"):
            names.append(node_text(item, source))
            break
    if names:
        return names
    return [node_text(node, source)]


def class_info(node, source: bytes) -> dict:
    """Return structural facts about a class or interface declaration."""
    name = ""
    for child in node.children:
        if child.type == "identifier":
            name = node_text(child, source)
            break
    superclass = None
    interfaces: list[str] = []
    for child in node.children:
        if child.type == "superclass":
            for item in child.children:
                if item.type in ("type_identifier", "generic_type",
                                 "scoped_type_identifier"):
                    superclass = _type_base(node_text(item, source))
        elif child.type in ("super_interfaces", "extends_interfaces"):
            type_list = child_by_type(child, "type_list")
            if type_list is not None:
                for item in type_list.children:
                    if item.type in ("type_identifier", "generic_type",
                                     "scoped_type_identifier"):
                        interfaces.append(_type_base(node_text(item, source)))
            else:
                for item in child.children:
                    if item.type in ("type_identifier", "generic_type",
                                     "scoped_type_identifier"):
                        interfaces.append(_type_base(node_text(item, source)))
    body = child_by_type(node, "class_body") or child_by_type(node, "interface_body")
    return {
        "name": name,
        "is_interface": node.type == "interface_declaration",
        "annotations": get_annotations(node, source),
        "annotation_names": annotation_names(node, source),
        "superclass": superclass,
        "interfaces": interfaces,
        "body": body,
        "line": node_line(node),
    }


def _parameter_info(param_node, source: bytes) -> dict:
    """Return the type, name, and annotations of one formal parameter."""
    annotations = get_annotations(param_node, source)
    type_text_value = ""
    name = ""
    for child in param_node.children:
        if child.type in ("type_identifier", "generic_type", "array_type",
                          "scoped_type_identifier", "integral_type",
                          "floating_point_type", "boolean_type", "void_type"):
            type_text_value = node_text(child, source)
        elif child.type == "variable_declarator":
            ident = child_by_type(child, "identifier")
            if ident is not None:
                name = node_text(ident, source)
        elif child.type == "identifier":
            name = node_text(child, source)
    return {"type": type_text_value, "name": name, "annotations": annotations}


def get_parameters(node, source: bytes) -> list[dict]:
    """Return the formal parameters of a method or constructor node."""
    params_node = child_by_type(node, "formal_parameters")
    if params_node is None:
        return []
    return [_parameter_info(child, source)
            for child in params_node.children
            if child.type == "formal_parameter"]


def method_info(node, source: bytes) -> dict:
    """Return structural facts about a method declaration node."""
    name = ""
    for child in node.children:
        if child.type == "identifier":
            name = node_text(child, source)
            break
    return_type = None
    for child in node.children:
        if child.type in ("type_identifier", "generic_type", "array_type",
                          "scoped_type_identifier", "integral_type",
                          "floating_point_type", "boolean_type", "void_type"):
            return_type = node_text(child, source)
            break
    body = child_by_type(node, "block")
    return {
        "name": name,
        "return_type": return_type,
        "annotations": get_annotations(node, source),
        "annotation_names": annotation_names(node, source),
        "parameters": get_parameters(node, source),
        "body": body,
        "line": node_line(node),
    }


def find_methods(class_node, source: bytes):
    """Return method and constructor nodes directly inside a class body."""
    body = child_by_type(class_node, "class_body")
    if body is None:
        body = child_by_type(class_node, "interface_body")
    if body is None:
        return []
    return [child for child in body.children
            if child.type in ("method_declaration", "constructor_declaration")]


def find_fields(class_node, source: bytes):
    """Return field declaration nodes directly inside a class body."""
    body = child_by_type(class_node, "class_body")
    if body is None:
        body = child_by_type(class_node, "interface_body")
    if body is None:
        return []
    return [child for child in body.children if child.type == "field_declaration"]


def field_info(node, source: bytes) -> list[dict]:
    """Return one entry per variable declared by a field declaration."""
    annotations = get_annotations(node, source)
    type_text_value = ""
    for child in node.children:
        if child.type in ("type_identifier", "generic_type", "array_type",
                          "scoped_type_identifier", "integral_type",
                          "floating_point_type", "boolean_type"):
            type_text_value = node_text(child, source)
            break
    entries = []
    for child in node.children:
        if child.type == "variable_declarator":
            ident = child_by_type(child, "identifier")
            if ident is not None:
                entries.append({
                    "name": node_text(ident, source),
                    "type": type_text_value,
                    "annotations": annotations,
                })
    return entries


def type_base(type_text_value: str) -> str:
    """Return the simple base name of a type string."""
    return _type_base(type_text_value)


def generic_argument(type_text_value: str) -> str:
    """Return the first generic argument of a type string, or empty string."""
    text = type_text_value.strip()
    if "<" not in text or ">" not in text:
        return ""
    inner = text[text.index("<") + 1:text.rindex(">")]
    depth = 0
    parts = []
    current = ""
    for char in inner:
        if char == "<":
            depth += 1
        elif char == ">":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(current.strip())
            current = ""
            continue
        current += char
    parts.append(current.strip())
    return parts[0] if parts else ""
