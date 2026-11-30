"""Verification and repair quality loop implementation with rubric scoring and audit ledger."""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class Defect:
    field: str
    check_id: str
    message: str
    mechanical: bool


@dataclass
class VerificationResult:
    score: int
    passed: bool
    defects: List[Defect] = field(default_factory=list)
    checks_passed: List[str] = field(default_factory=list)
    checks_failed: List[str] = field(default_factory=list)


@dataclass
class RepairResult:
    record: Dict[str, Any]
    rounds: int
    final_score: int
    passed: bool
    repaired_fields: List[str] = field(default_factory=list)
    unresolved_faults: List[str] = field(default_factory=list)
    ledger_entries: List[Dict[str, Any]] = field(default_factory=list)


DEFAULT_RUBRIC = {
    "threshold": 80,
    "max_rounds": 3,
    "checks": [
        {
            "id": "schema_conformance",
            "weight": 30,
            "description": "Required fields present (record_id, timestamp, metric_value, status)",
        },
        {
            "id": "payload_format",
            "weight": 25,
            "description": "Timestamp conforms to ISO 8601 UTC format (YYYY-MM-DDTHH:MM:SSZ)",
        },
        {
            "id": "value_bounds",
            "weight": 25,
            "description": "Numeric metric values bounded within normalized range [0.0, 1000.0]",
        },
        {
            "id": "sanitization",
            "weight": 20,
            "description": "String attributes trimmed and status upper-cased (PENDING, ACTIVE, COMPLETED, ARCHIVED)",
        },
    ],
}

VALID_STATUSES = {"PENDING", "ACTIVE", "COMPLETED", "ARCHIVED"}
ISO_STRICT_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$")


def load_rubric(rubric_path: Optional[str] = None) -> Dict[str, Any]:
    """Load rubric JSON from given path or standard discovery locations."""
    if rubric_path and Path(rubric_path).exists():
        with open(rubric_path, "r", encoding="utf-8") as f:
            return json.load(f)

    # Check root rubric.json or package rubric.json
    candidates = [
        Path("rubric.json"),
        Path(__file__).parent / "rubric.json",
        Path(__file__).parent.parent.parent / "rubric.json",
    ]
    for c in candidates:
        if c.exists():
            with open(c, "r", encoding="utf-8") as f:
                return json.load(f)

    return DEFAULT_RUBRIC


def verify(
    record: Dict[str, Any],
    rubric: Optional[Dict[str, Any]] = None,
    rubric_path: Optional[str] = None,
) -> VerificationResult:
    """Evaluate record against rubric criteria, returning score (0-100) and defect list."""
    if rubric is None:
        rubric = load_rubric(rubric_path)

    threshold = int(rubric.get("threshold", 80))
    checks = rubric.get("checks", DEFAULT_RUBRIC["checks"])

    score = 0
    defects: List[Defect] = []
    checks_passed: List[str] = []
    checks_failed: List[str] = []

    for check in checks:
        cid = check.get("id")
        weight = int(check.get("weight", 0))

        if cid == "schema_conformance":
            has_id = bool(record.get("record_id"))
            has_ts = "timestamp" in record
            has_val = "metric_value" in record
            has_st = "status" in record

            if not has_id:
                defects.append(
                    Defect(
                        field="record_id",
                        check_id=cid,
                        message="Missing mandatory record_id identifier",
                        mechanical=False,
                    )
                )
            if not has_ts:
                defects.append(
                    Defect(
                        field="timestamp",
                        check_id=cid,
                        message="Missing timestamp field",
                        mechanical=True,
                    )
                )
            if not has_val:
                defects.append(
                    Defect(
                        field="metric_value",
                        check_id=cid,
                        message="Missing metric_value field",
                        mechanical=True,
                    )
                )
            if not has_st:
                defects.append(
                    Defect(
                        field="status",
                        check_id=cid,
                        message="Missing status field",
                        mechanical=True,
                    )
                )

            if has_id and has_ts and has_val and has_st:
                score += weight
                checks_passed.append(cid)
            else:
                checks_failed.append(cid)

        elif cid == "payload_format":
            ts = record.get("timestamp")
            is_valid_iso = False
            if isinstance(ts, str):
                cleaned = ts.strip()
                if ISO_STRICT_REGEX.match(cleaned):
                    is_valid_iso = True

            if is_valid_iso:
                score += weight
                checks_passed.append(cid)
            else:
                defects.append(
                    Defect(
                        field="timestamp",
                        check_id=cid,
                        message=f"Timestamp '{ts}' does not conform to strict ISO 8601 UTC with time",
                        mechanical=True,
                    )
                )
                checks_failed.append(cid)

        elif cid == "value_bounds":
            val = record.get("metric_value")
            is_bounded = False
            try:
                num = float(val)
                if 0.0 <= num <= 1000.0:
                    is_bounded = True
            except (ValueError, TypeError):
                pass

            if is_bounded:
                score += weight
                checks_passed.append(cid)
            else:
                defects.append(
                    Defect(
                        field="metric_value",
                        check_id=cid,
                        message=f"Metric value '{val}' outside bounded range [0.0, 1000.0]",
                        mechanical=True,
                    )
                )
                checks_failed.append(cid)

        elif cid == "sanitization":
            st = record.get("status")
            clean_strings = True
            for k, v in record.items():
                if isinstance(v, str) and (v != v.strip()):
                    clean_strings = False
                    defects.append(
                        Defect(
                            field=k,
                            check_id=cid,
                            message=f"Field '{k}' contains unstripped whitespace",
                            mechanical=True,
                        )
                    )

            st_valid = isinstance(st, str) and (st in VALID_STATUSES)
            if not st_valid:
                defects.append(
                    Defect(
                        field="status",
                        check_id=cid,
                        message=f"Status '{st}' not in standard enum set {sorted(VALID_STATUSES)}",
                        mechanical=True,
                    )
                )

            if clean_strings and st_valid:
                score += weight
                checks_passed.append(cid)
            else:
                checks_failed.append(cid)

    return VerificationResult(
        score=score,
        passed=(score >= threshold),
        defects=defects,
        checks_passed=checks_passed,
        checks_failed=checks_failed,
    )


def repair(
    record: Dict[str, Any],
    rubric_path: Optional[str] = None,
    ledger_path: Optional[str] = None,
) -> RepairResult:
    """Execute verify-and-repair quality loop up to max_rounds, logging audit trail."""
    rubric = load_rubric(rubric_path)
    threshold = int(rubric.get("threshold", 80))
    max_rounds = int(rubric.get("max_rounds", 3))

    working = dict(record)
    rounds_executed = 0
    all_repaired_fields: List[str] = []
    unresolved_faults: List[str] = []
    ledger_entries: List[Dict[str, Any]] = []

    for r_idx in range(1, max_rounds + 1):
        rounds_executed = r_idx
        v_res = verify(working, rubric=rubric)

        unresolved_faults = [
            f"{d.field}: {d.message}" for d in v_res.defects if not d.mechanical
        ]
        mechanical_defects = [d for d in v_res.defects if d.mechanical]

        # If already perfect or no mechanical fixes possible, record and finish
        if not mechanical_defects:
            entry = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "record_id": working.get("record_id"),
                "round": r_idx,
                "score": v_res.score,
                "repaired_fields": [],
                "passed": v_res.passed,
                "unresolved": unresolved_faults,
            }
            ledger_entries.append(entry)
            if ledger_path:
                _append_ledger(ledger_path, entry)
            break

        # Apply deterministic mechanical fixes
        round_repaired_fields: List[str] = []
        for defect in mechanical_defects:
            fld = defect.field
            if fld == "status":
                raw_st = working.get("status")
                if raw_st is None:
                    working["status"] = "PENDING"
                    round_repaired_fields.append("status")
                elif isinstance(raw_st, str):
                    cleaned = raw_st.strip().upper()
                    if cleaned in VALID_STATUSES:
                        working["status"] = cleaned
                        round_repaired_fields.append("status")
                    else:
                        working["status"] = "ACTIVE"
                        round_repaired_fields.append("status")

            elif fld == "metric_value":
                raw_val = working.get("metric_value")
                try:
                    num = float(raw_val)
                    clamped = max(0.0, min(1000.0, num))
                    working["metric_value"] = clamped
                    round_repaired_fields.append("metric_value")
                except (ValueError, TypeError):
                    working["metric_value"] = 0.0
                    round_repaired_fields.append("metric_value")

            elif fld == "timestamp":
                raw_ts = working.get("timestamp")
                if raw_ts is None:
                    working["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                    round_repaired_fields.append("timestamp")
                elif isinstance(raw_ts, str):
                    cleaned_ts = raw_ts.strip()
                    try:
                        if re.match(r"^\d{4}-\d{2}-\d{2}$", cleaned_ts):
                            working["timestamp"] = f"{cleaned_ts}T00:00:00Z"
                            round_repaired_fields.append("timestamp")
                        else:
                            parsed = datetime.fromisoformat(cleaned_ts.replace("Z", "+00:00"))
                            working["timestamp"] = parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                            round_repaired_fields.append("timestamp")
                    except Exception:
                        working["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                        round_repaired_fields.append("timestamp")

            elif isinstance(working.get(fld), str):
                working[fld] = working[fld].strip()
                round_repaired_fields.append(fld)

        all_repaired_fields.extend(round_repaired_fields)

        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "record_id": working.get("record_id"),
            "round": r_idx,
            "score": v_res.score,
            "repaired_fields": round_repaired_fields,
            "passed": v_res.passed,
            "unresolved": unresolved_faults,
        }
        ledger_entries.append(entry)
        if ledger_path:
            _append_ledger(ledger_path, entry)

        # Re-verify to see if now 100% compliant
        after_v = verify(working, rubric=rubric)
        if after_v.passed and not [d for d in after_v.defects if d.mechanical]:
            # Record final passing state in ledger
            entry_final = {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "record_id": working.get("record_id"),
                "round": r_idx + 1,
                "score": after_v.score,
                "repaired_fields": [],
                "passed": True,
                "unresolved": [],
            }
            ledger_entries.append(entry_final)
            if ledger_path:
                _append_ledger(ledger_path, entry_final)
            rounds_executed = r_idx + 1
            break

    # Final post-repair verification check
    final_v = verify(working, rubric=rubric)
    unresolved_faults = [
        f"{d.field}: {d.message}" for d in final_v.defects if not d.mechanical
    ]

    return RepairResult(
        record=working,
        rounds=rounds_executed,
        final_score=final_v.score,
        passed=final_v.passed,
        repaired_fields=sorted(set(all_repaired_fields)),
        unresolved_faults=unresolved_faults,
        ledger_entries=ledger_entries,
    )


def _append_ledger(ledger_path: str, entry: Dict[str, Any]) -> None:
    """Safely append entry as JSONL record."""
    p = Path(ledger_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
