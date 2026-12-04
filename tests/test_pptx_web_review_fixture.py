"""Produce before/after native PPTX fixtures for PowerPoint Web visual review.

This script does not claim that PowerPoint Web has been opened or verified.
"""
import hashlib, json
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
    report = generate(tmp_path)
    assert report["changed_members"] == ["ppt/presentation.xml", "ppt/slides/slide1.xml"]
    assert report["constructed_slides"] == 2
    assert report["slide_order"]["after"] == report["slide_order"]["before"][::-1]
    assert report["unchanged_member_count"] > 0
    assert set(report["files"]) == {"native-before.pptx", "native-after.pptx"}
    assert (tmp_path / "review-manifest.json").is_file()
    member = "ppt/slides/slide1.xml"
    chain = report["tracking"][member]
    assert len(chain) == 2
    assert chain[0]["after_sha256"] == chain[1]["before_sha256"]
    with ZipFile(tmp_path / "native-before.pptx") as old, ZipFile(tmp_path / "native-text-edited.pptx") as middle, ZipFile(tmp_path / "native-after.pptx") as new:
        for part, transitions in report["tracking"].items():
            pairs = [(old, middle), (middle, new)] if part == member else [(old, new)]
            for receipt, (left, right) in zip(transitions, pairs, strict=True):
                raw = (tmp_path / receipt["file"]).read_bytes()
                assert hashlib.sha256(raw).hexdigest() == receipt["sha256"]
                data = json.loads(raw)
                assert data == diff_xml(left.read(part), right.read(part))
                assert receipt["before_sha256"] == hashlib.sha256(left.read(part)).hexdigest()
                assert receipt["after_sha256"] == hashlib.sha256(right.read(part)).hexdigest()
    before = Presentation(tmp_path / "native-before.pptx").slides[0].shapes[0]
    after = Presentation(tmp_path / "native-after.pptx").slides[1].shapes[0]
    assert before.left != after.left
    assert before.fill.fore_color.rgb != after.fill.fore_color.rgb
    assert before.text == after.text
