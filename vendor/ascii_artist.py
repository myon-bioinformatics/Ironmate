# ascii_artist.py
# metadata: __all__=48 | base_sha=7c21bacfac7b60327b77f9b31a87869ef7838a7e | updated_at=2026-09-23T05:39:43Z
"""ASCII art generation, conversion, layout and text-based diagrams in one standard-library file."""

import argparse, contextvars, csv, html, inspect, itertools, json, math, os, re, sys, unicodedata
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
    "FIGURE_INPUT_FORMATS",
    "parse_figure",
    "parse_figure_json",
    "figure_html",
    "figure_css",
    "figure_css_once",
    "FIGURE_CSS_MODES",
    "FIGURE_VARIANTS",
    "figure_text",
    "FIGURE_TARGETS",
    "COLOR_LEVELS",
    "figure_render",
    "figure_ansi",
    "render_figure",
    "figure_markdown",
    "figure_toon",
    "figure_fence_html",
    "figure_fence_renderer",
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
        "figure text and ANSI measured in terminal cells: CJK wide characters and emoji (pictographs, VS16, ZWJ"
        " sequences, flags) are 2 cells",
        "opt-in terminal width for figure text and ANSI (flow cards in boxes, the axis track stretched to it)",
        "figure HTML without embedded <style> (css=\"none\") plus figure_css() once for the host page",
        "figure_css_once(page): a page of figures drawn with their embedded <style> keeps each shared block once",
        "semantic HTML variant for bits / sequence / compare / icon-array (table, ol, figure, meter)",
        "bounded numeric grid with explicit text and cell-color projections",
        "Diagram IR with deterministic flow / branch / tree rendering",
        "lossless Diagram <-> dict / JSON serialization",
        "edge-list and adjacency adapters",
        "Mermaid / DOT / Markdown-outline subset conversion",
        "JSON tree preview of literal types, commas and indexed arrays with optional caller-owned validation",
        "PySaiyanWeBoo HTML contract v1 document emission for Diagram or text art",
        "ANSI SGR colour for checklist / card-board / tree / prompt / algorithm / terminal / icon-array / grid / frames / compare / bits / sequence / chat-scene / flow / axis / panel / diagram / set-relation / ui-mock / bento figures"
        " (16, 256 or truecolor; an explicit color=auto is NO_COLOR, FORCE_COLOR, TERM and TTY aware)",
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



# Terminal figures (figure_text and figure_render's text and ansi) measure with _cell_width; display_width stays as it
# is for generate_box, render_table and render_diagram, whose output must not move (spec §21.4).
def _cell_width(text):
    """Terminal cells of authored text as an emoji-capable terminal draws it (spec §24.3): wide and fullwidth
    characters and pictographs (U+1F300-1FAFF, even the ones without default emoji presentation such as 🖼) are 2; a
    character followed by VS16 (U+FE0F) is 2; a ZWJ sequence, a skin-tone modifier on its base and a pair of regional
    indicators (a flag) count as one 2-cell glyph; combining, format and other zero-width marks are 0; the rest is
    1, ambiguous-width characters included."""
    width, last, joined, flag, emoji = 0, 0, False, False, False
    for ch in text:
        code = ord(ch)
        category = unicodedata.category(ch)
        pictograph = category == "So" and (0x2600 <= code <= 0x27BF or 0x1F300 <= code <= 0x1FAFF)
        if ch == "\u200d":
            joined = emoji
            continue
        if ch == "\ufe0f":
            width, last = width + (1 if last == 1 else 0), 2 if last else 0
            continue
        if unicodedata.combining(ch) or category in ("Mn", "Me", "Cf"):
            continue
        # Width alone isn't evidence of an emoji sequence: don't hide CJK or Latin text.
        if (joined and pictograph) or (0x1F3FB <= code <= 0x1F3FF and emoji):
            joined = False
            continue
        joined = False
        emoji = pictograph
        if 0x1F1E6 <= code <= 0x1F1FF:
            flag = not flag
            if not flag:
                continue
        else:
            flag = False
        last = 2 if (unicodedata.east_asian_width(ch) in ("W", "F") or 0x1F300 <= code <= 0x1FAFF
                     or 0x1F1E6 <= code <= 0x1F1FF) else 1
        width += last
    return width


def _cell_clusters(text):
    """Split text into the glyphs _cell_width counts: a mark, VS16, a ZWJ-joined emoji, a skin-tone modifier or the
    second regional indicator of a flag stays with the glyph before it."""
    clusters = []
    for ch in text:
        if clusters and (unicodedata.combining(ch) or unicodedata.category(ch) in ("Mn", "Me", "Cf")
                         or _cell_width(clusters[-1] + ch) == _cell_width(clusters[-1])):
            clusters[-1] += ch
        else:
            clusters.append(ch)
    return clusters


def _wrap_cells(text, width):
    """Wrap one line to width terminal cells (figure_render's width): at the last space that fits, otherwise between
    glyphs (CJK text, a word longer than the line), so nothing is cut or dropped (spec §24.3)."""
    lines, current = [], ""
    for cluster in _cell_clusters(text):
        if not current or _cell_width(current + cluster) <= width:
            current += cluster
            continue
        head, space, tail = current.rpartition(" ")
        if cluster == " ":
            lines.append(current)
            current = ""
        elif space and head:
            lines.append(head)
            current = tail + cluster
        else:
            lines.append(current)
            current = cluster
    return lines + [current]


def _pack(entries, width, sep):
    """Entries (each a list of (text, cells) lines) on as few lines as width allows: one-line entries share a line,
    sep between them; an entry of several lines takes lines of its own."""
    lines, row, shown = [], "", 0
    for parts in entries:
        if len(parts) == 1 and row and shown + len(sep) + parts[0][1] <= width:
            row, shown = row + sep + parts[0][0], shown + len(sep) + parts[0][1]
            continue
        lines += ([row] if row else []) + [text for text, _ in parts[:-1]]
        row, shown = parts[-1]
    return lines + [row]


def _hang(prefix, text, width):
    """prefix then text wrapped to width cells, the following lines indented under the text (a hanging indent)."""
    lead = _cell_width(prefix)
    wrapped = _wrap_cells(text, max(width - lead, 1))
    return [prefix + wrapped[0]] + [" " * lead + line for line in wrapped[1:]]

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
FIGURE_KINDS = ("flow", "axis", "checklist", "diagram", "grid", "panel", "set-relation", "card-board", "frames", "chat-scene", "sequence", "bits", "icon-array", "compare", "tree", "prompt", "terminal", "algorithm", "ui-mock", "bento", "text-art", "diagram-diff")


def _strict_json(source, *, name, input_format="json", toon=None):
    """Bounded JSON reader shared by axis, composed figures, JSON previews and flow cards. input_format="toon" reads
    the same bounded UTF-8 text as strict TOON through toon (default: the vendored codec, see _toon_codec)."""
    label = input_format.upper()
    if type(source) is bytes:
        if len(source) > AXIS_MAX_INPUT:
            raise ValueError(f"{name} input exceeds 256KiB")
        try:
            source = source.decode("utf-8")
        except UnicodeError as exc:
            raise ValueError(f"{name} {label} is not valid UTF-8") from exc
    elif type(source) is str:
        try:
            size = len(source.encode("utf-8"))
        except UnicodeError as exc:
            raise ValueError(f"{name} {label} is not valid UTF-8") from exc
        if size > AXIS_MAX_INPUT:
            raise ValueError(f"{name} input exceeds 256KiB")
    else:
        raise ValueError(f"{name} input must be UTF-8 {label}")
    if input_format == "toon":
        try:
            return (toon if toon is not None else _toon_codec()).loads(source, strict=True)
        except RecursionError as exc:
            raise ValueError(f"invalid {name} TOON") from exc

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
              validator: Callable[[Any], Any] | None = None, input_format: str = "json") -> str:
    """Preview parsed JSON as a tree with literal types, commas and array indices.

    Reuse the bounded JSON reader and existing tree renderer. The optional
    caller-owned validator must raise on rejection; its returned normalization
    is deliberately not used for the preview. No JSON Schema engine or storage
    is introduced. Preview the supplied values, not their original lexical
    spelling; the source bytes are never replaced or rewritten. input_format="toon" previews a TOON document.
    """
    _charset(charset)
    if validator is not None and not callable(validator):
        raise TypeError("validator must be callable")
    input_format = _axis_choice(input_format, FIGURE_INPUT_FORMATS, "tree input format")
    value = _strict_json(source, name="tree", input_format=input_format)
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
    _figure_fields(spec, ("title", "sections"), ("caption", "align", "progress"))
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
    if "progress" in spec:
        if type(spec["progress"]) is not bool:
            raise ValueError("checklist progress must be boolean")
        result["progress"] = spec["progress"]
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


_CHECKLIST_STYLES = {"done": ("✓", "#228466", "success"), "doing": ("◐", "#b17b2b", "warning"),
                     "todo": ("○", "#777", "neutral"), "blocked": ("×", "#c44747", "danger"),
                     "info": ("•", "#607ea7", "info")}

# The inline colours above were picked for a white page and fall below 4.5:1 on the
# dark theme and on bento cards. They stay first so the terminal remap still finds
# them. light-dark() follows color-scheme, which a dark host page may not set, so
# each mark instead gets a dark colour on its own white chip, whatever the page.
# The terminal remap sets the mark colour with !important and clears the chip.
_CHECKLIST_MARK_COLORS = {"done": "#1f785d", "doing": "#8e6222", "todo": "#6b6b6b",
                          "blocked": "#be3d3d", "info": "#516c92"}
# The chip is a square the height of a line (1.5em), the mark centred in it: a bare glyph box was as tall as the line but
# only as wide as the glyph, so the white chip read as a stretched checkbox (myon-bioinformatics#763).
_CHECKLIST_CHIP = (";background:#fff;border-radius:.2em"
                   ";display:inline-grid;place-items:center;inline-size:1.5em;block-size:1.5em;line-height:1")

def _checklist_counts(data):
    """Count explicitly recorded done rows, not inferred CI or task state."""
    done = total = 0
    for group in data["sections"]:
        for item in group["items"]:
            done += item["state"] == "done"
            total += 1
    return done, total


def checklist_html(spec):
    """Escaped, accessible status-list fragment; never infer completion."""
    data = validate_checklist(spec)
    esc = lambda x: html.escape(x, quote=True)
    parts = [
        '<figure class="ascii-artist-checklist" '
        'style="max-width:52rem;min-width:0;margin:1rem auto;overflow-wrap:anywhere;'
        f'text-align:{data["align"]}">',
        f'<figcaption style="font-weight:700;font-size:1.2em">{esc(data["title"])}</figcaption>',
    ]
    if data.get("progress"):
        done, total = _checklist_counts(data)
        parts.append(f'<div><strong style="font-size:1.5em">{done}/{total}</strong>'
                     f'<progress aria-label="Completed checklist items" value="{done}" max="{total}" '
                     f'style="display:block;width:100%;accent-color:#228466">{done}/{total}</progress></div>')
    for group in data["sections"]:
        parts.append('<section style="margin:1em 0">')
        parts.append(f'<h3 style="margin:.4em 0">{esc(group["heading"])}</h3>')
        parts.append('<ul style="padding:0;list-style:none;display:grid;gap:.8em">')
        for item in group["items"]:
            symbol, color, _ = _CHECKLIST_STYLES[item["state"]]
            label = esc(item["label"])
            if "url" in item:
                label = (f'<a href="{esc(item["url"])}" rel="noopener noreferrer">'
                         + label + '</a>')
            parts.append('<li data-state="' + item["state"]
                         + '" style="display:flex;align-items:flex-start;gap:.6rem;text-align:left">')
            parts.append('<span aria-label="' + item["state"]
                         + '" style="flex:none;font-weight:700;color:' + color + ';color:'
                         + _CHECKLIST_MARK_COLORS[item["state"]] + _CHECKLIST_CHIP + '">'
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


# A compact left-to-right strip is one more static view of explicit stages.
# Rows are stages; return and skip relations are listed below the stages and
# never drawn as inferred routes. Only layout "strip" accepts these fields.
_STRIP_SHAPES = ("decision", "barrier", "meter", "chip")

_STRIP_CSS = """
.aa-strip-box{container-type:inline-size;min-width:0;overflow-wrap:anywhere}
.aa-strip-box *{box-sizing:border-box}
.aa-strip{display:flex;flex-wrap:wrap;align-items:center;justify-content:center;gap:.35rem;min-width:0}
.aa-strip-stage{display:flex;flex-direction:column;gap:.3rem;min-width:0}
.aa-strip-node{position:relative;min-width:0;padding:.3rem .5rem;border:2px solid var(--aa-c);border-radius:.6rem;background:color-mix(in srgb,var(--aa-c) 10%,transparent);text-align:center;font-size:.8em;font-weight:650;line-height:1.35}
.aa-strip-node small{display:block;font-weight:700;font-size:.85em}
.aa-strip-arrow{display:flex;flex-direction:column;align-items:center;color:var(--ui-muted,currentColor);font-size:.8em;line-height:1.2}
.aa-strip-arrow::before{content:"→"}
.aa-strip-arrow[data-strip-style="dashed"]::before{content:"⇢"}
.aa-strip-arrow small{font-size:.75em;max-width:6em;text-align:center}
.aa-strip-decision{border:0;background:none;padding:.55rem .9rem;z-index:0}
.aa-strip-decision::before{content:"";position:absolute;inset:50% auto auto 50%;width:72%;aspect-ratio:1;max-height:100%;translate:-50% -50%;rotate:45deg;border:2px solid var(--aa-c);background:color-mix(in srgb,var(--aa-c) 10%,transparent);z-index:-1}
.aa-strip-barrier{border-style:dashed;background:repeating-linear-gradient(135deg,transparent 0 4px,color-mix(in srgb,var(--aa-c) 14%,transparent) 4px 8px)}
.aa-strip-meter{display:grid;gap:.2rem;min-width:5.5rem}
.aa-strip-bar{display:block;height:.55rem;border:1px solid var(--aa-c);border-radius:999px;overflow:hidden}
.aa-strip-bar i{display:block;height:100%;background:var(--aa-c)}
.aa-strip-rails{display:flex;flex-wrap:wrap;justify-content:center;gap:.25rem;margin:.35rem 0 0;padding:0;list-style:none;font-size:.75em;color:var(--ui-muted,currentColor)}
.aa-strip-rails li{padding:.05em .6em;border:1px dashed currentColor;border-radius:999px}
.aa-strip-rails li[data-strip-style="solid"]{border-style:solid}
@container (max-width:14rem){.aa-strip{flex-direction:column}.aa-strip-arrow::before{content:"↓"}.aa-strip-arrow[data-strip-style="dashed"]::before{content:"⇣"}.aa-strip-stage{flex-direction:row;flex-wrap:wrap;justify-content:center}}
"""

# Extras (meter threshold/display, chip, active/chosen, boxes, in-node items) add
# their rules only when a strip uses them, so every other strip keeps its bytes.
_STRIP_EXTRA_CSS = """
.aa-strip-chip{padding:.1rem .5rem;border-radius:999px;font-size:.75em}
.aa-strip-active,.aa-strip-chosen{border-width:4px;font-weight:750}
.aa-strip-chosen{border-style:double}
.aa-strip-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.aa-strip-bar{position:relative}
.aa-strip-tick{position:absolute;top:-1px;bottom:-1px;width:2px;margin-left:-1px;background:var(--ui-fg,#111);box-shadow:0 0 0 1px var(--ui-bg,#fff)}
.aa-strip-items{margin:.2rem 0 0;padding:0;list-style:none;text-align:start;font-weight:600}
.aa-strip-items li::before{content:"◇ "}
.aa-strip-group{display:flex;flex-wrap:wrap;justify-content:center;gap:.3rem;min-width:0;padding:.3rem .4rem;border:2px dashed var(--aa-c);border-radius:.8rem}
.aa-strip-group-label{flex:0 0 100%;text-align:center;font-size:.7em;font-weight:700;color:var(--aa-c)}
"""


def _strip_css(diagrams):
    """Base strip CSS, plus the extras when any of the diagrams uses one."""
    if any("boxes" in d or any(n.get("shape") == "chip" or any(k in n for k in _STRIP_EXTRA_KEYS)
                               for n in d["nodes"]) for d in diagrams):
        return _STRIP_CSS + _STRIP_EXTRA_CSS
    return _STRIP_CSS


_STRIP_EXTRA_KEYS = ("threshold", "display", "active", "chosen", "items")


def _strip_unset(raw, key):
    """A TOON table spells an empty cell as ''; treat it like an omitted field."""
    return raw.get(key, "") == ""


def _validate_strip_diagram(spec):
    _figure_fields(spec, ("title", "nodes", "rows", "layout"), ("edges", "caption", "boxes"))
    title = _flow_label(spec["title"], length=120)
    raw_nodes, raw_edges = spec["nodes"], spec.get("edges", [])
    if type(raw_nodes) is not list or not 1 <= len(raw_nodes) <= 64:
        raise ValueError("diagram needs 1..64 nodes")
    if type(raw_edges) is not list or len(raw_edges) > 256:
        raise ValueError("diagram allows at most 256 edges")
    nodes, edges, seen_edges = [], [], set()
    for raw in raw_nodes:
        _figure_fields(raw, ("id", "label"), ("note", "tone", "icon", "shape", "value",
                                              "threshold", "display", "active", "chosen", "items"))
        node = {
            "id": _flow_label(raw["id"], length=120),
            "label": _flow_label(raw["label"], length=240),
            "note": _flow_label(raw.get("note", ""), required=False),
            "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                raw["tone"], tuple(_CARD_DIAGRAM_TONES), "diagram tone"),
            "icon": _flow_label(raw.get("icon", ""), required=False, length=16),
        }
        if not _strip_unset(raw, "shape"):
            node["shape"] = _axis_choice(raw["shape"], _STRIP_SHAPES, "strip shape")
        if node.get("shape") == "meter":
            value = raw.get("value", "")
            if type(value) is not int or not 0 <= value <= 100:
                raise ValueError("strip meter needs an integer value in 0..100")
            node["value"] = value
        elif not _strip_unset(raw, "value"):
            raise ValueError("strip value is only for meter nodes")
        for key in ("threshold", "display"):
            if _strip_unset(raw, key):
                continue
            if node.get("shape") != "meter":
                raise ValueError(f"strip {key} is only for meter nodes")
            if key == "display":
                # The author's text (for example a score and a verdict); never computed.
                node[key] = _flow_label(raw[key], length=40)
            elif type(raw[key]) is not int or not 0 <= raw[key] <= 100:
                raise ValueError("strip threshold must be an integer in 0..100")
            else:
                node[key] = raw[key]
        for key in ("active", "chosen"):
            if not _strip_unset(raw, key):
                if type(raw[key]) is not bool:
                    raise ValueError(f"strip {key} must be a boolean")
                if raw[key]:
                    node[key] = True
        if node.get("active") and node.get("chosen"):
            raise ValueError("strip node cannot be both active and chosen")
        if "items" in raw:
            items = raw["items"]
            if node.get("shape") == "meter" or type(items) is not list or not 1 <= len(items) <= 8:
                raise ValueError("strip items are 1..8 short texts on a non-meter node")
            node["items"] = [_flow_label(item, length=80) for item in items]
        nodes.append(node)
    for raw in raw_edges:
        _figure_fields(raw, ("source", "target"), ("label", "style", "tone", "return", "limit", "skip"))
        edge = {
            "source": _flow_label(raw["source"], length=120),
            "target": _flow_label(raw["target"], length=120),
            "label": _flow_label(raw.get("label", ""), required=False, length=120),
        }
        if not _strip_unset(raw, "style"):
            edge["style"] = _axis_choice(raw["style"], ("solid", "dashed"), "diagram edge style")
        if not _strip_unset(raw, "tone"):
            edge["tone"] = _axis_choice(raw["tone"], tuple(_CARD_DIAGRAM_TONES), "diagram edge tone")
        for key in ("return", "skip"):
            if not _strip_unset(raw, key):
                if type(raw[key]) is not bool:
                    raise ValueError("strip edge return and skip must be booleans")
                if raw[key]:
                    edge[key] = True
        if edge.get("return") and edge.get("skip"):
            raise ValueError("strip edge cannot both return and skip")
        if not _strip_unset(raw, "limit"):
            if not edge.get("return"):
                raise ValueError("strip limit requires a return edge")
            if type(raw["limit"]) is not int or not 1 <= raw["limit"] <= 99:
                raise ValueError("strip limit must be an integer in 1..99")
            edge["limit"] = raw["limit"]
        key = (edge["source"], edge["target"], edge["label"])
        if key in seen_edges:
            raise ValueError("duplicate diagram edge")
        seen_edges.add(key)
        edges.append(edge)
    # Forward and skip edges keep the canonical DAG check; only an explicit
    # return edge may point back, and its endpoints must still exist.
    diagram([Node(n["id"], n["label"]) for n in nodes],
            [(e["source"], e["target"]) for e in edges if not e.get("return")])
    known = {n["id"] for n in nodes}
    if any(e["source"] not in known or e["target"] not in known for e in edges):
        raise ValueError("every edge endpoint must reference a known node")
    rows, stage = spec["rows"], {}
    if type(rows) is not list or not 1 <= len(rows) <= 64:
        raise ValueError("strip rows must be a nonempty list of at most 64 stages")
    for index, row in enumerate(rows):
        if type(row) is not list or not 1 <= len(row) <= 64:
            raise ValueError("diagram row needs 1..64 node IDs")
        for identity in row:
            if type(identity) is not str or identity not in known:
                raise ValueError("diagram row references unknown node")
            if identity in stage:
                raise ValueError("diagram node placed more than once (or containment cycle)")
            stage[identity] = index
    if stage.keys() != known:
        raise ValueError("every diagram node must be placed exactly once")
    for edge in edges:
        gap = stage[edge["target"]] - stage[edge["source"]]
        if edge.get("return"):
            fits = gap <= 0
        elif edge.get("skip"):
            fits = gap >= 2
        else:
            fits = gap == 1
        if not fits:
            raise ValueError("strip edges reach the next stage; mark backward edges "
                             "return and edges to later stages skip")
    result = {"title": title, "layout": "strip", "nodes": nodes, "edges": edges,
              "rows": [list(row) for row in rows]}
    if "boxes" in spec:
        result["boxes"] = _validate_strip_boxes(spec["boxes"], stage)
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _validate_strip_boxes(raw_boxes, stage):
    """Frames around nodes of one stage; a node belongs to at most one frame."""
    if type(raw_boxes) is not list or not 1 <= len(raw_boxes) <= 16:
        raise ValueError("strip boxes are 1..16 frames")
    boxes, framed = [], set()
    for raw in raw_boxes:
        _figure_fields(raw, ("label", "members"), ("tone",))
        members = raw["members"]
        if type(members) is not list or not 1 <= len(members) <= 16:
            raise ValueError("strip box needs 1..16 members")
        for identity in members:
            if type(identity) is not str or identity not in stage:
                raise ValueError("strip box references unknown node")
            if identity in framed:
                raise ValueError("strip node is in more than one box")
            framed.add(identity)
        if len({stage[identity] for identity in members}) != 1:
            raise ValueError("strip box members must share one stage")
        boxes.append({"label": _flow_label(raw["label"], length=60),
                      "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                          raw["tone"], tuple(_CARD_DIAGRAM_TONES), "strip box tone"),
                      "members": list(members)})
    return boxes


def _strip_body_html(data):
    """Static stages, arrows and rails; the CSS is supplied once by the caller."""
    esc = html.escape
    nodes = {n["id"]: n for n in data["nodes"]}
    counts = {}
    for n in nodes.values():
        counts[n["label"]] = counts.get(n["label"], 0) + 1

    def name(identity):
        n = nodes[identity]
        return n["label"] + (f' [{identity}]' if counts[n["label"]] > 1 else "")

    def edge_attrs(edge):
        attrs = f' data-strip-style="{edge["style"]}"' if "style" in edge else ""
        if edge.get("tone", "neutral") != "neutral":
            attrs += f' style="color:{_CARD_DIAGRAM_TONES[edge["tone"]]}"'
        return attrs

    def node_html(n):
        shape = n.get("shape")
        emphasis = "active" if n.get("active") else "chosen" if n.get("chosen") else ""
        attrs = ('class="aa-strip-node' + (f' aa-strip-{shape}' if shape else "")
                 + (f' aa-strip-{emphasis}' if emphasis else "") + '" data-strip-node="'
                 + esc(n["id"], quote=True) + '"' + (f' data-strip-{emphasis}=""' if emphasis else "")
                 + f' style="--aa-c:{_CARD_DIAGRAM_TONES[n["tone"]]}"')
        text = (esc(n["icon"]) + " " if n["icon"] else "") + esc(n["label"])
        if emphasis:
            text = ('<span aria-hidden="true">' + ("▶" if emphasis == "active" else "✓") + ' </span>'
                    + text + '<span class="aa-strip-sr">'
                    + ("（いま動作中）" if emphasis == "active" else "（選択）") + '</span>')
        note = f'<small>{esc(n["note"])}</small>' if n["note"] else ""
        if shape == "meter":
            value = n["value"]
            shown = n.get("display") or f"{value}%"
            threshold = n.get("threshold")
            valuetext = f' aria-valuetext="{esc(shown, quote=True)}"' if "display" in n else ""
            limit = f"（しきい値 {threshold}%）" if threshold is not None else ""
            tick = (f'<b class="aa-strip-tick" style="left:{threshold}%"></b>'
                    if threshold is not None else "")
            return (f'<div {attrs} role="meter" aria-valuenow="{value}" aria-valuemin="0" '
                    f'aria-valuemax="100"{valuetext} aria-label="{esc(name(n["id"]) + " " + shown + limit, quote=True)}">'
                    f'<span>{text} {esc(shown)}</span><span class="aa-strip-bar">'
                    f'<i style="width:{value}%"></i>{tick}</span>{note}</div>')
        items = ('<ul class="aa-strip-items">' + "".join(f'<li>{esc(item)}</li>' for item in n["items"])
                 + '</ul>') if "items" in n else ""
        return f'<div {attrs}>{text}{note}{items}</div>'

    box_of = {identity: box for box in data.get("boxes", ()) for identity in box["members"]}

    def stage_html(row):
        out, framed = [], set()
        for identity in row:
            box = box_of.get(identity)
            if box is None:
                out.append(node_html(nodes[identity]))
            elif id(box) not in framed:
                framed.add(id(box))
                out.append('<div class="aa-strip-group" role="group" aria-label="' + esc(box["label"], quote=True)
                           + f'" style="--aa-c:{_CARD_DIAGRAM_TONES[box["tone"]]}"><span class="aa-strip-group-label">'
                           + esc(box["label"]) + "</span>"
                           + "".join(node_html(nodes[i]) for i in row if box_of.get(i) is box) + "</div>")
        return "".join(out)

    relations = "、".join(
        name(e["source"]) + " → " + name(e["target"]) + (f'（{e["label"]}）' if e["label"] else "")
        for e in data["edges"])
    label = data["title"] + ("：" + relations if relations else "")
    stage = {identity: i for i, row in enumerate(data["rows"]) for identity in row}
    forward = [e for e in data["edges"] if not e.get("return") and not e.get("skip")]
    parts = ['<div class="aa-strip-box"><div class="aa-strip" role="group" aria-label="'
             + esc(label, quote=True) + '">']
    for index, row in enumerate(data["rows"]):
        if index:
            between = [e for e in forward if stage[e["source"]] == index - 1]
            shown = next((e for e in between if e["label"]), between[0] if between else None)
            attrs = edge_attrs(shown) if shown else ""
            small = f'<small>{esc(shown["label"])}</small>' if shown and shown["label"] else ""
            parts.append(f'<span class="aa-strip-arrow" aria-hidden="true"{attrs}>{small}</span>')
        parts.append('<div class="aa-strip-stage">' + stage_html(row) + "</div>")
    parts.append("</div>")
    rails = [e for e in data["edges"] if e.get("return") or e.get("skip")]
    if rails:
        parts.append('<ul class="aa-strip-rails">')
        for edge in rails:
            kind = "return" if edge.get("return") else "skip"
            text = edge["label"] or name(edge["source"]) + " → " + name(edge["target"])
            limit = f' · 上限 {edge["limit"]}回' if "limit" in edge else ""
            parts.append(f'<li data-strip-rail="{kind}"{edge_attrs(edge)}>'
                         + ("↺ " if kind == "return" else "↷ ") + esc(text) + limit + "</li>")
        parts.append("</ul>")
    parts.append("</div>")
    return "".join(parts)


def _strip_diagram_html(data):
    esc = html.escape
    caption = '<p>' + esc(data["caption"]) + '</p>' if data.get("caption") else ""
    return ('<figure class="ascii-artist-strip-diagram" style="min-width:0;max-width:100%;margin:1rem 0">'
            '<style>' + _strip_css([data]) + '</style>'
            '<figcaption style="font-weight:700;text-align:center">' + esc(data["title"])
            + '</figcaption>' + _strip_body_html(data) + caption + '</figure>')


# A board of small cards with a badge, one to three caption lines, an optional
# strip diagram and the facts of one shared table. The grid and the table are
# two projections of the same validated cards; nothing is written twice.
_BOARD_SOLID = dict(_CARD_DIAGRAM_TONES, neutral="#617083")
_BOARD_SCALE_TONES = {2: ("success", "danger"), 3: ("success", "warning", "danger")}

_BOARD_CSS = """
.aa-board{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-board *{box-sizing:border-box}
.aa-board>figcaption{font-weight:700;font-size:1.15em}
.aa-board>p{margin:.25rem 0}
.aa-board-legend{display:flex;flex-wrap:wrap;gap:.35rem .75rem;margin:.5rem 0 1rem;padding:0;list-style:none;font-size:.85em}
.aa-board-legend li{display:inline-flex;align-items:center;gap:.3rem;min-width:0}
.aa-board-mark{display:inline-grid;place-items:center;min-width:1.4em;height:1.4em;border:2px solid var(--aa-c);border-radius:.4em;color:var(--aa-c);font-weight:700;line-height:1}
.aa-board-grid{display:grid;gap:.75rem;margin:0;padding:0;list-style:none}
.aa-board-card{min-width:0;display:flex;flex-direction:column;gap:.5rem;padding:.75rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.85rem;background:var(--ui-panel,transparent)}
.aa-board-head{display:flex;align-items:flex-start;justify-content:space-between;gap:.5rem;min-width:0}
.aa-board-head strong{min-width:0;font-weight:750}
.aa-board-badge{flex:none;max-width:55%;padding:.1em .6em;border-radius:999px;background:var(--aa-c);color:#fff;font-size:.75em;font-weight:700;line-height:1.6;text-align:center}
.aa-board-body{flex:1;min-width:0;display:flex;flex-direction:column;justify-content:center;padding:.5rem 0}
.aa-board-line{margin:0;font-size:.85em;line-height:1.5}
.aa-board-warn{color:color-mix(in srgb,#c2410c 85%,var(--ui-fg,currentColor));font-weight:600}
.aa-board-tip{color:color-mix(in srgb,#318ca8 85%,var(--ui-fg,currentColor))}
.aa-board-tags{display:inline-flex;flex-wrap:wrap;gap:.25rem;margin-inline-start:.5rem;vertical-align:middle}
.aa-board-tag{padding:0 .5em;border:1px solid var(--ui-border,#c9ced6);border-radius:999px;font-size:.7em;font-weight:600}
.aa-board-head a{color:inherit}
.aa-board-footer{margin:.75rem 0 0;font-size:.8em;color:var(--ui-muted,currentColor)}
.aa-board-rows{grid-template-columns:minmax(0,1fr)}
.aa-board-rows .aa-board-card{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr));align-items:center;gap:.5rem .75rem}
.aa-board-text{display:flex;flex-direction:column;gap:.5rem;min-width:0}
.aa-board-tablewrap{container-type:inline-size;min-width:0;margin-top:1.25rem}
.aa-board-table{width:100%;border-collapse:collapse}
.aa-board-table caption{text-align:left;font-weight:700;padding:.25rem 0}
.aa-board-table th,.aa-board-table td{padding:.4rem .5rem;border:1px solid var(--ui-border,#c9ced6);text-align:left;vertical-align:top}
.aa-board-pill{display:inline-block;padding:0 .6em;border-radius:999px;background:var(--aa-c);color:#fff;font-weight:700;font-size:.85em}
@container (max-width:40rem){.aa-board-table thead{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%)}.aa-board-table,.aa-board-table tbody,.aa-board-table tr,.aa-board-table th,.aa-board-table td{display:block;width:100%}.aa-board-table tr{margin:0 0 .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem}.aa-board-table th,.aa-board-table td{border:0;border-bottom:1px solid color-mix(in srgb,var(--ui-border,#c9ced6) 50%,transparent)}.aa-board-table th::before,.aa-board-table td::before{content:attr(data-label) "：";font-weight:700}}
"""


_BOARD_LINE_CLASS = {"plain": "", "warn": " aa-board-warn", "tip": " aa-board-tip"}
# Written only when the board has groups, so boards without them keep their bytes.
_BOARD_GROUP_CSS = """
.aa-board-group{grid-column:1/-1;min-width:0;margin:.4rem 0 -.25rem;padding:0 0 .2rem;border-bottom:1px solid var(--ui-border,#c9ced6)}
.aa-board-group>h5{margin:0;font-size:1em;font-weight:750}
"""


def _board_strong(text):
    """Escape a caption line; only paired, nonempty **word** spans become <strong>."""
    pieces = text.split("**")
    if len(pieces) % 2 == 0:
        pieces[-2:] = [pieces[-2] + "**" + pieces[-1]]
    out = []
    for index, piece in enumerate(pieces):
        if index % 2 and piece:
            out.append("<strong>" + html.escape(piece) + "</strong>")
        elif index % 2:
            out.append("****")
        else:
            out.append(html.escape(piece))
    return "".join(out)


def _validate_board_table(raw):
    _figure_fields(raw, ("columns",), ("title", "scale", "row_label"))
    columns, keys = raw["columns"], set()
    if type(columns) is not list or not 1 <= len(columns) <= 6:
        raise ValueError("card-board table needs 1..6 columns")
    table = {"row_label": "パターン", "columns": []}
    if "title" in raw:
        table["title"] = _flow_label(raw["title"], length=120)
    if "row_label" in raw:
        table["row_label"] = _flow_label(raw["row_label"], length=40)
    for column in columns:
        _figure_fields(column, ("key", "label"), ("scale",))
        item = {"key": _flow_label(column["key"], length=40),
                "label": _flow_label(column["label"], length=120),
                "scale": "text" if _strip_unset(column, "scale") else _axis_choice(
                    column["scale"], ("text", "ordinal"), "card-board column scale")}
        if item["key"] in keys:
            raise ValueError("duplicate card-board table column")
        keys.add(item["key"])
        table["columns"].append(item)
    ordinal = any(c["scale"] == "ordinal" for c in table["columns"])
    if ordinal != ("scale" in raw):
        raise ValueError("card-board table scale is required exactly when a column is ordinal")
    if ordinal:
        scale = raw["scale"]
        if type(scale) is not list or len(scale) not in _BOARD_SCALE_TONES:
            raise ValueError("card-board table scale needs 2 or 3 levels")
        table["scale"] = [_flow_label(level, length=40) for level in scale]
        if len(set(table["scale"])) != len(scale):
            raise ValueError("duplicate card-board scale level")
    return table


def _validate_card_board(spec):
    _figure_fields(spec, ("title", "cards"), ("caption", "legend", "columns", "table", "layout",
                                              "numbered", "tags", "footer", "groups"))
    result = {"title": _flow_label(spec["title"], length=120),
              "layout": "grid" if _strip_unset(spec, "layout") else _axis_choice(
                  spec["layout"], ("grid", "rows"), "card-board layout"),
              "numbered": spec.get("numbered", False)}
    if type(result["numbered"]) is not bool:
        raise ValueError("card-board numbered must be a boolean")
    for key in ("caption", "footer"):
        if key in spec:
            result[key] = _flow_label(spec[key], required=False)
    tags = spec.get("tags", [])
    if type(tags) is not list or len(tags) > 8:
        raise ValueError("card-board tags allow at most 8 entries")
    result["tags"] = [_flow_label(tag, length=40) for tag in tags]
    legend, keys = spec.get("legend", []), set()
    if type(legend) is not list or len(legend) > 8:
        raise ValueError("card-board legend allows at most 8 entries")
    result["legend"] = []
    for raw in legend:
        _figure_fields(raw, ("key", "label", "tone", "mark"))
        entry = {"key": _flow_label(raw["key"], length=40),
                 "label": _flow_label(raw["label"], length=120),
                 "tone": _axis_choice(raw["tone"], tuple(_CARD_DIAGRAM_TONES), "card-board legend tone"),
                 "mark": _flow_label(raw["mark"], length=16)}
        if len(_clusters(entry["mark"])) > 2:
            raise ValueError("card-board legend mark must be 1 or 2 characters")
        if entry["key"] in keys:
            raise ValueError("duplicate card-board legend key")
        keys.add(entry["key"])
        result["legend"].append(entry)
    if result["layout"] == "grid":
        columns = spec.get("columns", 4)
        if type(columns) is not int or not 1 <= columns <= 4:
            raise ValueError("card-board columns must be 1..4")
        result["columns"] = columns
    elif "columns" in spec:
        raise ValueError("card-board columns are only for layout grid")
    table = _validate_board_table(spec["table"]) if "table" in spec else None
    cards, ids = spec["cards"], set()
    if type(cards) is not list or not 1 <= len(cards) <= 16:
        raise ValueError("card-board needs 1..16 cards")
    result["cards"] = []
    for raw in cards:
        _figure_fields(raw, ("id", "title", "lines"), ("badge", "badge_tone", "diagram", "ui-mock", "facts", "href"))
        card = {"id": _flow_label(raw["id"], length=120),
                "title": _flow_label(raw["title"], length=120),
                "badge": _flow_label(raw.get("badge", ""), required=False, length=40),
                "badge_tone": "info" if _strip_unset(raw, "badge_tone") else _axis_choice(
                    raw["badge_tone"], tuple(_CARD_DIAGRAM_TONES), "card-board badge tone"),
                "lines": []}
        if "href" in raw:
            card["href"] = _figure_url(raw["href"])
        if card["id"] in ids:
            raise ValueError("duplicate card-board card id")
        ids.add(card["id"])
        if type(raw["lines"]) is not list or not 1 <= len(raw["lines"]) <= 3:
            raise ValueError("card-board card needs 1..3 lines")
        for line in raw["lines"]:
            _figure_fields(line, ("text",), ("tone",))
            card["lines"].append({
                "text": _flow_label(line["text"]),
                "tone": "plain" if _strip_unset(line, "tone") else _axis_choice(
                    line["tone"], ("plain", "warn", "tip"), "card-board line tone")})
        if "diagram" in raw:
            if type(raw["diagram"]) is not dict or raw["diagram"].get("layout") != "strip":
                raise ValueError("card-board diagrams use layout strip")
            card["diagram"] = _validate_strip_diagram({"title": card["title"], **raw["diagram"]})
        if "ui-mock" in raw:
            if type(raw["ui-mock"]) is not dict or "diagram" in raw:
                raise ValueError("a card-board card takes one ui-mock object or one strip diagram")
            card["ui-mock"] = _validate_ui_mock({"title": card["title"], **raw["ui-mock"]})
        if table is None:
            if "facts" in raw:
                raise ValueError("card-board facts require a table")
        else:
            facts = raw.get("facts")
            if type(facts) is not dict or facts.keys() != {c["key"] for c in table["columns"]}:
                raise ValueError("card-board facts must match the table columns")
            card["facts"] = {}
            for column in table["columns"]:
                value = _flow_label(facts[column["key"]], required=False)
                if column["scale"] == "ordinal" and value not in table["scale"]:
                    raise ValueError("card-board ordinal value is not in the table scale")
                card["facts"][column["key"]] = value
        result["cards"].append(card)
    if table is not None:
        result["table"] = table
    if "groups" in spec:
        _board_groups(spec["groups"], result)
    return result


def _board_groups(raw_groups, result):
    """Each card id in exactly one group; the cards are reordered group by group, in each group's ids order."""
    if type(raw_groups) is not list or not 1 <= len(raw_groups) <= 16:
        raise ValueError("card-board groups need 1..16 entries")
    by_id = {card["id"]: card for card in result["cards"]}
    result["groups"], order = [], []
    for raw in raw_groups:
        _figure_fields(raw, ("label", "ids"))
        ids = raw["ids"]
        if type(ids) is not list or not ids or any(type(i) is not str or i not in by_id for i in ids):
            raise ValueError("card-board group ids must name existing cards")
        result["groups"].append({"label": _flow_label(raw["label"], length=120), "ids": list(ids)})
        order.extend(ids)
    if sorted(order) != sorted(by_id):
        raise ValueError("every card-board card must be in exactly one group")
    result["cards"] = [by_id[i] for i in order]


def _card_board_html(spec):
    """Static card grid plus the same cards as one table; CSS stays in the figure."""
    data = _validate_card_board(spec)
    esc = html.escape

    def tone(name):
        return f'style="--aa-c:{_BOARD_SOLID[name]}"'

    strips = any("diagram" in card for card in data["cards"])
    mocks = _MOCK_CSS if any("ui-mock" in card for card in data["cards"]) else ""
    tags = ('<span class="aa-board-tags">' + "".join(
        f'<span class="aa-board-tag">{esc(tag)}</span>' for tag in data["tags"]) + '</span>'
        if data["tags"] else "")
    group_css = _BOARD_GROUP_CSS if "groups" in data else ""
    starts = {g["ids"][0]: g["label"] for g in data.get("groups", ())}
    parts = ['<figure class="aa-board"><style>' + _BOARD_CSS + (_strip_css([c["diagram"] for c in data["cards"] if "diagram" in c]) if strips else "") + group_css
             + mocks + '</style><figcaption>' + esc(data["title"]) + tags + '</figcaption>']
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    if data["legend"]:
        parts.append('<ul class="aa-board-legend" aria-label="凡例">' + "".join(
            f'<li {tone(x["tone"])}><span class="aa-board-mark" aria-hidden="true">{esc(x["mark"])}</span>'
            + esc(x["label"]) + '</li>' for x in data["legend"]) + '</ul>')
    rows = data["layout"] == "rows"
    if rows:
        parts.append('<ul class="aa-board-grid aa-board-rows">')
    else:
        columns = data["columns"]
        parts.append('<ul class="aa-board-grid" style="grid-template-columns:repeat(auto-fit,minmax(min(100%,'
                     f'max(15rem,calc((100% - {0.75 * (columns - 1):g}rem)/{columns}))),1fr))">')
    for number, card in enumerate(data["cards"], 1):
        if card["id"] in starts:
            parts.append('<li class="aa-board-group"><h5>' + esc(starts[card["id"]]) + '</h5></li>')
        badge = (f'<span class="aa-board-badge" {tone(card["badge_tone"])}>{esc(card["badge"])}</span>'
                 if card["badge"] else "")
        title = (f"{number}. " if data["numbered"] else "") + esc(card["title"])
        if "href" in card:
            title = f'<a href="{esc(card["href"], quote=True)}">{title}</a>'
        head = '<div class="aa-board-head"><strong>' + title + '</strong>' + badge + '</div>'
        body = ('<div class="aa-board-body">' + _strip_body_html(card["diagram"]) + '</div>'
                if "diagram" in card else "")
        if "ui-mock" in card:
            body = '<div class="aa-board-body">' + _ui_mock_markup(card["ui-mock"]) + '</div>'

        lines = "".join(f'<p class="aa-board-line{_BOARD_LINE_CLASS[line["tone"]]}">'
                        + _board_strong(line["text"]) + '</p>' for line in card["lines"])
        content = ('<div class="aa-board-text">' + head + lines + '</div>' + body if rows
                   else head + body + lines)
        parts.append('<li class="aa-board-card" data-board-card="' + esc(card["id"], quote=True)
                     + '">' + content + '</li>')
    parts.append('</ul>')
    table = data.get("table")
    if table:
        levels = dict(zip(table.get("scale", ()), _BOARD_SCALE_TONES.get(len(table.get("scale", ())), ())))
        row_label = esc(table["row_label"], quote=True)
        parts.append('<div class="aa-board-tablewrap"><table class="aa-board-table">'
                     + ('<caption>' + esc(table["title"]) + '</caption>' if "title" in table else "")
                     + '<thead><tr><th scope="col">' + row_label + '</th>'
                     + "".join('<th scope="col">' + esc(c["label"]) + '</th>' for c in table["columns"])
                     + '</tr></thead><tbody>')
        for card in data["cards"]:
            badge = f' <small>{esc(card["badge"])}</small>' if card["badge"] else ""
            parts.append(f'<tr><th scope="row" data-label="{row_label}">{esc(card["title"])}{badge}</th>')
            for column in table["columns"]:
                value = card["facts"][column["key"]]
                shown = (f'<span class="aa-board-pill" {tone(levels[value])}>{esc(value)}</span>'
                         if column["scale"] == "ordinal" else esc(value))
                parts.append(f'<td data-label="{esc(column["label"], quote=True)}">{shown}</td>')
            parts.append('</tr>')
        parts.append('</tbody></table></div>')
    if data.get("footer"):
        parts.append('<p class="aa-board-footer">' + esc(data["footer"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)



# A row of tab names: plain text, never links or buttons. The active one is bold and
# underlined and carries aria-current; written only where tabs are used.
_TABS_CSS = """
.aa-tabs{display:inline-flex;flex-wrap:wrap;gap:.1rem .7rem;min-width:0;font-weight:600}
.aa-tabs>span{min-width:0}
.aa-tabs>[aria-current]{font-weight:800;text-decoration:underline 2px;text-underline-offset:.3em}
.aa-term-bar:has(>.aa-tabs){flex-wrap:wrap}
.aa-term-bar .aa-tabs{margin-left:auto}
.aa-term-bar .aa-tabs>[aria-current]{color:#d6dbe6}
"""


def _validate_tabs(raw_tabs, owner):
    if type(raw_tabs) is not list or not 1 <= len(raw_tabs) <= 6:
        raise ValueError(f"{owner} tabs need 1..6 entries")
    tabs = []
    for raw in raw_tabs:
        _figure_fields(raw, ("label",), ("active",))
        active = False if _strip_unset(raw, "active") else raw["active"]
        if type(active) is not bool:
            raise ValueError(f"{owner} tab active must be a boolean")
        tabs.append({"label": _flow_label(raw["label"], length=40), "active": active})
    if sum(tab["active"] for tab in tabs) != 1:
        raise ValueError(f"{owner} tabs need exactly one active tab")
    return tabs


def _tabs_html(tabs):
    return '<span class="aa-tabs">' + "".join(
        ('<span aria-current="true">' if tab["active"] else '<span>') + html.escape(tab["label"]) + '</span>'
        for tab in tabs) + '</span>'


# Still frames: two to eight static panels read in order, each one existing
# figure. Motion is shown as numbered stills joined by a static ▸, never animated.
_FRAME_BODIES = ("diagram", "grid", "checklist", "sequence", "icon-array", "terminal", "ui-mock", "bento")

_FRAMES_CSS = """
.aa-frames{container-type:inline-size;min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-frames *{box-sizing:border-box}
.aa-frames>figcaption{font-weight:700;text-align:center}
.aa-frames-list{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0 0;padding:0;list-style:none}
.aa-frames-item{flex:1 1 12rem;display:flex;gap:.5rem;min-width:0}
.aa-frames-item+.aa-frames-item::before{content:"▸"/"";flex:none;align-self:center;color:var(--ui-muted,currentColor);font-weight:700}
.aa-frames-item>figure{flex:1;min-width:0;margin:0;padding:.5rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem}
.aa-frames-item>figure>figcaption{font-weight:700;font-size:.9em;margin:0 0 .35rem}
.aa-frames-item>figure>figure{margin:0!important}
.aa-frames-note{margin:.35rem 0 0;font-size:.8em;color:var(--ui-muted,currentColor)}
@container (max-width:40rem){.aa-frames-list,.aa-frames-item{display:block}.aa-frames-item+.aa-frames-item{margin-top:.25rem}.aa-frames-item+.aa-frames-item::before{display:block;content:"▾"/"";text-align:center;margin-bottom:.25rem}}
"""

_GUIDE_CSS = """
.aa-guide{display:flex;flex-wrap:wrap;gap:.5rem;justify-content:center;margin:.75rem 0}
.aa-guide>label{padding:.45rem .75rem;border-radius:2rem;cursor:pointer;min-width:0}
.aa-guide>label:has(:checked){background:rgba(128,128,128,.18);font-weight:bold}
.aa-guide>section{order:-1;flex:1 1 100%;min-width:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:.75rem;align-items:center}
.aa-guide>section>*{min-width:0;margin:0;overflow:auto}
@media screen{.aa-guide>label:has(input:not(:checked))+section{display:none}}
"""
_REPLY_CSS = """
.aa-frames blockquote.aa-reply{margin:.6rem 0 0;padding:.65rem;border-inline-start:.2rem solid currentColor;background:rgba(128,128,128,.09)}
"""


def _validate_frames(spec):
    _figure_fields(spec, ("title", "frames"), ("caption", "numbered", "tabs", "guide"))
    result = {"title": _flow_label(spec["title"], length=120),
              "numbered": True if _strip_unset(spec, "numbered") else spec["numbered"]}
    if type(result["numbered"]) is not bool:
        raise ValueError("frames numbered must be a boolean")
    if not _strip_unset(spec, "tabs"):
        if spec["tabs"] is not True and spec["tabs"] is not False:
            raise ValueError("frames tabs must be a boolean")
        if spec["tabs"]:
            result["tabs"] = True
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    if not _strip_unset(spec, "guide"):
        if type(spec["guide"]) is not bool or (spec["guide"] and result.get("tabs")):
            raise ValueError("guide must be boolean and cannot combine with tabs")
        if spec["guide"]:
            result["guide"] = True
    frames = spec["frames"]
    if type(frames) is not list or not 2 <= len(frames) <= 8:
        raise ValueError("frames needs 2..8 frames")
    result["frames"] = []
    for raw in frames:
        _figure_fields(raw, ("label",), ("note", "duration_ms", "reply") + _FRAME_BODIES)
        bodies = [key for key in _FRAME_BODIES if key in raw]
        if len(bodies) != 1:
            raise ValueError("each frame needs exactly one of " + ", ".join(_FRAME_BODIES))
        kind = bodies[0]
        frame = {"label": _flow_label(raw["label"], length=120)}
        if "duration_ms" in raw:
            duration = raw["duration_ms"]
            if type(duration) is not int or not 1 <= duration <= 2**53 - 1:
                raise ValueError("frame duration_ms must be a positive safe integer")
            frame["duration_ms"] = duration
        if not _strip_unset(raw, "note"):
            frame["note"] = _flow_label(raw["note"])
        if not _strip_unset(raw, "reply"):
            frame["reply"] = _flow_label(raw["reply"])
        body = raw[kind]
        if type(body) is not dict:
            raise ValueError("frame body must be an object")
        figure = validate_figure({"schema": FIGURE_SCHEMA, "kind": kind,
                                  "data": {"title": frame["label"], **body}})
        frame[kind] = figure["data"]
        result["frames"].append(frame)
    durations = [frame["duration_ms"] for frame in result["frames"] if "duration_ms" in frame]
    if durations and (len(durations) != len(frames) or sum(durations) > 2**53 - 1):
        raise ValueError("timed frames require every duration_ms and a safe total")
    return result


def _frames_html(spec):
    """Numbered static panels side by side, stacked below 40rem; CSS stays in the figure."""
    data = _validate_frames(spec)
    esc = html.escape
    strips = [f["diagram"] for f in data["frames"] if f.get("diagram", {}).get("layout") == "strip"]
    mocks = _MOCK_CSS if any("ui-mock" in f for f in data["frames"]) else ""
    tabs = data.get("tabs")
    guide = data.get("guide")
    parts = ['<figure class="aa-frames"><style>' + _FRAMES_CSS + (_strip_css(strips) if strips else "") + mocks
             + (_TABS_CSS if tabs else "") + (_GUIDE_CSS if guide else "")
             + (_REPLY_CSS if any("reply" in f for f in data["frames"]) else "")
             + '</style><figcaption>' + esc(data["title"]) + '</figcaption>']
    parts.append('<form class="aa-guide" autocomplete="off">' if guide else '<ol class="aa-frames-list">')
    for number, frame in enumerate(data["frames"]):
        kind = next(key for key in _FRAME_BODIES if key in frame)
        body = frame[kind]
        if kind == "diagram" and body["layout"] == "strip":
            inner = _strip_body_html(body)
        elif kind == "ui-mock":
            inner = _ui_mock_markup(body)
        else:
            inner = figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": body})
        mark = chr(0x2460 + number) + " " if data["numbered"] else ""
        note = f'<p class="aa-frames-note">{esc(frame["note"])}</p>' if "note" in frame else ""
        label = esc(frame["label"])
        if tabs:
            label = _tabs_html([{"label": f["label"], "active": f is frame} for f in data["frames"]])
        duration = f' ({frame["duration_ms"]} ms)' if "duration_ms" in frame else ""
        if "reply" in frame:
            note += f'<blockquote class="aa-reply">{esc(frame["reply"])}</blockquote>'
        if guide:
            checked = " checked" if number == 0 else ""
            parts.append(f'<label><input type="radio" name="step"{checked}> {mark}{label}</label>'
                         f'<section><div>{inner}</div><div><strong>{label}{duration}</strong>{note}</div></section>')
            continue
        parts.append('<li class="aa-frames-item"><figure><figcaption>' + mark + label + duration
                     + '</figcaption>' + inner + note + '</figure></li>')
    parts.append('</form>' if guide else '</ol>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)



# A still chat scene: a cast row and speech bubbles. The stage dims, darkens or
# grays the cast members who are not speaking; nothing moves.
_CHAT_STAGES = ("none", "dim_others", "darken_others", "gray_others")

_CHAT_CSS = """
.aa-chat{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-chat *{box-sizing:border-box}
.aa-chat>figcaption{font-weight:700}
.aa-chat>p{margin:.5rem 0 0}
.aa-chat-cast{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0;padding:0;list-style:none}
.aa-chat-cast li{min-width:0;padding:.25rem .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem;background:var(--ui-panel,transparent)}
.aa-chat[data-chat-stage="dim_others"] .aa-chat-other{opacity:.5}
.aa-chat[data-chat-stage="darken_others"] .aa-chat-other{filter:brightness(.5)}
.aa-chat[data-chat-stage="gray_others"] .aa-chat-other{filter:grayscale(1)}
.aa-chat-log{display:flex;flex-direction:column;gap:.5rem;margin:0;padding:0;list-style:none}
.aa-chat-msg{max-width:85%;min-width:0;padding:.5rem .75rem;border:1px solid var(--ui-border,#c9ced6);border-radius:1rem;line-height:1.5}
.aa-chat-left{align-self:flex-start;border-bottom-left-radius:.25rem;background:var(--ui-panel,transparent)}
.aa-chat-right{align-self:flex-end;border-bottom-right-radius:.25rem;background:color-mix(in srgb,#318ca8 14%,transparent)}
.aa-chat-name{display:block;font-size:.8em;font-weight:700}
"""


def _validate_chat_scene(spec):
    _figure_fields(spec, ("title", "cast", "messages"), ("caption", "stage", "speaker"))
    result = {"title": _flow_label(spec["title"], length=120),
              "stage": "none" if _strip_unset(spec, "stage") else _axis_choice(
                  spec["stage"], _CHAT_STAGES, "chat-scene stage")}
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    cast, ids = spec["cast"], set()
    if type(cast) is not list or not 1 <= len(cast) <= 8:
        raise ValueError("chat-scene needs 1..8 cast members")
    result["cast"] = []
    for raw in cast:
        _figure_fields(raw, ("id", "name"), ("icon",))
        person = {"id": _flow_label(raw["id"], length=40),
                  "name": _flow_label(raw["name"], length=40),
                  "icon": _flow_label(raw.get("icon", ""), required=False, length=16)}
        if person["id"] == "you" or person["id"] in ids:
            raise ValueError("chat-scene cast ids must be unique and not 'you'")
        ids.add(person["id"])
        result["cast"].append(person)
    if result["stage"] == "none":
        if not _strip_unset(spec, "speaker"):
            raise ValueError("chat-scene speaker requires a stage")
    else:
        if type(spec.get("speaker")) is not str or spec["speaker"] not in ids:
            raise ValueError("chat-scene stage needs a speaker from the cast")
        result["speaker"] = spec["speaker"]
    messages = spec["messages"]
    if type(messages) is not list or not 1 <= len(messages) <= 32:
        raise ValueError("chat-scene needs 1..32 messages")
    result["messages"] = []
    for raw in messages:
        _figure_fields(raw, ("who", "text"), ("side",))
        if type(raw["who"]) is not str or raw["who"] not in ids | {"you"}:
            raise ValueError("chat-scene message is from 'you' or a cast id")
        result["messages"].append({
            "who": raw["who"], "text": _flow_label(raw["text"]),
            "side": ("right" if raw["who"] == "you" else "left") if _strip_unset(raw, "side")
            else _axis_choice(raw["side"], ("left", "right"), "chat-scene side")})
    return result


def _chat_scene_html(spec):
    """Cast row plus left/right bubbles; the stage is a static CSS state."""
    data = _validate_chat_scene(spec)
    esc = html.escape
    people = {p["id"]: p for p in data["cast"]}
    speaker = data.get("speaker")

    def face(person):
        icon = f'<span aria-hidden="true">{esc(person["icon"])}</span> ' if person["icon"] else ""
        return icon + esc(person["name"])

    parts = [f'<figure class="aa-chat" data-chat-stage="{data["stage"]}"><style>' + _CHAT_CSS
             + '</style><figcaption>' + esc(data["title"]) + '</figcaption><ul class="aa-chat-cast" aria-label="登場人物">']
    for person in data["cast"]:
        if speaker is None:
            state = ""
        elif person["id"] == speaker:
            state = ' aria-current="true"'
        else:
            state = ' class="aa-chat-other"'
        parts.append(f'<li data-chat-cast="{esc(person["id"], quote=True)}"{state}>' + face(person) + '</li>')
    parts.append('</ul><ol class="aa-chat-log">')
    for message in data["messages"]:
        name = ("" if message["who"] == "you"
                else '<b class="aa-chat-name">' + face(people[message["who"]]) + '</b>')
        parts.append(f'<li class="aa-chat-msg aa-chat-{message["side"]}" data-chat-who="'
                     + esc(message["who"], quote=True) + '">' + name + esc(message["text"]) + '</li>')
    parts.append('</ol>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


def _validate_diagram_figure(spec):
    """Bound the existing DAG representation at the JSON/HTML figure boundary."""
    if type(spec) is dict and spec.get("layout") == "cards":
        return _validate_card_diagram(spec)
    if type(spec) is dict and spec.get("layout") == "strip":
        return _validate_strip_diagram(spec)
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
    if data["layout"] == "strip":
        return _strip_diagram_html(data)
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
    result, values, chars, glyphs = [], set(), set(), set()
    for raw in items:
        _figure_fields(raw, ("value", "char", "color"), ("label", "note", "glyph"))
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
        if not _strip_unset(raw, "glyph"):
            # A shown symbol such as ■ ○ ▲ ✓; char stays the ASCII input key.
            glyph = _flow_label(raw["glyph"], length=16)
            if len(_clusters(glyph)) > 2 or glyph in glyphs:
                raise ValueError("grid glyphs must be unique and 1 or 2 characters")
            glyphs.add(glyph)
            item["glyph"] = glyph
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
        chars = {item["value"]: item.get("glyph", item["char"]) for item in data["items"]}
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
            elif "glyph" in item:
                size = .6 if len(_clusters(item["glyph"])) == 1 else .4
                cells.append(f'<text data-grid-cell-glyph="{y},{x}" x="{left+step/2}" y="{top+.5}" '
                             f'font-size="{size:.5g}" fill="currentColor" text-anchor="middle" '
                             'dominant-baseline="central" aria-hidden="true" pointer-events="none">'
                             + esc(item["glyph"]) + '</text>')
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


# A sequence (ladder) diagram: actors as columns, numbered messages as rows.
# Lifelines are a static background; replies are dashed and lost messages end in ✕.
_SEQ_CSS = """
.aa-seq{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-seq *{box-sizing:border-box}
.aa-seq>figcaption{font-weight:700}
.aa-seq>p{margin:.5rem 0 0}
.aa-seq-grid{display:grid;gap:.35rem 0;min-width:0;margin-top:.5rem}
.aa-seq-actor{justify-self:center;max-width:100%;min-width:0;padding:.2rem .5rem;border:2px solid var(--aa-c);border-radius:.6rem;color:var(--aa-c);font-weight:700;font-size:.8em;text-align:center;background:linear-gradient(color-mix(in srgb,var(--aa-c) 10%,transparent),color-mix(in srgb,var(--aa-c) 10%,transparent)),var(--ui-bg,#fff)}
.aa-seq-phase{grid-column:1/-1;margin:.25rem 0 0;padding:.1rem .5rem;border-radius:.4rem;background:color-mix(in srgb,var(--ui-muted,#617083) 14%,var(--ui-bg,#fff));font-size:.75em;font-weight:700;text-align:center}
.aa-seq-msg{position:relative;min-width:0;margin-inline:calc(50% / var(--aa-span));text-align:center;font-size:.78em;line-height:1.3}
.aa-seq-msg b{display:inline-grid;place-items:center;min-width:1.3em;height:1.3em;margin-right:.25em;border-radius:50%;background:var(--aa-c);color:#fff;font-size:.9em}
.aa-seq-msg small{display:block;color:var(--ui-muted,currentColor)}
.aa-seq-msg i{display:block;height:0;margin-top:.15rem;border-bottom:2px solid var(--aa-c);position:relative}
.aa-seq-reply i{border-bottom-style:dashed}
.aa-seq-msg i::after{content:"";position:absolute;bottom:-5px;width:0;height:0;border:4px solid transparent}
.aa-seq-r i::after{right:-1px;border-left:7px solid var(--aa-c);border-right:0}
.aa-seq-l i::after{left:-1px;border-right:7px solid var(--aa-c);border-left:0}
.aa-seq-lost i::after{content:"✕"/"";border:0;bottom:-.65em;color:var(--aa-c);font-style:normal}
.aa-seq-lost.aa-seq-r i::after{right:-.2em}
.aa-seq-lost.aa-seq-l i::after{left:-.2em}
.aa-seq-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
"""


def _seq_flag(raw, key):
    if _strip_unset(raw, key):
        return False
    if type(raw[key]) is not bool:
        raise ValueError("sequence reply and lost must be booleans")
    return raw[key]


def _validate_sequence(spec):
    _figure_fields(spec, ("title", "actors", "messages"), ("caption", "phases"))
    result = {"title": _flow_label(spec["title"], length=120)}
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    actors, ids = spec["actors"], set()
    if type(actors) is not list or not 2 <= len(actors) <= 5:
        raise ValueError("sequence needs 2..5 actors")
    result["actors"] = []
    for raw in actors:
        _figure_fields(raw, ("id", "label"), ("tone", "icon"))
        actor = {"id": _flow_label(raw["id"], length=40),
                 "label": _flow_label(raw["label"], length=120),
                 "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                     raw["tone"], tuple(_BOARD_SOLID), "sequence tone"),
                 "icon": _flow_label(raw.get("icon", ""), required=False, length=16)}
        if actor["id"] in ids:
            raise ValueError("duplicate sequence actor id")
        ids.add(actor["id"])
        result["actors"].append(actor)
    messages = spec["messages"]
    if type(messages) is not list or not 1 <= len(messages) <= 24:
        raise ValueError("sequence needs 1..24 messages")
    result["messages"] = []
    for raw in messages:
        _figure_fields(raw, ("from", "to", "label"), ("note", "reply", "lost", "tone"))
        ends = (raw["from"], raw["to"])
        if any(type(end) is not str or end not in ids for end in ends):
            raise ValueError("sequence message endpoints must be actor ids")
        if ends[0] == ends[1]:
            raise ValueError("sequence message cannot go from an actor to itself")
        message = {"from": ends[0], "to": ends[1], "label": _flow_label(raw["label"], length=120),
                   "note": _flow_label(raw.get("note", ""), required=False, length=120),
                   "reply": _seq_flag(raw, "reply"), "lost": _seq_flag(raw, "lost"),
                   "tone": "info" if _strip_unset(raw, "tone") else _axis_choice(
                       raw["tone"], tuple(_BOARD_SOLID), "sequence tone")}
        result["messages"].append(message)
    phases, last = spec.get("phases", []), 0
    if type(phases) is not list or len(phases) > 8:
        raise ValueError("sequence allows at most 8 phases")
    result["phases"] = []
    for raw in phases:
        _figure_fields(raw, ("label", "from", "to"))
        first, end = raw["from"], raw["to"]
        if (type(first) is not int or type(end) is not int
                or not last < first <= end <= len(messages)):
            raise ValueError("sequence phases are ordered, nonoverlapping 1-based message ranges")
        last = end
        result["phases"].append({"label": _flow_label(raw["label"], length=120), "from": first, "to": end})
    return result


def _sequence_html(spec):
    """Static ladder: actor columns, numbered message rows and optional phase bands."""
    data = _validate_sequence(spec)
    esc = html.escape
    count = len(data["actors"])
    column = {a["id"]: i for i, a in enumerate(data["actors"])}
    names = {a["id"]: a["label"] for a in data["actors"]}
    lines = ",".join(f"linear-gradient(var(--ui-border,#c9ced6),var(--ui-border,#c9ced6)) "
                     f"calc({2 * i + 1} * 100% / {2 * count}) 0/1px 100% no-repeat" for i in range(count))
    parts = ['<figure class="aa-seq"><style>' + _SEQ_CSS + '</style><figcaption>' + esc(data["title"])
             + '</figcaption><div class="aa-seq-grid" role="group" aria-label="' + esc(data["title"], quote=True)
             + f'" style="grid-template-columns:repeat({count},minmax(0,1fr));background:{lines}">']
    for index, actor in enumerate(data["actors"]):
        icon = f'<span aria-hidden="true">{esc(actor["icon"])}</span> ' if actor["icon"] else ""
        parts.append(f'<div class="aa-seq-actor" style="--aa-c:{_BOARD_SOLID[actor["tone"]]};grid-column:{index + 1}">'
                     + icon + esc(actor["label"]) + '</div>')
    starts = {p["from"]: p for p in data["phases"]}
    for number, message in enumerate(data["messages"], 1):
        if number in starts:
            phase = starts[number]
            parts.append(f'<div class="aa-seq-phase">{esc(phase["label"])}（{phase["from"]}〜{phase["to"]}）</div>')
        source, target = column[message["from"]], column[message["to"]]
        low, span = min(source, target), abs(source - target) + 1
        classes = "aa-seq-msg aa-seq-" + ("r" if target > source else "l")
        classes += " aa-seq-reply" if message["reply"] else ""
        classes += " aa-seq-lost" if message["lost"] else ""
        route = names[message["from"]] + " → " + names[message["to"]] + ("（届かない）" if message["lost"] else "") + "："
        note = f'<small>{esc(message["note"])}</small>' if message["note"] else ""
        parts.append(f'<div class="{classes}" data-seq-message="{number}" style="grid-column:{low + 1}/span {span};'
                     f'--aa-span:{span};--aa-c:{_BOARD_SOLID[message["tone"]]}"><b>{number}</b>'
                     f'<span class="aa-seq-sr">{esc(route)}</span>{esc(message["label"])}{note}<i></i></div>')
    parts.append('</div>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# Octet and bit tables: rows of equal-width cells with optional column spans
# (for example the network and host parts of an address). Numbers use tabular figures.
_BITS_CSS = """
.aa-bits{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-bits *{box-sizing:border-box}
.aa-bits>figcaption{font-weight:700}
.aa-bits>p{margin:.5rem 0 0}
.aa-bits-wrap{container-type:inline-size;min-width:0;margin-top:.5rem}
.aa-bits-grid{display:grid;gap:.25rem;min-width:0}
.aa-bits-label{grid-column:1/-1;font-size:.75em;font-weight:700;color:var(--ui-muted,currentColor)}
.aa-bits-cell{min-width:0;padding:.3rem .1rem;border:2px solid var(--aa-c);border-radius:.45rem;background:color-mix(in srgb,var(--aa-c) 12%,transparent);text-align:center;font-weight:700;font-variant-numeric:tabular-nums;font-size:clamp(.6rem,4.5cqi,1rem)}
.aa-bits-span{min-width:0;padding:.25rem .4rem;border-radius:.45rem;background:var(--aa-c);color:#fff;text-align:center;font-size:.8em;font-weight:700}
"""


def _validate_bits(spec):
    _figure_fields(spec, ("title", "rows"), ("caption", "columns", "spans"))
    result = {"title": _flow_label(spec["title"], length=120)}
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    rows = spec["rows"]
    if type(rows) is not list or not 1 <= len(rows) <= 16:
        raise ValueError("bits needs 1..16 rows")
    first = rows[0].get("cells") if type(rows[0]) is dict else None
    columns = (len(first) if type(first) is list else 0) if _strip_unset(spec, "columns") else spec["columns"]
    if type(columns) is not int or not 1 <= columns <= 16:
        raise ValueError("bits columns must be 1..16")
    result["columns"], result["rows"] = columns, []
    for raw in rows:
        _figure_fields(raw, ("cells",), ("label",))
        cells = raw["cells"]
        if type(cells) is not list or len(cells) != columns:
            raise ValueError("every bits row needs exactly columns cells")
        row = {"label": _flow_label(raw.get("label", ""), required=False, length=120), "cells": []}
        for cell in cells:
            _figure_fields(cell, ("text",), ("tone",))
            row["cells"].append({"text": _flow_label(cell["text"], length=16),
                                 "tone": "neutral" if _strip_unset(cell, "tone") else _axis_choice(
                                     cell["tone"], tuple(_BOARD_SOLID), "bits tone")})
        result["rows"].append(row)
    spans, used = spec.get("spans", []), set()
    if type(spans) is not list or len(spans) > 16:
        raise ValueError("bits allows at most 16 spans")
    result["spans"] = []
    for raw in spans:
        _figure_fields(raw, ("from", "to", "label"), ("tone",))
        first, end = raw["from"], raw["to"]
        if type(first) is not int or type(end) is not int or not 1 <= first <= end <= columns:
            raise ValueError("bits span needs 1-based columns from <= to")
        covered = set(range(first, end + 1))
        if covered & used:
            raise ValueError("bits spans cannot overlap")
        used |= covered
        result["spans"].append({"from": first, "to": end, "label": _flow_label(raw["label"], length=120),
                                "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                                    raw["tone"], tuple(_BOARD_SOLID), "bits tone")})
    return result


def _bits_html(spec):
    """Equal-width cell rows plus span bars; the cells shrink with the figure width."""
    data = _validate_bits(spec)
    esc = html.escape
    parts = ['<figure class="aa-bits"><style>' + _BITS_CSS + '</style><figcaption>' + esc(data["title"])
             + '</figcaption><div class="aa-bits-wrap"><div class="aa-bits-grid" role="group" aria-label="'
             + esc(data["title"], quote=True) + f'" style="grid-template-columns:repeat({data["columns"]},minmax(0,1fr))">']
    for row in data["rows"]:
        if row["label"]:
            parts.append('<div class="aa-bits-label">' + esc(row["label"]) + '</div>')
        parts.extend(f'<div class="aa-bits-cell" style="--aa-c:{_BOARD_SOLID[cell["tone"]]}">{esc(cell["text"])}</div>'
                     for cell in row["cells"])
    for span in data["spans"]:
        parts.append(f'<div class="aa-bits-span" style="--aa-c:{_BOARD_SOLID[span["tone"]]};'
                     f'grid-column:{span["from"]}/{span["to"] + 1}">{esc(span["label"])}</div>')
    parts.append('</div></div>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# An icon array: one glyph repeated total times, the first lit ones at full
# strength and the rest faint. It is one image to assistive technology.
_ICONS_CSS = """
.aa-icons{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-icons *{box-sizing:border-box}
.aa-icons>figcaption{font-weight:700}
.aa-icons>p{margin:.4rem 0 0}
.aa-icons-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(1.35rem,1fr));gap:.1rem;min-width:0;margin-top:.5rem;font-size:1.05rem;line-height:1.3;text-align:center}
.aa-icons-grid span[data-icons-off]{opacity:.18}
.aa-icons>.aa-icons-count{font-weight:800;font-size:1.2em}
"""


def _validate_icon_array(spec):
    _figure_fields(spec, ("title", "icon", "total"), ("lit", "label", "caption"))
    result = {"title": _flow_label(spec["title"], length=120),
              "icon": _flow_label(spec["icon"], length=16)}
    if len(_clusters(result["icon"])) > 2:
        raise ValueError("icon-array icon must be 1 or 2 characters")
    total = spec["total"]
    if type(total) is not int or not 1 <= total <= 200:
        raise ValueError("icon-array total must be an integer in 1..200")
    lit = total if _strip_unset(spec, "lit") else spec["lit"]
    if type(lit) is not int or not 0 <= lit <= total:
        raise ValueError("icon-array lit must be an integer in 0..total")
    result.update(total=total, lit=lit,
                  label=_flow_label(spec.get("label", ""), required=False, length=120))
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _icon_array_html(spec):
    """Repeated glyphs in an auto-filling grid; unlit ones are faint, never animated."""
    data = _validate_icon_array(spec)
    esc = html.escape
    icon = esc(data["icon"])
    name = data["title"] + "：" + (data["label"] + "（" if data["label"] else "") + f'{data["lit"]}/{data["total"]}' + (
        "）" if data["label"] else "")
    cells = "".join(f'<span aria-hidden="true"{" data-icons-off" if index >= data["lit"] else ""}>{icon}</span>'
                    for index in range(data["total"]))
    parts = ['<figure class="aa-icons"><style>' + _ICONS_CSS + '</style><figcaption>' + esc(data["title"])
             + '</figcaption><div class="aa-icons-grid" role="img" aria-label="' + esc(name, quote=True) + '">'
             + cells + '</div>']
    if data["label"]:
        parts.append('<p class="aa-icons-count">' + esc(data["label"]) + '</p>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# A two-sided comparison: each side has a label, an optional body (one existing
# figure or a short text) and an optional verdict pill. Side by side when wide.
_COMPARE_BODIES = ("diagram", "grid", "checklist", "sequence", "icon-array", "bits")

_COMPARE_CSS = """
.aa-compare{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-compare *{box-sizing:border-box}
.aa-compare>figcaption{font-weight:700}
.aa-compare>p{margin:.5rem 0 0}
.aa-compare-grid{display:grid;gap:.6rem;grid-template-columns:repeat(auto-fit,minmax(min(100%,11rem),1fr));min-width:0;margin-top:.5rem}
.aa-compare-side{display:flex;flex-direction:column;align-items:flex-start;gap:.3rem;min-width:0;padding:.5rem;border:2px solid var(--aa-c);border-radius:.7rem}
.aa-compare-side>*{max-width:100%}
.aa-compare-label{color:var(--aa-c);font-size:.9em}
.aa-compare-side>.aa-compare-body,.aa-compare-side>.aa-strip-box{align-self:stretch;min-width:0}
.aa-compare-body>figure{margin:0!important}
.aa-compare-body[data-compare-same-title]>figure>figcaption{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.aa-compare-text{margin:0}
.aa-compare-verdict{padding:0 .6em;border-radius:999px;background:var(--aa-c);color:#fff;font-size:.78em;font-weight:700}
"""


def _validate_compare(spec):
    _figure_fields(spec, ("title", "sides"), ("caption",))
    result = {"title": _flow_label(spec["title"], length=120)}
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    sides = spec["sides"]
    if type(sides) is not list or len(sides) != 2:
        raise ValueError("compare needs exactly 2 sides")
    result["sides"] = []
    for raw in sides:
        _figure_fields(raw, ("label",), ("tone", "verdict", "body"))
        side = {"label": _flow_label(raw["label"], length=120),
                "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                    raw["tone"], tuple(_BOARD_SOLID), "compare tone"),
                "verdict": _flow_label(raw.get("verdict", ""), required=False, length=120)}
        if "body" in raw:
            body = raw["body"]
            if type(body) is not dict or len(body) != 1:
                raise ValueError("compare body needs exactly one of text, " + ", ".join(_COMPARE_BODIES))
            (kind, value), = body.items()
            if kind == "text":
                side["body"] = {"text": _flow_label(value, length=400)}
            elif kind in _COMPARE_BODIES and type(value) is dict:
                figure = validate_figure({"schema": FIGURE_SCHEMA, "kind": kind,
                                          "data": {"title": side["label"], **value}})
                side["body"] = {kind: figure["data"]}
            else:
                raise ValueError("compare body needs exactly one of text, " + ", ".join(_COMPARE_BODIES))
        result["sides"].append(side)
    return result


def _compare_html(spec):
    """Two bordered sides that stack below two 11rem tracks; CSS stays in the figure."""
    data = _validate_compare(spec)
    esc = html.escape
    strips = [s["body"]["diagram"] for s in data["sides"]
              if "diagram" in s.get("body", {}) and s["body"]["diagram"]["layout"] == "strip"]
    parts = ['<figure class="aa-compare"><style>' + _COMPARE_CSS + (_strip_css(strips) if strips else "")
             + '</style><figcaption>' + esc(data["title"]) + '</figcaption><div class="aa-compare-grid">']
    for side in data["sides"]:
        parts.append(f'<div class="aa-compare-side" style="--aa-c:{_BOARD_SOLID[side["tone"]]}">'
                     f'<strong class="aa-compare-label">{esc(side["label"])}</strong>')
        body = side.get("body")
        if body and "text" in body:
            parts.append('<p class="aa-compare-text">' + esc(body["text"]) + '</p>')
        elif body:
            (kind, value), = body.items()
            if kind == "diagram" and value["layout"] == "strip":
                parts.append(_strip_body_html(value))
            else:
                # A body titled like its side keeps the title for screen readers only.
                same = " data-compare-same-title" if value["title"] == side["label"] else ""
                parts.append(f'<div class="aa-compare-body"{same}>'
                             + figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": value}) + '</div>')
        if side["verdict"]:
            parts.append('<span class="aa-compare-verdict">' + esc(side["verdict"]) + '</span>')
        parts.append('</div>')
    parts.append('</div>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# A tree: nested nodes with an optional tag pill, tone, note and icon. Branches
# are CSS borders, so the text still reads as a nested list without styles.
_TREE_CSS = """
.aa-tree{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-tree *{box-sizing:border-box}
.aa-tree>figcaption{font-weight:700}
.aa-tree>p{margin:.5rem 0 0}
.aa-tree ul{margin:0;padding:0;list-style:none}
.aa-tree>ul{margin-top:.5rem}
.aa-tree li{position:relative;min-width:0}
.aa-tree li li{padding-left:1.1rem}
.aa-tree li li::before{content:"";position:absolute;left:.35rem;top:0;width:.6rem;height:.95em;border-left:2px solid var(--ui-border,#c9ced6);border-bottom:2px solid var(--ui-border,#c9ced6);border-bottom-left-radius:.3rem}
.aa-tree li li:not(:last-child)::after{content:"";position:absolute;left:.35rem;top:0;bottom:0;border-left:2px solid var(--ui-border,#c9ced6)}
.aa-tree-row{display:flex;flex-wrap:wrap;align-items:baseline;gap:.1rem .4rem;min-width:0;padding:.12rem 0;line-height:1.45}
.aa-tree-row>*{min-width:0}
.aa-tree-tag{padding:0 .5em;border:1px solid var(--aa-c);border-radius:999px;color:var(--aa-c);background:color-mix(in srgb,var(--aa-c) 12%,transparent);font-size:.78em;font-weight:700}
.aa-tree-label{font-weight:600}
.aa-tree-note{color:var(--ui-muted,currentColor);font-size:.8em}
"""


_TREE_LAYOUTS = ("list", "branches")

# branches: the title is the hub, each top node a coloured category on one trunk, its children icon chips in a row.
_TREE_BRANCHES_CSS = """
.aa-tree-branches>ul{display:grid;gap:.6rem;margin-top:.75rem;padding-left:1.1rem;border-left:3px solid var(--ui-border,#c9ced6)}
.aa-tree-branches>ul>li{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .6rem}
.aa-tree-branches>ul>li::before{content:"";position:absolute;left:-1.1rem;top:1.05em;width:.9rem;border-top:3px solid var(--ui-border,#c9ced6)}
.aa-tree-branches>ul>li>.aa-tree-row{flex:none;padding:.15rem .75rem;border:2px solid var(--aa-c,#617083);border-radius:999px;background:color-mix(in srgb,var(--aa-c,#617083) 16%,transparent)}
.aa-tree-branches>ul>li>ul{display:flex;flex:1 1 14rem;flex-wrap:wrap;gap:.4rem}
.aa-tree-branches>ul>li>ul>li{padding-left:0;min-width:4.5rem;max-width:9rem;text-align:center}
.aa-tree-branches>ul>li>ul>li::before,.aa-tree-branches>ul>li>ul>li::after{content:none}
.aa-tree-branches>ul>li>ul>li>.aa-tree-row{display:grid;justify-items:center;gap:.1rem;padding:.3rem .45rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem}
.aa-tree-branches>ul>li>ul>li>.aa-tree-row>.aa-tree-icon{font-size:1.6em;line-height:1.2}
.aa-tree-branches>ul>li>ul>li>.aa-tree-row>.aa-tree-label{font-weight:500;font-size:.85em}
.aa-tree-branches>ul>li>ul>li>ul{text-align:start;font-size:.8em}
"""


def _tree_nodes(raw_nodes, depth, count, loose_top_tone=False):
    if depth > 6:
        raise ValueError("tree allows at most 6 levels")
    if type(raw_nodes) is not list or not raw_nodes:
        raise ValueError("tree nodes must be a non-empty list")
    nodes = []
    for raw in raw_nodes:
        _figure_fields(raw, ("label",), ("tag", "tone", "note", "icon", "children"))
        count[0] += 1
        if count[0] > 128:
            raise ValueError("tree allows at most 128 nodes")
        node = {"label": _flow_label(raw["label"], length=120)}
        if not _strip_unset(raw, "tag"):
            node["tag"] = _flow_label(raw["tag"], length=40)
        if not _strip_unset(raw, "tone"):
            if "tag" not in node and not (loose_top_tone and depth == 1):
                raise ValueError("tree tone needs a tag")
            node["tone"] = _axis_choice(raw["tone"], tuple(_BOARD_SOLID), "tree tone")
        if not _strip_unset(raw, "note"):
            node["note"] = _flow_label(raw["note"])
        if not _strip_unset(raw, "icon"):
            node["icon"] = _flow_label(raw["icon"], length=16)
            if len(_clusters(node["icon"])) > 2:
                raise ValueError("tree icon must be 1 or 2 characters")
        if raw.get("children", "") not in ("", []):
            node["children"] = _tree_nodes(raw["children"], depth + 1, count)
        nodes.append(node)
    return nodes


def _validate_tree(spec):
    _figure_fields(spec, ("title", "nodes"), ("caption", "layout"))
    layout = "list" if _strip_unset(spec, "layout") else _axis_choice(spec["layout"], _TREE_LAYOUTS, "tree layout")
    result = {"title": _flow_label(spec["title"], length=120),
              "nodes": _tree_nodes(spec["nodes"], 1, [0], loose_top_tone=layout == "branches")}
    if layout != "list":
        result["layout"] = layout
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _tree_items_html(nodes, top=False):
    esc = html.escape
    out = []
    for node in nodes:
        toned = top and "tone" in node and "tag" not in node     # a branches category coloured without a pill
        row = []
        if "icon" in node:
            row.append('<span class="aa-tree-icon" aria-hidden="true">' + esc(node["icon"]) + '</span>')
        if "tag" in node:
            row.append(f'<span class="aa-tree-tag" style="--aa-c:{_BOARD_SOLID[node.get("tone", "neutral")]}">'
                       + esc(node["tag"]) + '</span>')
        row.append('<span class="aa-tree-label">' + esc(node["label"]) + '</span>')
        if "note" in node:
            row.append('<small class="aa-tree-note">' + esc(node["note"]) + '</small>')
        kids = node.get("children")
        out.append(('<li style="--aa-c:' + _BOARD_SOLID[node["tone"]] + '">' if toned else '<li>')
                   + '<span class="aa-tree-row">' + " ".join(row) + '</span>'
                   + ('<ul role="list">' + _tree_items_html(kids) + '</ul>' if kids else '') + '</li>')
    return "".join(out)


def _tree_html(spec):
    """Nested lists with CSS branch lines; every node is shown, nothing folds or moves."""
    data = _validate_tree(spec)
    esc = html.escape
    branches = data.get("layout") == "branches"
    parts = ['<figure class="aa-tree' + (' aa-tree-branches' if branches else '') + '"><style>' + _TREE_CSS
             + (_TREE_BRANCHES_CSS if branches else '') + '</style><figcaption>' + esc(data["title"])
             + '</figcaption><ul role="list" aria-label="' + esc(data["title"], quote=True) + '">'
             + _tree_items_html(data["nodes"], top=branches) + '</ul>']
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# A prompt block: numbered instructions to paste into an agent, shown as text.
# No copy button and no script; user-select:all selects the block in one tap.
_PROMPT_CSS = """
.aa-prompt{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-prompt *{box-sizing:border-box}
.aa-prompt>figcaption{font-weight:700}
.aa-prompt>p{margin:.5rem 0 0}
.aa-prompt-body{margin-top:.5rem;padding:.6rem .75rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem;background:var(--ui-panel,transparent);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.88em;line-height:1.55;white-space:pre-wrap;-webkit-user-select:all;user-select:all}
.aa-prompt-body ol{margin:0;padding-left:1.6em}
.aa-prompt-body li+li{margin-top:.2rem}
.aa-prompt-guard{margin:.5rem 0 0;padding-left:.5rem;border-left:3px solid #b87c2d;font-weight:700}
"""


def _validate_prompt(spec):
    _figure_fields(spec, ("title", "steps"), ("target", "guard", "caption"))
    result = {"title": _flow_label(spec["title"], length=120)}
    if not _strip_unset(spec, "target"):
        result["target"] = _flow_label(spec["target"], length=120)
    steps = spec["steps"]
    if type(steps) is not list or not 1 <= len(steps) <= 12:
        raise ValueError("prompt needs 1..12 steps")
    result["steps"] = [_flow_label(step, length=400) for step in steps]
    if not _strip_unset(spec, "guard"):
        result["guard"] = _flow_label(spec["guard"], length=400)
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


# text-art: the plain-text generators (banner, box, table, shapes, JSON tree, branch) as a figure. "art" names the
# generator and the other fields are its own arguments; the generator stays the owner of the drawing.
_TEXT_ART = {"banner": (lambda **a: banner(**a), ("text",), ("char", "spacing", "fallback")),
             "box": (lambda **a: generate_box(**a), ("text",), ("padding", "style", "align", "box_title", "width", "shadow")),
             "table": (lambda **a: render_table(**a), ("rows",), ("headers", "style", "align", "padding")),
             "square": (lambda **a: generate_square(**a), ("size",), ("char",)),
             "triangle": (lambda **a: generate_triangle(**a), ("height",), ("char",)),
             "diamond": (lambda **a: generate_diamond(**a), ("half_height",), ("char",)),
             "json-tree": (lambda **a: json_tree(**a), ("source",), ("charset",)),
             "branch": (lambda **a: branch(**a), ("root", "branches"), ("target", "charset"))}
_TEXT_ART_MAX = (200, 16000)                           # lines, characters: a figure, not a file


def _text_art_lines(data):
    """The generator's own text for already checked fields (the box's title is box_title: title is the figure's)."""
    draw = _TEXT_ART[data["art"]][0]
    args = {("title" if key == "box_title" else key): value for key, value in data.items()
            if key not in ("art", "title", "caption")}
    return draw(**args).split("\n")


def _validate_text_art(spec):
    art = _axis_choice(spec.get("art") if type(spec) is dict else None, tuple(_TEXT_ART), "text-art art")
    _, required, optional = _TEXT_ART[art]
    _figure_fields(spec, ("art", *required), ("title", "caption", *optional))
    result = {"art": art}
    for key in ("title", "caption"):
        if key in spec:
            result[key] = _flow_label(spec[key], required=False, length=120 if key == "title" else 200)
    for key in (*required, *optional):
        if key not in spec:
            continue
        value = spec[key]
        if key in ("size", "height", "half_height", "spacing", "padding", "width"):
            if type(value) is not int or not 0 <= value <= 80:
                raise ValueError(f"text-art {key} must be an integer 0..80")
        elif key == "shadow":
            if type(value) is not bool:
                raise ValueError("text-art shadow must be true or false")
        elif key in ("rows", "headers", "branches", "align") and type(value) is list:
            if len(value) > 64 or any(type(row) is list and len(row) > 16 for row in value):
                raise ValueError(f"text-art {key} is too long")
        elif type(value) is not str or len(value) > 4000:
            raise ValueError(f"text-art {key} must be text of at most 4000 characters")
        result[key] = value
    try:
        lines = _text_art_lines(result)
    except (TypeError, KeyError, IndexError) as exc:
        raise ValueError("invalid text-art arguments") from exc
    if len(lines) > _TEXT_ART_MAX[0] or sum(map(len, lines)) > _TEXT_ART_MAX[1]:
        raise ValueError("text-art output exceeds 200 lines or 16000 characters")
    return result


def _text_art_html(spec):
    """The generator's text, literal, in one preformatted block that scrolls sideways within the page."""
    data = _validate_text_art(spec)
    esc = html.escape
    return ('<figure class="aa-text-art" style="min-width:0;max-width:100%;margin:1rem 0">'
            + ('<figcaption style="font-weight:700">' + esc(data["title"]) + '</figcaption>' if data.get("title") else "")
            + '<pre style="overflow-x:auto;line-height:1.2;margin:.5rem 0">' + esc("\n".join(_text_art_lines(data))) + '</pre>'
            + ('<p>' + esc(data["caption"]) + '</p>' if data.get("caption") else "") + '</figure>')


def _text_art_text(data, literal, styled):
    return (([literal(data["title"])] if data.get("title") else []) + [literal(line) for line in _text_art_lines(data)]
            + ([literal(data["caption"])] if data.get("caption") else []))


def _prompt_html(spec):
    """The instructions as literal text in one selectable block; the figure never runs them."""
    data = _validate_prompt(spec)
    esc = html.escape
    target = "（対象: " + esc(data["target"]) + "）" if "target" in data else ""
    parts = ['<figure class="aa-prompt"><style>' + _PROMPT_CSS + '</style><figcaption>' + esc(data["title"])
             + target + '</figcaption><div class="aa-prompt-body"><ol>'
             + "".join('<li>' + esc(step) + '</li>' for step in data["steps"]) + '</ol>']
    if "guard" in data:
        parts.append('<p class="aa-prompt-guard">' + esc(data["guard"]) + '</p>')
    parts.append('</div>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# A terminal frame: a fixed dark window (title bar, command, one figure, a log,
# a status line and a legend). Times are data; nothing ticks, types or blinks.
_TERM_BODIES = ("diagram", "tree", "sequence", "checklist")
_TERM_TONES = {"neutral": "#9aa4b5", "accent": "#c3a6f0", "info": "#6cc4e0",
               "success": "#5fd19b", "warning": "#e6b45c", "danger": "#f07a7a"}
_TERM_FG, _TERM_BG = "#d6dbe6", "#0f1420"
# The shared tones are tuned for light pages; inside the dark window each one is
# swapped for its light twin so the figure keeps its contrast.
_TERM_REMAP = (("#617083", "neutral"), ("#318ca8", "info"), ("#27865e", "success"), ("#b87c2d", "warning"),
               ("#c44747", "danger"), ("#228466", "success"), ("#b17b2b", "warning"), ("#777", "neutral"),
               ("#607ea7", "info"))

_TERM_CSS = """
.aa-term{--ui-bg:#0f1420;--ui-fg:#d6dbe6;--ui-muted:#9aa4b5;--ui-border:#3a4456;--ui-panel:#161c2b;--ui-accent:#c3a6f0;min-width:0;max-width:100%;margin:1rem 0;overflow:hidden;overflow-wrap:anywhere;border:1px solid #3a4456;border-radius:.7rem;background:#0f1420;color:#d6dbe6;color-scheme:dark}
.aa-term *{box-sizing:border-box}
.aa-term-bar{display:flex;align-items:center;gap:.6rem;min-width:0;padding:.35rem .7rem;background:#1b2232;color:#9aa4b5;font-size:.8em;font-weight:700}
.aa-term-dots{display:flex;flex:none;gap:.3rem}
.aa-term-dots i{width:.65rem;height:.65rem;border-radius:50%;background:#f07a7a}
.aa-term-dots i+i{background:#e6b45c}
.aa-term-dots i+i+i{background:#5fd19b}
.aa-term-screen{container-type:inline-size;display:grid;gap:.6rem;min-width:0;padding:.7rem;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.85em;line-height:1.5}
.aa-term-screen>*{min-width:0;margin:0}
.aa-term-cmd::before{content:"$ "/"";color:#5fd19b;font-weight:700}
.aa-term-figure>figure{margin:0!important}
.aa-term-figure>figure>figcaption{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.aa-term-screen a{color:#6cc4e0}
.aa-term-log{display:grid;grid-template-columns:max-content max-content minmax(0,1fr);gap:.1rem .6rem;padding:0;list-style:none}
.aa-term-log li{display:grid;grid-column:1/-1;grid-template-columns:subgrid}
.aa-term-log time{color:#9aa4b5}
.aa-term-log b{color:var(--aa-c)}
.aa-term-screen .aa-seq-msg b{color:#0f1420}
.aa-term-status,.aa-term-legend{display:flex;flex-wrap:wrap;gap:.2rem .9rem;padding:.35rem 0 0;border-top:1px solid #3a4456;list-style:none;font-size:.9em}
.aa-term-status b,.aa-term-legend span{color:var(--aa-c)}
.aa-term-legend span{margin-right:.3em}
.aa-term-note{color:#9aa4b5;font-size:.9em}
@container (max-width:24rem){.aa-term-log{grid-template-columns:max-content minmax(0,1fr)}.aa-term-log span{grid-column:2}}
""" + "".join(f'.aa-term-screen [style*="--aa-c:{old}"]{{--aa-c:{_TERM_TONES[new]}!important}}\n'
              f'.aa-term-screen [style*="color:{old}"]{{color:{_TERM_TONES[new]}!important}}\n'
              for old, new in _TERM_REMAP)


# Only a window whose body is a checklist carries this rule, so other windows keep their bytes:
# the checklist marks bring a white chip, which is cleared here so the remapped tone shows.
_TERM_CHECKLIST_CSS = '.aa-term-screen .ascii-artist-checklist [data-state]>span[aria-label]{background:transparent!important}'
# Only a window with frames carries these rules, so a window without them keeps its bytes.
_TERM_FRAMES_CSS = """
.aa-term-frames{display:flex;min-width:0;margin:0;padding:0;list-style:none;overflow-x:auto;scroll-snap-type:x mandatory;overscroll-behavior-x:contain}
.aa-term-frames:focus-visible{outline:2px solid #6cc4e0;outline-offset:1px}
.aa-term-frames>li{flex:0 0 100%;min-width:0;scroll-snap-align:start}
.aa-term-frames>li>b{display:inline-block;padding:0 .5em;border-radius:.3rem;background:#d6dbe6;color:#0f1420;font-weight:400;font-size:.9em}
.aa-term-frames>li>pre{margin:.25rem 0 0;overflow-x:auto;font:inherit;white-space:pre}
"""


def _term_tone(raw, name):
    return "neutral" if _strip_unset(raw, "tone") else _axis_choice(raw["tone"], tuple(_TERM_TONES), name)


def _terminal_frames(raw_frames):
    """Screens stepped by hand: 1..64 of {label, lines}, labels distinct."""
    if type(raw_frames) is not list or not 1 <= len(raw_frames) <= 64:
        raise ValueError("terminal frames need 1..64 screens")
    frames, labels = [], set()
    for raw in raw_frames:
        _figure_fields(raw, ("label", "lines"))
        label, lines = _flow_label(raw["label"], length=40), raw["lines"]
        if label in labels:
            raise ValueError("duplicate terminal frame label")
        labels.add(label)
        if type(lines) is not list or len(lines) > 200:
            raise ValueError("a terminal frame allows at most 200 lines")
        frames.append({"label": label, "lines": [_terminal_frame_line(line) for line in lines]})
    return frames


def _terminal_frame_line(raw):
    """A screen line: plain text, or {text, tone?, strong?} to colour and emphasise it. A tab becomes spaces (8
    columns), so the HTML screen and the terminal text show the same line."""
    if isinstance(raw, str):
        return _flow_label(raw.expandtabs(8), required=False, length=400)
    _figure_fields(raw, ("text",), ("tone", "strong"))
    line = {"text": _flow_label(raw["text"].expandtabs(8) if isinstance(raw["text"], str) else raw["text"],
                                required=False, length=400)}
    if not _strip_unset(raw, "tone"):
        line["tone"] = _term_tone(raw, "terminal line tone")
    if not _strip_unset(raw, "strong"):
        if type(raw["strong"]) is not bool:
            raise ValueError("terminal line strong must be a boolean")
        if raw["strong"]:
            line["strong"] = True
    return line


def _terminal_line_html(line):
    if isinstance(line, str):
        return html.escape(line)
    text = html.escape(line["text"])
    text = f"<strong>{text}</strong>" if line.get("strong") else text
    return f'<span style="color:{_TERM_TONES[line["tone"]]}">{text}</span>' if "tone" in line else text


def _validate_terminal(spec):
    _figure_fields(spec, ("title",), ("command", "body", "frames", "log", "status", "legend", "caption", "tabs"))
    result = {"title": _flow_label(spec["title"], length=120)}
    if "tabs" in spec:
        result["tabs"] = _validate_tabs(spec["tabs"], "terminal")
    if not _strip_unset(spec, "command"):
        result["command"] = _flow_label(spec["command"])
    if "frames" in spec:
        if "body" in spec:
            raise ValueError("terminal takes a body or frames, not both")
        result["frames"] = _terminal_frames(spec["frames"])
    if "body" in spec:
        body = spec["body"]
        if type(body) is not dict or len(body) != 1 or next(iter(body)) not in _TERM_BODIES \
                or type(next(iter(body.values()))) is not dict:
            raise ValueError("terminal body needs exactly one of " + ", ".join(_TERM_BODIES))
        (kind, value), = body.items()
        if kind == "diagram" and value.get("layout") != "strip":
            raise ValueError("terminal diagram body must be a strip")
        figure = validate_figure({"schema": FIGURE_SCHEMA, "kind": kind,
                                  "data": {"title": result["title"], **value}})
        result["body"] = {kind: figure["data"]}
    log = spec.get("log", [])
    if type(log) is not list or len(log) > 40:
        raise ValueError("terminal log allows at most 40 lines")
    result["log"] = []
    for raw in log:
        _figure_fields(raw, ("time", "actor", "text"), ("tone",))
        result["log"].append({"time": _flow_label(raw["time"], length=16),
                              "actor": _flow_label(raw["actor"], length=24),
                              "text": _flow_label(raw["text"]),
                              "tone": _term_tone(raw, "terminal log tone")})
    status = spec.get("status", [])
    if type(status) is not list or len(status) > 8:
        raise ValueError("terminal status allows at most 8 entries")
    result["status"] = []
    for raw in status:
        _figure_fields(raw, ("key", "value"), ("tone",))
        result["status"].append({"key": _flow_label(raw["key"], length=40),
                                 "value": _flow_label(raw["value"], length=40),
                                 "tone": _term_tone(raw, "terminal status tone")})
    legend, keys = spec.get("legend", []), set()
    if type(legend) is not list or len(legend) > 8:
        raise ValueError("terminal legend allows at most 8 entries")
    result["legend"] = []
    for raw in legend:
        _figure_fields(raw, ("key", "label", "tone", "mark"))
        entry = {"key": _flow_label(raw["key"], length=40),
                 "label": _flow_label(raw["label"], length=120),
                 "tone": _axis_choice(raw["tone"], tuple(_TERM_TONES), "terminal legend tone"),
                 "mark": _flow_label(raw["mark"], length=16)}
        if len(_clusters(entry["mark"])) > 2:
            raise ValueError("terminal legend mark must be 1 or 2 characters")
        if entry["key"] in keys:
            raise ValueError("duplicate terminal legend key")
        keys.add(entry["key"])
        result["legend"].append(entry)
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _terminal_html(spec):
    """A dark window with fixed colours, whatever the page theme; CSS stays in the figure."""
    data = _validate_terminal(spec)
    esc = html.escape
    tone = lambda name: f' style="--aa-c:{_TERM_TONES[name]}"'
    body = data.get("body", {})
    strip = body.get("diagram")
    tabs = data.get("tabs")
    parts = ['<figure class="aa-term"><style>' + _TERM_CSS + (_TERM_FRAMES_CSS if "frames" in data else "")
             + (_TERM_CHECKLIST_CSS if "checklist" in body else "")
             + (_strip_css([strip]) if strip else "")
             + (_TABS_CSS if tabs else "")
             + '</style><figcaption class="aa-term-bar"><span class="aa-term-dots" aria-hidden="true">'
             '<i></i><i></i><i></i></span>' + esc(data["title"]) + (_tabs_html(tabs) if tabs else "")
             + '</figcaption><div class="aa-term-screen">']
    if "command" in data:
        parts.append('<p class="aa-term-cmd"><code>' + esc(data["command"]) + '</code></p>')
    if "frames" in data:
        # 🎚️ One scroll strip steps the screens: each screen is a full-width card that scroll-snap stops on,
        # so a swipe, a trackpad or the arrow keys move through them with no buttons and no script.
        parts.append(f'<ol class="aa-term-frames" tabindex="0" aria-label="{esc(data["title"], quote=True)}">')
        for number, frame in enumerate(data["frames"], 1):
            parts.append(f'<li><b>{esc(frame["label"])} {number}/{len(data["frames"])}</b>'
                         f'<pre aria-label="{esc(frame["label"], quote=True)}">'
                         + "\n".join(map(_terminal_line_html, frame["lines"])) + '</pre></li>')
        parts.append('</ol>')
    if strip:
        parts.append(_strip_body_html(strip))
    elif body:
        (kind, value), = body.items()
        parts.append('<div class="aa-term-figure">'
                     + figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": value}) + '</div>')
    if data["log"]:
        parts.append('<ol class="aa-term-log" aria-label="ログ">' + "".join(
            f'<li><time>{esc(x["time"])}</time><b{tone(x["tone"])}>{esc(x["actor"])}</b>'
            f'<span>{esc(x["text"])}</span></li>' for x in data["log"]) + '</ol>')
    if data["status"]:
        parts.append('<ul class="aa-term-status" aria-label="状態">' + "".join(
            f'<li>{esc(x["key"])} <b{tone(x["tone"])}>{esc(x["value"])}</b></li>' for x in data["status"]) + '</ul>')
    if data["legend"]:
        parts.append('<ul class="aa-term-legend" aria-label="凡例">' + "".join(
            f'<li><span aria-hidden="true"{tone(x["tone"])}>{esc(x["mark"])}</span>{esc(x["label"])}</li>'
            for x in data["legend"]) + '</ul>')
    if data.get("caption"):
        parts.append('<p class="aa-term-note">' + esc(data["caption"]) + '</p>')
    parts.append('</div></figure>')
    return "".join(parts)


# An algorithm frame: numbered pseudocode lines with an indent of 0..4 levels, an
# optional input and output line and statically highlighted lines (mark hot).
_ALGO_MARKS = ("", "hot")

_ALGO_CSS = """
.aa-algo{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-algo *{box-sizing:border-box}
.aa-algo>figcaption{font-weight:700}
.aa-algo>p{margin:.5rem 0 0}
.aa-algo-box{margin-top:.5rem;padding:.4rem .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem;background:var(--ui-panel,transparent);font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.88em;line-height:1.55}
.aa-algo-io{margin:0;padding:.1rem 0;color:var(--ui-muted,currentColor)}
.aa-algo-io b{margin-right:.4em;color:inherit}
.aa-algo-lines{margin:.2rem 0 0;padding:.25rem 0 0;border-top:1px solid var(--ui-border,#c9ced6);list-style:none;counter-reset:aa-algo}
.aa-algo-lines li{display:grid;grid-template-columns:2.2em minmax(0,1fr);counter-increment:aa-algo;padding:.05rem 0;border-left:3px solid transparent}
.aa-algo-lines li::before{content:counter(aa-algo)/"";color:var(--ui-muted,currentColor);text-align:right;padding-right:.6em}
.aa-algo-lines li>span{min-width:0;padding-left:calc(var(--i)*1.4em);white-space:pre-wrap}
.aa-algo-lines li[data-algo-hot]{border-left-color:#b87c2d;background:color-mix(in srgb,#b87c2d 18%,transparent);font-weight:700}
.aa-algo-lines mark{background:none;color:inherit}
"""


def _validate_algorithm(spec):
    _figure_fields(spec, ("title", "lines"), ("input", "output", "caption"))
    result = {"title": _flow_label(spec["title"], length=120)}
    for key in ("input", "output"):
        if not _strip_unset(spec, key):
            result[key] = _flow_label(spec[key])
    lines = spec["lines"]
    if type(lines) is not list or not 1 <= len(lines) <= 40:
        raise ValueError("algorithm needs 1..40 lines")
    result["lines"] = []
    for raw in lines:
        _figure_fields(raw, ("text",), ("indent", "mark"))
        indent = 0 if _strip_unset(raw, "indent") else raw["indent"]
        if type(indent) is not int or not 0 <= indent <= 4:
            raise ValueError("algorithm indent must be an integer in 0..4")
        mark = "" if _strip_unset(raw, "mark") else _axis_choice(raw["mark"], _ALGO_MARKS, "algorithm mark")
        result["lines"].append({"indent": indent, "text": _flow_label(raw["text"]), "mark": mark})
    if "caption" in spec:
        result["caption"] = _flow_label(spec["caption"], required=False)
    return result


def _algorithm_html(spec):
    """Numbered monospace lines in one box; a hot line is bold, barred and tinted, never animated."""
    data = _validate_algorithm(spec)
    esc = html.escape
    parts = ['<figure class="aa-algo"><style>' + _ALGO_CSS + '</style><figcaption>' + esc(data["title"])
             + '</figcaption><div class="aa-algo-box">']
    for key, label in (("input", "入力"), ("output", "出力")):
        if key in data:
            parts.append(f'<p class="aa-algo-io"><b>{label}:</b>{esc(data[key])}</p>')
    parts.append('<ol class="aa-algo-lines" role="list">')
    for line in data["lines"]:
        text = esc(line["text"])
        parts.append(f'<li style="--i:{line["indent"]}"' + (' data-algo-hot' if line["mark"] else '') + '><span>'
                     + ('<mark>' + text + '</mark>' if line["mark"] else text) + '</span></li>')
    parts.append('</ol></div>')
    if data.get("caption"):
        parts.append('<p>' + esc(data["caption"]) + '</p>')
    parts.append('</figure>')
    return "".join(parts)


# A small screen mock: a window, a sticky note or a bare frame holding up to ten
# drawn parts. Nothing is a real control: buttons and fields are spans, the whole
# mock is one image whose label reads the visible text in order. Nothing blinks.
_MOCK_CHROMES = ("window", "note", "plain", "phone", "browser", "dialog", "handheld")
_MOCK_TITLED = ("window", "phone", "browser", "dialog")           # chromes with a bar that can show window_title
_MOCK_PART_FIELDS = {
    "text": (("text",), ("look",)),
    "statusbar": (("time",), ("icons",)),
    "appbar": (("title",), ("leading", "avatar", "actions")),
    "bubble": (("text",), ("side", "tone", "reaction")),
    "input": ((), ("text", "icon", "leading", "trailing")),
    "buttons": (("items",), ()),
    "menu": (("items",), ("selected",)),
    "checklist": (("items",), ()),
    "lines": (("count",), ()),
    "image": ((), ("text", "broken", "art", "lines", "dots", "faces", "face_colors", "face_wear")),
    "chip": (("text",), ()),
    "tabs": (("items",), ("selected",)),
    "radio": (("items",), ("selected",)),
    "breadcrumb": (("items",), ()),
    "stepper": (("items",), ("selected",)),
    "pagination": (("count",), ("selected",)),
    "toggle": (("text",), ("on",)),
    "slider": (("value",), ("text",)),
    "progress": (("value",), ("text",)),
    "rating": (("value",), ("text",)),
    "toast": (("text",), ("tone", "icon")),
    "field": (("label",), ("text", "note", "invalid")),
    "rows": (("items",), ()),
    "table": (("rows",), ()),
    "stats": (("items",), ()),
    "nav": (("items",), ("selected",)),
    "accordion": (("items",), ()),
    "divider": ((), ("text",)),
    "segments": (("items",), ("selected",)),
    "select": (("items",), ("text",)),
    "gallery": (("items",), ("columns", "thumb")),
    "card": (("title",), ("text", "note", "action", "tone")),
    "fab": (("icon",), ("label", "tone")),
    "canvas": (("lines",), ("text", "tone")),
}
_MOCK_STRINGS = {"menu": (1, 6), "tabs": (2, 5), "radio": (2, 5), "breadcrumb": (2, 5), "stepper": (2, 5),
                 "segments": (2, 4), "select": (1, 3)}  # items are strings
_MOCK_SELECTED_FIRST = ("tabs", "stepper", "pagination", "nav", "segments")   # with no selected, the first one is current
_MOCK_COUNTS = {"lines": (1, 6), "pagination": (2, 9)}
_MOCK_VALUES = {"slider": 100, "progress": 100, "rating": 5}
_MOCK_NOTE_FG, _MOCK_NOTE_BG = "#3b3000", "#fff3b0"

_MOCK_CSS = """
.aa-mock{min-width:0;max-width:min(100%,30rem);margin:1rem 0;overflow:hidden;overflow-wrap:anywhere;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem;background:var(--ui-bg,transparent);font-size:.85em;line-height:1.45}
.aa-mock *{box-sizing:border-box}
.aa-mock-plain{border-style:dashed}
.aa-mock-note{--ui-fg:#3b3000;--ui-border:#c9b458;--ui-panel:#fff8cc;--ui-bg:#fff3b0;border-color:#c9b458;border-radius:.2rem;background:#fff3b0;color:#3b3000;box-shadow:2px 3px 0 #c9b458}
.aa-mock-bar{display:flex;align-items:center;gap:.5rem;min-width:0;padding:.25rem .55rem;border-bottom:1px solid var(--ui-border,#c9ced6);background:var(--ui-panel,transparent);font-weight:700;font-size:.9em}
.aa-mock-dots{display:flex;flex:none;gap:.25rem}
.aa-mock-dots i{width:.55rem;height:.55rem;border-radius:50%;background:#c44747}
.aa-mock-dots i+i{background:#b87c2d}
.aa-mock-dots i+i+i{background:#27865e}
.aa-mock-body{display:flex;flex-direction:column;gap:.45rem;min-width:0;padding:.55rem}
.aa-mock-body>*{min-width:0;max-width:100%;margin:0}
.aa-mock-dark{--ui-fg:#f5f5f7;--ui-border:#4a4a52;--ui-panel:#26262c;--ui-bg:#000;color:#f5f5f7;background:#000}
.aa-mock-light{--ui-fg:#17171c;--ui-border:#c9ced6;--ui-panel:#f2f2f5;--ui-bg:#fff;color:#17171c;background:#fff}
.aa-mock-statusbar{display:flex;align-items:center;justify-content:space-between;gap:.55rem;min-width:0;font-size:.85em;font-weight:700}
.aa-mock-statusbar>span{display:flex;gap:.35rem}
.aa-mock-appbar{display:flex;align-items:center;gap:.55rem;min-width:0}
.aa-mock-appbar>b{flex:1;min-width:0;text-align:center}
.aa-mock-appbar>span{display:flex;flex:none;align-items:center;justify-content:center;min-width:2rem;min-height:2rem;padding:0 .35rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px}
.aa-mock-avatar{border-radius:50%!important}
.aa-mock-actions{gap:.7rem;padding:0 .8rem!important}
.aa-mock-bubble{position:relative;align-self:flex-start;max-width:85%!important;padding:.25rem .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.8rem .8rem .8rem .2rem;background:var(--ui-panel,transparent)}
.aa-mock-bubble[data-mock-right]{align-self:flex-end;border-radius:.8rem .8rem .2rem .8rem}
.aa-mock-bubble[data-mock-tone]{border-color:var(--aa-c);background:var(--aa-c);color:#fff}
.aa-mock-bubble[data-mock-reaction]{margin-bottom:.45rem!important}
.aa-mock-reaction{position:absolute;right:-.3rem;bottom:-.65rem;padding:0 .3rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px;background:var(--ui-bg,Canvas);font-size:.85em;line-height:1.35}
.aa-mock-input{display:flex;align-items:center;gap:.4rem;padding:.25rem .3rem .25rem .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px}
.aa-mock-input>span{flex:1;min-width:0}
.aa-mock-input>i{flex:none;width:1.1rem;height:1.1rem;border-radius:50%;background:var(--ui-fg,currentColor);opacity:.55}
.aa-mock-buttons{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:.4rem}
.aa-mock-btn{min-width:0;padding:.15rem .7rem;border:2px solid var(--aa-c);border-radius:.45rem;font-weight:600}
.aa-mock-btn[data-mock-tone]{font-weight:800}
.aa-mock-btn[data-mock-cursor]{outline:2px dashed currentColor;outline-offset:2px}
.aa-mock-btn b{margin-right:.25em}
.aa-mock-menu{border:1px solid var(--ui-border,#c9ced6);border-radius:.45rem}
.aa-mock-menu-head{display:flex;justify-content:space-between;gap:.4rem;padding:.2rem .5rem;border-bottom:1px solid var(--ui-border,#c9ced6);font-weight:700}
.aa-mock-menu ul,.aa-mock-check{margin:0;padding:0;list-style:none}
.aa-mock-menu li{padding:.1rem .5rem .1rem 1.6rem;border-left:3px solid transparent}
.aa-mock-menu li[data-mock-selected]{padding-left:.5rem;border-left-color:currentColor;font-weight:800}
.aa-mock-check li{display:flex;gap:.35rem}
.aa-mock-lines{display:flex;flex-direction:column;gap:.35rem;padding:.15rem 0}
.aa-mock-lines i{height:.45rem;border-radius:999px;background:currentColor;opacity:.22}
.aa-mock-lines i:nth-child(3n+2){width:85%}
.aa-mock-lines i:nth-child(3n){width:60%}
.aa-mock-image{display:grid;place-items:center;aspect-ratio:16/9;max-height:7rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.35rem;background:var(--ui-panel,transparent);font-size:1.4em}
.aa-mock-image[data-mock-broken]{border-style:dashed;font-weight:800}
.aa-mock-image+p{font-size:.85em}
.aa-mock-chip{align-self:flex-start;padding:0 .6em;border:1px solid currentColor;border-radius:999px;font-weight:700}
.aa-mock-phone{max-width:min(100%,20rem);border-width:2px;border-radius:1.4rem}
.aa-mock-phone>.aa-mock-bar{flex-direction:column;gap:.3rem;padding-top:.45rem;background:transparent}
.aa-mock-notch{width:3.5rem;height:.35rem;border-radius:999px;background:currentColor;opacity:.3}
.aa-mock-url{flex:1;min-width:0;padding:0 .6rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px;font-weight:400}
.aa-mock-dialog{max-width:min(100%,24rem);border-width:2px;box-shadow:0 8px 24px rgba(0,0,0,.24)}
.aa-mock-dialog>.aa-mock-bar{justify-content:space-between;background:transparent}
.aa-mock-tabs,.aa-mock-pages,.aa-mock-nav,.aa-mock-stats,.aa-mock-steps{display:flex;gap:.3rem;margin:0;padding:0;list-style:none}
.aa-mock-tabs{border-bottom:1px solid var(--ui-border,#c9ced6)}
.aa-mock-tabs span{min-width:0;padding:.1rem .6rem;border-bottom:3px solid transparent}
.aa-mock-tabs [data-mock-selected]{border-bottom-color:currentColor;font-weight:800}
.aa-mock-crumbs i{margin:0 .35em;font-style:normal;opacity:.6}
.aa-mock-steps li{display:flex;flex:1;flex-direction:column;align-items:center;gap:.15rem;min-width:0;font-size:.85em;text-align:center}
.aa-mock-steps b,.aa-mock-rows b{display:grid;place-items:center;flex:none;width:1.7em;height:1.7em;border:1px solid currentColor;border-radius:50%}
.aa-mock-steps [data-mock-selected]{font-weight:800}
.aa-mock-steps [data-mock-selected] b{border-width:3px}
.aa-mock-pages{flex-wrap:wrap;justify-content:center}
.aa-mock-pages span{min-width:1.7em;padding:0 .3em;border:1px solid var(--ui-border,#c9ced6);border-radius:.35rem;text-align:center}
.aa-mock-pages [data-mock-selected]{border:2px solid currentColor;font-weight:800}
.aa-mock-toggle{display:flex;align-items:center;justify-content:space-between;gap:.5rem}
.aa-mock-toggle>span{min-width:0}
.aa-mock-toggle b{display:flex;flex:none;align-items:center;gap:.3rem;padding:.1rem .25rem;border:1px dashed currentColor;border-radius:999px;font-size:.8em}
.aa-mock-toggle b[data-mock-on]{border:2px solid currentColor}
.aa-mock-toggle i{width:1em;height:1em;border:2px solid currentColor;border-radius:50%}
.aa-mock-toggle [data-mock-on] i{background:currentColor}
.aa-mock-meter{display:flex;flex-wrap:wrap;align-items:center;gap:.1rem .5rem}
.aa-mock-meter>span{flex:1 1 100%;min-width:0}
.aa-mock-track{position:relative;flex:1;min-width:2rem;height:.5rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px}
.aa-mock-track i{display:block;width:calc(var(--v)*1%);height:100%;border-radius:999px;background:currentColor;opacity:.55}
.aa-mock-track u{position:absolute;top:50%;left:calc(var(--v)*1%);width:1rem;height:1rem;border:2px solid currentColor;border-radius:50%;background:var(--ui-bg,Canvas);translate:-50% -50%}
.aa-mock-meter>b{flex:none;font-variant-numeric:tabular-nums}
.aa-mock-rating b{margin-right:.4em;letter-spacing:.1em}
.aa-mock-toast{display:flex;gap:.45rem;padding:.3rem .6rem;border:1px solid var(--ui-border,#c9ced6);border-left:4px solid var(--aa-c);border-radius:.35rem;background:var(--ui-panel,transparent)}
.aa-mock-toast span{min-width:0}
.aa-mock-field{display:flex;flex-direction:column;gap:.15rem}
.aa-mock-field span{min-height:1.9em;padding:.15rem .5rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.35rem}
.aa-mock-field[data-mock-invalid] span{border:2px dashed currentColor}
.aa-mock-field small{font-size:.85em}
.aa-mock-field[data-mock-invalid] small{font-weight:800}
.aa-mock-rows,.aa-mock-fold{margin:0;padding:0;list-style:none}
.aa-mock-rows li{display:flex;align-items:center;gap:.5rem;padding:.25rem 0;border-top:1px solid var(--ui-border,#c9ced6)}
.aa-mock-rows li:first-child,.aa-mock-fold li:first-child{border-top:0}
.aa-mock-rows span,.aa-mock-fold span{flex:1;min-width:0}
.aa-mock-rows small{flex:0 1 auto;min-width:0;opacity:.75}
.aa-mock-table{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));border:1px solid var(--ui-border,#c9ced6);border-radius:.35rem}
.aa-mock-table>*{min-width:0;padding:.1rem .4rem;border-top:1px solid var(--ui-border,#c9ced6)}
.aa-mock-table>b{border-top:0;background:var(--ui-panel,transparent)}
.aa-mock-stats{flex-wrap:wrap}
.aa-mock-stats span{display:flex;flex:1 1 5rem;flex-direction:column;min-width:0;padding:.3rem .5rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.45rem;font-size:.85em}
.aa-mock-stats b{font-size:1.5em;line-height:1.2}
.aa-mock-nav{justify-content:space-around;padding-top:.3rem;border-top:1px solid var(--ui-border,#c9ced6)}
.aa-mock-nav span{display:flex;flex:1;flex-direction:column;align-items:center;min-width:0;border-top:3px solid transparent;font-size:.8em;text-align:center}
.aa-mock-nav b{font-size:1.3em;font-weight:400}
.aa-mock-nav [data-mock-selected]{border-top-color:currentColor;font-weight:800}
.aa-mock-fold li{display:flex;flex-wrap:wrap;gap:.2rem .4rem;padding:.2rem 0;border-top:1px solid var(--ui-border,#c9ced6)}
.aa-mock-fold [data-mock-open]{font-weight:700}
.aa-mock-fold .aa-mock-lines{flex-basis:100%;padding-left:1.4em}
.aa-mock-rule{display:flex;align-items:center;gap:.5rem;font-size:.85em}
.aa-mock-rule i{flex:1;height:1px;background:var(--ui-border,#c9ced6)}
.aa-mock-handheld{display:flex;align-items:center;gap:.4rem;padding:.5rem;border-width:2px;border-radius:1.2rem;background:var(--ui-panel,transparent)}
.aa-mock-handheld>.aa-mock-body{flex:1;border:2px solid currentColor;border-radius:.5rem}
.aa-mock-pad,.aa-mock-keys{display:flex;flex:none;flex-direction:column;align-items:center;gap:.3rem;width:1.4rem;font-size:1.3em;line-height:1}
.aa-mock-keys i,.aa-mock-thumb i{width:.8em;height:.8em;border-radius:50%;background:currentColor;opacity:.6}
.aa-mock-muted{font-size:.85em;opacity:.75}
.aa-mock-heading{font-size:1.1em;font-weight:800}
.aa-mock-art{letter-spacing:.2em}
.aa-mock-image svg{display:block;width:100%;height:7rem;overflow:visible}
.aa-mock-segments{display:flex;flex-wrap:wrap;gap:.2rem}
.aa-mock-segments span{min-width:0;padding:.1rem .8rem;border:1px solid transparent;border-radius:999px}
.aa-mock-segments [data-mock-selected]{border:2px solid currentColor;background:var(--ui-panel,transparent);font-weight:800}
.aa-mock-selects{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem}
.aa-mock-selects>span{flex:0 1 auto;min-width:0;opacity:.75}
.aa-mock-selects b{display:flex;flex:1 1 5rem;justify-content:space-between;gap:.4rem;min-width:0;padding:.15rem .7rem;border:1px solid var(--ui-border,#c9ced6);border-radius:999px}
.aa-mock-selects b i{flex:none;font-style:normal}
.aa-mock-gallery{display:grid;grid-template-columns:repeat(var(--n),minmax(0,1fr));gap:.5rem;margin:0;padding:0;list-style:none}
.aa-mock-gallery li{display:flex;flex-direction:column;gap:.1rem;min-width:0;padding:.4rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.6rem}
.aa-mock-gallery small{opacity:.75}
.aa-mock-thumb{display:flex;align-items:center;justify-content:center;gap:.3rem;min-height:3rem;padding:.3rem;border:2px solid var(--aa-c);border-radius:.6rem;background:var(--ui-panel,transparent)}
.aa-mock-thumb em{flex:1;min-width:0;padding:.3rem .1rem;border-radius:.3rem;font-style:normal;text-align:center;letter-spacing:.15em;overflow:hidden}
.aa-mock-thumb[data-mock-handheld] em{border:2px solid currentColor}
.aa-mock-card{display:flex;flex-direction:column;gap:.25rem;padding:.65rem;border:1px solid var(--ui-border,#c9ced6);border-left:4px solid var(--aa-c);border-radius:.8rem;background:var(--ui-panel,transparent)}
.aa-mock-card>b{font-size:1.05em}
.aa-mock-card>small{opacity:.75}
.aa-mock-card>span{align-self:flex-end;padding:0 .6em;border:1px solid currentColor;border-radius:999px;font-weight:700}
.aa-mock-fab{align-self:flex-end;display:flex;align-items:center;gap:.4rem;min-width:3rem;min-height:3rem;justify-content:center;padding:.4rem .8rem;border-radius:999px;background:var(--aa-c);color:#fff;font-weight:800;box-shadow:0 4px 14px rgba(0,0,0,.28)}
.aa-mock-canvas{padding:.65rem;border:1px solid var(--ui-border,#c9ced6);border-radius:.8rem;background:var(--ui-panel,transparent)}
.aa-mock-canvas pre{margin:0;overflow:hidden;color:var(--aa-c);font:700 1em/1.35 ui-monospace,SFMono-Regular,Menlo,monospace;white-space:pre}
.aa-mock-canvas small{display:block;margin-top:.35rem;opacity:.75}
"""


def _validate_ui_mock(spec):
    _figure_fields(spec, ("title", "parts"), ("chrome", "window_title", "theme"))
    result = {"title": _flow_label(spec["title"], length=120),
              "chrome": "window" if _strip_unset(spec, "chrome") else _axis_choice(
                  spec["chrome"], _MOCK_CHROMES, "ui-mock chrome")}
    if not _strip_unset(spec, "theme"):
        if result["chrome"] == "note":
            raise ValueError("ui-mock theme does not apply to a note")
        result["theme"] = _axis_choice(spec["theme"], ("light", "dark"), "ui-mock theme")
    if not _strip_unset(spec, "window_title"):
        if result["chrome"] not in _MOCK_TITLED:
            raise ValueError("ui-mock window_title needs chrome window")
        result["window_title"] = _flow_label(spec["window_title"], length=120)
    parts = spec["parts"]
    if type(parts) is not list or not 1 <= len(parts) <= 10:
        raise ValueError("ui-mock needs 1..10 parts")
    result["parts"] = [_validate_mock_part(raw) for raw in parts]
    return result


def _mock_flag(raw, key):
    value = False if _strip_unset(raw, key) else raw[key]
    if type(value) is not bool:
        raise ValueError(f"ui-mock {key} must be a boolean")
    return value


def _mock_items(raw, limit, least=1, key="items"):
    items = raw[key]
    if type(items) is not list or not least <= len(items) <= limit:
        raise ValueError(f"ui-mock {raw['kind']} needs {least}..{limit} {key}")
    return items


def _mock_tone(raw, kind):
    return "neutral" if _strip_unset(raw, "tone") else _axis_choice(raw["tone"], tuple(_BOARD_SOLID), f"ui-mock {kind} tone")


_MOCK_LINE_ART = frozenset({"lines", "dots", "faces"})


def _mock_line_box(part):
    """The bounds (left, bottom, width, height) of an image's line art, never zero wide or tall."""
    rounds = part.get("dots", []) + part.get("faces", [])
    xs = [v for line in part.get("lines", ()) for v in line[::2]] + [v for x, _, r in rounds for v in (x - r, x + r)]
    ys = [v for line in part.get("lines", ()) for v in line[1::2]] + [v for _, y, r in rounds for v in (y - r, y + r)]
    return min(xs), min(ys), (max(xs) - min(xs)) or 1.0, (max(ys) - min(ys)) or 1.0


def _mock_line_svg(part):
    """Line art as one inline SVG: polylines and circles in currentColor, scaled to fit, the y axis turned upward.
    A face is a head-sized group (unit radius) holding a plain circle; a host that owns a face drawing may put it there."""
    left, bottom, width, height = _mock_line_box(part)
    n = lambda value: f"{value + 0.0:.3f}".rstrip("0").rstrip(".").replace("-0", "0", 1 if abs(value) < .0005 else 0) or "0"   # noqa: E731
    pad = max(width, height) * .06
    return (f'<svg viewBox="{n(left - pad)} {n(-bottom - height - pad)} {n(width + 2 * pad)} {n(height + 2 * pad)}" '
            'aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" '
            'stroke-linejoin="round">' + "".join(
                '<polyline vector-effect="non-scaling-stroke" points="'
                + " ".join(n(x) + "," + n(-y) for x, y in zip(line[::2], line[1::2])) + '"/>' for line in part.get("lines", ()))
            + "".join(f'<circle vector-effect="non-scaling-stroke" cx="{n(x)}" cy="{n(-y)}" r="{n(r)}"/>'
                      for x, y, r in part.get("dots", ()))
            + "".join(f'<g class="aa-mock-face" transform="translate({n(x)} {n(-y)}) scale({n(r)})"'
                      + (' data-wear="' + " ".join(part["face_wear"]) + '"' if "face_wear" in part else '')
                      + (' style="' + ";".join(f"--face-{name}:{color}" for name, color in part["face_colors"].items()) + '"'
                         if "face_colors" in part else '')
                      + '><circle vector-effect="non-scaling-stroke" r="1"/></g>' for x, y, r in part.get("faces", ())) + '</svg>')


def _mock_line_braille(part, columns=32, rows=8):
    """The same line art as rows of braille cells for a terminal, keeping the aspect ratio. A face is 😃, two cells wide,
    on the cell of its centre (🤓 😎 🥸 🧔 🤠 🤴 when it wears glasses, sunglasses, a mustache, a beard, a hat or a crown): a face's detail does not
    survive braille dots."""
    left, bottom, width, height = _mock_line_box(part)
    wide, tall = columns * 2 - 1, rows * 4 - 1
    scale = min(wide / width, tall / height)
    lit = set()

    def stroke(points):
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            steps = max(1, round(max(abs(x1 - x0), abs(y1 - y0)) * scale * 2))
            for step in range(steps + 1):
                x, y = x0 + (x1 - x0) * step / steps, y0 + (y1 - y0) * step / steps
                lit.add((round((x - left) * scale), tall - round((y - bottom) * scale)))
    for line in part.get("lines", ()):
        stroke(list(zip(line[::2], line[1::2])))
    for x, y, r in part.get("dots", []):
        stroke([(x + r * math.cos(turn * math.pi / 12), y + r * math.sin(turn * math.pi / 12)) for turn in range(25)])
    bits = ((0, 0, 1), (0, 1, 2), (0, 2, 4), (1, 0, 8), (1, 1, 16), (1, 2, 32), (0, 3, 64), (1, 3, 128))
    heads = {(min(rows - 1, max(0, (tall - round((y - bottom) * scale)) // 4)), max(0, round((x - left) * scale) // 2))
             for x, y, _ in part.get("faces", ())}
    head = next((face for name, face in (("sunglasses", "😎"), ("glasses", "🤓"), ("mustache", "🥸"), ("beard", "🧔"),
                                     ("hat", "🤠"), ("crown", "🤴"))
                 if name in {worn.split("-")[0] for worn in part.get("face_wear", ())}), "😃")   # the nearest emoji for what they wear
    used = max([x // 2 for x, _ in lit] + [col + 1 for _, col in heads]) + 1
    drawn = []
    for row in range(rows):
        cells = [chr(0x2800 + sum(bit for dx, dy, bit in bits if (col * 2 + dx, row * 4 + dy) in lit)) for col in range(used)]
        for _, col in sorted(head for head in heads if head[0] == row):
            cells[col:col + 2] = [head, ""]
        drawn.append("".join(cells).rstrip("\u2800") or "\u2800")
    return drawn


def _mock_art(raw):
    """What an image box or a thumbnail shows instead of 🖼: 1 to 4 characters, such as 웃웃웃."""
    art = "" if _strip_unset(raw, "art") else _flow_label(raw["art"], length=120)
    if len(_clusters(art)) > 4:
        raise ValueError("ui-mock art must be 1 to 4 characters")
    return art


def _mock_icon(raw):
    icon = "" if _strip_unset(raw, "icon") else _flow_label(raw["icon"], length=120)
    if len(_clusters(icon)) > 2:
        raise ValueError("ui-mock icon must be 1 or 2 characters")
    return icon


def _validate_mock_part(raw):
    kind = _axis_choice(raw.get("kind") if type(raw) is dict else None, tuple(_MOCK_PART_FIELDS), "ui-mock part kind")
    required, optional = _MOCK_PART_FIELDS[kind]
    _figure_fields(raw, ("kind",) + required, optional)
    part = {"kind": kind}
    for key in ("text", "icon", "label", "note", "title", "time", "leading", "avatar", "trailing", "reaction", "action"):
        if not _strip_unset(raw, key):
            part[key] = _flow_label(raw[key], length=120)
    for key in ("icon", "leading", "avatar", "trailing", "reaction"):
        if key in part and len(_clusters(part[key])) > 2:
            raise ValueError(f"ui-mock {key} must be 1 or 2 characters")
    if kind == "statusbar" and not _strip_unset(raw, "icons"):
        part["icons"] = [_flow_label(item, length=120) for item in _mock_items(raw, 4, key="icons")]
        if any(len(_clusters(item)) > 2 for item in part["icons"]):
            raise ValueError("ui-mock statusbar icons must be 1 or 2 characters")
    elif kind == "appbar" and not _strip_unset(raw, "actions"):
        part["actions"] = [_flow_label(item, length=120) for item in _mock_items(raw, 3, key="actions")]
        if any(len(_clusters(item)) > 2 for item in part["actions"]):
            raise ValueError("ui-mock appbar actions must be 1 or 2 characters")
    elif kind == "bubble":
        part["side"] = "left" if _strip_unset(raw, "side") else _axis_choice(
            raw["side"], ("left", "right"), "ui-mock bubble side")
        if not _strip_unset(raw, "tone"):
            part["tone"] = _mock_tone(raw, kind)
    elif kind == "input" and "icon" in part and "leading" in part:
        raise ValueError("ui-mock input takes icon or leading, not both")
    elif kind == "buttons":
        part["items"] = []
        for item in _mock_items(raw, 3):
            _figure_fields(item, ("label",), ("tone", "mark"))
            part["items"].append({
                "label": _flow_label(item["label"], length=120),
                "tone": _mock_tone(item, "button"),
                "mark": "" if _strip_unset(item, "mark") else _axis_choice(
                    item["mark"], ("cursor",), "ui-mock button mark")})
    elif kind in _MOCK_STRINGS:
        least, limit = _MOCK_STRINGS[kind]
        part["items"] = [_flow_label(item, length=120) for item in _mock_items(raw, limit, least)]
    elif kind == "checklist":
        part["items"] = []
        for item in _mock_items(raw, 6):
            _figure_fields(item, ("text",), ("checked",))
            part["items"].append({"text": _flow_label(item["text"], length=120),
                                  "checked": _mock_flag(item, "checked")})
    elif kind in _MOCK_COUNTS:
        least, limit = _MOCK_COUNTS[kind]
        if type(raw["count"]) is not int or not least <= raw["count"] <= limit:
            raise ValueError(f"ui-mock {kind} count must be an integer in {least}..{limit}")
        part["count"] = raw["count"]
    elif kind == "image":
        part["broken"] = _mock_flag(raw, "broken")
        if _mock_art(raw):
            part["art"] = _mock_art(raw)
        for key, limit, size in (("lines", 16, None), ("dots", 8, 3), ("faces", 8, 3)):   # line art from coordinates, y upward
            if _strip_unset(raw, key):
                continue
            part[key] = []
            for row in _mock_items(raw, limit, 1, key):
                if type(row) is not list or (len(row) != size if size else len(row) % 2 or not 4 <= len(row) <= 32):
                    raise ValueError("ui-mock image lines are x,y pairs (2..16 points); dots and faces are x,y,radius")
                part[key].append([_axis_number(value, f"ui-mock image {key}") for value in row])
                if max(map(abs, part[key][-1])) > 1e6 or size and part[key][-1][2] <= 0:
                    raise ValueError(f"ui-mock image {key} are within ±1e6 and a radius is above 0")
        if not _strip_unset(raw, "face_colors"):                           # the host's face parts by name; it knows which exist
            colors = raw["face_colors"]
            if "faces" not in part or type(colors) is not dict or not 1 <= len(colors) <= 8 or any(
                    type(name) is not str or re.fullmatch(r"[a-z][a-z-]{0,15}", name) is None or type(color) is not str
                    or re.fullmatch(r"#[0-9A-Fa-f]{6}", color) is None for name, color in colors.items()):
                raise ValueError("ui-mock image face_colors name 1..8 parts of its faces, each #RRGGBB")
            part["face_colors"] = dict(colors)
        if not _strip_unset(raw, "face_wear"):                             # what the host's face has on, by name
            wear = raw["face_wear"]
            if "faces" not in part or type(wear) is not list or not 1 <= len(wear) <= 4 or len(set(map(str, wear))) != len(wear) \
                    or any(type(name) is not str or re.fullmatch(r"[a-z][a-z-]{0,15}", name) is None for name in wear):
                raise ValueError("ui-mock image face_wear names 1..4 different things its faces wear")
            part["face_wear"] = list(wear)
        if "art" in part and part.keys() & _MOCK_LINE_ART or part["broken"] and len(part) > 2 + ("text" in part):
            raise ValueError("ui-mock image shows one of art, line art (lines, dots, faces) or broken")
    elif kind == "text" and not _strip_unset(raw, "look"):
        part["look"] = _axis_choice(raw["look"], ("muted", "heading"), "ui-mock text look")
    elif kind in _MOCK_VALUES:
        if type(raw["value"]) is not int or not 0 <= raw["value"] <= _MOCK_VALUES[kind]:
            raise ValueError(f"ui-mock {kind} value must be an integer in 0..{_MOCK_VALUES[kind]}")
        part["value"] = raw["value"]
    elif kind == "toggle":
        part["on"] = _mock_flag(raw, "on")
    elif kind == "toast":
        part["tone"] = _mock_tone(raw, kind)
    elif kind == "field":
        part["invalid"] = _mock_flag(raw, "invalid")
    elif kind in ("rows", "nav", "stats", "accordion"):
        need, more, least, limit = {"rows": (("text",), ("icon", "note"), 1, 5), "nav": ((), ("label", "icon"), 2, 5),
                                    "stats": (("label", "value"), (), 1, 4),
                                    "accordion": (("text",), ("open",), 1, 5)}[kind]
        part["items"] = []
        for item in _mock_items(raw, limit, least):
            _figure_fields(item, need, more)
            entry = {key: _flow_label(item[key], length=120) for key in need}
            if kind == "nav":
                entry["label"] = "" if _strip_unset(item, "label") else _flow_label(item["label"], length=120)
                if not entry["label"] and _strip_unset(item, "icon"):
                    raise ValueError("ui-mock nav item needs a label or an icon")
            if "icon" in more:
                entry["icon"] = _mock_icon(item)
            if "note" in more:
                entry["note"] = "" if _strip_unset(item, "note") else _flow_label(item["note"], length=120)
            if "open" in more:
                entry["open"] = _mock_flag(item, "open")
            part["items"].append(entry)
    elif kind == "gallery":
        part["columns"] = 2 if _strip_unset(raw, "columns") else raw["columns"]
        if type(part["columns"]) is not int or not 1 <= part["columns"] <= 4:
            raise ValueError("ui-mock gallery columns must be an integer in 1..4")
        part["thumb"] = "image" if _strip_unset(raw, "thumb") else _axis_choice(
            raw["thumb"], ("image", "handheld"), "ui-mock gallery thumb")
        part["items"] = []
        for item in _mock_items(raw, 8):
            _figure_fields(item, ("title",), ("note", "art", "tone"))
            part["items"].append({"title": _flow_label(item["title"], length=120),
                                  "note": "" if _strip_unset(item, "note") else _flow_label(item["note"], length=120),
                                  "art": _mock_art(item), "tone": _mock_tone(item, kind)})
    elif kind in ("card", "fab", "canvas"):
        part["tone"] = _mock_tone(raw, kind)
        if kind == "canvas":
            lines = _mock_items(raw, 8, 1, "lines")
            if any(type(line) is not str or not line or len(line) > 48 for line in lines):
                raise ValueError("ui-mock canvas lines must be 1..8 strings of at most 48 characters")
            part["lines"] = [_flow_label(line, length=48) for line in lines]
    elif kind == "table":
        rows = _mock_items(raw, 6, 2, "rows")
        if any(type(row) is not list or not 2 <= len(row) <= 4 or len(row) != len(rows[0]) for row in rows):
            raise ValueError("ui-mock table rows need the same 2..4 cells each")
        part["rows"] = [[_flow_label(cell, required=False, length=120) for cell in row] for row in rows]
    if "selected" in optional:
        total = part["count"] if kind == "pagination" else len(part["items"])
        if not _strip_unset(raw, "selected"):
            selected = raw["selected"]
            if type(selected) is not int or not 1 <= selected <= total:
                raise ValueError(f"ui-mock {kind} selected must be an item number in 1..len(items)")
            part["selected"] = selected
        elif kind in _MOCK_SELECTED_FIRST:
            part["selected"] = 1
    return part


def _mock_stars(part):
    return "★" * part["value"] + "☆" * (5 - part["value"])


def _mock_marked(part, key=None, mark="（選択中）"):
    """The items of a part as words, the selected one marked."""
    return "、".join((item[key] if key else item) + (mark if number == part.get("selected") else "")
                    for number, item in enumerate(part["items"], 1))


def _mock_label(data):
    """The image label: the title, then every visible text of the mock in reading order."""
    words = [data["title"]] + ([data["window_title"]] if "window_title" in data else [])
    for part in data["parts"]:
        kind = part["kind"]
        if kind == "statusbar":
            words.append("ステータスバー：" + " ".join([part["time"]] + part.get("icons", [])))
        elif kind == "appbar":
            words.append("アプリバー：" + " ".join(
                [part[key] for key in ("leading", "avatar") if key in part] + [part["title"]]
                + part.get("actions", [])))
        elif kind in ("text", "bubble", "chip"):
            words.append(part["text"] + ("（リアクション：" + part["reaction"] + "）" if "reaction" in part else ""))
        elif kind == "input":
            words.append("入力欄" + ("：" + part["text"] if "text" in part else ""))
        elif kind == "buttons":
            words.append("ボタン：" + "、".join(item["label"] + ("（ここを押す）" if item["mark"] else "")
                                             for item in part["items"]))
        elif kind == "menu":
            words.append("メニュー：" + "、".join(item + ("（選択中）" if number == part.get("selected") else "")
                                              for number, item in enumerate(part["items"], 1)))
        elif kind == "checklist":
            words.append("、".join(("済：" if item["checked"] else "未：") + item["text"] for item in part["items"]))
        elif kind == "image":
            words.append("画像" + ("（表示が壊れている）" if part["broken"] else "（線画）" if part.keys() & _MOCK_LINE_ART else "")
                         + ("：" + part["text"] if "text" in part else ""))
        elif kind == "select":
            words.append(part.get("text", "選択") + "：" + "、".join(part["items"]))
        elif kind == "gallery":
            words.append("カード：" + "、".join(item["title"] + ("（" + item["note"] + "）" if item["note"] else "")
                                            for item in part["items"]))
        elif kind in ("tabs", "radio", "nav", "segments"):
            marked = ("、".join((item["label"] or item["icon"])
                                + ("（選択中）" if number == part.get("selected") else "")
                                for number, item in enumerate(part["items"], 1)) if kind == "nav"
                      else _mock_marked(part))
            words.append({"tabs": "タブ", "radio": "選択肢", "nav": "ナビ", "segments": "切り替え"}[kind] + "：" + marked)
        elif kind == "breadcrumb":
            words.append("現在地：" + " › ".join(part["items"]))
        elif kind == "stepper":
            words.append("手順：" + "、".join(
                item + ("（済）" if number < part["selected"] else "（いま）" if number == part["selected"] else "")
                for number, item in enumerate(part["items"], 1)))
        elif kind == "pagination":
            words.append(f"ページ：{part['selected']}／{part['count']}")
        elif kind == "toggle":
            words.append(part["text"] + "：" + ("オン" if part["on"] else "オフ"))
        elif kind in ("slider", "progress"):
            words.append(part.get("text", "スライダー" if kind == "slider" else "進み具合") + f"：{part['value']}"
                         + ("%" if kind == "progress" else ""))
        elif kind == "rating":
            words.append(f"評価：{part['value']}／5" + ("：" + part["text"] if "text" in part else ""))
        elif kind == "toast":
            words.append("お知らせ：" + part["text"])
        elif kind == "field":
            words.append("入力欄 " + part["label"] + "：" + part.get("text", "（空）")
                         + (("（エラー：" if part["invalid"] else "（") + part["note"] + "）" if "note" in part
                            else "（エラー）" if part["invalid"] else ""))
        elif kind == "rows":
            words.append("一覧：" + "、".join(item["text"] + ("（" + item["note"] + "）" if item["note"] else "")
                                           for item in part["items"]))
        elif kind == "table":
            words.append("表：" + "；".join("、".join(row) for row in part["rows"]))
        elif kind == "stats":
            words.append("数値：" + "、".join(item["label"] + " " + item["value"] for item in part["items"]))
        elif kind == "accordion":
            words.append("折りたたみ：" + "、".join(item["text"] + ("（開）" if item["open"] else "（閉）")
                                              for item in part["items"]))
        elif kind == "card":
            words.append("カード：" + part["title"]
                         + ("、" + part["text"] if "text" in part else "")
                         + ("（" + part["note"] + "）" if "note" in part else "")
                         + ("、" + part["action"] if "action" in part else ""))
        elif kind == "fab":
            words.append("ボタン：" + part["icon"] + (" " + part["label"] if "label" in part else ""))
        elif kind == "canvas":
            words.append("キャンバス：" + (part.get("text") or "／".join(part["lines"])))
        elif kind == "divider" and "text" in part:
            words.append(part["text"])
    return "／".join(words)


def _mock_pattern_markup(part):
    """The parts that draw a common screen pattern. A state never rests on colour alone: the current tab, step, page
    and nav item are bold with a bar or a thick ring, a switch says オン or オフ, a wrong field is dashed with ⚠."""
    esc, kind = html.escape, part["kind"]
    chosen = lambda number: ' data-mock-selected' if number == part.get("selected") else ''   # noqa: E731
    text = '<span>' + esc(part["text"]) + '</span>' if "text" in part else ''
    if kind == "select":
        return '<div class="aa-mock-selects">' + text + "".join(
            '<b>' + esc(item) + '<i>▾</i></b>' for item in part["items"]) + '</div>'
    if kind == "gallery":
        handheld = part["thumb"] == "handheld"
        return f'<ul class="aa-mock-gallery" style="--n:{part["columns"]}">' + "".join(
            f'<li><span class="aa-mock-thumb" style="--aa-c:{_BOARD_SOLID[item["tone"]]}"'
            + (' data-mock-handheld>✚' if handheld else '>') + '<em>' + esc(item["art"] or "🖼") + '</em>'
            + ('<i></i>' if handheld else '') + '</span><b>' + esc(item["title"]) + '</b>'
            + ('<small>' + esc(item["note"]) + '</small>' if item["note"] else '') + '</li>'
            for item in part["items"]) + '</ul>'
    if kind in ("tabs", "segments"):
        return f'<div class="aa-mock-{kind}">' + "".join(
            f'<span{chosen(n)}>' + esc(item) + '</span>' for n, item in enumerate(part["items"], 1)) + '</div>'
    if kind == "radio":
        return '<ul class="aa-mock-check">' + "".join(
            '<li>' + ("◉" if n == part.get("selected") else "○") + '<span>' + esc(item) + '</span></li>'
            for n, item in enumerate(part["items"], 1)) + '</ul>'
    if kind == "breadcrumb":
        return '<p class="aa-mock-crumbs">' + "<i>›</i>".join(esc(item) for item in part["items"][:-1]) \
            + '<i>›</i><b>' + esc(part["items"][-1]) + '</b></p>'
    if kind == "stepper":
        return '<ol class="aa-mock-steps">' + "".join(
            f'<li{chosen(n)}><b>' + ("✓" if n < part["selected"] else str(n)) + '</b>' + esc(item) + '</li>'
            for n, item in enumerate(part["items"], 1)) + '</ol>'
    if kind == "pagination":
        return '<div class="aa-mock-pages"><span>‹</span>' + "".join(
            f'<span{chosen(n)}>{n}</span>' for n in range(1, part["count"] + 1)) + '<span>›</span></div>'
    if kind == "toggle":
        return '<div class="aa-mock-toggle">' + text + ('<b data-mock-on>オン<i></i></b>' if part["on"]
                                                        else '<b><i></i>オフ</b>') + '</div>'
    if kind in ("slider", "progress"):
        return f'<div class="aa-mock-meter">{text}<div class="aa-mock-track" style="--v:{part["value"]}"><i></i>' \
            + ('<u></u>' if kind == "slider" else '') + f'</div><b>{part["value"]}' \
            + ('%' if kind == "progress" else '') + '</b></div>'
    if kind == "rating":
        return '<p class="aa-mock-rating"><b>' + _mock_stars(part) + '</b>' + esc(part.get("text", "")) + '</p>'
    if kind == "toast":
        return f'<div class="aa-mock-toast" style="--aa-c:{_BOARD_SOLID[part["tone"]]}">' \
            + ('<b>' + esc(part["icon"]) + '</b>' if "icon" in part else '') + text + '</div>'
    if kind == "field":
        return '<div class="aa-mock-field"' + (' data-mock-invalid' if part["invalid"] else '') + '><b>' \
            + esc(part["label"]) + '</b><span>' + esc(part.get("text", "")) + '</span>' \
            + ('<small>' + ("⚠ " if part["invalid"] else "") + esc(part["note"]) + '</small>' if "note" in part else '') \
            + '</div>'
    if kind == "rows":
        return '<ul class="aa-mock-rows">' + "".join(
            '<li><b>' + esc(item["icon"]) + '</b><span>' + esc(item["text"]) + '</span>'
            + ('<small>' + esc(item["note"]) + '</small>' if item["note"] else '') + '<i>›</i></li>'
            for item in part["items"]) + '</ul>'
    if kind == "table":
        return f'<div class="aa-mock-table" style="--n:{len(part["rows"][0])}">' + "".join(
            '<b>' + esc(cell) + '</b>' for cell in part["rows"][0]) + "".join(
            '<span>' + esc(cell) + '</span>' for row in part["rows"][1:] for cell in row) + '</div>'
    if kind == "stats":
        return '<div class="aa-mock-stats">' + "".join(
            '<span><b>' + esc(item["value"]) + '</b>' + esc(item["label"]) + '</span>' for item in part["items"]) + '</div>'
    if kind == "nav":
        return '<div class="aa-mock-nav">' + "".join(
            f'<span{chosen(n)}>' + ('<b>' + esc(item["icon"]) + '</b>' if item["icon"] else '') + esc(item["label"])
            + '</span>' for n, item in enumerate(part["items"], 1)) + '</div>'
    if kind == "accordion":
        return '<ul class="aa-mock-fold">' + "".join(
            ('<li data-mock-open><b>▾</b><span>' + esc(item["text"])
             + '</span><div class="aa-mock-lines"><i></i><i></i></div></li>' if item["open"]
             else '<li><b>▸</b><span>' + esc(item["text"]) + '</span></li>') for item in part["items"]) + '</ul>'
    return '<div class="aa-mock-rule"><i></i>' + (text + '<i></i>' if text else '') + '</div>'


def _ui_mock_markup(data):
    """The mock without its style element, so a board or frames can share one copy of _MOCK_CSS."""
    esc = html.escape
    theme = " aa-mock-" + data["theme"] if "theme" in data else ""
    parts = [f'<figure class="aa-mock aa-mock-{data["chrome"]}{theme}" role="img" aria-label="'
             + esc(_mock_label(data), quote=True) + '">']
    bar, dots = esc(data.get("window_title", "")), '<span class="aa-mock-dots" aria-hidden="true"><i></i><i></i><i></i></span>'
    if data["chrome"] in _MOCK_TITLED:
        parts.append('<div class="aa-mock-bar">' + {
            "window": dots + bar, "browser": dots + '<span class="aa-mock-url">' + bar + '</span>',
            "phone": '<i class="aa-mock-notch" aria-hidden="true"></i>' + bar,
            "dialog": '<span>' + bar + '</span><b aria-hidden="true">✕</b>'}[data["chrome"]] + '</div>')
    if data["chrome"] == "handheld":
        parts.append('<div class="aa-mock-pad" aria-hidden="true">✚</div>')
    parts.append('<div class="aa-mock-body">')
    for part in data["parts"]:
        kind = part["kind"]
        if kind == "text":
            parts.append('<p' + (f' class="aa-mock-{part["look"]}"' if "look" in part else '') + '>' + esc(part["text"]) + '</p>')
        elif kind == "statusbar":
            parts.append('<div class="aa-mock-statusbar"><b>' + esc(part["time"]) + '</b><span>'
                         + "".join(esc(item) for item in part.get("icons", [])) + '</span></div>')
        elif kind == "appbar":
            parts.append('<div class="aa-mock-appbar">'
                         + ('<span>' + esc(part["leading"]) + '</span>' if "leading" in part else '')
                         + ('<span class="aa-mock-avatar">' + esc(part["avatar"]) + '</span>' if "avatar" in part else '')
                         + '<b>' + esc(part["title"]) + '</b>'
                         + ('<span class="aa-mock-actions">' + "".join(esc(item) for item in part["actions"]) + '</span>'
                            if "actions" in part else '') + '</div>')
        elif kind == "bubble":
            right = " data-mock-right" if part["side"] == "right" else ""
            tone = (f' style="--aa-c:{_BOARD_SOLID[part["tone"]]}" data-mock-tone' if "tone" in part else "")
            reaction = (' data-mock-reaction><span class="aa-mock-reaction">' + esc(part["reaction"]) + '</span>'
                        if "reaction" in part else ">")
            parts.append(f'<p class="aa-mock-bubble"{right}{tone}{reaction}' + esc(part["text"]) + '</p>')
        elif kind == "input":
            leading = part.get("leading", part.get("icon", ""))
            parts.append('<div class="aa-mock-input">' + esc(leading)
                         + '<span>' + esc(part.get("text", "")) + '</span>'
                         + (esc(part["trailing"]) if "trailing" in part else '<i></i>') + '</div>')
        elif kind == "buttons":
            parts.append('<div class="aa-mock-buttons">' + "".join(
                f'<span class="aa-mock-btn" style="--aa-c:{_BOARD_SOLID[item["tone"]]}"'
                + (' data-mock-tone' if item["tone"] != "neutral" else '')
                + (' data-mock-cursor><b>▶</b>' if item["mark"] else '>') + esc(item["label"]) + '</span>'
                for item in part["items"]) + '</div>')
        elif kind == "menu":
            head = part["items"][part.get("selected", 1) - 1]
            parts.append('<div class="aa-mock-menu"><span class="aa-mock-menu-head">' + esc(head)
                         + '<b>▾</b></span><ul>' + "".join(
                             ('<li data-mock-selected>✓ ' if number == part.get("selected") else '<li>') + esc(item)
                             + '</li>' for number, item in enumerate(part["items"], 1)) + '</ul></div>')
        elif kind == "checklist":
            parts.append('<ul class="aa-mock-check">' + "".join(
                '<li>' + ("☑" if item["checked"] else "☐") + '<span>' + esc(item["text"]) + '</span></li>'
                for item in part["items"]) + '</ul>')
        elif kind == "lines":
            parts.append('<div class="aa-mock-lines">' + "<i></i>" * part["count"] + '</div>')
        elif kind == "image":
            parts.append('<div class="aa-mock-image"' + (' data-mock-broken>✕' if part["broken"] else
                                                         '><span class="aa-mock-art">' + esc(part["art"]) + '</span>'
                                                         if "art" in part else '>' + _mock_line_svg(part)
                                                         if part.keys() & _MOCK_LINE_ART else '>🖼')
                         + '</div>' + ('<p>' + esc(part["text"]) + '</p>' if "text" in part else ""))
        elif kind == "chip":
            parts.append('<span class="aa-mock-chip">' + esc(part["text"]) + '</span>')
        elif kind == "card":
            parts.append(f'<div class="aa-mock-card" style="--aa-c:{_BOARD_SOLID[part["tone"]]}"><b>'
                         + esc(part["title"]) + '</b>'
                         + ('<p>' + esc(part["text"]) + '</p>' if "text" in part else '')
                         + ('<small>' + esc(part["note"]) + '</small>' if "note" in part else '')
                         + ('<span>' + esc(part["action"]) + '</span>' if "action" in part else '') + '</div>')
        elif kind == "fab":
            parts.append(f'<span class="aa-mock-fab" style="--aa-c:{_BOARD_SOLID[part["tone"]]}">'
                         + esc(part["icon"]) + (esc(part["label"]) if "label" in part else '') + '</span>')
        elif kind == "canvas":
            parts.append(f'<div class="aa-mock-canvas" style="--aa-c:{_BOARD_SOLID[part["tone"]]}"><pre>'
                         + esc("\n".join(part["lines"])) + '</pre>'
                         + ('<small>' + esc(part["text"]) + '</small>' if "text" in part else '') + '</div>')
        else:
            parts.append(_mock_pattern_markup(part))
    parts.append('</div>' + ('<div class="aa-mock-keys" aria-hidden="true"><i></i><i></i></div>'
                             if data["chrome"] == "handheld" else '') + '</figure>')
    return "".join(parts)


def _ui_mock_html(spec):
    """One static mock image; the title is its label, not a visible caption."""
    data = _validate_ui_mock(spec)
    markup = _ui_mock_markup(data)
    return markup.replace('">', '"><style>' + _MOCK_CSS + '</style>', 1)


# A bento grid: cards of different sizes placed by CSS Grid's automatic row flow
# from their col_span and row_span alone (no grid-template-areas string reaches the
# CSS). A container query switches to the narrow column count. Sizes carry no meaning.
_BENTO_BODIES = ("diagram", "checklist", "ui-mock", "bits")

_BENTO_CSS = """
.aa-bento{container-type:inline-size;min-width:0;max-width:100%;width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-bento *{box-sizing:border-box}
.aa-bento>figcaption{font-weight:700}
.aa-bento-grid{display:grid;grid-template-columns:repeat(var(--cols),minmax(0,1fr));grid-auto-flow:row;grid-auto-rows:minmax(4.5rem,auto);gap:.6rem;margin:.5rem 0 0;padding:0;list-style:none}
.aa-bento-card{grid-column:span var(--cs);grid-row:span var(--rs);display:flex;flex-direction:column;gap:.4rem;min-width:0;padding:.55rem .65rem;border:1px solid var(--ui-border,#c9ced6);border-top:4px solid var(--aa-c);border-radius:.7rem;background:var(--ui-panel,transparent)}
.aa-bento-card>h5{margin:0;font-size:.95em;line-height:1.4}
.aa-bento-body{min-width:0}
.aa-bento-body>figure{margin:0!important}
.aa-bento-body[data-bento-same-title]>figure>figcaption{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
@container (max-width:40rem){.aa-bento-grid{grid-template-columns:repeat(var(--ncols),minmax(0,1fr))}.aa-bento-card{grid-column:span var(--ns);grid-row:span var(--nrs)}}
"""

# inline-size containment drops the intrinsic width, so a shrink-to-fit parent (a
# flex child, a table cell) would collapse to 0. Give that parent, and a table
# around it, a definite width instead.
_BENTO_HOST_CSS = """
:where(div,td,th,li,section,article,aside,header,footer,nav,dd,span,p,main,figure):has(> :is(.aa-bento,.aa-hub)){width:100%;min-width:0;box-sizing:border-box}
:where(table):has(:is(.aa-bento,.aa-hub)){width:100%}
"""

# Checklist marks carry inline colours chosen for the page background. Inside a
# bento card they sit on the panel colour, where several fall below 4.5:1, so
# override them per colour scheme. Standalone checklists keep their inline colours.
_BENTO_CHECKLIST_CSS = """
.aa-bento-card .ascii-artist-checklist [data-state="done"]>span[aria-label]{color:#1f785d!important}
.aa-bento-card .ascii-artist-checklist [data-state="doing"]>span[aria-label]{color:#8e6222!important}
.aa-bento-card .ascii-artist-checklist [data-state="todo"]>span[aria-label]{color:#6b6b6b!important}
.aa-bento-card .ascii-artist-checklist [data-state="blocked"]>span[aria-label]{color:#be3d3d!important}
.aa-bento-card .ascii-artist-checklist [data-state="info"]>span[aria-label]{color:#516c92!important}
"""


def _bento_int(raw, key, low, high, default):
    value = default if _strip_unset(raw, key) else raw[key]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"bento {key} must be an integer in {low}..{high}")
    return value


def _validate_bento(spec):
    _figure_fields(spec, ("title", "cards"), ("columns", "narrow", "layout", "center"))
    result = {"title": _flow_label(spec["title"], length=120)}
    if not _strip_unset(spec, "layout") and _axis_choice(spec["layout"], ("grid", "hub"), "bento layout") == "hub":
        return _validate_hub(spec, result)
    if "center" in spec:
        raise ValueError("bento center needs layout hub")
    result |= {"columns": _bento_int(spec, "columns", 1, 6, 4), "narrow": {"columns": 1}}
    if "narrow" in spec:
        _figure_fields(spec["narrow"], ("columns",))
        result["narrow"] = {"columns": _bento_int(spec["narrow"], "columns", 1, min(2, result["columns"]), 1)}
    cards, ids = spec["cards"], set()
    if type(cards) is not list or not 1 <= len(cards) <= 16:
        raise ValueError("bento needs 1..16 cards")
    result["cards"] = []
    for raw in cards:
        _figure_fields(raw, ("id", "label"), ("tone", "col_span", "row_span", "body"))
        card = {"id": _flow_label(raw["id"], length=120), "label": _flow_label(raw["label"], length=120),
                "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                    raw["tone"], tuple(_BOARD_SOLID), "bento tone"),
                "col_span": _bento_int(raw, "col_span", 1, result["columns"], 1),
                "row_span": _bento_int(raw, "row_span", 1, 3, 1)}
        if card["id"] in ids:
            raise ValueError("duplicate bento card id")
        ids.add(card["id"])
        if not _strip_unset(raw, "body"):
            body = raw["body"]
            if type(body) is not dict or len(body) != 1 or next(iter(body)) not in _BENTO_BODIES \
                    or type(next(iter(body.values()))) is not dict:
                raise ValueError("bento body needs exactly one of " + ", ".join(_BENTO_BODIES))
            (kind, value), = body.items()
            if kind == "diagram" and value.get("layout") != "strip":
                raise ValueError("bento diagram body must be a strip")
            figure = validate_figure({"schema": FIGURE_SCHEMA, "kind": kind,
                                      "data": {"title": card["label"], **value}})
            card["body"] = {kind: figure["data"]}
        result["cards"].append(card)
    return result


# The hub layout of a bento: one centre figure with numbered cards around it. When
# wide, three columns: the cards fill the top row, then the left column, the right
# column and the bottom row, in their given order; the centre spans the side rows.
# When narrow, the centre comes first and the cards follow in two columns, then one.
_HUB_CENTERS = ("terminal", "diagram", "tree", "ui-mock")

_HUB_CSS = """
.aa-hub{container-type:inline-size;min-width:0;max-width:100%;width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-hub *{box-sizing:border-box}
.aa-hub>figcaption{font-weight:700}
.aa-hub-grid{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,2fr) minmax(0,1fr);gap:.6rem;margin-top:.5rem;align-items:start}
.aa-hub-cards{display:contents}
.aa-hub-center{grid-column:2;grid-row:var(--r)/span var(--rs);align-self:center;min-width:0}
.aa-hub-center figure{margin:0!important}
.aa-hub-center[data-hub-same-title]>figure>figcaption{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.aa-hub-card{grid-column:var(--c);grid-row:var(--r);display:flex;flex-wrap:wrap;align-items:center;gap:.2rem .45rem;min-width:0;padding:.4rem .55rem;border:1px solid var(--ui-border,#c9ced6);border-left:4px solid var(--aa-c);border-radius:.6rem;background:var(--ui-panel,transparent);font-size:.9em;line-height:1.4}
.aa-hub-num{display:inline-grid;place-items:center;flex:none;min-width:2em;height:2em;padding:0 .2em;border:2px solid var(--aa-c);border-radius:999px;font-size:.8em;font-weight:800;font-variant-numeric:tabular-nums}
.aa-hub-card strong{flex:1;min-width:0}
.aa-hub-card a{color:inherit}
.aa-hub-tag{flex-basis:100%;min-width:0;color:var(--ui-muted,currentColor);font-size:.75em;font-weight:700;letter-spacing:.04em}
.aa-hub-done{flex:none;font-weight:800}
.aa-hub-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
@container (max-width:40rem){.aa-hub-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.aa-hub-center{grid-column:1/-1;grid-row:auto}.aa-hub-card{grid-column:auto;grid-row:auto}}
@container (max-width:20rem){.aa-hub-grid{grid-template-columns:minmax(0,1fr)}}
"""


def _validate_hub(spec, result):
    _figure_fields(spec, ("title", "cards", "layout", "center"))
    result["layout"] = "hub"
    center = spec["center"]
    if type(center) is not dict or len(center) != 1 or next(iter(center)) not in _HUB_CENTERS \
            or type(next(iter(center.values()))) is not dict:
        raise ValueError("bento hub center needs exactly one of " + ", ".join(_HUB_CENTERS))
    (kind, value), = center.items()
    if kind == "diagram" and value.get("layout") != "strip":
        raise ValueError("bento hub diagram center must be a strip")
    figure = validate_figure({"schema": FIGURE_SCHEMA, "kind": kind, "data": {"title": result["title"], **value}})
    result["center"] = {kind: figure["data"]}
    cards, ids = spec["cards"], set()
    if type(cards) is not list or not 2 <= len(cards) <= 24:
        raise ValueError("bento hub needs 2..24 cards")
    result["cards"] = []
    for raw in cards:
        _figure_fields(raw, ("id", "label"), ("number", "tag", "tone", "done", "href"))
        card = {"id": _flow_label(raw["id"], length=120), "label": _flow_label(raw["label"], length=120),
                "number": _flow_label(raw.get("number", ""), required=False, length=16),
                "tag": _flow_label(raw.get("tag", ""), required=False, length=40),
                "tone": "neutral" if _strip_unset(raw, "tone") else _axis_choice(
                    raw["tone"], tuple(_BOARD_SOLID), "bento tone"),
                "done": False if _strip_unset(raw, "done") else raw["done"]}
        if len(_clusters(card["number"])) > 3:
            raise ValueError("bento hub number must be at most 3 characters")
        if type(card["done"]) is not bool:
            raise ValueError("bento hub done must be a boolean")
        if not _strip_unset(raw, "href"):
            card["href"] = _figure_url(raw["href"])
        if card["id"] in ids:
            raise ValueError("duplicate bento card id")
        ids.add(card["id"])
        result["cards"].append(card)
    return result


def _hub_places(count):
    """(row, column) of each card and the centre's first row and row span, on a 3-column grid."""
    edge = min(3, count // 4)
    left = (count - 2 * edge + 1) // 2
    right = count - 2 * edge - left
    columns = {0: (), 1: (2,), 2: (1, 3), 3: (1, 2, 3)}[edge]
    start = 2 if edge else 1
    places = [(1, c) for c in columns] + [(start + i, 1) for i in range(left)] \
        + [(start + i, 3) for i in range(right)] + [(start + left, c) for c in columns]
    return places, start, left


def _hub_html(data):
    esc = html.escape
    (kind, value), = data["center"].items()
    places, start, span = _hub_places(len(data["cards"]))
    css = _HUB_CSS + _BENTO_HOST_CSS + (_strip_css([value]) if kind == "diagram" else "") + (_MOCK_CSS if kind == "ui-mock" else "")
    if kind == "diagram":
        center = _strip_body_html(value)
    elif kind == "ui-mock":
        center = _ui_mock_markup(value)
    else:
        center = figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": value})
    same = " data-hub-same-title" if value["title"] == data["title"] else ""
    parts = ['<figure class="aa-hub"><style>' + css + '</style><figcaption>' + esc(data["title"])
             + f'</figcaption><div class="aa-hub-grid"><div class="aa-hub-center"{same} style="--r:{start};--rs:{span}">'
             + center + '</div><ul class="aa-hub-cards" role="list">']
    for card, (row, column) in zip(data["cards"], places):
        label = esc(card["label"])
        if "href" in card:
            label = f'<a href="{esc(card["href"], quote=True)}">{label}</a>'
        parts.append(f'<li class="aa-hub-card" data-bento-card="{esc(card["id"], quote=True)}" style="--aa-c:'
                     f'{_BOARD_SOLID[card["tone"]]};--r:{row};--c:{column}">'
                     + (f'<span class="aa-hub-num">{esc(card["number"])}</span>' if card["number"] else "")
                     + f'<strong>{label}</strong>'
                     + ('<span class="aa-hub-done"><span aria-hidden="true">✓</span><span class="aa-hub-sr">完了</span></span>'
                        if card["done"] else "")
                     + (f'<small class="aa-hub-tag">{esc(card["tag"])}</small>' if card["tag"] else "") + '</li>')
    parts.append('</ul></div></figure>')
    return "".join(parts)


def _bento_body_html(card):
    (kind, value), = card["body"].items()
    if kind == "diagram":
        return _strip_body_html(value)
    if kind == "ui-mock":
        return _ui_mock_markup(value)
    same = " data-bento-same-title" if value["title"] == card["label"] else ""
    return (f'<div class="aa-bento-body"{same}>'
            + figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": value}) + '</div>')


def _bento_html(spec):
    """Cards in DOM (reading) order; sizes come from span custom properties only."""
    data = _validate_bento(spec)
    if "layout" in data:
        return _hub_html(data)
    esc = html.escape
    bodies = [c["body"] for c in data["cards"] if "body" in c]
    strips = [b["diagram"] for b in bodies if "diagram" in b]
    css = (_BENTO_CSS + _BENTO_HOST_CSS + (_BENTO_CHECKLIST_CSS if any("checklist" in b for b in bodies) else "")
           + (_strip_css(strips) if strips else "")
           + (_MOCK_CSS if any("ui-mock" in b for b in bodies) else ""))
    narrow = data["narrow"]["columns"]
    parts = ['<figure class="aa-bento"><style>' + css + '</style><figcaption>' + esc(data["title"])
             + f'</figcaption><ul class="aa-bento-grid" style="--cols:{data["columns"]};--ncols:{narrow}">']
    for card in data["cards"]:
        span, rows = card["col_span"], card["row_span"]
        parts.append(f'<li class="aa-bento-card" data-bento-card="{esc(card["id"], quote=True)}" style="--aa-c:'
                     f'{_BOARD_SOLID[card["tone"]]};--cs:{span};--rs:{rows};--ns:{min(span, narrow)};'
                     f'--nrs:{rows if narrow > 1 else 1}"><h5>{esc(card["label"])}</h5>'
                     + (_bento_body_html(card) if "body" in card else "") + '</li>')
    parts.append('</ul></figure>')
    return "".join(parts)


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


# diagram-diff: two card diagrams and what changed between them, drawn by compare_diagram_figures as one card diagram.
def _validate_diagram_diff(spec):
    _figure_fields(spec, ("before", "after"), ("title", "before_label", "after_label"))
    result = {"before": _validate_diagram_figure(spec["before"]), "after": _validate_diagram_figure(spec["after"])}
    for key in ("title", "before_label", "after_label"):
        if key in spec:
            result[key] = _flow_label(spec[key], length=120)
    _diagram_diff_figure(result)                       # the comparison's own limits (card layout, sizes) apply here
    return result


def _diagram_diff_figure(data):
    sides = [{"schema": FIGURE_SCHEMA, "kind": "diagram", "data": data[side]} for side in ("before", "after")]
    return compare_diagram_figures(*sides, **{key: data[key] for key in ("title", "before_label", "after_label") if key in data})["figure"]


def _diagram_diff_html(spec):
    return _diagram_figure_html(_diagram_diff_figure(_validate_diagram_diff(spec))["data"])


def _diagram_diff_text(data, literal, styled):
    return _diagram_text(_diagram_diff_figure(data)["data"], literal, styled)


def validate_figure(spec):
    """Normalize one typed figure; uses existing flow/axis owners."""
    _figure_fields(spec, ("schema", "kind", "data"))
    if spec["schema"] != FIGURE_SCHEMA:
        raise ValueError("unsupported figure schema")
    kind = _axis_choice(spec["kind"], FIGURE_KINDS, "figure kind")
    validators = {"flow": validate_flow, "axis": validate_axis,
                  "checklist": validate_checklist, "diagram": _validate_diagram_figure,
                  "grid": validate_grid, "panel": _validate_panel,
                  "set-relation": _validate_set_relation, "card-board": _validate_card_board,
                  "frames": _validate_frames,
                  "chat-scene": _validate_chat_scene,
                  "sequence": _validate_sequence,
                  "bits": _validate_bits,
                  "icon-array": _validate_icon_array,
                  "compare": _validate_compare,
                  "tree": _validate_tree,
                  "prompt": _validate_prompt,
                  "terminal": _validate_terminal,
                  "algorithm": _validate_algorithm,
                  "ui-mock": _validate_ui_mock,
                  "bento": _validate_bento,
                  "text-art": _validate_text_art,
                  "diagram-diff": _validate_diagram_diff}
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
    if kind == "sequence":
        return make_figure("sequence", title="Untitled sequence",
                           actors=[{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
                           messages=[{"from": "a", "to": "b", "label": "Request"},
                                     {"from": "b", "to": "a", "label": "Reply", "reply": True}])
    if kind == "bits":
        return make_figure("bits", title="Untitled bits", rows=[
            {"label": "Bits", "cells": [{"text": "1"}, {"text": "0"}]}])
    if kind == "icon-array":
        return make_figure("icon-array", title="Untitled icons", icon="●", total=10, lit=3)
    if kind == "compare":
        return make_figure("compare", title="Untitled comparison", sides=[
            {"label": "Before", "body": {"text": "Text"}}, {"label": "After", "body": {"text": "Text"}}])
    if kind == "tree":
        return make_figure("tree", title="Untitled tree",
                           nodes=[{"label": "Root", "children": [{"label": "Child"}]}])
    if kind == "prompt":
        return make_figure("prompt", title="Untitled prompt", steps=["Step"])
    if kind == "terminal":
        return make_figure("terminal", title="Untitled terminal", command="echo ok",
                           log=[{"time": "00:00:00", "actor": "shell", "text": "ok"}])
    if kind == "algorithm":
        return make_figure("algorithm", title="Untitled algorithm", lines=[{"text": "Step"}])
    if kind == "ui-mock":
        return make_figure("ui-mock", title="Untitled mock", parts=[{"kind": "text", "text": "Text"}])
    if kind == "bento":
        return make_figure("bento", title="Untitled bento", cards=[{"id": "card", "label": "Card"}])
    if kind == "text-art":
        return make_figure("text-art", art="box", text="Text")
    if kind == "diagram-diff":
        return make_figure("diagram-diff", before={"title": "Before", "layout": "cards", "nodes": [{"id": "a", "label": "A"}], "edges": []},
                           after={"title": "After", "layout": "cards", "nodes": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}],
                                  "edges": [{"source": "a", "target": "b"}]})
    if kind == "set-relation":
        return make_figure("set-relation", title="Untitled relation",
                           a="Set A", b="Set B", relation="intersects")
    if kind == "card-board":
        return make_figure("card-board", title="Untitled board",
                           cards=[{"id": "card", "title": "Card", "lines": [{"text": "Line"}]}])
    if kind == "chat-scene":
        return make_figure("chat-scene", title="Untitled scene", cast=[{"id": "a", "name": "A"}],
                           messages=[{"who": "a", "text": "Hello"}, {"who": "you", "text": "Hi"}])
    if kind == "frames":
        return make_figure("frames", title="Untitled frames", frames=[
            {"label": "Before", "checklist": {"sections": [
                {"heading": "Section", "items": [{"label": "Item", "state": "todo"}]}]}},
            {"label": "After", "checklist": {"sections": [
                {"heading": "Section", "items": [{"label": "Item", "state": "done"}]}]}}])
    if kind == "panel":
        return make_figure("panel", title="Untitled panel", columns=2,
                           figures=[figure_template("grid"), figure_template("axis")])
    return make_figure("checklist", title="Untitled checklist", sections=[
        {"heading": "Section", "items": [{"label": "Item", "state": "todo"}]}])


def parse_figure_json(source):
    """Strict UTF-8/duplicate-key checking before figure-kind validation."""
    return validate_figure(_strict_json(source, name="figure"))


# Kind -> canonical HTML renderer. Each takes validate_figure's data; figure_html owns validation.
_FIGURE_HTML = {"flow": flow_html, "axis": axis_html, "checklist": checklist_html,
                "diagram": _diagram_figure_html, "grid": grid_html, "panel": _panel_html,
                "set-relation": _set_relation_html, "card-board": _card_board_html,
                "frames": _frames_html,
                "chat-scene": _chat_scene_html,
                "sequence": _sequence_html,
                "bits": _bits_html,
                "icon-array": _icon_array_html,
                "compare": _compare_html,
                "tree": _tree_html,
                "prompt": _prompt_html,
                "terminal": _terminal_html,
                "algorithm": _algorithm_html,
                "ui-mock": _ui_mock_html,
                "bento": _bento_html,
                "text-art": _text_art_html,
                "diagram-diff": _diagram_diff_html}


# variant="semantic" (spec §24.1): the four kinds that classic draws as div grids, as standard elements instead. The
# CSS is borders, spacing and the tone colour only; every class starts aa-sem so classic CSS on the same page never
# applies to it.
_SEM_CSS = """
.aa-sem{min-width:0;max-width:100%;margin:1rem 0;overflow-wrap:anywhere}
.aa-sem *{box-sizing:border-box}
.aa-sem>figcaption,.aa-sem caption{font-weight:700;text-align:start}
.aa-sem>p{margin:.4rem 0 0}
.aa-sem table{width:100%;table-layout:fixed;border-collapse:collapse;margin-top:.4rem}
.aa-sem caption{margin-bottom:.3rem}
.aa-sem th,.aa-sem td{padding:.3rem .1rem;border:1px solid var(--aa-c,var(--ui-border,#c9ced6));text-align:center;font-variant-numeric:tabular-nums;font-size:clamp(.6rem,2.8vw,1rem)}
.aa-sem th[scope=row]{text-align:start;font-weight:600}
.aa-sem td[style]{border-width:2px}
.aa-sem ol,.aa-sem ul{margin:.4rem 0;padding-inline-start:1.8rem}
.aa-sem li{margin:.25rem 0}
.aa-sem li[style]{border-inline-start:3px solid var(--aa-c);padding-inline-start:.4rem}
.aa-sem small{display:block;opacity:.8}
.aa-sem-phase{display:block;font-weight:700;margin-top:.3rem}
.aa-sem-sides{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,11rem),1fr));gap:.6rem;margin-top:.5rem}
.aa-sem-sides>figure{min-width:0;margin:0;padding:.5rem .6rem;border:2px solid var(--aa-c);border-radius:.5rem}
.aa-sem-sides>figure>figcaption{font-weight:700}
.aa-sem [data-sem-same-title]>figure>figcaption{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.aa-sem meter{width:min(100%,12rem);vertical-align:middle}
.aa-sem-icons{font-size:1.05rem;line-height:1.3;letter-spacing:.1rem}
.aa-sem-icons .aa-sem-off{opacity:.18}
"""


def _sem_open(kind, title, tag="figcaption"):
    head = f'<figure class="aa-sem aa-sem-{kind}" data-aa-variant="semantic"><style>' + _SEM_CSS + '</style>'
    return head + (f'<figcaption>{html.escape(title)}</figcaption>' if tag == "figcaption" else "")


def _sem_close(data):
    return ('<p>' + html.escape(data["caption"]) + '</p>' if data.get("caption") else "") + '</figure>'


def _bits_semantic_html(data):
    """bits as a <table>: the title is its caption, each row starts with a row header (its label), the spans are one
    footer row whose cells span their columns."""
    esc = html.escape
    tone = lambda name: f' style="--aa-c:{_BOARD_SOLID[name]}"'
    parts = [_sem_open("bits", data["title"], tag=None), '<table><caption>' + esc(data["title"]) + '</caption><tbody>']
    for row in data["rows"]:
        parts.append('<tr><th scope="row">' + esc(row["label"]) + '</th>'
                     + "".join(f'<td{tone(cell["tone"])}>{esc(cell["text"])}</td>' for cell in row["cells"]) + '</tr>')
    parts.append('</tbody>')
    if data["spans"]:
        cells, column = [], 1
        for span in data["spans"]:
            cells += ['<td></td>'] * (span["from"] - column)
            width = span["to"] - span["from"] + 1
            cells.append(f'<td{tone(span["tone"])}' + (f' colspan="{width}"' if width > 1 else '') + f'>{esc(span["label"])}</td>')
            column = span["to"] + 1
        cells += ['<td></td>'] * (data["columns"] + 1 - column)
        parts.append('<tfoot><tr><th scope="row">範囲</th>' + "".join(cells) + '</tr></tfoot>')
    return "".join(parts) + '</table>' + _sem_close(data)


def _sequence_semantic_html(data):
    """sequence as the actors' list and an <ol> of the messages in order, each a sentence "from → to: label"."""
    esc = html.escape
    names = {actor["id"]: actor["label"] for actor in data["actors"]}
    parts = [_sem_open("sequence", data["title"]), '<ul aria-label="登場する主体">']
    parts += [f'<li style="--aa-c:{_BOARD_SOLID[actor["tone"]]}">'
              + (f'<span aria-hidden="true">{esc(actor["icon"])}</span> ' if actor["icon"] else "") + esc(actor["label"])
              + '</li>' for actor in data["actors"]]
    parts.append('</ul><ol>')
    starts = {phase["from"]: phase for phase in data["phases"]}
    for number, message in enumerate(data["messages"], 1):
        phase = starts.get(number)
        head = f'<span class="aa-sem-phase">{esc(phase["label"])}（{phase["from"]}〜{phase["to"]}）</span>' if phase else ""
        route = (names[message["from"]] + " → " + names[message["to"]] + ("（返信）" if message["reply"] else "")
                 + ("（届かない）" if message["lost"] else "") + "：")
        note = f'<small>{esc(message["note"])}</small>' if message["note"] else ""
        parts.append(f'<li data-seq-message="{number}" style="--aa-c:{_BOARD_SOLID[message["tone"]]}">'
                     + head + esc(route) + esc(message["label"]) + note + '</li>')
    return "".join(parts) + '</ol>' + _sem_close(data)


def _compare_semantic_html(data):
    """compare as two <figure>s, each side's label its figcaption, in a role=group; they stack when narrow."""
    esc = html.escape
    parts = [_sem_open("compare", data["title"]),
             '<div class="aa-sem-sides" role="group" aria-label="' + esc(data["title"], quote=True) + '">']
    for side in data["sides"]:
        parts.append(f'<figure style="--aa-c:{_BOARD_SOLID[side["tone"]]}"><figcaption>{esc(side["label"])}</figcaption>')
        body = side.get("body")
        if body and "text" in body:
            parts.append('<p>' + esc(body["text"]) + '</p>')
        elif body:
            (kind, value), = body.items()
            # A body titled like its side keeps the title for screen readers only, as in classic.
            same = " data-sem-same-title" if value["title"] == side["label"] else ""
            parts.append(f'<div{same}>' + figure_html({"schema": FIGURE_SCHEMA, "kind": kind, "data": value}) + '</div>')
        parts.append(('<p><strong>' + esc(side["verdict"]) + '</strong></p>' if side["verdict"] else '') + '</figure>')
    return "".join(parts) + '</div>' + _sem_close(data)


def _icon_array_semantic_html(data):
    """icon-array as a <meter> (lit of total) with its count in words, then the glyphs, hidden from screen readers."""
    esc = html.escape
    icon = esc(data["icon"])
    count = f'{data["lit"]}/{data["total"]}'
    words = esc(data["label"]) + f"（{count}）" if data["label"] else count
    return (_sem_open("icon-array", data["title"])
            + f'<p><meter min="0" max="{data["total"]}" value="{data["lit"]}">{count}</meter> {words}</p>'
            + '<p class="aa-sem-icons" aria-hidden="true">' + icon * data["lit"]
            + (f'<span class="aa-sem-off">{icon * (data["total"] - data["lit"])}</span>' if data["lit"] < data["total"] else "")
            + '</p>' + _sem_close(data))


_FIGURE_HTML_SEMANTIC = {"bits": _bits_semantic_html, "sequence": _sequence_semantic_html,
                         "compare": _compare_semantic_html, "icon-array": _icon_array_semantic_html}
FIGURE_VARIANTS = ("classic", "semantic")
# The variant of the outermost figure_html call while it renders, so a figure nested in it follows it.
_HTML_VARIANT = contextvars.ContextVar("ascii_artist_html_variant", default=None)


# Every <style> block a kind's HTML can carry (spec §24.1). figure_html(spec, css="none") leaves them out and the host
# page writes figure_css(...) once instead. A nested figure brings its own kind's block, so the kinds a host lists
# include the nested ones (figure_css finds them when it is given the figures). flow and the other kinds missing
# here carry no <style>: a flow fragment uses flow_fragment_css, as before.
_STRIP_CSS_ALL = (_STRIP_CSS, _STRIP_EXTRA_CSS)
_FIGURE_CSS = {"diagram": (_CARD_DIAGRAM_LINE_CSS, *_STRIP_CSS_ALL),
               "diagram-diff": (_CARD_DIAGRAM_LINE_CSS, *_STRIP_CSS_ALL),
               "card-board": (_BOARD_CSS, *_STRIP_CSS_ALL, _BOARD_GROUP_CSS, _MOCK_CSS),
               "frames": (_FRAMES_CSS, *_STRIP_CSS_ALL, _MOCK_CSS, _TABS_CSS),
               "chat-scene": (_CHAT_CSS,), "sequence": (_SEQ_CSS, _SEM_CSS), "bits": (_BITS_CSS, _SEM_CSS),
               "icon-array": (_ICONS_CSS, _SEM_CSS),
               "compare": (_COMPARE_CSS, *_STRIP_CSS_ALL, _SEM_CSS), "tree": (_TREE_CSS, _TREE_BRANCHES_CSS),
               "prompt": (_PROMPT_CSS,),
               "terminal": (_TERM_CSS, _TERM_FRAMES_CSS, _TERM_CHECKLIST_CSS, *_STRIP_CSS_ALL, _TABS_CSS),
               "algorithm": (_ALGO_CSS,), "ui-mock": (_MOCK_CSS,),
               "bento": (_BENTO_CSS, _HUB_CSS, _BENTO_HOST_CSS, _BENTO_CHECKLIST_CSS, *_STRIP_CSS_ALL, _MOCK_CSS)}
FIGURE_CSS_MODES = ("embedded", "none")
_STYLE_BLOCK = re.compile(r"<style>(.*?)</style>", re.S)


def _figure_kinds(value, found):
    """Add the kind of every figure nested in validated figure data: a {"kind", "data"} pair (panel) or a body keyed
    by its kind (frames, compare, terminal, card-board, bento, hub). An unrelated key only adds CSS, never removes."""
    if isinstance(value, dict):
        if value.get("kind") in FIGURE_KINDS and isinstance(value.get("data"), dict):
            found.add(value["kind"])
        for key, item in value.items():
            if key in FIGURE_KINDS and isinstance(item, dict):
                found.add(key)
            _figure_kinds(item, found)
    elif isinstance(value, list):
        for item in value:
            _figure_kinds(item, found)
    return found


def figure_css(kinds=None):
    """The CSS that figure_html(spec, css="none") leaves out, each block once, for a host page to write once in a
    <style> (spec §24.1). kinds: None for every kind, or kind names and figures (a figure adds its own kind and the
    kinds nested in it), or one of them. The blocks are the ones the figures embed by default, unchanged."""
    if kinds is None:
        wanted = set(FIGURE_KINDS)
    else:
        wanted = set()
        for item in [kinds] if isinstance(kinds, (str, Mapping)) else kinds:
            if isinstance(item, str):
                wanted.add(_axis_choice(item, FIGURE_KINDS, "figure kind"))
            else:
                figure = validate_figure(item)
                wanted |= _figure_kinds(figure, {figure["kind"]})
    blocks = []
    for kind in FIGURE_KINDS:
        blocks += [block for block in _FIGURE_CSS.get(kind, ()) if kind in wanted and block not in blocks]
    return "".join(blocks)


def figure_css_once(page):
    """page (one HTML document or fragment holding several figures drawn with their embedded <style>) with each
    figure_css block kept once: its first copy, in the first <style> that has it. Later copies go, and a <style>
    left empty by that goes too; the host's own rules and a block's first copy stay where they were. Use it on a
    page whose styles all apply together (no shadow roots); a figure's markup is otherwise unchanged."""
    blocks = sorted({block for kind in _FIGURE_CSS.values() for block in kind}, key=len, reverse=True)
    kept = []

    def once(match):
        css = match[1]
        for block in blocks:   # longest first: a kept block hides behind a mark, so a shorter one inside it stays
            pieces = css.split(block)
            if len(pieces) > 1:
                first = "" if block in kept else f"\0{len(kept)}\0"
                kept.extend([block] if first else [])
                css = pieces[0] + first + "".join(pieces[1:])
        css = re.sub(r"\0(\d+)\0", lambda mark: kept[int(mark[1])], css)
        return "<style>" + css + "</style>" if css.strip() or not match[1].strip() else ""
    return _STYLE_BLOCK.sub(once, page)


def figure_html(spec, *, css="embedded", variant="classic"):
    """Render the validated figure using its canonical renderer only. css="none" leaves out every <style> block
    (the nested figures' too) for a host page that writes figure_css(...) once; the markup is otherwise the same.
    variant="semantic" draws bits, sequence, compare and icon-array with standard elements (table, ol, figure,
    meter); the other kinds stay classic, and a figure nested in another follows the outer call's variant."""
    css = _axis_choice(css, FIGURE_CSS_MODES, "figure css")
    variant = _axis_choice(variant, FIGURE_VARIANTS, "figure variant")
    normalized = validate_figure(spec)
    outer = _HTML_VARIANT.get()
    active = variant if outer is None else outer
    token = _HTML_VARIANT.set(active)
    try:
        renderer = _FIGURE_HTML_SEMANTIC.get(normalized["kind"]) if active == "semantic" else None
        markup = (renderer or _FIGURE_HTML[normalized["kind"]])(normalized["data"])
    finally:
        _HTML_VARIANT.reset(token)
    return markup if css == "embedded" else _STYLE_BLOCK.sub("", markup)


def _tree_text(data, literal, styled, prefix=""):
    lines = [] if prefix else [literal(data["title"])]
    nodes = data["nodes"] if not prefix else data
    for number, node in enumerate(nodes):
        last = number == len(nodes) - 1
        words = [literal(node.get("icon", "")),
                 styled("[" + literal(node["tag"]) + "]", node.get("tone", "neutral")) if "tag" in node else "",
                 styled(literal(node["label"]), node["tone"]) if "tone" in node and "tag" not in node else literal(node["label"]),
                 "— " + literal(node["note"]) if "note" in node else ""]
        lines.append(prefix + ("└─ " if last else "├─ ") + " ".join(word for word in words if word))
        if node.get("children"):
            lines += _tree_text(node["children"], literal, styled, prefix + ("   " if last else "│  "))
    if not prefix and data.get("caption"):
        lines.append(literal(data["caption"]))
    return lines


def _prompt_text(data, literal, styled):
    lines = [literal(data["title"])] + (["→ " + literal(data["target"])] if "target" in data else [])
    lines += [f"{number}. {literal(step)}" for number, step in enumerate(data["steps"], 1)]
    lines += [styled("! " + literal(data["guard"]), "warning")] if "guard" in data else []
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _algorithm_text(data, literal, styled):
    lines = [literal(data["title"])] + [f'{key}: {literal(data[key])}' for key in ("input", "output") if key in data]
    width = len(str(len(data["lines"])))
    lines += [f'{number:>{width}} ' + (styled("▶", "accent") if line["mark"] else " ") + " "
              + "    " * line["indent"] + literal(line["text"]) for number, line in enumerate(data["lines"], 1)]
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _terminal_text(data, literal, styled, strong=lambda value: value, inner=None):
    lines = ["┌─ " + literal(data["title"])]
    if data.get("tabs"):
        # The active tab keeps a text marker ([*label*]) that does not depend on colour; ANSI also bolds it.
        # Labels escape the row's own markers (\ [ ] *) before literal() runs, so a label cannot
        # imitate a marker and a backslash already in a label differs from literal()'s \uXXXX.
        labels = [literal("".join("\\" + ch if ch in "\\[]*" else ch for ch in tab["label"]))
                  for tab in data["tabs"]]
        lines.append(" ".join("[*" + strong(label) + "*]" if tab["active"] else "[" + label + "]"
                              for tab, label in zip(data["tabs"], labels)))
    lines += ["$ " + literal(data["command"])] if "command" in data else []
    for kind, value in data.get("body", {}).items():
        if kind != "tree":
            if inner is None:
                raise ValueError(f"terminal text supports a tree body; {kind} has no text rendering yet")
            lines += _indent(inner(kind, value, untitled=value.get("title") == data["title"], inset=1), " ")
            continue
        lines += _tree_text(value["nodes"], literal, styled, prefix=" ")   # the window title stands for the body's
    for frame in data.get("frames", ()):
        lines.append("── " + literal(frame["label"]) + " ──")
        for line in frame["lines"]:
            if isinstance(line, str):
                lines.append(literal(line))
            else:
                text = strong(literal(line["text"])) if line.get("strong") else literal(line["text"])
                lines.append(styled(text, line["tone"]) if "tone" in line else text)
    lines += [f'{literal(entry["time"])}  {styled(literal(entry["actor"]), entry["tone"])}  {literal(entry["text"])}'
              for entry in data["log"]]
    if data["status"]:
        lines.append("  ".join(styled(literal(entry["key"] + " " + entry["value"]), entry["tone"]) for entry in data["status"]))
    lines += [styled(literal(entry["mark"] + " " + entry["label"]), entry["tone"]) for entry in data["legend"]]
    return lines + ([literal(data["caption"])] if data.get("caption") else []) + ["└─"]


def _term_literal(value):
    """Authored text for a terminal: Cc, Cf, Cs, Zl and Zp become JSON-style escapes, so it cannot write escape sequences or
    reorder a line. The one exception is U+200D (ZWJ) between two graphic characters: it only joins an emoji sequence
    such as a person with a laptop, never moves the cursor, so the sequence stays one glyph. A ZWJ at an edge or next
    to a space or another control is still escaped."""
    def graphic(ch):
        return unicodedata.category(ch)[0] not in "CZ"

    return "".join(ch if ch == "\u200d" and 0 < i < len(value) - 1 and graphic(value[i - 1]) and graphic(value[i + 1])
                   else json.dumps(ch, ensure_ascii=True)[1:-1]
                   if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") else ch
                   for i, ch in enumerate(value))


def _checklist_text(data, literal, styled):
    parts = [literal(data["title"])]
    if data.get("progress"):
        done, total = _checklist_counts(data)
        filled = 20 * done // total
        bar = styled("█" * filled, "success") + "░" * (20 - filled)
        parts.extend((f"{done}/{total}", "[" + bar + "]"))
    for group in data["sections"]:
        parts.extend(("", literal(group["heading"])))
        for item in group["items"]:
            symbol, _, tone = _CHECKLIST_STYLES[item["state"]]
            line = styled(symbol, tone) + " " + literal(item["label"])
            if item["note"]:
                line += " — " + literal(item["note"])
            if "url" in item:
                line += " (" + literal(item["url"]) + ")"
            parts.append(line)
    if data["caption"]:
        parts.extend(("", literal(data["caption"])))
    return parts


def _card_board_text(data, literal, styled, inner):
    parts = [literal(data["title"])]
    if data["tags"]:
        parts.append(" · ".join(map(literal, data["tags"])))
    if data.get("caption"):
        parts.append(literal(data["caption"]))
    parts.extend(styled(literal(f'{row["mark"]} {row["label"]}'), row["tone"]) for row in data["legend"])
    table = data.get("table")
    if table and table.get("title"):
        parts.append(literal(table["title"]))
    starts = {g["ids"][0]: g["label"] for g in data.get("groups", ())}
    for index, card in enumerate(data["cards"], 1):
        if card["id"] in starts:
            parts.extend(("", literal(starts[card["id"]])))
        heading = literal(card["title"])
        if data["numbered"]:
            heading = f"{index}. {heading}"
        if card["badge"]:
            heading = styled("[" + literal(card["badge"]) + "]", card["badge_tone"]) + " " + heading
        parts.extend(("", heading))
        parts.extend("  " + literal(row["text"]) for row in card["lines"])
        for kind in ("diagram", "ui-mock"):
            if kind in card:
                # The strip or mock is titled like its card (the validator gives it the card title): drawn untitled.
                parts.extend(_indent(inner(kind, card[kind], untitled=True, inset=2), "  "))
        if "href" in card:
            parts.append("  " + literal(card["href"]))
        if table:
            parts.extend("  " + literal(col["label"] + ": " + card["facts"][col["key"]])
                         for col in table["columns"])
    if data.get("footer"):
        parts.extend(("", literal(data["footer"])))
    return parts


def _icon_array_text(data, literal, styled):
    """Ten glyphs a row: lit ones are the icon, unlit ones are a middle dot, and the count line always says lit/total,
    so nothing depends on colour."""
    icon = literal(data["icon"])
    cells = [icon] * data["lit"] + ["·"] * (data["total"] - data["lit"])
    lines = [literal(data["title"])] + ["".join(cells[i:i + 10]) for i in range(0, len(cells), 10)]
    count = f'{data["lit"]}/{data["total"]}'
    lines.append(literal(data["label"]) + " — " + count if data["label"] else count)
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _indent(lines, prefix="   "):
    return [prefix + line if line else "" for line in lines]


def _frames_text(data, literal, styled, inner):
    """Frames one below another (spec §28: stacked when the row does not fit; width is a later option), each under
    its number and label like the HTML figcaption, its figure indented below."""
    lines = [literal(data["title"])]
    for number, frame in enumerate(data["frames"]):
        kind = next(key for key in _FRAME_BODIES if key in frame)
        mark = chr(0x2460 + number) + " " if data["numbered"] else ""
        duration = f' ({frame["duration_ms"]} ms)' if "duration_ms" in frame else ""
        lines.append(mark + literal(frame["label"]) + duration)
        body = frame[kind]
        lines += _indent(inner(kind, body, untitled=body.get("title") == frame["label"], inset=3))
        lines += ["   " + literal(frame["note"])] if "note" in frame else []
        if "reply" in frame:
            lines.append("   > " + literal(frame["reply"]))
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _compare_text(data, literal, styled, inner):
    """The two sides one below the other: the label in its tone between rules, the body (text or a figure) and the
    verdict indented below it."""
    lines = [literal(data["title"])]
    for side in data["sides"]:
        lines.append("── " + styled(literal(side["label"]), side["tone"]) + " ──")
        body = side.get("body")
        if body and "text" in body:
            lines.append("   " + literal(body["text"]))
        elif body:
            (kind, value), = body.items()
            lines += _indent(inner(kind, value, untitled=value.get("title") == side["label"], inset=3))
        lines += ["   → " + styled(literal(side["verdict"]), side["tone"])] if side["verdict"] else []
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _center(text, shown, width):
    """text (shown cells wide, SGR excluded) centred in width cells; the odd cell goes to the right."""
    left = (width - shown) // 2
    return " " * left + text + " " * (width - shown - left)


def _bits_text(data, literal, styled):
    """Each row as a one-line table of equal cells (its label above), cells in their tone; spans listed below as
    "from–to label" so the grouping survives without colour or alignment."""
    texts = [[literal(cell["text"]) for cell in row["cells"]] for row in data["rows"]]
    width = max(_cell_width(text) for row in texts for text in row)
    rule = "─" * (width + 2)
    lines = [literal(data["title"])]
    for row, cells in zip(data["rows"], texts):
        lines += [literal(row["label"])] if row["label"] else []
        lines.append("┌" + "┬".join([rule] * data["columns"]) + "┐")
        lines.append("│" + "│".join(_center(styled(text, cell["tone"]), _cell_width(text), width + 2)
                                    for text, cell in zip(cells, row["cells"])) + "│")
        lines.append("└" + "┴".join([rule] * data["columns"]) + "┘")
    lines += [(f'{span["from"]}–{span["to"]} ' if span["to"] > span["from"] else f'{span["from"]} ')
              + styled(literal(span["label"]), span["tone"]) for span in data["spans"]]
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _sequence_text(data, literal, styled):
    """The ladder's numbered-sentence form (spec §28, for when the actor columns do not fit): the actors in their
    tone, then each message as "n from ───▶ to  label" (a reply ╌╌▶, a lost one ───✕), phases as rule lines."""
    names = {actor["id"]: literal(actor["label"]) for actor in data["actors"]}
    lines = [literal(data["title"]),
             " · ".join(styled((literal(actor["icon"]) + " " if actor["icon"] else "") + names[actor["id"]], actor["tone"])
                       for actor in data["actors"])]
    starts = {phase["from"]: phase for phase in data["phases"]}
    for number, message in enumerate(data["messages"], 1):
        if number in starts:
            phase = starts[number]
            lines.append(f'── {literal(phase["label"])}（{phase["from"]}〜{phase["to"]}）──')
        arrow = ("╌╌▶" if message["reply"] else "──▶") if not message["lost"] else "──✕"
        lines.append(f'{number}. {names[message["from"]]} {arrow} {names[message["to"]]}  '
                     + styled(literal(message["label"]), message["tone"]))
        lines += ["   " + literal(message["note"])] if message["note"] else []
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _chat_scene_text(data, literal, styled, dim):
    """The cast on one line (with a stage, the speaker marked ▶ and the others faint, as HTML dims them), then each
    message: the speaker's name and text on the left, a right-hand message indented; "you" has no name, as in HTML."""
    people = {person["id"]: person for person in data["cast"]}
    speaker = data.get("speaker")

    def face(person):
        return (literal(person["icon"]) + " " if person["icon"] else "") + literal(person["name"])

    cast = [("▶ " + face(person) if person["id"] == speaker else dim(face(person)) if speaker else face(person))
            for person in data["cast"]]
    lines = [literal(data["title"]), " · ".join(cast)]
    for message in data["messages"]:
        name = "" if message["who"] == "you" else face(people[message["who"]]) + ": "
        lines.append(("        " if message["side"] == "right" else "") + name + literal(message["text"]))
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


def _flow_text(data, literal, styled, width=None):
    """The source cards under their label, then the numbered steps, one below another with flow()'s arrow
    (↕ for connector both); a card's note sits indented under its title. With a width every card is boxed."""
    arrow = " ↕" if data.get("connector") == "both" else " ↓"
    if width is not None:
        return _flow_boxes(data, literal, arrow, width)
    lines = [literal(data["title"]), literal(data["sources_label"])]
    for card in data["sources"]:
        lines.append(" • " + literal(card["title"]))
        lines += ["   " + literal(card["note"])] if card["note"] else []
    for number, card in enumerate(data["steps"], 1):
        lines += [arrow, f"{number}. " + literal(card["title"])]
        lines += ["   " + literal(card["note"])] if card["note"] else []
    return lines


def _flow_boxes(data, literal, arrow, width):
    """flow with a width (Ren's decision 6): each card in a rounded box, every box one width: as wide as the widest
    card needs and at most width cells. A title or note that does not fit wraps inside its box."""
    cards = [("• ", card) for card in data["sources"]] + [(f"{n}. ", card) for n, card in enumerate(data["steps"], 1)]
    needed = max(max(_cell_width(prefix + literal(card["title"])), _cell_width(prefix) + _cell_width(literal(card["note"])))
                 for prefix, card in cards)
    inner = max(min(width - 4, needed), 1)

    def box(prefix, card):
        rows = _hang(prefix, literal(card["title"]), inner)
        rows += _hang(" " * _cell_width(prefix), literal(card["note"]), inner) if card["note"] else []
        return (["╭" + "─" * (inner + 2) + "╮"] + ["│ " + row + " " * (inner - _cell_width(row)) + " │" for row in rows]
                + ["╰" + "─" * (inner + 2) + "╯"])

    lines = _wrap_cells(literal(data["title"]), width) + _wrap_cells(literal(data["sources_label"]), width)
    for prefix, card in cards[:len(data["sources"])]:
        lines += box(prefix, card)
    for prefix, card in cards[len(data["sources"]):]:
        lines += [arrow] + box(prefix, card)
    return lines


_AXIS_TRACK = 41
_AXIS_MIN_TRACK = 11
_AXIS_SYMBOLS = {"dot": "▲", "ring": "△", "cross": "✕", "diamond": "◇"}


def _axis_text(data, literal, styled, width=None):
    """The number line quantised to a 41-cell track: regions as ┄ brackets above, each row's segments as ═ (dashed ┅)
    with ●/○ ends or ◀/▶ arrows and its markers as ▲ (△ ✕ ◇ for the other symbols), then the ticked axis and its
    labels. Labelled markers are listed under their row with the exact value; unlabelled ones are not, as in HTML.
    With a width (Ren's decision 7) the track fills what the row labels leave, the labels go above their track when
    that would be shorter than 11 cells, and the other lines wrap to the width."""
    low, span = data["min"], data["max"] - data["min"]

    def at(value):
        cell = round((value - low) / span * last)
        return last - cell if data["direction"] == "rtl" else cell

    def num(value):
        return format(value, ".6g")

    def wrap(text, prefix=""):
        return [prefix + text] if width is None else _hang(prefix, text, width)

    labels = [literal(row["label"]) for row in data["rows"]]
    gutter = max(_cell_width(label) for label in labels)
    stacked = width is not None and width - gutter - 2 < _AXIS_MIN_TRACK
    pad = "" if stacked else " " * (gutter + 2)
    cells = _AXIS_TRACK if width is None else max(width - len(pad), _AXIS_MIN_TRACK)
    last = cells - 1
    lines = wrap(literal(data["title"]))
    for region in data.get("regions", ()):
        start, end = sorted((at(region["from"]), at(region["to"])))
        bracket = "[" + "┄" * max(end - start - 1, 0) + "]"
        line = pad + " " * start + styled(bracket, region["tone"]) + "  " + literal(region["label"])
        if width is not None and len(pad) + start + len(bracket) + 2 + _cell_width(literal(region["label"])) > width:
            start = min(start, cells - len(bracket))
            line = [pad + " " * start + styled(bracket, region["tone"])] + wrap(literal(region["label"]), pad)
        lines += [line.rstrip()] if type(line) is str else line
    for label, row in zip(labels, data["rows"]):
        track = [("─", "neutral")] * cells
        for seg in row["segments"]:
            start, end, tone = at(seg["from"]), at(seg["to"]), seg.get("tone", "info")
            for cell in range(min(start, end), max(start, end) + 1):
                track[cell] = ("═" if seg["style"] == "solid" else "┅", tone)
            for cell, closed, side in ((start, seg["closed_start"], "start"), (end, seg["closed_end"], "end")):
                if seg["arrow"] in (side, "both"):
                    points_left = (side == "start") == (data["direction"] == "ltr")
                    track[cell] = ("◀" if points_left else "▶", tone)
                elif seg.get("endpoints", True):
                    track[cell] = ("●" if closed else "○", tone)
        for mark in row["markers"]:
            track[at(mark["value"])] = (_AXIS_SYMBOLS[mark["symbol"]], mark["tone"])
        drawn = "".join(styled("".join(char for char, _ in run), tone)
                        for tone, run in itertools.groupby(track, lambda cell: cell[1]))
        lines += wrap(label) + [drawn] if stacked else [label + " " * (gutter - _cell_width(label) + 2) + drawn]
        lines += [line for mark in row["markers"] if mark["label"]
                  for line in wrap(literal(mark["label"]), pad + _AXIS_SYMBOLS[mark["symbol"]] + " " + num(mark["value"]) + " ")]
    ticks = sorted((at(low + span * t / data["ticks"]),
                    literal(data["tick_labels"][t]) if "tick_labels" in data else num(low + span * t / data["ticks"]))
                   for t in range(data["ticks"] + 1))
    rule = ["─"] * cells
    for cell, _ in ticks:
        rule[cell] = "┼"
    rule[0], rule[last] = "├", "┤"
    text = ""
    for cell, tick in ticks:
        start = cell - _cell_width(tick) // 2 if width is None else min(cell - _cell_width(tick) // 2, cells - _cell_width(tick))
        start = max(start, _cell_width(text) + (1 if text else 0))
        text += " " * (start - _cell_width(text)) + tick
    if width is not None and len(pad) + _cell_width(text) > width:
        packed = _pack([[(line, _cell_width(line)) for line in _hang("", tick, width - len(pad))] for _, tick in ticks],
                       width - len(pad), "  ")
        lines += [pad + "".join(rule)] + [pad + line for line in packed]
    else:
        lines += [pad + "".join(rule), (pad + text).rstrip()]
    if data.get("legend") and width is None:
        lines.append("   ".join(styled("■", item["tone"]) + " " + literal(item["label"]) for item in data["legend"]))
    elif data.get("legend"):
        entries = []
        for item in data["legend"]:
            parts = _hang("■ ", literal(item["label"]), width)
            entries.append([(styled("■", item["tone"]) + parts[0][1:], _cell_width(parts[0]))]
                           + [(line, _cell_width(line)) for line in parts[1:]])
        lines += _pack(entries, width, "   ")
    return lines + (wrap(literal(data["caption"])) if data["caption"] else [])


def _panel_text(data, literal, styled, inner):
    """The panel's figures one below another (columns side by side need width, a later option), each drawn by its
    own renderer and indented under the title, then the formula and caption."""
    lines = [literal(data["title"])]
    for child in data["figures"]:
        lines += [""] + _indent(inner(child["kind"], child["data"], inset=3))
    tail = [literal(data[key]) for key in ("formula", "caption") if data.get(key)]
    return lines + ([""] + tail if tail else [])


def _grid_term(data, literal, styled, paint):
    """grid_text's characters, each painted in its own #RRGGBB (items' color or the colors matrix): the background
    for cell_style blocks, the foreground otherwise. Without colour paint returns the text, so this is grid_text."""
    background = data.get("cell_style") == "blocks"
    if "items" in data:
        items = {item["value"]: item for item in data["items"]}
        lines = []
        for row in data["matrix"]:
            cells = []
            for v in row:
                item = items[v]
                text = item.get("glyph", item["char"])
                shown = paint(text, item["color"], background)
                # Only the coloured path escapes: without colour paint returns the text, and this stays grid_text
                # (a nested grid's plain text too). With colour, glyph and char go through literal() like other text.
                cells.append(shown if shown == text else paint(literal(text), item["color"], background))
            lines.append("".join(cells))
        return lines
    rows = [[str(v) for v in row] for row in data["matrix"]]
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    colors = data.get("colors")
    return [" ".join(paint(v.rjust(widths[i]), colors[r][i], background) if colors else v.rjust(widths[i])
                     for i, v in enumerate(row)) for r, row in enumerate(rows)]


def _diagram_text(data, literal, styled):
    """layered and adjacency: render_diagram's own text under the title. cards and strip have their own forms."""
    if data["layout"] == "cards":
        return _card_diagram_text(data, literal, styled)
    if data["layout"] == "strip":
        return _strip_text(data, literal, styled)
    value = from_dict({"nodes": data["nodes"], "edges": data["edges"]})
    text = render_diagram(value, charset=data["charset"], layout=data["layout"])
    return [literal(data["title"])] + [literal(line) for line in text.split("\n")]


def _diagram_names(data):
    """name(id): the node's label, with [id] after it when two nodes share the label (as the HTML names them)."""
    nodes = {n["id"]: n for n in data["nodes"]}
    counts = {}
    for n in nodes.values():
        counts[n["label"]] = counts.get(n["label"], 0) + 1
    return nodes, lambda identity: nodes[identity]["label"] + (f" [{identity}]" if counts[nodes[identity]["label"]] > 1 else "")


def _card_diagram_text(data, literal, styled):
    """The card grid as a list (spec §28: a large diagram becomes a nested list). Rows are separated by a blank line
    and a group's rows are indented under it. Above each card, as in HTML, every incoming edge is written as
    "source · label ↓" (⇣ when dashed) in its tone; the card is "step. icon label" in its tone, its note below."""
    nodes, name = _diagram_names(data)
    incoming = {identity: [] for identity in nodes}
    for edge in data["edges"]:
        incoming[edge["target"]].append(edge)

    def rows(raw_rows, prefix):
        lines = []
        for number, row in enumerate(raw_rows):
            lines += [""] if number else []
            for identity in row:
                node = nodes[identity]
                for edge in incoming[identity]:
                    text = name(edge["source"]) + (" · " + edge["label"] if edge["label"] else "")
                    arrow = " ⇣" if edge.get("style") == "dashed" else " ↓"
                    lines.append(prefix + styled(literal(text) + arrow, edge.get("tone", "neutral")))
                lines.append(prefix + (f'{node["step"]}. ' if "step" in node else "")
                             + (literal(node["icon"]) + " " if node["icon"] else "")
                             + styled(literal(name(identity)), node["tone"]))
                lines += [prefix + "   " + literal(node["note"])] if node["note"] else []
                lines += rows(node["rows"], prefix + "   ") if "rows" in node else []
        return lines

    return [literal(data["title"])] + rows(data["rows"], "") + ([literal(data["caption"])] if data.get("caption") else [])


_STRIP_TEXT_SHAPES = {"decision": "◇ ", "barrier": "▧ "}


def _strip_text(data, literal, styled):
    """Each stage's nodes one per line with an arrow line between stages (↓, ⇣ when dashed, with the label HTML
    shows); a box is a ┌ label … └ bracket around its members. Marks as in HTML: ▶ active, ✓ chosen, ◇ decision,
    ▧ barrier, (chip); a meter adds its shown value and a 20-cell bar (┃ at the threshold). Returns and skips
    follow as ↺ / ↷ lines."""
    nodes, name = _diagram_names(data)

    def node_lines(node, prefix):
        mark = "▶ " if node.get("active") else "✓ " if node.get("chosen") else ""
        text = mark + _STRIP_TEXT_SHAPES.get(node.get("shape"), "") \
            + (literal(node["icon"]) + " " if node["icon"] else "") + literal(node["label"])
        line = styled("(" + text + ")" if node.get("shape") == "chip" else text, node["tone"])
        if node.get("shape") == "meter":
            filled = node["value"] // 5
            cells = ["█"] * filled + ["░"] * (20 - filled)
            if "threshold" in node:
                cells[min(node["threshold"] // 5, 19)] = "┃"
            bar = "".join(cells[:filled])
            line += (" " + literal(node.get("display") or f'{node["value"]}%') + " ["
                     + (styled(bar, node["tone"]) if bar else "") + "".join(cells[filled:]) + "]"
                     + (f'（しきい値 {node["threshold"]}%）' if "threshold" in node else ""))
        lines = [prefix + line] + ([prefix + "   " + literal(node["note"])] if node["note"] else [])
        return lines + [prefix + "   ◇ " + literal(item) for item in node.get("items", ())]

    box_of = {identity: box for box in data.get("boxes", ()) for identity in box["members"]}
    stage = {identity: index for index, row in enumerate(data["rows"]) for identity in row}
    forward = [e for e in data["edges"] if not e.get("return") and not e.get("skip")]
    lines = [literal(data["title"])]
    for index, row in enumerate(data["rows"]):
        if index:
            between = [e for e in forward if stage[e["source"]] == index - 1]
            shown = next((e for e in between if e["label"]), between[0] if between else None)
            arrow = ("⇣" if shown and shown.get("style") == "dashed" else "↓") \
                + (" " + literal(shown["label"]) if shown and shown["label"] else "")
            lines.append(" " + styled(arrow, shown.get("tone", "neutral") if shown else "neutral"))
        drawn = set()
        for identity in row:
            box = box_of.get(identity)
            if box is None:
                lines += node_lines(nodes[identity], "")
            elif id(box) not in drawn:
                drawn.add(id(box))
                lines.append(styled("┌ " + literal(box["label"]), box["tone"]))
                for member in row:
                    lines += node_lines(nodes[member], "│ ") if box_of.get(member) is box else []
                lines.append(styled("└", box["tone"]))
    for edge in data["edges"]:
        if edge.get("return") or edge.get("skip"):
            text = edge["label"] or name(edge["source"]) + " → " + name(edge["target"])
            lines.append(styled(("↺ " if edge.get("return") else "↷ ") + literal(text)
                                + (f' · 上限 {edge["limit"]}回' if "limit" in edge else ""), edge.get("tone", "neutral")))
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


# Two outlines in box-drawing characters for each relation (spec §28: the formula and a few lines of picture).
# As in the SVG, intersects and overlap share a picture, and so do contains_all and proper_superset.
_SET_TEXT_ART = {
    "intersects": ("╭─────╮", "│ A ╭─┼───╮", "╰───┼─╯ B │", "    ╰─────╯"),
    "contains_all": ("╭───────────╮", "│ A ╭─────╮ │", "│   │  B  │ │", "│   ╰─────╯ │", "╰───────────╯"),
    "equal": ("╭───────╮", "│ A = B │", "╰───────╯"),
    "proper_subset": ("╭───────────╮", "│ B ╭─────╮ │", "│   │  A  │ │", "│   ╰─────╯ │", "╰───────────╯"),
    "disjoint": ("╭─────╮   ╭─────╮", "│  A  │   │  B  │", "╰─────╯   ╰─────╯"),
}
_SET_TEXT_ART["overlap"] = _SET_TEXT_ART["intersects"]
_SET_TEXT_ART["proper_superset"] = _SET_TEXT_ART["contains_all"]


def _set_relation_text(data, literal, styled):
    """The picture (A in the info tone, B in success, as the SVG fills them), the formula, then A and B named."""
    def letters(text):
        return "".join(styled(ch, "info") if ch == "A" else styled(ch, "success") if ch == "B" else ch for ch in text)

    lines = [literal(data["title"])] + [letters(row) for row in _SET_TEXT_ART[data["relation"]]]
    lines += [_SET_RELATIONS[data["relation"]][1], letters("A: ") + literal(data["a"]) + " / " + letters("B: ")
              + literal(data["b"])]
    return lines + ([literal(data["caption"])] if data.get("caption") else [])


# Box corners and sides per chrome: window is rounded with its title bar, note square, plain dashed (as the HTML).
_MOCK_TEXT_BOX = {"window": "╭╮╰╯─│├┤", "note": "┌┐└┘─│├┤", "plain": "┌┐└┘╌╎├┤", "phone": "╭╮╰╯─│├┤",
                  "browser": "╭╮╰╯─│├┤", "dialog": "╔╗╚╝═║╠╣", "handheld": "╭╮╰╯━┃├┤"}


def _ui_mock_text(data, literal, styled, dim):
    """The mock as a box sized to its widest part (no terminal width is needed): a window has its title bar above a
    rule, then each part on its own lines. A right bubble is right-aligned; buttons are [label] in their tone (▶ marks
    the cursor); a menu is its head with ▾ and its items (✓ selected); lines are faint rules; an image is [▨]
    ([✕] broken)."""
    rows = []                                          # (text, display width without SGR, right-aligned)

    def add(text, shown=None, right=False):
        rows.append((text, _cell_width(text) if shown is None else shown, right))

    for part in data["parts"]:
        kind = part["kind"]
        if kind == "text":
            add(dim(literal(part["text"])) if part.get("look") == "muted" else literal(part["text"]),
                _cell_width(literal(part["text"])))
        elif kind == "statusbar":
            add(" ".join([literal(part["time"])] + [literal(item) for item in part.get("icons", [])]))
        elif kind == "appbar":
            add(" ".join([literal(part[key]) for key in ("leading", "avatar") if key in part]
                         + [literal(part["title"])] + [literal(item) for item in part.get("actions", [])]))
        elif kind == "bubble":
            text = "「" + literal(part["text"]) + "」" + (" " + literal(part["reaction"]) if "reaction" in part else "")
            add(styled(text, part["tone"]) if "tone" in part else text, _cell_width(text),
                right=part["side"] == "right")
        elif kind == "input":
            leading = part.get("leading", part.get("icon", ""))
            add("[ " + (literal(leading) + " " if leading else "") + literal(part.get("text", ""))
                + (" " + literal(part["trailing"]) if "trailing" in part else "") + " ]")
        elif kind == "buttons":
            labels = [("[▶ " if item["mark"] else "[") + literal(item["label"]) + "]" for item in part["items"]]
            add(" ".join(styled(label, item["tone"]) for label, item in zip(labels, part["items"])),
                _cell_width(" ".join(labels)))
        elif kind == "menu":
            add(literal(part["items"][part.get("selected", 1) - 1]) + " ▾")
            for number, item in enumerate(part["items"], 1):
                add(("  ✓ " if number == part.get("selected") else "    ") + literal(item))
        elif kind == "checklist":
            for item in part["items"]:
                add(("☑ " if item["checked"] else "☐ ") + literal(item["text"]))
        elif kind == "lines":
            for _ in range(part["count"]):
                add(dim("─" * 12), 12)
        elif kind == "image":
            if part.keys() & _MOCK_LINE_ART:
                for row in _mock_line_braille(part):
                    add(row)
                if "text" in part:
                    add(literal(part["text"]))
            else:
                add(("[✕]" if part["broken"] else "[" + literal(part.get("art", "▨")) + "]")
                    + (" " + literal(part["text"]) if "text" in part else ""))
        elif kind == "chip":
            add("(" + literal(part["text"]) + ")")
        elif kind == "card":
            add(styled("▌ " + literal(part["title"]), part["tone"]), 2 + _cell_width(literal(part["title"])))
            if "text" in part:
                add("  " + literal(part["text"]))
            if "note" in part or "action" in part:
                add("  " + " · ".join(literal(part[key]) for key in ("note", "action") if key in part))
        elif kind == "fab":
            text = "[" + literal(part["icon"]) + (" " + literal(part["label"]) if "label" in part else "") + "]"
            add(styled(text, part["tone"]), _cell_width(text), right=True)
        elif kind == "canvas":
            for line in part["lines"]:
                add(styled(literal(line), part["tone"]), _cell_width(literal(line)))
            if "text" in part:
                add(literal(part["text"]))
        elif kind in ("tabs", "nav"):
            names = [(" ".join(filter(None, (literal(item["icon"]), literal(item["label"]))))) if kind == "nav"
                     else literal(item) for item in part["items"]]
            add(" ".join("[" + name + "]" if number == part["selected"] else " " + name + " "
                         for number, name in enumerate(names, 1)))
        elif kind == "segments":
            add(" | ".join("[" + literal(item) + "]" if number == part["selected"] else literal(item)
                           for number, item in enumerate(part["items"], 1)))
        elif kind == "select":
            add((literal(part["text"]) + " " if "text" in part else "")
                + " ".join("[" + literal(item) + " ▾]" for item in part["items"]))
        elif kind == "gallery":
            for item in part["items"]:
                add("[" + literal(item["art"] or "▨") + "] " + literal(item["title"])
                    + (" — " + literal(item["note"]) if item["note"] else ""))
        elif kind == "radio":
            for number, item in enumerate(part["items"], 1):
                add(("◉ " if number == part.get("selected") else "○ ") + literal(item))
        elif kind == "breadcrumb":
            add(" › ".join(literal(item) for item in part["items"]))
        elif kind == "stepper":
            add(" ─ ".join(("(✓) " if number < part["selected"] else f"[{number}] " if number == part["selected"]
                            else f"({number}) ") + literal(item) for number, item in enumerate(part["items"], 1)))
        elif kind == "pagination":
            add("‹ " + " ".join(f"[{number}]" if number == part["selected"] else str(number)
                                for number in range(1, part["count"] + 1)) + " ›")
        elif kind == "toggle":
            add(literal(part["text"]) + (" [オン ●]" if part["on"] else " [○ オフ]"))
        elif kind in ("slider", "progress"):
            at = round(part["value"] / 10)
            gauge = "├" + "─" * at + "●" + "─" * (10 - at) + "┤" if kind == "slider" else "[" + "█" * at + "░" * (10 - at) + "]"
            add((literal(part["text"]) + " " if "text" in part else "") + gauge + f" {part['value']}"
                + ("%" if kind == "progress" else ""))
        elif kind == "rating":
            add(_mock_stars(part) + (" " + literal(part["text"]) if "text" in part else ""))
        elif kind == "toast":
            rest = " " + (literal(part["icon"]) + " " if "icon" in part else "") + literal(part["text"])
            add(styled("▌", part["tone"]) + rest, 1 + _cell_width(rest))
        elif kind == "field":
            add(literal(part["label"]))
            add("[ " + literal(part.get("text", "")) + " ]")
            if "note" in part or part["invalid"]:
                add(("⚠ " if part["invalid"] else "") + literal(part.get("note", "")))
        elif kind == "rows":
            for item in part["items"]:
                add("(" + (literal(item["icon"]) or " ") + ") " + literal(item["text"])
                    + (" — " + literal(item["note"]) if item["note"] else "") + " ›")
        elif kind == "table":
            cells = [[literal(cell) for cell in row] for row in part["rows"]]
            widths = [max(_cell_width(row[col]) for row in cells) for col in range(len(cells[0]))]
            for number, row in enumerate(cells):
                add(" │ ".join(cell + " " * (width - _cell_width(cell)) for cell, width in zip(row, widths)))
                if not number:
                    rule = "─┼─".join("─" * width for width in widths)
                    add(dim(rule), _cell_width(rule))
        elif kind == "stats":
            for item in part["items"]:
                add(literal(item["value"]) + "  " + literal(item["label"]))
        elif kind == "accordion":
            for item in part["items"]:
                add(("▾ " if item["open"] else "▸ ") + literal(item["text"]))
                if item["open"]:
                    add("  " + dim("─" * 10), 12)
        else:
            rule = "── " + literal(part["text"]) + " ──" if "text" in part else "─" * 12
            add(dim(rule), _cell_width(rule))
    tl, tr, bl, br, h, v, left, right = _MOCK_TEXT_BOX[data["chrome"]]
    titled = data["chrome"] in _MOCK_TITLED
    bar = literal(data.get("window_title", ""))
    inner = max([shown for _, shown, _ in rows] + ([_cell_width(bar)] if titled else []))

    def line(text, shown, right=False):
        gap = " " * (inner - shown)
        return v + " " + (gap + text if right else text + gap) + " " + v

    lines = [literal(data["title"]), tl + h * (inner + 2) + tr]
    if titled:
        lines += [line(bar, _cell_width(bar)), left + h * (inner + 2) + right]
    lines += [line(text, shown, right) for text, shown, right in rows]
    return lines + [bl + h * (inner + 2) + br]


def _bento_text(data, literal, styled, inner):
    """grid: the cards in reading order, each its label in its tone with its body indented below. The spans only size
    the HTML grid and carry no meaning, so they are left out. hub (spec §28): the centre figure first, then the cards
    one per line as "[number] label ✓ — tag (href)", the number in the card's tone (the label when it has none)."""
    lines = [literal(data["title"])]
    if data.get("layout") == "hub":
        (kind, value), = data["center"].items()
        lines += [""] + _indent(inner(kind, value, untitled=value["title"] == data["title"], inset=3)) + [""]
        for card in data["cards"]:
            label = literal(card["label"])
            lines.append((styled("[" + literal(card["number"]) + "]", card["tone"]) + " " + label if card["number"]
                          else styled(label, card["tone"])) + (" ✓" if card["done"] else "")
                         + (" — " + literal(card["tag"]) if card["tag"] else "")
                         + (" (" + literal(card["href"]) + ")" if "href" in card else ""))
        return lines
    for card in data["cards"]:
        lines += ["", styled(literal(card["label"]), card["tone"])]
        for kind, value in card.get("body", {}).items():
            lines += _indent(inner(kind, value, untitled=value["title"] == card["label"], inset=3))
    return lines


# Kind -> terminal renderer: the text twin of _FIGURE_HTML. Each takes validate_figure's data with literal() and
# styled(text, tone) and returns lines; plain Unicode, opt-in SGR colour, no markup. A kind named in _TERM_EXTRAS
# also gets those keyword helpers (strong(text) for bold, paint(text, hex, background) for a direct colour).
_FIGURE_ANSI = {"card-board": _card_board_text, "checklist": _checklist_text, "tree": _tree_text,
                "prompt": _prompt_text, "algorithm": _algorithm_text, "terminal": _terminal_text,
                "icon-array": _icon_array_text, "grid": _grid_term, "frames": _frames_text,
                "compare": _compare_text, "bits": _bits_text, "sequence": _sequence_text,
                "chat-scene": _chat_scene_text, "flow": _flow_text,
                "axis": _axis_text, "panel": _panel_text, "diagram": _diagram_text,
                "set-relation": _set_relation_text, "ui-mock": _ui_mock_text, "bento": _bento_text,
                "text-art": _text_art_text, "diagram-diff": _diagram_diff_text}
# inner(kind, data) draws a nested, already validated figure with the same helpers (lines, not joined).
_TERM_EXTRAS = {"terminal": ("strong", "inner"), "grid": ("paint",), "frames": ("inner",), "compare": ("inner",),
                "chat-scene": ("dim",), "panel": ("inner",), "card-board": ("inner",), "ui-mock": ("dim",), "bento": ("inner",),
                "flow": ("width",), "axis": ("width",)}
_TEXT_KINDS = tuple(_FIGURE_ANSI)
_TEXT_TONE_CODES = {"neutral": 0, "accent": 35, "info": 36, "success": 32, "warning": 33, "danger": 31}
# Terminal colour levels (spec §24.3): none writes no SGR; attrs only bold; 16 is figure_text's colour (the codes
# above, neutral uncoloured); 256 and truecolor draw every tone from the theme's hex.
COLOR_LEVELS = ("none", "attrs", "16", "256", "truecolor")
_TONE_HEX = {"dark": _TERM_TONES,
             "light": {tone: re.findall(r"#[0-9a-f]{6}", value)[-1] for tone, value in _BOARD_SOLID.items()}}


def _xterm_256(hex_color):
    """Nearest xterm-256 index (the 6x6x6 cube or the 24 greys) by squared RGB distance."""
    rgb = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    steps = (0, 95, 135, 175, 215, 255)
    candidates = [(16 + 36 * r + 6 * g + b, (steps[r], steps[g], steps[b]))
                  for r in range(6) for g in range(6) for b in range(6)]
    candidates += [(232 + i, (8 + 10 * i,) * 3) for i in range(24)]
    return min(candidates, key=lambda item: (sum((a - b) ** 2 for a, b in zip(rgb, item[1])), item[0]))[0]


def _hex_16(rgb):
    """The 16-colour code for an RGB colour by hue, not by distance to xterm's palette: a muted green such as
    #27865e is still green (32), not grey. Colours with little saturation become a grey by lightness."""
    import colorsys
    hue, lightness, saturation = colorsys.rgb_to_hls(*(channel / 255 for channel in rgb))
    if saturation < .2 or lightness < .08 or lightness > .95:
        return 97 if lightness > .85 else 37 if lightness > .5 else 90
    degrees = hue * 360
    for limit, code in ((20, 31), (70, 33), (165, 32), (195, 36), (260, 34), (330, 35)):
        if degrees < limit:
            return code
    return 31


def _hex_sgr(hex_color, level, background=False):
    """SGR parameters for a direct #RRGGBB colour at a colour level (16, 256 or truecolor)."""
    rgb = tuple(int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    if level == "16":
        code = _hex_16(rgb)
        return str(code + 10 if background else code)
    lead = "48" if background else "38"
    if level == "256":
        return f"{lead};5;{_xterm_256(hex_color)}"
    return f"{lead};2;" + ";".join(map(str, rgb))


def _tone_sgr(tone, level, theme):
    if level == "16":
        return str(_TEXT_TONE_CODES[tone]) if _TEXT_TONE_CODES[tone] else ""
    hex_color = _TONE_HEX[theme][tone]
    if level == "256":
        return f"38;5;{_xterm_256(hex_color)}"
    return "38;2;" + ";".join(str(int(hex_color[i:i + 2], 16)) for i in (1, 3, 5))


def _figure_term(kind, data, level, theme="dark", width=None):
    """Lines of an already validated figure through its _FIGURE_ANSI renderer at one colour level, joined. width (or
    None) reaches the renderers that take it (_TERM_EXTRAS), less the indent of every figure it is nested in."""
    def styled(value, tone):
        code = _tone_sgr(tone, level, theme) if level not in ("none", "attrs") else ""
        return f"\x1b[{code}m{value}\x1b[0m" if code else value

    def paint(value, hex_color, background=False):
        return f"\x1b[{_hex_sgr(hex_color, level, background)}m{value}\x1b[0m" if level not in ("none", "attrs") else value

    def lines(kind, data, untitled=False, inset=0):
        """untitled: a nested figure titled like the label above it (as HTML hides that repeat) drops the title.
        inset: the cells its caller indents it by, taken off the width it may use."""
        nonlocal room
        if kind not in _FIGURE_ANSI:
            raise _figure_text_error()
        outer, room = room, None if room is None else max(room - inset, 1)
        try:
            drawn = _FIGURE_ANSI[kind]({**data, "title": ""} if untitled else data, _term_literal, styled,
                                       **{name: room if name == "width" else helpers[name]
                                          for name in _TERM_EXTRAS.get(kind, ())})
        finally:
            room = outer
        while untitled and drawn and drawn[0] == "":
            drawn = drawn[1:]
        return drawn

    room = width
    bold = level != "none"
    helpers = {"strong": lambda value: f"\x1b[1m{value}\x1b[22m" if bold else value, "paint": paint, "inner": lines,
               "dim": lambda value: f"\x1b[2m{value}\x1b[22m" if bold else value}
    return "\n".join(lines(kind, data))


def _figure_text_error():
    return ValueError("figure text requires a grid or one of " + ", ".join(kind for kind in _TEXT_KINDS if kind != "grid")
                      + "; ANSI requires one of those")


def figure_text(spec, *, color=False, width=None):
    """Render a grid as text, or a checklist, card board, tree, prompt, algorithm, terminal or icon array as text or
    opt-in ANSI SGR: the terminal twin of figure_html for the same figure."""
    if type(color) is not bool:
        raise TypeError("color must be a boolean")
    _check_width(width)
    figure = validate_figure(spec)
    kind, data = figure["kind"], figure["data"]
    if kind == "grid" and not color:
        return grid_text(data)
    if kind not in _FIGURE_ANSI:
        raise _figure_text_error()
    return _figure_term(kind, data, "16" if color else "none", width=width)


# figure_render's width (spec §24.3): None (the default) draws as before; a number of terminal cells in this range;
# "auto" is COLUMNS, else the TTY's width, else 80, kept in the range.
_WIDTH_RANGE = (20, 240)


def _check_width(width, auto=False):
    """None, an int in _WIDTH_RANGE or (where auto is allowed) "auto"; anything else raises."""
    if width is None or (auto and width == "auto"):
        return width
    if type(width) is not int:
        raise TypeError("width must be an integer" + (', "auto"' if auto else "") + " or None")
    if not _WIDTH_RANGE[0] <= width <= _WIDTH_RANGE[1]:
        raise ValueError(f"width must be {_WIDTH_RANGE[0]}..{_WIDTH_RANGE[1]} cells")
    return width


# Every target figure_render writes. html is figure_html; text and ansi are figure_text's renderers (_FIGURE_ANSI).
FIGURE_TARGETS = ("html", "ansi", "text")
_RENDER_COLORS = ("auto", "always", "never")
_RENDER_COLOR_DEPTHS = ("auto", "16", "256", "truecolor")
_RENDER_THEMES = ("dark", "light")
# Options that later phases fill in (charset, wide ambiguous characters, embedded source). Until
# then each accepts only its default.
_RENDER_PENDING = {"charset": "auto", "ambiguous": "narrow", "embed_source": False}
# C1 controls (U+009B is a one-byte CSI), bidi embeddings, overrides and isolates (U+202A-202E, U+2066-2069) and
# the Unicode line and paragraph separators can move the cursor or reorder a line in a terminal; so can the
# bidi marks U+200E, U+200F and U+061C and the byte-order mark U+FEFF (all Cf, as literal() already escapes).
_TERM_UNSAFE = dict.fromkeys([*range(0x80, 0xA0), *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x2028, 0x2029,
                              0x200E, 0x200F, 0x061C, 0xFEFF],
                             "\ufffd")


def _term_clean(text):
    """Last line of defence for terminal output: unsafe controls become U+FFFD; ESC (for SGR) and text stay."""
    return text.translate(_TERM_UNSAFE)


def _term_inputs(env=None, stream=None):
    """(environment, stream, whether it is a TTY): the only reader of os.environ and the stream's isatty."""
    env = os.environ if env is None else env
    stream = sys.stdout if stream is None else stream
    try:
        tty = bool(stream.isatty())
    except (AttributeError, ValueError):            # no isatty, or a closed stream
        tty = False
    return env, stream, tty


def _term_width(env=None, stream=None):
    """width="auto": a positive COLUMNS, else the TTY's columns, else 80; kept in _WIDTH_RANGE (spec §24.3)."""
    env, stream, tty = _term_inputs(env, stream)
    columns = env.get("COLUMNS", "")
    digits = columns.lstrip("0") if columns.isascii() and columns.isdecimal() else ""
    if digits:
        limit = _WIDTH_RANGE[1]
        # Saturate before int() so oversized environment values cannot fail conversion.
        width = limit if len(digits) > len(str(limit)) else int(digits)
    else:
        width = 80
        if tty:
            try:
                width = os.get_terminal_size(stream.fileno()).columns or 80
            except (AttributeError, ValueError, OSError):
                pass
    return min(max(width, _WIDTH_RANGE[0]), _WIDTH_RANGE[1])


def _term_env(color, color_depth, env=None, stream=None):
    """Colour level for terminal output (spec §24.3), from _term_inputs."""
    if color == "never":
        return "none"
    env, stream, tty = _term_inputs(env, stream)
    if color == "auto":
        if env.get("NO_COLOR", ""):
            return "attrs" if tty else "none"
        if env.get("TERM", "") == "dumb" or (not tty and env.get("FORCE_COLOR", "") in ("", "0")):
            return "none"
    if color_depth != "auto":
        return color_depth
    if color != "auto":
        return "16"          # always: main's 16 colours; the environment's depth is read for auto only
    if env.get("COLORTERM", "").lower() in ("truecolor", "24bit"):
        return "truecolor"
    return "256" if "256color" in env.get("TERM", "") else "16"


def _check_render_options(target, width, color, color_depth, charset, theme, ambiguous, embed_source, env, stream):
    """Validate figure_render's target and options without rendering; returns the checked (target, color)."""
    target = _axis_choice(target, FIGURE_TARGETS, "figure target")
    if color is not None:
        color = _axis_choice(color, _RENDER_COLORS, "color")
    color_depth = _axis_choice(color_depth, _RENDER_COLOR_DEPTHS, "color depth")
    theme = _axis_choice(theme, _RENDER_THEMES, "theme")
    _check_width(width, auto=True)
    given = {"charset": charset, "ambiguous": ambiguous, "embed_source": embed_source}
    for name, value in given.items():
        default = _RENDER_PENDING[name]
        if type(value) is not type(default) or value != default:
            raise ValueError(f"figure_render option {name}={value!r} is not supported yet")
    if env is not None and not isinstance(env, Mapping):
        raise TypeError("env must be a mapping")
    if target == "html" and width is not None:
        raise ValueError("width applies to the text and ansi targets only")
    if target != "ansi" and (color_depth, theme) != ("auto", "dark"):
        raise ValueError("color_depth and theme apply to the ansi target only")
    if target != "ansi" and width != "auto" and (env, stream) != (None, None):
        raise ValueError("env and stream apply to the ansi target only, or to width='auto'")
    if target == "html" and color not in (None, "auto"):
        raise ValueError("color applies to the ansi target only")
    if target == "text" and color == "always":
        raise ValueError("the text target has no colour; use the ansi target")
    return target, color


def figure_render(spec, target="html", *, width=None, color=None, color_depth="auto", charset="auto",
                  theme="dark", ambiguous="narrow", embed_source=False, env=None, stream=None):
    """Render a figure to one of FIGURE_TARGETS: html is figure_html; text is figure_text; ansi draws the same
    _FIGURE_ANSI renderers. Without color, ansi is what figure_render always gave: 16-colour SGR (color_depth picks
    another level), whatever the environment, and a kind with no ansi renderer raises figure_text's error. Only an
    explicit color="auto" reads NO_COLOR, FORCE_COLOR, TERM and the stream's TTY through _term_env. color="always" skips the
    environment checks and is 16 colours unless color_depth names another level; color="never" is the plain text. Terminal output passes through _term_clean."""
    target, color = _check_render_options(target, width, color, color_depth, charset, theme, ambiguous,
                                          embed_source, env, stream)
    if target == "html":
        return figure_html(spec)
    if width == "auto":
        width = _term_width(env, stream)
    if target == "text" or color == "never":
        return _term_clean(figure_text(spec, width=width))
    figure = validate_figure(spec)
    if figure["kind"] not in _FIGURE_ANSI:
        raise _figure_text_error()   # the same error whatever the environment, as figure_text(color=True)
    if color is None:
        level = "16" if color_depth == "auto" else color_depth
    else:
        level = _term_env(color, color_depth, env, stream)
    return _term_clean(_figure_term(figure["kind"], figure["data"], level, theme, width))


def figure_ansi(spec, **options):
    """figure_render(spec, "ansi", **options)."""
    return figure_render(spec, "ansi", **options)


def render_figure(kind, data, target="html", **options):
    """make_figure(kind, **data) rendered by figure_render to target."""
    return figure_render(make_figure(kind, **data), target, **options)


FIGURE_INPUT_FORMATS = ("json", "toon")
# The pinned pure-Python TOON codec (vendor.lock.json). It is read only for TOON input, under a private module name,
# so a toon_format the caller installed elsewhere is neither used nor replaced.
_TOON_HERE = os.path.dirname(os.path.abspath(__file__))
# Beside ascii_artist.py in a checkout or a copied vendor/ folder; installed as _ascii_artist_toon by the wheel,
# so an unrelated top-level toon_format is never used or shadowed.
_TOON_PROVIDERS = (os.path.join(_TOON_HERE, "vendor", "toon_format", "__init__.py"),
                   os.path.join(_TOON_HERE, "_ascii_artist_toon", "__init__.py"))
_TOON_INSTALLED_NAME = "_ascii_artist_toon"
_TOON_MODULE = "_ascii_artist_toon_format"


def _toon_codec():
    module = sys.modules.get(_TOON_MODULE)
    if module is not None:
        return module
    provider = next((path for path in _TOON_PROVIDERS if os.path.isfile(path)), None)
    import importlib.util
    if provider is None:
        found = importlib.util.find_spec(_TOON_INSTALLED_NAME)
        locations = list(found.submodule_search_locations or ()) if found is not None else []
        if locations and os.path.isfile(os.path.join(locations[0], "__init__.py")):
            provider = os.path.join(locations[0], "__init__.py")
    if provider is None:
        raise RuntimeError("TOON input needs vendor/toon_format (or the installed _ascii_artist_toon) beside "
                           "ascii_artist.py, or pass toon=")
    spec = importlib.util.spec_from_file_location(
        _TOON_MODULE, provider, submodule_search_locations=[os.path.dirname(provider)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[_TOON_MODULE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(_TOON_MODULE, None)
        raise
    return module


def parse_figure(source, *, input_format="json", toon=None):
    """Read one figure from JSON (exactly parse_figure_json) or TOON, then validate it. A TOON document is the
    envelope itself or the fence form: one key naming the kind, its data below. toon is a codec with toon_format's
    loads (the default is the vendored vendor/toon_format)."""
    input_format = _axis_choice(input_format, FIGURE_INPUT_FORMATS, "figure input format")
    if input_format == "json":
        if toon is not None:
            raise ValueError("toon applies to TOON input only")
        return parse_figure_json(source)
    document = _strict_json(source, name="figure", input_format="toon", toon=toon)
    if type(document) is dict and len(document) == 1 and next(iter(document)) in FIGURE_KINDS:
        (kind, data), = document.items()
        document = {"schema": FIGURE_SCHEMA, "kind": kind, "data": data}
    return validate_figure(document)


def figure_toon(spec, *, toon=None):
    """📜 The figure as TOON in the fence form parse_figure(..., input_format="toon") reads (its kind as the one key,
    its data below), refusing a figure that would not read back the same. toon is a codec with toon_format's dumps
    and loads (default: the vendored vendor/toon_format)."""
    normalized = validate_figure(spec)
    codec = toon if toon is not None else _toon_codec()
    try:
        text = codec.dumps({normalized["kind"]: normalized["data"]})
        same = parse_figure(text, input_format="toon", toon=codec) == normalized
    except (ValueError, UnicodeError, RecursionError):
        same = False
    if not same:
        raise ValueError("figure does not round-trip through TOON")
    return text if text.endswith("\n") or not text else text + "\n"


def figure_markdown(spec, *, body="json"):
    """Portable Markdown source for generic future figure requests: an ascii-figure fence holding the JSON envelope,
    or with body="toon" the figure_toon fence form (figure_fence_html reads both)."""
    body = _axis_choice(body, FIGURE_INPUT_FORMATS, "figure fence body")
    if body == "toon":
        raw = figure_toon(spec).rstrip("\n")
        if any(char in raw for char in ("\u0085", "\u2028", "\u2029")):
            raise ValueError("a TOON fence cannot hold U+0085, U+2028 or U+2029; use body='json'")
    else:
        raw = json.dumps(validate_figure(spec), ensure_ascii=False, allow_nan=False, indent=2)
        for char in ("\u0085", "\u2028", "\u2029"):
            raw = raw.replace(char, "\\u%04x" % ord(char))
    fence = "\x60" * 3
    return fence + "ascii-figure\n" + raw + "\n" + fence + "\n"


def _fence_figure(source):
    """An ascii-figure fence body: the JSON envelope when it opens with {, otherwise the TOON fence form."""
    if type(source) in (str, bytes) and source.lstrip()[:1] not in ("{", b"{", "", b""):
        return parse_figure(source, input_format="toon")
    return parse_figure_json(source)


def figure_fence_html(source):
    """Optional callback supplied to markdown's generic fence_renderers (JSON or TOON fence body)."""
    return figure_html(_fence_figure(source))


def figure_fence_renderer(target="html", **options):
    """A fence_renderers callback (fence body -> str) that renders the ascii-figure JSON fence with figure_render at
    target, for example figure_fence_renderer("ansi", color="always") for a terminal. The target and options are
    checked once here, and every call re-checks the body; figure_fence_html stays the HTML callback."""
    # The defaults are figure_render's own signature defaults, so the check here sees exactly what a call would.
    settings = {name: parameter.default for name, parameter in inspect.signature(figure_render).parameters.items()
                if parameter.kind is parameter.KEYWORD_ONLY}
    for name in options:
        if name not in settings:
            raise TypeError(f"figure_fence_renderer() got an unexpected option {name!r}")
    _check_render_options(target, **{**settings, **options})

    def render(source):
        return figure_render(_fence_figure(source), target, **options)
    return render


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
    if args.command == "flow-cards" and args.input_format == "toon":
        document = _strict_json(raw, name="flow", input_format="toon")
    else:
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


def _cli_figure(args: argparse.Namespace) -> str:
    terminal = {name: value for name, value in (("color", args.color), ("color_depth", args.color_depth),
                                                ("theme", args.theme)) if value is not None}
    if terminal and args.to != "ansi":
        raise ValueError("--color, --color-depth and --theme apply to --format ansi only")
    if args.width is not None and args.to not in ("ansi", "text"):
        raise ValueError("--width applies to --format ansi or text only")
    sized = {} if args.width is None else {"width": args.width}
    if args.css is not None and args.to != "html":
        raise ValueError("--css applies to --format html only")
    if args.variant is not None and args.to != "html":
        raise ValueError("--variant applies to --format html only")
    spec = parse_figure(_cli_figure_bytes(args.input), input_format=args.input_format)
    if args.to == "html":
        return figure_html(spec, css=args.css or "embedded", variant=args.variant or "classic")
    if args.to == "markdown":
        return figure_markdown(spec, body=args.input_format)        # 📜 the fence keeps the language it was written in
    if args.to == "json":
        return json.dumps(spec, ensure_ascii=False, indent=2, allow_nan=False)
    if args.to == "toon":
        return figure_toon(spec)
    if args.to == "text":
        return figure_render(spec, "text", **sized)
    if terminal.get("color") != "never" and spec["kind"] not in _FIGURE_ANSI:
        # The CLI names the missing renderer (spec §23) whatever the environment; figure_render keeps main's error.
        raise ValueError(f"figure kind {spec['kind']!r} has no ansi renderer")
    if "color" not in terminal:
        # Without --color the CLI keeps its earlier bytes: SGR always, 16 colours.
        terminal = {"color": "always", "color_depth": "16", **terminal}
    return figure_render(spec, "ansi", **terminal, **sized)


def _cli_width(value):
    """--width N|auto: auto, or a whole number of cells (figure_render checks the range)."""
    if value == "auto":
        return value
    if not (value.isdecimal() and value.isascii()):
        raise argparse.ArgumentTypeError("expected a whole number of cells or auto")
    return int(value)


def _enable_windows_vt(text, stream, name=None, system=None):
    """Turn on the Windows console's escape handling (os.system("")) before SGR reaches a console."""
    if (os.name if name is None else name) != "nt" or "\x1b[" not in text:
        return False
    isatty = getattr(stream, "isatty", None)
    if not callable(isatty) or not isatty():
        return False
    (os.system if system is None else system)("")
    return True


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
    preview.add_argument("--input-format", choices=FIGURE_INPUT_FORMATS, default="json",
                         help="📥 source format (default: %(default)s)")
    preview.add_argument("--figure", action="store_true",
                         help="also check the existing typed-figure contract before emitting the preview")
    axis = commands.add_parser("axis-chart", help="draw a strict JSON number-line as static SVG HTML", allow_abbrev=False)
    axis.add_argument("input", nargs="?", default="-", metavar="FILE",
                      help="UTF-8 JSON file; - reads stdin (cache files may be passed by path)")
    figure = commands.add_parser("figure", help="render a typed JSON or TOON figure", allow_abbrev=False)
    figure.add_argument("input", nargs="?", default="-", metavar="FILE",
                        help="JSON or TOON source, - reads stdin; cache files are paths")
    target = figure.add_mutually_exclusive_group()
    outputs = ("html", "ansi", "text", "json", "toon", "markdown")
    target.add_argument("--format", dest="to", choices=outputs, default="html",
                        help="output format (default: %(default)s; toon is the fence form --input-format toon reads); "
                             "--to is an alias")
    target.add_argument("--to", dest="to", choices=outputs, default="html", help=argparse.SUPPRESS)
    figure.add_argument("--input-format", choices=FIGURE_INPUT_FORMATS, default="json",
                        help="source format (default: %(default)s); toon needs the vendored codec, "
                             "and 📜 --format markdown then writes the TOON fence body")
    figure.add_argument("--color", choices=("auto", "always", "never"),
                        help="ansi only; auto reads NO_COLOR, FORCE_COLOR, TERM and the TTY (default: always, 16 colours)")
    figure.add_argument("--color-depth", choices=_RENDER_COLOR_DEPTHS,
                        help="ansi only (default: 16; auto when --color auto)")
    figure.add_argument("--theme", choices=_RENDER_THEMES, help="ansi only (default: dark)")
    figure.add_argument("--width", type=_cli_width, metavar="N|auto",
                        help="ansi and text only: terminal cells (20-240; auto reads COLUMNS, then the TTY, then 80). "
                             "Default: no width, as before")
    figure.add_argument("--css", choices=FIGURE_CSS_MODES,
                        help="html only: embedded keeps each figure's <style> (default); none leaves it out for a "
                             "page that writes figure_css() once")
    figure.add_argument("--variant", choices=FIGURE_VARIANTS,
                        help="html only: classic (default) or semantic (bits, sequence, compare and icon-array as "
                             "table, ol, figure and meter)")
    comparison = commands.add_parser("figure-diff", help="compare two card figure snapshots", allow_abbrev=False)
    comparison.add_argument("before", metavar="BEFORE")
    comparison.add_argument("after", metavar="AFTER")
    comparison.add_argument("--to", choices=("diff", "json", "html", "markdown"), default="markdown")
    comparison.add_argument("--title", default="Diagram comparison")
    comparison.add_argument("--before-label", default="Before")
    comparison.add_argument("--after-label", default="After")
    scratch = commands.add_parser("figure-template", help="create a valid scratch JSON or TOON figure",
                                  allow_abbrev=False)
    scratch.add_argument("kind", choices=FIGURE_KINDS)
    scratch.add_argument("--format", dest="template_format", choices=FIGURE_INPUT_FORMATS, default="json",
                         help="📤 output format (default: %(default)s)")
    cards = commands.add_parser("flow-cards", help="render bounded JSON cards from stdin", allow_abbrev=False)
    cards.add_argument("--format", choices=("html", "fragment", "mermaid", "markdown"), default="html",help="full page, HTML fragment, Mermaid, or ascii-flow Markdown (default: %(default)s)")
    cards.add_argument("--input-format", choices=FIGURE_INPUT_FORMATS, default="json",
                       help="📥 stdin format (default: %(default)s)")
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
                             validator=validate_figure if args.figure else None, input_format=args.input_format)
        elif args.command == "figure-template":
            spec = figure_template(args.kind)
            text = figure_toon(spec) if args.template_format == "toon" else json.dumps(spec, ensure_ascii=False,
                                                                                         indent=2)
        elif args.command == "figure":
            text = _cli_figure(args)
            _enable_windows_vt(text, sys.stdout)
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
    except (ValueError, TypeError, KeyError, RuntimeError) as exc:  # RuntimeError: no TOON codec beside the script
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
