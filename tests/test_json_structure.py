"""Exercise the stdlib reader without involving a renderer or an Office engine."""
import math
from io import BytesIO, StringIO

import pytest

import random

from ironlib.json_structure import dump_toon, iter_jsonl, parse_json, parse_toon


def test_native_and_exact_numbers_have_distinct_contracts():
    source = '[-0.0,9007199254740993,1.2500e+02,null,true,"1"]'
    native = parse_json(source.encode())
    assert native == [0.0, 9007199254740993, 125.0, None, True, "1"]
    assert math.copysign(1, native[0]) == -1
    assert parse_json(source, preserve_numbers=True) == [
        ("-0.0",), ("9007199254740993",), ("1.2500e+02",), None, True, "1"]
    assert parse_json("1e999", preserve_numbers=True) == ("1e999",)
    with pytest.raises(ValueError, match="non-finite"):
        parse_json("1e999")


@pytest.mark.parametrize("source", [
    b'{"nested":[{"a":1,"\\u0061":2}]}', b'NaN', b'Infinity', b'-Infinity',
    b'"\xff"', b'"\\ud800"', b'{"\\udcff":0}', '"\udfff"', b'{}{}', b'', None,
    b'[' * 2000 + b'0' + b']' * 2000, '1'.encode("utf-16"),
])
@pytest.mark.parametrize("exact", [True, False])
def test_invalid_in_both_modes(source, exact):
    with pytest.raises(ValueError):
        parse_json(source, preserve_numbers=exact)


def test_records_are_lazy_ordered_and_diagnose_physical_lines():
    def lines():
        yield b"\r\n"
        yield b"null\n"
        yield b"null\n"
        yield b'{"a":1,"a":2}'
        raise AssertionError("read beyond failure")

    stream = iter_jsonl(lines(), skip_blank=True)
    assert next(stream) is None and next(stream) is None
    with pytest.raises(ValueError, match="line 4: duplicate"):
        next(stream)
    with pytest.raises(ValueError, match="line 2"):
        list(iter_jsonl(BytesIO(b'[]\n"\xff"\n')))
    with pytest.raises(ValueError, match="line 2"):
        list(iter_jsonl(StringIO("true\n \t\n")))


def test_text_and_binary_lines_preserve_unicode_and_final_record():
    text = '{"日":"🗾\u2028行\u0085末\u2029","n":1}\r\n[false,"\\ud83c\\udf0f"]'
    for source in (StringIO(text), BytesIO(text.encode())):
        first, last = iter_jsonl(source)
        assert list(first) == ["日", "n"]
        assert first["日"] == "🗾\u2028行\u0085末\u2029"
        assert last == [False, "🌏"]


@pytest.mark.parametrize("bad", ["12", b"12", [1], ["[1,\n2]"], ["\u00a0"]])
def test_only_physical_lines_and_explicit_blank_policy(bad):
    with pytest.raises(ValueError):
        list(iter_jsonl(bad, skip_blank=True))


# 📜 TOON originals: one reader and one writer for every studio.
def test_toon_round_trips_the_json_model_and_reads_tables():
    value = {"schema": "ironmate-slide-deck/1", "title": "表と、記号: a,b", "rows": [{"id": 1, "name": "Ada"}, {"id": 2, "name": "Bob"}],
             "empty": [], "none": None, "flags": [True, False], "nested": {"a": {"b": [1, "x", None]}}}
    text = dump_toon(value)
    assert "rows[2]{id,name}:" in text and text.endswith("\n")
    assert parse_toon(text) == value == parse_toon(text.encode("utf-8"))


def test_toon_keeps_random_small_numbers():
    # A×10^-N with A and N drawn at random, not a hand-picked 1e-3 ladder.
    rng = random.Random()
    values = [round(rng.uniform(1, 10), rng.randint(0, 6)) * 10 ** -rng.randint(1, 12) for _ in range(32)]
    assert parse_toon(dump_toon({"values": values}))["values"] == values


@pytest.mark.parametrize("source", ["a: 1\na: 2", "x[3]: 1,2", "\tx: 1", "a:\n   b: 1", b"a: \xff", None])
def test_toon_strict_reading_fails_with_a_value_error(source):
    with pytest.raises(ValueError):
        parse_toon(source)


@pytest.mark.parametrize("value", [{"x": math.nan}, {"x": math.inf}, {1: "a"}, {"x": ("1",)}, {"x": {1, 2}}, {"x": "\udfff"}])
def test_toon_writer_refuses_what_would_not_read_back(value):
    with pytest.raises(ValueError):
        dump_toon(value)
