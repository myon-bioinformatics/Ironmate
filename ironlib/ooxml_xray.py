"""OOXML relationship & part-reachability X-ray for Ironmate (stdlib only).

Scans an OOXML ZIP package (.xlsx/.docx/.pptx) and follows ``.rels`` edges
to detect broken relationship targets and unreferenced (orphan) parts.
"""

from __future__ import annotations

import io
import posixpath
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Set, Union
from xml.etree import ElementTree as ET


def _resolve_target(rels_path: str, target: str) -> str:
    """Resolve an OOXML relationship Target relative to its owning part."""
    if target.startswith("/"):
        return posixpath.normpath(target.lstrip("/"))
    # _rels/.rels lives at root; dir/_rels/foo.xml.rels owns dir/foo.xml
    rels_dir = posixpath.dirname(rels_path)
    owner_dir = posixpath.dirname(rels_dir) if posixpath.basename(rels_dir) == "_rels" else rels_dir
    joined = posixpath.join(owner_dir, target) if owner_dir else target
    return posixpath.normpath(joined)


def ooxml_xray(source: Union[str, Path, bytes]) -> Dict[str, Any]:
    """Inspect OOXML package relationships for broken targets and orphan parts."""
    if isinstance(source, (bytes, bytearray)):
        if not source:
            raise ValueError("OOXML bytes must not be empty")
        zf_ctx = zipfile.ZipFile(io.BytesIO(bytes(source)))
    elif isinstance(source, (str, Path)):
        p = Path(source)
        if not p.is_file():
            raise ValueError(f"OOXML file not found: {source}")
        zf_ctx = zipfile.ZipFile(p)
    else:
        raise ValueError("source must be a file path or bytes")

    with zf_ctx as zf:
        entries = set(zf.namelist())
        rels_files = sorted(name for name in entries if name.endswith(".rels"))
        referenced: Set[str] = set()
        broken_targets: List[Dict[str, str]] = []
        edge_count = 0

        for rels_path in rels_files:
            root = ET.fromstring(zf.read(rels_path))
            for rel in root:
                if not rel.tag.endswith("Relationship"):
                    continue
                target_mode = rel.attrib.get("TargetMode", "")
                if target_mode.lower() == "external":
                    continue
                target = rel.attrib.get("Target", "").strip()
                if not target:
                    broken_targets.append({"rels": rels_path, "target": target, "resolved": ""})
                    continue
                resolved = _resolve_target(rels_path, target)
                edge_count += 1
                referenced.add(resolved)
                if resolved not in entries:
                    broken_targets.append({"rels": rels_path, "target": target, "resolved": resolved})

        structural = {"[Content_Types].xml"} | set(rels_files)
        orphan_parts = sorted(
            name for name in entries
            if not name.endswith("/") and name not in structural and name not in referenced
        )

    return {
        "anomaly_detected": bool(broken_targets or orphan_parts),
        "total_parts": len(entries),
        "relationship_edges": edge_count,
        "broken_targets": broken_targets,
        "orphan_parts": orphan_parts,
    }
