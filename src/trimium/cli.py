"""Thin CLI wrapper exposing trimium rubric, verify, repair, and layer selection to agents."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys
from typing import Any, Optional, Sequence

from .layer_selector import ChangeRisk, LayerSelectionError, select_test_layers
from .repair import load_rubric, repair, verify


def _read_json(path_str: str) -> Any:
    path = Path(path_str)
    if not path.is_file():
        raise FileNotFoundError(f"Input file not found: {path_str}. Provide an existing JSON path.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in {path_str}: {exc}") from exc


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="trimium.cli", description="Agent-runnable CLI for trimium workflows.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_rubric = sub.add_parser("rubric", help="Print active verification rubric")
    p_rubric.add_argument("--rubric", default=None)

    p_verify = sub.add_parser("verify", help="Read-only verification of a JSON payload")
    p_verify.add_argument("--input", required=True)
    p_verify.add_argument("--rubric", default=None)

    p_repair = sub.add_parser("repair", help="Dry-run or approved mechanical payload repair")
    p_repair.add_argument("--input", required=True)
    p_repair.add_argument("--rubric", default=None)
    p_repair.add_argument("--apply", action="store_true", help="Write repaired record and ledger")
    p_repair.add_argument("--approve", action="store_true", help="Confirm human approval for writes")
    p_repair.add_argument("--output", default=None)
    p_repair.add_argument("--ledger", default=None)

    p_layers = sub.add_parser("layers", help="Compute risk-layered automation plan")
    p_layers.add_argument("--input", required=True)

    args = parser.parse_args(argv)
    try:
        if args.cmd == "rubric":
            print(json.dumps(load_rubric(args.rubric), indent=2))
            return 0

        if args.cmd == "verify":
            payload = _read_json(args.input)
            if not isinstance(payload, dict):
                raise ValueError("Payload JSON must be an object.")
            res = verify(payload, rubric_path=args.rubric)
            print(json.dumps({
                "score": res.score,
                "passed": res.passed,
                "checks_passed": res.checks_passed,
                "checks_failed": res.checks_failed,
                "defects": [asdict(d) for d in res.defects],
            }, indent=2))
            return 0 if res.passed else 2

        if args.cmd == "repair":
            if args.apply and not args.approve:
                print(
                    "Approval required: re-run with --apply --approve to modify files on disk.",
                    file=sys.stderr,
                )
                return 2
            payload = _read_json(args.input)
            if not isinstance(payload, dict):
                raise ValueError("Payload JSON must be an object.")
            ledger = args.ledger if (args.apply and args.approve) else None
            res = repair(payload, rubric_path=args.rubric, ledger_path=ledger)
            if args.apply and args.approve and args.output:
                out_path = Path(args.output)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(json.dumps(res.record, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({
                "dry_run": not (args.apply and args.approve),
                "rounds": res.rounds,
                "final_score": res.final_score,
                "passed": res.passed,
                "repaired_fields": res.repaired_fields,
                "unresolved_faults": res.unresolved_faults,
                "record": res.record,
            }, indent=2))
            return 0 if res.passed else 2

        if args.cmd == "layers":
            raw = _read_json(args.input)
            if not isinstance(raw, list) or not raw:
                raise ValueError("Changes JSON must be a non-empty array of ChangeRisk objects.")
            changes = [ChangeRisk(**item) for item in raw]
            plan = select_test_layers(changes)
            print(json.dumps({
                "layer_counts": plan.layer_counts,
                "time_saved_seconds": plan.time_saved_seconds,
                "assignments": [
                    {**asdict(t), "layer": t.layer.value} for t in plan.assignments
                ],
            }, indent=2))
            return 0

    except (FileNotFoundError, ValueError, TypeError, LayerSelectionError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
