<!-- image-digest.md -->
# Image digest page

The image-digest computation moved to [PySaiyanWeBoo #210](https://github.com/myon-bioinformatics/PySaiyanWeBoo/pull/210). There is no replacement folder-writing CLI: `image_digest(spec, images)` takes an explicit map of image names to PNG bytes (or decoded RGBA tuples) and returns HTML, Markdown and metadata. Read only image files you intend to include.

Run this from a [PySaiyanWeBoo checkout verified at `378505d`](https://github.com/myon-bioinformatics/PySaiyanWeBoo/tree/378505d9c2df0dcb9f7ccd7ad699ed58a7f6dc65). Save the following as `input.json` and put a small PNG beside it as `input.png`:

```json
{
  "schema": "ironmate-image-digest-input/1",
  "title": "Published app run",
  "rows": [
    "home"
  ],
  "cols": [
    "Linux-chromium-desktop"
  ],
  "cells": [
    {
      "row": "home",
      "col": "Linux-chromium-desktop",
      "image": "input.png",
      "status": "pass"
    }
  ]
}
```

Run this Python code (standard library only):

```python
import json
from pathlib import Path
from pysaiyanweboo import image_digest

spec = json.loads(Path("input.json").read_text(encoding="utf-8"))
images = {"input.png": Path("input.png").read_bytes()}
html, markdown, info = image_digest(spec, images)
out = Path("digest")
out.mkdir()
(out / "digest.html").write_text(html, encoding="utf-8")
(out / "summary.md").write_text(markdown, encoding="utf-8")
(out / "digest.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
```

For a larger spec, supply each referenced image in the map. The page includes embedded thumbnails; the metadata keeps the `ironmate-image-digest/1` schema. Pass/fail comes from the input, not from pixel differences.

The [historical Ironmate CLI guide](https://github.com/myon-bioinformatics/Ironmate/blob/de2dcf7d684a0dfc354b8f2d9a75d25e35f1ba77/docs/image-digest.md) documents the removed CLI, including its Node bridge and JSON errors. Use the pinned historical checkout only if you need that historical interface.
