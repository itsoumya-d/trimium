import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
SKILL_MD = ROOT / "skills" / "trimium" / "SKILL.md"
README_MD = ROOT / "README.md"
SAMPLE_PAYLOAD = ROOT / "skills" / "trimium" / "fixtures" / "sample-payload.json"
SAMPLE_CHANGES = ROOT / "skills" / "trimium" / "fixtures" / "sample-changes.json"


def _run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    src_dir = str(ROOT / "src")
    env["PYTHONPATH"] = f"{src_dir}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_dir
    return subprocess.run(
        [sys.executable, "-m", "trimium.cli", *args],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_skill_markdown_structure():
    text = SKILL_MD.read_text(encoding="utf-8")
    steps = re.findall(r"^\d+\.\s+", text, flags=re.MULTILINE)
    assert len(steps) >= 5
    assert "When to use" in text or "Use this skill" in text
    assert "--approve" in text and "--apply" in text
    assert "python3 -m trimium.cli rubric" in text
    assert "python3 -m trimium.cli verify" in text
    assert "python3 -m trimium.cli repair" in text
    assert "python3 -m trimium.cli layers" in text


def test_readme_agent_install_section():
    text = README_MD.read_text(encoding="utf-8")
    assert "Use it from an agent" in text
    assert "git clone https://github.com/itsoumya-d/trimium.git" in text
    assert "pip install -e" in text
    assert "skills/trimium/SKILL.md" in text


def test_cli_read_only_steps_on_fixtures():
    p_rubric = _run_cli("rubric", "--rubric", "rubric.json")
    assert p_rubric.returncode == 0, p_rubric.stderr
    assert json.loads(p_rubric.stdout)["threshold"] == 80

    p_verify = _run_cli("verify", "--input", str(SAMPLE_PAYLOAD))
    assert p_verify.returncode == 2
    v_data = json.loads(p_verify.stdout)
    assert v_data["score"] == 30 and v_data["passed"] is False

    p_layers = _run_cli("layers", "--input", str(SAMPLE_CHANGES))
    assert p_layers.returncode == 0, p_layers.stderr
    l_data = json.loads(p_layers.stdout)
    assert sum(l_data["layer_counts"].values()) == 3
    assert l_data["time_saved_seconds"] > 0


def test_repair_dry_run_and_approval_gate(tmp_path):
    before_bytes = SAMPLE_PAYLOAD.read_bytes()
    p_dry = _run_cli("repair", "--input", str(SAMPLE_PAYLOAD))
    assert p_dry.returncode == 0, p_dry.stderr
    dry_data = json.loads(p_dry.stdout)
    assert dry_data["dry_run"] is True
    assert dry_data["final_score"] == 100
    assert SAMPLE_PAYLOAD.read_bytes() == before_bytes

    out_file = tmp_path / "repaired.json"
    ledger_file = tmp_path / "ledger.jsonl"
    p_refused = _run_cli(
        "repair", "--input", str(SAMPLE_PAYLOAD),
        "--apply", "--output", str(out_file), "--ledger", str(ledger_file),
    )
    assert p_refused.returncode == 2
    assert "Approval required" in p_refused.stderr
    assert not out_file.exists() and not ledger_file.exists()

    p_approved = _run_cli(
        "repair", "--input", str(SAMPLE_PAYLOAD),
        "--apply", "--approve", "--output", str(out_file), "--ledger", str(ledger_file),
    )
    assert p_approved.returncode == 0, p_approved.stderr
    assert out_file.is_file() and ledger_file.is_file()
    assert json.loads(out_file.read_text(encoding="utf-8"))["status"] == "PENDING"
    assert len(ledger_file.read_text(encoding="utf-8").strip().splitlines()) >= 1


def test_error_handling_missing_and_malformed(tmp_path):
    p_missing = _run_cli("verify", "--input", str(tmp_path / "missing.json"))
    assert p_missing.returncode == 1
    assert "Input file not found" in p_missing.stderr

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not-json", encoding="utf-8")
    p_bad = _run_cli("verify", "--input", str(bad_json))
    assert p_bad.returncode == 1
    assert "Malformed JSON" in p_bad.stderr
