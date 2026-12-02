"""Tests for risk-based multi-layer test selection across data, service, API, and UI."""

import tempfile
from pathlib import Path
import pytest
from src.trimium.layer_selector import ARTIFACT_BY_LAYER, AutomationLayer, ChangeRisk, LayerSelectionError, select_test_layers


class _HealthyAdvisor:
    def suggest(self, items):
        return [{
            "change_id": items[0].change_id,
            "recommended_layer": "api",
            "maintenance_action": "extract_contract_check",
            "rationale": "Split UI assertion into faster contract verification.",
        }]


class _TimeoutAdvisor:
    def suggest(self, items):
        raise TimeoutError("advisor inference timed out after 5s")


class _BadLayerAdvisor:
    def suggest(self, items):
        return [{"change_id": items[0].change_id, "recommended_layer": "browser_magic", "rationale": "Invalid."}]


def test_select_test_layers_normal_four_layer_routing():
    """Normal multi-layer input routes each domain to its right cost-effective layer."""
    plan = select_test_layers([
        ChangeRisk("CHG-1", "schema", "critical", blast_radius=3),
        ChangeRisk("CHG-2", "business_rule", "high", blast_radius=2, current_layer="ui"),
        ChangeRisk("CHG-3", "contract", "medium", blast_radius=1),
        ChangeRisk("CHG-4", "workflow", "high", blast_radius=2, user_visible=True),
    ])
    layers = {a.change_id: a.layer for a in plan.assignments}
    actions = {a.change_id: a.maintenance_action for a in plan.assignments}
    assert layers == {"CHG-1": AutomationLayer.DATA, "CHG-2": AutomationLayer.SERVICE, "CHG-3": AutomationLayer.API, "CHG-4": AutomationLayer.UI}
    assert actions["CHG-2"] == "shift_left_to_service"
    assert plan.time_saved_seconds > 0


def test_select_test_layers_empty_input_rejected():
    """Empty change batch fails explicitly instead of producing an empty plan."""
    with pytest.raises(LayerSelectionError, match="must not be empty"):
        select_test_layers([])


@pytest.mark.parametrize("bad_item,match", [
    (ChangeRisk("", "schema", "high"), "non-empty string"),
    (ChangeRisk("CHG-X", "unknown_layer", "high"), "Unsupported risk domain"),
    (ChangeRisk("CHG-X", "schema", "blocker"), "Unsupported severity"),
    (ChangeRisk("CHG-X", "schema", "high", blast_radius=0), "blast_radius"),
    (ChangeRisk("CHG-X", "schema", "high", flakiness=1.2), "flakiness"),
])
def test_select_test_layers_malformed_inputs_rejected(bad_item, match):
    """Malformed domain, severity, bounds, or identifier fields raise clear errors."""
    with pytest.raises(LayerSelectionError, match=match):
        select_test_layers([bad_item])


def test_select_test_layers_boundary_flakiness_cutoff():
    """Flakiness below cutoff (0.69) keeps UI; at cutoff (0.70) or 1.0 triggers mitigation."""
    plan = select_test_layers([
        ChangeRisk("CHG-B1", "workflow", "medium", flakiness=0.69, user_visible=True),
        ChangeRisk("CHG-B2", "workflow", "medium", flakiness=0.70, user_visible=True),
        ChangeRisk("CHG-B3", "business_rule", "low", flakiness=1.0),
    ])
    by_id = {a.change_id: a for a in plan.assignments}
    assert by_id["CHG-B1"].layer is AutomationLayer.UI
    assert by_id["CHG-B2"].layer is AutomationLayer.API
    assert by_id["CHG-B2"].maintenance_action == "shift_left_to_api"
    assert by_id["CHG-B3"].layer is AutomationLayer.SERVICE
    assert by_id["CHG-B3"].maintenance_action == "quarantine_flaky"


def test_select_test_layers_missing_or_corrupt_rubric_fails():
    """Missing explicit rubric dependency or malformed JSON raises LayerSelectionError."""
    item = [ChangeRisk("CHG-R1", "contract", "high")]
    with pytest.raises(LayerSelectionError, match="not found"):
        select_test_layers(item, rubric_path="/nonexistent/path/rubric.json")
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8") as tmp:
        tmp.write("{not-valid-json")
        tmp.flush()
        with pytest.raises(LayerSelectionError, match="Malformed rubric file"):
            select_test_layers(item, rubric_path=tmp.name)


def test_select_test_layers_advisor_timeout_and_bad_response_fail_clearly():
    """Failing or malformed AI advisor dependency fails cleanly without silent fallback."""
    item = [ChangeRisk("CHG-A1", "workflow", "high", user_visible=True)]
    with pytest.raises(LayerSelectionError, match="advisor failed"):
        select_test_layers(item, advisor=_TimeoutAdvisor())
    with pytest.raises(LayerSelectionError, match="invalid layer"):
        select_test_layers(item, advisor=_BadLayerAdvisor())
    guided = select_test_layers(item, advisor=_HealthyAdvisor())
    assert guided.assignments[0].layer is AutomationLayer.API
    assert guided.assignments[0].maintenance_action == "extract_contract_check"


def test_select_test_layers_guardrail_and_coverage_invariants():
    """All inputs stay covered 1:1, cost never exceeds UI baseline, and artifacts match layer."""
    changes = [
        ChangeRisk("C1", "schema", "critical", blast_radius=5),
        ChangeRisk("C2", "workflow", "low", user_visible=False),
        ChangeRisk("C3", "contract", "high", flakiness=0.0),
    ]

    class _PushCriticalToUi:
        def suggest(self, items):
            return [{"change_id": "C1", "recommended_layer": "ui", "rationale": "Run via browser UI."}]

    rubric = Path(__file__).resolve().parent.parent / "rubric.json"
    plan = select_test_layers(changes, rubric_path=str(rubric), advisor=_PushCriticalToUi())
    assert len(plan.assignments) == len(changes)
    assert sum(plan.layer_counts.values()) == len(changes)
    assert 0 < plan.estimated_seconds <= plan.baseline_ui_seconds
    assert plan.assignments[0].layer is AutomationLayer.DATA
    assert plan.assignments[0].guardrail_applied is True
    for assigned in plan.assignments:
        assert assigned.artifact == ARTIFACT_BY_LAYER[assigned.layer]
