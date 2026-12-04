"""Create a PPTX with the pinned PptxGenJS package, then overlay canonical slide XML.

The Node script is allowlisted and does not edit OOXML. Ironmate owns the
JSON ↔ XML mapping, so the slide parts written here are the reversible subset
rather than PptxGenJS's extra run properties.
"""
import json, tempfile
from pathlib import Path; from zipfile import ZipFile

from ironlib.ironmate_cli import run_office_node
from ironlib.pptx_mapping import EMU_PER_INCH, canonical_spec, public_slide, read_slide_xml, write_slide_xml
from ironlib.pptx_ooxml import ordered_slide_members, reorder_sld_id_lst, set_sld_sz, slide_members_and_size
from ironlib.xml_structure import write_replaced_members

ROOT = Path(__file__).resolve().parent.parent


def _package_bytes(spec, slide_payloads, *, display=None):
    """Run PptxGenJS for the package shell, then replace slide parts.

    ``spec`` is what Node sees (slide count, size, background). ``slide_payloads``
    are the OOXML slide parts Ironmate owns, in creation order.
    """
    with tempfile.TemporaryDirectory(prefix='pptxgen-') as directory:
        directory = Path(directory)
        spec_path, package = directory / 'spec.json', directory / 'deck.pptx'
        spec_path.write_text(json.dumps(spec), encoding='utf-8')
        result = run_office_node(ROOT, "pptxgenjs", spec_path, package,
                                 operation="PptxGenJS render")
        if not package.is_file():
            detail = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"PptxGenJS produced no package: {detail}")
        cx = int(round(float(spec['width']) * EMU_PER_INCH))
        cy = int(round(float(spec['height']) * EMU_PER_INCH))
        replacements = {}
        with ZipFile(package) as archive:
            presentation = set_sld_sz(archive.read('ppt/presentation.xml'), cx, cy)
            if display is not None and list(display) != list(range(len(slide_payloads))):
                presentation = reorder_sld_id_lst(presentation, display)
            replacements['ppt/presentation.xml'] = presentation
            members = ordered_slide_members(archive)
            if len(members) != len(slide_payloads):
                raise RuntimeError('PptxGenJS slide count did not match the spec')
            for member, payload in zip(members, slide_payloads):
                replacements[member] = payload
            overlaid = directory / 'overlaid.pptx'
            write_replaced_members(archive, overlaid, replacements)
        return overlaid.read_bytes()


def render_bytes(spec, *, display=None):
    """Return PPTX bytes for a canonical deck spec.

    ``display`` is a permutation of creation indexes. Slide files stay in
    creation order; only ``p:sldIdLst`` changes.
    """
    spec = canonical_spec(spec)
    shell = {'width': spec['width'], 'height': spec['height'],
             'slides': [{'background': slide['background']} if slide.get('background') else {} for slide in spec['slides']]}
    payloads = [write_slide_xml(slide) for slide in spec['slides']]
    return _package_bytes(shell, payloads, display=display)


def read_package_spec(path):
    """Read a deck back into the public slide spec (display order, no shape ids)."""
    with ZipFile(path) as package:
        members, (cx, cy) = slide_members_and_size(package)
        slides = [public_slide(read_slide_xml(package.read(member))) for member in members]
    return {'width': cx / EMU_PER_INCH, 'height': cy / EMU_PER_INCH, 'slides': slides}
