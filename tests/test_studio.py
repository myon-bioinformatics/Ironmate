"""Single headless slide-model test entry (browser UI and branding live outside Ironmate)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_LOAD_STUDIO = (
    "const fs=require('node:fs'),c=require('./ironlib/studio_model.cjs');"
    "const C=c,D=c.slides,T=c.tools,input=JSON.parse(fs.readFileSync(0,'utf8'));"
)


def node(script, data=None, *args):
    """Execute the real slide model without a local site or a replacement JS runtime."""
    if not shutil.which('node'):
        pytest.skip('Node.js unavailable')
    result = subprocess.run(
        ['node', '-e', _LOAD_STUDIO + script, *map(str, args)],
        cwd=ROOT, input=json.dumps(data), text=True, capture_output=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


def test_headless_studio_does_not_ship_deprecated_browser_site_or_brands():
    import image_studio
    import grid_tools
    assert not hasattr(image_studio, 'public_assets')
    assert not hasattr(image_studio, 'build_site')
    assert not hasattr(image_studio, 'StudioHandler')
    assert not (ROOT / 'pixel_grid.py').exists()
    assert not (ROOT / 'studio/brand').exists()
    assert not (ROOT / 'Dockerfile.pages').exists()
    assert 'make' not in grid_tools.__all__ and 'recolor' not in grid_tools.__all__


def test_headless_mosaic_uses_content_not_legacy_procedural_templates():
    from image_studio import mosaic
    art = {'schema': 'ironmate-pixel-grid/1', 'width': 2, 'height': 2,
           'colors': ['#00000000', '#FF0000FF'], 'pixels': [[0, 1], [1, 0]]}
    result = mosaic(art, cell=2, levels=256)
    assert (result['width'], result['height']) == (2, 2)
    assert result['pixels'] == [[0, 0], [0, 0]]
    assert result['colors'][0].endswith('80')
