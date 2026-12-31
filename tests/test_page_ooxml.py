"""📄📊📽 page_ooxml: a page's blocks as a Word, an Excel or a PowerPoint file (ironlib/page_ooxml.py)."""
import base64, io, posixpath, random, re, subprocess, sys
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from ironlib import page_ooxml as u
from ironlib import pptx_mapping, pptx_ooxml, xlsx_ooxml

ROOT = Path(__file__).resolve().parents[1]
TITLE, SAVED = 'P / "save"?', "2026-12-09T02:30:00.123Z"


def page(rng):
    """A page as a header hands it over, with A×10^-N numbers chosen at random among the table's cells."""
    numbers = [(a, n) for a, n in ((rng.randint(1, 9), rng.randint(1, 9)) for _ in range(3))]
    return numbers, [
        {"kind": "quote", "text": "https://example.test/p · " + SAVED},
        {"kind": "heading", "level": 1, "text": "巻物 & Scroll"},
        {"kind": "text", "text": "A bold word and a link (http://x/docs/x.html).\nNext line *kept*."},
        {"kind": "item", "depth": 0, "mark": "•", "text": "one"}, {"kind": "item", "depth": 1, "mark": "•", "text": "inner"},
        {"kind": "item", "depth": 0, "mark": "2.", "text": "second"},
        {"kind": "table", "rows": [["名前", "値"], ["a|b", "1"], ["c", ""], ["007", "-2.50"], ["=SUM(B2:B4)", "x"],
                                   *([f"{a}e-{n}", f"{a / 10 ** n:.{n}f}"] for a, n in numbers)]},
        {"kind": "code", "lang": "python", "text": 'def f():\n\n    return "```"'}, {"kind": "rule"},
        {"kind": "heading", "level": 2, "text": "第2節 <&> 𝄞\x07"}, {"kind": "text", "text": "tail"},
        {"kind": "table", "rows": [["x"], ["y"]]}, {"kind": "heading", "level": 3, "text": "deeper"}]


def parts(data):
    """The package's parts, each read as XML, after checking that every part named in it is there."""
    with ZipFile(io.BytesIO(data)) as archive:
        assert archive.testzip() is None
        texts = {name: archive.read(name).decode("utf-8") for name in archive.namelist()}
    trees = {name: ET.fromstring(text) for name, text in texts.items()}
    assert {node.get("PartName")[1:] for node in trees["[Content_Types].xml"] if node.get("PartName")} <= set(texts)
    for name in texts:
        if name.endswith(".rels"):
            for relationship in trees[name]:
                if relationship.get("TargetMode") == "External":      # a link leaves the package
                    continue
                assert posixpath.normpath(name.split("_rels/")[0] + relationship.get("Target")) in texts, (name, relationship.get("Target"))
    return texts


@pytest.mark.parametrize("seed", [20261209, 7])
def test_a_page_is_written_as_word_excel_and_powerpoint(seed):
    numbers, blocks = page(random.Random(seed))
    made = {kind: u.page_bytes(kind, blocks, TITLE, SAVED) for kind in u.KINDS}
    for kind, data in made.items():
        assert data == u.page_bytes(kind, blocks, TITLE, SAVED)                      # the same blocks, the same bytes
        assert "\x07" not in "".join(parts(data).values())

    word = parts(made["docx"])
    document = word["word/document.xml"]
    assert '<w:pStyle w:val="Title"/></w:pPr><w:r><w:t xml:space="preserve">P / "save"?</w:t>' in document
    assert '<w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t xml:space="preserve">第2節 &lt;&amp;&gt; 𝄞</w:t>' in document
    assert '</w:t><w:br/><w:t xml:space="preserve">Next line *kept*.</w:t>' in document and document.count("<w:tbl>") == 2
    assert document.count("<w:tr>") == 5 + len(numbers) + 2 and '<w:ind w:left="720" w:hanging="360"/>' in document
    assert all(f'w:styleId="Heading{n}"' in word["word/styles.xml"] for n in range(1, 7)) and "Meiryo" in word["word/styles.xml"]
    assert "<dc:title>P / \"save\"?</dc:title>" in word["docProps/core.xml"] and ">2026-12-09T02:30:00Z</dcterms:created>" in word["docProps/core.xml"]

    book = xlsx_ooxml.read_spec(made["xlsx"])                                         # Ironmate's own reader takes it back
    assert [sheet["name"] for sheet in book["sheets"]] == ["page", "table 1", "table 2"]
    first = [[cell and cell.get("v") for cell in row] for row in book["sheets"][0]["rows"]]
    assert first[:3] == [["title", TITLE], ["quote", "https://example.test/p · " + SAVED], ["heading1", "巻物 & Scroll"]]
    assert ["item", "  • inner"] in first and ["table", "table 2"] in first and ["heading3", "deeper"] in first
    table = [[cell and cell.get("v") for cell in row] for row in book["sheets"][1]["rows"]]
    assert table[:5] == [["名前", "値"], ["a|b", 1], ["c", None], ["007", -2.5], ["=SUM(B2:B4)", "x"]]   # words stay words: no formula is made
    assert "<f>" not in "".join(parts(made["xlsx"]).values())
    for (a, n), row in zip(numbers, table[5:]):                                       # a plain decimal is a number; 3e-5 stays words
        assert row[0] == f"{a}e-{n}" and isinstance(row[1], float) and row[1] == pytest.approx(a * 10 ** -n, rel=1e-12)

    with ZipFile(io.BytesIO(made["pptx"])) as deck:
        members = pptx_ooxml.ordered_slide_members(deck)
        slides = [pptx_mapping.read_slide_xml(deck.read(member)) for member in members]
    assert members == [f"ppt/slides/slide{n}.xml" for n in (1, 2, 3, 4)] and "ppt/notesSlides/notesSlide1.xml" not in parts(made["pptx"])
    said = [[[run["text"] for paragraph in shape["paragraphs"] for run in paragraph["runs"]] for shape in slide["objects"]] for slide in slides]
    assert [shapes[0] for shapes in said] == [[TITLE], ["巻物 & Scroll"], ["巻物 & Scroll"], ["第2節 <&> 𝄞"]]   # 16 rows: the second goes on
    assert said[1][1][:5] == ["A bold word and a link (http://x/docs/x.html).", "Next line *kept*.", "• one", "  • inner", "2. second"]
    assert "名前 | 値" in said[1][1] and [*said[1][1], *said[2][1]][-3:] == ["def f():", "", '    return "```"'] and said[3][1] == ["tail", "x", "y", "deeper"]
    assert all(run.get("fontFace") == "Meiryo" for slide in slides for shape in slide["objects"] for paragraph in shape["paragraphs"] for run in paragraph["runs"])
    assert "<Slides>4</Slides>" in parts(made["pptx"])["docProps/app.xml"]


def test_a_long_page_goes_on_over_more_slides():
    long = [{"kind": "heading", "level": 1, "text": "長い"}, *({"kind": "text", "text": f"{n} " + "長い行" * 30} for n in range(12))]
    with ZipFile(io.BytesIO(u.page_bytes("pptx", long, "t"))) as deck:
        slides = [pptx_mapping.read_slide_xml(deck.read(member)) for member in pptx_ooxml.ordered_slide_members(deck)]
    assert len(slides) == 4 and [slide["objects"][0]["paragraphs"][0]["runs"][0]["text"] for slide in slides] == ["t", *["長い"] * 3]
    assert sum(len(slide["objects"][1]["paragraphs"]) for slide in slides[1:]) == 12          # every line once, in order


def test_page_exports_keep_the_last_supported_slide_and_table_and_refuse_overflow():
    headings = [{"kind": "heading", "level": 2, "text": f"heading-{n}"} for n in range(1, 61)]
    with ZipFile(io.BytesIO(u.page_bytes("pptx", headings[:-1], "t"))) as deck:
        members = pptx_ooxml.ordered_slide_members(deck)
        assert len(members) == 60
        slide = pptx_mapping.read_slide_xml(deck.read(members[-1]))
        assert slide["objects"][0]["paragraphs"][0]["runs"][0]["text"] == "heading-59"
    with pytest.raises(ValueError, match="at most 60 slides"):
        u.page_file("pptx", headings, "t")

    tables = [{"kind": "table", "rows": [[f"marker-{n}"]]} for n in range(1, 101)]
    book = xlsx_ooxml.read_spec(u.page_bytes("xlsx", tables[:-1], "t"))
    assert len(book["sheets"]) == 100
    assert [cell["v"] for cell in book["sheets"][0]["rows"][-1]] == ["table", "table 99"]
    assert book["sheets"][-1]["rows"][0][0]["v"] == "marker-99"
    with pytest.raises(ValueError, match="at most 99 tables"):
        u.page_file("xlsx", tables, "t")


def test_each_kind_loads_only_its_own_writer():
    """A caller that vendors page_ooxml for one kind needs only that kind's files: a docx with nothing else of ironlib."""
    script = ("import sys\nfrom ironlib import page_ooxml as u\n"
              "seen = lambda: sorted(name for name in sys.modules if name.startswith('ironlib.') and name != 'ironlib.page_ooxml')\n"
              "assert seen() == [], seen()\nu.page_bytes('docx', [{'kind': 'text', 'text': 'x'}], 't')\nassert seen() == [], seen()\n"
              "u.page_bytes('xlsx', [], 't')\nassert seen() == ['ironlib.xlsx_ooxml', 'ironlib.xlsx_spec', 'ironlib.xml_structure'], seen()\n"
              "u.page_bytes('pptx', [], 't')\nassert 'ironlib.pptx_mapping' in seen()\n")
    done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_page_file_is_json_and_what_is_not_a_page_is_refused():
    made = u.page_file("docx", [], 'a/b: "c"?\n d')
    assert made["name"] == "a b c d.docx" and made["type"] == u.KINDS["docx"]
    assert base64.b64decode(made["base64"]) == u.page_bytes("docx", [], 'a/b: "c"?\n d')
    assert "<dc:title>page</dc:title>" in parts(u.page_bytes("docx", [], "  "))["docProps/core.xml"] and u.page_file("pptx", [], "")["name"] == "page.pptx"
    text = {"kind": "text", "text": "x"}
    for bad in (("odt", []), ("docx", None), ("docx", [text] * 5001), ("docx", [{"kind": "picture"}]), ("docx", ["x"]),
                ("docx", [{"kind": "text", "text": 1}]), ("docx", [{"kind": "heading", "level": 7, "text": "x"}]),
                ("docx", [{"kind": "heading", "level": True, "text": "x"}]), ("docx", [{"kind": "item", "depth": 9, "text": "x"}]),
                ("xlsx", [{"kind": "table", "rows": []}]), ("xlsx", [{"kind": "table", "rows": [["x"] * 65]}]),
                ("xlsx", [{"kind": "table", "rows": [[1]]}]), ("pptx", [{"kind": "text", "text": "x" * ((1 << 20) + 1)}]),
                ("docx", [text], 5), ("docx", [text], "t", "yesterday"), ("docx", [text], "t" * 201)):
        with pytest.raises(ValueError):
            u.page_bytes(*bad)
    assert re.fullmatch(r"[A-Za-z0-9+/=]+", made["base64"])


RICH = [
    {"kind": "heading", "level": 2, "text": "題 x y", "runs": [{"text": "題 "}, {"text": "x", "italic": True}, {"text": " "}, {"text": "y", "bold": True}]},
    {"kind": "text", "text": "本文 太字 code 消し リンク。\n次", "runs": [
        {"text": "本文 "}, {"text": "太字", "bold": True}, {"text": " "}, {"text": "code", "code": True}, {"text": " "},
        {"text": "消し", "strike": True}, {"text": " "}, {"text": "リンク", "href": 'https://example.test/a?b=1&c="2"'.replace('"', "%22")},
        {"text": "。\n次", "bold": True, "italic": True}]},
    {"kind": "quote", "text": "[!NOTE]\n引用 強", "runs": [{"text": "[!NOTE]\n引用 "}, {"text": "強", "italic": True, "bold": True}]},
    {"kind": "item", "depth": 0, "mark": "•", "text": "a"}, {"kind": "item", "depth": 1, "mark": "3.", "text": "b c",
                                                              "runs": [{"text": "b "}, {"text": "c", "bold": True}]},
    {"kind": "item", "depth": 0, "mark": "☐", "text": "todo"}, {"kind": "item", "depth": 0, "mark": "☑", "text": "done"},
    {"kind": "table", "rows": [["h1", "h2"], ["a\nb", ""]]},
    {"kind": "code", "lang": "latex", "text": "E = mc^2\n\nx < y"}, {"kind": "code", "lang": "", "text": "plain"},
    {"kind": "code", "lang": "mermaid", "text": "graph TD; A-->B"}, {"kind": "rule"},
    {"kind": "text", "text": "![絵](pic.png) 脚注[^1]"}, {"kind": "text", "text": "• not an item"}]


def test_a_word_file_keeps_emphasis_and_links_and_opens_again_as_it_was_given():
    """📄 runs (bold, italic, strike, code, a link) are Word's own; a fence's language rides along unseen; file_blocks gives it all back."""
    data = u.page_bytes("docx", RICH, "文書", SAVED)
    files = parts(data)
    document, links = files["word/document.xml"], ET.fromstring(files["word/_rels/document.xml.rels"])
    assert "<w:b/>" in document and "<w:strike/>" in document and "<w:vanish/>" in document and document.count("<w:hyperlink ") == 1
    # a heading is bold and a quote leans by their styles: emphasis there is that look taken off, so it shows and comes back
    assert '<w:pStyle w:val="Heading2"/></w:pPr>' in document and document.count('<w:b w:val="0"/>') == 1 and '<w:b/><w:i w:val="0"/>' in document
    assert '<w:pStyle w:val="Quote"/>' in document and 'w:styleId="Quote"' in files["word/styles.xml"]
    assert [(link.get("Id"), link.get("Target"), link.get("TargetMode")) for link in links][1:] == [
        ("rId2", "https://example.test/a?b=1&c=%222%22", "External")]
    assert 'r:id="rId2"' in document
    assert u.file_blocks("docx", data) == {"title": "文書", "blocks": u.page_blocks(RICH)}
    assert u.file_blocks("docx", base64.b64encode(data).decode()) == u.file_blocks("docx", data)      # a room hands base64 over
    assert u.page_bytes("docx", u.file_blocks("docx", data)["blocks"], "文書", SAVED) == data            # and it writes the same file
    bare = u.page_bytes("docx", RICH, " ")                                                          # no name: no title line, and none read
    assert '<w:pStyle w:val="Title"/>' not in parts(bare)["word/document.xml"] and u.file_blocks("docx", bare) == {"title": "", "blocks": u.page_blocks(RICH)}
    # a workbook and a deck take the plain text; plain runs are dropped; an address that is not one is only words
    for kind in ("xlsx", "pptx"):
        assert u.page_bytes(kind, RICH, "t") == u.page_bytes(kind, [{k: v for k, v in block.items() if k != "runs"} for block in RICH], "t")
    assert u.page_blocks([{"kind": "text", "runs": [{"text": "a"}, {"text": "b", "bold": 1, "href": "javascript:alert(1)"}]}]) == [
        {"kind": "text", "text": "ab"}]
    for bad in ("x", [1], [{"text": 1}], [{}] * 5001):
        with pytest.raises(ValueError):
            u.page_blocks([{"kind": "text", "text": "x", "runs": bad}])


def test_a_file_word_itself_wrote_is_read_by_what_it_shows():
    """Word's heading styles, lists (numbered here), Quote style, tables, emphasis and links; what is deleted or hidden is left out."""
    w, r = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"', 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'

    def p(inner, layout=""):
        return f"<w:p><w:pPr>{layout}</w:pPr>{inner}</w:p>"

    def t(text, props=""):
        return f'<w:r><w:rPr>{props}</w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>'

    def li(text, num, level=0):
        return p(t(text), f'<w:pStyle w:val="ListParagraph"/><w:numPr><w:ilvl w:val="{level}"/><w:numId w:val="{num}"/></w:numPr>')

    document = (f'<w:document {w} {r}><w:body>' + p(t("My title"), '<w:pStyle w:val="Title"/>') + p(t("第一章"), '<w:pStyle w:val="1"/>')
                + p(t("plain ") + t("bold", "<w:b/>") + t("off", '<w:b w:val="0"/>') + '<w:del><w:r><w:delText>gone</w:delText></w:r></w:del>'
                    + '<w:ins>' + t("new") + '</w:ins>' + f'<w:hyperlink r:id="rId7">{t("link", "<w:i/>")}</w:hyperlink>'
                    + '<w:hyperlink w:anchor="here">' + t(" inner") + '</w:hyperlink><w:r><w:tab/><w:t>tab</w:t><w:br/><w:t>line</w:t></w:r>')
                + li("one", 1) + li("two", 1) + li("deep", 1, 1) + li("three", 1) + li("dot", 2) + li("first", 3)
                + p(t("said ") + t("so", '<w:i w:val="0"/>') + t("!", "<w:i/>"), '<w:pStyle w:val="Quote"/>') + p(t("outline"), '<w:outlineLvl w:val="2"/>')
                + p(t("pre") + t(" bold", "<w:b/>"), '<w:pStyle w:val="Pre"/>') + p(t("LibreOffice's"), '<w:pStyle w:val="BQ"/>')
                + p(t("x = 1", '<w:rFonts w:ascii="Courier New"/>')) + p(t("y = 2", '<w:rFonts w:ascii="Courier New"/>')) + p("")
                + "<w:tbl><w:tr><w:tc>" + p(t("a")) + p(t("b")) + "</w:tc><w:tc>" + p(t("c")) + "</w:tc></w:tr></w:tbl>"
                + "<w:tbl><w:sdt><w:sdtContent><w:tr><w:sdt><w:sdtContent><w:tc><w:sdt><w:sdtContent>"
                + p(t("枠")) + "<w:tbl><w:tr><w:tc>" + p(t("内")) + "</w:tc><w:tc>" + p(t("側"))
                + "</w:tc></w:tr></w:tbl></w:sdtContent></w:sdt></w:tc></w:sdtContent></w:sdt></w:tr></w:sdtContent></w:sdt></w:tbl>"
                + "<w:sdt><w:sdtContent>" + p(t("inside a control")) + "</w:sdtContent></w:sdt><w:sectPr/></w:body></w:document>")
    styles = (f'<w:styles {w}><w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="1"><w:name w:val="heading 1"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Pre"><w:name w:val="Preformatted Text"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="BQ"><w:name w:val="Block Quotation"/></w:style></w:styles>')
    numbering = (f'<w:numbering {w}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl>'
                 '<w:lvl w:ilvl="1"><w:numFmt w:val="lowerLetter"/></w:lvl></w:abstractNum>'
                 '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
                 '<w:num w:numId="3"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
    rels = ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId7" Type="x/hyperlink" Target="https://example.test/" TargetMode="External"/></Relationships>')

    def docx(**files):
        buffer = io.BytesIO()
        with ZipFile(buffer, "w") as archive:
            for name, text in files.items():
                archive.writestr(f"word/{name}", text)
        return buffer.getvalue()

    read = u.file_blocks("docx", docx(**{"document.xml": document, "styles.xml": styles, "numbering.xml": numbering,
                                         "_rels/document.xml.rels": rels}))
    assert read["title"] == "My title"
    assert read["blocks"] == [
        {"kind": "heading", "level": 1, "text": "第一章"},
        {"kind": "text", "text": "plain boldoffnewlink inner\ttab\nline", "runs": [
            {"text": "plain "}, {"text": "bold", "bold": True}, {"text": "offnew"}, {"text": "link", "italic": True, "href": "https://example.test/"},
            {"text": " inner\ttab\nline"}]},
        {"kind": "item", "depth": 0, "mark": "1.", "text": "one"}, {"kind": "item", "depth": 0, "mark": "2.", "text": "two"},
        {"kind": "item", "depth": 1, "mark": "1.", "text": "deep"}, {"kind": "item", "depth": 0, "mark": "3.", "text": "three"},
        {"kind": "item", "depth": 0, "mark": "•", "text": "dot"}, {"kind": "item", "depth": 0, "mark": "1.", "text": "first"},
        {"kind": "quote", "text": "said so!", "runs": [{"text": "said "}, {"text": "so", "italic": True}, {"text": "!"}]}, {"kind": "heading", "level": 3, "text": "outline"},
        {"kind": "code", "lang": "", "text": "pre bold"}, {"kind": "quote", "text": "LibreOffice's"},
        {"kind": "code", "lang": "", "text": "x = 1\ny = 2"}, {"kind": "table", "rows": [["a\nb", "c"]]},
        {"kind": "table", "rows": [["枠"]]}, {"kind": "table", "rows": [["内", "側"]]},
        {"kind": "text", "text": "inside a control"}]
    # what is not a Word file is refused in one way; a DTD is not opened; only a docx is opened again
    entity, empty, broken = (docx(**{"document.xml": '<!DOCTYPE d [<!ENTITY a "aaaa">]>' + document}), docx(**{"other.xml": "<x/>"}),
                             docx(**{"document.xml": "<w:document"}))
    for bad, message in ((b"not a zip", "not a Word file"), ("not base64!", "not a Word file"), (empty, "not a Word file"),
                         (broken, "not a Word file"), (entity, "DTD"), (u.page_bytes("xlsx", [], "t"), "not a Word file")):
        with pytest.raises(ValueError, match=message):
            u.file_blocks("docx", bad)
    with pytest.raises(ValueError, match="only a docx"):
        u.file_blocks("pptx", u.page_bytes("pptx", [], "t"))


def test_native_table_runs_keep_code_words_and_other_inline_styles():
    rows = [["code", "title"], ["$x_T / x_B$", "$x_T / x_B$"], ["bold / italic / strike", "link"], ["101325 Pa", "0.5"]]
    cell_runs = [
        [[{"text": "code", "code": True}], [{"text": "title", "bold": True}]],
        [[{"text": "$x_T / x_B$", "code": True}], None],
        [[{"text": "bold", "bold": True}, {"text": " / "}, {"text": "italic", "italic": True},
          {"text": " / "}, {"text": "strike", "strike": True}], [{"text": "link", "href": "https://example.test/"}]],
        [None, None],
    ]
    rich = {"kind": "table", "rows": rows, "cell_runs": cell_runs}
    plain = {"kind": "table", "rows": rows}
    data = u.page_bytes("docx", [rich])
    opened = u.file_blocks("docx", data)
    assert opened == {"title": "", "blocks": [rich]}
    assert u.page_bytes("docx", opened["blocks"]) == data
    assert u.file_blocks("docx", u.page_bytes("docx", [plain]))["blocks"] == [plain]
    xml = parts(data)["word/document.xml"]
    assert xml.count('w:ascii="Consolas"') == 2
    assert xml.count("$x_T / x_B$") == 2 and xml.count("<w:hyperlink ") == 1
    assert "TableCellHeader" in xml and "TableCellHeader" in parts(data)["word/styles.xml"]
    for kind in ("xlsx", "pptx"):
        assert u.page_bytes(kind, [rich]) == u.page_bytes(kind, [plain])
    # Unsafe runs cannot invent external hyperlink targets.
    unsafe = {**rich, "cell_runs": [[None, None], [None, None],
        [None, [{"text": "link", "href": "javascript:alert(1)"}]], [None, None]]}
    assert u.page_blocks([unsafe]) == [plain]
    for bad in ([], [[None, None]] * 3, [None] * 4, [
        [None, None], [[{"text": "different", "code": True}], None], [None, None], [None, None]]):
        with pytest.raises(ValueError):
            u.page_blocks([{**rich, "cell_runs": bad}])


def test_vendored_markdown_native_table_runs_roundtrip_word_without_reinterpretation():
    from ironlib.vendor_loader import load_vendored
    markdown = load_vendored("ironmate_markdown", "vendor/markdown.py")
    assert Path(markdown.__file__).resolve() == ROOT / "vendor/markdown.py"
    tick = chr(96)
    source = (
        "| code | math |\n| --- | --- |\n| " + tick + "$x_T / x_B$" + tick + " | $x_T / x_B$ |\n"
        "| **太字** *斜体* ~~消し~~ | [参照](https://example.test/) |\n"
        "| 101325 Pa | 0.5 |\n"
    )
    blocks = markdown.markdown_to_blocks(source)
    block, = blocks
    assert block["rows"][1] == ["$x_T / x_B$", "$x_T / x_B$"]
    assert block["cell_runs"][1] == [[{"text": "$x_T / x_B$", "code": True}], None]
    assert block["cell_runs"][3] == [None, None]
    data = u.page_bytes("docx", blocks)
    restored = u.file_blocks("docx", data)["blocks"]
    assert restored == blocks and u.page_bytes("docx", restored) == data
    text = markdown.blocks_to_markdown(restored)
    html = markdown.markdown_to_html(text)
    assert html == markdown.markdown_to_html(source)
    assert html.count("<code>$x_T / x_B$</code>") == 1
    assert "<td>$x_T / x_B$</td>" in html
    plain = [{"kind": "table", "rows": block["rows"]}]
    for kind in ("xlsx", "pptx"):
        assert u.page_bytes(kind, blocks) == u.page_bytes(kind, plain)
