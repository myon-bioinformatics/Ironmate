"""Audit every parent catalog recommendation using the canonical vendor verifier.

Produces a proposed lock (never modifies vendor.lock.json) and an explicit
per-tool enrollment/skip/error report. Run in a disposable checkout with
the resolved parent vendor_catalog.py and vendor_sync.py on PYTHONPATH.
"""
import argparse, json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ironlib.json_structure import parse_json_or_toon
import vendor_catalog
import vendor_sync


def audit(catalog_path, lock_path, output):
    # The parent's catalog original is TOON (📜); parse_json_or_toon reads either spelling of the same value.
    catalog = parse_json_or_toon(Path(catalog_path).read_bytes())
    locked = json.loads(Path(lock_path).read_text(encoding="utf-8"))
    comparison = vendor_catalog.compare(catalog, locked, "myon-bioinformatics/Ironmate")
    existing = {(x["repository"].casefold(), x["source"]) for x in locked["files"]}
    destinations = {x["destination"].casefold() for x in locked["files"]}
    proposed = list(locked["files"])
    rows = []
    for tool in comparison["tools"]:
        repository, source, commit = tool["repository"], tool["source"], tool["recommended_commit"]
        row = {"repository": repository, "source": source, "recommended_commit": commit,
               "catalog_enrollment": tool["enrollment"], "reason": tool["reason"]}
        if tool["locked"]:
            row["status"] = "already_locked"
            rows.append(row)
            continue
        if repository.casefold() == "myon-bioinformatics/ironmate":
            row["status"] = "skipped_self_vendor"
            rows.append(row)
            continue
        if tool["enrollment"] == "skipped":
            row["status"] = "skipped_policy"
            rows.append(row)
            continue
        # Only explicitly eligible recommendations become disposable candidates.
        candidates = []
        try:
            for item in (source, "LICENSE"):
                if (repository.casefold(), item) in existing:
                    continue
                verified = vendor_sync.inspect_source(repository, commit, item)
                destination = "vendor/" + (source.split("/")[-1] if item != "LICENSE"
                                          else repository.split("/")[-1] + "-LICENSE")
                if destination.casefold() in destinations:
                    raise ValueError("destination collision: " + destination)
                candidates.append({**verified, "ref": verified["commit"], "destination": destination})
            for item in candidates:
                destinations.add(item["destination"].casefold())
                proposed.append(item)
                existing.add((item["repository"].casefold(), item["source"]))
            row["status"] = "verified_candidate"
            row["files"] = [x["destination"] for x in candidates]
        except (OSError, ValueError, KeyError) as exc:
            row["status"] = "verification_failed"
            row["error"] = str(exc)
        rows.append(row)
    vendor_sync.validate({"schema": "vendor-lock/1", "files": proposed})
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    (output / "audit.json").write_text(json.dumps({"schema": "vendor-enrollment-audit/1",
        "tools": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "proposed-vendor.lock.json").write_text(json.dumps(
        {"schema": "vendor-lock/1", "files": proposed}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--lock", default="vendor.lock.json")
    parser.add_argument("--output", default="build/vendor-enrollment-audit")
    args = parser.parse_args(argv)
    rows = audit(args.catalog, args.lock, args.output)
    print(json.dumps({status: sum(r["status"] == status for r in rows)
                      for status in sorted({r["status"] for r in rows})}, sort_keys=True))


if __name__ == "__main__":
    main()
