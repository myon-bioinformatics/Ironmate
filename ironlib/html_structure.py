"""Compose HTML fragments from trusted author choices and escaped text values.

This is a serializer, not a sanitizer or an HTML content-model validator.
Tag names, attribute names, URLs and explicit trusted fragments are author input.
"""
from collections.abc import Mapping
from html import escape
import re

__all__ = ["tag", "trusted_html"]

_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]*")
_ATTR = re.compile(r"[A-Za-z_:][A-Za-z0-9_.:-]*")
_VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
_RAW = frozenset("script style xmp iframe noembed noframes noscript".split())
_RCDATA = frozenset(("title", "textarea"))


class _Fragment(str):
    """An already serialized HTML fragment, distinct from ordinary text."""


def trusted_html(value: str) -> str:
    """Explicitly compose markup from a reviewed renderer; never visitor input."""
    if not isinstance(value, str):
        raise TypeError("trusted HTML requires a string")
    return _Fragment(value)


def tag(name: str, *children: str | int | float, attrs: Mapping | None = None) -> str:
    """Emit a complete HTML element, preserving caller-supplied tag spelling.

    Strings and numbers are escaped as text; nested tag results are markup.
    Attribute values True mean presence, False/None omission. Use strings for
    enumerated attributes (e.g. aria-pressed="false"). Raw-text bodies belong
    to dedicated providers. No tag catalog, URL policy or DOM parser is needed.
    """
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise ValueError("invalid HTML tag name")
    lower = name.lower()
    if lower == "plaintext":
        raise ValueError("plaintext has no closing tag in HTML")
    if children and lower in _VOID | _RAW:
        raise ValueError("void and raw-text tags cannot contain these children")
    if attrs is not None and not isinstance(attrs, Mapping):
        raise TypeError("attrs must be a mapping")
    attributes = []
    seen = set()
    for key, value in (attrs.items() if attrs is not None else ()):
        if not isinstance(key, str) or not _ATTR.fullmatch(key) or key.lower() in seen:
            raise ValueError("invalid or duplicate HTML attribute name")
        seen.add(key.lower())
        if value is None or value is False:
            continue
        if value is True:
            attributes.append(f" {key}")
        elif isinstance(value, str) or type(value) in (int, float):
            attributes.append(f' {key}="{escape(str(value), quote=True)}"')
        else:
            raise TypeError("attribute value must be text, a number, bool or None")
    start = f"<{name}{''.join(attributes)}>"
    if lower in _VOID:
        return _Fragment(start)
    parts = []
    for child in children:
        if isinstance(child, _Fragment):
            if lower in _RCDATA:
                raise ValueError("title and textarea require text children")
            parts.append(child)
        elif isinstance(child, str) or type(child) in (int, float):
            parts.append(escape(str(child), quote=False))
        else:
            raise TypeError("child must be text, a number or an HTML fragment")
    return _Fragment(start + "".join(parts) + f"</{name}>")
