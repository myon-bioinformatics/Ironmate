"""🎼 music_xml: a song's tracks as MusicXML and back (ironlib/music_xml.py)."""
import random

import pytest

from ironlib import music_xml as u
from ironlib import xml_structure


def timed(tokens, bpm):
    """[(name | None, note value)] → the timed rows a composer hands over (integer microseconds at bpm)."""
    rows, ticks = [], 0
    for name, value in tokens:
        rows.append({"note": name, "start_us": (ticks * 15_000_000 + bpm // 2) // bpm,
                     "duration_us": (16 // value * 15_000_000 + bpm // 2) // bpm})
        ticks += 16 // value
    return rows


def test_a_song_is_written_as_parts_and_opens_as_typed():
    melody = [("C4", 4), (None, 8), ("C#4", 8), ("Eb4", 2), ("G5", 16), ("C-1", 16), ("A4", 8)]
    song = {"key": "B♭", "bpm": 137, "order": "Aメロ サビ", "lyrics": "ら <ら> & ら\n二行目", "tracks": [
        {"name": "メロディ", "voice": "piano", "transpose": -3, "text": "C4/4 -/8 D♭4 E♭4/2 G5/16 C-1/16 vi", "notes": timed(melody, 137)},
        {"name": "コード", "voice": "guitar", "chords": True, "text": "Aメロ = I V\nサビ = vi", "notes": timed([("C4", 8)] * 9, 137)},
        {"name": "空", "voice": "drums", "loop": True, "text": "", "notes": []}]}
    text = u.write_score(song)
    assert text.startswith('<?xml version="1.0" encoding="UTF-8"?>\n<score-partwise version="4.0">') and "<!DOCTYPE" not in text
    with xml_structure.parse_xml_document(text.encode()) as document:                    # the owner's bounded parser reads it
        parts = document.getElementsByTagName("part")
        assert [part.getAttribute("id") for part in parts] == ["P1", "P2", "P3"]
        first = parts[0].getElementsByTagName("measure")[0]
        assert [node.tagName for node in xml_structure.element_children(first)][:3] == ["attributes", "sound", "note"]
        assert [node.tagName for node in xml_structure.element_children(first.getElementsByTagName("attributes")[0])] == [
            "divisions", "key", "time", "transpose"]                                    # the schema's order
        assert first.getElementsByTagName("fifths")[0].firstChild.data == "-2"
        assert first.getElementsByTagName("chromatic")[0].firstChild.data == "-3"
        assert not parts[1].getElementsByTagName("transpose") and len(parts[2].getElementsByTagName("measure")) == 1
        assert [node.getAttribute("tempo") for node in document.getElementsByTagName("sound")] == ["137"] * 3
        sharp = parts[0].getElementsByTagName("note")[2]                                 # C#4: the same pitch, spelled with B♭'s flats
        assert [node.firstChild.data for node in xml_structure.element_children(sharp.getElementsByTagName("pitch")[0])] == ["D", "-1", "4"]
    back = u.read_score(text)
    assert {name: back[name] for name in ("key", "bpm", "order", "lyrics")} == {
        "key": "B♭", "bpm": 137, "order": "Aメロ サビ", "lyrics": "ら <ら> & ら\n二行目"}
    assert [(row["name"], row["voice"], row["transpose"], row["chords"], row["loop"], row.get("text")) for row in back["tracks"]] == [
        ("メロディ", "piano", -3, False, False, "C4/4 -/8 D♭4 E♭4/2 G5/16 C-1/16 vi"), ("コード", "guitar", 0, True, False, "Aメロ = I V\nサビ = vi"),
        ("空", "drums", 0, False, True, None)]
    assert text.count('<miscellaneous-field name="loop">yes</miscellaneous-field>') == 1        # 🔁 the track that repeats to the song's end
    assert [(row["note"], row["value"]) for row in back["tracks"][0]["notes"]] == [("Db4", 8) if row == ("C#4", 8) else row for row in melody]   # B♭ spells it flat
    assert back["tracks"][2]["notes"] == []
    assert u.write_score({**back, "tracks": [{**row, "notes": song["tracks"][index]["notes"]} for index, row in enumerate(back["tracks"])]}) == text


def test_a_minor_key_keeps_its_mode():
    # 🎼 a relative minor shares its major's signature (the circle of fifths) and says mode minor; it opens as that key
    one = {"name": "a", "voice": "sine", "notes": timed([("A4", 4)], 120)}
    for key, fifths in (("Am", 0), ("Em", 1), ("F♯m", 3), ("F#m", 3), ("Dm", -1), ("E♭m", -6), ("Ebm", -6), ("A♯m", 7), ("C", 0), ("G♭", -6)):
        text = u.write_score({"key": key, "bpm": 120, "tracks": [one]})
        assert f"<key><fifths>{fifths}</fifths>{'<mode>minor</mode>' if key.endswith('m') else ''}</key>" in text
        assert u.read_score(text)["key"] == key.replace("b", "♭").replace("#", "♯")
    # 🎼 a key no signature reaches is written with its enharmonic one (nine flats → three sharps); the caller may spell it either way
    for key, fifths, read in (("G♭m", 3, "F♯m"), ("D♭m", 4, "C♯m"), ("Gbm", 3, "F♯m"), ("D♯", -3, "E♭"), ("A♯", -2, "B♭")):
        text = u.write_score({"key": key, "bpm": 120, "tracks": [one]})
        assert f"<key><fifths>{fifths}</fifths>{'<mode>minor</mode>' if key.endswith('m') else ''}</key>" in text
        assert u.read_score(text)["key"] == read
    # ♯ ♭ a black key is spelled on the signature's side: the same pitch whichever way the caller spelled it
    run = [{"note": name, "start_us": index * 125000, "duration_us": 125000} for index, name in enumerate(("Db4", "C#4", "Gb4", "Bb4", "E4", "Cb4"))]
    for key, heard in (("F♯m", ["C#4", "C#4", "F#4", "A#4", "E4", "Cb4"]), ("G♭m", ["C#4", "C#4", "F#4", "A#4", "E4", "Cb4"]),
                       ("B♭", ["Db4", "Db4", "Gb4", "Bb4", "E4", "Cb4"]), ("C", ["Db4", "C#4", "Gb4", "Bb4", "E4", "Cb4"])):
        back = u.read_score(u.write_score({"key": key, "bpm": 120, "tracks": [{"name": "a", "voice": "piano", "notes": run}]}))
        assert [row["note"] for row in back["tracks"][0]["notes"]] == heard
    for key in ("Hm", "Amm", "am", "A minor"):
        with pytest.raises(ValueError, match="invalid key"):
            u.write_score({"key": key, "bpm": 120, "tracks": [one]})
    major = u.write_score({"key": "C", "bpm": 120, "tracks": [one]})
    assert u.read_score(major.replace("</fifths>", "</fifths><mode>major</mode>"))["key"] == "C"
    assert u.read_score(major.replace("</fifths>", "</fifths><mode>dorian</mode>"))["key"] == "C"   # another mode opens by its signature


def test_measures_ties_and_gaps():
    # a note longer than the room left in its 4/4 measure is tied over the bar line; a silent gap becomes rests
    rows = [{"note": "E4", "start_us": 250_000, "duration_us": 2_000_000}, {"note": "G4", "start_us": 3_000_000, "duration_us": 250_000}]
    text = u.write_score({"key": "C", "bpm": 120, "tracks": [{"name": "a", "voice": "sine", "notes": rows}]})
    with xml_structure.parse_xml_document(text.encode()) as document:
        bars = document.getElementsByTagName("measure")
        assert [bar.getAttribute("number") for bar in bars] == ["1", "2"]
        seen = [[("rest" if note.getElementsByTagName("rest") else note.getElementsByTagName("step")[0].firstChild.data,
                  int(note.getElementsByTagName("duration")[0].firstChild.data), note.getElementsByTagName("type")[0].firstChild.data,
                  [tie.getAttribute("type") for tie in note.getElementsByTagName("tie")]) for note in bar.getElementsByTagName("note")] for bar in bars]
    assert seen == [[("rest", 2, "eighth", []), ("E", 8, "half", ["start"]), ("E", 4, "quarter", ["stop", "start"]), ("E", 2, "eighth", ["stop", "start"])],
                    [("E", 2, "eighth", ["stop"]), ("rest", 4, "quarter", []), ("rest", 2, "eighth", []), ("G", 2, "eighth", [])]]
    assert [(row["note"], row["value"]) for row in u.read_score(text)["tracks"][0]["notes"]] == [
        (None, 8), ("E4", 2), ("E4", 4), ("E4", 8), ("E4", 8), (None, 4), (None, 8), ("G4", 8)]
    for seed in range(8):                                        # any typed track: every measure holds exactly 16 sixteenths
        rng = random.Random(seed)
        bpm = rng.randint(30, 300)
        tokens = [(rng.choice(("C4", "F#3", "Bb5", None)), rng.choice((1, 2, 4, 8, 16))) for _ in range(rng.randint(1, 60))]
        key = rng.choice(u._KEYS + u._MINOR)
        text = u.write_score({"key": key, "bpm": bpm, "tracks": [{"name": "t", "voice": "v", "notes": timed(tokens, bpm)}]})
        side = (u._KEYS + u._MINOR).index(key) % 15 - 7                  # a black key takes the signature's accidental
        spelled = lambda name: name and (u._SHARPS.get(name[:2], name[:2]) if side > 0 else
                                         {sharp: flat for flat, sharp in u._SHARPS.items()}.get(name[:2], name[:2]) if side < 0 else name[:2]) + name[2:]
        with xml_structure.parse_xml_document(text.encode()) as document:
            totals = [sum(int(node.firstChild.data) for node in bar.getElementsByTagName("duration")) for bar in document.getElementsByTagName("measure")]
        assert set(totals[:-1]) <= {16} and 1 <= totals[-1] <= 16 and sum(totals) == sum(16 // value for _, value in tokens)
        back = u.read_score(text)["tracks"][0]["notes"]
        assert sum(16 // row["value"] for row in back) == sum(totals) and [row["note"] for row in back if row["note"]][0:1] == [
            spelled(name) if len(name) == 3 and name[1] in "#b" else name for name, _ in tokens if name][0:1]


def test_a_score_from_elsewhere_opens_from_its_notes():
    text = """<?xml version="1.0" encoding="UTF-8"?><score-partwise version="3.1"><part-list>
      <score-part id="P1"><part-name>Flute</part-name></score-part><score-part id="P9"><part-name>Lost</part-name></score-part></part-list>
      <part id="P1"><measure number="1"><attributes><divisions>2</divisions><key><fifths>3</fifths></key></attributes>
        <direction><sound tempo="96.5"/></direction>
        <note><pitch><step>A</step><octave>4</octave></pitch><duration>3</duration><type>quarter</type><dot/></note>
        <note><pitch><step>C</step><alter>1</alter><octave>5</octave></pitch><duration>1</duration><type>eighth</type></note>
        <note><chord/><pitch><step>E</step><octave>5</octave></pitch><duration>1</duration><type>eighth</type></note>
        <note><grace/><pitch><step>D</step><octave>5</octave></pitch></note>
        <note><rest measure="yes"/><duration>6</duration></note>
        <note><unpitched><display-step>F</display-step><display-octave>2</display-octave></unpitched><duration>2</duration></note>
      </measure></part></score-partwise>"""
    back = u.read_score(text)
    assert (back["key"], back["bpm"], back["order"], back["lyrics"]) == ("A", 96, "", "")   # 96.5 rounds to even
    assert back["tracks"] == [{"name": "Flute", "voice": "", "transpose": 0, "chords": False, "loop": False, "notes": [
        {"note": "A4", "value": 4}, {"note": "A4", "value": 8}, {"note": "C#5", "value": 8},
        {"note": None, "value": 2}, {"note": None, "value": 4}, {"note": "F2", "value": 4}]}]


def test_musicxml_accepts_score_beyond_previous_xml_node_limit():
    # Ten native nodes per pitched sixteenth, before measure/document overhead.
    notes = timed([("C4", 16)] * 2000, 120)
    text = u.write_score({"key": "C", "bpm": 120, "tracks": [
        {"name": "long", "voice": "sine", "notes": notes}]})
    assert u.read_score(text)["tracks"][0]["notes"] == [
        {"note": "C4", "value": 16}] * len(notes)


def test_what_cannot_be_kept_is_refused():
    one = {"name": "a", "voice": "sine", "notes": timed([("C4", 4)], 120)}
    good = {"key": "C", "bpm": 120, "tracks": [one]}
    for change, says in (({"key": "H"}, "invalid key: H"), ({"key": None}, "invalid key"), ({"bpm": 29}, "bpm"), ({"bpm": 120.0}, "bpm"),
                         ({"bpm": True}, "bpm"), ({"tracks": []}, "1..16 tracks"), ({"tracks": [one] * 17}, "1..16 tracks"),
                         ({"tracks": [{**one, "name": ""}]}, "name and voice"), ({"tracks": [{**one, "voice": None}]}, "name and voice"),
                         ({"tracks": [{**one, "transpose": 25}]}, "transpose"), ({"tracks": [{**one, "transpose": 1.5}]}, "transpose"),
                         ({"tracks": [{**one, "notes": [{"note": "H4", "start_us": 0, "duration_us": 500_000}]}]}, "invalid note: H4"),
                         ({"tracks": [{**one, "notes": [{"note": "C4", "start_us": 0, "duration_us": 1}]}]}, "follow one another"),
                         ({"tracks": [{**one, "notes": one["notes"] * 2}]}, "follow one another"), ({"order": 4}, "order must be text"),
                         ({"tracks": [{**one, "notes": timed([("C4", 16)] * (xml_structure.MAX_NODES // 10 + 1), 120)}]}, "XML node limit exceeded")):
        with pytest.raises(ValueError, match=says):
            u.write_score({**good, **change})
    with pytest.raises(ValueError, match="invalid key"):
        u.write_score(None)
    text = u.write_score(good)
    for bad, says in ((None, "must be text"), ("", "invalid XML"), ("<a/>", "score-partwise"), (text.replace("</score-partwise>", ""), "invalid XML"),
                      ('<!DOCTYPE score-partwise PUBLIC "-//Recordare//DTD MusicXML 4.0 Partwise//EN" "http://www.musicxml.org/dtds/partwise.dtd">'
                       + text.split("\n", 1)[1], "DTD and entity declarations are unsupported"),
                      ('<!DOCTYPE a [<!ENTITY x "y">]>' + text.split("\n", 1)[1], "DTD and entity"),
                      (text.replace("<fifths>0", "<fifths>8"), "fifths"), (text.replace("<fifths>0", "<fifths>x"), "whole number"),
                      (text.replace("<duration>4", "<duration>4.5").replace("<type>quarter</type>", ""), "whole number"),
                      (text.replace("<divisions>4", "<divisions>3").replace("<type>quarter</type>", ""), "note length"),
                      (text.replace("<step>C", "<step>H"), "pitch"), (text.replace("<octave>4", "<octave>4<!-- -->4"), "pitch"),
                      (text.replace('<part id="P1">', '<part id="P2">'), "1..16 MusicXML parts")):
        with pytest.raises(ValueError, match=says):
            u.read_score(bad)
    assert u.read_score(text.replace('tempo="120"', 'tempo="9999"'))["bpm"] == 300      # an outside tempo is brought into range
    assert u.read_score(text.replace('<sound tempo="120" />', ""))["bpm"] == 120
