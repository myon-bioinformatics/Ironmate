"""HTML inventory and structural edits. Observation verdicts stay elsewhere."""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from ironlib import html_document as html


PAGE = """<main><p>keep</p><script src="a.js"></script><script>window.x = 1;</script><p>tail</p></main>"""


class HtmlDocumentTests(unittest.TestCase):
    def test_inventory_counts_tags_without_a_verdict(self):
        report = html.inventory(PAGE)
        self.assertEqual(report["schema"], "ironmate-html-document/1")
        self.assertEqual(report["tags"]["script"], 2)
        self.assertEqual(report["tags"]["p"], 2)
        self.assertNotIn("unused", report)

    def test_reorder_and_remove_keep_script_text(self):
        moved = html.reorder(PAGE, [], [0])
        self.assertIn("window.x = 1;", moved)
        reordered = html.reorder(PAGE, [0], [1, 0, 2, 3])
        self.assertLess(reordered.index('src="a.js"'), reordered.index("<p>keep</p>"))
        removed = html.remove(PAGE, [0, 1])
        self.assertNotIn("a.js", removed)
        self.assertIn("window.x = 1;", removed)
        self.assertIn("<p>tail</p>", removed)

    def test_rejects_bad_path_and_existing_output(self):
        with self.assertRaises(ValueError):
            html.remove(PAGE, [0, 9])
        with self.assertRaises(ValueError):
            html.reorder(PAGE, [0], [0, 0, 1, 2])
        with TemporaryDirectory() as folder:
            source = Path(folder) / "page.html"
            output = Path(folder) / "out.html"
            source.write_text(PAGE, encoding="utf-8")
            output.write_text("held", encoding="utf-8")
            self.assertEqual(html.main(["remove", str(source), "--path", "0,1", "-o", str(output)]), 2)
            self.assertEqual(output.read_text(encoding="utf-8"), "held")
