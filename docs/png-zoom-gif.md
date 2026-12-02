# PNG zoom and return GIF

For a still PNG, use `zoom_shots` followed by `encode_gif` in [PySaiyanWeBoo #210](https://github.com/myon-bioinformatics/PySaiyanWeBoo/pull/210). `GifCamera.zoom` is the one-way live-page operation, not a replacement for this zoom-and-return recipe.

Run this from a [PySaiyanWeBoo checkout verified at `378505d`](https://github.com/myon-bioinformatics/PySaiyanWeBoo/tree/378505d9c2df0dcb9f7ccd7ad699ed58a7f6dc65). Use a Python environment with Pillow installed and put `input.png` beside the module:

```python
from pathlib import Path
from pysaiyanweboo import encode_gif, zoom_shots

png = Path("input.png").read_bytes()
shots = zoom_shots(png, anchors=("bottom-left",), factor=3, steps=16,
                   frame_ms=60, hold_ms=400)
with Path("zoom.gif").open("xb") as out:
    out.write(encode_gif(shots, tail_ms=460))
```

This uses the historical bottom-left focus, 60 ms frame interval and 400 ms holds; the final 460 ms includes one frame interval. Use a tuple of named anchors, arrow emoji, or normalized coordinate pairs for multiple stops. GIF encoding may combine identical adjacent frames. The example refuses to overwrite an existing `zoom.gif`.

The [historical Ironmate CLI guide](https://github.com/myon-bioinformatics/Ironmate/blob/de2dcf7d684a0dfc354b8f2d9a75d25e35f1ba77/docs/png-zoom-gif.md) documents the removed CLI and its old flags.
