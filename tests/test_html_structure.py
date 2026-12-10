"""The relocated HTML serialization contract; no browser/UI dependency."""
import unittest

from ironlib import html_structure as h


class HtmlAuthoringTests(unittest.TestCase):
    def test_any_author_tag_and_nested_fragments(self):
        fragment = h.tag("my-tool", h.tag("h2", "A < B & 日本語"),
                         h.tag("br"), h.tag("span", 0),
                         attrs={"id": 'a"&<', "hidden": True,
                                "disabled": False, "title": None,
                                "aria-pressed": "false"})
        self.assertEqual(fragment, '<my-tool id="a&quot;&amp;&lt;" hidden aria-pressed="false">'
                         '<h2>A &lt; B &amp; 日本語</h2><br><span>0</span></my-tool>')
        self.assertEqual(h.tag("svg", h.tag("linearGradient")),
                         "<svg><linearGradient></linearGradient></svg>")
        self.assertEqual(h.tag("div", "<b>x</b>"), "<div>&lt;b&gt;x&lt;/b&gt;</div>")
        self.assertEqual(h.tag("div", h.trusted_html("<b>x</b>")), "<div><b>x</b></div>")
        self.assertEqual(h.tag("img", attrs={"src": "a.png", "alt": ""}), '<img src="a.png" alt="">')
        self.assertEqual(h.tag("textarea", "</textarea>"), "<textarea>&lt;/textarea&gt;</textarea>")

    def test_reject_malformed_boundaries_and_implicit_raw_content(self):
        for name in ("", "a b", "<p", "a/", "1div", "plaintext", "div\n"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                h.tag(name)
        for attrs in ({'onload="x"': "x"}, {"ID": "x", "id": "y"}):
            with self.subTest(attrs=attrs), self.assertRaises(ValueError):
                h.tag("div", attrs=attrs)
        for name in ("img", "SCRIPT", "style", "iframe"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                h.tag(name, "text")
        for name in ("title", "textarea"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                h.tag(name, h.tag("b", "text"))
        with self.assertRaises(TypeError):
            h.tag("div", ["not a fragment"])
        with self.assertRaises(TypeError):
            h.tag("div", attrs={"data-x": []})
