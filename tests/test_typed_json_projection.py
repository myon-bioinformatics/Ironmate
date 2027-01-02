import copy
import json
import math
import random
import struct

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
