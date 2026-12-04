"""Conservative PPTX attribute replacement prototype. Python 3.11+."""
import io, json, os, sys, tomllib
from contextlib import ExitStack
from pathlib import Path
from xml.dom import Node
from zipfile import ZipFile

if __package__ in (None, ""):
    _root = str(Path(__file__).resolve().parents[1])
    if _root not in sys.path:
        sys.path.insert(0, _root)

from ironlib.xml_structure import child_element, element_children, parse_xml_document, read_ooxml_part, serialize_xml_document, stage_new_package, write_replaced_members
from ironlib.pptx_xml import _color, _rgb_element, apply_run_style, run_style_values
from ironlib.pptx_mapping import ANS as _DRAWING, PNS as _PRESENTATION


_NATIVE_OPS = {"text_frame_top", "shape_top", "arrow_color", "arrowhead_type", "duplicate_shapes"}
_ARROW_TYPES = {"triangle", "stealth", "diamond", "oval", "arrow"}
_RUN_OPS = {
    "replace_text": {"old", "new"}, "text_color": {"color"}, "slide_background": {"color"},
    "font_size": {"points"}, "bold": {"value"}, "font_family": {"name"},
}


def _named_shape(tree, name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("shape_name and reference_shape must be nonempty strings")
    nonvisual = {"sp": "nvSpPr", "cxnSp": "nvCxnSpPr"}
    matches = []
    for n in tree.childNodes:
        if n.namespaceURI != _PRESENTATION or n.localName not in nonvisual:
            continue
        props = child_element(child_element(n, _PRESENTATION, nonvisual[n.localName]), _PRESENTATION, "cNvPr")
        if props.getAttribute("name") == name:
            matches.append(n)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one top-level native shape named {name!r}")
    return matches[0]


def _native_attribute(tree, rule):
    shape = _named_shape(tree, rule["shape_name"])
    operation = rule["operation"]
    if operation in {"arrow_color", "arrowhead_type"}:
        if shape.localName != "cxnSp":
            raise ValueError(f"{operation} requires a native connector with a line-end arrow")
        line = child_element(child_element(shape, _PRESENTATION, "spPr"), _DRAWING, "ln")
        if operation == "arrowhead_type":
            end, kind = rule["end"], rule["type"]
            if end not in ("head", "tail") or not isinstance(kind, str) or kind not in _ARROW_TYPES:
                raise ValueError("arrowhead_type requires head/tail and a visible arrow type")
            marker = child_element(line, _DRAWING, end + "End")
            if marker.getAttribute("type") not in _ARROW_TYPES:
                raise ValueError("arrowhead_type requires an existing visible marker on that end")
            return marker, "type", kind
        if not any(n.nodeType == Node.ELEMENT_NODE and n.namespaceURI == _DRAWING
                   and n.localName in {"headEnd", "tailEnd"} and n.getAttribute("type") in _ARROW_TYPES
                   for n in line.childNodes):
            raise ValueError("arrow_color requires an explicit line-end arrow")
        color = child_element(child_element(line, _DRAWING, "solidFill"), _DRAWING, "srgbClr")
        if not color.hasAttribute("val"):
            raise ValueError("arrow_color requires an explicit RGB line color")
        return color, "val", _color(rule["color"], "color")

    if shape.localName != "sp":
        raise ValueError(f"{operation} requires a top-level native shape")
    if operation == "text_frame_top":
        return child_element(child_element(shape, _PRESENTATION, "txBody"), _DRAWING, "bodyPr"), "anchor", "t"

    def offset(node):
        if node.localName != "sp":
            raise ValueError("shape_top requires a native shape reference")
        transform = child_element(child_element(node, _PRESENTATION, "spPr"), _DRAWING, "xfrm")
        if transform.getAttribute("rot") not in ("", "0"):
            raise ValueError("shape_top does not support rotated shapes")
        position = child_element(transform, _DRAWING, "off")
        if not position.hasAttribute("y"):
            raise ValueError("shape_top requires an explicit vertical position")
        return position

    reference = offset(_named_shape(tree, rule["reference_shape"]))
    return offset(shape), "y", reference.getAttribute("y")


def _run_locations(tree):
    """Top-level shape / paragraph / native run locations in document order."""
    shapes = [node for node in element_children(tree) if
              (node.namespaceURI, node.localName) not in
              {(_PRESENTATION, "nvGrpSpPr"), (_PRESENTATION, "grpSpPr")}]
    for shape_index, shape in enumerate(shapes, 1):
        if (shape.namespaceURI, shape.localName) != (_PRESENTATION, "sp"):
            continue
        body = child_element(shape, _PRESENTATION, "txBody", required=False)
        if body is None:
            continue
        paragraphs = [n for n in element_children(body)
                      if (n.namespaceURI, n.localName) == (_DRAWING, "p")]
        for paragraph_index, paragraph in enumerate(paragraphs, 1):
            runs = [n for n in element_children(paragraph)
                    if (n.namespaceURI, n.localName) == (_DRAWING, "r")]
            for run_index, run in enumerate(runs, 1):
                yield shape_index, paragraph_index, run_index, run


def _replace_run_text(run, old, new):
    target = child_element(run, _DRAWING, "t", required=False)
    if target is None or old == new:
        return 0
    pieces = [node for node in target.childNodes
              if node.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)]
    current = "".join(node.data for node in pieces)
    count = current.count(old)
    if not count:
        return 0
    if len(pieces) != 1 or len(target.childNodes) != 1:
        raise ValueError("replace_text requires a single native run text node")
    value = current.replace(old, new)
    if value:
        pieces[0].data = value
    else:
        target.removeChild(pieces[0]).unlink()
    return count


def _prepare_run_rule(rule):
    op = rule["operation"]
    required = {"operation"} | _RUN_OPS[op]
    if not required <= rule.keys() <= required | {"slide"}:
        raise ValueError(f"{op} requires {', '.join(sorted(required))}; only slide is optional")
    if op == "replace_text":
        old, new = rule["old"], rule["new"]
        if not isinstance(old, str) or not old or not isinstance(new, str):
            raise ValueError("replace_text requires nonempty old and string new")
        return old, new
    if op == "slide_background":
        return _color(rule["color"], "color")
    argument, key = {"text_color": ("rgb", "color"), "font_size": ("points", "points"),
                     "bold": ("bold", "value"), "font_family": ("family", "name")}[op]
    if rule[key] is None:
        raise ValueError(f"{op} requires {key}")
    return run_style_values(**{argument: rule[key]})


def _apply_run_rule(document, operation, value, index, number):
    common = child_element(document.documentElement, _PRESENTATION, "cSld")
    if operation == "slide_background":
        bg = child_element(common, _PRESENTATION, "bg", required=False)
        props = child_element(bg, _PRESENTATION, "bgPr", required=False)
        color = _rgb_element(props, "only explicit solid RGB slide backgrounds are supported")
        if color.getAttribute("val").upper() == value:
            return []
        color.setAttribute("val", value)
        return [{"rule": index, "slide": number, "operation": operation}]
    tree = child_element(common, _PRESENTATION, "spTree")
    changes = []
    for shape, paragraph, ordinal, run in _run_locations(tree):
        count = (_replace_run_text(run, *value) if operation == "replace_text"
                 else int(apply_run_style(run, value)))
        if count:
            changes.append({"rule": index, "slide": number, "shape": shape,
                            "paragraph": paragraph, "run": ordinal, "count": count})
    return changes


def _native_rules(source_bytes, rules):
    from ironlib.pptx_ooxml import duplicate_native_shapes, ordered_slide_members
    changes, documents, touched = [], {}, set()
    with ZipFile(io.BytesIO(source_bytes)) as package, ExitStack() as stack:
        members = ordered_slide_members(package)

        def document_for(member):
            if member not in documents:
                try:
                    documents[member] = stack.enter_context(parse_xml_document(read_ooxml_part(package, member)))
                except ValueError as exc:
                    raise ValueError("invalid native slide XML") from exc
            return documents[member]

        for index, rule in enumerate(rules):
            operation = rule.get("operation")
            if not isinstance(operation, str) or operation not in _NATIVE_OPS | _RUN_OPS.keys():
                raise ValueError(f"unsupported operation: {operation!r}")
            if operation in _RUN_OPS:
                value = _prepare_run_rule(rule)
                number = rule.get("slide")
                if number is not None and (type(number) is not int or not 1 <= number <= len(members)):
                    raise ValueError("slide must be a valid 1-based slide number")
                selected = enumerate(members, 1) if number is None else [(number, members[number - 1])]
                for number, member in selected:
                    rows = _apply_run_rule(document_for(member), operation, value, index, number)
                    if rows:
                        touched.add(member)
                        changes.extend(rows)
                continue
            if operation == "duplicate_shapes":
                if set(rule) != {"operation", "slide", "shape_ids"}:
                    raise ValueError("duplicate_shapes requires slide and shape_ids")
            else:
                required = {"operation", "slide", "shape_name"} | {
                    "shape_top": {"reference_shape"}, "arrow_color": {"color"},
                    "arrowhead_type": {"end", "type"},
                }.get(operation, set())
                if not required <= rule.keys() <= required | {"expected"}:
                    raise ValueError(f"{operation} requires {', '.join(sorted(required))}; only expected is optional")
            if "expected" in rule and not isinstance(rule["expected"], str):
                raise ValueError("expected must be the XML attribute's old value as a string")
            number = rule["slide"]
            if type(number) is not int or not 1 <= number <= len(members):
                raise ValueError("slide must be a valid 1-based slide number")
            member = members[number - 1]
            document = document_for(member)
            if operation == "duplicate_shapes":
                copied = duplicate_native_shapes(document, rule["shape_ids"])
                serialize_xml_document(document)
                touched.add(member)
                changes.extend({"rule": index, "slide": number, "operation": operation,
                                "count": 1, **receipt} for receipt in copied)
                continue
            tree = child_element(child_element(document.documentElement, _PRESENTATION, "cSld"), _PRESENTATION, "spTree")
            element, attribute, target = _native_attribute(tree, rule)
            current = element.getAttribute(attribute)
            if "expected" in rule and current != rule["expected"]:
                raise ValueError(f"{operation}: expected old value does not match {attribute}")
            if (current.upper() if operation == "arrow_color" else current) != target:
                element.setAttribute(attribute, target)
                touched.add(member)
                changes.append({"rule": index, "slide": number, "shape_name": rule["shape_name"],
                                "operation": operation, "count": 1})
        return changes, {member: serialize_xml_document(documents[member]) for member in sorted(touched)}


def _save_native(source_bytes, destination, replacements):
    if not replacements:
        destination.write(source_bytes)
        return
    with ZipFile(io.BytesIO(source_bytes)) as incoming:
        write_replaced_members(incoming, destination, replacements)


def _publish(destination, save):
    if destination is None:
        raise ValueError("destination is required unless dry-run")
    with stage_new_package(destination) as staged:
        with staged.open("xb") as output:
            save(output)


def transform(source, rules, *, dry_run=False, destination=None):
    if not isinstance(rules, list) or not rules:
        raise ValueError("at least one rule is required")
    if destination is not None and not dry_run:
        src, dst = Path(source), Path(destination)
        if src.resolve() == dst.resolve() or os.path.lexists(dst):
            raise ValueError("destination must be a new file distinct from source")
    if not all(isinstance(rule, dict) for rule in rules):
        raise ValueError("each rule must be a table")
    source_bytes = Path(source).read_bytes()
    changes, replacements = _native_rules(source_bytes, rules)
    if not dry_run:
        _publish(destination, lambda output: _save_native(source_bytes, output, replacements))
    return {"dry_run": dry_run, "changes": changes, "change_count": sum(row.get("count", 1) for row in changes)}

def main(argv=None):
    from ironlib.ironmate_cli import ToolParser, guard
    parser = ToolParser(description=__doc__, tool="pptx_replace.py")
    parser.add_argument("source", type=Path,help="PPTX to read")
    parser.add_argument("--rules", type=Path,help="TOML file with [[rules]] (not with the inline options)")
    parser.add_argument("--replace", nargs=2, metavar=("OLD", "NEW"),help="replace text OLD with NEW")
    parser.add_argument("--text-color",help="text color #RRGGBB")
    parser.add_argument("--background",help="solid slide background #RRGGBB")
    parser.add_argument("--font-size", type=float,help="font size in points, 1 to 400")
    parser.add_argument("--font-family",help="font family name")
    parser.add_argument("--bold", choices=("true", "false"),help="set or clear bold")
    parser.add_argument("--output", type=Path,help="PPTX to write (required unless --dry-run)")
    parser.add_argument("--dry-run", action="store_true",help="report the changes without writing")
    parser.add_json_flag()
    args = parser.parse_args(argv)
    if not args.dry_run and args.output is None:
        parser.error("--output is required unless --dry-run")
    if args.rules and any((args.replace, args.text_color, args.background, args.font_size is not None, args.font_family is not None, args.bold is not None)):
        parser.error("--rules cannot be combined with inline operations")
    if args.rules:
        with args.rules.open("rb") as stream:
            config = tomllib.load(stream)
        rules = config.get("rules")
    else:
        rules = []
        if args.replace:
            rules.append({"operation": "replace_text", "old": args.replace[0], "new": args.replace[1]})
        if args.text_color:
            rules.append({"operation": "text_color", "color": args.text_color})
        if args.background:
            rules.append({"operation": "slide_background", "color": args.background})
        if args.font_family is not None:
            rules.append({"operation": "font_family", "name": args.font_family})
        if args.font_size is not None:
            rules.append({"operation": "font_size", "points": args.font_size})
        if args.bold is not None:
            rules.append({"operation": "bold", "value": args.bold == "true"})
        if not rules:
            parser.error("specify --rules or an inline operation")
    def work():
        result = transform(args.source, rules, dry_run=args.dry_run, destination=args.output)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    return guard("pptx_replace.py", work, json_mode=args.json)


if __name__ == "__main__":
    raise SystemExit(main())
