"""Native Open XML slide edits in display order, preserving unrelated parts."""

from contextlib import ExitStack
from os.path import lexists
from pathlib import Path
from zipfile import ZipFile

from ironlib.pptx_mapping import ANS, PNS, canon_color
from ironlib.pptx_ooxml import publish_pptx_edit, slide_members_and_size
from ironlib.xml_structure import child_element, edit_xml, element_children, parse_xml_document, read_ooxml_part, serialize_xml_document


def _destination(source, destination):
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve() or lexists(destination):
        raise ValueError("destination must be a new file distinct from source")
    return source, destination


def _member(parts, slide):
    if type(slide) is not int or not 1 <= slide <= len(parts):
        raise ValueError("slide index out of range (1-based display order)")
    return parts[slide - 1]


def _color(value, label):
    if not isinstance(value, str) or len(value) != 7 or not value.startswith("#"):
        raise ValueError(label + " must be #RRGGBB")
    try:
        return canon_color(value)
    except ValueError as error:
        raise ValueError(label + " must be #RRGGBB") from error


def _rgb_element(parent, message):
    fill = child_element(parent, ANS, "solidFill", required=False)
    children = element_children(fill) if fill is not None else []
    if len(children) != 1 or (children[0].namespaceURI, children[0].localName) != (ANS, "srgbClr"):
        raise ValueError(message)
    color = children[0]
    value = color.getAttribute("val")
    if len(value) != 6:
        raise ValueError(message)
    try:
        canon_color(value)
    except ValueError as error:
        raise ValueError(message) from error
    return color


def _set(node, name, value):
    if node.hasAttribute(name) and node.getAttribute(name) == value:
        return False
    node.setAttribute(name, value)
    return True


def _named_shape(document, name):
    matches = []
    for node in document.getElementsByTagNameNS(PNS, "sp"):
        props = child_element(child_element(node, PNS, "nvSpPr", required=False), PNS, "cNvPr", required=False)
        if props is not None and props.getAttribute("name") == name:
            matches.append(node)
    if len(matches) != 1:
        raise ValueError("expected exactly one named native shape")
    return matches[0]


def _shape_changes(document, shape_name, *, fill=None, line=None, geometry=()):
    props = child_element(_named_shape(document, shape_name), PNS, "spPr", required=False)
    if props is None:
        raise ValueError("shape properties missing")
    changes = []
    if fill is not None:
        changes.append((_rgb_element(props, "explicit RGB shape fill required"), "val", fill))
    if line is not None:
        changes.append((_rgb_element(child_element(props, ANS, "ln", required=False),
                                     "explicit RGB shape line required"), "val", line))
    if geometry:
        xfrm = child_element(props, ANS, "xfrm", required=False)
        off, ext = child_element(xfrm, ANS, "off", required=False), child_element(xfrm, ANS, "ext", required=False)
        if off is None or ext is None:
            raise ValueError("explicit shape geometry required")
        changes.extend((off if key in ("x", "y") else ext, key, str(value))
                       for key, value in geometry)
    return any([_set(node, key, value) for node, key, value in changes])


def set_slide_name(source, destination, *, slide=1, name="Diagram"):
    """Edit p:cSld/@name in a new PPTX, using the 1-based display index."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be nonempty")
    source, destination = _destination(source, destination)
    with ZipFile(source) as original:
        parts, _ = slide_members_and_size(original)
        member = _member(parts, slide)
        raw = read_ooxml_part(original, member)
        replacement = edit_xml(raw, [{"operation": "set-attribute",
                                      "path": ["{" + PNS + "}sld", "{" + PNS + "}cSld"],
                                      "name": "name", "value": name}])
        publish_pptx_edit(original, destination, {member: replacement})
    return {"source": str(source), "output": str(destination), "member": member, "name": name}


def run_style_values(*, rgb=None, points=None, bold=None, family=None):
    """Validate once and encode a native run-style edit."""
    values = {}
    if rgb is not None:
        values["rgb"] = _color(rgb, "rgb")
    if points is not None:
        if type(points) not in (int, float) or not 1 <= points <= 400:
            raise ValueError("font_size requires numeric points between 1 and 400")
        values["sz"] = str(round(points * 100))
    if bold is not None:
        if type(bold) is not bool:
            raise ValueError("bold requires a boolean value")
        values["b"] = "1" if bold else "0"
    if family is not None:
        if not isinstance(family, str) or not family.strip():
            raise ValueError("font_family requires a nonempty name")
        values["family"] = family
    if not values:
        raise ValueError("at least one style attribute required")
    return values


def _drawing_child(parent, name):
    prefix = parent.prefix
    return parent.ownerDocument.createElementNS(ANS, f"{prefix}:{name}" if prefix else name)


def apply_run_style(run, values):
    """Apply validated properties directly; keep text, other styles and extensions."""
    if (run.namespaceURI, run.localName) != (ANS, "r"):
        raise ValueError("expected a native text run")
    props = child_element(run, ANS, "rPr", required=False)
    target = _rgb_element(props, "explicit RGB run color required") if "rgb" in values else None
    changed = False
    if props is None:
        props = _drawing_child(run, "rPr")
        run.insertBefore(props, run.firstChild)
        changed = True
    for key in ("sz", "b"):
        if key in values:
            current = props.getAttribute(key)
            if key == "b" and current in ("true", "false"):
                current = "1" if current == "true" else "0"
            if current != values[key]:
                changed |= _set(props, key, values[key])
    if target is not None and target.getAttribute("val").upper() != values["rgb"]:
        changed |= _set(target, "val", values["rgb"])
    if "family" in values:
        latin = child_element(props, ANS, "latin", required=False)
        if latin is None:
            latin = _drawing_child(props, "latin")
            following = next((node for node in element_children(props)
                              if node.namespaceURI == ANS and node.localName in
                              {"ea", "cs", "sym", "hlinkClick", "hlinkMouseOver", "rtl", "extLst"}), None)
            props.insertBefore(latin, following)
            changed = True
        changed |= _set(latin, "typeface", values["family"])
    return changed


def set_run_style(source, destination, *, slide=1, rgb=None, points=None, bold=None):
    """Edit explicit native run properties on the selected displayed slide."""
    values = run_style_values(rgb=rgb, points=points, bold=bold)
    source, destination = _destination(source, destination)
    with ZipFile(source) as original:
        parts, _ = slide_members_and_size(original)
        member = _member(parts, slide)
        raw = read_ooxml_part(original, member)
        with parse_xml_document(raw) as document:
            runs = list(document.getElementsByTagNameNS(ANS, "r"))
            if not runs:
                raise ValueError("no editable native text runs")
            changed = any([apply_run_style(run, values) for run in runs])
            replacement = serialize_xml_document(document) if changed else raw
        publish_pptx_edit(original, destination, {member: replacement})
    return {"output": str(destination), "member": member, "runs": len(runs)}


def edit_shape(source, destination, *, slide=1, shape_name, fill_rgb=None, line_rgb=None,
               left=None, top=None, width=None, height=None):
    """Edit a named shape on the 1-based displayed slide, not a file suffix."""
    if not isinstance(shape_name, str) or not shape_name.strip():
        raise ValueError("shape_name is required")
    if all(value is None for value in (fill_rgb, line_rgb, left, top, width, height)):
        raise ValueError("no changes requested")
    fill = _color(fill_rgb, "fill_rgb") if fill_rgb is not None else None
    line = _color(line_rgb, "line_rgb") if line_rgb is not None else None
    geometry = []
    for key, value in (("x", left), ("y", top), ("cx", width), ("cy", height)):
        if value is not None:
            if not isinstance(value, int) or isinstance(value, bool) or (key in ("cx", "cy") and value <= 0):
                raise ValueError("geometry must be integer EMUs with positive size")
            geometry.append((key, value))
    source, destination = _destination(source, destination)
    with ZipFile(source) as package:
        parts, _ = slide_members_and_size(package)
        member = _member(parts, slide)
        raw = read_ooxml_part(package, member)
        with parse_xml_document(raw) as document:
            changed = _shape_changes(document, shape_name, fill=fill, line=line, geometry=geometry)
            replacement = serialize_xml_document(document) if changed else raw
        publish_pptx_edit(package, destination, {member: replacement})
    return {"output": str(destination), "shape_name": shape_name, "slide": slide}


def edit_shape_fills(source, destination, rules):
    """Rules: list of {slide: 1-based display index, shape_name: str, fill_rgb: #RRGGBB}."""
    source, destination = _destination(source, destination)
    if not isinstance(rules, list) or not rules:
        raise ValueError("nonempty rules list required")
    parsed, targets, changed = {}, set(), set()
    with ZipFile(source) as package, ExitStack() as stack:
        parts, _ = slide_members_and_size(package)
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) != {"slide", "shape_name", "fill_rgb"}:
                raise ValueError("rule requires slide, shape_name, fill_rgb")
            index, shape_name, rgb = rule["slide"], rule["shape_name"], rule["fill_rgb"]
            member = _member(parts, index)
            if not isinstance(shape_name, str) or not shape_name.strip():
                raise ValueError("nonempty shape_name required")
            fill = _color(rgb, "fill_rgb")
            key = (index, shape_name)
            if key in targets:
                raise ValueError("duplicate edit target")
            targets.add(key)
            if member not in parsed:
                parsed[member] = stack.enter_context(parse_xml_document(read_ooxml_part(package, member)))
            if _shape_changes(parsed[member], shape_name, fill=fill):
                changed.add(member)
        replacements = {member: serialize_xml_document(parsed[member]) for member in sorted(changed)}
        publish_pptx_edit(package, destination, replacements)
    return {"changed_members": sorted(replacements),
            "changed_slides": [index for index, part in enumerate(parts, 1) if part in changed]}
