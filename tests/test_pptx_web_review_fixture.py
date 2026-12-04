"""Native OOXML before/after fixtures and shared observed history regression.

Structural/package verification only; no Office UI rendering is claimed.
"""
import hashlib, json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tests.pptx_fixture_model import Presentation
from tests.pptx_fixture_model.dml.color import RGBColor
from tests.pptx_fixture_model.enum.shapes import MSO_SHAPE
from tests.pptx_fixture_model.util import Inches

from ironlib.pptx_replace import transform
from ironlib.pptx_xml import edit_shape
from ironlib.pptx_ooxml import ordered_slide_members, publish_pptx_edit, reorder_sld_id_lst
from ironlib.xml_structure import diff_xml, edit_ooxml_part


def generate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    original = directory / "native-before.pptx"
    text_edited = directory / "native-text-edited.pptx"
    final = directory / "native-after.pptx"
    if any(path.exists() for path in (original, text_edited, final)):
        raise ValueError("output fixtures already exist")
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = RGBColor(255, 255, 255)
    box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(2), Inches(3), Inches(1.3))
    box.name = "Target"
    box.fill.solid()
    box.fill.fore_color.rgb = RGBColor(230, 235, 245)
    box.line.color.rgb = RGBColor(50, 70, 90)
    run = box.text_frame.paragraphs[0].add_run()
    run.text = "Open XML edit"
    run.font.color.rgb = RGBColor(20, 30, 40)
    run.font.size = Inches(0.22)
    # A distinct untouched slide makes display order and storage identity observable.
    second = presentation.slides.add_slide(presentation.slide_layouts[6])
    sentinel = second.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(1), Inches(1), Inches(3), Inches(1))
    sentinel.name = "Unchanged"
    sentinel.text_frame.paragraphs[0].add_run().text = "Unchanged slide"
    presentation.save(original)
    original_sha = hashlib.sha256(original.read_bytes()).hexdigest()

    transform(original, [
        {"operation": "text_color", "slide": 1, "color": "#FFFFFF"},
        {"operation": "font_size", "slide": 1, "points": 22},
        {"operation": "bold", "slide": 1, "value": True},
    ], destination=text_edited)
    # Update only the native target; reorder through the canonical OOXML list.
    with TemporaryDirectory(dir=directory) as staging:
        updated = Path(staging) / "updated.pptx"
        edit_shape(text_edited, updated, shape_name="Target", fill_rgb="#14213D",
                   line_rgb="#FFFFFF", left=Inches(2), top=Inches(2),
                   width=Inches(4), height=Inches(1.5))
        with ZipFile(updated) as package:
            before_order = ordered_slide_members(package)
            assert before_order == ["ppt/slides/slide1.xml", "ppt/slides/slide2.xml"]
            reordered = reorder_sld_id_lst(package.read("ppt/presentation.xml"), [1, 0])
            publish_pptx_edit(package, final, {"ppt/presentation.xml": reordered})
            with ZipFile(final) as moved:
                assert moved.namelist() == package.namelist()
                assert [name for name in package.namelist()
                        if package.read(name) != moved.read(name)] == ["ppt/presentation.xml"]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == original_sha

    before_deck, after_deck = Presentation(original), Presentation(final)
    assert len(before_deck.slides) == len(after_deck.slides) == 2
    assert before_deck.slides[1].shapes[0].text == after_deck.slides[0].shapes[0].text == "Unchanged slide"
    before = before_deck.slides[0].shapes[0]
    after = after_deck.slides[1].shapes[0]
    assert before.text == after.text == "Open XML edit"
    assert after.fill.fore_color.rgb == RGBColor(20, 33, 61)
    assert after.line.color.rgb == RGBColor(255, 255, 255)
    assert after.text_frame.paragraphs[0].runs[0].font.color.rgb == RGBColor(255, 255, 255)
    assert after.text_frame.paragraphs[0].runs[0].font.bold is True
    assert after.text_frame.paragraphs[0].runs[0].font.size.pt == 22

    with ZipFile(original) as old, ZipFile(final) as new:
        names = old.namelist()
        assert names == new.namelist()
        assert ordered_slide_members(old) == before_order
        after_order = ordered_slide_members(new)
        assert after_order == before_order[::-1]
        changed = sorted(name for name in names if old.read(name) != new.read(name))
        assert changed == ["ppt/presentation.xml", "ppt/slides/slide1.xml"]
        unchanged_count = len(names) - len(changed)
    tracking = _emit_receipts(directory, _PPTX_PARTS)
    report = {
        "tracking": tracking,
        "verification": "PPTX structure only; PowerPoint Web rendering not yet observed",
        "changed_members": changed,
        "constructed_slides": len(before_order),
        "slide_order": {"before": before_order, "after": after_order},
        "unchanged_member_count": unchanged_count,
        "files": {
            path.name: {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "bytes": path.stat().st_size}
            for path in (original, final)
        },
        "expected": {"before_fill": "#E6EBF5", "after_fill": "#14213D",
                     "after_text": "#FFFFFF", "after_line": "#FFFFFF",
                     "after_bold": True, "after_font_points": 22},
    }
    (directory / "review-manifest.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report



def test_before_after_review_fixture(tmp_path):
    _verify_review(tmp_path, generate(tmp_path))


def _verify_review(tmp_path, report):
    assert report["changed_members"] == ["ppt/presentation.xml", "ppt/slides/slide1.xml"]
    assert report["constructed_slides"] == 2
    assert report["slide_order"]["after"] == report["slide_order"]["before"][::-1]
    assert report["unchanged_member_count"] > 0
    assert set(report["files"]) == {"native-before.pptx", "native-after.pptx"}
    assert (tmp_path / "review-manifest.json").is_file()
    assert set(report["tracking"]) == set(_PPTX_PARTS)
    for part, spec in _PPTX_PARTS.items():
        _checked_receipts(tmp_path, report, part, spec, [tmp_path / row[0] for row in spec])
    for name, entry in report["files"].items():
        raw = (tmp_path / name).read_bytes()
        assert len(raw) == entry["bytes"] and _sha(raw) == entry["sha256"]
    with ZipFile(tmp_path / "native-before.pptx") as old, ZipFile(tmp_path / "native-after.pptx") as new:
        assert old.namelist() == new.namelist()
        changed = sorted(name for name in old.namelist() if old.read(name) != new.read(name))
        assert changed == report["changed_members"]
        assert len(old.namelist()) - len(changed) == report["unchanged_member_count"]
        assert ordered_slide_members(old) == report["slide_order"]["before"]
        assert ordered_slide_members(new) == report["slide_order"]["after"]
    before = Presentation(tmp_path / "native-before.pptx").slides[0].shapes[0]
    after = Presentation(tmp_path / "native-after.pptx").slides[1].shapes[0]
    assert before.left != after.left
    assert before.fill.fore_color.rgb != after.fill.fore_color.rgb
    assert before.text == after.text


# Fixture-specific completeness and part identities; not a second history API.
_PPTX_PARTS = {
    "ppt/slides/slide1.xml": (
        ("slide1-text-diff.json", "native-before.pptx", "native-text-edited.pptx"),
        ("slide1-shape-diff.json", "native-text-edited.pptx", "native-after.pptx"),
    ),
    "ppt/presentation.xml": (
        ("presentation-order-diff.json", "native-before.pptx", "native-after.pptx"),
    ),
}


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _emit_receipts(root, parts):
    tracking = {}
    for part, spec in parts.items():
        chain = tracking[part] = []
        for filename, before, after in spec:
            with ZipFile(root / before) as left, ZipFile(root / after) as right:
                diff = diff_xml(left.read(part), right.read(part))
            assert not diff["structure_equal"] and not diff["truncated"]
            raw = (json.dumps(diff, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
            with (root / filename).open("xb") as stream:
                stream.write(raw)
            if chain:
                assert chain[-1]["after_sha256"] == diff["before_sha256"]
            chain.append({"file": filename, "sha256": _sha(raw),
                          "before_sha256": diff["before_sha256"], "after_sha256": diff["after_sha256"]})
    return tracking


def _checked_receipts(root, manifest, part, spec, paths):
    entries = manifest["tracking"][part]
    names = [row[0] for row in spec]
    if [p.name for p in paths] != names or [e["file"] for e in entries] != names:
        raise ValueError("incomplete, reversed or foreign-part receipt chain")
    reports = []
    for path, entry, (_, before, after) in zip(paths, entries, spec, strict=True):
        raw = path.read_bytes()
        data = json.loads(raw)
        with ZipFile(root / before) as left, ZipFile(root / after) as right:
            old, new = left.read(part), right.read(part)
        if (_sha(raw) != entry["sha256"] or data != diff_xml(old, new)
                or not (data["before_sha256"] == entry["before_sha256"] == _sha(old))
                or not (data["after_sha256"] == entry["after_sha256"] == _sha(new))):
            raise ValueError("receipt or original XML digest mismatch")
        reports.append(data)
    return reports


def _cli(script, *args, code=0):
    result = subprocess.run([sys.executable, "-S", str(script), *map(str, args)],
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == code, (result.args, result.stdout, result.stderr)
    return result


def _check_graph(ont, path, part, reports, receipts):
    graph = json.loads(path.read_bytes())
    assert graph["schema"] == "ironmate-observation-graph/1"
    assert graph["document"] == part and graph["order"] == "caller-supplied"
    assert graph["complete_change_reports"] is True
    assert "original XML bytes" in graph["not_verified"]
    nodes = graph["nodes"]
    snapshots = sorted((n for n in nodes if n["type"] == "Snapshot"), key=lambda n: n["sequence"])
    observations = sorted((n for n in nodes if n["type"] == "Observation"), key=lambda n: n["sequence"])
    shas = [reports[0]["before_sha256"], *(r["after_sha256"] for r in reports)]
    assert [n["sha256"] for n in snapshots] == shas
    assert [n["sequence"] for n in snapshots] == list(range(len(shas)))
    assert all(n["document"] == part for n in snapshots)
    assert {n["sha256"] for n in nodes if n["type"] == "XMLContent"} == set(shas)
    assert len(observations) == len(reports)
    assert len([n for n in nodes if n["type"] == "XMLChange"]) == sum(len(r["changes"]) for r in reports)
    by_id = {n["id"]: n for n in nodes}
    for i, (obs, report, receipt) in enumerate(zip(observations, reports, receipts, strict=True)):
        digest = _sha(receipt.read_bytes())
        assert obs["sequence"] == i + 1 and obs["receipt_sha256"] == digest
        assert obs["before_sha256"] == report["before_sha256"] == snapshots[i]["sha256"]
        assert obs["after_sha256"] == report["after_sha256"] == snapshots[i + 1]["sha256"]
        assert obs["status"] == "structural" and obs["truncated"] is False
        assert obs["observed_changes"] == len(report["changes"])
        links = {(e["source"], e["kind"], e["target"]) for e in graph["edges"] if e["lock"] == digest}
        assert (snapshots[i]["id"], "beforeObservation", obs["id"]) in links
        assert (obs["id"], "afterObservation", snapshots[i + 1]["id"]) in links
        changes = [by_id[e["target"]] for e in graph["edges"]
                   if e["source"] == obs["id"] and e["kind"] == "hasObservedChange" and e["lock"] == digest]
        fields = ("before_path", "after_path", "before_sha256", "after_sha256")
        assert [(c["change_kind"], *(c[k] for k in fields)) for c in changes] == [
            (c["kind"], *(c[k] for k in fields)) for c in report["changes"]]
        assert all(c["type"] == "XMLChange" for c in changes)
    assert json.loads(_cli(ont, "check", path).stdout) == []
    ordered = json.loads(_cli(ont, "order", path).stdout)
    assert ordered["cycle"] is None and ordered["blocked"] == []
    batches = {node: i for i, batch in enumerate(ordered["batches"]) for node in batch}
    assert set(batches) == set(by_id)
    assert all(batches[e["source"]] < batches[e["target"]] for e in graph["edges"])
    return {n["id"] for n in snapshots}, graph, ordered["batches"]


def _history_figure(dw, graph, batches, path):
    """Project observed graph data only; DRAgoWing owns layout and rendering."""
    from xml.etree import ElementTree as ET

    nodes = [n["id"] for n in graph["nodes"]]
    edges = [(e["source"], e["target"]) for e in graph["edges"]]
    relations = [e["kind"] for e in graph["edges"]]
    names = {}
    for node in graph["nodes"]:
        kind = node["type"]
        if kind == "XMLContent":
            label = "XML " + node["sha256"][:12]
        elif kind == "XMLChange":
            label = node["change_kind"] + " " + "/".join(map(str, node["after_path"]))
        else:
            label = f'{kind} {node["sequence"]}'
        names[node["id"]] = label

    positions = dw.graph_lane_positions(batches)
    # The Markdown fence is also the public PSWB rich-Markdown input.
    markdown = dw.figure_markdown("graph", nodes=nodes, edges=edges,
                                  positions=positions, node_labels=names,
                                  edge_labels=relations, directed=True,
                                  title=graph["document"])
    body = "\n".join(markdown.splitlines()[1:-1])
    spec = dw.figure_fence_spec(body)
    lines, markers, labels = spec["data"]
    assert lines["meta"]["edges"] == [list(e) for e in edges]
    assert markers["ids"] == nodes
    assert list(zip(markers["x"], markers["y"])) == [positions[n] for n in nodes]
    assert markers["text"] == [names[n] for n in nodes]
    assert labels["text"] == relations
    assert lines["x"].count(None) == 2 * len(edges)
    assert all(positions[a][0] < positions[b][0] for a, b in edges)
    svg = dw.figure_svg(spec)
    root = ET.fromstring(svg)
    ns = "{http://www.w3.org/2000/svg}"
    assert root.tag == ns + "svg"
    texts = {n.text for n in root.iter(ns + "text")}
    assert set(names.values()) | set(relations) <= texts
    assert not list(root.iter(ns + "script"))
    path.with_suffix(".figure.md").write_text(markdown, encoding="utf-8")
    path.with_suffix(".figure.json").write_text(
        json.dumps(spec, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    path.with_suffix(".svg").write_bytes(svg)


def _roundtrip(tc, source, results, tmp_path, *, zlib_gate):
    raw = source.read_bytes()
    name = source.name + (".zlib" if zlib_gate else "")
    packet, restored = results / (name + ".packet.json"), tmp_path / (name + ".restored.json")
    flags = ("--require-zlib-saving",) if zlib_gate else ()
    measured = _cli(tc, "pack-json", "--mode", "encode", "--input", source, "--output", packet, *flags)
    report = json.loads(measured.stdout)
    (results / (name + ".measurement.json")).write_text(measured.stdout, encoding="utf-8")
    assert report["source_sha256"] == _sha(raw) and report["source_utf8_bytes"] == len(raw)
    assert source.read_bytes() == raw
    if report["status"] == "no_saving":
        assert not packet.exists() and not restored.exists()
        assert not any(c["eligible"] for c in report["candidates"])
        return source
    assert report["status"] == "verified_packet" and report["roundtrip_verified"] is True
    assert packet.stat().st_size == report["selected"]["packet_utf8_bytes"] < len(raw)
    if zlib_gate:
        assert report["selected"]["packet_zlib_bytes"] < report["source_zlib_bytes"]
    decoded = json.loads(_cli(tc, "pack-json", "--mode", "decode", "--input", packet, "--output", restored).stdout)
    assert decoded["status"] == "restored" and decoded["source_sha256"] == _sha(raw)
    assert decoded["roundtrip_verified"] is True and restored.read_bytes() == raw
    return restored


def _tracking_context():
    import pytest

    from ironlib.vendor_loader import load_vendored

    ont_root, tc_root, dw_root, out, replay = (os.environ.get(key) for key in (
        "IRONMATE_TRACKING_ONT_ROOT", "IRONMATE_TRACKING_TC_ROOT", "IRONMATE_TRACKING_DW_ROOT",
        "IRONMATE_PPTX_REVIEW_OUT", "IRONMATE_PPTX_REVIEW_REPLAY"))
    if not any((ont_root, tc_root, dw_root, out, replay)):
        pytest.skip("cross-repository tracking requires pinned sibling checkouts")
    assert ont_root and tc_root and dw_root and not (out and replay)
    ont = Path(ont_root).resolve() / "ontautology.py"
    tracking = ont.parent / "examples/ironmate_tracking.py"
    tc = Path(tc_root).resolve() / "talkcompress.py"
    draw = Path(dw_root).resolve() / "dragowing.py"
    assert all(p.is_file() for p in (ont, tracking, tc, draw))
    dw = load_vendored("ironmate_tracking_dragowing", draw)
    assert Path(dw.__file__).resolve() == draw
    return ont, tc, dw, out, replay


def test_real_pptx_tracking(tmp_path):
    ont, tc, dw, out, replay = _tracking_context()
    root = Path(replay or out or tmp_path / "pptx-web-review").resolve()
    if not replay:
        generate(root)
    manifest = json.loads((root / "review-manifest.json").read_bytes())
    _verify_review(root, manifest)
    _verify_tracking(ont, tc, dw, root, manifest, _PPTX_PARTS, tmp_path, replay=replay)


def _verify_tracking(ont, tc, dw, root, manifest, parts, tmp_path, *, replay):
    import pytest

    tracking = ont.parent / "examples/ironmate_tracking.py"
    results = (tmp_path if replay else root) / "tracking-results"
    results.mkdir()
    assert set(manifest["tracking"]) == set(parts)
    part_paths = {part: [root / row[0] for row in spec] for part, spec in parts.items()}
    identities, restored_count = set(), 0
    for part, paths in part_paths.items():
        reports = _checked_receipts(root, manifest, part, parts[part], paths)
        graph = results / (Path(part).stem + ".history.json")
        _cli(tracking, "--document", part, *paths, "-o", graph)
        ids, original_graph, batches = _check_graph(ont, graph, part, reports, paths)
        assert identities.isdisjoint(ids)
        identities.update(ids)
        restored = []
        for source in [*paths, graph]:
            recovered = _roundtrip(tc, source, results, tmp_path, zlib_gate=False)
            restored_count += recovered != source
            restored.append(recovered)
            _roundtrip(tc, source, results, tmp_path, zlib_gate=True)
        _, restored_graph, restored_batches = _check_graph(ont, restored[-1], part, reports, paths)
        assert restored_graph == original_graph and restored_batches == batches
        rebuilt = tmp_path / (graph.name + ".rebuilt")
        _cli(tracking, "--document", part, *restored[:-1], "-o", rebuilt)
        assert rebuilt.read_bytes() == graph.read_bytes()
        _history_figure(dw, restored_graph, restored_batches, graph)
    assert restored_count, "no actual TalkCompress packet restored"
    # A hash-contiguous singleton cannot prove its own completeness or part identity.
    primary, secondary = parts
    first, second = part_paths[primary]
    other, = part_paths[secondary]
    for paths in ([], [first], [second], [second, first], [first, other], [other]):
        with pytest.raises(ValueError, match="receipt chain"):
            _checked_receipts(root, manifest, primary, parts[primary], paths)
    missing = tmp_path / first.name
    with pytest.raises(FileNotFoundError):
        _checked_receipts(root, manifest, primary, parts[primary], [missing, second])
    foreign = tmp_path / second.name
    foreign.write_bytes(other.read_bytes())
    with pytest.raises(ValueError, match="digest mismatch"):
        _checked_receipts(root, manifest, primary, parts[primary], [first, foreign])
    for paths, reason in (([missing, second], str(missing)), ([second, first], "noncontiguous"),
                          ([first, other], "noncontiguous")):
        rejected = tmp_path / "rejected.json"
        assert reason in _cli(tracking, "--document", primary, *paths, "-o", rejected, code=2).stderr
        assert not rejected.exists()

    # A self-consistent receipt/manifest forgery must still fail the original
    # package check: neither a receipt digest nor a continuous chain proves
    # that its reported XML bytes actually existed.
    forged_dir = tmp_path / "forged-chain"
    forged_dir.mkdir()
    forged_manifest = deepcopy(manifest)
    forged_entries = forged_manifest["tracking"][primary]
    original_middle = forged_entries[0]["after_sha256"]
    assert original_middle == forged_entries[1]["before_sha256"]
    fake_middle = _sha(b"verification-only: unobserved intermediate XML")
    assert fake_middle not in {
        forged_entries[0]["before_sha256"], original_middle,
        forged_entries[1]["after_sha256"],
    }
    forged_paths = []
    for source, entry, field in zip(
        (first, second), forged_entries,
        ("after_sha256", "before_sha256"), strict=True,
    ):
        data = json.loads(source.read_bytes())
        data[field] = entry[field] = fake_middle
        raw = (json.dumps(data, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        entry["sha256"] = _sha(raw)
        target = forged_dir / source.name
        target.write_bytes(raw)
        forged_paths.append(target)
    assert forged_entries[0]["after_sha256"] == forged_entries[1]["before_sha256"]
    assert all(_sha(p.read_bytes()) == e["sha256"]
               for p, e in zip(forged_paths, forged_entries, strict=True))
    with pytest.raises(ValueError, match="original XML digest mismatch"):
        _checked_receipts(root, forged_manifest, primary, parts[primary], forged_paths)
    # The original fixture remains valid and unmodified after negative tests.
    _checked_receipts(root, manifest, primary, parts[primary], [first, second])


# Only fixture construction and domain-specific readback differ by Office format.
_X = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_CP = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
_DC = "http://purl.org/dc/elements/1.1/"
_NATIVE_MEMBERS = {
    "xlsx": ("xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"),
    "docx": ("word/document.xml", "docProps/core.xml"),
}


def _native_parts(kind):
    before, middle, after = (f"{stage}.{kind}" for stage in ("before", "middle", "after"))
    primary, secondary = _NATIVE_MEMBERS[kind]
    return {
        primary: (("primary-first-diff.json", before, middle),
                  ("primary-second-diff.json", middle, after)),
        secondary: (("secondary-diff.json", before, after),),
    }


def _docx_fixture(path):
    # Minimal native WordprocessingML test data, not a document writer or a UI claim.
    package = "http://schemas.openxmlformats.org/package/2006/"
    office = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
    mime = "application/vnd.openxmlformats-officedocument."
    with ZipFile(path, "x") as archive:
        archive.writestr("[Content_Types].xml", f'<Types xmlns="{package}content-types">'
                         '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                         '<Default Extension="xml" ContentType="application/xml"/>'
                         f'<Override PartName="/word/document.xml" ContentType="{mime}wordprocessingml.document.main+xml"/>'
                         '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
                         '</Types>')
        archive.writestr("_rels/.rels", f'<Relationships xmlns="{package}relationships">'
                         f'<Relationship Id="rId1" Type="{office}officeDocument" Target="word/document.xml"/>'
                         f'<Relationship Id="rId2" Type="{package}relationships/metadata/core-properties" Target="docProps/core.xml"/>'
                         '</Relationships>')
        archive.writestr("word/document.xml", f'<w:document xmlns:w="{_W}"><w:body>'
                         '<w:p><w:r><w:t>before</w:t></w:r></w:p>'
                         '<w:p><w:r><w:t>untouched</w:t></w:r></w:p><w:sectPr/>'
                         '</w:body></w:document>')
        archive.writestr("docProps/core.xml", f'<cp:coreProperties xmlns:cp="{_CP}" xmlns:dc="{_DC}">'
                         '<dc:title>before</dc:title></cp:coreProperties>')


def _native_rules(kind):
    if kind == "xlsx":
        ns = "{" + _X + "}"
        path = [ns + name for name in ("worksheet", "sheetData", "row", "c", "is", "t")]
        path[2] = {"name": ns + "row", "attributes": {"r": "2"}}
        path[3] = {"name": ns + "c", "attributes": {"r": "A2"}}
        pairs = (("東京,本店", "東京,支店"), ("東京,支店", "東京・確定"), ("A", "B"))
        paths = (path, path, path)
    else:
        ns = "{" + _W + "}"
        path = [ns + name for name in ("document", "body", "p", "r", "t")]
        path[2] = {"name": ns + "p", "index": 0}
        paths = (path, path, ["{" + _CP + "}coreProperties", "{" + _DC + "}title"])
        pairs = (("before", "途中"), ("途中", "確定"), ("before", "title changed"))
    return [{"operation": "set-text", "path": path, "expected": old, "value": new}
            for path, (old, new) in zip(paths, pairs, strict=True)]


def _package_changes(before, after):
    with ZipFile(before) as left, ZipFile(after) as right:
        assert left.namelist() == right.namelist()
        assert left.testzip() is None and right.testzip() is None
        changed = sorted(name for name in left.namelist() if left.read(name) != right.read(name))
        return changed, len(left.namelist()) - len(changed)


def _probe_native(path, kind):
    from ironlib.vendor_loader import load_vendored

    probe = load_vendored("ironmate_xprobe", "vendor/xprobe.py").inspect_openxml(path)
    assert probe["kind"] == kind and probe["issues"] == [], probe


def _generate_native(root, kind):
    from ironlib.xlsx_render import write_workbook
    from tests.test_ooxml import _book

    root.mkdir(parents=True, exist_ok=True)
    before, middle, after = (root / f"{stage}.{kind}" for stage in ("before", "middle", "after"))
    if kind == "xlsx":
        with before.open("xb") as stream:
            stream.write(write_workbook(_book()))
    else:
        _docx_fixture(before)
    original = _sha(before.read_bytes())
    primary, secondary = _NATIVE_MEMBERS[kind]
    first, second, third = _native_rules(kind)
    validate = lambda path: _probe_native(path, kind)
    edit_ooxml_part(before, middle, primary, [first], validate=validate)
    with TemporaryDirectory(dir=root) as staging:
        staged = Path(staging) / f"stage.{kind}"
        edit_ooxml_part(middle, staged, primary, [second], validate=validate)
        assert _package_changes(middle, staged)[0] == [primary]
        edit_ooxml_part(staged, after, secondary, [third], validate=validate)
        assert _package_changes(staged, after)[0] == [secondary]
    assert _sha(before.read_bytes()) == original
    changed, unchanged = _package_changes(before, after)
    report = {"tracking": _emit_receipts(root, _native_parts(kind)),
              "verification": f"{kind} package structure and readback only; Office UI not observed",
              "changed_members": changed, "unchanged_member_count": unchanged,
              "files": {p.name: {"sha256": _sha(p.read_bytes()), "bytes": p.stat().st_size}
                        for p in (before, middle, after)}}
    with (root / "review-manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def _verify_native(root, kind, report):
    from xml.etree import ElementTree as ET
    from ironlib.xlsx_ooxml import read_spec

    before, middle, after = (root / f"{stage}.{kind}" for stage in ("before", "middle", "after"))
    primary, secondary = _NATIVE_MEMBERS[kind]
    assert set(report["files"]) == {p.name for p in (before, middle, after)}
    for path in (before, middle, after):
        raw = path.read_bytes()
        assert report["files"][path.name] == {"sha256": _sha(raw), "bytes": len(raw)}
        _probe_native(path, kind)
    changed, unchanged = _package_changes(before, after)
    assert changed == sorted((primary, secondary)) == report["changed_members"]
    assert unchanged == report["unchanged_member_count"] > 0
    assert _package_changes(before, middle)[0] == [primary]
    if kind == "xlsx":
        initial = read_spec(before.read_bytes())
        assert initial["sheets"][0]["rows"][1][0]["v"] == "東京,本店"
        assert initial["sheets"][1]["rows"][1][0]["v"] == "A"
        expected = deepcopy(initial)
        expected["sheets"][0]["rows"][1][0]["v"] = "東京,支店"
        assert read_spec(middle.read_bytes()) == expected
        expected["sheets"][0]["rows"][1][0]["v"] = "東京・確定"
        expected["sheets"][1]["rows"][1][0]["v"] = "B"
        assert read_spec(after.read_bytes()) == expected
    else:
        for path, text, title in ((before, "before", "before"), (middle, "途中", "before"),
                                  (after, "確定", "title changed")):
            with ZipFile(path) as archive:
                doc, core = (ET.fromstring(archive.read(part)) for part in (primary, secondary))
                assert [node.text for node in doc.iter("{" + _W + "}t")] == [text, "untouched"]
                assert core.findtext("{" + _DC + "}title") == title


def _native_tracking(tmp_path, kind):
    ont, tc, dw, out, replay = _tracking_context()
    review = Path(replay or out or tmp_path / "pptx-web-review").resolve()
    root = review.parent / "ooxml-review" / kind
    if not replay:
        _generate_native(root, kind)
    manifest = json.loads((root / "review-manifest.json").read_bytes())
    _verify_native(root, kind, manifest)
    _verify_tracking(ont, tc, dw, root, manifest, _native_parts(kind), tmp_path, replay=replay)


def test_real_xlsx_tracking(tmp_path):
    _native_tracking(tmp_path, "xlsx")


def test_real_docx_tracking(tmp_path):
    _native_tracking(tmp_path, "docx")
