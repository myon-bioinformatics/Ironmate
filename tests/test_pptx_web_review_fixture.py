"""Produce before/after native PPTX fixtures for PowerPoint Web visual review.

This script does not claim that PowerPoint Web has been opened or verified.
"""
import hashlib, json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from ironlib.pptx import Presentation
from ironlib.pptx.dml.color import RGBColor
from ironlib.pptx.enum.shapes import MSO_SHAPE
from ironlib.pptx.util import Inches

from ironlib.pptx_xml import edit_shape, set_run_style
from ironlib.pptx_ooxml import ordered_slide_members, publish_pptx_edit, reorder_sld_id_lst
from ironlib.xml_structure import diff_xml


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

    set_run_style(original, text_edited, rgb="#FFFFFF", points=22, bold=True)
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
    # Emit the actual producer diff contract, not a second history engine.
    # Each chain concerns one stored XML part, independent of display position.
    tracking = {}
    with ZipFile(original) as old, ZipFile(text_edited) as middle, ZipFile(final) as new:
        member = "ppt/slides/slide1.xml"
        transitions = [
            ("slide1-text-diff.json", member, old.read(member), middle.read(member)),
            ("slide1-shape-diff.json", member, middle.read(member), new.read(member)),
            ("presentation-order-diff.json", "ppt/presentation.xml",
             old.read("ppt/presentation.xml"), new.read("ppt/presentation.xml")),
        ]
        for filename, part, before_xml, after_xml in transitions:
            diff = diff_xml(before_xml, after_xml)
            assert not diff["structure_equal"] and not diff["truncated"]
            raw = (json.dumps(diff, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
            with (directory / filename).open("xb") as stream:
                stream.write(raw)
            tracking.setdefault(part, []).append({
                "file": filename, "sha256": hashlib.sha256(raw).hexdigest(),
                "before_sha256": diff["before_sha256"], "after_sha256": diff["after_sha256"],
            })
    slide_chain = tracking["ppt/slides/slide1.xml"]
    assert slide_chain[0]["after_sha256"] == slide_chain[1]["before_sha256"]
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
    assert set(report["tracking"]) == set(_PARTS)
    for part, spec in _PARTS.items():
        _checked_receipts(tmp_path, report, part, [tmp_path / row[0] for row in spec])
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
_PARTS = {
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


def _checked_receipts(root, manifest, part, paths):
    spec, entries = _PARTS[part], manifest["tracking"][part]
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
    return {n["id"] for n in snapshots}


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


def test_real_pptx_tracking(tmp_path):
    import pytest

    ont_root, tc_root, out, replay = (os.environ.get(key) for key in (
        "IRONMATE_TRACKING_ONT_ROOT", "IRONMATE_TRACKING_TC_ROOT",
        "IRONMATE_PPTX_REVIEW_OUT", "IRONMATE_PPTX_REVIEW_REPLAY"))
    if not any((ont_root, tc_root, out, replay)):
        pytest.skip("cross-repository tracking requires pinned sibling checkouts")
    assert ont_root and tc_root and not (out and replay)
    ont = Path(ont_root).resolve() / "ontautology.py"
    tracking = ont.parent / "examples/ironmate_tracking.py"
    tc = Path(tc_root).resolve() / "talkcompress.py"
    assert all(p.is_file() for p in (ont, tracking, tc))
    root = Path(replay or out or tmp_path / "pptx-web-review").resolve()
    if not replay:
        generate(root)
    manifest = json.loads((root / "review-manifest.json").read_bytes())
    _verify_review(root, manifest)
    results = (tmp_path if replay else root) / "tracking-results"
    results.mkdir()
    part_paths = {part: [root / row[0] for row in spec] for part, spec in _PARTS.items()}
    identities, restored_count = set(), 0
    for part, paths in part_paths.items():
        reports = _checked_receipts(root, manifest, part, paths)
        graph = results / (Path(part).stem + ".history.json")
        _cli(tracking, "--document", part, *paths, "-o", graph)
        ids = _check_graph(ont, graph, part, reports, paths)
        assert identities.isdisjoint(ids)
        identities.update(ids)
        restored = []
        for source in [*paths, graph]:
            recovered = _roundtrip(tc, source, results, tmp_path, zlib_gate=False)
            restored_count += recovered != source
            restored.append(recovered)
            _roundtrip(tc, source, results, tmp_path, zlib_gate=True)
        _check_graph(ont, restored[-1], part, reports, paths)
        rebuilt = tmp_path / (graph.name + ".rebuilt")
        _cli(tracking, "--document", part, *restored[:-1], "-o", rebuilt)
        assert rebuilt.read_bytes() == graph.read_bytes()
    assert restored_count, "no actual TalkCompress packet restored"
    slide = "ppt/slides/slide1.xml"
    text, shape = part_paths[slide]
    order, = part_paths["ppt/presentation.xml"]
    # A hash-contiguous singleton cannot prove its own completeness or part identity.
    for paths in ([], [text], [shape], [shape, text], [text, order], [order]):
        with pytest.raises(ValueError, match="receipt chain"):
            _checked_receipts(root, manifest, slide, paths)
    missing = tmp_path / text.name
    with pytest.raises(FileNotFoundError):
        _checked_receipts(root, manifest, slide, [missing, shape])
    foreign = tmp_path / shape.name
    foreign.write_bytes(order.read_bytes())
    with pytest.raises(ValueError, match="digest mismatch"):
        _checked_receipts(root, manifest, slide, [text, foreign])
    for paths, reason in (([missing, shape], str(missing)), ([shape, text], "noncontiguous"),
                          ([text, order], "noncontiguous")):
        rejected = tmp_path / "rejected.json"
        assert reason in _cli(tracking, "--document", slide, *paths, "-o", rejected, code=2).stderr
        assert not rejected.exists()
