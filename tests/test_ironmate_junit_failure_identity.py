"""Contract tests for the pinned shared xprobe JUnit importer."""

from __future__ import annotations

import json, os, shutil, subprocess, sys
from pathlib import Path

import pytest


from ironlib.vendor_loader import load_vendored
from ironlib.xml_structure import parse_xml_element


run_cli = load_vendored("ironmate_cli_args", "vendor/cli_args.py").run_cli


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def xprobe():
    return load_vendored("ironmate_xprobe", "vendor/xprobe.py")


@pytest.mark.parametrize("junit", [False, True])
def test_real_child_failure_evidence(tmp_path, junit, xprobe):
    """Real pytest producer; classification/redaction uses the shared importer."""
    (tmp_path / "test_controlled.py").write_text('''import sys
import pytest


@pytest.mark.parametrize("expected", ["SECRET_PARAM_ONE", "SECRET_PARAM_TWO"])
def test_wrong_expectation(expected):
    print("SECRET_STDOUT")
    print("SECRET_STDERR", file=sys.stderr)
    assert "actual" == expected, "SECRET_MESSAGE"

@pytest.fixture
def wrong_setup():
    assert "actual_setup" == "SECRET_SETUP"

def test_setup(wrong_setup): pass

def test_pass():
    assert "actual" == "actual"

@pytest.mark.skip(reason="SECRET_SKIP")
def test_skip(): pass
''', encoding="utf-8")
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    env.pop("PYTEST_ADDOPTS", None)
    command = [sys.executable, "-m", "pytest", "-q"]
    if junit:
        command += ["--junitxml=junit.xml", "-o", "junit_logging=all"]
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True,
                            text=True, timeout=30)
    directory = None
    destination = os.environ.get("FAILURE_EVIDENCE_DIR") if junit else None
    if destination:
        directory = ROOT / destination
        directory.mkdir(parents=True)  # Reject reuse rather than mix old evidence.
        (directory / "child-exit.json").write_text(
            json.dumps({"returncode": result.returncode}) + "\n", encoding="utf-8")
        if (tmp_path / "junit.xml").exists():
            shutil.copyfile(tmp_path / "junit.xml", directory / "junit.xml")
    if junit:
        raw = (tmp_path / "junit.xml").read_bytes()
        xml = raw.decode("utf-8")  # Original redaction sentinels only.
        report = xprobe.cases_from_junit(
            parse_xml_element(raw, max_bytes=1_000_000), repository="myon-bioinformatics/Ironmate",
            commit_sha=None, report_id="controlled-child")
        compact = xprobe.corpus_to_json(report["cases"], jsonl=True)
        if directory is not None:
            (directory / "failures.jsonl").write_text(compact, encoding="utf-8")
        assert report["truncated"] is False
        assert sorted((r["value"]["test"], r["value"]["kind"]) for r in report["cases"]) == [
            ("test_setup", "error"),
            ("test_wrong_expectation", "failure"),
            ("test_wrong_expectation", "failure")]
        assert all(r["context"]["commit_sha"] is None for r in report["cases"])
        assert all(token in xml for token in (
            "SECRET_PARAM_ONE", "SECRET_PARAM_TWO", "SECRET_MESSAGE",
            "SECRET_SETUP", "SECRET_STDOUT", "SECRET_STDERR"))
        assert "SECRET_" not in compact
        assert "Traceback" not in compact
    assert result.returncode == 1
    assert "2 failed, 1 passed, 1 skipped, 1 error" in result.stdout


@pytest.mark.parametrize("raw", [b"<testsuite>", b"<!DOCTYPE testsuite><testsuite/>", b"\xff"])
def test_junit_provider_rejects_invalid_xml(raw):
    with pytest.raises(ValueError):
        parse_xml_element(raw, max_bytes=1_000_000)


def test_junit_provider_relocation(xprobe):
    from runpy import run_path

    parser_path, classifier_path = "ironlib/xml_structure.py", "vendor/xprobe.py"
    files = {parser_path: parser_path, classifier_path: classifier_path}
    trials = [
        {"files": {name: "moved providers/" + name for name in files}},
        {"files": {**files, classifier_path: "vendor/renamed_probe.py"}},
        {
            "files": files,
            # The bounded parser has a simple function scope; the classifier
            # contains nested definitions outside xprobe's scoped-rename contract.
            "python_renames": {parser_path: {"root": "parsed_root"}},
            "python_rename_scopes": {parser_path: "parse_xml_element"},
        },
    ]
    before = {name: (ROOT / name).read_bytes() for name in files}
    observations = []
    raw = b'<testsuite><testcase name="a"><failure message="private"/></testcase></testsuite>'
    expected = [("a", "failure")]

    def observe(workspace, placements):
        # Only the declared staged provider files are loaded; no network or writes.
        assert set(placements) == {parser_path, classifier_path}
        observations.append(tuple(placements[name].relative_to(workspace).as_posix()
                                  for name in files))
        parser = run_path(str(placements[parser_path]))["parse_xml_element"]
        classifier = run_path(str(placements[classifier_path]))["cases_from_junit"]
        root = parser(raw, max_bytes=1_000_000)
        report = classifier(root)
        assert not report["truncated"]
        assert [(row["value"]["test"], row["value"]["kind"]) for row in report["cases"]] == expected
        with pytest.raises(TypeError):
            classifier(raw.decode("utf-8"))
        return json.dumps(report, sort_keys=True).encode("utf-8")

    receipts = xprobe.relocation_probe_batch(ROOT, trials, observe=observe)
    assert [receipt["baseline_reused"] for receipt in receipts] == [False, True, True]
    assert observations == [tuple(files), *(tuple(trial["files"].values()) for trial in trials)]
    for trial, receipt in zip(trials, receipts, strict=True):
        assert receipt["status"] == "pass", receipt
        assert receipt["candidate_attempted"]
        assert receipt["baseline_snapshot_sha256"] != receipt["candidate_snapshot_sha256"]
        assert receipt["baseline_sha256"] == receipt["relocated_sha256"]
        field = "contents_changed" if "python_renames" in trial else "relative_paths_changed"
        assert receipt["mutation_plan"][field] > 0
    assert before == {name: (ROOT / name).read_bytes() for name in files}


def _product_reports(collector):
    inputs = collector["with"]
    assert inputs["log-only"] == "${{ needs.ci-scope.outputs.product_changed == 'false' }}"
    expression = inputs["expected-reports"]
    prefix = "${{ needs.ci-scope.outputs.product_changed == 'false' && '[]' || '"
    suffix = "' }}"
    assert expression.startswith(prefix) and expression.endswith(suffix)
    return json.loads(expression[len(prefix):-len(suffix)])


def test_workflow_keeps_suite_failure_and_exact_reports(tmp_path):
    import yaml

    jobs = yaml.load((ROOT / '.github/workflows/ci.yml').read_text(),
                     Loader=yaml.BaseLoader)['jobs']
    steps = jobs['test']['steps']
    suite = next(s for s in steps if s.get('name') == 'Run default pytest suite (exclude heavy tests)')
    assert 'continue-on-error' not in jobs['test']
    assert all('continue-on-error' not in s for s in steps)
    assert suite['if'] == "${{ !cancelled() && steps.compile.outcome == 'success' }}"
    compile_index = next(i for i, s in enumerate(steps) if s.get('id') == 'compile')
    assert compile_index < steps.index(suite)
    # pytest already collects the vendor and repository-hygiene TestCase
    # classes. A separate unittest command would execute those cases twice.
    assert all('python -m unittest ' not in s.get('run', '') for s in steps)
    import tomllib
    config = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["nagoyaction"]["pytest"]
    assert config["marker"] == "not heavy and not network"
    assert suite["env"]["UV_PYTHON"] == "3.15"
    assert suite["run"].strip() == "uv run --locked --python 3.15 python -S build/nagoyaction/nagoyaction.py localci pytest --lane main --junitxml build/test-results/pytest-3.15.xml"
    assert config["suites"]["pptx-inspect"] == [
        'tests/test_tooling.py', 'tests/test_ironmate_junit_failure_identity.py',
        'tests/test_browser_slides.py', 'tests/test_marp_pptx.py', 'tests/test_ooxml.py',
        'tests/test_pptx_pipeline.py', 'tests/test_pptx_preview.py',
    ]
    assert all((ROOT / path).is_file() for path in config["suites"]["pptx-inspect"])
    # Use the exact checked-out provider when exercising this workflow in CI.
    driver = ROOT / "build/nagoyaction/nagoyaction.py"
    if driver.is_file():
        (tmp_path / "pytest.py").write_text(
            'import json, os, sys\nprint(json.dumps(sys.argv[1:]))\nsys.exit(int(os.environ["TEST_STATUS"]))\n'
        )
        for rc in (0, 1):
            for full, selected, targets in (
                ("", "", []), ("true", '["pptx-inspect"]', []), ("false", '["unknown"]', []),
                ("false", '["pptx-inspect"]', config["suites"]["pptx-inspect"]),
            ):
                env = dict(os.environ, PYTHONPATH=str(tmp_path), RUN_ALL=full, SELECTED_SUITES=selected,
                           UV_PYTHON=f"{sys.version_info.major}.{sys.version_info.minor}", TEST_STATUS=str(rc))
                result = subprocess.run([sys.executable, "-S", str(driver), "localci", "pytest", "--lane", "main",
                                         "--junitxml", str(tmp_path / "test.xml")],
                                        cwd=ROOT, env=env, timeout=15, capture_output=True, text=True)
                assert result.returncode == rc, result.stderr
                assert json.loads(result.stdout.splitlines()[-1]) == [
                    "-q", "-m", "not heavy and not network", *targets, f"--junitxml={tmp_path / 'test.xml'}",
                ]
    reports = []
    xml_runs = [s for s in steps if '--junitxml build/test-results/xml-observer-3.12.xml' in s.get('run', '')]
    assert len(xml_runs) == 1
    xml_run = xml_runs[0]
    assert 'uv run --isolated --locked --python 3.12 --no-default-groups --group stdlib-test --group codecs' in xml_run['run']
    assert '--junitxml build/test-results/xml-observer-3.12.xml' in xml_run['run']
    for name in ('Preserve raw suite JUnit', 'Preserve controlled child evidence',
                 'Preserve XML observer lower-version JUnit'):
        upload = next(s for s in steps if s.get('name') == name)
        assert upload['if'] == 'always()'
        assert upload['with']['if-no-files-found'] == 'error'
        path = upload['with']['path']
        reports.append(upload['with']['name'] + '/' +
                       ('junit.xml' if path.endswith('/') else Path(path).name))
    collector = jobs['failure-identity']
    assert collector['needs'] == ['ci-scope', 'test', 'marp-integration', 'actionlint', 'follow-main']
    assert collector['if'] == ("${{ !cancelled() && ((needs.ci-scope.outputs.product_changed != 'false') "
                               "&& github.event.schedule != '33 0-19,21-23 * * *' "
                               "|| contains(needs.*.result, 'failure')) }}")
    assert collector['with']['producer-failed'] == "${{ contains(needs.*.result, 'failure') }}"
    assert collector['permissions'] == {'contents': 'read', 'actions': 'read'}
    assert collector['uses'].endswith('@main')  # 🔁 own reusable workflows follow main
    marp_steps = jobs['marp-integration']['steps']
    install = next(s for s in marp_steps if s.get('name') == 'Install locked Marp CLI tools')
    assert '--ignore-scripts' in install['run']
    marp_upload = next(s for s in marp_steps if s.get('name') == 'Preserve Marp JUnit')
    assert marp_upload['if'] == 'always()'
    assert marp_upload['with']['if-no-files-found'] == 'error'
    assert marp_upload['with']['path'] == 'build/test-results/marp.xml'
    reports.append(marp_upload['with']['name'] + '/marp.xml')
    assert _product_reports(collector)[:len(reports)] == reports
    # The download pattern names exactly the expected artifacts: follow-main's candidate JUnit
    # (junit-follow-main-<attempt>, another checkout than commit-sha) is never an unexpected report.
    artifacts = [report.split('/')[0] for report in _product_reports(collector)]
    assert all(name.startswith('junit-') and ',' not in name for name in artifacts)
    assert collector['with']['artifact-pattern'] == 'junit-{' + ','.join(name[6:] for name in artifacts) + '}'
    assert jobs['follow-main']['with']['junit-report'] == 'true'
    assert not any(name.startswith('junit-follow-main') for name in artifacts)
    # The candidate's own collector runs only after a red follow-main and reads that attempt's report
    # under the candidate commit; it never joins the product reports above.
    candidate = jobs['follow-main-failure-identity']
    assert candidate['needs'] == ['follow-main']
    assert candidate['if'] == "${{ !cancelled() && contains(needs.*.result, 'failure') }}"
    assert candidate['permissions'] == collector['permissions']
    assert candidate['uses'] == collector['uses']
    assert candidate['with'] == {
        'expected-reports': """${{ format('["junit-follow-main-{0}/follow-main-junit.xml"]', github.run_attempt) }}""",
        'output-artifact': "${{ format('follow-main-failure-identity-{0}', github.run_attempt) }}",
        'producer-failed': collector['with']['producer-failed'],
        'commit-sha': '${{ needs.follow-main.outputs.tested-commit-sha }}',
    }


def test_setup_junit_runs_before_tests_and_is_collected():
    import yaml

    jobs = yaml.load((ROOT / ".github" / "workflows" / "ci.yml").read_text(),
                     Loader=yaml.BaseLoader)["jobs"]
    expected = []
    lanes = [
        ("test", "Run default pytest suite (exclude heavy tests)"),
        ("marp-integration", "Run real Markdown to Marp to PPTX and history integration"),
    ]
    for job, first_test in lanes:
        steps = jobs[job]["steps"]
        index = next(i for i, step in enumerate(steps) if step.get("name") == first_test)
        record, upload = steps[index - 2:index]
        assert record["name"] == "Record setup JUnit before tests"
        assert upload["name"] == "Preserve setup JUnit before tests"
        assert record["if"] == upload["if"] == "${{ !cancelled() }}"
        assert record["run"].endswith(" " + upload["with"]["path"])
        tracked = [step["id"] for step in steps[:index - 2] if "id" in step]
        outcomes = record["env"]["SETUP_OUTCOMES"].splitlines()
        if job == "test":
            assert outcomes.pop(0) == "Shared change detection=${{ needs.ci-scope.result }}"
            scope = jobs["ci-scope"]
            assert scope["uses"].endswith("/reusable-change-detection.yml@main")
            assert jobs[job]["needs"] == "ci-scope"
            assert steps[index]["env"]["RUN_ALL"] == "${{ needs.ci-scope.outputs.run_all }}"
            assert steps[index]["env"]["SELECTED_SUITES"] == "${{ needs.ci-scope.outputs.selected_suites }}"
        assert [line.partition(".outcome")[0].split("steps.", 1)[1]
                for line in outcomes] == tracked
        artifact = upload["with"]["name"]
        filename = Path(upload["with"]["path"]).name
        expected.append(artifact + "/" + filename)
    collector = jobs["failure-identity"]
    assert collector["needs"] == ["ci-scope", *(job for job, _ in lanes), "actionlint", "follow-main"]
    reports = _product_reports(collector)
    assert reports[-len(expected):] == expected


def test_failed_setup_is_imported_as_an_error(tmp_path, xprobe):
    result = tmp_path / "setup.xml"
    completed = run_cli(
        ROOT / "vendor/ci_setup_junit.py", "setup", str(result), "--suite-name", "setup",
        python_options=("-S",),
        env=dict(os.environ, SETUP_OUTCOMES="uv=success\nApt & fonts=failure\nbrowser=skipped\n"),
    )
    assert completed.returncode == 0, completed.stderr
    suite = parse_xml_element(result.read_bytes(), max_bytes=1_000_000)
    assert suite.attrib == dict(name="setup", tests="3", errors="1", failures="0", skipped="1")
    report = xprobe.cases_from_junit(
        suite, repository="myon-bioinformatics/Ironmate", commit_sha=None, report_id="setup"
    )
    assert [(case["value"]["test"], case["value"]["kind"]) for case in report["cases"]] == [
        ("Apt & fonts", "error")
    ]


def test_workflow_uses_locked_marp_tools():
    import yaml

    config = yaml.load((ROOT / '.github/workflows/ci.yml').read_text(),
                       Loader=yaml.BaseLoader)
    jobs = config['jobs']
    assert config['permissions'] == {'contents': 'read'}
    assert jobs['marp-integration']['permissions'] == {'contents': 'read'}
    marp_steps = jobs['marp-integration']['steps']
    npm_step = next(s for s in marp_steps if s.get('name') == 'Install pinned Node packages')
    install = next(s for s in marp_steps if s.get('name') == 'Install locked Marp CLI tools')
    assert npm_step['run'].strip() == 'npm ci'
    assert install['run'].strip() == 'npm ci --prefix scripts/marp-tools --ignore-scripts --no-audit --no-fund'
    assert marp_steps.index(npm_step) < marp_steps.index(install)
    assert 'continue-on-error' not in jobs['marp-integration']
    for step in marp_steps:
        assert 'continue-on-error' not in step
        if step.get('uses', '').startswith('actions/checkout@'):
            assert step['with']['persist-credentials'] == 'false'
        if step.get('uses', '').startswith('astral-sh/setup-uv@'):
            assert step['with']['save-cache'] == (
                "${{ github.event_name == 'push' && github.ref == 'refs/heads/main' }}"
            )
        for variable, binary in [('IRONMATE_MARP_BIN', 'marp'),
                                 ('IRONMATE_MMDC_BIN', 'mmdc')]:
            if variable in step.get('env', {}):
                assert step['env'][variable] == f'scripts/marp-tools/node_modules/.bin/{binary}'
                assert marp_steps.index(install) < marp_steps.index(step)
    render = next(s for s in marp_steps if s.get('name') == 'Run real Markdown to Marp to PPTX and history integration')
    assert render['env']['IRONMATE_RUN_MARP_INTEGRATION'] == '1'
    assert render['env']['IRONMATE_RUN_UNO_INTEGRATION'] == '1'
    # Reuse the same producer/consumer lane; do not run a second fixture generator.
    for step_id, repository, variable in (
        ('tracking_ont', 'OnTautoLogy', 'IRONMATE_TRACKING_ONT_ROOT'),
        ('tracking_tc', 'TalkCompress', 'IRONMATE_TRACKING_TC_ROOT'),
        ('tracking_dw', 'DRAgoWing', 'IRONMATE_TRACKING_DW_ROOT'),
    ):
        checkout = next(s for s in marp_steps if s.get('id') == step_id)
        assert checkout['with']['repository'] == f'myon-bioinformatics/{repository}'
        ref = checkout['with']['ref']
        assert ref == 'main'  # 🔁 own sources follow main
        assert render['env'][variable] == checkout['with']['path']
        assert marp_steps.index(checkout) < marp_steps.index(render)
        if step_id == 'tracking_ont':
            # Strict receipt parsing uses the provider's locked owner and loader.
            assert {
                'ontautology.py', 'examples/ironmate_tracking.py', 'ontautology_shared/',
                'tautolib/__init__.py', 'vendor/cli_args.py', 'vendor/json_structure.py',
            } <= set(checkout['with']['sparse-checkout'].splitlines())
        if step_id == 'tracking_dw':
            # Figure fences and history pages read through DRAgoWing's locked Ironmate readers and markdown.py.
            assert {
                'dragowing.py', 'dragolib/static_svg.py', 'dragolib/__init__.py',
                'vendor/cli_args/cli_args.py', 'vendor/ironmate/', 'vendor/markdown/markdown.py',
            } <= set(checkout['with']['sparse-checkout'].splitlines())
    for kind in ('pptx', 'xlsx', 'docx'):
        assert render['run'].count(f'tests/test_pptx_web_review_fixture.py::test_real_{kind}_tracking') == 1
    assert render['env']['IRONMATE_PPTX_REVIEW_OUT'] == 'build/test-results/pptx-web-review'
    assert render['env']['IRONMATE_MARP_BIN'].endswith('/.bin/marp')
    assert render['env']['IRONMATE_MMDC_BIN'].endswith('/.bin/mmdc')
    # Do not resolve Mermaid's Puppeteer peer (or anything else) to a floating latest release.
    tools = json.loads((ROOT / 'scripts/marp-tools/package.json').read_text())
    assert tools['dependencies']['puppeteer'] == '25.15.0'
    lock = json.loads((ROOT / 'scripts/marp-tools/package-lock.json').read_text())
    assert lock['packages']['']['dependencies'] == tools['dependencies']
    assert lock['packages']['node_modules/puppeteer']['version'] == '25.15.0'
    root_package = json.loads((ROOT / 'package.json').read_text())
    root_lock = json.loads((ROOT / 'package-lock.json').read_text())
    assert root_lock['packages']['node_modules/playwright']['version'] == root_package['devDependencies']['playwright']
    assert 'playwright' not in tools['dependencies']


def _assert_marp_sentinel_gate(text):
    # 🐺 Err-o-RoadRunner watches the one real conversion run; 🎭 NagoyAction gates the declared propositions on its observation.
    import yaml

    steps = yaml.load(text, Loader=yaml.BaseLoader)['jobs']['marp-integration']['steps']
    deps, facts = 'build/sentinel-deps', 'build/sentinel/sentinel-facts.json'
    suite = ('uv run --locked python -m pytest -q tests/test_marp_pptx.py tests/test_uno_roundtrip.py'
             ' tests/test_pptx_web_review_fixture.py::test_real_pptx_tracking'
             ' tests/test_pptx_web_review_fixture.py::test_real_xlsx_tracking'
             ' tests/test_pptx_web_review_fixture.py::test_real_docx_tracking'
             ' --junitxml=build/test-results/marp.xml')
    observed = "${{ !cancelled() && hashFiles('build/sentinel/sentinel-facts.json') != '' }}"
    run = next(i for i, s in enumerate(steps) if s.get('name') == 'Run real Markdown to Marp to PPTX and history integration')
    assert steps[run]['run'].strip() == (  # default --exit-mode child: the step's exit code is pytest's
        f'python -S {deps}/erroroadrunner/erroroadrunner.py run --timeout 300 --summary'
        f' --junit build/test-results/marp.xml --report-json build/sentinel/sentinel.json --facts-json {facts}'
        ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
        f' --expect "keeps_talking=longest_silence_seconds < 120" -- {suite}')
    # 🤝 The parent's shared action fetches the five providers and runs the gate; its own contents are pinned by the parent's tests.
    shared = 'myon-bioinformatics/myon-bioinformatics/.github/actions/sentinel@main'
    gate, junit = steps[run + 1:run + 3]
    assert gate['name'] == 'Gate and preserve the suite observation'
    assert gate['if'] == observed and 'continue-on-error' not in gate
    assert gate['uses'] == shared
    # Not junit-*: the collector's expected reports and artifact pattern stay exact. Defaults: build/sentinel-deps, build/sentinel.
    assert gate['with'] == {'stage': 'gate', 'scope': '${{ github.run_id }}/attempt-${{ github.run_attempt }}/marp',
                            'artifact': 'sentinel-marp'}
    assert junit['name'] == 'Preserve Marp JUnit' and junit['if'] == 'always()'
    callers = [i for i, s in enumerate(steps) if 'actions/sentinel@' in s.get('uses', '')]
    fetch = steps[callers[0]]
    assert callers == [callers[0], run + 1] and callers[0] < run
    assert fetch['name'] == 'Fetch the sentinel and its gate providers'
    assert fetch['uses'] == shared and fetch['with'] == {'stage': 'fetch'} and 'if' not in fetch and 'continue-on-error' not in fetch


def test_marp_suite_runs_under_the_sentinel_and_its_propositions_gate_the_job():
    text = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
    _assert_marp_sentinel_gate(text)
    assert 'build/' in (ROOT / '.gitignore').read_text(encoding='utf-8').splitlines()
    gate_if = ("      - name: Gate and preserve the suite observation\n"
               "        if: ${{ !cancelled() && hashFiles('build/sentinel/sentinel-facts.json') != '' }}")
    shared = '        uses: myon-bioinformatics/myon-bioinformatics/.github/actions/sentinel@main\n'
    for old, new in (
            (' --require "not_hung=hung == false"', ''),
            ('run --timeout 300 --summary', 'run --timeout 300 --summary --exit-mode signal'),
            (gate_if, gate_if + '\n        continue-on-error: true'),
            (gate_if, gate_if.replace('!cancelled() && ', '')),
            ('          stage: gate\n', '          stage: gate\n          observation: build/other\n'),
            ('/attempt-${{ github.run_attempt }}/marp\n', '/marp\n'),
            ('artifact: sentinel-marp', 'artifact: junit-sentinel-marp'),
            ('          --junitxml=build/test-results/marp.xml\n', '          --junitxml=build/test-results/marp.xml || true\n'),
            (shared + '        with:\n          stage: fetch\n', shared + '        with:\n          stage: gate\n'),
            ('          stage: fetch\n', '          stage: fetch\n          path: build/other-deps\n'),
            (shared + '        with:\n          stage: fetch\n', shared.replace('@main', '@v1') + '        with:\n          stage: fetch\n'),
            (shared + '        with:\n          stage: gate\n', shared.replace('@main', '@v1') + '        with:\n          stage: gate\n')):
        mutated = text.replace(old, new)
        assert mutated != text, old
        with pytest.raises(AssertionError):
            _assert_marp_sentinel_gate(mutated)


def test_locked_marp_tools_keep_security_overrides_scoped():
    tools = json.loads((ROOT / 'scripts/marp-tools/package.json').read_text())
    lock = json.loads((ROOT / 'scripts/marp-tools/package-lock.json').read_text())
    assert tools['dependencies']['@marp-team/marp-cli'] == '4.5.1'
    assert tools['dependencies']['@mermaid-js/mermaid-cli'] == '12.2.0'
    assert tools['overrides'] == {
        '@marp-team/marp-cli': {'puppeteer-core': '25.15.0'},
        '@marp-team/marp-core': {'katex': '0.18.10'},
    }
    packages = lock['packages']
    assert packages['']['dependencies'] == tools['dependencies']
    for name, version in (('puppeteer-core', '25.15.0'),
                          ('katex', '0.18.10'), ('zod', '4.6.7')):
        copies = [package for path, package in packages.items()
                  if path.endswith('/node_modules/' + name)
                  or path == 'node_modules/' + name]
        assert copies, f'{name} must remain in the verified toolchain'
        assert all(package['version'] == version for package in copies)
    assert not any(path == 'node_modules/basic-ftp'
                   or path.endswith('/node_modules/basic-ftp') for path in packages)
