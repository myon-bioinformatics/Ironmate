"""🖥️ The same validated MathML read as one line of terminal text."""
import unittest

from ironlib.mathml import formula, mathml_text


class MathMLTextTests(unittest.TestCase):
    def test_formula_data_reads_as_plain_text(self):
        cases = [
            ({"frac": [{"sub": ["x", 1]}, 2]}, "x₁/2"),
            ({"row": ["E", {"op": "="}, "m", {"sup": ["c", 2]}]}, "E = mc²"),
            ({"sqrt": {"row": ["a", {"op": "+"}, "b"]}}, "√(a + b)"),
            ({"root": ["x", 3]}, "³√x"),
            ({"sup": ["e", {"row": ["i", {"op": "π"}]}]}, "e^(iπ)"),
            ({"underover": [{"op": "∑"}, {"row": ["i", {"op": "="}, 1]}, "n"]}, "∑ᵢ₌₁ⁿ"),
            ({"sub": ["x", "max"]}, "x_(max)"),
            ({"matrix": [[1, 2], [3, {"frac": ["a", "b"]}]]}, "[1 2; 3 a/b]"),
            ({"row": [{"text": "速さ"}, {"op": "="}, {"frac": ["d", "t"]}]}, "速さ = d/t"),
        ]
        for spec, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(mathml_text(formula(spec)), expected)

    def test_scripts_preserve_the_whole_base(self):
        cases = [
            ({"sup": [{"row": ["a", {"op": "+"}, "b"]}, 2]}, "(a + b)²"),
            ({"sup": [{"frac": ["a", "b"]}, 2]}, "(a/b)²"),
            ({"sup": [{"sup": ["x", 2]}, 3]}, "(x²)³"),
            ({"sub": [{"row": ["a", {"op": "+"}, "b"]}, 1]}, "(a + b)₁"),
            ({"subsup": [{"row": ["a", "b"]}, 1, 2]}, "(ab)₁²"),
            ({"sup": [-2, 2]}, "(-2)²"),
            ({"sup": [{"row": ["x"]}, 2]}, "x²"),
            ({"sup": [{"sqrt": "x"}, 2]}, "(√x)²"),
        ]
        for spec, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(mathml_text(formula(spec)), expected)
        # A row with multiple tokens differs from a single identifier even
        # if their unscripted terminal spellings coincide.
        self.assertEqual(mathml_text(formula({"sup": ["ab", 2]})), "ab²")
        self.assertEqual(mathml_text(formula({"sup": [{"row": ["a", "b"]}, 2]})), "(ab)²")

    def test_roots_preserve_the_whole_radicand(self):
        cases = [
            ({"sqrt": {"row": ["a", "b"]}}, "√(ab)"),
            ({"sqrt": {"sup": ["x", 2]}}, "√(x²)"),
            ({"root": [{"row": ["a", "b"]}, 3]}, "³√(ab)"),
            ({"root": [{"sup": ["x", 2]}, 3]}, "³√(x²)"),
            ({"sqrt": "ab"}, "√ab"),
            ({"sqrt": {"row": ["x"]}}, "√x"),
            ({"sup": [{"sqrt": "x"}, 2]}, "(√x)²"),
        ]
        for spec, expected in cases:
            with self.subTest(spec=spec):
                self.assertEqual(mathml_text(formula(spec)), expected)
        # Native MathML permits an implicit row inside msqrt.
        for xmlns in ("", ' xmlns="http://www.w3.org/1998/Math/MathML"'):
            with self.subTest(xmlns=xmlns):
                source = f"<math{xmlns}><msqrt><mi>a</mi><mi>b</mi></msqrt></math>"
                self.assertEqual(mathml_text(source), "√(ab)")
        for source in ("<math><msqrt/></math>",
                       "<math><mroot><mi>x</mi></mroot></math>",
                       "<math><msqrt><script/></msqrt></math>"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                mathml_text(source)

    def test_the_fence_contract_is_checked_first(self):
        for bad in ("<math><script/></math>", "<!DOCTYPE math><math/>", "<svg/>", 3):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mathml_text(bad)


if __name__ == "__main__":
    unittest.main()
