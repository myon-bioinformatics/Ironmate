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


_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="


def _image(**fields):
    return {"id": "E", "kind": "image", "x": 10, "y": 20, "w": 300, "h": 200, "rotation": 0, "opacity": 1,
            "src": _PNG, "cell": 1, "levels": 256, **fields}


def test_image_crop_and_blur_are_checked_and_drawn_as_standard_svg():
    # ✂️ 🌫️ crop → mosaic → blur, the same answers and bytes as PySaiyanWeBoo's studio_validate / studio_layer_svg (PSWB #729).
    plain = (f'<g data-layer="E" transform="translate(10 20) rotate(0 150 100)" opacity="1"><image href="{_PNG}" width="300" height="200" '
             'preserveAspectRatio="none" image-rendering="pixelated"/></g>')
    cropped = (f'<svg width="300" height="200" viewBox="0.1 0.2 0.3 0.4" preserveAspectRatio="none"><image href="{_PNG}" width="1" height="1" '
               'preserveAspectRatio="none" image-rendering="pixelated"/></svg>')
    crop = {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}

    def blurred(body, sigma, edge, w, h, layer_id="45"):
        return (f'<defs><clipPath id="box-{layer_id}"><rect width="300" height="200"/></clipPath><filter id="blur-{layer_id}" filterUnits="userSpaceOnUse" '
                f'x="-{edge}" y="-{edge}" width="{w}" height="{h}" color-interpolation-filters="sRGB"><feGaussianBlur stdDeviation="{sigma}"/></filter></defs>'
                f'<g clip-path="url(#box-{layer_id})"><g filter="url(#blur-{layer_id})">{body}</g></g>')

    accepted = [
        (_image(), plain),
        (_image(crop={"x": 0, "y": 0, "w": 1, "h": 1}, blur=0), plain),  # the whole picture, no blur: the SVG it always was
        (_image(crop=crop), plain.replace(plain[plain.index("<image"):plain.index("</g>")], cropped)),
        (_image(blur=4), plain.replace(plain[plain.index("<image"):plain.index("</g>")],
                                       blurred(plain[plain.index("<image"):plain.index("</g>")], 4, 12, 324, 224))),
        (_image(crop=crop, cell=8, levels=4, blur=2.5, rotation=30, id="é"),
         '<g data-layer="é" transform="translate(10 20) rotate(30 150 100)" opacity="1">' + blurred(cropped, 2.5, 7.5, 315, 215, "e9") + '</g>'),
        (_image(crop=crop, blur=1, mono=True, fill="#123ABC", sampling="smooth"),
         '<g data-layer="E" transform="translate(10 20) rotate(0 150 100)" opacity="1"><defs><mask id="ink-45" mask-type="alpha" maskUnits="userSpaceOnUse" '
         'x="0" y="0" width="300" height="200">' + blurred(cropped.replace("pixelated", "auto"), 1, 3, 306, 206)
         + '</mask></defs><rect width="300" height="200" fill="#123ABC" mask="url(#ink-45)"/></g>'),
        (_image(crop={"x": 0.07, "y": 0, "w": 0.93, "h": 1}), None),  # 0.07 + 0.93 is a hair over 1 in binary: allowed
    ]
    bad_crop, bad_blur = "切り抜きの指定が不正です", "ぼかしの指定が不正です"
    refused = [(_image(crop=value), bad_crop) for value in (
        None, [0, 0, 1, 1], "0 0 1 1", 1, True, {}, {"x": 0, "y": 0, "w": 1}, {"x": 0, "y": 0, "w": 0, "h": 1}, {"x": 0, "y": 0, "w": 1, "h": 0},
        {"x": -0.1, "y": 0, "w": 0.5, "h": 1}, {"x": 0.6, "y": 0, "w": 0.5, "h": 1}, {"x": 0, "y": 0.7, "w": 1, "h": 0.30000001},
        {"x": 0, "y": 0, "w": 1.5, "h": 1}, {"x": "0", "y": 0, "w": 1, "h": 1}, {"x": True, "y": 0, "w": 1, "h": 1})]
    refused += [(_image(blur=value), bad_blur) for value in (-1, 64.0001, "4", None, True, [4], {})]
    refused += [(_image(crop={"x": 0, "y": 0, "w": 0, "h": 1}, blur=-1), bad_crop), (_image(cell=0, blur=-1), "モザイク設定が不正です")]
    got = node("""
      const scene=l=>({schema:C.SCHEMA,width:1280,height:720,background:"#FFFFFF",layers:[l]});
      const answer=l=>{try{return {ok:C.validate(scene(l)).layers[0],svg:C.layerSVG(l)}}catch(e){return {error:e.message}}};
      console.log(JSON.stringify({answers:input.map(answer),
        whole:C.svg(scene(input[2])).includes(C.layerSVG(input[2])),
        deck:D.validate({schema:D.SCHEMA,slides:[scene(input[4])]}).slides[0].layers[0],
        rects:[[{},640,480],[{crop:{x:0.25,y:0.5,w:0.5,h:0.25}},640,480],[{crop:{x:0.999,y:0.999,w:0.001,h:0.001}},3,3],
               [{crop:{x:0.07,y:0,w:0.93,h:1}},100,50]].map(a=>C.imageCropRect(...a))}));
    """, [layer for layer, _ in accepted + refused])
    answers = got["answers"]
    for (layer, svg), answer in zip(accepted, answers):
        assert answer["ok"] == layer  # crop and blur stay in the checked scene as written
        assert svg is None or answer["svg"] == svg
    assert [a.get("error") for a in answers[len(accepted):]] == [message for _, message in refused]
    assert got["whole"] and got["deck"] == accepted[4][0]
    assert got["rects"] == [[0, 0, 640, 480], [160, 240, 320, 120], [2, 2, 1, 1], [7, 0, 93, 50]]


def test_a_heatmap_without_axis_labels_is_drawn_without_them():
    # 🌡️ xlabels / ylabels are optional: validate accepted a heatmap without them and layerSVG then threw (PSWB #753 draws the same bytes).
    base = {"kind": "heatmap", "id": "h", "x": 0, "y": 0, "w": 320, "h": 240, "rotation": 0, "opacity": 1,
            "z": [[1, 2], [3, None]], "low": 0, "high": 4, "levels": 0, "palette": ["#ffffff", "#1d4ed8"]}
    layers = [base, base | {"xlabels": ["a", "b"]}, base | {"ylabels": ["p", "q"]}, base | {"xlabels": ["a", "b"], "ylabels": ["p", "q"]},
              base | {"xlabels": None, "ylabels": None}]
    none, only_x, only_y, both, nulls = node("console.log(JSON.stringify(input.map(l=>C.layerSVG(l))))", layers)
    assert none == nulls and "<title>1</title>" in none and "<title>欠測</title>" in none
    assert none.count("<text ") == 1                                   # the range line alone
    assert "<title>a: 1</title>" in only_x and only_x.count("<text ") == 3
    assert "<title>p: 1</title>" in only_y and "<title>q: 欠測</title>" in only_y and only_y.count("<text ") == 3
    assert "<title>p / a: 1</title>" in both and both.count("<text ") == 5
