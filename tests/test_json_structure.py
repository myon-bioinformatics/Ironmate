"""Exercise the stdlib reader without involving a renderer or an Office engine."""
import json
import math
from io import BytesIO, StringIO

import pytest

import random

from ironlib.json_structure import dump_toon, fix_toon, iter_jsonl, parse_json, parse_json_or_toon, parse_toon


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


def test_a_duplicate_key_is_named():
    with pytest.raises(ValueError) as exc:
        parse_json('{"edges":[],"nodes":{"id":1,"id":2}}')
    assert str(exc.value) == "duplicate JSON key: id"


@pytest.mark.parametrize("reader,kind,source,native,kept", [
    (parse_json, "JSON", "1", 1, ("1",)),
    (parse_toon, "TOON", "a: 1", {"a": 1}, {"a": ("1",)}),
    (parse_json_or_toon, "JSON or TOON", "a: 1", {"a": 1}, {"a": ("1",)}),
])
def test_readers_require_an_explicit_boolean_number_mode(reader, kind, source, native, kept):
    # Omitted mode is the public default False, but an explicit None is not
    # an omitted option. Both text and byte inputs use the same contract.
    for text in (source, source.encode()):
        assert reader(text) == native
        assert reader(text, preserve_numbers=False) == native
        assert reader(text, preserve_numbers=True) == kept
        for bad in (None, 0, 1, "false", [], {}):
            with pytest.raises(ValueError) as exc:
                reader(text, preserve_numbers=bad)
            assert str(exc.value) == f"expected {kind} text or UTF-8 bytes and a boolean number mode"
    with pytest.raises(ValueError) as exc:
        reader(None, preserve_numbers=None)
    assert str(exc.value) == f"expected {kind} text or UTF-8 bytes and a boolean number mode"


def test_repair_has_no_number_mode():
    # Repair uses the common input validator without a number-mode argument.
    assert fix_toon("a: 1") == fix_toon(b"a: 1") == ("a: 1", [])
    for invalid in (None, bytearray(b"a: 1"), 1):
        with pytest.raises(ValueError) as exc:
            fix_toon(invalid)
        assert str(exc.value) == "expected TOON text or UTF-8 bytes"


def test_records_are_lazy_ordered_and_diagnose_physical_lines():
    def lines():
        yield b"\r\n"
        yield b"null\n"
        yield b"null\n"
        yield b'{"a":1,"a":2}'
        raise AssertionError("read beyond failure")

    stream = iter_jsonl(lines(), skip_blank=True)
    assert next(stream) is None and next(stream) is None
    with pytest.raises(ValueError, match="line 4: duplicate JSON key: a$"):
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


@pytest.mark.parametrize("first", ("draw", "nagoya"))
@pytest.mark.parametrize("mutation", ("none", "decoder", "missing", "extra", "mixed-origin", "extra-child", "mixed-path", "missing-child-origin"))
def test_two_consumers_use_only_one_identical_pinned_toon_codec(tmp_path, first, mutation):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in ("draw", "nagoya"):
        vendor = tmp_path / name / "vendor"
        (vendor / "ironlib").mkdir(parents=True)
        shutil.copyfile(root / "ironlib/json_structure.py", vendor / "ironlib/json_structure.py")
        shutil.copytree(root / "vendor/toon_format", vendor / "toon_format",
                        ignore=shutil.ignore_patterns("__pycache__"))
    # Use isolated interpreters; never clear or register an alias for the
    # canonical codec in the test runner's shared module registry.
    code = r"""
import importlib.util, sys
from pathlib import Path
root, first, mutation = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
second = "nagoya" if first == "draw" else "draw"
def load(name):
    spec = importlib.util.spec_from_file_location(name, root / name / "vendor/ironlib/json_structure.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
a, b = load(first), load(second)
value = {"rows": [{"x": 1, "text": "日本語"}, {"x": 2, "text": None}]}
encoded = a.dump_toon(value)
codec = sys.modules["toon_format"]
family = {name: mod for name, mod in sys.modules.items() if name == "toon_format" or name.startswith("toon_format.")}
assert a.parse_toon(encoded) == value
other = root / second / "vendor/toon_format"
if mutation == "decoder":
    with (other / "_decoder.py").open("a") as out: out.write("\n# not the pinned bytes\n")
elif mutation == "missing":
    (other / "_decoder.py").unlink()
elif mutation == "extra":
    (other / "extra.py").write_text("# not part of the pinned codec")
elif mutation == "mixed-origin":
    sys.modules["toon_format._decoder"].__file__ = str(other / "_decoder.py")
elif mutation == "extra-child":
    sys.modules["toon_format.extra"] = sys.modules["toon_format._decoder"]
elif mutation == "mixed-path":
    codec.__path__ = [str(other)]
elif mutation == "missing-child-origin":
    del sys.modules["toon_format._decoder"].__file__
if mutation in ("mixed-origin", "extra-child", "mixed-path", "missing-child-origin"):
    for operation in (lambda: a.parse_toon(encoded), lambda: a.dump_toon(value)):
        try: operation()
        except RuntimeError as exc: assert str(exc) == "unexpected TOON codec"
        else: raise AssertionError("unverified same-checkout codec accepted")
    if mutation == "extra-child":
        family["toon_format.extra"] = sys.modules["toon_format.extra"]
if mutation == "none":
    assert b.parse_toon(encoded) == value
    assert b.dump_toon(value) == encoded
    assert b._toon() is codec
else:
    for operation in (lambda: b.parse_toon(encoded), lambda: b.dump_toon(value)):
        try: operation()
        except RuntimeError as exc: assert str(exc) == "unexpected TOON codec"
        else: raise AssertionError("unverified codec accepted")
assert {name: mod for name, mod in sys.modules.items() if name == "toon_format" or name.startswith("toon_format.")} == family
"""
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(tmp_path), first, mutation],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


def test_first_toon_load_is_serialized_across_fixed_source_consumers(tmp_path):
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for name in ("one", "two"):
        vendor = tmp_path / name / "vendor"
        (vendor / "ironlib").mkdir(parents=True)
        shutil.copyfile(root / "ironlib/json_structure.py", vendor / "ironlib/json_structure.py")
        shutil.copytree(root / "vendor/toon_format", vendor / "toon_format",
                        ignore=shutil.ignore_patterns("__pycache__"))
    code = r'''
import _imp, importlib.util, sys, threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
root = Path(sys.argv[1])
def load(name):
    spec = importlib.util.spec_from_file_location(name, root / name / "vendor/ironlib/json_structure.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
a, b = load("one"), load("two")
original = importlib.util.spec_from_file_location
initializations = []
def instrument(name, *args, **kwargs):
    spec = original(name, *args, **kwargs)
    if name == "toon_format":
        execute = spec.loader.exec_module
        def run(module):
            # This is the precise window where sys.modules contains a module
            # without loads. Lock acquisition must already precede it.
            assert _imp.lock_held()
            initializations.append(module)
            execute(module)
        spec.loader.exec_module = run
    return spec
importlib.util.spec_from_file_location = instrument
barrier = threading.Barrier(4, timeout=10)
def parse(reader):
    barrier.wait()
    value = {"a": 1, "text": "日本語"}
    assert reader.parse_toon(reader.dump_toon(value)) == value
    return reader._toon()
with ThreadPoolExecutor(max_workers=4) as pool:
    models = list(pool.map(parse, [a,b,a,b]))
assert len(initializations) == 1
assert all(model is initializations[0] for model in models)
assert not _imp.lock_held()
'''
    result = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(tmp_path)],
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr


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


# 📜 TOON strengthened: number spelling, delimiters, one reader for JSON-or-TOON inputs, and the toon CLI.
def test_toon_keeps_number_spelling_like_parse_json():
    rng = random.Random()
    spelled = f"{rng.randint(1, 9)}.{rng.randint(0, 999):03d}e-{rng.randint(1, 30)}"
    text = f"exact: {spelled}\nbig: 123456789012345678901234567890\nrows[1]{{id,v}}:\n  1,{spelled}\n"
    kept = parse_toon(text, preserve_numbers=True)
    assert kept["exact"] == (spelled,) and kept["big"] == ("123456789012345678901234567890",)
    assert kept["rows"] == [{"id": ("1",), "v": (spelled,)}]
    assert parse_toon(text)["big"] == 123456789012345678901234567890
    with pytest.raises(ValueError):
        parse_toon("x: 1", preserve_numbers="yes")


@pytest.mark.parametrize("delimiter", [",", "\t", "|"])
def test_toon_writes_each_delimiter_and_reads_it_back(delimiter):
    value = {"rows": [{"id": 1, "name": "A, b"}, {"id": 2, "name": "C|d"}], "tags": ["x", "y z"]}
    text = dump_toon(value, delimiter=delimiter)
    assert parse_toon(text) == value
    assert (delimiter == "," and "rows[2]{id,name}:" in text) or f"[2{delimiter}]" in text
    with pytest.raises(ValueError):
        dump_toon(value, delimiter=";")


@pytest.mark.parametrize("source, expected", [
    ('{"a": [1, 2]}', {"a": [1, 2]}), ("[1, 2]", [1, 2]), ("[1]", [1]), ('"x"', "x"), ("7", 7),
    ("a:\n  b: 1", {"a": {"b": 1}}), ("[3]: a,b,c", ["a", "b", "c"]),
    ("[2]{id,name}:\n  1,A\n  2,B", [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]),
    ('\ufeff"k k": 1', {"k k": 1}), (b"n[2\t]: 1\t2", {"n": [1, 2]}),
])
def test_json_or_toon_reads_either_spelling_of_the_same_value(source, expected):
    assert parse_json_or_toon(source) == expected


@pytest.mark.parametrize("source", ['{"a": 1,}', "[1, 2", "[2]: 1", "a: 1\na: 2", None])
def test_json_or_toon_refuses_what_neither_reader_takes(source):
    with pytest.raises(ValueError):
        parse_json_or_toon(source)


def test_toon_cli_converts_both_ways_and_checks(tmp_path, capsys):
    from ironmate import _toon as main

    source = tmp_path / "rows.json"
    source.write_text('{"rows": [{"id": 1, "v": 1.50}, {"id": 2, "v": 2e-7}]}', encoding="utf-8")
    assert main(["from-json", str(source), "--delimiter", "tab"]) == 0
    toon = capsys.readouterr().out
    assert "rows[2\t]{id\tv}:" in toon
    (tmp_path / "rows.toon").write_text(toon, encoding="utf-8")
    assert main(["to-json", str(tmp_path / "rows.toon")]) == 0
    assert json.loads(capsys.readouterr().out) == {"rows": [{"id": 1, "v": 1.5}, {"id": 2, "v": 2e-7}]}
    (tmp_path / "kept.toon").write_text("v: 1.50\n", encoding="utf-8")
    assert main(["to-json", str(tmp_path / "kept.toon"), "--keep-numbers"]) == 0
    assert capsys.readouterr().out == '{"v":1.50}\n'
    assert main(["check", str(tmp_path / "rows.toon")]) == 0
    assert json.loads(capsys.readouterr().out) == {"ok": True, "root": "object", "items": 1}
    (tmp_path / "bad.toon").write_text("a: 1\na: 2\n", encoding="utf-8")
    assert main(["check", str(tmp_path / "bad.toon")]) == 2


# 🔧 fix_toon: slips with one meaning are repaired and named; the rest stay errors with a line and a hint.
@pytest.mark.parametrize("source, fixed, value", [
    ('name: ""Ada""', 'name: "Ada"', {"name": "Ada"}),
    ('name: "Ada', 'name: "Ada"', {"name": "Ada"}),
    ("n[2]: a,b,c", "n[3]: a,b,c", {"n": ["a", "b", "c"]}),
    ("r[3\t]{a\tb}:\n  1\t2\n  3\t4", "r[2\t]{a\tb}:\n  1\t2\n  3\t4", {"r": [{"a": 1, "b": 2}, {"a": 3, "b": 4}]}),
])
def test_fix_toon_repairs_one_meaning_slips_and_names_the_line(source, fixed, value):
    text, notes = fix_toon(source)
    assert text == fixed and parse_toon(text) == value
    assert notes and notes[0].startswith("line 1: ")


@pytest.mark.parametrize("source", ['x: "1"\ny: ""\nz: "  a "\nw: "true"\nv: "a: b"\nu: "-3"', 'name: "Ada"\n"k k": "x,y"'])
def test_fix_toon_keeps_documents_that_read_and_the_quotes_that_carry_meaning(source):
    assert fix_toon(source) == (source, [])
    assert parse_toon(source) == parse_toon(fix_toon(source)[0])


@pytest.mark.parametrize("source, hint", [
    ("r[2]{a,b}:\n  1,2,3\n  3,4", "line 2"), ("a:\n   b: 1", "indent by 2"), ("a: 1\na: 2", "each key once"),
    ('t[2]: "a,b', "close the quote"), ('k: "x"y', "one pair of quotes"),
])
def test_fix_toon_refuses_what_has_more_than_one_meaning(source, hint):
    with pytest.raises(ValueError, match=hint):
        fix_toon(source)


def test_fix_toon_points_at_look_alikes_without_changing_them():
    source = "title: “Hi”\nx: 'y'\nnote: a：b"
    text, notes = fix_toon(source)
    assert text == source and [note.split(":")[0] for note in notes] == ["line 1", "line 2"]
    assert fix_toon("name：Ada") == ("name：Ada", [fix_toon("name：Ada")[1][0]])  # a one-line document is plain text


def test_fix_toon_turns_a_full_width_colon_into_the_key_it_was_meant_to_be():
    text, notes = fix_toon("id: 1\nname：Ada\ntags[1]：x")
    assert parse_toon(text) == {"id": 1, "name": "Ada", "tags": ["x"]} and len(notes) == 2


def test_toon_check_fix_cli_writes_the_repair_and_lists_it(tmp_path, capsys):
    from ironmate import _toon as main

    (tmp_path / "rows.toon").write_text('rows[1]{id,name}:\n  1,Ada\n  2,Bob\nnote: ""hi""\n', encoding="utf-8")
    assert main(["check", str(tmp_path / "rows.toon")]) == 2
    assert "--fix can repair it" in capsys.readouterr().err
    assert main(["check", str(tmp_path / "rows.toon"), "--fix"]) == 0
    captured = capsys.readouterr()
    assert captured.out == 'rows[2]{id,name}:\n  1,Ada\n  2,Bob\nnote: "hi"\n'
    assert "🔧 line 1:" in captured.err and "🔧 line 4:" in captured.err
    assert main(["to-json", str(tmp_path / "rows.toon"), "--fix"]) == 2


@pytest.mark.parametrize("source,fixed", [
    ('name: "Ada  ', 'name: "Ada  "'),
    ('name: "Ada  \r\n', 'name: "Ada  "\r\n'),
])
def test_fix_toon_preserves_the_unterminated_strings_whitespace(source, fixed):
    repaired, notes = fix_toon(source)
    assert repaired == fixed and notes
    assert parse_toon(repaired) == {"name": "Ada  "}


@pytest.mark.parametrize("source", ['{"x":1,"x":2}', '[1,NaN]', '{"x":1e999}'])
def test_toon_check_fix_does_not_reinterpret_invalid_json_as_toon(tmp_path, capsys, source):
    from ironmate import _toon as main

    path = tmp_path / "bad.json"
    path.write_text(source, encoding="utf-8")
    for extra in ([], ["--fix"]):
        assert main(["check", str(path), *extra]) == 2
        captured = capsys.readouterr()
        assert "--fix can repair" not in captured.err and not captured.out
    assert path.read_text(encoding="utf-8") == source


# 📜 list_over: inline arrays and tables with a long line are written as lists; the default stays byte for byte.
_LONG = {"meta": {"notes": ["a long note, " * 8, "short", "x|y"]},
         "rows": [{"id": 1, "text": "t" * 90}, {"id": 2, "text": "u"}],
         "byname": {"a": {"x": 1, "y": "long\nline " * 20}, "b": {"x": 2, "y": "s"}},
         "nested": [[1, 2], ["w" * 100, 3]], "small": [1, 2], "empty": [], "deep": [{"k": [{"id": 1, "v": "z" * 99}]}]}


def test_toon_list_over_default_is_the_codecs_own_output():
    from ironlib.json_structure import _toon

    codec = _toon()
    for delimiter in (",", "\t", "|"):
        assert dump_toon(_LONG, delimiter=delimiter) == dump_toon(_LONG, delimiter=delimiter, list_over=None) \
            == codec.dumps(_LONG, delimiter=delimiter) + "\n"
    assert dump_toon(_LONG, list_over=10_000) == dump_toon(_LONG)  # nothing long: the same compact forms


@pytest.mark.parametrize("delimiter", [",", "\t", "|"])
@pytest.mark.parametrize("limit", [0, 1, 40, 80, 200])
def test_toon_list_over_round_trips_and_lists_only_long_lines(delimiter, limit):
    text = dump_toon(_LONG, delimiter=delimiter, list_over=limit)
    assert parse_toon(text) == _LONG
    if limit == 80:
        assert "  notes[3" in text and '\n    - "a long note,' in text  # one note per line
        assert "rows[2" in text and "\n  - id: 1\n    text: ttt" in text  # long row → list items
        assert "byname:\n  a:\n    x: 1\n" in text  # long keyed row → plain fields
        assert f"small[2{'' if delimiter == ',' else delimiter}]: 1{delimiter}2" in text  # short stays inline
        assert "  - [2" in text and "\n    - www" in text


def test_toon_list_over_refuses_a_bad_count():
    for bad in (-1, 1.5, True, "80"):
        with pytest.raises(ValueError):
            dump_toon({"a": [1]}, list_over=bad)


def test_toon_cli_lists_long_lines(tmp_path, capsys):
    from ironmate import _toon as main

    source = tmp_path / "notes.json"
    source.write_text(json.dumps({"notes": ["n" * 50, "m" * 50]}), encoding="utf-8")
    assert main(["from-json", str(source), "--list-over", "60"]) == 0
    assert capsys.readouterr().out == "notes[2]:\n  - " + "n" * 50 + "\n  - " + "m" * 50 + "\n"
    assert main(["from-json", str(source)]) == 0
    assert capsys.readouterr().out.count("\n") == 1
    assert main(["to-json", str(source), "--list-over", "60"]) == 2
