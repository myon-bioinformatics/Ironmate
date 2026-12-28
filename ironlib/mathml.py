"""Bounded presentation MathML for native browser rendering, not a TeX engine."""
from __future__ import annotations

import re
from functools import lru_cache
from math import isfinite
from pathlib import Path
from unicodedata import combining, normalize
from xml.etree import ElementTree as ET

_NAMESPACE = "http://www.w3.org/1998/Math/MathML"
_TOKENS = frozenset(("mi", "mn", "mo", "mtext"))
_ARITY = {"mfrac": 2, "msup": 2, "msub": 2, "mroot": 2, "munder": 2,
          "mover": 2, "msubsup": 3, "munderover": 3}
_GROUPS = frozenset(("math", "mrow", "msqrt", "mtable", "mtr", "mtd"))
_TABLE_CHILD = {"mtable": "mtr", "mtr": "mtd"}
_MAX_BYTES = 16384
_MAX_NODES = 256
_MAX_DEPTH = 24
# The one presentation attribute a token may carry. Chrome draws this
# text decoration; menclose is in the MathML vocabulary and is not drawn.
_STRIKE = "text-decoration:line-through"
# The one class a text token may carry: a unit, for the host's stylesheet to tell from numbers and names.
_UNIT = "md-unit"
_TOKEN_LOOKS = ({"style": _STRIKE}, {"class": _UNIT}, {"class": _UNIT, "style": _STRIKE})


def mathml_fence_html(source: str) -> str:
    """Validate a small presentation subset and emit native display MathML.

    The source is XML, or the nested notation (one tag per line, children
    indented) that xml_structure reads for any XML vocabulary.
    No arbitrary attributes, foreign markup, URL, DTD, entity declaration,
    processing instruction, script or layout engine. XML syntax and escaping
    are delegated to ElementTree; math typography belongs to the browser.
    """
    return _render_math(_parse_mathml(source))




@lru_cache(maxsize=1)
def _notation():
    """📖 TaxOntOy's table of written forms (``math-notation.toon``, a fixed-SHA copy beside this file), read once.

    The names typed after a backslash and the raised and lowered characters are that table's; nothing of it is
    repeated here. Returns ``(words, accents, raised, lowered, functions)``: the first two by name, the next two as
    translations, then the names that are functions (``ln``, ``sin``).
    """
    from .json_structure import parse_toon

    table = parse_toon(Path(__file__).with_name("math-notation.toon").read_text(encoding="utf-8"))
    if not isinstance(table, dict) or table.get("schema") != "taxontoy-math-notation/1":
        raise ValueError("unexpected math notation table")
    words = {row["name"]: row["char"] for row in table["symbols"] if row["kind"] != "accent"}
    accents = {row["name"]: row["char"] for row in table["symbols"] if row["kind"] == "accent"}
    raised, lowered = ({ord(row["plain"]): row[form] for row in table["scripts"] if row[form]} for form in ("raised", "lowered"))
    functions = frozenset(row["char"] for row in table["symbols"] if row["kind"] == "function")
    return words, accents, raised, lowered, functions


_SPACED = frozenset("=+-−±×÷·<>≤≥≠≈≒≡∝→←↔⇒⇔⇌∈∉⊂⊆∪∩")


def mathml_text(source: str, unit=str) -> str:
    """🖥️ The same validated MathML as one line of plain text for a terminal.

    The fence contract is checked first (the same subset and limits as
    mathml_fence_html). Fractions read a/b, scripts use Unicode super- and
    subscripts where every character has one (otherwise ^(…) and _(…)), roots
    read √, and a table reads [a b; c d]. ``unit`` draws each token marked as a unit
    (a terminal color); it does not change the layout. Not a typesetter or a TeX converter.
    """
    root = ET.fromstring(_render_math(_parse_mathml(source)))

    def tag(node):
        return node.tag.rsplit("}", 1)[-1]

    def plain(text):   # private-use marks hold a unit's place until the line is laid out
        return text.replace("\ue000", "").replace("\ue001", "")

    def enclosed(shown):   # (a+b), not (a)/(b)
        depth = 0
        for index, char in enumerate(shown):
            depth += (char in "([") - (char in ")]")
            if not depth:
                return index == len(shown) - 1 > 0
        return False

    def group(text, below=False):
        shown = plain(text)
        name, opened, inner = shown.partition("(")   # ln(2)/T: a name with its argument is one operand too
        applied = opened and name.isalnum() and inner.endswith(")") and not set("()") & set(inner[:-1])
        word = shown.isalnum() and not (below and re.match(r"\d+[^\W\d]", shown))   # T1, 12; under a bar not the 2s of 10/(2s)
        return text if len(shown) == 1 or word or enclosed(shown) or applied else f"({text})"

    def group_operand(node, text):
        # A root or script attaches to the whole operand, not its printed token.
        while tag(node) == "mrow" and len(node) == 1:
            node = node[0]
        text = text.strip()
        if tag(node) in _TOKENS or tag(node) == "mtable":
            return group(text)
        kids = list(node)   # a row already drawn inside its own parentheses is one operand as written
        if (tag(node) == "mrow" and len(kids) >= 2 and all(tag(kid) == "mo" for kid in (kids[0], kids[-1]))
                and (kids[0].text, kids[-1].text) == ("(", ")")
                and not any(tag(kid) == "mo" and kid.text in "()" for kid in kids[1:-1])):
            return text
        return f"({text})"

    def script(text, table, mark):
        text = "".join(plain(text).split())
        mapped = text.replace("−", "-").translate(table)
        if all(a != b for a, b in zip(text, mapped)):
            return mapped
        return f"{mark}{text}" if len(text) == 1 else f"{mark}({text})"

    def walk(node):
        name, kids = tag(node), list(node)
        if name in ("mi", "mn", "mtext", "mo"):
            text = node.text.strip()
            if node.attrib.get("class") == _UNIT:
                text = f"\ue000{text}\ue001"
            if node.attrib.get("style") == _STRIKE:
                text = "~~" + text + "~~"
            if name != "mo":
                return text
            symbol = node.text.strip()
            shown = f" {symbol} " if symbol in _SPACED else symbol
            return "~~" + shown.strip() + "~~" if node.attrib.get("style") == _STRIKE else shown
        parts = [walk(child) for child in kids]
        for index, kid in enumerate(kids):   # on one line a fraction beside something, or after ÷, needs the grouping its bar drew
            if name in ("math", "mrow", "mtd") and tag(kid) == "mfrac" and (
                    index + 1 < len(kids) and tag(kids[index + 1]) != "mo" or index and kids[index - 1].text == "÷"):
                parts[index] = f"({parts[index]})"
        if name in ("math", "mrow", "mtd"):
            return "".join(parts)
        if name == "mfrac":
            return f"{group(parts[0].strip())}/{group(parts[1].strip(), below=True)}"
        if name == "msqrt":
            radicand = (group_operand(kids[0], parts[0]) if len(kids) == 1
                        else f"({''.join(parts).strip()})")
            return "√" + radicand
        if name == "mroot":
            return script(parts[1], _notation()[2], "^") + "√" + group_operand(kids[0], parts[0])
        if name in ("msup", "mover"):
            return group_operand(kids[0], parts[0]) + script(parts[1], _notation()[2], "^")
        if name in ("msub", "munder"):
            return group_operand(kids[0], parts[0]) + script(parts[1], _notation()[3], "_")
        if name in ("msubsup", "munderover"):
            return group_operand(kids[0], parts[0]) + script(parts[1], _notation()[3], "_") + script(parts[2], _notation()[2], "^")
        if name == "mtr":
            return " ".join(parts)
        return "[" + "; ".join(parts) + "]"  # mtable

    parts = " ".join(walk(root).split()).replace("\ue001", "\ue000").split("\ue000")
    return "".join(unit(part) if index % 2 else part for index, part in enumerate(parts))


def _parse_mathml(source: str) -> ET.Element:
    if not isinstance(source, str):
        raise ValueError("MathML fence requires text")
    try:
        size = len(source.encode("utf-8"))
    except UnicodeError as exc:
        raise ValueError("invalid UTF-8 MathML") from exc
    if size > _MAX_BYTES:
        raise ValueError("invalid or oversized MathML fence")
    if source.strip() and not source.lstrip().startswith("<"):
        source = _nested_math(source)
    if len(source.encode("utf-8")) > _MAX_BYTES or "<!" in source or "<?" in source:
        raise ValueError("invalid or oversized MathML fence")
    try:
        return ET.fromstring(source)
    except (ET.ParseError, RecursionError) as exc:
        raise ValueError("invalid MathML XML") from exc


def _nested_math(source: str) -> str:
    """🌳 The nested notation of xml_structure, one tag per line; the math root may be left out.

        mfrac
          mrow [mi: a, mo: +, mi: b]
          mi: c
    """
    from .xml_structure import SCHEMA, nested_to_structure, structure_to_xml

    roots = nested_to_structure(source)["children"]
    if [(node["kind"], node.get("name")) for node in roots] != [("element", "math")]:
        roots = [{"kind": "element", "name": "math", "attributes": {}, "children": roots}]
    return structure_to_xml({"schema": SCHEMA, "children": roots}).decode("utf-8")


def mathml_exchange(source: str) -> tuple[str, str | None]:
    """Return validated display markup and an optional *supplied* TeX annotation.

    The annotation is plain text, not a reverse conversion or proof that the
    source describes the presentation. The strict fence does not accept it.
    """
    root = _parse_mathml(source)
    namespace = _math_namespace(root)
    if len(root) != 1 or root[0].tag != namespace + "semantics":
        return _render_math(root), None
    semantics = root[0]
    if (semantics.attrib or len(semantics) != 2
            or (semantics.text or "").strip() or (semantics.tail or "").strip()):
        raise ValueError("expected one MathML presentation and one TeX annotation")
    presentation, annotation = semantics
    tex = annotation.text
    if (annotation.tag != namespace + "annotation"
            or annotation.attrib != {"encoding": "application/x-tex"} or len(annotation)
            or not tex or not tex.strip() or (annotation.tail or "").strip()):
        raise ValueError("MathML TeX annotation requires nonempty plain text")
    root[:] = [presentation]
    return _render_math(root, extra_nodes=2, extra_depth=1), tex


def _math_namespace(root: ET.Element) -> str:
    namespace = "{" + _NAMESPACE + "}" if root.tag == "{" + _NAMESPACE + "}math" else ""
    if root.tag != namespace + "math":
        raise ValueError("MathML requires a math root")
    return namespace


def _render_math(root: ET.Element, *, extra_nodes=0, extra_depth=0) -> str:
    """Apply the same bounded structure check to parsed and constructed trees."""
    namespace = _math_namespace(root)
    if root.attrib not in ({}, {"display": "block"}):
        raise ValueError("unsupported MathML root attributes")

    nodes = extra_nodes

    def copy(node, depth, parent=None):
        nonlocal nodes
        nodes += 1
        if nodes > _MAX_NODES or depth + extra_depth > _MAX_DEPTH:
            raise ValueError("MathML structural limit exceeded")
        tag = node.tag.removeprefix(namespace) if isinstance(node.tag, str) else ""
        if node.tag != namespace + tag or (tag not in _TOKENS and
                tag not in _ARITY and tag not in _GROUPS):
            raise ValueError("unsupported MathML element")
        if depth and tag == "math":
            raise ValueError("unsupported nested MathML attributes or root")
        if depth and node.attrib and not (
                tag in _TOKENS and node.attrib in _TOKEN_LOOKS and (tag == "mtext" or "class" not in node.attrib)):
            raise ValueError("unsupported nested MathML attributes or root")
        if (tag in ("mtr", "mtd") and _TABLE_CHILD.get(parent) != tag
                or parent in _TABLE_CHILD and tag != _TABLE_CHILD[parent]):
            raise ValueError("invalid MathML table nesting")
        children = list(node)
        if (node.tail or "").strip():
            raise ValueError("unexpected MathML tail text")
        result = ET.Element(tag)
        if tag in _TOKENS:
            if children or not (node.text or "").strip():
                raise ValueError("MathML token requires text only")
            result.text = node.text
            result.attrib.update(node.attrib)
        else:
            if (node.text or "").strip() or not children:
                raise ValueError("MathML container requires child elements")
            if tag in _ARITY and len(children) != _ARITY[tag]:
                raise ValueError("incorrect MathML child count")
            result.extend(copy(child, depth + 1, tag) for child in children)
        return result

    safe = copy(root, 0)
    safe.set("xmlns", _NAMESPACE)
    safe.set("display", "block")
    return ET.tostring(safe, encoding="unicode", method="xml")

# Python-side authoring. ElementTree owns both opening/closing tags and text
# escaping. Raw strings are token text, never markup; the root validates
# the complete expression with the very same fence contract.
def _token(tag: str, value: str | int | float) -> ET.Element:
    if type(value) not in (str, int, float) or not str(value).strip():
        raise ValueError("MathML token requires nonempty text or a number")
    element = ET.Element(tag)
    element.text = str(value)
    return element


def _element(tag: str, *children: ET.Element | str | int | float) -> ET.Element:
    element = ET.Element(tag)
    for child in children:
        if isinstance(child, ET.Element):
            element.append(child)
        elif type(child) in (int, float):
            element.append(mn(child))
        else:
            element.append(mi(child))
    return element


def mi(value):
    return _token("mi", value)


def mn(value):
    return _token("mn", value)


def mo(value):
    return _token("mo", value)


def mtext(value):
    return _token("mtext", value)


def mrow(*children):
    return _element("mrow", *children)


def mfrac(numerator, denominator):
    return _element("mfrac", numerator, denominator)


def msqrt(*children):
    return _element("msqrt", *children)


def mroot(radicand, index):
    return _element("mroot", radicand, index)


def msub(base, subscript):
    return _element("msub", base, subscript)


def msup(base, exponent):
    return _element("msup", base, exponent)


def msubsup(base, subscript, exponent):
    return _element("msubsup", base, subscript, exponent)


def munder(base, lower):
    return _element("munder", base, lower)


def mover(base, upper):
    return _element("mover", base, upper)


def munderover(base, lower, upper):
    return _element("munderover", base, lower, upper)


def mtable(*rows):
    return _element("mtable", *rows)


def mtr(*cells):
    return _element("mtr", *cells)


def mtd(*children):
    return _element("mtd", *children)


def matrix(rows):
    """Build an mtable from rectangular values; delimiters remain explicit."""
    if not isinstance(rows, (list, tuple)) or not rows or not isinstance(rows[0], (list, tuple)) or not rows[0]:
        raise ValueError("matrix requires nonempty rectangular rows")
    width = len(rows[0])
    if 2 + len(rows) * (1 + 2 * width) > _MAX_NODES:
        raise ValueError("MathML structural limit exceeded")
    if any(not isinstance(row, (list, tuple)) or len(row) != width for row in rows):
        raise ValueError("matrix requires nonempty rectangular rows")
    return mtable(*(mtr(*(mtd(value) for value in row)) for row in rows))


def math(*children) -> str:
    """Return validated display MathML from nested functions and scalar values.

    Bare strings become mi; numbers become mn. Use mo/mtext explicitly for
    operators and prose. The final result can be passed to Markdown's mathml fence.
    """
    # Check structural limits before serialization, including cyclic Elements.
    result = _render_math(_element("math", *children))
    try:
        if len(result.encode("utf-8")) > _MAX_BYTES:
            raise ValueError("MathML byte limit exceeded")
        # Programmatically supplied text may contain illegal XML characters,
        # unlike an already parsed fence. Validate the serialized document.
        ET.fromstring(result)
    except (ET.ParseError, UnicodeError) as exc:
        raise ValueError("invalid MathML XML") from exc
    return result


def _strike(node: ET.Element) -> None:
    """Mark every token under node so the browser draws a line through it."""
    if node.tag in _TOKENS:
        node.set("style", _STRIKE)
    for child in node:
        _strike(child)


def formula(spec) -> str:
    """Render a plain-data expression, including one decoded from TOON.

    Strings are identifiers; finite numbers are numeric tokens. An operation
    is a single-key dictionary: frac/sub/sup/root/under/over take two children,
    subsup/underover take three, row takes a nonempty list, and sqrt takes one
    expression. op/text/unit/number contain scalar tokens (unit is a text the host's
    stylesheet sets apart, class="md-unit"; number is one written with digits a
    float would drop, ``1.50``); matrix contains rectangular
    rows whose cells are expressions. strike marks every token under one
    expression with a line through it, for a cancelled unit. No source code
    or markup is evaluated.
    """
    constructors = {
        "frac": mfrac, "sub": msub, "sup": msup, "root": mroot,
        "under": munder, "over": mover, "subsup": msubsup,
        "underover": munderover, "row": mrow,
    }
    remaining = _MAX_NODES - 1  # The final math root is also a node.

    def reserve(depth, count=1):
        nonlocal remaining
        if depth > _MAX_DEPTH or count > remaining:
            raise ValueError("MathML structural limit exceeded")
        remaining -= count

    def scalar(value):
        if type(value) not in (str, int, float) or (
                type(value) is float and not isfinite(value)):
            raise ValueError("formula token requires text or a finite number")
        return value

    def build(value, depth):
        # Bound traversal before recursion or construction, including cycles
        # in programmatically supplied dictionaries and lists.
        reserve(depth)
        if type(value) in (str, int, float):
            scalar(value)
            return mi(value) if type(value) is str else mn(value)
        if type(value) is not dict or len(value) != 1:
            raise ValueError("formula requires a scalar or one operation")
        name, argument = next(iter(value.items()))
        if type(name) is not str:
            raise ValueError("formula operation must be a name")
        if name in ("op", "text", "number"):
            return {"op": mo, "text": mtext, "number": mn}[name](scalar(argument))
        if name == "unit":
            token = mtext(scalar(argument))
            token.set("class", _UNIT)
            return token
        if name == "sqrt":
            return msqrt(build(argument, depth + 1))
        if name == "strike":
            child = build(argument, depth + 1)
            _strike(child)
            return child
        if name == "matrix":
            if (type(argument) not in (list, tuple) or not argument
                    or type(argument[0]) not in (list, tuple) or not argument[0]):
                raise ValueError("matrix requires nonempty rectangular rows")
            width = len(argument[0])
            # Each row adds mtr; each cell adds mtd and at least one expression
            # node. Check this lower bound before scanning or allocating rows.
            if len(argument) * (1 + 2 * width) > remaining:
                raise ValueError("MathML structural limit exceeded")
            if any(type(row) not in (list, tuple) or len(row) != width
                   for row in argument):
                raise ValueError("matrix requires nonempty rectangular rows")
            reserve(depth + 1, len(argument))
            reserve(depth + 2, len(argument) * width)
            return matrix([[build(cell, depth + 3) for cell in row]
                           for row in argument])
        if name not in constructors:
            raise ValueError("unsupported formula operation")
        if type(argument) not in (list, tuple) or not argument:
            raise ValueError("formula operation requires child expressions")
        if name != "row" and len(argument) != _ARITY["m" + name]:
            raise ValueError("incorrect formula child count")
        if len(argument) > remaining:
            raise ValueError("MathML structural limit exceeded")
        return constructors[name](*(build(child, depth + 1) for child in argument))

    # Reuse every existing structural, byte, Unicode and XML character check.
    return math(build(spec, 1))


_LINE_OPS = (
    "<=", ">=", "!=", "->",
    "≤", "≥", "≠", "≈", "≒", "≡", "∝", "→", "←", "↔", "⇒", "⇔", "⇌",
    "+", "-", "−", "*", "/", "⁄", "∕", "=", "<", ">", "±", "×", "÷", "·", ";", ",",
)
_LINE_OP_TEXT = {"<=": "≤", ">=": "≥", "!=": "≠", "->": "→", "-": "−", "⁄": "/", "∕": "/"}
_LINE_REL = frozenset(("=", "<", ">", "≤", "≥", "≠", "≈", "≒", "≡", "∝", "→", "←", "↔", "⇒", "⇔", "⇌", ";", ","))


# A parenthesized group as written. Where the layout already groups it (a fraction's
# numerator or denominator, a script, a radicand) the parentheses go; anywhere else
# they carry the meaning ((a+b)c, 2(x+1), -(a+b), f(x)) and stay as drawn.
class _Group(tuple):
    pass


def _bare(node):
    return _shown(node[0]) if isinstance(node, _Group) else node


def _shown(node):
    return {"row": [{"op": "("}, _shown(node[0]), {"op": ")"}]} if isinstance(node, _Group) else node


def _number(node):
    """A number as a formula line reads it: a digit token, or one drawn in two parts (1.5×10^3)."""
    if not isinstance(node, dict):
        return type(node) in (int, float)
    row = node.get("row", ())
    return "number" in node or len(row) == 3 and _number(row[0]) and isinstance(row[2], dict) and row[2].get("sup", (0,))[0] == 10


def _single(node):
    """A term or an explicit factor: parentheses around one self-contained item (a number, a name, a text, a
    fraction, a root, a scripted item) say nothing the layout does not, so they are not drawn. ``2*("m")`` is ``2 × m``;
    ``2*(a+b)`` and ``2*(−3)`` keep theirs."""
    if isinstance(node, _Group) and (not isinstance(node[0], (dict, _Group)) or not {"row", "op"} & set(node[0])):
        return _shown(node[0])
    return _shown(node)


def _only_text(node):
    """Whether an expression is quoted words and what joins them (``("mol"*"K")``), with no number or name of its own."""
    if isinstance(node, dict):
        (name, argument), = node.items()
        return name in ("text", "unit", "op") or all(map(_only_text, argument[:1] if name == "sup" else argument)) and isinstance(argument, (list, tuple))
    return isinstance(node, _Group) and _only_text(node[0])


def _as_unit(node, is_unit):
    """The factor with its quoted text marked as a unit (struck or raised to a power too), or None when it is not one."""
    if not isinstance(node, dict):
        return None
    (name, argument), = node.items()
    if name == "text" and is_unit(argument):
        return {"unit": argument}
    inner = _as_unit(argument if name == "strike" else argument[0] if name == "sup" else None, is_unit)
    return inner and {name: inner if name == "strike" else [inner, argument[1]]}


def parse_formula_line(source, units=None):
    """Read one handwritten formula line into the existing formula data.

    Bare letters are italic identifiers, quoted text is upright, ``_`` and
    ``^`` attach scripts, ``/`` is a fraction, and ``sqrt(...)`` or ``√`` is a
    root. Parentheses stay as drawn, except around a numerator, a denominator,
    a script or a radicand, where the layout already groups, around a whole
    side of a relation, and around one self-contained term or explicit factor.
    A name with a parenthesis right after it is one operand, its argument included: ``ln(2)/T`` is ``ln(2)`` over
    ``T``, and ``1/ln(2)`` keeps ``ln(2)`` below. A known function (``ln``, ``sin``) may have a space before the
    parenthesis; after any other name a space keeps the two apart (``1/a (b)`` is ``1/a`` beside ``(b)``).
    So is a name with the digits right after it (``T1/T2``, ``log10(x)/2``). A script takes its sign with it
    (``e^-x``, ``10^-3``, ``x⁻²``, ``x₀``); a sign with nothing after it, or between two ions (``Na^+Cl^-``), is a charge.
    ``1.5e-3`` and ``1.5×10^-3`` are one number, ``1,000`` too, and so are ``½`` and ``2½`` (two and a half),
    ``¹²/₉₇`` and ``2¹/₇`` (two and a seventh); ``½2``, ``2.5½``, ``2 ½`` and ``10²¹/₇`` (not a proper fraction) are refused. ``**`` is ``^``. ``2^3^2`` is refused: write ``(2^3)^2`` or ``2^(3^2)``.
    ``~~...~~`` draws a line through the enclosed expression, the same
    mark Markdown uses for strikethrough. Adjacent pieces with no operator
    stay in one row. This is not TeX.

    ``units`` (``is_unit(text)``, the caller's vocabulary) marks quoted units with
    no other notation: the text after a quantity and ``*`` (``500*"mL"``,
    ``"体重"*~~"kg"~~``, ``5 "kg"``) and after that ``/`` (``*"mg"/"錠"``). A quantity
    itself is never one, even where its name spells a unit (``"V"*"mL"``).
    """
    if not isinstance(source, str):
        raise ValueError("formula line requires text")
    text = source.strip()
    if not text or len(text.encode("utf-8")) > _MAX_BYTES:
        raise ValueError("formula line requires nonempty text within the MathML byte limit")
    parser = _LineParser(text, units)
    spec = _shown(parser.relation())
    parser.skip()
    if parser.index != len(text):
        raise ValueError("formula line has unread text")
    formula(spec)
    return spec


def formula_line(source, units=None) -> str:
    """Render one handwritten formula line as display MathML (``units``: see parse_formula_line)."""
    return formula(parse_formula_line(source, units))


# One number as written: 1,000 / 1.50 / 1.5e-3 / 1.5×10^-3 (a × b*10^3 written with * stays a product)
_LINE_NUMBER = re.compile(
    r"(?P<mixed>(?P<whole>\d{1,3}(?:,\d{3})+|\d+)?(?:[¼-¾⅐-⅞↉]|(?:(?P<above>[⁰¹²³⁴-⁹]+)[/⁄∕]|⅟)(?P<below>[₀-₉]+)))"   # ½, 2½, ¹²/₉₇, 2¹/₇: one number, as written
    r"|(?P<plain>\d{1,3}(?:,\d{3})+(?![\d,])(?:\.\d+)?|\d+(?:\.\d*)?|\.\d+)(?:[eE](?P<e>[-+−]?\d+))?")
_LINE_POWER = re.compile(r"\s*×\s*10\s*(?:\^\s*(?:\(\s*([-+−]?\d+)\s*\)|([-+−]?\d+))|([⁺⁻]?[⁰¹²³⁴-⁹]+))(?![\d.⁰¹²³⁴-⁹]|\s*(?:\^|\*\*))")
_ION = re.compile(r"(\"|[A-Z][A-Za-z]*)(?:_?\d+|_\(\d+\))?\s*\^\s*\Z")

_TEX_GROUP = r"\{([^{}]*)\}"


def formula_inline(source, units=None) -> str:
    """Render a formula written inside a sentence (Markdown's ``$...$``) as inline MathML.

    The text is a handwritten formula line. The handful of TeX spellings people
    type by habit are read as the same line: ``\\frac{a}{b}`` is ``(a)/(b)``,
    ``\\sqrt{a}`` is ``sqrt(a)``, ``x_{ab}`` and ``x^{ab}`` take a group,
    ``\\mathrm{kg}`` and ``\\text{kg}`` are upright text, and Greek letter and
    operator names (``\\pi``, ``\\cdot``, ``\\le``) are their characters. Anything
    else TeX is refused: this is not a TeX engine.
    """
    if not isinstance(source, str):
        raise ValueError("formula line requires text")
    line = source
    for _ in range(_MAX_DEPTH):   # innermost groups first, so nesting settles in a few passes
        new = re.sub(r"\\frac\s*" + _TEX_GROUP + r"\s*" + _TEX_GROUP, r"(\1)/(\2)", line)
        new = re.sub(r"\\sqrt\s*" + _TEX_GROUP, r" sqrt(\1)", new)
        new = re.sub(r"\\(?:mathrm|text|textrm)\s*" + _TEX_GROUP, r'"\1"', new)
        new = re.sub(r"([_^])\s*" + _TEX_GROUP, r"\1(\2)", new)
        if new == line:
            break
        line = new
    words, accents = _notation()[:2]
    line = re.sub(r"\\([A-Za-z]+)", lambda found: " " + words[found.group(1)] + " " if found.group(1) in words else found.group(0), line)
    line = re.sub(r"\\([A-Za-z]+)\s*\{\s*([^\W\d_])\s*\}",   # 🎩 \dot{θ}: the mark sits on its one letter
                  lambda found: found.group(2) + accents[found.group(1)] if found.group(1) in accents else found.group(0), line)
    line = re.sub(r"\\[,;:! ]", " ", line)
    line = re.sub(_TEX_GROUP, r"(\1)", line)
    return formula_line(line, units).replace(' display="block"', "", 1)


class _LineParser:
    def __init__(self, text, units=None):
        self.text = text
        self.units = units
        self.index = 0
        raised, lowered = _notation()[2:4]
        self.small = {char: (kind, chr(plain)) for kind, table in (("^", raised), ("_", lowered)) for plain, char in table.items()}

    def skip(self):
        while self.index < len(self.text) and self.text[self.index].isspace():
            self.index += 1

    def peek(self):
        self.skip()
        return self.text[self.index] if self.index < len(self.text) else ""

    def take_op(self):
        self.skip()
        for op in _LINE_OPS:
            if self.text.startswith(op, self.index):
                self.index += len(op)
                return _LINE_OP_TEXT.get(op, op)
        return ""

    def relation(self):
        parts = [self.sum()]
        while True:
            mark = self.index
            op = self.take_op()
            if op not in _LINE_REL:
                self.index = mark
                break
            parts.extend(({"op": op}, self.sum()))
        return parts[0] if len(parts) == 1 else {"row": [_bare(part) for part in parts]}   # a whole side needs no parentheses

    def sum(self):
        parts = [self.juxt()]
        while True:
            mark = self.index
            op = self.take_op()
            if op not in ("+", "−", "±"):
                self.index = mark
                break
            parts.extend(({"op": op}, self.juxt()))
        return parts[0] if len(parts) == 1 else {"row": [_single(part) for part in parts]}

    def juxt(self):
        parts = [self.product()]
        while self._starts_primary():
            part = self.product()
            if self.units is not None and _number(parts[-1]):   # 5 "kg"
                part = _as_unit(part, self.units) or part
            parts.append(part)
        # 🤝 f(x): what follows with no operator keeps its parentheses, they are the application
        return parts[0] if len(parts) == 1 else {"row": [_single(parts[0]), *(_shown(part) for part in parts[1:])]}

    def product(self):
        node = self.unary()
        parts = None
        last = "number" if _number(node) else ""   # what stands before the next operator, for its unit
        while True:
            mark = self.index
            op = self.take_op()
            if op not in ("*", "/", "×", "÷", "·"):
                self.index = mark
                break
            right = self.unary()
            unit = None
            if self.units is not None and last in (("unit", "number") if op in "/÷" else ("", "number")):
                unit = _as_unit(right, self.units)
            right, last = (unit, "per" if op in "/÷" else "unit") if unit else (right, "number" if _number(right) else "")
            if op == "/":
                if parts is not None:
                    node = {"row": parts}
                    parts = None
                node = {"frac": [_bare(node), _bare(right)]}
            else:
                if parts is None:
                    parts = [_single(node)]
                right = _single(right)
                parts.extend(({"op": "×" if op == "*" else op}, right))
                node = right
        return {"row": parts} if parts is not None else node

    def unary(self):
        mark = self.index
        op = self.take_op()
        if op == "−":
            operand = self.unary()   # -(1)/(2): parentheses around one number or name say nothing here
            if isinstance(operand, _Group) and not isinstance(operand[0], (dict, _Group)):
                operand = operand[0]
            return {"row": [{"op": "−"}, _shown(operand)]}
        self.index = mark
        return self.postfix()

    def postfix(self):
        node = self.primary()
        whole = self.scripts(node)
        quoted = isinstance(node, dict) and "text" in node and not (self.units and self.units(node["text"]))
        if self.units and _number(node):
            unit = self.unit_chain()   # 10/2 "s" is 10/(2 s): a number and the unit beside it are one operand
            return {"row": [_shown(whole), unit]} if unit else whole
        named = isinstance(node, str) or isinstance(node, dict) and isinstance(node.get("row", [0])[0], str)   # f, or T1
        if isinstance(node, str) and node in _notation()[4]:
            self.skip()
        if (quoted or named) and self.text.startswith("(", self.index):
            return {"row": [whole, _shown(self.scripts(self.primary()))]}   # 🤝 f(x): one operand of the / or * after it
        return whole

    def unit_chain(self):
        """The quoted unit right after a number, with the units joined to it (``5 "kg"/"m"^3``, ``8 "J"/("mol"*"K")``), or None."""
        def one(strict):
            mark = self.index
            if self.peek() and (self.text[self.index] == '"' or self.text.startswith('~~"', self.index)
                                or not strict and self.text[self.index] == "("):
                node = self.scripts(self.primary())
                marked = _as_unit(node, self.units)
                if marked or not strict and _only_text(node):
                    return marked or node
            self.index = mark
            return None

        chain = one(True)
        while chain is not None:
            mark = self.index
            op = self.take_op()
            part = one(op != "/") if op in ("*", "/", "×", "·") else None
            if part is None:
                self.index = mark
                break
            chain = {"frac": [chain, _bare(part)]} if op == "/" else {"row": [chain, {"op": "×" if op == "*" else op}, part]}
        return chain

    def scripts(self, node):
        if isinstance(node, dict) and "row" in node and not isinstance(node["row"][0], str):
            raised = _Group((node,))   # (1.5×10^3)^2: a number written in two parts takes a power whole
        else:
            raised = node
        sub = sup = None
        while True:
            mark = self.index
            self.skip()
            char = self.text[self.index:self.index + 1]
            if char and (char in "_^" or self.text.startswith("**", self.index) or char in self.small):
                kind = char if char in "_^" else self.small.get(char, "^")[0]
                if char in self.small:   # x⁻², H₂O: the characters are the script
                    script = self.small_script(kind)
                else:
                    self.index += 1 if char in "_^" else 2
                    script = self.script()
                if kind == "_" and sub is None:
                    sub = script
                elif kind == "^" and sup is None:
                    sup = script
                else:
                    raise ValueError("formula line repeats a script: write (a^b)^c or a^(b^c)")
            else:
                self.index = mark
                break
        if sub is not None and sup is not None:
            return {"subsup": [_shown(raised), sub, sup]}
        if sub is not None:
            return {"sub": [_shown(raised), sub]}
        if sup is not None:
            return {"sup": [_shown(raised), sup]}
        return node

    def small_script(self, kind):
        start = self.index
        while self.small.get(self.text[self.index:self.index + 1], "  ")[0] == kind:
            self.index += 1
        inner = _LineParser("".join(self.small[char][1] for char in self.text[start:self.index]), self.units)
        parts = []
        while inner.peek():   # 2+ (a charge), -2, n
            op = inner.take_op()
            parts.append({"op": op} if op else inner.primary())
        return parts[0] if len(parts) == 1 else {"row": parts}

    def script(self):
        self.skip()
        char = self.text[self.index:self.index + 1]
        if char == "(":
            return _bare(self.primary())
        if char and char in "+-−":
            op = "−" if char in "-−" else "+"
            ion = _ION.search(self.text[:self.index])
            self.index += 1
            # A standalone sign is a chemical charge (Na^+, HCO_3^-), and so is one between two ions
            # (Na^+Cl^-, "Na"^+"Cl"^-). Any other sign belongs to what comes right after it: e^-x, 10^-3, x^-(1/2).
            after = self.text[self.index:self.index + 1]
            charge = ion and (after == '"' == ion[1] or op == "+" and after.isupper() and ion[1] != '"')
            if after and not after.isspace() and not charge and self._starts_primary():
                return {"row": [{"op": op}, _shown(self.applied())]}
            if after and after in "+-−" and not ion:
                raise ValueError("formula line repeats a sign in a script")
            return {"op": op}
        return _shown(self.applied())

    def applied(self):
        """A script's own operand: a known function takes its argument with it (``2^sin(x)``)."""
        node = self.primary(power=False)
        name = node["row"][0] if isinstance(node, dict) and "row" in node else node   # log, or the log of log10
        if isinstance(name, str) and name in _notation()[4] and self.text.startswith("(", self.index):
            return {"row": [node, _shown(self.primary())]}
        return node

    def primary(self, power=True):
        self.skip()
        if self.index >= len(self.text):
            raise ValueError("formula line ended early")
        char = self.text[self.index]
        if self.text.startswith("~~", self.index):
            return self.struck()
        if char == "(":
            self.index += 1
            node = self.relation()
            self.skip()
            if self.index >= len(self.text) or self.text[self.index] != ")":
                raise ValueError("formula line has an unclosed parenthesis")
            self.index += 1
            return node if isinstance(node, _Group) else _Group((node,))   # ((a+b)) is (a+b)
        if char == "√":
            self.index += 1
            return {"sqrt": _bare(self.primary())}
        if char == '"':
            return self.quoted()
        if _LINE_NUMBER.match(self.text, self.index):
            return self.number(power)
        if char.isalpha() and char not in self.small:
            name = self.name()
            if name == "sqrt":
                self.skip()
                if self.index >= len(self.text) or self.text[self.index] != "(":
                    raise ValueError("sqrt requires a parenthesized radicand")
                return {"sqrt": _bare(self.primary())}
            parts = [name]
            while self.index < len(self.text) and (self.text[self.index].isalpha() or re.match(r"[\d¼-¾⅐-⅞↉]", self.text[self.index])) and self.text[self.index] not in self.small:
                digits = re.compile(r"[\d¼-¾⅐-⅞↉]*").match(self.text, self.index)[0]   # T1, log10, H2O, T½: one name, its digits in it
                self.index += len(digits)
                parts.append({"number": digits} if digits else self.name())
            return name if len(parts) == 1 else {"row": parts}
        raise ValueError("formula line has an unexpected character")

    def struck(self):
        self.index += 2
        end = self.text.find("~~", self.index)
        if end < 0 or end == self.index:
            raise ValueError("formula line has an unclosed or empty strikethrough")
        inner = self.text[self.index:end]
        self.index = end + 2
        return {"strike": parse_formula_line(inner, self.units)}

    def quoted(self):
        self.index += 1
        end = self.text.find('"', self.index)
        if end < 0 or end == self.index:
            raise ValueError("formula line has an unclosed or empty quote")
        text = self.text[self.index:end]
        self.index = end + 1
        return {"text": text}

    def number(self, power=True):
        found = _LINE_NUMBER.match(self.text, self.index)
        self.index = found.end()
        if self.text.startswith(".", self.index) or found["mixed"] and (
                re.match(r",?\d|[eE][-+−]?\d", self.text[self.index:]) or re.search(r"[)\d⁰¹²³⁴-⁹¼-¾⅐-⅞↉₀-₉]\s*\Z", self.text[:found.start()])
                or found["whole"] and found["below"] and not int(normalize("NFKC", found["above"] or "1")) < int(normalize("NFKC", found["below"]))):   # 10²¹/₇ is 10 + ²¹/₇ or 10²¹ over 7
            raise ValueError("formula line has an invalid number")
        token, exponent = found["mixed"] or found["plain"], found["e"]
        times = _LINE_POWER.match(self.text, self.index) if power and exponent is None else None
        if times:
            self.index = times.end()
            exponent = times[1] or times[2] or "".join(self.small[char][1] for char in times[3])
        token = "0" + token if token[0] == "." else token
        value = None if found["mixed"] else float(token) if "." in token else int(token.replace(",", ""))
        if str(value) != token:   # 1.50, 0.00001, 1,000, 2½: the digits stay as written
            value = {"number": token}
        if exponent is None:
            return value
        digits = int(exponent.lstrip("+-−"))
        return {"row": [value, {"op": "×"}, {"sup": [10, {"row": [{"op": "−"}, digits]} if exponent[0] in "-−" else digits]}]}

    def name(self):
        start = self.index
        while self.index < len(self.text) and (
                self.text[self.index].isalpha() and self.text[self.index] not in self.small or self.index > start and combining(self.text[self.index])):
            self.index += 1
        return self.text[start:self.index]

    def _starts_primary(self):
        char = self.peek()
        if self.text.startswith("~~", self.index):
            return True
        return bool(char) and char not in self.small and (char in "(\"√." or char.isalpha() or _LINE_NUMBER.match(char))
