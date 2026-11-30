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

## Running Tests

```bash
pytest -v
```
