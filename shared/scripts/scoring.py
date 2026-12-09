from __future__ import annotations

from collections.abc import Iterable, Mapping

from shared.scripts.finding_codes import (
    ALLOWED_FINDING_CODES,
    DAE_COMPONENT_CODES,
    DAE_COMPONENT_LOSS_CAP,
    FINDING_LOSSES,
)

PRIORITY_ORDER: tuple[str, ...] = ("P0", "P1", "P2", "P3")
NO_CHANGE_BUCKET = "no_change"
BUCKET_ORDER: tuple[str, ...] = PRIORITY_ORDER + (NO_CHANGE_BUCKET,)

DIMENSION_NAMES: tuple[str, ...] = (
    "structure",
    "atomicity",
    "dae_quality",
    "clarity",
    "connections",
    "metadata_card_safety",
)
DIMENSION_PENALTIES: dict[str, dict[str, int]] = {
    "missing_frontmatter": {"structure": 20, "metadata_card_safety": 40},
    "invalid_dae": {"structure": 35, "dae_quality": 60, "clarity": 20},
    "definition_too_long": {"structure": 20, "dae_quality": 35, "clarity": 25},
    "missing_parent": {"connections": 60},
    "malformed_anki": {"metadata_card_safety": 50, "clarity": 10},
    "decayed_latex_command": {"metadata_card_safety": 40, "clarity": 30},
    "multi_note": {"structure": 30, "atomicity": 70, "clarity": 20},
    "misfiled_reference": {"structure": 30, "atomicity": 40, "dae_quality": 50},
    "weak_dae": {"dae_quality": 25, "clarity": 15},
    "dae_sentence_case": {"dae_quality": 15, "clarity": 10},
    "factual_risk": {"clarity": 20, "metadata_card_safety": 10},
    "duplicate_overlap": {"atomicity": 25, "clarity": 10, "connections": 10},
}


def canonicalize_findings(findings: Iterable[Mapping[str, object]]) -> set[str]:
    codes: set[str] = set()
    for finding in findings:
        raw_code = finding.get("code")
        if not isinstance(raw_code, str) or not raw_code:
            continue
        if raw_code not in ALLOWED_FINDING_CODES:
            raise ValueError(f"Unknown finding code: {raw_code}")
        codes.add(raw_code)

    if "multi_note" in codes:
        codes.discard("not_atomic")
    if "invalid_dae" in codes:
        codes.difference_update(DAE_COMPONENT_CODES)
    return codes


def compute_loss(findings: Iterable[Mapping[str, object]]) -> int:
    codes = canonicalize_findings(findings)
    dae_component_loss = min(
        sum(FINDING_LOSSES[code] for code in codes if code in DAE_COMPONENT_CODES),
        DAE_COMPONENT_LOSS_CAP,
    )
    non_dae_loss = sum(
        FINDING_LOSSES[code]
        for code in codes
        if code not in DAE_COMPONENT_CODES
    )
    return non_dae_loss + dae_component_loss


def compute_final_score(findings: Iterable[Mapping[str, object]]) -> int:
    return max(1, min(100, 100 - compute_loss(findings)))


def dimensions_for_findings(findings: Iterable[Mapping[str, object]]) -> dict[str, int]:
    dimensions = {name: 100 for name in DIMENSION_NAMES}
    for finding in findings:
        code = finding.get("code")
        if not isinstance(code, str):
            continue
        for dimension, penalty in DIMENSION_PENALTIES.get(code, {}).items():
            dimensions[dimension] = max(0, dimensions[dimension] - penalty)
    return dimensions


def bucket_for_score(score: int) -> str | None:
    if score < 50:
        return "P0"
    if score < 70:
        return "P1"
    if score < 85:
        return "P2"
    if score < 100:
        return "P3"
    return None


def compute_clean(
    score: int,
    *,
    pending_model: bool,
    fact_check_required: bool,
) -> bool:
    return score == 100 and not pending_model and not fact_check_required
