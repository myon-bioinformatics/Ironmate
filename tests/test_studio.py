"""🎨 Image Studio and its neighbours: the studio, comparison, digest, ironmate_image, alignment, candidate selection, CSS, delivery, quality, ingress, shape metrics, workspace, browser matrix and flow export."""

import base64
import copy
import functools
import importlib.util
import json
import math
import random
import re
import shutil
import subprocess
import sys
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from xml.etree import ElementTree as ET

import pytest
from ironlib.vendor_loader import load_vendored
pysaiyanweboo = load_vendored("ironmate_pswb", "vendor/pysaiyanweboo.py")

ROOT = Path(__file__).resolve().parents[1]
import flow_export as f
import flow_workspace as w
import grid_tools
import grid_tools as g
import image_compare as c
import image_compare as compare
import image_studio
import image_studio as s
import image_studio as studio
import ironmate_image as im
import studio_ingress as ingress
from flow_export import render_flow
from grid_tools import encode, make
from ironlib import mermaid_svg, studio_candidate_selection as selection
from ironlib.pptx_spec import arrow_geometry
from ironlib.studio_image_quality import (invert_translation, translate_rgba, compare_rgba, metrics)
from photo_grid import decode_png
from research import quality_selection_experiment as study
from studio_ingress import MAX_BYTES, decode, parse_shelf


def load_vendored(name, relpath):
    """Load a vendored file by path under a repo-unique name (cli_args README: Loading a vendored copy)."""
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / relpath)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


_cli_args = load_vendored("ironmate_cli_args", "vendor/cli_args.py")
Command = _cli_args.Command
run_cli = _cli_args.run_cli
run_command = _cli_args.run_command
_ascii_artist = load_vendored("ironmate_ascii_artist", "vendor/ascii_artist.py")
MAX_INPUT = _ascii_artist.FLOW_MAX_INPUT
flow_html = _ascii_artist.flow_html
flow_mermaid = _ascii_artist.flow_mermaid


# ═══ · image studio ══════════════════════════════════════════════════════════════════════════════════════
# Cross-runtime color/mosaic oracles, editable data, local server and output contracts.

_LOAD_STUDIO = (
    "const fs=require('node:fs'),c=require('./ironlib/studio_model.cjs');"
    "const C=c,D=c.slides,T=c.tools,input=JSON.parse(fs.readFileSync(0,'utf8'));"
)


def node(script, data=None, *args):
    """🟨 STUDIO_JS を Node で読んでから script を走らせる、テスト共通の 1 つの入口。

    c / C = StudioCore、D = slides、T = tools、input = data（stdin の JSON）、process.argv[1:] = args。
    script が JSON を出せばそれを返す（何も出さなければ None）。test_browser_slides / test_pages_tools もこれを使う。
    """
    if not shutil.which('node'):
        pytest.skip('Node.js required for browser-independent JS core checks')
    run = subprocess.run(['node', '-e', _LOAD_STUDIO + script, *map(str, args)],
                         cwd=ROOT, input=json.dumps(data), text=True, capture_output=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout) if run.stdout.strip() else None


def test_markdown_split_matches_shared_provider_contract():
    fixture = json.loads((ROOT / "tests/fixtures/markdown-slide-split.json").read_text(encoding="utf-8"))
    assert fixture["schema"] == "markdown-slide-split/1"
    cases = fixture["cases"]
    provider = load_vendored("ironmate_markdown_slides", "vendor/markdown.py")
    actual = node('console.log(JSON.stringify(input.map(text => c.splitMarkdownSlides(text))))',
                  [case["input"] for case in cases])
    for case, slides in zip(cases, actual, strict=True):
        assert provider.split_slides(case["input"]) == case["expected"], case["id"]
        assert slides == case["expected"], case["id"]


def test_song_beep_plan_keeps_frequency_transposition_and_part_order():
    result = node('''
const {arrangeSong, planSong} = c.composition;
const parts = arrangeSong("Verse = I V\\nChorus = vi", "Chorus Verse Chorus");
console.log(JSON.stringify({parts, c120: planSong(parts, "C", 120), d60: planSong(parts, "D", 60)}));
''')
    assert [part["name"] for part in result["parts"]] == ["Chorus", "Verse", "Chorus"]
    midi = [69, 72, 76, 60, 64, 67, 67, 71, 74, 69, 72, 76]
    for key, shift, step in [("c120", 0, 0.25), ("d60", 2, 0.5)]:
        plan = result[key]
        assert plan["starts"] == [0, 3 * step, 9 * step]
        assert [note["hz"] for note in plan["notes"]] == pytest.approx(
            [440 * 2 ** ((pitch + shift - 69) / 12) for pitch in midi]
        )
        assert [note["start"] for note in plan["notes"]] == [i * step for i in range(12)]
        assert [note["duration"] for note in plan["notes"]] == pytest.approx([step * 0.85] * 12)


def test_song_beep_plan_rejects_invalid_keys_tempos_and_chords():
    node('''
const assert = require("node:assert/strict");
const {arrangeSong, planSong} = c.composition;
const parts = arrangeSong("A = I", "A");
assert.throws(() => planSong(parts, "H", 120), /キー/);
assert.throws(() => planSong(parts, "C", 120.5), /BPM/);
assert.throws(() => planSong(arrangeSong("A = IX", "A"), "C", 120), /IX/);
assert.throws(() => arrangeSong("A = I", "B"), /B/);
const diminished = planSong(arrangeSong("A = viidim7", "A"), "C", 120).notes;
assert.ok(Math.abs(diminished[3].hz / diminished[0].hz - 2 ** (9 / 12)) < 1e-12);
''')


def test_heatmap_keeps_values_gaps_labels_and_source_across_python_js():
    source = {'data': [{'type': 'heatmap', 'z': [[-2.123456789012345, None, 4], [0, 1, 2]],
                        'x': [2024, 2025, 2026], 'y': ['中日', '巨人'], 'zmin': -4, 'zmax': 8}],
              'layout': {'title': {'text': 'source'}}}
    scene = studio.heatmap_scene(source)
    js = node('console.log(JSON.stringify(c.matrix(input)))', source)
    for key, value in js.items():
        assert scene['layers'][0][key] == value
    assert scene['source'] == source
    assert scene['layers'][0]['z'][0][1] is None
    output = node('console.log(JSON.stringify(c.validate(input)))', scene)
    assert output == scene


@pytest.mark.parametrize('source', [
    [[True]], [[float('inf')]], [[2**53]], [[1e100]], [[2**1024]], [[1], [1, 2]], [], {'data': []},
    {'z': [[1]], 'zmin': 2, 'zmax': 1},
])
def test_rejects_invalid_or_unsafe_heatmaps(source):
    with pytest.raises(ValueError):
        studio.heatmap_scene(source)


def test_quantized_colors_match_across_python_and_js_for_negative_constant_and_clipped_values():
    studio_heat_color = pysaiyanweboo.studio_heat_color

    cases = [[value, -3, 7, levels] for value in (-4, -3, -2.5, 0, 1.123456789, 7, 8)
             for levels in (0, 2, 3, 8, 256)] + [[1, 1, 1, 0], [None, 0, 1, 0]]
    custom = ['#ff0000', '#00ff00', '#0000ff']
    cases += [[value, 0, 1, levels, custom] for levels in (0, 2) for value in (0, .25, .5, .75, 1, None)]
    js = node('console.log(JSON.stringify(input.map(x=>c.heatmapColor(...x))))', cases)
    assert js == [studio_heat_color(*row) for row in cases]
    assert js[-12:] == ['#FF0000', '#808000', '#00FF00', '#008080', '#0000FF', 'none',
                        '#FF0000', '#FF0000', '#0000FF', '#0000FF', '#0000FF', 'none']


@pytest.mark.parametrize('palette', [None, ['#000000'], ['#000000', '#FFF'], ['#FFFFFF'] * 257])
def test_invalid_heatmap_palette_is_rejected(palette):
    scene = studio.heatmap_scene([[None]])
    scene['layers'][0]['palette'] = palette
    error = node('try{c.validate(input)}catch(e){console.log(JSON.stringify(e.message))}', scene)
    assert '#RRGGBB' in error


def test_mosaic_alpha_means_partial_edges_and_cross_runtime_png_roundtrip():
    rng = random.Random(104)
    colors = ['#%02X%02X%02X%02X' % tuple(rng.randrange(256) for _ in range(4)) for _ in range(35)]
    art = {'schema': 'ironmate-pixel-grid/1', 'width': 7, 'height': 5, 'colors': colors,
           'pixels': [list(range(i, i+7)) for i in range(0, 35, 7)]}
    raw = [v for c in colors for v in bytes.fromhex(c[1:])]
    for cell, levels in ((1, 256), (3, 256), (3, 4), (128, 2)):
        result = studio.mosaic(art, cell, levels)
        js = node('console.log(JSON.stringify([...c.mosaicRGBA(input.data,input.w,input.h,input.cell,input.levels)]))',
                  {'data': raw, 'w': 7, 'h': 5, 'cell': cell, 'levels': levels})
        expected = [v for row in result['pixels'] for idx in row for v in bytes.fromhex(result['colors'][idx][1:])]
        assert js == expected
        back = grid_tools.restore(grid_tools.encode(result, 'png', meta=True))
        assert grid_tools.cells(back) == grid_tools.cells(result)
    assert studio.mosaic(art, 3, 4) != art
    # Reprocess the original when reducing cell size; don't claim to invert a mosaic.
    assert grid_tools.cells(studio.mosaic(art, 1, 256)) == grid_tools.cells(art)


def test_transparent_rgb_does_not_pollute_block_average():
    art = {'schema': 'ironmate-pixel-grid/1', 'width': 2, 'height': 1,
           'colors': ['#FF0000FF', '#0000FF00'], 'pixels': [[0, 1]]}
    result = studio.mosaic(art, 2)
    assert result['colors'] == ['#FF000080']


def test_svg_escape_layers_and_history_roundtrip_and_branching():
    scene = studio.heatmap_scene([[1, None, 2]])
    scene['layers'].append({'id': 'text', 'kind': 'text', 'name': 'custom', 'x': 10, 'y': 20, 'w': 500,
                            'h': 100, 'opacity': .5, 'rotation': 30, 'fontSize': 40,
                            'fill': '#112233', 'text': '<script>alert(1)</script> & 🌱\n次へ'})
    result = node('''
const h=new c.History(input);let b=h.current;b.layers[0].levels=4;h.commit(b);b.layers[0].z[0][0]=999;
const saved=h.current;const undo=h.undo();h.redo();h.undo();let d=h.current;d.layers.pop();h.commit(d);
console.log(JSON.stringify({svg:c.svg(input),saved,undo,branch:h.redo()}));
''', scene)
    assert '<script>' not in result['svg'] and '&lt;script&gt;' in result['svg']
    assert '欠測' in result['svg'] and '🌱' in result['svg']
    assert 'fill="#440154"><title>0 / 0: 1' in result['svg']
    assert 'fill="none"><title>0 / 1: 欠測' in result['svg']
    assert 'fill="#FDE725"><title>0 / 2: 2' in result['svg']
    assert result['saved']['layers'][0]['z'][0][0] == 1
    assert result['undo'] == scene
    assert len(result['branch']['layers']) == 1


def test_untrusted_scene_rejects_external_image_and_invalid_geometry():
    scene = studio.heatmap_scene([[1]])
    result = node('''
const scenes=[];const a=c.clone(input);a.layers[0].rotation=NaN;scenes.push(a);
const b=c.clone(input);b.layers[0]={...b.layers[0],kind:'image',src:'https://example.com/a.png',cell:1,levels:256};scenes.push(b);
const d=c.clone(input);d.layers.push(c.clone(d.layers[0]));scenes.push(d);
console.log(JSON.stringify(scenes.map(s=>{try{c.svg(s);return false;}catch{return true;}})));
''', scene)
    assert result == [True, True, True]


def test_cli_heatmap_and_existing_file_protection(tmp_path):
    src, out = tmp_path/'matrix.json', tmp_path/'scene.json'
    src.write_text('[[1,null,3]]')
    args = ('--heatmap', str(src), '-o', str(out))
    first = run_cli(ROOT / 'image_studio.py', *args, python_options=('-S',))
    assert first.returncode == 0, first.stderr
    assert json.loads(out.read_text())['layers'][0]['z'] == [[1, None, 3]]
    old = out.read_bytes()
    assert run_cli(ROOT / 'image_studio.py', *args, python_options=('-S',)).returncode != 0
    assert out.read_bytes() == old


def test_loopback_server_exposes_only_fixed_assets_no_project_files_or_posts():
    server = ThreadingHTTPServer(('127.0.0.1', 0), studio.StudioHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f'http://127.0.0.1:{server.server_port}'
    # fetch-guard: a stuck loopback server fails this test in 10 s instead of hanging CI.
    get = functools.partial(urllib.request.urlopen, timeout=10)
    try:
        with get(base) as r:
            assert 'Ironmate' in r.read().decode()
            assert "connect-src 'none'" in r.headers['Content-Security-Policy']
        with get(base+'/studio.js') as r:
            assert r.headers['Content-Type'].startswith('text/javascript')
        for path, mime in (('/brand/icon.svg', 'image/svg+xml'),
                           ('/brand/favicon-16.png', 'image/png'),
                           ('/brand/favicon.ico', 'image/x-icon'),
                           ('/brand/manifest.webmanifest', 'application/manifest+json')):
            with get(base + path) as r:
                assert r.headers['Content-Type'].startswith(mime)
                assert r.read() == studio.public_assets()[path.lstrip('/')]
        for path in ('/../AGENTS.md', '/vendor.lock.json', '/studio.js/../../README.md'):
            with pytest.raises(urllib.error.HTTPError) as err:
                get(base+path)
            assert err.value.code == 404
        with pytest.raises(urllib.error.HTTPError) as err:
            get(urllib.request.Request(base, data=b'test'))
        assert err.value.code == 501
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


# ═══ · image compare ═════════════════════════════════════════════════════════════════════════════════════
# Independent scalar error, alpha, Pareto and CLI regression checks.

def image(values):
    return len(values), 1, bytes(v for x in values for v in (x,x,x,255))


def test_metrics_and_weighted_choices_match_scalar_errors():
    ref, a, b = image([0,0]), image([0,10]), image([6,6])
    report, variants = c.analyze(ref,a,b)
    for row, variant in zip(report['candidates'],variants):
        errors=[variant[2][0],variant[2][4]]
        assert row['rgb_mae']==sum(errors)/2
        assert row['rgb_rmse']==math.sqrt(sum(x*x for x in errors)/2)
        assert row['balance_score']==pytest.approx(100*(1-(row['rgb_mae']+row['rgb_rmse'])/510))
    assert c.analyze(ref,a,b,mae_weight=1)[0]['roles']['balanced']==report['roles']['mae_priority']
    assert c.analyze(ref,a,b,mae_weight=0)[0]['roles']['balanced']==report['roles']['rmse_priority']
    for i in report['pareto_indices']:
        r=report['candidates'][i]
        assert not any(s['rgb_mae']<=r['rgb_mae'] and s['rgb_rmse']<=r['rgb_rmse'] and
                       (s['rgb_mae']<r['rgb_mae'] or s['rgb_rmse']<r['rgb_rmse']) for s in report['candidates'])
    assert report['roles']['midpoint']==5


def test_alpha_blend_does_not_leak_hidden_rgb_and_exact_match_remains_separate():
    transparent=(1,1,bytes([255,0,0,0]))
    blue=(1,1,bytes([0,0,255,255]))
    assert c.blend(transparent,blue,5)[2]==bytes([0,0,255,128])
    other_hidden=(1,1,bytes([0,255,0,0]))
    m=c.metrics(transparent,other_hidden)
    assert m['rgb_mae']==m['rgb_rmse']==0 and m['exact_rgba_pixels']==0
    assert c.read_png(c.png(blue))==blue


@pytest.mark.parametrize('kwargs',[{'steps':3},{'steps':0},{'mae_weight':float('nan')},{'mae_weight':-1}])
def test_invalid_policy_is_rejected(kwargs):
    with pytest.raises(ValueError): c.analyze(image([0]),image([1]),image([2]),**kwargs)


def test_dimensions_and_output_collision_fail_without_mutating_sources(tmp_path):
    with pytest.raises(ValueError): c.metrics(image([0]),image([0,1]))
    paths=[]
    for name,values in [('reference',[0,0]),('nearest',[0,10]),('smooth',[6,6])]:
        path=tmp_path/(name+'.png');path.write_bytes(c.png(image(values)));paths.append(path)
    before=[p.read_bytes() for p in paths]
    out=tmp_path/'variants'
    cmd=[sys.executable,'-S',str(Path(c.__file__)), '--reference',str(paths[0]),'--nearest',str(paths[1]),'--smooth',str(paths[2]),'--out',str(out)]
    run=run_command(Command(cmd))
    assert run.returncode==0,run.stderr
    report=json.loads((out/'report.json').read_text())
    assert len(report['candidates'])==11 and len(report['input_sha256'])==3
    assert len(list(out.glob('variant-*.png')))==11
    for role,index in report['roles'].items():
        assert (out/(role+'.png')).read_bytes()==(out/f'variant-{index:02d}.png').read_bytes()
    assert run_command(Command(cmd)).returncode==2
    assert [p.read_bytes() for p in paths]==before


def test_candidate_pixel_budget_rejects_oversized_sweep():
    large=(512,512,bytes(512*512*4))
    with pytest.raises(ValueError,match='16MP'):
        c.analyze(large,large,large,steps=100)


# ═══ · ironmate image ════════════════════════════════════════════════════════════════════════════════════
# High-level facade: fit_to_limit always fits, matches the real CLI, raises FitError when impossible.

def _cli(*args, ok=True):
    out = subprocess.run([sys.executable, '-m', 'grid_tools', *args], cwd=ROOT, capture_output=True, timeout=120)
    assert (out.returncode == 0) == ok, out.stderr
    return out


@pytest.fixture
def art_png(tmp_path):
    p = tmp_path / 'art.png'
    p.write_bytes(g.encode(g.make('circle', 'C03', 'shadow', 24), 'png', 4))   # 96x96, cell 4, meta
    return p


@pytest.fixture
def noisy_png(tmp_path):
    rnd = random.Random(7)
    art = g.make('cloud', 'C01', 'normal', 32)
    art = dict(art, colors=art['colors'] + ['#%08X' % rnd.getrandbits(32) for _ in range(60)])
    art['pixels'] = [[rnd.randrange(len(art['colors'])) for _ in row] for row in art['pixels']]
    p = tmp_path / 'noisy.png'
    p.write_bytes(g.encode(art, 'png', 1, meta=False))
    return p


@pytest.mark.parametrize('data_uri', [False, True])
@pytest.mark.parametrize('prefer', ['lossless', 'largest'])
def test_fit_always_within_limit_and_matches_cli(art_png, noisy_png, data_uri, prefer):
    for src in (art_png, noisy_png):
        full = im.fit_to_limit(src, max_chars=10 ** 7, data_uri=data_uri).chars
        for limit in sorted({full, full - 1, full // 2, full // 3, 900, 400}):
            try:
                r = im.fit_to_limit(src, max_chars=limit, data_uri=data_uri, prefer=prefer)
            except im.FitError:
                continue
            assert r.chars == len(r.text) <= limit and r.bytes == len(r.data)
            assert base64.b64decode(r.text.split(',')[-1]) == r.data
            args = r.command.replace('INPUT', str(src)).split()[3:]
            assert _cli(*args).stdout.rstrip(b'\n').decode() == r.text          # same bytes as the real CLI
            if limit == full:
                assert r.ratio == '1' and r.meta_used
            if prefer == 'lossless' and src == art_png and limit >= 900:
                assert r.lossless
            out = _cli('fit', str(src), '--limit-chars', str(limit), '--prefer', prefer,
                       *(['--data-uri'] if data_uri else []))
            assert out.stdout.rstrip(b'\n').decode() == r.text
            assert json.loads(out.stderr)['ratio'] == r.ratio


def test_bytes_limit_and_meta_drop(noisy_png):
    full = im.fit_to_limit(noisy_png, max_bytes=10 ** 7).bytes
    r = im.fit_to_limit(noisy_png.read_bytes(), max_bytes=full)
    assert r.bytes <= full and r.ratio == '1' and r.meta_used
    bare = len(im.to_png(noisy_png, meta=False))
    r = im.fit_to_limit(noisy_png, max_bytes=bare)          # full size only fits without meta -> dropped
    assert r.bytes <= bare and not r.meta_used and r.warnings and r.ratio == '1'
    assert r.data == g.encode(g.restore(noisy_png.read_bytes(), 32), 'png', meta=False)


def test_impossible_raises_one_error(art_png):
    with pytest.raises(im.FitError, match='cannot fit'):
        im.fit_to_limit(art_png, max_bytes=20)
    out = _cli('fit', str(art_png), '--limit-bytes', '20', ok=False)
    assert out.returncode == 2 and b'cannot fit' in out.stderr
    with pytest.raises(ValueError, match='exactly one'):
        im.fit_to_limit(art_png)


def test_inputs_and_helpers_roundtrip(art_png):
    data = art_png.read_bytes()
    b64 = base64.b64encode(data).decode()
    for src in (art_png, str(art_png), data, b64, 'data:image/png;base64,' + b64):
        assert im.load(src) == g.restore(data)
    art = im.load(data)
    assert im.from_base64(im.to_base64(art)) == art
    assert im.from_base64(im.to_base64(art, data_uri=True)) == art
    assert im.load(json.dumps(art)) == art
    small = im.resize(data, 12)
    assert small['width'] == 12 and im.resize(small, 24)['width'] == 24


def test_jpeg_input_with_pillow():
    Image = pytest.importorskip('PIL.Image')
    import io
    img = Image.new('RGB', (64, 48))
    img.putdata([(x * 4, y * 5, (x * y) % 256) for y in range(48) for x in range(64)])
    buf = io.BytesIO()
    img.save(buf, 'JPEG', quality=80)
    r = im.fit_to_limit(buf.getvalue(), max_chars=6000)
    assert r.chars <= 6000 and im.from_base64(r.text)['width'] == r.width


def test_python_c_one_liners(art_png):
    code = ("import ironmate_image as im;r=im.fit_to_limit(%r,max_chars=1500,data_uri=True);"
            "print(r.ratio, r.chars, r.meta_used)" % str(art_png))
    out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr
    ratio, chars, _ = out.stdout.decode().split()
    assert int(chars) <= 1500
    code = "import ironmate_image as im;s=im.to_base64(%r);print(im.from_base64(s)['width'])" % str(art_png)
    out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, timeout=60)
    assert out.returncode == 0 and out.stdout.strip() == b'24'


def test_parse_shelf_facade(art_png):
    b64 = im.to_base64(art_png)
    items = im.parse_shelf([b64, 'plain text note'])
    assert len(items) == 2 and items[0]['type'] == 'image' and items[1]['type'] == 'text'


# ═══ · studio alignment ══════════════════════════════════════════════════════════════════════════════════

CLEAR = (0, 0, 0, 0)
RED = (255, 0, 0, 255)


class AlignmentTests(unittest.TestCase):
    def test_roundtrip_when_content_stays_inside(self):
        src = [CLEAR] * 64
        src[2 * 8 + 2] = RED
        shifted = translate_rgba(8, 8, src, 1, -1)
        self.assertEqual(shifted["clipped_nonfill"], 0)
        restored = invert_translation(8, 8, shifted["pixels"], 1, -1)
        self.assertEqual(restored["pixels"], src)

    def test_clipped_content_cannot_be_recovered(self):
        src = [CLEAR] * 64
        src[3 * 8 + 7] = RED
        shifted = translate_rgba(8, 8, src, 1, 0)
        self.assertEqual(shifted["clipped_nonfill"], 1)
        restored = invert_translation(8, 8, shifted["pixels"], 1, 0)
        self.assertNotEqual(restored["pixels"], src)

    def test_zero_translation_is_identity(self):
        src = [CLEAR] * 64
        src[0] = RED
        self.assertEqual(translate_rgba(8, 8, src, 0, 0)["pixels"], src)


# ═══ · studio candidate selection ════════════════════════════════════════════════════════════════════════
# Cross-protocol regressions; independent counts and frozen examples, no CPU thresholds.

EVIDENCE = ROOT/'docs/evidence/studio-quality'


def image_studio_candidate_selection(values):
    return len(values),1,bytes(c for v in values for c in (v,v,v,255))


def test_legacy_policy_reuses_saved_original_choices_and_keeps_default_schema():
    folder = ROOT/'docs/evidence/studio-delivery/tradeoff-original'
    saved = json.loads((folder/'report.json').read_text())
    fresh,_ = compare.analyze(*(study.load_image(folder/(k+'.png'))
                               for k in ('reference','nearest','smooth')))
    assert fresh['roles'] == saved['roles']
    assert fresh['pareto_indices'] == saved['pareto_indices']
    for actual,expected in zip(fresh['candidates'],saved['candidates']):
        for key,value in actual.items():
            assert value == expected[key]
    assert 'quality' not in fresh


def test_rgb_error_objectives_keep_legacy_choices_including_ties():
    report,images = compare.analyze(image_studio_candidate_selection([0,0]),image_studio_candidate_selection([0,10]),image_studio_candidate_selection([6,6]))
    selection.enrich_sweep(report,images,image_studio_candidate_selection([0,0]))
    rows = report['quality']['candidates']
    for metric,role in [('rgb_mae','mae_priority'),('rgb_rmse','rmse_priority'),('balance_score','balanced')]:
        assert selection.select_quality(rows,metric)['selected_index'] == report['roles'][role]
    # MAE equal, RMSE different: preserve the established secondary error policy.
    tied = [dict(rows[0],index=0,rgb_mae=5,rgb_rmse=8,balance_score=90),
            dict(rows[0],index=1,rgb_mae=5,rgb_rmse=6,balance_score=90)]
    assert selection.select_quality(tied,'rgb_mae')['selected_index'] == 1
    assert selection.select_quality(tied,'balance_score')['selected_index'] == 1
    assert selection.select_quality(tied,'iou')['tied_indices'] == [0,1]


def test_opaque_mae_rgba_redundancy_and_hidden_rgb_are_distinct():
    a,b = image_studio_candidate_selection([0,12,255]),image_studio_candidate_selection([255,30,245])
    row = selection.diagnostic_row(a,b,0)
    errors = [255,18,10]
    assert row['rgb_mae'] == sum(errors)/3
    assert row['rgb_rmse'] == math.sqrt(sum(x*x for x in errors)/3)
    assert row['rgba_similarity'] == pytest.approx(1-3*row['rgb_mae']/1020)
    assert row['alpha_iou'] == 1
    hidden_a = (1,1,bytes([255,0,0,0]))
    hidden_b = (1,1,bytes([0,255,0,0]))
    hidden = selection.diagnostic_row(hidden_a,hidden_b,0)
    assert hidden['rgb_mae'] == 0 and hidden['rgba_similarity'] < 1


def test_same_dimensions_are_insufficient_for_pooling_and_duplicates_rejected():
    row = selection.diagnostic_row(image_studio_candidate_selection([0]),image_studio_candidate_selection([1]),0)
    other = selection.diagnostic_row(image_studio_candidate_selection([2]),image_studio_candidate_selection([1]),1)
    for fn in (selection.summarize,selection.rank_relations,selection.pareto_indices,selection.select_quality):
        with pytest.raises(ValueError,match='same reference'):
            fn([row,other])
        with pytest.raises(ValueError,match='unique'):
            fn([row,row])


def test_undefined_axes_constraints_and_strict_pareto_no_fallback():
    rows = [selection.diagnostic_row(image_studio_candidate_selection([255]),image_studio_candidate_selection([255]),i) for i in (0,1)]
    assert selection.select_quality(rows,'energy_dice')['selected_index'] is None
    assert selection.pareto_indices(rows)['undefined_indices'] == [0,1]
    assert selection.pareto_indices(rows,('rgb_mae','rgb_rmse'))['indices'] == [0,1]
    assert selection.select_quality(rows,max_source_clipped_nonfill=0)['selected_index'] is None
    rows[1]['source_clipped_nonfill'] = 0
    assert selection.select_quality(rows,max_source_clipped_nonfill=0)['selected_index'] == 1
    for bad in (-1,0.5,True):
        with pytest.raises(ValueError):
            selection.select_quality(rows,max_missing_foreground=bad)
    worse = dict(rows[0],index=2,rgb_mae=1,rgb_rmse=2)
    assert selection.pareto_indices([rows[0],worse],('rgb_mae','rgb_rmse'))['indices'] == [0]
    invalid = dict(rows[0],rgb_mae=float('nan'))
    with pytest.raises(ValueError,match='finite'):
        selection.select_quality([invalid],'rgb_mae')


def test_registration_perfect_score_does_not_clear_raw_missing_constraint():
    white,black = (255,255,255,255),(0,0,0,255)
    ref = [white]*64; ref[27] = black
    candidate = [white]*64; candidate[28] = black
    as_image = lambda p:(8,8,bytes(c for pixel in p for c in pixel))
    row = selection.diagnostic_row(as_image(ref),as_image(candidate),0)
    assert row['iou'] == 0 and row['aligned_iou'] == 1
    assert row['missing_foreground'] == 1
    assert selection.select_quality([row],'aligned_iou',max_missing_foreground=0)['selected_index'] is None


@pytest.fixture(scope='module')
def joined():
    return study.recorded_groups(EVIDENCE)


def test_all_110_cases_joined_on_exact_reference_and_reversals_reproduced(joined):
    rows = [r for g in joined for r in g['candidates']]
    assert len(rows) == 110
    assert all(r['alpha_iou'] == 1 for r in rows)
    assert sum(g['rank_relations']['iou']['pairs'] for g in joined) == 396
    for metric,count in [('rgba_similarity',37),('energy_dice',32),('near_field',7),('aligned_iou',10),('dice',0)]:
        assert sum(g['rank_relations'][metric]['reversed'] for g in joined) == count
    assert sum(g['mae_relations']['rgba_similarity']['reversed'] for g in joined) == 0
    for group in joined:
        assert len({r['reference_key'] for r in group['candidates']}) == 1
        selected = group['selection']['legacy']['roles'].values()
        assert all(group['candidates'][i]['kind'] != 'identity' for i in selected)
    shapes = next(g for g in joined if g['scenario']=='shapes' and '128x128:' in g['reference_key'] and len(g['candidates'])>1)
    by_kind = {r['kind']:r for r in shapes['candidates']}
    blur,dilate = by_kind['blur'],by_kind['contour_dilate']
    assert blur['iou'] > dilate['iou'] and blur['rgba_similarity'] < dilate['rgba_similarity']
    assert blur['rgb_mae'] > dilate['rgb_mae']


def test_saved_alignment_loss_and_crop_unknown_provenance_remain_visible(joined):
    rows = [r for g in joined for r in g['candidates']]
    row = next(r for r in rows if r['id']=='studio-demo-None-128-shift_1px')
    assert row['aligned_iou'] == 1
    assert row['source_clipped_nonfill'] == 72
    assert row['source_inverse_exact'] is False
    # Registration has its own different provenance; it cannot certify the forward transform.
    assert isinstance(row['registration_clipped_nonfill'],int)
    crop = next(r for r in rows if r['kind']=='enlarge_crop')
    assert crop['source_clipped_nonfill'] is None and crop['crop_discarded_canvas_pixels'] > 0


def test_reused_evidence_rejects_wrong_pixels_and_wrong_scores():
    saved = json.loads((EVIDENCE/'results.json').read_text())['cases'][0]
    ref,candidate = (study.load_image(EVIDENCE/saved[k]) for k in ('reference_png','candidate_png'))
    wrong = copy.deepcopy(saved);wrong['foreground']['IoU'] = -1
    with pytest.raises(ValueError,match='disagree'):
        selection.diagnostic_row(ref,candidate,0,recorded=wrong)


def test_quality_cli_selected_png_constraints_and_no_output_on_bad_policy(tmp_path):
    paths=[]
    for name,values in [('reference',[0,0]),('nearest',[0,10]),('smooth',[6,6])]:
        p=tmp_path/(name+'.png');p.write_bytes(compare.png(image_studio_candidate_selection(values)));paths.append(p)
    out=tmp_path/'variants'
    cmd=[sys.executable,'-S',str(ROOT/'image_compare.py'),'--reference',str(paths[0]),
         '--nearest',str(paths[1]),'--smooth',str(paths[2]),'--out',str(out),
         '--quality','--select-by','near_field','--max-missing-foreground','0']
    run=run_command(Command(cmd))
    assert run.returncode == 0,run.stderr
    report=json.loads((out/'report.json').read_text())
    chosen=report['quality']['selection']['selected_index']
    assert (out/'quality_selected.png').read_bytes() == (out/f'variant-{chosen:02d}.png').read_bytes()
    assert report['quality']['selection']['objective'] == 'near_field'
    bad=tmp_path/'invalid'
    cmd[cmd.index(str(out))]=str(bad)
    cmd.remove('--quality')
    assert run_command(Command(cmd)).returncode == 2
    assert not bad.exists()


def test_quality_cost_guard_does_not_change_legacy_sweep():
    ref=(1024,1024,bytes(1024*1024*4))
    with pytest.raises(ValueError,match='1MP'):
        selection.enrich_sweep({'background_rgb':[255,255,255]},[ref,ref],ref)


def test_frozen_sweep_evidence_reproduces_candidates_scores_and_choices():
    recorded = json.loads((ROOT/'docs/evidence/studio-quality-selection/results.json').read_text())
    fresh = study.resampling_sweeps(EVIDENCE)
    assert len(fresh) == 4
    for actual,expected in zip(fresh,recorded['sweeps']):
        assert actual['name'] == expected['name']
        assert actual['pixel_sha256'] == expected['pixel_sha256']
        assert actual['roles'] == expected['roles']
        assert actual['pareto_indices'] == expected['pareto_indices']
        assert actual['quality']['summary'] == expected['quality']['summary']
        for a,b in zip(actual['quality']['candidates'],expected['quality']['candidates']):
            assert {k:v for k,v in a.items() if k != 'diagnostic_cpu_ms'} == {k:v for k,v in b.items() if k != 'diagnostic_cpu_ms'}
    # Frozen nontrivial selection differences: these are reference-specific, not preferences.
    selected=fresh[0]['quality']['summary']['by_metric']
    assert [selected[m]['selected_index'] for m in ('rgb_mae','rgb_rmse','balance_score','iou','energy_dice','near_field')] == [0,9,8,3,3,3]
    shapes=next(s for s in fresh if s['name']=='synthetic-reduction-shapes')
    assert shapes['roles']['balanced'] == 10
    assert shapes['quality']['summary']['by_metric']['energy_dice']['selected_index'] == 2
    for s in fresh:
        assert all(r['diagnostic_cpu_ms'] >= 0 for r in s['quality']['candidates'])


# ═══ · studio delivery ═══════════════════════════════════════════════════════════════════════════════════
# Pages allowlist, Flutter transport and independent arrow geometry checks.

def test_build_site_contains_only_public_client_assets_and_relative_paths(tmp_path):
    target=s.build_site(tmp_path/'Ironmate')
    assert {p.name for p in target.iterdir()}=={'index.html','model.js','studio.js','style.css','.nojekyll','tools','brand'}   # no slides/ copy
    brand_files = {
        'mono.svg', 'dark-green.svg', 'famicom.svg',
        'gameboy.svg', 'pixel-3d.svg', 'manifest.webmanifest', 'apple-touch-icon.png',
        'app-192.png', 'app-512.png', 'app-maskable-512.png', 'icon.svg',
        'heatmap.svg', 'hero.svg', 'favicon.ico', 'favicon-16.png', 'favicon-32.png',
        'favicon-48.png', 'icon-192.png',
    }
    assert {p.relative_to(target/'brand').as_posix() for p in (target/'brand').rglob('*')} == brand_files
    for name in brand_files:
        assert (target/'brand'/name).is_file()
        assert (target/'brand'/name).read_bytes() == (ROOT/'studio/brand'/name).read_bytes()
    js_source = pysaiyanweboo.js_source
    assert (target/'tools/async-task.js').read_text(encoding='utf-8') == js_source("async-task.js")
    for page in ('index.html', 'tools/index.html'):
        html = (target/page).read_text()
        assert 'src="/' not in html and 'href="/' not in html
    text=(target/'index.html').read_text()
    assert "Content-Security-Policy" in text and 'Base64（このページの PNG を data URI でコピー、Flutter などへ）' in text
    for name in ('studio.js', 'style.css'):
        assert (target/name).read_bytes() == (ROOT/'vendor/workbench'/name).read_bytes()
        assert f'"{name}"' in text
    assert (target/'model.js').read_bytes() == (ROOT/'ironlib/studio_model.cjs').read_bytes()
    assert 'src="/' not in text and 'href="/' not in text
    (target/'keep.txt').write_text('local')
    with pytest.raises(FileExistsError): s.build_site(target)
    assert (target/'keep.txt').read_text()=='local'


def test_base64_payload_is_standard_padded_png_and_existing_decoder_accepts_it():
    from photo_grid import decode_base64
    png=encode(make('cloud','C01','shadow',16),'png')
    payload=node('console.log(JSON.stringify(c.pngPayload(input)))',list(png))
    assert payload['bytes']==len(png) and payload['mimeType']=='image/png'
    assert payload['dataUri']=='data:image/png;base64,'+payload['base64']
    assert base64.b64decode(payload['base64'],validate=True)==png
    assert decode_base64(payload['dataUri'])==png
    assert len(payload['base64'])==4*((len(png)+2)//3)
    assert len(png)<32*1024*1024


def test_vector_export_scales_viewbox_without_resampling_scene():
    scene=s.heatmap_scene([[0,1]])
    original=copy.deepcopy(scene)
    text=node('console.log(JSON.stringify(c.svg(input,undefined,4)))',scene)
    root=ET.fromstring(text)
    assert root.attrib['width']=='5120' and root.attrib['height']=='2880'
    assert root.attrib['viewBox']=='0 0 1280 720'
    assert scene==original
    assert node('try{c.svg(input,undefined,8);console.log(false)}catch{console.log(true)}',scene)


def test_seeded_arrow_geometry_matches_existing_pptx_middle_head_contract():
    rng=random.Random(20261017)
    cases=[]
    for i in range(80):
        angle=rng.uniform(-math.pi,math.pi)
        w,h,head=rng.uniform(25,600),rng.uniform(25,100),rng.uniform(2,24)
        cases.append([w,h,head,'middle'])
    results=node('console.log(JSON.stringify(input.map(x=>c.arrowGeometry(...x))))',cases)
    for case,g in zip(cases,results):
        w,h,head,_=case
        geom=arrow_geometry({'x':-.5,'y':h/2-.5,'w':1,'h':1},
                            {'x':w-.5,'y':h/2-.5,'w':1,'h':1},mode='center',head=head)
        assert g['line']==[0,h/2,w,h/2]
        assert sum(p[0] for p in g['points'][1:])/2==pytest.approx(w/2-head/2)
        assert g['points'][0]==pytest.approx([w/2+head/2,h/2])
        assert geom['head']['options']['x']+geom['head']['options']['w']/2==pytest.approx(w/2,abs=2e-6)
        assert geom['head']['options']['y']+geom['head']['options']['h']/2==pytest.approx(h/2,abs=2e-6)
        # Independent rotations over all quadrants preserve tip alignment and length.
        angle=rng.uniform(-math.pi,math.pi)
        dx,dy=w*math.cos(angle),w*math.sin(angle)
        geom=arrow_geometry({'x':-.5,'y':-.5,'w':1,'h':1},
                            {'x':dx-.5,'y':dy-.5,'w':1,'h':1},mode='center',head=head)
        assert geom['distance']==pytest.approx(w,abs=1e-6)
        assert geom['rotate']==pytest.approx((math.degrees(angle)+90)%360,abs=1e-4)


def test_clock_arrow_and_monochrome_are_separate_svg_primitives():
    scene=s.heatmap_scene([[1]])
    b={'x':0,'y':0,'w':160,'h':160,'rotation':0,'opacity':1,'fill':'#123456','stroke':'#345678','strokeWidth':3}
    scene['layers']=[dict(b,id='clock',kind='clock',hour=3,minute=0),
                     dict(b,id='arrow',kind='arrow',headSize=28,headPlacement='tip'),
                     dict(b,id='face)evil',kind='text',text='(・∀・) ❤️',fontSize=40,mono=True)]
    svg=node('console.log(JSON.stringify(c.svg(input)))',scene)
    root=ET.fromstring(svg);ns={'s':'http://www.w3.org/2000/svg'}
    assert len(root.findall('.//s:line',ns))==15 # 12 ticks + 2 hands + arrow shaft
    assert len(root.findall('.//s:polygon',ns))==1
    assert not root.findall('.//s:marker',ns)
    mask=root.find('.//s:mask',ns)
    assert mask.attrib['mask-type']=='alpha' and ')' not in mask.attrib['id']
    lines=root.findall('.//s:g',ns)[0].findall('s:line',ns)
    assert float(lines[-2].attrib['x2'])>80 and float(lines[-2].attrib['y2'])==pytest.approx(80)
    assert float(lines[-1].attrib['x2'])==pytest.approx(80) and float(lines[-1].attrib['y2'])<80


def test_cli_svg_needs_no_browser_and_preserves_existing_destination(tmp_path):
    src,out=tmp_path/'scene.json',tmp_path/'scene.svg'
    src.write_text(json.dumps(s.heatmap_scene([[1,None]])))
    cmd=[sys.executable,'-S',str(ROOT/'image_studio.py'),'--render',str(src),'--format','svg','--scale','2','-o',str(out)]
    p=run_command(Command(cmd))
    assert p.returncode==0,p.stderr
    assert ET.fromstring(out.read_text()).attrib['width']=='2560'
    before=out.read_bytes()
    assert run_command(Command(cmd)).returncode==2
    assert out.read_bytes()==before


def test_cli_mosaic_uses_original_pixel_dimensions_without_modifying_source():
    png=encode(make('cloud','C01','shadow',16),'png')
    scene=s.heatmap_scene([[1]])
    scene['layers']=[{'id':'image','kind':'image','name':'dot-art','x':0,'y':0,'w':160,'h':160,'rotation':0,'opacity':1,
                      'src':'data:image/png;base64,'+base64.b64encode(png).decode(),'cell':3,'levels':4,'sampling':'smooth'}]
    original=copy.deepcopy(scene)
    processed=s._processed_scene(scene)
    assert scene==original and processed['layers'][0]['src']!=scene['layers'][0]['src']
    from photo_grid import decode_png
    assert decode_png(base64.b64decode(processed['layers'][0]['src'].split(',')[1]))[:2]==(16,16)


def test_beginner_arrowhead_is_rotated_black_alpha_mask_and_style_is_validated():
    scene=s.heatmap_scene([[1]])
    scene['layers']=[{'id':'arrow)mask','kind':'arrow','x':0,'y':0,'w':200,'h':80,
                     'rotation':0,'opacity':1,'fill':'none','stroke':'#D59C22','strokeWidth':4,
                     'headSize':40,'headPlacement':'middle','headStyle':'beginner'}]
    svg=node('console.log(JSON.stringify(c.svg(input)))',scene)
    root=ET.fromstring(svg);ns={'s':'http://www.w3.org/2000/svg'}
    mask=root.find('.//s:mask',ns)
    text=mask.find('s:text',ns)
    assert text.text=='🔰' and text.attrib['transform']=='rotate(-90 50 50)'
    assert mask.attrib['mask-type']=='alpha' and ')' not in mask.attrib['id']
    head=root.find('.//s:svg',ns)
    assert head.attrib['x']=='80' and head.attrib['y']=='20'
    assert head.find('s:rect',ns).attrib['fill']=='#000000'
    assert len(root.findall('.//s:line',ns))==1 and not root.findall('.//s:polygon',ns)
    scene['layers'][0]['headStyle']='external-url'
    assert node('try{c.validate(input);console.log(false)}catch{console.log(true)}',scene)


# ═══ · studio image quality ══════════════════════════════════════════════════════════════════════════════

def grid(coords, width=8, height=8, color=(255, 0, 0, 255)):
    pixels = [(0, 0, 0, 0)] * (width * height)
    for x, y in coords:
        pixels[y * width + x] = color
    return pixels


class ImageQualityTests(unittest.TestCase):
    def test_identical(self):
        a = grid({(1, 1), (1, 2)})
        m = compare_rgba(8, 8, a, a)
        self.assertEqual(m["IoU"], 1)
        self.assertEqual(m["Aligned_IoU"], 1)
        self.assertEqual(m["RGBA_L1_Similarity"], 1)
        self.assertEqual((m["Alignment_dx"], m["Alignment_dy"]), (0, 0))

    def test_shift_and_realign(self):
        a = grid({(1, 1), (1, 2)})
        b = grid({(2, 1), (2, 2)})
        m = compare_rgba(8, 8, a, b)
        self.assertEqual(m["IoU"], 0)
        self.assertEqual(m["Aligned_IoU"], 1)
        self.assertEqual((m["Alignment_dx"], m["Alignment_dy"]), (-1, 0))
        self.assertGreater(m["RGBA_L1_Similarity"], 0)

    def test_missing_pixel(self):
        a = grid({(1, 1), (1, 2)})
        b = grid({(1, 1)})
        m = compare_rgba(8, 8, a, b)
        self.assertLess(m["IoU"], 1)
        self.assertLess(m["Aligned_IoU"], 1)

    def test_color_difference_not_hidden_by_mask(self):
        a = grid({(1, 1)}, color=(255, 0, 0, 255))
        b = grid({(1, 1)}, color=(0, 0, 255, 255))
        m = compare_rgba(8, 8, a, b)
        self.assertEqual(m["IoU"], 1)
        self.assertLess(m["RGBA_L1_Similarity"], 1)


# ═══ · studio ingress ════════════════════════════════════════════════════════════════════════════════════

PNG = bytes.fromhex("89504e470d0a1a0a") + b"payload"


class PortableIngressTests(unittest.TestCase):
    def test_raw_and_uri(self):
        b64 = base64.b64encode(PNG).decode()
        self.assertEqual(decode(b64), ("image/png", PNG))
        self.assertEqual(decode("data:image/png;base64," + b64), ("image/png", PNG))

    def test_mismatch(self):
        with self.assertRaises(ValueError):
            decode("data:image/jpeg;base64," + base64.b64encode(PNG).decode())

    def test_limit(self):
        with self.assertRaises(ValueError):
            decode(base64.b64encode(PNG).decode(), max_bytes=len(PNG) - 1)

    def test_padding(self):
        with self.assertRaises(ValueError):
            decode(base64.b64encode(PNG + b"x").decode().rstrip("="))

    def test_parse_shelf(self):
        b64 = base64.b64encode(PNG).decode()
        items = [
            "data:image/png;base64," + b64,
            "plain text note",
            {"text": b64, "label": "Custom PNG"},
        ]
        parsed = parse_shelf(items)
        self.assertEqual(len(parsed), 3)
        self.assertEqual(parsed[0]["type"], "image")
        self.assertEqual(parsed[0]["mime"], "image/png")
        self.assertEqual(parsed[0]["data"], PNG)
        self.assertEqual(parsed[1]["type"], "text")
        self.assertIsNone(parsed[1]["data"])
        self.assertEqual(parsed[2]["type"], "image")
        self.assertEqual(parsed[2]["label"], "Custom PNG")

    def test_parse_shelf_limits(self):
        with self.assertRaises(ValueError):
            parse_shelf(["item"] * 21)

    def test_aggregate_inclusive_boundary_and_remaining_decode_budget(self):
        uri = "data:image/png;base64," + base64.b64encode(PNG).decode()
        for delta in (-1, 0, 1):
            with self.subTest(delta=delta), patch.object(ingress, "decode", wraps=decode) as spy:
                budget = 2 * len(PNG) + delta
                if delta < 0:
                    with self.assertRaises(ValueError):
                        parse_shelf([uri, uri], max_bytes=budget)
                else:
                    self.assertEqual(len(parse_shelf([uri, uri], max_bytes=budget)), 2)
                self.assertEqual([call.kwargs["max_bytes"] for call in spy.call_args_list],
                                 [budget, budget - len(PNG)])

    def test_refuses_before_base64_allocation_even_with_rounded_length(self):
        # All three sizes have the same encoded length: the exact byte check is required.
        for remaining in (len(PNG) - 1, len(PNG) - 2):
            with self.subTest(remaining=remaining), patch.object(ingress.base64, "b64decode") as decoder:
                with self.assertRaises(ValueError):
                    decode(base64.b64encode(PNG).decode(), max_bytes=remaining)
                decoder.assert_not_called()

    def test_real_32mib_aggregate_boundary(self):
        encoded = base64.b64encode(PNG).decode()
        note = "n" * (MAX_BYTES - len(PNG))
        self.assertEqual(len(parse_shelf([note, encoded])), 2)
        with self.assertRaises(ValueError):
            parse_shelf([note + "x", encoded])
        with self.assertRaises(ValueError):
            parse_shelf([note, encoded, encoded])

    def test_explicit_image_errors_never_become_notes(self):
        b64 = base64.b64encode(PNG).decode()
        cases = ["data:image/jpeg;base64," + b64,
                 "data:text/plain;base64," + b64,
                 "data:image/png;base64,%%%", "data:image/png,broken", "data:",
                 "data:image/png;base64,", b64[:-1] + "!",
                 {"type": "image", "text": "broken"}, {"type": "image", "data": ""},
                 {"mime": "image/jpeg", "text": b64}, {"mime": "image/gif", "text": b64}]
        for item in cases:
            with self.subTest(item=item), self.assertRaises(ValueError):
                parse_shelf(["existing note", item])
        with self.assertRaises(ValueError):
            parse_shelf([b64], max_bytes=len(PNG) - 1)

    def test_notes_count_utf8_and_full_shelf_rejects_more_images(self):
        self.assertEqual(parse_shelf(["🌱", "abc"], max_bytes=7)[1]["text"], "abc")
        with self.assertRaises(ValueError):
            parse_shelf(["🌱", "abcd"], max_bytes=7)
        uri = "data:image/png;base64," + base64.b64encode(PNG).decode()
        with self.assertRaises(ValueError):
            parse_shelf([uri, uri], max_bytes=len(PNG))
        self.assertEqual(len(parse_shelf(["note"] * 20)), 20)
        self.assertEqual(parse_shelf(["\ufeff " + uri])[0]["type"], "image")


# ═══ · studio shape metrics ══════════════════════════════════════════════════════════════════════════════

class ShapeMetricTests(unittest.TestCase):
    def test_identical_even_isolated_pixel(self):
        m = metrics(8, 8, {12}, {12})
        self.assertEqual(m["IoU"], 1)
        self.assertEqual(m["Symmetric_Near_Field"], 1)

    def test_symmetry(self):
        a, b = {8, 9, 10}, {9, 10, 11}
        x, y = metrics(8, 8, a, b), metrics(8, 8, b, a)
        self.assertEqual(x, y)

    def test_near_miss(self):
        m = metrics(8, 8, {8, 16}, {9, 17})
        self.assertEqual(m["IoU"], 0)
        self.assertGreater(m["Symmetric_Near_Field"], 0)

    def test_disjoint_far(self):
        m = metrics(8, 8, {0}, {63})
        self.assertEqual(m["Symmetric_Near_Field"], 0)

    def test_weighted_zero_undefined(self):
        m = metrics(8, 8, {0}, {1}, [0] * 64)
        self.assertIsNone(m["Energy_Dice"])

    def test_empty(self):
        m = metrics(8, 8, set(), set())
        self.assertEqual(m["IoU"], 1)
        self.assertEqual(m["Symmetric_Near_Field"], 1)


# ═══ · studio workspace ══════════════════════════════════════════════════════════════════════════════════
# Browser-independent workspace contract and HTML control regression.

_WORKSPACE = ("const assert=require('node:assert/strict'),"
              "blank=()=>({schema:c.SCHEMA,width:64,height:64,background:'none',layers:[]}),"
              "history=()=>{const h=new c.History(blank()),next=h.current;next.background='#123456';h.commit(next);h.undo();return h};")
WORKSPACE_CASES = {  # 🗂️ 作業履歴（c.History / workspaceText / workspaceHistory）の約束を Node で
    'restores_index_redo_unicode_and_detaches': """const h=history();h.items[1].source={note:'🌱日本語'};
        const text=c.workspaceText(h),restored=c.workspaceHistory(text);
        assert.equal(restored.index,0);assert.deepEqual(restored.current,h.current);assert.deepEqual(restored.redo(),h.items[1]);
        restored.items[1].source.note='changed';assert.equal(h.items[1].source.note,'🌱日本語');
        assert.equal(new TextEncoder().encode(text).length,new Blob([text]).size);""",
    'undo_redo_take_steps_and_stop_at_both_ends': """const h=new c.History(blank());
        for(const background of ['#111111','#222222','#333333'])h.commit({...h.current,background});
        assert.equal(h.undo(2).background,'#111111');assert.equal(h.redo(2).background,'#333333');
        assert.equal(h.undo(9).background,'none');assert.equal(h.redo(9).background,'#333333');
        assert.equal(h.undo().background,'#222222');""",
    'validates_index_schema_count_and_every_scene': """const record=JSON.parse(c.workspaceText(history()));
        for(const patch of [{schema:'wrong'},{index:-1},{index:2},{index:0.5},{items:[]},
          {items:Array(41).fill(blank())},{items:[blank(),{...blank(),width:-1}]}])
          assert.throws(()=>c.workspaceHistory(JSON.stringify({...record,...patch})));
        assert.throws(()=>c.workspaceText({items:[blank()],index:1}));assert.throws(()=>c.workspaceHistory(null));""",
    'reader_limit_is_32mib_of_utf8_not_js_chars': """const text=c.workspaceText(history());
        const exact=text+' '.repeat(c.WORKSPACE_MAX_BYTES-Buffer.byteLength(text));
        assert.equal(Buffer.byteLength(exact),c.WORKSPACE_MAX_BYTES);assert.deepEqual(c.workspaceHistory(exact).current,blank());
        assert.throws(()=>c.workspaceHistory(exact+' '),/32MiB/);
        const large=JSON.parse(text);large.items[0].source='🌱'.repeat(8_388_608);const multibyte=JSON.stringify(large);
        assert(multibyte.length<c.WORKSPACE_MAX_BYTES);assert(Buffer.byteLength(multibyte)>c.WORKSPACE_MAX_BYTES);
        assert.throws(()=>c.workspaceHistory(multibyte),/32MiB/);""",
    'writer_rejects_repeated_images_over_budget_and_keeps_trimmed': """const scene=blank();
        scene.layers.push({id:'img',kind:'image',x:0,y:0,w:64,h:64,rotation:0,opacity:1,
          src:'data:image/png;base64,'+'A'.repeat(8_000_000),cell:1,levels:256});  // the scene-string contract, not a decoder
        const h=new c.History(scene);h.items=Array(5).fill(scene);h.index=2;
        assert.throws(()=>c.workspaceText(h),/32MiB/);assert.equal(h.items.length,5);
        const trimmed=new c.History(h.current);assert.deepEqual(c.workspaceHistory(c.workspaceText(trimmed)).current,h.current);""",
}


@pytest.mark.parametrize('body', WORKSPACE_CASES.values(), ids=WORKSPACE_CASES)
def test_workspace_history_contract_in_node(body):
    assert node(_WORKSPACE + body) is None


# ═══ · flow export ═══════════════════════════════════════════════════════════════════════════════════════
# Contract reuse, failure behavior and transport identity for flow exports.

SAMPLE = json.loads((ROOT / 'examples/flow.json').read_text())
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="-8 -8 320.25 200.5" width="100%" style="max-width:320.25px;background-color:transparent;"><text x="10" y="30">A &amp; B</text></svg>'


def fake_renderer(monkeypatch, svg=SVG):
    def render(markdown, directory, **kwargs):
        assert markdown == flow_mermaid(SAMPLE)
        assert json.loads(kwargs['config'].read_text())['flowchart']['htmlLabels'] is False
        out = directory / 'test.svg'
        out.write_bytes(svg)
        return '', [out]
    monkeypatch.setattr(f, 'render_mermaid', render)


def test_mermaid_is_exact_upstream_and_has_no_tool_dependency(monkeypatch):
    monkeypatch.setattr(f, 'render_mermaid', lambda *a, **k: pytest.fail('renderer called'))
    before = copy.deepcopy(SAMPLE)
    assert f.render_flow(SAMPLE, 'mermaid') == flow_mermaid(SAMPLE).encode()
    assert SAMPLE == before


@pytest.mark.parametrize('change', [lambda s: s.update(extra=True), lambda s: s.update(sources=[]),
    lambda s: s.update(steps=[{'title': '\x00'}]), lambda s: s.update(title=''),
    lambda s: s['sources'][0].update(url='https://example.com'),
    lambda s: s['steps'][0].update(note=None), lambda s: s.update(title='X'*121)])
def test_upstream_input_validation_precedes_renderer(monkeypatch, change):
    monkeypatch.setattr(f, 'render_mermaid', lambda *a, **k: pytest.fail('renderer called'))
    spec = copy.deepcopy(SAMPLE); change(spec)
    with pytest.raises(ValueError): f.render_flow(spec)


def test_byte_budget_invalid_utf8_and_nonfinite_json():
    for raw in (b' '* (MAX_INPUT+1), b'\xff', b'{', b'null'):
        with pytest.raises((ValueError, UnicodeError)): f.read_spec(raw)
    with pytest.raises(ValueError): f.render_flow({'title': math.nan}, 'mermaid')


def test_labels_stay_text_in_html_and_mermaid():
    spec = copy.deepcopy(SAMPLE)
    spec['sources'][0]['title'] = '"><img src=x onerror=alert(1)>&[x]\\'
    html = flow_html(spec); md = f.render_flow(spec, 'mermaid').decode()
    assert '<img' not in html and '&lt;img' in html
    assert '<img' not in md and '#lt;img' in md
    assert '#quot;' in md and '#amp;' in md and '#91;' in md and '#92;' in md


@pytest.mark.parametrize('scale', [0, .24, 8.1, float('inf'), float('nan'), True, '2'])
def test_scale_validation(scale):
    with pytest.raises(ValueError): f.render_flow(SAMPLE, 'mermaid', scale=scale)


def test_format_background_and_svg_dimension_validation(monkeypatch):
    for opts in ({'format':'jpeg'}, {'background':'red'}, {'background':'#FFFFFF;url(x)'}):
        with pytest.raises(ValueError): f.render_flow(SAMPLE, **opts)
    fake_renderer(monkeypatch)
    root = ET.fromstring(f.render_flow(SAMPLE, scale=2))
    assert root.attrib['width'] == '641' and root.attrib['height'] == '401'
    assert root.attrib['viewBox'] == '-8 -8 320.25 200.5'
    assert 'max-width' not in root.attrib['style'] and 'transparent' in root.attrib['style']
    for box in ('0 0 8193 1', '0 0 4097 4096', '0 0 nan 1', '0 0 -1 1', '0 0 0 2'):
        bad = SVG.replace(b'-8 -8 320.25 200.5', box.encode())
        with pytest.raises(ValueError): f._sized_svg(bad, 1)
    with pytest.raises(ValueError): f._sized_svg(b'x'*(f.MAX_SVG+1), 1)


def test_exact_limits():
    svg = SVG.replace(b'-8 -8 320.25 200.5', b'0 0 4096 4096')
    assert ET.fromstring(f._sized_svg(svg,1)).attrib['width']=='4096'
    assert f.read_spec(json.dumps(SAMPLE).encode().ljust(MAX_INPUT)) == SAMPLE


def test_png_and_both_base64_forms_have_identical_bytes(monkeypatch):
    from ironlib.grid_output import to_png
    from grid_tools import make
    png = to_png(make('cloud','C01','shadow',16))
    fake_renderer(monkeypatch)
    monkeypatch.setattr(f, 'raster_svg', lambda svg, **k: png)
    assert f.render_flow(SAMPLE, 'png') == png
    assert base64.b64decode(f.render_flow(SAMPLE, 'base64'), validate=True) == png
    assert f.render_flow(SAMPLE, 'data-uri') == b'data:image/png;base64,' + base64.b64encode(png)


def test_missing_renderer_is_explicit_and_does_not_replace_output(tmp_path):
    output = tmp_path/'keep.png'; output.write_bytes(b'keep')
    result = subprocess.run([sys.executable,'-S',str(ROOT/'flow_export.py'),str(ROOT/'examples/flow.json'),
        '--format','png','--mmdc','/nonexistent/mmdc','-o',str(output),'--force'],capture_output=True)
    assert result.returncode == 2 and b'mmdc) not installed' in result.stderr
    assert output.read_bytes()==b'keep' and result.stdout==b''


def test_python_and_node_cli_and_node_api_match_from_other_cwd(tmp_path):
    """Node reaches flow_export.py through the shared vendor/py_launch.cjs (CLI and run()); no per-tool wrapper."""
    expected = f.render_flow(SAMPLE,'mermaid')
    launcher = str(ROOT/'vendor/py_launch.cjs')
    for command in ([sys.executable,'-S',str(ROOT/'flow_export.py')],
                    ['node',launcher,'--env-var','IRONMATE_PYTHON','--',str(ROOT/'flow_export.py')]):
        result = subprocess.run(command+['--format','mermaid'],input=json.dumps(SAMPLE).encode(),cwd=tmp_path,capture_output=True)
        assert result.returncode==0,result.stderr
        assert result.stdout==expected
    script=('const {run}=require(process.argv[1]); const r=run(process.argv[2],["--format","mermaid"],'
            '{python:process.argv[4],noSite:true,input:process.argv[3]}); process.stdout.write(r.stdout);')
    result=subprocess.run(['node','-e',script,launcher,str(ROOT/'flow_export.py'),json.dumps(SAMPLE),sys.executable],
                          cwd=tmp_path,capture_output=True)
    assert result.returncode==0,result.stderr
    assert result.stdout==expected


def test_node_api_missing_python_reports_error():
    script=('const {run}=require("./vendor/py_launch.cjs");try{run("flow_export.py",[],{python:"/missing/python"})}'
            'catch(e){console.error(e.message);process.exit(2)}')
    result=subprocess.run(['node','-e',script],cwd=ROOT,capture_output=True)
    assert result.returncode==2 and b'/missing/python' in result.stderr


def test_transparent_is_passed_explicitly_to_mmdc(monkeypatch,tmp_path):
    monkeypatch.setattr(mermaid_svg.shutil,'which',lambda _: '/fake/mmdc')
    def run(cmd,**kwargs):
        assert cmd[cmd.index('-b')+1]=='transparent'
        assert cmd[cmd.index('-c')+1]=='config.json'
        assert cmd[cmd.index('-p')+1]=='browser.json'
        Path(cmd[cmd.index('-o')+1]).write_bytes(SVG)
        return SimpleNamespace(returncode=0,stderr='')
    monkeypatch.setattr(mermaid_svg.subprocess,'run',run)
    mermaid_svg.render_mermaid(flow_mermaid(SAMPLE),tmp_path,background=None,config='config.json',puppeteer_config='browser.json')


def test_studio_shared_raster_rejects_oversize_before_browser(monkeypatch):
    monkeypatch.setattr(image_studio,'_find_chrome',lambda _: pytest.fail('browser started'))
    for width,height in ((8193,1),(4097,4096),(0,1)):
        svg=f'<svg width="{width}" height="{height}"/>'.encode()
        with pytest.raises(ValueError): image_studio.raster_svg(svg)


def test_missing_chrome_error(monkeypatch):
    monkeypatch.setattr(image_studio.shutil,'which',lambda _: None)
    with pytest.raises(RuntimeError,match='Chrome/Chromium'):
        image_studio._find_chrome()


def test_cli_rejects_oversize_and_preserves_destination(tmp_path):
    src=tmp_path/'input.json'; src.write_bytes(b' '*(MAX_INPUT+1))
    result=subprocess.run([sys.executable,'-S',str(ROOT/'flow_export.py'),str(src),'--format','mermaid'],capture_output=True)
    assert result.returncode==2 and result.stdout==b'' and b'256KiB' in result.stderr
    src.write_text(json.dumps(SAMPLE)); out=tmp_path/'keep'; out.write_bytes(b'keep')
    result=subprocess.run([sys.executable,'-S',str(ROOT/'flow_export.py'),str(src),'--format','mermaid','-o',str(out)],capture_output=True)
    assert result.returncode==2 and out.read_bytes()==b'keep'


@pytest.mark.parametrize('payload', [b'', b'\x89PNG\r\n\x1a\n', b'not PNG'])
def test_shared_raster_rejects_truncated_browser_output(monkeypatch,payload):
    monkeypatch.setattr(image_studio.shutil,'which',lambda _: '/fake/node')
    monkeypatch.setattr(image_studio,'_find_chrome',lambda _: '/fake/chrome')
    monkeypatch.setattr(image_studio.subprocess,'run',lambda *a,**k: SimpleNamespace(returncode=0,stdout=payload))
    with pytest.raises(RuntimeError,match='unexpected PNG dimensions'):
        image_studio.raster_svg(b'<svg width="100" height="100"/>')


def test_shared_raster_png_byte_limit_is_inclusive(monkeypatch):
    import struct
    monkeypatch.setattr(image_studio.shutil,'which',lambda _: '/fake/node')
    monkeypatch.setattr(image_studio,'_find_chrome',lambda _: '/fake/chrome')
    prefix=b'\x89PNG\r\n\x1a\n'+b'\0'*8+struct.pack('>II',100,100)
    limit=32*1024*1024
    payload=prefix+b'\0'*(limit-len(prefix))
    monkeypatch.setattr(image_studio.subprocess,'run',lambda *a,**k: SimpleNamespace(returncode=0,stdout=payload))
    assert len(image_studio.raster_svg(b'<svg width="100" height="100"/>'))==limit
    payload+=b'x'
    with pytest.raises(ValueError,match='32MiB'):
        image_studio.raster_svg(b'<svg width="100" height="100"/>')


# ═══ · flow workspace ════════════════════════════════════════════════════════════════════════════════════
# Canonical JSON edits, source retention and regeneration transactions.

RAW = (ROOT / 'examples/flow.json').read_bytes()
PATCH = [{'path': '/steps/0/title', 'value': '編集済み & <text>'},
         {'path': '/steps/1/note', 'value': '再描画'}]


def cli(*args):
    return subprocess.run([sys.executable, '-S', str(ROOT/'flow_workspace.py'), *map(str,args)],
                          capture_output=True, timeout=20)


def test_original_bytes_roundtrip_and_detached_state():
    raw = ('  ' + RAW.decode() + '\n\n').encode()
    state = w.import_flow(raw)
    before = copy.deepcopy(state)
    updated = w.patch_workspace(state, PATCH)
    assert state == before
    assert updated['original_json'].encode() == raw
    assert updated['spec']['steps'][0]['title'] == PATCH[0]['value']
    assert w.read_workspace(w.workspace_bytes(updated)) == updated
    updated['spec']['steps'][0]['note'] = 'aliased?'
    assert state == before
    # Missing fields are preserved in the original, while defaults are explicit in the working spec.
    minimal = b'{"title":"A","sources":[{"title":"B"}],"steps":[{"title":"C"}]}'
    assert w.import_flow(minimal)['original_json'].encode() == minimal
    assert w.import_flow(minimal)['spec']['steps'][0]['note'] == ''


@pytest.mark.parametrize('ops', [
    [{'path':'/title','value':'new'}, {'path':'/steps/99/title','value':'bad'}],
    [{'path':'/steps/01/title','value':'bad'}],
    [{'path':'/sources/0/url','value':'bad'}],
    [{'path':'/steps/0/note','value':None}],
    [{'path':'/steps/0/title','value':'\n'}],
    [{'path':'/steps/0/title','value':''}],
    [{'path':'/title','value':'a'*121}],
    [{'path':'/title','value':'ok','extra':0}],
    [{'path':'/title','value':'ok'}]*65,
    {}, None,
])
def test_invalid_batch_is_atomic(ops):
    state = w.import_flow(RAW); before = w.workspace_bytes(state)
    with pytest.raises(ValueError): w.patch_workspace(state, ops)
    assert w.workspace_bytes(state) == before


def test_patch_child_utf8_preserves_non_ascii_labels():
    """The isolated ascii_artist flow-patch child uses -I -S; -X utf8 keeps stdout UTF-8 on Windows."""
    state = w.import_flow(RAW)
    value = '日本語ラベル & <text>'
    updated = w.patch_workspace(state, [{'path': '/steps/0/title', 'value': value}])
    assert updated['spec']['steps'][0]['title'] == value
    assert '統合フロー' in state['original_json']


def test_empty_and_maximum_batch():
    state = w.import_flow(RAW)
    assert w.patch_workspace(state, []) == state
    ops = [{'path':'/title','value':str(n)} for n in range(64)]
    assert w.patch_workspace(state, ops)['spec']['title'] == '63'


def test_patch_then_regenerate_reuses_existing_renderer_and_failure_is_atomic(monkeypatch):
    state = w.import_flow(RAW); before = w.workspace_bytes(state)
    updated, markdown = w.patch_and_render(state, PATCH, 'mermaid')
    assert markdown == render_flow(updated['spec'], 'mermaid')
    assert markdown != render_flow(state['spec'], 'mermaid')
    assert b'&lt;' not in markdown and b'#lt;' in markdown
    def fail(*args, **kwargs): raise RuntimeError('renderer failed')
    monkeypatch.setattr(w, 'render_flow', fail)
    with pytest.raises(RuntimeError, match='renderer failed'):
        w.patch_and_render(state, PATCH)
    assert w.workspace_bytes(state) == before


def test_cli_persistence_and_failed_operations_never_replace_files(tmp_path):
    source = tmp_path/'source.json'; source.write_bytes(RAW)
    state = tmp_path/'work.json'; patch = tmp_path/'patch.json'
    assert cli('import',source,'-o',state).returncode == 0
    original = state.read_bytes()
    patch.write_text(json.dumps(PATCH))
    assert cli('patch',state,patch,'-o',state,'--force').returncode == 0
    edited = state.read_bytes(); assert edited != original
    assert cli('original',state).stdout == RAW
    assert json.loads(cli('spec',state).stdout)['steps'][0]['title'] == PATCH[0]['value']
    output = tmp_path/'flow.md'
    assert cli('render',state,'--format','mermaid','-o',output).returncode == 0
    assert output.read_bytes() == w.render_workspace(w.read_workspace(edited),'mermaid')
    patch.write_text('[{"path":"/title","value":"new"},{"path":"/steps/99/title","value":"bad"}]')
    result = cli('patch',state,patch,'-o',state,'--force')
    assert result.returncode == 2 and result.stdout == b'' and state.read_bytes() == edited
    output.write_bytes(b'keep')
    result = cli('render',state,'--format','png','--mmdc','/missing/mmdc','-o',output,'--force')
    assert result.returncode == 2 and output.read_bytes() == b'keep'
    patch.write_bytes(b'\xff')
    assert cli('patch',state,patch,'-o',state,'--force').returncode == 2
    assert state.read_bytes() == edited


@pytest.mark.parametrize('raw', [b'\xff', b' '* (w.MAX_WORKSPACE+1), b'{}', b'null',
    b'{"schema":"ironmate-flow/2","original_json":"{}","spec":{}}'],
    ids=["malformed_utf8", "oversize", "missing_keys", "null", "wrong_schema"])
def test_invalid_workspace(raw):
    with pytest.raises(ValueError): w.read_workspace(raw)


def test_python_node_workspace_api(tmp_path):
    """Node calls flow_workspace functions by name through vendor/py_launch.cjs call()."""
    state = w.import_flow(RAW)
    expected = w.patch_workspace(state, PATCH)
    script = '''const {call}=require(process.argv[1]);const py=process.argv[2];const v=JSON.parse(process.argv[3]);
const o={python:process.argv[4],noSite:true,isolated:true};const original=JSON.stringify(v);
const imported=call(py,'import_flow',[v.original_json],o);const next=call(py,'patch_workspace',[imported,JSON.parse(process.argv[5])],o);
if(JSON.stringify(v)!==original)throw Error('mutated');process.stdout.write(JSON.stringify({workspace:next}));'''
    launcher, script_path = str(ROOT/'vendor/py_launch.cjs'), str(ROOT/'flow_workspace.py')
    result = subprocess.run(['node','-e',script,launcher,script_path,json.dumps(state),sys.executable,json.dumps(PATCH)],
                            cwd=tmp_path,capture_output=True,timeout=30)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['workspace'] == expected
    invalid_script = '''const {call}=require(process.argv[1]);const v=JSON.parse(process.argv[3]);const before=JSON.stringify(v);
try{call(process.argv[2],'patch_workspace',[v,[{path:'/title',value:'new'},{path:'/steps/99/title',value:'bad'}]],
{python:process.argv[4],noSite:true,isolated:true});process.exit(1)}catch(e){if(JSON.stringify(v)!==before)process.exit(1)}'''
    result=subprocess.run(['node','-e',invalid_script,launcher,script_path,json.dumps(state),sys.executable],
                          capture_output=True,timeout=20)
    assert result.returncode == 0,result.stderr


def test_vendor_runtime_is_one_merged_commit_and_license_is_exact():
    """The flow contract, its patch CLI and the sample come from one merged ascii_artist commit; web-ui no longer has flow code."""
    import hashlib
    lock=json.loads((ROOT/'vendor.lock.json').read_text())
    web = [x for x in lock['files'] if x['repository'].endswith('/PySaiyanWeBoo')]
    assert {x['source'] for x in web} == {'pysaiyanweboo.py', 'LICENSE', 'workbench/studio.js',
                                           'workbench/style.css', 'workbench/async-task.js'}
    assert len({x['commit'] for x in web}) == 1
    flow={x['destination']: x for x in lock['files'] if x['repository'].endswith('/ascii_artist')}
    assert len({flow[d]['commit'] for d in ('vendor/ascii_artist.py','examples/flow.json')}) == 1  # 🔁 one main commit
    assert flow['examples/flow.json']['source'] == 'examples/pr-flow.json' and 'vendor/ascii_artist-LICENSE' in flow
    for entry in (*flow.values(), *web):
        data=(ROOT/entry['destination']).read_bytes()
        assert hashlib.sha256(data).hexdigest() == entry['sha256']
        assert hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest() == entry['blob_sha']


@pytest.mark.parametrize('path,value,accepted', [
    ('/steps/0/note',None,False), ('/sources_label',None,False),
    ('/steps/0/title','😀'*120,True), ('/steps/0/title','😀'*121,False),
    ('/sources/0/note','😀'*240,True), ('/sources/0/note','😀'*241,False),
    ('/steps/0/title','\ufeff',True), ('/steps/0/title','\x85',False),
    ('/steps/0/title','\ud800',False),
], ids=['null_note','null_sources_label','title_120_emoji','title_121_emoji',
        'note_240_emoji','note_241_emoji','feff_label','blank_nel','lone_surrogate'])
def test_patch_boundaries(path,value,accepted):
    state=w.import_flow(RAW); before=w.workspace_bytes(state)
    operations=[{'path':'/title','value':'first valid edit'}, {'path':path,'value':value}]
    if accepted:
        assert w.patch_workspace(state,operations)['spec']['title'] == 'first valid edit'
    else:
        with pytest.raises(ValueError): w.patch_workspace(state,operations)
    assert w.workspace_bytes(state)==before


if __name__ == "__main__":
    unittest.main()
