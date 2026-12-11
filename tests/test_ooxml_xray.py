"""Unit tests for ironlib.ooxml_xray."""

from __future__ import annotations

import io
import unittest
import warnings
import zipfile
from xml.sax.saxutils import quoteattr

from ironlib.ooxml_xray import ooxml_xray
from ironlib.xml_structure import inspect_openxml, openxml_relationships


CONTENT_TYPES = b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>'
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


def _rels(*targets: str | tuple[str, str]) -> bytes:
    rows = []
    for index, item in enumerate(targets):
        target, mode = (item, "Internal") if isinstance(item, str) else item
        rows.append(
            f'<Relationship Id="rId{index}" Type="test" Target={quoteattr(target)} '
            f'TargetMode={quoteattr(mode)}/>'
        )
    return (f'<Relationships xmlns="{REL_NS}">' + "".join(rows) + "</Relationships>").encode()


def _build_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


class OoxmlXrayTests(unittest.TestCase):
    def test_clean_ooxml_package_has_no_shadows(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES,
            "_rels/.rels": (
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rId1" Type="officeDocument" Target="xl/workbook.xml"/>'
                b"</Relationships>"
            ),
            "xl/workbook.xml": b"<workbook/>",
            "xl/_rels/workbook.xml.rels": (
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rId1" Type="worksheet" Target="worksheets/sheet1.xml"/>'
                b"</Relationships>"
            ),
            "xl/worksheets/sheet1.xml": b"<worksheet/>",
        })
        res = ooxml_xray(pkg)
        self.assertFalse(res["anomaly_detected"])
        self.assertEqual(res["broken_targets"], [])
        self.assertEqual(res["orphan_parts"], [])
        self.assertEqual(res["relationship_edges"], 2)

    def test_detects_broken_target_and_orphan_part(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES,
            "_rels/.rels": (
                b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                b'<Relationship Id="rId1" Type="officeDocument" Target="xl/missing.xml"/>'
                b"</Relationships>"
            ),
            "xl/orphan.xml": b"<orphan/>",
        })
        res = ooxml_xray(pkg)
        self.assertTrue(res["anomaly_detected"])
        self.assertEqual(len(res["broken_targets"]), 1)
        self.assertEqual(res["broken_targets"][0]["resolved"], "xl/missing.xml")
        self.assertEqual(res["orphan_parts"], ["xl/orphan.xml"])

    def test_unreachable_cycle_and_self_loop(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES,
            "_rels/.rels": _rels("word/document.xml"),
            "word/document.xml": b"<document/>",
            "word/_rels/document.xml.rels": _rels("live.xml"),
            "word/live.xml": b"<live/>",
            "word/_rels/live.xml.rels": _rels("document.xml"),
            "word/a.xml": b"<a/>",
            "word/b.xml": b"<b/>",
            "word/self.xml": b"<self/>",
            "word/_rels/a.xml.rels": _rels("b.xml", "document.xml"),
            "word/_rels/b.xml.rels": _rels("a.xml", "missing.xml"),
            "word/_rels/self.xml.rels": _rels("self.xml"),
        })
        result = ooxml_xray(pkg)
        self.assertEqual(result["orphan_parts"], ["word/a.xml", "word/b.xml", "word/self.xml"])
        self.assertEqual(result["broken_targets"], [{
            "rels": "word/_rels/b.xml.rels", "target": "missing.xml",
            "resolved": "word/missing.xml",
        }])
        self.assertEqual(result["relationship_edges"], 8)
        self.assertTrue(result["anomaly_detected"])

    def test_external_links_do_not_make_local_parts_reachable(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES,
            "_rels/.rels": _rels(("https://example.invalid/missing", "External"),
                                 ("word/a.xml", "External")),
            "word/a.xml": b"<a/>",
        })
        result = ooxml_xray(pkg)
        self.assertEqual(result["orphan_parts"], ["word/a.xml"])
        self.assertEqual(result["broken_targets"], [])
        self.assertEqual(result["relationship_edges"], 0)
        self.assertNotIn("example.invalid", repr(result))
        self.assertEqual(result["issues"], [])

    def test_uri_normalization_and_root_level_owner(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES,
            "_rels/.rels": _rels("/document.xml"),
            "document.xml": b"<document/>",
            "_rels/document.xml.rels": _rels("./word/a%20b.xml#bookmark"),
            "word/a b.xml": b"<a/>",
            "word/_rels/a b.xml.rels": _rels("../media/picture.bin"),
            "media/picture.bin": b"binary",
        })
        result = ooxml_xray(pkg)
        self.assertFalse(result["anomaly_detected"])
        self.assertEqual(result["relationship_edges"], 3)

    def test_invalid_uris_and_structural_targets(self) -> None:
        for target in ("../outside.xml", "/%2e%2e/outside.xml", "bad%ZZ.xml",
                       "https://example.invalid/x", "word/a.xml?query=1",
                       "[Content_Types].xml", "_rels/.rels"):
            with self.subTest(target=target):
                pkg = _build_zip({
                    "[Content_Types].xml": CONTENT_TYPES,
                    "_rels/.rels": _rels(target),
                    "word/a.xml": b"<a/>",
                })
                result = ooxml_xray(pkg)
                self.assertTrue(result["anomaly_detected"])
                self.assertEqual(len(result["broken_targets"]), 1)
                self.assertEqual(result["orphan_parts"], ["word/a.xml"])

    def test_missing_owner_or_package_root(self) -> None:
        files = {
            "[Content_Types].xml": CONTENT_TYPES,
            "word/a.xml": b"<a/>",
            "word/_rels/absent.xml.rels": _rels("a.xml"),
        }
        result = ooxml_xray(_build_zip(files))
        self.assertEqual(result["orphan_parts"], ["word/a.xml"])
        self.assertEqual({issue["kind"] for issue in result["issues"]},
                         {"missing_root_relationships", "missing_relationship_source"})

    def test_duplicate_zip_names_rejected(self) -> None:
        for name in ("word/a.xml", "_rels/.rels", "word/"):
            with self.subTest(name=name), warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as archive:
                    archive.writestr("[Content_Types].xml", CONTENT_TYPES)
                    archive.writestr(name, b"")
                    archive.writestr(name, b"")
                with self.assertRaisesRegex(ValueError, "duplicate package member"):
                    ooxml_xray(buf.getvalue())

    def test_shared_safety_limits(self) -> None:
        for name, payload in (
            ("_rels/.rels", b'<!DOCTYPE r [<!ENTITY x "y">]><r>&x;</r>'),
            ("word/a.xml", b"<a>" * 257 + b"</a>" * 257),
        ):
            with self.subTest(name=name):
                files = {"[Content_Types].xml": CONTENT_TYPES, "_rels/.rels": _rels()}
                files[name] = payload
                with self.assertRaises(ValueError):
                    ooxml_xray(_build_zip(files))
        files = {"[Content_Types].xml": CONTENT_TYPES, "_rels/.rels": _rels()}
        files.update({f"parts/{index}.bin": b"" for index in range(1999)})
        with self.assertRaisesRegex(ValueError, "member count"):
            ooxml_xray(_build_zip(files))
        files = {"[Content_Types].xml": CONTENT_TYPES, "_rels/.rels": _rels(),
                 "../escape.xml": b"<a/>"}
        with self.assertRaisesRegex(ValueError, "unsafe package member"):
            ooxml_xray(_build_zip(files))

    def test_inventory_opt_in_keeps_default_and_decoder_contract(self) -> None:
        raw = _rels("a%20b.xml", ("https://example.invalid/private", "External"))
        pkg = _build_zip({
            "[Content_Types].xml": CONTENT_TYPES, "_rels/.rels": raw,
            "a b.xml": b"<a/>",
        })
        default = inspect_openxml(pkg)
        detailed = inspect_openxml(pkg, include_relationships=True)
        rows = detailed.pop("relationship_parts")["_rels/.rels"]
        self.assertIsNone(rows["source"])
        self.assertEqual(detailed.pop("member_names"),
                         ["[Content_Types].xml", "_rels/.rels", "a b.xml"])
        self.assertEqual(default, detailed)
        self.assertEqual(rows["relationships"][0].pop("target"), "a%20b.xml")
        self.assertEqual(rows["relationships"], openxml_relationships(raw, "_rels/.rels")["relationships"])
        self.assertNotIn("example.invalid", repr(rows))

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ooxml_xray(b"")
        with self.assertRaises(ValueError):
            ooxml_xray("/nonexistent/path/missing.xlsx")


if __name__ == "__main__":
    unittest.main()
