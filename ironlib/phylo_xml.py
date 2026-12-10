"""Strict single-tree phyloXML 1.20 interchange for flat node/edge records.

No inference, rerooting or graph queries. Unsupported XML fields are rejected;
use xml_structure for general lossless XML interchange.
"""
import math
import re
from xml.dom import Node, minidom

from ironlib import xml_structure as xml

NS = "http://www.phyloxml.org"
XMLNS = "http://www.w3.org/2000/xmlns/"
META = ("schema", "method", "evidence")


def _token(value):
    if not isinstance(value, str) or not value or value != re.sub(r"[ \t\r\n]+", " ", value).strip(" "):
        raise ValueError("expected nonempty XML token without whitespace loss")
    return value


def _length(value):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("expected finite numeric branch length")
    return float(value)


def _ordered(tree):
    return dict(tree, nodes=sorted(tree["nodes"], key=lambda n: n["id"]),
                edges=sorted(tree["edges"], key=lambda e: (e["source"], e["target"])))


def write_phylogeny(tree):
    """Write UTF-8 bytes; verify the same tree is recovered, ignoring row order."""
    if type(tree["rooted"]) is not bool:
        raise ValueError("rooted must be boolean")
    nodes = {}
    for row in tree["nodes"]:
        key = _token(row["id"])
        if key in nodes or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", key):
            raise ValueError("duplicate or invalid clade id_source")
        nodes[key] = row
    root = tree["representation_root"]
    if root not in nodes or len(nodes) > xml.MAX_NODES:
        raise ValueError("missing root or too many clades")
    children = {key: [] for key in nodes}
    incoming = {}
    for edge in tree["edges"]:
        child, parent = edge["source"], edge["target"]
        if child not in nodes or parent not in nodes or child == root or child in incoming:
            raise ValueError("invalid clade parent or duplicate edge")
        incoming[child] = edge
        children[parent].append(child)
    with minidom.getDOMImplementation().createDocument(NS, "phyloxml", None) as doc:
        doc.documentElement.setAttributeNS(XMLNS, "xmlns", NS)

        def add(parent, tag, attrs=(), text=None):
            element = doc.createElementNS(NS, tag)
            parent.appendChild(element)
            for name, value in attrs:
                element.setAttribute(name, value)
            if text is not None:
                element.appendChild(doc.createTextNode(text))
            return element

        def prop(parent, key, value, scope):
            add(parent, "property", (("ref", "ironmate:" + key), ("datatype", "xsd:string"),
                                     ("applies_to", scope)), _token(value))

        phy = add(doc.documentElement, "phylogeny", (("rooted", str(tree["rooted"]).lower()),
                  ("branch_length_unit", _token(tree["branch_length_unit"]))))
        visited = set()

        def clade(parent, key, depth):
            if key in visited or depth > xml.MAX_DEPTH - 3:
                raise ValueError("invalid clade nesting")
            visited.add(key)
            attrs = [("id_source", key)]
            edge = incoming.get(key)
            if edge is not None:
                attrs.append(("branch_length", repr(_length(edge["length"]))))
            element = add(parent, "clade", attrs)
            row = nodes[key]
            if row["label"] is not None:
                add(element, "name", text=_token(row["label"]))
            prop(element, "type", row["type"], "node")
            if edge is not None:
                prop(element, "predicate", edge["predicate"], "parent_branch")
            for child in sorted(children[key]):
                clade(element, child, depth + 1)

        clade(phy, root, 1)
        if visited != nodes.keys():
            raise ValueError("disconnected clades or cycle")
        for key in META:
            prop(phy, key, tree[key], "phylogeny")
        raw = xml.serialize_xml_document(doc)
    if read_phylogeny(raw) != _ordered(tree):
        raise ValueError("tree fields would be lost during phyloXML interchange")
    return raw


def _parts(element, name, attrs, tags):
    if (element.namespaceURI, element.localName) != (NS, name):
        raise ValueError("unexpected phyloXML element")
    actual = {a.name: a.value for a in element.attributes.values() if a.namespaceURI != XMLNS}
    if not actual.keys() <= set(attrs):
        raise ValueError("unsupported phyloXML attribute")
    for child in element.childNodes:
        if child.nodeType == Node.ELEMENT_NODE:
            if child.namespaceURI != NS or child.localName not in tags:
                raise ValueError("unsupported phyloXML field")
        elif child.nodeType != Node.TEXT_NODE or child.data.strip():
            raise ValueError("unsupported phyloXML content")
    return actual


def _text(element):
    if any(a.namespaceURI != XMLNS for a in element.attributes.values()):
        raise ValueError("unsupported text attribute")
    if any(c.nodeType != Node.TEXT_NODE for c in element.childNodes):
        raise ValueError("expected plain XML text")
    return _token("".join(c.data for c in element.childNodes))


def _properties(element, expected):
    values = {}
    for prop in xml.element_children(element):
        if prop.localName != "property":
            continue
        ref = prop.getAttribute("ref")
        key = ref.removeprefix("ironmate:")
        attrs = {a.name: a.value for a in prop.attributes.values() if a.namespaceURI != XMLNS}
        if key not in expected or key in values or attrs != {
                "ref": "ironmate:" + key, "datatype": "xsd:string", "applies_to": expected[key]}:
            raise ValueError("unsupported or duplicate phyloXML property")
        if any(c.nodeType != Node.TEXT_NODE for c in prop.childNodes):
            raise ValueError("expected property text")
        values[key] = _token("".join(c.data for c in prop.childNodes))
    if values.keys() != expected.keys():
        raise ValueError("missing phyloXML profile property")
    return values


def read_phylogeny(raw):
    """Read the Ironmate single-tree profile, preserving IDs and edge semantics."""
    with xml.parse_xml_document(raw) as doc:
        container = doc.documentElement
        _parts(container, "phyloxml", (), ("phylogeny",))
        phy = xml.child_element(container, NS, "phylogeny")
        attrs = _parts(phy, "phylogeny", ("rooted", "branch_length_unit"), ("clade", "property"))
        rooted = attrs.get("rooted")
        if rooted not in ("true", "false", "1", "0"):
            raise ValueError("missing or invalid rooted flag")
        tree = dict(_properties(phy, dict.fromkeys(META, "phylogeny")), rooted=rooted in ("true", "1"),
                    branch_length_unit=_token(attrs.get("branch_length_unit")), nodes=[], edges=[])
        seen = set()

        def visit(element, parent=None):
            attrs = _parts(element, "clade", ("id_source", "branch_length"), ("name", "property", "clade"))
            key = attrs.get("id_source", "")
            if key in seen or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", key):
                raise ValueError("duplicate or invalid clade id_source")
            seen.add(key)
            expected = {"type": "node"}
            if parent is not None:
                expected["predicate"] = "parent_branch"
            props = _properties(element, expected)
            label = xml.child_element(element, NS, "name", required=False)
            tree["nodes"].append(dict(id=key, type=props["type"], label=None if label is None else _text(label)))
            if parent is None:
                if "branch_length" in attrs:
                    raise ValueError("root must not have a parent branch")
                tree["representation_root"] = key
            else:
                raw_length = attrs.get("branch_length", "")
                if not re.fullmatch(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", raw_length):
                    raise ValueError("missing or invalid branch length")
                tree["edges"].append(dict(source=key, target=parent, predicate=props["predicate"],
                                          length=_length(float(raw_length))))
            for child in xml.element_children(element):
                if child.localName == "clade":
                    visit(child, key)

        visit(xml.child_element(phy, NS, "clade"))
        tree["negative_branch_lengths"] = sum(e["length"] < 0 for e in tree["edges"])
        return _ordered(tree)
