"""Unit tests for ironlib.ooxml_xray."""

from __future__ import annotations

import io
import unittest
import zipfile

from ironlib.ooxml_xray import ooxml_xray


def _build_zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


class OoxmlXrayTests(unittest.TestCase):
    def test_clean_ooxml_package_has_no_shadows(self) -> None:
        pkg = _build_zip({
            "[Content_Types].xml": b"<Types/>",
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
            "[Content_Types].xml": b"<Types/>",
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

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ooxml_xray(b"")
        with self.assertRaises(ValueError):
            ooxml_xray("/nonexistent/path/missing.xlsx")


if __name__ == "__main__":
    unittest.main()
