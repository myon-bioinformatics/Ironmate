"""PPTX ZIP, relationship, native-object and serialization contracts."""
import json
import posixpath
from pathlib import Path; from xml.etree import ElementTree as ET; from zipfile import ZipFile

import pytest
from ironlib.pptx_ooxml import require_package, ordered_slide_members
from tests.test_studio import node  # 🟨 STUDIO_JS loader shared with test_studio (C, D = slides)


from ironlib.vendor_loader import load_vendored


run_cli = load_vendored("ironmate_cli_args", "vendor/cli_args.py").run_cli
from ironlib.xml_structure import inspect_openxml

ROOT = Path(__file__).resolve().parents[1]
NS = {'p':'http://schemas.openxmlformats.org/presentationml/2006/main',
      'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
      'r':'http://schemas.openxmlformats.org/package/2006/relationships'}


def verify_package(path, expected_slides):
    assert require_package(path) == expected_slides
    report = inspect_openxml(path)
    assert report["kind"] == "pptx" and report["issues"] == [], report["issues"]
    with ZipFile(path) as archive:
        names = archive.namelist()
        assert len(names) == len(set(names)) and archive.testzip() is None
        roots = {name:ET.fromstring(archive.read(name)) for name in names if name.endswith(('.xml','.rels'))}
        # The shared probe owns dangling targets, XML roots and duplicate relationship IDs.
        # This fixture additionally forbids external links and checks type declarations.
        assert all(rel.get('TargetMode') != 'External'
                   for name, root in roots.items() if name.endswith('.rels') for rel in root)
        types=roots['[Content_Types].xml']
        keys=[(e.tag,e.get('Extension') or e.get('PartName')) for e in types]
        assert len(keys)==len(set(keys))
        return [roots[name] for name in ordered_slide_members(archive)]


def test_native_multiple_slides_text_format_geometry_and_package_relationships(tmp_path):
    output=tmp_path/'native.pptx'
    node("""const first=D.template(1280,720,'Title <>&','本文\\nSecond line');
    first.layers[0].opacity=.5;
    first.layers.push({id:'arrow',kind:'arrow',name:'Arrow',x:200,y:400,w:600,h:100,rotation:30,opacity:1,fill:'#000000',stroke:'#000000',strokeWidth:4,headStyle:'triangle',headPlacement:'middle',headSize:28});
    D.exportPptx({schema:D.SCHEMA,title:'My deck',slides:[first,D.template(1280,720,'Second','Editable')]}).then(r=>require('fs').writeFileSync(process.argv[1],r.data));""",None,output)
    slides=verify_package(output,2)
    assert [n.text for n in slides[0].findall('.//a:t',NS)]==['Title <>&','本文','Second line']
    title=slides[0].find('.//p:sp/p:txBody/a:p/a:r/a:rPr',NS)
    assert title.get('b')=='1' and title.get('sz')=='3240'
    assert title.find('a:latin',NS).get('typeface')=='Meiryo'
    assert title.find('a:solidFill/a:srgbClr/a:alpha',NS).get('val')=='50000'
    assert not slides[0].findall('.//p:pic',NS)
    group=slides[0].find('.//p:grpSp',NS)
    assert group.find('p:grpSpPr/a:xfrm',NS).get('rot')=='1800000'
    assert len(group.findall('p:sp',NS))==2
    assert len(group.findall('.//a:custGeom/a:pathLst/a:path/a:lnTo',NS))==2


def test_repeated_pngs_share_media_and_raw_deck_inspection(tmp_path):
    from ironlib.pptx_inspect import inspect
    from zlib import crc32

    output = tmp_path / "media.pptx"
    # Distinct valid 1x1 PNGs with equal lengths and ZIP CRCs.
    colors = [bytes.fromhex(value) for value in (
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da63689afe40190005b5021d6f7ea2430000000049454e44ae426082",
        "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d4944415478da6358d9fad10d0006600266eb00dcc70000000049454e44ae426082",
    )]
    assert len(colors[0]) == len(colors[1]) and crc32(colors[0]) == crc32(colors[1])
    result = node("""
        const scene = D.template();
        for (const layer of scene.layers) layer.mono = true;
        const other = D.template();
        other.layers[0].mono = true;
        other.layers[0].x += 20;
        const images = [input[0], input[1], input[0]];
        D.exportPptx({schema:D.SCHEMA, slides:[scene, other]},
          () => Uint8Array.from(images.shift())).then(result => {
            require('fs').writeFileSync(process.argv[1], result.data);
            console.log(JSON.stringify(result.images));
          });
    """, [list(color) for color in colors], output)
    assert result == 3
    slides = verify_package(output, 2)
    assert [len(slide.findall('.//p:pic', NS)) for slide in slides] == [2, 1]
    with ZipFile(output) as package:
        media = sorted(name for name in package.namelist() if name.startswith("ppt/media/"))
        assert [package.read(name) for name in media] == colors
        for i, expected in enumerate([colors, colors[:1]], 1):
            rels = ET.fromstring(package.read(f"ppt/slides/_rels/slide{i}.xml.rels"))
            by_id = {rel.get("Id"): rel.get("Target") for rel in rels}
            rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}embed"
            targets = [by_id[blip.attrib[rid]] for blip in slides[i-1].findall(".//a:blip", NS)]
            assert [package.read(posixpath.normpath("ppt/slides/" + target)) for target in targets] == expected

    raw = output.read_bytes()
    report = inspect(raw)
    assert report["source"] == "<memory>" and report["slides"] == inspect(output)["slides"]
    output.unlink()
    cli = run_cli(ROOT / "ironmate.py", "inspect", "-", python_options=("-S",), stdin=raw, cwd=tmp_path)
    assert cli.returncode == 0, cli.stderr
    assert cli.json() == report
    assert not list(tmp_path.iterdir())


def test_invalid_decks_and_xml_control_characters_fail_without_a_pptx(tmp_path):
    cases=node("""const base={schema:D.SCHEMA,slides:[D.template()]};const failures=[];
    for(const value of [{...base,slides:[]},{...base,slides:Array(21).fill(D.template())},{...base,slides:[D.template(),D.template(640,480)]}]){try{D.validate(value);failures.push(false)}catch{failures.push(true)}}
    base.slides[0].layers[0].text='bad\\0text';D.exportPptx(base).then(()=>failures.push(false)).catch(()=>failures.push(true)).finally(()=>console.log(JSON.stringify(failures)));""")
    assert cases==[True]*4


def test_deck_roundtrip_does_not_mutate_sources_and_preserves_bold():
    result=node("""const first=D.template(),before=JSON.stringify(first);const deck={schema:D.SCHEMA,title:'日本語',slides:[first,first]};const restored=D.parse(D.deckText(deck));restored.slides[0].layers[0].text='changed';console.log(JSON.stringify({same:JSON.stringify(first)===before,other:restored.slides[1].layers[0].text,bold:restored.slides[1].layers[0].bold}));""")
    assert result=={'same':True,'other':'スライドのタイトル','bold':True}


def test_generated_shell_matches_the_existing_locked_js_writer():
    if not (ROOT/'node_modules/pptxgenjs').is_dir():
        pytest.skip('npm ci is needed to regenerate the shell')
    from scripts.build_slide_shell import shell_data
    assert shell_data() == json.loads((ROOT / 'ironlib/slide_shell.json').read_text())


def test_rejects_fonts_outside_office_xml_range():
    result=node("""(async()=>{const results=[];for(const [w,h,fontSize] of [[4096,1024,4],[64,64,512]]){const scene=D.template(w,h);scene.layers[0].fontSize=fontSize;try{await D.exportPptx({schema:D.SCHEMA,slides:[scene]});results.push(false)}catch{results.push(true)}}console.log(JSON.stringify(results));})();""")
    assert result==[True,True]


def test_wrapping_words_graphemes_explicit_breaks_and_legacy_behavior():
    result = node(r"""
    const layout=(text,w,wrap=true)=>C.textLayout({text,w,wrap},s=>[...new Intl.Segmenter('ja',{granularity:'grapheme'}).segment(s)].length);
    const samples={exact:layout('hello world',5),words:layout('one two three',7),
      jp:layout('日本語の長い文章を折り返します。',6),
      emoji:layout('👨‍👩‍👧‍👦e\u0301🇯🇵XYZ',1),
      explicit:layout('first\r\n\r\nlast\n',20),legacy:layout('hello world',5,false),
      long:layout('abcdefghij',3)};
    console.log(JSON.stringify(samples));""")
    data = result
    assert data['exact'] == [['hello', 'world']]
    assert data['words'] == [['one two', 'three']]
    assert ''.join(data['jp'][0]) == '日本語の長い文章を折り返します。'
    assert all(len(line) <= 6 for line in data['jp'][0])
    assert data['emoji'] == [['👨‍👩‍👧‍👦', 'é', '🇯🇵', 'X', 'Y', 'Z']]
    assert data['explicit'] == [['first'], [''], ['last'], ['']]
    assert data['legacy'] == [['hello world']]
    assert data['long'] == [['abc', 'def', 'ghi', 'j']]


def test_wrapping_pptx_uses_shared_layout_and_preserves_native_properties(tmp_path):
    output = tmp_path / 'wrapped.pptx'
    result = node(r"""
    (async()=>{const scene=D.template();
    Object.assign(scene.layers[0],{text:'日本語の長い文章と English words repeat here.\n\nLast line\n',w:200,h:60,fontSize:32,bold:true,rotation:23});
    Object.assign(scene.layers[1],{text:'https://example.test/'+ 'longurl'.repeat(8),w:250,font:'mono',fontSize:24});
    const source=JSON.stringify(scene), data=await D.exportPptx({schema:D.SCHEMA,slides:[scene,D.template()]});
    require('fs').writeFileSync(process.argv[1],data.data);
    console.log(JSON.stringify({layouts:scene.layers.map(l=>C.textLayout(l)),unchanged:source===JSON.stringify(scene)}));})();""", None, output)
    expected = result
    assert expected['unchanged']
    slides = verify_package(output, 2)
    shapes = slides[0].findall('.//p:sp', NS)
    for shape, paragraphs in zip(shapes, expected['layouts']):
        actual = []
        for paragraph in shape.findall('p:txBody/a:p', NS):
            actual.append([t.text or '' for t in paragraph.findall('a:r/a:t', NS)])
            assert len(paragraph.findall('a:br', NS)) == len(actual[-1]) - 1
        assert actual == paragraphs
        assert shape.find('p:txBody/a:bodyPr', NS).get('wrap') == 'square'
        assert shape.find('p:txBody/a:bodyPr/a:noAutofit', NS) is not None
        assert shape.find('p:txBody/a:p/a:pPr/a:lnSpc/a:spcPts', NS) is not None
    assert shapes[0].find('p:spPr/a:xfrm', NS).get('rot') == str(23 * 60000)
    assert shapes[0].find('.//a:rPr', NS).get('b') == '1'
    assert shapes[1].find('.//a:latin', NS).get('typeface') == 'MS Gothic'
    assert not slides[0].findall('.//p:pic', NS)


def test_legacy_decks_default_to_wrap_without_mutation_and_false_is_preserved():
    result = node("""const scene=D.template();
    delete scene.layers[0].wrap;scene.layers[1].wrap=false;
    const source=JSON.stringify(scene),deck=D.parse(D.deckText({schema:D.SCHEMA,slides:[scene]}));
    let invalid=false;try{scene.layers[0].wrap='yes';C.validate(scene)}catch{invalid=true}
    console.log(JSON.stringify({wrapped:deck.slides[0].layers.map(l=>l.wrap),invalid,
      originalMissing:!Object.hasOwn(JSON.parse(source).layers[0],'wrap')}));""")
    assert result == {'wrapped': [True, False], 'invalid': True,
                                        'originalMissing': True}


def test_python_deck_writer_writes_what_the_js_writer_writes():
    """🐍 page_ooxml.deck_pptx (the canonical writer) against D.exportPptx on random decks: the same PPTX byte for byte,
    the same counts and the same refusals. JS checks the deck, measures the text and gives the arrow heads."""
    import base64, hashlib, random
    from ironlib.page_ooxml import deck_layer_native, deck_pptx

    # Fixed seed keeps the valid/refused deck mix reproducible while the generated decks remain varied.
    rng = random.Random(20261216)
    num = lambda a, b: rng.choice([rng.randint(int(a), int(b)), round(rng.uniform(a, b), rng.randint(0, 6))])
    color = lambda: rng.choice(["#000000", "#ff8800", "#18A7A1"])
    png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")

    def layer(i):
        kind = rng.choice(["text", "text", "rect", "ellipse", "triangle", "arrow"])
        made = {"id": f"l{i}", "kind": kind, "name": rng.choice([f"L{i}", "名前 <&>"]), "x": num(-50, 1280), "y": num(-50, 720),
                "w": num(8, 1280), "h": num(8, 720), "rotation": num(-360, 360), "opacity": num(0, 1)}
        if kind == "text":
            made.update(text=rng.choice(["Title <>&", "本文\nSecond line", "long " * 30, "日本語の長い文章を折り返します。", ""]), fill=color(),
                        fontSize=num(16, 200), font=rng.choice(["sans", "mono", "sans-serif", "serif", "Times New Roman"]), mono=rng.random() < .15, bold=rng.random() < .5,
                        **({"wrap": rng.random() < .6} if rng.random() < .7 else {}), **({"italic": True} if rng.random() < .3 else {}))
        else:
            made.update(fill=rng.choice([color(), "none"]), stroke=color(), strokeWidth=rng.choice([0, num(0, 64)]),
                        **({"headStyle": rng.choice(["triangle", "beginner"]), "headSize": num(4, 120), "headPlacement": rng.choice(["tip", "middle"])}
                           if kind == "arrow" and rng.random() < .6 else {}))
        return made

    decks = [{"schema": "ironmate-slide-deck/1", "title": rng.choice(["My deck", "資料 <1> & $& $$", "bad\x01"]),
              "slides": [{"schema": "ironmate-image-studio/1", "width": 1280, "height": 720, "background": rng.choice(["#FFFFFF", "none"]),
                          "layers": [layer(i) for i in range(rng.randint(0, 5))]} for _ in range(rng.randint(1, 3))]} for _ in range(12)]
    shell = json.loads((ROOT / "ironlib/slide_shell.json").read_text(encoding="utf-8"))
    made = node("""(async()=>{const crypto=require('node:crypto'),png=Uint8Array.from(Buffer.from(input.png,'base64')),out=[];
      for(const deck of input.decks){try{const checked=D.validate(deck),layers=checked.slides.flatMap(s=>s.layers),
        r=await D.exportPptx(deck,()=>png);
        out.push({checked,sha:crypto.createHash('sha256').update(r.data).digest('hex'),native:r.native,images:r.images,
          lines:layers.filter(l=>l.kind==='text').map(l=>C.textLayout(l)),
          points:layers.filter(l=>l.kind==='arrow').map(l=>C.arrowGeometry(l.w,l.h,l.headSize??28,l.headPlacement??'tip').points)});}
      catch(e){out.push({error:e.message})}}console.log(JSON.stringify(out));})();""",
               {"decks": decks, "png": base64.b64encode(png).decode()})
    for deck, js in zip(decks, made):
        if "error" in js:
            continue
        layers = [l for s in js["checked"]["slides"] for l in s["layers"]]
        lines = iter(js["lines"][[l for l in layers if l["kind"] == "text"].index(l)] for l in layers if l["kind"] == "text" and deck_layer_native(l))
        points = iter(js["points"][[l for l in layers if l["kind"] == "arrow"].index(l)] for l in layers if l["kind"] == "arrow" and deck_layer_native(l))
        ours = deck_pptx(js["checked"], shell, lambda l, s: png, text_lines=lambda l: next(lines), arrow_points=lambda l: next(points))
        assert (hashlib.sha256(ours["data"]).hexdigest(), ours["native"], ours["images"]) == (js["sha"], js["native"], js["images"])
    refused = [deck for deck, js in zip(decks, made) if "error" in js and "制御文字" in js["error"]]
    for deck in refused:
        with pytest.raises(ValueError, match="制御文字"):
            deck_pptx({**deck, "slides": [{**deck["slides"][0], "layers": []}]}, shell, text_lines=list, arrow_points=list)
    assert sum("sha" in js for js in made) >= 6, made


def test_pptx_records_layer_typeface_for_latin_and_ja(tmp_path):
    output = tmp_path / "typefaces.pptx"
    faces = ["sans-serif", "serif", "Times New Roman", "sans", "mono"]
    node("""
      const slide=D.template();
      slide.layers=input.map((font,i)=>({...slide.layers[0],id:"txt-"+i,text:"Text 和文",font}));
      D.exportPptx({schema:D.SCHEMA,slides:[slide]}).then(
        r=>fs.writeFileSync(process.argv[1],r.data));
    """, faces, output)
    slide, = verify_package(output, 1)
    runs = slide.findall(".//p:txBody/a:p/a:r/a:rPr", NS)
    for script, expected in {
        "latin": ["Arial", "Times New Roman", "Times New Roman", "Meiryo", "MS Gothic"],
        "ea": ["MS Gothic", "MS Mincho", "MS Mincho", "Meiryo", "MS Gothic"],
    }.items():
        assert [r.find(f"a:{script}", NS).get("typeface") for r in runs] == expected
