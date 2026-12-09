import json
from copy import deepcopy
from pathlib import Path
import re
import shutil
import tempfile
import unittest
from unittest.mock import patch

import shared.scripts.model_contract as model_contract
from shared.scripts.model_contract import (
    AUDIT_SCHEMA_VERSION,
    _normalize_reference_markdown,
    build_cache_key,
    compute_contract_digest,
    inventory_cache_key,
    validate_model_judgment,
)
from shared.scripts.schema_validation import ValidationError
from shared.scripts.sync_skill_artifacts import render_markdown_text


REPO_ROOT = Path(__file__).resolve().parents[1]
MODEL_JUDGMENT_SCHEMA_PATH = REPO_ROOT / "shared" / "schemas" / "model-judgment.schema.json"
CLEAN_NOTE_PATH = (
    "Atomic Notes/202601010101 A clean atomic note explains one durable idea in plain language "
    "and keeps the claim small enough to test against examples.md"
)
SAMPLE_DIGEST = "a" * 64
ALT_DIGEST = "b" * 64


BASE_CACHE_KEY_ARGS = {
    "note_path": CLEAN_NOTE_PATH,
    "content_hash": "abc123",
    "contract_digest": SAMPLE_DIGEST,
    "audit_mode": "default",
    "model_identity": "synthetic-model",
    "runner_identity": "command:v1",
}

VALID_JUDGMENT = {
    "schema_version": AUDIT_SCHEMA_VERSION,
    "contract_digest": SAMPLE_DIGEST,
    "note_path": CLEAN_NOTE_PATH,
    "dimension_adjustments": {
        "clarity": -5,
        "connections": 10,
    },
    "findings": [
        {
            "code": "missing_parent",
            "message": "The note needs a clearer parent link.",
            "evidence": [
                {
                    "excerpt": "This idea is useful across several notes.",
                    "reason": "The excerpt gestures at connections without naming a target.",
                }
            ],
        }
    ],
    "factual_risk": False,
    "factual_risk_reason": None,
    "fact_check_required": False,
    "evidence": [
        {
            "excerpt": "Definition: A compact, self-contained idea.",
            "reason": "Shows the note has a clear definition section.",
        }
    ],
    "content_hash": "abc123",
    "cache_key": "model-judgment:v2:" + ("c" * 64),
    "model_identity": "synthetic-model",
    "runner_identity": "command:v1",
    "run_id": "run-1",
}


class ModelContractTest(unittest.TestCase):
    def test_compute_contract_digest_is_deterministic_sha256_hex(self):
        first = compute_contract_digest()
        second = compute_contract_digest()
        self.assertEqual(first, second)
        self.assertRegex(first, re.compile(r"^[a-f0-9]{64}$"))

    def test_normalize_reference_markdown_matches_skill_rendered_copies(self):
        for filename in ("doctrine.md", "audit-rubric.md"):
            with self.subTest(filename=filename):
                shared_text = (REPO_ROOT / "shared" / "references" / filename).read_text(encoding="utf-8")
                skill_text = (
                    REPO_ROOT / "skills" / "atomic-note-audit" / "references" / filename
                ).read_text(encoding="utf-8")
                expected = render_markdown_text(shared_text.replace("\r\n", "\n"))
                self.assertEqual(_normalize_reference_markdown(shared_text), expected)
                self.assertEqual(
                    _normalize_reference_markdown(shared_text),
                    _normalize_reference_markdown(skill_text),
                )

    def test_compute_contract_digest_invalidates_on_any_contract_input_change(self):
        base_digest = compute_contract_digest()
        base_key = build_cache_key(**{**BASE_CACHE_KEY_ARGS, "contract_digest": base_digest})

        with tempfile.TemporaryDirectory() as tmp:
            refs_dir = Path(tmp) / "references"
            refs_dir.mkdir()
            for filename in ("doctrine.md", "audit-rubric.md"):
                shutil.copy2(REPO_ROOT / "shared" / "references" / filename, refs_dir / filename)

            self.assertEqual(compute_contract_digest(refs_dir), base_digest)

            for filename in ("doctrine.md", "audit-rubric.md"):
                with self.subTest(source=filename):
                    target = refs_dir / filename
                    original = target.read_text(encoding="utf-8")
                    target.write_text(original + "\nExtra refinement note.\n", encoding="utf-8")
                    changed_digest = compute_contract_digest(refs_dir)
                    self.assertNotEqual(changed_digest, base_digest)
                    self.assertNotEqual(
                        build_cache_key(**{**BASE_CACHE_KEY_ARGS, "contract_digest": changed_digest}),
                        base_key,
                    )
                    target.write_text(original, encoding="utf-8")

        with patch.object(model_contract, "DAE_COMPONENT_LOSS_CAP", 40):
            changed_digest = compute_contract_digest()
            self.assertNotEqual(changed_digest, base_digest)

        with patch.object(
            model_contract,
            "render_model_judgment_prompt",
            return_value="Modified prompt body\n",
        ):
            changed_digest = compute_contract_digest()
            self.assertNotEqual(changed_digest, base_digest)
            self.assertNotEqual(
                build_cache_key(**{**BASE_CACHE_KEY_ARGS, "contract_digest": changed_digest}),
                base_key,
            )

        with patch.object(
            model_contract,
            "render_batch_mode_override",
            return_value="## Batch Mode Override\n\nModified batch rule.",
        ):
            changed_digest = compute_contract_digest()
            self.assertNotEqual(changed_digest, base_digest)
            self.assertNotEqual(
                build_cache_key(**{**BASE_CACHE_KEY_ARGS, "contract_digest": changed_digest}),
                base_key,
            )

    def test_compute_contract_digest_missing_references_dir_fails_lazily(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                compute_contract_digest(Path(tmp) / "missing")

    def test_cache_key_is_stable_v2_and_changes_with_each_field(self):
        base_key = build_cache_key(**BASE_CACHE_KEY_ARGS)
        self.assertTrue(base_key.startswith("model-judgment:v2:"))
        self.assertEqual(base_key, build_cache_key(**BASE_CACHE_KEY_ARGS))

        replacements = {
            "note_path": "Atomic Notes/202601010102 Weak DAE note.md",
            "content_hash": "def456",
            "contract_digest": ALT_DIGEST,
            "audit_mode": "model",
            "model_identity": "other-model",
            "runner_identity": "codex:v1",
        }
        for field, replacement in replacements.items():
            with self.subTest(field=field):
                changed_args = dict(BASE_CACHE_KEY_ARGS)
                changed_args[field] = replacement
                self.assertNotEqual(base_key, build_cache_key(**changed_args))

        row = {
            "note_path": BASE_CACHE_KEY_ARGS["note_path"],
            "content_hash": BASE_CACHE_KEY_ARGS["content_hash"],
            "contract_digest": BASE_CACHE_KEY_ARGS["contract_digest"],
            "audit_mode": BASE_CACHE_KEY_ARGS["audit_mode"],
        }
        self.assertEqual(
            inventory_cache_key(
                row,
                model_identity=BASE_CACHE_KEY_ARGS["model_identity"],
                runner_identity=BASE_CACHE_KEY_ARGS["runner_identity"],
            ),
            base_key,
        )

    def test_valid_model_judgment_passes(self):
        validate_model_judgment(deepcopy(VALID_JUDGMENT))

    def test_legacy_schema_version_or_prompt_version_fails(self):
        v2 = deepcopy(VALID_JUDGMENT)
        v2["schema_version"] = "2.0.0"
        with self.assertRaises(ValidationError):
            validate_model_judgment(v2)

        legacy_key = deepcopy(VALID_JUDGMENT)
        legacy_key["prompt_version"] = "2.0.1"
        del legacy_key["contract_digest"]
        with self.assertRaises(ValidationError):
            validate_model_judgment(legacy_key)

    def test_invalid_contract_digest_fails(self):
        for bad in ("", "not-hex", "A" * 64, "a" * 63):
            with self.subTest(contract_digest=bad):
                judgment = deepcopy(VALID_JUDGMENT)
                judgment["contract_digest"] = bad
                with self.assertRaises(ValidationError):
                    validate_model_judgment(judgment)

    def test_factual_risk_true_requires_non_empty_reason(self):
        for reason in (None, ""):
            with self.subTest(reason=reason):
                judgment = deepcopy(VALID_JUDGMENT)
                judgment["factual_risk"] = True
                judgment["factual_risk_reason"] = reason
                with self.assertRaises(ValidationError):
                    validate_model_judgment(judgment)

    def test_evidence_excerpt_over_40_words_fails(self):
        judgment = deepcopy(VALID_JUDGMENT)
        judgment["evidence"][0]["excerpt"] = " ".join(f"word{i}" for i in range(41))
        with self.assertRaises(ValidationError):
            validate_model_judgment(judgment)

    def test_invalid_dimension_key_fails(self):
        judgment = deepcopy(VALID_JUDGMENT)
        judgment["dimension_adjustments"]["formatting"] = 5
        with self.assertRaises(ValidationError):
            validate_model_judgment(judgment)

    def test_invalid_finding_code_fails(self):
        judgment = deepcopy(VALID_JUDGMENT)
        judgment["findings"][0]["code"] = "weak_connection"
        with self.assertRaises(ValidationError):
            validate_model_judgment(judgment)

    def test_extra_top_level_key_fails(self):
        judgment = deepcopy(VALID_JUDGMENT)
        judgment["unexpected"] = True
        with self.assertRaises(ValidationError):
            validate_model_judgment(judgment)

    def test_schema_requires_3_0_0_contract_digest_and_excerpt_reason_evidence(self):
        schema = json.loads(MODEL_JUDGMENT_SCHEMA_PATH.read_text(encoding="utf-8"))

        self.assertEqual(schema["properties"]["schema_version"]["const"], AUDIT_SCHEMA_VERSION)
        self.assertIn("contract_digest", schema["required"])
        self.assertNotIn("prompt_version", schema["required"])
        self.assertNotIn("prompt_version", schema["properties"])
        self.assertEqual(
            schema["properties"]["contract_digest"],
            {
                "type": "string",
                "minLength": 64,
                "maxLength": 64,
                "pattern": "^[a-f0-9]{64}$",
            },
        )
        self.assertEqual(set(schema["properties"]["factual_risk_reason"]["type"]), {"string", "null"})

        finding = schema["$defs"]["finding"]
        self.assertEqual(finding["required"], ["code", "message"])
        self.assertNotIn("priority", finding["properties"])

        evidence = schema["$defs"]["evidence"]
        self.assertEqual(evidence["required"], ["excerpt", "reason"])
        self.assertEqual(set(evidence["properties"]), {"excerpt", "reason"})
        self.assertNotIn("source", evidence["properties"])
        self.assertNotIn("quote", evidence["properties"])


if __name__ == "__main__":
    unittest.main()
