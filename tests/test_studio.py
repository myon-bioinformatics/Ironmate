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
    # 📽 The page measures its deck (pptxRequest); the PPTX is written in Python only (page_ooxml.deck_file).
    assert node("console.log(JSON.stringify([typeof D.pptxRequest, typeof D.exportPptx, typeof D.zip, typeof C.tools, typeof C.composition]))") == [
        'function', 'undefined', 'undefined', 'undefined', 'undefined']
    source = (ROOT / 'ironlib/studio_model.cjs').read_text(encoding='utf-8')
    assert all(name not in source for name in ('IronmateTools', 'pixelGridValidate',
                                                'pixelGridResize', 'pixelGridSvg', 'pixelGridHeader'))
    assert node("console.log(JSON.stringify([typeof C.validate, typeof C.textLayout]))") == [
        'function', 'function']


def test_editor_workspace_history_is_owned_by_pswb():
    # Portfolio's pinned PSWB editor uses deck state, not the retired scene history.
    source = (ROOT / 'ironlib/studio_model.cjs').read_text(encoding='utf-8')
    assert 'ironmate-studio-workspace/1' not in source
    assert node("console.log(JSON.stringify([typeof C.History, typeof C.workspaceText, typeof C.workspaceHistory, typeof C.WORKSPACE_MAX_BYTES, typeof D.pptxRequest]))") == [
        'undefined', 'undefined', 'undefined', 'undefined', 'function']


def test_studio_originals_round_trip_through_toon():
    # 📜 A slide deck saved as a TOON original reads back as the same checked deck.
    from ironlib.json_structure import dump_toon, parse_toon

    deck = node("const t=D.template(1280,720,'題名: A,B','本文');"
                "console.log(D.deckText({schema:D.SCHEMA,title:'資料',slides:[t,D.edit({schema:D.SCHEMA,slides:[t]},'add').deck.slides[1]]}))")
    text = dump_toon(deck)
    assert text.startswith("schema: ironmate-slide-deck/1\n")
    back = parse_toon(text)
    assert back == deck
    assert node("console.log(D.deckText(input))", back) == deck


def test_shared_fonts_round_trip_as_one_face_per_layer_and_render_in_svg():
    from xml.etree import ElementTree as ET

    from ironlib.json_structure import dump_toon, parse_toon

    fonts = ["sans-serif", "serif", "Times New Roman", "sans", "mono", None]
    made = node("""
      const slide=D.template(), sample=slide.layers[0];
      slide.layers=input.map((face,i)=>{
        const l={...sample,id:"text-"+i,text:"見本 "+i,fontSize:20+i,fill:"#226644",italic:i===0};
        if(face===null) delete l.font; else l.font=face;
        return l;
      });
      const deck=D.parse(D.deckText({schema:D.SCHEMA,slides:[slide]}));
      const invalid=[["sans-serif"],"Yu Gothic","x; color:red"].map(font=>{
        try { D.validate({...deck,slides:[{...slide,layers:[{...sample,font}]}]}); return false; }
        catch (error) { return error.message.includes("フォント"); }
      });
      console.log(JSON.stringify({deck,svg:C.svg(deck.slides[0]),invalid}));
    """, fonts)
    original = parse_toon(dump_toon(made["deck"]))
    assert node("console.log(D.deckText(input))", original) == made["deck"]
    assert [l.get("font") for l in original["slides"][0]["layers"]] == fonts
    assert made["invalid"] == [True, True, True]
    elements = ET.fromstring(made["svg"]).findall(".//{http://www.w3.org/2000/svg}text")
    assert [e.get("font-family").split(", ")[0] for e in elements] == [
        "'Noto Sans JP'", "'Noto Serif JP'", "'Times New Roman'", "Meiryo", "'MS Gothic'", "Meiryo"]
    assert [e.get("font-size") for e in elements] == ["20", "21", "22", "23", "24", "25"]
    assert all(e.get("fill") == "#226644" for e in elements)
    assert [e.get("font-style") for e in elements] == ["italic", None, None, None, None, None]
