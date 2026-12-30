"""Matrix semantics cross the regular Ironmate OOXML reader/writer."""
import io, json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from ironlib.xlsx_ooxml import (matrix_from_base64, matrix_to_base64, read_matrix, read_spec,
                               write_matrix, write_package)
from ironlib.xlsx_spec import matrix_workbook, matrix_from_workbook


def test_matrix_formula_and_labels_roundtrip():
    matrix = {
        "x": ["朝", "=文字ラベル", "夜", ""], "y": ["月", "火", ""],
        "z": [[1, None, "=SUM(A1:B2)+1E-2", "=ROUND(-2.5,0)"],
              [None, -2.5, "=A1+B2", None], [None]*4],
    }
    payload = write_matrix(matrix)
    rows = read_spec(payload)["sheets"][0]["rows"]
    assert rows[0][2] == {"v": "=文字ラベル"}
    assert rows[1][3] == {"f": "SUM(B2:C3)+1E-2"}
    assert rows[2][3] == {"f": "B2+C3"}
    assert rows[3] == [None]*5
    assert read_matrix(payload) == matrix
    assert json.loads(matrix_from_base64(matrix_to_base64(json.dumps(matrix)))) == matrix
    assert write_matrix(matrix) == payload
    with ZipFile(io.BytesIO(payload)) as archive:
        assert b'cellStyle name="Normal"' in archive.read("xl/styles.xml")
        assert b'dimension ref="A1:E4"' in archive.read("xl/worksheets/sheet1.xml")


def test_matrix_name_is_the_corner_and_the_sheet_name_when_excel_takes_it():
    """🏷️ The table's name stands in A1, where a labelled CSV keeps it; it names the sheet too unless Excel refuses it."""
    matrix = {"name": "出欠", "x": ["朝", "夜"], "y": ["月"], "z": [[1, "=A1*2"]]}
    sheet, = read_spec(write_matrix(matrix))["sheets"]
    assert sheet["name"] == "出欠" and sheet["rows"][0][0] == {"v": "出欠"} and sheet["rows"][1][2] == {"f": "B2*2"}
    assert read_matrix(write_matrix(matrix)) == matrix
    assert json.loads(matrix_from_base64(matrix_to_base64(json.dumps(matrix)))) == matrix
    for refused in ("売上/月", "x" * 32):                      # not a sheet's name: the corner still says it
        named = matrix | {"name": refused}
        sheet, = read_spec(write_matrix(named))["sheets"]
        assert sheet["name"] == "Matrix" and sheet["rows"][0][0] == {"v": refused} and read_matrix(write_matrix(named)) == named
    plain = {key: value for key, value in matrix.items() if key != "name"}
    assert read_spec(write_matrix(plain))["sheets"][0]["rows"][0][0] is None and "name" not in read_matrix(write_matrix(plain))
    for bad in ("", 3, None, ["出欠"]):
        with pytest.raises(ValueError, match="matrix name|only z, x, y"):
            write_matrix(plain | {"name": bad}) if bad is not None else write_matrix(plain | {"title": "出欠"})
    spec = read_spec(write_matrix(plain))
    for corner in ({"v": 3}, {"f": "1+1"}):                    # a number or a formula in the corner is not a name
        spec["sheets"][0]["rows"][0][0] = corner
        with pytest.raises(ValueError, match="corner A1"):
            matrix_from_workbook(spec)


def test_matrix_with_no_fill_table_keeps_prior_read_behavior():
    matrix = {"x": ["a"], "y": ["b"], "z": [[1]]}
    amended = io.BytesIO()
    with ZipFile(io.BytesIO(write_matrix(matrix))) as original, ZipFile(amended, "w") as copy:
        for name in original.namelist():
            data = original.read(name)
            if name == "xl/styles.xml":
                styles = ET.fromstring(data)
                styles.remove(styles.find("{*}fills"))
                data = ET.tostring(styles)
            copy.writestr(name, data)
    assert read_matrix(amended.getvalue()) == matrix


def test_matrix_paint_is_independent_of_values_and_formulas():
    matrix = {
        "x": ["朝", "夜"], "y": ["月", "火"],
        "z": [[1, "=A1+1"], [None, -2.5]],
        "colors": [["#440154", None], [None, "#fde725"]],
    }
    payload = write_matrix(matrix)
    restored = read_matrix(payload)
    assert restored["z"] == matrix["z"]
    assert restored["colors"] == [["#440154", None], [None, "#FDE725"]]
    rows = read_spec(payload)["sheets"][0]["rows"]
    assert rows[1][1] == {"v": 1, "fill": "#440154"}
    assert rows[1][2] == {"f": "B2+1"}
    assert rows[2][1] is None
    assert rows[2][2] == {"v": -2.5, "fill": "#FDE725"}
    with ZipFile(io.BytesIO(payload)) as archive:
        styles = archive.read("xl/styles.xml")
    assert b'patternType="solid"' in styles and b'rgb="FF440154"' in styles
    assert b'rgb="FFFDE725"' in styles
    painted = {**matrix, "colors": [["#21918C", "#5EC962"], [None, None]]}
    again = read_matrix(write_matrix(painted))
    assert again["z"] == matrix["z"]
    assert again["colors"] == [["#21918C", "#5EC962"], [None, None]]
    assert "colors" not in read_matrix(write_matrix({**matrix, "colors": [[None, None], [None, None]]}))


def test_matrix_paint_only_cell_and_rejects_bad_colors():
    matrix = {"x": [0, 1], "y": [0], "z": [[None, 1]], "colors": [["#abcdef", None]]}
    assert read_matrix(write_matrix(matrix)) == {
        "x": [0, 1], "y": [0], "z": [[None, 1]], "colors": [["#ABCDEF", None]],
    }
    with pytest.raises(ValueError, match="match the z rectangle"):
        write_matrix({"x": [0], "y": [0], "z": [[1]], "colors": [[None, None]]})
    with pytest.raises(ValueError, match="#RRGGBB"):
        write_matrix({"x": [0], "y": [0], "z": [[1]], "colors": [["red"]]})
    with pytest.raises(ValueError, match="optional colors"):
        matrix_workbook({"x": [0], "y": [0], "z": [[1]], "extra": True})


@pytest.mark.parametrize("formula", ["=A0", "=D1", "=SUM(A1:C1)", "=WEBSERVICE(A1)", "=Other!A1", "=$A$1"])
def test_matrix_rejects_unrepresentable_reference(formula):
    with pytest.raises(ValueError):
        write_matrix({"z": [[1, formula]], "x": [0, 1], "y": [0]})


def test_matrix_import_rejects_reference_to_header():
    spec = matrix_workbook({"z": [[1, 2]], "x": [0, 1], "y": [0]})
    spec["sheets"][0]["rows"][1][2] = {"f": "A2"}
    with pytest.raises(ValueError, match="outside the matrix"):
        read_matrix(write_package(spec))


def test_matrix_uses_explicit_labels_and_cell_limit():
    matrix = {"z": [[None], [None]], "x": [""], "y": ["", ""]}
    assert read_matrix(write_matrix(matrix)) == matrix
    spec = matrix_workbook(matrix)
    spec["sheets"].append({"name": "second", "rows": [[{"v": 1}]]})
    with pytest.raises(ValueError, match="sheet limit"):
        read_matrix(write_package(spec))
    with pytest.raises(ValueError, match="bounded"):
        matrix_from_workbook(matrix_workbook(matrix), max_cells=1)


def test_matrix_rejects_expansion_and_shared_formula_cache():
    payload = write_matrix({"z": [[1, "=A1"]], "x": [0, 1], "y": [0]})
    for old, new, reason in [
        (b'<dimension ref="A1:C2"', b'<dimension ref="A1:XFD1048576"', 'cell limit'),
        (b'<f>B2</f>', b'<f t="shared" si="0"/><v>9</v>', 'shared'),
    ]:
        out = io.BytesIO()
        with ZipFile(io.BytesIO(payload)) as source, ZipFile(out, "w") as target:
            for name in source.namelist():
                data = source.read(name)
                target.writestr(name, data.replace(old, new) if name.endswith("sheet1.xml") else data)
        with pytest.raises(ValueError, match=reason):
            read_matrix(out.getvalue())
    with pytest.raises(ValueError, match="invalid matrix XLSX"):
        matrix_from_base64("bad!")

def test_matrix_rejects_labels_that_ooxml_would_lose():
    for label in ("\ud800", "a\r", "_x0041_"):
        with pytest.raises(ValueError, match="cannot be preserved"):
            write_matrix({"z": [[1]], "x": [label], "y": [0]})


def test_matrix_cli_roundtrip(tmp_path):
    from ironmate import main
    source, book, restored = (tmp_path / name for name in ("in.json", "m.xlsx", "out.json"))
    matrix = {
        "x": ["朝", "夜"], "y": ["月", "火"],
        "z": [[-2.5, "=ROUND(A1,0)"], [None, "=SUM(A1:B1)"]],
        "colors": [["#440154", None], [None, "#FDE725"]],
    }
    source.write_text(json.dumps(matrix), encoding="utf-8")
    def convert(src, dest):
        return main(["xlsx", "--matrix", str(src), "-o", str(dest)])
    assert convert(source, book) == 0
    assert convert(book, restored) == 0
    assert json.loads(restored.read_text(encoding="utf-8")) == matrix
    assert convert(book, source) == 2
    assert json.loads(source.read_text(encoding="utf-8")) == matrix
    assert convert(source, tmp_path / "bad.csv") == 2
    for invalid in ([], {**matrix, "extra": True}, {**matrix, "z": [[1, "=PY(A1)"], [None, 0]]}):
        source.write_text(json.dumps(invalid), encoding="utf-8")
        destination = tmp_path / "bad.xlsx"
        assert convert(source, destination) == 2
        assert not destination.exists()
    broken = tmp_path / "broken.xlsx"
    with ZipFile(broken, "w"):
        pass
    assert convert(broken, tmp_path / "broken.json") == 2
    assert not (tmp_path / "broken.json").exists()


def test_duplicate_keys_rejected_before_writing(tmp_path, capsys):
    from ironmate import main

    raw = '{"z":[[0]],"x":[0],"y":[0],"z":[[1]]}'
    with pytest.raises(ValueError, match="duplicate"):
        matrix_to_base64(raw)
    source, target = tmp_path / "input.json", tmp_path / "output.xlsx"
    for mode, text in (("--matrix", raw), ("--spec", '{"sheets":[{"name":"a","name":"b"}]}')):
        source.write_text(text, encoding="utf-8")
        assert main(["xlsx", mode, str(source), "-o", str(target), "--json"]) == 2
        assert "duplicate" in capsys.readouterr().err
        assert not target.exists()
