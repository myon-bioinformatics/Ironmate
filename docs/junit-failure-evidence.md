# Python failure evidence (#58)

The Python 3.15 non-heavy lane in `python-tests.yml` emits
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
The test and collector use xprobe 🔁 main. The checkout is
under ignored `build/shared`, a test-only dependency outside the vendor lock.

The canonical reusable collector is
`myon-bioinformatics/myon-bioinformatics/.github/workflows/reusable-junit-identity.yml@main` (🔁 own sources follow main, 2026-11-28).
The `failure-identity` job passes `commit-sha: ${{ github.event.pull_request.head.sha || github.sha }}`
so the collector receipt records the workflow run's head commit.
`python-tests.yml` owns the locked suite, Marp/UNO/flow integration and locked
Chromium/Firefox/WebKit clipboard checks. Its expected reports include the suite,
controlled child, Marp and each lane's setup JUnit. `ci.yml` owns only the distinct
Node/Playwright version-floor clipboard matrix; its collector expects those three
browser setup reports. Both workflows watch the same union of source and workflow
paths. The suite and Marp execute once per event, while both browser version
policies remain covered. Each collector consumes reports from its own run;
`failure-identity` contains that run's compact corpus and collection receipt.
Raw JUnit stays in Actions artifacts (14 days), never Pages or the shared corpus.
Collector success does not change a failed test job's conclusion.

## Local reproduction

Install the locked test tools, then from the checkout:

```sh
git clone --depth 1 https://github.com/myon-bioinformatics/xprobe.git build/shared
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
