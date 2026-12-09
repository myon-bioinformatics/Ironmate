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
