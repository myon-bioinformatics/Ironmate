"""Write, apply, and read the supported workbook subset in xlsx XML.

``write_package`` writes values, formulas, and sheet names with the standard
library only. The ExcelJS oracle used by the tests writes the same subset. After
either writer, ``canonicalize`` sets the autofilter, ``xl/styles.xml``, and each
cell's style index so the package carries 罫線, number formats, alignment, and
optional solid ``#RRGGBB`` fills. Reading the XML back is the check that does not
need Excel or a browser.
"""
import base64, binascii, io, json, math, re
from xml.etree import ElementTree as ET; from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from ironlib.xlsx_spec import cell_fill, column_name, matrix_from_workbook, matrix_workbook
from ironlib.xml_structure import ordered_relationship_members, parse_xml_element, read_ooxml_part, write_replaced_members

NS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RNS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
_BUILTINS = {
    0: 'General',
    1: '0',
    2: '0.00',
    3: '#,##0',
    4: '#,##0.00',
    9: '0%',
    10: '0.00%',
    11: '0.00E+00',
    49: '@',
}
_BUILTIN_IDS = {code: index for index, code in _BUILTINS.items()}


def _q(tag):
    return f'{{{NS}}}{tag}'


def _serialize(root):
    """Write default spreadsheet tags, without a namespace prefix on every element."""
    saved = dict(ET._namespace_map)
    try:
        ET.register_namespace('', NS)
        ET.register_namespace('r', RNS)
        ET.register_namespace('mc', 'http://schemas.openxmlformats.org/markup-compatibility/2006')
        ET.register_namespace('x14ac', 'http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac')
        return ET.tostring(root, encoding='utf-8', xml_declaration=True)
    finally:
        ET._namespace_map.clear()
        ET._namespace_map.update(saved)


def _escape(text):
    return (str(text).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;').replace('"', '&quot;'))


_EMPTY_STYLE = ('General', '', '', '')


def _style_key(cell):
    if not cell:
        return _EMPTY_STYLE
    return (
        cell.get('z') or 'General',
        cell.get('border') or '',
        cell.get('align') or '',
        cell_fill(cell.get('fill')),
    )


def _styles_xml(keys):
    formats = []
    next_id = 164
    ids = {}
    fills = []
    fill_ids = {'': 0}
    for code, _border, _align, fill in keys:
        if code not in ids and code != 'General':
            if code in _BUILTIN_IDS:
                ids[code] = _BUILTIN_IDS[code]
            else:
                ids[code] = next_id
                formats.append((next_id, code))
                next_id += 1
        if fill and fill not in fill_ids:
            fill_ids[fill] = len(fills) + 2  # 0=none, 1=gray125, then solids
            fills.append(fill)
    parts = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
             f'<styleSheet xmlns="{NS}">']
    if formats:
        parts.append(f'<numFmts count="{len(formats)}">')
        for fmt_id, code in formats:
            parts.append(f'<numFmt numFmtId="{fmt_id}" formatCode="{_escape(code)}"/>')
        parts.append('</numFmts>')
    parts.append(
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        f'<fills count="{2 + len(fills)}">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
    )
    for color in fills:
        parts.append(
            f'<fill><patternFill patternType="solid">'
            f'<fgColor rgb="FF{color[1:]}"/></patternFill></fill>'
        )
    parts.append(
        '</fills>'
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FF000000"/></left>'
        '<right style="thin"><color rgb="FF000000"/></right>'
        '<top style="thin"><color rgb="FF000000"/></top>'
        '<bottom style="thin"><color rgb="FF000000"/></bottom>'
        '<diagonal/>'
        '</border></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        f'<cellXfs count="{len(keys)}">'
    )
    for code, border, align, fill in keys:
        fill_id = fill_ids.get(fill, 0)
        attrs = [
            f'numFmtId="{ids.get(code, 0)}"', 'fontId="0"', f'fillId="{fill_id}"',
            f'borderId="{1 if border else 0}"', 'xfId="0"',
        ]
        if code != 'General':
            attrs.append('applyNumberFormat="1"')
        if fill_id:
            attrs.append('applyFill="1"')
        if border:
            attrs.append('applyBorder="1"')
        if align:
            attrs.append('applyAlignment="1"')
        inner = f'<alignment horizontal="{align}"/>' if align else ''
        parts.append(f'<xf {" ".join(attrs)}>{inner}</xf>')
    parts.append(
        '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        '<dxfs count="0"/>'
        '</styleSheet>'
    )
    return ''.join(parts).encode('utf-8')


def _sheet_parts(archive):
    workbook = parse_xml_element(read_ooxml_part(archive, 'xl/workbook.xml'))
    sheets = list(workbook.iter(_q('sheet')))
    members = ordered_relationship_members(
        archive, 'xl/_rels/workbook.xml.rels', RNS + '/worksheet',
        [sheet.get(f'{{{RNS}}}id') for sheet in sheets])
    return [(sheet.get('name'), member) for sheet, member in zip(sheets, members, strict=True)]


def _content_cell(element):
    formula = element.find(_q('f'))
    if formula is not None and (formula.text or '').strip():
        return True
    if element.find(_q('v')) is not None or element.find(_q('is')) is not None:
        return True
    return False


def _rewrite_sheet(payload, sheet):
    root = ET.fromstring(payload)
    sheet_data = root.find(_q('sheetData'))
    if sheet_data is None:
        raise ValueError(f'{sheet["name"]} has no sheetData')
    old = {}
    for row in list(sheet_data):
        for cell in list(row):
            ref = cell.get('r')
            if ref:
                old[ref] = cell
        sheet_data.remove(row)
    keys = []
    index = {}
    rows = sheet['rows']
    for row in rows:
        for cell in row:
            key = _style_key(cell)
            if key not in index:
                index[key] = len(keys)
                keys.append(key)
    if _EMPTY_STYLE not in index:
        keys.insert(0, _EMPTY_STYLE)
        index = {key: position for position, key in enumerate(keys)}
    width = len(rows[0])
    height = len(rows)
    for row_number, row in enumerate(rows, 1):
        row_el = ET.SubElement(sheet_data, _q('row'), {'r': str(row_number)})
        for column, cell in enumerate(row, 1):
            ref = f'{column_name(column)}{row_number}'
            node = old.pop(ref, None)
            if node is None:
                if cell and ('v' in cell or 'f' in cell):
                    raise ValueError(f'{sheet["name"]} {ref} is missing from the workbook writer')
                if not cell or _style_key(cell) == _EMPTY_STYLE:
                    continue
                node = ET.Element(_q('c'))
            elif cell and ('v' in cell or 'f' in cell) and not _content_cell(node):
                raise ValueError(f'{sheet["name"]} {ref} has no value in the workbook writer')
            node.set('r', ref)
            node.set('s', str(index[_style_key(cell)]))
            row_el.append(node)
    ref = f'A1:{column_name(width)}{height}'
    dimension = root.find(_q('dimension'))
    if dimension is None:
        root.insert(0, ET.Element(_q('dimension'), {'ref': ref}))
    else:
        dimension.set('ref', ref)
    for child in list(root):
        if child.tag == _q('autoFilter'):
            root.remove(child)
    if sheet.get('autofilter'):
        if sheet['autofilter'] != ref:
            raise ValueError('autofilter ref does not cover the sheet')
        filter_el = ET.Element(_q('autoFilter'), {'ref': ref})
        children = list(root)
        for position, child in enumerate(children):
            if child.tag == _q('sheetData'):
                root.insert(position + 1, filter_el)
                break
    return _serialize(root), keys


# Characters XML 1.0 cannot hold are dropped (ExcelJS did the same for control characters).
_XML_INVALID = re.compile('[^\t\n\x20-\x7e\x80-퟿-�\U00010000-\U0010ffff]')
_REL = 'http://schemas.openxmlformats.org/package/2006/relationships'
_CT = 'application/vnd.openxmlformats-officedocument.spreadsheetml'
_DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def _text(value):
    """CR and CRLF become LF, invalid characters are dropped, markup is escaped."""
    return _escape(_XML_INVALID.sub('', re.sub(r'\r\n?', '\n', str(value))))


def _has_content(cell):
    return bool(cell) and (bool(cell.get('f')) or cell.get('v') is not None)


def _cell_xml(ref, cell):
    if cell.get('f'):
        return f'<c r="{ref}"><f>{_text(cell["f"])}</f></c>'
    value = cell['v']
    if isinstance(value, str):
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{_text(value)}</t></is></c>'
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f'{ref} has an unsupported value')
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f'{ref} is not a finite number')
    return f'<c r="{ref}"><v>{value!r}</v></c>'


def _sheet_xml(sheet):
    rows = []
    for number, row in enumerate(sheet['rows'], 1):
        cells = [_cell_xml(f'{column_name(column)}{number}', cell)
                 for column, cell in enumerate(row, 1) if _has_content(cell)]
        if cells:
            rows.append(f'<row r="{number}">{"".join(cells)}</row>')
    return f'{_DECLARATION}<worksheet xmlns="{NS}"><sheetData>{"".join(rows)}</sheetData></worksheet>'


def write_package(spec):
    """Return the smallest xlsx package Excel opens, using only the standard library.

    ``xl/styles.xml`` is a placeholder that ``canonicalize`` rewrites. The ZIP is
    deflated with a fixed timestamp, so the same spec gives the same bytes.
    """
    sheets = spec['sheets']
    if not sheets:
        raise ValueError('a workbook needs at least one sheet')
    count = len(sheets)
    parts = [
        ('[Content_Types].xml', f'{_DECLARATION}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
         '<Default Extension="xml" ContentType="application/xml"/>'
         f'<Override PartName="/xl/workbook.xml" ContentType="{_CT}.sheet.main+xml"/>'
         + ''.join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{_CT}.worksheet+xml"/>'
                   for n in range(1, count + 1))
         + f'<Override PartName="/xl/styles.xml" ContentType="{_CT}.styles+xml"/></Types>'),
        ('_rels/.rels', f'{_DECLARATION}<Relationships xmlns="{_REL}"><Relationship Id="rId1" '
         f'Type="{RNS}/officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        ('xl/workbook.xml', f'{_DECLARATION}<workbook xmlns="{NS}" xmlns:r="{RNS}"><sheets>'
         + ''.join(f'<sheet name="{_text(sheet["name"])}" sheetId="{n}" r:id="rId{n}"/>'
                   for n, sheet in enumerate(sheets, 1))
         + '</sheets><calcPr calcId="171027"/></workbook>'),
        ('xl/_rels/workbook.xml.rels', f'{_DECLARATION}<Relationships xmlns="{_REL}">'
         + ''.join(f'<Relationship Id="rId{n}" Type="{RNS}/worksheet" Target="worksheets/sheet{n}.xml"/>'
                   for n in range(1, count + 1))
         + f'<Relationship Id="rId{count + 1}" Type="{RNS}/styles" Target="styles.xml"/></Relationships>'),
        ('xl/styles.xml', f'{_DECLARATION}<styleSheet xmlns="{NS}"><fonts count="1"><font/></fonts>'
         '<fills count="2"><fill><patternFill patternType="none"/></fill>'
         '<fill><patternFill patternType="gray125"/></fill></fills>'
         '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
         '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
         '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs></styleSheet>'),
        *((f'xl/worksheets/sheet{n}.xml', _sheet_xml(sheet)) for n, sheet in enumerate(sheets, 1)),
    ]
    buffer = io.BytesIO()
    with ZipFile(buffer, 'w') as archive:
        for name, text in parts:
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, text.encode('utf-8'))
    return buffer.getvalue()


def canonicalize(payload, spec):
    """Return xlsx bytes whose styles match ``spec`` without changing cell values."""
    with ZipFile(io.BytesIO(payload)) as archive:
        parts = _sheet_parts(archive)
        if [name for name, _path in parts] != [sheet['name'] for sheet in spec['sheets']]:
            raise ValueError('workbook sheet names do not match the spec')
        if 'xl/styles.xml' not in archive.namelist():
            raise ValueError('workbook has no styles part')
        replacements = {}
        style_keys = [_EMPTY_STYLE]
        for sheet, (_name, path) in zip(spec['sheets'], parts):
            xml, keys = _rewrite_sheet(archive.read(path), sheet)
            for key in keys:
                if key not in style_keys:
                    style_keys.append(key)
            replacements[path] = xml
        # Style indexes were assigned per sheet. Rebuild once for the whole book
        # and patch the s attributes to the shared list.
        shared = {key: str(position) for position, key in enumerate(style_keys)}
        for sheet, (_name, path) in zip(spec['sheets'], parts):
            root = ET.fromstring(replacements[path])
            for cell in root.iter(_q('c')):
                ref = cell.get('r')
                row_number, column = _address_numbers(ref)
                source = sheet['rows'][row_number - 1][column - 1]
                cell.set('s', shared[_style_key(source)])
            replacements[path] = _serialize(root)
        replacements['xl/styles.xml'] = _styles_xml(style_keys)
        buffer = io.BytesIO()
        write_replaced_members(archive, buffer, replacements)
    return buffer.getvalue()


def _address_numbers(ref):
    match = re.fullmatch(r'([A-Z]+)([1-9]\d*)', ref)
    column = 0
    for char in match.group(1):
        column = column * 26 + ord(char) - 64
    return int(match.group(2)), column


def _displayed_text(item):
    """The text a string item shows: its own <t> and its rich runs' (<r><t>), in order.

    Phonetic guides (<rPh>, the furigana Excel stores beside Japanese text) hold a
    reading, not content: 木綿豆腐 with モメン/トウフ above it reads back as 木綿豆腐.
    """
    return ''.join(text.text or '' for child in item
                   for text in ([child] if child.tag == _q('t') else child.findall(_q('t')) if child.tag == _q('r') else ()))


def _shared_strings(archive):
    if 'xl/sharedStrings.xml' not in archive.namelist():
        return []
    root = parse_xml_element(read_ooxml_part(archive, 'xl/sharedStrings.xml'))
    return [_displayed_text(item) for item in root.findall(_q('si'))]


def _black(color):
    """A border side with no color, Excel's 自動 (auto), or system foreground (indexed 64) is black."""
    if color is None or not color.attrib or color.get('auto') == '1' or color.get('indexed') == '64':
        return True
    return (color.get('rgb') or '').upper() == 'FF000000'


def _solid_fills(styles):
    """Map fill ids to ``#RRGGBB`` for solid paints; none/gray125/other patterns stay blank."""
    fills = []
    for fill in styles.findall(f"{_q('fills')}/{_q('fill')}"):
        pattern = fill.find(_q('patternFill'))
        if pattern is None or pattern.get('patternType') != 'solid':
            fills.append('')
            continue
        color = pattern.find(_q('fgColor'))
        rgb = (color.get('rgb') if color is not None else '') or ''
        if len(rgb) == 8 and all(char in '0123456789abcdefABCDEF' for char in rgb):
            fills.append(f'#{rgb[2:].upper()}')
        elif len(rgb) == 6 and all(char in '0123456789abcdefABCDEF' for char in rgb):
            fills.append(f'#{rgb.upper()}')
        else:
            fills.append('')
    return fills


def _xf_table(styles):
    formats = dict(_BUILTINS)
    for fmt in styles.iter(_q('numFmt')):
        formats[int(fmt.get('numFmtId'))] = fmt.get('formatCode')
    borders = []
    for border in styles.find(_q('borders')).findall(_q('border')):
        sides = {side: border.find(_q(side)) for side in ('left', 'right', 'top', 'bottom')}
        thin = all(node is not None and node.get('style') == 'thin' for node in sides.values())
        black = thin and all(_black(node.find(_q('color'))) for node in sides.values())
        borders.append('thin' if black else '')
    fills = _solid_fills(styles)
    xfs = []
    for xf in styles.find(_q('cellXfs')).findall(_q('xf')):
        code = formats.get(int(xf.get('numFmtId') or 0), 'General')
        border_id = int(xf.get('borderId') or 0)
        fill_id = int(xf.get('fillId') or 0)
        alignment = xf.find(_q('alignment'))
        align = alignment.get('horizontal') if alignment is not None else ''
        xfs.append((
            code,
            borders[border_id] if border_id < len(borders) else '',
            align or '',
            fills[fill_id] if 0 <= fill_id < len(fills) else '',
        ))
    return xfs


def _cell_value(element, strings):
    formula = element.find(_q('f'))
    if formula is not None:
        if not formula.text or formula.get('t', 'normal') != 'normal':
            raise ValueError('shared, array or empty formulas are outside the XLSX subset')
        return {'f': formula.text}
    kind = element.get('t')
    if kind == 'inlineStr':
        inline = element.find(_q('is'))
        text = _displayed_text(inline) if inline is not None else ''
        return {'v': text} if text != '' else {}
    value = element.find(_q('v'))
    if value is None or value.text is None:
        return {}
    if kind == 's':
        return {'v': strings[int(value.text)]}
    if kind in (None, 'n'):
        text = value.text
        if re.fullmatch(r'-?\d+', text):
            return {'v': int(text)}
        return {'v': float(text)}
    return {'v': value.text}


def read_spec(payload, *, max_cells=None, max_sheets=None):
    """Read the supported subset back from workbook XML."""
    with ZipFile(io.BytesIO(payload)) as archive:
        styles = _xf_table(parse_xml_element(read_ooxml_part(archive, 'xl/styles.xml')))
        strings = _shared_strings(archive)
        sheets = []
        parts = _sheet_parts(archive)
        if max_sheets is not None and len(parts) > max_sheets:
            raise ValueError('workbook sheet limit exceeded')
        total = 0
        for name, path in parts:
            root = parse_xml_element(read_ooxml_part(archive, path))
            found = {}
            max_row = max_column = 0
            dimension = root.find(_q('dimension'))
            if dimension is not None and dimension.get('ref'):
                end = dimension.get('ref').split(':')[-1]
                max_row, max_column = _address_numbers(end)
            for cell in root.iter(_q('c')):
                ref = cell.get('r')
                row_number, column = _address_numbers(ref)
                max_row = max(max_row, row_number)
                max_column = max(max_column, column)
                item = _cell_value(cell, strings)
                xf = styles[int(cell.get('s') or 0)]
                code, border, align, fill = xf
                if code and code != 'General':
                    item['z'] = code
                if border:
                    item['border'] = border
                if align:
                    item['align'] = align
                if fill:
                    item['fill'] = fill
                found[(row_number, column)] = item or None
            total += max_row * max_column
            if max_row > 1048576 or max_column > 16384 or (max_cells is not None and total > max_cells):
                raise ValueError('workbook cell limit exceeded')
            rows = []
            for row_number in range(1, max_row + 1):
                rows.append([found.get((row_number, column)) or None for column in range(1, max_column + 1)])
            sheet = {'name': name, 'rows': rows}
            auto = root.find(_q('autoFilter'))
            if auto is not None and auto.get('ref'):
                sheet['autofilter'] = auto.get('ref')
            sheets.append(sheet)
    return {'sheets': sheets}


def write_matrix(matrix, *, max_cells=4096):
    """Write an editable matrix XLSX with the canonical Ironmate writer."""
    spec = matrix_workbook(matrix, max_cells=max_cells)
    return canonicalize(write_package(spec), spec)


def read_matrix(payload, *, max_cells=4096):
    """Read a labelled XLSX without materializing an unbounded worksheet."""
    # With headers, an n×1 matrix has the largest possible rectangular
    # workbook (2n+2 cells). The semantic adapter checks the exact data size.
    try:
        spec = read_spec(payload, max_cells=2*max_cells+2, max_sheets=1)
    except (BadZipFile, KeyError, IndexError, AttributeError, TypeError) as exc:
        raise ValueError('invalid matrix XLSX') from exc
    return matrix_from_workbook(spec, max_cells=max_cells)


def matrix_to_base64(source):
    """String transport for the existing browser Python room."""
    from ironlib.json_structure import parse_json

    payload = write_matrix(parse_json(source))
    if len(payload) > 2_000_000:
        raise ValueError('matrix XLSX exceeds 2 MB')
    return base64.b64encode(payload).decode('ascii')


def matrix_from_base64(source):
    """Read XLSX in the browser Python room; bytes remain on the device."""
    if len(source) > 4*((2_000_000+2)//3):
        raise ValueError('matrix XLSX exceeds 2 MB')
    try:
        payload = base64.b64decode(source, validate=True)
        if len(payload) > 2_000_000:
            raise ValueError('matrix XLSX exceeds 2 MB')
        return json.dumps(read_matrix(payload), ensure_ascii=False, allow_nan=False)
    except (binascii.Error, TypeError) as exc:
        raise ValueError('invalid matrix XLSX') from exc
