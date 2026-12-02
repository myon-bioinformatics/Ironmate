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
```

Sub-feature modules and the Office OOXML helpers live under `ironlib/`. PPTX conversion uses the existing Marp/Mermaid integrations where explicitly requested. Inspecting and editing OOXML remains separate from browser presentation.

## Reproducibility and tests

[CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle) owns the apt setup (`ci/nano_apt.py`, locked here as `vendor/nano_apt.py`); the parent repository owns only cross-repository vendor-lock auditing. CI retains Python 3.15 with Python 3.12 differential checks and tests the genuine PPTX/UNO/Mermaid paths.

```sh
uv run --locked python -m pytest -q -m "not heavy and not network"
python -S ironmate.py tests list
```

The [usage guide](docs/guide.page.json) is published through the parent shared Pages workflow with `guide_brand: Ironmate`. No compatibility layers or migration of discarded editor/pixel formats are supplied.
