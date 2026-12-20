import unittest
import hashlib
from copy import deepcopy
from pathlib import Path

from shared.scripts.apply_model_judgments import compose_inventory
from shared.scripts.schema_validation import (
    ValidationError,
    validate_audit_row,
    validate_inventory_row,
)
from shared.scripts.model_contract import build_cache_key


SAMPLE_DIGEST = "a" * 64


def inventory_row():
    return {
        "artifact_type": "audit_inventory",
        "run_id": "synthetic",
        "note_path": "Atomic Notes/Example.md",
        "note_link": "[[Atomic Notes/Example|Example]]",
        "content": "# Example\n\nA test idea.",
        "content_hash": hashlib.sha256(b"# Example\n\nA test idea.").hexdigest(),
        "modified_time": "2000-01-01T00:00:00Z",
        "contract_digest": SAMPLE_DIGEST,
        "audit_mode": "selected:synthetic",
        "integrity_checks": [],
    }


def pending_row():
    item = inventory_row()
    rows, _ = compose_inventory(
        [item], [], vault_root=Path("synthetic"), source_reader=lambda _: item["content"]
    )
    return rows[0]


class ModelLedContractTest(unittest.TestCase):
    def test_pending_has_no_quality_values(self):
        row = pending_row()
        self.assertEqual(row["review_status"], "pending")
        self.assertNotIn("recommendations", row)
        validate_audit_row(row, default_scan=True)
        for field, value in (("score", 100), ("dimensions", {}), ("clean", True)):
            changed = deepcopy(row)
            changed[field] = value
            with self.subTest(field=field), self.assertRaises(ValidationError):
                validate_audit_row(changed, default_scan=True)

    def test_unreviewed_cannot_claim_reviewed(self):
        row = pending_row()
        row["review_status"] = "reviewed"
        with self.assertRaises(ValidationError):
            validate_audit_row(row, default_scan=True)

    def test_inventory_rejects_legacy_row_invalid_digest_and_unsafe_paths(self):
        validate_inventory_row(inventory_row())
        with self.assertRaisesRegex(ValidationError, "inventory"):
            validate_inventory_row(pending_row())
        row = inventory_row()
        row["note_path"] = "../outside.md"
        with self.assertRaises(ValidationError):
            validate_inventory_row(row)
        bad_digest = inventory_row()
        bad_digest["contract_digest"] = "not-sha256"
        with self.assertRaises(ValidationError):
            validate_inventory_row(bad_digest)

    def test_inventory_rejects_legacy_config_snapshot(self):
        with self.assertRaisesRegex(ValidationError, "unsupported keys: config_snapshot"):
            validate_inventory_row(dict(inventory_row(), config_snapshot={}))

    def test_inventory_rejects_legacy_schema_versions(self):
        for version in ("1.0.0", "2.0.0", "3.0.0"):
            with self.subTest(version=version), self.assertRaisesRegex(ValidationError, "unsupported keys: schema_version"):
                validate_inventory_row(dict(inventory_row(), schema_version=version))

    def test_model_identity_contract_digest_and_runner_bind_cache(self):
        args = dict(
            note_path="a.md",
            content_hash="h",
            contract_digest=SAMPLE_DIGEST,
            audit_mode="all",
            model_identity="synthetic-model",
            runner_identity="command:v1",
        )
        key = build_cache_key(**args)
        self.assertTrue(key.startswith("model-judgment:v2:"))
        for field, value in (
            ("model_identity", "different"),
            ("runner_identity", "different"),
            ("content_hash", "different"),
            ("contract_digest", "b" * 64),
        ):
            changed = dict(args)
            changed[field] = value
            with self.subTest(field=field):
                self.assertNotEqual(key, build_cache_key(**changed))


if __name__ == "__main__":
    unittest.main()
