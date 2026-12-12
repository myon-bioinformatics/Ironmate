# ascii_artist.py
# metadata: __all__=48 | base_sha=7c21bacfac7b60327b77f9b31a87869ef7838a7e | updated_at=2026-09-23T05:39:43Z
"""ASCII art generation, conversion, layout and text-based diagrams in one standard-library file."""

import argparse, csv, html, json, math, re, sys, unicodedata
from graphlib import CycleError, TopologicalSorter
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Literal, Mapping
from urllib.parse import urlsplit

__all__ = [
    "generate_square",
    "generate_triangle",
    "generate_diamond",
    "generate_box",
    "box_html",
    "get_template",
    "list_templates",
    "banner",
    "banner_charset",
    "render_table",
    "render_prompt_ascii",
    "SUPPORTED",
    "UNSUPPORTED",
    "Node",
    "Edge",
    "Diagram",
    "diagram",
    "to_dict",
    "from_dict",
    "render_diagram",
    "flow",
    "branch",
    "tree",
    "json_tree",
    "to_json",
    "from_json",
    "to_edges",
    "from_edges",
    "to_adjacency",
    "from_adjacency",
    "to_mermaid",
    "from_mermaid",
    "to_dot",
    "from_dot",
    "to_markdown_outline",
    "from_markdown_outline",
    "validate_flow",
    "flow_html",
    "flow_mermaid",
    "flow_markdown",
    "flow_fence_html",
    "flow_fragment_css",
    "flow_document",
    "flow_css",
    "patch_flow",
    "import_flow_workspace",
    "validate_flow_workspace",
    "read_flow_workspace",
    "flow_workspace_bytes",
    "patch_flow_workspace",
    "AXIS_SCHEMA",
    "validate_axis",
    "parse_axis_json",
    "axis_html",
    "axis_markdown",
    "axis_fence_html",
    "FIGURE_SCHEMA",
    "FIGURE_KINDS",
    "validate_checklist",
    "checklist_html",
    "make_figure",
    "figure_template",
    "validate_figure",
    "parse_figure_json",
    "figure_html",
    "figure_markdown",
    "figure_fence_html",
    "diagram_diff",
    "compare_diagram_figures",
    "validate_grid",
    "grid_from_text",
    "grid_text",
    "grid_html",
    "grid_svg",
]

SUPPORTED = {
    "generation": [
        "square / triangle / diamond / box text-art generation",
        "non-empty single-line string tokens, including Unicode",
        "built-in text-art templates",
        "built-in 5-row banner font (A-Z, 0-9, space and common punctuation)",
        "plain-text tables with display_width-based (CJK-aware) padding",
        "bounded numeric grid with explicit text and cell-color projections",
        "Diagram IR with deterministic flow / branch / tree rendering",
        "lossless Diagram <-> dict / JSON serialization",
        "edge-list and adjacency adapters",
        "Mermaid / DOT / Markdown-outline subset conversion",
        "JSON tree preview of literal types, commas and indexed arrays with optional caller-owned validation",
        "PySaiyanWeBoo HTML contract v1 document emission for Diagram or text art",
    ],
    "llm_adapter": [
        "plain callable generator",
        "string result or object with string .text attribute",
    ],
    "sanitization": [
        "common system/user/assistant wrapper lines",
        "Markdown backtick or tilde fences",
        "common ASCII-art preamble lines",
        "CRLF/CR line-ending normalization",
    ],
    "distribution": [
        "single-file copying and vendoring",
        "Python standard-library-only runtime",
    ],
}

UNSUPPORTED = {
    "layout": [
        "terminal-cell-perfect alignment for wide Unicode or emoji",
        "font-aware glyph measurement",
        "automatic monospace capability detection",
    ],
    "rendering": [
        "ANSI color rendering",
        "terminal capability negotiation",
        "image/raster rendering or image decoding",
        "banner glyphs outside the built-in A-Z / 0-9 / punctuation set",
        "multi-line table cells or automatic column wrapping",
    ],
    "parsing": [
        "full Markdown parsing",
        "general-purpose graph layout or cyclic graph rendering",
        "fuzzy removal of arbitrary prose around generated art",
    ],
    "integration": [
        "direct dependency on a specific LLM SDK",
        "repository-local runtime assets or configuration files",
    ],
}


@dataclass(frozen=True)
class Node:
    """One logical node in the diagram intermediate representation."""

    id: str
    label: str


@dataclass(frozen=True)
class Edge:
    """One directed edge in the diagram intermediate representation."""

    source: str
    target: str


@dataclass(frozen=True)
class Diagram:
    """Small immutable DAG-oriented intermediate representation."""

    nodes: tuple[Node, ...]
    edges: tuple[Edge, ...]


def _normalize_node(value: str | Node) -> Node:
    if isinstance(value, Node):
        node = value
    elif isinstance(value, str):
        node = Node(value, value)
    else:
        raise TypeError("nodes must contain strings or Node values")
    if not node.id or "\n" in node.id or "\r" in node.id:
        raise ValueError("node id must be a non-empty single-line string")
    if not node.label or "\n" in node.label or "\r" in node.label:
        raise ValueError("node label must be a non-empty single-line string")
    return node


def _normalize_edge(value: tuple[str, str] | Edge) -> Edge:
    if isinstance(value, Edge):
        edge = value
    elif isinstance(value, tuple) and len(value) == 2:
        edge = Edge(str(value[0]), str(value[1]))
    else:
        raise TypeError("edges must contain Edge values or (source, target) tuples")
    if not edge.source or not edge.target:
        raise ValueError("edge endpoints must be non-empty")
    return edge


def _diagram_sorter(value: Diagram) -> TopologicalSorter:
    """Validate diagram endpoints and prepare the stdlib DAG sorter."""
    node_ids = [node.id for node in value.nodes]
    if len(node_ids) != len(set(node_ids)):
        raise ValueError("node ids must be unique")
    predecessors = {node_id: [] for node_id in node_ids}
    for edge in value.edges:
        if edge.source not in predecessors or edge.target not in predecessors:
            raise ValueError("every edge endpoint must reference a known node")
        if edge.source == edge.target:
            raise ValueError("self edges are not supported")
        predecessors[edge.target].append(edge.source)
    sorter = TopologicalSorter(predecessors)
    try:
        sorter.prepare()
    except CycleError as exc:
        raise ValueError("diagram must be acyclic") from exc
    return sorter


def _validate_dag(value: Diagram) -> None:
    _diagram_sorter(value)


def _topological_layers(value: Diagram) -> list[list[str]]:
    """Only the ordered frontiers needed by the renderer."""
    sorter = _diagram_sorter(value)
    rank = {node.id: index for index, node in enumerate(value.nodes)}
    layers = []
    while sorter.is_active():
        layer = sorted(sorter.get_ready(), key=rank.__getitem__)
        layers.append(layer)
        sorter.done(*layer)
    return layers


def diagram(
    nodes: Iterable[str | Node],
    edges: Iterable[tuple[str, str] | Edge] = (),
) -> Diagram:
    """Build and validate a normalized DAG intermediate representation."""

    value = Diagram(
        tuple(_normalize_node(node) for node in nodes),
        tuple(_normalize_edge(edge) for edge in edges),
    )
    _validate_dag(value)
    return value


def to_dict(value: Diagram) -> dict[str, Any]:
    """Serialize a Diagram losslessly to JSON-compatible builtins."""

    _validate_dag(value)
    return {
        "nodes": [{"id": node.id, "label": node.label} for node in value.nodes],
        "edges": [{"source": edge.source, "target": edge.target} for edge in value.edges],
    }


def from_dict(value: Mapping[str, Any]) -> Diagram:
    """Deserialize the canonical dictionary form back into a Diagram."""

    if not isinstance(value, Mapping):
        raise TypeError("diagram data must be a mapping")
    if set(value) - {"nodes", "edges"}:
        raise ValueError("expected nodes/edges Diagram; card flows use validate_flow")
    raw_nodes = value.get("nodes", ())
    raw_edges = value.get("edges", ())
    if not isinstance(raw_nodes, (list, tuple)) or not isinstance(raw_edges, (list, tuple)):
        raise TypeError("nodes and edges must be sequences")

    nodes: list[Node] = []
    for raw in raw_nodes:
        if not isinstance(raw, Mapping):
            raise TypeError("serialized nodes must be mappings")
        node_id = raw.get("id")
        label = raw.get("label")
        if not isinstance(node_id, str):
            raise TypeError(
                f"serialized node id must be str, got {type(node_id).__name__}"
            )
        if not isinstance(label, str):
            raise TypeError(
                f"serialized node {node_id!r} label must be str, got {type(label).__name__}"
            )
        nodes.append(Node(node_id, label))

    edges: list[Edge] = []
    for raw in raw_edges:
        if not isinstance(raw, Mapping):
            raise TypeError("serialized edges must be mappings")
        source = raw.get("source")
        target = raw.get("target")
        if not isinstance(source, str):
            raise TypeError(
                f"serialized edge source must be str, got {type(source).__name__}"
            )
        if not isinstance(target, str):
            raise TypeError(
                f"serialized edge target must be str, got {type(target).__name__}"
            )
        edges.append(Edge(source, target))
    return diagram(nodes, edges)



def to_json(value: Diagram, *, indent: int | None = 2) -> str:
    """Serialize Diagram to canonical JSON. LOSSLESS with from_json()."""

    return json.dumps(to_dict(value), ensure_ascii=False, indent=indent)


def from_json(text: str) -> Diagram:
    """Deserialize canonical Diagram JSON."""

    if not isinstance(text, str):
        raise TypeError("json input must be a string")
    return from_dict(json.loads(text))


def to_edges(value: Diagram) -> list[tuple[str, str]]:
    """Return the directed edge list. NORMALIZED: node labels are omitted."""

    _validate_dag(value)
    return [(edge.source, edge.target) for edge in value.edges]


def from_edges(
    edges: Iterable[tuple[str, str] | Edge],
    *,
    labels: Mapping[str, str] | None = None,
) -> Diagram:
    """Build Diagram from edges in first-seen insertion order (Python 3.7+)."""

    normalized = [_normalize_edge(edge) for edge in edges]
    seen: dict[str, None] = {}
    for edge in normalized:
        seen.setdefault(edge.source, None)
        seen.setdefault(edge.target, None)
    labels = labels or {}
    nodes = [Node(node_id, labels.get(node_id, node_id)) for node_id in seen]
    return diagram(nodes, normalized)


def to_adjacency(value: Diagram) -> dict[str, list[str]]:
    """Return deterministic adjacency mapping for every node."""

    _validate_dag(value)
    result = {node.id: [] for node in value.nodes}
    for edge in value.edges:
        result[edge.source].append(edge.target)
    return result


def from_adjacency(
    value: Mapping[str, Iterable[str]],
    *,
    labels: Mapping[str, str] | None = None,
) -> Diagram:
    """Build Diagram preserving first-seen insertion order (Python 3.7+)."""

    if not isinstance(value, Mapping):
        raise TypeError("adjacency input must be a mapping")
    edges: list[Edge] = []
    seen: dict[str, None] = {}
    for source, targets in value.items():
        if not isinstance(source, str):
            raise TypeError("adjacency keys must be strings")
        seen.setdefault(source, None)
        for target in targets:
            if not isinstance(target, str):
                raise TypeError("adjacency targets must be strings")
            seen.setdefault(target, None)
            edges.append(Edge(source, target))
    labels = labels or {}
    nodes = [Node(node_id, labels.get(node_id, node_id)) for node_id in seen]
    return diagram(nodes, edges)


def _quote_label(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def _unquote_label(text: str) -> str:
    result: list[str] = []
    escaped = False
    for char in text:
        if escaped:
            result.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            result.append(char)
    if escaped:
        result.append("\\")
    return "".join(result)


def _unquote_json_string(encoded: str) -> str:
    """Decode one JSON quoted-string layer used by Mermaid node metadata."""

    return json.loads(f'"{encoded}"')


def to_mermaid(value: Diagram, *, direction: str = "TD") -> str:
    """Serialize a Mermaid subset using compact JSON node metadata for round-trip."""

    _validate_dag(value)
    if direction not in {"TD", "TB", "LR", "RL", "BT"}:
        raise ValueError("unsupported Mermaid direction")
    aliases = {node.id: f"n{index}" for index, node in enumerate(value.nodes)}
    lines = [f"flowchart {direction}"]
    for node in value.nodes:
        # Preserve the original ID inside the emitted label metadata.
        payload = json.dumps(
            {"id": node.id, "label": node.label},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        lines.append(f'    {aliases[node.id]}["{_quote_label(payload)}"]')
    for edge in value.edges:
        lines.append(f"    {aliases[edge.source]} --> {aliases[edge.target]}")
    return "\n".join(lines)


_MERMAID_NODE_RE = re.compile(r'^\s*([A-Za-z0-9_.-]+)\["((?:\\.|[^"])*)"\]\s*$')
_MERMAID_EDGE_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*-->\s*([A-Za-z0-9_.-]+)\s*$")


def from_mermaid(text: str) -> Diagram:
    """Parse the flowchart subset emitted by to_mermaid()."""

    if not isinstance(text, str):
        raise TypeError("Mermaid input must be a string")
    nodes: list[Node] = []
    edges: list[Edge] = []
    for index, line in enumerate(text.splitlines()):
        stripped = line.strip()
        if not stripped:
            continue
        if index == 0 and stripped.startswith("flowchart "):
            continue
        node_match = _MERMAID_NODE_RE.fullmatch(line)
        if node_match:
            encoded_payload = node_match.group(2)
            payload_text = _unquote_json_string(encoded_payload)
            payload = json.loads(payload_text)
            if not isinstance(payload, dict):
                raise ValueError("Mermaid node payload must be an object")
            node_id = payload.get("id")
            label = payload.get("label")
            if not isinstance(node_id, str) or not isinstance(label, str):
                raise ValueError("Mermaid node payload requires string id and label")
            nodes.append(Node(node_id, label))
            continue
        edge_match = _MERMAID_EDGE_RE.fullmatch(line)
        if edge_match:
            edges.append(
                Edge(_unquote_label(edge_match.group(1)), _unquote_label(edge_match.group(2)))
            )
            continue
        raise ValueError(f"unsupported Mermaid line: {line!r}")

    alias_to_id = {f"n{index}": node.id for index, node in enumerate(nodes)}
    resolved_edges = [
        Edge(alias_to_id.get(edge.source, edge.source), alias_to_id.get(edge.target, edge.target))
        for edge in edges
    ]
    return diagram(nodes, resolved_edges)


def to_dot(value: Diagram) -> str:
    """Serialize to a small Graphviz DOT digraph subset."""

    _validate_dag(value)
    lines = ["digraph G {"]
    for node in value.nodes:
        lines.append(f'  "{_quote_label(node.id)}" [label="{_quote_label(node.label)}"];')
    for edge in value.edges:
        lines.append(f'  "{_quote_label(edge.source)}" -> "{_quote_label(edge.target)}";')
    lines.append("}")
    return "\n".join(lines)


# Matches one quoted DOT token while allowing backslash-escaped characters.
_DOT_TOKEN = r'"((?:\\.|[^"\\])*)"'
_DOT_NODE_RE = re.compile(
    rf"^\s*{_DOT_TOKEN}\s+\[label={_DOT_TOKEN}\];\s*$"
)
_DOT_EDGE_RE = re.compile(
    rf"^\s*{_DOT_TOKEN}\s*->\s*{_DOT_TOKEN};\s*$"
)


def from_dot(text: str) -> Diagram:
    """Parse the narrow DOT subset emitted by to_dot()."""

    if not isinstance(text, str):
        raise TypeError("DOT input must be a string")
    nodes: list[Node] = []
    edges: list[Edge] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped == "digraph G {" or stripped == "}":
            continue
        node_match = _DOT_NODE_RE.fullmatch(line)
        if node_match:
            nodes.append(
                Node(_unquote_label(node_match.group(1)), _unquote_label(node_match.group(2)))
            )
            continue
        edge_match = _DOT_EDGE_RE.fullmatch(line)
        if edge_match:
            edges.append(
                Edge(_unquote_label(edge_match.group(1)), _unquote_label(edge_match.group(2)))
            )
            continue
        raise ValueError(f"unsupported DOT line: {line!r}")
    return diagram(nodes, edges)


def to_markdown_outline(value: Diagram) -> str:
    """Render a DAG as a normalized ATX-heading outline by topological layer."""

    layers = _topological_layers(value)
    labels = {node.id: node.label for node in value.nodes}
    lines: list[str] = []
    for depth, layer in enumerate(layers, start=1):
        prefix = "#" * min(depth, 6)
        for node_id in layer:
            lines.append(f"{prefix} {labels[node_id]}")
    return "\n".join(lines)


_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


def from_markdown_outline(text: str) -> Diagram:
    """Parse ATX headings; generated IDs are local n0, n1, ... identifiers.

    Markdown carries no original Diagram IDs, so these generated IDs are a
    normalized representation and must not be treated as preserved source IDs.
    """

    if not isinstance(text, str):
        raise TypeError("Markdown outline input must be a string")
    nodes: list[Node] = []
    edges: list[Edge] = []
    stack: list[tuple[int, str]] = []
    counter = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        match = _HEADING_RE.fullmatch(line)
        if not match:
            raise ValueError(f"unsupported Markdown outline line: {line!r}")
        level = len(match.group(1))
        node_id = f"n{counter}"
        counter += 1
        nodes.append(Node(node_id, match.group(2)))
        while stack and stack[-1][0] >= level:
            stack.pop()
        if stack:
            edges.append(Edge(stack[-1][1], node_id))
        stack.append((level, node_id))
    return diagram(nodes, edges)


def _charset(name: str) -> dict[str, str]:
    if name == "unicode":
        return {"down": "↓", "tee": "├", "last": "└", "h": "─", "arrow": "→", "pipe": "│"}
    if name == "ascii":
        return {"down": "v", "tee": "+", "last": "\\", "h": "-", "arrow": ">", "pipe": "|"}
    raise ValueError("charset must be 'unicode' or 'ascii'")


def _render_layered_diagram(value: Diagram, *, arrow: str) -> str:
    layers = _topological_layers(value)
    refs = {node.id: index for index, node in enumerate(value.nodes, start=1)}
    labels = {node.id: node.label for node in value.nodes}
    rank = {node_id: index for index, layer in enumerate(layers) for node_id in layer}
    edges_by_layer: list[list[Edge]] = [[] for _ in layers]
    for edge in value.edges:
        edges_by_layer[rank[edge.source]].append(edge)

    sections = []
    for index, layer in enumerate(layers):
        lines = [f"Layer {index + 1}"]
        lines.extend(f"  [{refs[node_id]}] {labels[node_id]}" for node_id in layer)
        lines.extend(
            f"  [{refs[edge.source]}] {arrow} [{refs[edge.target]}]"
            for edge in edges_by_layer[index]
        )
        sections.append("\n".join(lines))
    return "\n\n".join(sections)


def render_diagram(
    value: Diagram, *, charset: str = "unicode", layout: str = "adjacency"
) -> str:
    """Render a DAG in text, preserving the default adjacency output.

    The optional layered layout lists nodes once in topological layers.
    Connectors are shown under their source layer with numbered references,
    so edges that skip layers or link identically labeled nodes stay unambiguous.
    The charset controls the diagram symbols, not the user-supplied labels.
    """

    chars = _charset(charset)
    if layout == "layered":
        return _render_layered_diagram(value, arrow=chars["arrow"])
    if layout != "adjacency":
        raise ValueError("layout must be 'adjacency' or 'layered'")
    _validate_dag(value)
    labels = {node.id: node.label for node in value.nodes}
    outgoing = {node.id: [] for node in value.nodes}
    for edge in value.edges:
        outgoing[edge.source].append(edge.target)

    lines: list[str] = []
    for node in value.nodes:
        lines.append(labels[node.id])
        targets = outgoing[node.id]
        for index, target in enumerate(targets):
            prefix = chars["last"] if index == len(targets) - 1 else chars["tee"]
            lines.append(f"{prefix}{chars['h']}{chars['arrow']} {labels[target]}")
    return "\n".join(lines)


def flow(items: Iterable[str], *, charset: str = "unicode") -> str:
    """Render a deterministic vertical linear flow."""

    labels = [str(item) for item in items]
    if not labels:
        return ""
    if any(not label or "\n" in label or "\r" in label for label in labels):
        raise ValueError("flow labels must be non-empty single-line strings")
    chars = _charset(charset)
    nodes = [Node(str(index), label) for index, label in enumerate(labels)]
    edges = [Edge(str(index), str(index + 1)) for index in range(len(nodes) - 1)]
    _validate_dag(Diagram(tuple(nodes), tuple(edges)))
    return f"\n {chars['down']}\n".join(labels)


def branch(
    root: str,
    branches: Iterable[str],
    target: str | None = None,
    *,
    charset: str = "unicode",
) -> str:
    """Render a one-to-many, optionally many-to-one, topology."""

    branch_labels = [str(label) for label in branches]
    labels = [root, *branch_labels] + ([target] if target is not None else [])
    if any(not isinstance(label, str) or not label or "\n" in label or "\r" in label for label in labels):
        raise ValueError("branch labels must be non-empty single-line strings")
    if not branch_labels:
        return root if target is None else flow([root, target], charset=charset)

    nodes = [Node("root", root)]
    nodes.extend(Node(f"branch_{index}", label) for index, label in enumerate(branch_labels))
    edges = [Edge("root", f"branch_{index}") for index in range(len(branch_labels))]
    if target is not None:
        nodes.append(Node("target", target))
        edges.extend(Edge(f"branch_{index}", "target") for index in range(len(branch_labels)))
    _validate_dag(Diagram(tuple(nodes), tuple(edges)))

    chars = _charset(charset)
    gap = 4
    branch_line = (" " * gap).join(branch_labels)
    centers: list[int] = []
    cursor = 0
    for label in branch_labels:
        centers.append(cursor + len(label) // 2)
        cursor += len(label) + gap
    total_width = len(branch_line)
    root_start = max(0, (total_width - len(root)) // 2)
    root_line = " " * root_start + root

    connector = [" "] * max(total_width, root_start + len(root))
    root_center = root_start + len(root) // 2
    left, right = centers[0], centers[-1]
    if left == right:
        # Single-branch case: keep a straight vertical connector.
        connector[left] = chars["pipe"]
    else:
        # Multi-branch case: span the first/last branch centers and split at root.
        for pos in range(left, right + 1):
            connector[pos] = chars["h"]
        connector[root_center] = "┼" if charset == "unicode" else "+"
        connector[left] = "┌" if charset == "unicode" else "+"
        connector[right] = "┐" if charset == "unicode" else "+"
    arrows = [" "] * len(connector)
    for center in centers:
        arrows[center] = chars["down"]

    lines = [root_line, " " * root_center + chars["pipe"], "".join(connector).rstrip(), "".join(arrows).rstrip(), branch_line]
    if target is not None:
        join = [" "] * len(connector)
        if left == right:
            # Single-branch convergence is a straight vertical path.
            join[left] = chars["pipe"]
        else:
            # Multi-branch convergence mirrors the fan-out above.

            for pos in range(left, right + 1):
                join[pos] = chars["h"]
            join[left] = "└" if charset == "unicode" else "+"
            join[right] = "┘" if charset == "unicode" else "+"
            join[root_center] = "┴" if charset == "unicode" else "+"
        target_start = max(0, (total_width - len(target)) // 2)
        lines.extend(["".join(join).rstrip(), " " * root_center + chars["down"], " " * target_start + target])
    return "\n".join(lines)


def _tree_lines(
    value: Mapping[str, Any],
    *,
    prefix: str,
    charset: str,
) -> list[str]:
    """Render mapping-shaped descendants iteratively to avoid recursion limits."""

    chars = _charset(charset)
    lines: list[str] = []
    stack: list[tuple[list[tuple[str, Any]], int, str]] = [
        (list(value.items()), 0, prefix)
    ]

    while stack:
        entries, index, current_prefix = stack.pop()
        if index >= len(entries):
            continue

        label, children = entries[index]
        last = index == len(entries) - 1
        elbow = chars["last"] if last else chars["tee"]
        lines.append(f"{current_prefix}{elbow}{chars['h']}{chars['arrow']} {label}")

        # LIFO invariant: push the sibling-resume frame first, then children.
        # The child frame below is popped first, so descendants are fully
        # rendered before this saved frame resumes the next sibling.
        stack.append((entries, index + 1, current_prefix))

        if children:
            if not isinstance(children, Mapping):
                raise TypeError("tree children must be mappings")
            child_prefix = current_prefix + (
                "   " if last else f"{chars['pipe']}  "
            )
            stack.append((list(children.items()), 0, child_prefix))

    return lines

def tree(root: str, children: Mapping[str, Any], *, charset: str = "unicode") -> str:
    """Render a deterministic nested tree from mapping-shaped children."""

    if not root or "\n" in root or "\r" in root:
        raise ValueError("tree root must be a non-empty single-line string")
    if not isinstance(children, Mapping):
        raise TypeError("tree children must be a mapping")
    return "\n".join([root, *_tree_lines(children, prefix="", charset=charset)])


_ASCII_TEMPLATES = {
    "icon_ironmate": "   _______\n  /       \\\n | () | () |\n |   ___   |\n  \\_______/\n  [ IRONMATE ]\n",
    "ironmate": "  _____                                _\n |_   _|  _ __    ___    _ __   _ __  | |__    __ _   ___   ___\n   | |   | '__|  / _ \\  | '_ \\ | '_ \\ | '_ \\  / _` | / __| / __|\n   | |   | |    | (_) | | | | || | | || | | || (_| || (__ | (__\n   |_|   |_|     \\___/  |_| |_||_| |_||_| |_| \\__,_| \\___| \\___|\n  IRONMATE - Your J.A.R.V.I.S-inspired assistant\n",
    "welcome": " __        __   _\n \\ \\      / /__| | ___ ___  _ __ ___   ___\n  \\ \\ /\\ / / _ \\ |/ __/ _ \\| '_ ` _ \\ / _ \\\n   \\ V  V /  __/ | (_| (_) | | | | | |  __/\n    \\_/\\_/ \\___|_|\\___\\___/|_| |_| |_|\\___|\n  to IRONMATE!\n",
    "cat": " /\\_/\\\n( o.o )\n > ^ <\n",
    "heart": " **   **\n***** *****\n *********\n  *******\n   *****\n    ***\n     *\n",
    "tree": "    *\n   ***\n  *****\n *******\n    |\n",
    "coffee": "   ( (\n    ) )\n  ........\n  |      |]\n  \\      /\n   `----'\n",
    "dog": "  __\no-''|\\_____/)\n \\_/|_)     )\n    \\  __  /\n    (_/ (_/\n",
    "fish": "    __\n><((('>\n    ``\n",
    "owl": " ,_,\n(O,O)\n(   )\n-\"-\"-\n",
    "rocket": "    /\\\n   /  \\\n   |()|\n   |  |\n  /|  |\\\n /_|__|_\\\n   /\\/\\\n",
    "star": "     /\\\n____/  \\____\n\\          /\n \\        /\n /   /\\   \\\n/___/  \\___\\\n",
}

_FENCE_LINE_RE = re.compile(r"^\s*(?:`{3,}|~{3,})(?:[A-Za-z0-9_.+-]+)?\s*$")
_PREAMBLE_LINE_RE = re.compile(r"^\s*(?:here(?:\'s| is) your ascii art|ascii art)\s*:\s*$", re.IGNORECASE)
_ROLE_LINE_RE = re.compile(r"^\s*(?:\[(?:system|user|assistant)\]|(?:system|user|assistant))\s*:?\s*$", re.IGNORECASE)


def _validate_token(token: str) -> str:
    if not isinstance(token, str):
        raise TypeError("char must be a string token")
    if not token:
        raise ValueError("char must not be empty")
    if "\n" in token or "\r" in token:
        raise ValueError("char must be a single-line token")
    return token


def _generated_text(
    generator: Callable[[str], Any],
    prompt: str,
) -> str:
    if not callable(generator):
        raise TypeError("generator must be callable")
    result = generator(prompt)

    if isinstance(result, str):
        return result
    text = getattr(result, "text", None)
    if isinstance(text, str):
        return text
    raise TypeError("generator result must be a string or provide a string .text attribute")


def _sanitize_ascii_output(text: str) -> str:
    """Remove common chat/Markdown wrappers from generated ASCII text."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")

    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines()
    filtered: list[str] = []
    for line in lines:
        stripped = line.rstrip()
        if _ROLE_LINE_RE.fullmatch(stripped):
            continue
        if _FENCE_LINE_RE.fullmatch(stripped):
            continue
        if _PREAMBLE_LINE_RE.fullmatch(stripped):
            continue
        filtered.append(stripped)

    while filtered and not filtered[0].strip():
        filtered.pop(0)
    while filtered and not filtered[-1].strip():
        filtered.pop()
    return "\n".join(filtered)



def generate_square(size: int, char: str = "*") -> str:
    """Generate a square by repeating a non-empty single-line token.

    size counts token repetitions, not terminal display cells. Unicode and
    multi-code-point tokens are preserved as-is.
    """
    token = _validate_token(char)
    if size <= 0:
        return ""
    row = token * size
    return "\n".join(row for _ in range(size))


def generate_triangle(height: int, char: str = "*") -> str:
    """Generate a left-aligned triangle using token repetition counts."""
    token = _validate_token(char)
    if height <= 0:
        return ""
    return "\n".join(token * i for i in range(1, height + 1))


def generate_diamond(half_height: int, char: str = "*") -> str:
    """Generate a diamond using token repetition counts.

    Padding is ASCII-space based; terminal-cell-perfect alignment for wide
    Unicode tokens is intentionally outside this stdlib-only helper contract.
    """
    token = _validate_token(char)
    if half_height <= 0:
        return ""
    width = 2 * half_height - 1
    upper = [
        " " * ((width - (2 * i - 1)) // 2) + token * (2 * i - 1)
        for i in range(1, half_height + 1)
    ]
    lower = [
        " " * ((width - (2 * i - 1)) // 2) + token * (2 * i - 1)
        for i in range(half_height - 1, 0, -1)
    ]
    return "\n".join(upper + lower)


_BOX_STYLES = {
    "single": {
        "tl": "┌", "tr": "┐", "bl": "└", "br": "┘", "h": "─", "v": "│"
    },
    "double": {
        "tl": "╔", "tr": "╗", "bl": "╚", "br": "╝", "h": "═", "v": "║"
    },
    "rounded": {
        "tl": "╭", "tr": "╮", "bl": "╰", "br": "╯", "h": "─", "v": "│"
    },
    "ascii": {
        "tl": "+", "tr": "+", "bl": "+", "br": "+", "h": "-", "v": "|"
    },
    "heavy": {
        "tl": "┏", "tr": "┓", "bl": "┗", "br": "┛", "h": "━", "v": "┃"
    },
}


def display_width(text: str) -> int:
    """Terminal cell width: East Asian wide/fullwidth count 2, combining marks and zero-width count 0."""
    width = 0
    for ch in text:
        if unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf"):
            continue
        width += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return width


def _box_padding(padding: int | tuple[int, int]) -> tuple[int, int]:
    """Return (horizontal, vertical) padding. A single int is horizontal only."""
    if isinstance(padding, int) and not isinstance(padding, bool):
        if padding < 0:
            raise ValueError("padding must be a non-negative integer")
        return padding, 0
    if (
        isinstance(padding, tuple)
        and len(padding) == 2
        and all(isinstance(part, int) and not isinstance(part, bool) and part >= 0 for part in padding)
    ):
        return padding[0], padding[1]
    raise ValueError("padding must be a non-negative integer or an H,V pair")


def _clusters(text: str) -> list[str]:
    """Split into base characters plus any following combining or format marks."""
    clusters: list[str] = []
    for char in text:
        if clusters and (unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me", "Cf")):
            clusters[-1] += char
        else:
            clusters.append(char)
    return clusters


def _wrap_display(text: str, width: int) -> list[str]:
    """Wrap a single line to a maximum display width, preferring breaks at spaces."""
    if width < 1:
        raise ValueError("wrap width must be a positive integer")
    if display_width(text) <= width:
        return [text]
    lines: list[str] = []
    current = ""
    for cluster in _clusters(text):
        trial = current + cluster
        if current and display_width(trial) > width:
            broken = current.rsplit(" ", 1)
            if len(broken) == 2:
                lines.append(broken[0])
                current = broken[1] + cluster
            else:
                lines.append(current)
                current = cluster
        else:
            current = trial
    lines.append(current)
    return lines


def _pad_align(text: str, width: int, align: str) -> str:
    """Pad text to a display width with left, center, or right alignment."""
    gap = width - display_width(text)
    if align == "right":
        return " " * gap + text
    if align == "center":
        left = gap // 2
        return " " * left + text + " " * (gap - left)
    return text + " " * gap


def _box_top(chars: dict[str, str], inner: int, title: str | None) -> str:
    """Build the top border, optionally embedding a single-line title."""
    if title is None:
        return chars["tl"] + chars["h"] * inner + chars["tr"]
    body = chars["h"] + " " + title + " "
    return chars["tl"] + body + chars["h"] * (inner - display_width(body)) + chars["tr"]


def _box_shadow(text: str, *, ascii_style: bool) -> str:
    """Add a one-cell drop shadow to the right and below a box."""
    mark = "#" if ascii_style else "░"
    lines = text.split("\n")
    width = max(display_width(line) for line in lines)
    shadowed = [line + " " * (width - display_width(line)) + mark for line in lines]
    shadowed.append(" " + mark * width)
    return "\n".join(shadowed)


def generate_box(
    text: str,
    *,
    padding: int | tuple[int, int] = 1,
    style: Literal["single", "double", "rounded", "ascii", "heavy"] = "single",
    align: Literal["left", "center", "right"] = "left",
    title: str | None = None,
    width: int | None = None,
    shadow: bool = False,
) -> str:
    """Generate a bordered text box around single or multi-line text.

    ``padding`` is a non-negative integer (horizontal only, for compatibility)
    or an ``(horizontal, vertical)`` pair. ``align`` is CJK-aware via
    ``display_width``. ``title`` is embedded in the top border. ``width`` is a
    minimum outer width in display cells and wraps text; a drop ``shadow`` is
    drawn to the right and below and is not counted in ``width``.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    horizontal, vertical = _box_padding(padding)
    if not isinstance(style, str) or style not in _BOX_STYLES:
        raise ValueError(f"style must be one of {sorted(_BOX_STYLES.keys())!r}")
    if align not in {"left", "center", "right"}:
        raise ValueError("align must be 'left', 'center', or 'right'")
    if title is not None:
        if not isinstance(title, str) or "\n" in title or "\r" in title:
            raise ValueError("title must be a single-line string")
        if not title:
            title = None
    if width is not None and (not isinstance(width, int) or isinstance(width, bool) or width < 1):
        raise ValueError("width must be a positive integer")
    if not isinstance(shadow, bool):
        raise ValueError("shadow must be a bool")

    chars = _BOX_STYLES[style]
    lines = text.replace("\r\n", "\n").replace("\r", "\n").splitlines() or [""]
    if width is not None:
        wrap_at = width - 2 - 2 * horizontal
        if wrap_at < 1:
            wrap_at = 1
        lines = [part for line in lines for part in _wrap_display(line, wrap_at)]

    content = max(display_width(line) for line in lines)
    inner = content + 2 * horizontal
    if title is not None:
        inner = max(inner, display_width(title) + 4)
    if width is not None:
        inner = max(inner, width - 2)
    content = inner - 2 * horizontal
    pad = " " * horizontal
    blank = f"{chars['v']}{pad}{' ' * content}{pad}{chars['v']}"
    body = [
        f"{chars['v']}{pad}{_pad_align(line, content, align)}{pad}{chars['v']}"
        for line in lines
    ]
    mid = [blank] * vertical + body + [blank] * vertical
    box = "\n".join([_box_top(chars, inner, title), *mid, chars["bl"] + chars["h"] * inner + chars["br"]])
    if shadow:
        return _box_shadow(box, ascii_style=style == "ascii")
    return box


def box_html(text: str) -> str:
    """Return a standalone rounded HTML box that wraps within its container."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    style = ("display:inline-block;box-sizing:border-box;max-inline-size:100%;"
             "padding:.25em .65em;border:1px solid currentColor;border-radius:.6em;"
             "white-space:pre-wrap;overflow-wrap:anywhere")
    return f'<div class="ascii-artist-box" style="{style}">{html.escape(text)}</div>'


_TABLE_JUNCTIONS = {
    "single": {"t": "┬", "m": "┼", "b": "┴", "l": "├", "r": "┤"},
    "double": {"t": "╦", "m": "╬", "b": "╩", "l": "╠", "r": "╣"},
    "rounded": {"t": "┬", "m": "┼", "b": "┴", "l": "├", "r": "┤"},
    "ascii": {"t": "+", "m": "+", "b": "+", "l": "+", "r": "+"},
    "heavy": {"t": "┳", "m": "╋", "b": "┻", "l": "┣", "r": "┫"},
}
_TABLE_ALIGN = {"l": "left", "r": "right", "c": "center", "left": "left", "right": "right", "center": "center"}


def _table_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    if "\n" in text or "\r" in text:
        raise ValueError("table cells must be single-line")
    return text


def render_table(
    rows: Iterable[Iterable[Any]],
    *,
    headers: Iterable[Any] | None = None,
    style: Literal["single", "double", "rounded", "ascii", "heavy"] = "ascii",
    align: str | Iterable[str] | None = None,
    padding: int = 1,
) -> str:
    """Render rows (and optional headers) as a bordered plain-text table.

    Cells are converted with ``str()`` (``None`` becomes empty) and must be
    single-line. Short rows are padded with empty cells. Column widths use
    ``display_width`` so CJK wide characters count as two cells. ``align`` is
    one entry per column (``l``/``r``/``c`` or ``left``/``right``/``center``,
    or a string such as ``"lrc"``); missing columns align left. A table with
    no headers and no rows returns ``""``.
    """
    if not isinstance(style, str) or style not in _BOX_STYLES:
        raise ValueError(f"style must be one of {sorted(_BOX_STYLES.keys())!r}")
    if not isinstance(padding, int) or isinstance(padding, bool) or padding < 0:
        raise ValueError("padding must be a non-negative integer")
    if isinstance(rows, (str, bytes)):
        raise TypeError("rows must be an iterable of row iterables")
    body: list[list[str]] = []
    for row in rows:
        if isinstance(row, (str, bytes)):
            raise TypeError("each row must be an iterable of cells, not a string")
        body.append([_table_cell(cell) for cell in row])
    head: list[str] | None = None
    if headers is not None:
        if isinstance(headers, (str, bytes)):
            raise TypeError("headers must be an iterable of cells, not a string")
        head = [_table_cell(cell) for cell in headers]
    lines_in = ([head] if head is not None else []) + body
    columns = max((len(line) for line in lines_in), default=0)
    if columns == 0:
        return ""
    if align is None:
        aligns: list[str] = []
    else:
        raw = list(align)
        if len(raw) > columns:
            raise ValueError(f"align has {len(raw)} entries for {columns} columns")
        if any(not isinstance(a, str) or a.lower() not in _TABLE_ALIGN for a in raw):
            raise ValueError("align entries must be l/r/c or left/right/center")
        aligns = [_TABLE_ALIGN[a.lower()] for a in raw]
    aligns += ["left"] * (columns - len(aligns))
    for line in lines_in:
        line.extend([""] * (columns - len(line)))
    widths = [max(display_width(line[i]) for line in lines_in) for i in range(columns)]
    box, junction = _BOX_STYLES[style], _TABLE_JUNCTIONS[style]
    pad = " " * padding

    def rule(left: str, mid: str, right: str) -> str:
        return left + mid.join(box["h"] * (w + 2 * padding) for w in widths) + right

    def text_row(line: list[str], header: bool) -> str:
        cells = [_pad_align(cell, widths[i], "center" if header else aligns[i]) for i, cell in enumerate(line)]
        return box["v"] + box["v"].join(pad + cell + pad for cell in cells) + box["v"]

    out = [rule(box["tl"], junction["t"], box["tr"])]
    if head is not None:
        out.append(text_row(head, True))
        out.append(rule(junction["l"], junction["m"], junction["r"]))
    out.extend(text_row(line, False) for line in body)
    out.append(rule(box["bl"], junction["b"], box["br"]))
    return "\n".join(out)


def get_template(name: str) -> str:
    """Return a built-in ASCII art template by name."""
    return _ASCII_TEMPLATES.get(name.strip().lower(), "")


def list_templates() -> list[str]:
    """Return the sorted built-in ASCII template names."""
    return sorted(_ASCII_TEMPLATES)


# Each glyph is five rows of equal width; "#" marks an ink cell.
_BANNER_FONT: dict[str, tuple[str, ...]] = {
    "A": (" ### ", "#   #", "#####", "#   #", "#   #"),
    "B": ("#### ", "#   #", "#### ", "#   #", "#### "),
    "C": (" ####", "#    ", "#    ", "#    ", " ####"),
    "D": ("#### ", "#   #", "#   #", "#   #", "#### "),
    "E": ("#####", "#    ", "#### ", "#    ", "#####"),
    "F": ("#####", "#    ", "#### ", "#    ", "#    "),
    "G": (" ####", "#    ", "#  ##", "#   #", " ####"),
    "H": ("#   #", "#   #", "#####", "#   #", "#   #"),
    "I": ("###", " # ", " # ", " # ", "###"),
    "J": ("  ###", "   # ", "   # ", "#  # ", " ##  "),
    "K": ("#   #", "#  # ", "###  ", "#  # ", "#   #"),
    "L": ("#    ", "#    ", "#    ", "#    ", "#####"),
    "M": ("#   #", "## ##", "# # #", "#   #", "#   #"),
    "N": ("#   #", "##  #", "# # #", "#  ##", "#   #"),
    "O": (" ### ", "#   #", "#   #", "#   #", " ### "),
    "P": ("#### ", "#   #", "#### ", "#    ", "#    "),
    "Q": (" ### ", "#   #", "# # #", "#  # ", " ## #"),
    "R": ("#### ", "#   #", "#### ", "#  # ", "#   #"),
    "S": (" ####", "#    ", " ### ", "    #", "#### "),
    "T": ("#####", "  #  ", "  #  ", "  #  ", "  #  "),
    "U": ("#   #", "#   #", "#   #", "#   #", " ### "),
    "V": ("#   #", "#   #", "#   #", " # # ", "  #  "),
    "W": ("#   #", "#   #", "# # #", "## ##", "#   #"),
    "X": ("#   #", " # # ", "  #  ", " # # ", "#   #"),
    "Y": ("#   #", " # # ", "  #  ", "  #  ", "  #  "),
    "Z": ("#####", "   # ", "  #  ", " #   ", "#####"),
    "0": (" ### ", "#  ##", "# # #", "##  #", " ### "),
    "1": (" # ", "## ", " # ", " # ", "###"),
    "2": (" ### ", "#   #", "  ## ", " #   ", "#####"),
    "3": ("#### ", "    #", " ### ", "    #", "#### "),
    "4": ("#   #", "#   #", "#####", "    #", "    #"),
    "5": ("#####", "#    ", "#### ", "    #", "#### "),
    "6": (" ### ", "#    ", "#### ", "#   #", " ### "),
    "7": ("#####", "    #", "   # ", "  #  ", "  #  "),
    "8": (" ### ", "#   #", " ### ", "#   #", " ### "),
    "9": (" ### ", "#   #", " ####", "    #", " ### "),
    " ": ("   ", "   ", "   ", "   ", "   "),
    "!": ("#", "#", "#", " ", "#"),
    "?": (" ### ", "#   #", "  ## ", "     ", "  #  "),
    ".": (" ", " ", " ", " ", "#"),
    ",": ("  ", "  ", "  ", " #", "# "),
    ":": (" ", "#", " ", "#", " "),
    "'": ("#", "#", " ", " ", " "),
    "-": ("    ", "    ", "####", "    ", "    "),
    "_": ("    ", "    ", "    ", "    ", "####"),
    "+": ("   ", " # ", "###", " # ", "   "),
    "=": ("    ", "####", "    ", "####", "    "),
    "/": ("    #", "   # ", "  #  ", " #   ", "#    "),
    "(": (" #", "# ", "# ", "# ", " #"),
    ")": ("# ", " #", " #", " #", "# "),
}
_BANNER_ROWS = 5


def banner_charset() -> str:
    """Return every character the built-in banner font draws, in a stable order.

    ASCII lowercase ``a``-``z`` are also accepted by ``banner`` and drawn with
    the uppercase glyphs.
    """
    return "".join(_BANNER_FONT)


def banner(text: str, *, char: str = "#", spacing: int = 1, fallback: str | None = None) -> str:
    """Draw single-line ``text`` with the built-in 5-row big-letter font.

    ASCII lowercase letters use the uppercase glyphs. Any other character not
    in ``banner_charset()`` raises ``ValueError`` unless ``fallback`` names a
    supported character to draw instead. ``char`` is the ink token; blank
    cells are padded to its ``display_width`` so wide tokens stay aligned.
    Trailing spaces are stripped from every row; empty text returns ``""``.
    """
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if "\n" in text or "\r" in text:
        raise ValueError("banner text must be a single line")
    token = _validate_token(char)
    if not isinstance(spacing, int) or isinstance(spacing, bool) or spacing < 0:
        raise ValueError("spacing must be a non-negative integer")
    if fallback is not None:
        if not isinstance(fallback, str) or len(fallback) != 1:
            raise ValueError("fallback must be one supported banner character")
        fallback = fallback.upper() if "a" <= fallback <= "z" else fallback
        if fallback not in _BANNER_FONT:
            raise ValueError(f"fallback {fallback!r} is not in the banner font")
    if not text:
        return ""
    glyphs: list[tuple[str, ...]] = []
    missing: list[str] = []
    for ch in text:
        key = ch.upper() if "a" <= ch <= "z" else ch
        if key not in _BANNER_FONT:
            if fallback is None:
                if ch not in missing:
                    missing.append(ch)
                continue
            key = fallback
        glyphs.append(_BANNER_FONT[key])
    if missing:
        listed = ", ".join(repr(ch) for ch in missing)
        raise ValueError(f"unsupported banner characters: {listed} (see banner_charset())")
    blank = " " * display_width(token)
    gap = blank * spacing
    rows = []
    for row in range(_BANNER_ROWS):
        cells = gap.join(glyph[row] for glyph in glyphs)
        rows.append("".join(token if cell == "#" else blank for cell in cells).rstrip())
    return "\n".join(rows)


def render_prompt_ascii(
    prompt: str,
    generator: Callable[[str], Any],
) -> str:
    """Generate ASCII art using a caller-supplied callable.

    A callable may return a string directly or an object with a string text
    attribute. This keeps the module independent from any specific LLM SDK.
    """
    user_prompt = prompt.strip()
    final_prompt = (
        "Generate compact ASCII art that represents the user's request.\n\n"
        f"USER_REQUEST:\n{user_prompt}\n\n"
        f"CONSTRAINTS:\n"
        "- Keep width under 60 characters.\n"
        f"- Return ASCII art only.\n"
        f"- No explanations.\n"
    )

    return _sanitize_ascii_output(_generated_text(generator, final_prompt))


# --- command-line entry point -------------------------------------------------

_CLI_READERS: dict[str, Callable[[str], Diagram]] = {
    "json": from_json,
    "mermaid": from_mermaid,
    "dot": from_dot,
    "outline": from_markdown_outline,
}


# Bounded, self-contained SVG number-line figures. The data producer owns all
# domain judgements; this module validates coordinates and draws them as given.
AXIS_SCHEMA = "ascii-artist-axis/1"
AXIS_MAX_INPUT = 256 * 1024


def _axis_fields(value, required, optional=()):
    if type(value) is not dict or not set(required) <= value.keys() or set(value) - set(required) - set(optional):
        raise ValueError("invalid axis figure fields")


def _axis_number(value, name):
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be finite numeric")
    try:
        if not math.isfinite(value):
            raise ValueError(f"{name} must be finite numeric")
    except OverflowError as exc:
        raise ValueError(f"{name} exceeds finite numeric range") from exc
    return value


def _axis_choice(value, options, name):
    if value not in options or type(value) is not str:
        raise ValueError(f"invalid {name}")
    return value


_AXIS_TONES = ("neutral", "info", "success", "warning", "danger")


def validate_axis(spec):
    """Copy and strictly validate one recorded number-line diagram (no inference)."""
    _axis_fields(spec, ("schema", "title", "min", "max", "rows"),
                 ("caption", "direction", "align", "ticks", "tick_labels",
                  "regions", "legend"))
    if spec["schema"] != AXIS_SCHEMA:
        raise ValueError("unsupported axis schema")
    minimum = _axis_number(spec["min"], "min")
    maximum = _axis_number(spec["max"], "max")
    if minimum >= maximum:
        raise ValueError("invalid axis span")
    try:
        if not math.isfinite(maximum - minimum):
            raise ValueError("invalid axis span")
    except OverflowError as exc:
        raise ValueError("invalid axis span") from exc
    ticks = spec.get("ticks", 3)
    if type(ticks) is not int or not 1 <= ticks <= 10:
        raise ValueError("ticks must be 1..10")
    result = {
        "schema": AXIS_SCHEMA,
        "title": _flow_label(spec["title"], length=120),
        "caption": _flow_label(spec.get("caption", ""), required=False, length=240),
        "min": minimum, "max": maximum, "ticks": ticks,
        "direction": _axis_choice(spec.get("direction", "ltr"), ("ltr", "rtl"), "direction"),
        "align": _axis_choice(spec.get("align", "center"),
                              ("left", "center", "right"), "align"),
        "rows": [],
    }
    if "tick_labels" in spec:
        tl = spec["tick_labels"]
        if type(tl) is not list or len(tl) != ticks + 1:
            raise ValueError("tick_labels must match ticks + 1")
        result["tick_labels"] = [_flow_label(lbl, required=False, length=40) for lbl in tl]

    rows = spec["rows"]
    if type(rows) is not list or not 1 <= len(rows) <= 12:
        raise ValueError("rows must contain 1..12 entries")
    for row in rows:
        _axis_fields(row, ("label",), ("segments", "markers"))
        segments, markers = row.get("segments", []), row.get("markers", [])
        if type(segments) is not list or type(markers) is not list or (
            not segments and not markers
        ) or len(segments) > 16 or len(markers) > 32:
            raise ValueError("each row needs at most 16 segments and 32 markers")
        label = _flow_label(row["label"], length=80)
        checked = {"label": label, "segments": [], "markers": []}
        for seg in segments:
            _axis_fields(seg, ("from", "to"),
                         ("style", "closed_start", "closed_end", "arrow", "tone", "endpoints"))
            start = _axis_number(seg["from"], "segment from")
            end = _axis_number(seg["to"], "segment to")
            if not minimum <= start < end <= maximum:
                raise ValueError("segment must lie within axis and have positive width")
            closed_start, closed_end = seg.get("closed_start", True), seg.get("closed_end", True)
            if type(closed_start) is not bool or type(closed_end) is not bool:
                raise ValueError("segment endpoint closure must be boolean")
            item = {
                "from": start, "to": end,
                "style": _axis_choice(seg.get("style", "solid"),
                                      ("solid", "dashed"), "segment style"),
                "closed_start": closed_start, "closed_end": closed_end,
                "arrow": _axis_choice(seg.get("arrow", "none"),
                                      ("none", "start", "end", "both"), "arrow"),
            }
            if "tone" in seg:
                item["tone"] = _axis_choice(seg["tone"], _AXIS_TONES, "segment tone")
            if "endpoints" in seg:
                if type(seg["endpoints"]) is not bool:
                    raise ValueError("segment endpoints must be boolean")
                item["endpoints"] = seg["endpoints"]
            checked["segments"].append(item)
        for mark in markers:
            _axis_fields(mark, ("value",), ("label", "symbol", "tone"))
            val = _axis_number(mark["value"], "marker value")
            if not minimum <= val <= maximum:
                raise ValueError("marker outside axis")
            checked["markers"].append({
                "value": val,
                "label": _flow_label(mark.get("label", ""), required=False, length=80),
                "symbol": _axis_choice(mark.get("symbol", "dot"),
                                        ("dot", "ring", "cross", "diamond"), "symbol"),
                "tone": _axis_choice(mark.get("tone", "neutral"), _AXIS_TONES, "tone"),
            })
        result["rows"].append(checked)

    if "regions" in spec:
        regs = spec["regions"]
        if type(regs) is not list or len(regs) > 16:
            raise ValueError("regions allows at most 16 entries")
        checked_regs = []
        for reg in regs:
            _axis_fields(reg, ("from", "to"), ("label", "style", "tone"))
            r_from = _axis_number(reg["from"], "region from")
            r_to = _axis_number(reg["to"], "region to")
            if not minimum <= r_from < r_to <= maximum:
                raise ValueError("region must lie within axis and have positive width")
            checked_regs.append({
                "from": r_from, "to": r_to,
                "label": _flow_label(reg.get("label", ""), required=False, length=60),
                "style": _axis_choice(reg.get("style", "dashed"), ("solid", "dashed"), "region style"),
                "tone": _axis_choice(reg.get("tone", "info"), _AXIS_TONES, "region tone"),
            })
        result["regions"] = checked_regs

    if "legend" in spec:
        leg = spec["legend"]
        if type(leg) is not list or len(leg) > 12:
            raise ValueError("legend allows at most 12 entries")
        checked_leg = []
        for item in leg:
            _axis_fields(item, ("label",), ("tone",))
            checked_leg.append({
                "label": _flow_label(item["label"], length=60),
                "tone": _axis_choice(item.get("tone", "neutral"), _AXIS_TONES, "legend tone"),
            })
        result["legend"] = checked_leg

    return result


def parse_axis_json(source):
    """Parse strict bounded JSON, rejecting duplicate keys and nonfinite literals."""
    return validate_axis(_strict_json(source, name="axis"))

def axis_markdown(spec):
    """Produce a portable fenced number-line, with validated deterministic JSON."""
    data = validate_axis(spec)
    source = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    for char in ("\u0085", "\u2028", "\u2029"):
        source = source.replace(char, "\\u%04x" % ord(char))
    return "\x60\x60\x60ascii-axis\n" + source + "\n\x60\x60\x60\n"


def axis_fence_html(source):
    """Adapter for markdown.markdown_to_html(fence_renderers=...)."""
    return axis_html(parse_axis_json(source))


def axis_html(spec):
    """Render an escaped SVG at readable native size with local horizontal scroll."""
    data = validate_axis(spec)
    height = 118 + 76 * len(data["rows"])
    left, right = 190, 766
    low, high = data["min"], data["max"]
    span = high - low
    direction = data["direction"]
    e = lambda value: html.escape(str(value), quote=True)

    def x(value):
        frac = (value - low) / span
        if direction == "rtl":
            frac = 1 - frac
        return left + (right - left) * frac

    def num(value):
        return format(value, ".6g")

    colors = {"neutral": "#617083", "info": "#5285bb", "success": "#329b83",
              "warning": "#c18d31", "danger": "#c64b4b"}
    margin = {"left": "0 auto 0 0", "center": "0 auto", "right": "0 0 0 auto"}[data["align"]]
    parts = [
        f'<figure class="ascii-artist-axis" style="text-align:{data["align"]};min-width:0;max-width:100%;margin:1em auto">',
        f'<figcaption>{e(data["title"])}</figcaption>',
        f'<div data-axis-scroll="" role="region" tabindex="0" aria-label="{e(data["title"])}" '
        'style="min-width:0;max-width:100%;overflow-x:auto">',
        f'<svg viewBox="0 0 800 {height}" xmlns="http://www.w3.org/2000/svg" '
        f'role="img" aria-label="{e(data["title"])}" '
        f'style="display:block;width:800px;min-width:800px;height:auto;margin:{margin};overflow:visible">',
    ]
    axis_y = 65 + 76 * len(data["rows"])
    top_y = 28
    tick_labels = data.get("tick_labels")
    for t in range(data["ticks"] + 1):
        value = low + span * t / data["ticks"]
        pos = x(value)
        parts.append(f'<line x1="{pos:.3f}" x2="{pos:.3f}" y1="{top_y}" y2="{axis_y}" '
                     'stroke="#9aa3ae" stroke-width=".8" opacity=".35"/>')
        lbl = tick_labels[t] if tick_labels is not None else num(value)
        parts.append(f'<text x="{pos:.3f}" y="{axis_y+26}" text-anchor="middle" '
                     f'fill="currentColor" font-size="15">{e(lbl)}</text>')
    parts.append(f'<line x1="{left}" x2="{right}" y1="{axis_y}" y2="{axis_y}" '
                 'stroke="#9aa3ae" stroke-width="1.5"/>')

    for reg in data.get("regions", ()):
        xa, xb = sorted((x(reg["from"]), x(reg["to"])))
        color = colors[reg["tone"]]
        dash = ' stroke-dasharray="5 5"' if reg["style"] == "dashed" else ""
        parts.append(f'<rect x="{xa:.3f}" y="{top_y-4}" width="{max(xb-xa, 2.0):.3f}" '
                     f'height="{axis_y-top_y+2}" rx="8" fill="{color}" fill-opacity=".08" '
                     f'stroke="{color}" stroke-width="1.5"{dash}/>')
        if reg["label"]:
            parts.append(f'<text x="{(xa+xb)/2:.3f}" y="{top_y-10}" text-anchor="middle" '
                         f'fill="currentColor" font-size="13" font-weight="600">{e(reg["label"])}</text>')

    for index, row in enumerate(data["rows"]):
        y = 53 + index * 76
        parts.append(f'<text x="12" y="{y-17}" fill="currentColor" '
                     f'font-size="17" font-weight="600">{e(row["label"])}</text>')
        for seg in row["segments"]:
            xa, xb = x(seg["from"]), x(seg["to"])
            scolor = colors[seg["tone"]] if "tone" in seg else "#5285bb"
            parts.append(f'<line x1="{xa:.3f}" y1="{y}" x2="{xb:.3f}" y2="{y}" '
                         f'stroke="{scolor}" stroke-width="9" stroke-linecap="round"'
                         + (' stroke-dasharray="5 12"' if seg["style"] == "dashed" else "")
                         + '/>')
            if seg.get("endpoints", True):
                for coord, closed in ((xa, seg["closed_start"]), (xb, seg["closed_end"])):
                    parts.append(f'<circle cx="{coord:.3f}" cy="{y}" r="5" '
                                 f'stroke="{scolor}" stroke-width="2" '
                                 f'fill="{scolor if closed else "none"}"/>')
            for endname, coord in (("start", xa), ("end", xb)):
                if seg["arrow"] not in (endname, "both"):
                    continue
                lower_side = endname == "start"
                points_left = lower_side == (direction == "ltr")
                arrow = "←" if points_left else "→"
                parts.append(f'<text x="{coord:.3f}" y="{y-14}" text-anchor="middle" '
                             f'fill="currentColor" font-size="17">{arrow}</text>')
        for mark in row["markers"]:
            pos, color = x(mark["value"]), colors[mark["tone"]]
            shape = mark["symbol"]
            if shape in ("dot", "ring"):
                parts.append(f'<circle cx="{pos:.3f}" cy="{y}" r="8" '
                             f'stroke="{color}" stroke-width="3" '
                             f'fill={chr(34)}{color if shape == "dot" else "none"}{chr(34)}/>')
            elif shape == "cross":
                parts.append(f'<path d="M{pos-7:.3f},{y-7} L{pos+7:.3f},{y+7} '
                             f'M{pos+7:.3f},{y-7} L{pos-7:.3f},{y+7}" '
                             f'stroke="{color}" stroke-width="4"/>')
            else:
                parts.append(f'<path d="M{pos:.3f},{y-9} L{pos+9:.3f},{y} '
                             f'L{pos:.3f},{y+9} L{pos-9:.3f},{y} Z" '
                             f'fill="none" stroke="{color}" stroke-width="3"/>')
            if mark["label"]:
                parts.append(f'<text x="{pos:.3f}" y="{y+27}" text-anchor="middle" '
                             f'font-size="14" fill="currentColor">{e(mark["label"])}</text>')

    parts.append('</svg></div>')
    if data.get("legend"):
        parts.append(_color_legend_html((colors[item["tone"]], item["label"])
                                        for item in data["legend"]))
    if data["caption"]:
        parts.append(f'<p>{e(data["caption"])}</p>')
    parts.append('</figure>')
    return "".join(parts)


# Card-flow implementation adapted from web-ui (MIT, Copyright (c) 2026 myon).
# Source and behavioral provenance: docs/card-flows.md.
FLOW_MAX_INPUT = 256 * 1024
FLOW_THEMES = ("modern", "github-like")

def _has_control(text):
    """C0 controls, DEL or unpaired surrogates: rejected in card labels and asset paths."""
    return any(ord(char) < 32 or ord(char) == 127 or 0xD800 <= ord(char) <= 0xDFFF for char in text)

def _flow_label(value, required=True, length=240):
    if not isinstance(value, str) or len(value) > length:
        raise ValueError("labels must be bounded strings")
    if _has_control(value):
        raise ValueError("control characters or unpaired surrogates in label")
    if required and not value.strip():
        raise ValueError("empty label")
    return value

def _flow_cards(value, kind):
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise ValueError(f"{kind} must contain 1..8 cards")
    result = []
    for card in value:
        if not isinstance(card, dict) or "title" not in card or set(card) - {"title", "note"}:
            raise ValueError("cards require title and optional note only")
        result.append({"title": _flow_label(card["title"], length=120),
                       "note": _flow_label(card.get("note", ""), required=False)})
    return result

def validate_flow(spec):
    """Return a detached canonical source/step card flow; reject unknown fields."""
    if not isinstance(spec, dict) or set(spec) - {"title", "sources_label", "sources", "steps", "connector", "align"}:
        raise ValueError("expected flow object")
    result = {"title": _flow_label(spec.get("title", ""), length=120),
              "sources_label": _flow_label(spec.get("sources_label", "Sources"), length=120),
              "sources": _flow_cards(spec.get("sources"), "sources"),
              "steps": _flow_cards(spec.get("steps"), "steps")}
    for key, choices in (("connector", ("down", "both")), ("align", ("center", "start"))):
        if key in spec:
            if spec[key] not in choices:
                raise ValueError(f"unsupported flow {key}")
            result[key] = spec[key]
    return result

def _card_html(card, *, embedded=False, align="center"):
    # The composed diagram owns the outer border and layout. Reuse the same
    # escaped title/note markup, with local styles when no flow CSS is present.
    body_style = (' style="border:0;padding:0;background:transparent;'
                  f'text-align:{align};overflow-wrap:anywhere"' if embedded else "")
    title_style = ' style="display:block;font-weight:750;line-height:1.4"' if embedded else ""
    note_style = ' style="display:block;margin-top:.35em;color:var(--ui-muted,inherit)"' if embedded else ""
    title = '<strong class="ui-flow-card-title"' + title_style + '>' + html.escape(card["title"]) + '</strong>'
    note = ('<span class="ui-flow-card-note"' + note_style + '>' + html.escape(card["note"]) + '</span>') if card["note"] else ""
    return '<div class="ui-flow-card"' + body_style + '>' + title + note + '</div>'

def flow_html(spec):
    """Render an escaped static figure fragment without styles or scripts."""
    data = validate_flow(spec)
    sources = "".join('<li class="ui-flow-source">' + _card_html(c) + '</li>' for c in data["sources"])
    steps = "".join('<li class="ui-flow-step">' + _card_html(c) + '</li>' for c in data["steps"])
    connector, align = data.get("connector", "down"), data.get("align", "center")
    attrs = (' data-flow-connector="both"' if connector == "both" else "")
    attrs += ' data-flow-align="start"' if align == "start" else ""
    arrow = "↓↑" if connector == "both" else "↓"
    return ('<figure class="ui-flow"' + attrs + ' aria-label="' + html.escape(data["title"], quote=True) + '">'
            '<figcaption class="ui-flow-caption">' + html.escape(data["title"]) + '</figcaption>'
            '<ul class="ui-flow-sources" aria-label="' + html.escape(data["sources_label"], quote=True) + '">'
            + sources + '</ul><div class="ui-flow-arrow" aria-hidden="true">' + arrow + '</div>'
            '<ol class="ui-flow-steps">' + steps + '</ol></figure>')

def _mermaid_label(value):
    entities = {'"': "#quot;", "<": "#lt;", ">": "#gt;", "&": "#amp;",
                "[": "#91;", "]": "#93;", "\\": "#92;", "\n": "#10;"}
    return "".join(entities.get(char, char) for char in value)

def _card_mermaid(card):
    label = _mermaid_label(card["title"])
    return label + "<br/>" + _mermaid_label(card["note"]) if card["note"] else label

def flow_mermaid(spec):
    """Render fenced Mermaid with generated IDs and entity-escaped labels."""
    data = validate_flow(spec)
    lines = ["```mermaid", "flowchart TB",
             '    subgraph input["' + _mermaid_label(data["sources_label"]) + '"]',
             "        direction LR"]
    lines += [f'        S{i}["{_card_mermaid(card)}"]' for i, card in enumerate(data["sources"])]
    lines.append("    end")
    lines += [f'    T{i}["{_card_mermaid(card)}"]' for i, card in enumerate(data["steps"])]
    edge = "<-->" if data.get("connector") == "both" else "-->"
    for i in range(len(data["sources"])):
        lines.append(f"    S{i} {edge} T0")
    for i in range(1, len(data["steps"])):
        lines.append(f"    T{i-1} {edge} T{i}")
    return "\n".join(lines + ["```", ""])

def flow_markdown(spec):
    """Return a portable ascii-flow fenced JSON block; the spec owns the layout.

    Plain Markdown viewers can display the source. Render the fence using
    flow_fence_html for a rich, validated diagram, without enabling raw HTML.
    """
    data = validate_flow(spec)
    source = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    # Markdown readers split on Unicode line boundaries as well as LF.
    for char in ("\u0085", "\u2028", "\u2029"):
        source = source.replace(char, "\\u%04x" % ord(char))
    return "\x60\x60\x60ascii-flow\n" + source + "\n\x60\x60\x60\n"


def flow_fence_html(source):
    """Render only the JSON body of an ascii-flow fence with the canonical renderer."""
    if not isinstance(source, str):
        raise ValueError("flow fence must be text")
    try:
        raw = source.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("flow fence must be valid UTF-8") from exc
    return flow_html(_read_flow_spec_bytes(raw))


def flow_document(spec, *, asset_base=".", theme="github-like", embed_css=True):
    """Build standalone HTML in memory; linked mode expects exported flow.css."""
    if theme not in FLOW_THEMES:
        raise ValueError("unknown theme")
    if not isinstance(asset_base, str) or not asset_base or any(
        c in asset_base for c in ('<', '>', '"', "'", "\\", "?", "#", "\n", "\r")
    ) or ":" in asset_base or asset_base.startswith("//") or _has_control(asset_base):
        raise ValueError("asset_base must be a local path")
    if embed_css:
        css = "<style>" + flow_css(theme=theme) + "</style>"
    else:
        prefix = asset_base.rstrip("/")
        css = '<link rel="stylesheet" href="' + html.escape(prefix + "/flow.css", quote=True) + '">'
    data = validate_flow(spec)
    return ('<!doctype html>\n<html lang="ja"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>' + html.escape(data["title"]) + '</title>' + css + '</head>'
            '<body data-ui-theme="' + theme + '"><main class="ui-page">'
            + flow_html(data) + '</main></body></html>\n')

# Canonical stylesheet stays in this file: vendoring requires no runtime assets.
_FLOW_CSS = '*{box-sizing:border-box}body{margin:0;font:16px/1.6 Meiryo,メイリオ,sans-serif;background:var(--ui-bg);color:var(--ui-fg)}.ui-page{max-width:960px;margin:auto;padding:1.25rem}\n/* Optional flow diagram component: no JS and no changes to contract/v1. */\n@layer components {\n.ui-flow{padding:clamp(.8rem,3vw,1.8rem);margin:1.25rem 0;border:1px solid var(--ui-border);border-radius:1.5rem;background:var(--ui-bg);color:var(--ui-fg)}\n.ui-flow-caption{margin:0 0 1.25rem;font-size:clamp(1rem,2.25vw,1.25rem);font-weight:700;text-align:center}\n.ui-flow-sources{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10.5rem),1fr));gap:.85rem;list-style:none;margin:0;padding:0}\n.ui-flow-steps{list-style:none;padding:0;margin:0}\n.ui-flow-source,.ui-flow-step{min-width:0}\n.ui-flow-card{border:1px solid var(--ui-border);border-radius:1.2rem;background:var(--ui-panel);padding:clamp(1rem,3vw,1.7rem);text-align:center;overflow-wrap:anywhere}\n.ui-flow-card-title{display:block;font-weight:750;font-size:clamp(1.15rem,2.5vw,1.9rem);line-height:1.4}\n.ui-flow-card-note{display:block;margin-top:.5rem;color:var(--ui-muted);line-height:1.5}\n.ui-flow-arrow,.ui-flow-step+.ui-flow-step::before{display:block;content:"↓";margin:.85rem auto;width:fit-content;color:var(--ui-muted);font-size:1.8rem;line-height:1.4;font-weight:700;text-align:center}\n.ui-flow[data-flow-align="start"] .ui-flow-card{text-align:start}\n.ui-flow[data-flow-connector="both"] .ui-flow-step+.ui-flow-step::before{content:"↓↑"}\n@media(max-width:520px){.ui-flow-sources{grid-template-columns:1fr}.ui-flow-card{padding:.85rem}}\n@media print{.ui-flow,.ui-flow-card{break-inside:avoid}}\n}\n'
_FLOW_PALETTES = {
    "github-like": "--ui-bg:#fff;--ui-fg:#1f2328;--ui-border:#d0d7de;--ui-panel:#f6f8fa;--ui-muted:#59636e",
    "modern": "--ui-bg:#0d1117;--ui-fg:#d1f7c4;--ui-border:#58a6ff;--ui-panel:#101820;--ui-muted:#8b949e;color-scheme:dark",
}


def flow_css(*, theme="github-like"):
    """Build a self-contained card stylesheet in memory (no I/O or JS)."""
    if theme not in FLOW_THEMES:
        raise ValueError("unknown theme")
    return ":root{" + _FLOW_PALETTES[theme] + "}\n" + _FLOW_CSS


def flow_fragment_css(*, theme="github-like"):
    """Return the same component CSS with a scoped palette, not page/body styles."""
    if theme not in FLOW_THEMES:
        raise ValueError("unknown theme")
    component = _FLOW_CSS.split("/* Optional flow diagram component", 1)[1]
    return (".ui-flow{" + _FLOW_PALETTES[theme] + ";box-sizing:border-box}\n"
            ".ui-flow *{box-sizing:border-box}\n"
            "/* Optional flow diagram component" + component)


FLOW_MAX_PATCH = 64 * 1024
FLOW_MAX_OPS = 64
_FLOW_FIELDS = frozenset({"title", "note"})


def patch_flow(spec, operations):
    """Apply a batch atomically; invalid operations never mutate caller state."""
    result = validate_flow(spec)  # detached, JSON-serializable copy
    if not isinstance(operations, list) or len(operations) > FLOW_MAX_OPS:
        raise ValueError("patch must be an array with at most 64 operations")
    for operation in operations:
        if not isinstance(operation, dict) or set(operation) != {"path", "value"}:
            raise ValueError("patch entries require path and value")
        path = operation["path"]
        if not isinstance(path, str):
            raise ValueError("patch path must be a string")
        if path in ("/title", "/sources_label", "/connector", "/align"):
            result[path[1:]] = operation["value"]
            continue
        parts = path.split("/")
        if len(parts) != 4 or parts[0] != "" or parts[1] not in ("sources", "steps") or parts[3] not in _FLOW_FIELDS:
            raise ValueError("unsupported patch path")
        index = parts[2]
        if not index.isascii() or not index.isdecimal() or str(int(index)) != index:
            raise ValueError("patch index must be canonical decimal")
        collection = result[parts[1]]
        if int(index) >= len(collection):
            raise ValueError("patch index out of range")
        collection[int(index)][parts[3]] = operation["value"]
    return validate_flow(result)


def _apply_flow_patch_document(document):
    if not isinstance(document, dict) or set(document) != {"spec", "patch"}:
        raise ValueError("expected spec and patch")
    return patch_flow(document["spec"], document["patch"])


# Card-flow workspace retention and patching transferred from Ironmate's flow_workspace.py.
FLOW_WORKSPACE_SCHEMA = "ascii-artist-flow-workspace/1"
_FLOW_WORKSPACE_SCHEMAS = frozenset({FLOW_WORKSPACE_SCHEMA, "ironmate-flow/1"})
FLOW_MAX_WORKSPACE = 2 * 1024 * 1024


def _flow_json_bytes(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")


def _read_flow_spec_bytes(raw):
    if not isinstance(raw, bytes) or len(raw) > FLOW_MAX_INPUT:
        raise ValueError("flow JSON must be UTF-8 bytes, at most 256KiB")
    try:
        document = json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("flow JSON nesting is too deep") from exc
    return validate_flow(document)


def import_flow_workspace(raw):
    """Store validated original flow bytes verbatim alongside the working spec."""
    spec = _read_flow_spec_bytes(raw)
    return {"schema": FLOW_WORKSPACE_SCHEMA, "original_json": raw.decode("utf-8"), "spec": spec}


def validate_flow_workspace(workspace):
    """Return detached workspace state; neither original_json nor spec aliases the caller."""
    if not isinstance(workspace, dict) or set(workspace) != {"schema", "original_json", "spec"}:
        raise ValueError("expected schema, original_json and spec")
    schema = workspace["schema"]
    if schema not in _FLOW_WORKSPACE_SCHEMAS or not isinstance(workspace["original_json"], str):
        raise ValueError("unsupported flow workspace")
    _read_flow_spec_bytes(workspace["original_json"].encode("utf-8"))
    spec = _read_flow_spec_bytes(_flow_json_bytes(workspace["spec"]))
    return {"schema": schema, "original_json": workspace["original_json"], "spec": spec}


def read_flow_workspace(raw):
    """Parse and validate a bounded UTF-8 flow workspace JSON payload."""
    if not isinstance(raw, bytes) or len(raw) > FLOW_MAX_WORKSPACE:
        raise ValueError("workspace must be UTF-8 bytes, at most 2MiB")
    try:
        document = json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("flow workspace JSON nesting is too deep") from exc
    return validate_flow_workspace(document)


def flow_workspace_bytes(workspace):
    """Serialize a validated flow workspace to canonical UTF-8 JSON bytes."""
    raw = _flow_json_bytes(validate_flow_workspace(workspace)) + b"\n"
    if len(raw) > FLOW_MAX_WORKSPACE:
        raise ValueError("workspace exceeds 2MiB")
    return raw


def patch_flow_workspace(workspace, operations):
    """Apply patch_flow atomically to workspace['spec'] while keeping original_json untouched."""
    result = validate_flow_workspace(workspace)
    document = _flow_json_bytes({"spec": result["spec"], "patch": operations})
    if len(document) > FLOW_MAX_INPUT + FLOW_MAX_PATCH:
        raise ValueError("patch document exceeds 320KiB")
    patched = patch_flow(result["spec"], operations)
    result["spec"] = _read_flow_spec_bytes(_flow_json_bytes(patched))
    return result




# Generic, finite figure composition. This is the lightweight authoring
# contract; every concrete figure continues to use its canonical validator
# and renderer. Neither Markdown nor consumers need to duplicate layout code.
FIGURE_SCHEMA = "ascii-artist-figure/1"
FIGURE_KINDS = ("flow", "axis", "checklist", "diagram", "grid", "panel", "set-relation")


def _strict_json(source, *, name):
    """Bounded JSON reader shared by axis, composed figures and JSON previews."""
    if type(source) is bytes:
        if len(source) > AXIS_MAX_INPUT:
            raise ValueError(f"{name} input exceeds 256KiB")
        try:
            source = source.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError(f"{name} JSON is not valid UTF-8") from exc
    elif type(source) is str:
        try:
            size = len(source.encode("utf-8"))
        except UnicodeError as exc:
            raise ValueError(f"{name} JSON is not valid UTF-8") from exc
        if size > AXIS_MAX_INPUT:
            raise ValueError(f"{name} input exceeds 256KiB")
    else:
        raise ValueError(f"{name} input must be UTF-8 JSON")

    def unique_pairs(pairs):
        document = {}
        for key, value in pairs:
            if key in document:
                raise ValueError(f"duplicate JSON key: {key!r}")
            document[key] = value
        return document

    try:
        return json.loads(
            source, object_pairs_hook=unique_pairs,
            parse_constant=lambda c: (_ for _ in ()).throw(
                ValueError(f"invalid JSON number: {c}")),
        )
    except json.JSONDecodeError as exc:
        raise ValueError(f"invalid {name} JSON at line {exc.lineno}, column {exc.colno}") from exc
    except (UnicodeError, RecursionError) as exc:
        raise ValueError(f"invalid {name} JSON") from exc


def json_tree(source: str | bytes, *, charset: str = "unicode",
              validator: Callable[[Any], Any] | None = None) -> str:
    """Preview parsed JSON as a tree with literal types, commas and array indices.

    Reuse the bounded JSON reader and existing tree renderer. The optional
    caller-owned validator must raise on rejection; its returned normalization
    is deliberately not used for the preview. No JSON Schema engine or storage
    is introduced. Preview the supplied values, not their original lexical
    spelling; the source bytes are never replaced or rewritten.
    """
    _charset(charset)
    if validator is not None and not callable(validator):
        raise TypeError("validator must be callable")
    value = _strict_json(source, name="tree")
    seen = 0

    def literal(item):
        if isinstance(item, str) and any(0xD800 <= ord(c) <= 0xDFFF for c in item):
            raise ValueError("unpaired surrogate in JSON preview")
        if type(item) is float and not math.isfinite(item):
            raise ValueError("non-finite JSON number in preview")
        text = json.dumps(item, ensure_ascii=False, allow_nan=False)
        # Keep line art single-line and do not emit terminal or bidi controls.
        return "".join(
            json.dumps(c, ensure_ascii=True)[1:-1]
            if unicodedata.category(c) in ("Cc", "Cf", "Cs", "Zl", "Zp") else c
            for c in text
        )

    def describe(item, depth):
        nonlocal seen
        seen += 1
        if seen > 4096 or depth > 48:
            raise ValueError("JSON tree exceeds 4096 values or 48 nested levels")
        if type(item) not in (dict, list):
            return literal(item), "", {}
        obj = type(item) is dict
        glyph = ("{...}" if item else "{}") if obj else ("[...]" if item else "[]")
        kind = "object" if obj else "array"
        children = {}
        entries = item.items() if obj else enumerate(item)
        for i, (key, child) in enumerate(entries):
            name = literal(key) if obj else f"[{key}]"
            body, annotation, descendants = describe(child, depth + 1)
            comma = "," if i + 1 < len(item) else ""
            children[f"{name}: {body}{comma}{annotation}"] = descendants
        return glyph, f" ({kind}: {len(item)})", children

    root, annotation, children = describe(value, 0)
    preview = tree("JSON " + root + annotation, children, charset=charset)
    if validator is not None:
        validator(value)
    return preview


def _figure_fields(value, required, optional=()):
    if (type(value) is not dict or not set(required) <= value.keys()
            or set(value) - set(required) - set(optional)):
        raise ValueError("unexpected or missing figure fields")


def _figure_url(value):
    if type(value) is not str or len(value) > 2048 or not value:
        raise ValueError("figure URL must be a bounded HTTPS string")
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 or 0xD800 <= ord(c) <= 0xDFFF
           for c in value):
        raise ValueError("figure URL contains whitespace or control characters")
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.port is not None and not 1 <= parsed.port <= 65535):
            raise ValueError("figure links must use absolute HTTPS URLs without credentials")
    except ValueError as exc:
        raise ValueError("figure link is not an allowed HTTPS URL") from exc
    return value


def validate_checklist(spec):
    """Validate a domain-neutral, grouped list of recorded statuses."""
    _figure_fields(spec, ("title", "sections"), ("caption", "align"))
    groups = spec["sections"]
    if type(groups) is not list or not 1 <= len(groups) <= 12:
        raise ValueError("checklist needs 1..12 sections")
    align = _axis_choice(spec.get("align", "left"),
                         ("left", "center", "right"), "align")
    result = {
        "title": _flow_label(spec["title"], length=120),
        "caption": _flow_label(spec.get("caption", ""), required=False, length=240),
        "align": align,
        "sections": [],
    }
    total = 0
    for group in groups:
        _figure_fields(group, ("heading", "items"))
        items = group["items"]
        if type(items) is not list or not 1 <= len(items) <= 32:
            raise ValueError("checklist section needs 1..32 entries")
        total += len(items)
        if total > 120:
            raise ValueError("checklist has too many entries")
        block = {"heading": _flow_label(group["heading"], length=120), "items": []}
        for item in items:
            _figure_fields(item, ("label", "state"), ("note", "url"))
            status = _axis_choice(item["state"], ("done", "doing", "todo", "blocked", "info"),
                                  "checklist state")
            row = {
                "label": _flow_label(item["label"], length=160),
                "state": status,
                "note": _flow_label(item.get("note", ""), required=False, length=400),
            }
            if "url" in item:
                row["url"] = _figure_url(item["url"])
            block["items"].append(row)
        result["sections"].append(block)
    return result


def checklist_html(spec):
    """Escaped, accessible status-list fragment; never infer completion."""
    data = validate_checklist(spec)
    esc = lambda x: html.escape(x, quote=True)
    colors = {"done": ("✓", "#228466"), "doing": ("◐", "#b17b2b"),
              "todo": ("○", "#777"), "blocked": ("×", "#c44747"),
              "info": ("•", "#607ea7")}
    parts = [
        '<figure class="ascii-artist-checklist" '
        'style="max-width:52rem;min-width:0;margin:1rem auto;overflow-wrap:anywhere;'
        f'text-align:{data["align"]}">',
        f'<figcaption style="font-weight:700;font-size:1.2em">{esc(data["title"])}</figcaption>',
    ]
    for group in data["sections"]:
        parts.append('<section style="margin:1em 0">')
        parts.append(f'<h3 style="margin:.4em 0">{esc(group["heading"])}</h3>')
        parts.append('<ul style="padding:0;list-style:none;display:grid;gap:.8em">')
        for item in group["items"]:
            symbol, color = colors[item["state"]]
            label = esc(item["label"])
            if "url" in item:
                label = (f'<a href="{esc(item["url"])}" rel="noopener noreferrer">'
                         + label + '</a>')
            parts.append('<li data-state="' + item["state"]
                         + '" style="display:flex;align-items:flex-start;gap:.6rem;text-align:left">')
            parts.append('<span aria-label="' + item["state"]
                         + '" style="flex:none;font-weight:700;color:' + color + '">'
                         + symbol + '</span>')
            parts.append('<div style="min-width:0">')
            parts.append('<strong>' + label + '</strong>')
            if item["note"]:
                parts.append('<p style="margin:.12em 0 0">' + esc(item["note"]) + '</p>')
            parts.append('</div></li>')
        parts.append('</ul></section>')
    if data["caption"]:
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return ''.join(parts)


# The grouped card presentation is another view of the existing DAG, not a
# new graph model. Containment/row order never creates an edge.
_CARD_DIAGRAM_TONES = {
    "neutral": "var(--ui-border,currentColor)",
    "accent": "var(--ui-accent,#9165c4)",
    "info": "#318ca8",
    "success": "#27865e",
    "warning": "#b87c2d",
    "danger": "#c44747",
}


def _validate_card_diagram(spec):
    _figure_fields(spec, ("title", "nodes", "edges", "layout"),
                   ("rows", "connections", "appearance", "caption"))
    title = _flow_label(spec["title"], length=120)
    presentation = {}
    for key, choices in (("connections", ("local", "lines")),
                         ("appearance", ("cards", "tinted", "compact"))):
        if key in spec:
            presentation[key] = _axis_choice(spec[key], choices, "diagram " + key)
    if "caption" in spec:
        presentation["caption"] = _flow_label(spec["caption"], required=False)
    raw_nodes, raw_edges = spec["nodes"], spec["edges"]
    if type(raw_nodes) is not list or not 1 <= len(raw_nodes) <= 64:
        raise ValueError("diagram needs 1..64 nodes")
    if type(raw_edges) is not list or len(raw_edges) > 256:
        raise ValueError("diagram allows at most 256 edges")
    nodes, edges, groups = [], [], {}
    for raw in raw_nodes:
        _figure_fields(raw, ("id", "label"), ("note", "tone", "icon", "rows", "step", "density"))
        node = {
            "id": _flow_label(raw["id"], length=120),
            "label": _flow_label(raw["label"], length=240),
            "note": _flow_label(raw.get("note", ""), required=False),
            "tone": _axis_choice(raw.get("tone", "neutral"), tuple(_CARD_DIAGRAM_TONES), "diagram tone"),
            "icon": _flow_label(raw.get("icon", ""), required=False, length=16),
        }
        if "step" in raw:
            if type(raw["step"]) is not int or not 1 <= raw["step"] <= 999:
                raise ValueError("diagram step must be an integer in 1..999")
            node["step"] = raw["step"]
        if "density" in raw:
            if "rows" not in raw:
                raise ValueError("diagram density requires a group")
            node["density"] = _axis_choice(raw["density"], ("tiles",), "diagram group density")
        if "rows" in raw:
            groups[node["id"]] = raw["rows"]
        nodes.append(node)
    seen_edges = set()
    for raw in raw_edges:
        _figure_fields(raw, ("source", "target"), ("label", "style", "tone"))
        edge = {
            "source": _flow_label(raw["source"], length=120),
            "target": _flow_label(raw["target"], length=120),
            "label": _flow_label(raw.get("label", ""), required=False, length=120),
        }
        if "style" in raw:
            edge["style"] = _axis_choice(raw["style"], ("solid", "dashed"), "diagram edge style")
        if "tone" in raw:
            edge["tone"] = _axis_choice(raw["tone"], tuple(_CARD_DIAGRAM_TONES), "diagram edge tone")
        key = (edge["source"], edge["target"], edge["label"])
        if key in seen_edges:
            raise ValueError("duplicate diagram edge")
        seen_edges.add(key)
        edges.append(edge)
    value = diagram(
        [Node(n["id"], n["label"]) for n in nodes],
        [(e["source"], e["target"]) for e in edges],
    )
    # Groups must be placed explicitly; an ungrouped DAG can use the canonical
    # topological layers. Never infer containment from graph relationships.
    if groups and "rows" not in spec:
        raise ValueError("grouped diagram requires explicit root rows")
    rows = spec["rows"] if "rows" in spec else _topological_layers(value)
    known = {n["id"]: n for n in nodes}
    placed = set()

    def visit(raw_rows, depth):
        if depth > 6 or type(raw_rows) is not list or not 1 <= len(raw_rows) <= 64:
            raise ValueError("diagram rows must be nonempty and at most 6 group levels")
        result = []
        for raw_row in raw_rows:
            if type(raw_row) is not list or not 1 <= len(raw_row) <= 64:
                raise ValueError("diagram row needs 1..64 node IDs")
            row = []
            for identity in raw_row:
                if type(identity) is not str or identity not in known:
                    raise ValueError("diagram row references unknown node")
                if identity in placed:
                    raise ValueError("diagram node placed more than once (or containment cycle)")
                placed.add(identity)
                row.append(identity)
                if identity in groups:
                    known[identity]["rows"] = visit(groups[identity], depth + 1)
            result.append(row)
        return result

    normalized_rows = visit(rows, 0)
    if placed != known.keys():
        raise ValueError("every diagram node must be placed exactly once")
    return {"title": title, "layout": "cards", "nodes": nodes,
            "edges": edges, "rows": normalized_rows, **presentation}


# Only explicit, simple adjacent-row connections are routed. The existing
# responsive card grid remains the layout owner. Everything else retains the
# source-named local arrows, including cross-group and labelled relations.
_CARD_DIAGRAM_LINE_CSS = """
@container ascii-card-rows (min-width: 40rem) {
  .aa-diagram-route-row {
    grid-template-columns:repeat(var(--aa-diagram-columns),minmax(0,1fr)) !important;
    column-gap:0 !important;
  }
  .aa-diagram-route-row > div {box-sizing:border-box;padding-inline:.325rem}
  .aa-diagram-line-gap {display:block !important}
  .aa-diagram-line-gap + .aa-diagram-route-row {margin-top:0 !important}
  .aa-diagram-route-fallback {
    position:absolute !important;width:1px !important;height:1px !important;
    overflow:hidden !important;clip-path:inset(50%);white-space:nowrap;
    padding:0 !important
  }
  .aa-diagram-route-row > div > section > [data-diagram-route-label] {
    display:block !important
  }
}
"""


def _card_diagram_routes(previous, following, incoming):
    """Return unambiguous edges between simple adjacent rows; labelled fan-in stays local."""
    if not previous or max(len(previous), len(following)) > 4:
        return []
    edges = [e for target in following for e in incoming[target]]
    if not edges or any(e["source"] not in previous for e in edges):
        return []
    # A label can sit inside its target card only when exactly one incoming
    # edge reaches that target. Otherwise keep the full named local relations.
    if any(e["label"] and len(incoming[e["target"]]) != 1 for e in edges):
        return []
    pairs = [(e["source"], e["target"]) for e in edges]
    if len(pairs) != len(set(pairs)):
        return []
    fan = len(previous) == 1 or len(following) == 1
    if fan:
        # A fan-out can separate branch styles from a neutral shared rail.
        # A mixed fan-in still needs named local arrows to avoid ambiguity.
        if len(previous) != 1 and len({
            (e.get("style", "solid"), e.get("tone", "neutral")) for e in edges
        }) > 1:
            return []
    elif len(previous) != len(following) or any(
        previous.index(a) != following.index(b) for a, b in pairs
    ):
        return []
    return edges


def _card_diagram_lines(previous, following, edges):
    """Connect row centers in normalized coordinates; no DOM measurement or JS."""
    def center(row, identity):
        return (row.index(identity) + .5) * 1000 / len(row)

    paths, heads = [], {}
    mixed_fan = len(previous) == 1 and len({
        (e.get("style", "solid"), e.get("tone", "neutral")) for e in edges
    }) > 1
    if mixed_fan:
        # Only individual branches carry status; the shared rail is topology,
        # not a claim that every downstream edge has the same state.
        origin = center(previous, previous[0])
        positions = [origin, *(center(following, e["target"]) for e in edges)]
        paths.append(
            '<path data-diagram-shared-line="" '
            f'd="M{origin:g} 0 V17 M{min(positions):g} 17 H{max(positions):g}" '
            'style="stroke:var(--ui-muted,currentColor)" '
            'vector-effect="non-scaling-stroke"/>'
        )
    for edge in edges:
        a, b = center(previous, edge["source"]), center(following, edge["target"])
        stroke = _CARD_DIAGRAM_TONES[edge.get("tone", "neutral")]
        if edge.get("tone", "neutral") == "neutral":
            stroke = "var(--ui-muted,currentColor)"
        dash = ' stroke-dasharray="5 4"' if edge.get("style") == "dashed" else ""
        # Adjacent-row routes share a final segment on fan-in. Draw one
        # directional head per target, not a second semantic edge.
        heads.setdefault(edge["target"],
            '<polyline data-diagram-arrow-target="' + html.escape(edge["target"], quote=True)
            + f'" points="{b-7:g},26 {b:g},33 {b+7:g},26" style="stroke:{stroke}"'
            + ' vector-effect="non-scaling-stroke"/>')
        route = f"M{b:g} 17 V34" if mixed_fan else f"M{a:g} 0 V17 H{b:g} V34"
        paths.append(
            '<path data-diagram-line-source="' + html.escape(edge["source"], quote=True)
            + '" data-diagram-line-target="' + html.escape(edge["target"], quote=True)
            + f'" d="{route}" style="stroke:{stroke}"'
            + dash + ' vector-effect="non-scaling-stroke"/>'
        )
    return ('<svg class="aa-diagram-line-gap" aria-hidden="true" focusable="false" '
            'viewBox="0 0 1000 34" preserveAspectRatio="none" '
            'width="100%" height="34" style="display:none;width:100%;height:34px" '
            'fill="none" stroke-width="1.7" stroke-linejoin="round">'
            + "".join(paths) + "".join(heads.values()) + "</svg>")


def _card_diagram_html(data):
    """Render the card grid with optional bounded adjacent-row connectors."""
    esc = html.escape
    lines = data.get("connections") == "lines"
    appearance = data.get("appearance", "cards")
    nodes = {n["id"]: n for n in data["nodes"]}
    counts = {}
    for n in nodes.values():
        counts[n["label"]] = counts.get(n["label"], 0) + 1

    def name(n):
        return n["label"] + (f' [{n["id"]}]' if counts[n["label"]] > 1 else "")

    incoming = {identity: [] for identity in nodes}
    for edge in data["edges"]:
        incoming[edge["target"]].append(edge)

    def render_rows(rows, *, tiles=False):
        parts = []
        previous = []
        for row in rows:
            # Tile groups use the existing named local arrows rather than forcing
            # wide connector tracks onto a responsive compact grid.
            routes = _card_diagram_routes(previous, row, incoming) if lines and not tiles else []
            routed = {(e["source"], e["target"], e["label"]) for e in routes}
            if routes:
                parts.append(_card_diagram_lines(previous, row, routes))
            attrs = ' class="aa-diagram-route-row"' if lines and not tiles and len(row) <= 4 else ""
            cols = f'--aa-diagram-columns:{len(row)};' if attrs else ""
            min_width, gap = ("3.5rem", ".3rem") if tiles else ("12rem", ".65rem")
            density = ' data-diagram-density="tiles"' if tiles else ""
            parts.append(
                '<div data-diagram-row=""' + attrs + density + ' style="display:grid;min-width:0;'
                + cols + f'grid-template-columns:repeat(auto-fit,minmax(min(100%,{min_width}),1fr));'
                + f'gap:{gap};align-items:stretch;margin-top:.65rem">'
                + "".join(render_node(nodes[identity], routed, tiles=tiles) for identity in row) + "</div>"
            )
            previous = row
        body = "".join(parts)
        if lines:
            return ('<div style="min-width:0;container-type:inline-size;'
                    'container-name:ascii-card-rows">' + body + "</div>")
        return body

    def render_node(n, routed, *, tiles=False):
        identity = n["id"]
        arrows, route_labels = [], []
        for edge in incoming[identity]:
            source = name(nodes[edge["source"]])
            relation = " · " + edge["label"] if edge["label"] else ""
            is_routed = (edge["source"], identity, edge["label"]) in routed
            fallback = ' class="aa-diagram-route-fallback"' if is_routed else ""
            style = edge.get("style", "solid")
            tone = edge.get("tone", "neutral")
            color = "var(--ui-muted,inherit)" if tone == "neutral" else _CARD_DIAGRAM_TONES[tone]
            arrow = "⇣" if style == "dashed" else "↓"
            if is_routed and edge["label"]:
                # At wide widths the actual connector reaches this card.
                # Keep the complete named edge accessible and visible on narrow
                # screens; the wide label is a visual projection of that edge.
                route_labels.append(
                    '<span data-diagram-route-label="" aria-hidden="true" '
                    'style="display:none;text-align:center;overflow-wrap:anywhere;'
                    'font-size:.85em;color:' + color + ';margin-bottom:.3em">'
                    + esc(edge["label"]) + '</span>')
            arrows.append(
                '<div data-diagram-edge-source="' + esc(edge["source"], quote=True)
                + '" data-diagram-edge-target="' + esc(identity, quote=True)
                + '" data-diagram-edge-style="' + style + '"' + fallback
                + ' style="text-align:center;overflow-wrap:anywhere;font-size:.85em;'
                + 'color:' + color + ';padding:.2em">'
                + esc(source + relation) + ' <span aria-hidden="true">' + arrow + '</span></div>'
            )
        group = "rows" in n
        compact = appearance == "compact" and not group
        icon_marker = compact and n["icon"] and "step" not in n
        title = (n["icon"] + " " if n["icon"] and not icon_marker else "") + name(n)
        # Step numbers are presentation supplied by the caller, not progress,
        # inferred ordering, or a new relation. Reuse the existing card body.
        step = n.get("step")
        card = _card_html({"title": title, "note": n["note"]},
                          embedded=True, align="start" if step is not None or compact else "center")
        label = name(n)
        step_attr = ""
        if step is not None:
            label = f"{step}. {label}"
            step_attr = f' data-diagram-step="{step}"'
            card = (
                '<div style="display:flex;align-items:flex-start;gap:.7rem;min-width:0">'
                '<span data-diagram-step-marker="" aria-hidden="true" '
                'style="display:grid;place-items:center;flex:0 0 2.7em;'
                'min-height:2.7em;box-sizing:border-box;border-radius:50%;'
                'border:1px solid var(--ui-border,currentColor);'
                'background:var(--ui-panel,transparent);font-weight:750;line-height:1">'
                + str(step) + '</span><div style="flex:1;min-width:0">'
                + card + '</div></div>'
            )
        if icon_marker:
            card = ('<div style="display:flex;align-items:flex-start;gap:.7rem;min-width:0">'
                    '<span data-diagram-icon-marker="" aria-hidden="true" '
                    'style="flex:0 0 2em;text-align:center;overflow-wrap:anywhere">'
                    + esc(n["icon"]) + '</span><div style="flex:1;min-width:0">'
                    + card + '</div></div>')
        tone_color = _CARD_DIAGRAM_TONES[n["tone"]]
        border = "0" if compact else "1px solid " + tone_color
        background = ("transparent" if compact else "var(--ui-panel,transparent)")
        if appearance == "tinted":
            background += ";background:color-mix(in srgb," + tone_color + " 12%,var(--ui-panel,transparent))"
        # All style fragments are constants or selected from the tone allowlist.
        return (
            '<div style="display:flex;flex-direction:column;min-width:0;gap:.25rem">'
            + "".join(arrows)
            + '<section data-diagram-node="' + esc(identity, quote=True)
            + '" data-diagram-kind="' + ("group" if group else "card")
            + '" data-diagram-tone="' + n["tone"]
            + '"' + step_attr + ' aria-label="' + esc(label, quote=True)
            + '" style="box-sizing:border-box;min-width:0;flex:1;'
            'overflow-wrap:anywhere;border:' + border
            + ';border-radius:.85rem;padding:' + (".35rem" if tiles else ".65rem")
            + ';background:' + background + '">'
            + "".join(route_labels) + card
            + (render_rows(n["rows"], tiles=n.get("density") == "tiles") if group else "")
            + "</section></div>"
        )

    caption = ('<p style="color:var(--ui-muted,inherit);font-size:.85em">'
               + esc(data["caption"]) + "</p>" if data.get("caption") else "")
    return ('<figure class="ascii-artist-card-diagram" style="min-width:0;'
            'max-width:100%;margin:1rem 0;overflow-wrap:anywhere">'
            + ('<style>' + _CARD_DIAGRAM_LINE_CSS + '</style>' if lines else "")
            + '<figcaption style="font-weight:700;text-align:center">'
            + esc(data["title"]) + "</figcaption>"
            + render_rows(data["rows"]) + caption + "</figure>")


def _validate_diagram_figure(spec):
    """Bound the existing DAG representation at the JSON/HTML figure boundary."""
    if type(spec) is dict and spec.get("layout") == "cards":
        return _validate_card_diagram(spec)
    _figure_fields(spec, ("title", "nodes", "edges"), ("layout", "charset"))
    title = _flow_label(spec["title"], length=120)
    nodes, edges = spec["nodes"], spec["edges"]
    if type(nodes) is not list or not 1 <= len(nodes) <= 64:
        raise ValueError("diagram needs 1..64 nodes")
    if type(edges) is not list or len(edges) > 256:
        raise ValueError("diagram allows at most 256 edges")
    for node in nodes:
        _figure_fields(node, ("id", "label"))
        _flow_label(node["id"], length=120)
        _flow_label(node["label"], length=240)
    for edge in edges:
        _figure_fields(edge, ("source", "target"))
        _flow_label(edge["source"], length=120)
        _flow_label(edge["target"], length=120)
    value = from_dict({"nodes": nodes, "edges": edges})
    return {"title": title, **to_dict(value),
            "layout": _axis_choice(spec.get("layout", "layered"),
                                   ("layered", "adjacency"), "diagram layout"),
            "charset": _axis_choice(spec.get("charset", "unicode"),
                                    ("unicode", "ascii"), "diagram charset")}


def _diagram_figure_html(spec):
    data = _validate_diagram_figure(spec)
    if data["layout"] == "cards":
        return _card_diagram_html(data)
    value = from_dict({"nodes": data["nodes"], "edges": data["edges"]})
    text = render_diagram(value, charset=data["charset"], layout=data["layout"])
    return ('<figure class="ascii-artist-diagram" style="min-width:0;margin:1rem 0">'
            f'<figcaption>{html.escape(data["title"])}</figcaption>'
            '<pre style="white-space:pre;overflow-x:auto;max-width:100%">'
            f'{html.escape(text)}</pre></figure>')



def _color_legend_html(entries):
    """Shared color key for static diagrams; colors are already validated."""
    items = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:.35rem">'
        f'<span style="width:.65rem;height:.65rem;border-radius:50%;'
        f'background:{color};display:inline-block"></span>'
        f'<span>{html.escape(label)}</span></span>'
        for color, label in entries
    )
    return ('<div style="display:flex;flex-wrap:wrap;justify-content:center;'
            f'gap:1rem;margin-top:.4rem;font-size:.88em">{items}</div>')


def _grid_number(value):
    value = _axis_number(value, "grid value")
    if type(value) is int and abs(value) > 2**53 - 1:
        raise ValueError("grid integer exceeds portable exact integer range")
    return value


def _grid_items(items):
    if type(items) is not list or not 1 <= len(items) <= 95:
        raise ValueError("grid items need 1..95 palette entries")
    result, values, chars = [], set(), set()
    for raw in items:
        _figure_fields(raw, ("value", "char", "color"), ("label", "note"))
        value = None if raw["value"] is None else _grid_number(raw["value"])
        char, color = raw["char"], raw["color"]
        if type(char) is not str or len(char) != 1 or not 32 <= ord(char) <= 126:
            raise ValueError("grid char must be one printable ASCII character")
        if value in values or char in chars:
            raise ValueError("grid values and characters must be unique")
        if type(color) is not str or re.fullmatch(r"#[0-9A-Fa-f]{6}", color) is None:
            raise ValueError("grid color must be #RRGGBB")
        item = {"value": value, "char": char, "color": color}
        for key in ("label", "note"):
            if key in raw:
                item[key] = _flow_label(raw[key], required=False)
        result.append(item)
        values.add(value)
        chars.add(char)
    return result


def validate_grid(spec):
    """Detached row-major numeric matrix; explicitly mapped null means unobserved."""
    return _validate_grid(spec, limit=64)


def _validate_grid(spec, *, limit):
    _figure_fields(spec, ("matrix",), ("title", "caption", "items", "colors", "show_values", "show_labels",
                                      "row_labels", "column_labels", "cell_style"))
    raw = spec["matrix"]
    if type(raw) is not list or not 1 <= len(raw) <= limit:
        raise ValueError(f"grid needs 1..{limit} rows")
    if type(raw[0]) is not list or not 1 <= len(raw[0]) <= limit:
        raise ValueError(f"grid needs 1..{limit} columns")
    width = len(raw[0])
    matrix = []
    for row in raw:
        if type(row) is not list or len(row) != width:
            raise ValueError("grid matrix must be rectangular")
        matrix.append([None if v is None and "items" in spec else _grid_number(v) for v in row])
    result = {"matrix": matrix}
    for key, length in (("title", 120), ("caption", 240)):
        if key in spec:
            result[key] = _flow_label(spec[key], required=False, length=length)
    if "items" in spec:
        items = _grid_items(spec["items"])
        known = {item["value"] for item in items}
        if any(v not in known for row in matrix for v in row):
            raise ValueError("grid palette does not cover every value")
        result["items"] = items
    if "colors" in spec:
        if "items" in spec:
            raise ValueError("grid colors and categorical items are mutually exclusive")
        colors = spec["colors"]
        if (type(colors) is not list or len(colors) != len(matrix)
                or any(type(row) is not list or len(row) != width for row in colors)):
            raise ValueError("grid color rows must match matrix shape")
        for row in colors:
            if any(type(color) is not str or re.fullmatch(r"#[0-9A-Fa-f]{6}", color) is None
                   for color in row):
                raise ValueError("grid color must be #RRGGBB")
        result["colors"] = [row[:] for row in colors]
    if "show_values" in spec:
        if type(spec["show_values"]) is not bool:
            raise ValueError("show_values must be boolean")
        result["show_values"] = spec["show_values"]
    if "show_labels" in spec:
        if type(spec["show_labels"]) is not bool:
            raise ValueError("show_labels must be boolean")
        if spec["show_labels"]:
            if (spec.get("show_values") or spec.get("cell_style") != "blocks"
                    or "items" not in result):
                raise ValueError("show_labels requires blocks and items, without show_values")
            used = {v for row in matrix for v in row}
            for item in result["items"]:
                if item["value"] in used and (
                        not item.get("label") or not 1 <= display_width(item["label"]) <= 32):
                    raise ValueError("each displayed item needs a label of 1..32 display columns")
        result["show_labels"] = spec["show_labels"]
    for key, count, axis in (("row_labels", len(matrix), "rows"),
                             ("column_labels", width, "columns")):
        if key in spec:
            labels = spec[key]
            if type(labels) is not list or len(labels) != count:
                raise ValueError(f"grid {key.replace('_', ' ')} must match matrix {axis}")
            result[key] = [_flow_label(label, length=32) for label in labels]
    if "cell_style" in spec:
        result["cell_style"] = _axis_choice(spec["cell_style"], ("square", "blocks"), "grid cell style")
    return result


def grid_from_text(text, *, items, title="", caption=""):
    """Explicit ASCII-to-numeric mapping, preserving spaces and row order."""
    if type(text) is not str or len(text) > 64 * 66:
        raise ValueError("grid text must be bounded")
    palette = _grid_items(items)
    by_char = {item["char"]: item["value"] for item in palette}
    rows = text.replace("\r\n", "\n").split("\n")
    if len(rows) > 1 and rows[-1] == "":
        rows.pop()
    if any(c not in by_char for row in rows for c in row):
        raise ValueError("unmapped grid character")
    return make_figure("grid", title=title, caption=caption, items=palette,
                       matrix=[[by_char[c] for c in row] for row in rows])


def grid_text(spec):
    """Render the matrix as explicit ASCII cells or aligned numeric text."""
    data = validate_grid(spec)
    if "items" in data:
        chars = {item["value"]: item["char"] for item in data["items"]}
        return "\n".join("".join(chars[v] for v in row) for row in data["matrix"])
    rows = [[str(v) for v in row] for row in data["matrix"]]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    return "\n".join(" ".join(v.rjust(widths[i]) for i, v in enumerate(row))
                     for row in rows)


def _grid_svg(data, *, pixel_width=None, pixel_height=None):
    esc = html.escape
    title = data.get("title") or "Grid"
    items = {item["value"]: item for item in data.get("items", [])}
    height, width = len(data["matrix"]), len(data["matrix"][0])
    cells = []
    blocks = data.get("cell_style") == "blocks"
    labels = data.get("row_labels", [])
    columns = data.get("column_labels", [])
    label_width = min(8, max(2, (max(map(len, labels)) + 1) // 2)) if labels else 0
    step = 2 if blocks else 1
    show_labels = data.get("show_labels", False)
    if show_labels:
        # Preserve a 16px native font; longer categorical labels widen the
        # existing block geometry rather than shrinking the text.
        step = max(2, .5 * max(display_width(items[v]["label"])
                              for row in data["matrix"] for v in row) + .5)
    gap = .16 if blocks else 0
    # Keep the font fixed. Blocks have enough width for short horizontal
    # lines; square cells retain rotation rather than one-character lines.
    column_size, line_pitch = .45, .7
    capacity = max(1, int((step - gap - .2) / (column_size * 1.2)))
    column_lines = []
    for label in columns:
        clusters = _clusters(label)
        column_lines.append(["".join(clusters[i:i + capacity])
                             for i in range(0, len(clusters), capacity)] if blocks else [label])
    spans = [len(label) * column_size * 1.2 for label in columns]
    rotated = [not blocks and span > step - gap - .2 for span in spans]
    header = (math.ceil(max(1,
                            max((span + .5 for span, turn in zip(spans, rotated) if turn),
                                default=0),
                            max(1 + (len(lines) - 1) * line_pitch for lines in column_lines)))
              if columns else 0)
    view_width = label_width + width * step
    view_height = height + header
    scale = 32 if blocks or data.get("show_values") or columns else 16
    for x, (label, lines) in enumerate(zip(columns, column_lines)):
        center = label_width + (x + .5) * step
        content = esc(label)
        if rotated[x]:
            bottom = header - .25
            placement = (f'y="{bottom}" transform="rotate(-90 {center} {bottom})" '
                         'text-anchor="start"')
        else:
            top = header - .5 - (len(lines) - 1) * line_pitch
            placement = f'y="{top:.5g}" text-anchor="middle"'
            if len(lines) > 1:
                # No separator or whitespace is inserted: DOM text remains
                # exactly the validated label, including combining marks.
                content = "".join(f'<tspan x="{center}" y="{top+i*line_pitch:.5g}">{esc(line)}</tspan>'
                                  for i, line in enumerate(lines))
        cells.append(f'<text data-grid-column-label="{x}" x="{center}" {placement} '
                     f'font-size="{column_size}" dominant-baseline="central" '
                     f'xml:space="preserve" fill="currentColor">{content}</text>')
    for y, row in enumerate(data["matrix"]):
        top = y + header
        if labels:
            size = min(.45, (label_width - .2) / len(labels[y]))
            cells.append(f'<text data-grid-row-label="{y}" x="{label_width-.12:.5g}" y="{top+.5}" '
                         f'font-size="{size:.5g}" text-anchor="end" dominant-baseline="central" '
                         f'fill="currentColor">{esc(labels[y])}</text>')
        for x, value in enumerate(row):
            item = items.get(value, {})
            color = data["colors"][y][x] if "colors" in data else item.get("color", "#eeeeee")
            shown = "null" if value is None else str(value)
            label = " · ".join(str(v) for v in (shown, item.get("label"), item.get("note"))
                               if v is not None and v != "")
            left = label_width + x * step
            geometry = (f'x="{left+gap/2:.5g}" y="{top+gap/2:.5g}" width="{step-gap:.5g}" '
                        f'height="{1-gap:.5g}" rx=".12"' if blocks else
                        f'x="{left}" y="{top}" width="1" height="1"')
            cells.append(f'<rect data-grid-row="{y}" data-grid-column="{x}" '
                         f'data-grid-value="{esc(shown, quote=True)}" '
                         f'{geometry} fill="{color}">'
                         + '<title>' + esc(label) + '</title></rect>')
            if value is None or data.get("show_values") or show_labels:
                rgb = bytes.fromhex(color[1:])
                ink = "#ffffff" if 299*rgb[0]+587*rgb[1]+114*rgb[2] < 140000 else "#111111"
            if value is None:
                # Fixed, inset hatch segments: no SVG pattern IDs or shared state.
                # Missing is distinct even when its palette color equals numeric zero.
                cell_width = step - gap
                x0, y0 = left + gap/2, top + gap/2
                segments = " ".join(
                    f"M{x0+a*cell_width:.5g} {y0+b*(1-gap):.5g} "
                    f"L{x0+c*cell_width:.5g} {y0+e*(1-gap):.5g}"
                    for a, b, c, e in ((.12,.38,.38,.12),(.12,.72,.72,.12),
                                       (.28,.88,.88,.28),(.62,.88,.88,.62)))
                cells.append(f'<path data-grid-missing="" d="{segments}" fill="none" '
                             f'stroke="{ink}" stroke-opacity=".28" stroke-width=".05" '
                             'aria-hidden="true" pointer-events="none"/>')
            if data.get("show_values") or show_labels:
                # Keep the original numeric/null identity in the rect/title.
                # Labels are a categorical projection, never replacement data.
                if show_labels:
                    shown = item["label"]
                    size = .5
                    attrs = (f' data-grid-cell-label="{y},{x}" '
                             'font-weight="600" pointer-events="none"')
                else:
                    size = .45 if value is None and blocks else min(.5, 1.35 / max(1, len(shown)))
                    attrs = ""
                cells.append(f'<text x="{left+step/2}" y="{top+.5}" font-size="{size:.5g}"'
                             + attrs + f' fill="{ink}" text-anchor="middle" dominant-baseline="central">'
                             + esc(shown) + '</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" role="img" '
            f'aria-label="{esc(title, quote=True)}" viewBox="0 0 {view_width} {view_height}" '
            f'width="{pixel_width or view_width * scale}" '
            f'height="{pixel_height or view_height * scale}" '
            f'style="max-width:{"none" if columns or show_labels else "100%"};height:auto;display:block" '
            f'shape-rendering="{"geometricPrecision" if blocks else "crispEdges"}">'
            + "".join(cells) + '</svg>')


def grid_svg(spec, *, pixel_width=None, pixel_height=None):
    """Standalone SVG projection of the same numeric grid (up to 128² cells).

    The embedded figure/Markdown contract remains bounded at 64².
    """
    for size in (pixel_width, pixel_height):
        if size is not None and (type(size) is not int or not 1 <= size <= 8192):
            raise ValueError("SVG pixel dimensions must be integers in 1..8192")
    return _grid_svg(_validate_grid(spec, limit=128),
                     pixel_width=pixel_width, pixel_height=pixel_height)


def grid_html(spec):
    """Static cell projection; source values are never inferred from the drawing."""
    data = validate_grid(spec)
    esc = html.escape
    title = data.get("title") or "Grid"
    body = ""
    blocks = data.get("cell_style") == "blocks"
    if ("items" in data or "colors" in data or data.get("show_values") or blocks
            or data.get("row_labels") or data.get("column_labels")):
        body = _grid_svg(data)
        if data.get("column_labels") or data.get("show_labels"):
            # Only the matrix scrolls; the caption and legend remain responsive.
            body = (f'<div data-grid-scroll="" role="region" tabindex="0" '
                    f'aria-label="{esc(title, quote=True)}" '
                    'style="min-width:0;max-width:100%;overflow-x:auto">'
                    + body + '</div>')
    text = '<pre style="overflow:auto">' + esc(grid_text(data)) + '</pre>'
    if blocks:
        if data.get("items"):
            body += _color_legend_html((item["color"], item.get("label") or ("null" if item["value"] is None else str(item["value"])))
                                       for item in data["items"])
        text = '<details><summary>Text</summary>' + text + '</details>'
    caption = ('<p>' + esc(data["caption"]) + '</p>') if data.get("caption") else ""
    return ('<figure class="ascii-artist-grid" style="min-width:0;max-width:100%;margin:1rem 0">'
            + '<figcaption>' + esc(title) + '</figcaption>' + body
            + text + caption + '</figure>')


# Geometry is illustrative, not proportional to cardinality. The first two
# relations are inclusive predicates; the other five distinguish RCC-5
# relations on nonempty sets. A and B keep their roles in every diagram.
_SET_RELATIONS = {
    "intersects": (((59, 48, 36, 36, 39), (101, 48, 36, 36, 121)), "A ∩ B ≠ ∅"),
    "contains_all": (((80, 48, 68, 40, 27), (80, 48, 36, 22, 80)), "B ⊆ A"),
    "equal": (((80, 48, 39, 39, 68), (80, 48, 39, 39, 92)), "A = B"),
    "proper_subset": (((80, 48, 20, 20, 80), (80, 48, 40, 40, 109)), "A ⊊ B"),
    "proper_superset": (((80, 48, 40, 40, 51), (80, 48, 20, 20, 80)), "A ⊋ B"),
    "overlap": (((59, 48, 36, 36, 39), (101, 48, 36, 36, 121)),
                "A ∩ B ≠ ∅; A ⊄ B; B ⊄ A"),
    "disjoint": (((40, 48, 29, 29, 40), (120, 48, 29, 29, 120)), "A ∩ B = ∅"),
}


def _validate_set_relation(spec):
    """An explicitly selected, non-quantitative two-set schematic."""
    _figure_fields(spec, ("title", "a", "b", "relation"), ("caption",))
    result = {key: _flow_label(spec[key], length=120) for key in ("title", "a", "b")}
    result["relation"] = _axis_choice(spec["relation"],
                                      tuple(_SET_RELATIONS), "set relation")
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _set_relation_html(spec):
    data = _validate_set_relation(spec)
    esc = html.escape
    geometry, formula = _SET_RELATIONS[data["relation"]]
    shapes, marks = [], []
    for key, (cx, cy, rx, ry, x), color in zip(
            ("a", "b"), geometry, ("#318ca8", "#27865e")):
        # Equal sets have identical outlines; a dashed B outline exposes both.
        dash = ' stroke-dasharray="4 3"' if key == "b" and data["relation"] == "equal" else ""
        shapes.append(f'<ellipse data-set-role="{key}" cx="{cx}" cy="{cy}" '
                      f'rx="{rx}" ry="{ry}" fill="{color}" fill-opacity=".15" '
                      f'stroke="{color}" stroke-width="2"{dash}/>')
        marks.append(f'<text x="{x}" y="48" text-anchor="middle" '
                     f'dominant-baseline="middle" fill="currentColor">{key.upper()}</text>')
    caption = '<p>' + esc(data["caption"]) + '</p>' if data.get("caption") else ""
    return ('<figure class="ascii-artist-set-relation" data-set-relation="'
            + data["relation"] + '" style="min-width:0;max-width:100%;margin:1rem 0;'
            'text-align:center;overflow-wrap:anywhere">'
            '<figcaption>' + esc(data["title"]) + '</figcaption>'
            '<svg aria-hidden="true" focusable="false" viewBox="0 0 160 96" '
            'width="160" height="96" style="display:block;max-width:100%;height:auto;'
            'margin:auto;font-size:14px">'
            + "".join(shapes + marks) + '</svg>'
            '<p data-set-formula="">' + formula + '</p>'
            '<p>A: ' + esc(data["a"]) + ' / B: ' + esc(data["b"]) + '</p>'
            + caption + '</figure>')


def _validate_panel(spec):
    _figure_fields(spec, ("title", "figures"), ("columns", "formula", "caption"))
    figures = spec["figures"]
    if type(figures) is not list or not 1 <= len(figures) <= 8:
        raise ValueError("panel needs 1..8 figures")
    columns = spec.get("columns", 2)
    if type(columns) is not int or not 1 <= columns <= 4:
        raise ValueError("panel columns must be 1..4")
    if any(type(child) is not dict or child.get("kind") == "panel" for child in figures):
        raise ValueError("panel cannot contain another panel")
    result = {"title": _flow_label(spec["title"], length=120),
              "columns": columns, "figures": [validate_figure(child) for child in figures]}
    for key in ("formula", "caption"):
        if key in spec:
            result[key] = _flow_label(spec[key], required=False)
    return result


def _panel_html(spec):
    """Compose existing validated renderers; formula is plain escaped text."""
    data = _validate_panel(spec)
    esc = html.escape
    children = "".join('<div style="min-width:0">' + figure_html(child) + '</div>'
                       for child in data["figures"])
    columns = data["columns"]
    width = 100 / columns
    formula = ('<p class="aa-panel-formula" style="text-align:center">'
               + esc(data["formula"]) + '</p>') if data.get("formula") else ""
    caption = '<p>' + esc(data["caption"]) + '</p>' if data.get("caption") else ""
    return ('<figure class="ascii-artist-panel" style="min-width:0;max-width:100%;margin:1rem 0">'
            + '<figcaption>' + esc(data["title"]) + '</figcaption>'
            + f'<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,max(12rem,{width:.6g}% - 1rem)),1fr));gap:1rem">'
            + children + '</div>' + formula + caption + '</figure>')


def validate_figure(spec):
    """Normalize one typed figure; uses existing flow/axis owners."""
    _figure_fields(spec, ("schema", "kind", "data"))
    if spec["schema"] != FIGURE_SCHEMA:
        raise ValueError("unsupported figure schema")
    kind = _axis_choice(spec["kind"], FIGURE_KINDS, "figure kind")
    validators = {"flow": validate_flow, "axis": validate_axis,
                  "checklist": validate_checklist, "diagram": _validate_diagram_figure,
                  "grid": validate_grid, "panel": _validate_panel,
                  "set-relation": _validate_set_relation}
    return {"schema": FIGURE_SCHEMA, "kind": kind,
            "data": validators[kind](spec["data"])}


def make_figure(kind, **data):
    """Small Python authoring entry point; no separate JSON handcrafting."""
    return validate_figure({"schema": FIGURE_SCHEMA, "kind": kind, "data": data})


def figure_template(kind):
    """Return an independent, valid scratch template to edit or fill."""
    _axis_choice(kind, FIGURE_KINDS, "figure kind")
    if kind == "flow":
        return make_figure("flow", title="Untitled flow",
                           sources=[{"title": "Input"}], steps=[{"title": "Step"}])
    if kind == "axis":
        return make_figure("axis", schema=AXIS_SCHEMA, title="Untitled axis",
                           min=0, max=100, rows=[
                               {"label": "Values", "markers": [{"value": 50}]}])
    if kind == "diagram":
        return make_figure("diagram", title="Untitled diagram",
                           **to_dict(diagram(["Input", "A", "B"], [("Input", "A"), ("Input", "B")])))
    if kind == "grid":
        return make_figure("grid", title="Untitled grid", matrix=[[0, 1], [1, 0]],
                           items=[{"value": 0, "char": " ", "color": "#eeeeee"},
                                  {"value": 1, "char": "#", "color": "#27865e"}])
    if kind == "set-relation":
        return make_figure("set-relation", title="Untitled relation",
                           a="Set A", b="Set B", relation="intersects")
    if kind == "panel":
        return make_figure("panel", title="Untitled panel", columns=2,
                           figures=[figure_template("grid"), figure_template("axis")])
    return make_figure("checklist", title="Untitled checklist", sections=[
        {"heading": "Section", "items": [{"label": "Item", "state": "todo"}]}])


def parse_figure_json(source):
    """Strict UTF-8/duplicate-key checking before figure-kind validation."""
    return validate_figure(_strict_json(source, name="figure"))


def figure_html(spec):
    """Render the validated figure using its canonical renderer only."""
    normalized = validate_figure(spec)
    renderers = {"flow": flow_html, "axis": axis_html, "checklist": checklist_html,
                 "diagram": _diagram_figure_html, "grid": grid_html, "panel": _panel_html,
                 "set-relation": _set_relation_html}
    return renderers[normalized["kind"]](normalized["data"])


def figure_markdown(spec):
    """Portable Markdown source for generic future figure requests."""
    normalized = validate_figure(spec)
    raw = json.dumps(normalized, ensure_ascii=False, allow_nan=False, indent=2)
    for char in ("\u0085", "\u2028", "\u2029"):
        raw = raw.replace(char, "\\u%04x" % ord(char))
    fence = "\x60" * 3
    return fence + "ascii-figure\n" + raw + "\n" + fence + "\n"


def figure_fence_html(source):
    """Optional callback supplied to markdown's generic fence_renderers."""
    return figure_html(parse_figure_json(source))


def _comparison_data(spec):
    normalized = validate_figure(spec)
    if normalized["kind"] != "diagram" or normalized["data"]["layout"] != "cards":
        raise ValueError("comparison requires two card diagram figures")
    return normalized["data"]


def _comparison_changes(before, after):
    def classify(left, right):
        old, new = left.keys(), right.keys()
        shared = old & new
        return {
            "added": sorted(new - old),
            "removed": sorted(old - new),
            "changed": sorted(k for k in shared if left[k] != right[k]),
            "unchanged": sorted(k for k in shared if left[k] == right[k]),
        }

    def nodes(data):
        return {n["id"]: {k: v for k, v in n.items() if k != "rows"}
                for n in data["nodes"]}

    def edges(data):
        return {(e["source"], e["target"], e["label"]):
                (e.get("style", "solid"), e.get("tone", "neutral"))
                for e in data["edges"]}

    def placements(data):
        return (data["rows"], {n["id"]: n["rows"] for n in data["nodes"]
                               if "rows" in n})

    edge_changes = classify(edges(before), edges(after))
    return {
        "nodes": classify(nodes(before), nodes(after)),
        "edges": {state: [{"source": s, "target": t, "label": label}
                          for s, t, label in identities]
                  for state, identities in edge_changes.items()},
        "layout_changed": placements(before) != placements(after),
        "figure_fields_changed": [k for k in ("title", "caption", "connections", "appearance")
                                  if before.get(k, "") != after.get(k, "")],
    }


def diagram_diff(before, after):
    """Compare validated card figures by node ID and (source, target, label).

    Node attributes excluding rows and edge style/tone changes are reported
    separately from placement. Input order alone is not an identity change.
    No file/cache access, workflow interpretation or execution inference.
    """
    return _comparison_changes(_comparison_data(before), _comparison_data(after))


def compare_diagram_figures(before, after, *, title="Diagram comparison",
                            before_label="Before", after_label="After"):
    """Return changes, source-to-render ID maps and a regular card figure.

    The result is a presentation derivative, not a replacement for either
    input snapshot. Existing diagram size/depth limits still apply.
    """
    previous, current = _comparison_data(before), _comparison_data(after)
    changes = _comparison_changes(previous, current)
    identities = sorted({n["id"] for data in (previous, current)
                         for n in data["nodes"]})
    ranks = {identity: i for i, identity in enumerate(identities)}
    node_states = {identity: state for state, ids in changes["nodes"].items()
                   for identity in ids}
    edge_states = {(e["source"], e["target"], e["label"]): state
                   for state, edges in changes["edges"].items() for e in edges}
    tones = {"added": "success", "removed": "danger",
             "changed": "warning", "unchanged": "neutral"}
    markers = {"added": "+", "removed": "−", "changed": "~", "unchanged": ""}
    nodes, edges, maps = [], [], {}
    for side, data, label in (("before", previous, before_label),
                              ("after", current, after_label)):
        mapping = {n["id"]: f"{side}:{ranks[n['id']]}" for n in data["nodes"]}
        maps[side] = mapping

        def remap(rows):
            return [[mapping[identity] for identity in row] for row in rows]

        nodes.append({"id": side, "label": label, "rows": remap(data["rows"])})
        for original in data["nodes"]:
            node = dict(original)
            state = node_states[original["id"]]
            node.update(id=mapping[original["id"]], tone=tones[state],
                        icon=markers[state])
            if "rows" in original:
                node["rows"] = remap(original["rows"])
            nodes.append(node)
        for original in data["edges"]:
            edge = dict(original)
            state = edge_states[(edge["source"], edge["target"], edge["label"])]
            edge.update(source=mapping[original["source"]],
                        target=mapping[original["target"]], tone=tones[state])
            edges.append(edge)

    def counts(kind):
        return "/".join(str(len(changes[kind][state]))
                        for state in ("added", "removed", "changed", "unchanged"))

    figure = make_figure(
        "diagram", title=title, layout="cards", connections="lines",
        appearance="tinted", rows=[["before", "after"]], nodes=nodes, edges=edges,
        caption=("Added / removed / changed / unchanged: nodes " + counts("nodes")
                 + "; edges " + counts("edges")
                 + ("; placement changed" if changes["layout_changed"] else "")
                 + ". + added, − removed, ~ changed. Snapshot comparison only."),
    )
    return {"changes": changes, "node_ids": maps, "figure": figure}


def _cli_flow(args):
    budget = FLOW_MAX_INPUT + (FLOW_MAX_PATCH if args.command == "flow-patch" else 0)
    raw = sys.stdin.buffer.read(budget + 1)
    if len(raw) > budget:
        raise ValueError("flow document exceeds byte budget")
    try:
        document = json.loads(raw.decode("utf-8"))
    except RecursionError as exc:
        raise ValueError("flow JSON nesting is too deep") from exc
    if args.command == "flow-patch":
        return json.dumps(_apply_flow_patch_document(document), ensure_ascii=False,
                          indent=2 if args.pretty else None)
    if args.format == "markdown":
        return flow_markdown(document)
    if args.format == "mermaid":
        return flow_mermaid(document)
    if args.format == "fragment":
        return flow_html(document)
    return flow_document(document, theme=args.theme, asset_base=args.asset_base,
                         embed_css=not args.no_embed_css)


def _cli_read(path: str) -> str:
    if path == "-":
        return sys.stdin.read()
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def _cli_figure_bytes(path):
    """Use the same bounded stdin/file/cache transport for every JSON figure."""
    if path == "-":
        return sys.stdin.buffer.read(AXIS_MAX_INPUT + 1)
    with open(path, "rb") as handle:
        return handle.read(AXIS_MAX_INPUT + 1)


def _cli_axis(path: str) -> str:
    return axis_html(parse_axis_json(_cli_figure_bytes(path)))


def _cli_convert(args: argparse.Namespace) -> str:
    if args.layout is not None and args.target_format != "render":
        raise ValueError("--layout requires --to render")
    value = _CLI_READERS[args.source_format](_cli_read(args.input))
    if args.target_format == "render":
        return render_diagram(value, charset=args.charset, layout=args.layout or "adjacency")
    writers: dict[str, Callable[[Diagram], str]] = {
        "json": to_json,
        "mermaid": to_mermaid,
        "dot": to_dot,
        "outline": to_markdown_outline,
    }
    return writers[args.target_format](value)


def _cli_padding(value: str) -> int | tuple[int, int]:
    """Parse --padding N or H,V. Negative values are left for generate_box."""
    parts = value.split(",")
    if len(parts) == 1:
        try:
            return int(parts[0], 10)
        except ValueError as exc:
            raise argparse.ArgumentTypeError("padding must be N or H,V") from exc
    if len(parts) == 2:
        try:
            return (int(parts[0], 10), int(parts[1], 10))
        except ValueError as exc:
            raise argparse.ArgumentTypeError("padding must be N or H,V") from exc
    raise argparse.ArgumentTypeError("padding must be N or H,V")


def _cli_table(args: argparse.Namespace) -> str:
    reader = csv.reader(_cli_read(args.input).splitlines(), delimiter="\t" if args.table_format == "tsv" else ",")
    rows = [row for row in reader if row]
    if not rows:
        raise ValueError("table input has no rows")
    headers = None if args.no_header else rows.pop(0)
    return render_table(rows, headers=headers, style=args.style, align=args.align)



def _cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ascii_artist.py",
        description=(
            "Generate text art and convert text diagrams (stdlib only).\n"
            "exit 0: output written to stdout.\n"
            "exit 1: input file could not be read.\n"
            "exit 2: usage error or invalid input (one stderr error line)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")
    for name, label in (("square", "SIZE"), ("triangle", "HEIGHT"), ("diamond", "HALF_HEIGHT")):
        shape = commands.add_parser(name, help=f"generate a {name}", allow_abbrev=False)
        shape.add_argument("size", type=int, metavar=label, help="token repetition count")
        shape.add_argument("--char", default="*", help="non-empty single-line token (default: *)")
    box = commands.add_parser("box", help="draw a box around text", allow_abbrev=False)
    box.add_argument("input", nargs="?", default="-", metavar="FILE",
                     help="UTF-8 text file; - or omitted reads stdin")
    box.add_argument("--padding", type=_cli_padding, default=1,
                     help="N (horizontal, default: 1) or H,V (horizontal, vertical)")
    box.add_argument("--style", choices=sorted(_BOX_STYLES), default="single",
                     help="border style (default: single)")
    box.add_argument("--align", choices=("left", "center", "right"), default="left",
                     help="text alignment (default: left)")
    box.add_argument("--title", default=None, help="heading embedded in the top border")
    box.add_argument("--width", type=int, default=None,
                     help="minimum outer width in display cells; wraps text")
    box.add_argument("--shadow", action="store_true", help="draw a one-cell drop shadow")
    for name, help_text in (("flow", "render a vertical flow"), ("tree", "render ITEMS as children of ROOT"),
                            ("branch", "render a one-to-many, optionally many-to-one, branch")):
        sub = commands.add_parser(name, help=help_text, allow_abbrev=False)
        if name in ("tree", "branch"):
            sub.add_argument("root", metavar="ROOT", help="root label")
        nargs = "*" if name == "branch" else "+"
        sub.add_argument("items", nargs=nargs, metavar="ITEM", help="single-line label")
        if name == "branch":
            sub.add_argument("--target", default=None, metavar="TARGET",
                             help="optional convergence label")
        sub.add_argument("--charset", choices=("unicode", "ascii"), default="unicode",help="box-drawing characters or plain ASCII (default: %(default)s)")
    big = commands.add_parser("banner", help="draw TEXT in the built-in big-letter font", allow_abbrev=False)
    big.add_argument("text", nargs="+", metavar="TEXT", help="words joined with one space; a-z use A-Z glyphs")
    big.add_argument("--char", default="#", help="non-empty single-line ink token (default: #)")
    big.add_argument("--spacing", type=int, default=1, help="blank cells between letters (default: 1)")
    big.add_argument("--fallback", default=None, help="supported character drawn for unsupported ones (default: error)")
    table = commands.add_parser("table", help="render CSV/TSV rows as a text table", allow_abbrev=False)
    table.add_argument("input", nargs="?", default="-", metavar="FILE",
                       help="UTF-8 CSV/TSV file; - or omitted reads stdin")
    table.add_argument("--format", dest="table_format", choices=("csv", "tsv"), default="csv",
                       help="input delimiter (default: %(default)s)")
    table.add_argument("--no-header", action="store_true", help="treat the first row as data, not headers")
    table.add_argument("--style", choices=sorted(_BOX_STYLES), default="ascii",
                       help="border style (default: %(default)s)")
    table.add_argument("--align", default=None, metavar="SPEC",
                       help="one of l/r/c per column, e.g. lrc (default: all left)")
    template = commands.add_parser("template", help="print a built-in template", allow_abbrev=False)
    template.add_argument("name", metavar="NAME", help="template name (see: templates)")
    commands.add_parser("templates", help="list built-in template names", allow_abbrev=False)
    convert = commands.add_parser("convert", help="convert a text diagram", allow_abbrev=False)
    convert.add_argument("input", nargs="?", default="-", metavar="FILE",
                         help="UTF-8 diagram file; - or omitted reads stdin")
    convert.add_argument("--from", dest="source_format", choices=sorted(_CLI_READERS), required=True,help="input diagram format")
    convert.add_argument("--to", dest="target_format", required=True,
                         choices=sorted([*_CLI_READERS, "render"]),help="output diagram format; render draws it")
    convert.add_argument("--charset", choices=("unicode", "ascii"), default="unicode",
                         help="charset for --to render (default: unicode)")
    convert.add_argument("--layout", choices=("adjacency", "layered"),
                         help="layout for --to render (default: adjacency)")
    preview = commands.add_parser("json-tree", help="preview validated JSON as a text tree", allow_abbrev=False)
    preview.add_argument("input", nargs="?", default="-", metavar="FILE",
                         help="UTF-8 JSON file or - for stdin; cache files are paths")
    preview.add_argument("--charset", choices=("unicode", "ascii"), default="unicode")
    preview.add_argument("--figure", action="store_true",
                         help="also check the existing typed-figure contract before emitting the preview")
    axis = commands.add_parser("axis-chart", help="draw a strict JSON number-line as static SVG HTML", allow_abbrev=False)
    axis.add_argument("input", nargs="?", default="-", metavar="FILE",
                      help="UTF-8 JSON file; - reads stdin (cache files may be passed by path)")
    figure = commands.add_parser("figure", help="render a typed JSON figure", allow_abbrev=False)
    figure.add_argument("input", nargs="?", default="-", metavar="FILE",
                        help="JSON source, - reads stdin; cache files are paths")
    figure.add_argument("--to", choices=("html", "json", "markdown", "text"), default="html")
    comparison = commands.add_parser("figure-diff", help="compare two card figure snapshots", allow_abbrev=False)
    comparison.add_argument("before", metavar="BEFORE")
    comparison.add_argument("after", metavar="AFTER")
    comparison.add_argument("--to", choices=("diff", "json", "html", "markdown"), default="markdown")
    comparison.add_argument("--title", default="Diagram comparison")
    comparison.add_argument("--before-label", default="Before")
    comparison.add_argument("--after-label", default="After")
    scratch = commands.add_parser("figure-template", help="create a valid scratch JSON figure", allow_abbrev=False)
    scratch.add_argument("kind", choices=FIGURE_KINDS)
    cards = commands.add_parser("flow-cards", help="render bounded JSON cards from stdin", allow_abbrev=False)
    cards.add_argument("--format", choices=("html", "fragment", "mermaid", "markdown"), default="html",help="full page, HTML fragment, Mermaid, or ascii-flow Markdown (default: %(default)s)")
    cards.add_argument("--theme", choices=FLOW_THEMES, default="github-like",help="color theme (default: %(default)s)")
    cards.add_argument("--asset-base", default=".",help="local path prefix for linked assets (default: %(default)s)")
    cards.add_argument("--no-embed-css", action="store_true",help="link the stylesheet instead of embedding it")
    patch = commands.add_parser("flow-patch", help="atomically patch JSON cards from stdin", allow_abbrev=False)
    patch.add_argument("--pretty", action="store_true",help="indent the patched JSON")
    for each in (parser, *commands.choices.values()):
        each.suggest_on_error = True  # 🤔 argparse 3.14+: "maybe you meant" for commands and choices; older Pythons ignore it
    return parser


def main(argv: Iterable[str] | None = None) -> int:
    """Run the command-line interface; returns the process exit code."""
    parser = _cli_parser()
    args = parser.parse_args(None if argv is None else list(argv))
    try:
        if args.command is None:
            parser.error("command required")
        if args.command in ("square", "triangle", "diamond"):
            generate = {"square": generate_square, "triangle": generate_triangle,
                        "diamond": generate_diamond}[args.command]
            text = generate(args.size, args.char)
        elif args.command == "json-tree":
            text = json_tree(_cli_figure_bytes(args.input), charset=args.charset,
                             validator=validate_figure if args.figure else None)
        elif args.command == "figure-template":
            text = json.dumps(figure_template(args.kind), ensure_ascii=False, indent=2)
        elif args.command == "figure":
            spec = parse_figure_json(_cli_figure_bytes(args.input))
            if args.to == "html":
                text = figure_html(spec)
            elif args.to == "markdown":
                text = figure_markdown(spec)
            elif args.to == "text":
                if spec["kind"] != "grid":
                    raise ValueError("figure --to text requires a grid")
                text = grid_text(spec["data"])
            else:
                text = json.dumps(spec, ensure_ascii=False, indent=2, allow_nan=False)
        elif args.command == "figure-diff":
            if args.before == args.after == "-":
                raise ValueError("only one comparison input can be stdin")
            before = parse_figure_json(_cli_figure_bytes(args.before))
            after = parse_figure_json(_cli_figure_bytes(args.after))
            if args.to == "diff":
                text = json.dumps(diagram_diff(before, after), ensure_ascii=False, indent=2)
            else:
                result = compare_diagram_figures(before, after, title=args.title,
                                                 before_label=args.before_label,
                                                 after_label=args.after_label)
                if args.to == "html":
                    text = figure_html(result["figure"])
                elif args.to == "markdown":
                    text = figure_markdown(result["figure"])
                else:
                    text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        elif args.command == "axis-chart":
            text = _cli_axis(args.input)
        elif args.command in ("flow-cards", "flow-patch"):
            text = _cli_flow(args)
        elif args.command == "box":
            text = generate_box(
                _cli_read(args.input),
                padding=args.padding,
                style=args.style,
                align=args.align,
                title=args.title,
                width=args.width,
                shadow=args.shadow,
            )
        elif args.command == "flow":
            text = flow(args.items, charset=args.charset)
        elif args.command == "branch":
            text = branch(args.root, args.items, args.target, charset=args.charset)
        elif args.command == "tree":
            if any(not item or "\n" in item or "\r" in item for item in args.items):
                raise ValueError("tree items must be non-empty single-line strings")
            text = tree(args.root, {item: {} for item in args.items}, charset=args.charset)
        elif args.command == "banner":
            text = banner(" ".join(args.text), char=args.char, spacing=args.spacing, fallback=args.fallback)
        elif args.command == "table":
            text = _cli_table(args)
        elif args.command == "template":
            text = get_template(args.name)
            if not text:
                parser.error(f"unknown template: {args.name!r}")
        elif args.command == "templates":
            text = "\n".join(list_templates())
        else:
            text = _cli_convert(args)
    except OSError as exc:
        print(f"ascii_artist.py: error: {exc.strerror or exc}: {exc.filename}", file=sys.stderr)
        return 1
    except (ValueError, TypeError, KeyError) as exc:
        print(f"ascii_artist.py: error: {exc}", file=sys.stderr)
        return 2
    output = text if not text or text.endswith("\n") else text + "\n"
    if args.command in ("flow-cards", "flow-patch", "axis-chart", "figure", "figure-template", "json-tree", "figure-diff") and hasattr(sys.stdout, "buffer"):
        # Card-flow JSON/HTML is UTF-8 even when redirected Windows stdout is not.
        sys.stdout.buffer.write(output.encode("utf-8"))
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
