"""Bounded, namespace-preserving XML structure interchange (not RDF semantics).

The JSON tree preserves qualified names, namespace declarations, attributes,
ordered children and mixed text. It is not a byte-preserving XML archive.
"""
from __future__ import annotations

import json
import stat
from collections import Counter
from copy import copy
import sys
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


def xml_inventory(raw):
    """Describe native XML before projection to JSON; do not return text values."""
    with parse_xml_document(raw) as document:
        elements = Counter()
        attributes = Counter()
        namespaces = set()
        kinds = Counter()
        mixed = 0

        def qualified(node):
            return ("{" + node.namespaceURI + "}" + node.localName
                    if node.namespaceURI else node.nodeName)

        for node in _walk(document):
            kinds[node.nodeType] += 1
            if node.nodeType != Node.ELEMENT_NODE:
                continue
            elements[qualified(node)] += 1
            for index in range(node.attributes.length):
                attr = node.attributes.item(index)
                if attr.name == "xmlns" or attr.prefix == "xmlns":
                    namespaces.add((attr.name, attr.value or ""))
                else:
                    attributes[qualified(attr)] += 1
            if (any(c.nodeType == Node.ELEMENT_NODE for c in node.childNodes)
                    and any(c.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)
                            and c.data.strip() for c in node.childNodes)):
                mixed += 1
        return {"root": qualified(document.documentElement),
                "bytes": len(raw), "elements": dict(sorted(elements.items())),
                "attributes": dict(sorted(attributes.items())),
                "namespaces": [{"name": name, "uri": uri} for name, uri in sorted(namespaces)],
                "text_nodes": kinds[Node.TEXT_NODE], "cdata_nodes": kinds[Node.CDATA_SECTION_NODE],
                "comments": kinds[Node.COMMENT_NODE], "processing_instructions": kinds[Node.PROCESSING_INSTRUCTION_NODE],
                "mixed_content_elements": mixed}


def xml_to_structure(raw):
    """Project the native document to JSON without losing prefixes or mixed content."""
    def convert(node):
        if node.nodeType == Node.ELEMENT_NODE:
            return {"kind": "element", "name": node.tagName,
                    "attributes": {key: "" if key == "xmlns" and value is None else value
                                   for key, value in node.attributes.items()},
                    "children": [convert(child) for child in node.childNodes]}
        if node.nodeType == Node.PROCESSING_INSTRUCTION_NODE:
            return {"kind": "pi", "target": node.target, "text": node.data}
        kinds = {Node.TEXT_NODE: "text", Node.CDATA_SECTION_NODE: "cdata",
                 Node.COMMENT_NODE: "comment"}
        if node.nodeType not in kinds:
            raise ValueError("unsupported XML node")
        return {"kind": kinds[node.nodeType], "text": node.data}

    with parse_xml_document(raw) as document:
        return {"schema": SCHEMA, "children": [convert(node) for node in document.childNodes]}


def structure_to_xml(tree):
    """Serialize an explicit tree, reparse, and reject structural loss or injection."""
    if (type(tree) is not dict or set(tree) != {"schema", "children"}
            or tree["schema"] != SCHEMA or type(tree["children"]) is not list):
        raise ValueError("invalid XML structure")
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
        if type(node) is not dict:
            raise ValueError("invalid XML node")
        kind = node.get("kind")
        if kind == "element":
            if (set(node) != {"kind", "name", "attributes", "children"}
                    or type(node["attributes"]) is not dict or type(node["children"]) is not list):
                raise ValueError("invalid element")
            name = string(node["name"])
            emit("<" + name)
            for key, value in node["attributes"].items():
                emit(" " + string(key) + "=" + quoteattr(string(value)))
            emit(">")
            for child in node["children"]:
                visit(child, depth + 1)
            emit("</" + name + ">")
            return
        if kind == "pi":
            if set(node) != {"kind", "target", "text"}:
                raise ValueError("invalid processing instruction")
            emit("<?" + string(node["target"]) + " " + string(node["text"]) + "?>")
            return
        if set(node) != {"kind", "text"}:
            raise ValueError("invalid XML content")
        value = string(node["text"])
        if kind == "text":
            emit(escape(value, {"\r": "&#13;"}))
        elif kind == "cdata":
            emit("<![CDATA[" + value + "]]>")
        elif kind == "comment":
            emit("<!--" + value + "-->")
        else:
            raise ValueError("unsupported XML node")

    for node in tree["children"]:
        visit(node, 1)
    result = b"".join(parts)
    if xml_to_structure(result) != tree:
        raise ValueError("XML structure does not round-trip")
    return result


def read_ooxml_part(source, member):
    """Read the original bytes of one exact XML/relationship part, without parsing."""
    if (type(member) is not str or "\\" in member or not member.endswith((".xml", ".rels"))
            or any(p in ("", ".", "..") for p in member.split("/"))):
        raise ValueError("expected an exact OOXML XML part name")
    with ZipFile(source) as package:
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
    parser.add_argument("mode", choices=("inventory", "extract", "to-json", "from-json"))
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--part", help="exact XML member of an OOXML package (not from-json)")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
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
        elif args.mode == "from-json":
            try:
                tree = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            except RecursionError as exc:
                raise ValueError("JSON nesting limit exceeded") from exc
            result = structure_to_xml(tree)
        else:
            report = xml_inventory(raw) if args.mode == "inventory" else xml_to_structure(raw)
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
