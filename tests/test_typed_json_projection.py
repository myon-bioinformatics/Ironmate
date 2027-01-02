import copy, json, math, random, struct, unittest

import pytest

from ironlib.json_structure import (dump_toon, parse_json, parse_toon, project_typed_json,
                                    restore_typed_json, typed_json_text, verify_projected_json)


def same_typed(a, b):
    assert type(a) is type(b)
    if type(a) is float:
        assert struct.pack("d", a) == struct.pack("d", b)
    elif type(a) is list:
        assert len(a) == len(b)
        for x,y in zip(a,b): same_typed(x,y)
    elif type(a) is dict:
        assert list(a) == list(b)
        for k in a: same_typed(a[k],b[k])
    else:
        assert a==b


SOURCE = '{"0":[-0,-0.0,0.0,1E+03,1e0,1.000,9007199254740993,1e-324,5e-324,1.7976931348623157e308,1.2300],"/~":{"":1e-7,"日本語":-1.25E+02,"0":"0"}}'


def test_native_projection_preserves_finite_number_types_bits_lexemes_and_exact_source():
    doc = parse_toon(dump_toon(project_typed_json(SOURCE)))
    assert len(doc["number_tokens"])==10
    assert doc["value"]["0"][1] == 0 and type(doc["value"]["0"][1]) is int
    assert typed_json_text(doc)==SOURCE and verify_projected_json(doc,SOURCE)
    assert restore_typed_json(doc,preserve_numbers=True)==parse_json(SOURCE,preserve_numbers=True)
    same_typed(restore_typed_json(doc),parse_json(SOURCE))
    assert math.copysign(1, restore_typed_json(doc)["0"][1]) == -1


@pytest.mark.parametrize("source", ['-0','1.000','0.0','-0.0','1e0','1E+03','1e-324','9007199254740993','null','true','"文字"','[]','{}'])
def test_projection_root_scalar_and_empty_container(source):
    doc=parse_toon(dump_toon(project_typed_json(source)))
    assert typed_json_text(doc)==source and verify_projected_json(doc,source)
    same_typed(restore_typed_json(doc),parse_json(source))


@pytest.mark.parametrize("source", ['1e400','NaN','Infinity','-Infinity','{"a":1,"a":2}',"\ud800",'{"a":1}{}'])
def test_projection_rejects_invalid_or_nonfinite_json(source):
    with pytest.raises(ValueError):project_typed_json(source)


@pytest.mark.parametrize("edit", [
    lambda d:d["number_tokens"].append(copy.deepcopy(d["number_tokens"][0])),
    lambda d:d["number_tokens"][0].update(path=["0",True]),
    lambda d:d["number_tokens"][0].update(path=["0",-1]),
    lambda d:d["number_tokens"][0].update(path=["missing"]),
    lambda d:d["number_tokens"][0].update(path=["0"]),
    lambda d:d["number_tokens"][0].update(path=["/~","0"]),
    lambda d:d["number_tokens"][0].update(token=" 0"),
    lambda d:d["number_tokens"][0].update(token="true"),
    lambda d:d["number_tokens"][0].update(token="1e400"),
    lambda d:d["number_tokens"][0].update(token="-1"),
    lambda d:d["number_tokens"][0].update(token="0"),
    lambda d:d["number_tokens"][1].update(token="0.0"),
    lambda d:d["number_tokens"].pop(),
    lambda d:d["number_tokens"].reverse(),
    lambda d:d.update(source_sha256="not a digest"),
    lambda d:d.update(lexical_sha256="0"*64),
    lambda d:d.update(extra=0),
])
def test_projection_rejects_bad_path_token_order_structure_and_digest(edit):
    doc=parse_toon(dump_toon(project_typed_json(SOURCE)));edit(doc)
    with pytest.raises(ValueError):restore_typed_json(doc)


def test_verify_requires_exact_existing_formatter_not_guessed_whitespace():
    source=json.dumps({"a":[-0.0,2.0,3]},indent=2)+"\n"
    doc=parse_toon(dump_toon(project_typed_json(source)))
    restored=restore_typed_json(doc)
    assert verify_projected_json(doc,json.dumps(restored,indent=2)+"\n")
    with pytest.raises(ValueError):verify_projected_json(doc,typed_json_text(doc))


def test_random_nested_types_and_float_bits_keep_existing_formatter_bytes():
    rng=random.Random(20270102)
    values=[None,True,False,0,9007199254740993,-0.0,1.0,1e-324,5e-324,1e21,1e-9,"0","日本語"]
    for _ in range(80):
        obj={"0":[rng.choice(values),rng.uniform(-1,1),rng.choice(values)],"/~":{"":rng.choice(values),"0":rng.randrange(-10**30,10**30)}}
        source=json.dumps(obj,ensure_ascii=False,indent=1,allow_nan=False)+"\n"
        doc=parse_toon(dump_toon(project_typed_json(source)))
        restored=restore_typed_json(doc)
        same_typed(restored,obj)
        assert verify_projected_json(doc,json.dumps(restored,ensure_ascii=False,indent=1,allow_nan=False)+"\n")


def test_verify_refuses_same_values_with_forged_source_digest_and_different_order():
    import hashlib
    source='{"a":1,"b":2.0}'
    doc=project_typed_json(source)
    reordered='{"b":2.0,"a":1}'
    doc["source_sha256"]=hashlib.sha256(reordered.encode()).hexdigest()
    with pytest.raises(ValueError,match="order"):
        verify_projected_json(doc,reordered)


def test_restore_refuses_forged_noncanonical_native_number_type():
    doc=parse_toon(dump_toon(project_typed_json(SOURCE)))
    doc["value"]["0"][0]=0.0
    with pytest.raises(ValueError,match="canonical"):
        restore_typed_json(doc)


def test_restore_annotation_count_cannot_exceed_number_leaves():
    doc=project_typed_json('{"a":"text"}')
    doc["number_tokens"]=[{"path":["a"],"token":"1.0"}]
    with pytest.raises(ValueError,match="too many"):
        restore_typed_json(doc)


def test_shared_projection_functions_use_the_existing_public_module_namespace():
    from ironlib import json_structure
    assert {"project_typed_json", "restore_typed_json", "typed_json_text", "verify_projected_json"} <= set(json_structure.__all__)
    assert {"parse_json", "parse_toon", "dump_toon"} <= set(json_structure.__all__)


class ToonNumericContract(unittest.TestCase):
    def test_canonical_numeric_boundaries(self):
        cases = [
            (0.0, "0", int), (-0.0, "0", int), (292163.0, "292163", int),
            (-292163.0, "-292163", int), (float(2**60), str(2**60), int),
            (float(2**53 + 2), str(2**53 + 2), int),
            (1e20, "100000000000000000000", int),
            (math.nextafter(1e21, 0.0), str(int(math.nextafter(1e21, 0.0))), int),
            (1e21, "1e+21", float), (-1e21, "-1e+21", float),
            (1e-6, "0.000001", float), (1e-7, "1e-7", float),
            (math.ulp(0.0), "5e-324", float), (1.25, "1.25", float),
            (9007199254740993, "9007199254740993", int),
        ]
        for value, expected, kind in cases:
            with self.subTest(value=value, expected=expected):
                text = dump_toon(value)
                self.assertEqual(text, expected + "\n")
                self.assertEqual(parse_toon(text, preserve_numbers=True), (expected,))
                actual = parse_toon(text)
                self.assertEqual(actual, value)
                self.assertIs(type(actual), kind)
                if type(value) is kind:
                    self.assertEqual(dump_toon(value, require_native_types=True), text)
                else:
                    with self.assertRaisesRegex(ValueError, "native types"):
                        dump_toon(value, require_native_types=True)

    def test_strict_recurses_all_forms_without_changing_default(self):
        for delimiter in (",", "\t", "|"):
            for limit in (None, 0, 14, 1000):
                for value in (
                    {"a": 0.0}, [292163.0, 292163],
                    {"rows": [{"n": 0.0, "s": "0.0"}, {"n": 1, "s": "1"}]},
                    {"keyed": {"first": {"n": -0.0}, "second": {"n": 2}}},
                    {"mixed": [True, 1, False, -0.0, "0.0", None, [1.25]]},
                ):
                    with self.subTest(delimiter=delimiter, limit=limit, value=value):
                        self.assertEqual(parse_toon(dump_toon(value, delimiter=delimiter, list_over=limit)), value)
                        with self.assertRaisesRegex(ValueError, "native types"):
                            dump_toon(value, delimiter=delimiter, list_over=limit, require_native_types=True)
                clean = {"a": [True, 1, False, 0, "0.0", None, 1.25, 1e21]}
                self.assertEqual(dump_toon(clean, delimiter=delimiter, list_over=limit, require_native_types=True),
                                 dump_toon(clean, delimiter=delimiter, list_over=limit))

    def test_typed_round_trip_restores_lexemes_and_float_bits(self):
        source = r'{"rows":[{"n":0.0,"s":"0.0"},{"n":292163.0,"s":"292163.0"}],"nested":[-0.0,-0,1,1.0,1e0,1.2500E+02,1e-06,1e-7,1e21,9007199254740993,1152921504606846976.0,5e-324,1e-999,true,false,null,"1e0"]}'
        original = parse_json(source)
        exact = parse_json(source, preserve_numbers=True)
        for delimiter in (",", "\t", "|"):
            for limit in (None, 0, 80):
                with self.subTest(delimiter=delimiter, limit=limit):
                    document = project_typed_json(source)
                    text = dump_toon(document, delimiter=delimiter, list_over=limit, require_native_types=True)
                    decoded = parse_toon(text)
                    self.assertEqual(restore_typed_json(decoded, preserve_numbers=True), exact)
                    self.assertEqual(typed_json_text(decoded), source)
                    self.assertTrue(verify_projected_json(decoded, source))
                    # JSON serialization independently checks bool/int/float, signed zero and nesting.
                    self.assertEqual(json.dumps(restore_typed_json(decoded)), json.dumps(original))
                    self.assertEqual(math.copysign(1, restore_typed_json(decoded)["nested"][0]), -1)
        for source in ("0.0", "-0", "-0.0", "1.2300e+02", "1e-999"):
            document = parse_toon(dump_toon(project_typed_json(source), require_native_types=True))
            self.assertEqual(typed_json_text(document), source)

    def test_lexemes_not_source_whitespace_or_string_escapes(self):
        source = r'{ "x" : 1.2500E+02, "s" : "\u0061" }'
        result = parse_toon(dump_toon(project_typed_json(source), require_native_types=True))
        self.assertEqual(typed_json_text(result), '{"x":1.2500E+02,"s":"a"}')
        self.assertTrue(verify_projected_json(result, source))
        with self.assertRaisesRegex(ValueError, "source digest"):
            verify_projected_json(result, typed_json_text(result))

    def test_invalid_modes_inputs_and_annotation_tampering(self):
        for invalid in (None, 1, 0, "true", []):
            with self.assertRaisesRegex(ValueError, "require_native_types"):
                dump_toon(1, require_native_types=invalid)
        for invalid in (math.nan, math.inf, -math.inf, ("0.0",), {1: "x"}):
            for strict in (True, False):
                with self.assertRaises(ValueError):
                    dump_toon(invalid, require_native_types=strict)
        for raw in ("1e999", "NaN", '{"x":0,"x":1}'):
            with self.assertRaises(ValueError):
                project_typed_json(raw)
        for token in ("1.0", "NaN", "0", " 0.0", '"0.0"'):
            doc = project_typed_json('{"x":0.0}')
            doc["number_tokens"][0]["token"] = token
            with self.assertRaises(ValueError):
                restore_typed_json(doc)

    def test_seeded_finite_binary64_samples(self):
        rng = random.Random(231)
        for _ in range(512):
            value = struct.unpack(">d", rng.getrandbits(64).to_bytes(8, "big"))[0]
            if not math.isfinite(value):
                continue
            decoded = parse_toon(dump_toon(value))
            self.assertEqual(decoded, value)
            if type(decoded) is float:
                self.assertEqual(decoded.hex(), value.hex())
                self.assertEqual(parse_toon(dump_toon(value, require_native_types=True)).hex(), value.hex())
            else:
                with self.assertRaisesRegex(ValueError, "native types"):
                    dump_toon(value, require_native_types=True)
