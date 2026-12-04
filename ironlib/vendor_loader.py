"""Load shared modules without claiming a global vendor package."""

import importlib.util
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


def load_vendored(name, relpath):
    """Bind the repository root; delegate trusted source loading to cli_args."""
    key = "ironmate_cli_args"
    source = (_ROOT / "vendor/cli_args.py").resolve(strict=True)
    # Only bootstrap the loader provider itself. All other imports use its API.
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, source)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        try:
            spec.loader.exec_module(module)
        except BaseException:
            sys.modules.pop(key, None)
            raise
    provider = sys.modules[key]
    if Path(provider.__file__).resolve() != source:
        raise ImportError("cli_args already loaded from a different source")
    return provider.load_vendored(name, _ROOT / relpath)
