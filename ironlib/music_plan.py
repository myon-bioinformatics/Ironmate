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

DIAL_CSS = (
    # A rotary dial over a range input: the input keeps the value, the keys, the form and the accessibility; the dial is the drawing and the drag.
    ".ui-dial{position:relative;display:inline-block;width:48px;height:48px;border-radius:50%;border:2px solid var(--ui-border);background:var(--ui-panel);"
    "box-sizing:border-box;touch-action:none;cursor:grab;vertical-align:middle}.ui-dial[data-ui-dial-drag]{cursor:grabbing}"
    ".ui-dial::after{content:\"\";position:absolute;left:50%;top:4px;width:4px;height:16px;border-radius:2px;background:var(--ui-accent);"
    "transform-origin:50% 18px;transform:translateX(-50%) rotate(var(--ui-dial-angle,-135deg))}"
    ".ui-dial>input{position:absolute;inset:0;width:100%;height:100%;margin:0;opacity:0;pointer-events:none}"
    ".ui-dial:focus-within{outline:2px solid var(--ui-accent);outline-offset:2px}")

DIAL_JS = r"""/* A rotary dial over a range input (dial_html): drag around its centre, turn the wheel, or use the range's own keys. Value and events stay the input's. */
export function dialAngle(value,min,max){const span=max-min;const t=span>0?(Number(value)-min)/span:0;return -135+270*Math.min(1,Math.max(0,t))}
export function dialValue(angle,min,max,step){const t=(Math.min(135,Math.max(-135,angle))+135)/270,raw=min+t*(max-min),s=step>0?step:1;
 const v=min+Math.round((raw-min)/s)*s;return Math.min(max,Math.max(min,Number(v.toFixed(6))))}
export function bindDial(root=document){
 for(const dial of root.querySelectorAll("[data-ui-dial]")){const input=dial.querySelector('input[type="range"]');if(!input||dial.dataset.uiDialBound)continue;dial.dataset.uiDialBound="";
  const num=k=>Number(input[k])||0,paint=()=>dial.style.setProperty("--ui-dial-angle",dialAngle(input.value,num("min"),num("max"))+"deg");
  const turn=(x,y)=>{const r=dial.getBoundingClientRect(),a=Math.atan2(x-(r.left+r.width/2),(r.top+r.height/2)-y)*180/Math.PI;
   const v=dialValue(a,num("min"),num("max"),Number(input.step)||0);if(String(v)===input.value)return;input.value=v;input.dispatchEvent(new Event("input",{bubbles:true}));input.dispatchEvent(new Event("change",{bubbles:true}))};
  dial.addEventListener("pointerdown",e=>{if(e.button)return;e.preventDefault();dial.setPointerCapture(e.pointerId);dial.dataset.uiDialDrag="";input.focus({preventScroll:true});turn(e.clientX,e.clientY)});
  dial.addEventListener("pointermove",e=>{if("uiDialDrag"in dial.dataset)turn(e.clientX,e.clientY)});
  for(const t of["pointerup","pointercancel","lostpointercapture"])dial.addEventListener(t,()=>{delete dial.dataset.uiDialDrag});
  dial.addEventListener("wheel",e=>{e.preventDefault();e.deltaY<0?input.stepUp():input.stepDown();input.dispatchEvent(new Event("input",{bubbles:true}));input.dispatchEvent(new Event("change",{bubbles:true}))},{passive:false});
  input.addEventListener("input",paint);paint()}}
if(typeof document!=="undefined")bindDial();
"""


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
    are the ones the composer shows. JS: ``arrangeSong`` (studio-audio.js), the same rows."""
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
    """🎵 ``song_arrangement``'s parts arpeggiated in the major ``key`` (C D E F G A B) at ``bpm`` (30–300), one chord tone each
    eighth note from middle C: roman numerals (``I``–``VII`` major, ``i``–``vii`` minor, ``dim`` / ``°``, ``7``). Returns
    ``{"notes": [{"hz", "start", "duration"}], "starts": [...]}`` in seconds (``starts``: where each part begins, to light it
    while it plays). JS: ``planSong`` (studio-audio.js), the same numbers."""
    tonic = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}.get(key) if isinstance(key, str) else None
    if tonic is None or type(bpm) is not int or not 30 <= bpm <= 300:
        raise ValueError("キーまたはBPMを確認してください。")
    scale, degrees, interval = (0, 2, 4, 5, 7, 9, 11), ("I", "II", "III", "IV", "V", "VI", "VII"), 30 / bpm
    notes: list[dict[str, float]] = []
    starts = []
    for part in parts:
        starts.append(len(notes) * interval)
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
                notes.append({"hz": 440 * 2 ** ((midi - 69) / 12), "start": len(notes) * interval, "duration": interval * 0.85})
    return {"notes": notes, "starts": starts}
