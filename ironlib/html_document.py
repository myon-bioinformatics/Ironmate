"""Bounded HTML structure: inventory, reorder and remove.

This parses HTML for editing. It does not observe accessibility, fetch
resources, or decide which nodes are waste. Serialization is structural:
tag and attribute spelling follow the parser, not the source bytes.

    python -S ironmate.py html inventory page.html
    python -S ironmate.py html reorder page.html --path 0 --order 1,0 -o out.html
    python -S ironmate.py html remove page.html --path 0,2 -o out.html
"""
from __future__ import annotations

from html import escape
from html.parser import HTMLParser
from pathlib import Path

SCHEMA = "ironmate-html-document/1"
MAX_BYTES = 2 * 1024 * 1024
MAX_DEPTH = 256
MAX_NODES = 100_000
VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
RAW = frozenset(("script", "style"))


class _Node:
    __slots__ = ("tag", "attrs", "children")

    def __init__(self, tag, attrs=None):
        self.tag = tag
        self.attrs = list(attrs or ())
        self.children = []


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("#document")
        self.stack = [self.root]
        self.nodes = 1

    def _add(self, node):
        if self.nodes >= MAX_NODES:
            raise ValueError("HTML node limit exceeded")
        if len(self.stack) > MAX_DEPTH:
            raise ValueError("HTML depth limit exceeded")
        self.stack[-1].children.append(node)
        self.nodes += 1
        return node

    def handle_starttag(self, tag, attrs):
        node = self._add(_Node(tag, attrs))
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self._add(_Node(tag, attrs))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                return

    def handle_data(self, data):
        if data:
            self._add(_Node("#text", [("#text", data)]))

    def handle_comment(self, data):
        self._add(_Node("#comment", [("#comment", data)]))


def parse_html(html: str) -> _Node:
    if not isinstance(html, str):
        raise ValueError("HTML must be text")
    raw = html.encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError("HTML exceeds byte limit")
    builder = _Builder()
    builder.feed(html)
    builder.close()
    return builder.root


def _elements(node: _Node):
    return [child for child in node.children if child.tag not in ("#text", "#comment")]


def _walk(node: _Node, path=()):
    yield path, node
    element_index = 0
    for child in node.children:
        if child.tag in ("#text", "#comment"):
            continue
        yield from _walk(child, path + (element_index,))
        element_index += 1


def _resolve(root: _Node, path) -> _Node:
    if not isinstance(path, (list, tuple)) or any(type(step) is not int or step < 0 for step in path):
        raise ValueError("path must be a list of nonnegative element indexes")
    node = root
    for step in path:
        kids = _elements(node)
        if step >= len(kids):
            raise ValueError("path does not match an element")
        node = kids[step]
    return node


def inventory(html: str) -> dict:
    root = parse_html(html)
    counts = {}
    elements = 0
    for _path, node in _walk(root):
        if node.tag == "#document":
            continue
        elements += 1
        counts[node.tag] = counts.get(node.tag, 0) + 1
    return {"schema": SCHEMA, "elements": elements, "tags": dict(sorted(counts.items()))}


def reorder(html: str, path, order) -> str:
    root = parse_html(html)
    parent = _resolve(root, path)
    kids = _elements(parent)
    if (not isinstance(order, (list, tuple)) or sorted(order) != list(range(len(kids)))
            or any(type(step) is not int for step in order)):
        raise ValueError("order must be a permutation of the parent element indexes")
    positions = [index for index, child in enumerate(parent.children) if child.tag not in ("#text", "#comment")]
    chosen = [kids[step] for step in order]
    for position, child in zip(positions, chosen):
        parent.children[position] = child
    return serialize(root)


def remove(html: str, path) -> str:
    if not path:
        raise ValueError("remove path must name one element")
    root = parse_html(html)
    parent = _resolve(root, path[:-1])
    target = _resolve(root, path)
    parent.children = [child for child in parent.children if child is not target]
    return serialize(root)


def serialize(node: _Node) -> str:
    if node.tag == "#document":
        return "".join(serialize(child) for child in node.children)
    if node.tag == "#text":
        return escape(node.attrs[0][1], quote=False)
    if node.tag == "#comment":
        return f"<!--{node.attrs[0][1]}-->"
    attrs = []
    for key, value in node.attrs:
        if value is None:
            attrs.append(f" {key}")
        else:
            attrs.append(f' {key}="{escape(value, quote=True)}"')
    open_tag = f"<{node.tag}{''.join(attrs)}>"
    if node.tag in VOID:
        return open_tag
    if node.tag in RAW:
        body = "".join(child.attrs[0][1] for child in node.children if child.tag == "#text")
        if f"</{node.tag}" in body.lower():
            raise ValueError(f"{node.tag} text contains a closing tag")
        return open_tag + body + f"</{node.tag}>"
    return open_tag + "".join(serialize(child) for child in node.children) + f"</{node.tag}>"


def _parse_path(text: str):
    if text == "":
        return []
    return [int(part) for part in text.split(",")]


def _parse_order(text: str):
    return [int(part) for part in text.split(",")]


def main(argv=None) -> int:
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(prog="ironmate.py html", description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=("inventory", "reorder", "remove"))
    parser.add_argument("source", type=Path)
    parser.add_argument("--path", default="", help="comma-separated element indexes")
    parser.add_argument("--order", help="reorder: comma-separated permutation")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    try:
        html = args.source.read_text(encoding="utf-8")
        if args.mode == "inventory":
            print(json.dumps(inventory(html), ensure_ascii=False))
            return 0
        if args.output is None:
            raise ValueError("reorder and remove need a new --output path")
        if args.output.exists():
            raise ValueError("output path already exists")
        path = _parse_path(args.path)
        if args.mode == "reorder":
            if not args.order:
                raise ValueError("reorder needs --order")
            result = reorder(html, path, _parse_order(args.order))
        else:
            result = remove(html, path)
        args.output.write_text(result, encoding="utf-8")
        return 0
    except (OSError, ValueError) as error:
        print(f"html: {error}", file=sys.stderr)
        return 2
