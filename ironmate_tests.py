"""Show how to run Ironmate tests.

JSON is the default so a non-human caller can take the argv list and run it.
Entries that name a need (a browser) are run directly with the printed argv.

    python -S ironmate_tests.py list
    python -S ironmate_tests.py list --text
"""
from __future__ import annotations

import importlib.util
from pathlib import Path
import json, sys

from ironlib.ironmate_cli import ToolParser, guard


def load_vendored(name, relpath):
    """Load a vendored file by path under a repo-unique name (cli_args README: Loading a vendored copy)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[0] / relpath)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


pytest_command = load_vendored("ironmate_cli_args", "vendor/cli_args.py").pytest_command

PYTHON_MARK = 'not heavy and not network'
NODE = (
    {'id': 'slides-browser', 'argv': ['node', 'tests/slides_browser.cjs'], 'needs': ['browser']},
)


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
        'node': list(NODE),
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
            for entry in data['node']:
                needs = f"  # needs {', '.join(entry['needs'])}" if entry['needs'] else ''
                print(' '.join(entry['argv']) + needs)
        else:
            print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    return guard('ironmate_tests.py', work, json_mode=False)


if __name__ == '__main__':
    raise SystemExit(main())
