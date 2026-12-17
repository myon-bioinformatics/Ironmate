"""Numeric spellings and Unicode at the JSON / JSONL boundary."""
import io
import math
import sys
import unittest

from ironlib.json_structure import iter_jsonl, parse_json


class JsonBoundaries(unittest.TestCase):
    def test_number_modes(self):
        low = sys.float_info.min
        near = [math.nextafter(low, 0), low, math.nextafter(low, math.inf)]
        integers = [2**k + d for k in (24, 53) for d in (-1, 0, 1)]
        tokens = ["0.0", "-0.0", "1", "1.0", "1e0", *map(str, near + integers)]
        source = ("[" + ",".join(tokens) + "]\r\n").encode()
        self.assertEqual(parse_json(source, preserve_numbers=True), [(t,) for t in tokens])
        values, = iter_jsonl(io.BytesIO(source))
        self.assertEqual([math.copysign(1, v) for v in values[:2]], [1, -1])
        self.assertEqual(values[5:], near + integers)
        self.assertTrue(all(type(v) is int for v in values[-6:]))

    def test_stream_boundaries(self):
        first = r'{"が":"\ud83d\ude00","か\u3099":"👩‍💻"}'.encode() + b"\r\n"
        for bad in (br'"\ud800"', br'{"\udfff":1}', br'["\udfff\ud800"]', b'"\xed\xa0\x80"'):
            for preserve in (True, False):
                rows = iter_jsonl(io.BytesIO(first + bad + b"\n0\n"), preserve_numbers=preserve)
                self.assertEqual(next(rows), {"が": "😀", "か\u3099": "👩‍💻"})
                with self.assertRaisesRegex(ValueError, "JSONL line 2"):
                    next(rows)
                self.assertEqual(list(rows), [])


    def test_structure_is_not_byte_transport(self):
        left = '{"が":"👩‍💻", "n":1e0, "か\u3099":-0.0}\r\n'.encode()
        right = '{"か\u3099":-0.0,"n":1.0,"が":"👩‍💻"}'.encode()
        self.assertNotEqual(left, right)
        self.assertEqual(parse_json(left), parse_json(right))
        self.assertNotEqual(parse_json(left, preserve_numbers=True),
                            parse_json(right, preserve_numbers=True))
        self.assertEqual(set(parse_json(left)), {"が", "か\u3099", "n"})
