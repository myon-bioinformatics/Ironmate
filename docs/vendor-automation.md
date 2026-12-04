# Public vendor placement in CI

Push and PR CI verifies the checked-in `vendor.lock.json` against on-disk bytes,
recreates every locked file from its pinned upstream commit, verifies again, and
runs the Python test suite. No workflow promotes or updates lock entries in CI;
the lock is the sole provenance record for vendored sources and LICENSE files.

`vendor.lock.json` is the acquisition contract: exact commit, Git blob and SHA-256
for every enrolled source and LICENSE. Each entry's `ref` is the same 40-hex
commit SHA as `commit`. Tests assert schema, hashes, and ref/commit alignment for
every file.

The parent `vendor_sync.py` is checked out only in CI (not vendored in this
repository). The commit is not pinned here: `scripts/parent_vendor_tools_resolve.py`
resolves the parent's default-branch tip at run time, after verifying the
repository id (`638801160`), and the checkout uses that SHA. Checkout credentials
are not persisted. Reusable-workflow references (`uses:`) cannot take an
expression, so they stay on the reviewed rollout commit.

ALM agents can use the same mechanism in a disposable checkout (the parent's
current `main`):

```bash
git clone --depth 1 https://github.com/myon-bioinformatics/myon-bioinformatics.git .vendor-sync-tools
python -S .vendor-sync-tools/vendor_sync.py check --manifest vendor.lock.json
python -S .vendor-sync-tools/vendor_sync.py materialize --manifest vendor.lock.json
python -S .vendor-sync-tools/vendor_sync.py check --manifest vendor.lock.json
```

Run the existing Python suite with its test-only dependencies after verification.
The shared tool rejects edited baseline copies before contacting upstream.

Cross-repository rollout: myon-bioinformatics/myon-bioinformatics#35. JUnit
failure identity remains tracked separately in myon-bioinformatics/myon-bioinformatics#22.

## What a green run covers

The primary Python job checks and materializes the lock, then runs unit tests and
default pytest. A separate Marp integration job exercises real PPTX conversion.
`failure-identity` correlates JUnit artifacts across jobs.

Vendor evidence is staged with the parent `vendor_stage.py` from the same resolved checkout (`locked` kind).
Do not retain a second checked-in copy of this CI tool. The unused `ci_status.py`
and `gh_workflow.py` copies are also retired; those operations remain available
from their canonical parent repository.
Membership comes from the lock only; legacy per-file provenance JSON sidecars are
retired. `vendor-evidence.json` records member SHA-256 values. Staging runs on
failure as well.

Pages/Docker continue shipping checked-in bytes; CI does not write back to main.
The existing `paths` trigger means upstream-only changes wait for a matching
consumer change.

The shared profile MIT LICENSE is included in staged evidence. Its adopted
commit and exact hashes are recorded in `vendor.lock.json`.

Parent CI tool resolution delegates to the locked canonical `gh_identity.py`
public repository identity and exact main-ref verifier. The duplicate Git
and REST resolution code, unused `gh_ops.py` copy and NVD parser copy are
retired. Git write operations and NVD parsing remain with their providers.

The catalog audit compares the checked-in lock before candidate enrollment.
Candidates are checked in a separate disposable root and never replace the
adopted lock or vendor bytes. Explicit catalog skips are not enrollment targets.
The parent consumer registry is compared directly without local retirement projections. The pinned merged parent #112 registry includes the flow workspace
runtime and records Ironmate #126 as its reviewed baseline. Parent CI verified
the adopted source blobs, LICENSE and child files at that immutable revision;
a later CI-only pin update leaves that adopted lock and runtime byte-for-byte unchanged.
