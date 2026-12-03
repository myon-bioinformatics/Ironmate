"""CI helper commands for Ironmate declarative workflows."""
from __future__ import annotations

import argparse
import json
import os
import runpy
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(cmd: list[str], *, cwd: Path | None = None, capture: bool = False,
         check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        text=True,
        capture_output=capture,
        check=check,
    )


def cmd_sync_uv(*, groups: list[str]) -> int:
    cmd = ["uv", "sync", "--locked"]
    for group in groups:
        cmd.extend(["--only-group", group])
    start = time.monotonic()
    _run(cmd, cwd=ROOT)
    elapsed = time.monotonic() - start
    print(f"uv sync elapsed: {elapsed:.2f}s")
    cache_dir = _run(["uv", "cache", "dir"], cwd=ROOT, capture=True).stdout.strip()
    _run(["du", "-sk", ".venv", cache_dir], cwd=ROOT)
    return 0


def cmd_compile_tracked() -> int:
    files = subprocess.run(
        ["git", "ls-files", "*.py", "-z"],
        cwd=str(ROOT), capture_output=True, check=True,
    ).stdout.split(b"\x00")
    targets = [item.decode("utf-8") for item in files if item]
    if targets:
        _run([sys.executable, "-m", "py_compile", *targets], cwd=ROOT)
    return 0


def select_default_pytest_targets(run_all: str, selected_suites: str) -> list[str]:
    if f"{run_all}:{selected_suites}" == 'false:["pptx-inspect"]':
        return [
            "tests/test_tooling.py",
            "tests/test_ironmate_junit_failure_identity.py",
            "tests/test_browser_slides.py",
            "tests/test_marp_pptx.py",
            "tests/test_ooxml.py",
            "tests/test_pptx_pipeline.py",
            "tests/test_pptx_preview.py",
        ]
    return []


def cmd_run_default_pytest(*, run_all: str, selected_suites: str, junitxml: str) -> int:
    targets = select_default_pytest_targets(run_all, selected_suites)
    result = _run([
        "uv", "run", "--locked", "python", "-m", "pytest", "-q",
        "-m", "not heavy and not network", f"--junitxml={junitxml}", *targets,
    ], check=False)
    return result.returncode


def cmd_compare_python(*, case_json: str, tool: Path) -> int:
    _run(["uv", "python", "install", "3.12"], cwd=ROOT)
    candidate = _run(["uv", "python", "find", "--managed-python", "3.12"], cwd=ROOT, capture=True).stdout.strip()
    _run([
        sys.executable, "-B", "-S", str(tool), case_json,
        "--reference", sys.executable, "--candidate", candidate,
    ], cwd=ROOT)
    return 0


def cmd_install_marp_tools() -> int:
    _run(["npm", "ci"], cwd=ROOT)
    _run(["npm", "ci", "--prefix", "scripts/marp-tools", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=ROOT)
    return 0


def cmd_verify_marp_bins() -> int:
    _run(["fc-match", ":lang=ja"])
    _run(["soffice", "--version"])
    return 0


def cmd_locate_browser() -> int:
    for name in ("google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(name)
        if found:
            print(found)
            return 0
    return 1


def cmd_generate_web_review_fixtures(*, out: str) -> int:
    namespace = runpy.run_path(str(ROOT / "tests" / "test_pptx_web_review_fixture.py"))
    namespace["generate"](out)
    return 0


def cmd_install_bun(*, version: str) -> int:
    start = time.monotonic()
    _run(["npm", "install", "--global", f"bun@{version}"], cwd=ROOT)
    print(f"bun install elapsed: {time.monotonic() - start:.2f}s")
    _run(["bun", "--revision"])
    bun_path = shutil.which("bun")
    if not bun_path:
        raise SystemExit("bun binary not found on PATH after install")
    _run(["ls", "-laL", bun_path])
    _run(["ldd", bun_path])
    return 0


def cmd_bun_install_frozen() -> int:
    start = time.monotonic()
    _run(["bun", "install", "--frozen-lockfile", "--ignore-scripts"], cwd=ROOT)
    print(f"bun install --frozen-lockfile elapsed: {time.monotonic() - start:.2f}s")
    _run(["du", "-sk", "node_modules"], cwd=ROOT)
    _run(["git", "diff", "--exit-code", "--", "package-lock.json"], cwd=ROOT)
    return 0


def cmd_verify_audit_candidates() -> int:
    audit_dir = ROOT / "build" / "vendor-enrollment-audit"
    candidate = audit_dir / "candidate"
    candidate.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(audit_dir / "proposed-vendor.lock.json", candidate / "vendor.lock.json")
    manifest = json.loads((ROOT / "vendor.lock.json").read_text(encoding="utf-8"))
    for item in manifest["files"]:
        dest = candidate / item["destination"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / item["destination"], dest)
    _run([
        sys.executable, "-S", ".vendor-audit-tools/vendor_sync.py", "enroll",
        "--root", str(candidate.relative_to(ROOT)), "--manifest", "vendor.lock.json",
    ], cwd=ROOT)
    _run([
        sys.executable, "-S", ".vendor-audit-tools/vendor_sync.py", "check",
        "--root", str(candidate.relative_to(ROOT)), "--manifest", "vendor.lock.json",
    ], cwd=ROOT)
    _run(["git", "diff", "--exit-code", "--", "vendor.lock.json", "vendor/"], cwd=ROOT)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    su = sub.add_parser("sync-uv", help="Sync locked uv environment and report sizes.")
    su.add_argument("--group", action="append", default=[], dest="groups", help="Optional dependency group.")

    sub.add_parser("compile-tracked", help="Byte-compile all git-tracked Python files.")

    rdp = sub.add_parser("run-default-pytest", help="Run affected or default pytest suite with JUnit output.")
    rdp.add_argument("--run-all", default=os.environ.get("RUN_ALL", ""), help="classify-changes run_all flag.")
    rdp.add_argument("--selected-suites", default=os.environ.get("SELECTED_SUITES", ""), help="Selected suites JSON.")
    rdp.add_argument("--junitxml", default="build/test-results/pytest-3.15.xml", help="JUnit XML output path.")

    cp = sub.add_parser("compare-python", help="Compare stdlib CLI outputs against managed Python 3.12.")
    cp.add_argument("--case", required=True, help="JSON case specification.")
    cp.add_argument("--tool", type=Path, required=True, help="Path to compare_python_results.py.")

    sub.add_parser("install-marp-tools", help="Install root npm packages and locked Marp CLI tools.")
    sub.add_parser("verify-marp-bins", help="Check installed Japanese font match and LibreOffice version.")
    sub.add_parser("locate-browser", help="Locate Chrome/Chromium executable on PATH.")

    gw = sub.add_parser("generate-web-review-fixtures", help="Generate before-after PPTX web review fixtures.")
    gw.add_argument("--out", default="build/test-results/pptx-web-review", help="Output directory.")

    ib = sub.add_parser("install-bun", help="Install pinned Bun binary via npm and inspect binary linkage.")
    ib.add_argument("--version", default="1.4.4", help="Exact Bun version.")

    sub.add_parser("bun-install-frozen", help="Install locked npm packages via Bun and verify lockfile cleanliness.")
    sub.add_parser("verify-audit-candidates", help="Verify proposed vendor candidates in isolated root.")

    args = parser.parse_args(argv)
    if args.command == "sync-uv":
        return cmd_sync_uv(groups=args.groups)
    if args.command == "compile-tracked":
        return cmd_compile_tracked()
    if args.command == "run-default-pytest":
        return cmd_run_default_pytest(run_all=args.run_all, selected_suites=args.selected_suites, junitxml=args.junitxml)
    if args.command == "compare-python":
        return cmd_compare_python(case_json=args.case, tool=args.tool)
    if args.command == "install-marp-tools":
        return cmd_install_marp_tools()
    if args.command == "verify-marp-bins":
        return cmd_verify_marp_bins()
    if args.command == "locate-browser":
        return cmd_locate_browser()
    if args.command == "generate-web-review-fixtures":
        return cmd_generate_web_review_fixtures(out=args.out)
    if args.command == "install-bun":
        return cmd_install_bun(version=args.version)
    if args.command == "bun-install-frozen":
        return cmd_bun_install_frozen()
    if args.command == "verify-audit-candidates":
        return cmd_verify_audit_candidates()
    raise SystemExit(2)


if __name__ == "__main__":
    raise SystemExit(main())
