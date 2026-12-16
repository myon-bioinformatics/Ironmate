"""Exercise the stdlib reader without involving a renderer or an Office engine."""
import math
from io import BytesIO, StringIO

import pytest

from ironlib.json_structure import iter_jsonl, parse_json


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
