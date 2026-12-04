# Ironmate RFP responsibility inventory — 2026-12-02

Source: `myon-bioinformatics/Ironmate` main commit `39933dee3d442b55efd56a1264235d31a8e2b5bb`, Git tree `0025a9ec545b1647be7383cb71845b415e621863`. This is a **read-only first-pass evidence inventory plus one actual dead-entry fix**, not a claim that every candidate was proven unused.

## What Ironmate owns now

| Placement | Current owner responsibility | Action |
| --- | --- | --- |
| `ironmate.py` | One canonical Office CLI; `inspect`, `layout`, `pipeline`, `replace`, `xlsx`, `tests` | **Retain** as CLI; no root compatibility scripts |
| `ironlib/pptx_*.py`, `ironlib/pptx/` | Real OOXML validation, editing, mapping, rendering and local python-pptx subset | **Retain** with corrupt-input, native-shape and roundtrip tests |
| `ironlib/xlsx_*.py` | CSV/spec → XLSX and native workbook roundtrip | **Retain**; ExcelJS/Node is explicit testing/feature integration |
| `ironlib/studio_model.cjs` + `ironlib/slide_shell.json` | Native editable PPTX serialization; tests still load these bytes | **Keep for now**: contains copied PSWB image/pixel/deck logic; compare with canonical PSWB before transfer/removal |
| `scripts/marp-tools/`, `scripts/pptxgen_render.mjs`, `scripts/xlsx_io.mjs` | Marp/PptxGenJS/ExcelJS-specific commands for real document creation/validation | **Retain while called**; different entry prerequisites are not duplication |
| `vendor/nano_apt.py` | Exact-byte consumer of **CCCC** `ci/nano_apt.py`; signed-index and apt provenance checks | **Retain locked consumer**, do not add a local apt implementation |
| `docs/evidence/` | Historical demonstrations and experiment measurements | **Preserve until each reference/receipt is mapped**; do not confuse with actively executed product code |
| PySaiyanWeBoo + Portfolio | Browser studio, image/pixel editing, display and browser routing | **Already transferred**; do not restore browser UI to Ironmate |
| ascii_artist | Generic flow diagrams and data contracts | **Already transferred**; do not recreate a flow engine |

## Actual inventory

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

`vendor.lock.json` currently pins **35 sources/license files from 14 owner repositories**.
At this inventory revision, the local `vendor-catalog.json` had **31 suggested/recorded tools, of which 21 were marked skipped**. The current audit reads the parent-owned catalog at the resolved parent SHA; the former snapshot is not maintained. Skipped recommendations are *not* installed Python dependencies.
Current `pyproject.toml` still declares `requires-python = ">=3.11"`;
the program-wide intended floor is 3.12, requiring a separate package/lock/CI review.

The largest evidence items include `docs/evidence/survey-holdout/results.json.gz` (1,640,476 bytes), `docs/evidence/studio-quality-selection/results.json` (553,267 bytes), and 231 paths under `docs/evidence/studio-quality/` (734,870 bytes). They are storage candidates **only if** fixtures, publication, analyses and reproducibility references have been audited. No historical measurements were deleted in this PR.

## Findings and order of operations

1. **Fixed now — dead test-catalog entry:** `ironmate.py tests list` advertised `node tests/slides_browser.cjs` even though the script no longer exists. Remove that phantom `node` entry completely; Python pytest already runs the real headless Node PPTX tests. Update its regression and the archived studio guide. No substitute implementation or compatibility alias.
2. **Next — vendor source consumers:** investigate `vendor/convert_img_fmt_to_webp(CUI).py`, `vendor/convert_img_fmt_to_webp(GUI).py`, `vendor/main.py` (HelpYouBuildServer), `vendor/oci-cost-analysis.py`, and `vendor/yourself.py`. Source searches found no direct production entry imports for these, but this **does not prove no indirect/dynamic consumers**. Before deletion, verify workflows, tests, scripts and vendor catalogs. If unused, retire paired LICENSE/lock records and the parent's `vendor-consumers.json` topology together with exact audit.
3. **Next — copied studio algorithms:** `ironlib/studio_model.cjs` is still used for native PPTX tests but embeds PSWB-derived pixel-grid, heatmap and deck logic. Compare the real exported PPTX byte/semantic contract with the owner PSWB APIs; centralize duplicated logic only after confirming parity. Do **not** simply remove the native Office writer.
4. **Next — archive evidence scope:** classify `docs/evidence/studio-quality*`, `studio-delivery/`, `image-studio/`, `survey-holdout/`, and `three-way/five-way-survey/` into referenced regression fixtures, immutable study data and unused former UI screenshots. Retire unused files and stale links after negative-reference tests, not by directory-name heuristics.
5. **Next — CI/packaging:** remove obsolete tests/workflows only when no unique verification is lost. Keep Marp real conversion, UNO, corrupt OOXML, XLSX and vendor-source identity checks. Consider moving the Python floor to 3.12 after updating lock/CI together. Keep `nano_apt` under CCCC ownership.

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
Once [Portfolio #362](https://github.com/myon-bioinformatics/myon-bioinformatics.github.io/issues/362)
has updated its pinned provider and verified publication, the stale
`IronmateTools` block and its unused export can be removed. The native
OOXML deck writer, scene validation, text layout, and rasterization needed
by Office export remain in Ironmate. Do not merge the removal before the
consumer pin and browser tests pass. No compatibility alias.

## 2026-12-04 — retire duplicate scene workspace history

The canonical owner is [PySaiyanWeBoo's pinned implementation](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/b4a6c4b25edfb3f6c28e02d3671abb60b33530c1/pysaiyanweboo.py): `StudioHistory`, `studio_workspace_text`, `studio_workspace_history`, and the generated browser `workspaceText` / `workspaceHistory`. Portfolio's workbench at the same pin does not consume Ironmate's scene-history exports. Remove the copied class, workspace codec and constants from the Office model; the deck writer and active browser image/raster functions remain intact. Regression: the removed exports are absent and `D.exportPptx` is present. No aliases, new dependencies or replacement history engine.

## 2026-12-04 — retire unconsumed environment diagnostics copy

The tracked `vendor/yourself.py` and its paired license had enrollment records but no identified Office runtime, workflow or test caller. The tool's canonical repository remains [yourself](https://github.com/myon-bioinformatics/yourself); other actual consumers are unaffected. Remove the two tracked files and lock entries (81,870 bytes), update the parent's consumer topology, and guard against accidental re-enrollment. The parent recommendation remains available for future substantive consumers; a recommendation alone is not adoption.

## 2026-12-04 — retire direct execution of Office implementation modules

The only Office command entry is `python -S ironmate.py <command>`. Six internal modules retained direct-file bootstraps and executable guards even after the root CLI consolidation. Remove those paths, report canonical subcommand names in help/errors, and test every public command through the root dispatcher. Internal Python APIs and all native Office processing remain in place. Historical evidence is unchanged.
