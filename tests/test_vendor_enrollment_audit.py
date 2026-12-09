"""Candidate generation respects owner policy and never mutates adopted locks."""
import importlib.util, json, os, subprocess, sys, types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def module(monkeypatch):
    parent = types.ModuleType('vendor_sync')
    calls = []
    def inspect(repo, commit, source):
        calls.append((repo, commit, source))
        return dict(repository=repo, commit=commit, source=source,
                    blob_sha='b' * 40, sha256='c' * 64)
    parent.inspect_source = inspect
    # The parent catalog policy is real; source acquisition and low-level
    # lock/path/hex checks belong to the separately tested vendor_sync boundary.
    parent.validate = lambda lock: lock
    parent._path = lambda path: path
    parent._hex = lambda value, size: value
    monkeypatch.setitem(sys.modules, 'vendor_sync', parent)
    spec = importlib.util.spec_from_file_location('vendor_catalog', ROOT / 'vendor/vendor_catalog.py')
    catalog = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(catalog)
    monkeypatch.setitem(sys.modules, 'vendor_catalog', catalog)
    spec = importlib.util.spec_from_file_location('audit_under_test', ROOT / 'scripts/vendor_enrollment_audit.py')
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result, calls


def run_audit(tmp_path, monkeypatch, tools):
    audit, calls = module(monkeypatch)
    catalog = tmp_path / 'catalog.json'
    lock = tmp_path / 'lock.json'
    catalog.write_text(json.dumps(dict(schema='vendor-catalog/1', tools=[dict(reason='test recommendation', **tool) for tool in tools])))
    lock.write_text(json.dumps(dict(schema='vendor-lock/1', files=[])))
    original = lock.read_bytes()
    rows = audit.audit(catalog, lock, tmp_path / 'out')
    assert lock.read_bytes() == original
    proposed = json.loads((tmp_path / 'out/proposed-vendor.lock.json').read_text())
    return rows, proposed, calls


@pytest.mark.parametrize("source", [None, "", " tool.py"])
def test_missing_or_invalid_source_rejected_before_lookup(tmp_path, monkeypatch, source):
    audit, calls = module(monkeypatch)
    catalog = tmp_path / "catalog.json"
    lock = tmp_path / "lock.json"
    tool = dict(repository="example/tool", commit="a" * 40, reason="test recommendation")
    if source is not None:
        tool["source"] = source
    catalog.write_text(json.dumps(dict(schema="vendor-catalog/1", tools=[tool])))
    lock.write_text(json.dumps(dict(schema="vendor-lock/1", files=[])))
    original = lock.read_bytes()
    with pytest.raises(ValueError, match="source required"):
        audit.audit(catalog, lock, tmp_path / "out")
    assert not calls and not (tmp_path / "out").exists()
    assert lock.read_bytes() == original


def test_retired_parent_sync_is_not_reenrolled(tmp_path, monkeypatch):
    rows, proposed, calls = run_audit(tmp_path, monkeypatch, [dict(
        repository='myon-bioinformatics/myon-bioinformatics', source='vendor_sync.py',
        commit='a' * 40, default_enrollment=dict(enrollment='skipped', reason='parent_managed_tool'))])
    assert rows[0]['status'] == 'skipped_policy'
    assert rows[0]['reason'] == 'parent_managed_tool'
    assert proposed['files'] == [] and calls == []


def test_eligible_candidate_is_pinned_and_separate(tmp_path, monkeypatch):
    rows, proposed, calls = run_audit(tmp_path, monkeypatch, [dict(
        repository='example/tool', source='tool.py', commit='a' * 40,
        default_enrollment=dict(enrollment='enrolled', reason='explicit_test'))])
    assert rows[0]['status'] == 'verified_candidate'
    assert len(calls) == len(proposed['files']) == 2
    assert all(x['ref'] == x['commit'] == 'a' * 40 for x in proposed['files'])


def test_consumer_skip_overrides_default(tmp_path, monkeypatch):
    rows, proposed, calls = run_audit(tmp_path, monkeypatch, [dict(
        repository='example/tool', source='tool.py', commit='a' * 40,
        default_enrollment=dict(enrollment='enrolled', reason='explicit_test'),
        consumers={'myon-bioinformatics/Ironmate': dict(enrollment='skipped', reason='not_used')})])
    assert rows[0]['status'] == 'skipped_policy'
    assert proposed['files'] == [] and calls == []


def test_unregistered_recommendation_is_not_implicitly_enrolled(tmp_path, monkeypatch):
    rows, proposed, calls = run_audit(tmp_path, monkeypatch, [dict(
        repository='example/tool', source='tool.py', commit='a' * 40)])
    assert rows[0]['status'] == 'skipped_policy'
    assert rows[0]['reason'] == 'explicit_consumer_only'
    assert proposed['files'] == [] and calls == []


def test_multiple_explicit_sources_share_one_verified_license(tmp_path, monkeypatch):
    rows, proposed, calls = run_audit(tmp_path, monkeypatch, [
        dict(repository='example/tool', source=source, commit='a' * 40,
             default_enrollment=dict(enrollment='enrolled', reason='explicit_test'))
        for source in ('tool.py', 'extra.py')])
    assert [r['status'] for r in rows] == ['verified_candidate', 'verified_candidate']
    assert [item['source'] for item in proposed['files']] == ['tool.py', 'LICENSE', 'extra.py']
    assert len(calls) == 3


def test_workflow_compares_adopted_lock_before_candidate_enrollment():
    import yaml
    path = ROOT / '.github/workflows/vendor-catalog-audit.yml'
    workflow = yaml.load(path.read_text(), Loader=yaml.BaseLoader)
    steps = workflow['jobs']['audit']['steps']
    compare = next(i for i, s in enumerate(steps) if s.get('name') == 'Network enrollment audit regressions')
    candidate = next(i for i, s in enumerate(steps) if s.get('name') == 'Verify proposed candidates in a separate root')
    assert compare < candidate
    shell = steps[candidate]['run']
    helper = (ROOT / 'scripts/ci_checks.py').read_text(encoding='utf-8')
    assert shell.strip() == 'python -S scripts/ci_checks.py verify-proposed-vendor-lock --tools-dir .vendor-audit-tools'
    assert 'build/vendor-enrollment-audit/candidate' in helper
    assert '"git", "diff", "--exit-code", "--", "vendor.lock.json", "vendor/"' in helper
    workflow_text = path.read_text(encoding="utf-8")
    assert 'cp build/vendor-enrollment-audit/proposed-vendor.lock.json vendor.lock.json' not in workflow_text
    assert "gh_identity.py repo-identity myon-bioinformatics/myon-bioinformatics --expected-id 638801160" in workflow_text
    assert "steps.parent-vendor-tools.outputs.sha" in workflow_text
    checkout = next(s for s in steps if s.get('with', {}).get('path') == '.vendor-audit-tools')
    assert checkout['with']['ref'] == '${{ steps.parent-vendor-tools.outputs.sha }}'
    assert {'tools/vendor_sync.py', 'tools/vendor_catalog.py', 'tools/vendor_consumers.py'} == set(
        checkout['with']['sparse-checkout'].splitlines())
    candidate_checkout = next(s for s in steps if s.get('with', {}).get('path') == '.vendor-audit-candidate')
    assert steps.index(checkout) < steps.index(candidate_checkout) < compare
    assert candidate_checkout['with']['repository'] == checkout['with']['repository']
    assert candidate_checkout['with']['ref'] == '${{ env.PARENT_VENDOR_AUDIT_CANDIDATE_SHA }}'
    assert candidate_checkout['with']['persist-credentials'] == 'false'
    assert set(candidate_checkout['with']['sparse-checkout'].splitlines()) == {
        '/vendor-consumers.json', '/vendor-catalog.json',
    }
    assert len(workflow['jobs']['audit']['env']['PARENT_VENDOR_AUDIT_CANDIDATE_SHA']) == 40
    assert not any(s.get('name', '').startswith('Compare parent') for s in steps)
    audit = next(s for s in steps if s.get('name') == 'Audit all recommended source and license identities')
    assert audit['run'] == 'python -S scripts/vendor_enrollment_audit.py --catalog .vendor-audit-candidate/vendor-catalog.json'
    network_step = next(s for s in steps if s.get('name') == 'Network enrollment audit regressions')
    assert network_step["run"] == "uv run --locked --only-group test python -m pytest -q -m network tests/test_vendor_enrollment_audit.py"
    assert network_step["env"] == {
        "PARENT_VENDOR_AUDIT_ROOT": "${{ github.workspace }}/.vendor-audit-tools",
        "PARENT_VENDOR_AUDIT_SHA": "${{ steps.parent-vendor-tools.outputs.sha }}",
        "PARENT_VENDOR_AUDIT_CANDIDATE_ROOT": "${{ github.workspace }}/.vendor-audit-candidate",
    }
    install_step = next(s for s in steps if s.get("name") == "Install the locked Python environment")
    assert install_step["run"].strip() == "python -S scripts/ci_checks.py sync-uv --only-group test"


@pytest.mark.network
def test_workflow_compare_matches_reviewed_parent_registry(tmp_path):
    # Execute only the merged parent tools. The separately reviewed topology
    # candidate is immutable data, not a source of executable Python.
    tools_root = Path(os.environ["PARENT_VENDOR_AUDIT_ROOT"]).resolve()
    expected = os.environ["PARENT_VENDOR_AUDIT_SHA"]
    actual = subprocess.check_output(
        ["git", "-C", str(tools_root), "rev-parse", "HEAD"], text=True
    ).strip()
    assert actual == expected
    candidate_root = Path(os.environ["PARENT_VENDOR_AUDIT_CANDIDATE_ROOT"]).resolve()
    candidate_sha = subprocess.check_output(
        ["git", "-C", str(candidate_root), "rev-parse", "HEAD"], text=True
    ).strip()
    assert candidate_sha == os.environ["PARENT_VENDOR_AUDIT_CANDIDATE_SHA"]
    subprocess.run(["git", "-C", str(candidate_root), "diff", "--exit-code", "HEAD", "--",
                    "vendor-consumers.json", "vendor-catalog.json"], check=True)

    command = [sys.executable, "-S", "tools/vendor_consumers.py", "compare",
               "--registry", str(candidate_root / "vendor-consumers.json"),
               "--consumer", "myon-bioinformatics/Ironmate",
               "--lock", str(ROOT / "vendor.lock.json")]
    result = subprocess.run(command, cwd=tools_root, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["matches"] is True
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    lock["files"].pop()
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(lock), encoding="utf-8")
    command[command.index("--lock") + 1] = str(bad)
    result = subprocess.run(command, cwd=tools_root, capture_output=True, text=True)
    assert result.returncode == 1, result.stdout + result.stderr
    assert json.loads(result.stdout)["matches"] is False


def test_retired_archived_vendor_sources_are_absent():
    """Retired copies have no Office runtime responsibility or enrollment."""
    retired = {
        "myon-bioinformatics/convert_img_fmt_to_webp-CUI-",
        "myon-bioinformatics/convert_img_fmt_to_webp-GUI-",
        "myon-bioinformatics/HelpYouBuildServer",
        "myon-bioinformatics/oci-cost-analysis",
    }
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    assert retired.isdisjoint(entry["repository"] for entry in lock["files"])

def test_unconsumed_environment_inventory_vendor_is_absent():
    """Environment diagnostics remain with yourself, not the Office consumer."""
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    assert not any(row["repository"] == "myon-bioinformatics/yourself" for row in lock["files"])


