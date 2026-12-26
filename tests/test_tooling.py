"""🧰 Tooling: shared nano_apt, CLI-only .cjs scripts, the CLI contract, known-vulnerability checks, parent tools and pins, repository hygiene and the vendored files."""

import hashlib
import json
import py_compile
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


from ironlib.vendor_loader import load_vendored


markdown = load_vendored("ironmate_markdown", "vendor/markdown.py")
run_cli = load_vendored("ironmate_cli_args", "vendor/cli_args.py").run_cli


# ═══ · shared nano_apt adoption ════════════════════════════════════════════════════════════════════════
# CCCC owns apt behavior and offline tests; parent governs vendor topology and pins.

def test_cccc_nano_apt_lock_identity_and_no_legacy_setup():
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    entry, = [item for item in lock["files"] if item["destination"] == "vendor/nano_apt.py"]
    source = (ROOT / entry["destination"]).read_bytes()
    assert entry["repository"] == "myon-bioinformatics/CaChereCyCle"
    assert entry["source"] == "ci/nano_apt.py"
    assert hashlib.sha256(source).hexdigest() == entry["sha256"]
    assert len(entry["commit"]) == len(entry["blob_sha"]) == 40
    assert entry["ref"] == "main"
    license, = [item for item in lock["files"]
                if item["destination"] == "vendor/CaChereCyCle-LICENSE"]
    assert license["repository"] == entry["repository"]
    assert license["commit"] == entry["commit"]
    assert license["source"] == "LICENSE"
    assert hashlib.sha256((ROOT / license["destination"]).read_bytes()).hexdigest() == license["sha256"]


def test_shared_apt_workflow_and_fail_closed_lists():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text())
    job = workflow["jobs"]["marp-integration"]
    assert job["runs-on"] == "ubuntu-26.04"
    assert job["timeout-minutes"] == 15
    steps = job["steps"]
    names = [step.get("name") for step in steps]
    restore = steps[names.index("Restore apt downloads (written only by main)")]
    install = steps[names.index("Install CI fonts and UNO via CCCC nano_apt")]
    save = steps[names.index("Save apt downloads (main only, when changed)")]
    assert names.index("Restore apt downloads (written only by main)") < names.index("Install CI fonts and UNO via CCCC nano_apt")
    assert restore["with"]["path"] == save["with"]["path"]
    assert restore["with"]["key"] == save["with"]["key"]
    assert restore["with"]["key"].startswith("apt-ubuntu2604-nano-marp-")
    assert restore["with"]["restore-keys"] == "apt-ubuntu2604-nano-marp-"
    assert "ubuntu2404" not in (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    assert install["timeout-minutes"] == 8
    assert install["shell"] == "bash"
    for expected in ("sudo python3 -S vendor/nano_apt.py",
                     "--list scripts/apt-ci-fonts.txt", "--list scripts/apt-ci-uno.txt",
                     "--install --strict", "--archives", "--github-output"):
        assert expected in install["run"]
    step_runs = [step.get("run", "") for step in steps]
    assert any("fc-match" in r for r in step_runs)
    assert any("soffice --version" in r for r in step_runs)
    assert "github.event_name == 'push'" in save["if"]
    assert "steps.apt_install.outputs.archives_changed == 'true'" in save["if"]
    assert all(not step.get("continue-on-error", False) for step in steps)
    for name, packages in (("apt-ci-fonts.txt", ["fonts-noto-cjk"]),
                           ("apt-ci-uno.txt", ["python3-uno", "libreoffice-impress"])):
        lines = (ROOT / "scripts" / name).read_text().splitlines()
        assert [line for line in lines if line and not line.startswith("#")] == packages
    assert any(s.get("env", {}).get("IRONMATE_RUN_UNO_INTEGRATION") == "1"
               and "tests/test_uno_roundtrip.py" in s.get("run", "") for s in steps)


def test_guide_brand_comes_from_cccc_not_local_inkscape():
    workflow = (ROOT / ".github/workflows/pages.yml").read_text()
    assert "guide_brand: Ironmate" in workflow
    assert "inkscape" not in workflow
    assert "studio/brand/icon-192.png=icon.png" not in workflow


def test_vendor_audit_only_runs_on_prs():
    path = ROOT / ".github/workflows/vendor-catalog-audit.yml"
    workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert set(workflow["jobs"]) == {"audit"}
    assert "follow-main" not in path.read_text(encoding="utf-8")
    assert workflow["jobs"]["audit"]["runs-on"] == "ubuntu-26.04"


# ═══ · cjs declarations ══════════════════════════════════════════════════════════════════════════════════
# 🧩 Ironmate ships no Node API: each repository *.cjs is a CLI script that runs on load,
# exports nothing and has no .d.cts.

def test_repository_cjs_files_are_cli_scripts_without_declarations():
    scripts = sorted(p for pattern in ("*.cjs", "scripts/*.cjs") for p in ROOT.glob(pattern))
    assert scripts, "scripts/exceljs_smoke.cjs is expected"
    for script_path in scripts:
        assert "module.exports" not in script_path.read_text(encoding="utf-8"), script_path.name
    assert not [p for pattern in ("*.d.cts", "scripts/*.d.cts") for p in ROOT.glob(pattern)]


# ═══ · cli contract ══════════════════════════════════════════════════════════════════════════════════════
# Real process runs for the shared CLI contract.
#
# Each case starts the tool the way a person or another program would, and checks
# the exit status, help text, and stderr. Success payloads stay in their existing
# shape. Fixable failures exit 2, name a next step, and do not print a traceback.

PY = sys.executable


def run(argv, *, stdin=None, timeout=30):
    return subprocess.run(
        argv, cwd=ROOT, input=stdin, capture_output=True, timeout=timeout, check=False,
    )


def test_help_exits_zero_and_names_json():
    commands = [
        [PY, '-S', 'ironmate.py', '--help'],
        [PY, '-S', 'ironmate.py', 'pipeline', '--help'],
        [PY, '-S', 'ironmate.py', 'inspect', '--help'],
        [PY, '-S', 'ironmate.py', 'tests', '--help'],
        [PY, '-S', 'ironmate.py', 'layout', '--help'],
        [PY, '-S', 'ironmate.py', 'replace', '--help'],
        [PY, '-S', 'ironmate.py', 'xlsx', '--help'],
        [PY, '-S', 'ironmate.py', 'xml', '--help'],
    ]
    for argv in commands:
        completed = run(argv)
        assert completed.returncode == 0, (argv, completed.stderr.decode())
        assert b'Traceback' not in completed.stderr
        text = completed.stdout.decode()
        assert '--help' in text or 'usage' in text.lower()


def test_fixable_failures_exit_2_without_a_traceback():
    missing = ROOT / 'no-such-ironmate.pptx'
    cases = [
        ([PY, '-S', 'ironmate.py'], b'ironmate.py:'),
        ([PY, '-S', 'ironmate.py', '--json'], b'"ok": false'),
        ([PY, '-S', 'ironmate.py', 'inspect', str(missing)], b'ironmate.py inspect:'),
        ([PY, '-S', 'ironmate.py', 'inspect', '--json', str(missing)], b'"ok": false'),
        ([PY, '-S', 'ironmate.py', 'replace', str(missing)], b'ironmate.py replace:'),
        ([PY, '-S', 'ironmate.py', 'xlsx', '-o', 'out.xlsx', 'missing.csv'], b'ironmate.py xlsx:'),
        ([PY, '-S', 'ironmate.py', 'pipeline'], b'provide exactly one'),
        ([PY, '-S', 'ironmate.py', 'pipeline', '--json'], b'"exit": 2'),
    ]
    for argv, needle in cases:
        completed = run(argv)
        assert completed.returncode == 2, (argv, completed.returncode, completed.stderr)
        assert needle in completed.stderr, (argv, completed.stderr)
        assert b'Traceback' not in completed.stderr
        assert b'hint:' in completed.stderr or b'"hint"' in completed.stderr


def test_test_catalog_lists_only_real_python_pytest_commands():
    listed = run([PY, '-S', 'ironmate.py', 'tests', 'list'])
    assert listed.returncode == 0, listed.stderr
    catalog = json.loads(listed.stdout)
    assert catalog['ok'] is True
    assert set(catalog) == {'ok', 'python'}  # No phantom Node/browser runner.
    assert catalog['python']['pytest'][1:3] == ['-m', 'pytest']
    assert 'not heavy and not network' in catalog['python']['pytest']
    assert catalog['python']['locked'] == [
        'uv', 'run', '--locked', 'python', '-m', 'pytest', '-q', '-m', 'not heavy and not network'
    ]
    for path in ('tests/test_browser_slides.py', 'tests/test_studio.py'):
        assert (ROOT / path).is_file(), path
    source = (ROOT / 'ironlib/ironmate_tests.py').read_text(encoding='utf-8')
    assert 'slides_browser.cjs' not in source
    text = run([PY, '-S', 'ironmate.py', 'tests', 'list', '--text'])
    assert text.returncode == 0, text.stderr
    assert text.stdout.decode().splitlines() == [
        ' '.join(catalog['python']['pytest']),
        ' '.join(catalog['python']['locked']),
    ]
    retired = run([PY, '-S', 'ironmate.py', 'tests', 'run', 'slides-browser'])
    assert retired.returncode == 2 and b'Traceback' not in retired.stderr


# ═══ · parent tools ══════════════════════════════════════════════════════════════════════════════════════
# Exact byte verification of adopted parent tools.

__all__ = []

import hashlib, json, subprocess, sys
VENDOR = ROOT / "vendor"


def test_parent_tools_match_recorded_bytes():
    entries = json.loads((ROOT / "vendor.lock.json").read_text())["files"]
    for entry in entries:
        if entry["repository"] == "myon-bioinformatics/myon-bioinformatics":
            data = (ROOT / entry["destination"]).read_bytes()
            assert hashlib.sha256(data).hexdigest() == entry["sha256"]
            assert hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() == entry["blob_sha"]


def test_unused_parent_tools_are_not_vendored():
    retired = {"vendor/ci_status.py", "vendor/gh_workflow.py", "vendor/vendor_stage.py",
               "vendor/gh_ops.py", "vendor/nvd_nist_known_vulns.py",
               "vendor/nvd_nist_known_vulns-LICENSE", "tests/fixtures/nvd_summary.jsonl"}
    assert retired.isdisjoint({entry["destination"] for entry in _lock_files()})
    assert all(not (ROOT / name).exists() for name in retired)


# ═══ · parent workflow pins ══════════════════════════════════════════════════════════════════════════════
# Local rollout contract; adopted vendor locks are deliberately independent.

PARENT = "myon-bioinformatics/myon-bioinformatics"
PARENT_WORKFLOW_PIN = "main"  # 🔁 own sources follow main (2026-11-28)


def test_parent_workflow_references_use_reviewed_rollout_commit():
    pins = []
    for path in sorted((ROOT / ".github/workflows").glob("*")):
        if path.suffix not in (".yml", ".yaml"):
            continue
        text = path.read_text(encoding="utf-8")
        # Capture mutable and shortened references too, rather than ignoring them.
        pins.extend(re.findall(r"uses:\s*['\"]?" + re.escape(PARENT) + r"/[^\s@'\"]+@([^\s'\"]+)", text))
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if re.fullmatch(r"\s+repository:\s*['\"]?" + re.escape(PARENT) + r"['\"]?\s*", line):
                block = lines[i + 1:i + 12]
                if any(re.fullmatch(r"\s+path:\s*['\"]?\.vendor-sync-tools['\"]?\s*", item) for item in block):
                    continue
                refs = [re.fullmatch(r"\s+ref:\s*(.+?)\s*$", item) for item in block]
                ref_match = next((m for m in refs if m), None)
                if ref_match is None:
                    pins.append(None)
                    continue
                ref = ref_match.group(1).strip().strip("'").strip('"')
                if "${{" in ref:
                    continue
                pins.append(ref)
    assert pins, "shared parent references must remain observable"
    assert set(pins) == {PARENT_WORKFLOW_PIN}, pins


# ═══ · repository hygiene ════════════════════════════════════════════════════════════════════════════════
# Repository-wide source hygiene checks.

EXCLUDED_PARTS = {
    ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", "build", "dist",
}


def repository_python_sources():
    """Prefer tracked sources; fall back for source archives without Git."""
    try:
        result = subprocess.run(
            ["git", "ls-files", "*.py"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        return sorted(
            path
            for path in ROOT.rglob("*.py")
            if not EXCLUDED_PARTS.intersection(path.relative_to(ROOT).parts)
        )
    return [ROOT / line for line in result.stdout.splitlines() if line]


DEPENDENCY_MANIFESTS = ("pyproject.toml",)
_DEPENDENCY_CAP = re.compile(r"(==|<=|~=|(?<!>)<(?!=))")


def dependency_cap_failures(text):
    """Flag exact pins and upper bounds on dependency lines."""
    failures = []
    for number, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0]
        if _DEPENDENCY_CAP.search(code):
            failures.append(number)
    return failures


def workflow_structure_escape_failures(text):
    """Find #42-style escaped newlines that splice YAML list entries."""
    failures = []
    for number, line in enumerate(text.splitlines(), 1):
        if re.search(r'^\s*-\s+["\'][^"\']+["\']\\n\s+-\s+', line):
            failures.append(number)
    return failures


class RepositoryHygieneTest(unittest.TestCase):
    def test_repository_python_files_compile(self):
        sources = repository_python_sources()
        self.assertTrue(sources, "no Python sources discovered")
        failures = []
        with tempfile.TemporaryDirectory() as directory:
            cache_root = Path(directory)
            for path in sources:
                relative = path.relative_to(ROOT)
                cache = cache_root / relative.with_suffix(".pyc")
                cache.parent.mkdir(parents=True, exist_ok=True)
                try:
                    py_compile.compile(str(path), cfile=str(cache), doraise=True)
                except py_compile.PyCompileError as exc:
                    failures.append(f"{relative}: {exc.msg}")
        self.assertEqual(failures, [], "\n".join(failures))

    def test_workflow_files_have_no_spliced_list_entries(self):
        """Catch the exact #42 list-entry corruption without banning valid \\n data."""
        failures = []
        for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
            for number in workflow_structure_escape_failures(path.read_text(encoding="utf-8")):
                failures.append(f"{path.relative_to(ROOT)}:{number}: escaped newline joins list entries")
        self.assertEqual(failures, [], "\n".join(failures))

    def test_workflow_structure_escape_detector_is_narrow(self):
        # One backslash + n is the #42 corruption: two YAML list entries were spliced.
        broken = '      - "a.py"\\n      - "b.py"'
        # Two backslashes are different data and must not be confused with that corruption.
        double_backslash = '      - "a.py"\\\\n      - "b.py"'
        legitimate = "      run: printf 'a\\\\nb'"
        self.assertEqual(workflow_structure_escape_failures(broken), [1])
        self.assertEqual(workflow_structure_escape_failures(double_backslash), [])
        self.assertEqual(workflow_structure_escape_failures(legitimate), [])

    def test_python_dependency_manifests_keep_lower_bounds_only(self):
        failures = []
        for relative in DEPENDENCY_MANIFESTS:
            for number in dependency_cap_failures((ROOT / relative).read_text(encoding="utf-8")):
                failures.append(f"{relative}:{number}: exact pin or upper bound")
        for path in sorted((ROOT / ".github" / "workflows").glob("*.y*ml")):
            if "pip install" in path.read_text(encoding="utf-8"):
                failures.append(f"{path.relative_to(ROOT)}: pip install")
        self.assertEqual(failures, [], "\n".join(failures))
        for relative in (
            ".github/workflows/ci.yml",
            ".github/workflows/pptx-review.yml",
        ):
            text = (ROOT / relative).read_text(encoding="utf-8")
            self.assertIn("astral-sh/setup-uv@36300bab3f61b84e19f32b6bd26b7897f3c7e951 # v10.4.2", text)
            self.assertIn("uv run --locked ", text)

    def test_dependency_cap_detector_accepts_lower_bounds(self):
        self.assertEqual(dependency_cap_failures('pillow>=10\npytest>=8\n'), [])
        self.assertEqual(dependency_cap_failures("pillow>=10,<13"), [1])
        self.assertEqual(dependency_cap_failures("playwright==1.63.0"), [1])
        self.assertEqual(dependency_cap_failures("pypdf>=6,<7"), [1])
        self.assertEqual(dependency_cap_failures("numpy~=1.26"), [1])
        self.assertEqual(dependency_cap_failures("numpy<=2"), [1])

    def test_repository_python_sources_falls_back_without_git(self):
        with mock.patch("tests.test_tooling.subprocess.run", side_effect=FileNotFoundError):
            sources = repository_python_sources()
        self.assertIn(ROOT / "tests" / "test_tooling.py", sources)
        self.assertTrue(all(path.suffix == ".py" for path in sources))


# ═══ · vendor automation ═════════════════════════════════════════════════════════════════════════════════
# Regression checks for vendor verification CI wiring.

WORKFLOW = ".github/workflows/ci.yml"


def _workflow(workflow=WORKFLOW):
    import yaml

    return yaml.load((ROOT / workflow).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _lock_files(root=ROOT):
    lock = json.loads((root / "vendor.lock.json").read_text(encoding="utf-8"))
    assert lock["schema"] == "vendor-lock/1"
    return lock["files"]


def test_vendor_ci_verifies_lock_without_auto_updates():
    ci = _workflow()
    assert {"push", "pull_request"} <= set(ci["on"])
    assert "workflow_dispatch" not in ci["on"]
    # 🔁 The schedule only adds the shared follow-main; the test job still verifies, never updates.
    assert ci["jobs"]["follow-main"]["if"] == "github.event_name == 'schedule'"
    assert ci["jobs"]["follow-main"]["uses"].endswith("/reusable-follow-main.yml@main")
    # One canonical command (declarative RFP): the default suite after npm ci, as the test job runs it.
    assert ci["jobs"]["follow-main"]["with"]["check"] == (
        'python -S scripts/ci_checks.py run-default-pytest --npm-ci --junitxml "$RUNNER_TEMP/follow-main-junit.xml"')
    assert ci.get("permissions", {"contents": "read"}) == {"contents": "read"}
    jobs = ci["jobs"]
    assert "resolve-vendor" not in jobs
    assert "test-locked" not in jobs
    job = jobs["test"]
    assert job["permissions"] == {"contents": "read"}
    assert "continue-on-error" not in job
    steps = job["steps"]
    text = (ROOT / WORKFLOW).read_text(encoding="utf-8")
    assert "vendor_sync.py promote" not in text
    assert "vendor_sync.py update" not in text
    assert "sync_vendor_provenance" not in text
    assert not any("vendor_sync.py check" in s.get("run", "") for s in steps)
    recreations = [i for i, s in enumerate(steps) if "vendor_sync.py recreate" in s.get("run", "")]
    assert len(recreations) == 1
    recreate = recreations[0]
    tests = [i for i, s in enumerate(steps) if "pytest " in s.get("run", "")]
    assert tests and recreate < min(tests)
    assert steps[recreate]["run"] == "python -S .vendor-sync-tools/tools/vendor_sync.py recreate --manifest vendor.lock.json"
    setup = next(s for s in steps if s.get("name") == "Record setup JUnit before tests")
    assert "steps.recreate_vendor.outcome" in setup["env"]["SETUP_OUTCOMES"]
    assert "steps.verify_vendor.outcome" not in setup["env"]["SETUP_OUTCOMES"]
    pins = [
        s["with"]["ref"]
        for s in steps
        if s.get("with", {}).get("repository") == "myon-bioinformatics/myon-bioinformatics"
    ]
    assert pins == ["${{ steps.parent-vendor-tools.outputs.sha }}"]
    for step in steps:
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] == "false"
        assert not any(x in step.get("run", "") for x in ("|| true", "|| :", "set +e", "git push", "git commit", "gh pr"))
        assert "continue-on-error" not in step
    assert not any(x in text for x in ("secrets.", "VENDOR_UPDATE_TOKEN", "VENDOR_UPDATES_ENABLED", "GH_TOKEN"))


def test_canonical_vendor_evidence_membership_is_derived_from_lock():
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    destinations = [entry["destination"] for entry in lock["files"]]
    assert len(destinations) == len(set(path.casefold() for path in destinations))
    locked = sorted(["vendor.lock.json", *destinations], key=lambda p: (p.casefold(), p))
    assert set(locked) == {"vendor.lock.json", *(entry["destination"] for entry in lock["files"])}
    assert all((ROOT / path).is_file() for path in locked)


def test_parent_vendor_sync_checkout_resolves_parent_main_at_runtime():
    # The Python tests workflow resolves parent main to one SHA first, so the whole run uses one parent commit.
    text = (ROOT / WORKFLOW).read_text(encoding="utf-8")
    steps = _workflow()["jobs"]["test"]["steps"]
    resolve = next(i for i, s in enumerate(steps) if s.get("id") == "parent-vendor-tools")
    fetch = next(
        i
        for i, s in enumerate(steps)
        if s.get("with", {}).get("repository") == "myon-bioinformatics/myon-bioinformatics"
    )
    assert resolve < fetch
    assert steps[resolve]["run"] == 'python -S vendor/gh_identity.py repo-identity myon-bioinformatics/myon-bioinformatics --expected-id 638801160 --expected-branch main --head-only --github-output "$GITHUB_OUTPUT"'
    assert steps[resolve]["env"] == {"GITHUB_TOKEN": "${{ github.token }}"}
    assert "steps.parent-vendor-tools.outputs.sha" in text
    assert "974da5eb9593df652b132e4b0f1a679f67422566" not in text
    assert "14ef53c8316015d1350e62ff9cce3301103e65a7" not in text


def test_vendor_catalog_audit_resolves_parent_main_at_runtime():
    path = ROOT / ".github/workflows/vendor-catalog-audit.yml"
    text = path.read_text(encoding="utf-8")
    assert "26c442bc51b8a2837fe2556782b2937f396932af" not in text
    assert 'python -S vendor/gh_identity.py repo-identity myon-bioinformatics/myon-bioinformatics --expected-id 638801160 --expected-branch main --head-only --github-output "$GITHUB_OUTPUT"' in text
    assert "GITHUB_TOKEN" in text
    assert "steps.parent-vendor-tools.outputs.sha" in text
    assert "octolytics" not in text


def test_workflow_stages_locked_vendor_evidence(tmp_path):
    lock_path = tmp_path / "vendor.lock.json"
    shutil.copyfile(ROOT / "vendor.lock.json", lock_path)
    for entry in _lock_files():
        dest = tmp_path / entry["destination"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / entry["destination"], dest)
    tools = ROOT / ".vendor-sync-tools" / "tools"  # the parent checkout ci.yml makes
    if not (tools / "vendor_stage.py").is_file():
        pytest.skip("parent vendor tools checkout not present")
    steps = _workflow()["jobs"]["test"]["steps"]
    stage = next(s for s in steps if s.get("name") == "Stage canonical vendor evidence")
    assert stage["if"] == "always()"
    command = stage["run"].replace(
        "python -S .vendor-sync-tools/tools/vendor_stage.py",
        shlex.quote(sys.executable) + " -S " + shlex.quote(str(tools / "vendor_stage.py")),
    )
    result = subprocess.run(
        [shutil.which("bash"), "-e", "-c", command],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    output = tmp_path / "build/vendor-evidence-test"
    meta = json.loads((output / "vendor-evidence.json").read_text())
    sources = {"vendor.lock.json"} | {e["destination"] for e in _lock_files()}
    assert set(meta["locked"]) == sources and meta["runtime"] == []
    assert set(meta["sha256"]) == sources
    expected = sources | {"vendor-evidence.json"}
    assert {p.relative_to(output).as_posix() for p in output.rglob("*") if p.is_file()} == expected
    for name in sources:
        data = (output / name).read_bytes()
        assert data == (tmp_path / name).read_bytes()
        assert hashlib.sha256(data).hexdigest() == meta["sha256"][name]


# Parent catalog is acquired at the resolved parent SHA by the existing audit.
def test_catalog_is_parent_owned_and_adopted_lock_is_explicit():
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    assert lock["schema"] == "vendor-lock/1"
    assert lock["files"]
    locked = {(entry["repository"], entry["source"]) for entry in lock["files"]}
    assert ("myon-bioinformatics/cli_args", "cli_args.py") in locked
    assert len({entry["destination"].casefold() for entry in lock["files"]}) == len(lock["files"])
    retired = {"myon-bioinformatics/LINENotifyAPI_Template", "myon-bioinformatics/niconicoSearchAPI_Template",
               "myon-bioinformatics/scapy_GUI_for_Beginners", "myon-bioinformatics/python3nmap_GUI_for_Beginners"}
    assert not any(entry["repository"] in retired for entry in lock["files"])
    assert ("myon-bioinformatics/Aoi", "scripts/fetch_module.py") in locked
    assert ("myon-bioinformatics/Aoi", "LICENSE") in locked


# ═══ · vendor integrity ══════════════════════════════════════════════════════════════════════════════════
# Check every retained source and license against the consumer lock.

def test_all_locked_files_match_recorded_identity():
    root = Path(__file__).resolve().parents[1]
    lock = json.loads((root / "vendor.lock.json").read_text())
    assert lock["schema"] == "vendor-lock/1"
    for entry in lock["files"]:
        path = root / entry["destination"]
        assert not path.is_symlink(), entry["destination"]
        data = path.read_bytes()
        blob = b"blob " + str(len(data)).encode() + b"\0" + data
        assert hashlib.sha1(blob).hexdigest() == entry["blob_sha"], entry["destination"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["destination"]


# ═══ · vendor lock ═══════════════════════════════════════════════════════════════════════════════════════

def test_vendor_lock_matches_checked_in_bytes() -> None:
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    assert lock["schema"] == "vendor-lock/1"
    for entry in lock["files"]:
        # 🔁 own rows follow main (commit = the main last placed); any other row pins ref == commit
        assert re.fullmatch(r"[0-9a-f]{40}", entry["commit"]), entry["destination"]
        own = entry["repository"].startswith("myon-bioinformatics/")
        assert entry["ref"] == entry["commit"] or (own and entry["ref"] == "main"), entry["destination"]
        data = (ROOT / entry["destination"]).read_bytes()
        blob = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
        assert blob == entry["blob_sha"], entry["destination"]
        assert hashlib.sha256(data).hexdigest() == entry["sha256"], entry["destination"]


# ═══ · vendor markdown nul ═══════════════════════════════════════════════════════════════════════════════
# Upstream markdown#62 regressions through Ironmate's vendored emitter.

@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("keep \x00PH0\x00 here and `code`", "<p>keep \ufffdPH0\ufffd here and <code>code</code></p>\n"),
        ("only \x00PH0\x00 text", "<p>only \ufffdPH0\ufffd text</p>\n"),
        ("```\n\x00\n```", "<pre><code>\ufffd\n</code></pre>\n"),
    ],
)
def test_vendored_markdown_and_web_ui_replace_input_nul(source, expected):
    html = markdown.markdown_to_html(source)
    assert html == expected
    assert "\x00" not in html

    document = markdown.markdown_to_pswb_v1(source)
    assert expected in document
    assert "\x00" not in document


# ═══ · vendor mermaid bridge ═════════════════════════════════════════════════════════════════════════════
# Contract tests for reusing vendor Markdown's opaque Mermaid helpers.

def test_mermaid_and_pipeline_share_canonical_markdown():
    from ironlib import pptx_pipeline

    assert markdown is load_vendored("ironmate_markdown", "vendor/markdown.py")
    assert pptx_pipeline.markdown_table_to_rows is markdown.markdown_table_to_rows
    assert Path(markdown.__file__).resolve() == ROOT / "vendor/markdown.py"
    assert "ironmate_vendor_markdown" not in sys.modules


def test_mermaid_flowchart_roundtrip_without_custom_parser():
    source = 'flowchart LR\n  A["Box A"] --> B["Box B"]\n  B --> C["Box C"]'
    fenced = markdown.mermaid_block(source)
    assert markdown.extract_mermaid_blocks(fenced) == [source]
    assert fenced.count("mermaid") == 1


def test_mermaid_opaque_source_does_not_claim_editable_pptx():
    source = 'flowchart RL\n  C["Box C"] --> A["Box A"]'
    fenced = markdown.mermaid_block(source)
    assert markdown.extract_mermaid_blocks(fenced) == [source]
    # Mermaid edges are diagram source, not a PPTX edge-anchor contract.
    assert "RL" in fenced and "C" in fenced


# ═══ · vendor modules ════════════════════════════════════════════════════════════════════════════════════
# Integration checks for pinned vendored sibling utilities.

class VendorModuleIntegrationTest(unittest.TestCase):
    def test_vendor_markdown_smoke(self):
        self.assertTrue(hasattr(markdown, "markdown_to_pswb_v1"))
        html = markdown.markdown_to_pswb_v1(
            "# Hello\n",
            title="Ironmate",
            theme="modern",
        )
        self.assertIn('class="ui-page"', html)
        self.assertIn('class="ui-panel"', html)

    def test_generated_consumer_examples_remain_text_safe(self):
        markdown_html = markdown.markdown_to_pswb_v1(
            "body",
            title="<unsafe>",
        )
        ascii_html = markdown.markdown_to_pswb_v1(
            markdown.code_block("<unsafe> & text", "text"),
            title="<ascii>",
        )
        self.assertIn("&lt;unsafe&gt;", markdown_html)
        self.assertNotIn("<unsafe>", markdown_html)
        self.assertIn("&lt;unsafe&gt; &amp; text", ascii_html)
        self.assertIn("&lt;ascii&gt;", ascii_html)


# ═══ · canonical xprobe lock ═══════════════════════════════════════════════════════════════════════════

def test_xprobe_lock_follows_canonical_source_and_license():
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    entry, = [item for item in lock["files"] if item["destination"] == "vendor/xprobe.py"]
    license_entry, = [item for item in lock["files"]
                      if item["destination"] == "vendor/xprobe-LICENSE"]
    assert (entry["repository"], entry["source"]) == ("myon-bioinformatics/xprobe", "xprobe.py")
    assert (license_entry["repository"], license_entry["source"]) == (entry["repository"], "LICENSE")
    assert re.fullmatch(r"[0-9a-f]{40}", entry["commit"])
    assert entry["ref"] == license_entry["ref"] == "main"  # 🔁 own sources follow main
    assert entry["commit"] == license_entry["commit"]


if __name__ == "__main__":
    unittest.main()


def test_vendor_loader_delegates_exact_source_and_failure_cleanup(tmp_path, monkeypatch):
    provider = load_vendored("ironmate_cli_args", "vendor/cli_args.py")
    name = "ironmate_cli_args_loader_regression"
    monkeypatch.delitem(sys.modules, name, raising=False)
    first = tmp_path / "first.py"
    second = tmp_path / "second.py"
    first.write_text("VALUE = 7\n", encoding="utf-8")
    second.write_text("raise RuntimeError('broken')\n", encoding="utf-8")
    try:
        module = load_vendored(name, first)
        assert module is provider.load_vendored(name, first)
        assert module.VALUE == 7
        with pytest.raises(ImportError, match="another source"):
            load_vendored(name, second)
        sys.modules.pop(name)
        with pytest.raises(RuntimeError, match="broken"):
            load_vendored(name, second)
        assert name not in sys.modules
    finally:
        sys.modules.pop(name, None)

def test_office_has_one_executable_cli_entry():
    import ast
    from ironmate import SUBCOMMANDS

    for command, (module, _description) in SUBCOMMANDS.items():
        # No module named: the entry is ironmate.py's own _COMMAND (the structure modules consumers copy carry no CLI).
        path = ROOT / (module.replace(".", "/") + ".py") if module else ROOT / "ironmate.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.If) and module:
                assert "__package__" not in ast.unparse(node.test)
                assert "__main__" not in ast.unparse(node.test)
        if not module:
            assert any(isinstance(node, ast.FunctionDef) and node.name == f"_{command}" for node in tree.body), command
        result = run([PY, "-S", "ironmate.py", command, "--help"])
        assert result.returncode == 0, result.stderr
        assert f"ironmate.py {command}".encode() in result.stdout


def test_copied_structure_modules_carry_no_command_entry():
    """📦 What other repositories copy stays a library: no main() that needs Ironmate's CLI parts, no ironmate_cli import."""
    import ast

    for name in ("json_structure", "xml_structure", "mathml"):
        source = (ROOT / "ironlib" / f"{name}.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        assert not [node.name for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in ("main", "_main")], name
        assert "ironmate_cli" not in source, name


def test_mathml_is_callable_from_the_one_entry(tmp_path):
    """🧮 What consumers pin as a module is also a command: `ironmate.py mathml` (and `olnm ironmate mathml`)."""
    source = tmp_path / "half.xml"
    source.write_text("<math><mfrac><mi>a</mi><mn>2</mn></mfrac></math>", encoding="utf-8")
    markup = run([PY, "-S", "ironmate.py", "mathml", "html", str(source)])
    assert markup.returncode == 0, markup.stderr
    assert markup.stdout.decode() == ('<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
                                      "<mfrac><mi>a</mi><mn>2</mn></mfrac></math>\n")
    assert run([PY, "-S", "ironmate.py", "mathml", "text", str(source)]).stdout.decode() == "a/2\n"
    line = run([PY, "-S", "ironmate.py", "mathml", "line", "-"], stdin="x^2 + 1/2\n".encode())
    assert line.returncode == 0 and b"<msup><mi>x</mi><mn>2</mn></msup>" in line.stdout and b"<mfrac>" in line.stdout
    out = tmp_path / "out.xml"
    assert run([PY, "-S", "ironmate.py", "mathml", "html", str(source), "-o", str(out)]).returncode == 0
    assert out.read_text(encoding="utf-8") == markup.stdout.decode()
    assert run([PY, "-S", "ironmate.py", "mathml", "html", str(source), "-o", str(out)]).returncode != 0   # never over an existing file
    refused = run([PY, "-S", "ironmate.py", "mathml", "html", "-", "--json"], stdin=b"<math><script>x</script></math>")
    assert refused.returncode == 2 and refused.stdout == b"" and b'"error": "unsupported MathML element"' in refused.stderr
    assert run([PY, "-S", "ironmate.py", "mathml", "html", "-"], stdin=b"<math>" + b"<mi>x</mi>" * 2000 + b"</math>").returncode == 2
