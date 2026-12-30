"""CSV bytes to a canonical workbook spec.

Encodings are detected here. The workbook file stores Unicode, so Excel does
not have to guess Shift_JIS when it opens the xlsx.
"""
import csv, io, math, re
from pathlib import Path

_UNSUPPORTED = {'merge', 'merges', 'mergeCells', 'image', 'images', 'drawing', 'conditional', 'conditionalFormatting'}
_ALIGN = {'left', 'center', 'right'}
_ENCODINGS = ('auto', 'utf-8', 'utf-8-sig', 'shift_jis', 'cp932')
_NUMBER = re.compile(r'-?(?:0|[1-9]\d*)(?:\.\d+)?\Z')
_ADDRESS = re.compile(r'([A-Z]+)([1-9]\d*)\Z')
_CELL_REF = re.compile(r'\$?[A-Z]{1,3}\$?[1-9][0-9]{0,6}\Z')
# Only pure calculations over workbook cells/literals. Unknown functions,
# including future Excel functions, remain outside the subset.
_FUNCTIONS = frozenset({
    'ABS', 'AND', 'AVERAGE', 'CONCAT', 'COUNT', 'COUNTA', 'COUNTIF',
    'DATE', 'IF', 'IFERROR', 'INT', 'LEFT', 'LEN', 'LOWER', 'MAX', 'MID',
    'MIN', 'MOD', 'NOT', 'OR', 'POWER', 'PRODUCT', 'RIGHT', 'ROUND',
    'ROUNDDOWN', 'ROUNDUP', 'SQRT', 'SUBSTITUTE', 'SUM', 'SUMIF', 'TEXT',
    'TRIM', 'UPPER', 'VALUE',
})
_FORMULA_TOKEN = re.compile(
    r'(?P<string>"(?:[^"]|"")*")|'
    r"(?P<sheet>'(?:[^']|'')*')|"
    r'(?P<number>(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?)|'
    r'(?P<name>[$A-Za-z_][$A-Za-z_0-9.]*)|'
    r'(?P<op><>|<=|>=|[+*/^&=<>%,():!\-])'
)
_CONSTANTS = frozenset({'TRUE', 'FALSE'})
_RGB = re.compile(r'#[0-9A-Fa-f]{6}\Z')


def cell_fill(value):
    """Normalize an explicit solid paint to ``#RRGGBB``; ``None``/``''`` mean no paint."""
    if value in (None, ''):
        return ''
    if not isinstance(value, str) or not _RGB.fullmatch(value):
        raise ValueError('cell fill must be #RRGGBB')
    return value.upper()


def parse_delimited_rows(source, *, delimiter=','):
    """Read CSV/TSV text or a text stream, retaining fields and record order."""
    if delimiter not in (',', '\t'):
        raise ValueError('delimiter must be comma or tab')
    stream = io.StringIO(source, newline='') if isinstance(source, str) else source
    try:
        return list(csv.reader(stream, delimiter=delimiter, strict=True))
    except csv.Error as exc:
        raise ValueError(f'invalid delimited text: {exc}') from exc


def format_delimited_rows(rows, *, delimiter=','):
    """Write CSV/TSV with LF record endings and the standard CSV quoting rules."""
    if delimiter not in (',', '\t'):
        raise ValueError('delimiter must be comma or tab')
    buffer = io.StringIO(newline='')
    csv.writer(buffer, delimiter=delimiter, lineterminator='\n').writerows(rows)
    return buffer.getvalue()


def decode_csv_bytes(data, encoding='auto'):
    """Return ``(text, encoding)``.

    UTF-8, with or without a BOM, wins when the bytes are valid UTF-8. That is
    the file Excel on Japanese Windows otherwise opens as Shift_JIS. Invalid
    UTF-8 is decoded as Shift_JIS or CP932. When those two disagree, CP932
    (the Windows mapping Excel writes) is used.
    """
    if encoding not in _ENCODINGS:
        raise ValueError('encoding must be auto, utf-8, utf-8-sig, shift_jis, or cp932')
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError('CSV input must be bytes')
    data = bytes(data)
    if encoding != 'auto':
        try:
            return data.decode(encoding), encoding
        except UnicodeDecodeError as exc:
            raise ValueError(f'CSV is not valid {encoding}') from exc
    if data.startswith(b'\xef\xbb\xbf'):
        try:
            return data.decode('utf-8-sig'), 'utf-8-sig'
        except UnicodeDecodeError as exc:
            raise ValueError('CSV is not valid UTF-8 with BOM') from exc
    try:
        return data.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        pass
    shift = cp = None
    try:
        shift = data.decode('shift_jis')
    except UnicodeDecodeError:
        pass
    try:
        cp = data.decode('cp932')
    except UnicodeDecodeError:
        pass
    if shift is None and cp is None:
        raise ValueError('CSV encoding is not UTF-8, UTF-8 with BOM, Shift_JIS, or CP932')
    if cp is None:
        return shift, 'shift_jis'
    if shift is None or shift != cp:
        return cp, 'cp932'
    return shift, 'shift_jis'


def column_name(index):
    if index < 1:
        raise ValueError('column index starts at 1')
    name = ''
    while index:
        index, rem = divmod(index - 1, 26)
        name = chr(65 + rem) + name
    return name


def parse_address(address):
    match = _ADDRESS.fullmatch(str(address).strip().upper())
    if not match:
        raise ValueError(f'cell address {address!r} is invalid')
    column = 0
    for char in match.group(1):
        column = column * 26 + ord(char) - 64
    return int(match.group(2)), column


def _reject(value):
    if isinstance(value, dict):
        found = _UNSUPPORTED.intersection(value)
        if found:
            name = sorted(found)[0]
            raise ValueError(f'{name} is outside the xlsx subset')
        for item in value.values():
            _reject(item)
    elif isinstance(value, list):
        for item in value:
            _reject(item)


def _number(text):
    if not _NUMBER.fullmatch(text):
        return None
    digits = text[1:] if text.startswith('-') else text
    whole = digits.split('.', 1)[0]
    if len(whole) > 15:
        return None
    if '.' in text:
        number = float(text)
        if number.is_integer():
            return int(number)
        return number
    return int(text)


def _reject_formula():
    raise ValueError('formula is outside the xlsx subset')


def _check_formula(formula, *, sheet_names=None, local_reference=None):
    """Validate the entire documented expression grammar without evaluating it.

    Commas only separate function arguments; colons only join cell references.
    Sheet-qualified references are local: paths, URLs and external books are
    rejected. Names cannot resolve to defined names, add-ins or arbitrary calls.
    """
    if not isinstance(formula, str) or not formula or len(formula) > 8192:
        _reject_formula()
    if any(ord(char) < 32 for char in formula):
        _reject_formula()
    tokens = []
    spans = []
    replacements = []
    index = 0
    while index < len(formula):
        if formula[index] == ' ':
            index += 1
            continue
        match = _FORMULA_TOKEN.match(formula, index)
        if not match:
            _reject_formula()
        tokens.append((match.lastgroup, match.group()))
        spans.append(match.span())
        index = match.end()
    tokens.append(('end', ''))
    position = 0

    def peek():
        return tokens[position][1]

    def take(value):
        nonlocal position
        if peek() != value:
            _reject_formula()
        position += 1

    def reference():
        nonlocal position
        kind, value = tokens[position]
        if kind not in ('name', 'sheet'):
            _reject_formula()
        if tokens[position + 1][1] == '!':
            if local_reference is not None:
                _reject_formula()
            name = value[1:-1].replace("''", "'") if kind == 'sheet' else value
            if (not name or len(name) > 31 or any(char in name for char in '\\/?*[]:|')
                    or name.startswith("'") or name.endswith("'")):
                _reject_formula()
            if sheet_names is not None and name.casefold() not in sheet_names:
                _reject_formula()
            position += 2
            kind, value = tokens[position]
        if kind != 'name' or not _CELL_REF.fullmatch(value.upper()):
            _reject_formula()
        row, column = parse_address(value.replace('$', ''))
        if row > 1048576 or column > 16384:
            _reject_formula()
        if local_reference is not None:
            replacements.append((*spans[position], local_reference(value, row, column)))
        position += 1

    def operand(depth):
        nonlocal position
        if depth > 64:
            _reject_formula()
        while peek() in ('+', '-'):
            position += 1
        kind, value = tokens[position]
        if value == '(':
            position += 1
            expression(depth + 1)
            take(')')
        elif kind == 'name' and tokens[position + 1][1] == '(':
            if value.upper() not in _FUNCTIONS:
                _reject_formula()
            position += 2
            if peek() != ')':
                expression(depth + 1)
                while peek() == ',':
                    position += 1
                    expression(depth + 1)
            take(')')
        elif kind in ('string', 'number'):
            position += 1
        elif kind == 'name' and value.upper() in _CONSTANTS and tokens[position + 1][1] != '!':
            position += 1
        else:
            reference()
            if peek() == ':':
                position += 1
                reference()
        while peek() == '%':
            position += 1

    def expression(depth):
        nonlocal position
        operand(depth)
        # Precedence is Excel's job; validation only needs alternating operands
        # and operators. This never rewrites the user's formula.
        while peek() in ('+', '-', '*', '/', '^', '&', '=', '<>', '<=', '>=', '<', '>'):
            position += 1
            operand(depth)

    expression(0)
    if tokens[position][0] != 'end':
        _reject_formula()
    for start, end, value in reversed(replacements):
        formula = formula[:start] + value + formula[end:]
    return formula


def assert_formulas_allowed(spec):
    """Apply the same policy to canonical specs before either writer runs."""
    sheet_names = {sheet['name'].casefold() for sheet in spec.get('sheets') or []}
    for sheet in spec.get('sheets') or []:
        for row in sheet.get('rows') or []:
            for cell in row:
                if not cell or 'f' not in cell:
                    continue
                _check_formula(cell['f'], sheet_names=sheet_names)


def _cell_from_field(text, column, *, borders):
    if column.get('clear'):
        style_border = False
        num_fmt = None
        align = None
    else:
        style_border = borders and column.get('border', True) is not False
        num_fmt = column.get('numFmt')
        align = column.get('align')
        if align is not None and align not in _ALIGN:
            raise ValueError('align must be left, center, or right')
        if num_fmt is not None and not isinstance(num_fmt, str):
            raise ValueError('numFmt must be a format string')
    cell = {}
    if text.startswith('='):
        formula = _check_formula(text[1:].strip())
        if not formula:
            raise ValueError('a formula cell is empty')
        cell['f'] = formula
    elif text != '':
        number = _number(text)
        cell['v'] = text if number is None else number
    if num_fmt and ('v' in cell or 'f' in cell) and not (isinstance(cell.get('v'), str) and num_fmt != '@'):
        cell['z'] = num_fmt
    if align and ('v' in cell or 'f' in cell):
        cell['align'] = align
    if style_border:
        cell['border'] = 'thin'
    return cell or None


def _rectangular(rows):
    if not rows or not any(any(field != '' for field in row) for row in rows):
        raise ValueError('CSV has no cells')
    width = max(len(row) for row in rows)
    if width < 1 or width > 256 or len(rows) > 10000:
        raise ValueError('CSV must be 1..256 columns and at most 10000 rows')
    return [row + [''] * (width - len(row)) for row in rows]


def _check_sheet_name(name):
    if not isinstance(name, str) or not name or len(name) > 31:
        raise ValueError('sheet name must be 1..31 characters')
    if any(char in name for char in '\\/?*[]:'):
        raise ValueError(f'sheet name {name!r} contains a character Excel rejects')
    return name


def sheet_from_csv(name, data, *, borders=False, autofilter=False, columns=None, formulas=None, encoding='auto'):
    """Build one sheet from CSV bytes or text."""
    if isinstance(data, str):
        text, detected = data, 'utf-8'
    else:
        text, detected = decode_csv_bytes(data, encoding)
    table = _rectangular(parse_delimited_rows(text))
    styles = list(columns or [])
    for column in styles:
        if not isinstance(column, dict):
            raise ValueError('column format must be an object')
        _reject(column)
    grid = []
    for row in table:
        grid.append([
            _cell_from_field(field, styles[index] if index < len(styles) else {}, borders=borders)
            for index, field in enumerate(row)
        ])
    for item in formulas or []:
        if not isinstance(item, dict) or 'cell' not in item or 'formula' not in item:
            raise ValueError('formula entries need cell and formula')
        _reject(item)
        formula = str(item['formula']).strip()
        if formula.startswith('='):
            formula = formula[1:].strip()
        formula = _check_formula(formula)
        if not formula:
            raise ValueError('a formula cell is empty')
        row_number, column = parse_address(item['cell'])
        if row_number > len(grid) or column > len(grid[0]):
            raise ValueError(f'formula {item["cell"]} is outside the CSV')
        current = dict(grid[row_number - 1][column - 1] or {})
        current.pop('v', None)
        current['f'] = formula
        grid[row_number - 1][column - 1] = current or None
    sheet = {'name': _check_sheet_name(name), 'rows': grid, 'encoding': detected}
    if autofilter:
        sheet['autofilter'] = f'A1:{column_name(len(grid[0]))}{len(grid)}'
    return sheet


def canonical_sheet(sheet):
    """Drop the encoding tag. Cell objects keep only stored fields."""
    rows = []
    for row in sheet['rows']:
        line = []
        for cell in row:
            if not cell:
                line.append(None)
                continue
            item = {}
            if 'f' in cell:
                item['f'] = cell['f']
            elif 'v' in cell:
                item['v'] = cell['v']
            if cell.get('z'):
                item['z'] = cell['z']
            if cell.get('align'):
                item['align'] = cell['align']
            if cell.get('border'):
                item['border'] = cell['border']
            fill = cell_fill(cell.get('fill'))
            if fill:
                item['fill'] = fill
            line.append(item or None)
        rows.append(line)
    result = {'name': sheet['name'], 'rows': rows}
    if sheet.get('autofilter'):
        result['autofilter'] = sheet['autofilter']
    return result


def workbook_from_sheets(sheets):
    names = [sheet['name'] for sheet in sheets]
    if len(names) != len(set(names)):
        raise ValueError('sheet names must be unique')
    if not sheets:
        raise ValueError('at least one sheet is required')
    return {'sheets': [canonical_sheet(sheet) for sheet in sheets]}


def workbook_from_spec(spec, base):
    """Load a JSON spec. CSV paths are relative to ``base``."""
    if not isinstance(spec, dict):
        raise ValueError('workbook spec must be an object')
    _reject(spec)
    sheets = spec.get('sheets')
    if not isinstance(sheets, list) or not sheets:
        raise ValueError('at least one sheet is required')
    built = []
    base = Path(base)
    for entry in sheets:
        if not isinstance(entry, dict) or 'name' not in entry:
            raise ValueError('each sheet needs a name')
        borders = bool(entry['borders']) if 'borders' in entry else bool(spec.get('borders'))
        autofilter = bool(entry['autofilter']) if 'autofilter' in entry else bool(spec.get('autofilter'))
        if 'csv' in entry and 'rows' in entry:
            raise ValueError('use either csv or rows, not both')
        if 'csv' in entry:
            path = base / entry['csv']
            data = path.read_bytes()
        elif 'rows' in entry:
            data = format_delimited_rows(entry['rows'])
        else:
            raise ValueError(f'sheet {entry["name"]!r} needs csv or rows')
        built.append(sheet_from_csv(
            entry['name'], data, borders=borders, autofilter=autofilter,
            columns=entry.get('columns'), formulas=entry.get('formulas'),
            encoding=entry.get('encoding', spec.get('encoding', 'auto')),
        ))
    return workbook_from_sheets(built)


def _matrix_formula(formula, height, width, *, to_excel):
    """Translate only parsed local references, not exponents, functions or strings.

    The matrix uses A1 for its top-left datum; the labelled worksheet uses B2.
    Absolute and cross-sheet references are not part of the matrix expression
    contract. The matrix's evaluator, not this translator, determines values.
    """
    def reference(value, row, col):
        if '$' in value:
            raise ValueError('absolute references are outside the matrix subset')
        offset = 0 if to_excel else 1
        if not (1 <= row - offset <= height and 1 <= col - offset <= width):
            raise ValueError('formula reference is outside the matrix')
        delta = 1 if to_excel else -1
        return f'{column_name(col + delta)}{row + delta}'
    return _check_formula(formula, local_reference=reference)


def _matrix_number(value):
    if type(value) is int:
        return abs(value) <= 2**53 - 1
    return type(value) is float and math.isfinite(value) and (not value.is_integer() or abs(value) <= 2**53 - 1)


def _matrix_label(value):
    if not isinstance(value, str) and not _matrix_number(value):
        raise ValueError('matrix labels must be text or finite safe numbers')
    # OOXML writer normalizes CR and invalid XML characters. Do not silently lose labels.
    if isinstance(value, str) and re.search(r'[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff\ufffe\uffff]|_x[0-9a-fA-F]{4}_', value):
        raise ValueError('matrix label cannot be preserved in XLSX')
    return {'v': value}


def _matrix_colors(colors, height, width):
    """Optional paint overlay: same shape as z; ``None`` means no paint (value coloring)."""
    if colors is None:
        return None
    if (not isinstance(colors, list) or len(colors) != height
            or any(not isinstance(row, list) or len(row) != width for row in colors)):
        raise ValueError('matrix colors must match the z rectangle')
    return [[cell_fill(value) or None for value in row] for row in colors]


def matrix_workbook(matrix, *, name='Matrix', max_cells=4096):
    """Make a labelled workbook spec from a raw PSWB/Plotly matrix {z,x,y[,colors][,name]}.

    Always retain the original logical order. There is a header row and column,
    even for numbered axes. Empty labels are literal empty strings, which also
    keep the positions of trailing missing cells when written to OOXML.
    Optional ``colors`` is explicit cell paint, independent of values/formulas.
    Optional ``name`` is the table's own name: the text of the A1 corner (where a
    labelled CSV keeps it), and the sheet's name too when Excel accepts it as one.
    """
    unknown = set(matrix) - {'z', 'x', 'y', 'colors', 'name'}
    if unknown:
        raise ValueError('expected a matrix object with only z, x, y and optional colors and name')
    title = matrix.get('name')
    if title is not None and (not isinstance(title, str) or not title):
        raise ValueError('matrix name must be non-empty text')
    try:
        name = _check_sheet_name(title) if title else name
    except ValueError:
        pass                                    # too long or with \/?*[]: for a sheet's name: the corner still says it
    z, x, y = (matrix.get(k) for k in ('z', 'x', 'y'))
    if (not isinstance(z, list) or not z or not isinstance(z[0], list) or not z[0]
            or len(z) * len(z[0]) > max_cells
            or any(not isinstance(row, list) or len(row) != len(z[0]) for row in z)
            or not isinstance(x, list) or len(x) != len(z[0])
            or not isinstance(y, list) or len(y) != len(z)):
        raise ValueError('expected a bounded rectangular labelled matrix')
    height, width = len(z), len(x)
    paints = _matrix_colors(matrix.get('colors'), height, width)
    def cell(value, paint):
        item = None
        if value is None:
            pass
        elif _matrix_number(value):
            item = {'v': value}
        elif isinstance(value, str) and value.startswith('='):
            item = {'f': _matrix_formula(value[1:].strip(), height, width, to_excel=True)}
        else:
            raise ValueError('matrix cells must be numbers, missing values or formulas')
        if paint:
            item = dict(item or {})
            item['fill'] = paint
        return item
    rows = [[_matrix_label(title) if title else None, *map(_matrix_label, x)]]
    for index, (label, row) in enumerate(zip(y, z, strict=True)):
        paint_row = paints[index] if paints is not None else (None,) * width
        rows.append([_matrix_label(label), *(cell(value, paint)
                     for value, paint in zip(row, paint_row, strict=True))])
    spec = workbook_from_sheets([{'name': _check_sheet_name(name), 'rows': rows}])
    assert_formulas_allowed(spec)
    return spec


def matrix_from_workbook(spec, *, max_cells=4096):
    """Read the same one-sheet labelled matrix; never substitute formula caches."""
    sheets = spec.get('sheets')
    if not isinstance(sheets, list) or len(sheets) != 1:
        raise ValueError('matrix workbook needs exactly one sheet')
    rows = sheets[0]['rows']
    if (len(rows) < 2 or len(rows[0]) < 2 or (len(rows)-1)*(len(rows[0])-1) > max_cells
            or any(len(row) != len(rows[0]) for row in rows)):
        raise ValueError('expected a bounded labelled worksheet at B2')
    corner = (rows[0][0] or {}).get('v')
    if rows[0][0] and ('f' in rows[0][0] or not isinstance(corner, (str, type(None)))):
        raise ValueError('matrix workbook corner A1 is blank or the table name as text')
    height, width = len(rows)-1, len(rows[0])-1
    def label(cell):
        if cell and 'f' in cell:
            raise ValueError('axis labels must not be formulas')
        return _matrix_label((cell or {}).get('v', ''))['v']
    def datum(cell):
        if not cell:
            return None
        if 'f' in cell:
            return '=' + _matrix_formula(cell['f'], height, width, to_excel=False)
        value = cell.get('v')
        if value is not None and not _matrix_number(value):
            raise ValueError('matrix cells must be numbers, missing values or formulas')
        return value
    def paint(cell):
        if not cell or 'fill' not in cell:
            return None
        return cell_fill(cell.get('fill')) or None
    colors = [[paint(cell) for cell in row[1:]] for row in rows[1:]]
    result = {'z': [[datum(cell) for cell in row[1:]] for row in rows[1:]],
              'x': [label(cell) for cell in rows[0][1:]],
              'y': [label(row[0]) for row in rows[1:]]}
    if any(color is not None for row in colors for color in row):
        result['colors'] = colors
    if corner:
        result['name'] = _matrix_label(corner)['v']
    return result
