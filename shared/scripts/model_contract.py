from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

from shared.scripts.finding_codes import (
    ALLOWED_FINDING_CODES,
    DAE_COMPONENT_CODES,
    DAE_COMPONENT_LOSS_CAP,
    FINDING_CODE_SPECS,
)
from shared.scripts.model_prompt import (
    render_batch_mode_override,
    render_model_judgment_prompt,
)
from shared.scripts.schema_validation import (
    AUDIT_SCHEMA_VERSION,
    DIMENSION_KEYS,
    ValidationError,
    validate_sha256_hex,
)


PROVENANCE_KEYS = {"content_hash", "cache_key", "model_identity", "runner_identity", "run_id"}
MODEL_JUDGMENT_REQUIRED = {
    "schema_version",
    "contract_digest",
    "note_path",
    "dimension_adjustments",
    "findings",
    "factual_risk",
    "factual_risk_reason",
    "fact_check_required",
    "evidence",
} | PROVENANCE_KEYS
FINDING_REQUIRED = {"code", "message"}
FINDING_ALLOWED = FINDING_REQUIRED | {"evidence"}
EVIDENCE_KEYS = {"excerpt", "reason"}
MAX_EVIDENCE_EXCERPT_WORDS = 40

_REPO_SHARED_DIR = "shared"
_REPO_SHARED_MODULE_RE = re.compile(
    rf"python3 -m {_REPO_SHARED_DIR}\.scripts\.([A-Za-z_][A-Za-z0-9_]*)"
)
DEFAULT_REFERENCES_DIR = Path(__file__).resolve().parents[1] / "references"


def _normalize_reference_markdown(text: str) -> str:
    normalized = text.replace("\r\n", "\n")
    for source, target in (
        (f"../../{_REPO_SHARED_DIR}/references", "references"),
        (f"../{_REPO_SHARED_DIR}/references", "references"),
        (f"{_REPO_SHARED_DIR}/references", "references"),
        (f"{_REPO_SHARED_DIR}/scripts", "scripts"),
        (f"{_REPO_SHARED_DIR}/schemas", "schemas"),
    ):
        normalized = normalized.replace(source, target)
    return _REPO_SHARED_MODULE_RE.sub(r"python3 scripts/\1.py", normalized)


def compute_contract_digest(references_dir: Path | None = None) -> str:
    refs_dir = Path(references_dir) if references_dir is not None else DEFAULT_REFERENCES_DIR
    doctrine_text = _normalize_reference_markdown(
        (refs_dir / "doctrine.md").read_text(encoding="utf-8")
    )
    rubric_text = _normalize_reference_markdown(
        (refs_dir / "audit-rubric.md").read_text(encoding="utf-8")
    )
    finding_specs = {
        code: {
            "loss": spec.loss,
            "message": spec.message,
            "recommendation_mode": spec.recommendation_mode,
        }
        for code, spec in FINDING_CODE_SPECS.items()
    }
    payload = {
        "audit_rubric_md": rubric_text,
        "batch_mode_override": render_batch_mode_override().replace("\r\n", "\n"),
        "dae_component_codes": sorted(DAE_COMPONENT_CODES),
        "dae_component_loss_cap": DAE_COMPONENT_LOSS_CAP,
        "doctrine_md": doctrine_text,
        "finding_code_specs": finding_specs,
        "model_judgment_prompt": render_model_judgment_prompt().replace("\r\n", "\n"),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def inventory_cache_key(row: dict[str, Any], *, model_identity: str, runner_identity: str) -> str:
    return build_cache_key(
        note_path=row["note_path"],
        content_hash=row["content_hash"],
        contract_digest=row["contract_digest"],
        audit_mode=row["audit_mode"],
        model_identity=model_identity,
        runner_identity=runner_identity,
    )


def build_cache_key(
    *,
    note_path: str,
    content_hash: str,
    contract_digest: str,
    audit_mode: str,
    model_identity: str | None = None,
    runner_identity: str | None = None,
) -> str:
    payload = {
        "audit_mode": audit_mode,
        "content_hash": content_hash,
        "contract_digest": contract_digest,
        "note_path": note_path,
    }
    if model_identity is not None:
        payload["model_identity"] = model_identity
    if runner_identity is not None:
        payload["runner_identity"] = runner_identity
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return f"model-judgment:v2:{digest}"


def validate_model_judgment(judgment: dict[str, Any]) -> None:
    if not isinstance(judgment, dict):
        raise ValidationError("model_judgment must be an object")

    if "schema_version" in judgment and judgment["schema_version"] != AUDIT_SCHEMA_VERSION:
        raise ValidationError(f"model_judgment.schema_version must be {AUDIT_SCHEMA_VERSION}")
    _require_keys(judgment, MODEL_JUDGMENT_REQUIRED, "model_judgment")
    _reject_extra_keys(judgment, MODEL_JUDGMENT_REQUIRED, "model_judgment")
    for key in PROVENANCE_KEYS:
        _validate_non_empty_string(judgment[key], f"model_judgment.{key}")
    validate_sha256_hex(judgment["contract_digest"], "model_judgment.contract_digest")
    _validate_non_empty_string(judgment["note_path"], "model_judgment.note_path")
    _validate_dimension_adjustments(judgment["dimension_adjustments"])
    _validate_findings(judgment["findings"])
    _validate_factual_risk(judgment)

    if not isinstance(judgment["fact_check_required"], bool):
        raise ValidationError("model_judgment.fact_check_required must be a boolean")

    _validate_evidence_array(judgment["evidence"], "model_judgment.evidence")


def _require_keys(data: dict[str, Any], keys: set[str], label: str) -> None:
    missing = keys - set(data)
    if missing:
        raise ValidationError(f"{label} missing required keys: {', '.join(sorted(missing))}")


def _reject_extra_keys(data: dict[str, Any], allowed_keys: set[str] | tuple[str, ...], label: str) -> None:
    extra = set(data) - set(allowed_keys)
    if extra:
        raise ValidationError(f"{label} has unsupported keys: {', '.join(sorted(extra))}")


def _validate_non_empty_string(value: Any, label: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValidationError(f"{label} must be a non-empty string")


def _validate_dimension_adjustments(adjustments: Any) -> None:
    if not isinstance(adjustments, dict):
        raise ValidationError("model_judgment.dimension_adjustments must be an object")
    _reject_extra_keys(adjustments, DIMENSION_KEYS, "model_judgment.dimension_adjustments")
    for key, value in adjustments.items():
        if type(value) is not int or value < -100 or value > 100:
            raise ValidationError(
                f"model_judgment.dimension_adjustments.{key} must be an integer from -100 to 100"
            )


def _validate_findings(findings: Any) -> None:
    if not isinstance(findings, list):
        raise ValidationError("model_judgment.findings must be an array")
    for index, finding in enumerate(findings):
        label = f"model_judgment.findings[{index}]"
        if not isinstance(finding, dict):
            raise ValidationError(f"{label} must be an object")
        _require_keys(finding, FINDING_REQUIRED, label)
        _reject_extra_keys(finding, FINDING_ALLOWED, label)
        _validate_finding_code(finding["code"], f"{label}.code")
        _validate_non_empty_string(finding["message"], f"{label}.message")
        if "evidence" in finding:
            _validate_evidence_array(finding["evidence"], f"{label}.evidence")


def _validate_factual_risk(judgment: dict[str, Any]) -> None:
    if not isinstance(judgment["factual_risk"], bool):
        raise ValidationError("model_judgment.factual_risk must be a boolean")

    reason = judgment["factual_risk_reason"]
    if reason is not None:
        _validate_non_empty_string(reason, "model_judgment.factual_risk_reason")
    if judgment["factual_risk"] is True and reason is None:
        raise ValidationError("model_judgment.factual_risk_reason must explain factual_risk")


def _validate_finding_code(value: Any, label: str) -> None:
    _validate_non_empty_string(value, label)
    if value not in ALLOWED_FINDING_CODES:
        raise ValidationError(f"Invalid {label}: {value}")


def _validate_evidence_array(evidence: Any, label: str) -> None:
    if not isinstance(evidence, list):
        raise ValidationError(f"{label} must be an array")
    for index, item in enumerate(evidence):
        item_label = f"{label}[{index}]"
        if not isinstance(item, dict):
            raise ValidationError(f"{item_label} must be an object")
        _require_keys(item, EVIDENCE_KEYS, item_label)
        _reject_extra_keys(item, EVIDENCE_KEYS, item_label)
        if not isinstance(item["excerpt"], str):
            raise ValidationError(f"{item_label}.excerpt must be a string")
        _validate_non_empty_string(item["reason"], f"{item_label}.reason")
        if len(item["excerpt"].split()) > MAX_EVIDENCE_EXCERPT_WORDS:
            raise ValidationError(f"{item_label}.excerpt must be {MAX_EVIDENCE_EXCERPT_WORDS} words or fewer")
