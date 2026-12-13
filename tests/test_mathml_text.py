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

    def test_the_fence_contract_is_checked_first(self):
        for bad in ("<math><script/></math>", "<!DOCTYPE math><math/>", "<svg/>", 3):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                mathml_text(bad)


if __name__ == "__main__":
    unittest.main()
