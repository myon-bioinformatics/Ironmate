"""🚢 Fleet contracts through the parent's shared checks (vendor/fleet_check.py): its locked bytes, and scripts."""
from copy import deepcopy
import unittest
from pathlib import Path

from ironlib.vendor_loader import load_vendored

ROOT = Path(__file__).resolve().parents[1]
fleet = load_vendored("ironmate_fleet_check", "vendor/fleet_check.py")


class VendorLock(unittest.TestCase):
    def test_vendor_lock_matches_placed_bytes(self):
        rows = fleet.check_lock(ROOT)
        # Preview has one source-checked canonical provider, not the old parent's recorder.
        self.assertEqual(rows["vendor/btk.py"]["repository"], "myon-bioinformatics/BrowserTestKit")
        self.assertEqual(rows["vendor/btk.py"]["source"], "btk.py")
        # 🔁 own provider: pinned, or following main once the daily follow-main adopts it
        self.assertIn(rows["vendor/btk.py"]["ref"], ("main", rows["vendor/btk.py"]["commit"]))
        self.assertNotIn("vendor/browser_evidence.py", rows)
        self.assertFalse((ROOT / "vendor/browser_evidence.py").exists())
        provider = load_vendored("ironmate_btk", "vendor/btk.py")
        self.assertTrue(callable(provider.record_screenshot))




def test_every_vendor_locked_destination_is_text_pinned():
    # 🪟 A Windows checkout must not CRLF-rewrite a digest-pinned vendor copy:
    # every vendor.lock.json destination is covered by a `-text` rule in
    # .gitattributes, the ones outside vendor/ included.
    import fnmatch, json
    rules = [line.split() for line in (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
             if line.strip() and not line.startswith("#")]
    patterns = [pattern for pattern, *attrs in rules if "-text" in attrs]
    destinations = [entry["destination"] for entry in
                    json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))["files"]]
    uncovered = [path for path in destinations
                 if not any(fnmatch.fnmatch(path, pattern)
                            or fnmatch.fnmatch(path, pattern.removesuffix("/**") + "/*")
                            for pattern in patterns)]
    assert uncovered == [], uncovered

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

    def test_submodules_live_in_ironlib_without_root_shims(self):
        for name in MOVED_MODULES:
            self.assertTrue((ROOT / "ironlib" / name).is_file(), f"missing ironlib/{name}")
            self.assertFalse((ROOT / name).exists(), f"unexpected root shim {name}")



class WorkflowConsolidation(unittest.TestCase):
    def test_scope_is_declared_once_in_shared_change_detection(self):
        scope = fleet.workflow_job(ROOT, "ci-scope", "ci.yml")
        self.assertIn("reusable-change-detection.yml@main", scope)
        self.assertIn("product_paths:", scope)
        self.assertIn("suite_paths:", scope)
        for pattern in ("*.py", "ironlib/*", "vendor.lock.json", "vendor/*",
                        "scripts/*", "tests/*",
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

    def test_live_references_reject_seeded_reintroduction_of_retired_names(self):
        probe = load_vendored("ironmate_xprobe", "vendor/xprobe.py")
        contracts = (
            (".github/workflows/ci.yml",
             (("needs.ci-scope.outputs.product_changed", "needs.ci-scope.outputs.product"),
              ("needs.ci-scope.outputs.workflow_changed", "needs.ci-scope.outputs.lint")),
             r"needs\.ci-scope\.outputs\.(?:product|lint)(?![\w.])"),
            ("tests/test_ironmate_junit_failure_identity.py",
             (("vendor/xprobe.py", "build/shared/xprobe.py"),),
             r"build/shared(?:/|\b)"),
        )
        for path, replacements, retired in contracts:
            source = (ROOT / path).read_text(encoding="utf-8")
            def check(value):
                return not probe.search_text(value, retired, regex=True, max_matches=1)
            context = {"source": source, "replacements": replacements,
                       "seed": 42, "count": 128}
            report = probe.probe_reference_mutations(check=check, **context)
            with self.subTest(path=path):
                self.assertTrue(report["all_candidates_selected"], report)
                self.assertTrue(report["passed"], report)
                self.assertGreater(report["detected"], 0)
                # Bind the observed trials to this actual source and plan;
                # counts alone cannot establish which references were checked.
                self.assertIsNone(probe.verify_reference_mutation_receipt(report, context=context))
                self.assertEqual(report["selected_count"], report["candidate_total"])
                self.assertEqual(report["detected"], report["selected_count"])
                self.assertEqual(report["survived"], 0)
                self.assertEqual(report["errors"], 0)

                if path == ".github/workflows/ci.yml":
                    # A real reference sample may detect every selected mutant
                    # without covering all of the declared workflow references.
                    sampled_context = dict(context, count=1)
                    sampled = probe.probe_reference_mutations(check=check, **sampled_context)
                    self.assertGreater(report["candidate_total"], 1, report)
                    corruptions = {name: deepcopy(report) for name in (
                        "duplicate-site", "omitted-trial-with-rewritten-counts",
                        "invented-offset", "source-digest", "mutant-digest",
                        "line", "column", "seed", "status", "passed", "trial-order",
                        "plan-digest")}
                    corruptions["duplicate-site"]["mutations"][1] = deepcopy(report["mutations"][0])
                    omitted = corruptions["omitted-trial-with-rewritten-counts"]
                    omitted["mutations"].pop()
                    for key in ("candidate_total", "selected_count", "detected"):
                        omitted[key] -= 1
                    corruptions["invented-offset"]["mutations"][0]["offset"] = len(source) + 1
                    corruptions["source-digest"]["source_sha256"] = "0" * 64
                    corruptions["plan-digest"]["plan_sha256"] = "0" * 64
                    corruptions["mutant-digest"]["mutations"][0]["mutant_sha256"] = "0" * 64
                    corruptions["line"]["mutations"][0]["line"] += 1
                    corruptions["column"]["mutations"][0]["column"] += 1
                    corruptions["seed"]["seed"] += 1
                    corruptions["status"]["status"] = "survived"
                    corruptions["passed"]["passed"] = False
                    corruptions["trial-order"]["mutations"].reverse()

                    def verify(receipt):
                        return probe.verify_reference_mutation_receipt(receipt, context=context)
                    trials = probe.run_cases(verify, [
                        {"name": name, "value": receipt, "raises": ValueError}
                        for name, receipt in corruptions.items()])
                    self.assertTrue(trials["passed"], trials)
                    # All selected mutations can stay identical while the declared
                    # request or its resource limits change. Neither is the same plan.
                    for altered_context in (
                        dict(context, count=max(context["count"], report["candidate_total"]) + 1),
                        dict(context, max_bytes=1_000_001),
                        dict(context, max_candidates=10001),
                    ):
                        with self.subTest(altered_context=tuple(
                                key for key in altered_context
                                if altered_context[key] != context.get(key))):
                            with self.assertRaisesRegex(ValueError, "plan digest"):
                                probe.verify_reference_mutation_receipt(
                                    report, context=altered_context)
                    self.assertEqual(sampled["candidate_total"],
                                     report["candidate_total"], sampled)
                    self.assertEqual(sampled["selected_count"], 1, sampled)
                    self.assertEqual(sampled["detected"], 1, sampled)
                    self.assertFalse(sampled["all_candidates_selected"], sampled)
                    self.assertFalse(sampled["passed"], sampled)
                    self.assertEqual(sampled["status"], "incomplete", sampled)
                    self.assertIsNone(probe.verify_reference_mutation_receipt(
                        sampled, context=sampled_context))
                    self.assertGreater(sampled["candidate_total"], sampled["selected_count"])
                    with self.assertRaises(ValueError):
                        verify(sampled)  # The sample cannot stand in for the full plan.
                    with self.assertRaises(ValueError):
                        probe.verify_reference_mutation_receipt(sampled, context=None)
                    # A detector that accepts every mutant is valid observed
                    # evidence of surviving faults, not a malformed receipt.
                    survived = probe.probe_reference_mutations(check=lambda value: True, **context)
                    self.assertIsNone(verify(survived))
                    self.assertEqual(survived["detected"], 0)
                    self.assertEqual(survived["survived"], survived["candidate_total"])
                    self.assertTrue(survived["all_candidates_selected"])
                    self.assertFalse(survived["passed"])
                    self.assertEqual(survived["status"], "survived")
                    # A failed baseline or observer is not proof of detection.
                    rejected = probe.probe_reference_mutations(
                        check=lambda value: False, **context)
                    self.assertEqual(rejected["status"], "baseline_rejected")
                    self.assertFalse(rejected["passed"])
                    self.assertEqual(rejected["selected_count"], 0)
                    self.assertIsNone(verify(rejected))

                    def broken_observer(value):
                        if value != source:
                            raise RuntimeError("injected observation failure")
                        return True

                    errored = probe.probe_reference_mutations(
                        check=broken_observer, **context)
                    self.assertEqual(errored["status"], "incomplete")
                    self.assertFalse(errored["passed"])
                    self.assertEqual(errored["detected"], 0)
                    self.assertEqual(errored["errors"], errored["selected_count"])
                    self.assertIsNone(verify(errored))

                    absent_context = dict(context, replacements=(
                        *replacements, ("__absent_ironmate_probe_reference__", "retired")))
                    absent = probe.probe_reference_mutations(check=check, **absent_context)
                    self.assertEqual(absent["status"], "missing_reference")
                    self.assertFalse(absent["passed"])
                    self.assertEqual(absent["selected_count"], 0)
                    self.assertIsNone(probe.verify_reference_mutation_receipt(
                        absent, context=absent_context))
                self.assertEqual((ROOT / path).read_text(encoding="utf-8"), source)

    def test_canonical_ci_preserves_product_and_lint_handoffs(self):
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
        self.assertIn("[ci-scope, test, marp-integration, actionlint, follow-main]", collector)
        self.assertIn("log-only: ${{ needs.ci-scope.outputs.product_changed == 'false' }}", collector)
        self.assertIn("junit-marp/marp.xml", collector)
