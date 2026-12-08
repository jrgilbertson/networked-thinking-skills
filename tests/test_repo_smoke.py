import json
from pathlib import Path
import tomllib
import unittest

from shared.scripts import audit_engine, audit_review_report, model_contract


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_MANIFESTS = (
    ROOT / ".codex-plugin/plugin.json",
    ROOT / ".claude-plugin/plugin.json",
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

    def test_pyproject_contract_versions_match_runtime_and_schemas(self):
        tool_versions = _load_pyproject()["tool"]["networked-thinking"]
        expected_runtime = {
            "doctrine_version": audit_engine.DOCTRINE_VERSION,
            "rubric_version": audit_engine.RUBRIC_VERSION,
            "prompt_version": model_contract.MODEL_PROMPT_VERSION,
            "model_judgment_schema_version": model_contract.MODEL_JUDGMENT_SCHEMA_VERSION,
            "report_format_version": audit_review_report.FORMAT_VERSION,
        }
        expected_schema_consts = {
            "schema_version": (
                "shared/schemas/audit-row.schema.json",
                "shared/schemas/run-manifest.schema.json",
            ),
            "inventory_schema_version": (
                "shared/schemas/audit-inventory.schema.json",
            ),
            "model_judgment_schema_version": (
                "shared/schemas/model-judgment.schema.json",
            ),
        }

        self.assertEqual(
            set(tool_versions),
            set(expected_runtime) | set(expected_schema_consts),
        )

        for key, runtime_version in expected_runtime.items():
            with self.subTest(contract=key, target="runtime"):
                self.assertEqual(tool_versions[key], runtime_version)

        workflow_doc = (ROOT / "shared/references/model-judgment-workflow.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(
            f"prompt {model_contract.MODEL_PROMPT_VERSION}",
            workflow_doc,
        )

        for key, schema_paths in expected_schema_consts.items():
            for rel_path in schema_paths:
                with self.subTest(contract=key, schema=rel_path):
                    schema = json.loads((ROOT / rel_path).read_text(encoding="utf-8"))
                    self.assertEqual(
                        tool_versions[key],
                        schema["properties"]["schema_version"]["const"],
                    )

    def test_lefthook_runs_required_local_ci_checks(self):
        text = (ROOT / "lefthook.yml").read_text(encoding="utf-8")

        self.assertIn("python3 -m unittest discover -s tests", text)
        self.assertIn("python3 -m shared.scripts.validate_jsonl tests/golden/fixture-audit.jsonl", text)
        self.assertIn("python3 -m shared.scripts.sync_skill_artifacts --check", text)

    def test_uv_lock_is_ignored_as_local_runner_output(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

        self.assertIn("uv.lock", text)


if __name__ == "__main__":
    unittest.main()
