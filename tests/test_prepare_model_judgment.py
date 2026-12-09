import json
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.model_contract import compute_contract_digest
from shared.scripts.model_prompt import render_model_judgment_prompt
from shared.scripts.prepare_model_judgment import (
    prepare_collector_input,
    render_model_judgment_request,
)
from shared.scripts.schema_validation import AUDIT_SCHEMA_VERSION


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_VAULT = REPO_ROOT / "tests" / "fixtures" / "tiny-vault"
NOTE_PATH = (
    "Atomic Notes/202601010101 A clean atomic note explains one durable idea in plain language "
    "and keeps the claim small enough to test against examples.md"
)


def write_fixture_inventory(tmp_path: Path) -> Path:
    rows = inventory_vault(FIXTURE_VAULT, run_id="prepare-test")
    inventory_path = tmp_path / "inventory.jsonl"
    inventory_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return inventory_path


class PrepareModelJudgmentTest(unittest.TestCase):
    def test_render_model_judgment_request_includes_prompt_and_note(self):
        request = render_model_judgment_request(FIXTURE_VAULT, NOTE_PATH)

        self.assertTrue(request.startswith(render_model_judgment_prompt().rstrip()))
        self.assertIn(f"Use this exact `note_path`: `{NOTE_PATH}`.", request)
        self.assertIn("Content SHA-256:", request)
        self.assertIn("NOTE_CONTENT_START", request)
        self.assertIn("A clean atomic note explains one durable idea", request)
        self.assertIn("NOTE_CONTENT_END", request)

    def test_render_model_judgment_request_rejects_path_traversal(self):
        with self.assertRaises(OSError):
            render_model_judgment_request(FIXTURE_VAULT, "../outside.md")

    def test_render_model_judgment_request_rejects_backslash_note_path(self):
        for bad_path in ("Atomic Notes\\Example.md", "..\\outside.md"):
            with self.subTest(note_path=bad_path):
                with self.assertRaisesRegex(OSError, "note path must stay inside vault"):
                    render_model_judgment_request(FIXTURE_VAULT, bad_path)

    def test_prepare_collector_input_selects_one_validated_inventory_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory_path = write_fixture_inventory(Path(tmp))
            collector_input = prepare_collector_input(inventory_path, NOTE_PATH)

        rows = [json.loads(line) for line in collector_input.splitlines()]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["schema_version"], AUDIT_SCHEMA_VERSION)
        self.assertEqual(rows[0]["note_path"], NOTE_PATH)
        self.assertEqual(rows[0]["contract_digest"], compute_contract_digest())

    def test_cli_writes_output_when_requested(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "requests" / "judgment.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.prepare_model_judgment",
                    "--vault",
                    str(FIXTURE_VAULT),
                    "--note-path",
                    NOTE_PATH,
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
            self.assertIn("NOTE_CONTENT_START", output.read_text(encoding="utf-8"))

    def test_cli_rejects_path_traversal_without_traceback(self):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "shared.scripts.prepare_model_judgment",
                "--vault",
                str(FIXTURE_VAULT),
                "--note-path",
                "../outside.md",
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
        )

        self.assertEqual(result.returncode, 1)
        self.assertIn("note path must stay inside vault", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_cli_writes_single_note_collector_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            inventory_path = write_fixture_inventory(tmp_path)
            output = tmp_path / "collector" / "example-inventory.jsonl"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.prepare_model_judgment",
                    "--vault",
                    str(FIXTURE_VAULT),
                    "--note-path",
                    NOTE_PATH,
                    "--inventory-jsonl",
                    str(inventory_path),
                    "--collector-input",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), str(output))
            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual([row["note_path"] for row in rows], [NOTE_PATH])

    def test_cli_rejects_retired_audit_jsonl_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.prepare_model_judgment",
                    "--vault",
                    str(FIXTURE_VAULT),
                    "--note-path",
                    NOTE_PATH,
                    "--audit-jsonl",
                    str(tmp_path / "legacy.jsonl"),
                    "--collector-input",
                    str(tmp_path / "out.jsonl"),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("--audit-jsonl", result.stderr)


if __name__ == "__main__":
    unittest.main()
