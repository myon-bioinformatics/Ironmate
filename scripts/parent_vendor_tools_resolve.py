"""Resolve the parent repository default-branch tip for catalog audit tooling."""
from __future__ import annotations

import argparse, json, os, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ironlib.vendor_loader import load_vendored

PARENT_REPOSITORY = "myon-bioinformatics/myon-bioinformatics"
EXPECTED_REPOSITORY_ID = 638801160


def _identity():
    return load_vendored("ironmate_gh_identity", "vendor/gh_identity.py")


def resolve_parent_vendor_tools_head(
    repository: str = PARENT_REPOSITORY,
    expected_repository_id: int = EXPECTED_REPOSITORY_ID,
) -> dict[str, object]:
    """Use the canonical public identity and exact main-ref verifier."""
    ghi = _identity()
    try:
        row = ghi.verified_repo_ref(repository, "refs/heads/main",
                                    expected_id=expected_repository_id,
                                    expected_branch="main")
    except (ghi.Error, ValueError) as error:
        raise SystemExit(f"parent repository/ref verification failed: {error}") from error
    return {"repository": row["repository"], "repository_id": row["repository_id"],
            "branch": "main", "sha": row["sha"]}


def fetch_parent_vendor_tool_files(
    sha: str,
    repository: str = PARENT_REPOSITORY,
) -> dict[str, bytes | dict]:
    ghi = _identity()
    def read(path: str) -> bytes:
        return ghi.public_github_raw_bytes(repository, path, sha)
    return {
        "vendor-consumers.json": json.loads(read("vendor-consumers.json").decode("utf-8")),
        "vendor_consumers.py": read("vendor_consumers.py"),
        "vendor_sync.py": read("vendor_sync.py"),
    }


def _emit_github_actions(resolved: dict[str, object]) -> None:
    github_output = os.environ.get("GITHUB_OUTPUT")
    if not github_output:
        raise SystemExit("GITHUB_OUTPUT is required for --emit-github-actions")
    with open(github_output, "a", encoding="utf-8") as handle:
        handle.write("sha={}\n".format(resolved["sha"]))
        handle.write("branch={}\n".format(resolved["branch"]))
        handle.write("repository_id={}\n".format(resolved["repository_id"]))
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("## Resolved parent vendor tools\n\n")
            handle.write(
                "- Repository: `{}` (id `{}`)\n".format(resolved["repository"], resolved["repository_id"])
            )
            handle.write("- Default branch: `{}`\n".format(resolved["branch"]))
            handle.write("- Commit: `{}`\n".format(resolved["sha"]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repository",
        default=PARENT_REPOSITORY,
        help="parent OWNER/NAME (default: %(default)s)",
    )
    parser.add_argument(
        "--expected-repository-id",
        type=int,
        default=EXPECTED_REPOSITORY_ID,
        help="required GitHub repository id (default: %(default)s)",
    )
    parser.add_argument(
        "--emit-github-actions",
        action="store_true",
        help="write GITHUB_OUTPUT and GITHUB_STEP_SUMMARY for Actions",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print resolved metadata as JSON on stdout",
    )
    args = parser.parse_args(argv)
    resolved = resolve_parent_vendor_tools_head(args.repository, args.expected_repository_id)
    if args.emit_github_actions:
        _emit_github_actions(resolved)
    if args.json or not args.emit_github_actions:
        json.dump(resolved, sys.stdout)
        sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
