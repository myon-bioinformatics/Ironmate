"""📄📊📽 A page's blocks as a Word, an Excel or a PowerPoint file.

A page arrives as what it shows, already read into blocks (the caller's work: PySaiyanWeBoo's header reads its own
Markdown into them). A block is ``{kind: heading, level, text}``, ``{kind: text | quote, text}``,
``{kind: item, depth, mark, text}``, ``{kind: table, rows}``, ``{kind: code, lang, text}`` or ``{kind: rule}``; every
text is plain words. A heading, text, quote or item may also say its text in ``runs``: pieces ``{text}`` with ``bold``,
``italic``, ``strike``, ``code`` (true) and ``href`` (an http, https or mailto address) where they apply; a Word file
keeps them (table cells can carry optional cell_runs aligned to rows), a workbook or a deck takes the plain ``text``. This module says them in Office's XML and knows nothing of
pages, Markdown or a browser:

* ``docx`` — a title, headings in Word's own heading styles, paragraphs, list items, tables, code in a fixed-width face;
* ``xlsx`` — a ``page`` sheet with one block a row and every table on a sheet of its own (a plain decimal is a number),
  written by ``xlsx_ooxml.write_package``;
* ``pptx`` — a title slide, then a slide at each heading of the first two levels (a long one goes on over the next),
  each slide written by ``pptx_mapping.write_slide_xml`` into the package shell (``slide_shell.json``).

A scene editor's deck (text boxes, shapes, arrows, pictures) is written by ``deck_pptx`` into a shell the caller gives
(``deck_file`` for a page that measured it: the slide editors' one PPTX writer).

Standard library only, so the same file is made by the CLI, by Node (``py_launch``) and in a Pyodide room. The same
blocks give the same bytes. A Word file is opened again by ``file_blocks`` (this module's own, or one Word wrote:
its headings, lists, tables, emphasis and links); a workbook and a deck are for reading only. Each kind loads only its
own writer, so a caller that vendors this module for ``docx`` alone needs no other file of ``ironlib``.
"""
from __future__ import annotations

import base64, io, json, math, re, unicodedata
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

KINDS = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation"}
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PACKAGE = "http://schemas.openxmlformats.org/package/2006"
_INVALID = re.compile("[^\t\n\r -\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,14})(?:\.\d{1,15})?\Z")
_SAVED = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z\Z")
_FACE = "Meiryo"
_DECK_TEXT_FACES = {
    "sans": (_FACE, _FACE), "mono": ("MS Gothic", "MS Gothic"),
    "sans-serif": ("Arial", "MS Gothic"), "serif": ("Times New Roman", "MS Mincho"),
    "Times New Roman": ("Times New Roman", "MS Mincho"),
}


def _words(value, name, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{name} is text of at most {limit} characters")
    return _INVALID.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))


def _checked_runs(runs):
    """Validate the existing native word-run vocabulary for any text or cell."""
    if not isinstance(runs, list) or len(runs) > 5000 or not all(isinstance(run, dict) for run in runs):
        raise ValueError("runs is a list of at most 5000 pieces")
    checked = [{"text": _words(run.get("text"), "a run's text", 1 << 20),
             **{name: True for name in ("bold", "italic", "strike", "code") if run.get(name) is True},
             **({"href": run["href"]} if isinstance(run.get("href"), str) and len(run["href"]) <= 2048
                and re.match(r"(?:https?://|mailto:)[^\s<>\"]+\Z", run["href"]) else {})}
            for run in runs]
    return [run for run in checked if run["text"]]


def _styled_runs(runs):
    return runs if any(run.keys() - {"text"} for run in runs) else None


def page_blocks(blocks):
    """The blocks as this module writes them, or ValueError: at most 5000, 1 MiB of text in all, a table of at most
    1000 rows by 64 cells. Characters XML cannot carry are dropped; nothing else is changed."""
    if not isinstance(blocks, list) or len(blocks) > 5000:
        raise ValueError("blocks is a list of at most 5000")
    checked, room = [], 1 << 20
    for block in blocks:
        kind = block.get("kind") if isinstance(block, dict) else None
        if kind == "rule":
            item = {"kind": kind}
        elif kind == "table":
            rows = block.get("rows")
            if (not isinstance(rows, list) or not 1 <= len(rows) <= 1000
                    or any(not isinstance(row, list) or not 1 <= len(row) <= 64 for row in rows)):
                raise ValueError("a table has 1 to 1000 rows of 1 to 64 cells")
            item = {"kind": kind, "rows": [[_words(cell, "a cell", 32767) for cell in row] for row in rows]}
            cell_runs = block.get("cell_runs")
            if cell_runs is not None:
                if (not isinstance(cell_runs, list) or len(cell_runs) != len(rows)
                        or any(not isinstance(run_row, list) or len(run_row) != len(row)
                               for row, run_row in zip(rows, cell_runs))):
                    raise ValueError("cell_runs must match table rows")
                checked_cells = []
                for row, run_row in zip(item["rows"], cell_runs):
                    checked_row = []
                    for text, runs in zip(row, run_row):
                        if runs is not None:
                            runs = _checked_runs(runs)
                            if "".join(run["text"] for run in runs) != text:
                                raise ValueError("cell runs must describe the same words as the table cell")
                            runs = _styled_runs(runs)
                        checked_row.append(runs)
                    checked_cells.append(checked_row)
                if any(cell is not None for row in checked_cells for cell in row):
                    item["cell_runs"] = checked_cells
        elif kind in ("heading", "text", "quote", "item", "code"):
            runs = block.get("runs")
            if runs is not None and kind != "code":
                runs = _styled_runs(_checked_runs(runs))
            item = {"kind": kind, "text": _words(block["text"] if "text" in block or not block.get("runs") or kind == "code"
                                                 else "".join(str(run.get("text", "")) for run in block["runs"]),
                                                 "a block's text", 1 << 20)}
            if runs and kind != "code":
                item["runs"] = runs
            if kind == "code":
                item["lang"] = _words(block.get("lang", ""), "a code block's language", 64).strip()
            if kind == "heading":
                if block.get("level") not in (1, 2, 3, 4, 5, 6) or isinstance(block["level"], bool):
                    raise ValueError("a heading's level is 1 to 6")
                item["level"] = block["level"]
            elif kind == "item":
                depth = block.get("depth", 0)
                if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= 8:
                    raise ValueError("an item's depth is 0 to 8")
                item.update(depth=depth, mark=_words(block.get("mark", "•"), "an item's mark", 8))
        else:
            raise ValueError("a block is a heading, text, quote, item, table, code or rule")
        room -= sum(len(cell) for row in item.get("rows", []) for cell in row) + len(item.get("text", ""))
        if room < 0:
            raise ValueError("a page is at most 1 MiB of text")
        checked.append(item)
    return checked


def _package(parts):
    """A package of ``(name, text)`` parts in their order, deflated, one fixed date: the same parts, the same bytes."""
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for name, text in parts:
            info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = ZIP_DEFLATED
            archive.writestr(info, text.encode("utf-8"))
    return buffer.getvalue()


def _relationships(rows, outside=()):
    """The package's own parts, then the addresses outside it (a document's links), numbered on."""
    return (f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">'
            + "".join(f'<Relationship Id="rId{n}" Type="{kind}" Target="{target}"/>' for n, (kind, target) in enumerate(rows, 1))
            + "".join(f'<Relationship Id="rId{n}" Type="{_REL}/hyperlink" Target="{escape(target, {chr(34): "&quot;"})}" TargetMode="External"/>'
                      for n, target in enumerate(outside, len(rows) + 1))
            + "</Relationships>")


def _core(title, saved):
    stamp = saved[:19] + "Z"
    return (f'{_HEAD}<cp:coreProperties xmlns:cp="{_PACKAGE}/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" '
            'xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f"<dc:title>{escape(title)}</dc:title><dc:creator>Ironmate</dc:creator>"
            f'<dcterms:created xsi:type="dcterms:W3CDTF">{stamp}</dcterms:created>'
            f'<dcterms:modified xsi:type="dcterms:W3CDTF">{stamp}</dcterms:modified></cp:coreProperties>')


def _item(block):
    return "  " * block["depth"] + block["mark"] + " " + block["text"]


def _docx(blocks, title, saved, shown=True):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"

    def run(text, props=""):
        return ("<w:r>" + (f"<w:rPr>{props}</w:rPr>" if props else "")
                + "<w:br/>".join(f'<w:t xml:space="preserve">{escape(part)}</w:t>' for part in text.split("\n")) + "</w:r>")

    links, fixed, off = [], '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:eastAsia="MS Gothic" w:cs="Consolas"/>', ' w:val="0"'

    def para(text, layout="", props="", lead="", flip=""):
        """A paragraph of plain words, or of a block's runs: each piece in its own emphasis, a link as Word's hyperlink.
        Where the paragraph's style already leans or thickens every word (``flip``), emphasis is that look taken off."""
        said = lead
        for piece in ([{"text": text}] if isinstance(text, str) else text.get("runs") or [{"text": text["text"]}]):
            mine = (props + "".join(f"<w:{tag}{off if name == flip else ''}/>"
                                    for name, tag in (("bold", "b"), ("italic", "i"), ("strike", "strike")) if piece.get(name))
                    + (fixed if piece.get("code") else ""))
            if piece.get("href"):
                links.append(piece["href"])
                said += (f'<w:hyperlink r:id="rId{len(links) + 1}">' + run(piece["text"], mine + '<w:color w:val="0563C1"/><w:u w:val="single"/>')
                         + "</w:hyperlink>")
            else:
                said += run(piece["text"], mine)
        return "<w:p>" + (f"<w:pPr>{layout}</w:pPr>" if layout else "") + said + "</w:p>"

    styled_header = False

    def table_cell(block, text, row, column):
        nonlocal styled_header
        runs = (block["cell_runs"][row][column]
                if "cell_runs" in block and column < len(block["cell_runs"][row]) else None)
        if runs:
            # A header's baseline bold is a paragraph style, separate from
            # the author's inline emphasis. Old plain header bytes stay as-is.
            if row == 0:
                styled_header = True
            return para({"text": text, "runs": runs},
                        '<w:pStyle w:val="TableCellHeader"/>' if row == 0 else "")
        return para(text, props="<w:b/>" if row == 0 else "")

    body = [para(title, '<w:pStyle w:val="Title"/>')] if shown else []      # a page given no name starts with what it says
    for block in blocks:
        if block["kind"] == "heading":
            body.append(para(block, f'<w:pStyle w:val="Heading{block["level"]}"/>', flip="bold"))
        elif block["kind"] == "item":
            body.append(para(block, f'<w:ind w:left="{360 * (block["depth"] + 1)}" w:hanging="360"/>', lead=run(block["mark"] + " ")))
        elif block["kind"] == "quote":
            body.append(para(block, '<w:pStyle w:val="Quote"/>', flip="italic"))
        elif block["kind"] == "code":                         # its language rides along unseen (hidden text), so it opens as it was
            body.append(para(block["text"], '<w:shd w:val="clear" w:color="auto" w:fill="F3F4F6"/>', fixed,
                             lead=run(block["lang"], "<w:vanish/>")))
        elif block["kind"] == "rule":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr></w:pPr></w:p>')
        elif block["kind"] == "table":
            width = max(len(row) for row in block["rows"])
            edges = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
                            for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
            body.append(
                f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{edges}</w:tblBorders></w:tblPr>'
                f'<w:tblGrid>{"<w:gridCol/>" * width}</w:tblGrid>' + "".join(
                    "<w:tr>" + "".join(f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>{table_cell(block, cell, n, column)}</w:tc>'
                                       for column, cell in enumerate([*row, *[""] * (width - len(row))])) + "</w:tr>"
                    for n, row in enumerate(block["rows"])) + "</w:tbl>")
        else:
            body.append(para(block))
    styles = (
        f'{_HEAD}<w:styles xmlns:w="{w}"><w:docDefaults><w:rPrDefault><w:rPr>'
        f'<w:rFonts w:ascii="{_FACE}" w:hAnsi="{_FACE}" w:eastAsia="{_FACE}" w:cs="{_FACE}"/><w:sz w:val="21"/><w:szCs w:val="21"/>'
        '<w:lang w:val="en-US" w:eastAsia="ja-JP"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120"/></w:pPr></w:pPrDefault></w:docDefaults>'
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:spacing w:after="240"/></w:pPr><w:rPr><w:b/><w:sz w:val="48"/><w:szCs w:val="48"/></w:rPr></w:style>'
        + "".join(f'<w:style w:type="paragraph" w:styleId="Heading{n}"><w:name w:val="heading {n}"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
                  f'<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="{n - 1}"/></w:pPr>'
                  f'<w:rPr><w:b/><w:sz w:val="{size}"/><w:szCs w:val="{size}"/></w:rPr></w:style>' for n, size in enumerate((36, 32, 28, 24, 22, 21), 1))
        + '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:ind w:left="720"/></w:pPr><w:rPr><w:i/></w:rPr></w:style></w:styles>')
    if styled_header:
        styles = styles.removesuffix("</w:styles>") + (
            '<w:style w:type="paragraph" w:styleId="TableCellHeader"><w:name w:val="Table cell header"/>'
            '<w:basedOn w:val="Normal"/><w:rPr><w:b/></w:rPr></w:style></w:styles>')
    document = (f'{_HEAD}<w:document xmlns:w="{w}" xmlns:r="{_REL}"><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>')
    types = (f'{_HEAD}<Types xmlns="{_PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/>'
             f'<Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    return _package([("[Content_Types].xml", types),
                     ("_rels/.rels", _relationships([(_REL + "/officeDocument", "word/document.xml"),
                                                     (_PACKAGE + "/relationships/metadata/core-properties", "docProps/core.xml")])),
                     ("word/document.xml", document), ("word/styles.xml", styles),
                     ("word/_rels/document.xml.rels", _relationships([(_REL + "/styles", "styles.xml")], links)),
                     ("docProps/core.xml", _core(title, saved))])


def _xlsx(blocks, title):
    """The workbook spec ``xlsx_ooxml.write_package`` takes: values only, so a cell that starts with = stays words."""
    def cell(text):
        if text == "":
            return None
        return {"v": (float(text) if "." in text else int(text)) if _NUMBER.match(text) else text}

    tables = [block["rows"] for block in blocks if block["kind"] == "table"]
    if len(tables) > 99:
        raise ValueError("XLSX export supports at most 99 tables; split the page and retry")
    first, seen = [["title", title]], 0
    for block in blocks:
        if block["kind"] == "table":
            seen += 1
            first.append(["table", f"table {seen}"])
        else:
            first.append([block["kind"] + (str(block["level"]) if block["kind"] == "heading" else ""),
                          _item(block) if block["kind"] == "item" else block.get("text", "")])
    from ironlib import xlsx_ooxml                                          # only a workbook needs the workbook writer
    sheets = [{"name": "page", "rows": [[{"v": label}, {"v": text} if text else None] for label, text in first]},
              *({"name": f"table {n}", "rows": [[cell(text) for text in row] for row in rows]} for n, rows in enumerate(tables, 1))]
    return xlsx_ooxml.write_package({"sheets": sheets})


def _rows(line):
    """How many of a slide's rows a line takes: 80 narrow characters a row, a wide one (kana, kanji) counting two."""
    return max(1, math.ceil(sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in line) / 80))


def _pptx(blocks, title, saved):
    from importlib.resources import files                                   # only a deck needs the slide writer and its shell
    from ironlib import pptx_mapping
    slides = [[title, []]]
    for block in blocks:
        if block["kind"] == "heading" and block["level"] <= 2:
            slides.append([block["text"], []])
        elif block["kind"] == "table":
            slides[-1][1].extend(" | ".join(row) for row in block["rows"])
        elif block["kind"] != "rule":
            slides[-1][1].extend((_item(block) if block["kind"] == "item" else block["text"]).split("\n"))
    pages = []
    for heading, lines in slides:                                          # a long slide goes on over the next ones
        page, used = [], 0
        for line in lines:
            if page and used + _rows(line) > 14:
                pages.append((heading, page))
                page, used = [], 0
            page.append(line)
            used += _rows(line)
        pages.append((heading, page))
    if len(pages) > 60:
        raise ValueError("PPTX export supports at most 60 slides; split the page and retry")
    box = lambda name, y, h, size, lines, **run: {
        "op": "text", "name": name, "options": {"x": 0.5, "y": y, "w": 9, "h": h, "wrap": "square", "valign": "top"},
        "paragraphs": [{"runs": [{"text": line, "fontSize": size, "fontFace": _FACE, "color": "111111", **run}]} for line in lines]}
    shell = json.loads(files("ironlib").joinpath("slide_shell.json").read_text(encoding="utf-8"))
    slide_kind = "application/vnd.openxmlformats-officedocument.presentationml.slide+xml"
    parts = {name: text for name, text in shell.items() if not name.startswith("ppt/notesSlides/")}
    numbers = range(1, len(pages) + 1)
    parts["[Content_Types].xml"] = re.sub(r'<Override PartName="/ppt/(?:slides|notesSlides)/[^>]*/>', "", parts["[Content_Types].xml"]).replace(
        "</Types>", "".join(f'<Override PartName="/ppt/slides/slide{n}.xml" ContentType="{slide_kind}"/>' for n in numbers) + "</Types>")
    kept = re.findall(r'<Relationship Id="rId\d+" Type="([^"]*)" Target="([^"]*)"/>', parts["ppt/_rels/presentation.xml.rels"])
    kept = [(kind, target) for kind, target in kept if not kind.endswith("/slide")]
    order = [*kept[:1], *((_REL + "/slide", f"slides/slide{n}.xml") for n in numbers), *kept[1:]]   # the master first, as the shell has it
    parts["ppt/_rels/presentation.xml.rels"] = _relationships(order)
    ident = {kind.rsplit("/", 1)[1]: n for n, (kind, _target) in enumerate(order, 1)}
    presentation = re.sub(r"<p:sldIdLst>.*?</p:sldIdLst>", "<p:sldIdLst>" + "".join(
        f'<p:sldId id="{255 + n}" r:id="rId{n + 1}"/>' for n in numbers) + "</p:sldIdLst>", parts["ppt/presentation.xml"], flags=re.S)
    parts["ppt/presentation.xml"] = re.sub(r'(<p:notesMasterId r:id=")rId\d+', rf'\g<1>rId{ident["notesMaster"]}', presentation)
    parts["docProps/core.xml"] = _core(title, saved)
    parts["docProps/app.xml"] = re.sub(r"<Notes>\d+</Notes>", "<Notes>0</Notes>",
                                       re.sub(r"<Slides>\d+</Slides>", f"<Slides>{len(pages)}</Slides>", parts["docProps/app.xml"]))
    layout = _relationships([(_REL + "/slideLayout", "../slideLayouts/slideLayout1.xml")])
    for n, (heading, lines) in zip(numbers, pages):
        slide = pptx_mapping.canonical_spec({"objects": [box("Title", 0.375, 0.875, 28, [heading], bold=True),
                                                         *([box("Body", 1.375, 3.875, 14, lines)] if lines else [])]})
        parts[f"ppt/slides/slide{n}.xml"] = pptx_mapping.write_slide_xml(slide).decode("utf-8")
        parts[f"ppt/slides/_rels/slide{n}.xml.rels"] = layout
    return _package(parts.items())


def page_bytes(kind, blocks, title="", saved="2000-01-01T00:00:00Z"):
    """The file itself: ``kind`` is ``docx``, ``xlsx`` or ``pptx``, ``blocks`` what the page shows (``page_blocks``),
    ``title`` its name (none: ``page``, and a Word file then starts with its blocks, no title line) and ``saved`` the
    UTC time written into its properties (``2026-12-09T03:20:00Z``).
    Raises ValueError instead of truncating XLSX beyond 99 tables or PPTX beyond 60 slides."""
    if kind not in KINDS:
        raise ValueError("kind is docx, xlsx or pptx")
    if not isinstance(saved, str) or not _SAVED.match(saved):
        raise ValueError("saved is a UTC time such as 2000-01-01T00:00:00Z")
    blocks, named = page_blocks(blocks), _words(title, "title", 200).strip()
    title = named or "page"
    return _docx(blocks, title, saved, bool(named)) if kind == "docx" else _xlsx(blocks, title) if kind == "xlsx" else _pptx(blocks, title, saved)


def _file(kind, data, title, fallback):
    """``{name, type, base64}``: ``name`` the title as a file name any system takes."""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\s]+', " ", title if isinstance(title, str) else "").strip()[:80].strip() or fallback
    return {"name": f"{name}.{kind}", "type": KINDS[kind], "base64": base64.b64encode(data).decode("ascii")}


def page_file(kind, blocks, title="", saved="2000-01-01T00:00:00Z"):
    """``page_bytes`` as JSON, for a caller that cannot take bytes (a Pyodide room, Node): ``{name, type, base64}``,
    ``name`` the title as a file name any system takes."""
    return _file(kind, page_bytes(kind, blocks, title, saved), title, "page")


def file_blocks(kind, data):
    """A Word file as ``{title, blocks}``: what ``page_bytes`` wrote comes back as it was given, and a file Word
    itself wrote is read by what it shows. ``data`` is the file's bytes, or their base64 (a Pyodide room, Node).

    Headings come from Word's heading styles (or an outline level), items from its lists (a bullet is ``•``, any
    numbering ``1.`` … counted here) or from this module's marks, a quote from a quote style or an indented paragraph,
    code from a preformatted style or a fixed-width face, runs from bold, italic, strike, a fixed-width face and
    hyperlinks. Tracked deletions, hidden
    text, pictures, headers, footers and notes are left out. At most 16 MiB of document XML; a DTD is refused.
    """
    if kind != "docx":
        raise ValueError("only a docx is opened again")
    from xml.etree import ElementTree as ET
    try:
        raw = data if isinstance(data, bytes) else base64.b64decode(data, validate=True)
        with ZipFile(io.BytesIO(raw)) as archive:
            sizes = {info.filename: info.file_size for info in archive.infolist()}
            if sizes.get("word/document.xml", 0) > 16 << 20:
                raise ValueError("a docx's document is at most 16 MiB")
            parts = {name: archive.read(name) for name in ("word/document.xml", "word/styles.xml", "word/numbering.xml",
                                                           "word/_rels/document.xml.rels") if sizes.get(name, 1 << 30) <= 16 << 20}
        if any(b"<!DOCTYPE" in part or b"<!ENTITY" in part for part in parts.values()):
            raise ValueError("a docx with a DTD is not opened")
        trees = {name: ET.fromstring(part) for name, part in parts.items()}
    except Exception as error:                                # not a zip, not base64, not XML: one message
        if isinstance(error, ValueError) and "docx" in str(error):
            raise
        raise ValueError("not a Word file (.docx)") from error
    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def val(node, path, default=None):
        found = node.find(path.replace("w:", w)) if node is not None else None
        return default if found is None else found.get(w + "val", "")

    def on(props, name):
        return props is not None and props.find(w + name) is not None and val(props, "w:" + name) not in ("0", "false", "none")

    styles, numbering = {}, {}                                # style id → (its name, its outline level); (list, level) → its format
    for style in trees.get("word/styles.xml", ET.Element("x")).iter(w + "style"):
        styles[style.get(w + "styleId")] = ((val(style, "w:name") or "").lower(), val(style, "w:pPr/w:outlineLvl"))
    lists = trees.get("word/numbering.xml", ET.Element("x"))
    shapes = {shape.get(w + "abstractNumId"): {level.get(w + "ilvl"): val(level, "w:numFmt", "bullet") for level in shape.iter(w + "lvl")}
              for shape in lists.iter(w + "abstractNum")}
    for number in lists.iter(w + "num"):
        numbering[number.get(w + "numId")] = shapes.get(val(number, "w:abstractNumId"), {})
    targets = {link.get("Id"): link.get("Target", "") for link in trees.get("word/_rels/document.xml.rels", ET.Element("x"))
               if link.get("TargetMode") == "External"}
    blocks, title, counted = [], None, {}

    def pieces(node, href=None, flip=""):
        """The paragraph's runs: (text, emphasis, hidden) in order, through links, content controls and tracked insertions.
        ``flip`` is the look the paragraph's style gives every word (a heading's bold, a quote's italic)."""
        for child in node:
            if child.tag == w + "r":
                props = child.find(w + "rPr")
                text = "".join(part.text or "" if part.tag == w + "t" else "\t" if part.tag == w + "tab" else "\n"
                               for part in child if part.tag in (w + "t", w + "tab", w + "br", w + "cr"))
                face = props.find(w + "rFonts").get(w + "ascii", "") if props is not None and props.find(w + "rFonts") is not None else ""
                look = {name: True for name, tag in (("bold", "b"), ("italic", "i"), ("strike", "strike")) if on(props, tag)}
                if flip and props is not None and props.find(w + flip[:1]) is not None:      # taken off where the style gives it
                    look[flip] = not look.pop(flip, False)
                    look = {name: value for name, value in look.items() if value}
                if re.match(r"(?i)consolas|courier|menlo|monaco|.*\bmono", face):
                    look["code"] = True
                if href:
                    look["href"] = href
                yield text, look, on(props, "vanish")
            elif child.tag == w + "hyperlink":
                yield from pieces(child, targets.get(child.get("{" + _REL + "}id")), flip)
            elif child.tag in (w + "ins", w + "smartTag", w + "sdt", w + "sdtContent"):
                yield from pieces(child, href, flip)

    def visible_runs(read):
        runs = []
        for text, look, unseen in read:
            if unseen or not text:
                continue
            if runs and {k: v for k, v in runs[-1].items() if k != "text"} == look:
                runs[-1]["text"] += text
            else:
                runs.append({"text": text, **look})
        return runs

    def paragraph(node):
        nonlocal title
        layout = node.find(w + "pPr")
        name, outline = styles.get(val(layout, "w:pStyle"), ("", None))
        outline = val(layout, "w:outlineLvl", outline)
        indent = layout.find(w + "ind") if layout is not None else None
        left, hanging = ((int(indent.get(w + key, "0")) if indent is not None and indent.get(w + key, "0").lstrip("-").isdigit() else 0)
                         for key in ("left", "hanging"))
        level = re.fullmatch(r"heading ([1-6])", name)
        headed = level or (outline or "").isdigit() and int(outline) < 6
        quoted, fixed = re.search(r"\bquot", name), re.search(r"preformatted|plain text|\bcode\b", name)      # Word's and LibreOffice's names
        read = list(pieces(node, flip="bold" if headed else "italic" if quoted else ""))
        hidden = "".join(text for text, _, unseen in read if unseen)
        runs = visible_runs(read)
        text = "".join(run["text"] for run in runs)
        listed = layout.find(w + "numPr") if layout is not None else None
        if name == "title" and title is None:
            title = text.strip()
        elif not text.strip():
            if layout is not None and layout.find(w + "pBdr") is not None:
                blocks.append({"kind": "rule"})
        elif headed:
            blocks.append({"kind": "heading", "level": int(level[1]) if level else int(outline) + 1, "text": text, "runs": runs})
        elif fixed or all(run.get("code") for run in runs):   # this module's code carries its language unseen: two of them stay two
            mine = any(unseen for _, _, unseen in read)
            if not mine and blocks and blocks[-1]["kind"] == "code" and blocks[-1].pop("joins", False) is not None:
                blocks[-1]["text"] += "\n" + text
                blocks[-1]["joins"] = True
            else:
                blocks.append({"kind": "code", "lang": hidden.strip() if mine else "", "text": text, **({} if mine else {"joins": True})})
        elif listed is not None:
            depth = min(8, int(val(listed, "w:ilvl", "0") or 0))
            key = val(listed, "w:numId")
            if numbering.get(key, {}).get(str(depth), "bullet") == "bullet":
                mark = "•"
            else:
                counted[key, depth] = counted.get((key, depth), 0) + 1
                for deeper in [other for other in counted if other[0] == key and other[1] > depth]:
                    del counted[deeper]
                mark = f"{counted[key, depth]}."
            blocks.append({"kind": "item", "depth": depth, "mark": mark, "text": text, "runs": runs})
        elif hanging == 360 and left >= 360 and (marked := re.match(r"(•|☐|☑|[0-9]{1,4}\.) ", text)) and not runs[0].keys() - {"text"}:
            runs[0]["text"] = runs[0]["text"][len(marked[0]):]
            blocks.append({"kind": "item", "depth": min(8, left // 360 - 1), "mark": marked[1], "text": text[len(marked[0]):],
                           "runs": [run for run in runs if run["text"]]})
        elif quoted or left >= 720 and not hanging:
            blocks.append({"kind": "quote", "text": text, "runs": runs})
        else:
            blocks.append({"kind": "text", "text": text, "runs": runs})

    # Content controls and tracked insertions may wrap table rows, cells or
    # cell content. Unwrap only the same transparent containers as body();
    # never descend through a nested table when reading the outer cell.
    def table_children(node, tag):
        for child in node:
            if child.tag == w + tag:
                yield child
            elif child.tag in (w + "sdt", w + "sdtContent", w + "ins"):
                yield from table_children(child, tag)

    def read_table(table):
        rows, cell_runs, nested = [], [], []
        for row in table_children(table, "tr"):
            cells, styles_row = [], []
            for cell in table_children(row, "tc"):
                read = []
                for n, para in enumerate(table_children(cell, "p")):
                    if n:
                        read.append(("\n", {}, False))
                    explicit_header = val(para.find(w + "pPr"), "w:pStyle") == "TableCellHeader"
                    for text, look, unseen in pieces(para):
                        if not rows and not explicit_header:
                            look.pop("bold", None)   # ordinary header baseline, not authored emphasis
                        read.append((text, look, unseen))
                runs = visible_runs(read)
                while runs and not runs[0]["text"].lstrip():
                    runs.pop(0)
                while runs and not runs[-1]["text"].rstrip():
                    runs.pop()
                if runs:
                    runs[0]["text"] = runs[0]["text"].lstrip()
                    runs[-1]["text"] = runs[-1]["text"].rstrip()
                cells.append("".join(run["text"] for run in runs))
                styles_row.append(_styled_runs(runs))
                nested.extend(table_children(cell, "tbl"))
            if cells:
                rows.append(cells[:64])
                cell_runs.append(styles_row[:64])
        rows, cell_runs = rows[:1000], cell_runs[:1000]
        if rows:
            block = {"kind": "table", "rows": rows}
            if any(cell is not None for row in cell_runs for cell in row):
                block["cell_runs"] = cell_runs
            blocks.append(block)
        for inner in nested:                              # a table inside a cell stays its own table, after the frame
            read_table(inner)

    def body(node):
        for child in node:
            if child.tag == w + "p":
                paragraph(child)
            elif child.tag == w + "tbl":
                read_table(child)
            elif child.tag in (w + "sdt", w + "sdtContent", w + "ins"):
                body(child)

    found = trees["word/document.xml"].find(w + "body") if "word/document.xml" in trees else None
    if found is None:
        raise ValueError("not a Word file (.docx)")
    body(found)
    for block in blocks:
        block.pop("joins", None)
        if block.get("runs") is not None and not any(run.keys() - {"text"} for run in block["runs"]):
            del block["runs"]                                  # plain words need no runs
    return {"title": title or "", "blocks": page_blocks(blocks[:5000])}


# 📽 A deck of editor scenes as a PPTX: the scene editor (PySaiyanWeBoo's slide studio) checks the deck, measures its text and
# draws what Office cannot keep; this part says the rest in Office's XML. Same deck, same bytes (a stored ZIP, one fixed date).
_DECK_LIMIT = 32 * 1024 * 1024


def _js_round(value):
    floor = math.floor(value)                                               # JavaScript's Math.round: a half goes up
    return floor + 1 if value - floor >= 0.5 else floor


def deck_layer_native(layer):
    """Whether a scene layer stays an editable shape or text box: rectangles, ellipses, triangles, text that is not a stamp,
    arrows with a triangular head. Anything else goes in as a picture."""
    return (layer.get("kind") in ("rect", "ellipse", "triangle") or (layer.get("kind") == "text" and not layer.get("mono"))
            or (layer.get("kind") == "arrow" and layer.get("headStyle") != "beginner"))


def zip_stored(files):
    """A ZIP of ``files`` (name to text or bytes) in their order, stored without compression, UTF-8 names, one fixed date
    (2000-01-01), so the same files give the same bytes; at most 32 MiB. What a PPTX, a DOCX or an XLSX is packed in."""
    import struct, zlib
    entries = [(name.encode("utf-8"), data.encode("utf-8") if isinstance(data, str) else data) for name, data in files.items()]
    if not all(isinstance(data, (bytes, bytearray)) for _, data in entries):
        raise ValueError("ZIPデータが不正です。")
    if 22 + sum(76 + 2 * len(name) + len(data) for name, data in entries) > _DECK_LIMIT:
        raise ValueError("PPTXは32MiB以下にしてください。")
    date, out, central = (20 << 9) | (1 << 5) | 1, bytearray(), bytearray()
    for name, data in entries:
        fields = (0x800, 0, 0, date, zlib.crc32(data), len(data), len(data), len(name), 0)
        central += struct.pack("<IHHHHHHIIIHHHHHII", 0x02014B50, 20, 20, *fields, 0, 0, 0, 0, len(out)) + name
        out += struct.pack("<IHHHHHIIIHH", 0x04034B50, 20, *fields) + name + data
    return bytes(out + central + struct.pack("<IHHHHIIH", 0x06054B50, 0, 0, len(entries), len(entries), len(central), len(out), 0))


def deck_pptx(deck, shell, picture=None, *, text_lines, arrow_points):
    """A checked deck ``{"title", "slides": [scene, ...]}`` (scenes of one size: ``width``, ``height``, ``background``, ``layers``)
    as a PPTX: ``{"data": bytes, "native", "images", "slides"}``. ``shell`` is the empty package the slides go into, part name to
    text (content types, presentation, master, layout, theme). The editor says what only it knows: ``text_lines(layer)`` the
    lines of a text box, one list a paragraph; ``arrow_points(layer)`` the three corners of an arrow's head; ``picture(layer,
    scene)`` PNG bytes for a layer that is not native (``deck_layer_native``). Text boxes (including generic Gothic and Mincho faces),
    rectangles, ellipses, triangles and arrows (a group of shaft and head) stay editable and are counted in ``native``; equal
    pictures are stored once. A whole slide is never one picture. Refusals are ``ValueError`` in the editor's words (Japanese)."""
    files = dict(shell)
    if not all(isinstance(files.get(part), str) for part in ("[Content_Types].xml", "ppt/presentation.xml", "ppt/_rels/presentation.xml.rels", "docProps/core.xml")):
        raise ValueError("PPTXの空パッケージが不正です。")
    a, pres, rel = "http://schemas.openxmlformats.org/drawingml/2006/main", "http://schemas.openxmlformats.org/presentationml/2006/main", _REL
    declaration = _HEAD.rstrip("\n")
    unit = 9144000 / max(deck["slides"][0]["width"], deck["slides"][0]["height"])

    def emu(n):
        return _js_round(n * unit)

    def xml(text):
        if any((ord(c) < 32 and ord(c) not in (9, 10, 13)) or 0xD800 <= ord(c) <= 0xDFFF or ord(c) in (0xFFFE, 0xFFFF) for c in text):
            raise ValueError("PPTXに保存できない制御文字が含まれています。")
        return escape(text, {'"': "&quot;", "'": "&apos;"})

    def nv(shape_id, name, tx=False):
        box = ' txBox="1"' if tx else ""
        return f'<p:nvSpPr><p:cNvPr id="{shape_id}" name="{xml(name)}"/><p:cNvSpPr{box}/><p:nvPr/></p:nvSpPr>'

    def transform(l):
        return f'<a:xfrm rot="{_js_round(l["rotation"] * 60000)}"><a:off x="{emu(l["x"])}" y="{emu(l["y"])}"/><a:ext cx="{emu(l["w"])}" cy="{emu(l["h"])}"/></a:xfrm>'

    def fill(color, opacity):
        return "<a:noFill/>" if color == "none" else f'<a:solidFill><a:srgbClr val="{color[1:].upper()}"><a:alpha val="{_js_round(opacity * 100000)}"/></a:srgbClr></a:solidFill>'

    def line(l):
        return f'<a:ln w="{emu(l["strokeWidth"])}">{fill(l["stroke"], l["opacity"]) if l["strokeWidth"] else "<a:noFill/>"}<a:prstDash val="solid"/></a:ln>'

    media = {}
    native = images = 0
    slide_ids, pres_rels = [], []
    for number, scene in enumerate(deck["slides"], 1):
        parts, rels, next_id = [], [f'<Relationship Id="rIdLayout" Type="{rel}/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'], 2
        for l in scene["layers"]:
            name = l.get("name") or l["id"]
            if l["kind"] == "text" and not l.get("mono"):
                size = _js_round(l["fontSize"] * unit / 127)
                font = l.get("font")
                latin, east_asian = _DECK_TEXT_FACES.get(font, (_FACE, _FACE)) if isinstance(font, str) else (_FACE, _FACE)
                if not 100 <= size <= 400000:
                    raise ValueError("PPTXの文字サイズが1〜4000ptの範囲を超えています。キャンバスまたは文字サイズを調整してください。")
                italic = ' i="1"' if l.get("italic") else ""
                properties = f'<a:rPr lang="ja-JP" sz="{size}" b="{1 if l.get("bold") else 0}"{italic}>{fill(l["fill"], l["opacity"])}<a:latin typeface="{latin}"/><a:ea typeface="{east_asian}"/></a:rPr>'
                paragraphs = "".join(                                    # a typed newline is a paragraph, a measured wrap an editable line break
                    f'<a:p><a:pPr><a:lnSpc><a:spcPts val="{_js_round(size * 1.3)}"/></a:lnSpc><a:spcBef><a:spcPts val="0"/></a:spcBef><a:spcAft><a:spcPts val="0"/></a:spcAft></a:pPr>'
                    + f"<a:br>{properties}</a:br>".join(f'<a:r>{properties}<a:t xml:space="preserve">{xml(t)}</a:t></a:r>' for t in lines)
                    + f'<a:endParaRPr lang="ja-JP" sz="{size}"/></a:p>' for lines in text_lines(l))
                parts.append(f'<p:sp>{nv(next_id, name, True)}<p:spPr>{transform(l)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>'
                             f'<p:txBody><a:bodyPr wrap="{"square" if l.get("wrap") else "none"}" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t" vertOverflow="overflow"><a:noAutofit/></a:bodyPr>'
                             f"<a:lstStyle/>{paragraphs}</p:txBody></p:sp>")
                next_id += 1
                native += 1
            elif l["kind"] in ("rect", "ellipse", "triangle"):
                parts.append(f'<p:sp>{nv(next_id, name)}<p:spPr>{transform(l)}<a:prstGeom prst="{l["kind"]}"><a:avLst/></a:prstGeom>{fill(l["fill"], l["opacity"])}{line(l)}</p:spPr></p:sp>')
                next_id += 1
                native += 1
            elif l["kind"] == "arrow" and l.get("headStyle") != "beginner":
                points = arrow_points(l)
                group_id, shaft_id, head_id = next_id, next_id + 1, next_id + 2
                next_id += 3
                group = (f'<a:xfrm rot="{_js_round(l["rotation"] * 60000)}"><a:off x="{emu(l["x"])}" y="{emu(l["y"])}"/><a:ext cx="{emu(l["w"])}" cy="{emu(l["h"])}"/>'
                         f'<a:chOff x="0" y="0"/><a:chExt cx="{emu(l["w"])}" cy="{emu(l["h"])}"/></a:xfrm>')
                local = {**l, "x": 0, "y": 0, "rotation": 0}
                shaft = {**local, "y": l["h"] / 2, "h": 0}
                custom = (f'<a:custGeom><a:avLst/><a:gdLst/><a:ahLst/><a:cxnLst/><a:rect l="0" t="0" r="r" b="b"/><a:pathLst><a:path w="{emu(l["w"])}" h="{emu(l["h"])}">'
                          f'<a:moveTo><a:pt x="{emu(points[0][0])}" y="{emu(points[0][1])}"/></a:moveTo>'
                          + "".join(f'<a:lnTo><a:pt x="{emu(p[0])}" y="{emu(p[1])}"/></a:lnTo>' for p in points[1:]) + "<a:close/></a:path></a:pathLst></a:custGeom>")
                parts.append(f'<p:grpSp><p:nvGrpSpPr><p:cNvPr id="{group_id}" name="{xml(name)}"/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr>{group}</p:grpSpPr>'
                             f'<p:sp>{nv(shaft_id, "Arrow shaft")}<p:spPr>{transform(shaft)}<a:prstGeom prst="line"><a:avLst/></a:prstGeom><a:noFill/>{line(l)}</p:spPr></p:sp>'
                             f'<p:sp>{nv(head_id, "Arrow head")}<p:spPr>{transform(local)}{custom}{fill(l["fill"], l["opacity"])}<a:ln><a:noFill/></a:ln></p:spPr></p:sp></p:grpSp>')
                native += 2
            else:
                if not callable(picture):
                    raise ValueError("画像化が必要なレイヤーがあります。ブラウザから書き出してください。")
                png = picture(l, scene)
                if not (isinstance(png, (bytes, bytearray)) and bytes(png[:8]) == b"\x89PNG\r\n\x1a\n"):
                    raise ValueError("埋め込み画像はPNGが必要です。")
                png = bytes(png)
                if png not in media:
                    media[png] = f"image{len(media) + 1}.png"
                    files["ppt/media/" + media[png]] = png
                images += 1
                rels.append(f'<Relationship Id="rIdImage{images}" Type="{rel}/image" Target="../media/{media[png]}"/>')
                parts.append(f'<p:pic><p:nvPicPr><p:cNvPr id="{next_id}" name="{xml(name)}"/><p:cNvPicPr><a:picLocks noChangeAspect="1"/></p:cNvPicPr><p:nvPr/></p:nvPicPr>'
                             f'<p:blipFill><a:blip r:embed="rIdImage{images}"><a:alphaModFix amt="{_js_round(l["opacity"] * 100000)}"/></a:blip><a:stretch><a:fillRect/></a:stretch></p:blipFill>'
                             f'<p:spPr>{transform(l)}<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr></p:pic>')
                next_id += 1
        background = "<a:noFill/>" if scene["background"] == "none" else f'<a:solidFill><a:srgbClr val="{scene["background"][1:]}"/></a:solidFill>'
        files[f"ppt/slides/slide{number}.xml"] = (
            declaration + f'<p:sld xmlns:a="{a}" xmlns:r="{rel}" xmlns:p="{pres}"><p:cSld name="Slide {number}"><p:bg><p:bgPr>{background}<a:effectLst/></p:bgPr></p:bg>'
            '<p:spTree><p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr><p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>{"".join(parts)}</p:spTree></p:cSld><p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr></p:sld>')
        files[f"ppt/slides/_rels/slide{number}.xml.rels"] = declaration + f'<Relationships xmlns="{_PACKAGE}/relationships">{"".join(rels)}</Relationships>'
        slide_ids.append(f'<p:sldId id="{255 + number}" r:id="rIdBrowserSlide{number}"/>')
        pres_rels.append(f'<Relationship Id="rIdBrowserSlide{number}" Type="{rel}/slide" Target="slides/slide{number}.xml"/>')
    first = deck["slides"][0]
    files["ppt/presentation.xml"] = re.sub(r"<p:sldSz[^>]*/>", lambda _: f'<p:sldSz cx="{emu(first["width"])}" cy="{emu(first["height"])}"/>', re.sub(
        r"<p:sldIdLst>[\s\S]*?</p:sldIdLst>", lambda _: f'<p:sldIdLst>{"".join(slide_ids)}</p:sldIdLst>', files["ppt/presentation.xml"], count=1), count=1)
    files["ppt/_rels/presentation.xml.rels"] = re.sub(r'<Relationship\b[^>]*Type="[^"]*/slide"[^>]*/>', "", files["ppt/_rels/presentation.xml.rels"]).replace(
        "</Relationships>", "".join(pres_rels) + "</Relationships>", 1)
    overrides = "".join(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
                        for i in range(1, len(deck["slides"]) + 1))
    files["[Content_Types].xml"] = re.sub(r'<Override\b[^>]*PartName="/ppt/slides/[^"]*"[^>]*/>', "", files["[Content_Types].xml"]).replace("</Types>", overrides + "</Types>", 1)
    title = xml(deck["title"])
    files["docProps/core.xml"] = re.sub(r"<dc:title>[\s\S]*?</dc:title>", lambda _: f"<dc:title>{title}</dc:title>", files["docProps/core.xml"], count=1)
    files["docProps/app.xml"] = (declaration + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"><Application>Ironmate</Application>'
                                 f"<Slides>{len(deck['slides'])}</Slides><Notes>0</Notes><HiddenSlides>0</HiddenSlides></Properties>")
    return {"data": zip_stored(files), "native": native, "images": images, "slides": len(deck["slides"])}


def deck_file(deck, shell):
    """📽 ``deck_pptx`` as JSON, for a page that measured its deck itself (studio_model.cjs ``pptxRequest``, in a Pyodide room):
    each text box carries its ``lines`` (lists of strings, one a paragraph), each arrow its head's ``points`` and each layer that
    goes in as a picture its ``png`` (base64). ``{name, type, base64, native, images, slides}``, ``name`` from the deck's title."""
    def lines(layer):
        value = layer.get("lines")
        if not (isinstance(value, list) and all(isinstance(p, list) and all(isinstance(t, str) for t in p) for p in value)):
            raise ValueError("文字の行が不正です。ページから書き出し直してください。")
        return value

    def points(layer):
        value = layer.get("points")
        if not (isinstance(value, list) and len(value) == 3 and all(
                isinstance(p, list) and len(p) == 2 and all(isinstance(n, (int, float)) and math.isfinite(n) for n in p) for p in value)):
            raise ValueError("矢印の形が不正です。ページから書き出し直してください。")
        return value

    def picture(layer, scene):
        value = layer.get("png")
        if not isinstance(value, str):
            raise ValueError("画像化が必要なレイヤーがあります。ブラウザから書き出してください。")
        return base64.b64decode(value, validate=True)

    if not (isinstance(deck, dict) and isinstance(deck.get("slides"), list) and deck["slides"] and isinstance(shell, dict)):
        raise ValueError("スライドは1〜20枚です。")
    made = deck_pptx(deck, shell, picture, text_lines=lines, arrow_points=points)
    return {**_file("pptx", made["data"], deck.get("title"), "Ironmate"), **{k: made[k] for k in ("native", "images", "slides")}}
