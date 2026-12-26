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
    "xml": ("ironlib.xml_structure", "Extract, edit, compare and convert native XML/OOXML structures"),
    "toon": ("ironlib.json_structure", "Convert JSON ⇄ TOON and check TOON documents"),
    "mathml": ("ironlib.mathml", "Check MathML and write display markup or text; write a formula line as MathML"),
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


def main(argv=None) -> int:
    tokens = list(sys.argv[1:] if argv is None else argv)
    if tokens and tokens[0] in SUBCOMMANDS:
        module = importlib.import_module(SUBCOMMANDS[tokens[0]][0])
        return module.main(tokens[1:])
    parser = _build_parser()
    args = parser.parse_args(tokens)
    module = importlib.import_module(SUBCOMMANDS[args.command][0])
    return module.main(args.args)


if __name__ == "__main__":
    raise SystemExit(main())
