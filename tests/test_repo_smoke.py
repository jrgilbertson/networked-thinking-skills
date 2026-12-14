import json
from pathlib import Path
import tomllib
import unittest

from shared.scripts import audit_review_report, schema_validation


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_MANIFESTS = (
    ROOT / ".codex-plugin/plugin.json",
    ROOT / ".claude-plugin/plugin.json",
)
ACTIVE_AUDIT_SCHEMAS = (
    "shared/schemas/audit-inventory.schema.json",
    "shared/schemas/audit-row.schema.json",
    "shared/schemas/model-judgment.schema.json",
    "shared/schemas/run-manifest.schema.json",
)


def _load_pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


class RepoSmokeTest(unittest.TestCase):
    def test_plugin_manifests_are_valid_json(self):
        for path in PLUGIN_MANIFESTS:
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["name"], "networked-thinking-skills")
            self.assertEqual(data["repository"], "https://github.com/jrgilbertson/networked-thinking-skills")
            shipped = sorted(
                f"skills/{entry.name}"
                for entry in (ROOT / "skills").iterdir()
                if (entry / "SKILL.md").is_file()
            )
            self.assertEqual(sorted(skill["path"] for skill in data["skills"]), shipped)
            for skill in data["skills"]:
                skill_path = ROOT / skill["path"]
                self.assertTrue(skill_path.exists(), f"{skill_path} does not exist")
                self.assertTrue((skill_path / "SKILL.md").exists(), f"{skill_path} lacks SKILL.md")

    def test_plugin_manifest_versions_match_pyproject(self):
        project_version = _load_pyproject()["project"]["version"]
        for path in PLUGIN_MANIFESTS:
            with self.subTest(manifest=str(path.relative_to(ROOT))):
                data = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(data["version"], project_version)

    def test_pyproject_has_no_manual_contract_version_section_and_schemas_match_runtime(self):
        pyproject = _load_pyproject()
        self.assertNotIn("networked-thinking", pyproject.get("tool", {}))
        self.assertEqual(audit_review_report.FORMAT_VERSION, "1.0.0")

        self.assertFalse(hasattr(schema_validation, "AUDIT_SCHEMA_VERSION"))
        for rel_path in ACTIVE_AUDIT_SCHEMAS:
            with self.subTest(schema=rel_path):
                schema = json.loads((ROOT / rel_path).read_text(encoding="utf-8"))
                self.assertIs(schema["additionalProperties"], False)
                self.assertNotIn("schema_version", schema["required"])
                self.assertNotIn("schema_version", schema["properties"])

        workflow_doc = (ROOT / "shared/references/model-judgment-workflow.md").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("3.0.0", workflow_doc)
        self.assertIn("contract_digest", workflow_doc)

    def test_lefthook_runs_required_local_ci_checks(self):
        text = (ROOT / "lefthook.yml").read_text(encoding="utf-8")

        self.assertIn("python3 -m unittest discover -s tests", text)
        self.assertNotIn("fixture-audit.jsonl", text)
        self.assertIn("python3 -m shared.scripts.sync_skill_artifacts --check", text)

    def test_uv_lock_is_ignored_as_local_runner_output(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

        self.assertIn("uv.lock", text)


if __name__ == "__main__":
    unittest.main()
