# Ironmate

Python-first utilities for inspecting and editing PPTX, OOXML and related document formats.

🏷 Ironmate is the canonical provider of markup structure, not only Office: HTML, XML, MathML, SVG and OOXML generation, parsing, normalization, conversion, structural validation and serialization. Other repositories take these modules as fixed-SHA vendor copies: [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo) `pswlib/html.py` ← `ironlib/html_structure.py`, `pswlib/mathml.py` ← `ironlib/mathml.py`, `pswlib/svg_dsl.py` ← `ironlib/svg_dsl.py`; [TalkCompress](https://github.com/myon-bioinformatics/TalkCompress) `shared/svg_dsl.py` ← `ironlib/svg_dsl.py`. Structure tests live here; consumers keep UI/embedding (PSWB) or compression and rendering (TalkCompress).

Ironmate keeps the Office formats: PPTX, XLSX and the slide model. The image, pixel-grid and clipboard tools moved to [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo) (`studio_*`, `pixel_grid_*`, `photo_grid_convert`, `image_size_*`, `studio_ingress_*`), and the card-flow contract is [ascii_artist](https://github.com/myon-bioinformatics/ascii_artist)'s (`flow_mermaid`, `validate_flow`, `patch_flow`). Browser UI is maintained by [PySaiyanWeBoo](https://github.com/myon-bioinformatics/PySaiyanWeBoo), surfaced through the [Portfolio tools](https://myon-bioinformatics.github.io/tools/). Brand assets come from [CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle).

## Document operations

```sh
python -S ironmate.py inspect --help
python -S ironmate.py replace --help
python -S ironmate.py pipeline --help
python -S ironmate.py layout --help
python -S ironmate.py xlsx --help
python -S ironmate.py xml --help
python -S ironmate.py html --help
```

Sub-feature modules and the Office OOXML helpers live under `ironlib/`. PPTX conversion uses the existing Marp/Mermaid integrations where explicitly requested. Inspecting and editing OOXML remains separate from browser presentation.

### Labelled matrix interchange

Use the heatmap editor's `matrix.json` for editing, or convert it offline when another tool needs XLSX. Both commands require a new output path.

```sh
python -S ironmate.py xlsx --matrix matrix.json -o matrix.xlsx
python -S ironmate.py xlsx --matrix matrix.xlsx -o restored.json
```

Open `restored.json` in the heatmap editor. The single sheet has a blank corner, column labels `x`, row labels `y` and a rectangular `z` of up to 4096 data cells. Optional `colors` (same shape as `z`) holds explicit `#RRGGBB` paint per cell; `null` means unpainted so value-based palettes can still apply in the editor. Recoloring never changes values or formulas. Matrix A1 maps to worksheet B2. Numbers, missing values and supported local formulas travel in source order. This converts data and optional solid fills only, without executing formulas. Shared/array formulas, Python code and external references are outside the supported subset.

### Generic HTML fragment construction

`ironlib.html_structure` owns the plain tag/attribute serializer relocated from
[PSWB's original implementation](https://github.com/myon-bioinformatics/PySaiyanWeBoo/blob/0ec9760ae967bf20fdab799f89b897736e9b2b69/pswlib/html.py).
Use `tag(name, *children, attrs=...)` to construct complete HTML elements, escape
ordinary text and attributes, and preserve HTML void-element syntax. Nested
fragments compose without double escaping; `trusted_html()` is an explicit
author-only escape hatch, not sanitization. Invalid names, duplicate attributes
and inappropriate children are refused. XML uses `xml_structure` instead: XML
namespace/empty-element rules are not replaced by HTML rules.

```python
from ironlib.html_structure import tag

fragment = tag("section", tag("h2", "A < B"), tag("br"), attrs={"id": "report"})
```

No UI classes, CSS, JavaScript mounting, document-layout engine or new
dependency belongs in this serializer. PSWB remains responsible for embedding
the completed fragment, components and events; BlueProbe/BrowserTestKit observe
the DOM and browser. Distribute this standalone source via the existing
fixed-SHA vendor mechanism; do not maintain a second authored implementation.

### Generic XML and OOXML structure interchange

```sh
# Inspect an Office package without extracting its members.
python -S ironmate.py xml inspect-package slides.pptx
# Inventory any supported XML document or an exact XML part of a package.
python -S ironmate.py xml inventory input.xml
python -S ironmate.py xml inventory slides.pptx --part ppt/presentation.xml
python -S ironmate.py xml extract slides.pptx --part ppt/presentation.xml -o presentation.xml
python -S ironmate.py xml to-json input.xml -o tree.json
python -S ironmate.py xml from-json tree.json -o restored.xml
python -S ironmate.py xml to-toon input.xml -o tree.toon      # 📜 the same tree as a TOON original
python -S ironmate.py xml from-toon tree.toon -o restored.xml # refused unless it comes back unchanged
python -S ironmate.py xml to-json slides.pptx --part ppt/presentation.xml
```

MathML is callable from the same entry (the module consumers pin, `ironlib/mathml.py`):

```bash
python -S ironmate.py mathml html formula.xml       # 🧮 check MathML (XML or nested notation) → display MathML
python -S ironmate.py mathml text formula.xml       # the same MathML as one line of plain text
echo 'x^2 + 1/2' | python -S ironmate.py mathml line -   # a handwritten formula line → display MathML
```

A formula inside a sentence is the same handwritten line, drawn inline: `ironlib.mathml.formula_inline("v_sep = gT/2")`. Parentheses stay where they carry the meaning (`2(x+1)`, `f(x)`) and are not drawn around a whole side of a relation or one self-contained term or factor (`2*("m")` is `2 × m`), `√` is `sqrt`, and the TeX spellings people type by habit (`\frac{1}{2}`, `\sqrt{x}`, `x_{ab}`, `\pi`, `\le`) are read as that line; anything else TeX is refused. `units=is_unit` (the caller's vocabulary, for example Aoi's `unitcalc.is_unit`) marks the units of a line, `500*"mL"` or `5 "kg"`, as `<mtext class="md-unit">` for the page's stylesheet, and `mathml_text(source, unit=paint)` paints the same tokens for a terminal. The names typed after a backslash (`\\alpha`, `\\le`, `\\arctan`, `\\dot{θ}`) and the raised and lowered characters of the text form (`m³`, `v₀`) are TaxOntOy's table, pinned as `ironlib/math-notation.toon` (`vendor.lock.json`); a consumer that copies `ironlib/mathml.py` copies that file and `ironlib/json_structure.py` with it.

🌳 Any XML can also be written one tag per line, with children indented below it, like YAML
(`nested_to_xml`, `xml_to_nested`; CLI `to-nested` / `from-nested`). `name: text` holds text,
`name [a: 1, b: 2]` lists children on one line, `key=value` (or `key="JSON text"`) sets an
attribute, `| text` is a text child and `#` starts a comment line. The result goes through
`structure_to_xml`, so the same reparse and limits apply; MathML, SVG and XHTML use the same reader.

```text
svg xmlns=http://www.w3.org/2000/svg viewBox="0 0 10 10"
  rect x=1 y=1 width=8 height=8 fill=teal
  text x=2 y=8: A
```

```sh
python -S ironmate.py xml to-nested formula.xml      # XML → one tag per line
python -S ironmate.py xml from-nested formula.txt    # and back
```

The stdlib-only `ironlib.xml_structure` module uses an explicit ordered JSON node tree
(`ironmate-xml-structure/1`), with qualified names, namespace declarations, attributes,
mixed text, CDATA, comments and processing instructions. Reparse and structural comparison
are required before serialization succeeds. The general limits are UTF-8 XML 1.0,
32 MiB XML (256 MiB JSON interchange), 256 element levels, 250,000 native nodes
(including the document), and no DTD/entity declarations. These are per-document
general bounds, not a promise of bounded process RSS or a format-specific validation
budget. Namespace prefixes
and QName-valued attribute strings remain available. The original XML declaration,
lexical whitespace outside the root, quote choices, entity spelling and empty-element
syntax are not byte-preserved. Use TalkCompress for exact byte transport.

🎼 `ironlib.music_xml` keeps a song as MusicXML (score-partwise 4.0) and opens it again: `write_score` puts each
track in a `<part>` (name, voice, transposition, the major or minor key, notes in 4/4 measures with ties) and keeps what was typed in
`miscellaneous-field` entries; `read_score` returns the tracks, from that text or, for a score from elsewhere,
from its notes. It reads through `xml_structure`'s bounded parser (a DTD is refused) and holds no pitch arithmetic:
the composer's order is QueRyu's, its notes SciSeqInfSuites'.

🌳 `ironlib.phylo_xml` exports and reads a bounded single-tree phyloXML 1.20 profile:
`write_phylogeny(tree) -> bytes`, `read_phylogeny(raw) -> dict`.
It uses the existing native XML parser and serializer, not a new XML engine.
The flat node/edge record produced by SciSeqInfSuites' distance phylogeny passes directly
to the writer: schema, method, evidence, rooted, branch_length_unit, representation_root,
nodes (id, type, label), edges (source, target, predicate, length) and negative_branch_lengths.
The native clades use id_source, name, branch_length and explicit rooted; properties carry
the remaining input semantics. Node/edge row order is canonicalized, not part of the
exchange contract. Negative and zero finite lengths are kept; a display root of an
unrooted tree does not become a biological ancestor. The XML owner does not infer trees.

This first profile requires clade IDs, finite branch_length attributes (not elements)
on nonroot clades, a unit and the documented ironmate properties. Noncanonical XML-token
whitespace, unknown fields and missing information are rejected rather than silently
dropped. It inherits the bounded UTF-8 XML 1.0, no-DTD, size, nesting and node limits of
xml_structure. It is not a full phyloXML 1.20 XSD validator or an importer of arbitrary
taxonomy, confidence, sequence or network annotations; general XML is handled by xml_structure.

Focused stdlib regression: `python -S -m unittest discover -s tests -p test_phylo_xml.py -v`.

📄📊📽 `ironlib.page_ooxml` says what a page shows as a Word, an Excel or a PowerPoint file: `page_bytes(kind, blocks,
title, saved)` (`page_file` gives `{name, type, base64}` for a Pyodide room or Node). The page arrives already read into
blocks (heading, text, quote, item, table, code, rule: PySaiyanWeBoo's header reads its own 💾 Markdown into them), so
nothing here knows a page, Markdown or a browser. `.docx` is written here (Word's heading styles, tables, Meiryo);
`.xlsx` goes through `xlsx_ooxml.write_package` (values only: a cell that starts with `=` stays words); `.pptx` puts
`pptx_mapping.write_slide_xml` slides into `slide_shell.json`, a long slide going on over the next. Exports larger than 99 XLSX tables or 60 PPTX slides raise `ValueError` instead of dropping content.
A heading, text, quote or item may say its words in `runs` (bold, italic, strike, code, an http(s) or mailto link): Word keeps them,
a workbook and a deck take the plain text. `file_blocks("docx", data)` opens a Word file again as `{title, blocks}`: this module's own
comes back as it was given (a fence's language rides along as hidden text), and one Word wrote is read by what it shows (heading
styles, lists, tables, emphasis, links). A workbook and a deck are for reading only.

📽🐍 `deck_pptx(deck, shell, picture, text_lines=..., arrow_points=...)` is the one writer of a scene editor's deck (text boxes,
rectangles, ellipses, triangles, arrows; anything else a PNG): the editor checks the deck, measures its text and draws its pictures,
this says the rest in Office's XML and packs it with `zip_stored` (same deck, same bytes). PySaiyanWeBoo vendors it at a fixed SHA;
on the page `ironlib/studio_model.cjs` only checks the deck and measures it (`pptxRequest`, with PySaiyanWeBoo's `StudioCore`), and
`deck_file(deck, shell)` writes that PPTX here (`tests/test_browser_slides.py`).

Following markdown.py's separation of native parsing and projection,
`parse_xml_document` returns a bounded native DOM (caller must use with/unlink),
and `xml_to_structure` is only an optional projection. XML is never routed through HTML
sanitization or Markdown. Ironmate owns XML inventory (`xml_inventory`),
OOXML package observation (`inspect_openxml`) and OPC relationship resolution
(`openxml_relationships`, `openxml_relationship_target`). These capabilities
were transferred from [xprobe's fixed source](https://github.com/myon-bioinformatics/xprobe/blob/c88b704d9614bba887c36736419cdb108cd9a721/xprobe.py).
The inventory uses the existing shared XML parser policy in one bounded pass:
32 MiB, 256 element levels and 250,000 counted nodes, with lower caller limits
supported. It reports expanded names, namespace declarations and node counts,
not text or attribute values. Package observation shares the bounded member
reader, rejects unsafe members, and uses the same XML preflight and local OPC
decoder as the Office ordering code. The package report is structural evidence,
not a full Office conformance or security certification; external URLs are not
fetched or returned. `xml inspect-package` returns 0 for no structural findings,
1 for findings with a JSON report and 2 for refused/invalid input.
Validation needed for safe extraction, transformation and writing remains local.

An OOXML file is a ZIP of typed parts, not simply an XML file. `read_ooxml_part` reads
the exact original bytes of one named XML/relationship part without extracting paths.
Use the native XML functions directly or optionally project to the structured tree.
The canonical `write_replaced_members` accepts an already-open ZIP archive;
PPTX and XLSX use the same package update implementation, with the
original member order, metadata and untouched member contents maintained. New
path destinations are exclusive; missing or duplicate members fail before writing.
The low-level writer does not certify package conformance or publish atomically:
Office-specific validation/construction remains in the PPTX and XLSX owners.
There is no arbitrary XML-to-PPTX/XLSX semantic conversion or promise that modifying
an arbitrary part preserves a valid Office package. MathML and RDF/XML can use the
same native XML structure, selectors, edits and structural diff; their semantic
validation and browser safety policies remain separate. Turtle (TTL) is not XML:
RDF graph interpretation remains with ONTO/RDFLib; this XML tool neither extracts
triples nor evaluates OWL/SHACL.

### Bounded presentation MathML

`ironlib.mathml` owns the existing stdlib-only presentation profile transferred
from PySaiyanWeBoo's `pswlib/mathml.py`. It supports token, fraction, root,
script and matrix constructors, plain formula data, and the same native MathML
validation used for rich Markdown. For example, `math(mfrac("x", 2))` and
`formula({"frac": ["x", 2]})` produce the same document.

Write formulas as ordinary values rather than paired XML tags. For example:

```python
from ironlib.mathml import formula, math, mfrac, msub, mo

fraction = formula({"frac": [{"sub": ["x", 1]}, 2]})
same = math(mfrac(msub("x", 1), 2))
assert fraction == same
equation = math("x", mo("="), mfrac(1, 2))
matrix = formula({"matrix": [[1, 2], [3, 4]]})
```

The existing XML CLI also accepts one UTF-8 JSON formula (file or stdin),
with no Python code, opening/closing tags or namespace declarations to write:

```sh
printf '%s\n' '{"frac":[{"sub":["x",1]},2]}' | python -S ironmate.py xml mathml -
python -S ironmate.py xml mathml formula.json -o formula.xml
```

The CLI reads at most 64 KiB of JSON, rejects duplicate keys and invalid
formula shapes, and uses the same bounded `formula()` implementation as
Python callers. It writes one native display MathML document, with exclusive
file output when requested. For Markdown authoring, the existing
`math:` TOON entry uses the same formula data model. A TOON fence may also
hold one formula line, with no `math:` key: bare letters are italic,
quoted text is upright, `_` and `^` are scripts, `/` is a fraction, and
`sqrt(...)` is a root, and `~~...~~` draws a line through a cancelled
expression. A name with a parenthesis right after it is one operand:
`ln(2)/T` is `ln(2)` over `T`. Written together is drawn together: `T1/T2`,
`e^-x`, `x⁻²`, `1.5e-3`, `½`, `2½` (two and a half), `¹²/₉₇`, `2¹/₇`, `10/2 "s"` (a number and its unit). `formula_line` reads that line into the same data
model. LaTeX conversion belongs to MAKIMONO's existing Temml integration,
not another XML engine.

A `mathml` fence (and `mathml_fence_html`, `mathml_text`, `mathml_exchange`) also
reads the nested notation above, and the `math` root may be left out:

```text
mfrac
  mrow [mi: a, mo: +, mi: b]
  mrow [mi: c, mo: +, mi: d]
```

For interchange, `mathml_exchange(source)` returns a pair: the validated
presentation without annotations, and a supplied `application/x-tex` annotation
as inert text (or `None` for plain presentation MathML). It accepts exactly one
presentation child and one text-only annotation inside a top-level
`semantics` wrapper. It does not infer LaTeX or verify that the annotation agrees
with the presentation. The Markdown fence keeps its stricter unannotated input
contract.

For a terminal, `mathml_text(source)` reads the same validated MathML as one
line of plain text: `x₁/2`, `E = mc²`, `√(a + b)`, `[1 2; 3 4]`. Scripts use
Unicode super- and subscripts where every character has one, otherwise
`^(…)` and `_(…)`. It is a reading aid, not a typesetter or a TeX converter.


The profile keeps its own limits (16 KiB, 256 elements, depth index 24)
and rejects DTDs, processing instructions, arbitrary attributes, foreign
elements and unsupported structures. The expanded generic XML budgets do not
relax this profile. It is not a complete MathML implementation, TeX parser,
browser sanitizer or layout engine. Browser policy, HTML containers, Markdown
fence registration and browser verification remain at PySaiyanWeBoo and
BrowserTestKit. Use the existing XML structure API separately for unrestricted
structural interchange within its own supported XML subset.

The module is self-contained so consumers can use the existing fixed-SHA
vendor mechanism (including a packaged module), without installing Ironmate
or adding a dependency. The source module must be accepted on main and pass
its existing CI before a consumer adopts it; consumers follow main through
`vendor.lock.json`, so change the module here, never in a copy.

### SVG line-drawing profile and read-only XML element trees

`ironlib.svg_dsl` is the existing TalkCompress SVG DSL v0 format profile:
`analyze`, `canonicalize` and `is_idempotent` preserve its exact text
contract, including two-decimal rounding, allowed elements/attributes and
Unicode normalization. It is a restricted, intentionally non-byte-preserving
profile, not general SVG conformance, a sanitizer, a renderer or a compression
algorithm. For general namespace-preserving SVG structure use
`xml_structure` instead. LLM experiments and fidelity measurement remain in
their specialist repositories.

🖨️ The same module owns one small raster profile (moved from PySaiyanWeBoo's
`svg_rasterize`): `rasterize(svg, width=None)` returns `(width, height, RGBA
bytes)` for `<rect>` (exact area), `<circle>`, `<ellipse>`, `<polygon>` (4 x 4
samples a pixel), `<g>` with a translate and solid fills (fill-opacity,
opacity), using the DSL's number, color and namespace rules. Paths, strokes,
text, gradients, CSS, scripts, images, references and a DOCTYPE raise
`SvgDslError` naming the element or attribute; `max_bytes`, `max_pixels` and
`max_depth` bound the work. It stays stdlib-only, so PySaiyanWeBoo takes it as
the fixed-SHA copy `pswlib/svg_dsl.py`.

For read-only extraction, `xml_structure.parse_xml_element(raw)` uses the
shared bounded XML parser and native ElementTree builder in one parse.
Callers may lower `max_bytes`, `max_depth` and `max_nodes`; they cannot exceed
the provider ceilings. A caller with a documented external-DTD format (such as
PubMed XML) may explicitly name its expected root using
`external_doctype="PubmedArticleSet"`. The external declaration is inert:
its resource is never loaded, internal subsets/entities are rejected, and
the actual root must match the profile. Ordinary XML APIs still reject all
DTD declarations. This does not validate a DTD or implement PubMed semantics.
SSIS retains its article field extraction and network acquisition; no GPL
source or fixture was transferred into this MIT module. The preflight and
ElementTree read are separate passes; performance improvement is not claimed.

### Read JSON and JSON Lines directly

`ironlib.json_structure.parse_json(source)` reads one string or UTF-8 byte
sequence. `iter_jsonl(lines)` reads a text or binary stream one physical line at
a time and reports the failing line number. Pass `skip_blank=True` only for
formats that allow blank lines. Repeated records and member order are retained.
The caller controls size limits, empty-stream policy and application-specific
validation. No XML or Office modules are needed to read JSON.

Both readers reject duplicate keys at any depth, invalid UTF-8, lone surrogates
and nonstandard constants. Native numbers use integers and finite floats,
including in workbook specs and matrix inputs. The typed XML bridge passes
`preserve_numbers=True` to receive a one-element tuple for each original
number token, so values such as `-0` and `1e999` survive exchange exactly.

### 📜 TOON originals

`parse_toon(source)` and `dump_toon(value)` in the same module are the one TOON
reader and writer for studio originals (slide decks, image scenes, tables,
tracks) and for the XML tree (`xml to-toon` / `from-toon`). Reading is strict
(declared lengths, unique keys, even indentation) and fails with a
`ValueError` naming the line. Writing accepts only the JSON data model and
refuses a value that would not read back as the same value. The codec is
`toon-format/toon-python`, pinned in `vendor.lock.json` under
`vendor/toon_format/`; consumers vendor that package beside `ironlib`.

- 🔢 `parse_toon(source, preserve_numbers=True)` keeps each number's spelling as `(token,)`, like `parse_json`.
- ↔️ `dump_toon(value, delimiter="\t")` writes tab (or `|`) separated tables; the reader takes the delimiter from the headers.
- 📋 `dump_toon(value, list_over=120)` writes an inline array or table whose line would pass 120 characters as a list (`- ` one item per line; a keyed table becomes plain fields). Default `None` keeps today's bytes; `0` lists every array.
- 🔀 `parse_json_or_toon(source)` is the one reader for inputs that accept both: `{` is JSON, `[3]: …` is TOON, anything else is JSON first, then TOON.

```sh
python -S ironmate.py toon from-json rows.json --delimiter tab -o rows.toon  # 📜 JSON → TOON
python -S ironmate.py toon from-json notes.json --list-over 120 -o notes.toon  # 📋 long lines → one item per line
python -S ironmate.py toon to-json rows.toon --keep-numbers                 # JSON or TOON → JSON, numbers as written
python -S ironmate.py toon check rows.toon                                  # ✅ {"ok":true,"root":"object","items":1}
python -S ironmate.py toon check rows.toon --fix -o fixed.toon              # 🔧 [N] count, ""x"", open "x, name：x; each fix named on stderr
```

### Final Cut Pro XML interchange

```sh
python -S ironmate.py xml to-toon edit.fcpxml --fcpxml -o edit.toon
python -S ironmate.py xml from-toon edit.toon --fcpxml -o restored.fcpxml
```

The flag also works with `to-json` / `from-json`. It accepts or writes the
plain FCPXML header without loading a DTD. The ordered XML tree retains
asset references, frame fractions and clip order. For Markdown, place the
TOON payload in a fenced block and extract that payload before using the
CLI. A bundle's extracted `Info.fcpxml` can be converted separately; the
bundle and its media are not copied. This does not validate a Final Cut Pro
version's schema, open linked media, or encode a movie.

### In-memory typed XML ↔ JSON / JSONL

The native XML structure projection above preserves XML names, attributes and
ordered content. For ordinary JSON-shaped declarations, use the distinct typed
JSON XML contract (`ironmate-json-data/1`). Python callers can build or convert
it entirely in memory:

```python
from ironlib.xml_structure import json_data_to_xml, xml_to_json_data

source = b'{"entry":"check.py","files":{"check.py":"check.py"}}'
typed = json_data_to_xml(source)
assert xml_to_json_data(typed) == source + b"\n"
# Pass jsonl=True to both APIs for a nonempty stream of ordered JSON records.
```

A machine-authored declaration uses explicit objects, arrays and scalars:

```xml
<json schema="ironmate-json-data/1">
  <object>
    <member key='"entry"'><scalar json='"check.py"'/></member>
    <member key='"enabled"'><scalar json="true"/></member>
  </object>
</json>
```

Member keys and scalar attributes are JSON literals escaped for XML. The bridge
preserves exact number tokens (including high-precision decimals), string
values, nulls, booleans, array order and record order. It rejects duplicate
keys, invalid JSON/JSONL, non-finite constants, unpaired surrogates, unknown
XML structure, and mismatched JSONL record counts. Existing XML bounds apply.
Whitespace and JSON string-escape spelling are not preserved. Valid but altered
data and missing whole input records require independently known digests/counts;
this is not a provenance or domain-schema validator. No file, schema inference,
new dependency or arbitrary XML-to-application-JSON guess is required.

### XML family entry points

The generic XML engine works with namespaced XML documents, not just Office.
`xml profile` reports root-based format candidates (not schema conformance);
all candidates use the same `to-json`, `from-json`, `edit` and `diff`
operations on supported DTD-free XML. The first structural regression set covers:

| Family | Initial XML scope |
| --- | --- |
| GraphML / GEXF | Graph, node, edge and attribute structure |
| SBML / CellML | Model XML including nested MathML and other namespaces |
| JATS / TEI / DocBook | Document and mixed-content structure |
| SSML | Speech markup structure |
| KML / GPX | Geography and route XML |
| ODF | Flat XML and named XML parts in the ZIP |
| XHTML / EPUB | XHTML, OPF, NCX and container XML |
| RSS / Atom | Feed and entry XML |
| XBRL | Instance XML |
| PubMed / JUnit | Article and test report XML structure |

For example:

```sh
python -S ironmate.py xml profile model.cellml
python -S ironmate.py xml to-json model.sbml -o model.json
python -S ironmate.py xml profile articles.xml --external-doctype article
python -S ironmate.py xml extract report.odt --package-format odf --part content.xml -o content.xml
python -S ironmate.py xml to-json book.epub --package-format epub --part OEBPS/book.opf -o opf.json
```

The explicitly named external DTD profile is a read-only identification
operation. It never loads the referenced resource and rejects internal subsets
and entities. All other generic XML operations still reject DTD declarations.
The namespace-free `article` root is ambiguous (JATS/older DocBook);
unknown or unsupported root signatures remain ordinary XML. Root recognition
does not certify a standard version, resolve external imports, validate an XSD,
interpret graphs, execute equations, perform speech synthesis, or validate
scientific/financial semantics.

ODF and EPUB share the bounded OOXML ZIP member-reading implementation with
family-specific markers and suffixes. Only the exact requested member is read;
no extraction of files, external resource resolution, archive rewriting or
ODF/EPUB package-conformance claim. Edit an extracted XML member if needed;
`--package-output` remains OOXML-only. Specialist meaning and rendering stay
with ONTO, SSIS, FFSS, SakAnalytics, DRAgoWing, MAKIMONO, markdown and PSWB.

### Native XML edits before JSON conversion

Use the same 📜 TOON `rules[N]:` convention as the PPTX replacement tool. Select one element
by an ordered root-to-child path: names use Clark notation (`{namespace-uri}local`)
or unqualified names; a step may also have `attributes` and a zero-based `index`
among matching siblings. Without an index every step must match exactly one element.

```toon
rules[1]:
  - operation: set-text
    path[2]:
      - root
      - name: "{urn:example}item"
        attributes:
          id: a
    expected: before
    value: after
```

```sh
python -S ironmate.py xml edit input.xml --rules edits.toon -o updated.xml
# Edit a named existing XML part and publish a new package.
python -S ironmate.py xml edit input.xlsx --part xl/worksheets/sheet1.xml --rules edits.toon --package-output -o updated.xlsx
python -S ironmate.py xml inspect-package updated.xlsx
```

Available operations: `set-text` (leaf text/CDATA only), `set-attribute`,
`remove-attribute` (existing QName prefixes), `insert` (one standalone XML
element at a zero-based element position), `replace`, `remove`, and
`reorder` (permutation of the immediate element children, not mixed text).
Attribute/text edits accept an optional exact `expected` old value.
Fragments must retain their namespace meaning in the destination.
Rules execute sequentially (1–64); failure publishes no result.
The native DOM serializer preserves the structural content including namespace
bindings, comments, PI, and mixed text without a JSON projection.
No-op edits preserve the original XML bytes. The whole edited XML part may
be reserialized; only untouched ZIP parts are guaranteed byte-identical.

`edit_ooxml_part(source, destination, member, rules, validate=...)` reuses
the common ZIP writer and staged exclusive publication. The callback may
reject a staged package before publication (e.g. `inspect_openxml` or the Office-specific
reader). Generic edits refuse content-type and relationship control parts;
the caller is still responsible for Office semantic constraints, reference IDs,
digital signatures, and independent validation. The generic editor does not
invent an OOXML semantic validator. Limits: 2,000 archive members, 64 MB
uncompressed package, and the existing XML limits.

### Native subtree transfer and structural changes

Use `move` and `copy` rules with `path`, `destination` (another exact selector),
and `index` (zero-based element position **after removal** for a move). `import`
copies a selected subtree from a separately named XML input, not from a path
embedded in a rule:

```toon
rules[1]:
  - operation: import
    path[1]: root
    source: extra
    source_path[2]: document,item
    index: 0
```

```sh
python -S ironmate.py xml edit input.xml --rules edits.toon --import-source extra=extra.xml -o combined.xml
python -S ironmate.py xml diff input.xml --against combined.xml
python -S ironmate.py xml diff before.xlsx --part xl/worksheets/sheet1.xml --against after.xlsx
```

Transfers preserve the source's namespace bindings, including explicit empty
default namespaces, when the destination differs. Reject moving/copying into
the source's own subtree, mixed-content parent reordering by transfer, and
differing inherited xml:lang/space/base contexts. Source documents remain
unchanged; at most eight named XML inputs are accepted. Do not infer schema
meaning, QName-valued string semantics beyond existing bindings, uniqueness of
domain IDs, external base URIs or Office package relationship remapping.
An XML import is not an arbitrary multi-package OOXML merge.

`diff_xml` compares native ordered signatures; lexical-only changes (attribute
order, quote spelling, empty-element syntax) are distinguished from structural
changes. Report paths use zero-based positions among all children, with adjacent
text coalesced, not selectors for an executable patch. Exact reorder is reported
when the child signatures form the same multiset; a permutation is emitted only
for unique signatures. Other unmatched ranges are reported without guessing
moves/identities. Values are summarized by SHA-256, not printed; the API caps
the number of changes (default 256) and reports truncation. This is an
edit-oriented comparison, not xprobe validation, RDF inference, or a reversible
byte delta. TalkCompress remains the owner of exact byte transport.

### Same-slide native shape duplication

`ironmate.py replace` accepts a native `duplicate_shapes` rule for the
existing simple shape/connector subset. IDs are selected explicitly:

```toon
rules[1]:
  - operation: duplicate_shapes
    slide: 1
    shape_ids[3]: 2,3,4
```

Use the existing `--dry-run` to obtain the deterministic source/new-ID map;
then use `--output` for exclusive publication. Clones follow the original
z-order and receive fresh slide-local IDs/names. Connector endpoints must
both belong to the selected set when attached; endpoint indices are kept.
The originals, nonselected parts and existing relationship files stay
unchanged. Duplicating groups, placeholders, extension identities,
relationship-bearing content, images and animations is not implemented.
Cross-slide or cross-package copies require a separate relationship-aware
operation; generic XML import must not be used as an ID-remapping substitute.
Presentation size and slide-order edits now use the same native XML editor
and retain namespace declarations, comments, PIs and slide/relationship IDs.

## Reproducibility and tests

[CaChereCyCle](https://github.com/myon-bioinformatics/CaChereCyCle) owns the apt setup (`ci/nano_apt.py`, locked here as `vendor/nano_apt.py`); the parent repository owns only cross-repository vendor-lock auditing. CI retains Python 3.15 with Python 3.12 differential checks and tests the genuine PPTX/UNO/Mermaid paths.

```sh
uv run --locked python -m pytest -q -m "not heavy and not network"
python -S ironmate.py tests list
```

The [usage guide](docs/guide.page.toon) is published through the parent shared Pages workflow with `guide_brand: Ironmate`. No compatibility layers or migration of discarded editor/pixel formats are supplied.
