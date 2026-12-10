"""Independent phyloXML landmarks; no scientific algorithm in the format owner."""
import copy
import unittest
from xml.etree import ElementTree as ET

from ironlib.phylo_xml import NS, read_phylogeny, write_phylogeny


def fixture(rooted=True):
    nodes = [dict(id=f"n{i}", type="sequence", label=label) for i, label in enumerate("ABCD")]
    nodes += [dict(id=f"n{i}", type="inferred_internal", label=None) for i in range(4, 7 if rooted else 6)]
    branches = [(0, 4, .125), (1, 4, .125), (2, 5, .125), (3, 5, .125)]
    branches += [(4, 6, .125), (5, 6, .125)] if rooted else [(4, 5, .25)]
    return dict(schema="distance-phylogeny/1", method="upgma" if rooted else "neighbor-joining",
                evidence="inferred", rooted=rooted, branch_length_unit="p-distance",
                representation_root="n6" if rooted else "n5", nodes=nodes,
                edges=[dict(source=f"n{a}", target=f"n{b}", length=d,
                            predicate="inferred_parent" if rooted else "inferred_branch") for a, b, d in branches],
                negative_branch_lengths=0)


class PhyloXMLTests(unittest.TestCase):
    def test_rooted_and_unrooted_landmarks(self):
        for rooted in (True, False):
            with self.subTest(rooted=rooted):
                tree = fixture(rooted)
                raw = write_phylogeny(tree)
                self.assertEqual(read_phylogeny(raw), tree)
                self.assertEqual(write_phylogeny(read_phylogeny(raw)), raw)
                ns = {"p": NS}
                phy = ET.fromstring(raw).find("p:phylogeny", ns)
                self.assertEqual(phy.attrib, dict(rooted=str(rooted).lower(), branch_length_unit="p-distance"))
                self.assertEqual(sorted(phy.findall(".//p:name", ns)[i].text for i in range(4)), list("ABCD"))
                lengths = [float(c.attrib["branch_length"]) for c in phy.findall(".//p:clade", ns) if "branch_length" in c.attrib]
                self.assertEqual(sorted(lengths), [.125] * 6 if rooted else [.125] * 4 + [.25])
                self.assertEqual(phy.find("p:clade", ns).attrib["id_source"], tree["representation_root"])

    def test_negative_zero_unicode_and_escaping(self):
        tree = fixture(False)
        tree["nodes"][0]["label"] = "遺伝子A & <B> O'Neil"
        tree["edges"][0]["length"] = -.15
        tree["edges"][1]["length"] = 0.0
        tree["negative_branch_lengths"] = 1
        raw = write_phylogeny(tree)
        self.assertIn(b"&amp;", raw)
        self.assertIn(b"&lt;B&gt;", raw)
        self.assertEqual(read_phylogeny(raw), tree)

    def test_invalid_graph_and_unsupported_metadata(self):
        for change in (
            lambda t: t["nodes"].append(t["nodes"][0]),
            lambda t: t["edges"].append(t["edges"][0]),
            lambda t: t["edges"][0].update(target="missing"),
            lambda t: t["edges"][0].update(target="n0"),
            lambda t: t["edges"][0].update(length=float("nan")),
            lambda t: t["edges"][0].update(length=float("inf")),
            lambda t: t["edges"][0].update(length=True),
            lambda t: t["nodes"][0].update(label="A  B"),
            lambda t: t.update(rooted="false"),
            lambda t: t.update(negative_branch_lengths=1),
            lambda t: t.update(unknown="not silently dropped"),
        ):
            tree = copy.deepcopy(fixture())
            change(tree)
            with self.subTest(tree=tree), self.assertRaises(ValueError):
                write_phylogeny(tree)

    def test_invalid_xml_and_unsupported_fields(self):
        raw = write_phylogeny(fixture())
        for bad in (
            b'<!DOCTYPE phyloxml [<!ENTITY x "bad">]>' + raw,
            raw.replace(NS.encode(), b"urn:wrong"),
            raw.replace(b'rooted="true"', b'rooted="unknown"'),
            raw.replace(b'rooted="true"', b''),
            raw.replace(b'id_source="n1"', b'id_source="n0"'),
            raw.replace(b'branch_length="0.125"', b'branch_length="NaN"', 1),
            raw.replace(b'<name>A</name>', b'<name>A</name><confidence>1</confidence>'),
            raw.replace(b'<name>A</name>', b'<name>A</name><name>B</name>'),
            raw[:-1],
        ):
            with self.subTest(bad=bad[:100]), self.assertRaises(ValueError):
                read_phylogeny(bad)


if __name__ == "__main__":
    unittest.main()
