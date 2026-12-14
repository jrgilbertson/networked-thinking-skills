import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from shared.scripts.base_generation import render_base
import tests.test_model_led_reporting as model_led_reporting_test


REPO_ROOT = Path(__file__).resolve().parents[1]


def write_synthetic_results(tmp_path: Path, *, count: int = 6, limit: int | None = 5) -> Path:
    _, rows, _, _ = model_led_reporting_test.ModelLedReportingTest().fixture(tmp_path, count=count, limit=limit)
    rows[2]["findings"] = [
        {"code": "missing_parent", "message": "Link this note from a structure note."},
        {"code": "duplicate_overlap", "message": "Review for overlap."},
    ]
    jsonl_path = tmp_path / "results.jsonl"
    jsonl_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return jsonl_path


class BaseGenerationTest(unittest.TestCase):
    def test_render_base_includes_required_views_including_unreviewed_and_source_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = write_synthetic_results(Path(tmp), count=7, limit=6)
            base = render_base(str(jsonl_path))

        self.assertIn("source_jsonl", base)
        self.assertIn(str(jsonl_path), base)
        for view_name in [
            "All Audited Notes",
            "P0 Critical",
            "P1 High Impact",
            "P2 Improvements",
            "P3 Polish",
            "No Changes",
            "Factual Risk",
            "Multi-Note Split Candidates",
            "Missing Parent Candidates",
            "Duplicate Or Overlap Candidates",
            "Unreviewed",
        ]:
            self.assertIn(f'name: "{view_name}"', base)

        no_changes_section = base.split('name: "No Changes"')[1].split("  - type:")[0]
        unreviewed_section = base.split('name: "Unreviewed"')[1]
        self.assertIn('file.path == "Atomic Notes/Note 005.md"', no_changes_section)
        self.assertNotIn('file.path == "Atomic Notes/Note 006.md"', no_changes_section)
        self.assertIn('file.path == "Atomic Notes/Note 006.md"', unreviewed_section)

    def test_missing_parent_candidates_include_each_finding_or_failed_check_once(self):
        failed = {"code": "parent_link", "status": "failed"}
        passed = {"code": "parent_link", "status": "passed"}
        finding = {"code": "missing_parent"}
        rows = [
            {"note_path": "Exact.md", "integrity_checks": [failed], "findings": []},
            {"note_path": "Pending.md", "integrity_checks": [failed], "review_status": "pending"},
            {"note_path": "Model.md", "integrity_checks": [passed], "findings": [finding]},
            {"note_path": "Both.md", "integrity_checks": [failed], "findings": [finding]},
            {"note_path": "Passed.md", "integrity_checks": [passed]},
            {"note_path": "Stale.md", "integrity_checks": [{"code": "parent_link", "status": "not_checked"}]},
            {"note_path": "Other.md", "integrity_checks": [{"code": "frontmatter", "status": "failed"}]},
            {"note_path": "Minimal.md"},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results.jsonl"
            path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
            base = render_base(str(path))

        view = base.split('name: "Missing Parent Candidates"')[1].split("  - type:")[0]
        self.assertEqual(view.count("file.path =="), 4)
        for name in ("Exact", "Pending", "Model", "Both"):
            self.assertIn(f'file.path == "{name}.md"', view)

    def test_render_base_escapes_quoted_note_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            jsonl_path = Path(tmp) / "audit.jsonl"
            note_path = 'Atomic Notes/Quoted "Idea" note.md'
            jsonl_path.write_text(
                json.dumps(
                    {
                        "note_path": note_path,
                        "priority": "P3",
                        "review_status": "reviewed",
                        "clean": False,
                        "factual_risk": False,
                        "fact_check_required": False,
                        "findings": [],
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            base = render_base(str(jsonl_path))

        self.assertIn(f"file.path == {json.dumps(note_path)}", base)
        self.assertNotIn('file.path == "Atomic Notes/Quoted "Idea" note.md"', base)

    def test_generate_base_writes_base_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            jsonl_path = write_synthetic_results(tmp_path)
            output = tmp_path / "bases" / "audit.base"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_base",
                    "--jsonl",
                    str(jsonl_path),
                    "--output",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(output))
            self.assertTrue(output.exists())
            text = output.read_text(encoding="utf-8")
            self.assertIn('name: "All Audited Notes"', text)
            self.assertIn('name: "Unreviewed"', text)

    def test_generate_base_rejects_invalid_jsonl_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            invalid_jsonl = Path(tmp) / "invalid.jsonl"
            invalid_jsonl.write_text('{"note_path": "Atomic Notes/Invalid.md"}\n', encoding="utf-8")
            output = Path(tmp) / "audit.base"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_base",
                    "--jsonl",
                    str(invalid_jsonl),
                    "--output",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            self.assertIn(str(invalid_jsonl), result.stderr)

    def test_generate_base_supports_direct_script_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            jsonl_path = write_synthetic_results(tmp_path)
            output = tmp_path / "direct-audit.base"
            script = REPO_ROOT / "shared" / "scripts" / "generate_base.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--jsonl",
                    str(jsonl_path),
                    "--output",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(output))
            self.assertTrue(output.exists())


if __name__ == "__main__":
    unittest.main()
