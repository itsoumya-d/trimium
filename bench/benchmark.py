"""Reproducible benchmark suite for trimium verify-and-repair and layer selection."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from trimium.layer_selector import ChangeRisk, select_test_layers
from trimium.repair import repair, verify

DEFAULT_CORPUS = Path(__file__).resolve().parent / "corpus.json"
DEFAULT_OUTPUT = ROOT / "results" / "benchmark_latest.json"


def _percentile(sorted_vals: List[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(round((pct / 100.0) * (len(sorted_vals) - 1))))
    return sorted_vals[idx]


def load_corpus(corpus_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load the fixed benchmark payload and change-risk corpus."""
    target = corpus_path or DEFAULT_CORPUS
    return json.loads(target.read_text(encoding="utf-8"))


def run_benchmark(corpus_path: Optional[Path] = None) -> Dict[str, Any]:
    """Execute verify-before, repair-after, and layer-selection benchmarks."""
    corpus = load_corpus(corpus_path)
    payloads: List[Dict[str, Any]] = corpus["payloads"]
    changes_raw: List[Dict[str, Any]] = corpus["changes"]
    rubric_path = str(ROOT / "rubric.json")

    before_scores: List[int] = []
    before_passed = 0
    for item in payloads:
        v = verify(item["record"], rubric_path=rubric_path)
        before_scores.append(v.score)
        if v.passed:
            before_passed += 1

    after_scores: List[int] = []
    after_passed = 0
    repairable_total = 0
    repairable_passed = 0
    non_mech_total = 0
    non_mech_flagged_untouched = 0
    total_rounds = 0
    latencies_ms: List[float] = []

    t0 = time.perf_counter()
    for item in payloads:
        category = item["category"]
        rec = dict(item["record"])
        r_start = time.perf_counter()
        res = repair(rec, rubric_path=rubric_path)
        latencies_ms.append((time.perf_counter() - r_start) * 1000.0)

        after_scores.append(res.final_score)
        total_rounds += res.rounds
        if res.passed:
            after_passed += 1
        if category == "non_mechanical":
            non_mech_total += 1
            if not res.passed and res.unresolved_faults and not res.repaired_fields:
                non_mech_flagged_untouched += 1
        else:
            repairable_total += 1
            if res.passed:
                repairable_passed += 1

    total_repair_s = max(time.perf_counter() - t0, 1e-9)
    lat_sorted = sorted(latencies_ms)

    changes = [ChangeRisk(**c) for c in changes_raw]
    t1 = time.perf_counter()
    plan = select_test_layers(changes)
    selector_ms = (time.perf_counter() - t1) * 1000.0

    n_payloads = len(payloads)
    before_mean = round(sum(before_scores) / n_payloads, 2)
    after_mean = round(sum(after_scores) / n_payloads, 2)
    repairable_before_pass = round(100.0 * before_passed / max(repairable_total, 1), 2)
    repairable_after_pass = round(100.0 * repairable_passed / max(repairable_total, 1), 2)
    savings_pct = round(100.0 * plan.time_saved_seconds / max(plan.baseline_ui_seconds, 1), 2)

    return {
        "corpus_version": corpus["version"],
        "payload_count": n_payloads,
        "repairable_count": repairable_total,
        "non_mechanical_count": non_mech_total,
        "before": {
            "mean_score": before_mean,
            "passed_count": before_passed,
            "repairable_pass_rate_pct": repairable_before_pass,
        },
        "after": {
            "mean_score": after_mean,
            "passed_count": after_passed,
            "repairable_pass_rate_pct": repairable_after_pass,
            "non_mechanical_preserved_pct": round(
                100.0 * non_mech_flagged_untouched / max(non_mech_total, 1), 2
            ),
            "avg_rounds": round(total_rounds / n_payloads, 2),
        },
        "repair_performance": {
            "total_ms": round(total_repair_s * 1000.0, 2),
            "throughput_records_per_sec": round(n_payloads / total_repair_s, 1),
            "p50_ms": round(_percentile(lat_sorted, 50), 4),
            "p95_ms": round(_percentile(lat_sorted, 95), 4),
        },
        "layer_selector": {
            "changes_count": len(changes),
            "baseline_ui_seconds": plan.baseline_ui_seconds,
            "layered_estimated_seconds": plan.estimated_seconds,
            "time_saved_seconds": plan.time_saved_seconds,
            "time_saved_pct": savings_pct,
            "runtime_ms": round(selector_ms, 4),
            "layer_counts": plan.layer_counts,
        },
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run trimium benchmark suite.")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--no-write", action="store_true")
    args = parser.parse_args(argv)

    summary = run_benchmark(args.corpus)
    if not args.no_write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
