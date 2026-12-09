"""📄📊📽 A page's blocks as a Word, an Excel or a PowerPoint file.

A page arrives as what it shows, already read into blocks (the caller's work: PySaiyanWeBoo's header reads its own
Markdown into them). A block is ``{kind: heading, level, text}``, ``{kind: text | quote, text}``,
``{kind: item, depth, mark, text}``, ``{kind: table, rows}``, ``{kind: code, lang, text}`` or ``{kind: rule}``; every
text is plain words. This module says them in Office's XML and knows nothing of pages, Markdown or a browser:

* ``docx`` — a title, headings in Word's own heading styles, paragraphs, list items, tables, code in a fixed-width face;
* ``xlsx`` — a ``page`` sheet with one block a row and every table on a sheet of its own (a plain decimal is a number),
  written by ``xlsx_ooxml.write_package``;
* ``pptx`` — a title slide, then a slide at each heading of the first two levels (a long one goes on over the next),
  each slide written by ``pptx_mapping.write_slide_xml`` into the package shell (``slide_shell.json``).

Standard library only, so the same file is made by the CLI, by Node (``py_launch``) and in a Pyodide room. The same
blocks give the same bytes. These files are for reading: nothing here opens one again. Each kind loads only its own
writer, so a caller that vendors this module for ``docx`` alone needs no other file of ``ironlib``.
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


def _words(value, name, limit):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError(f"{name} is text of at most {limit} characters")
    return _INVALID.sub("", value.replace("\r\n", "\n").replace("\r", "\n"))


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
        elif kind in ("heading", "text", "quote", "item", "code"):
            item = {"kind": kind, "text": _words(block.get("text"), "a block's text", 1 << 20)}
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


def _relationships(rows):
    return (f'{_HEAD}<Relationships xmlns="{_PACKAGE}/relationships">'
            + "".join(f'<Relationship Id="rId{n}" Type="{kind}" Target="{target}"/>' for n, (kind, target) in enumerate(rows, 1))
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


def _docx(blocks, title, saved):
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    kind = "application/vnd.openxmlformats-officedocument.wordprocessingml"

    def run(text, props=""):
        return ("<w:r>" + (f"<w:rPr>{props}</w:rPr>" if props else "")
                + "<w:br/>".join(f'<w:t xml:space="preserve">{escape(part)}</w:t>' for part in text.split("\n")) + "</w:r>")

    def para(text, layout="", props=""):
        return "<w:p>" + (f"<w:pPr>{layout}</w:pPr>" if layout else "") + run(text, props) + "</w:p>"

    body = [para(title, '<w:pStyle w:val="Title"/>')]
    for block in blocks:
        if block["kind"] == "heading":
            body.append(para(block["text"], f'<w:pStyle w:val="Heading{block["level"]}"/>'))
        elif block["kind"] == "item":
            body.append(para(block["mark"] + " " + block["text"], f'<w:ind w:left="{360 * (block["depth"] + 1)}" w:hanging="360"/>'))
        elif block["kind"] == "quote":
            body.append(para(block["text"], '<w:ind w:left="720"/>', "<w:i/>"))
        elif block["kind"] == "code":
            body.append(para(block["text"], '<w:shd w:val="clear" w:color="auto" w:fill="F3F4F6"/>',
                             '<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:eastAsia="MS Gothic" w:cs="Consolas"/>'))
        elif block["kind"] == "rule":
            body.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto"/></w:pBdr></w:pPr></w:p>')
        elif block["kind"] == "table":
            width = max(len(row) for row in block["rows"])
            edges = "".join(f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
                            for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
            body.append(
                f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{edges}</w:tblBorders></w:tblPr>'
                f'<w:tblGrid>{"<w:gridCol/>" * width}</w:tblGrid>' + "".join(
                    "<w:tr>" + "".join(f'<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr>{para(cell, props="<w:b/>" if n == 0 else "")}</w:tc>'
                                       for cell in [*row, *[""] * (width - len(row))]) + "</w:tr>"
                    for n, row in enumerate(block["rows"])) + "</w:tbl>")
        else:
            body.append(para(block["text"]))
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
        + "</w:styles>")
    document = (f'{_HEAD}<w:document xmlns:w="{w}"><w:body>{"".join(body)}<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
                '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr></w:body></w:document>')
    types = (f'{_HEAD}<Types xmlns="{_PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             f'<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="{kind}.document.main+xml"/>'
             f'<Override PartName="/word/styles.xml" ContentType="{kind}.styles+xml"/>'
             '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>')
    return _package([("[Content_Types].xml", types),
                     ("_rels/.rels", _relationships([(_REL + "/officeDocument", "word/document.xml"),
                                                     (_PACKAGE + "/relationships/metadata/core-properties", "docProps/core.xml")])),
                     ("word/document.xml", document), ("word/styles.xml", styles),
                     ("word/_rels/document.xml.rels", _relationships([(_REL + "/styles", "styles.xml")])), ("docProps/core.xml", _core(title, saved))])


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
    ``title`` its name and ``saved`` the UTC time written into its properties (``2026-12-09T03:20:00Z``).
    Raises ValueError instead of truncating XLSX beyond 99 tables or PPTX beyond 60 slides."""
    if kind not in KINDS:
        raise ValueError("kind is docx, xlsx or pptx")
    if not isinstance(saved, str) or not _SAVED.match(saved):
        raise ValueError("saved is a UTC time such as 2000-01-01T00:00:00Z")
    blocks, title = page_blocks(blocks), _words(title, "title", 200).strip() or "page"
    return _docx(blocks, title, saved) if kind == "docx" else _xlsx(blocks, title) if kind == "xlsx" else _pptx(blocks, title, saved)


def page_file(kind, blocks, title="", saved="2000-01-01T00:00:00Z"):
    """``page_bytes`` as JSON, for a caller that cannot take bytes (a Pyodide room, Node): ``{name, type, base64}``,
    ``name`` the title as a file name any system takes."""
    data = page_bytes(kind, blocks, title, saved)
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\s]+', " ", title if isinstance(title, str) else "").strip()[:80].strip() or "page"
    return {"name": f"{name}.{kind}", "type": KINDS[kind], "base64": base64.b64encode(data).decode("ascii")}
