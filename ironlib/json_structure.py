"""Strict JSON values and streaming JSON Lines for document and data readers."""
import json, math

__all__ = ["iter_jsonl", "parse_json"]


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _nonfinite(token):
    raise ValueError("non-finite JSON number: " + token)


def _finite_float(token):
    value = float(token)
    if not math.isfinite(value):
        _nonfinite(token)
    return value


def _number_token(token):
    # JSON arrays decode to lists. A singleton tuple preserves a number's spelling.
    return (token,)


def _check_strings(value):
    if isinstance(value, str):
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _check_strings(item)
    elif isinstance(value, list):
        for item in value:
            _check_strings(item)


def parse_json(source, *, preserve_numbers=False):
    """Read one UTF-8 value. By default return Python integers and finite floats.

    For lossless interchange, preserve_numbers returns each number as (token,).
    Callers own input size limits, accepted root types and domain validation.
    """
    if not isinstance(source, (str, bytes)) or type(preserve_numbers) is not bool:
        raise ValueError("expected JSON text or UTF-8 bytes and a boolean number mode")
    text = source.decode("utf-8") if isinstance(source, bytes) else source
    try:
        value = json.loads(text, object_pairs_hook=_unique, parse_constant=_nonfinite,
                           parse_int=_number_token if preserve_numbers else int,
                           parse_float=_number_token if preserve_numbers else _finite_float)
        # The stdlib accepts lone surrogates in both escaped and literal strings.
        _check_strings(value)
        return value
    except UnicodeEncodeError as exc:
        raise ValueError("unpaired surrogate in JSON string") from exc
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc


def iter_jsonl(lines, *, skip_blank=False, preserve_numbers=False):
    """Yield one JSON value per physical line of a binary or text stream.

    Blank lines are invalid by default. Diagnostics count skipped lines too.
    Use a file iterator to keep Unicode line separators inside strings intact.
    """
    if isinstance(lines, (str, bytes, bytearray)) or type(skip_blank) is not bool or type(preserve_numbers) is not bool:
        raise ValueError("expected an iterable of JSON lines and boolean options")
    for number, line in enumerate(lines, 1):
        try:
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            if not isinstance(line, str) or "\n" in line.removesuffix("\n"):
                raise ValueError("expected a single physical JSON line")
            if not line.strip(" \t\r\n"):
                if skip_blank:
                    continue
                raise ValueError("empty JSON record")
            value = parse_json(line, preserve_numbers=preserve_numbers)
        except ValueError as exc:
            raise ValueError(f"JSONL line {number}: {exc}") from exc
        yield value
