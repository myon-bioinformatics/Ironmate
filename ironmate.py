"""Unified CLI entry point for Ironmate markup and Office document tools."""
from __future__ import annotations

import argparse
import importlib
import sys

from ironlib.ironmate_cli import ToolParser

SUBCOMMANDS = {
    "inspect": ("ironlib.pptx_inspect", "Inspect PPTX text editability"),
    "layout": ("ironlib.pptx_layout", "Arrange existing native PPTX shapes"),
    "pipeline": ("ironlib.pptx_pipeline", "Convert Markdown to PPTX via Marp and inspect Open XML"),
    "replace": ("ironlib.pptx_replace", "Replace text, styles, or native shape attributes in PPTX"),
    "xlsx": ("ironlib.xlsx_csv", "Convert CSV/spec to XLSX or exchange matrix JSON and XLSX"),
    "html": ("ironlib.html_document", "Inventory, reorder and remove elements in an HTML document"),
    "xml": ("", "Extract, edit, compare and convert native XML/OOXML structures"),
    "toon": ("", "Convert JSON ⇄ TOON and check TOON documents"),
    "mathml": ("", "Check MathML and write display markup or text; write a formula line as MathML"),
    "tests": ("ironlib.ironmate_tests", "Show how to run Ironmate tests"),
}


def _build_parser() -> ToolParser:
    lines = "\n".join(f"  {name:<10} {desc}" for name, (_mod, desc) in SUBCOMMANDS.items())
    parser = ToolParser(
        prog="ironmate.py",
        tool="ironmate.py",
        description=__doc__.splitlines()[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"commands:\n{lines}\n\nRun `python -S ironmate.py <command> --help` for command options.",
    )
    parser.add_argument("command", choices=tuple(SUBCOMMANDS), help="subcommand to run")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="arguments passed to the subcommand")
    parser.add_json_flag()
    return parser


def _command(name):
    """The subcommand's entry: its module's main, or (no module named) the _NAME function of this file."""
    module = SUBCOMMANDS[name][0]
    return importlib.import_module(module).main if module else globals()[f"_{name}"]


def _toon(argv=None):
    """📜 ironmate.py toon: convert between JSON and TOON, or check that a document reads, from a file or stdin."""
    from ironlib.json_structure import _json_text, _notes, _repairs, dump_toon, fix_toon, parse_json, parse_json_or_toon
    from pathlib import Path
    import json, sys
    from ironlib.ironmate_cli import ToolParser, guard
    from ironlib.xml_structure import MAX_JSON_BYTES

    parser = ToolParser(prog="ironmate.py toon", tool="ironmate.py toon", description=_toon.__doc__)
    parser.add_argument("mode", choices=("from-json", "to-json", "check"),
                        help="from-json: JSON → TOON; to-json: JSON or TOON → JSON; check: read JSON or TOON and report its shape")
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--delimiter", choices=("comma", "tab", "pipe"), default="comma",
                        help="from-json: item and table-cell separator (default: %(default)s)")
    parser.add_argument("--list-over", type=int, metavar="CHARS",
                        help="from-json: write an inline array or table with a line longer than CHARS as a list, one item per line")
    parser.add_argument("--fix", action="store_true",
                        help="check: 🔧 write the repaired TOON (one-meaning slips only) and list each change on stderr")
    parser.add_argument("--keep-numbers", action="store_true",
                        help="to-json: write every number exactly as the source spelled it")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
        if args.source == "-":
            raw = sys.stdin.buffer.read(MAX_JSON_BYTES + 1)
        else:
            with open(args.source, "rb") as stream:
                raw = stream.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES:
            raise ValueError("input size limit exceeded")
        if args.list_over is not None and args.mode != "from-json":
            raise ValueError("--list-over applies to from-json only")
        if args.fix and args.mode != "check":
            raise ValueError("--fix applies to check only")
        if args.mode == "from-json":
            return dump_toon(parse_json(raw), delimiter={"comma": ",", "tab": "\t", "pipe": "|"}[args.delimiter],
                             list_over=args.list_over)
        if args.fix:
            fixed, notes = fix_toon(raw)
            # A JSON-looking original must still pass the mixed reader's strict
            # JSON-only boundary; the TOON parser alone can accept it as text.
            parse_json_or_toon(fixed)
            _notes(notes)
            return fixed if fixed.endswith("\n") else fixed + "\n"
        try:
            value = parse_json_or_toon(raw, preserve_numbers=args.keep_numbers and args.mode == "to-json")
        except ValueError as exc:
            if _repairs(raw):
                raise ValueError(f"{exc} (🔧 check --fix can repair it)") from None
            raise
        if args.mode == "to-json":
            return _json_text(value) + "\n"
        try:
            _notes(fix_toon(raw)[1])
        except ValueError:  # valid JSON that is not TOON has no TOON look-alikes to point at
            pass
        kind = type(value).__name__.replace("dict", "object").replace("list", "array")
        size = len(value) if isinstance(value, (dict, list)) else 1
        return json.dumps({"ok": True, "root": kind, "items": size}, ensure_ascii=False) + "\n"

    def write():
        result = work()
        data = result.encode("utf-8")
        if len(data) > MAX_JSON_BYTES:
            raise ValueError("output size limit exceeded")
        if args.output is None:
            sys.stdout.buffer.write(data)
        else:
            with args.output.open("xb") as stream:
                stream.write(data)
        return 0

    return guard("ironmate.py toon", write, json_mode=args.json)


def _xml(argv=None):
    from ironlib.xml_structure import MAX_IMPORT_SOURCES, MAX_JSON_BYTES, MAX_XML_BYTES, diff_xml, edit_ooxml_part, edit_xml, fcpxml_to_structure, inspect_openxml, nested_to_xml, read_xml_package_part, structure_to_fcpxml, structure_to_xml, xml_inventory, xml_profile, xml_to_nested, xml_to_structure
    from pathlib import Path
    import json
    import re
    from ironlib.ironmate_cli import ToolParser, guard

    parser = ToolParser(prog="ironmate.py xml", tool="ironmate.py xml", description=importlib.import_module("ironlib.xml_structure").__doc__)
    parser.add_argument("mode", choices=("extract", "edit", "diff", "to-json", "from-json", "to-toon", "from-toon", "to-nested", "from-nested", "profile", "inventory", "inspect-package", "mathml"))
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("--part", help="exact XML member of a package (not from-json, from-toon, from-nested, mathml or inspect-package)")
    parser.add_argument("--package-format", choices=("ooxml", "odf", "epub"),
                        help="package family for --part (default: ooxml)")
    parser.add_argument("--external-doctype", help="profile only: expected root of an inert external DTD")
    parser.add_argument("--fcpxml", action="store_true", help="TOON/JSON conversion: accept and emit the bare Final Cut Pro XML header")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_argument("--rules", type=Path, help="edit: 📜 TOON file with rules[N]:")
    parser.add_argument("--import-source", action="append", default=[], metavar="NAME=FILE",
                        help="edit: named XML document for import rules (repeat up to eight)")
    parser.add_argument("--against", type=Path, help="diff: compare against a second XML/package file")
    parser.add_argument("--package-output", action="store_true", help="edit: write new OOXML package instead of XML part")
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def work():
        package_format = args.package_format or "ooxml"
        if args.package_format is not None and args.part is None:
            raise ValueError("--package-format requires --part")
        if args.fcpxml and (args.mode not in ("to-toon", "from-toon", "to-json", "from-json")
                            or args.part is not None):
            raise ValueError("--fcpxml requires a standalone TOON or JSON conversion")
        read_structure = fcpxml_to_structure if args.fcpxml else xml_to_structure
        write_structure = structure_to_fcpxml if args.fcpxml else structure_to_xml
        if args.external_doctype is not None and args.mode != "profile":
            raise ValueError("--external-doctype requires profile")
        if args.package_output and package_format != "ooxml":
            raise ValueError("package output is only supported for OOXML")
        if (args.mode == "diff") != (args.against is not None):
            raise ValueError("--against is required for diff only")
        sources = {}
        if args.mode == "edit":
            if args.rules is None:
                raise ValueError("edit requires --rules")
            with args.rules.open("rb") as stream:
                config = stream.read(MAX_XML_BYTES + 1)
            if len(config) > MAX_XML_BYTES:
                raise ValueError("rules file exceeds size limit")
            from ironlib.json_structure import parse_toon

            rules = parse_toon(config)
            if type(rules) is not dict or set(rules) != {"rules"}:
                raise ValueError("expected a TOON document with only rules[N]:")
            rules = rules["rules"]
            if len(args.import_source) > MAX_IMPORT_SOURCES:
                raise ValueError("too many XML import sources")
            for item in args.import_source:
                name, separator, path = item.partition("=")
                if (not separator or not path or name in sources
                        or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", name)):
                    raise ValueError("expected unique NAME=FILE import sources")
                with Path(path).open("rb") as stream:
                    sources[name] = stream.read(MAX_XML_BYTES + 1)
                if len(sources[name]) > MAX_XML_BYTES:
                    raise ValueError("XML import source exceeds size limit")
            if args.package_output:
                if args.part is None or args.source == "-" or args.output is None:
                    raise ValueError("package output requires --part, OOXML input and --output")
                edit_ooxml_part(args.source, args.output, args.part, rules, sources=sources)
                return 0
        elif args.rules is not None or args.package_output or args.import_source:
            raise ValueError("--rules, --package-output and --import-source require edit")
        if args.mode == "inspect-package":
            if args.part is not None or args.source == "-":
                raise ValueError("inspect-package requires an OOXML package file without --part")
            raw = None
        elif args.part is not None:
            if args.mode in ("from-json", "from-toon", "from-nested", "mathml") or args.source == "-":
                raise ValueError("--part requires a package file and an XML operation")
            raw = read_xml_package_part(args.source, args.part, package_format=package_format)
        else:
            if args.mode == "extract":
                raise ValueError("extract requires --part")
            limit = (64 * 1024 if args.mode == "mathml" else
                     MAX_JSON_BYTES if args.mode in ("from-json", "from-toon") else MAX_XML_BYTES)
            if args.source == "-":
                raw = sys.stdin.buffer.read(limit + 1)
            else:
                with open(args.source, "rb") as stream:
                    raw = stream.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("input size limit exceeded")
        status = 0
        if args.mode == "inspect-package":
            report = inspect_openxml(args.source)
            status = 1 if report["issues"] else 0
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "inventory":
            result = (json.dumps(xml_inventory(raw), ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "extract":
            result = raw
        elif args.mode == "edit":
            result = edit_xml(raw, rules, sources=sources)
        elif args.mode == "diff":
            if args.part is not None:
                other = read_xml_package_part(args.against, args.part, package_format=package_format)
            else:
                with args.against.open("rb") as stream:
                    other = stream.read(MAX_XML_BYTES + 1)
            result = (json.dumps(diff_xml(raw, other), ensure_ascii=False,
                                 separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "profile":
            report = xml_profile(raw, external_doctype=args.external_doctype)
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        elif args.mode == "to-nested":
            result = xml_to_nested(raw).encode("utf-8")
        elif args.mode == "from-nested":
            result = nested_to_xml(raw.decode("utf-8"))
        elif args.mode in ("to-toon", "from-toon"):
            # 📜 The same ordered tree as to-json/from-json, written as a TOON original; structure_to_xml
            # reparses and refuses a tree that would not come back unchanged, so only round-trippable XML is written.
            from ironlib.json_structure import dump_toon, parse_toon

            result = (dump_toon(read_structure(raw)).encode("utf-8") if args.mode == "to-toon"
                      else write_structure(parse_toon(raw)))
        elif args.mode in ("mathml", "from-json"):
            from ironlib.json_structure import parse_json

            value = parse_json(raw)
            if args.mode == "mathml":
                from ironlib.mathml import formula

                result = (formula(value) + "\n").encode("utf-8")
            else:
                result = write_structure(value)
        else:
            report = read_structure(raw)
            result = (json.dumps(report, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(result) > MAX_JSON_BYTES:
            raise ValueError("output size limit exceeded")
        if args.output is None:
            sys.stdout.buffer.write(result)
        else:
            with args.output.open("xb") as stream:
                stream.write(result)
        return status

    return guard("ironmate.py xml", work, json_mode=args.json)


def _mathml(argv=None):
    """🧮 ironmate.py mathml: check MathML and write it as display markup or one line of text, or write a formula line as MathML."""
    from ironlib.mathml import _MAX_BYTES, formula_line, mathml_fence_html, mathml_text
    import sys
    from pathlib import Path

    from ironlib.ironmate_cli import ToolParser, guard

    parser = ToolParser(prog="ironmate.py mathml", tool="ironmate.py mathml", description=_mathml.__doc__)
    parser.add_argument("mode", choices=("html", "text", "line"),
                        help="html: MathML (XML or nested notation) → validated display MathML; text: the same MathML → one line "
                             "of plain text; line: a handwritten formula line (x^2 + 1/2) → display MathML")
    parser.add_argument("source", help="input file or - for stdin")
    parser.add_argument("-o", "--output", type=Path)
    parser.add_json_flag()
    args = parser.parse_args(argv)

    def write():
        if args.source == "-":
            raw = sys.stdin.buffer.read(_MAX_BYTES + 1)
        else:
            with open(args.source, "rb") as stream:
                raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("input size limit exceeded")
        source = raw.decode("utf-8")
        result = {"html": mathml_fence_html, "text": mathml_text, "line": formula_line}[args.mode](
            source.strip() if args.mode == "line" else source)
        data = (result + "\n").encode("utf-8")
        if args.output is None:
            sys.stdout.buffer.write(data)
        else:
            with args.output.open("xb") as stream:
                stream.write(data)
        return 0

    return guard("ironmate.py mathml", write, json_mode=args.json)


def main(argv=None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    if tokens and tokens[0] in SUBCOMMANDS:
        return _command(tokens[0])(tokens[1:])
    parser = _build_parser()
    args = parser.parse_args(tokens)
    return _command(args.command)(args.args)


if __name__ == "__main__":
    raise SystemExit(main())
