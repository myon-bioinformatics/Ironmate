"""Native Open XML slide edits in display order, preserving unrelated parts."""

from contextlib import ExitStack
from os.path import lexists
from pathlib import Path
from xml.dom import Node
from zipfile import ZipFile

from ironlib.pptx_mapping import ANS, PNS
from ironlib.pptx_ooxml import publish_pptx_edit, validated_slide_members
from ironlib.xml_structure import edit_xml, parse_xml_document, serialize_xml_document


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
    if (not isinstance(value, str) or len(value) != 7 or value[0] != "#"
            or any(c not in "0123456789abcdefABCDEF" for c in value[1:])):
        raise ValueError(label + " must be #RRGGBB")
    return value[1:].upper()


def _children(node):
    return [child for child in node.childNodes if child.nodeType == Node.ELEMENT_NODE]


def _child(node, namespace, name):
    if node is None:
        return None
    matches = [child for child in _children(node)
               if (child.namespaceURI, child.localName) == (namespace, name)]
    if len(matches) > 1:
        raise ValueError("ambiguous native " + name)
    return matches[0] if matches else None


def _rgb_element(parent, message):
    fill = _child(parent, ANS, "solidFill")
    children = _children(fill) if fill is not None else []
    if len(children) != 1 or (children[0].namespaceURI, children[0].localName) != (ANS, "srgbClr"):
        raise ValueError(message)
    return children[0]


def _set(node, name, value):
    if node.hasAttribute(name) and node.getAttribute(name) == value:
        return False
    node.setAttribute(name, value)
    return True


def _named_shape(document, name):
    matches = []
    for node in document.getElementsByTagNameNS(PNS, "sp"):
        props = _child(_child(node, PNS, "nvSpPr"), PNS, "cNvPr")
        if props is not None and props.getAttribute("name") == name:
            matches.append(node)
    if len(matches) != 1:
        raise ValueError("expected exactly one named native shape")
    return matches[0]


def _shape_changes(document, shape_name, *, fill=None, line=None, geometry=()):
    props = _child(_named_shape(document, shape_name), PNS, "spPr")
    if props is None:
        raise ValueError("shape properties missing")
    changes = []
    if fill is not None:
        changes.append((_rgb_element(props, "explicit RGB shape fill required"), "val", fill))
    if line is not None:
        changes.append((_rgb_element(_child(props, ANS, "ln"),
                                     "explicit RGB shape line required"), "val", line))
    if geometry:
        xfrm = _child(props, ANS, "xfrm")
        off, ext = _child(xfrm, ANS, "off"), _child(xfrm, ANS, "ext")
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
        member = _member(validated_slide_members(original), slide)
        raw = original.read(member)
        replacement = edit_xml(raw, [{"operation": "set-attribute",
                                      "path": ["{" + PNS + "}sld", "{" + PNS + "}cSld"],
                                      "name": "name", "value": name}])
        publish_pptx_edit(original, destination, {member: replacement})
    return {"source": str(source), "output": str(destination), "member": member, "name": name}


def set_run_style(source, destination, *, slide=1, rgb=None, points=None, bold=None):
    """Edit explicit native run properties on the selected displayed slide."""
    if rgb is None and points is None and bold is None:
        raise ValueError("at least one style attribute required")
    color = _color(rgb, "rgb") if rgb is not None else None
    if points is not None and (type(points) not in (int, float) or not 1 <= points <= 400):
        raise ValueError("points must be between 1 and 400")
    if bold is not None and type(bold) is not bool:
        raise ValueError("bold must be boolean")
    source, destination = _destination(source, destination)
    with ZipFile(source) as original:
        member = _member(validated_slide_members(original), slide)
        raw = original.read(member)
        with parse_xml_document(raw) as document:
            runs = list(document.getElementsByTagNameNS(ANS, "r"))
            if not runs:
                raise ValueError("no editable native text runs")
            prepared = []
            # Validate all runs before mutation, including the explicit RGB rule.
            for run in runs:
                props = _child(run, ANS, "rPr")
                target = _rgb_element(props, "explicit RGB run color required") if color is not None else None
                prepared.append((run, props, target))
            changed = False
            for run, props, target in prepared:
                if props is None:
                    qname = run.prefix + ":rPr" if run.prefix else "rPr"
                    props = document.createElementNS(ANS, qname)
                    run.insertBefore(props, run.firstChild)
                    changed = True
                if points is not None:
                    changed |= _set(props, "sz", str(round(points * 100)))
                if bold is not None:
                    changed |= _set(props, "b", "1" if bold else "0")
                if target is not None:
                    changed |= _set(target, "val", color)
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
        member = _member(validated_slide_members(package), slide)
        raw = package.read(member)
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
        parts = validated_slide_members(package)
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
                parsed[member] = stack.enter_context(parse_xml_document(package.read(member)))
            if _shape_changes(parsed[member], shape_name, fill=fill):
                changed.add(member)
        replacements = {member: serialize_xml_document(parsed[member]) for member in sorted(changed)}
        publish_pptx_edit(package, destination, replacements)
    return {"changed_members": sorted(replacements),
            "changed_slides": [index for index, part in enumerate(parts, 1) if part in changed]}
