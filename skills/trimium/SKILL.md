# trimium Agent Skill

Use this skill whenever an AI coding agent (Claude Code, Codex, Cursor) needs to inspect `trimium`'s scoring rubric, verify incoming payload records for schema/format/bounds/sanitization compliance, preview deterministic repairs in dry-run mode, persist approved repairs with a JSONL audit trail, or select the lowest-cost automation layer for code changes without manually reading Python modules.

## Workflow Steps

1. Inspect the active scoring rubric and passing threshold (`>= 80`):
   ```bash
   python3 -m trimium.cli rubric --rubric rubric.json
   ```
   Good result: prints JSON showing `threshold: 80`, `max_rounds: 3`, and all 4 rubric checks (`schema_conformance`, `payload_format`, `value_bounds`, `sanitization`) with exit code `0`.

2. Verify a JSON payload read-only without modifying files:
   ```bash
   python3 -m trimium.cli verify --input skills/trimium/fixtures/sample-payload.json
   ```
   Good result: returns JSON with `score`, `passed`, `defects`, `checks_passed`, and `checks_failed`; exit code `0` when compliant (`score >= 80`) or exit code `2` listing exact defects when remediation is needed.

3. Preview mechanical repairs in dry-run mode (modifies nothing on disk):
   ```bash
   python3 -m trimium.cli repair --input skills/trimium/fixtures/sample-payload.json
   ```
   Good result: prints JSON with `dry_run: true`, `final_score: 100`, `passed: true`, `repaired_fields`, `unresolved_faults`, and `record` with exit code `0`, leaving source and ledger files untouched.

4. Stop for human approval before persisting repaired files (`--apply` refuses writes unless `--approve` is given):
   ```bash
   python3 -m trimium.cli repair --input skills/trimium/fixtures/sample-payload.json --apply --output /tmp/repaired.json --ledger /tmp/ledger.jsonl
   ```
   First run exits with code `2` and stderr explaining that `--approve` is required before modifying files. Only after explicit human approval, re-run with `--approve`:
   ```bash
   python3 -m trimium.cli repair --input skills/trimium/fixtures/sample-payload.json --apply --approve --output /tmp/repaired.json --ledger /tmp/ledger.jsonl
   ```
   Good result: prints `dry_run: false`, writes sanitized JSON to `/tmp/repaired.json`, appends audit entries to `/tmp/ledger.jsonl`, and exits `0`.

5. Compute a deterministic risk-layered test plan (`data` / `service` / `api` / `ui`):
   ```bash
   python3 -m trimium.cli layers --input skills/trimium/fixtures/sample-changes.json
   ```
   Good result: prints JSON containing `layer_counts`, `time_saved_seconds`, and per-change layer/artifact assignments with exit code `0`.
