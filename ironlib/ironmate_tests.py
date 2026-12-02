"""Show how to run Ironmate tests.

JSON is the default so an automated caller can run only real, maintained test commands.
Node-based PPTX model tests run *inside* pytest; a deleted browser runner is not advertised.

    python -S ironmate.py tests list
    python -S ironmate.py tests list --text
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

if __package__ in (None, ""):
    _root = str(Path(__file__).resolve().parents[1])
    if _root not in sys.path:
        sys.path.insert(0, _root)

from ironlib.ironmate_cli import ToolParser, guard
from ironlib.vendor_loader import load_vendored

pytest_command = load_vendored("ironmate_cli_args", "vendor/cli_args.py").pytest_command

PYTHON_MARK = 'not heavy and not network'
def python_pytest_argv():
    """Current interpreter plus the default fast pytest selection."""
    return list(pytest_command((), quiet=True, extra=('-m', PYTHON_MARK)).argv)


def locked_pytest_argv():
    """Same selection through the locked dev environment, as documented for humans."""
    return ['uv', 'run', '--locked', 'python', '-m', 'pytest', '-q', '-m', PYTHON_MARK]


def catalog():
    return {
        'ok': True,
        'python': {'pytest': python_pytest_argv(), 'locked': locked_pytest_argv()},
    }


def main(argv=None):
    parser = ToolParser(prog='ironmate_tests.py', description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest='command', required=True)
    listed = commands.add_parser('list', help='print python and node test commands')
    listed.add_argument('--json', action='store_true', help='print the catalog as JSON (this is the default)')
    listed.add_argument('--text', action='store_true', help='print one argv per line')
    args = parser.parse_args(argv)

    def work():
        if args.text and args.json:
            parser.error('pass only one of --text or --json')
        data = catalog()
        if args.text:
            print(' '.join(data['python']['pytest']))
            print(' '.join(data['python']['locked']))
        else:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    return guard('ironmate_tests.py', work, json_mode=False)


if __name__ == '__main__':
    raise SystemExit(main())
