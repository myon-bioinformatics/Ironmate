"""🚢 Fleet contracts through the parent's shared checks (vendor/fleet_check.py): its locked bytes, and scripts."""
import importlib.util
import json
import re
from hashlib import sha256
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("ironmate_fleet_check", ROOT / "vendor/fleet_check.py")
fleet = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fleet)


class VendorLock(unittest.TestCase):
    def test_vendor_lock_matches_placed_bytes(self):
        fleet.check_lock(ROOT)  # 🔁 own rows follow main: no accepted commit to pin


# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(ROOT)

    def test_no_top_level_vendor_package_imports(self):
        # 📦 vendored modules load by path under a repo-unique name (cli_args README: Loading a vendored copy)
        self.assertEqual(fleet.check_no_vendor_package_imports(ROOT), [])

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))


MOVED_MODULES = (
    "ironmate_tests.py",
    "pptx_inspect.py",
    "pptx_layout.py",
    "pptx_pipeline.py",
    "pptx_replace.py",
    "xlsx_csv.py",
)


class RepositoryLayout(unittest.TestCase):
    def test_ironmate_is_only_root_python_module(self):
        self.assertEqual([p.name for p in sorted(ROOT.glob("*.py"))], ["ironmate.py"])
        self.assertFalse((ROOT / "pptx").exists())

    def test_submodules_live_in_ironlib_without_root_shims(self):
        for name in MOVED_MODULES:
            self.assertTrue((ROOT / "ironlib" / name).is_file(), f"missing ironlib/{name}")
            self.assertFalse((ROOT / name).exists(), f"unexpected root shim {name}")
        self.assertFalse((ROOT / "ironlib" / "pptx").exists())



class WorkflowConsolidation(unittest.TestCase):
    def test_scope_is_declared_once_in_shared_change_detection(self):
        self.assertFalse((ROOT / "scripts/ci_workflow_scope.py").exists())
        scope = fleet.workflow_job(ROOT, "ci-scope", "ci.yml")
        self.assertIn("reusable-change-detection.yml@main", scope)
        self.assertIn("product_paths:", scope)
        self.assertIn("suite_paths:", scope)
        for pattern in ("*.py", "ironlib/*", "vendor.lock.json", "vendor/*",
                        "scripts/*", "research/*", "tests/*", "pytest.ini",
                        "package.json", "package-lock.json", "pyproject.toml",
                        "uv.lock", ".github/workflows/ci.yml",
                        "docs/evidence/pr97-layout/source.pptx"):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, scope)
        self.assertNotIn(".github/workflows/* ", scope)
        job = fleet.workflow_job(ROOT, "test", "ci.yml")
        self.assertNotIn("classify-changes@", job)
        self.assertIn("needs.ci-scope.outputs.run_all", job)
        self.assertIn("needs.ci-scope.outputs.selected_suites", job)

    def test_canonical_ci_preserves_product_and_lint_handoffs(self):
        self.assertFalse((ROOT / ".github/workflows/actionlint.yml").exists())
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertEqual(ci.count('      - ".github/workflows/**"'), 2)
        for lane in ("test", "marp-integration"):
            job = fleet.workflow_job(ROOT, lane, "ci.yml")
            self.assertIn("needs.ci-scope.outputs.product_changed != 'false'", job)
        lint = fleet.workflow_job(ROOT, "actionlint", "ci.yml")
        self.assertIn("needs.ci-scope.outputs.workflow_changed != 'false'", lint)
        self.assertIn("reusable-actionlint.yml@main", lint)
        self.assertIn("enforce-rfp: true", lint)
        collector = fleet.workflow_job(ROOT, "failure-identity", "ci.yml")
        self.assertIn("[ci-scope, test, marp-integration, actionlint]", collector)
        self.assertIn("log-only: ${{ needs.ci-scope.outputs.product_changed == 'false' }}", collector)
        self.assertIn("junit-marp/marp.xml", collector)


class FrozenStudioEvidence(unittest.TestCase):
    def test_shared_images_retain_all_case_and_dashboard_references(self):
        base = ROOT / "docs/evidence/studio-quality"
        result = json.loads((base / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(len(result["cases"]), 110)
        refs = [case[key] for case in result["cases"] for key in ("reference_png", "candidate_png")]
        self.assertEqual(len(refs), 220)
        unique = set(refs)
        self.assertEqual(len(unique), 112)
        self.assertEqual(unique, {p.relative_to(base).as_posix() for p in (base / "images").glob("*.png")})
        self.assertEqual(len({sha256((base / name).read_bytes()).digest() for name in unique}), len(unique))
        html = (base / "dashboard.html").read_text(encoding="utf-8")
        dashboard = re.findall(r'(?:src|href)="(images/[^"]+\.png)"', html)
        self.assertEqual(len(dashboard), 440)
        self.assertEqual(set(dashboard), unique)
        fixtures = json.loads((base / "fixtures.json").read_text(encoding="utf-8"))["fixtures"]
        for fixture in fixtures:
            self.assertTrue((base / fixture["file"]).is_file(), fixture)
        demo = next(f for f in fixtures if f["name"] == "studio-demo")
        self.assertEqual((base / demo["file"]).resolve(), ROOT / "docs/evidence/image-studio/demo.png")
        self.assertFalse((base / "studio-demo.png").exists())
