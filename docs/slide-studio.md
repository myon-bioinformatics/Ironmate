# Historical Slide Studio contract: browser UI moved to PSWB

> **Ownership update (2026-12-02):** The live browser editor belongs to
> [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo)
> and the [Portfolio tools](https://myon-bioinformatics.github.io/tools/).
> This is historical design and rendering evidence, **not** an Ironmate browser
> app or a set of runnable old UI commands. Ironmate retains the Office OOXML
> CLI and its Node-based PPTX model regressions (`ironlib/studio_model.cjs`,
> `tests/test_browser_slides.py` and `tests/test_studio.py`). The shared
> browser UI should not be reimplemented here.

https://myon-bioinformatics.github.io/tools/#slide-studio

Text, shapes, arrows, emoji, clocks, pictures, dot art and heatmaps on several pages, saved as a PowerPoint file that stays editable, or a page as PNG / SVG / Base64. It is Ironmate's one editor (ONE-EDITOR, #301): Image Studio has joined it, so a page is also a picture of any size up to 4096 per side.
No installation, external CDN or server processing is needed. Input images and in-progress JSON are not sent anywhere.

## Usage

<img src="assets/phone-slides.gif" width="240" alt="Phone slides in a 390×844 browser: blank slide, text box, editing later, bigger text, 🔷 😊 (^^) 🕒 placed from candidates, page 2, ⬅️ back to page 1, the slide saved">

One editor for phones and PCs, phone-first. The slide stays pinned at the top while you work, and every control is an emoji (its words are only in the tooltip / screen-reader label). A phone held sideways and a PC window (960 px and wider) put the controls beside the slide, every row on one line. The pinned slide, the page controls and the toolbar are PySaiyanWeBoo's `stage`, `pager` and `toolbar` components (the vendored PSWB renderer supplies them; the toolbar's rows, faces, words and candidates are data in `studio_toolbar()`, and `bindToolbar` opens a candidate row under the row of the button that asked; 📥's file choosers are the toolbar's own, and `IronmateSlideStudio.act(name, value)` runs what a press runs, a File included).

| | |
| --- | --- |
| ⬜ | Starts blank (one 1280×720 slide) |
| 🔤 | Add a text box (type right away) |
| 🔷 😊 (^^) | One row of candidates opens under the tools; tap one and it is placed: ▭ ◯ △ → for shapes, emoji, kaomoji. Tap the tool again to close the row |
| 🕒 | A clock showing the time now |
| 📚 | With two or more things on the page, a row lists them from back to front (a text shows its first three characters, a shape its sign); tap one to select it, even when it is covered. The selected one is underlined |
| ✏️ | Edit the selected text, or a clock's time (`14:30`; what is not a time leaves it as it was). Tapping a selected text or clock again does the same |
| 🎨 | The selection's look, from the candidate row: 🎨 fill and 🖌 line to the next colour (black, teal, red, blue, yellow, white), 🌗 opacity 1 → ¾ → ½ → ¼, 🅱️ bold, 🔠 monospace ⇄ regular. A candidate that does not apply (bold on a shape) does nothing |
| 🎛️ | Exact position, size, angle and opacity of the selected layer. Shows text size, italic and 単色 (one colour, 🎨's fill) for text; line width for shapes; arrowhead place (edge / center) and shape (三角 / 初心者マーク) for arrows; 拡大 (くっきり / なめらか), 単色, mosaic cell size and color levels for pictures. A value out of range is not taken. With nothing selected it is the page's: 📄 幅 and 📄 高さ (64–4096, at most 4 MP, every page together, as the deck has one size; the pinned slide takes the shape, and PNG / PPTX follow), 📄 背景 and 透明 (this page; a checkerboard shows it is clear, and its PNG keeps the transparency) |
| ↻ | Turn the selection: ↻ 15° right, ↺ 15° left, ⏹ upright. The selection frame turns with it |
| ⧉ | Duplicate the selection, a little down and right (32 on a 1280-wide page), in front |
| ⬆️ ⬇️ ⏫ ⏬ | One step forward / back, or all the way to the front / back (the 📚 row shows the order) |
| 👆 ↘ | Tap to select, drag to move, drag ↘ to resize. Tap a selected text box again (or ✏️) to edit it later; the editor sits under the slide at 16 px so phones do not zoom, and the slide updates as you type. A box left empty is removed |
| 🔽 🔄 🔼 | Every text box on every slide together: 0.5, 0.75, 1, 1.25, 1.5, 2, 2.5 × (titles keep their ratio to body text). New boxes start at 32 px × the current step |
| ⬅️ ➡️ | Previous / next page, right under the slide; the middle shows page / pages. Keyboard ← / → (Home / End: first / last) do the same |
| ➕📄 📑 ✖️📄 | Add a blank page, duplicate, delete |
| 🗂️ ⊞ | All pages as thumbnails, or four at a time. In four-up, select any tile and edit it in place with the same tools. Views are not undoable |
| 🆕 | Start over (one blank page) |
| 🗑️ | Delete the selection |
| ⏪ ↩️ ↪️ ⏩ | Undo two steps, undo, redo, redo two steps (64 kept) |
| 📥 📤 | Import and export. The formats open in the candidate row, in words, like 🔷's: 📥 どの形式から？ 画像 (a picture onto this page; カメラ takes a photo for it, on a phone; photos become PNG, at most 4 MP and 1920 px on the long side), クリップボード (a copied picture, or its Base64 / data URI text, onto this page; one reader, `StudioCore.clipboardImage`) or JSON (all slides; or one scene, Image Studio's or DRAgoWing's heatmap, as a one-page deck of its size); 📤 どの形式に？ PPTX (every slide, editable in PowerPoint), JSON, PNG or SVG (this page as it looks), or Base64 (this page's PNG as a data URI on the clipboard, for Flutter and the like; where the browser cannot copy, a `.base64.txt` file). A pick does it and the row hides again |
| ▦ | The dot-art editor, folded under the tools: make or draw the art, and its ➕ puts it on this page as a crisp (pixelated) picture and folds the editor away. ↩️ takes it back |
| 🖱️ | Drop a file on the slide: a picture comes in as 📥 画像, a `.json` as 📥 JSON (of several files, the first) |
| 💻 ⇄ 📱 | 💻 To textual: short words in place of the emoji, as on a PC; 📱 To iconic: the emoji again (the default). The same page, no reload; remembered in this browser. On the site the switch is under ⋯ in the header. The rows are groups (make, ↩️, change, order, pages, file, detail), at most six buttons each so none wraps on a phone, with a light dashed line between them |

The GIF is **archived demonstration evidence**, originally produced by a retired `tests/slides_browser.cjs` script. It is not a runnable test command in current Ironmate. New browser-editor tests belong to PySaiyanWeBoo and Portfolio.

The deck is also kept in the browser's local storage, so a reload or a killed tab comes back where it was. Nothing is sent anywhere. If the local storage is full (large pictures), the status shows ⚠️ 💾; save with 📤 → JSON.

When several layers render to identical PNG bytes, the PPTX stores one media
part. Each placement retains its own size, position and opacity. This applies
across slides as well as within one slide.

Python consumers can inspect the generated PPTX directly with
`ironlib.pptx_inspect.inspect(deck_bytes)`. A program that writes raw PPTX to stdout can
pipe it to `python -S ironmate.py inspect -` and read the slide report as JSON.

## 🖥️ The PC studio, retired

### Markdown from Format Lab

1. In Format Lab, use **📋 MarkdownのBase64をコピー**. It puts a standard UTF-8 Markdown data URL on the system clipboard, without a studio-specific wrapper.
2. In the studio choose **📥 → クリップボード**; the Markdown becomes editable slide text. Thematic breaks (`---`, `***`, `___`) outside fenced code separate pages; leave a blank line above `---` so it is not a setext heading underline. YAML front matter is skipped, repeated breaks preserve an empty middle page, and leading or trailing breaks add no page. The first Markdown heading on a page becomes its title. You can also import a `.md` file under **📥 → Markdown**. The clipboard action may open a paste box if the browser does not allow direct clipboard reads. Either import replaces the deck, like JSON; **↩️** restores the previous deck.
3. **📤 → Markdown** exports the slides' text, not images or layout. **📤 → HTML** exports a self-contained view of the whole deck. Keep **JSON** if you want to reopen it with every layer and setting editable.

The syntax follows `myon-bioinformatics/markdown.split_slides`. Its named
`fixtures/contracts/slide-split.json` data is copied unchanged to
`tests/fixtures/markdown-slide-split.json` and checked against both the browser
implementation and the vendored Python API. The provider's existing lexical
fence behavior is part of that contract. The studio applies its 20-page and
2000-character limits after splitting; layout and import limits remain local
to the studio. Refresh this test data only with an intentional contract change.

Fixture source: [markdown@68aee3fec62022f4df8c980a4b799fc8a6e6b35a](https://github.com/myon-bioinformatics/markdown/blob/68aee3fec62022f4df8c980a4b799fc8a6e6b35a/fixtures/contracts/slide-split.json).
SHA-256: `16b4f7c65a87289b5f8887c1cafe53019e4b5ffae41e3d98b93f967b1492fa46`.

The PC studio that the editor above replaced is gone, so that phones and PCs are built once. Its old address is gone too; its all-slide JSON opens in the editor (📥 → JSON). Precision controls and four-up editing are available in the same editor. The mosaic preview and slide exports use the same processed image; the deck JSON keeps the original picture and its editable settings. Image Studio's page went the same way: its tools (dot art, page size and background, heatmaps, mosaics, the detail settings, the clipboard) are in this editor, and its clipboard shelf and work-history files are gone (the undo steps, the kept deck and 📤 JSON cover them).

## What is editable in PowerPoint

| Target | Saved form in PPTX |
| --- | --- |
| Regular text | Native text box. Keeps line breaks, size, color, opacity, bold and rotation |
| Rectangles, circles, triangles | Native shapes |
| Arrows with triangular heads | A grouped straight line and triangular freeform. Keeps rotation and centering. Does not use the standard line-end arrow attribute |
| Images | PNG; the processed PNG when a mosaic is applied |
| Clocks, heatmaps, solid stamps, 🔰 arrows | Rendered to PNG per layer. That image's position, size and rotation remain editable in the PPTX |

Each new deck starts with a blank slide. The optional `タイトル` (title) and `本文` (body) are starter templates. They are exported as independent text boxes, not placeholders tied to a PowerPoint master.
Fonts are Meiryo normally and MS Gothic for monospace. Font files are not embedded. Missing fonts are substituted on the viewing side, so line-break positions, character widths and emoji display may not match.
Text wraps automatically at the box width. Japanese and English words are segmented, and long words or URLs wider than the box are split by grapheme. Splits never land inside combining characters or emoji. Explicit line breaks, blank lines and trailing line breaks are kept, and wrapping is recomputed when font size, bold, font or width change. Rotation is applied to the whole box after line splitting.
On-screen display and browser PPTX export use the same measured font metrics, line splitting and 1.3x line spacing. Explicit line breaks become PPTX paragraphs; automatic wraps become editable line breaks. Width-based wrapping on the PPTX side is also enabled. The exported line breaks remain, so widening the box in PowerPoint does not rejoin lines automatically. Narrowing it, font substitution or PowerPoint's typesetting may add extra wraps. Full Japanese line-breaking rules (kinsoku) are not applied.
There is no auto-shrink or automatic box-height change. Text taller than the box continues downward both on screen and in the PPTX, so adjust height, position or font size for long text. Automatic wrap positions are not written into the original text in the JSON. Half-width spaces and tabs at wrap points are trimmed at line ends, but the original text is kept in the JSON.
Old-format all-slide JSON and single-scene JSON can also be loaded. Slide Studio's regular text wraps when `wrap` is omitted; with `wrap: false` only explicit line breaks apply. A scene's own default when omitted is unchanged. Generating PPTX directly from Node uses a conservative character-width estimate instead of measured fonts, so line splitting may differ from browser output.
Even with multiple slides, a PPTX never converts a whole slide into a single image.

## Limits

Up to 20 slides; all-slide JSON and PPTX are each at most 32 MiB. A scene's limits, such as 100 layers and 4 MP per page, also apply.
Layers converted to images are rendered at up to 4 MP. PNG compression efficiency and rendering fonts depend on the browser.
Edits involving images in the PPTX are kept in the re-editable JSON. Keeping photo EXIF, hidden RGB of fully transparent pixels or original image metadata in the PPTX is not guaranteed.
Reading arbitrary existing PPTX and reproducing themes, PDF rendering, animation, notes, and native tables/charts are out of scope for now.

## Implementation and regeneration

An empty PPTX skeleton is generated from PptxGenJS 4.0.1, pinned by the existing `npm ci`, and `pptxgen_render.mjs`. The generated XML is kept in `ironlib/slide_shell.json` with a fixed date for reproducibility. The browser loads no external libraries.

```sh
npm ci --ignore-scripts
python -S scripts/build_slide_shell.py
```

The Open XML writer in `ironlib/studio_model.cjs` assembles slide order, native text, shapes and image Open XML onto this skeleton and stores it in a standard ZIP with CRCs. Required parts and relationships are generated explicitly; no arbitrary XML, ZIP paths or external references are accepted from input JSON. The deck itself (its check, the all-slide JSON, the title/body template and the add, duplicate, delete and reorder operations) is PySaiyanWeBoo's `slide-deck.js`, used by the document model; the Open XML writer stays here.
Current browser-editor assembly is owned by Portfolio and PySaiyanWeBoo. Treat historical `scripts/publish_slide_studio.py` integration details as evidence of the older implementation, **not** a contract to recreate it within Ironmate. The `ironlib` OOXML writer is still exercised by Ironmate's Python/Node regressions. User output files are not committed to the published site.

## Verification

- Multi-slide decks generated on the Node side are checked with the existing PPTX inspection, XML parser, ZIP CRC verification and resolution of every Relationship.
- Checked string escaping, line breaks, color/size/bold, opacity, grouped arrows, and rejection of mismatched slide sizes and XML control characters.
- Confirmed the generated XML skeleton matches a regeneration from the existing pinned JS writer.
- In the browser, verified text editing, adding/duplicating/reordering/deleting slides, JSON save and reload, keeping current state on invalid input, and a two-slide PPTX with native text + arrows and a clock image.
- Verified long Japanese, English, URLs, combining characters and emoji; explicit line breaks, blank lines and trailing line breaks; and changes to width, font size, bold, monospace font and rotation. Each line shown in the browser was matched against the text, paragraphs and line breaks of the actually downloaded PPTX, and loading old JSON/work history and a 390 px width were also checked.
- Generated files were read with the test-only third-party library python-pptx and converted to PDF with LibreOffice for visual checks. Hands-on use in the Microsoft PowerPoint app has not been done.

```sh
uv run --locked python -m pytest -q tests/test_browser_slides.py tests/test_studio.py
python -S ironmate.py tests list
```
