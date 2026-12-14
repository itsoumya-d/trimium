# trimium

Payload verification and automated repair quality loop engine.

`trimium` enforces strict data quality standards through rubric-based scoring, automated mechanical repair, and persistent audit ledgers.

## Verify-and-Repair Quality Loop

The engine evaluates incoming data payloads against an explicit scoring rubric (`rubric.json`). Records scoring below threshold (80/100) enter an iterative repair loop (up to 3 rounds) that deterministically resolves mechanical defects, logs each attempt in an audit ledger (`ledger.jsonl`), and reports non-mechanical faults for human review without guessing.

### Scoring Rubric

| Check ID | Weight | Threshold | Description |
|---|---|---|---|
| `schema_conformance` | 30 | Pass | Required fields present (`record_id`, `timestamp`, `metric_value`, `status`). Missing `record_id` is non-mechanical. |
| `payload_format` | 25 | Pass | Timestamp conforms to ISO 8601 UTC format (`YYYY-MM-DDTHH:MM:SSZ`). |
| `value_bounds` | 25 | Pass | Numeric metric value bounded within normalized range `[0.0, 1000.0]`. |
| `sanitization` | 20 | Pass | String attributes trimmed of whitespace; status normalized to standard enum set. |

**Total Score:** 100  
**Passing Threshold:** 80  
**Maximum Rounds:** 3  

### Before / After Repair Example

#### Input Payload (Score: 55 / 100 — Failed)
```json
{
  "record_id": "REC-1049",
  "timestamp": "2026-11-30",
  "metric_value": 1500.0,
  "status": "  pending  "
}
```
- `schema_conformance`: 30 pts (Passed)
- `payload_format`: 0 pts (Failed: missing ISO 8601 time component)
- `value_bounds`: 0 pts (Failed: 1500.0 exceeds 1000.0 limit)
- `sanitization`: 0 pts (Failed: untrimmed lowercase status)

#### Repaired Output (Score: 100 / 100 — Passed in Round 1)
```json
{
  "record_id": "REC-1049",
  "timestamp": "2026-11-30T00:00:00Z",
  "metric_value": 1000.0,
  "status": "PENDING"
}
```

#### Ledger Audit Entry (`ledger.jsonl`)
```json
{
  "timestamp": "2026-11-30T06:30:00Z",
  "record_id": "REC-1049",
  "round": 1,
  "score": 55,
  "repaired_fields": ["status", "metric_value", "timestamp"],
  "passed": true,
  "unresolved": []
}
```

## Risk-Layered Test Selector

`trimium.select_test_layers` assigns each code or contract change to the cheapest effective automation layer across **`data`**, **`service`**, **`api`**, and **`ui`**, generates the matching test artifact type (`dataset_fixture`, `domain_spec`, `contract_suite`, `e2e_journey`), and applies deterministic guardrails around optional offline `AiTriageAdvisor` maintenance suggestions (no hidden network calls or secrets).

### Example

```python
from trimium import ChangeRisk, select_test_layers

plan = select_test_layers([
    ChangeRisk("CHG-1", "schema", "critical", blast_radius=3),
    ChangeRisk("CHG-2", "business_rule", "high", current_layer="ui"),
    ChangeRisk("CHG-3", "workflow", "medium", flakiness=0.75, user_visible=True),
])
print(plan.layer_counts, plan.time_saved_seconds)
```

**Limits:** Uses static deterministic heuristics (`flakiness >= 0.70`, visibility, domain mapping) and an explicit in-process advisor interface; it does not discover tests from the filesystem or execute test runners directly.

## Use it from an agent

Install and run in Claude Code, Codex, or Cursor:
```bash
git clone https://github.com/itsoumya-d/trimium.git && cd trimium
pip install -e ".[test]"
cp -R skills/trimium ~/.claude/skills/trimium
```
First prompt to give your agent:
> "Use `skills/trimium/SKILL.md` to verify `skills/trimium/fixtures/sample-payload.json`, preview repairs without editing files, and compute a risk-layered test plan for `skills/trimium/fixtures/sample-changes.json`."

Measured with `python3 -m trimium.cli repair --input skills/trimium/fixtures/sample-payload.json` from a clean clone: before this skill, `0/5` steps had a runnable CLI (exit `1`); after, `1` command executes dry-run repair (`score 30 -> 100` in `0.106s`) and `--apply` enforces `--approve` before modifying files.

## Benchmark

Run the reproducible synthetic benchmark on the 500-payload + 200-change corpus (`bench/corpus.json`):

```bash
python3 bench/benchmark.py
```

Results are written to `results/benchmark_latest.json`.

### Verify-and-Repair Quality & Throughput (500 Payloads: 450 Repairable, 50 Non-Mechanical)

| Metric | Before Repair (`verify`) | After Repair (`repair`) |
|---|---|---|
| Mean rubric score (0–100) | 59.5 | 97.0 |
| Payloads passing threshold (>= 80) | 100 / 500 | 450 / 500 |
| Repairable pass rate | 22.22% (100 / 450) | 100.0% (450 / 450) |
| Non-mechanical faults left untouched | — | 100.0% (50 / 50) |
| Total batch runtime | — | 53.58 ms (`9,332.3` records/s) |
| Per-record latency (`p50` / `p95`) | — | `0.0775 ms` / `0.2424 ms` |

### Risk-Layered Test Selector (200 Code Changes)

| Strategy | Estimated Suite Runtime | Time Saved | Distribution (`data` / `service` / `api` / `ui`) |
|---|---|---|---|
| Baseline UI-only | `6,000 s` | `0 s` | `0 / 0 / 0 / 200` |
| `select_test_layers` | `1,660 s` | `4,340 s` (`72.33%`) | `50 / 50 / 70 / 30` |

**Limits:** Benchmark timings come from synthetic in-memory JSON records (`bench/corpus.json`) on a single machine (`1.55 ms` selector runtime, `53.58 ms` repair batch) and do not measure disk-bound JSONL ledger flushing at scale or network I/O.

## Running Tests

```bash
pytest -v
```
