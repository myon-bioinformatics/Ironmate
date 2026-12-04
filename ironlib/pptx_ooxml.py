"""Tolerant PPTX package helpers. Surgical edits copy every untouched member."""
from pathlib import PurePosixPath
from xml.etree import ElementTree as ET
from xml.dom import Node
from zipfile import ZipFile

from ironlib.pptx_mapping import ANS, PNS, RNS, _q
from ironlib import xml_structure

REL = '{http://schemas.openxmlformats.org/package/2006/relationships}'


def ordered_slide_members(package):
    """Map display order to stored ZIP members."""
    presentation = ET.fromstring(package.read('ppt/presentation.xml'))
    rels = ET.fromstring(package.read('ppt/_rels/presentation.xml.rels'))
    mapping = {}
    for rel in rels.findall(REL + 'Relationship'):
        if rel.get('Type', '').endswith('/slide'):
            if rel.get('TargetMode', 'Internal') != 'Internal':
                raise ValueError('external slide relationships are unsupported')
            rid, target = rel.get('Id'), rel.get('Target', '')
            if not rid or not target or '..' in PurePosixPath(target).parts or target.startswith('/'):
                raise ValueError('invalid slide relationship target')
            if rid in mapping:
                raise ValueError('duplicate slide relationship')
            mapping[rid] = 'ppt/' + str(PurePosixPath(target))
    ids = presentation.find(_q('p', 'sldIdLst'))
    if ids is None:
        raise ValueError('slide order list missing')
    ordered = []
    for slide in ids.findall(_q('p', 'sldId')):
        rid = slide.get(_q('r', 'id'))
        if rid not in mapping:
            raise ValueError('unresolved slide relationship')
        ordered.append(mapping[rid])
    if len(ordered) != len(set(ordered)):
        raise ValueError('duplicate slide target')
    return ordered


def slide_size(package):
    root = ET.fromstring(package.read('ppt/presentation.xml'))
    size = root.find(_q('p', 'sldSz'))
    if size is None:
        raise ValueError('slide size missing')
    return int(size.get('cx')), int(size.get('cy'))


def validated_slide_members(package):
    """Return the display order after checking members and slide dimensions."""
    members = ordered_slide_members(package)
    names = package.namelist()
    unique_names = set(names)
    if len(names) != len(unique_names) or any(member not in unique_names for member in members):
        raise ValueError('invalid slide package members')
    slide_size(package)
    return members


def require_package(path):
    """Open a PPTX and return its display-order slide count."""
    with ZipFile(path) as package:
        return len(validated_slide_members(package))


def publish_pptx_edit(original, destination, replacements):
    """Write and validate an edited package before publishing it exclusively."""
    with xml_structure.stage_new_package(destination) as staged:
        xml_structure.write_replaced_members(original, staged, replacements)
        require_package(staged)


def shape_ids(payload):
    """Ids of top-level drawable children, in z-order. The group node is id 1."""
    root = ET.fromstring(payload)
    tree = root.find(_q('p', 'cSld') + '/' + _q('p', 'spTree'))
    if tree is None:
        raise ValueError('p:spTree missing')
    ids = []
    for child in list(tree):
        if child.tag in (_q('p', 'nvGrpSpPr'), _q('p', 'grpSpPr')):
            continue
        nv = child.find('.//' + _q('p', 'cNvPr'))
        if nv is None or nv.get('id') is None:
            raise ValueError('shape id missing')
        ids.append(int(nv.get('id')))
    return ids


def append_objects(payload, objects):
    """Append canonical objects without rewriting existing slide children.

    Ids continue after the highest ``p:cNvPr/@id`` already in the part. Existing
    elements, including ones outside the reversible subset, stay in place.
    """
    from ironlib.pptx_mapping import write_slide_xml
    root = ET.fromstring(payload)
    tree = root.find(_q('p', 'cSld') + '/' + _q('p', 'spTree'))
    if tree is None:
        raise ValueError('p:spTree missing')
    highest = 1
    for nv in root.iter(_q('p', 'cNvPr')):
        if nv.get('id', '').isdigit():
            highest = max(highest, int(nv.get('id')))
    ids = list(range(highest + 1, highest + 1 + len(objects)))
    fragment = ET.fromstring(write_slide_xml({'objects': objects}, ids))
    source = fragment.find(_q('p', 'cSld') + '/' + _q('p', 'spTree'))
    for child in list(source):
        if child.tag not in (_q('p', 'nvGrpSpPr'), _q('p', 'grpSpPr')):
            tree.append(child)
    ET.register_namespace('p', PNS)
    ET.register_namespace('a', ANS)
    ET.register_namespace('r', RNS)
    return ET.tostring(root, encoding='utf-8', xml_declaration=True), ids


def set_sld_sz(payload, cx, cy):
    """Edit size attributes without reserializing through ElementTree."""
    path = [_q('p', 'presentation'), _q('p', 'sldSz')]
    return xml_structure.edit_xml(payload, [
        {"operation": "set-attribute", "path": path, "name": "cx", "value": str(int(cx))},
        {"operation": "set-attribute", "path": path, "name": "cy", "value": str(int(cy))},
    ])


def reorder_sld_id_lst(payload, display_indexes):
    """Permute slide IDs, retaining native namespace bindings and relationship IDs."""
    path = [_q('p', 'presentation'), _q('p', 'sldIdLst')]
    with xml_structure.parse_xml_document(payload) as document:
        listing = xml_structure.select_element(document, path)
        children = [node for node in listing.childNodes if node.nodeType == Node.ELEMENT_NODE]
        if any((node.namespaceURI, node.localName) != (PNS, "sldId") for node in children):
            raise ValueError("unsupported child in slide display list")
        ids = [node.getAttribute("id") for node in children]
        rels = [node.getAttributeNS(RNS, "id") for node in children]
        if (not all(ids) or len(set(ids)) != len(ids)
                or not all(rels) or len(set(rels)) != len(rels)):
            raise ValueError("missing or duplicate slide identities")
    return xml_structure.edit_xml(payload, [
        {"operation": "reorder", "path": path, "order": list(display_indexes)},
    ])


def duplicate_native_shapes(document, shape_ids):
    """Duplicate selected top-level simple shapes/connectors on the same slide.

    Assign fresh cNvPr IDs, and remap connector endpoints only when the
    complete attachment set is selected. Unsupported identities, extensions,
    groups, placeholders and relationship-bearing nodes are refused rather
    than copied with stale references. Return old/new IDs in z-order.
    """
    if (type(shape_ids) is not list or not 1 <= len(shape_ids) <= 64
            or any(type(i) is not int or not 1 <= i <= 0xFFFFFFFF for i in shape_ids)
            or len(set(shape_ids)) != len(shape_ids)):
        raise ValueError("expected 1–64 unique positive shape IDs")
    root = document.documentElement
    tree = xml_structure.select_element(document, [
        _q('p', 'sld'), _q('p', 'cSld'), _q('p', 'spTree')])
    all_ids = {}
    for props in root.getElementsByTagNameNS(PNS, "cNvPr"):
        value = props.getAttribute("id")
        if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 0xFFFFFFFF:
            raise ValueError("invalid native shape ID")
        identity = int(value)
        if identity in all_ids:
            raise ValueError("duplicate native shape ID")
        all_ids[identity] = props
    chosen = {}
    for node in tree.childNodes:
        if node.nodeType != Node.ELEMENT_NODE or node.namespaceURI != PNS:
            continue
        if node.localName not in ("sp", "cxnSp"):
            continue
        props = node.getElementsByTagNameNS(PNS, "cNvPr")
        if len(props) != 1:
            raise ValueError("expected one native shape identity")
        identity = int(props[0].getAttribute("id"))
        if identity in shape_ids:
            chosen[identity] = node
    if set(chosen) != set(shape_ids):
        raise ValueError("selected IDs must be supported top-level native shapes or connectors")
    start = max(all_ids, default=0) + 1
    if start + len(chosen) - 1 > 0xFFFFFFFF:
        raise ValueError("native shape ID space exhausted")
    remap = {old: start + offset for offset, old in enumerate(chosen)}
    # The allowlist is the existing native shape/connector writer's subset,
    # not a claim that arbitrary DrawingML can be cloned safely.
    presentation_tags = {
        "sp", "cxnSp", "nvSpPr", "nvCxnSpPr", "cNvPr", "cNvSpPr",
        "cNvCxnSpPr", "nvPr", "spPr", "txBody",
    }
    drawing_tags = {
        "xfrm", "off", "ext", "prstGeom", "avLst", "noFill", "solidFill",
        "srgbClr", "ln", "prstDash", "headEnd", "tailEnd", "bodyPr",
        "lstStyle", "p", "pPr", "r", "rPr", "t", "endParaRPr", "latin",
        "stCxn", "endCxn", "spLocks", "cxnSpLocks",
    }
    names = {props.getAttribute("name") for props in all_ids.values()}
    clones = []
    receipts = []
    for old, node in chosen.items():
        cloned = node.cloneNode(True)
        props = cloned.getElementsByTagNameNS(PNS, "cNvPr")[0]
        for element in [cloned, *cloned.getElementsByTagName("*")]:
            namespace, tag = element.namespaceURI, element.localName
            if not ((namespace == PNS and tag in presentation_tags)
                    or (namespace == ANS and tag in drawing_tags)):
                raise ValueError("unsupported native shape content for duplication: " + tag)
            for attribute in element.attributes.values():
                if attribute.namespaceURI not in (None, "http://www.w3.org/XML/1998/namespace",
                                                   "http://www.w3.org/2000/xmlns/"):
                    raise ValueError("relationship-bearing or extension attribute cannot be duplicated")
                if attribute.localName in ("id", "spid") and not (
                        element is props or (namespace == ANS and tag in ("stCxn", "endCxn"))):
                    raise ValueError("unsupported native identity attribute")
            if namespace == ANS and tag in ("stCxn", "endCxn"):
                value = element.getAttribute("id")
                if not value.isascii() or not value.isdecimal() or int(value) not in remap:
                    raise ValueError("connector endpoint must belong to selected shapes")
                if chosen[int(value)].localName != "sp":
                    raise ValueError("connector endpoint must target a selected simple shape")
                element.setAttribute("id", str(remap[int(value)]))
        name = props.getAttribute("name") + " [copy " + str(remap[old]) + "]"
        if name in names:
            raise ValueError("duplicate generated shape name")
        names.add(name)
        props.setAttribute("id", str(remap[old]))
        props.setAttribute("name", name)
        clones.append(cloned)
        receipts.append({"source_id": old, "new_id": remap[old], "name": name})
    # Preserve original z-order; append copies before the optional extension
    # list (which must remain the last child of p:spTree).
    boundary = next((node for node in tree.childNodes if node.nodeType == Node.ELEMENT_NODE
                     and node.namespaceURI == PNS and node.localName == "extLst"), None)
    for clone in clones:
        tree.insertBefore(clone, boundary)
    return receipts
