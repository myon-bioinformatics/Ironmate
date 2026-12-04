"""Bounded, namespace-preserving XML structure interchange (not RDF semantics).

The JSON tree preserves qualified names, namespace declarations, attributes,
ordered children and mixed text. It is not a byte-preserving XML archive.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from copy import copy
from pathlib import Path
from xml.dom import Node, minidom
from xml.parsers import expat
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile

SCHEMA = "ironmate-xml-structure/1"
MAX_XML_BYTES = 1024 * 1024
MAX_JSON_BYTES = 8 * MAX_XML_BYTES
MAX_DEPTH = 64
MAX_NODES = 20000


def _validate_xml(raw):
    if type(raw) is not bytes or len(raw) > MAX_XML_BYTES:
        raise ValueError("XML requires bytes within the size limit")
    raw.decode("utf-8")
    if b"\x00" in raw:
        raise ValueError("XML requires UTF-8 without NUL bytes")
    parser = expat.ParserCreate(namespace_separator=" ")
    depth = nodes = 0

    def declaration(version, encoding, standalone):
        if version != "1.0" or (encoding and encoding.lower() not in ("utf-8", "utf8")):
            raise ValueError("only XML 1.0 / UTF-8 is supported")

    def reject(*args):
        raise ValueError("DTD and entity declarations are unsupported")

    def count(*args):
        nonlocal nodes
        nodes += 1
        if nodes > MAX_NODES:
            raise ValueError("XML node limit exceeded")

    def start(*args):
        nonlocal depth
        depth += 1
        if depth > MAX_DEPTH:
            raise ValueError("XML nesting limit exceeded")
        count()

    def end(*args):
        nonlocal depth
        depth -= 1

    parser.XmlDeclHandler = declaration
    parser.StartDoctypeDeclHandler = reject
    parser.EntityDeclHandler = reject
    parser.ExternalEntityRefHandler = reject
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CommentHandler = count
    parser.ProcessingInstructionHandler = count
    try:
        parser.Parse(raw, True)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML") from exc


def parse_xml_document(raw):
    """Return a bounded native DOM; caller owns the document (use with/unlink)."""
    _validate_xml(raw)
    try:
        document = minidom.parseString(raw)
    except expat.ExpatError as exc:
        raise ValueError("invalid XML document") from exc
    if sum(1 for _ in _walk(document)) > MAX_NODES:
        document.unlink()
        raise ValueError("XML node limit exceeded")
    return document


def _walk(node):
    """Preorder traversal; no sorting, dropping or namespace normalization."""
    yield node
    for child in node.childNodes:
        yield from _walk(child)


def _native_fields(node):
    """Common low-level serialization input, with native DOM children."""
    if node.nodeType == Node.ELEMENT_NODE:
        return ("element", node.tagName,
                {key: "" if key == "xmlns" and value is None else value
                 for key, value in node.attributes.items()}, node.childNodes, None)
    if node.nodeType == Node.PROCESSING_INSTRUCTION_NODE:
        return ("pi", node.target, None, (), node.data)
    kinds = {Node.TEXT_NODE: "text", Node.CDATA_SECTION_NODE: "cdata",
             Node.COMMENT_NODE: "comment"}
    if node.nodeType not in kinds:
        raise ValueError("unsupported XML node")
    return (kinds[node.nodeType], None, None, (), node.data)


def xml_to_structure(raw):
    """Project the native document to JSON without losing prefixes or mixed content."""
    def convert(node):
        kind, name, attributes, children, text = _native_fields(node)
        if kind == "element":
            return {"kind": kind, "name": name, "attributes": attributes,
                    "children": [convert(child) for child in children]}
        if kind == "pi":
            return {"kind": kind, "target": name, "text": text}
        return {"kind": kind, "text": text}

    with parse_xml_document(raw) as document:
        return {"schema": SCHEMA, "children": [convert(node) for node in document.childNodes]}


def _structured_fields(node):
    if type(node) is not dict:
        raise ValueError("invalid XML node")
    kind = node.get("kind")
    if kind == "element":
        if (set(node) != {"kind", "name", "attributes", "children"}
                or type(node["attributes"]) is not dict or type(node["children"]) is not list):
            raise ValueError("invalid element")
        return kind, node["name"], node["attributes"], node["children"], None
    if kind == "pi":
        if set(node) != {"kind", "target", "text"}:
            raise ValueError("invalid processing instruction")
        return kind, node["target"], None, (), node["text"]
    if set(node) != {"kind", "text"}:
        raise ValueError("invalid XML content")
    return kind, None, None, (), node["text"]


def _render_nodes(children, fields):
    """One bounded serializer for both native nodes and the JSON projection."""
    parts = []
    size = nodes = 0

    def emit(text):
        nonlocal size
        raw = text.encode("utf-8")
        size += len(raw)
        if size > MAX_XML_BYTES:
            raise ValueError("XML size limit exceeded")
        parts.append(raw)

    def string(value):
        if type(value) is not str or len(value) > MAX_XML_BYTES:
            raise ValueError("XML node fields must be bounded strings")
        return value

    def visit(node, depth):
        nonlocal nodes
        nodes += 1
        if depth > MAX_DEPTH + 1 or nodes > MAX_NODES:
            raise ValueError("XML tree limit exceeded")
        kind, name, attrs, descendants, text = fields(node)
        if kind == "element":
            name = string(name)
            emit("<" + name)
            for key, value in attrs.items():
                emit(" " + string(key) + "=" + quoteattr(string(value)))
            emit(">")
            for child in descendants:
                visit(child, depth + 1)
            emit("</" + name + ">")
            return
        value = string(text)
        if kind == "pi":
            emit("<?" + string(name) + " " + value + "?>")
        elif kind == "text":
            emit(escape(value, {"\r": "&#13;"}))
        elif kind == "cdata":
            emit("<![CDATA[" + value + "]]>")
        elif kind == "comment":
            emit("<!--" + value + "-->")
        else:
            raise ValueError("unsupported XML node")

    for node in children:
        visit(node, 1)
    return b"".join(parts)


def structure_to_xml(tree):
    """Serialize an explicit tree, reparse, and reject structural loss or injection."""
    if (type(tree) is not dict or set(tree) != {"schema", "children"}
            or tree["schema"] != SCHEMA or type(tree["children"]) is not list):
        raise ValueError("invalid XML structure")
    result = _render_nodes(tree["children"], _structured_fields)
    if xml_to_structure(result) != tree:
        raise ValueError("XML structure does not round-trip")
    return result


def _native_signature(children):
    """Compare ordered DOM content and actual namespaces (not JSON or byte spelling)."""
    result = []
    for node in children:
        kind, name, attrs, descendants, value = _native_fields(node)
        if kind == "element":
            attribute_names = tuple(sorted(
                (a.name, a.namespaceURI or "", a.value or "")
                for a in node.attributes.values()))
            result.append((kind, name, node.namespaceURI or "", attribute_names,
                           _native_signature(descendants)))
        elif kind == "text":
            if not value:
                continue
            if result and result[-1][0] == "text":
                result[-1] = ("text", result[-1][1] + value)
            else:
                result.append(("text", value))
        else:
            result.append((kind, name, value))
    return tuple(result)


def serialize_xml_document(document):
    """Write a native DOM without projecting it to JSON; verify qualified names."""
    if document.nodeType != Node.DOCUMENT_NODE:
        raise ValueError("expected an XML document")
    result = _render_nodes(document.childNodes, _native_fields)
    with parse_xml_document(result) as restored:
        if _native_signature(document.childNodes) != _native_signature(restored.childNodes):
            raise ValueError("native XML structure or namespace changed during serialization")
    return result


def _expanded_name(name):
    if type(name) is not str or not name or len(name) > 1024:
        raise ValueError("expected a bounded expanded name")
    if name.startswith("{"):
        namespace, separator, local = name[1:].partition("}")
        if not separator or not namespace or not local or ":" in local or "{" in local or "}" in local:
            raise ValueError("expected {namespace-uri}local-name")
        return namespace, local
    if ":" in name or "{" in name or "}" in name:
        raise ValueError("use expanded names, not namespace prefixes, in selectors")
    return None, name


def _element_children(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def select_element(document, path):
    """Select a unique element by root-to-child expanded names, optional attributes/index.

    Each step is a name or {name, attributes?, index?}. Index is zero-based
    among matching siblings; without it, exactly one match is required.
    """
    if not isinstance(path, list) or not 1 <= len(path) <= MAX_DEPTH:
        raise ValueError("expected a nonempty root-to-element path")
    candidates = [document.documentElement]
    for step in path:
        if isinstance(step, str):
            step = {"name": step}
        if (type(step) is not dict or "name" not in step
                or not set(step) <= {"name", "attributes", "index"}):
            raise ValueError("invalid XML selector")
        namespace, local = _expanded_name(step["name"])
        attrs = step.get("attributes", {})
        if type(attrs) is not dict or any(type(value) is not str for value in attrs.values()):
            raise ValueError("selector attributes must be exact strings")
        filters = [(*_expanded_name(key), value) for key, value in attrs.items()]
        matches = [node for node in candidates
                   if (node.namespaceURI, node.localName) == (namespace, local)
                   and all(node.hasAttributeNS(ns, name)
                           and node.getAttributeNS(ns, name) == value
                           for ns, name, value in filters)]
        if "index" in step:
            index = step["index"]
            if type(index) is not int or not 0 <= index < len(matches):
                raise ValueError("XML selector index out of range")
            selected = matches[index]
        elif len(matches) == 1:
            selected = matches[0]
        else:
            raise ValueError("XML selector must match exactly one element")
        candidates = _element_children(selected)
    return selected


def _attribute_namespace(element, name):
    """Resolve an attribute QName using existing in-scope bindings."""
    if type(name) is not str or not name or len(name) > 1024 or name.count(":") > 1:
        raise ValueError("invalid attribute name")
    if name == "xmlns" or name.startswith("xmlns:"):
        raise ValueError("namespace declaration edits are not supported")
    if ":" not in name:
        return None, name
    prefix, local = name.split(":")
    if not prefix or not local:
        raise ValueError("invalid attribute QName")
    if prefix == "xml":
        return "http://www.w3.org/XML/1998/namespace", local
    current = element
    while current.nodeType == Node.ELEMENT_NODE:
        bound = current.getAttribute("xmlns:" + prefix)
        if bound:
            return bound, local
        current = current.parentNode
    raise ValueError("attribute prefix is not bound")


def _fragment(document, text):
    if type(text) is not str:
        raise ValueError("fragment must be an XML string")
    with parse_xml_document(text.encode("utf-8")) as parsed:
        if len(parsed.childNodes) != 1:
            raise ValueError("expected one standalone XML element")
        return document.importNode(parsed.documentElement, True)


def _apply_xml_rule(document, rule):
    required = {
        "set-attribute": {"name", "value"}, "remove-attribute": {"name"},
        "set-text": {"value"}, "insert": {"index", "xml"},
        "remove": set(), "replace": {"xml"}, "reorder": {"order"},
    }
    if type(rule) is not dict or type(rule.get("operation")) is not str:
        raise ValueError("invalid XML edit rule")
    operation = rule["operation"]
    fields = required.get(operation)
    if fields is None:
        raise ValueError("invalid XML edit operation")
    fields = fields | {"operation", "path"}
    optional = {"expected"} if operation in ("set-attribute", "remove-attribute", "set-text") else set()
    if not fields <= set(rule) <= fields | optional:
        raise ValueError("invalid XML edit rule fields")
    if "expected" in rule and type(rule["expected"]) is not str:
        raise ValueError("expected old value must be a string")
    node = select_element(document, rule["path"])
    if operation in ("set-attribute", "remove-attribute"):
        name = rule["name"]
        namespace, local = _attribute_namespace(node, name)
        existing = node.getAttributeNodeNS(namespace, local)
        if "expected" in rule and (existing is None or existing.value != rule["expected"]):
            raise ValueError("expected old attribute value does not match")
        if operation == "remove-attribute":
            if existing is None:
                raise ValueError("attribute not found")
            node.removeAttributeNode(existing)
        else:
            value = rule["value"]
            if type(value) is not str:
                raise ValueError("attribute value must be a string")
            if existing is None:
                node.setAttributeNS(namespace, name, value)
            else:
                existing.value = value
    elif operation == "set-text":
        value = rule["value"]
        children = list(node.childNodes)
        if (type(value) is not str or len(children) > 1
                or any(c.nodeType not in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE) for c in children)):
            raise ValueError("set-text requires a leaf containing only one text/CDATA node or none")
        if "expected" in rule and (children[0].data if children else "") != rule["expected"]:
            raise ValueError("expected old text does not match")
        if children and not value:
            node.removeChild(children[0])
        elif children:
            children[0].data = value
        elif value:
            node.appendChild(document.createTextNode(value))
    elif operation == "insert":
        children = _element_children(node)
        index = rule["index"]
        if type(index) is not int or not 0 <= index <= len(children):
            raise ValueError("insertion index out of range")
        fragment = _fragment(document, rule["xml"])
        node.insertBefore(fragment, children[index] if index < len(children) else None)
    elif operation in ("remove", "replace"):
        if node is document.documentElement:
            raise ValueError("cannot remove or replace the document root")
        if operation == "remove":
            node.parentNode.removeChild(node)
        else:
            node.parentNode.replaceChild(_fragment(document, rule["xml"]), node)
    else:
        children = list(node.childNodes)
        elements = _element_children(node)
        order = rule["order"]
        if (type(order) is not list or any(type(i) is not int for i in order)
                or sorted(order) != list(range(len(elements)))):
            raise ValueError("reorder requires a permutation of element indexes")
        if any(c.nodeType == Node.CDATA_SECTION_NODE or
               (c.nodeType == Node.TEXT_NODE and c.data.strip()) for c in children):
            raise ValueError("cannot reorder mixed-content elements")
        reordered = iter(elements[i] for i in order)
        for child in children:
            node.removeChild(child)
        for child in children:
            node.appendChild(next(reordered) if child.nodeType == Node.ELEMENT_NODE else child)


def edit_xml(raw, rules):
    """Apply a bounded sequential edit batch to XML, never through the JSON tree.

    All rules must succeed before bytes are returned. The source is immutable;
    no-op edits return the original bytes, including its lexical spelling.
    """
    if type(rules) is not list or not 1 <= len(rules) <= 64:
        raise ValueError("expected 1–64 XML edit rules")
    with parse_xml_document(raw) as document:
        before = _native_signature(document.childNodes)
        for rule in rules:
            _apply_xml_rule(document, rule)
            # Bound every intermediate document and reject accidental namespace
            # rebinding/injection, not just the final result.
            result = serialize_xml_document(document)
        if _native_signature(document.childNodes) == before:
            return raw
        return result


def read_ooxml_part(source, member):
    """Read the original bytes of one exact XML/relationship part, without parsing."""
    with ZipFile(source) as package:
        return _read_ooxml_member(package, member)


def _read_ooxml_member(package, member):
    if (type(member) is not str or "\\" in member or not member.endswith((".xml", ".rels"))
            or any(p in ("", ".", "..") for p in member.split("/"))):
        raise ValueError("expected an exact OOXML XML part name")
    infos = package.infolist()
    if len(infos) > 10000:
        raise ValueError("OOXML member limit exceeded")
    names = [info.filename for info in infos]
    if (len(set(names)) != len(names)
            or not {"[Content_Types].xml", "_rels/.rels", member} <= set(names)):
        raise ValueError("missing or duplicate OOXML package parts")
    info = package.getinfo(member)
    if info.is_dir() or stat.S_ISLNK(info.external_attr >> 16) or info.file_size > MAX_XML_BYTES:
        raise ValueError("unsupported OOXML part")
    with package.open(info) as stream:
        raw = stream.read(MAX_XML_BYTES + 1)
    if len(raw) != info.file_size:
        raise ValueError("OOXML part size mismatch")
    return raw


def write_replaced_members(original, destination, replacements):
    """Common OOXML package update: keep member order, metadata and untouched bytes.

    Domain-specific validation and atomic publication remain the caller's job.
    """
    names = original.namelist()
    if len(names) != len(set(names)):
        raise ValueError("duplicate ZIP members unsupported")
    if not set(replacements) <= set(names):
        raise ValueError("replacement member not found")
    if any(type(value) is not bytes for value in replacements.values()):
        raise ValueError("replacement payloads must be bytes")
    # All current path-based callers publish to new files, buffer callers own
    # their output buffers. Never truncate an existing input package.
    mode = "x" if isinstance(destination, (str, Path)) else "w"
    with ZipFile(destination, mode) as output:
        output.comment = original.comment
        for entry in original.infolist():
            payload = (replacements[entry.filename] if entry.filename in replacements
                       else original.read(entry))
            output.writestr(copy(entry), payload)


def copy_with_replacements(source, destination, replacements):
    """Write a new package using the common member writer; no extraction."""
    with ZipFile(source) as original:
        write_replaced_members(original, destination, replacements)


@contextmanager
def stage_new_package(destination):
    """Publish a completed new OOXML package exclusively."""
    destination = Path(destination)
    with tempfile.TemporaryDirectory(prefix=".ooxml-edit-", dir=destination.parent) as staging:
        staged = Path(staging) / ("complete" + destination.suffix)
        yield staged
        os.link(staged, destination)


def edit_ooxml_part(source, destination, member, rules, *, validate=None):
    """Edit one XML part and atomically publish a new package.

    Control/relationship parts require specialized Office operations.
    A caller may supply independent package validation before publication.
    """
    if not isinstance(member, str) or member == "[Content_Types].xml" or member.endswith(".rels"):
        raise ValueError("package control and relationship parts require specialized edits")
    with ZipFile(source) as original:
        entries = original.infolist()
        if len(entries) > 2000 or sum(info.file_size for info in entries) > 64_000_000:
            raise ValueError("package edit size or member limit exceeded")
        for info in entries:
            if (info.flag_bits & 1 or stat.S_ISLNK(info.external_attr >> 16)
                    or "\\" in info.filename
                    or any(p in ("", ".", "..") for p in info.filename.rstrip("/").split("/"))):
                raise ValueError("unsafe OOXML package member")
        raw = _read_ooxml_member(original, member)
        result = edit_xml(raw, rules)
        with stage_new_package(destination) as staged:
            write_replaced_members(original, staged, {member: result})
            if validate is not None:
                validate(staged)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def main(argv=None):
    from ironlib.ironmate_cli import ToolParser, guard

    parser = ToolParser(prog="ironmate.py xml", tool="ironmate.py xml", description=__doc__)
    parser.add_argument("mode", choices=("extract", "edit", "to-json", "from-json"))
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--part", help="exact XML member of an OOXML package (not from-json)")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--rules", type=Path, help="edit: TOML file with [[rules]]")
    parser.add_argument("--package-output", action="store_true", help="edit: write new OOXML package instead of XML part")
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
        if args.mode == "edit":
            if args.rules is None:
                raise ValueError("edit requires --rules")
            with args.rules.open("rb") as stream:
                config = stream.read(MAX_XML_BYTES + 1)
            if len(config) > MAX_XML_BYTES:
                raise ValueError("rules file exceeds size limit")
            rules = tomllib.loads(config.decode("utf-8"))
            if set(rules) != {"rules"}:
                raise ValueError("expected TOML [[rules]]")
            rules = rules["rules"]
            if args.package_output:
                if args.part is None or args.source == "-" or args.output is None:
                    raise ValueError("package output requires --part, OOXML input and --output")
                edit_ooxml_part(args.source, args.output, args.part, rules)
                return 0
        elif args.rules is not None or args.package_output:
            raise ValueError("--rules and --package-output require edit")
        if args.part is not None:
            if args.mode == "from-json" or args.source == "-":
                raise ValueError("--part requires an OOXML file and a read operation")
            raw = read_ooxml_part(args.source, args.part)
        else:
            if args.mode == "extract":
                raise ValueError("extract requires --part")
            limit = MAX_JSON_BYTES if args.mode == "from-json" else MAX_XML_BYTES
            if args.source == "-":
                raw = sys.stdin.buffer.read(limit + 1)
            else:
                with open(args.source, "rb") as stream:
                    raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("input size limit exceeded")
        if args.mode == "extract":
            result = raw
        elif args.mode == "edit":
            result = edit_xml(raw, rules)
        elif args.mode == "from-json":
            try:
                tree = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            except RecursionError as exc:
                raise ValueError("JSON nesting limit exceeded") from exc
            result = structure_to_xml(tree)
        else:
            report = xml_to_structure(raw)
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(result) > MAX_JSON_BYTES:
            raise ValueError("output size limit exceeded")
        if args.output is None:
            sys.stdout.buffer.write(result)
        else:
            with args.output.open("xb") as stream:
                stream.write(result)
        return 0

    return guard("ironmate.py xml", work, json_mode=args.json)
