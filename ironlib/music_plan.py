"""Music note and arrangement planning; no player, clock, UI or dependencies.\n\nTransferred from PySaiyanWeBoo at c4fd230e6aa70687638994ec5d043f788b7314cb.
JavaScript counterpart: music_plan.mjs.
"""
from __future__ import annotations

import re
from typing import Any

_NATURALS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse_notes(text: str) -> list[str]:
    """Note tokens like ``C3 d3 F#3 Gb3`` (letter, optional # b ♯ ♭, one octave digit, separated by spaces or commas) as ``C3 D3 F♯3 G♭3``."""
    notes = []
    for token in re.split(r"[ \t\r\n\f\v,]+", text):
        if not token:
            continue
        match = re.fullmatch(r"([A-Ga-g])([#b♯♭]?)(-?[0-9])", token)
        if not match:
            raise ValueError(f"invalid note: {token}")
        notes.append(match.group(1).upper() + {"#": "♯", "b": "♭"}.get(match.group(2), match.group(2)) + match.group(3))
    return notes


def _bounded_int(value: Any, label: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} must be an integer from {low} to {high}")
    return value


def studio_audio_plan(text: str, bpm: int = 120, note_unit: int = 8) -> list[dict[str, Any]]:
    """Bounded monophonic score in integer microseconds; no audio dependency."""
    _bounded_int(bpm, "bpm", 30, 300)
    if type(note_unit) is not int or note_unit not in (4, 8):
        raise ValueError("note_unit must be 4 or 8")
    if not isinstance(text, str) or len(text) > 8192:
        raise ValueError("notes must be at most 8192 characters")
    notes = parse_notes(text)
    if not 1 <= len(notes) <= 256:
        raise ValueError("provide 1..256 notes")
    duration = (240_000_000 + bpm * note_unit // 2) // (bpm * note_unit)
    result = []
    for i, note in enumerate(notes):
        match = re.fullmatch(r"([A-G])([♯♭]?)(-?[0-9])", note)
        letter, accidental, octave = match.groups()
        midi = (int(octave) + 1) * 12 + _NATURALS[letter] + {"": 0, "♯": 1, "♭": -1}[accidental]
        if not 0 <= midi <= 127:
            raise ValueError("notes must be within MIDI 0..127")
        result.append({"note": note.replace("♯", "#").replace("♭", "b"), "midi": midi,
                       "start_us": i * duration, "duration_us": duration})
    return result


def song_arrangement(parts_text: str, order_text: str) -> list[dict[str, Any]]:
    """🎵 A song's parts in playing order. ``parts_text`` names each part's chords, one part a line (``Aメロ = I V vi IV``);
    ``order_text`` lists part names (``Aメロ サビ サビ``). At most 32 chords in all. Returns ``[{"name", "chords"}]``; the messages
    are the ones the composer shows. JS: ``arrangeSong`` (music_plan.mjs), the same rows."""
    parts: dict[str, list[str]] = {}
    for line in (line for line in parts_text.split("\n") if line.strip()):
        match = re.fullmatch(r"\s*([^\s=]+)\s*=\s*([^=]+)", line)
        if not match or not match[2].strip():
            raise ValueError("パート名 = コード進行 の形で入力してください。")
        if match[1] in parts:
            raise ValueError("同じパート名があります: " + match[1])
        parts[match[1]] = match[2].split()
    arrangement, chord_count = [], 0
    for name in order_text.split() or [""]:
        if name not in parts:
            raise ValueError("曲順のパートを確認してください: " + name)
        chord_count += len(parts[name])
        if chord_count > 32:
            raise ValueError("曲全体を32コード以内にしてください。")
        arrangement.append({"name": name, "chords": parts[name]})
    return arrangement


def song_audio_plan(parts: list[dict[str, Any]], key: str, bpm: int) -> dict[str, Any]:
    """🎵 ``song_arrangement``'s parts arpeggiated in the major ``key`` (any of the octave's twelve: C D♭ D E♭ E F G♭ G A♭ A B♭ B;
    ``b`` / ``#`` / ``♯`` spell them too, C♯ = D♭) at ``bpm`` (30–300), one chord tone each
    eighth note from middle C: roman numerals (``I``–``VII`` major, ``i``–``vii`` minor, ``dim`` / ``°``, ``7``). Returns
    ``{"notes": [{"note", "start_us", "duration_us"}], "starts_us": [...]}`` in integer microseconds (``note`` is frequency
    in Hz; ``starts_us`` marks each part). Start times are rounded from the absolute beat index, not accumulated rounded steps.
    The 85% articulation is applied before rounding. JS: ``planSong`` (music_plan.mjs), the same contract."""
    match = re.fullmatch(r"([A-G])([#b♯♭]?)", key) if isinstance(key, str) else None
    tonic = (_NATURALS[match[1]] + {"": 0, "#": 1, "♯": 1, "b": -1, "♭": -1}[match[2]]) % 12 if match else None
    if tonic is None or type(bpm) is not int or not 30 <= bpm <= 300:
        raise ValueError("キーまたはBPMを確認してください。")
    scale, degrees = (0, 2, 4, 5, 7, 9, 11), ("I", "II", "III", "IV", "V", "VI", "VII")
    notes: list[dict[str, int | float]] = []
    starts_us = []
    duration_us = (25_500_000 + bpm // 2) // bpm

    def start_us(index: int) -> int:
        return (index * 30_000_000 + bpm // 2) // bpm
    for part in parts:
        starts_us.append(start_us(len(notes)))
        for chord in part["chords"]:
            match = re.fullmatch(r"([IViv]+)(dim|°)?(7)?", chord)
            roman = match[1] if match else ""
            if roman.upper() not in degrees or roman not in (roman.upper(), roman.lower()):
                raise ValueError("未対応のコード: " + chord)
            diminished = bool(match[2])
            intervals = [0, 3 if diminished or roman == roman.lower() else 4, 6 if diminished else 7]
            if match[3]:
                intervals.append(9 if diminished else 10)
            for semitones in intervals:
                midi = 60 + tonic + scale[degrees.index(roman.upper())] + semitones
                notes.append({"note": 440 * 2 ** ((midi - 69) / 12), "start_us": start_us(len(notes)),
                              "duration_us": duration_us})
    return {"notes": notes, "starts_us": starts_us}
