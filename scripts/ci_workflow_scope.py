"""Keep Ironmate's product and workflow-lint trigger scopes distinct in one CI."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess


PRODUCT_DIRECTORIES = ("ironlib/", "vendor/", "scripts/", "research/", "tests/")
PRODUCT_FILES = frozenset({
    ".github/workflows/ci.yml", "vendor.lock.json", "pytest.ini",
    "package.json", "package-lock.json", "pyproject.toml", "uv.lock",
    "docs/evidence/pr97-layout/source.pptx",
})
SHA = re.compile(r"[0-9a-f]{40}")


def classify(paths):
    """Return whether to run the old product and workflow-lint lanes."""
    product = any(
        path in PRODUCT_FILES or path.startswith(PRODUCT_DIRECTORIES)
        or ("/" not in path and path.endswith(".py"))
        for path in paths
    )
    lint = any(path.startswith(".github/workflows/") for path in paths)
    return product, lint


def changed_scope(event, payload, head):
    try:
        if event == "pull_request":
            pr = payload["pull_request"]
            base, head = pr["base"]["sha"], pr["head"]["sha"]
            diff_options = ["--merge-base"]
        elif event == "push" and payload.get("forced") is False:
            base = payload["before"]
            diff_options = []
        else:
            return True, True
        if not all(SHA.fullmatch(sha) and sha != "0" * 40 for sha in (base, head)):
            return True, True
        raw = subprocess.check_output([
            "git", "diff", "--name-only", "-z", "--no-renames",
            *diff_options, base, head, "--",
        ])
    except (AttributeError, KeyError, OSError, TypeError, subprocess.CalledProcessError):
        return True, True
    paths = [os.fsdecode(path) for path in raw.split(b"\0") if path]
    return classify(paths) if paths else (True, True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    except (KeyError, ValueError, OSError):
        payload = {}
    product, lint = changed_scope(
        os.environ.get("GITHUB_EVENT_NAME"), payload, os.environ.get("GITHUB_SHA"),
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"product={str(product).lower()}", file=output)
        print(f"lint={str(lint).lower()}", file=output)


if __name__ == "__main__":
    main()
