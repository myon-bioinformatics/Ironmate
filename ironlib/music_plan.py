"""🎵 A song's arrangement: its named parts put in playing order; no player, clock, UI or dependencies.

Transferred from PySaiyanWeBoo at c4fd230e6aa70687638994ec5d043f788b7314cb. The note arithmetic (note and key names,
frequencies, the timed score of typed notes and of chord degrees) lives in SciSeqInfSuites ``ssislib.signal``
(``note_plan``, ``chord_plan``); a browser page calls both in Python (Pyodide), so there is no JavaScript twin.
"""
from __future__ import annotations

import re
from typing import Any


def song_arrangement(parts_text: str, order_text: str) -> list[dict[str, Any]]:
    """🎵 A song's parts in playing order. ``parts_text`` names each part's chords, one part a line (``Aメロ = I V vi IV``);
    ``order_text`` lists part names (``Aメロ サビ サビ``). At most 32 chords in all. Returns ``[{"name", "chords"}]``; the messages
    are the ones the composer shows. SSIS's ``chord_plan`` takes these rows and gives them pitch and time."""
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
