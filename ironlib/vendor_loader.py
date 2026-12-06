"""Load shared modules without claiming a global vendor package."""

import runpy
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def load_vendored(name, relpath):
    """relpath under the repository as name, through the locked cli_args (which loads and checks itself)."""
    source = _ROOT / "vendor/cli_args.py"
    load = getattr(sys.modules.get("ironmate_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
    return load("ironmate_cli_args", source).load_vendored(name, _ROOT / relpath)
