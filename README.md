# Ironmate

Python-first utilities for inspecting and editing PPTX, OOXML and related document formats.

The standalone procedural pixel generator, brand asset copies and independent web editor are no longer shipped in this repository. Browser UI is maintained by [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo), surfaced through the [Portfolio tools](https://myon-bioinformatics.github.io/tools/). Brand assets come from [CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle).

## Document operations

```sh
python -S pptx_inspect.py --help
python -S pptx_replace.py --help
python -S pptx_pipeline.py --help
python -S xlsx_csv.py --help
```

PPTX conversion uses the existing Marp/Mermaid integrations where explicitly requested. Inspecting and editing OOXML remains separate from browser presentation.

## Headless imagery and flow conversion

The remaining `photo_grid.py` and `grid_tools.py` process supplied images, not procedural pixel templates or legacy fixed palettes. `image_studio.py` only converts validated scene data to SVG/PNG/Base64 or exports a heatmap scene; it no longer starts an independent web server or builds a site.

```sh
python -S image_studio.py --help
python -S photo_grid.py --help
python -m grid_tools --help
python -S flow_export.py --help
```

## Reproducibility and tests

The parent repository owns the apt setup (`vendor/nano_apt.py`) and the vendor-lock audit. CI retains Python 3.15 with Python 3.12 differential checks and tests the genuine PPTX/UNO/Mermaid paths.

```sh
uv run --locked python -m pytest -q -m "not heavy and not network"
python -S ironmate_tests.py list
```

The [usage guide](docs/guide.page.json) is published through the parent shared Pages workflow with `guide_brand: Ironmate`. No compatibility layers or migration of discarded editor/pixel formats are supplied.
