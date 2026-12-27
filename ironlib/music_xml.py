"""🎼 A song's tracks as MusicXML (score-partwise 4.0), and back.

One ``<part>`` per track: its name (``part-name``), its voice (``instrument-name``), its transposition
(``transpose/chromatic``: the notes are written as typed, the part sounds that many semitones away) and its notes in
4/4 measures of sixteenths, a longer note tied over a bar line. The key is ``key/fifths`` (with ``mode`` minor for a
minor key), the tempo ``sound/@tempo``.
What a composer typed is kept beside the notes as ``miscellaneous-field`` entries (the song's ``order`` and ``lyrics``,
a part's ``text``, whether it plays ``chords`` and whether it ``loop``s to the song's end), so a saved song opens as it was typed; a part without that text
opens from its notes. No pitch arithmetic lives here: a note arrives and leaves as its name (``C#4``, ``Eb4``).
"""
from __future__ import annotations

import re
from xml.dom import Node
from xml.etree import ElementTree as ET

from ironlib import xml_structure

_KEYS = "C♭ G♭ D♭ A♭ E♭ B♭ F C G D A E B F♯ C♯".split()                      # the major keys by their fifths, −7 … 7,
_MINOR = "A♭m E♭m B♭m Fm Cm Gm Dm Am Em Bm F♯m C♯m G♯m D♯m A♯m".split()        # and their relative minors (the circle of fifths)
def _signed(key):
    """The key as the one of the fifteen signatures (−7 … 7 fifths) that writes it, or None for a name that is no key.

    A key spelled where no signature reaches (``G♭m`` would take nine flats, ``D♭m`` eight, ``D♯`` nine sharps) is the same
    key as its enharmonic one that a signature does write (``F♯m``, ``C♯m``, ``E♭``): the signature is this module's to
    choose, so a caller may spell a key either way. A black key is written on the
    signature's side (sharps under a sharp signature, flats under a flat one, as given in C / Am).
    """
    import re
    named = re.fullmatch(r"([A-G])([♭♯b#]?)(m?)", key) if isinstance(key, str) else None
    if not named:
        return None
    spelled = named[1] + named[2].replace("b", "♭").replace("#", "♯") + named[3]
    listed = _MINOR if named[3] else _KEYS
    if spelled in listed:
        return spelled
    tone = lambda name: ("C D EF G A B".index(name[0]) + {"♭": -1, "♯": 1}.get(name[1:2], 0)) % 12
    return next((other for other in listed if tone(other) == tone(spelled)), None)


_SHARPS = {"Db": "C#", "Eb": "D#", "Gb": "F#", "Ab": "G#", "Bb": "A#"}             # the five black keys, flat → sharp spelling
_TYPES = {16: "whole", 8: "half", 4: "quarter", 2: "eighth", 1: "16th"}        # a length in sixteenths → its note type


def _pieces(length, room=16):
    """A length in sixteenths as plain note lengths, the first fitting the ``room`` left in its measure."""
    while length:
        piece = max(size for size in _TYPES if size <= min(length, room))
        yield piece
        length, room = length - piece, room - piece or 16


def write_score(score):
    """MusicXML text of ``{key, bpm, tracks: [{name, voice, text, notes, transpose?, chords?, loop?}], order?, lyrics?}``.

    ``notes`` is the track's timed score as typed, before its transposition: ``[{note, start_us, duration_us}]`` with
    ``note`` a name (``C4`` / ``C#4`` / ``Eb4``) or None for a rest, in start order; a black key is written with the
    key signature's accidental (``Eb4`` is ``D#4`` under sharps), the same pitch. Times are read at ``bpm`` (30…300)
    to the nearest sixteenth; a silent gap becomes rests. 1…16 tracks; ``key`` is a major or minor key name (``C``,
    ``B♭``, ``Am``, ``F♯m`` …); one that no signature reaches (``G♭m``, ``D♭m``) is written with its enharmonic signature.
    The result is read back before it is returned, so a song too large to open again is refused here.
    """
    key, bpm, tracks = (score.get(name) for name in ("key", "bpm", "tracks")) if isinstance(score, dict) else (None,) * 3
    fifths = _signed(key)
    if fifths is None:
        raise ValueError(f"invalid key: {key}")
    if type(bpm) is not int or not 30 <= bpm <= 300:
        raise ValueError("bpm must be an integer from 30 to 300")
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= 16:
        raise ValueError("provide 1..16 tracks")
    root = ET.Element("score-partwise", version="4.0")

    def typed(parent, values):
        fields = [(name, value) for name, value in values.items() if value]
        if fields:
            holder = ET.SubElement(ET.SubElement(parent, "identification"), "miscellaneous")
            for name, value in fields:
                if not isinstance(value, str):
                    raise ValueError(f"{name} must be text")
                ET.SubElement(holder, "miscellaneous-field", name=name).text = value

    typed(root, {name: score.get(name) for name in ("order", "lyrics")})
    listed = ET.SubElement(root, "part-list")
    for number, track in enumerate(tracks, 1):
        if not all(isinstance(track.get(name), str) and track[name] for name in ("name", "voice")):
            raise ValueError("a track needs its name and voice")
        if type(track.get("transpose", 0)) is not int or not -24 <= track.get("transpose", 0) <= 24:
            raise ValueError("transpose must be an integer from -24 to 24")
        entry = ET.SubElement(listed, "score-part", id=f"P{number}")
        typed(entry, {"text": track.get("text"), **{name: "yes" if track.get(name) else "" for name in ("chords", "loop")}})
        ET.SubElement(entry, "part-name").text = track["name"]
        ET.SubElement(ET.SubElement(entry, "score-instrument", id=f"P{number}-I1"), "instrument-name").text = track["voice"]
    for number, track in enumerate(tracks, 1):
        part, cursor = ET.SubElement(root, "part", id=f"P{number}"), 0

        def measure():
            bar = ET.SubElement(part, "measure", number=str(cursor // 16 + 1))
            if not cursor:
                attributes = ET.SubElement(bar, "attributes")
                ET.SubElement(attributes, "divisions").text = "4"
                signature = ET.SubElement(attributes, "key")
                ET.SubElement(signature, "fifths").text = str((_KEYS + _MINOR).index(fifths) % 15 - 7)
                if fifths in _MINOR:
                    ET.SubElement(signature, "mode").text = "minor"
                time = ET.SubElement(attributes, "time")
                ET.SubElement(time, "beats").text = ET.SubElement(time, "beat-type").text = "4"
                if track.get("transpose"):
                    ET.SubElement(ET.SubElement(attributes, "transpose"), "chromatic").text = str(track["transpose"])
                ET.SubElement(bar, "sound", tempo=str(bpm))
            return bar

        sharps = (_KEYS + _MINOR).index(fifths) % 15 - 7
        respell = {} if not sharps else _SHARPS if sharps > 0 else {sharp: flat for flat, sharp in _SHARPS.items()}
        bar = measure()
        for row in track.get("notes") or ():
            start, length = (round(row[name] * bpm / 15_000_000) for name in ("start_us", "duration_us"))
            if start < cursor or length < 1:
                raise ValueError(f"{track['name']}: notes must follow one another, each a sixteenth or longer")
            for name, total in ((None, start - cursor), (row["note"], length)):
                pitch = name and re.fullmatch(r"([A-G])([#b]?)(-?[0-9])", name)
                if name and not pitch:
                    raise ValueError(f"invalid note: {name}")
                if pitch and pitch[1] + pitch[2] in respell:              # a black key is spelled on the signature's side
                    pitch = re.fullmatch(r"([A-G])([#b]?)(-?[0-9])", respell[pitch[1] + pitch[2]] + pitch[3])
                for piece in _pieces(total, 16 - cursor % 16):
                    if cursor and not cursor % 16:
                        bar = measure()
                    note = ET.SubElement(bar, "note")
                    if pitch:
                        written = ET.SubElement(note, "pitch")
                        ET.SubElement(written, "step").text = pitch[1]
                        if pitch[2]:
                            ET.SubElement(written, "alter").text = "1" if pitch[2] == "#" else "-1"
                        ET.SubElement(written, "octave").text = pitch[3]
                    else:
                        ET.SubElement(note, "rest")
                    ET.SubElement(note, "duration").text = str(piece)
                    if pitch and total != length:                      # a later piece of this note: tied to the one before
                        ET.SubElement(note, "tie", type="stop")
                    total, cursor = total - piece, cursor + piece
                    if pitch and total:
                        ET.SubElement(note, "tie", type="start")
                    ET.SubElement(note, "type").text = _TYPES[piece]
    result = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")
    read_score(result)
    return result


def read_score(text):
    """``{key, bpm, order, lyrics, tracks: [{name, voice, transpose, chords, loop, notes, text?}]}`` of MusicXML text.

    ``notes`` is ``[{note, value}]``: a name or None (a rest) and its note value (1, 2, 4, 8 or 16), a longer or dotted
    length as several, chord tones after the first and grace notes left out; ``text`` is what was typed, when the
    file keeps it. The XML is read by Ironmate's bounded parser: a DTD or entity declaration is refused.
    """
    if not isinstance(text, str):
        raise ValueError("MusicXML must be text")

    def child(node, *path):
        for name in path:
            node = node and xml_structure.child_element(node, None, name, required=False)
        return node

    def said(node, *path):
        node = child(node, *path)
        return None if node is None else "".join(
            part.data for part in node.childNodes if part.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)).strip()

    def typed(node):
        holder = child(node, "identification", "miscellaneous")
        return {field.getAttribute("name"): said(field) for field in xml_structure.element_children(holder)} if holder else {}

    def whole(value, label):
        if value is None or not re.fullmatch(r"-?[0-9]{1,4}", value):
            raise ValueError(f"MusicXML {label} must be a whole number")
        return int(value)

    with xml_structure.parse_xml_document(text.encode("utf-8")) as document:
        root = document.documentElement
        if root.tagName != "score-partwise":
            raise ValueError("expected a MusicXML score-partwise document")
        fifths, tempo, song, tracks = root.getElementsByTagName("fifths"), root.getElementsByTagName("sound"), typed(root), []
        minor = bool(fifths) and said(fifths[0].parentNode, "mode") == "minor"
        tempo = [float(node.getAttribute("tempo")) for node in tempo if re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,6})?", node.getAttribute("tempo"))]
        parts = {part.getAttribute("id"): part for part in xml_structure.element_children(root) if part.tagName == "part"}
        for entry in xml_structure.element_children(child(root, "part-list") or root):
            part = parts.get(entry.getAttribute("id")) if entry.tagName == "score-part" else None
            if part is None:
                continue
            kept, notes, divisions, transpose = typed(entry), [], 1, 0
            for bar in xml_structure.element_children(part):
                for item in xml_structure.element_children(bar):
                    if item.tagName == "attributes":
                        divisions = whole(said(item, "divisions"), "divisions") if child(item, "divisions") else divisions
                        transpose = whole(said(item, "transpose", "chromatic"), "transpose") if child(item, "transpose") else transpose
                    if item.tagName != "note" or child(item, "chord") or child(item, "grace"):
                        continue
                    pitch, name = child(item, "pitch") or child(item, "unpitched"), None
                    if pitch is not None:
                        tags = ("step", "alter", "octave") if pitch.tagName == "pitch" else ("display-step", None, "display-octave")
                        step, alter, octave = (said(pitch, tag) if tag else None for tag in tags)
                        name = f"{step}{ {None: '', '0': '', '1': '#', '-1': 'b'}.get(alter, '?')}{octave}"
                        if not re.fullmatch(r"[A-G][#b]?-?[0-9]", name):
                            raise ValueError(f"unsupported MusicXML pitch in {said(entry, 'part-name')}")
                    sixteenths = {name: size for size, name in _TYPES.items()}.get(said(item, "type")) if not child(item, "dot") else None
                    if sixteenths is None:
                        length = whole(said(item, "duration"), "duration") * 4
                        if divisions < 1 or length < divisions or length % divisions:
                            raise ValueError(f"unsupported MusicXML note length in {said(entry, 'part-name')}")
                        sixteenths = length // divisions
                    notes.extend({"note": name, "value": 16 // piece} for piece in _pieces(sixteenths))
            tracks.append({"name": said(entry, "part-name") or "", "voice": said(entry, "score-instrument", "instrument-name") or "",
                           "transpose": transpose, "chords": kept.get("chords") == "yes", "loop": kept.get("loop") == "yes", "notes": notes,
                           **({"text": kept["text"]} if kept.get("text") else {})})
        if not 1 <= len(tracks) <= 16:
            raise ValueError("expected 1..16 MusicXML parts")
        signature = whole(said(fifths[0]), "fifths") if fifths else 0
        if not -7 <= signature <= 7:
            raise ValueError("MusicXML fifths must be from -7 to 7")
        return {"key": (_MINOR if minor else _KEYS)[signature + 7], "bpm": min(300, max(30, round(tempo[0]))) if tempo else 120,
                "order": song.get("order") or "", "lyrics": song.get("lyrics") or "", "tracks": tracks}
