"""Exercise the shared XML preflight with a no-fetch external DTD profile."""
import unittest
from unittest.mock import patch

from ironlib import json_structure, xml_structure as xml


class XmlElementTests(unittest.TestCase):
    def test_external_declaration_is_opt_in_and_preserves_content(self):
        body = b'<PubmedArticleSet><PubmedArticle><ArticleTitle>One <i>two</i> three &amp; four</ArticleTitle></PubmedArticle></PubmedArticleSet>'
        for declaration in (b'', b'<!DOCTYPE PubmedArticleSet SYSTEM "file:///nonexistent.dtd">',
                            b'<!DOCTYPE PubmedArticleSet PUBLIC "-//Test//EN" "https://example.invalid/a.dtd">'):
            root = xml.parse_xml_element(declaration + body, external_doctype='PubmedArticleSet')
            self.assertEqual(''.join(root.find('.//ArticleTitle').itertext()), 'One two three & four')
            if declaration:
                with self.assertRaises(ValueError):
                    xml.parse_xml_element(declaration + body)

    def test_dtd_profile_rejects_internal_subsets_and_entity_references(self):
        body = b'<PubmedArticleSet/>'
        for declaration in (b'<!DOCTYPE PubmedArticleSet>', b'<!DOCTYPE PubmedArticleSet []>',
                            b'<!DOCTYPE PubmedArticleSet SYSTEM "https://example.invalid/a>b" [<!-- x -->]>',
                            b'<!DOCTYPE wrong SYSTEM "https://example.invalid/a.dtd">',
                            b'<!DOCTYPE PubmedArticleSet [<!ENTITY x SYSTEM "file:///secret">]>'):
            with self.subTest(declaration=declaration), self.assertRaises(ValueError):
                xml.parse_xml_element(declaration + body, external_doctype='PubmedArticleSet')
        raw = b'<!DOCTYPE PubmedArticleSet SYSTEM "file:///nonexistent.dtd"><PubmedArticleSet>&unknown;</PubmedArticleSet>'
        with self.assertRaises(ValueError):
            xml.parse_xml_element(raw, external_doctype='PubmedArticleSet')
        with self.assertRaises(ValueError):
            xml.parse_xml_element(b'<wrong/>', external_doctype='PubmedArticleSet')
        for profile in (True, 1, ''):
            with self.assertRaises(ValueError):
                xml.parse_xml_element(body, external_doctype=profile)

    def test_shares_existing_byte_depth_node_and_encoding_limits(self):
        raw = b'<r><x/></r>'
        for attr, limit, message in (('MAX_XML_BYTES', len(raw) - 1, 'size limit'),
                                     ('MAX_DEPTH', 1, 'nesting limit'), ('MAX_NODES', 1, 'node limit')):
            with patch.object(xml, attr, limit), self.assertRaisesRegex(ValueError, message):
                xml.parse_xml_element(raw)
        for bad in (b'<?xml version="1.0" encoding="iso-8859-1"?><r/>', b'<r>\x00</r>', b'<r>\xff</r>'):
            with self.assertRaises(ValueError):
                xml.parse_xml_element(bad)

    def test_element_builder_matches_native_tree_without_second_parse(self):
        from xml.etree import ElementTree as ET

        samples = (
            b'<r/>',
            b' <?before x?><r>a<!--ignored-->b<?inside x?>c<![CDATA[<d>]]><x/>e</r> ',
            b'<r xmlns="urn:default" xmlns:p="urn:p" p:attr="v" plain="a&#10;b"><p:x xml:lang="ja"/>tail<x xmlns=""/></r>',
            b'<?xml version="1.0" encoding="UTF-8"?><r>A&amp;B&#13;&#10;C<x/>end</r>',
            '<r>日本語😀<x attr="東京"/>末尾</r>'.encode("utf-8"),
        )
        for raw in samples:
            expected = ET.tostring(ET.fromstring(raw))
            with self.subTest(raw=raw), patch.object(ET, "fromstring", side_effect=AssertionError("second XML parse")), \
                    patch.object(xml.expat, "ParserCreate", wraps=xml.expat.ParserCreate) as create:
                actual = xml.parse_xml_element(raw)
                self.assertEqual(ET.tostring(actual), expected)
                create.assert_called_once()
        for raw in (b'<r xmlns="urn:a}b"/>', b'<r xmlns:p="urn:a}b"/>',
                    b'<r xmlns="urn:a b"/>', b'<r><x></r>', b'<r/>trailing'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                xml.parse_xml_element(raw)

    def test_callers_can_lower_but_not_raise_the_shared_limits(self):
        raw = b'<r><!--comment--><?p x?><x/></r>'
        self.assertEqual(xml.parse_xml_element(raw, max_bytes=len(raw), max_depth=2, max_nodes=4).tag, "r")
        for options in ({"max_bytes": len(raw) - 1}, {"max_depth": 1},
                        {"max_nodes": 3}, {"max_bytes": True},
                        {"max_depth": 0}, {"max_nodes": 1.5}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                xml.parse_xml_element(raw, **options)
        for attr, options in (("MAX_XML_BYTES", {"max_bytes": len(raw)}),
                              ("MAX_DEPTH", {"max_depth": 2}), ("MAX_NODES", {"max_nodes": 4})):
            with patch.object(xml, attr, 1), self.assertRaises(ValueError):
                xml.parse_xml_element(raw, **options)

    def test_default_element_tree_expanded_names_and_mixed_content(self):
        root = xml.parse_xml_element(b'<r xmlns="urn:test">a<x/>b</r>')
        self.assertEqual(root.tag, '{urn:test}r')
        self.assertEqual(root[0].tag, '{urn:test}x')
        self.assertEqual(''.join(root.itertext()), 'ab')

class JsonXmlBridgeTests(unittest.TestCase):
    def test_json_manifest_and_exact_number_tokens(self):
        raw = (b'{"entry":"check.py","files":{"check.py":"check.py"},'
               b'"python_import_deletions":{"check.py":["old_binding"]},'
               b'"values":[null,true,false,"1",1,1.0,-0,1e999,'
               b'0.12345678901234567890123456789,{},[]],'
               b'"escaped\\u0000key":"\\u0000\\n\\t\\"\\\\\\u65e5\\ud83d\\ude00\\uffff"}')
        typed = xml.json_data_to_xml(raw)
        self.assertEqual(xml.xml_to_json_data(typed), raw + b'\n')
        self.assertEqual(xml.json_data_to_xml(xml.xml_to_json_data(typed)), typed)

    def test_jsonl_record_order_and_types(self):
        raw = b'{"a":1}\n[1,2]\nnull\n"last"\n{"a":1}\n'
        typed = xml.json_data_to_xml(raw, jsonl=True)
        self.assertIn(b'count="5"', typed)
        self.assertEqual(xml.xml_to_json_data(typed, jsonl=True), raw)
        self.assertEqual(xml.json_data_to_xml(raw[:-1], jsonl=True), typed)
        with self.assertRaises(ValueError):
            xml.xml_to_json_data(typed)
        with self.assertRaises(ValueError):
            xml.xml_to_json_data(typed.replace(b'count="5"', b'count="4"'), jsonl=True)

    def test_numeric_boundaries_with_supplementary_keys_and_values(self):
        numbers = (
            b"9007199254740991", b"9007199254740992", b"9007199254740993",
            b"-9223372036854775809", b"-9223372036854775808",
            b"9223372036854775807", b"9223372036854775808",
            b"-0.0", b"5e-324", b"1e-325", b"1.7976931348623157e308",
        )
        fields = b":[" + b",".join(numbers) + b","
        literal = '{"\U00010000"'.encode("utf-8") + fields + '"\U0010ffff"]}'.encode("utf-8")
        escaped = br'{"\ud800\udc00"' + fields + br'"\udbff\udfff"]}'
        for jsonl in (False, True):
            suffix = b"\nnull\n" if jsonl else b"\n"
            for raw in (literal, escaped):
                with self.subTest(jsonl=jsonl, raw=raw):
                    typed = xml.json_data_to_xml(raw + suffix, jsonl=jsonl)
                    self.assertEqual(xml.xml_to_json_data(typed, jsonl=jsonl), escaped + suffix)

    def test_reject_malformed_surrogate_sequences_in_keys_and_values(self):
        for escape in (br"\ud800", br"\udfff", br"\udc00\ud800"):
            quoted = b'"' + escape + b'"'
            with self.subTest(escape=escape):
                for raw in (quoted, b"{" + quoted + b":0}"):
                    with self.assertRaises(ValueError):
                        xml.json_data_to_xml(raw)
                for node in (
                    b"<scalar json='" + quoted + b"'/>",
                    b"<object><member key='" + quoted + b"'><scalar json='0'/></member></object>",
                ):
                    typed = b'<json schema="ironmate-json-data/1">' + node + b"</json>"
                    with self.assertRaises(ValueError):
                        xml.xml_to_json_data(typed)

    def test_machine_authored_xml_and_escaped_keys(self):
        raw = (b'<json schema="ironmate-json-data/1">\n<object>'
               b'<member key=\'"entry"\'><scalar json=\'"check.py"\'/></member>'
               b'<member key=\'"a.b"\'><array><scalar json="true"/>'
               b'<scalar json="null"/></array></member></object>\n</json>')
        self.assertEqual(xml.xml_to_json_data(raw),
                         b'{"entry":"check.py","a.b":[true,null]}\n')

    def test_reject_invalid_json_and_jsonl(self):
        for raw in (b'{"a":1,"a":2}', b'{"a":{"x":1,"x":2}}',
                    b'NaN', b'Infinity', b'-Infinity', b'{"broken":',
                    b'"\\ud800"', b'{"\\ud800":1}', b'\xff'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                xml.json_data_to_xml(raw)
        for raw in (b'', b'{}\n\n', b'{}\n{', b'\n{}', b'{}\nNaN'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                xml.json_data_to_xml(raw, jsonl=True)

    def test_reject_invalid_typed_xml(self):
        prefix = b'<json schema="ironmate-json-data/1">'
        suffix = b'</json>'
        for body in (
            b'<scalar json="NaN"/>', b'<scalar json="[]"/>',
            b'<scalar json="null" extra="x"/>', b'<scalar json="1">ignored</scalar>',
            b'<scalar json="1"/><scalar json="2"/>',
            b'<object><member key=\'"x"\'><scalar json="1"/></member>'
            b'<member key=\'"x"\'><scalar json="2"/></member></object>',
            b'<object><member key="1"><scalar json="1"/></member></object>',
            b'<array><!--not a JSON value--><scalar json="1"/></array>',
            b'<object><member key=\'"a"\'/></object>',
            b'<unknown/>', b'',
        ):
            with self.subTest(body=body), self.assertRaises(ValueError):
                xml.xml_to_json_data(prefix + body + suffix)
        with self.assertRaises(ValueError):
            xml.xml_to_json_data(b'<ordinary-xml/>')

    def test_jsonl_record_bound_precedes_decoding(self):
        # Count each record, the document node and the root element.
        # An over-limit line stream must fail without invoking the decoder.
        with patch.object(xml, "MAX_NODES", 4), patch.object(json_structure, "parse_json") as read:
            with self.assertRaisesRegex(ValueError, "node limit"):
                xml.json_data_to_xml(b"0\n" * 3, jsonl=True)
            read.assert_not_called()
        with patch.object(xml, "MAX_NODES", 4):
            for raw in (b"0\n1", b"0\r\n1\r\n"):
                converted = xml.json_data_to_xml(raw, jsonl=True)
                self.assertEqual(xml.xml_to_json_data(converted, jsonl=True), b"0\n1\n")

    def test_shared_limits(self):
        with patch.object(xml, "MAX_JSON_BYTES", 2), self.assertRaises(ValueError):
            xml.json_data_to_xml(b'{"x":1}')
        with patch.object(xml, "MAX_DEPTH", 2), self.assertRaises(ValueError):
            xml.json_data_to_xml(b'[[[0]]]')
        with patch.object(xml, "MAX_NODES", 2), self.assertRaises(ValueError):
            xml.json_data_to_xml(b'[1,2]')
        typed = xml.json_data_to_xml(b'{"x":1}')
        with patch.object(xml, "MAX_JSON_BYTES", 2), self.assertRaises(ValueError):
            xml.xml_to_json_data(typed)


class NestedNotationTests(unittest.TestCase):
    """🌳 One tag per line, children indented: any XML vocabulary, both ways."""

    def test_block_flow_attributes_and_mixed_text(self):
        source = (
            "# a comment line\n"
            'svg xmlns=http://www.w3.org/2000/svg viewBox="0 0 10 10"\n'
            "  rect x=1 y=1 width=8 height=8 fill=teal\n"
            '  text x=2 y=8: A, B "c"\n'
            "  g:\n"
            '    desc [ "x ", b: y, i: ","]\n'
            '    | " kept "\n'
        )
        self.assertEqual(
            xml.nested_to_xml(source),
            b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10">'
            b'<rect x="1" y="1" width="8" height="8" fill="teal"></rect>'
            b'<text x="2" y="8">A, B "c"</text><g><desc>x <b>y</b><i>,</i></desc> kept </g></svg>')

    def test_round_trip_through_the_xml_tree(self):
        for raw in (
            b'<math><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mi>c</mi></mfrac></math>',
            b'<p class="x y">Hello <b>world</b>, and <i a=":">x</i>!</p>',
            b'<m:math xmlns:m="http://www.w3.org/1998/Math/MathML"><m:mo>,</m:mo><m:mo>]</m:mo><m:mtext> | </m:mtext></m:math>',
        ):
            text = xml.xml_to_nested(raw)
            self.assertEqual(xml.xml_to_structure(xml.nested_to_xml(text)), xml.xml_to_structure(raw), text)
        self.assertEqual(xml.xml_to_nested(b'<mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow>'), "mrow [mi: a, mo: +, mi: b]\n")

    def test_errors_name_the_line(self):
        for source, message in (
            ("mi\n\tmn: 1", "line 2: indent with spaces"),
            ("a\n    b\n  c", "line 3: indentation"),
            ("mrow [mi: a", "line 1: expected ','"),
            ("1x", "line 1: expected an element name"),
            ("mi a=1 a=2", "line 1: duplicate attribute"),
            ('mi: "open', "line 1: unterminated"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                xml.nested_to_xml(source)
        for source in ("a\nb", "| text only", 42):
            with self.assertRaises(ValueError):
                xml.nested_to_xml(source)
        with self.assertRaises(ValueError):
            xml.xml_to_nested(b'<a><?pi x?></a>')
