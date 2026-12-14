"""Tests verifying the trimium benchmark corpus, metrics, and determinism."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bench.benchmark import DEFAULT_CORPUS, load_corpus, run_benchmark


def test_benchmark_corpus_structure():
    corpus = load_corpus(DEFAULT_CORPUS)
    assert corpus["version"] == "1.0"
    assert len(corpus["payloads"]) == 500
    assert len(corpus["changes"]) == 200


def test_benchmark_metrics_and_safety():
    summary = run_benchmark(DEFAULT_CORPUS)
    assert summary["payload_count"] == 500
    assert summary["repairable_count"] == 450
    assert summary["non_mechanical_count"] == 50

    assert summary["before"]["mean_score"] < 75.0
    assert summary["after"]["mean_score"] > summary["before"]["mean_score"]
    assert summary["after"]["repairable_pass_rate_pct"] == 100.0
    assert summary["after"]["non_mechanical_preserved_pct"] == 100.0

    ls = summary["layer_selector"]
    assert ls["changes_count"] == 200
    assert ls["time_saved_seconds"] > 0
    assert ls["layered_estimated_seconds"] < ls["baseline_ui_seconds"]
