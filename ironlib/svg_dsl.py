"""SVG DSL v0 (L1): canonical text form for line drawings. Stdlib only.

A drawing is written as a small SVG subset. ``canonicalize`` turns any accepted
source into one fixed text form, so the same drawing always gives the same
string. This is the L1 check: canonical(canonical(x)) == canonical(x).

Accepted elements: svg (root), g, rect, circle, line, path, text.
Accepted attributes: only the ones listed in ATTRS. Anything else is an error.

Canonical rules:
- Root: xmlns is the SVG namespace (a missing xmlns is accepted and added);
  width and height are positive integers; viewBox must be exactly "0 0 WIDTH HEIGHT".
- Numbers: rounded to 2 decimals (half-even), trailing zeros removed, no
  "-0", integers without a decimal point. Canonical integer parts are limited
  to 1,024 digits to bound expansion of scientific notation.
- Colors: "none" or "#rrggbb" (lowercase; #rgb is expanded).
- Path: commands M L H V C S Q T Z and their lowercase forms only (no arcs).
  Tokens are joined with single spaces; numbers use the number rule.
  A path may also carry stroke-opacity (a number from 0 to 1, using the
  number rule), stroke-linecap (butt, round or square) and stroke-linejoin
  (miter, round or bevel), so visibility-graded strokes keep their grading.
- Text: the only child is character data. Whitespace runs collapse to one
  space; text is Unicode NFC. font-family must be one of FONT_STACKS.
- Attributes are sorted by name. Elements keep document order, one per line,
  indented two spaces. Comments and whitespace between elements are dropped.

Rejected: DOCTYPE, processing instructions, script, style, foreignObject,
image, use, transform, any namespace other than SVG, and any element or
attribute not listed above.

Warning only (not an error): width or height not a multiple of 8. This is the
recommended default, not a requirement.

Raster profile: ``rasterize`` draws a second, separate subset to pixels,
``(width, height, RGBA bytes)``, with the same number, color and namespace
rules: ``<svg>`` (viewBox, or width and height), ``<g>`` (translate only;
fill and fill-opacity inherited), ``<rect>`` (exact area), ``<circle>``,
``<ellipse>`` and ``<polygon>`` (4 x 4 samples a pixel), solid fills with
fill-opacity and opacity, ``<title>`` and ``<desc>``. Anything else raises
SvgDslError naming the element or attribute.

CLI::

    python ironlib/svg_dsl.py drawing.svg          # print canonical form
    python ironlib/svg_dsl.py drawing.svg --check  # exit 1 on any error
"""

from __future__ import annotations

import argparse, re, sys, unicodedata, xml.etree.ElementTree as ET
from dataclasses import dataclass, field; from decimal import Context, Decimal, DecimalException, InvalidOperation, ROUND_HALF_EVEN; from pathlib import Path; from xml.sax.saxutils import escape

VERSION = "0"
SVG_NS = "http://www.w3.org/2000/svg"
ELEMENTS = {"svg", "g", "rect", "circle", "line", "path", "text"}
ATTRS: dict[str, set[str]] = {
    "svg": {"width", "height", "viewBox", "xmlns"},
    "g": {"fill", "stroke", "stroke-width"},
    "rect": {"x", "y", "width", "height", "fill", "stroke", "stroke-width"},
    "circle": {"cx", "cy", "r", "fill", "stroke", "stroke-width"},
    "line": {"x1", "y1", "x2", "y2", "stroke", "stroke-width"},
    "path": {"d", "fill", "stroke", "stroke-width", "stroke-opacity", "stroke-linecap", "stroke-linejoin"},
    "text": {"x", "y", "font-family", "font-size", "fill", "text-anchor"},
}
NUMBER_ATTRS = {"width", "height", "x", "y", "cx", "cy", "r", "x1", "y1", "x2", "y2", "stroke-width", "font-size"}
COLOR_ATTRS = {"fill", "stroke"}
TEXT_ANCHORS = {"start", "middle", "end"}
STROKE_LINECAPS = {"butt", "round", "square"}
STROKE_LINEJOINS = {"miter", "round", "bevel"}
# Font families allowed for text. Meiryo first (the fleet's text face) with Noto Sans CJK JP (OFL), the family that
# fontconfig resolves where Meiryo is absent; "Noto Sans JP" falls back to a font without kana/kanji.
FONT_STACKS = {stack: stack for stack in ("Meiryo, Noto Sans CJK JP, sans-serif", "Noto Sans CJK JP", "Noto Sans CJK JP, sans-serif")}
DECIMALS = Decimal("0.01")
MAX_INTEGER_DIGITS = 1024
RECOMMENDED_MULTIPLE = 8

_NUM = r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?"
_PATH_TOKEN = re.compile(r"[\s,]*(?P<t>[MmLlHhVvCcSsQqTtZz]|" + _NUM + r")")
_PATH_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "Z": 0}
_HEX = re.compile(r"#(?P<h>[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")


class SvgDslError(ValueError):
    """Raised by canonicalize when the source breaks a v0 rule."""


@dataclass
class Result:
    canonical: str | None
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _local(tag: str) -> str:
    if not tag.startswith("{"):
        return tag
    ns, _, name = tag[1:].partition("}")
    return name if ns == SVG_NS else "!" + tag


def _number(raw: str) -> Decimal:
    """Parse a finite decimal without expanding an unbounded exponent."""
    try:
        d = Decimal(raw)
    except InvalidOperation as exc:
        raise SvgDslError(f"bad number {raw!r}") from exc
    if not d.is_finite():
        raise SvgDslError(f"non-finite number {raw!r}")
    if d and d.adjusted() >= MAX_INTEGER_DIGITS:
        raise SvgDslError(f"number exceeds {MAX_INTEGER_DIGITS} integer digits")
    return d


def fmt_num(raw: str) -> str:
    """Round half-even to two decimals independently of the ambient context.

    The integer-part limit bounds canonical expansion, including root sizes.
    Very small finite values round directly to zero without exponent expansion.
    """
    d = _number(raw)
    if not d or d.adjusted() < -3:
        return "0"
    context = Context(prec=MAX_INTEGER_DIGITS + 3, rounding=ROUND_HALF_EVEN,
                      Emin=-MAX_INTEGER_DIGITS, Emax=MAX_INTEGER_DIGITS)
    try:
        q = d.quantize(DECIMALS, context=context)
    except DecimalException as exc:
        raise SvgDslError("number cannot be represented at two decimal places") from exc
    if q == 0:
        return "0"
    if q.adjusted() >= MAX_INTEGER_DIGITS:
        raise SvgDslError(f"rounded number exceeds {MAX_INTEGER_DIGITS} integer digits")
    return format(q, "f").rstrip("0").rstrip(".")


def _color(raw: str) -> str:
    if raw == "none":
        return raw
    m = _HEX.fullmatch(raw.strip())
    if not m:
        raise SvgDslError(f"color must be none or #rgb/#rrggbb, got {raw!r}")
    h = m.group("h").lower()
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return "#" + h


def _path(raw: str) -> str:
    tokens: list[str] = []
    pos = 0
    text = raw.strip()
    while pos < len(text):
        m = _PATH_TOKEN.match(text, pos)
        if not m:
            raise SvgDslError(f"bad path data near {text[pos:pos + 12]!r}")
        tokens.append(m.group("t"))
        pos = m.end()
    if not tokens or tokens[0] not in ("M", "m"):
        raise SvgDslError("path must start with M or m")
    out: list[str] = []
    cmd = None
    args: list[str] = []
    needs_group = False
    for t in tokens:
        if t.upper() in _PATH_ARGS:
            if cmd is not None and (args or needs_group):
                raise SvgDslError(f"command {cmd} has wrong argument count")
            cmd = t
            out.append(t)
            args = []
            needs_group = _PATH_ARGS[t.upper()] != 0
            if _PATH_ARGS[t.upper()] == 0:
                cmd = None
            continue
        if cmd is None:
            raise SvgDslError("number before any path command")
        value = fmt_num(t)
        args.append(value)
        out.append(value)
        if len(args) == _PATH_ARGS[cmd.upper()]:
            args = []
            needs_group = False
            if cmd.upper() == "M":
                cmd = "L" if cmd == "M" else "l"
    if cmd is not None and (args or needs_group):
        raise SvgDslError("path ends in an incomplete command")
    return " ".join(out)


def _text_value(raw: str) -> str:
    return " ".join(unicodedata.normalize("NFC", raw).split())


def _attr(el_name: str, key: str, raw: str) -> str:
    if key in NUMBER_ATTRS:
        return fmt_num(raw.strip())
    if key in COLOR_ATTRS:
        return _color(raw.strip())
    if key == "d":
        return _path(raw)
    if key == "stroke-opacity":
        if not 0 <= _number(raw.strip()) <= 1:
            raise SvgDslError(f"stroke-opacity must be from 0 to 1, got {raw!r}")
        return fmt_num(raw.strip())
    if key == "stroke-linecap":
        if raw.strip() not in STROKE_LINECAPS:
            raise SvgDslError(f"stroke-linecap must be butt, round or square, got {raw!r}")
        return raw.strip()
    if key == "stroke-linejoin":
        if raw.strip() not in STROKE_LINEJOINS:
            raise SvgDslError(f"stroke-linejoin must be miter, round or bevel, got {raw!r}")
        return raw.strip()
    if key == "text-anchor":
        if raw.strip() not in TEXT_ANCHORS:
            raise SvgDslError(f"text-anchor must be start, middle or end, got {raw!r}")
        return raw.strip()
    if key == "font-family":
        norm = ", ".join(p.strip().strip("'\"") for p in raw.split(","))
        if norm not in FONT_STACKS:
            raise SvgDslError(f"font-family not allowed: {norm!r}")
        return FONT_STACKS[norm]
    if key == "viewBox":
        return " ".join(fmt_num(p) for p in raw.split())
    if key == "xmlns":
        return SVG_NS
    raise SvgDslError(f"unhandled attribute {key}")


def _check_element(el: ET.Element, errors: list[str]) -> None:
    name = _local(el.tag)
    if name not in ELEMENTS:
        errors.append(f"element not allowed: {name}")
        return
    allowed = ATTRS[name]
    for key in el.attrib:
        local_key = key if not key.startswith("{") else "!" + key
        if local_key not in allowed:
            errors.append(f"attribute not allowed on {name}: {local_key}")
    if name == "text":
        if len(el):
            errors.append("text may not contain elements")
    else:
        if el.text and el.text.strip():
            errors.append(f"{name} may not contain text")
    for child in el:
        _check_element(child, errors)


def _attrs_out(name: str, el: ET.Element, errors: list[str]) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    if name == "svg":
        # The parser moves xmlns into the tag name, so the canonical form adds it back.
        out.append(("xmlns", SVG_NS))
    for key, raw in el.attrib.items():
        if key.startswith("{") or key not in ATTRS[name]:
            continue
        try:
            out.append((key, _attr(name, key, raw)))
        except SvgDslError as exc:
            errors.append(f"{name}.{key}: {exc}")
    return sorted(out)


def _write(el: ET.Element, depth: int, lines: list[str], errors: list[str]) -> None:
    name = _local(el.tag)
    pad = "  " * depth
    attrs = _attrs_out(name, el, errors)
    attr_text = "".join(f' {k}="{escape(v, {chr(34): "&quot;"})}"' for k, v in attrs)
    if name == "text":
        content = escape(_text_value(el.text or ""))
        lines.append(f"{pad}<text{attr_text}>{content}</text>")
        return
    children = list(el)
    if not children:
        lines.append(f"{pad}<{name}{attr_text}/>")
        return
    lines.append(f"{pad}<{name}{attr_text}>")
    for child in children:
        _write(child, depth + 1, lines, errors)
    lines.append(f"{pad}</{name}>")


def _root_checks(root: ET.Element, errors: list[str], warnings: list[str]) -> None:
    if _local(root.tag) != "svg":
        errors.append("root element must be svg")
        return
    for key in ("width", "height", "viewBox"):
        if key not in root.attrib:
            errors.append(f"svg root needs {key}")
    dims: list[int] = []
    for key in ("width", "height"):
        try:
            d = _number(root.attrib.get(key, "x").strip())
        except SvgDslError as exc:
            errors.append(f"{key}: {exc}")
            return
        if not d.is_finite() or d <= 0 or d != d.to_integral_value():
            errors.append(f"{key} must be a positive integer")
            return
        dims.append(int(d))
    w, h = dims
    if "viewBox" in root.attrib:
        try:
            vb = " ".join(fmt_num(p) for p in root.attrib["viewBox"].split())
        except SvgDslError as exc:
            errors.append(f"viewBox: {exc}")
            return
        if vb != f"0 0 {w} {h}":
            errors.append(f"viewBox must be '0 0 {w} {h}', got {vb!r}")
    if w % RECOMMENDED_MULTIPLE or h % RECOMMENDED_MULTIPLE:
        warnings.append(f"size {w}x{h} is not a multiple of {RECOMMENDED_MULTIPLE} (recommended)")


def analyze(source: str) -> Result:
    """Check a source against v0 and return the canonical form if it passes."""
    errors: list[str] = []
    warnings: list[str] = []
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", source, count=1)
    if re.search(r"<!DOCTYPE", body, re.I) or "<?" in body:
        return Result(None, ["DOCTYPE and processing instructions are not allowed"])
    try:
        root = ET.fromstring(source)
    except ET.ParseError as exc:
        return Result(None, [f"XML parse error: {exc}"])
    _root_checks(root, errors, warnings)
    _check_element(root, errors)
    if errors:
        return Result(None, errors, warnings)
    lines: list[str] = []
    _write(root, 0, lines, errors)
    if errors:
        return Result(None, errors, warnings)
    canonical = "\n".join(lines) + "\n"
    return Result(canonical, errors, warnings)


def canonicalize(source: str) -> str:
    """Return the canonical v0 text, or raise SvgDslError listing every problem."""
    result = analyze(source)
    if not result.ok:
        raise SvgDslError("; ".join(result.errors))
    assert result.canonical is not None
    return result.canonical


def is_idempotent(source: str) -> bool:
    """L1 property: canonical text canonicalizes to itself."""
    first = canonicalize(source)
    return canonicalize(first) == first



# 🖨️ Raster profile: a small, safe part of SVG drawn to pixels (moved from PySaiyanWeBoo's svg_rasterize, #451).
_RASTER_REASONS = {
    "path": "path data (lines/curves/arcs) is not supported",
    "line": "strokes are not supported", "polyline": "strokes are not supported",
    "linearGradient": "gradients are not supported", "radialGradient": "gradients are not supported",
    "pattern": "patterns are not supported", "style": "CSS is not supported",
    "script": "scripts are not allowed", "image": "embedded/external images are not supported",
    "use": "references (<use>) are not supported", "text": "text needs fonts and is not supported",
    "foreignObject": "foreign content is not supported", "filter": "filters are not supported",
    "mask": "masks are not supported", "clipPath": "clip paths are not supported",
    "defs": "definitions are not supported", "symbol": "symbols are not supported",
}
RASTER_ATTRS: dict[str, set[str]] = {
    "svg": {"width", "height", "viewBox", "version", "shape-rendering", "preserveAspectRatio"},
    "g": {"transform", "fill", "fill-opacity", "id"},
    **{name: attrs | {"fill", "fill-opacity", "opacity", "id", "stroke"} for name, attrs in (
        ("rect", {"x", "y", "width", "height", "rx", "ry"}), ("circle", {"cx", "cy", "r"}),
        ("ellipse", {"cx", "cy", "rx", "ry"}), ("polygon", {"points"}))},
}


def _raster_num(value: str | None, what: str) -> float:
    """A number by the DSL's own rule (``_NUM``, bounded by ``_number``), with an optional ``px``."""
    match = re.fullmatch(r"\s*(" + _NUM + r")(?:px)?\s*", value or "", re.ASCII)
    if not match:
        raise SvgDslError(f"{what}: unsupported number {value!r} (plain numbers or px only)")
    return float(_number(match.group(1)))


def _raster_rgb(value: str | None) -> tuple[int, int, int] | None:
    if value is None:
        return (0, 0, 0)  # SVG default fill is black
    value = value.strip()
    if value.startswith("url("):
        raise SvgDslError("gradient/pattern fills (url(...)) are not supported")
    try:
        color = _color(value)
    except SvgDslError as exc:
        raise SvgDslError(f"unsupported fill: {exc}") from None
    return None if color == "none" else tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _raster_opacity(value: str | None, what: str) -> float:
    number = 1.0 if value is None else _raster_num(value, what)
    if not 0 <= number <= 1:
        raise SvgDslError(f"{what} must be between 0 and 1")
    return number


def _raster_name(tag: str) -> str:
    name = _local(tag)
    if name.startswith("!"):
        raise SvgDslError(f"foreign namespace element {tag!r} is not supported")
    return name


def _raster_check(name: str, el: ET.Element) -> None:
    for key, value in el.attrib.items():
        if key.startswith("{"):
            raise SvgDslError(f"namespaced attribute {key!r} on <{name}> is not supported")
        if key not in RASTER_ATTRS[name]:
            reason = "CSS is not supported" if key in ("style", "class") else "not supported"
            raise SvgDslError(f"attribute {key!r} on <{name}>: {reason}")
        if key == "stroke" and value.strip() != "none":
            raise SvgDslError("strokes are not supported (stroke must be none)")
        if key in ("rx", "ry") and name == "rect" and _raster_num(value, key):
            raise SvgDslError("rounded rect corners (rx/ry) are not supported")


def _raster_shapes(el: ET.Element, dx: float, dy: float, fill, fill_opacity, out: list, depth: int) -> None:
    if depth <= 0:
        raise SvgDslError("groups are nested too deeply")
    for child in el:
        name = _raster_name(child.tag)
        if name in ("title", "desc"):
            continue
        if name in _RASTER_REASONS:
            raise SvgDslError(f"<{name}>: {_RASTER_REASONS[name]}")
        if name not in RASTER_ATTRS or name == "svg":
            raise SvgDslError(f"unsupported SVG element <{name}>")
        _raster_check(name, child)
        a = child.attrib
        if name == "g":
            tx = ty = 0.0
            if "transform" in a:
                match = re.fullmatch(r"\s*translate\(\s*([^,\s)]+)(?:[\s,]+([^,\s)]+))?\s*\)\s*", a["transform"], re.ASCII)
                if not match:
                    raise SvgDslError('only transform="translate(x[,y])" is supported on <g>')
                tx, ty = _raster_num(match.group(1), "translate"), _raster_num(match.group(2) or "0", "translate")
            _raster_shapes(child, dx + tx, dy + ty, a.get("fill", fill), a.get("fill-opacity", fill_opacity), out, depth - 1)
            continue
        rgb = _raster_rgb(a.get("fill", fill))
        alpha = (_raster_opacity(a.get("fill-opacity", fill_opacity), "fill-opacity")
                 * _raster_opacity(a.get("opacity"), "opacity"))
        if name == "rect":
            geom = ("rect", _raster_num(a.get("x", "0"), "x") + dx, _raster_num(a.get("y", "0"), "y") + dy,
                    _raster_num(a.get("width"), "width"), _raster_num(a.get("height"), "height"))
            if geom[3] < 0 or geom[4] < 0:
                raise SvgDslError("negative rect size")
        elif name == "circle":
            r = _raster_num(a.get("r"), "r")
            geom = ("ellipse", _raster_num(a.get("cx", "0"), "cx") + dx, _raster_num(a.get("cy", "0"), "cy") + dy, r, r)
        elif name == "ellipse":
            geom = ("ellipse", _raster_num(a.get("cx", "0"), "cx") + dx, _raster_num(a.get("cy", "0"), "cy") + dy,
                    _raster_num(a.get("rx"), "rx"), _raster_num(a.get("ry"), "ry"))
        else:
            values = [_raster_num(v, "points") for v in re.split(r"[\s,]+", a.get("points", "").strip()) if v]
            if len(values) < 6 or len(values) % 2:
                raise SvgDslError("polygon needs at least 3 x,y points")
            geom = ("polygon", [(values[i] + dx, values[i + 1] + dy) for i in range(0, len(values), 2)])
        if rgb is not None and alpha > 0:
            out.append((geom, rgb, alpha))


def _raster_inside(geom, x: float, y: float) -> bool:
    if geom[0] == "ellipse":
        _, cx, cy, rx, ry = geom
        return rx > 0 and ry > 0 and ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1
    points, hit = geom[1], False  # even-odd ray casting
    for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            hit = not hit
    return hit


def _raster_coverage(geom, width: int, height: int, sx: float, sy: float, ox: float, oy: float) -> dict:
    """{(px, py): fraction} for one shape in pixel space: rectangles by exact area, the rest by 4 x 4 samples."""
    cov = {}
    if geom[0] == "rect":
        _, x, y, w, h = geom
        x0, x1, y0, y1 = (x - ox) * sx, (x + w - ox) * sx, (y - oy) * sy, (y + h - oy) * sy
        for py in range(max(0, int(y0)), min(height, int(y1) + 1)):
            fy = min(y1, py + 1) - max(y0, py)
            for px in range(max(0, int(x0)), min(width, int(x1) + 1)):
                fx = min(x1, px + 1) - max(x0, px)
                if fx > 0 and fy > 0:
                    cov[(px, py)] = fx * fy
        return cov
    for py in range(height):
        for px in range(width):
            hits = sum(_raster_inside(geom, (px + (i + 0.5) / 4) / sx + ox, (py + (j + 0.5) / 4) / sy + oy)
                       for j in range(4) for i in range(4))
            if hits:
                cov[(px, py)] = hits / 16
    return cov


def rasterize(data: str | bytes, width: int | None = None, *, max_bytes: int = 1024 * 1024,
              max_pixels: int = 1024 * 1024, max_depth: int = 256) -> tuple[int, int, bytes]:
    """Draw the raster profile (see the module docstring) as ``(width, height, RGBA bytes)``, straight alpha.

    The size is ``width`` (the height keeps the viewBox's shape) or the viewBox's own, rounded. Anything outside
    the profile, a DOCTYPE/ENTITY, more than ``max_bytes``, ``max_pixels`` or ``max_depth`` raises SvgDslError.
    """
    if isinstance(data, str):
        data = data.encode("utf-8")
    if len(data) > max_bytes:
        raise SvgDslError(f"SVG exceeds {max_bytes} bytes")
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise SvgDslError("DOCTYPE/ENTITY declarations are not allowed")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise SvgDslError(f"invalid XML: {exc}") from None
    if _raster_name(root.tag) != "svg":
        raise SvgDslError("root element must be <svg>")
    _raster_check("svg", root)
    if "viewBox" in root.attrib:
        parts = [_raster_num(v, "viewBox") for v in re.split(r"[\s,]+", root.attrib["viewBox"].strip())]
        if len(parts) != 4:
            raise SvgDslError("viewBox needs 4 numbers")
        ox, oy, vw, vh = parts
    else:
        ox = oy = 0.0
        if "width" not in root.attrib or "height" not in root.attrib:
            raise SvgDslError("<svg> needs a viewBox or both width and height")
        vw, vh = _raster_num(root.attrib.get("width"), "width"), _raster_num(root.attrib.get("height"), "height")
    if vw <= 0 or vh <= 0:
        raise SvgDslError("viewBox/width/height must be positive")
    out_w = round(vw) if width is None else width
    if type(out_w) is not int or out_w < 1:
        raise SvgDslError("width must be a positive integer")
    out_h = max(1, round(vh * out_w / vw))
    if out_w * out_h > max_pixels:
        raise SvgDslError(f"raster {out_w}x{out_h} exceeds {max_pixels} pixels")
    shapes: list = []
    _raster_shapes(root, 0.0, 0.0, None, None, shapes, max_depth)
    sx, sy = out_w / vw, out_h / vh
    acc = [[0.0, 0.0, 0.0, 0.0] for _ in range(out_w * out_h)]  # premultiplied RGBA, 0..1
    for geom, rgb, alpha in shapes:
        for (px, py), frac in _raster_coverage(geom, out_w, out_h, sx, sy, ox, oy).items():
            a = alpha * min(1.0, frac)
            cell = acc[py * out_w + px]
            for k in range(3):
                cell[k] = rgb[k] / 255 * a + cell[k] * (1 - a)
            cell[3] = a + cell[3] * (1 - a)
    out = bytearray()
    for r, g, b, a in acc:
        alpha = round(a * 255)
        out += bytes((round(r / a * 255), round(g / a * 255), round(b / a * 255), alpha)) if alpha else bytes(4)
    return out_w, out_h, bytes(out)

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    result = analyze(args.file.read_text(encoding="utf-8"))
    for w in result.warnings:
        print(f"warning: {w}", file=sys.stderr)
    if not result.ok:
        for e in result.errors:
            print(f"error: {e}", file=sys.stderr)
        return 1
    if not args.check:
        sys.stdout.write(result.canonical or "")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
