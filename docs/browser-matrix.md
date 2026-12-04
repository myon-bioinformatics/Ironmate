# Per-browser screenshot comparison sheet

Use [BrowserTestKit's browser matrix](https://github.com/myon-bioinformatics/BrowserTestKit/blob/e787027a0a8e5dc952ec99184b1ee0b1ed923653/btklib/browser_matrix.py). From the linked revision's checkout, pass the directory containing extracted `platform-apps` screenshots:

```sh
python -S -m btklib.browser_matrix app-results --out matrix
```

This reads `width-384.png` by default and produces `sheet.png`, labeled `index.html`, relative PNG tiles under `tiles/`, and a `btk-browser-matrix/1` report. The [current viewer guide](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/main/docs/capture-matrix.md) shows how to open the report alongside its tiles. Use `python -S -m btklib.browser_matrix --help` for shot, reference and filtering options.

RGB differences are diagnostic, not pixel-exact pass/fail. Mobile browser profiles are emulation. See the [historical Ironmate CLI guide](https://github.com/myon-bioinformatics/Ironmate/blob/de2dcf7d684a0dfc354b8f2d9a75d25e35f1ba77/docs/browser-matrix.md) for the removed command and its old report schema.
