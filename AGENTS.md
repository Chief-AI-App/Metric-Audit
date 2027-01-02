# Agent preferences (Mitch)

## Pull requests and CI

- Open PRs as **drafts** while work is in progress.
- **Batch commits** on the branch; avoid many tiny pushes that each trigger CI.
- Verify locally before marking ready:
  ```bash
  python3 -m unittest discover -s skills/metric-audit/tests -v && python3 scripts/check_definitions.py
  ```
- Do **not** push empty commits to re-trigger CI.
- Mark the PR **ready for review once** when the work is done (one transition draft → ready).
- Mitch tests locally and expects **one green CI run** on the ready PR before merge.