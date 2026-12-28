"""Plain formula data shares the native MathML validation and output contract."""
import random
import re
import unittest
from fractions import Fraction
from unicodedata import normalize
from xml.etree import ElementTree as ET

from ironlib import mathml as m
from ironlib.mathml import mathml_fence_html


class NestedMathTests(unittest.TestCase):
    """🌳 A fence written one tag per line draws the same MathML as the tags."""

    def test_nested_fence_matches_tags_and_may_omit_the_root(self):
        tags = "<math><mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mi>c</mi></mfrac></math>"
        for nested in ("math\n  mfrac\n    mrow [mi: a, mo: +, mi: b]\n    mi: c\n",
                       "mfrac:\n  mrow:\n    mi: a\n    mo: +\n    mi: b\n  mi: c"):
            self.assertEqual(mathml_fence_html(nested), mathml_fence_html(tags))
        self.assertEqual(m.mathml_text("msub [mi: β, mn: 1]\nmo: =\nmi: E"), "β₁ = E")
        self.assertEqual(mathml_fence_html("math display=block\n  mi: x"),
                         mathml_fence_html('<math display="block"><mi>x</mi></math>'))

    def test_nested_fence_keeps_the_profile(self):
        for bad in ("mi style=color:red: x", "mfrac [mi: x]", "script: x", "mi\n\tmn: 1"):
            with self.assertRaises(ValueError):
                mathml_fence_html(bad)


class MathMLExchangeTests(unittest.TestCase):
    @staticmethod
    def wrapped(body, annotation=r'<annotation encoding="application/x-tex">\frac{x_1}{2}</annotation>'):
        return f'<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><semantics>{body}{annotation}</semantics></math>'

    def test_exchange_keeps_supplied_tex_separate_from_validated_presentation(self):
        expr = "<mfrac><msub><mi>x</mi><mn>1</mn></msub><mn>2</mn></mfrac>"
        annotated = self.wrapped(expr)
        expected = m.formula({"frac": [{"sub": ["x", 1]}, 2]})
        self.assertEqual(m.mathml_exchange(annotated), (expected, r"\frac{x_1}{2}"))
        self.assertEqual(m.mathml_exchange(expected), (expected, None))
        with self.assertRaises(ValueError):
            mathml_fence_html(annotated)

        # Source text can differ from the displayed expression: no inferred
        # semantic match and no annotation markup enters the display output.
        source = '<annotation encoding="application/x-tex"> a&amp;b &lt;tag&gt; </annotation>'
        self.assertEqual(m.mathml_exchange(self.wrapped(expr, source)), (expected, " a&b <tag> "))

    def test_exchange_rejects_unsupported_or_malformed_markup(self):
        token = "<mi>x</mi>"
        bad = (
            self.wrapped('<mi style="color:red">x</mi>'),
            self.wrapped('<mi xmlns="">x</mi>'),
            self.wrapped("<mfrac><mi>x</mi></mfrac>"),
            self.wrapped(token, '<annotation encoding="text/plain">x</annotation>'),
            self.wrapped(token, '<annotation encoding="application/x-tex"><mi>x</mi></annotation>'),
            self.wrapped(token, '<annotation encoding="application/x-tex"> </annotation>'),
            self.wrapped(token, '<annotation-xml encoding="application/x-tex">x</annotation-xml>'),
            self.wrapped(token, '<annotation encoding="application/x-tex">x</annotation>tail'),
            self.wrapped(token, '<annotation xmlns="" encoding="application/x-tex">x</annotation>'),
            self.wrapped(token + '<annotation encoding="application/x-tex">y</annotation>'),
            self.wrapped(token, ""),
            self.wrapped(token + "tail"),
            self.wrapped(token).replace("<semantics>", '<semantics id="foreign">'),
            self.wrapped(token).replace("</semantics>", "</semantics><mi>extra</mi>"),
            self.wrapped(token).replace("</math>", ""),
            "<!DOCTYPE math>" + self.wrapped(token),
            "<?xml version='1.0'?>" + self.wrapped(token),
        )
        for source in bad:
            with self.subTest(source=source), self.assertRaises(ValueError):
                m.mathml_exchange(source)

    def test_exchange_counts_wrappers_in_the_existing_limits(self):
        for valid, invalid in (
            ("<mrow>" + 252 * "<mi>x</mi>" + "</mrow>",
             "<mrow>" + 253 * "<mi>x</mi>" + "</mrow>"),
            ("<mrow>" * 22 + "<mi>x</mi>" + "</mrow>" * 22,
             "<mrow>" * 23 + "<mi>x</mi>" + "</mrow>" * 23),
        ):
            self.assertIsNotNone(m.mathml_exchange(self.wrapped(valid))[1])
            with self.assertRaisesRegex(ValueError, "structural limit"):
                m.mathml_exchange(self.wrapped(invalid))
        with self.assertRaisesRegex(ValueError, "oversized"):
            m.mathml_exchange(self.wrapped("<mi>x</mi>", '<annotation encoding="application/x-tex">'
                                          + "x" * 16384 + '</annotation>'))


class FormulaLineTests(unittest.TestCase):
    def test_line_matches_the_existing_formula_tree(self):
        cases = (
            ("v_T = sqrt(v_0^2 - 4*g*R)",
             {"row": [{"sub": ["v", "T"]}, {"op": "="},
                      {"sqrt": {"row": [{"subsup": ["v", 0, 2]}, {"op": "−"},
                                        {"row": [4, {"op": "×"}, "g", {"op": "×"}, "R"]}]}}]}),
            ('"H"_2"O"', {"row": [{"sub": [{"text": "H"}, 2]}, {"text": "O"}]}),
            ('"HCO"_3^-', {"subsup": [{"text": "HCO"}, 3, {"op": "−"}]}),
            ('500*~~"mg"~~/(250*~~"mg"~~)',
             {"frac": [{"row": [500, {"op": "×"}, {"strike": {"text": "mg"}}]},
                       {"row": [250, {"op": "×"}, {"strike": {"text": "mg"}}]}]}),
            ("x_1/2", {"frac": [{"sub": ["x", 1]}, 2]}),
            ("(a+b)/(c+d)", {"frac": [{"row": ["a", {"op": "+"}, "b"]},
                                      {"row": ["c", {"op": "+"}, "d"]}]}),
        )
        for line, spec in cases:
            with self.subTest(line=line):
                self.assertEqual(m.parse_formula_line(line), spec)
                self.assertEqual(m.formula_line(line), m.formula(spec))

    def test_line_keeps_italic_and_upright_apart(self):
        root = ET.fromstring(m.formula_line('"pH" = pK_a'))
        tags = [node.tag.rsplit("}", 1)[-1] for node in root.iter()]
        self.assertIn("mtext", tags)
        self.assertEqual(m.mathml_text(m.formula_line('"Na"^+')), "Na⁺")
        struck = m.formula_line('~~"mg"~~')
        self.assertIn('style="text-decoration:line-through"', struck)
        self.assertEqual(m.mathml_text(struck), "~~mg~~")

    def test_bad_lines_are_refused(self):
        for line in ("", "sqrt x", '"H', "x_", "x__2", "1..2", "x +", "~~", "~~mg", "~~~~"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                m.formula_line(line)


class FormulaInputTests(unittest.TestCase):
    def test_scalars_and_operations_match_native_constructors(self):
        cases = (
            ("α", m.math("α")),
            (12, m.math(12)),
            (-2.5, m.math(-2.5)),
            ({"frac": [{"sub": ["x", 1]}, 2]}, m.math(m.mfrac(m.msub("x", 1), 2))),
            ({"sup": ("x", 2)}, m.math(m.msup("x", 2))),
            ({"root": [8, 3]}, m.math(m.mroot(8, 3))),
            ({"under": [{"op": "∑"}, "i"]}, m.math(m.munder(m.mo("∑"), "i"))),
            ({"over": ["x", {"op": "¯"}]}, m.math(m.mover("x", m.mo("¯")))),
            ({"subsup": ["x", 1, 2]}, m.math(m.msubsup("x", 1, 2))),
            ({"underover": [{"op": "∑"}, 1, 3]}, m.math(m.munderover(m.mo("∑"), 1, 3))),
            ({"sqrt": {"row": ["x", {"op": "+"}, 1]}},
             m.math(m.msqrt(m.mrow("x", m.mo("+"), 1)))),
            ({"row": ("x", {"op": "="}, {"text": "入力値"})},
             m.math(m.mrow("x", m.mo("="), m.mtext("入力値")))),
            ({"text": 2.5}, m.math(m.mtext(2.5))),
        )
        for spec, expected in cases:
            with self.subTest(spec=spec):
                self.assertEqual(m.formula(spec), expected)
                self.assertEqual(m.mathml_fence_html(m.formula(spec)), expected)

    def test_matrix_preserves_cell_order_and_nested_expressions(self):
        rows = ((1, {"sub": ["x", 2]}), ({"frac": [3, 4]}, "α"))
        result = m.formula({"matrix": rows})
        self.assertEqual(result, m.math(m.matrix([
            [1, m.msub("x", 2)], [m.mfrac(3, 4), "α"],
        ])))
        ns = {"m": "http://www.w3.org/1998/Math/MathML"}
        root = ET.fromstring(result)
        self.assertEqual([
            ["".join(cell.itertext()) for cell in row]
            for row in root.findall("m:mtable/m:mtr", ns)
        ], [["1", "x2"], ["34", "α"]])
        self.assertEqual(m.formula({"matrix": [[1]]}), m.math(m.matrix([[1]])))

    def test_strings_are_escaped_text_and_operators_are_explicit(self):
        source = '<script onclick="bad()">x</script>&'
        result = m.formula({"row": [source, {"op": "<"}, {"text": source}]})
        self.assertNotIn("<script", result)
        self.assertNotIn("<mi onclick", result)
        root = ET.fromstring(result)
        self.assertEqual([child.text for child in root[0]], [source, "<", source])
        self.assertEqual([child.tag.rsplit("}", 1)[-1] for child in root[0]],
                         ["mi", "mo", "mtext"])

    def test_invalid_values_and_shapes_are_rejected(self):
        cases = (
            None, True, False, [], (), {}, object(), m.mi("x"), "", "  ",
            {"unknown": 1}, {"frac": [1, 2], "style": "display:none"},
            {1: "x"}, {("frac",): [1, 2]},
            {"row": []}, {"row": "x"}, {"sqrt": [1]},
            {"op": ["+"]}, {"text": {"row": ["x"]}},
            {"matrix": []}, {"matrix": [1]}, {"matrix": [[]]},
            {"matrix": [[1, 2], [3]]}, {"matrix": [[1], "x"]},
            {"matrix": [[True]]}, {"matrix": [[None]]},
        )
        for spec in cases:
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                m.formula(spec)
        for name, count in (("frac", 2), ("sub", 2), ("sup", 2), ("root", 2),
                            ("under", 2), ("over", 2), ("subsup", 3), ("underover", 3)):
            for arguments in ([1] * (count - 1), [1] * (count + 1), "x", None):
                with self.subTest(operation=name, arguments=arguments), self.assertRaises(ValueError):
                    m.formula({name: arguments})

    def test_boolean_null_and_nonfinite_tokens_are_rejected_at_every_entry(self):
        for value in (True, False, None, float("nan"), float("inf"), -float("inf")):
            for spec in (value, {"op": value}, {"text": value}, {"sqrt": value},
                         {"frac": [value, 2]}, {"matrix": [[value]]}):
                with self.subTest(spec=spec), self.assertRaises(ValueError):
                    m.formula(spec)

    def test_depth_boundary_includes_the_math_root_and_matrix_structure(self):
        spec = "x"
        for _ in range(23):
            spec = {"sqrt": spec}
        self.assertIn("<mi>x</mi>", m.formula(spec))
        with self.assertRaisesRegex(ValueError, "structural limit"):
            m.formula({"sqrt": spec})

        spec = {"matrix": [[1]]}
        for _ in range(20):
            spec = {"sqrt": spec}
        self.assertIn("<mtd><mn>1</mn></mtd>", m.formula(spec))
        with self.assertRaisesRegex(ValueError, "structural limit"):
            m.formula({"sqrt": spec})

    def test_node_boundary_counts_expanded_matrix_nodes(self):
        self.assertEqual(m.formula({"row": [1] * 254}).count("<mn>"), 254)
        with self.assertRaisesRegex(ValueError, "structural limit"):
            m.formula({"row": [1] * 255})

        cells = [1] * 126
        cells[0] = {"sqrt": 1}
        self.assertEqual(len(list(ET.fromstring(m.formula({"matrix": [cells]})).iter())), 256)
        cells[1] = {"sqrt": 1}
        with self.assertRaisesRegex(ValueError, "structural limit"):
            m.formula({"matrix": [cells]})
        with self.assertRaisesRegex(ValueError, "structural limit"):
            m.formula({"matrix": [[1] * 127]})

    def test_cycles_stop_with_the_structural_error(self):
        direct = {}
        direct["sqrt"] = direct
        children = []
        row = {"row": children}
        children.append(row)
        matrix_rows = [[]]
        matrix = {"matrix": matrix_rows}
        matrix_rows[0].append(matrix)
        for spec in (direct, row, matrix):
            with self.assertRaisesRegex(ValueError, "structural limit"):
                m.formula(spec)

    def test_output_size_and_xml_characters_use_the_existing_contract(self):
        overhead = len(m.formula({"text": "x"}).encode("utf-8")) - 1
        text = "x" * (16384 - overhead)
        self.assertEqual(len(m.formula({"text": text}).encode("utf-8")), 16384)
        for value in (text + "x", "あ" * 5462, "\x00", "\ud800"):
            with self.subTest(value=value[:20]), self.assertRaises(ValueError):
                m.formula({"text": value})


class NativeMathMLTests(unittest.TestCase):
    def test_native_mathml_subset_and_rejected_markup(self):
        xml = '<math><mfrac><msub><mi>x</mi><mn>1</mn></msub><mn>2</mn></mfrac><mo>&lt;</mo><mn>3</mn></math>'
        root = ET.fromstring(mathml_fence_html(xml))
        ns = "{http://www.w3.org/1998/Math/MathML}"
        self.assertEqual(root.tag, ns + "math")
        self.assertEqual(root.attrib, {"display": "block"})
        self.assertEqual(root.find(".//" + ns + "mo").text, "<")
        self.assertEqual(root.find(".//" + ns + "msub")[1].text, "1")
        for bad in (
            '<math><mi onclick="alert(1)">x</mi></math>',
            '<math><mtext style="color:red">mg</mtext></math>',
            '<math><mrow style="text-decoration:line-through"><mi>x</mi></mrow></math>',
            '<math><mi href="https://example.com">x</mi></math>',
            '<math><mtext><script>alert(1)</script></mtext></math>',
            '<math><annotation-xml><svg/></annotation-xml></math>',
            '<math><mrow xmlns="https://example.com"><mi>x</mi></mrow></math>',
            '<math><mfrac><mn>1</mn></mfrac></math>',
            '<math><mi>x</mi>unexpected</math>',
            '<!DOCTYPE math [<!ENTITY x "bad">]><math><mi>&x;</mi></math>',
            '<?xml version="1.0"?><math><mi>x</mi></math>',
            '<math>' + '<mrow>' * 25 + '<mi>x</mi>' + '</mrow>' * 25 + '</math>',
            '<math>' + '<mi>x</mi>' * 257 + '</math>',
            '<math><mtext>' + 'x' * 16384 + '</mtext></math>',
        ):
            with self.subTest(source=bad[:100]), self.assertRaises(ValueError):
                mathml_fence_html(bad)

    def test_mathml_functions_wrap_values_and_reuse_fence_contract(self):
        formula = m.math(m.msub("β", 1), m.mo("="), "E", m.mo("−"), "V", m.mo("+"), "C")
        expected = mathml_fence_html(
            '<math><msub><mi>β</mi><mn>1</mn></msub><mo>=</mo><mi>E</mi>'
            '<mo>−</mo><mi>V</mi><mo>+</mo><mi>C</mi></math>')
        self.assertEqual(formula, expected)
        self.assertEqual(mathml_fence_html(formula), formula)
        self.assertEqual(m.math(m.mfrac(1, 2)), mathml_fence_html(
            '<math><mfrac><mn>1</mn><mn>2</mn></mfrac></math>'))
        ns = "{http://www.w3.org/1998/Math/MathML}"
        built = m.math(
            m.mi("x"), m.mn(2), m.mo("<"), m.mtext("<script>bad</script>&"),
            m.mrow("a", m.mo("+"), 2), m.msqrt(4), m.mroot(8, 3),
            m.msup("x", 2), m.msubsup("x", 1, 2),
            m.munder(m.mo("∑"), "i"), m.mover("x", m.mo("¯")),
            m.munderover(m.mo("∑"), 1, 3),
            m.matrix([[1, 0], ["α", m.mfrac(3, 4)]]),
        )
        root = ET.fromstring(built)
        self.assertEqual([n.tag.removeprefix(ns) for n in root],
            ["mi", "mn", "mo", "mtext", "mrow", "msqrt", "mroot", "msup",
             "msubsup", "munder", "mover", "munderover", "mtable"])
        self.assertEqual(root[2].text, "<")
        self.assertEqual(root[3].text, "<script>bad</script>&")
        self.assertNotIn("<script>", built)
        self.assertEqual([[list(cell.itertext()) for cell in row] for row in root[-1]],
                         [[["1"], ["0"]], [["α"], ["3", "4"]]])
        self.assertEqual(m.math(m.mtable(m.mtr(m.mtd(1)))), mathml_fence_html(
            '<math><mtable><mtr><mtd><mn>1</mn></mtd></mtr></mtable></math>'))

    def test_mathml_functions_reject_invalid_constructed_values(self):
        for value in (None, True, [], object(), "", "  "):
            with self.subTest(value=value), self.assertRaises(ValueError):
                m.math(value)
        for rows in ([], [1], [[]], [[1, 2], [3]], [[1]] * 256):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                m.matrix(rows)
        cyclic = ET.Element("mrow")
        cyclic.append(cyclic)
        for bad in (
            m.mrow(), m.mtr(m.mtd(1)), m.mtable(m.mn(1)), ET.Element("script"),
            ET.Element("mi", {"onclick": "bad()"}), cyclic, m.mtext("\x00"),
            m.mtext("\ud800"), m.mtext("x" * 16384),
        ):
            with self.assertRaises(ValueError):
                m.math(bad)
        with self.assertRaises(ValueError):
            m.math(*(m.mn(1) for _ in range(256)))

    def test_native_mathml_matrix_preserves_cells_and_rejects_invalid_structure(self):
        xml = ('<math><mo>(</mo><mtable><mtr><mtd><mn>1</mn></mtd>'
               '<mtd><mn>2</mn></mtd></mtr><mtr><mtd><mi>α</mi></mtd>'
               '<mtd><mfrac><mn>3</mn><mn>4</mn></mfrac></mtd></mtr>'
               '</mtable><mo>)</mo></math>')
        ns = "{http://www.w3.org/1998/Math/MathML}"
        root = ET.fromstring(mathml_fence_html(xml))
        rows = root.findall("./" + ns + "mtable/" + ns + "mtr")
        self.assertEqual([[list(cell.itertext()) for cell in row] for row in rows],
                         [[["1"], ["2"]], [["α"], ["3", "4"]]])
        self.assertTrue(all(row.tag == ns + "mtr" for row in rows))
        for bad in (
            '<math><mtr><mtd><mn>1</mn></mtd></mtr></math>',
            '<math><mtd><mn>1</mn></mtd></math>',
            '<math><mtable><mn>1</mn></mtable></math>',
            '<math><mtable><mtr><mn>1</mn></mtr></mtable></math>',
            '<math><mtable><mtr><mtd onclick="bad()"><mn>1</mn></mtd></mtr></mtable></math>',
            '<math><mtable><mtr><mtd><script>bad()</script></mtd></mtr></mtable></math>',
        ):
            with self.subTest(source=bad), self.assertRaises(ValueError):
                mathml_fence_html(bad)


class FormulaCliTests(unittest.TestCase):
    def run_formula(self, source, *args, stdin=None):
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        return subprocess.run(
            [sys.executable, "-S", str(root / "ironmate.py"), "xml",
             "mathml", str(source), *map(str, args)],
            input=stdin, capture_output=True, timeout=15,
        )

    def test_tag_free_formula_via_stdin_and_file(self):
        import json
        from pathlib import Path
        from tempfile import TemporaryDirectory

        spec = {"row": [{"frac": [{"sub": ["x", 1]}, 2]},
                        {"op": "<"}, {"matrix": [[1, 2], [3, 4]]},
                        {"text": "<& 日本語"}]}
        raw = json.dumps(spec, ensure_ascii=False).encode("utf-8")
        expected = (m.formula(spec) + "\n").encode("utf-8")
        result = self.run_formula("-", stdin=raw)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, expected)
        self.assertEqual(mathml_fence_html(result.stdout.decode()), m.formula(spec))
        with TemporaryDirectory() as folder:
            source = Path(folder) / "formula.json"
            output = Path(folder) / "formula.xml"
            source.write_bytes(raw)
            result = self.run_formula(source, "-o", output)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(output.read_bytes(), expected)
            self.assertEqual(self.run_formula(source, "-o", output).returncode, 2)
            self.assertEqual(output.read_bytes(), expected)

    def test_invalid_formula_input_fails_without_output(self):
        cases = (b'{"frac":[1]}', b'{"frac":[1,2],"frac":[3,4]}',
                 b'{"sqrt":NaN}', b'{"matrix":[[1],[2,3]]}',
                 b'{"text":"\\u0000"}', b'{"text":"\\ud800"}',
                 b'[' * 2000 + b']' * 2000,
                 b' ' * (64 * 1024 + 1), b'<math><mi>x</mi></math>')
        for raw in cases:
            with self.subTest(raw=raw[:80]):
                result = self.run_formula("-", "--json", stdin=raw)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
        self.assertEqual(
            self.run_formula("input.zip", "--part", "x.xml").returncode, 2)


class FormulaLineGroupingTests(unittest.TestCase):
    def test_parentheses_stay_where_they_carry_the_meaning(self):
        # The layout groups a numerator, a denominator, a script and a radicand; anywhere else the reader needs the parentheses.
        for line, text in (("(a+b)c", "(a + b)c"), ("2(x+1)", "2(x + 1)"), ("-(a+b)", "− (a + b)"), ("f(x) = x^2", "f(x) = x²"),
                           ("(a+b)^2", "(a + b)²"), ("(a+b)(c+d)", "(a + b)(c + d)"), ("(a+b)/c", "(a + b)/c"),
                           ("a/(b+c)", "a/(b + c)"), ("x^(n+1)", "xⁿ⁺¹"), ("x_(i+1)", "xᵢ₊₁"), ("sqrt(a+b)", "√(a + b)")):
            with self.subTest(line=line):
                self.assertEqual(m.mathml_text(m.formula_line(line)), text)
        drawn = m.formula_line("2(x+1)")
        self.assertIn("<mo>(</mo>", drawn)
        self.assertNotIn("<mo>(</mo>", m.formula_line("a/(b+c)"))
        self.assertNotIn("<mo>(</mo>", m.formula_line("x^(n+1)"))
        self.assertEqual(m.parse_formula_line("(a+b)/(c+d)"), {"frac": [{"row": ["a", {"op": "+"}, "b"]}, {"row": ["c", {"op": "+"}, "d"]}]})

    def test_signed_scripts_keep_sign_and_operand_together(self):
        for line, number, sign in (("2^-3", "3", "−"), ("2^−3", "3", "−"),
                                   ("2^+3", "3", "+"), ("2^-.5", "0.5", "−")):
            with self.subTest(line=line):
                root = ET.fromstring(m.formula_line(line))
                sup, = list(root)
                self.assertTrue(sup.tag.endswith("msup"))
                base, exponent = sup
                self.assertEqual(base.text, "2")
                self.assertTrue(exponent.tag.endswith("mrow"))
                self.assertEqual([node.text for node in exponent], [sign, number])
        self.assertEqual(m.formula_line("2^-3"), m.formula_line("2^(-3)"))
        self.assertIn("<mo>−</mo><mrow><mo>(</mo>", m.formula_line("2^-(2+1)"))
        self.assertEqual(m.parse_formula_line('"HCO"_3^-'), {"subsup": [{"text": "HCO"}, 3, {"op": "−"}]})
        self.assertEqual(m.parse_formula_line('"Na"^+'), {"sup": [{"text": "Na"}, {"op": "+"}]})
        # A space following a charge preserves the existing juxtaposition grammar.
        self.assertEqual(m.parse_formula_line('"Na"^+ 2'), {"row": [{"sup": [{"text": "Na"}, {"op": "+"}]}, 2]})

    def test_a_script_holds_all_of_its_own_operand(self):
        """e^-x, x⁻², T1/T2: what is written together is drawn together."""
        read = lambda source: m.mathml_text(m.formula_line(source))
        for source, same in (("e^-x", "e^(-x)"), ("x_-n", "x_(-n)"), ("x^+n", "x⁺ⁿ"), ("e^-k*t", "e^(-k)*t"), ("e^-√2", "e^(-sqrt(2))"),
                             ("x⁻²", "x^-2"), ("10⁻³", "10^-3"), ("x²⁺ⁿ", "x^(2+n)"), ("H₂O", "H_2 O"),
                             ("x**-2", "x^-2"), ("2^sin(x)", "2^(sin(x))"), ("((a+b))*c", "(a+b)*c")):
            with self.subTest(source=source):
                self.assertEqual(m.formula_line(source), m.formula_line(same))
        for source, shown in (("Na^+Cl^-", "Na⁺Cl⁻"), ("NH_4^+Cl^-", "NH₄⁺Cl⁻"), ('"Na"^+"Cl"^-', "Na⁺Cl⁻"), ("SO₄²⁻", "SO₄²⁻"), ("H^+ + e^-", "H⁺ + e⁻"),
                              ("T1/T2", "T1/T2"), ("a/x2y", "a/x2y"), ("log10(x)/2", "log10(x)/2"), ("x2^3", "(x2)³"),
                              ("1.50+0.00001", "1.50 + 0.00001"), ("1,000/2", "(1,000)/2"), ("f(1,2)", "f(1,2)"),
                              ("1.5e-3*x", "1.5 × 10⁻³ × x"), ("1/1.5×10^3", "1/(1.5 × 10³)"), ("1/1.5*10^3", "1/(1.5) × 10³"), ("2e3^2", "(2 × 10³)²"),
                              ("a÷(b/c)", "a ÷ (b/c)"), ("-½k*x", "− ½k × x"), ("2½×10^3", "2½ × 10³"), ("1/2½", "1/(2½)"), ("4^½", "4^½"), ("½²", "½²"),
                              ("√2¼", "√2¼"), ("1,000½/2", "(1,000½)/2"), ("ln(2)/T½", "ln(2)/T½"), ("(a+b)/½", "(a + b)/½"),
                              ("6/¹²/₉₇", "6/(¹²/₉₇)"), ("a+2¹/₇*b", "a + 2¹/₇ × b"), ("4^¹/₂", "4^(¹/₂)"), ("¹/₇²", "(¹/₇)²"), ("¹²⁄₈×10^3", "¹²⁄₈ × 10³"), ("⅟₇", "⅟₇"), ("1⁄12", "1/12")):
            with self.subTest(source=source):
                self.assertEqual(read(source), shown)
        # ½ and 2½ are one number as written; what could be read two ways, or not at all, is refused
        self.assertEqual(m.parse_formula_line("2½/3"), {"frac": [{"number": "2½"}, 3]})
        self.assertEqual(m.parse_formula_line('½ "kg"', {"kg"}.__contains__), {"row": [{"number": "½"}, {"unit": "kg"}]})
        for refused in ("2^3^2", "x²³^2", "1.2.3", "2^--3", "2 ½", "½2", "½½", "½.5", "½,000", "½e3", "2.5½", "(2)½", "10²½", "⅟2",
                        "2 ¹/₇", "10²¹/₇", "x²¹/₇", "(2)¹/₇", "2⁻¹/₇", "2.5¹/₇", "¹/₇2", "¹/₇.5", "¹/₇½", "½¹/₇", "½²/₇", "¹/₇e3", "₇", "m¹/₂", "2¹/₀"):
            with self.subTest(refused=refused), self.assertRaises(ValueError):
                m.formula_line(refused)

        # ¹/₇ to ⁹⁹/₉₉ are one number each; a whole number joins a proper fraction only (2¹/₇, never 2¹ over 7)
        small = str.maketrans("0123456789", "⁰¹²³⁴⁵⁶⁷⁸⁹"), str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
        for above in range(1, 100):
            for below in range(1, 100):
                written = f"{str(above).translate(small[0])}/{str(below).translate(small[1])}"
                self.assertEqual(m.parse_formula_line(written), {"number": written})
                if above < below:
                    self.assertEqual(m.parse_formula_line("2" + written), {"number": "2" + written})
                else:
                    self.assertRaises(ValueError, m.parse_formula_line, "2" + written)

    def test_a_number_and_the_unit_beside_it_are_one_operand(self):
        units = {"s", "m", "kg", "J", "mol", "K"}.__contains__
        read = lambda source: m.mathml_text(m.formula_line(source, units))
        for source, shown in (('10/2 "s"', "10/(2s)"), ('10 "m"/2 "s"', "10m/(2s)"), ('1/5 "J"/("mol"*"K")', "1/(5J/(mol × K))"), ('6 "m"^2/3', "6m²/3")):
            with self.subTest(source=source):
                self.assertEqual(read(source), shown)
        self.assertEqual(m.parse_formula_line('5 "kg"/"m"^3', units), {"row": [5, {"frac": [{"unit": "kg"}, {"sup": [{"unit": "m"}, 3]}]}]})

    def test_random_arithmetic_is_drawn_with_the_structure_it_computes_with(self):
        """🎲 Python's own reading is the oracle: the drawing, put back on one line, has the same value."""
        rng = random.Random(20261227)
        small = str.maketrans("0123456789-", "⁰¹²³⁴⁵⁶⁷⁸⁹⁻")

        def number():
            return rng.choice((str(rng.randint(1, 9)), f"{rng.randint(1, 9)}.{rng.randint(10, 99)}", f"{rng.randint(1, 9)}e{rng.randint(-3, 3)}",
                               f"{rng.randint(1, 9)}×10^{rng.randint(-3, 3)}", f"2.5×10{str(rng.randint(-3, 3)).translate(small)}", f"1,{rng.randint(0, 999):03d}", rng.choice(("", "2", "1,234")) + rng.choice(("¼", "½", "¾", "¹/₇", "¹²/₉₇", "⅟₁₂"))))

        def expression(depth):
            if not depth or rng.random() < .15:
                return number()
            one, kind = expression(depth - 1), rng.random()
            if kind < .55:
                return one + rng.choice("* / + - × ÷ · −".split()) + expression(depth - 1)
            if kind < .65:
                return rng.choice(("(%s)", "-%s")) % one
            power = rng.randint(-3, 3)
            return rng.choice((f"({one})", str(rng.randint(2, 9)))) + rng.choice(
                (f"^{power}", f"^({power})", f"**{power}", str(power).translate(small), f"^({power + 2}-2)", f"^-({abs(power)}/1)"))

        kept = []

        def keep(found):   # 2¹/₇ stands as a number of its own until the line is computed
            above, below = (int(normalize("NFKC", part or "1")) for part in found.groups()[1:])
            kept.append(int((found[1] or "0").replace(",", "")) + Fraction(above, below))
            return str(10 ** 6 + len(kept) - 1)

        def known(text):
            number, _, power = text.partition("e")
            return (kept[int(number) - 10 ** 6] if number.isdigit() and int(number) >= 10 ** 6 else Fraction(number)) * Fraction(10) ** int(power or 0)

        def value(line):
            line = re.sub("([\\d,]*)(?:([⁰¹²³⁴-⁹]+)/|⅟)([₀-₉]+)", keep, line)
            line = re.sub("([\\d,]*)([¼½¾])", lambda found: (found[1] or "0") + {"¼": ".25", "½": ".5", "¾": ".75"}[found[2]], line)
            line = re.sub("[⁰¹²³⁴-⁹⁻]+", lambda run: "**(" + "".join(m._LineParser("").small[c][1] for c in run[0]) + ")", line)
            line = re.sub(r"(\d(?:[\d,]*\d)?(?:\.\d+)?) ?× ?10(?:\^|\*\*)(?:\((-?\d+)\)|(-?\d+))", r"\1e\2\3", line).replace("^", "**")
            line = re.sub(r"\d[\d,]*(?:\.\d+)?(?:e-?\d+)?", lambda found: f"F('{found[0].replace(',', '')}')", line)
            try:
                return eval(line.translate(str.maketrans("×·÷−", "**/-")).replace(" ", ""), {"F": known})
            except ZeroDivisionError:
                return "÷0"

        for _ in range(3000):
            kept.clear()
            source = expression(rng.randint(1, 4))
            drawn = m.mathml_text(m.formula_line(source))
            self.assertEqual(value(source), value(drawn), (source, drawn))

    def test_root_sign_and_more_relations(self):
        self.assertEqual(m.parse_formula_line("T = 2π√(m/k)"), m.parse_formula_line("T = 2π sqrt(m/k)"))
        self.assertEqual(m.parse_formula_line("√2"), {"sqrt": 2})
        for line, text in (("x ≈ 3.14", "x ≈ 3.14"), ("a ≡ b", "a ≡ b"), ("F ∝ m", "F ∝ m")):
            with self.subTest(line=line):
                self.assertEqual(m.mathml_text(m.formula_line(line)), text)

    def test_inline_formula_reads_habitual_tex_as_the_same_line(self):
        inline = m.formula_inline("m")
        self.assertEqual(inline, '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>m</mi></math>')   # no display="block": it sits in a sentence
        self.assertEqual(m.mathml_fence_html(inline), m.formula_line("m"))       # still inside the validated subset
        for tex, line in ((r"N = -\frac{1}{2}kx", "N = -(1)/(2)kx"), (r"T = 2\pi\sqrt{\frac{m}{k}}", "T = 2π sqrt(m/k)"),
                          (r"v_{sep} = gT/2", "v_sep = gT/2"), (r"x^{n+1}", "x^(n+1)"), (r"a \le b", "a <= b"),
                          (r"\left(a+b\right)^2", "(a+b)^2"), (r"10\,\mathrm{kg}", '10 "kg"'), (r"\rho g h", "ρ g h")):
            with self.subTest(tex=tex):
                self.assertEqual(m.formula_inline(tex), m.formula_inline(line))
                self.assertEqual(m.mathml_text(m.formula_inline(tex)), m.mathml_text(m.formula_line(line)))
        for refused in (r"\begin{x}", r"\partial f", "$5", "", r"\frac{1}{2", 3):
            with self.subTest(refused=refused), self.assertRaises(ValueError):
                m.formula_inline(refused)


class SingleItemParenthesesTests(unittest.TestCase):
    """🧹 Parentheses that say nothing are not drawn; the ones that group or apply stay."""

    def test_one_item_and_whole_sides_are_bare_and_grouping_stays(self):
        read = lambda source: m.mathml_text(m.formula_line(source))
        for source, shown in (('(10*("m"/"s"))=(100*("m"))/(10*("s"))', "10 × m/s = (100 × m)/(10 × s)"),
                              ("(a+b)=c", "a + b = c"), ("a+(b)", "a + b"), ('2*("m")', "2 × m"),
                              ("2*(a+b)", "2 × (a + b)"), ("2*(-3)", "2 × ( − 3)"), ("a-(b+c)", "a − (b + c)"),
                              ("a*(b*c)", "a × (b × c)"), ("f(x)", "f(x)"), ("K(k)", "K(k)"), ("(a+b)c", "(a + b)c"),
                              ("(x)^2", "(x)²")):
            with self.subTest(source=source):
                self.assertEqual(read(source), shown)

    def test_a_name_and_its_argument_are_one_operand(self):
        """ln(2)/T is ln(2) over T: what is applied is read before the /, * or ^ beside it."""
        read = lambda source: m.mathml_text(m.formula_line(source))
        names = [*sorted(m._notation()[4]), "f", "C_0", "log_10", "Δ", '"MSD"']
        for name in names:
            applied, alone = f"{name}(x)", m.parse_formula_line(f"{name}(x)")
            for source, spec in ((f"{applied}/T", {"frac": [alone, "T"]}), (f"1/{applied}", {"frac": [1, alone]}),
                                 (f"{applied}/{applied}", {"frac": [alone, alone]}), (f"-{applied}/T", {"frac": [{"row": [{"op": "−"}, alone]}, "T"]}),
                                 (f"{applied}*T", {"row": [alone, {"op": "×"}, "T"]}), (f"a·{applied}", {"row": ["a", {"op": "·"}, alone]}),
                                 (f"x^({applied}/T)", {"sup": ["x", {"frac": [alone, "T"]}]}), (f"({applied})/T", {"frac": [alone, "T"]})):
                with self.subTest(source=source):
                    self.assertEqual(m.parse_formula_line(source), spec)
        for source, shown in (("k = ln(2)/T", "k = ln(2)/T"), ("t = ln(a/b)/(a-b)", "t = ln(a/b)/(a − b)"), ("ln(a)/ln(b)", "ln(a)/ln(b)"),
                              ("sin(x)^2/2", "(sin(x)²)/2"), ("e^(-ln(2)*t/T)", "e^((−ln(2)×t)/T)"), ("sin(x)/x*2", "sin(x)/x × 2"),
                              ("2sin(x)/x", "2sin(x)/x"), ("ln (2)/T", "ln(2)/T"), ("1/a (b)", "(1/a)(b)"), ("(1)/(2)(a)", "(1/2)(a)")):
            with self.subTest(source=source):
                self.assertEqual(read(source), shown)
        self.assertEqual(m.formula_inline(r"\ln(2)/T"), m.formula_inline(r"\frac{\ln(2)}{T}"))
        self.assertEqual(m.formula_inline(r"\ln\left(2\right)/T"), m.formula_inline("ln(2)/T"))
        self.assertEqual(m.parse_formula_line("1/a (b)"), {"row": [{"frac": [1, "a"]}, {"row": [{"op": "("}, "b", {"op": ")"}]}]})   # a space keeps a plain name apart
        marked = m.parse_formula_line('5*"kg"(x)', {"kg"}.__contains__)
        self.assertEqual(marked["row"][0], {"row": [5, {"op": "×"}, {"unit": "kg"}]})   # a unit is not a name

    def test_a_product_over_one_of_its_factors_is_a_plain_row_over_that_factor(self):
        # The shape a consumer matches to cancel a unit: no parenthesis rows inside the numerator.
        self.assertEqual(m.parse_formula_line('(3*("m"))/("m")'),
                         {"frac": [{"row": [3, {"op": "×"}, {"text": "m"}]}, {"text": "m"}]})


class NotationTableTests(unittest.TestCase):
    """📖 The written forms are TaxOntOy's table, pinned beside the module; nothing of it is repeated here."""

    def test_a_quoted_unit_after_its_quantity_is_marked_and_nothing_else_moves(self):
        units = {"mg", "mL", "L", "h", "V", "F", "t", "min", "mg/dL", "錠", "K", "m", "人", "m²"}.__contains__
        for line, marked in (
                ('500*~~"mg"~~/(250*~~"mg"~~/"錠") = 2*"錠"', ["mg", "mg", "錠", "錠"]),
                ('"U"*~~"mg/dL"~~*"V"*"mL"/("P"*~~"mg/dL"~~*"t"*"min")', ["mg/dL", "mL", "mg/dL", "min"]),   # V and t are quantities
                ('V_d*~~"L"~~*C*"mg"/~~"L"~~/"F"', ["L", "mg", "L"]), ('"面積"*"m²"/("人数"*"人")', ["m²", "人"]),
                ('5 "m"^2 + 1/"h"', ["m", "h"]), ('"K"^+ + 2*"Na"', []), ('"V" = "体重"*"係数"', [])):
            plain, shown = m.formula_line(line), m.formula_line(line, units)
            root = ET.fromstring(shown)
            self.assertEqual([node.text for node in root.iter() if node.get("class") == "md-unit"], marked, line)
            self.assertEqual(shown.replace(' class="md-unit"', ""), plain)
            self.assertEqual(mathml_fence_html(shown), shown)   # its own output passes the same check
            self.assertEqual(m.mathml_text(shown), m.mathml_text(plain))
            painted = m.mathml_text(shown, lambda unit: f"<{unit}>")
            self.assertEqual(painted.replace("<", "").replace(">", ""), m.mathml_text(plain))
            self.assertEqual(painted.count("<"), len(marked))
        self.assertIn('class="md-unit"', m.formula_inline(r"9.8\,\mathrm{m}", units))
        self.assertEqual(m.formula({"row": [5, {"unit": "kg"}]}).count('<mtext class="md-unit">kg</mtext>'), 1)
        for bad in ('<math><mi class="md-unit">x</mi></math>', '<math><mtext class="other">x</mtext></math>'):
            with self.assertRaises(ValueError):
                mathml_fence_html(bad)

    def test_names_functions_and_accents_come_from_the_pinned_table(self):
        read = lambda source: m.mathml_text(m.formula_inline(source))
        self.assertEqual(read(r"\alpha = \arctan(a/g)"), "α = arctan(a/g)")
        self.assertEqual(read(r"\theta(t) = \alpha + 2\arcsin(\tanh(\omega_{\text{eff}} t))"), "θ(t) = α + 2arcsin(tanh(ω_(eff)t))")
        self.assertEqual(read(r"\ddot{\theta} = a/l"), "θ\u0308 = a/l")
        self.assertEqual(read(r"\theta=0, \dot{\theta}=0"), "θ = 0,θ\u0307 = 0")
        self.assertIn("<mi>θ\u0307</mi>", m.formula_inline(r"\dot{\theta}"))
        with self.assertRaises(ValueError):                    # an accent needs its one letter; an unknown word stays unread
            m.formula_inline(r"\dot{ab}")
        with self.assertRaises(ValueError):
            m.formula_inline(r"\unknownword")

    def test_raised_and_lowered_characters_come_from_the_pinned_table(self):
        read = lambda source: m.mathml_text(m.formula_inline(source))
        self.assertEqual((read("kg/m^3"), read("v_0^2"), read("e^x"), read("x_n")), ("kg/m³", "v₀²", "eˣ", "xₙ"))
        self.assertEqual(read("x^y"), "x^y")                   # no raised y in the table: the caret stays

    def test_the_pinned_table_is_the_one_in_the_lock_and_is_read_once(self):
        import hashlib, json
        from pathlib import Path
        root = Path(m.__file__).resolve().parents[1]
        entry = next(item for item in json.loads((root / "vendor.lock.json").read_text(encoding="utf-8"))["files"]
                     if item["destination"] == "ironlib/math-notation.toon")
        self.assertEqual((entry["repository"], entry["source"]), ("myon-bioinformatics/TaxOntOy", "taxolib/math-notation.toon"))
        self.assertEqual(hashlib.sha256((root / entry["destination"]).read_bytes()).hexdigest(), entry["sha256"])
        self.assertIs(m._notation(), m._notation())
        self.assertFalse(any(hasattr(m, name) for name in ("_TEX_WORDS", "_SUPERSCRIPT", "_SUBSCRIPT")))

