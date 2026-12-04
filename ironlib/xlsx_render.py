"""Write a workbook, then apply Ironmate's style XML.

``min`` is the writer: ``xlsx_ooxml.write_package``, standard library only, so it
needs neither Node.js nor npm packages. ``exceljs`` writes and reads the same subset
through Node and ExcelJS and is the independent oracle for the tests.
"""
import json, tempfile
from pathlib import Path

from ironlib.ironmate_cli import run_office_node
from ironlib.xlsx_ooxml import canonicalize, write_package
from ironlib.xlsx_spec import assert_formulas_allowed

ROOT = Path(__file__).resolve().parent.parent


def write_workbook(spec, engine='min'):
    """Return xlsx bytes. ``engine`` is ``min`` (default) or ``exceljs`` (test oracle)."""
    if engine not in ('min', 'exceljs'):
        raise ValueError('engine must be min or exceljs')
    assert_formulas_allowed(spec)
    if engine == 'min':
        return canonicalize(write_package(spec), spec)
    with tempfile.TemporaryDirectory(prefix='xlsx-') as directory:
        directory = Path(directory)
        spec_path = directory / 'spec.json'
        package = directory / 'book.xlsx'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        run_office_node(ROOT, engine, engine, "write", spec_path, package,
                        operation="ExcelJS write")
        return canonicalize(package.read_bytes(), spec)


def read_workbook(payload, engine):
    """Read a workbook back through ExcelJS. The stdlib reader is ``xlsx_ooxml.read_spec``."""
    if engine != 'exceljs':
        raise ValueError('only exceljs reads through Node; use xlsx_ooxml.read_spec for the stdlib reader')
    with tempfile.TemporaryDirectory(prefix='xlsx-') as directory:
        directory = Path(directory)
        package = directory / 'book.xlsx'
        spec_path = directory / 'spec.json'
        package.write_bytes(payload)
        run_office_node(ROOT, engine, engine, "read", package, spec_path,
                        operation="ExcelJS read")
        return json.loads(spec_path.read_text(encoding='utf-8'))
