# Python failure evidence (#58)

The Python 3.15 non-heavy lane in `ci.yml` emits
`junit-py3.15/pytest-3.15.xml`. Pytest collects the existing unittest cases in the
same run after compilation succeeds. A test failure still makes the job fail;
the suite uses neither `continue-on-error` nor a shell success fallback.
Uploads and the dependent collector run with `always()`; a missing report
is an incomplete collection, not a successful empty result.

Pull requests limited to the mapped Flow or PPTX inspection paths run the
corresponding Python test files, the shared CLI tests and the controlled JUnit
test. Main pushes and any unmapped or unavailable selection run the full
Python 3.15 suite. The same selection controls the offline Mermaid and PPTX
fixture comparisons. The parent comparator runs each applicable command on
Python 3.15 and 3.12 in separate temporary directories and checks the
exit status and SHA-256 of stdout.

`tests/test_ironmate_junit_failure_identity.py` runs real isolated child pytest twice,
with and without JUnit. Each child returns **1**: two parameterized assertion
failures, one setup error, one pass and one skip. The outer regression succeeds
only when return code, classifications and redaction match. The locked baseline
runs the same regression without producing an additional collected artifact.

In the normal lane, `junit-controlled-py3.15` holds `junit.xml`,
`child-exit.json` and locally checked `failures.jsonl`. Raw XML contains synthetic
message, setup, stdout/stderr and parameter sentinels. Compact identity retains
only test/class and failure/error; pass/skip and sentinels are absent.
The local tests use the same verified `vendor/xprobe.py` as the Open XML tests.
The recorded commit and digest in `vendor.lock.json` identify the actual bytes;
the parent collector continues to use its separately declared shared provider.
The duplicate CI checkout is retired. Ironmate's bounded `parse_xml_element`
parses each report once with the former 1 MB limit; xprobe's fixed ElementTree
API only classifies the parsed result. Existing Python 3.12 XML regression lane
also runs controlled child evidence, invalid XML and staged-provider relocation
cases (directory, filename, scoped local name); the latter load only two declared
files through xprobe's relocation probe. No public API or frozen evidence is renamed.

The canonical reusable collector is
`myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-junit-identity.yml@main` (🔁 own sources follow main, 2026-11-28).
The `failure-identity` job passes `commit-sha: ${{ github.event.pull_request.head.sha || github.sha }}`
so the collector receipt records the workflow run's head commit.
`ci.yml` runs the locked suite and Marp/UNO/flow integration. The collector consumes the suite,
controlled child, Marp and both setup JUnit reports. `failure-identity` contains that run’s compact corpus and receipt.
Raw JUnit stays in Actions artifacts (14 days), never Pages or the shared corpus.
Collector success does not change a failed test job's conclusion.

## Local reproduction

Install the locked test tools, then from the checkout:

```sh
uv run --locked pytest -q tests/test_ironmate_junit_failure_identity.py
```

For artifact reproduction set `FAILURE_EVIDENCE_DIR=build/controlled-failure`
and run the normal pytest command from the workflow. The destination must not
already exist: prior evidence is rejected rather than mixed.

Completion requires same-head green CI, child exit receipt 1, and a complete
collector receipt with three compact child failure/error cases and no sentinels.
Measured run/head evidence is recorded in the PR. This covers JUnit integration;
automated learning, replay and source-chat linkage remain outside this change.
The controlled failure does not call provider APIs;
#57 remains a separate identity migration.

## Reference mutation regression

The existing fleet test reads the real CI workflow and the JUnit fixture source,
then xprobe reintroduces one retired output name or importer path at a time.
The unchanged input must be accepted and every selected mutation rejected;
seed 42 and the full observed candidate count make the test reproducible.
No source checkout is changed by the mutation probe. Surviving cases signal
an incomplete reference guard, not evidence that a production path is safe to delete.
