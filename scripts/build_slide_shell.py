"""Regenerate the PPTX package shell data in ironlib/slide_shell.json with the existing pinned JS writer.

Only generated XML data is retained. No third-party JS runs in the browser.
"""
import json, re, subprocess, tempfile
from pathlib import Path; from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def shell_data():
    with tempfile.TemporaryDirectory() as directory:
        spec, deck = Path(directory) / 'spec.json', Path(directory) / 'shell.pptx'
        spec.write_text(json.dumps({'width': 10, 'height': 5.625, 'slides': [{}]}))
        subprocess.run(['node', str(ROOT / 'scripts/pptxgen_render.mjs'), str(spec), str(deck)],
                       cwd=ROOT, check=True, capture_output=True, timeout=60)
        with ZipFile(deck) as archive:
            parts = {}
            for name in sorted(archive.namelist()):
                if name.endswith('/') or name.startswith('ppt/slides/'):
                    continue
                text = archive.read(name).decode('utf-8')
                text = re.sub(r'(<dcterms:(?:created|modified)[^>]*>)[^<]+',
                              r'\g<1>2000-01-01T00:00:00Z', text)
                parts[name] = text
    return parts


if __name__ == '__main__':
    (ROOT / 'ironlib/slide_shell.json').write_text(json.dumps(shell_data(), ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
