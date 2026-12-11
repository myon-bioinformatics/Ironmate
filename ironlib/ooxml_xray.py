"""OOXML relationship and root-reachability X-ray, using the shared XML and graph APIs."""

from __future__ import annotations

from pathlib import Path

from .vendor_loader import load_vendored
from .xml_structure import inspect_openxml


def ooxml_xray(source: str | Path | bytes | bytearray) -> dict:
    """Report package-wide broken links and parts unreachable from the OPC root.

    XML/ZIP limits and URI resolution belong to inspect_openxml. Only existing
    content parts and valid internal relationships form directed graph edges.
    Relationship metadata and content types are not content vertices.
    """
    if isinstance(source, (str, Path)):
        if not Path(source).is_file():
            raise ValueError(f"OOXML file not found: {source}")
    elif not isinstance(source, (bytes, bytearray)) or not source:
        raise ValueError("source must be a file path or nonempty bytes")

    inventory = inspect_openxml(source, include_relationships=True)
    entries = set(inventory["member_names"])
    content = entries - {"[Content_Types].xml"} - {
        name for name in entries if name.endswith(".rels")
    }
    issues = list(inventory["issues"])
    if "_rels/.rels" not in entries:
        issues.append({"kind": "missing_root_relationships", "part": "_rels/.rels"})

    graph = load_vendored("ironmate_onto", "vendor/onto.py").Graph()
    root = "/"  # Not a legal ZIP member; represents the package itself.
    graph.add(root, "package")
    for name in sorted(content):
        graph.add(name, "part")

    broken_targets = []
    edge_count = 0
    for part, detail in sorted(inventory["relationship_parts"].items()):
        owner = root if detail["source"] is None else detail["source"]
        if owner != root and owner not in content:
            issues.append({"kind": "missing_relationship_source", "part": part, "source": owner})
        for row in detail["relationships"]:
            if row["mode"] == "External":
                continue
            resolved = row["member"]
            if resolved is not None:
                edge_count += 1
            if resolved not in content:
                broken_targets.append({"rels": part, "target": row["target"],
                                       "resolved": resolved or ""})
                if resolved in entries:
                    issues.append({"kind": "invalid_relationship_target_part",
                                   "part": part, "target": resolved})
                continue
            if owner == root or owner in content:
                graph.link(owner, "relationship", resolved)

    graph.validate()
    reachable = set(graph.traverse(root, ("relationship",), direction="out"))
    orphan_parts = sorted(content - reachable)
    return {
        "anomaly_detected": bool(issues or broken_targets or orphan_parts),
        "total_parts": inventory["members"],
        "relationship_edges": edge_count,
        "broken_targets": broken_targets,
        "orphan_parts": orphan_parts,
        "issues": issues,
    }
