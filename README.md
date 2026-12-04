# Ironmate

Python-first utilities for inspecting and editing PPTX, OOXML and related document formats.

Ironmate keeps the Office formats: PPTX, XLSX and the slide model. The image, pixel-grid and clipboard tools moved to [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo) (`studio_*`, `pixel_grid_*`, `photo_grid_convert`, `image_size_*`, `studio_ingress_*`, `svg_rasterize`), and the card-flow contract is [ascii_artist](https://github.com/myon-bioinformatics/ascii_artist)'s (`flow_mermaid`, `validate_flow`, `patch_flow`). Browser UI is maintained by [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo), surfaced through the [Portfolio tools](https://myon-bioinformatics.github.io/tools/). Brand assets come from [CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle).

## Document operations

```sh
python -S ironmate.py inspect --help
python -S ironmate.py replace --help
python -S ironmate.py pipeline --help
python -S ironmate.py layout --help
python -S ironmate.py xlsx --help
python -S ironmate.py xml --help
```

Sub-feature modules and the Office OOXML helpers live under `ironlib/`. PPTX conversion uses the existing Marp/Mermaid integrations where explicitly requested. Inspecting and editing OOXML remains separate from browser presentation.

### Generic XML and OOXML structure interchange

```sh
python -S ironmate.py xml to-json input.xml -o tree.json
python -S ironmate.py xml from-json tree.json -o restored.xml
python -S ironmate.py xml to-json slides.pptx --part ppt/presentation.xml
```

The stdlib-only `ironlib.xml_structure` module uses an explicit ordered JSON node tree
(`ironmate-xml-structure/1`), with qualified names, namespace declarations, attributes,
mixed text, CDATA, comments and processing instructions. Reparse and structural comparison
are required before serialization succeeds. The limits are UTF-8 XML 1.0, 1 MiB XML,
64 element levels, 20,000 nodes, and no DTD/entity declarations. Namespace prefixes
and QName-valued attribute strings remain available. The original XML declaration,
lexical whitespace outside the root, quote choices, entity spelling and empty-element
syntax are not byte-preserved. Use TalkCompress for exact byte transport.

An OOXML file is a ZIP of typed parts, not simply an XML file. `read_ooxml_part` reads
one explicitly named XML or relationship part without extracting paths. The resulting
tree can be converted back to XML, and the existing package replacement APIs can apply
such a part. Office-specific validation/construction remains in the PPTX and XLSX owners.
There is no arbitrary XML-to-PPTX/XLSX semantic conversion or promise that modifying
an arbitrary part preserves a valid Office package. RDF/XML graph interpretation remains
with ONTO/RDFLib; this XML tool neither extracts triples nor evaluates OWL/SHACL.

## Reproducibility and tests

[CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle) owns the apt setup (`ci/nano_apt.py`, locked here as `vendor/nano_apt.py`); the parent repository owns only cross-repository vendor-lock auditing. CI retains Python 3.15 with Python 3.12 differential checks and tests the genuine PPTX/UNO/Mermaid paths.

```sh
uv run --locked python -m pytest -q -m "not heavy and not network"
python -S ironmate.py tests list
```

The [usage guide](docs/guide.page.json) is published through the parent shared Pages workflow with `guide_brand: Ironmate`. No compatibility layers or migration of discarded editor/pixel formats are supplied.
