"""All first-pass XML families use the same structure, edit and package contract."""
import io
import json
import stat
from zipfile import ZipFile, ZipInfo

import pytest

import ironmate
from ironlib import xml_structure as xml


# Synthetic structural examples, not full documents certified by an XSD.
# Use a meaningful namespace/child/attribute in every family.
SAMPLES = (
    ("graphml", '<graphml xmlns="http://graphml.graphdrawing.org/xmlns"><graph edgedefault="directed"><node id="n"/></graph></graphml>'),
    ("gexf", '<gexf xmlns="http://gexf.net/1.3" version="1.3"><graph defaultedgetype="directed"><nodes><node id="n"/></nodes></graph></gexf>'),
    ("sbml", '<sbml xmlns="http://www.sbml.org/sbml/level3/version2/core" level="3" version="2"><model id="m"><notes><p xmlns="http://www.w3.org/1999/xhtml">A &amp; B</p></notes></model></sbml>'),
    ("cellml", '<model xmlns="http://www.cellml.org/cellml/2.0#" name="m"><component name="c"><math xmlns="http://www.w3.org/1998/Math/MathML"><apply><eq/><ci>x</ci><cn>2</cn></apply></math></component></model>'),
    ("jats", '<article xmlns:xlink="http://www.w3.org/1999/xlink"><body><p>文 <italic>章</italic> &amp; text</p></body></article>'),
    ("ssml", '<speak xmlns="http://www.w3.org/2001/10/synthesis" version="1.1"><p>文<break time="1s"/>章</p></speak>'),
    ("kml", '<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Point><coordinates>139,35,0</coordinates></Point></Placemark></kml>'),
    ("gpx", '<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1" creator="test"><wpt lat="35" lon="139"><name>点</name></wpt></gpx>'),
    ("odf", '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text><text:p>文書</text:p></office:text></office:body></office:document-content>'),
    ("xhtml", '<html xmlns="http://www.w3.org/1999/xhtml"><body><p>A <em>B</em></p></body></html>'),
    ("epub", '<package xmlns="http://www.idpf.org/2007/opf" version="3.0"><manifest><item id="c" href="c.xhtml" media-type="application/xhtml+xml"/></manifest></package>'),
    ("rss", '<rss version="2.0"><channel><title>Feed</title><item><title>更新</title></item></channel></rss>'),
    ("atom", '<feed xmlns="http://www.w3.org/2005/Atom"><title>更新</title><entry><id>urn:test:1</id></entry></feed>'),
    ("xbrl", '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" xmlns:ex="urn:example"><ex:Revenue contextRef="c">42</ex:Revenue></xbrli:xbrl>'),
    ("tei", '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body><p>文書</p></body></text></TEI>'),
    ("docbook", '<book xmlns="http://docbook.org/ns/docbook" version="5.0"><title>文書</title></book>'),
    ("junit", '<testsuites><testsuite name="example"><testcase name="t"><failure>bad</failure></testcase></testsuite></testsuites>'),
    ("pubmed", '<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID></MedlineCitation></PubmedArticle></PubmedArticleSet>'),
)


@pytest.mark.parametrize("name,source", SAMPLES, ids=[name for name, _ in SAMPLES])
def test_profile_roundtrip_edit_and_diff(name, source):
    raw = source.encode()
    report = xml.xml_profile(raw)
    assert name in report["candidates"]
    tree = xml.xml_to_structure(raw)
    restored = xml.structure_to_xml(json.loads(json.dumps(tree)))
    assert xml.xml_to_structure(restored) == tree
    assert xml.diff_xml(raw, restored)["structure_equal"]
    # A generic structural edit, deliberately not a claim of schema validity.
    path = [report["root"]]
    changed = xml.edit_xml(raw, [{"operation": "set-attribute", "path": path,
                                  "name": "xml:lang", "value": "ja"}])
    with xml.parse_xml_document(changed) as document:
        assert xml.select_element(document, path).getAttributeNS(
            "http://www.w3.org/XML/1998/namespace", "lang") == "ja"
    assert xml.xml_profile(changed) == report
    assert not xml.diff_xml(raw, changed)["structure_equal"]
    assert xml.xml_to_structure(raw) == tree


def test_profile_is_not_schema_validation_or_a_network_loader():
    assert xml.xml_profile(b'<graphml xmlns="urn:foreign"/>')["candidates"] == []
    assert xml.xml_profile(b'<article/>')["candidates"] == ["jats", "docbook"]
    assert xml.xml_profile(b'<graphml xmlns="http://graphml.graphdrawing.org/xmlns"/>')["candidates"] == ["graphml"]
    raw = b'<!DOCTYPE article SYSTEM "file:///nonexistent.dtd"><article/>'
    with pytest.raises(ValueError):
        xml.xml_profile(raw)
    assert "jats" in xml.xml_profile(raw, external_doctype="article")["candidates"]
    with pytest.raises(ValueError):
        xml.xml_profile(b'<!DOCTYPE article [<!ENTITY x "bad">]><article>&x;</article>',
                        external_doctype="article")


def make_package(members):
    stream = io.BytesIO()
    with ZipFile(stream, "w") as package:
        for name, raw in members:
            package.writestr(name, raw)
    stream.seek(0)
    return stream


@pytest.mark.parametrize("family,member,mime,marker,marker_xml,name", [
    ("odf", "content.xml", b"application/vnd.oasis.opendocument.text",
     "META-INF/manifest.xml", b'<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>', "odf"),
    ("epub", "OEBPS/chapter.xhtml", b"application/epub+zip",
     "META-INF/container.xml", b'<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"/>', "xhtml"),
])
def test_named_package_parts_reuse_generic_xml(family, member, mime, marker, marker_xml, name):
    raw = dict(SAMPLES)[name].encode()
    stream = make_package([("mimetype", mime), (marker, marker_xml), (member, raw)])
    with ZipFile(stream) as package:
        assert xml.read_xml_package_part(package, member, package_format=family) == raw
        assert name in xml.xml_profile(xml.read_xml_package_part(package, member, package_format=family))["candidates"]
        assert package.read(member) == raw
        for bad in ("../" + member, "/" + member, "mimetype", "missing.xml"):
            with pytest.raises(ValueError):
                xml.read_xml_package_part(package, bad, package_format=family)
        with pytest.raises(ValueError):
            xml.read_ooxml_part(package, member)
    bad_packages = [
        [(marker, marker_xml), (member, raw)],
        [("mimetype", b"not-a-package"), (marker, marker_xml), (member, raw)],
        [("mimetype", mime), (member, raw)],
    ]
    for items in bad_packages:
        with pytest.raises(ValueError):
            xml.read_xml_package_part(make_package(items), member, package_format=family)
    with pytest.warns(UserWarning, match="Duplicate name"):
        duplicate = make_package([("mimetype", mime), (marker, marker_xml),
                                  (member, raw), (member, raw)])
    with pytest.raises(ValueError, match="duplicate"):
        xml.read_xml_package_part(duplicate, member, package_format=family)


def test_package_part_limits_and_symlink_rejection(monkeypatch):
    mime = ("mimetype", b"application/epub+zip")
    marker = ("META-INF/container.xml", b'<container/>')
    member = "chapter.xhtml"
    raw = b'<html>too large</html>'
    monkeypatch.setattr(xml, "MAX_XML_BYTES", len(raw) - 1)
    with pytest.raises(ValueError, match="unsupported EPUB part"):
        xml.read_xml_package_part(make_package([mime, marker, (member, raw)]),
                                  member, package_format="epub")
    info = ZipInfo(member)
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    with pytest.raises(ValueError, match="unsupported EPUB part"):
        xml.read_xml_package_part(make_package([mime, marker, (info, b'x')]),
                                  member, package_format="epub")


def test_existing_cli_profiles_and_epub_parts(tmp_path):
    src = tmp_path / "feed.xml"
    src.write_text(dict(SAMPLES)["atom"], encoding="utf-8")
    output = tmp_path / "profile.json"
    assert ironmate._xml(["profile", str(src), "-o", str(output)]) == 0
    assert json.loads(output.read_text())["candidates"] == ["atom"]

    package = tmp_path / "sample.epub"
    raw = dict(SAMPLES)["epub"].encode()
    package.write_bytes(make_package([("mimetype", b"application/epub+zip"),
                                       ("META-INF/container.xml", b"<container/>"),
                                       ("book.opf", raw)]).getvalue())
    extracted = tmp_path / "book.opf"
    assert ironmate._xml(["extract", str(package), "--package-format", "epub",
                     "--part", "book.opf", "-o", str(extracted)]) == 0
    assert extracted.read_bytes() == raw
    tree = tmp_path / "tree.json"
    assert ironmate._xml(["to-json", str(package), "--package-format", "epub",
                     "--part", "book.opf", "-o", str(tree)]) == 0
    assert json.loads(tree.read_text()) == xml.xml_to_structure(raw)
    before = package.read_bytes()
    rules = tmp_path / "rules.toon"
    rules.write_text('rules[1]:\n  - operation: set-attribute\n    path[1]: "{http://www.idpf.org/2007/opf}package"\n'
                     '    name: "xml:lang"\n    value: ja\n', encoding="utf-8")
    out = tmp_path / "new.epub"
    assert ironmate._xml(["edit", str(package), "--package-format", "epub",
                     "--part", "book.opf", "--rules", str(rules),
                     "--package-output", "-o", str(out)]) != 0
    assert not out.exists() and package.read_bytes() == before


@pytest.mark.parametrize("family,source", SAMPLES)
def test_toon_original_round_trips_every_family(tmp_path, family, source):
    # 📜 to-toon writes the same ordered tree as to-json; from-toon gives the XML back unchanged in structure.
    src = tmp_path / f"{family}.xml"
    src.write_text(source, encoding="utf-8")
    toon, back = tmp_path / "tree.toon", tmp_path / "back.xml"
    assert ironmate._xml(["to-toon", str(src), "-o", str(toon)]) == 0
    assert ironmate._xml(["from-toon", str(toon), "-o", str(back)]) == 0
    assert xml.xml_to_structure(back.read_bytes()) == xml.xml_to_structure(source.encode())


def test_from_toon_refuses_a_tree_that_would_not_round_trip(tmp_path, capsys):
    from ironlib.json_structure import dump_toon

    tree = {"schema": xml.SCHEMA, "children": [{"kind": "element", "name": "a", "attributes": {},
            "children": [{"kind": "text", "text": "x"}, {"kind": "text", "text": "y"}]}]}
    src = tmp_path / "split.toon"
    src.write_text(dump_toon(tree), encoding="utf-8")
    assert ironmate._xml(["from-toon", str(src), "-o", str(tmp_path / "out.xml")]) == 2
    assert "round-trip" in capsys.readouterr().err and not (tmp_path / "out.xml").exists()


_FCPXML_FIXTURE = b'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE fcpxml>
<fcpxml version="1.10">
 <resources>
  <format id="r1" frameDuration="1001/30000s" width="1920" height="1080"/>
  <asset id="r2" name="A" start="0s" duration="1001/100s" hasVideo="1" format="r1">
   <media-rep kind="original-media" src="file:///media/Source%20A.mov"/>
  </asset>
  <asset id="r3" name="B" start="0s" duration="1001/100s" hasVideo="1" format="r1">
   <media-rep kind="original-media" src="file:///media/Source%20B.mov"/>
  </asset>
 </resources>
 <project name="Round trip">
  <sequence format="r1" duration="11011/30000s" tcStart="0s" tcFormat="NDF">
   <spine>
    <asset-clip ref="r2" offset="0s" start="2002/30000s" duration="5005/30000s">
     <asset-clip ref="r3" lane="1" offset="3003/30000s" start="1001/30000s" duration="1001/30000s"/>
    </asset-clip>
    <gap offset="5005/30000s" duration="2002/30000s"/>
    <asset-clip ref="r3" offset="7007/30000s" start="3003/30000s" duration="4004/30000s"/>
   </spine>
  </sequence>
 </project>
</fcpxml>
'''


@pytest.mark.parametrize("encoding", ["toon", "json"])
def test_fcpxml_cli_preserves_edit_tree_and_exact_time(tmp_path, encoding):
    import xml.etree.ElementTree as ET

    source = tmp_path / "input.fcpxml"
    source.write_bytes(_FCPXML_FIXTURE)
    assert ironmate._xml([f"to-{encoding}", str(source), "-o", str(tmp_path / "generic")]) == 2
    model, returned = tmp_path / f"plan.{encoding}", tmp_path / "roundtrip.fcpxml"
    assert ironmate._xml([f"to-{encoding}", str(source), "--fcpxml", "-o", str(model)]) == 0
    if encoding == "toon":
        # A Markdown document can carry the same original; the CLI reads the fenced payload, not Markdown.
        fenced = "# Timeline\n\n```toon\n" + model.read_text(encoding="utf-8") + "```\n"
        payload = fenced.split("```toon\n", 1)[1].removesuffix("```\n")
        model = tmp_path / "from-markdown.toon"
        model.write_text(payload, encoding="utf-8")
    assert ironmate._xml([f"from-{encoding}", str(model), "--fcpxml", "-o", str(returned)]) == 0
    assert returned.read_bytes().startswith(b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n')
    assert ET.canonicalize(from_file=returned) == ET.canonicalize(_FCPXML_FIXTURE)
    root = ET.parse(returned).getroot()
    assert root.find("resources/format").get("frameDuration") == "1001/30000s"
    spine = root.find("project/sequence/spine")
    assert [node.tag for node in spine] == ["asset-clip", "gap", "asset-clip"]
    assert spine[0].find("asset-clip").get("lane") == "1"
    assert spine[2].get("offset") == "7007/30000s"


@pytest.mark.parametrize("payload", [
    b'<!DOCTYPE fcpxml SYSTEM "example.dtd"><fcpxml/>',
    b'<!DOCTYPE fcpxml []><fcpxml/>',
    b'<!DOCTYPE fcpxml><other/>',
    b'<fcpxml xmlns="urn:other"/>',
])
def test_fcpxml_cli_refuses_other_headers_and_roots(tmp_path, payload):
    source, dest = tmp_path / "rejected.fcpxml", tmp_path / "output.toon"
    source.write_bytes(payload)
    assert ironmate._xml(["to-toon", str(source), "--fcpxml", "-o", str(dest)]) == 2
    assert not dest.exists()
