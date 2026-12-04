# PPTX attribute CLI — prototype contract (Issue #80)

Python >=3.11; runtime dependency: python-pptx. TOML is read with stdlib tomllib.

## Example

```toml
[[rules]]
operation = "replace_text"
old = "Draft"
new = "Final"
slide = 1

[[rules]]
operation = "text_color"
color = "#000000"
slide = 1
```

```sh
python ironmate.py replace input.pptx --rules rules.toml --dry-run
python ironmate.py replace input.pptx --rules rules.toml --output updated.pptx
```

Rules run in declaration order (sequential/cascading). A rule's optional `slide` is a 1-based slide number. No shape filter yet. Text replacement operates **within each run**, retaining run formatting; text spanning runs is not matched. Color updates require explicit RGB runs; theme and inherited colors fail explicitly. Slide backgrounds require explicit solid RGB fill, not inherited/theme fills. Shapes in groups, tables, notes, masters and relationships are not intentionally modified. No guarantee is made for unsupported constructs; test on disposable fixture files before production use.

Dry-run applies the same declaration-ordered rules to a private in-memory presentation, so later rules see earlier text and style edits. Its change count and per-rule slide/shape/paragraph/run locations match actual application of the same rules to the same source. Repeated style assignments can become no-ops; restoring a previous value counts as another edit. Dry-run never saves the presentation, changes the source file, creates an output file, or stages a temporary output, even when `--output` is supplied. A zero-match operation is reported as zero changes. The output must be a new path; existing files, symlinks (including dangling ones), and competing path creations are never overwritten or unlinked. The complete PPTX is first saved within a private temporary directory beside the destination; only after the save succeeds does an exclusive same-filesystem hard link publish it. The staging directory is cleaned on normal completion or exceptions, including partial writes. This deliberately fails closed on filesystems without hard-link support. Publication is atomic with respect to filename visibility; crash durability and preservation against modifications by unrelated processes after publication are not guaranteed. This prototype does not claim general document preservation for unsupported shapes and attributes.

### Existing text frames, shape tops and line-end arrows

Use a TOML rule file to address an exact, unique top-level shape name in a
1-based slide (display order). For example:

```toml
[[rules]]
operation = "text_frame_top"
slide = 1
shape_name = "Title"
expected = "ctr"  # optional old XML attribute; an absent value is ""

[[rules]]
operation = "shape_top"
slide = 1
shape_name = "Title"
reference_shape = "Subtitle"

[[rules]]
operation = "arrow_color"
slide = 1
shape_name = "Decision connector"
color = "#000000"

[[rules]]
operation = "arrowhead_type"
slide = 1
shape_name = "Decision connector"
end = "head"  # head or tail, as stored in DrawingML
type = "triangle"
```

Use the same `--dry-run` and `--output` commands above. `text_frame_top`
sets the text-frame anchor without moving its shape. `shape_top` sets only
the vertical position (explicit EMUs) of an unrotated native shape to that of
another unrotated shape. Connector edits apply to an existing native connector
with an explicit visible line end; the color operation requires explicit RGB.
The head operation accepts `triangle`, `stealth`, `diamond`, `oval`, or
`arrow` without adding or removing a marker. Endpoints, orientation, transform,
connections, line width, and stored marker width/length are not rewritten.

These rules can be combined with each other, but not with the older text-run
and background rules in one invocation. Missing or duplicate targets, a failed
old-value precondition, rotated or implicit alignment geometry, and non-native
arrows (e.g. grouped line/freeform or image) are rejected before publication.
Use an intermediate file if both rule families are needed. No-op native batches
leave the package bytes unchanged. Structural tests reopen the output and compare
all other ZIP members plus unrelated XML properties, not on-screen appearance.
No external viewer check is implied; authentic rendering evidence remains
unmeasured by these tests.

Keep the prototype in Ironmate until at least one independent consumer needs
the same narrow contract and can run the same fixtures without Ironmate-specific
adapters. Consider extraction only once the selector, preconditions, and output
contract are stable, with failure semantics and versioning documented; do not
extract only to duplicate the parser or writer.



## Visual regression verification (planned in this Draft PR)

Render **both** original and transformed PPTX using the same pinned LibreOffice version and fonts, convert resulting PDFs to per-slide PNGs, and produce a side-by-side contact sheet plus pixel-difference images and machine-readable manifest. LibreOffice and a PDF rasterizer are **optional verification dependencies**, not requirements for basic CLI transformation. Never download tools implicitly.

A future `--visual-check` CLI flag should trigger rendering, and `--visual-output DIR` should allow retaining artifacts. Verify slide counts, image dimensions and renderer exit status; missing renderer or render failure must not be reported as success. Keep conversion in a temporary working directory and do not overwrite source files.

Expected changes (text/color/shape) naturally generate visual differences: do not equate zero diff with success. Report changed pixel count and bounding boxes as diagnostic evidence, and distinguish expected target regions from unintended regions once target-region mapping is implemented. Pixel comparisons are renderer/font-sensitive and should not be treated as cross-platform bit-for-bit guarantees.

CI should test the renderer on synthetic PPTX fixtures and upload PNG/contact sheet/diff artifacts; structural checks (slide/shapes/relationships and unmodified contents) remain separate. Real or sensitive presentations must not be uploaded as CI artifacts. If a renderer is unavailable, explicitly mark visual verification as skipped/unverified, never passed.


## Round-trip and repair-oriented testing roadmap (Issue #80)

The intended pipeline is Markdown/Marp -> PPTX -> python-pptx edits -> PPTX/Open XML inspection -> rendered output -> JUnit XML. Markdown/Marp is a fixture generator, **not** a lossless reverse serializer for arbitrary PPTX. Separate invariants into: (1) exact source package preservation where required, (2) semantic content/geometry/style invariants, (3) rendered visual comparison with tolerances. For a round trip, compare a canonical semantic projection rather than expecting identical ZIP/XML bytes. Use explicit supported-feature manifests and report unsupported/lost features, never silently claim full reversibility.

The one-liner CLI remains the primary interface; all extra stages are optional adapters. Marp and browser tooling must not become unconditional runtime dependencies. Probe existing vendor/ assets first, then evaluate pinned tools only for uncovered needs.

TOML is optional for **reusable master policies** (target selectors, allowed changes, preconditions, invariants, renderer profile, comparison tolerances, expected changes, and validation matrices). Simple one-off commands should need no TOML. Store each test's intent and results as reproducible evidence, export pytest/JUnit XML, and preserve renderer logs and artifacts.

Future automated repair is a **separate, gated workflow**: failed test -> structured failure classification -> proposed patch on isolated branch -> repeat deterministic tests -> review. Never mutate the original input, rewrite expectations to force green, or merge an unreviewed patch. Include a bounded attempt count and rollback; distinguish product failures, missing environment dependencies, and flaky render differences.

Suggested incremental PR #83 checkpoints: A) validate current CLI and add one-liner regression tests; B) synthetic Markdown/Marp fixture with pinned environment; C) PPTX Open XML canonical structural checks and preservation manifest; D) optional render-and-diff evidence; E) reusable master-rule TOML and JUnit failure classification; F) proof-of-concept repair suggestion only, without autonomous merging.


## Minimal README fixture for first integration test

Start with a **synthetic** small README (title, two headings, body and MIT license label), not a real confidential document. Generate a PPTX with one mapped text shape per Markdown block; record a stable source-block identifier and heading level in a sidecar manifest. Apply an explicit RGB heading-color change via python-pptx, then inspect slide XML and relationships to verify the intended run properties changed and unrelated text/shape positions did not. Reopen the PPTX and emit pytest/JUnit XML; optionally render before/after for human inspection.

Test separately: visible text equality, heading-to-shape mapping, intended color mutation, unchanged body text, and XML preservation of unrelated elements. Use XML-aware comparison rather than raw XML string equality because serialization may reorder benign attributes. This is a constrained fixture round trip, not general PPTX-to-Markdown reversibility.

Do not require web-ui, browser-test-kit, Node or Marp for this initial test. Reuse their existing capabilities only if they demonstrably help a later optional visual/interaction lane. Keep the whole workflow accessible from a single CLI invocation.


## Agreed implementation order (2026-10-09)

Keep all prototype improvements in Draft PR #83, with small reviewed commits and clean documentation. First **prove PPTX-only** on a synthetic presentation: create with python-pptx, edit text and RGB attributes using the one-line CLI, reopen, inspect Open XML and produce pytest/JUnit evidence. Make the runtime and CI dependencies explicit. Do not block this first proof on Markdown, Marp, Node or browser rendering.

Next add optional rendering and before/after evidence; then a minimal README Markdown input and heading mapping; evaluate Marp only if it reduces effort or adds useful independent verification. It is acceptable to avoid hand-building complex PPTX: fixture generation is deliberately minimal. Maintain the same PR, preserve unrelated repository functionality, and document any unsupported features or skipped visual checks.


## Verified first-stage CI evidence

At commit `79e5fcdbfbb048120f94dc65ebacccb623e9a02e`, GitHub Actions run [37938817783](https://github.com/myon-bioinformatics/Ironmate/actions/runs/37938817783) completed successfully across resolve-vendor, locked baseline, test and failure-identity/collect. The default pytest job reported **51 passed**, including the CLI one-liner and deliberately failing child pytest/JUnit regression. The controlled failure artifact was uploaded. This confirms failure capture wiring, not a production renderer or Markdown/Marp integration.

Stage 2 is intentionally deferred until the PPTX-only structural preservation checks and CLI error cases are sufficiently covered. Keep this same Draft PR until review and tests are complete; do not infer visual fidelity from a green pytest run.


## Stage 2 implementation: minimal Markdown fixture

`tests/fixture_pptx.py` is a small **editable** Markdown→PPTX fixture generator, intentionally separate from the existing PPTX editing CLI. It accepts `# title`, `## heading` and plain single-line body text (at most eight nonempty blocks). It rejects unsupported heading levels, lists and other explicit constructs rather than pretending to be a full Markdown parser. Shape names include stable line-based IDs and roles, and the CLI prints a JSON mapping manifest.

```sh
python tests/fixture_pptx.py tests/fixtures/mini_readme.md -o sample.pptx
python ironmate.py replace sample.pptx --text-color '#2244AA' -o colored.pptx
```

The new integration test generates a fixture, checks Markdown→shape text/role mapping, applies a color change, reopens the PPTX, checks text and RGB values, compares unrelated ZIP package members and inspects slide XML. Tests produce JUnit through the existing CI pytest command.

**Marp remains optional and not yet integrated.** Its standard PPTX export can flatten slides, making run-level python-pptx editing unsuitable. Evaluate a pinned Marp/Node toolchain and editable export only after this independent editable-PPTX path is green. No visual rendering fidelity is claimed by the XML tests.


## Stage 2 gate and later Marp sequencing (confirmed)

At head `eac914f56ded500b574c4195e1523ba358296e62`, [CI run 37939923108](https://github.com/myon-bioinformatics/Ironmate/actions/runs/37939923108) finished green: 61 pytest passed; resolve-vendor, locked baseline, test, and failure-identity/collect succeeded. This validates the **minimal direct Markdown→editable PPTX→attribute edit→XML** integration, not Marp conversion or visual fidelity.

**Do not combine the next steps prematurely.** First finish/review the regular Stage 2 direct path and its tests. Next conduct an **independent Marp conversion proof** (Markdown→Marp→PPTX), recording tool versions, runtime/browser/LibreOffice dependencies, whether PPTX text remains editable, and rendering limitations. Only **after** that proof succeeds, add an optional end-to-end one-liner orchestrating Markdown generation → Marp → PPTX → XML/structural verification. Keep Marp optional and preserve the original direct fixture path as a regression baseline. Continue in Draft PR #83 without merging until explicitly approved.


## Test-only fixture boundary

The ad-hoc Markdown→PPTX generator has been removed from the repository root and retained **only** as `tests/fixture_pptx.py` for deterministic regression fixtures. It is not a supported production conversion CLI. Future Markdown input should use existing `vendor/markdown.py` where its API fits, or a separately validated optional Marp adapter. The production entry point remains `ironmate.py replace` (`ironlib/pptx_replace.py`); do not restore a parallel `markdown_pptx.py` runtime without a concrete need.


## Independent Marp conversion proof (optional, before orchestration)

The simple Markdown fixture `tests/fixtures/mini_readme.md` is the first Marp input. `ironlib/pptx_pipeline.py` (`ironmate.py pipeline`) calls an **already installed** Marp CLI and validates that the produced PPTX can be reopened; it does not install Node, npm or a browser automatically.

```sh
marp --version
python ironmate.py pipeline tests/fixtures/mini_readme.md -o marp-sample.pptx
```

Run the gated real conversion test only in an explicitly provisioned environment:

```sh
IRONMATE_RUN_MARP_INTEGRATION=1 uv run pytest -q tests/test_marp_pptx.py
```

The UNO readback smoke check (`tests/test_uno_roundtrip.py`) needs `soffice` plus `python3-uno`. It has LibreOffice open a freshly generated fixture deck through UNO and compares the page count, exact shape-label multiplicity (including unexpected or unlabelled shapes), and the five box origins with what the fixture placed. It does not edit a deck or save/reopen it through LibreOffice, and does not check rendering fidelity.

The real check is skipped by default pytest. The existing Marp CI job automatically installs the test-only packages and enables this check on the workflow's path-filtered pull requests and pushes to `main`; it is not a manually gated CI job. To opt in locally in an already provisioned environment:

```sh
IRONMATE_RUN_UNO_INTEGRATION=1 uv run pytest -q tests/test_uno_roundtrip.py   # the client runs in /usr/bin/python3 (apt's python3-uno)
```

The original Ubuntu 24.04 estimate was about 70 MB to download and 200 MB installed. In [PR #175's Ubuntu 26.04 CI run](https://github.com/myon-bioinformatics/Ironmate/actions/runs/41182329884/job/124482093875), apt fetched 92.6 MB for 53 newly installed packages and forecast 307 MB additional disk usage (LibreOffice 26.2.6.3). The latter is apt's estimate, not a measured filesystem footprint or a portable dependency budget; preinstalled packages and runner versions affect it. These figures exclude the separate existing CJK-font installation. LibreOffice remains outside the production dependency set.

`tests/test_ooxml.py` checks duplicate, extra, missing and unlabelled shape rejection with fake data and a fake UNO client; it runs without LibreOffice.

This first proof checks actual output existence and PPTX readability, **not** that the output has editable text or that it is visually faithful. Standard Marp PPTX export can rasterize slide content; that must be measured before using python-pptx to edit generated text. Do not build the unified Markdown→Marp→PPTX→XML one-liner until this independent integration is green and the editability limitations are understood. The production PPTX editing CLI stays independent.


## Web-first validation boundary (user decision)

For this prototype, **do not introduce LibreOffice** into the product or the default test run, and do not require compatibility or visual equivalence with desktop PowerPoint. Test lane only (user decision, 2026-10-31): the CI Marp integration job may apt-install the minimal LibreOffice set (`python3-uno`, `libreoffice-impress`, `--no-install-recommends`) for one UNO check; production never installs it. Prioritize Open XML structural correctness and browser-accessible inspection. Record separately whether the browser displays (a) Marp-generated HTML or (b) the actual generated/edited PPTX through a real PPTX-capable web viewer. HTML screenshots alone do **not** prove that the PPTX was opened in the browser. If a PPTX web viewer is unavailable, report that lane as unverified rather than substituting a claim about desktop compatibility.

Use existing browser-test-kit/web-ui/Playwright/Stagehand facilities where they actually apply, without introducing redundant browser automation. App-versus-web differences are explicitly out of scope for this phase and can be investigated as separate follow-ups if concrete issues arise. Keep the Markdown→Marp→PPTX→Open XML and JUnit validation work in the same Draft PR.


## TOML as a tri-state editability master (prototype)

Use TOML for an auditable **capability/pattern registry**, not as a substitute for the Open XML DOM or test results. Classify operations and detected conditions as `editable`, `unsupported`, or `unknown`. Default to `unknown`; only `editable` entries backed by executable test evidence may be offered for automated mutation. Unsupported entries should explain why and may name a safe alternative (e.g., regenerate a rasterized Marp slide from Markdown rather than changing nonexistent text runs). Unknown cases must never silently be treated as editable.

The initial registry is `tests/fixtures/openxml/editability_patterns.toml` with contract tests. It is **descriptive test data only**, not yet wired into `ironlib/pptx_replace.py`. Future work: produce stable Open XML feature observations; map observations to rules, validate coverage/precedence and evidence against JUnit; store representative successful, unsupported and unknown fixtures; and make the CLI emit explicit decisions before writing. Avoid claiming all image-based or theme-based cases have been exhaustively measured.


## Format-neutral observations and optional rule storage

Do not require TOML as the canonical source of truth. Preserve actual PPTX package/Open XML bytes and, where a real web viewer is available, raw DOM/HTML/CSS snapshots as distinct reproducible evidence. DOM generated by a viewer is not automatically equivalent to PPTX source XML. Record tool versions, origin, hashes, extraction method, and supported mapping claims; redact sensitive content before publishing CI artifacts.

Keep three separable layers: (1) observed source data (XML/HTML/CSS/JSON and binary package), (2) feature/selector/editability decisions (editable, unsupported, unknown; fail closed), and (3) execution/JUnit/visual evidence. TOML may remain a convenient *candidate* for human-authored rules, but choose the serialization based on what can be validated and reused; do not force DOM or XML into TOML. Compare markup languages through a small common vocabulary (element, attribute, text, selector, parent/child, reference), while retaining format-specific semantics.

If a browser-test-kit or web-ui capture facility can extract the actual viewer DOM and styles, reuse it rather than building a parallel browser automation stack. First verify a real PPTX-capable web viewer opened the output; Marp HTML preview is a different validation lane. Store success, unsupported and unknown patterns with provenance and explicit evidence links, and promote observations into rules only after tests support the inference.


## Cross-repository failure evidence and source validation

The canonical CI already compiles every tracked Python file **before** pytest collection (`git ls-files '*.py' -z | xargs -0 python -m py_compile`), including when pytest could not collect a syntactically broken test. Reuse this existing preflight and the pinned xprobe/JUnit failure-identity collector instead of keeping a second Ironmate-specific recursive tokenizer scanner. The standalone `tests/test_python_source_escaping.py` prototype was removed as redundant; its prior success does not replace the pre-collection compiler check.

When an escape/newline/regex failure occurs, first search related test fixtures and failure evidence across markdown, xprobe, ascii_artist, cli_args and other consumer repos, then add only a minimal domain-specific regression to Ironmate. Preserve normal Python string-literal escape sequences; do not blanket-replace `\\n` in source files. CI results and PR review history should be used as evidence before proposing shared fixes in the parent tooling.


## Batch style edits: color, font size, bold

The prototype now accepts ordered `text_color`, `font_size` (1–400 points), and `bold` (boolean) operations, including through the inline CLI:

```sh
python ironmate.py replace input.pptx --text-color '#112233' --font-size 24 --bold false -o output.pptx
```

These operations target explicit text runs. The Open XML regression checks `a:rPr/@sz` in hundredths of a point, `a:rPr/@b` as 0/1, and `a:srgbClr/@val` for RGB. **Do not** blindly replace XML text across a PPTX ZIP: theme inheritance, shared style references, relationships, run boundaries, and unsupported constructs can change semantics. Use python-pptx for the supported operations and Open XML as independently checked evidence. Consider targeted XML mutation only when a verified capability rule proves it safe; preserve unrelated package members and reject unknown cases.

The raw Marp Open XML evidence is stored in a separate CI artifact from JUnit, so the canonical failure-identity collector receives only expected JUnit XML paths.


## Attribute update versus insertion (decision)

Prefer python-pptx for operations it supports, including adding explicit run attributes that were previously absent. Treat missing attributes separately from unsupported features: missing values may be inherited from themes, masters or styles. Test absent→explicit, explicit→changed and explicit→removed cases on disposable fixtures, comparing semantic output and package structure.

For operations unsupported by python-pptx, prototype a **narrow, schema-aware Open XML mutation** on an isolated fixture; verify namespaces, element ordering, relationships, serialization, package integrity, re-opening and any available web rendering. Never assume successful ZIP/XML parsing proves visual correctness. Promote an XML strategy into the editability registry only after deterministic success and failure tests; otherwise mark it unknown or unsupported. Keep the original input unchanged and avoid general regex replacement across XML.


## Attribute matrix experiments

`tests/test_ooxml.py` exercises absent→explicit bold and font-size attributes, inherited text-color rejection, ordered style updates and dry-run parity. It also performs a **test-only** Open XML insertion of an explicit `a:solidFill/a:srgbClr` under `a:rPr`, reconstructs the PPTX package, reopens it with python-pptx, and checks unrelated ZIP members are unchanged. This is deliberately not a general XML rewrite engine. Expand with theme colors, font family, paragraph alignment, shape fills and malformed packages only after each operation has a distinct observable contract. Record successes and failures as JUnit evidence, with unknown cases remaining fail-closed.


## Pragmatic business/scientific slide editing scope

Prioritize a small, repeatable set of operations over full PowerPoint automation: globally consistent readable font (candidate Meiryo; configurable), black text as a **requested preset** rather than an unconditional mutation, bold headings, targeted title sizing, simple text-box creation/repositioning and basic shapes. Role-specific font *families* are low priority. Preserve existing slides and allow repeated user edits followed by additional CLI operations.

For diagram connectors, prefer a background straight line plus separate arrowhead shapes and foreground text boxes over elaborate auto-routing. The line should be placed behind foreground objects; explicit shape order and idempotency need tests. This deliberately does not promise automatic reconnection when boxes move. Prefer a narrow stable shape vocabulary and explicit opt-in operations. Do not silently add arrows, alter inherited fonts or recolor existing artwork merely because a preset exists.

Stage work: verify existing text/font/color changes and XML evidence first; add safe text-box insertion and geometry tests; then minimal line/arrowhead layers; finally expose optional one-liner presets. Any web/Marp visual check remains distinct from actual PPTX editability and no LibreOffice dependency is introduced.


## Simple repeated box connections

Use full-span straight lines behind boxes and place independent filled arrowhead shapes at the center of each **visible gap**, not at the center of the entire line. For horizontal neighbors, the line spans the left edge of A to the right edge of B and the head is centered between A's right edge and B's left edge. For vertical neighbors, span the outer top/bottom edges and place the head in the vertical gap, rotated/oriented toward the destination. Repeated neighbors use the same mechanical rule. Default to a filled triangle; optionally evaluate angular chevrons. These are static shapes, not auto-routing connectors; no movement-following guarantee.

Initial multi-box and vertical geometry tests are in `tests/test_ooxml.py`. Verify layering separately before exposing this in the production CLI; if existing shapes already occupy the slide, simply adding a line after them does not put it behind them.


## Diagonal links: explicit edge anchors

Prototype diagonal links by selecting the midpoint of a source edge and destination edge, each one of `left/right/top/bottom`. Use a single straight line between anchors and a separate triangle centered on the segment. Rotation is calculated with `atan2(dy, dx)` and should be validated visually before any production claim. This avoids routing heuristics, handles C.left→A.bottom, C.top→A.bottom and C.bottom→A.bottom uniformly, and retains a simple static shape model. The initial regression is test-only; verify actual rendering and arrowhead orientation before adding a CLI option.


## Directed edge-pair geometry and arrowhead calibration

Source and destination each independently select one of `left/right/top/bottom`; test all 16 combinations in both directions (32 directed cases). The arrowhead is centered on the line segment between edge midpoints, with the tip facing the destination. For the conceptual triangle, derive its tip and two base vertices from a normalized direction vector and perpendicular vector; verify equal base distances and forward-facing tip. Reject coincident anchors explicitly.

`tests/test_ooxml.py` implements mathematical geometry checks only. PowerPoint shape presets may have different native orientations and rotation conventions; do not assume `head.rotation = atan2(...)` produces a visually aligned arrowhead until the rendered PPTX is checked. Future CLI adoption also requires line layering, shape insertion and visible-gap checks. No pathfinding or automatic box movement tracking is promised.


## Mermaid / Marp / PPTX responsibility boundary

Reuse `vendor/markdown.py` for safe Mermaid fence generation and extraction; its helpers treat Mermaid source as opaque and do not parse or render diagrams. Do not introduce a second Mermaid syntax dialect for the slide CLI. Use ordinary Mermaid flowchart source for portable diagram *presentation* when the installed Marp engine supports it; Marp Core's Mermaid rendering requires a plugin/dependency and must be tested with the actual pinned engine rather than assumed enabled.

A standard Marp PPTX can rasterize the diagram, so editable native PPTX boxes and connectors remain a **separate, opt-in reconstruction path** using python-pptx. Mermaid arrows do not encode the four-edge anchor choice or the independent arrowhead geometry contract; those remain PPTX-specific parameters, not a modification to the Mermaid grammar. Verify a representative Markdown→Marp render separately from a native editable PPTX geometry fixture, and do not claim one is a lossless round trip of the other.


## Mermaid source preservation and optional Markdown utilities

Treat original Markdown and fenced Mermaid source as the canonical regeneration inputs. Do **not** claim that a rendered PPTX can be parsed back into equivalent Mermaid. For simple diagrams, pass source through to an explicitly verified Marp Mermaid rendering lane without adding a mandatory Markdown parser. Use `vendor/markdown.py` only for optional fence extraction, formatting and source-preservation checks; do not impose its helpers on the basic conversion path.

Keep source hashes and a mapping to generated PPTX artifacts. Native PPTX edge anchors and arrowhead geometry remain an Ironmate/python-pptx concern and should not be encoded as proprietary Mermaid syntax. Add the final one-liner only after a real Markdown+Mermaid→Marp→PPTX proof succeeds; if Mermaid rendering is not enabled by the pinned Marp toolchain, report unsupported instead of silently emitting a non-rendered code block.


## AI-friendly Markdown input modes

The unified `ironlib/pptx_pipeline.py` CLI (`ironmate.py pipeline`) accepts a file path, `--text` for short inline Markdown, or `-` for UTF-8 standard input. These converge on the same pinned Marp conversion function, using a temporary `.md` file for inline/stdin inputs. No separate Markdown parser or permanent input file is required. Empty inline/stdin content fails explicitly. Examples:

```sh
python ironmate.py pipeline slides.md -o slides.pptx
python ironmate.py pipeline --text '# Title' -o slides.pptx
printf '# Title\n' | python ironmate.py pipeline - -o slides.pptx
```

Shell quoting is the caller's responsibility; prefer stdin/heredoc for multiline content and code fences. The generated PPTX remains a distinct output and the conversion still requires an installed Marp CLI. This is **not yet** the complete Markdown→Marp→PPTX→XML one-line verification orchestrator.


## Single-command pipeline and editability observation

`ironlib/pptx_pipeline.py` (`ironmate.py pipeline`) now accepts Markdown file, `--text`, or `-` stdin, invokes the optional pinned Marp converter, then reads the produced PPTX and emits a JSON Open XML editability observation. Example: `python ironmate.py pipeline --text '# Hello' -o hello.pptx`. This is a **conversion + inspection** one-command workflow, not yet automatic style editing. `ironlib/pptx_inspect.py` (`ironmate.py inspect`) classifies native text-only slides as `editable`, image-only/no-native-text slides as `unsupported` for direct text-run editing, and mixed native text plus pictures as `unknown` at slide level. It does not certify web rendering or all content on a slide.

Mermaid source is passed through unchanged and is covered by a source-preservation test; actual Mermaid diagram rendering by the pinned Marp CLI remains a separate integration gate, not yet proven. Retain the original source for regeneration rather than claiming PPTX→Mermaid reversibility.


## Real Mermaid rendering evidence gate

The pinned Marp CLI 4.2.3 may render `mermaid` fences as source code, not diagrams. The opt-in CI integration now produces a minimal flowchart in Markdown, exports HTML and PPTX, records whether a diagram was actually detected, and runs `ironlib/pptx_inspect.py` on the PPTX. Its observation is saved as `marp-mermaid-observation.json`; a successful conversion **does not** count as successful Mermaid rendering. Mermaid rendering support may require a separately pinned Marp Core v5 plugin (`beautiful-mermaid`) or a pre-rendered SVG, both of which remain follow-ups rather than implicit dependencies. Inspect the generated HTML visually before promoting a `rendered` claim; SVG presence alone is a provisional signal. No LibreOffice is used.


## SVG-first Mermaid and updated dependencies (October 2026)

Two deliberate diagram lanes: (1) fenced Mermaid source is preserved and **optionally** pre-rendered to SVG using pinned `@mermaid-js/mermaid-cli@12.0.0`, then referenced as a local image for Marp `@marp-team/marp-cli@4.5.1`; (2) simple editable boxes/lines/arrowheads are native `python-pptx` objects, with Open XML verification. The verified current `python-pptx` release is `1.0.2` (no newer PyPI release found). Do not promise editability of SVG graphics inside a normal Marp PPTX.

Opt in using `python ironmate.py pipeline --text '# Diagram ...' --mmdc node_modules/.bin/mmdc -o output.pptx` or pass a file/stdin. The `--mmdc` mode temporarily writes `.mmd` and `.svg` files, retains the original Markdown in memory, and enables Marp `--allow-local-files` solely for this explicitly requested path. **Security:** `--allow-local-files` grants the renderer access to other local paths referenced by Markdown; only use this mode with trusted source. Normal Marp conversion leaves it disabled. The real integration test uses a fixed, trusted diagram and no LibreOffice.

The initial supported fence is a plain triple-backtick `mermaid` block. More elaborate Markdown fence variants are intentionally not silently rewritten. Prefer narrow documented support over a new full Markdown parser; `vendor/markdown.py` remains an optional source-extraction helper. Upgrade dependency versions only after pinned integration tests pass, and inspect npm's transitive dependencies/security audit separately. The CI lane installs these CLIs from `scripts/marp-tools/package-lock.json` (`npm ci --prefix scripts/marp-tools --ignore-scripts`), so the transitive versions are fixed there too.


## SVG UML and Open XML edit experiment

The SVG preprocessing lane also accepts **Mermaid `classDiagram`** as a narrow UML-class-diagram case: the same fenced `mermaid` source goes to Mermaid CLI, SVG, Marp and PPTX. This is not PlantUML syntax support; do not treat `plantuml` fenced blocks as implemented. The integration test checks both `flowchart` and `classDiagram` through real SVG→PPTX conversion. A separate test-only `ironlib/pptx_xml.py` (`set_slide_name` / `set_run_style`) updates `p:cSld/@name` in a **new** PPTX package, checks package-member preservation and reopens it with python-pptx. This demonstrates limited Open XML metadata editing, **not** editable SVG internals or general-purpose style mutation. Expand only after CI and visual evidence confirm behavior.


## Visual preview verification (without LibreOffice)

The opt-in integration renders both a Mermaid flowchart and Mermaid `classDiagram` (UML) as SVG and then asks Marp/Chromium to export **PNG previews**. The test validates the PNG signature and dimensions, saves the PNG plus SVG/PNG SHA-256 metadata to `build/test-results/marp-visual/`, and publishes them in CI artifacts. This is an image of the **same prepared Markdown rendered by Marp**, not a screenshot of the final PPTX in PowerPoint. A successful PNG export is not proof that the PPTX displays identically or that every label is legible: review the PNGs visually and compare against PPTX Open XML evidence. PowerPoint desktop fidelity remains outside scope.


## Direct Markdown input and theme recolor matrix

An opt-in real integration test passes multiline Markdown **directly** to `ironlib.pptx_pipeline.run(text=...)`, pre-renders either a Mermaid flowchart or a UML `classDiagram` to SVG, then generates PPTX and Marp/Chromium PNG previews for light (white background/black text) and dark (navy background/white text) variants. It preserves per-variant PNG evidence and media hashes and requires the two rendered PNGs to differ. This validates regeneration after Markdown style changes, **not** in-place recoloring of SVG internals or PowerPoint Web display equivalence. Native editable run/shape recoloring remains a separate python-pptx/Open XML test lane.


## PowerPoint Web before/after review boundary

CI now creates `build/test-results/pptx-web-review/native-before.pptx`, `native-after.pptx`, and `review-manifest.json`. The fixture constructs two native slides, updates native text and shape attributes, and reverses the display order. It checks that only `ppt/presentation.xml` and `ppt/slides/slide1.xml` differ, and that Ironmate reopens both files in the expected display order. The manifest records the before/after order, unchanged member count, and original/final SHA-256. It also records the existing `diff_xml` output for the two successive edits of the stored `slide1.xml` part and a separate presentation-order diff, including exact receipt SHA-256 and the contiguous before/after part hashes. These JSON receipts are written alongside the existing native review fixtures and can feed OnTautoLogy's [observation graph adapter](https://github.com/myon-bioinformatics/OnTautoLogy/pull/112); history graph assembly does not belong in Ironmate. These are downloadable inputs for a **separate authenticated PowerPoint Web rendering check**, not proof that Web PowerPoint opened or displayed them. To complete visual acceptance, open both in PowerPoint Web, compare the target rectangle's fill, border, position, size, and white 22pt bold text, and retain screenshots plus observed outcome. Marp PNG previews cannot substitute for this step; no LibreOffice is required.


The existing `failure-identity` reusable collector also declares these exact review JSON
members plus the existing Marp observations for optional TalkCompress transport. The
raw PPTX, XML, JUnit and review JSON remain authoritative. A packet is emitted only
when exact restoration and the existing size/savings criteria succeed. No extra
workflow or independent compression implementation is needed.

## Multi-slide Open XML experiment

All native edit entry points (`set_slide_name`, `set_run_style`, `edit_shape`,
`edit_shape_fills`) resolve the 1-based **display order** through the existing
validated relationship mapping, not the numeric suffix of a stored ZIP part.
They use the common native XML parser/serializer and one shape-property updater;
namespace declarations, comments and processing instructions survive. For a
no-op shape fill batch, no XML part is changed and the receipt lists no changes.

`ironlib/pptx_xml.py` (`edit_shape_fills`) applies a list of `{slide, shape_name, fill_rgb}` rules to native shape fills in a new PPTX. `slide` is the 1-based **presentation order**, resolved from the stored `ppt/presentation.xml` slide order (`r:id`) and `ppt/_rels/presentation.xml.rels` relationship targets. `python-pptx` may normalize its in-memory `partname` values, so those must not be used as raw ZIP member locators. The package contains one slide XML part per slide, plus presentation order/relationships, layouts, masters and media. Reordering may change presentation relationships without renaming slide XML members. The test suite covers a 3-slide deck, targeted second-slide edits, a batch covering all slides, reordered slides, unchanged unrelated ZIP members and fail-closed invalid batches. This is deliberately a narrow RGB-fill prototype: it does not yet apply every font/shape property in one batch or claim Web PowerPoint fidelity.


## Open XML module consolidation

The former `pptx_xml_probe.py`, `pptx_xml_shapes.py` and `pptx_xml_batch.py` modules are now combined in `ironlib/pptx_xml.py`. Public prototype functions and test behavior are retained; the import sites have been updated. Marp, Mermaid and the user-facing PPTX CLI remain separate responsibilities. This refactor reduces the number of production modules without intentionally changing transformation behavior.


## Fixture ownership cleanup

The web-review PPTX fixture generator now lives alongside its regression test in `tests/test_pptx_web_review_fixture.py`; the standalone root `pptx_web_review_fixture.py` was removed. CI still generates before/after artifacts by invoking the test-owned helper. The standalone `marp_pptx.py` entry point has now been retired. `ironlib/pptx_pipeline.py` owns Markdown input, Marp conversion and PPTX inspection using `vendor/cli_args.py` for argument definitions; `ironlib/mermaid_svg.py` remains an optional SVG preprocessing helper. The former CLI is deliberately not supported as a compatibility alias.


## Parent vendor catalog inventory (pending enrollment)

Ironmate now tracks a copy of the parent's 30-entry `vendor-catalog/1` recommendations in `vendor-catalog.json`, including upstream tools marked `default_enrollment: skipped`. This is **discovery inventory only**, not a materialized vendor lock. `vendor.lock.json` remains the authority for checked-in bytes and is deliberately unchanged until each source path, license, full commit, Git blob and SHA-256 have been verified and enrolled using the canonical `vendor_sync.py enroll` workflow. Do not import or execute skipped catalog tools merely because they appear in the inventory. Since the catalog enrollment, all 53 selected source/LICENSE artifacts (including `vendor/cli_args.py`) are checked into `vendor.lock.json` and verified by the canonical tooling. The parent-owned `vendor-consumers.json` was updated separately and merged in parent PR #66.


## Current package

Native shapes are no longer created with python-pptx. A new package is a PptxGenJS 4.0.1 shell; slide contents are the reversible JSON ↔ OOXML mapping in [pptx-ooxml-mapping.md](pptx-ooxml-mapping.md). Edits to an existing deck copy every untouched ZIP member and change only the slide XML that the edit names. `python-pptx` is not a runtime or test dependency. Earlier sections, including the PR #85 CLI notes, record the contract as it stood then. Where they name python-pptx as the shape writer, this section and the mapping doc replace that part.

## Current Markdown/Marp CLI (PR #85)

`ironlib/pptx_pipeline.py` (`ironmate.py pipeline`) is the supported Markdown-to-PPTX command. The legacy `marp_pptx.py` standalone CLI is removed; callers should migrate to the unified command instead of expecting an alias. `vendor.cli_args.Argument` and `make_parser` define its arguments. The generated PPTX is inspected and the JSON result contains both `conversion` and `inspection` fields. An installed pinned Marp CLI is required for conversion; optional Mermaid pre-rendering additionally needs `mmdc` and allows local files for trusted input only.

```sh
python ironmate.py pipeline slides.md -o slides.pptx
python ironmate.py pipeline --text '# Title' -o slides.pptx
printf '# Title\n' | python ironmate.py pipeline - -o slides.pptx
python ironmate.py pipeline diagrams.md --mmdc node_modules/.bin/mmdc -o diagrams.pptx
```

Input modes and actual Marp conversion are covered by tests. `ironmate.py replace` (`ironlib/pptx_replace.py`) remains an independent CLI for editing existing PPTX documents. Historical prototype milestones above describe their state at the time and should not override this current CLI contract.


# Markdown / CSV tables and simple PPTX diagrams (#80)

Creation follows **Markdown → Marp → Ironmate OOXML shapes → PPTX inspection**. The shape XML is the mapping in [pptx-ooxml-mapping.md](pptx-ooxml-mapping.md), not python-pptx. Arrows are a line plus a triangle.
`ironlib/pptx_pipeline.py` owns conversion and native editing in one file. No separate
enrichment runtime module or added dependency. Use the existing vendored
`markdown.py` table parser rather than implementing another Markdown parser.

## Direct input: no TOML required

```sh
python ironmate.py pipeline slides.md --table comparison.csv -o result.pptx
python ironmate.py pipeline slides.md --table comparison.md -o result.pptx
python ironmate.py pipeline slides.md --table comparison.md --table-pattern cards --table-columns 3 -o result.pptx
python ironmate.py pipeline slides.md --table comparison.csv --table-pattern flow -o result.pptx
```

`slides.md` defines the Marp base slides, including free space for the objects.
`--table` is the data source. Defaults: native table on slide 1, region
`0.5 1.2 9 4` inches. Set `--table-slide N` and `--table-region X Y WIDTH HEIGHT`
for placement. CSV is UTF-8 (BOM accepted), with a header and rectangular body
rows; standard quoting is supported. Markdown uses the **first live GFM table**
via `vendor.markdown.markdown_table_to_rows`: fenced examples are skipped,
escaped pipes are unescaped, short rows padded and excess cells truncated by
that existing helper. Other tables are ignored. Inline Markdown formatting stays
literal text; this adapter does not render cell markup into rich text.

| Pattern | Data mapping | Native output |
| --- | --- | --- |
| table | Header + body rows unchanged | Editable PowerPoint table |
| cards | First column = title, remaining columns = header: value lines | Boxes, top bars, bold titles, body text |
| regions | Same mapping | Rounded areas with header badges |
| flow | Same mapping, source row order | Boxes and simple straight lines with triangular arrowheads |

There is no scoring, ranking, or automatic semantic evaluation. Cards optionally
wrap with `--table-columns`. Flows stay one row. Text uses Meiryo; body text is
black, headings bold. Defaults are white, black and neutral grays. Table headers
are dark gray (#222222) with white text; body fills alternate white/light gray
(#F2F2F2); borders are 0.5-point gray (#B3B3B3). Region header badges are white
text on black. Agenda work is deferred.

## Optional TOML configuration

Use `--enrich patterns.toml` for several patterns or explicit color
changes instead of `--table`. TOML is a convenience, not the primary input.
Both options together are rejected. The configuration example below requires four existing Marp
slides and uses synthetic `comparison.csv`. CSV references in TOML resolve
relative to its directory.

Each pattern requires `pattern`, 1-based `slide`, `x`, `y`, `width`, `height`.
Optional `gap` defaults to 0.2 inches, `font_size` to 14 points, and `accent` to
black. Native tables accept `rows` or `csv` (not both). Optional `header_fill`,
`header_text`, `row_fills` and `border_color` change colors; otherwise the
monochrome defaults apply. Non-table patterns accept `items` with `title` and
`body`. The Python API `ironlib.pptx_pipeline.enrich()` supports already existing PPTX;
`table_pattern()` adapts CSV/Markdown data for that API.

## Preservation and validation

Dry-run is available through `enrich(..., dry_run=True)` for existing PPTX.
Coordinates are finite nonnegative inches, dimensions positive, fonts 6–72
points. Shapes must fit the slide; cells must be at least 0.7 inches in each
dimension. IDs and counts are reported. Existing shapes remain unchanged with
new objects appended above them. Every non-target ZIP member, relationship,
media and note is copied unchanged. Input and existing output are never
 overwritten. The Marp intermediate remains private; failed edits do not publish
a final output. The result is reopened before atomic publication.

The caller chooses free regions. Overlap and text overflow are not automatically
measured. Arrows are not attached to boxes, so later box moves do not reroute them.
Branch/merge lines, return arrows, legends and automatic page numbers remain
future work. Rasterized Marp background text is not made editable by adding
native objects. Reference photos and their work content are not committed.

Integration tests stub the Marp boundary and run real native editing/inspection.
Actual Marp rendering and final PowerPoint Web display remain unverified.

```sh
uv run pytest -q tests/test_pptx_pipeline.py tests/test_ooxml.py
```

Existing-shape spacing from merged PR #97 is available through `ironmate.py layout` (`ironlib/pptx_layout.py`),
documented below. Enrichment and spacing remain separate explicit operations;
moving one box does not move its separate title/body objects or reroute arrows.

### Optional configuration example

```toml
# Existing four-slide deck; choose free regions. Agenda is deferred.
[[patterns]]
pattern = "cards"
slide = 1
x = 0.5
y = 1.2
width = 9.0
height = 4.0
columns = 3
[[patterns.items]]
title = "Observation"
body = "Record the current state."
[[patterns.items]]
title = "Comparison"
body = "Use consistent conditions."
[[patterns.items]]
title = "Decision"
body = "Describe the evidence."

[[patterns]]
pattern = "regions"
slide = 2
x = 0.5
y = 1.2
width = 9.0
height = 4.0
accent = "#000000"
[[patterns.items]]
title = "Input"
body = "Collect data."
[[patterns.items]]
title = "Process"
body = "Transform data."
[[patterns.items]]
title = "Output"
body = "Present results."

[[patterns]]
pattern = "flow"
slide = 3
x = 0.5
y = 1.2
width = 9.0
height = 3.0
gap = 0.4
[[patterns.items]]
title = "Receive"
body = "Validate input."
[[patterns.items]]
title = "Transform"
body = "Apply explicit rules."
[[patterns.items]]
title = "Check"
body = "Verify the output."
[[patterns.items]]
title = "Publish"
body = "Save a new file."

[[patterns]]
pattern = "table"
slide = 4
x = 0.5
y = 1.2
width = 9.0
height = 3.0
csv = "comparison.csv"
# Monochrome defaults apply without color options.
# Optional overrides:
# header_fill = "#222222"
# header_text = "#FFFFFF"
# row_fills = ["#FFFFFF", "#F2F2F2"]
# border_color = "#B3B3B3"
```

CSV data for the example:

```csv
Criterion,Option A,Option B
Input,Text,Image
Output,Report,Grid
```


## Object spacing and simple layout patterns (#80)

`ironlib/pptx_layout.py` (`ironmate.py layout`) reproduces **row**, **column**, and **grid** arrangements
using existing editable native shapes. No new dependency is required: lxml is
already a python-pptx dependency. This is a geometry prototype, not screenshot
recognition or automatic visual enrichment. It does not copy reference text.

```toml
[[rules]]
pattern = "grid" # row / column / grid
slide = 1
shape_ids = [2, 3, 4, 5] # Open XML cNvPr IDs, NOT collection indexes
columns = 2 # required only for grid
x = 1.0 # inches, top-left anchor
 y = 1.0
gap_x = 0.2
gap_y = 0.3
```

```sh
python ironmate.py layout input.pptx --rules layout.toml --dry-run
python ironmate.py layout input.pptx --rules layout.toml --output arranged.pptx
```

Selection order determines placement. Cells use the maximum selected width and
height; gaps measure the space between cells (unequal shapes can therefore have
larger visible gaps). Row uses one row, column one column, grid fills rows first.
All coordinates/gaps must be finite nonnegative inches, at most 100; every
resulting shape must fit the slide. Rules are sequential; dry-run uses the same
intermediate geometry and returns before/after EMU coordinates and change count.

Only top-level, unrotated, unflipped `p:sp` objects with explicit geometry are
supported. Groups, pictures, tables, connectors and shapes attached to connectors
are rejected when selected. Shape IDs must exist and be unique. This avoids
silently breaking connected diagrams; automatic arrow routing remains future work.
Sizes, text, style and IDs stay unchanged. Only selected slide XML is reserialized;
all other ZIP member bytes (including relationships) are copied unchanged. Input
and existing output paths are never overwritten. Output is reopened before atomic
publication. Tests: `uv run pytest -q tests/test_ooxml.py`.

Reference-derived structural targets are cards in rows, vertical agenda rows,
columns with headings and box/arrow flows. This first step implements spacing of
existing boxes. Pattern generation, arrow routing, text fitting, and final
PowerPoint Web visual acceptance remain separate work; XML tests do not establish
pixel equivalence to photographed slides.

### PR #97 synthetic layout acceptance

See [layout evidence](evidence/pr97-layout/README.md) for six literal-coordinate
regressions across row/column/grid, unequal widths/heights, zero/changed gaps,
selection order and incomplete grid rows. Actual TOML CLI output preserves all
non-offset slide content and unrelated ZIP members. An optional local renderer
check matched independent reference decks with zero pixel difference in all six
cases; synthetic source/output PPTX and contact sheets are retained with hashes.
PowerPoint Web and reference-image fidelity remain unverified. No production or
CI renderer dependency was added.

### Pipeline and layout composition

`tests/test_pptx_pipeline.py::test_pipeline_then_layout_preserves_native_structure`
checks all nine cards/regions/flow → row/column/grid combinations. It runs the
pipeline with a stub Marp conversion and real native enrichment, then arranges
explicit generated box IDs and reopens the final PPTX. A native table on the
second slide remains editable. Selected offsets are the only permitted XML
changes; text, style, arrows, tables and all other ZIP members (including
relationships and the untouched slide) are preserved. Dry-run matches application
and reapplication makes no changes. This does not imply grouped movement of
titles/body/arrows or visual acceptance in PowerPoint Web.

## Recommended review bundle: no sign-in or LibreOffice

Generate the final PPTX, inspect its structure, and independently preview the
Markdown source as HTML/PDF/PNG in one invocation:

```sh
python ironmate.py pipeline slides.md --review build/review-new
python ironmate.py pipeline slides.md --table comparison.csv --review build/review-table
python ironmate.py pipeline --text '# Example' --review build/review-inline
```

`--review DIR` replaces `-o`; supplying both or neither is an error. It uses the
existing installed Marp CLI (`--marp` can select its path), optional Playwright
Chromium and `pypdf` from the locked preview dependencies. No tools are downloaded by
the command. No Microsoft session, CDP endpoint, external viewer, LibreOffice or
PDF desktop application is required. Browser binaries must match the installed
Playwright version. This same optional dependency set is exercised by CI.

The new directory contains:

- `final.pptx`: the normal Markdown/Marp/native-edit pipeline's final PPTX.
- `inspection.json`: final PPTX inspection and conversion/native-edit report.
- `source.md`: Markdown used to produce the preview, with optional Mermaid SVGs
  embedded as data URIs.
- `preview.html`: Marp's bare HTML, usable in a browser without sign-in.
- `preview.pdf`: Chromium's print of that HTML, with CSS page sizes/backgrounds.
- `slides/slide-NNN.png`: Playwright captures of each Marp SVG slide in print mode.
- `review.json`: scope, source/final hashes, tested SHA/run identity, browser
  versions, PDF page count, and shared PNG validation records.

**The PDF and screenshots preview the Markdown/Marp source. They do not render
the final edited PPTX.** Native tables/cards/regions/flow added through
`--table`/`--enrich`, and later `ironlib/pptx_layout.py` changes, are not reflected in this
preview. The report always sets `is_final_pptx_render=false` and
`native_pptx_edits_reflected=false`. Final PPTX structure is inspected separately;
PowerPoint/Web rendering fidelity is not claimed. A real integration test proves
this boundary by requiring a native-only table in the PPTX and its absence from
the preview PDF.

The preview waits for fonts/images, rejects broken images, checks Marp SVG count
against final PPTX slide count (1..100), validates PNG framing/CRC through the
existing locked `vendor.browser_evidence`, and parses the PDF to check its page
count. Tests also extract the two synthetic PDF headings. These checks are not an
automatic detector for clipping/overlap: visually inspect the images/PDF.

Review identity defaults to the code repository's current Git HEAD and a fresh
UUID run ID. `--review-sha FULL_SHA --review-run-id ID` can supply explicit build
identity. These values record caller-selected provenance; they do not prove that
a dirty working tree equals a commit. Outside a Git checkout, pass an explicit
SHA. Existing output paths, including dangling symlinks, are rejected. Source
Markdown remains unchanged. The final PPTX is staged privately and published only
after preview/PDF validation succeeds. A failure records `stage=failed` and its
stage/error type in `review.json`; retained partial preview files never establish
a completed bundle. A directory's existence alone does not mean success.

Ordinary relative HTML images resolve against the original Markdown directory
(or current directory for inline input), so that HTML can depend on those source
assets when moved to another machine. PDF/PNG are standalone. Use embedded/data
URI assets for portable HTML. The existing PPTX conversion's asset-access policy
is unchanged; unsupported local-image access fails rather than silently claiming
visual success.

The dedicated `HTML PDF preview review` workflow runs the real Marp → PPTX/HTML → Chromium PDF/PNG
chain using synthetic Markdown, plus bad-asset/count/corrupt-PDF failures. Its artifacts are
synthetic only; no account session or uploaded user presentation is involved.
