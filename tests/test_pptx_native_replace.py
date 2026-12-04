"""Structural fixtures for exact native PPTX edits, independent of rendering."""
from xml.dom import minidom
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from tests.pptx_fixture_model import Presentation
from tests.pptx_fixture_model.dml.color import RGBColor
from tests.pptx_fixture_model.enum.shapes import MSO_CONNECTOR
from tests.pptx_fixture_model.enum.text import MSO_ANCHOR
from tests.pptx_fixture_model.util import Inches
from ironlib.pptx_replace import transform
from ironlib.xml_structure import child_element, element_children

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
MEMBER = "ppt/slides/slide1.xml"


def first(node, ns, name):
    return node.getElementsByTagNameNS(ns, name)[0]


def test_shared_dom_child_lookup_is_direct_and_namespace_aware():
    root = minidom.parseString(
        '<r xmlns:a="urn:a" xmlns:b="urn:b"><!-- ignored --><a:x/><b:x/>'
        '<a:y><a:z/></a:y><a:dup/><a:dup/></r>'
    ).documentElement
    assert len(element_children(root)) == 5
    assert child_element(root, "urn:a", "x").namespaceURI == "urn:a"
    assert child_element(root, "urn:b", "x").namespaceURI == "urn:b"
    assert child_element(root, "urn:a", "z", required=False) is None
    assert child_element(None, "urn:a", "z", required=False) is None
    with pytest.raises(ValueError, match="exactly one"):
        child_element(root, "urn:a", "z")
    with pytest.raises(ValueError, match="exactly one"):
        child_element(root, "urn:a", "dup")
    with pytest.raises(ValueError, match="ambiguous"):
        child_element(root, "urn:a", "dup", required=False)


@pytest.fixture
def deck(tmp_path):
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    source_box = slide.shapes.add_textbox(Inches(1), Inches(3), Inches(2), Inches(1))
    source_box.name = "Target box"
    source_box.text = "文字・text"
    source_box.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    reference = slide.shapes.add_textbox(Inches(5), Inches(2), Inches(2), Inches(1))
    reference.name = "Reference box"
    reference.text = "do not modify"
    connector = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(6), Inches(4), Inches(2), Inches(2))
    connector.name = "Existing arrow"
    connector.line.color.rgb = RGBColor(0x20, 0x40, 0x60)
    connector.begin_connect(reference, 0)
    connector.end_connect(source_box, 2)
    other = presentation.slides.add_slide(presentation.slide_layouts[6])
    other.shapes.add_textbox(Inches(0), Inches(0), Inches(1), Inches(1)).text = "second slide"
    initial = tmp_path / "initial.pptx"
    presentation.save(initial)
    source = tmp_path / "source.pptx"
    with ZipFile(initial) as old, ZipFile(source, "w") as new:
        xml = minidom.parseString(old.read(MEMBER))
        xml.documentElement.appendChild(xml.createComment("native slide metadata"))
        xml.documentElement.appendChild(xml.createProcessingInstruction("editor", "mode='native'"))
        native = first(xml, P, "cxnSp")
        line = first(native, A, "ln")
        marker = xml.createElementNS(A, "a:headEnd")
        for key, value in (("type", "triangle"), ("w", "lg"), ("len", "sm")):
            marker.setAttribute(key, value)
        line.appendChild(marker)
        for entry in old.infolist():
            new.writestr(entry, xml.toxml(encoding="UTF-8") if entry.filename == MEMBER else old.read(entry))
    return source


def test_native_rules_change_only_selected_attributes(deck, tmp_path):
    rules = [
        dict(operation="text_frame_top", slide=1, shape_name="Target box", expected="ctr"),
        dict(operation="shape_top", slide=1, shape_name="Target box", reference_shape="Reference box"),
        dict(operation="arrow_color", slide=1, shape_name="Existing arrow", color="#000000", expected="204060"),
        dict(operation="arrowhead_type", slide=1, shape_name="Existing arrow", end="head", type="stealth"),
    ]
    output = tmp_path / "output.pptx"
    source_bytes = deck.read_bytes()
    preview = transform(deck, rules, dry_run=True, destination=output)
    assert not output.exists()
    actual = transform(deck, rules, destination=output)
    assert actual["changes"] == preview["changes"]
    assert actual["change_count"] == 4
    assert source_bytes == deck.read_bytes()
    with ZipFile(deck) as before, ZipFile(output) as after:
        assert before.namelist() == after.namelist()
        for name in before.namelist():
            if name != MEMBER:
                assert before.read(name) == after.read(name), name
        expected = minidom.parseString(before.read(MEMBER))
        target = first(expected, P, "sp")
        first(target, A, "bodyPr").setAttribute("anchor", "t")
        first(target, A, "off").setAttribute("y", str(int(Inches(2))))
        connector = first(expected, P, "cxnSp")
        first(connector, A, "srgbClr").setAttribute("val", "000000")
        first(connector, A, "headEnd").setAttribute("type", "stealth")
        # Entire remaining XML, including attachments, orientation and transforms, is unchanged.
        assert minidom.parseString(after.read(MEMBER)).toxml() == expected.toxml()
    result = Presentation(output)
    assert len(result.slides) == 2
    assert result.slides[0].shapes[0].text == "文字・text"
    assert result.slides[0].shapes[0].top == Inches(2)
    assert result.slides[0].shapes[0].text_frame.vertical_anchor == MSO_ANCHOR.TOP
    repeat = tmp_path / "repeat.pptx"
    assert transform(output, [{k: v for k, v in rule.items() if k != "expected"} for rule in rules],
                     destination=repeat)["change_count"] == 0
    assert output.read_bytes() == repeat.read_bytes()


def test_mixed_native_text_and_shape_batch_preserves_connector_and_other_members(deck, tmp_path):
    rules = [
        dict(operation="replace_text", slide=1, old="文字", new="編集"),
        dict(operation="shape_top", slide=1, shape_name="Target box", reference_shape="Reference box"),
        dict(operation="arrowhead_type", slide=1, shape_name="Existing arrow", end="head", type="stealth"),
    ]
    original = deck.read_bytes()
    output = tmp_path / "mixed.pptx"
    preview = transform(deck, rules, dry_run=True, destination=output)
    assert not output.exists()
    actual = transform(deck, rules, destination=output)
    assert preview["changes"] == actual["changes"] and actual["change_count"] == 3
    assert deck.read_bytes() == original
    with ZipFile(deck) as before, ZipFile(output) as after:
        assert before.namelist() == after.namelist()
        assert all(before.read(name) == after.read(name) for name in before.namelist() if name != MEMBER)
        expected = minidom.parseString(before.read(MEMBER))
        target = first(expected, P, "sp")
        first(target, A, "t").firstChild.data = "編集・text"
        first(target, A, "off").setAttribute("y", str(int(Inches(2))))
        first(expected, A, "headEnd").setAttribute("type", "stealth")
        assert minidom.parseString(after.read(MEMBER)).toxml() == expected.toxml()
    repeat = tmp_path / "repeat-mixed.pptx"
    assert transform(output, rules, destination=repeat)["change_count"] == 0
    assert output.read_bytes() == repeat.read_bytes()


@pytest.mark.parametrize(("rule", "message"), [
    (dict(operation="text_frame_top", slide=1, shape_name="missing"), "exactly one"),
    (dict(operation="text_frame_top", slide=1, shape_name="Target box", expected="b"), "expected old value"),
    (dict(operation="arrow_color", slide=1, shape_name="Target box", color="#000000"), "native connector"),
    (dict(operation="arrowhead_type", slide=1, shape_name="Existing arrow", end="tail", type="diamond"), "tailEnd"),
    (dict(operation="arrowhead_type", slide=1, shape_name="Existing arrow", end="head", type="none"), "visible arrow"),
])
def test_unsupported_native_target_fails_without_publication(deck, tmp_path, rule, message):
    output = tmp_path / "not-created.pptx"
    valid = dict(operation="text_frame_top", slide=1, shape_name="Target box")
    with pytest.raises(ValueError, match=message):
        transform(deck, [valid, rule], destination=output)
    assert not output.exists()


def test_native_rules_cli_uses_toml_and_dry_run(deck, tmp_path, capsys):
    import json
    from ironlib.pptx_replace import main

    rules = tmp_path / "rules.toml"
    rules.write_text('[[rules]]\noperation = "text_frame_top"\nslide = 1\nshape_name = "Target box"\n',
                     encoding="utf-8")
    output = tmp_path / "cli.pptx"
    main([str(deck), "--rules", str(rules), "--dry-run", "--output", str(output)])
    assert json.loads(capsys.readouterr().out)["change_count"] == 1
    assert not output.exists()
    main([str(deck), "--rules", str(rules), "--output", str(output)])
    assert json.loads(capsys.readouterr().out)["change_count"] == 1
    assert Presentation(output).slides[0].shapes[0].text_frame.vertical_anchor == MSO_ANCHOR.TOP


def test_invalid_comment_rejected_before_publication(deck, tmp_path):
    damaged = tmp_path / "invalid.pptx"
    with ZipFile(deck) as source, ZipFile(damaged, "w") as target:
        for entry in source.infolist():
            data = source.read(entry)
            if entry.filename == MEMBER:
                data = data.replace(b"<!--native slide metadata-->", b"<!--invalid--comment-->")
            target.writestr(entry, data)
    output = tmp_path / "output.pptx"
    rule = dict(operation="text_frame_top", slide=1, shape_name="Target box")
    with pytest.raises(ValueError, match="invalid native slide XML"):
        transform(damaged, [rule], destination=output)
    assert not output.exists()


def test_native_edit_obeys_zip_member_compression_check(deck, tmp_path):
    with ZipFile(deck) as package:
        info = package.getinfo(MEMBER)
    damaged = tmp_path / "mismatch.pptx"
    data = bytearray(deck.read_bytes())
    offset = info.header_offset + 8
    method = ZIP_STORED if info.compress_type == ZIP_DEFLATED else ZIP_DEFLATED
    data[offset:offset + 2] = method.to_bytes(2, "little")
    damaged.write_bytes(data)
    output = tmp_path / "output.pptx"
    rules = [dict(operation="text_frame_top", slide=1, shape_name="Target box")]
    with ZipFile(damaged) as package:
        try:
            package.read(MEMBER)
        except BadZipFile:
            with pytest.raises(BadZipFile):
                transform(damaged, rules, destination=output)
            assert not output.exists()
        else:
            assert transform(damaged, rules, destination=output)["change_count"] == 1
            assert Presentation(output).slides[0].shapes[0].text_frame.vertical_anchor == MSO_ANCHOR.TOP


def test_duplicate_native_shape_set_remaps_connectors_preserving_originals(deck, tmp_path):
    from ironlib.pptx_ooxml import shape_ids
    from ironlib.xml_structure import parse_xml_document

    source = deck.read_bytes()
    with ZipFile(deck) as old:
        ids = shape_ids(old.read(MEMBER))
        before = old.read(MEMBER)
    rules = [dict(operation="duplicate_shapes", slide=1, shape_ids=ids[::-1])]
    output = tmp_path / "duplicated.pptx"
    preview = transform(deck, rules, dry_run=True, destination=output)
    assert not output.exists()
    actual = transform(deck, rules, destination=output)
    assert actual["changes"] == preview["changes"]
    mapping = {row["source_id"]: row["new_id"] for row in actual["changes"]}
    assert list(mapping) == ids
    assert len(set(mapping.values())) == 3 and min(mapping.values()) > max(ids)
    assert source == deck.read_bytes()
    with ZipFile(deck) as old, ZipFile(output) as new:
        assert old.namelist() == new.namelist()
        assert [name for name in old.namelist() if old.read(name) != new.read(name)] == [MEMBER]
        after = new.read(MEMBER)
        assert shape_ids(after) == ids + list(mapping.values())
    with parse_xml_document(before) as old, parse_xml_document(after) as new:
        original_tree, new_tree = first(old, P, "spTree"), first(new, P, "spTree")
        original_children = [n.toxml() for n in original_tree.childNodes if n.nodeType == n.ELEMENT_NODE]
        assert [n.toxml() for n in new_tree.childNodes if n.nodeType == n.ELEMENT_NODE][:len(original_children)] == original_children
        original_arrow, copied_arrow = new.getElementsByTagNameNS(P, "cxnSp")
        for tag in ("stCxn", "endCxn"):
            original_endpoint, copied_endpoint = first(original_arrow, A, tag), first(copied_arrow, A, tag)
            assert int(copied_endpoint.getAttribute("id")) == mapping[int(original_endpoint.getAttribute("id"))]
            assert copied_endpoint.getAttribute("idx") == original_endpoint.getAttribute("idx")
        assert first(copied_arrow, A, "headEnd").toxml() == first(original_arrow, A, "headEnd").toxml()
        assert new.documentElement.childNodes[-2].data == "native slide metadata"
    result = Presentation(output)
    assert len(result.slides) == 2 and len(result.slides[0].shapes) == 6


def test_duplicate_native_shape_rejects_incomplete_attachment_set(deck, tmp_path):
    from ironlib.pptx_ooxml import shape_ids

    with ZipFile(deck) as old:
        ids = shape_ids(old.read(MEMBER))
    output = tmp_path / "rejected.pptx"
    for selected in ([ids[-1]], [ids[0], ids[-1]], [ids[0], ids[0]], [999999]):
        with pytest.raises(ValueError):
            transform(deck, [dict(operation="duplicate_shapes", slide=1, shape_ids=selected)],
                      destination=output)
        assert not output.exists()


def test_native_presentation_size_and_order_keep_namespace_bindings():
    from ironlib.pptx_ooxml import set_sld_sz, reorder_sld_id_lst
    from ironlib.xml_structure import parse_xml_document

    raw = (f'<p:presentation xmlns:p="{P}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
           'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" xmlns:x="urn:extension" mc:Ignorable="x">'
           '<p:sldIdLst><p:sldId id="256" r:id="rId2"/><!--keep--><p:sldId id="257" r:id="rId3"/></p:sldIdLst>'
           '<p:sldSz cx="10" cy="20"/><p:extLst><?review keep?><x:note/></p:extLst></p:presentation>').encode()
    assert reorder_sld_id_lst(raw, [0, 1]) == raw
    changed = reorder_sld_id_lst(set_sld_sz(raw, 30, 40), [1, 0])
    with parse_xml_document(changed) as document:
        root = document.documentElement
        assert root.getAttribute("xmlns:x") == "urn:extension"
        assert root.getAttribute("mc:Ignorable") == "x"
        assert [n.getAttribute("id") for n in root.getElementsByTagNameNS(P, "sldId")] == ["257", "256"]
        assert [n.getAttribute("r:id") for n in root.getElementsByTagNameNS(P, "sldId")] == ["rId3", "rId2"]
        assert first(root, P, "sldIdLst").childNodes[1].data == "keep"
        assert first(root, P, "sldSz").getAttribute("cx") == "30"
        assert first(root, P, "extLst").firstChild.target == "review"
    with pytest.raises(ValueError):
        reorder_sld_id_lst(raw, [1, 1])

def test_duplicate_shape_lineage_is_scoped_to_document_part_and_rule(deck, tmp_path):
    from hashlib import sha256
    from ironlib.pptx_ooxml import ordered_slide_members, reorder_sld_id_lst, shape_ids
    from ironlib.xml_structure import write_replaced_members

    reordered = tmp_path / "reordered.pptx"
    presentation_part = "ppt/presentation.xml"
    with ZipFile(deck) as old:
        parts = ordered_slide_members(old)
        first_ids = shape_ids(old.read(parts[0]))
        second_ids = shape_ids(old.read(parts[1]))
        common = set(first_ids) & set(second_ids)
        assert common, "fixture must repeat a native ID in different parts"
        identity = min(common)
        write_replaced_members(old, reordered, {
            presentation_part: reorder_sld_id_lst(old.read(presentation_part), [1, 0])})
    source = reordered.read_bytes()
    digest = sha256(source).hexdigest()
    rules = [dict(operation="duplicate_shapes", slide=i, shape_ids=[identity])
             for i in (1, 2, 1)]
    output = tmp_path / "copies.pptx"
    preview = transform(reordered, rules, dry_run=True, destination=output)
    assert not output.exists()
    actual = transform(reordered, rules, destination=output)
    assert actual["changes"] == preview["changes"]
    rows = actual["changes"]
    assert len(rows) == 3
    assert [row["rule"] for row in rows] == [0, 1, 2]
    assert [row["slide"] for row in rows] == [1, 2, 1]
    assert [row["member"] for row in rows] == [parts[1], parts[0], parts[1]]
    assert all(row["source_document_sha256"] == digest and row["source_id"] == identity
               for row in rows)
    # Reused native source IDs across parts do not imply the same shape.
    assert len({(row["member"], row["new_id"]) for row in rows}) == 3
    assert rows[0]["new_id"] != rows[2]["new_id"]
    with ZipFile(reordered) as old, ZipFile(output) as new:
        for member in parts:
            before_ids = shape_ids(old.read(member))
            copied_ids = [row["new_id"] for row in rows if row["member"] == member]
            assert shape_ids(new.read(member)) == before_ids + copied_ids
        assert old.read(presentation_part) == new.read(presentation_part)
        assert [name for name in old.namelist() if old.read(name) != new.read(name)] == parts
    assert reordered.read_bytes() == source


def test_duplicate_shape_rejects_injected_duplicate_and_wrong_part_identity(deck, tmp_path):
    from ironlib.pptx_ooxml import ordered_slide_members, shape_ids
    from ironlib.xml_structure import write_replaced_members

    original = deck.read_bytes()
    mutated = tmp_path / "duplicate-id.pptx"
    with ZipFile(deck) as old:
        parts = ordered_slide_members(old)
        first_ids = shape_ids(old.read(parts[0]))
        second_ids = shape_ids(old.read(parts[1]))
        wrong = next(nid for nid in first_ids if nid not in second_ids)
        with minidom.parseString(old.read(parts[0])) as xml:
            props = xml.getElementsByTagNameNS(P, "cNvPr")
            assert len(props) >= 3
            props[2].setAttribute("id", props[1].getAttribute("id"))
            write_replaced_members(old, mutated, {parts[0]: xml.toxml(encoding="UTF-8")})
    injected = mutated.read_bytes()
    rejected = tmp_path / "rejected-lineage.pptx"
    with pytest.raises(ValueError, match="duplicate native shape ID"):
        transform(mutated, [dict(operation="duplicate_shapes", slide=1, shape_ids=[first_ids[0]])],
                  destination=rejected)
    assert not rejected.exists() and mutated.read_bytes() == injected
    with pytest.raises(ValueError, match="selected IDs"):
        transform(deck, [dict(operation="duplicate_shapes", slide=2, shape_ids=[wrong])],
                  destination=rejected)
    assert not rejected.exists() and deck.read_bytes() == original
