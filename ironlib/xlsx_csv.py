"""Convert one or more CSV files into an xlsx workbook.

Usage:
  python -S ironmate.py xlsx -o book.xlsx --border --autofilter 売上=costs.csv メモ=notes.csv
  python -S ironmate.py xlsx --spec book.json -o book.xlsx
"""
import json
from pathlib import Path

from ironlib.json_structure import parse_json
from ironlib.xlsx_render import write_workbook
from ironlib.xlsx_spec import sheet_from_csv, workbook_from_sheets, workbook_from_spec
from ironlib.xml_structure import new_package_destination, stage_new_package


def convert_paths(sheets, *, borders=False, autofilter=False, encoding='auto'):
    """``sheets`` is a list of ``(name, path)``."""
    built = []
    report = []
    for name, path in sheets:
        path = Path(path)
        data = path.read_bytes()
        sheet = sheet_from_csv(name, data, borders=borders, autofilter=autofilter, encoding=encoding)
        report.append({
            'name': sheet['name'], 'encoding': sheet['encoding'],
            'rows': len(sheet['rows']), 'columns': len(sheet['rows'][0]),
        })
        built.append(sheet)
    return workbook_from_sheets(built), report


def write_csv_workbook(path, spec):
    path = Path(path)
    if path.suffix.lower() != '.xlsx':
        raise ValueError('output must be a .xlsx file')
    path = new_package_destination(None, path)
    with stage_new_package(path) as staged:
        staged.write_bytes(write_workbook(spec))
    return path


def _sheet_arg(value):
    name, separator, filename = value.partition('=')
    if not separator:
        path = Path(value)
        return path.stem, path
    return name, Path(filename)


def main(argv=None):
    from ironlib.ironmate_cli import ToolParser, guard
    parser = ToolParser(description='Convert CSV/spec to XLSX or exchange a labelled matrix between JSON and XLSX.', prog="ironmate.py xlsx", tool="ironmate.py xlsx")
    parser.add_argument('sheets', nargs='*', type=_sheet_arg, help='SheetName=file.csv, or a csv path')
    parser.add_argument('-o', '--output', type=Path, required=True,help="new output file (.xlsx, or .json for --matrix book.xlsx)")
    parser.add_argument('--spec', type=Path, help='JSON workbook spec; csv paths are relative to the spec file')
    parser.add_argument('--matrix', type=Path, help='labelled {z,x,y[,colors]} JSON to XLSX, or one such XLSX back to JSON')
    parser.add_argument('--border', action='store_true', help='draw a thin grid border on every cell')
    parser.add_argument('--autofilter', action='store_true', help='turn on autofilter for the used range')
    parser.add_argument('--encoding', default='auto', choices=('auto', 'utf-8', 'utf-8-sig', 'shift_jis', 'cp932'),help="CSV encoding; auto takes valid UTF-8 (with or without BOM), else CP932/Shift_JIS (default: %(default)s)")
    parser.add_json_flag()
    args = parser.parse_args(argv)
    if sum((args.spec is not None, args.matrix is not None, bool(args.sheets))) != 1:
        parser.error('provide CSV sheets, --spec or --matrix')
    if args.matrix and (args.border or args.autofilter or args.encoding != 'auto'):
        parser.error('CSV options do not apply to --matrix')

    def work():
        if args.matrix:
            from ironlib.xlsx_ooxml import read_matrix, write_matrix
            pair = (args.matrix.suffix.lower(), args.output.suffix.lower())
            target = new_package_destination(args.matrix, args.output)
            if pair == ('.json', '.xlsx'):
                matrix = parse_json(args.matrix.read_text(encoding='utf-8-sig'))
                if (not isinstance(matrix, dict)
                        or not {'z', 'x', 'y'} <= matrix.keys() <= {'z', 'x', 'y', 'colors', 'name'}):
                    raise ValueError('expected a matrix object with only z, x, y and optional colors and name')
                payload = write_matrix(matrix)
            elif pair == ('.xlsx', '.json'):
                matrix = read_matrix(args.matrix.read_bytes())
                payload = json.dumps(matrix, ensure_ascii=False, allow_nan=False).encode('utf-8')
            else:
                raise ValueError('--matrix requires .json to .xlsx or .xlsx to .json')
            with stage_new_package(target) as staged:
                staged.write_bytes(payload)
            print(json.dumps({'output': str(target), 'rows': len(matrix['y']), 'columns': len(matrix['x'])}))
            return 0
        if args.spec is not None:
            spec_data = parse_json(args.spec.read_bytes())
            spec = workbook_from_spec(spec_data, args.spec.parent)
            report = [{'name': sheet['name'], 'rows': len(sheet['rows']), 'columns': len(sheet['rows'][0])} for sheet in spec['sheets']]
        else:
            spec, report = convert_paths(args.sheets, borders=args.border, autofilter=args.autofilter, encoding=args.encoding)
        write_csv_workbook(args.output, spec)
        print(json.dumps({'output': str(args.output), 'sheets': report}, ensure_ascii=False))
        return 0

    return guard('ironmate.py xlsx', work, json_mode=args.json, extra=(RuntimeError,))

