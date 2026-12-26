"""Strict JSON boundary checks, executable without optional test dependencies."""
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path

from ironlib.json_structure import iter_jsonl, parse_json, parse_json_or_toon

ROOT = Path(__file__).resolve().parents[1]


class StrictJsonContractTests(unittest.TestCase):
    def test_duplicate_key_diagnostic_is_utf8(self):
        for source, message in (
            (r'{"rows":[{"id":1,"\u0069d":2}]}', "duplicate JSON key: id"),
            ('{"日本語":1,"日本語":2}', "duplicate JSON key: 日本語"),
            (r'{"\ud83c\udf0f":1,"🌏":2}', "duplicate JSON key: 🌏"),
            (r'{"\ud800":1,"\ud800":2}', "unpaired surrogate in JSON string"),
            (r'{"rows":[{"\udcff":1,"\udcff":2}]}', "unpaired surrogate in JSON string"),
        ):
            for text in (source, source.encode("utf-8")):
                for exact in (False, True):
                    with self.subTest(source=source, input_type=type(text), exact=exact):
                        with self.assertRaises(ValueError) as caught:
                            parse_json(text, preserve_numbers=exact)
                        self.assertEqual(str(caught.exception), message)
                        self.assertEqual(str(caught.exception).encode("utf-8"), message.encode("utf-8"))
        self.assertEqual(parse_json('{"x":1,"child":{"x":2},"rows":[{"x":3}]}'),
                         {"x": 1, "child": {"x": 2}, "rows": [{"x": 3}]})
        with self.assertRaisesRegex(ValueError, "^JSONL line 2: unpaired surrogate in JSON string$"):
            list(iter_jsonl([b"null\n", br'{"\ud800":1,"\ud800":2}']))

    def test_strict_json_bom_and_number_syntax(self):
        # A BOM is not accepted by the strict JSON entry point; only the mixed
        # reader strips a leading BOM. A BOM inside a string is ordinary text.
        for source in ('\ufeff{"x":1}', b'\xef\xbb\xbf{"x":1}'):
            with self.subTest(source=source):
                with self.assertRaises(json.JSONDecodeError):
                    parse_json(source)
                self.assertEqual(parse_json_or_toon(source), {"x": 1})
        self.assertEqual(parse_json('"\ufeff"'), "\ufeff")
        for source in (' \ufeff{}', '01', '+1', '.1', '1.', '1e', '1e+', '[1,]', '{}{}'):
            for exact in (False, True):
                with self.subTest(source=source, exact=exact):
                    with self.assertRaises(json.JSONDecodeError):
                        parse_json(source, preserve_numbers=exact)
        source = '[-0,-0.0,1.2500e+02,9007199254740993,1e-999]'
        native = parse_json(source)
        self.assertEqual(native, [0, -0.0, 125.0, 9007199254740993, 0.0])
        self.assertEqual(math.copysign(1, native[1]), -1)
        self.assertEqual(parse_json(source, preserve_numbers=True),
                         [(v,) for v in ("-0", "-0.0", "1.2500e+02", "9007199254740993", "1e-999")])
        for token in ("NaN", "Infinity", "-Infinity"):
            for exact in (False, True):
                with self.subTest(token=token, exact=exact):
                    with self.assertRaisesRegex(ValueError, "^non-finite JSON number: " + token + "$"):
                        parse_json(token, preserve_numbers=exact)
        for token in ("1e999", "-1e999"):
            with self.assertRaisesRegex(ValueError, "^non-finite JSON number: " + token + "$"):
                parse_json(token)
            self.assertEqual(parse_json(token, preserve_numbers=True), (token,))

    def test_cli_strict_json_error_contract(self):
        for source, diagnostic in (
            (br'{"x":1,"x":2}', "duplicate JSON key: x"),
            (br'{"\ud800":1,"\ud800":2}', "unpaired surrogate in JSON string"),
            (br'{"x":"\ud800"}', "unpaired surrogate in JSON string"),
            (b'{"x":"\xff"}', "utf-8"),
            (b'{"x":NaN}', "non-finite JSON number: NaN"),
            (b'{"x":1e999}', "non-finite JSON number: 1e999"),
            (b'[' * 2000 + b'0' + b']' * 2000, "JSON nesting limit exceeded"),
            (b'\xef\xbb\xbf{}', "BOM"),
            (b'{"x":01}', "Expecting"),
        ):
            with self.subTest(source=source[:80]):
                result = subprocess.run(
                    [sys.executable, "-S", str(ROOT / "ironmate.py"), "toon", "from-json", "-", "--json"],
                    cwd=ROOT, input=source, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
                error = json.loads(result.stderr.decode("utf-8"))
                self.assertFalse(error["ok"])
                self.assertEqual(error["exit"], 2)
                self.assertIn(diagnostic, error["error"])
                # JSON escapes must not hide an invalid Unicode scalar in the
                # decoded diagnostic.
                error["error"].encode("utf-8")
        result = subprocess.run(
            [sys.executable, "-S", str(ROOT / "ironmate.py"), "toon", "to-json", "-", "--keep-numbers"],
            cwd=ROOT, input=b'{"x":1.2500e+02,"y":-0}', capture_output=True, timeout=20)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, b'{"x":1.2500e+02,"y":-0}\n', b""))
