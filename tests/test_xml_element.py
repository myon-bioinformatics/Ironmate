"""Exercise the shared XML preflight with a no-fetch external DTD profile."""
import unittest
from unittest.mock import patch

from ironlib import xml_structure as xml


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

    def test_default_element_tree_expanded_names_and_mixed_content(self):
        root = xml.parse_xml_element(b'<r xmlns="urn:test">a<x/>b</r>')
        self.assertEqual(root.tag, '{urn:test}r')
        self.assertEqual(root[0].tag, '{urn:test}x')
        self.assertEqual(''.join(root.itertext()), 'ab')
