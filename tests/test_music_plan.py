"""Song arrangement tests (the pitched, timed score is SciSeqInfSuites' ``ssislib.signal``)."""
import random

import pytest

from ironlib import music_plan as u


def test_song_arrangement_golden_and_messages():
    parts = u.song_arrangement("Verse = I V\nChorus = vi", "Chorus Verse Chorus")
    assert parts == [{"name": "Chorus", "chords": ["vi"]}, {"name": "Verse", "chords": ["I", "V"]},
                     {"name": "Chorus", "chords": ["vi"]}]
    assert u.song_arrangement("  Aメロ =  I   V7 \n\nサビ=vi", "サビ Aメロ")[1] == {"name": "Aメロ", "chords": ["I", "V7"]}
    assert len(u.song_arrangement("A = " + "I " * 16, "A A")) == 2                      # 32 chords fit
    for parts_text, order, says in [("A = I", "B", "曲順のパートを確認してください: B"), ("A = I", "", "曲順"), ("A = I", "  ", "曲順"),
                                    ("A = I\nA = V", "A", "同じパート名があります: A"), ("A I", "A", "パート名 = コード進行"),
                                    ("A = ", "A", "パート名 = コード進行"), ("A = I = V", "A", "パート名 = コード進行"),
                                    ("A = " + "I " * 17, "A A", "32")]:
        with pytest.raises(ValueError, match=says):
            u.song_arrangement(parts_text, order)


def test_any_order_of_any_parts_keeps_each_part_s_chords():
    rng = random.Random(336)
    chords = ["I", "ii", "iii7", "IV", "V7", "vi", "viidim", "vii°7", "VII", "i"]
    for _ in range(200):
        names = rng.sample(["Aメロ", "Bメロ", "サビ", "Bridge", "Outro"], rng.randrange(1, 5))
        written = {name: [rng.choice(chords) for _ in range(rng.randrange(1, 5))] for name in names}
        order = [rng.choice(names) for _ in range(rng.randrange(1, 7))]
        text = "\n".join(f"{name} = {' '.join(row)}" for name, row in written.items())
        if sum(len(written[name]) for name in order) > 32:
            with pytest.raises(ValueError, match="32"):
                u.song_arrangement(text, " ".join(order))
        else:
            assert u.song_arrangement(text, " ".join(order)) == [{"name": name, "chords": written[name]} for name in order]
