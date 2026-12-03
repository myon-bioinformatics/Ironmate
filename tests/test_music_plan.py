"""Transferred score and arrangement tests: Python and browser ES module share one contract."""
import json
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from ironlib import music_plan as u

ROOT = Path(__file__).resolve().parents[1]


def js_call(expression, data):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js unavailable")
    source = "import * as m from \"./ironlib/music_plan.mjs\"; import fs from \"node:fs\"; const data=JSON.parse(fs.readFileSync(0,\"utf8\")); console.log(JSON.stringify(" + expression + "));"
    result = subprocess.run([node, "--input-type=module", "-e", source], cwd=ROOT,
                            input=json.dumps(data), text=True, capture_output=True, timeout=60)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_audio_score_golden_and_bounds():
    assert u.studio_audio_plan("A4 C5", 120, 8) == [
        {"note": "A4", "midi": 69, "start_us": 0, "duration_us": 250000},
        {"note": "C5", "midi": 72, "start_us": 250000, "duration_us": 250000}]
    assert u.studio_audio_plan("C-1", 300, 4)[0]["midi"] == 0
    for text, bpm, unit in [("", 120, 8), ("C4", True, 8), ("C4", 120, True),
                            ("G#9", 120, 8), ("C4 " * 257, 120, 8)]:
        with pytest.raises(ValueError):
            u.studio_audio_plan(text, bpm, unit)


def test_audio_score_cross_runtime():
    rng = random.Random(73)
    cases = [[" ".join(rng.choice(["C3", "d4", "F#4", "Gb5", "A4", "C-1"]) for _ in range(8)),
              rng.randrange(30, 301), rng.choice([4, 8])] for _ in range(300)]
    cases += [["A4 C5 E5", 137, 8], ["A4 C5 E5", 90, 8]]
    assert js_call("data.map(c=>m.audioPlan(...c))", cases) == [u.studio_audio_plan(*c) for c in cases]
    invalid = [["", 120, 8], ["C4", True, 8], ["C4", 120, True], ["G#9", 120, 8], ["C4 " * 257, 120, 8]]
    assert js_call("data.map(c=>{try{m.audioPlan(...c);return false}catch{return true}})", invalid) == [True] * len(invalid)


def test_song_arrangement_and_its_audio_plan_golden_bounds_and_cross_runtime():
    """Preserve the transferred golden values, messages and JS twin."""
    parts = u.song_arrangement("Verse = I V\nChorus = vi", "Chorus Verse Chorus")
    assert [part["name"] for part in parts] == ["Chorus", "Verse", "Chorus"] and parts[1]["chords"] == ["I", "V"]
    midi = [69, 72, 76, 60, 64, 67, 67, 71, 74, 69, 72, 76]
    for key, shift, bpm, step in [("C", 0, 120, 0.25), ("D", 2, 60, 0.5)]:
        plan = u.song_audio_plan(parts, key, bpm)
        assert plan["starts"] == [0, 3 * step, 9 * step]
        assert [note["hz"] for note in plan["notes"]] == pytest.approx([440 * 2 ** ((pitch + shift - 69) / 12) for pitch in midi])
        assert [note["start"] for note in plan["notes"]] == [i * step for i in range(12)]
        assert [note["duration"] for note in plan["notes"]] == pytest.approx([step * 0.85] * 12)
    diminished = u.song_audio_plan(u.song_arrangement("A = viidim7", "A"), "C", 120)["notes"]
    assert len(diminished) == 4 and diminished[3]["hz"] / diminished[0]["hz"] == pytest.approx(2 ** (9 / 12), rel=1e-12)
    one = u.song_arrangement("A = I", "A")
    bad = [(lambda: u.song_audio_plan(one, "H", 120), "キー"), (lambda: u.song_audio_plan(one, "C", 120.5), "BPM"),
           (lambda: u.song_audio_plan(one, "C", True), "BPM"), (lambda: u.song_audio_plan(one, "C", 301), "BPM"),
           (lambda: u.song_audio_plan(u.song_arrangement("A = IX", "A"), "C", 120), "IX"),
           (lambda: u.song_audio_plan(u.song_arrangement("A = Iv", "A"), "C", 120), "Iv"),
           (lambda: u.song_arrangement("A = I", "B"), "B"), (lambda: u.song_arrangement("A = I", ""), "曲順"),
           (lambda: u.song_arrangement("A = I\nA = V", "A"), "同じパート名"), (lambda: u.song_arrangement("A I", "A"), "パート名 = コード進行"),
           (lambda: u.song_arrangement("A = " + "I " * 17, "A A"), "32")]
    for call, says in bad:
        with pytest.raises(ValueError, match=says):
            call()
    rng = random.Random(336)
    chords = ["I", "ii", "iii7", "IV", "V7", "vi", "viidim", "vii°7", "VII", "i"]
    cases = []
    for _ in range(200):
        names = rng.sample(["Aメロ", "Bメロ", "サビ", "Bridge", "Outro"], rng.randrange(1, 5))
        text = "\n".join(f"{name} = {' '.join(rng.choice(chords) for _ in range(rng.randrange(1, 5)))}" for name in names)
        order = " ".join(rng.choice(names) for _ in range(rng.randrange(1, 7)))
        cases.append([text, order, rng.choice("CDEFGAB"), rng.randrange(30, 301)])
    cases += [["A = I", "B", "C", 120], ["A = IX", "A", "C", 120], ["A = I", "A", "H", 120], ["A = I", "A", "constructor", 120], ["A = I", "A", "C", 29]]
    def python(text, order, key, bpm):
        try:
            return u.song_audio_plan(u.song_arrangement(text, order), key, bpm)
        except ValueError as error:
            return str(error)
    ours = [python(*case) for case in cases]
    theirs = js_call('data.map(([t,o,k,b])=>{try{return m.planSong(m.arrangeSong(t,o),k,b)}catch(e){return e.message}})', cases)
    assert [isinstance(row, str) for row in ours].count(True) >= 5
    for mine, yours in zip(ours, theirs, strict=True):
        if isinstance(mine, str):
            assert mine == yours
        else:
            assert mine["starts"] == yours["starts"] and len(mine["notes"]) == len(yours["notes"])
            for a, b in zip(mine["notes"], yours["notes"]):
                assert a["start"] == b["start"] and a["duration"] == b["duration"] and a["hz"] == pytest.approx(b["hz"], rel=1e-12)
