"""Risk-based multi-layer test selection across data, service, API, and UI layers."""

import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence, Tuple


class LayerSelectionError(ValueError):
    """Raised when risk inputs, rubric dependencies, or advisor outputs are invalid."""


class AutomationLayer(str, Enum):
    DATA = "data"
    SERVICE = "service"
    API = "api"
    UI = "ui"


class RiskDomain(str, Enum):
    SCHEMA = "schema"
    BUSINESS_RULE = "business_rule"
    CONTRACT = "contract"
    WORKFLOW = "workflow"


LAYER_COST_SECONDS: Dict[AutomationLayer, int] = {
    AutomationLayer.DATA: 1,
    AutomationLayer.SERVICE: 3,
    AutomationLayer.API: 8,
    AutomationLayer.UI: 30,
}
ARTIFACT_BY_LAYER: Dict[AutomationLayer, str] = {
    AutomationLayer.DATA: "dataset_fixture",
    AutomationLayer.SERVICE: "domain_spec",
    AutomationLayer.API: "contract_suite",
    AutomationLayer.UI: "e2e_journey",
}
DOMAIN_DEFAULT_LAYER: Dict[RiskDomain, AutomationLayer] = {
    RiskDomain.SCHEMA: AutomationLayer.DATA,
    RiskDomain.BUSINESS_RULE: AutomationLayer.SERVICE,
    RiskDomain.CONTRACT: AutomationLayer.API,
    RiskDomain.WORKFLOW: AutomationLayer.UI,
}
SEVERITY_PRIORITY: Dict[str, Tuple[str, float]] = {
    "critical": ("P0", 1.0),
    "high": ("P1", 0.75),
    "medium": ("P2", 0.50),
    "low": ("P3", 0.25),
}
FLAKY_SHIFT_CUTOFF = 0.70


@dataclass(frozen=True)
class ChangeRisk:
    """Single code or contract change scored for layer placement."""

    change_id: str
    domain: str
    severity: str
    blast_radius: int = 1
    flakiness: float = 0.0
    user_visible: bool = False
    current_layer: Optional[str] = None


@dataclass(frozen=True)
class PlannedTest:
    """Deterministic layer assignment and supporting artifact for one change."""

    change_id: str
    layer: AutomationLayer
    priority: str
    risk_score: float
    artifact: str
    maintenance_action: str
    estimated_seconds: int
    guardrail_applied: bool = False
    advisor_note: Optional[str] = None


@dataclass
class LayerPlan:
    """Aggregated risk-layered suite plan and execution budget savings."""

    assignments: List[PlannedTest] = field(default_factory=list)
    layer_counts: Dict[str, int] = field(default_factory=dict)
    estimated_seconds: int = 0
    baseline_ui_seconds: int = 0
    time_saved_seconds: int = 0
    rubric_threshold: int = 80


class AiTriageAdvisor(Protocol):
    """Optional offline or stubbed advisor proposing test maintenance adjustments."""

    def suggest(self, items: Sequence[ChangeRisk]) -> Sequence[Dict[str, Any]]: ...


def _parse_change(item: ChangeRisk) -> Tuple[RiskDomain, str, float]:
    if not isinstance(item.change_id, str) or not item.change_id.strip():
        raise LayerSelectionError("change_id must be a non-empty string")
    try:
        domain = RiskDomain(item.domain)
    except ValueError as exc:
        raise LayerSelectionError(f"Unsupported risk domain '{item.domain}'") from exc
    if item.severity not in SEVERITY_PRIORITY:
        raise LayerSelectionError(f"Unsupported severity '{item.severity}'")
    if item.blast_radius < 1:
        raise LayerSelectionError("blast_radius must be >= 1")
    if not (0.0 <= item.flakiness <= 1.0):
        raise LayerSelectionError("flakiness must stay within [0.0, 1.0]")
    if item.current_layer is not None:
        try:
            AutomationLayer(item.current_layer)
        except ValueError as exc:
            raise LayerSelectionError(f"Unsupported current_layer '{item.current_layer}'") from exc
    priority, weight = SEVERITY_PRIORITY[item.severity]
    return domain, priority, round(weight * min(item.blast_radius, 5), 2)


def _deterministic_layer(item: ChangeRisk, domain: RiskDomain) -> Tuple[AutomationLayer, str]:
    base = DOMAIN_DEFAULT_LAYER[domain]
    if base is AutomationLayer.UI and (not item.user_visible or item.flakiness >= FLAKY_SHIFT_CUTOFF):
        return AutomationLayer.API, "shift_left_to_api"
    if item.current_layer == AutomationLayer.UI.value and base is not AutomationLayer.UI:
        return base, f"shift_left_to_{base.value}"
    if item.flakiness >= FLAKY_SHIFT_CUTOFF:
        return base, "quarantine_flaky"
    return base, "keep_or_create"


def _load_threshold(rubric_path: Optional[str]) -> int:
    if rubric_path is None:
        return 80
    path = Path(rubric_path)
    if not path.is_file():
        raise LayerSelectionError(f"Required rubric file not found: {rubric_path}")
    try:
        threshold = int(json.loads(path.read_text(encoding="utf-8"))["threshold"])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise LayerSelectionError(f"Malformed rubric file '{rubric_path}': {exc}") from exc
    if not (0 <= threshold <= 100):
        raise LayerSelectionError(f"Rubric threshold {threshold} outside [0, 100]")
    return threshold


def _collect_advice(
    items: Sequence[ChangeRisk],
    valid_ids: set[str],
    advisor: Optional[AiTriageAdvisor],
) -> Dict[str, Tuple[AutomationLayer, str, str]]:
    if advisor is None:
        return {}
    try:
        raw = advisor.suggest(items)
    except Exception as exc:
        raise LayerSelectionError(f"AI triage advisor failed: {exc}") from exc

    parsed: Dict[str, Tuple[AutomationLayer, str, str]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            raise LayerSelectionError("Malformed AI advisor entry: expected mapping")
        cid, rationale = entry.get("change_id"), entry.get("rationale")
        if not isinstance(cid, str) or cid not in valid_ids:
            raise LayerSelectionError(f"AI advisor referenced unknown change_id '{cid}'")
        if not isinstance(rationale, str) or not rationale.strip():
            raise LayerSelectionError(f"AI advisor omitted rationale for '{cid}'")
        try:
            layer = AutomationLayer(entry.get("recommended_layer"))
        except ValueError as exc:
            raise LayerSelectionError(
                f"AI advisor suggested invalid layer '{entry.get('recommended_layer')}'"
            ) from exc
        parsed[cid] = (layer, str(entry.get("maintenance_action") or "ai_suggested"), rationale.strip())
    return parsed


def select_test_layers(
    changes: Sequence[ChangeRisk],
    rubric_path: Optional[str] = None,
    advisor: Optional[AiTriageAdvisor] = None,
) -> LayerPlan:
    """Select the cheapest effective test layer (data/service/api/ui) per change risk."""
    if not changes:
        raise LayerSelectionError("changes must not be empty")
    threshold = _load_threshold(rubric_path)
    seen_ids: set[str] = set()
    parsed_items: List[Tuple[ChangeRisk, RiskDomain, str, float]] = []
    for item in changes:
        domain, priority, score = _parse_change(item)
        if item.change_id in seen_ids:
            raise LayerSelectionError(f"Duplicate change_id '{item.change_id}'")
        seen_ids.add(item.change_id)
        parsed_items.append((item, domain, priority, score))

    advice_map = _collect_advice(changes, seen_ids, advisor)
    assignments: List[PlannedTest] = []
    counts: Dict[str, int] = {layer.value: 0 for layer in AutomationLayer}
    for item, domain, priority, score in parsed_items:
        layer, action = _deterministic_layer(item, domain)
        guardrail, note = False, None
        if item.change_id in advice_map:
            rec_layer, rec_action, rationale = advice_map[item.change_id]
            note = rationale
            if LAYER_COST_SECONDS[rec_layer] > LAYER_COST_SECONDS[layer] and item.severity == "critical":
                guardrail = True
            elif LAYER_COST_SECONDS[rec_layer] <= LAYER_COST_SECONDS[AutomationLayer.API] or item.user_visible:
                layer, action = rec_layer, rec_action
            else:
                guardrail = True
        cost = LAYER_COST_SECONDS[layer]
        counts[layer.value] += 1
        assignments.append(
            PlannedTest(
                change_id=item.change_id,
                layer=layer,
                priority=priority,
                risk_score=score,
                artifact=ARTIFACT_BY_LAYER[layer],
                maintenance_action=action,
                estimated_seconds=cost,
                guardrail_applied=guardrail,
                advisor_note=note,
            )
        )
    est = sum(a.estimated_seconds for a in assignments)
    baseline = len(assignments) * LAYER_COST_SECONDS[AutomationLayer.UI]
    return LayerPlan(
        assignments=assignments,
        layer_counts=counts,
        estimated_seconds=est,
        baseline_ui_seconds=baseline,
        time_saved_seconds=baseline - est,
        rubric_threshold=threshold,
    )
