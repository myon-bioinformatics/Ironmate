# Repository guidance

## Scope

- Read the relevant documentation, source, and existing workflows before changing anything.
- Keep changes scoped to the request. Do not refactor unrelated code or upgrade dependencies without an explicit request.
- Preserve existing CI, deployment, and GitHub Pages configuration unless the task specifically requires a change.
- For review-only requests, report findings without editing files, creating commits, or opening a pull request unless implementation is requested.

## Workflow changes

- When modifying `.github/workflows/`, ensure actionlint passes.
- Quote YAML scalar values that contain `: ` or special characters.
- Do not broaden workflow permissions or alter deployment settings without a clear need.

## Validation and delivery

- Run the smallest relevant checks already supported by the repository.
- Work on a feature branch and open a pull request; do not merge without explicit approval.
- In each PR, summarize the change, verification performed, and any known limitations.

## RFP: cross-repository capability reuse and handoff

Apply [Responsibility-First Placement (RFP)](https://github.com/myon-bioinformatics/myon-bioinformatics/blob/main/docs/small-runtime-principles.md#responsibility-first-module-placement-rfp) before implementing a feature or fulfilling a natural-language request.

1. Decompose the requested outcome into capabilities, inputs, outputs, constraints and acceptance checks.
2. Search relevant public, non-archived sibling repositories for *real* implemented APIs, source, tests and callers. Record their revisions; names, plans and unmerged PRs are not proof of availability.
3. Identify the canonical owner of each capability. Reuse or extend that API, keeping specialized adapters at their proper consumer boundary; do not recreate shared algorithms locally.
4. Where functionality overlaps, migrate verified consumers, imports, CLI and CI to the chosen owner and delete obsolete copies/aliases. Avoid compatibility shims and extra dependencies unless the task explicitly needs them.
5. Validate actual integration, negative inputs and provenance, respecting fixed SHA, subtree and evidence contracts.

For every feature PR, include a concise **RFP / responsibility placement** note: requested capability, canonical owners/API links and revisions, reused vs. missing work, duplicates retired, consumer/tests checked and unverified limitations. Leave enough detail for the next AI to continue without rediscovering or reimplementing the same function.

