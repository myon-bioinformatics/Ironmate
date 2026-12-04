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
    compare = next(i for i, s in enumerate(steps) if s.get('name', '').startswith('Compare parent'))
    candidate = next(i for i, s in enumerate(steps) if s.get('name') == 'Verify proposed candidates in a separate root')
    assert compare < candidate
    shell = steps[candidate]['run']
    helper = (ROOT / 'scripts/ci_checks.py').read_text(encoding='utf-8')
    assert shell.strip() == 'python -S scripts/ci_checks.py verify-proposed-vendor-lock --tools-dir .vendor-audit-tools'
    assert 'build/vendor-enrollment-audit/candidate' in helper
    assert '"git", "diff", "--exit-code", "--", "vendor.lock.json", "vendor/"' in helper
    workflow_text = path.read_text(encoding="utf-8")
    assert 'cp build/vendor-enrollment-audit/proposed-vendor.lock.json vendor.lock.json' not in workflow_text
    assert "parent_vendor_tools_resolve.py" in workflow_text
    assert "steps.parent-vendor-tools.outputs.sha" in workflow_text
    checkout = next(s for s in steps if s.get('with', {}).get('path') == '.vendor-audit-tools')
    assert checkout['with']['ref'] == '${{ steps.parent-vendor-tools.outputs.sha }}'
    assert {'vendor-catalog.json', 'vendor_catalog.py'} <= set(checkout['with']['sparse-checkout'].splitlines())
    audit = next(s for s in steps if s.get('name') == 'Audit all recommended source and license identities')
    assert audit['run'] == 'python -S scripts/vendor_enrollment_audit.py --catalog .vendor-audit-tools/vendor-catalog.json'
    network_step = next(s for s in steps if s.get('name') == 'Network enrollment audit regressions')
    assert network_step["run"] == "uv run --locked --only-group test python -m pytest -q -m network tests/test_vendor_enrollment_audit.py"
    install_step = next(s for s in steps if s.get("name") == "Install the locked Python environment")
    assert install_step["run"].strip() == "python -S scripts/ci_checks.py sync-uv --only-group test"


@pytest.mark.network
def test_workflow_compare_matches_live_parent_registry(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "parent_vendor_tools_resolve",
        ROOT / "scripts/parent_vendor_tools_resolve.py",
    )
    resolve = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(resolve)
    fetch_parent_vendor_tool_files = resolve.fetch_parent_vendor_tool_files
    resolve_parent_vendor_tools_head = resolve.resolve_parent_vendor_tools_head

    resolved = resolve_parent_vendor_tools_head()
    payloads = fetch_parent_vendor_tool_files(resolved["sha"])
    registry = payloads["vendor-consumers.json"]
    tools = tmp_path / 'parent-tools'
    tools.mkdir()
    (tools / 'vendor-consumers.json').write_text(json.dumps(registry))
    (tools / 'vendor_consumers.py').write_bytes(payloads["vendor_consumers.py"])
    (tools / 'vendor_sync.py').write_bytes(payloads["vendor_sync.py"])
    reg = tmp_path / 'registry.json'
    reg.write_text(json.dumps(registry))
    command = [sys.executable, '-S', str(tools / 'vendor_consumers.py'), 'compare',
               '--consumer', 'myon-bioinformatics/Ironmate', '--lock', str(ROOT / 'vendor.lock.json'),
               '--registry', str(reg)]
    env = {**os.environ, 'PYTHONPATH': str(tools)}
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)['matches'] is True
    lock = json.loads((ROOT / 'vendor.lock.json').read_text())
    lock['files'].pop()
    bad = tmp_path / 'bad.json'
    bad.write_text(json.dumps(lock))
    command[command.index('--lock') + 1] = str(bad)
    result = subprocess.run(command, capture_output=True, text=True, env=env)
    assert result.returncode != 0
    assert json.loads(result.stdout)['matches'] is False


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
    assert not (ROOT / "vendor/convert_img_fmt_to_webp(CUI).py").exists()
    assert not (ROOT / "vendor/convert_img_fmt_to_webp-CUI--LICENSE").exists()
    assert not (ROOT / "vendor/convert_img_fmt_to_webp(GUI).py").exists()
    assert not (ROOT / "vendor/convert_img_fmt_to_webp-GUI--LICENSE").exists()
    assert not (ROOT / "vendor/main.py").exists()
    assert not (ROOT / "vendor/HelpYouBuildServer-LICENSE").exists()
    assert not (ROOT / "vendor/oci-cost-analysis.py").exists()
    assert not (ROOT / "vendor/oci-cost-analysis-LICENSE").exists()

def test_unconsumed_environment_inventory_vendor_is_absent():
    """Environment diagnostics remain with yourself, not the Office consumer."""
    lock = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    assert not any(row["repository"] == "myon-bioinformatics/yourself" for row in lock["files"])
    assert not (ROOT / "vendor/yourself.py").exists()
    assert not (ROOT / "vendor/yourself-LICENSE").exists()


def test_parent_resolver_delegates_verified_identity_and_fails_closed(monkeypatch):
    from scripts import parent_vendor_tools_resolve as resolve
    ghi = resolve._identity()
    calls = []

    def verify(repository, ref, **kwargs):
        calls.append((repository, ref, kwargs))
        return {"repository": repository, "repository_id": kwargs["expected_id"],
                "sha": "a" * 40}

    monkeypatch.setattr(ghi, "verified_repo_ref", verify)
    result = resolve.resolve_parent_vendor_tools_head()
    assert result == {"repository": resolve.PARENT_REPOSITORY,
                      "repository_id": resolve.EXPECTED_REPOSITORY_ID,
                      "branch": "main", "sha": "a" * 40}
    assert calls == [(resolve.PARENT_REPOSITORY, "refs/heads/main",
                      {"expected_id": resolve.EXPECTED_REPOSITORY_ID, "expected_branch": "main"})]
    def reject(*args, **kwargs):
        raise ghi.Error("repository_identity_mismatch")
    monkeypatch.setattr(ghi, "verified_repo_ref", reject)
    with pytest.raises(SystemExit, match="repository_identity_mismatch"):
        resolve.resolve_parent_vendor_tools_head()
