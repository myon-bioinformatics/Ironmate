"""Declarative CI helper commands for Ironmate workflows.

Owns multi-step uv sync reporting, tracked-source compilation, affected pytest
suite selection, browser lookup, PPTX web review fixture generation, Bun
smoke installation, and isolated vendor-lock candidate enrollment verification.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import runpy
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

PPTX_INSPECT_TESTS = (
    "tests/test_tooling.py",
    "tests/test_ironmate_junit_failure_identity.py",
    "tests/test_browser_slides.py",
    "tests/test_marp_pptx.py",
    "tests/test_ooxml.py",
    "tests/test_pptx_pipeline.py",
    "tests/test_pptx_preview.py",
)


def _load_cli_args():
    name = "ironmate_ci_checks_cli_args"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "vendor/cli_args.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _run(argv: list[str], *, cwd: Path | None = None, echo: bool = True):
    cli_args = _load_cli_args()
    res = cli_args.run_command(cli_args.Command(argv), cwd=cwd or ROOT)
    if echo:
        if res.stdout:
            sys.stdout.write(res.stdout)
        if res.stderr:
            sys.stderr.write(res.stderr)
    return res


def _cmd_sync_uv(args: argparse.Namespace) -> int:
    argv = ["uv", "sync", "--locked"]
    for group in args.only_group:
        argv.extend(["--only-group", group])
    t0 = time.monotonic()
    res = _run(argv)
    elapsed = time.monotonic() - t0
    print(f"uv sync elapsed: {elapsed:.2f}s")
    if res.returncode != 0:
        return int(res.returncode or 1)
    cache_res = _run(["uv", "cache", "dir"], echo=False)
    cache_dir = (cache_res.stdout or "").strip()
    du_targets = [p for p in (".venv", cache_dir) if p and Path(p).exists()]
    if du_targets and shutil.which("du"):
        _run(["du", "-sk", *du_targets])
    return 0


def _cmd_compile_tracked(_args: argparse.Namespace) -> int:
    ls_res = _run(["git", "ls-files", "*.py", "-z"], echo=False)
    if ls_res.returncode != 0:
        if ls_res.stderr:
            sys.stderr.write(ls_res.stderr)
        return int(ls_res.returncode or 1)
    files = [p for p in (ls_res.stdout or "").split("\0") if p]
    if not files:
        return 0
    res = _run([sys.executable, "-m", "py_compile", *files])
    return int(res.returncode or 0)


def _cmd_run_default_pytest(args: argparse.Namespace) -> int:
    run_all = os.environ.get("RUN_ALL", "")
    selected = os.environ.get("SELECTED_SUITES", "")
    extra_tests: list[str] = []
    if f"{run_all}:{selected}" == 'false:["pptx-inspect"]':
        extra_tests = list(PPTX_INSPECT_TESTS)
    argv = [
        "uv", "run", "--locked", "python", "-m", "pytest", "-q",
        "-m", "not heavy and not network",
        f"--junitxml={args.junitxml}",
        *extra_tests,
    ]
    res = _run(argv, cwd=Path.cwd())
    return int(res.returncode or 0)


def _cmd_locate_browser(_args: argparse.Namespace) -> int:
    for candidate in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(candidate)
        if found:
            print(found)
            return 0
    print("no chromium/chrome executable found on PATH", file=sys.stderr)
    return 1


def _cmd_generate_pptx_review_fixtures(args: argparse.Namespace) -> int:
    # `python scripts/ci_checks.py` puts scripts/ on sys.path, not the repo
    # root, so make the in-repo ironlib package importable for the fixture.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    module = runpy.run_path(str(ROOT / "tests/test_pptx_web_review_fixture.py"))
    module["generate"](args.out)
    return 0


def _cmd_install_bun(args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    res = _run(["npm", "install", "--global", f"bun@{args.version}"])
    print(f"npm install bun elapsed: {time.monotonic() - t0:.2f}s")
    if res.returncode != 0:
        return int(res.returncode or 1)
    rev = _run(["bun", "--revision"])
    if rev.returncode != 0:
        return int(rev.returncode or 1)
    bun_path = shutil.which("bun")
    if not bun_path:
        raise SystemExit("bun not found on PATH after install")
    _run(["ls", "-laL", bun_path])
    if shutil.which("ldd"):
        _run(["ldd", bun_path])
    return 0


def _cmd_bun_frozen_install(_args: argparse.Namespace) -> int:
    t0 = time.monotonic()
    res = _run(["bun", "install", "--frozen-lockfile", "--ignore-scripts"])
    print(f"bun install elapsed: {time.monotonic() - t0:.2f}s")
    if res.returncode != 0:
        return int(res.returncode or 1)
    if shutil.which("du") and (ROOT / "node_modules").exists():
        _run(["du", "-sk", "node_modules"])
    diff_res = _run(["git", "diff", "--exit-code", "--", "package-lock.json"])
    return int(diff_res.returncode or 0)


def _cmd_verify_proposed_vendor_lock(args: argparse.Namespace) -> int:
    candidate_root = ROOT / "build/vendor-enrollment-audit/candidate"
    candidate_root.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "build/vendor-enrollment-audit/proposed-vendor.lock.json", candidate_root / "vendor.lock.json")
    for item in json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))["files"]:
        dest = candidate_root / item["destination"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item["destination"], dest)

    vendor_sync = str((ROOT / args.tools_dir / "vendor_sync.py").resolve())
    for action in ("enroll", "check"):
        res = _run([
            sys.executable, "-S", vendor_sync, action,
            "--root", str(candidate_root), "--manifest", "vendor.lock.json",
        ])
        if res.returncode != 0:
            return int(res.returncode or 1)

    diff_res = _run(["git", "diff", "--exit-code", "--", "vendor.lock.json", "vendor/"])
    return int(diff_res.returncode or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Declarative CI helpers for Ironmate")
    sub = parser.add_subparsers(dest="command", required=True)

    p_sync = sub.add_parser("sync-uv", help="Run uv sync --locked and report timing and cache sizes")
    p_sync.add_argument("--only-group", action="append", default=[])
    p_sync.set_defaults(func=_cmd_sync_uv)

    p_comp = sub.add_parser("compile-tracked", help="Compile all git-tracked Python sources")
    p_comp.set_defaults(func=_cmd_compile_tracked)

    p_pytest = sub.add_parser("run-default-pytest", help="Run full or pptx-inspect pytest suite")
    p_pytest.add_argument("--junitxml", default="build/test-results/pytest-3.15.xml")
    p_pytest.set_defaults(func=_cmd_run_default_pytest)

    p_browser = sub.add_parser("locate-browser", help="Locate Chromium/Chrome executable on PATH")
    p_browser.set_defaults(func=_cmd_locate_browser)

    p_fix = sub.add_parser("generate-pptx-review-fixtures", help="Generate PPTX web review fixtures")
    p_fix.add_argument("--out", default="build/test-results/pptx-web-review")
    p_fix.set_defaults(func=_cmd_generate_pptx_review_fixtures)

    p_bun_i = sub.add_parser("install-bun", help="Install pinned Bun globally via npm and report details")
    p_bun_i.add_argument("--version", required=True)
    p_bun_i.set_defaults(func=_cmd_install_bun)

    p_bun_f = sub.add_parser("bun-frozen-install", help="Install locked npm tree with Bun and check package-lock.json")
    p_bun_f.set_defaults(func=_cmd_bun_frozen_install)

    p_cand = sub.add_parser("verify-proposed-vendor-lock", help="Verify proposed vendor lock in an isolated candidate root")
    p_cand.add_argument("--tools-dir", default=".vendor-audit-tools")
    p_cand.set_defaults(func=_cmd_verify_proposed_vendor_lock)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
