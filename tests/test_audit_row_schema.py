import json
from pathlib import Path
import unittest

from shared.scripts.schema_validation import AUDIT_SCHEMA_VERSION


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

    def test_schema_uses_unified_3_0_0_and_contract_digest(self):
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        expected_digest = {
            "type": "string",
            "minLength": 64,
            "maxLength": 64,
            "pattern": "^[a-f0-9]{64}$",
        }

        self.assertEqual(schema["properties"]["schema_version"], {"const": AUDIT_SCHEMA_VERSION})
        self.assertIn("contract_digest", schema["required"])
        self.assertEqual(schema["properties"]["contract_digest"], expected_digest)
        for legacy in ("doctrine_version", "rubric_version", "prompt_version"):
            self.assertNotIn(legacy, schema["required"])
            self.assertNotIn(legacy, schema["properties"])

        schemas_dir = SCHEMA_PATH.parent
        for filename in ("audit-inventory.schema.json", "model-judgment.schema.json"):
            other = json.loads((schemas_dir / filename).read_text(encoding="utf-8"))
            self.assertEqual(other["properties"]["contract_digest"], expected_digest)


if __name__ == "__main__":
    unittest.main()
