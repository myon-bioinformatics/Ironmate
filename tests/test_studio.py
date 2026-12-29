"""Single headless slide-model test entry (browser UI and branding live outside Ironmate)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
# The page's scene functions are PySaiyanWeBoo's (its tests run them); this small stand-in is what a deck asks of them.
_LOAD_STUDIO = r"""
const copy=x=>JSON.parse(JSON.stringify(x));
const C=globalThis.StudioCore={SCHEMA:'ironmate-image-studio/1',
  validate(scene){if(scene?.schema!==C.SCHEMA||!Array.isArray(scene.layers))throw Error('scene');return copy(scene)},
  textLayout:l=>l.text.split(/\r\n?|\n/).map(line=>l.wrap&&line?line.match(/.{1,20}/gsu):[line]),
  arrowGeometry(w,h,head=28,place='tip'){const n=Math.min(head,w,h),x=place==='middle'?w/2:w-n/2;return {points:[[x+n/2,h/2],[x-n/2,h/2+n/2],[x-n/2,h/2-n/2]]}}};
const slide=(width=1280,height=720,title='スライドのタイトル',body='ここに本文を入力します。')=>({schema:C.SCHEMA,width,height,background:'#FFFFFF',
  layers:[['title',title,.08,.16,.045,true],['body',body,.3,.55,.027,false]].map(([id,text,y,h,size,bold])=>({id,kind:'text',name:id,x:width*.075,y:height*y,
    w:width*.85,h:height*h,rotation:0,opacity:1,text,fill:'#000000',fontSize:Math.max(4,width*size),font:'sans',mono:false,bold,wrap:true}))});
const D=require('./ironlib/studio_model.cjs').slides,input=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
"""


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
    assert node("console.log(JSON.stringify([typeof D.pptxRequest, typeof D.exportPptx, typeof D.zip, typeof D.template, typeof D.parse]))") == [
        'function', 'undefined', 'undefined', 'undefined', 'undefined']
    source = (ROOT / 'ironlib/studio_model.cjs').read_text(encoding='utf-8')
    assert all(name not in source for name in ('IronmateTools', 'pixelGridValidate',
                                                'pixelGridResize', 'pixelGridSvg', 'pixelGridHeader', 'ironmate-studio-workspace/1',
                                                'heatmapColor', 'function layerSVG', 'function textLayout', 'const StudioCore'))


def test_studio_originals_round_trip_through_toon():
    # 📜 A slide deck saved as a TOON original reads back as the same checked deck.
    from ironlib.json_structure import dump_toon, parse_toon

    deck = node("const t=slide(1280,720,'題名: A,B','本文');"
                "console.log(D.deckText({schema:D.SCHEMA,title:'資料',slides:[t,D.edit({schema:D.SCHEMA,slides:[t]},'add').deck.slides[1]]}))")
    text = dump_toon(deck)
    assert text.startswith("schema: ironmate-slide-deck/1\n")
    back = parse_toon(text)
    assert back == deck
    assert node("console.log(D.deckText(input))", back) == deck


def test_every_layer_field_round_trips_through_toon():
    # 🔤 ✂️ The scene's own checks are PySaiyanWeBoo's; a deck and its TOON keep what a layer says as written.
    from ironlib.json_structure import dump_toon, parse_toon

    fonts = ["sans-serif", "serif", "Times New Roman", "sans", "mono", None]
    made = node("""
      const page=slide(), sample=page.layers[0];
      page.layers=input.map((face,i)=>{
        const l={...sample,id:"text-"+i,text:"見本 "+i,fontSize:20+i,fill:"#226644",italic:i===0,crop:{x:.07,y:0,w:.93,h:1},blur:2.5};
        if(face===null) delete l.font; else l.font=face;
        return l;
      });
      console.log(D.deckText({schema:D.SCHEMA,slides:[page]}));
    """, fonts)
    original = parse_toon(dump_toon(made))
    assert node("console.log(D.deckText(input))", original) == made == original
    assert [l.get("font") for l in original["slides"][0]["layers"]] == fonts


def test_page_operations_keep_one_to_twenty_pages():
    asked = node("""
      const [a,b]=[slide(1280,720,'a'),slide(1280,720,'b')], deck={schema:D.SCHEMA,slides:[a,b]};
      const did=(action,active,from=deck)=>{try{const r=D.edit(from,action,active);return [r.deck.slides.map(s=>s.layers[0]?.text??''),r.active]}catch(e){return e.message}};
      const full={schema:D.SCHEMA,slides:Array(20).fill(a)};
      console.log(JSON.stringify([did('add',0),did('duplicate',1),did('delete',1),did('delete',0,{schema:D.SCHEMA,slides:[a]}),did('up',1),did('up',0),did('down',0),
        did('add',19,full),did('duplicate',0,full),did('add',2),did('turn',0)]));
    """)
    assert asked == [[["a", "", "b"], 1], [["a", "b", "b"], 2], [["a"], 0], [["a"], 0], [["b", "a"], 0], [["a", "b"], 0], [["b", "a"], 1],
                     "スライドは最大20枚です。", "スライドは最大20枚です。", "スライドの位置が不正です。", "スライドの操作が不正です。"]
