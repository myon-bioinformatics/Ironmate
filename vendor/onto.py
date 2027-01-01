"""ONTO: canonical typed graph operations and single public CLI.

Graph, dependency_order, and execution_conformance work with this file alone.
Package-specific commands import their implementations only when invoked.

Examples:
  python -S onto.py focus graph.json food:11288 --depth 2
  python -S onto.py rotate graph.json --quarter-turns 1
  python -S onto.py mask graph.json --node food:11288 --key name
  python -S onto.py perturb graph.json --mode dangling-edge
  python -S onto.py order graph.toon --format toon   # 📜 TOON in and out
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from collections import Counter, defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Callable, Iterable

__all__ = ["CycleError", "Graph", "GraphError", "aggregate", "dependency_order",
           "execution_conformance", "main"]


class GraphError(ValueError):
    """The graph contradicts itself (one ID with two classes, a dangling edge)."""


class Graph:
    def __init__(self) -> None:
        self.nodes: dict[str, dict] = {}
        self.edges: list[tuple[str, str, str]] = []
        self._edge_set: set[tuple[str, str, str]] = set()
        self._out: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._in: dict[str, list[tuple[str, str]]] = defaultdict(list)
        self._by_type: dict[str, list[str]] = defaultdict(list)

    # ---------------------------------------------------------------- build
    def add(self, nid: str, kind: str, **props) -> str:
        """Add (or extend) a typed node; existing properties are never overwritten."""
        node = self.nodes.get(nid)
        if node is None:
            node = self.nodes[nid] = {"id": nid, "type": kind}
            self._by_type[kind].append(nid)
        elif node["type"] != kind:
            raise GraphError(f"ID collision across classes: {nid} is {node['type']} and {kind}")
        for k, v in props.items():
            node.setdefault(k, v)
        return nid

    def link(self, s: str, p: str, o: str) -> None:
        """Add the triple once; insertion order is kept for stable output."""
        e = (s, p, o)
        if e in self._edge_set:
            return
        self._edge_set.add(e)
        self.edges.append(e)
        self._out[s].append((p, o))
        self._in[o].append((p, s))

    def dangling(self) -> list[tuple[str, str, str]]:
        return [e for e in self.edges if e[0] not in self.nodes or e[2] not in self.nodes]

    def validate(self) -> None:
        bad = self.dangling()
        if bad:
            s, p, o = bad[0]
            raise GraphError(f"dangling edge {s} -{p}-> {o}")

    # ---------------------------------------------------------------- read
    def out(self, nid: str, pred: str | None = None) -> list[str]:
        return [o for p, o in self._out.get(nid, ()) if pred is None or p == pred]

    def inc(self, nid: str, pred: str | None = None) -> list[str]:
        return [s for p, s in self._in.get(nid, ()) if pred is None or p == pred]

    def out_edges(self, nid: str) -> list[tuple[str, str]]:
        return list(self._out.get(nid, ()))

    def in_edges(self, nid: str) -> list[tuple[str, str]]:
        return list(self._in.get(nid, ()))

    def of_type(self, kind: str) -> list[dict]:
        return [self.nodes[n] for n in self._by_type.get(kind, ())]

    def reverse_index(self, pred: str) -> dict[str, list[str]]:
        """object -> subjects for one predicate (e.g. ``forSource``: source -> candidates)."""
        idx: dict[str, list[str]] = defaultdict(list)
        for s, p, o in self.edges:
            if p == pred:
                idx[o].append(s)
        return dict(idx)

    def traverse(self, start: str, preds: Iterable[str] | None = None, *,
                 direction: str = "out", max_depth: int | None = None) -> list[str]:
        """Breadth-first walk from ``start`` along the given predicates only.

        ``direction`` is ``out`` (subject -> object), ``in`` or ``both``. Returns the
        reached node IDs in visit order, ``start`` excluded.
        """
        if direction not in ("out", "in", "both"):
            raise ValueError("direction must be out, in or both")
        allowed = None if preds is None else frozenset(preds)
        seen, order = {start}, []
        queue = deque([(start, 0)])
        while queue:
            nid, depth = queue.popleft()
            if max_depth is not None and depth >= max_depth:
                continue
            steps: list[tuple[str, str]] = []
            if direction in ("out", "both"):
                steps += self._out.get(nid, [])
            if direction in ("in", "both"):
                steps += self._in.get(nid, [])
            for p, nxt in steps:
                if (allowed is None or p in allowed) and nxt not in seen:
                    seen.add(nxt)
                    order.append(nxt)
                    queue.append((nxt, depth + 1))
        return order


def aggregate(items: Iterable[dict], group: str | Callable[[dict], str],
              value: str | Callable[[dict], str]) -> dict[str, Counter]:
    """``group -> Counter(value)`` with groups sorted, e.g. language -> status counts."""
    g = group if callable(group) else (lambda d, k=group: d[k])
    v = value if callable(value) else (lambda d, k=value: d[k])
    per: dict[str, Counter] = defaultdict(Counter)
    for item in items:
        per[g(item)][v(item)] += 1
    return dict(sorted(per.items()))


def dependency_order(depends_on: dict[str, Iterable[str]]) -> list[str]:
    """Nodes with their prerequisites first (``graphlib``); raises ``CycleError``."""
    ts = TopologicalSorter()
    for node in sorted(depends_on):
        ts.add(node, *sorted(depends_on[node]))
    return list(ts.static_order())


def execution_conformance(graph: Graph, observations, *, step_type: str,
                          dependency_predicate: str, verified_restorations=()):
    """Check completion evidence against explicit typed dependency IDs.

    An edge dependent -> prerequisite uses dependency_predicate. Observations
    are completion events from a caller-verified single run, in observed order.
    Independent steps can complete in either order. Restored steps require
    independently verified restoration evidence supplied by the caller.
    This function does not verify run identity, output bytes or cache contents.
    Missing observations are incomplete evidence, not proof of nonexecution.
    """
    graph.validate()
    if not isinstance(step_type, str) or not step_type:
        raise GraphError("step_type must be nonempty")
    if not isinstance(dependency_predicate, str) or not dependency_predicate:
        raise GraphError("dependency_predicate must be nonempty")
    ids = [node["id"] for node in graph.of_type(step_type)]
    if not ids or any(not isinstance(n, str) or not n for n in ids):
        raise GraphError("expected nonempty declared step IDs")
    deps = {n: set() for n in ids}
    for subject, predicate, obj in graph.edges:
        if predicate != dependency_predicate:
            continue
        if subject not in deps or obj not in deps:
            raise GraphError("dependency edge must connect declared steps")
        deps[subject].add(obj)
    dependency_order(deps)
    if isinstance(verified_restorations, (str, bytes)):
        raise ValueError("verified_restorations must be step IDs")
    verified = set(verified_restorations)
    if not verified <= deps.keys():
        raise ValueError("unknown verified restoration ID")
    seen, satisfied, findings = set(), set(), []
    for row in observations:
        if (not isinstance(row, dict) or set(row) != {"id", "status"}
                or not isinstance(row["id"], str)
                or not isinstance(row["status"], str)
                or row["status"] not in ("completed", "restored", "failed", "skipped")):
            raise ValueError("invalid completion observation")
        nid, status = row["id"], row["status"]
        if nid not in deps:
            findings.append({"id": nid, "kind": "unexpected_id"})
            continue
        if nid in seen:
            findings.append({"id": nid, "kind": "duplicate_id"})
            continue
        seen.add(nid)
        if status in ("failed", "skipped"):
            findings.append({"id": nid, "kind": status})
            continue
        if status == "restored" and nid not in verified:
            findings.append({"id": nid, "kind": "unverified_restoration"})
            continue
        missing = sorted(deps[nid] - satisfied)
        if missing:
            findings.append({"id": nid, "kind": "prerequisites_unsatisfied",
                             "prerequisites": missing})
            continue
        satisfied.add(nid)
    missing = sorted(deps.keys() - seen)
    return {"schema": "onto-execution-conformance/1",
            "complete": not missing, "passed": not missing and not findings,
            "missing_ids": missing, "satisfied_ids": sorted(satisfied),
            "findings": findings}


_OTL_URL = "https://github.com/myon-bioinformatics/OnTautoLogy.git"
_OTL_COMMIT = "2c0d12bdcb80258c261bf13849728b9a6891bde3"


def _otl(args):
    uv = shutil.which("uv")
    if uv is None:
        print("onto otl requires uv: https://docs.astral.sh/uv/", file=sys.stderr)
        return 127
    source = f"git+{_OTL_URL}@{_OTL_COMMIT}"
    if args[:1] == ["exchange"] or (args[:1] == ["entails"] and "--ttl" in args):
        source = f"ontautology[exchange] @ {source}"
    # Keep the process environment, including UV_OFFLINE, and leave all
    # standard streams attached to the caller.
    return subprocess.run(
        [uv, "tool", "run", "--from", source, "ontautology", *args], check=False
    ).returncode


def _ironmate():
    """📜 Ironmate's JSON/TOON reader and writer (vendor/ironmate, pinned in vendor.lock.json); None without it."""
    path = Path(__file__).resolve().parent / "vendor/ironmate/ironlib/json_structure.py"
    if not path.is_file():
        return None
    name = "onto_ironmate_json_structure"
    previous = sys.modules.get(name)
    if previous is not None and Path(previous.__file__).resolve() == path.resolve():
        return previous
    # A different checkout must never borrow this process's previous provider.
    spec = importlib.util.spec_from_file_location(name, path)
    module = sys.modules[name] = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if previous is None:
            del sys.modules[name]
        else:
            sys.modules[name] = previous
        raise
    return module


def _rdf_ontology():
    try:
        from ontolib import ontology
    except ModuleNotFoundError as exc:
        if exc.name != "ontolib":
            raise
        raise ValueError("Install the ONTO package to read or write RDF graphs.") from exc
    return ontology


def _read_graph(path: Path):
    """nodes/edges as JSON or TOON (JSON alone where the vendored reader is not shipped: an installed wheel), or as the Turtle that
    ``--format turtle`` writes. 🗂️ A definition whose ``graph`` entry says what its columns are is read as that graph."""
    if path.suffix.lower() in (".ttl", ".nt", ".rdf"):
        ontology = _rdf_ontology()
        return ontology.typed_graph(ontology.read_graph(path))
    text, reader = sys.stdin.read() if path == Path("-") else path.read_text(encoding="utf-8"), _ironmate()
    try:
        data = json.loads(text) if reader is None else reader.parse_json_or_toon(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{exc} (TOON input needs a source checkout with vendor/ironmate)") from exc
    if not isinstance(data, dict) or not isinstance(data.get("graph"), dict):
        return data
    try:
        from ontolib import knowledgegraph
    except ModuleNotFoundError as exc:
        if exc.name != "ontolib":
            raise
        raise ValueError("Install the ONTO package to project table definitions.") from exc
    return knowledgegraph.table_graph(data)


def _dump(result, form: str) -> str:
    """JSON (default) or TOON text of a JSON-shaped result, or a nodes/edges result as Turtle; strings (Mermaid) stay as they are."""
    if isinstance(result, str):
        return result
    if form == "turtle":
        if not isinstance(result, dict) or not {"nodes", "edges"} <= set(result):
            raise ValueError("--format turtle writes a nodes/edges graph")
        return _rdf_ontology().turtle(result).removesuffix("\n")
    if form == "json":
        return json.dumps(result, ensure_ascii=False, indent=2)
    writer = _ironmate()
    if writer is None:
        raise ValueError("--format toon needs a source checkout with vendor/ironmate")
    return writer.dump_toon(json.loads(json.dumps(result))).removesuffix("\n")


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ["exchange"]:
        try:
            from ontolib import ontology

            return ontology.main(args[1:], prog="onto exchange")
        except ModuleNotFoundError as exc:
            if exc.name == "ontolib":
                print("Install the ONTO package to use exchange.", file=sys.stderr)
                return 1
            if exc.name not in {"rdflib", "neo4j", "queryulib"}:
                raise
            print(("Set PYTHONPATH to QueRyu for queryulib.graph_query" if exc.name == "queryulib" else
                   f"Install onto-shared[exchange] to use this route (missing {exc.name})."), file=sys.stderr)
            return 1
    if args[:1] == ["otl"]:
        return _otl(args[1:])
    parser = argparse.ArgumentParser(prog="onto.py", description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("exchange", help="RDF lexical encoding and QueRyu query transport")
    commands.add_parser("otl", help="run the pinned standalone OnTautoLogy CLI")
    versions = commands.add_parser("versions", help="report the pinned OTL source")
    versions.add_argument("--json", action="store_true", help="print JSON rather than text")
    for action in ("build", "concept-view", "concept-memberships", "focus", "slice", "rotate", "mask", "perturb", "mermaid", "cycles", "order", "dependencies", "owl", "shacl"):
        cmd = commands.add_parser(action)
        cmd.add_argument("graph", type=Path, help=("RDF file (.ttl, .nt, .rdf)" if action in ("owl", "shacl") else "nodes/edges, or a definition with its graph entry, as JSON or 📜 TOON; .ttl from --format turtle; - for stdin"))
        if action != "mermaid":
            cmd.add_argument("--format", choices=("json", "toon", "turtle"), default="json", help="📤 output: json, 📜 toon or, for a graph, 🐢 turtle")
        if action == "dependencies":
            cmd.add_argument("--relation", required=True, help="inspect duplicates and alternate paths for this relation")
        if action == "shacl":
            cmd.add_argument("shapes", type=Path, help="SHACL shapes RDF file")
            cmd.add_argument("--inference", choices=("none", "rdfs", "owlrl", "both"), default="none")
            cmd.add_argument("--engine", choices=("pyshacl", "leanrdf"), default="pyshacl",
                             help="SHACL engine: pyshacl (default) or the pinned LeanRDF leanrdf-shacl binary")
            cmd.add_argument("--leanrdf-bin", help="path to leanrdf-shacl (default: LEANRDF_SHACL_BIN, LEANRDF_BIN, PATH)")
        if action == "concept-memberships":
            cmd.add_argument("--topic", action="append", help="select an existing topic ID; repeat to include more")
        if action == "focus":
            cmd.add_argument("node", help="the focus node id")
        if action in ("focus", "slice"):
            cmd.add_argument("--depth", type=int, default=1)
            cmd.add_argument("--direction", choices=("both", "in", "out"), default="both")
            cmd.add_argument("--relation", action="append")
        if action == "slice":
            cmd.add_argument("--seed", action="append", required=True)
        if action == "rotate":
            cmd.add_argument("--quarter-turns", type=int, default=1)
        if action == "mask":
            cmd.add_argument("--node", action="append")
            cmd.add_argument("--key", action="append")
            cmd.add_argument("--replacement", default="[MASKED]")
        if action == "perturb":
            cmd.add_argument("--mode", choices=("remove-edge", "reverse-edge", "dangling-edge"), default="remove-edge")
            cmd.add_argument("--edge-index", type=int, default=0)
        if action == "mermaid":
            cmd.add_argument("--focus")
    if not args:
        parser.print_help()
        return 0
    args = parser.parse_args(args)
    if args.action == "versions":
        if args.json:
            print(json.dumps({"otl": {"repository": _OTL_URL, "commit": _OTL_COMMIT}}))
        else:
            print(f"otl {_OTL_URL}@{_OTL_COMMIT}")
        return 0
    try:
        if args.action in ("owl", "shacl"):
            if args.action == "shacl" and args.engine == "leanrdf":
                # File paths go straight to the binary; no rdflib needed.
                from ontolib import shacl
                result = shacl.check(args.graph, args.shapes, inference=args.inference,
                                     engine="leanrdf", binary=args.leanrdf_bin)
                print(_dump(result, args.format))
                # 0 conforms / 1 violation / 2 engine input error or missing binary.
                return 2 if result.get("error") else (0 if result["conforms"] else 1)
            from ontolib import ontology
            rdf = ontology.read_graph(args.graph)
            if args.action == "owl":
                print(_dump(ontology.named_axioms(rdf), args.format))
                return 0
            from ontolib import shacl
            result = shacl.check(rdf, ontology.read_graph(args.shapes), inference=args.inference)
            print(_dump(result, args.format))
            # 0 conforms / 1 violation / 2 input error (unknown sh: term).
            return 2 if result.get("error") else (0 if result["conforms"] else 1)
        from ontolib import knowledgegraph as kg

        graph = _read_graph(args.graph)
        if args.action == "build":
            result = kg.build_graph(graph["nodes"], graph["edges"], schema=graph.get("schema"))
        elif args.action == "concept-view":
            result = kg.concept_view(graph)
        elif args.action == "concept-memberships":
            result = kg.concept_memberships(graph, topics=args.topic)
        elif args.action == "focus":
            result = kg.slice_graph(graph, args.node, depth=args.depth, direction=args.direction, relations=args.relation)
        elif args.action == "slice":
            result = kg.slice_graph(graph, args.seed, depth=args.depth, direction=args.direction, relations=args.relation)
        elif args.action == "rotate":
            result = kg.rotate_graph(graph, quarter_turns=args.quarter_turns)
        elif args.action == "mask":
            result = kg.mask_graph(graph, node_ids=args.node, keys=args.key or ("name", "label"), replacement=args.replacement)
        elif args.action == "perturb":
            result = kg.perturb_graph(graph, mode=args.mode, edge_index=args.edge_index)
        elif args.action == "mermaid":
            from ontolib import relation_mermaid  # 🕸️ DRAgoWing's, pinned in vendor.lock.json
            result = relation_mermaid.graph_mermaid(graph, focus=args.focus)
        elif args.action == "cycles":
            from ontolib.graph_algorithms import relation_cycles
            result = relation_cycles(graph["edges"])
        elif args.action == "dependencies":
            from ontolib.graph_algorithms import dependency_report
            result = dependency_report(graph, relation=args.relation)
        else:
            from ontolib.graph_algorithms import topological_order
            result = topological_order(graph["edges"])
        text = _dump(result, getattr(args, "format", "json"))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, ImportError, json.JSONDecodeError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
