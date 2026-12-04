"""Single headless slide-model test entry (browser UI and branding live outside Ironmate)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_LOAD_STUDIO = (
    "const fs=require('node:fs'),c=require('./ironlib/studio_model.cjs');"
    "const C=c,D=c.slides,input=JSON.parse(fs.readFileSync(0,'utf8'));"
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


def test_only_the_office_slide_model_remains_here():
    # 🧹 Image, pixel-grid and flow tools moved out (PySaiyanWeBoo / ascii_artist); Ironmate keeps Office.
    gone = ('image_studio.py', 'photo_grid.py', 'grid_tools.py', 'ironmate_image.py', 'studio_ingress.py',
            'flow_export.py', 'flow_workspace.py', 'pixel_grid.py', 'studio', 'examples', 'Dockerfile.pages',
            'ironlib/grid_output.py', 'ironlib/size_estimate.py', 'ironlib/svg_raster.py',
            'ironlib/dragowing_heatmap.py', 'vendor/workbench', 'vendor/pysaiyanweboo.py', 'vendor/pillow_min.py')
    assert not [name for name in gone if (ROOT / name).exists()]
    assert node("console.log(JSON.stringify([typeof D.exportPptx, typeof C.tools, typeof C.composition]))") == [
        'function', 'undefined', 'undefined']
    source = (ROOT / 'ironlib/studio_model.cjs').read_text(encoding='utf-8')
    assert all(name not in source for name in ('IronmateTools', 'pixelGridValidate',
                                                'pixelGridResize', 'pixelGridSvg', 'pixelGridHeader'))
    assert node("console.log(JSON.stringify([typeof C.validate, typeof C.textLayout]))") == [
        'function', 'function']


def test_editor_workspace_history_is_owned_by_pswb():
    # Portfolio's pinned PSWB editor uses deck state, not the retired scene history.
    source = (ROOT / 'ironlib/studio_model.cjs').read_text(encoding='utf-8')
    assert 'ironmate-studio-workspace/1' not in source
    assert node("console.log(JSON.stringify([typeof C.History, typeof C.workspaceText, typeof C.workspaceHistory, typeof C.WORKSPACE_MAX_BYTES, typeof D.exportPptx]))") == [
        'undefined', 'undefined', 'undefined', 'undefined', 'function']
