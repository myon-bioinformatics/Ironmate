# Lean environments

Install only what one feature needs: Python dependency groups, an npm tree without the
ExcelJS oracle, Bun as the installer, and a cache seeded once. None of this changes the
default `uv run --locked` / `npm ci` setup that CI uses. The 2026-11-01 PPTX-only npm
recipe (parent `nano_node.py` ironmate-pptx) was a measurement of an old snapshot and is
retired; it stays readable at parent [3128b40](https://github.com/myon-bioinformatics/myon-bioinformatics/tree/3128b4019b9949a6ccc80c686cd84c93f04af119).

## Optional Python feature groups

The Python test tools and the optional image and preview features are separate
uv dependency groups in `pyproject.toml`. `dev` includes all three groups, so
the default `uv run --locked` (CI) installs exactly the package set it installed
before: `uv export --locked` is byte-identical before and after, and no locked
version changed. Every test stays in its original lane; none is removed or
skipped by this split.

| Group | Packages | What uses them |
|---|---|---|
| `test` | pytest, PyYAML | The test runner. PyYAML is used only by the vendor and CI tests. |
| `codecs` | Pillow | Pillow compares rendered slide images in `tests/fixture_pptx_layout.py`. The image tools that used NumPy and the other Pillow decoders moved to PySaiyanWeBoo, and NumPy left the group (2026-12-25); the measurements below predate that. |
| `preview` | Playwright, pypdf | The `ironlib/pptx_preview.py` review lane and `scripts/cdn_pypdf_pages.py`. Playwright's browsers are downloaded separately and are not part of this group. |

To work on one feature, install it with the test tools in its own environment.
The shared `dev` environment is unchanged:

```sh
uv sync --locked --no-install-project --only-group test --only-group codecs
uv sync --locked --no-install-project --only-group test --only-group preview
```

Run a feature's tests only in an environment that has its group: tests of an
uninstalled group are not expected to pass, and the full suite needs `dev`.
The split selects existing locked packages. It does not replace a library, add
an implementation, or change Docker or CI. Package counts and sizes depend on
the platform and Python version, and are not Docker-image sizes or build times.

## Optional npm: runtime without the ExcelJS oracle

`xlsx_ooxml.write_package` writes xlsx with the Python standard library, so
`python ironmate.py xlsx` needs neither Node.js nor npm packages. ExcelJS is a dev
dependency: the independent oracle that the xlsx tests compare against. The
plain `npm ci` (CI) still installs it and every test still runs. To install only
what the slide renderer needs:

```sh
npm ci --omit=dev --ignore-scripts
```

That installs the locked PptxGenJS closure (18 records) and not ExcelJS. The PPTX
renderer works in that tree; the tests that need the ExcelJS oracle do not, and
report that ExcelJS is missing. This uses the unchanged lock and npm's own `dev`
flags; nothing is projected or rewritten.

## Optional: install with Bun, run with Node

Bun can install the same locked tree and Node.js 26 still runs everything. The
lock stays `package-lock.json`; there is no `bun.lock` to keep:

```sh
bun install --frozen-lockfile --ignore-scripts          # dev included, like npm ci
bun install --frozen-lockfile --ignore-scripts --production   # like npm ci --omit=dev
```

`--frozen-lockfile` reads `package-lock.json`, does not write it, and fails when
`package.json` has drifted from it, as `npm ci` does. The `exceljs-smoke-bun` job
in `.github/workflows/exceljs-smoke.yml` runs this install and the smoke under
Node 26 and under Bun on every change to the lock, and logs the cost of Bun.

Measured on one Linux x64 machine (Node 26.13.0, Bun 1.4.4, npm 10.9.9), the
locked tree of 196 records with `dev` included; "warm" means the package cache is
filled and `node_modules` was deleted (median of 3 runs; cold is 2 runs):

| Install | cold cache | warm cache | `node_modules` | cache + `node_modules` |
| --- | --- | --- | --- | --- |
| `npm ci` | 4.1 s | 3.3 s | 59 MiB | 71 MiB |
| `bun install --frozen-lockfile` | 5.2 s | 0.06 s | 58 MiB (hardlinks) | 65 MiB |
| `npm ci --omit=dev` | n/a | 0.59 s | 8.0 MiB | n/a |
| `bun install --production` | n/a | 0.01 s | 8.0 MiB | n/a |

Bun's `--linker isolated` with `BUN_INSTALL_GLOBAL_STORE=1` keeps one copy of each
package in the cache and links it: a warm install took 0.01 s and `node_modules`
was 0.9 MiB of symlinks (cache 64 MiB). It is not the default and is not used in
CI. These are timings from one machine and network, not CI or Docker numbers.

What was checked, and what differs:

- Same packages: 180 distinct `name@version` in both trees, every dependency
  resolves to the same `name@version` as under npm, and all 180 `integrity`
  values in `bun.lock` (generated once from the npm lock) equal the npm lock's.
- Same behavior: the 163 tests in `test_xlsx_csv.py`, `test_pptxgenjs_image.py` and
  `test_pptx_mapping.py` (since 2026-11-13 sections of `tests/test_ooxml.py`), the ExcelJS smoke and the 41 `node --test` tests (40
  pass, 1 skipped, as on npm's tree) pass under Node 26 on the Bun-installed tree.
  The smoke also passes under Bun (`bun scripts/exceljs_smoke.cjs`). A PPTX built
  from npm's tree with Node, from Bun's tree with Node and from Bun's tree with Bun
  has the same 40 package members; only the creation time in `docProps/core.xml` differs.
- Different layout: Bun hoists differently, so 4 of the 18 paths the parent's pinned
  recipe expects sit elsewhere (for example `safe-buffer` at the top level). Module
  resolution is unaffected; a check that compares installed paths with npm's must
  keep using npm, as the parent's lock projection does.
- Bun is not a drop-in `node` on `PATH`: with Bun 1.4.4 behind a symlink named
  `node`, `node -e CODE a b` loses its first extra argument (`process.argv.slice(1)`
  is `[b]`, Node gives `[a, b]`). `bun -e` itself and scripts run from a file give
  the same `process.argv` as Node. `test_pptxgenjs_image.py` (now in `tests/test_ooxml.py`) runs `node -e` with
  arguments, so it is the one of the 163 tests that fails (162 pass) with such a
  symlink. Keep Node as `node`, and call `bun` by its own name.

Bun is worth it where its cache persists. Fetching Bun into an empty environment
cost 11 s through npm on that machine (2.0 s on a GitHub-hosted runner) and a
102 MiB binary (Node's is 143 MiB). On the runner, `exceljs-smoke-bun` spent 2.0 s
getting Bun plus 0.35 s on a cold `bun install`, against about 1 s for `npm ci`, so
a disposable environment that starts from nothing keeps npm. For a Docker-free setup, `ldd` shows Bun linking only `libc6`
(`libc`, `libm`, `libdl`, `libpthread`; highest `GLIBC` symbol version 2.17, not
run on an older glibc), while Node 26 links `libatomic1`, `libc6`, `libgcc-s1` and
`libstdc++6`. `ldd` does not show libraries opened at run time.

## Cache first: seed once, then fan out

`uv sync` already works the way Bun does: wheels are unpacked once into uv's cache
and each environment hardlinks them (`numpy/__init__.py` has 2 links in a uv
environment and 1 in a pip one). With the cache filled, installing is a linking step,
and an environment that is already in sync is skipped in about 0.03 s. Measured on
the same 2-core machine as above (Python 3.13.18, uv 0.11.32, pip 26.2.1; `pip` used
the requirements exported from `uv.lock`, so the versions are the same):

| `dev` group | cold cache | warm cache | already installed | environment + cache |
| --- | --- | --- | --- | --- |
| `uv sync --frozen --no-install-project --only-group dev` | 4.4 s | 0.04 s | 0.03 s | 229 MiB |
| `pip install -r` (exported from `uv.lock`) | 12.7 s | 5.6 s | 0.43 s | 315 MiB |
| `uv sync ... --only-group test --only-group codecs` | - | 0.06 s | - | 87 MiB |

Ten environments installed at the same time from one shared cache (every
environment imported its packages afterwards, and the existing tests pass in both
the uv and the pip environment: 165 passed in
`test_xlsx_csv.py`, `test_pptxgenjs_image.py`, `test_pptx_mapping.py` and `test_apng_input.py`, now sections of
`tests/test_ooxml.py` and `tests/test_grid.py`):

| 10 at once | cache warm | cache empty (all start together) |
| --- | --- | --- |
| uv, `dev` | 0.71 s, 308 MiB in total | 292 s, cache grew to 2.2 GiB (one copy is 228 MiB) |
| pip, `dev` | 26.1 s, 2.5 GiB in total | - |
| Bun | 0.44 s, 85 MiB in total | 155 s, cache 59 MiB |
| npm ci | 21.5 s, 604 MiB in total | 22.5 s |

The rule that follows: fill the cache with one install first, then start the
parallel jobs. When ten installs start on an empty cache they do not corrupt each
other (all succeeded), but uv unpacked every wheel ten times into its cache and both
uv and Bun were much slower than a single install. Whether that is contention or
this machine's network was not separated.

### On CI

The same idea applies on CI only where a cache or a built environment is carried
between jobs. The historical `test` job (Python 3.15, the `dev` group, 13
packages) was measured on a GitHub-hosted runner with the uv cache off and on. The current job in
`ci.yml` has its own `uv sync --locked` step, so the install time shows in the log.
Seconds, from the `setup-uv` step (which restores the cache), the sync step and the
post step (which saves it):

| uv cache | run | `setup-uv` | `uv sync` | save | whole job |
| --- | --- | --- | --- | --- | --- |
| off | first | 2 | 10 | 0 | 213 |
| off | re-run | 2 | 9 | 0 | 204 |
| on, not pruned (74 MB) | empty | 2 | 10 | 2 | 204 |
| on, not pruned | restored | 4 | 0 | 0 | 208 |
| on, pruned (1.3 MB) | empty | 3 | 10 | 1 | 215 |
| on, pruned | restored | 3 | 1 | 0 | 200 |

A restored cache turns about 11 s of setup and install into 4 s, a saving of about
7 s. The whole job differs by several seconds between identical runs (204 s and 213 s
with the cache off), so that saving does not show in the job total. The install is
slow for one reason: PyYAML 6.0.3 has no wheel for Python 3.15, so uv builds it from
source (`Building pyyaml==6.0.3`); uv's prepare phase takes 9.7 s with an empty cache
and 0.8 s once the built wheel is restored, while numpy, Pillow and Playwright (46 MiB)
download in under a second. That is why the pruned cache, which keeps only built
wheels, saves as much as the unpruned one at 1/50 of the size. When a PyYAML release
ships a Python 3.15 wheel there is little left for the cache to save in this job.

The jobs that install through uv (`test` and `marp-integration` in `ci.yml`,
`chromium-review` in `pptx-review.yml`, `audit` in `vendor-catalog-audit.yml`)
therefore use `enable-cache: true` and `prune-cache: true`, and set `save-cache` to
true only on `main`: pull requests restore the cache and never write it. The runs in
the table wrote the cache from the pull request itself, the only way to see a
restored run before the first merge. After the merge, a pull request restored the
cache that `main` had saved: the key matched exactly (`Cache hit`, 1.3 MB), the log
said `save-cache is false. Skipping save cache step.`, and `uv sync --locked` took 1 s
in `test`, `marp-integration` and `audit` and 2 s in `chromium-review`. `audit` as a
whole went from 25-27 s to 13 s; the longer jobs vary by more than the saving.

Jobs that use `setup-uv` only to provide Python (`cdn-pypdf.yml`,
`pages.yml` and `verify-3way-survey.yml`) keep
`enable-cache: false`: they install nothing through uv, so there is nothing to
cache, and `setup-uv`'s `ignore-nothing-to-cache` defaults to false.
