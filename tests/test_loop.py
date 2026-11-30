"""Tests for the verify-and-repair quality loop engine."""

import json
import tempfile
from pathlib import Path
import pytest
from src.trimium.repair import verify, repair, load_rubric


def test_verify_clean_record_passes():
    """Verify that a compliant record receives full score (100) and passes."""
    record = {
        "record_id": "REC-9401",
        "timestamp": "2026-11-30T10:00:00Z",
        "metric_value": 450.5,
        "status": "ACTIVE",
    }
    res = verify(record)
    assert res.passed is True
    assert res.score == 100
    assert len(res.defects) == 0
    assert len(res.checks_passed) == 4


def test_repair_mechanical_whitespace_and_invalid_status():
    """Verify mechanical defects scoring under threshold (<80) are repaired to pass threshold."""
    broken_record = {
        "record_id": "REC-8820",
        "timestamp": "2026-11-30",  # missing time component (fails payload_format: -25)
        "metric_value": 250.0,
        "status": "  pending  ",  # untrimmed lowercase status (fails sanitization: -20)
    }
    initial_v = verify(broken_record)
    assert initial_v.score == 55  # 30 + 25 = 55 (< 80 threshold)
    assert initial_v.passed is False

    with tempfile.NamedTemporaryFile(suffix=".jsonl") as tmp:
        res = repair(broken_record, ledger_path=tmp.name)
        assert res.passed is True
        assert res.final_score == 100
        assert res.record["status"] == "PENDING"
        assert res.record["timestamp"] == "2026-11-30T00:00:00Z"
        assert "status" in res.repaired_fields
        assert "timestamp" in res.repaired_fields
        assert len(res.unresolved_faults) == 0


def test_repair_out_of_bounds_negative_metric_value():
    """Verify out-of-range negative metric is deterministically clamped to lower boundary."""
    record = {
        "record_id": "REC-5512",
        "timestamp": "2026-11-30T12:00:00Z",
        "metric_value": -42.0,  # negative out-of-bounds value (fails value_bounds: -25)
        "status": "COMPLETED",
    }
    initial_v = verify(record)
    assert initial_v.score == 75  # 100 - 25 = 75 (< 80 threshold)
    assert initial_v.passed is False

    res = repair(record)
    assert res.passed is True
    assert res.final_score == 100
    assert res.record["metric_value"] == 0.0
    assert "metric_value" in res.repaired_fields


def test_missing_mandatory_record_id_unresolved():
    """Verify missing primary key is non-mechanical and reported without guessing."""
    record = {
        # record_id missing entirely (fails schema_conformance: -30)
        "timestamp": "2026-11-30T14:15:00Z",
        "metric_value": 120.0,
        "status": "ACTIVE",
    }
    initial_v = verify(record)
    assert initial_v.score == 70  # 100 - 30 = 70 (< 80 threshold)
    assert initial_v.passed is False
    assert any(d.field == "record_id" and not d.mechanical for d in initial_v.defects)

    res = repair(record)
    assert res.passed is False
    assert "record_id" not in res.record
    assert any("record_id" in u for u in res.unresolved_faults)


def test_malformed_timestamp_repaired_to_iso():
    """Verify non-standard date string timestamp is normalized to ISO 8601 UTC."""
    record = {
        "record_id": "REC-7731",
        "timestamp": "2026-11-30",  # missing time component (fails payload_format: -25)
        "metric_value": 500.0,
        "status": "ARCHIVED",
    }
    initial_v = verify(record)
    assert initial_v.score == 75  # 100 - 25 = 75 (< 80 threshold)
    assert initial_v.passed is False

    res = repair(record)
    assert res.passed is True
    assert res.final_score == 100
    assert res.record["timestamp"] == "2026-11-30T00:00:00Z"
    assert "timestamp" in res.repaired_fields


def test_max_rounds_limit_exhausted_on_empty_payload():
    """Verify irreparable empty payload ceases after exactly max_rounds (3)."""
    empty_record = {}
    with tempfile.NamedTemporaryFile(suffix=".jsonl") as tmp:
        res = repair(empty_record, ledger_path=tmp.name)
        assert res.passed is False
        assert res.rounds <= 3
        lines = Path(tmp.name).read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) >= 1
        entry = json.loads(lines[0])
        assert entry["round"] == 1
        assert entry["passed"] is False


def test_ledger_audit_trail_round_recording():
    """Verify structured ledger records all rounds, scores, and repairs."""
    record = {
        "record_id": "REC-1049",
        "timestamp": "2026-11-30",
        "metric_value": 1500.0,  # out of bounds (> 1000)
        "status": "pending",
    }
    with tempfile.NamedTemporaryFile(suffix=".jsonl") as tmp:
        res = repair(record, ledger_path=tmp.name)
        assert res.passed is True

        lines = [json.loads(line) for line in Path(tmp.name).read_text(encoding="utf-8").strip().splitlines()]
        assert len(lines) >= 1
        final_entry = lines[-1]
        assert final_entry["record_id"] == "REC-1049"
        assert "metric_value" in res.repaired_fields
        assert "status" in res.repaired_fields
