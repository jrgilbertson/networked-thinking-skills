import json
from pathlib import Path
import unittest

from shared.scripts import schema_validation


SCHEMA_PATH = Path(__file__).resolve().parents[1] / "shared" / "schemas" / "audit-row.schema.json"


class AuditRowSchemaTest(unittest.TestCase):
    def test_pending_model_is_required_boolean_field_not_row_status(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

        self.assertIn("pending_model", schema["required"])
        self.assertEqual(schema["properties"]["pending_model"], {"type": "boolean"})
        self.assertNotIn("pending_model", schema["properties"]["row_status"]["enum"])

    def test_model_judgment_is_required_and_nullable(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))

        self.assertIn("model_judgment", schema["required"])
        self.assertIn({"type": "null"}, schema["properties"]["model_judgment"]["oneOf"])

    def test_per_note_schemas_require_contract_digest_without_manual_versions(self):
        expected_digest = {
            "type": "string",
            "minLength": 64,
            "maxLength": 64,
            "pattern": "^[a-f0-9]{64}$",
        }

        self.assertFalse(hasattr(schema_validation, "AUDIT_SCHEMA_VERSION"))
        for filename in ("audit-row.schema.json", "audit-inventory.schema.json", "model-judgment.schema.json"):
            with self.subTest(schema=filename):
                schema = json.loads((SCHEMA_PATH.parent / filename).read_text(encoding="utf-8"))
                self.assertIn("contract_digest", schema["required"])
                self.assertEqual(schema["properties"]["contract_digest"], expected_digest)
                for legacy in ("schema_version", "doctrine_version", "rubric_version", "prompt_version"):
                    self.assertNotIn(legacy, schema["required"])
                    self.assertNotIn(legacy, schema["properties"])


if __name__ == "__main__":
    unittest.main()
