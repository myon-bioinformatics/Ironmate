# Ironmate RFP responsibility inventory — 2026-12-02

Source: `myon-bioinformatics/Ironmate` main commit `39933dee3d442b55efd56a1264235d31a8e2b5bb`, Git tree `0025a9ec545b1647be7383cb71845b415e621863`. This is a **read-only first-pass evidence inventory plus one actual dead-entry fix**, not a claim that every candidate was proven unused.

## What Ironmate owns now

| Placement | Current owner responsibility | Action |
| --- | --- | --- |
| `ironmate.py` | One canonical Office CLI; `inspect`, `layout`, `pipeline`, `replace`, `xlsx`, `tests` | **Retain** as CLI; no root compatibility scripts |
| `ironlib/pptx_*.py` | Real OOXML validation, editing, mapping and rendering | **Retain** with corrupt-input, native-shape and roundtrip tests |
| `tests/pptx_fixture_model/` | Test-only fixture construction and readback; not a product compatibility API | **Retire fixture helpers as tests move to canonical native OOXML** |
| `ironlib/xlsx_*.py` | CSV/spec → XLSX and native workbook roundtrip | **Retain**; ExcelJS/Node is explicit testing/feature integration |
| `ironlib/page_ooxml.py` `deck_pptx` / `zip_stored` | 🐍 Canonical native editable PPTX writer for a scene deck | **Retain**: PSWB vendors it at a fixed SHA and calls it from `slide_deck_pptx` |
| `ironlib/studio_model.cjs` + `ironlib/slide_shell.json` | The page's half of a deck (portfolio slide studio): deck checks, page operations and what `deck_file` needs measured; no PPTX writer in JS | **Retain**: the scene's checks, SVG, text layout and pictures are PSWB's `StudioCore` (`pswlib/workbench.py`), as are the pixel grid and workspace history |
| `scripts/marp-tools/`, `scripts/pptxgen_render.mjs`, `scripts/xlsx_io.mjs` | Marp/PptxGenJS/ExcelJS-specific commands for real document creation/validation | **Retain while called**; different entry prerequisites are not duplication |
| `vendor/nano_apt.py` | Exact-byte consumer of **CCCC** `ci/nano_apt.py`; signed-index and apt provenance checks | **Retain locked consumer**, do not add a local apt implementation |
| `docs/evidence/` | Historical demonstrations and experiment measurements | **Preserve until each reference/receipt is mapped**; do not confuse with actively executed product code |
| PySaiyanWeBoo + Portfolio | Browser studio, image/pixel editing, display and browser routing | **Already transferred**; do not restore browser UI to Ironmate |
| ascii_artist | Generic flow diagrams and data contracts | **Already transferred**; do not recreate a flow engine |

## Historical inventory (2026-12-02 source revision)

| Git area | Files | Blob bytes | Interpretation |
| --- | ---: | ---: | --- |
| Entire repository | 462 | 8,375,507 | Git-tracked regular file blobs; not checkout size or installed dependencies |
| `docs/` | 338 | 5,706,320 | Most of the file count/bytes are documentation and evidence |
| `docs/evidence/` | 306 | 4,856,967 | Historical artifacts, not proof of runtime load |
| `ironlib/` | 30 | 299,479 | Active Office code and specialized model files |
| `tests/` | 21 | 262,399 | Active regression harness and fixtures |
| `scripts/` | 15 | 152,486 | Active CLI integrations plus setup helpers |
| `vendor/` | 36 | 1,660,074 | 35 exact lock records plus one non-lock file |
| `.github/workflows/` | 7 | — | actionlint, Python/Marp, vendor audit, preview, ExcelJS, Pages and CDN checks |

At the historical inventory revision, `vendor.lock.json` pinned **35 sources/license files from 14 owner repositories**.
At this inventory revision, the local `vendor-catalog.json` had **31 suggested/recorded tools, of which 21 were marked skipped**. The current audit reads the parent-owned catalog at the resolved parent SHA; the former snapshot is not maintained. Skipped recommendations are *not* installed Python dependencies.
Current `pyproject.toml` still declares `requires-python = ">=3.11"`;
the program-wide intended floor is 3.12, requiring a separate package/lock/CI review.

The retired Image Studio measurements (`image-studio/`, `studio-quality*/`, `studio-delivery/`, `studio-clipboard/`) and `docs/image-comparison.md`, which described the removed `image_compare.py`, were dropped after the compare/quality code moved to PySaiyanWeBoo; they remain at `97a745133f1168a2ba8134fc3fbb8516b8d63e56`.

## Findings and order of operations

1. **Fixed now — dead test-catalog entry:** `ironmate.py tests list` advertised `node tests/slides_browser.cjs` even though the script no longer exists. Remove that phantom `node` entry completely; Python pytest already runs the real headless Node PPTX tests. Update its regression and the archived studio guide. No substitute implementation or compatibility alias.
2. **Removed — unused vendor copies:** the WebP conversion scripts, HelpYouBuildServer, OCI cost analysis and `yourself` are absent from main at `fbb28ce74cbfc9865b09b29df565607f17294eae`. Do not re-enroll them from the historical inventory without a real Office consumer.
3. **Split — Office export and browser editing:** `ironlib/page_ooxml.py` (`deck_pptx`) is the canonical Office export in Python; `ironlib/studio_model.cjs` checks and measures the page's deck for it and writes no PPTX. PSWB owns the scene model, browser pixel-grid and workspace history; the copied APIs are absent from current Ironmate. Portfolio pin migration and publication are verified separately.
4. **Moved — survey research:** the 3-Way/5-Way survey, survey holdout, adaptive fingerprint, bounded-error sensing, instance scene and stream adapter docs and their evidence live with their code in [PythDRagoras](https://github.com/myon-bioinformatics/PythDRagoras/tree/main/docs).
5. **Retired — Image Studio evidence:** nothing in the fleet referenced it outside this repository, and its code is gone; read it at `97a745133f1168a2ba8134fc3fbb8516b8d63e56` if needed.
6. **Next — CI/packaging:** remove obsolete tests/workflows only when no unique verification is lost. Keep Marp real conversion, UNO, corrupt OOXML, XLSX and vendor-source identity checks. Consider moving the Python floor to 3.12 after updating lock/CI together. Keep `nano_apt` under CCCC ownership.

## Acceptance and completion

- The standalone Office entry has no browser-UI, image-studio or legacy-module import requirement.
- Every advertised `ironmate.py tests list` command exists and performs actual verification.
- Native PPTX/XLSX export and negative OOXML tests still run; existing SHA/CRC/relationship checks remain.
- Source owners stay canonical: PSWB (browser tools), ascii_artist (flows), CCCC (nano_apt/assets), parent (vendor governance), Ironmate (Office formats).
- Adopted vendor lock, license/provenance and parent `child-heads.json` are updated through their current strict review sequence; no SHA bypass or synthetic success.

RFP is **responsibility before code size**. Do not force `ironlib` into the root just to make fewer files, and do not keep independent copies solely to avoid fixing callers.


## 2026-12-04 — retire the pixel-grid copy

PSWB [#365](https://github.com/myon-bioinformatics/PySaiyanWeBoo/pull/365)
owns the editor's exact RGBA transform and the canonical pixel-grid module.
The obsolete `IronmateTools` block and its export are absent from Ironmate main.
The native OOXML deck writer, scene validation, text layout, and rasterization
needed by Office export remain in Ironmate. [Portfolio #362](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/362)
tracks the consumer migration and deployed browser verification separately.
No compatibility alias.

## 2026-12-04 — retire duplicate scene workspace history

The canonical owner is [PySaiyanWeBoo's pinned implementation](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/b4a6c4b25edfb3f6c28e02d3671abb60b33530c1/pysaiyanweboo.py): `StudioHistory`, `studio_workspace_text`, `studio_workspace_history`, and the generated browser `workspaceText` / `workspaceHistory`. Portfolio's workbench at the same pin does not consume Ironmate's scene-history exports. Remove the copied class, workspace codec and constants from the Office model; the deck writer and active browser image/raster functions remain intact. Regression: the removed exports are absent and `D.pptxRequest` is present (the PPTX itself is `page_ooxml.deck_file`). No aliases, new dependencies or replacement history engine.

## 2026-12-04 — retire unconsumed environment diagnostics copy

The tracked `vendor/yourself.py` and its paired license had enrollment records but no identified Office runtime, workflow or test caller. The tool's canonical repository remains [yourself](https://github.com/myon-bioinformatics/yourself); other actual consumers are unaffected. Remove the two tracked files and lock entries (81,870 bytes), update the parent's consumer topology, and guard against accidental re-enrollment. The parent recommendation remains available for future substantive consumers; a recommendation alone is not adoption.

## 2026-12-04 — retire direct execution of Office implementation modules

The only Office command entry is `python -S ironmate.py <command>`. Six internal modules retained direct-file bootstraps and executable guards even after the root CLI consolidation. Remove those paths, report canonical subcommand names in help/errors, and test every public command through the root dispatcher. Internal Python APIs and all native Office processing remain in place. Historical evidence is unchanged.
