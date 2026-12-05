import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from shared.scripts.sync_skill_artifacts import ARTIFACT_SPECS, find_stale_shared_references


ROOT = Path(__file__).resolve().parents[1]
SCRIPT_REF_PATTERN = re.compile(r"(?<![/\w.-])scripts/([A-Za-z0-9_./-]+\.py)\b")
STANDALONE_CLI_HELP_SCRIPTS = ("obsidian_cli.py", "verify_anki_notes.py")


SKILL_REFERENCES = {
    skill: [f"references/{name}" for name in spec.references]
    for skill, spec in ARTIFACT_SPECS.items()
}


def _required_reference_paths(text):
    lines = text.splitlines()
    try:
        start = next(
            index + 1
            for index, line in enumerate(lines)
            if line.lower() == "## required references"
        )
    except StopIteration as exc:
        raise AssertionError("Missing Required References section") from exc

    references = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        line = line.strip()
        match = re.match(r"- (?:`([^`]+)`|\[[^\]]+\]\(([^)]+)\))", line)
        if match:
            references.append(match.group(1) or match.group(2))
    return references


class SkillIntegrityTest(unittest.TestCase):
    def test_private_content_confirmation_precedes_model_judgment_workflow(self):
        text = (ROOT / "skills/atomic-note-audit/SKILL.md").read_text(encoding="utf-8")
        review_step = text.split("## Read-only audit", 1)[1].split("## Remediation", 1)[0]
        normalized = " ".join(review_step.split())

        confirmation = "confirm that the user accepts this provider/tool trust boundary"
        self.assertIn(confirmation, normalized)
        self.assertLess(
            normalized.index(confirmation),
            normalized.index("scripts/audit_inventory.py"),
        )

    def test_default_audit_is_model_led_plain_markdown(self):
        text = (ROOT / 'skills/atomic-note-audit/SKILL.md').read_text()
        workflow = text.split('## Read-only audit', 1)[1].split('## Remediation', 1)[0]
        self.assertIn('scripts/audit_inventory.py', workflow)
        self.assertNotIn('scripts/audit_notes.py', workflow)
        self.assertIn('recommendation first', workflow)
        self.assertIn('plain Markdown', workflow)
        self.assertIn('P0', workflow)

    def test_skills_have_frontmatter_and_skill_local_references(self):
        for skill, references in SKILL_REFERENCES.items():
            with self.subTest(skill=skill):
                path = ROOT / "skills" / skill / "SKILL.md"
                text = path.read_text(encoding="utf-8")
                self.assertTrue(text.startswith("---\n"))
                self.assertIn(f"name: {skill}", text)
                self.assertIn("description: Use when", text)
                for reference in references:
                    self.assertIn(reference, text)
                self.assertNotIn("../../shared", text)
                self.assertNotIn("shared.scripts", text)
                self.assertEqual(_required_reference_paths(text), references)

    def test_required_references_resolve_from_skill_directory(self):
        for skill in SKILL_REFERENCES:
            skill_dir = ROOT / "skills" / skill
            text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
            self._assert_required_references_exist(skill_dir, text, skill)

    def test_skill_only_install_layout_preserves_skill_references(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            runtime_home = Path(temp_dir)
            for skill in SKILL_REFERENCES:
                shutil.copytree(ROOT / "skills" / skill, runtime_home / "skills" / skill)

            for skill in SKILL_REFERENCES:
                skill_dir = runtime_home / "skills" / skill
                text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
                self._assert_required_references_exist(skill_dir, text, skill)

    def test_artifact_specs_match_skill_directories(self):
        on_disk = {
            d.name
            for d in (ROOT / "skills").iterdir()
            if (d / "SKILL.md").is_file()
        }
        self.assertEqual(set(ARTIFACT_SPECS), on_disk)

    def test_standalone_scripts_import_and_cli_help_in_isolation(self):
        env = {
            **os.environ,
            "PYTHONPATH": "",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        import_check = (
            "import importlib, pathlib, sys; "
            "mod = importlib.import_module(sys.argv[1]); "
            "expected = pathlib.Path(sys.argv[2]).resolve(); "
            "actual = pathlib.Path(mod.__file__).resolve(); "
            "assert actual == expected, f'{actual} != {expected}'"
        )
        checked_cli_scripts: set[str] = set()

        for skill, spec in ARTIFACT_SPECS.items():
            if not spec.scripts:
                continue
            source_scripts = ROOT / "skills" / skill / "scripts"
            self.assertTrue(source_scripts.is_dir(), f"Missing scripts directory for {skill}")

            with tempfile.TemporaryDirectory() as temp_dir:
                temp_root = Path(temp_dir)
                self.assertFalse(temp_root.resolve().is_relative_to(ROOT.resolve()))
                isolated_scripts = temp_root / "skills" / skill / "scripts"
                shutil.copytree(
                    source_scripts,
                    isolated_scripts,
                    ignore=shutil.ignore_patterns("__pycache__"),
                )

                script_paths = sorted(
                    path
                    for path in isolated_scripts.glob("*.py")
                    if path.name != "__init__.py"
                )
                expected_scripts = sorted(
                    name
                    for name in spec.scripts
                    if name.endswith(".py") and name != "__init__.py"
                )
                self.assertEqual([path.name for path in script_paths], expected_scripts)

                for script_path in script_paths:
                    with self.subTest(skill=skill, script=script_path.name):
                        result = subprocess.run(
                            [
                                sys.executable,
                                "-c",
                                import_check,
                                script_path.stem,
                                str(script_path),
                            ],
                            cwd=isolated_scripts,
                            env=env,
                            capture_output=True,
                            text=True,
                        )
                        self.assertEqual(
                            result.returncode,
                            0,
                            (
                                f"Standalone import failed for {skill}/{script_path.name}:\n"
                                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                            ),
                        )

                for cli_script in STANDALONE_CLI_HELP_SCRIPTS:
                    if cli_script not in spec.scripts:
                        continue
                    checked_cli_scripts.add(cli_script)
                    with self.subTest(skill=skill, cli_help=cli_script):
                        result = subprocess.run(
                            [sys.executable, str(isolated_scripts / cli_script), "--help"],
                            cwd=temp_root,
                            env=env,
                            capture_output=True,
                            text=True,
                        )
                        self.assertEqual(
                            result.returncode,
                            0,
                            (
                                f"{skill}/{cli_script} --help failed:\n"
                                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                            ),
                        )

        self.assertEqual(checked_cli_scripts, set(STANDALONE_CLI_HELP_SCRIPTS))

    def test_shared_references_and_schemas_match_artifact_specs(self):
        groups = (
            (
                "references",
                ROOT / "shared/references",
                {name for spec in ARTIFACT_SPECS.values() for name in spec.references},
            ),
            (
                "schemas",
                ROOT / "shared/schemas",
                {name for spec in ARTIFACT_SPECS.values() for name in spec.schemas},
            ),
        )
        for group_name, source_dir, declared in groups:
            with self.subTest(group=group_name):
                on_disk = {
                    path.name
                    for path in source_dir.iterdir()
                    if path.is_file() and not path.name.startswith(".")
                }
                self.assertTrue(declared, f"No shared {group_name} declared in ARTIFACT_SPECS")
                self.assertEqual(on_disk, declared)
                for name in sorted(declared):
                    self.assertTrue((source_dir / name).is_file(), f"Missing {source_dir / name}")

    def test_atomic_note_audit_referenced_scripts_ship_with_skill(self):
        skill_dir = ROOT / "skills/atomic-note-audit"
        scripts_dir = (skill_dir / "scripts").resolve()
        markdown_paths = [
            skill_dir / "SKILL.md",
            *sorted((skill_dir / "references").rglob("*.md")),
        ]
        referenced_count = 0
        for path in markdown_paths:
            text = path.read_text(encoding="utf-8")
            for script_rel in sorted(set(SCRIPT_REF_PATTERN.findall(text))):
                referenced_count += 1
                with self.subTest(doc=str(path.relative_to(ROOT)), script=f"scripts/{script_rel}"):
                    target = (scripts_dir / script_rel).resolve()
                    self.assertTrue(target.is_relative_to(scripts_dir))
                    self.assertTrue(target.is_file(), f"Missing shipped script scripts/{script_rel}")
        self.assertGreater(referenced_count, 0)

    def test_install_matrix_documents_self_contained_skill_layout(self):
        text = (ROOT / "shared/references/install-matrix.md").read_text(encoding="utf-8")
        self.assertIn("Self-contained skill installs", text)
        self.assertIn("`<runtime-home>/skills/<skill>`", text)
        self.assertNotIn("`<runtime-home>/shared/references`", text)

    def test_skill_artifacts_have_no_stale_shared_references(self):
        for skill in SKILL_REFERENCES:
            skill_dir = ROOT / "skills" / skill
            paths = [skill_dir / "SKILL.md"]
            for dirname in ("references", "schemas", "scripts"):
                artifact_dir = skill_dir / dirname
                if artifact_dir.exists():
                    paths.extend(
                        path
                        for path in sorted(artifact_dir.rglob("*"))
                        if path.is_file() and path.suffix in {".md", ".json", ".py"}
                    )

            for path in paths:
                with self.subTest(path=path.relative_to(ROOT)):
                    text = path.read_text(encoding="utf-8")
                    self.assertEqual(find_stale_shared_references(text), [])

    def test_remediation_reference_requires_durable_hold_tracking(self):
        text = (ROOT / "shared/references/remediation-context.md").read_text(encoding="utf-8")
        normalized = " ".join(text.split())

        self.assertIn("durable held-decision artifact", normalized)
        self.assertIn("Do not rely on chat history", normalized)
        self.assertIn("The artifact must include", normalized)
        self.assertIn("hold reason", normalized)
        self.assertIn("recommended decision", normalized)
        self.assertIn("next action needed from the learner", normalized)

    def _assert_required_references_exist(self, skill_dir, text, skill):
        for reference in _required_reference_paths(text):
            with self.subTest(skill=skill, reference=reference):
                self.assertTrue((skill_dir / reference).resolve().exists())


if __name__ == "__main__":
    unittest.main()
