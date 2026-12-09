from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from shared.scripts.audit_review_report import parse_report
from shared.scripts.record_audit_outcome import prepare_outcome
from shared.scripts.reporting import render_markdown_report
import tests.test_model_led_reporting as model_led_reporting_test


REPO_ROOT = Path(__file__).resolve().parents[1]


def write_synthetic_audit(tmp_path: Path, *, count: int = 5) -> tuple[list[dict[str, object]], dict[str, object], Path, Path]:
    _, rows, manifest, _ = model_led_reporting_test.ModelLedReportingTest().fixture(tmp_path, count=count)
    jsonl_path = tmp_path / "results.jsonl"
    manifest_path = tmp_path / "manifest.json"
    jsonl_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return rows, manifest, jsonl_path, manifest_path


class ReportGenerationTest(unittest.TestCase):
    def test_model_led_regeneration_preserves_recorded_outcomes_and_manual_prose(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            rows, manifest, source, metadata = write_synthetic_audit(root, count=1)
            report = render_markdown_report(rows, manifest)
            item = parse_report(report).items[0]
            report = prepare_outcome(
                report,
                dict(
                    run_id=manifest["run_id"],
                    item=item.number,
                    action_id=item.actions[0].id,
                    event_id="learner-decline",
                    status="Declined",
                    timestamp="2030-01-02T03:04:00+00:00",
                    description="Keep this wording.",
                    actor="Learner",
                ),
            )
            snapshot, output = root / "snapshot.md", root / "draft.md"
            snapshot.write_text(report + "\nA learner follow-up observation.\n", encoding="utf-8")
            command = [
                sys.executable,
                "-m",
                "shared.scripts.generate_report",
                "--jsonl",
                str(source),
                "--manifest",
                str(metadata),
                "--existing-report",
                str(snapshot),
                "--output",
                str(output),
            ]
            result = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Keep this wording.", output.read_text(encoding="utf-8"))
            self.assertIn("A learner follow-up observation.", output.read_text(encoding="utf-8"))
            self.assertEqual(parse_report(output.read_text(encoding="utf-8")).items[0].number, item.number)

            manifest["run_id"] = rows[0]["run_id"] = "different-run"
            source.write_text(json.dumps(rows[0]) + "\n", encoding="utf-8")
            metadata.write_text(json.dumps(manifest), encoding="utf-8")
            before = output.read_bytes()
            rejected = subprocess.run(command, cwd=REPO_ROOT, capture_output=True, text=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertEqual(output.read_bytes(), before)

    def test_render_markdown_report_rejects_unknown_priority(self):
        with tempfile.TemporaryDirectory() as d:
            rows, manifest, _, _ = write_synthetic_audit(Path(d), count=1)
            rows[0]["priority"] = "P9"

            with self.assertRaisesRegex(ValueError, "Unexpected priority value: 'P9'"):
                render_markdown_report(rows, manifest)

    def test_generate_report_validates_jsonl_and_writes_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, jsonl_path, manifest_path = write_synthetic_audit(tmp_path)
            output = tmp_path / "reports" / "audit.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_report",
                    "--jsonl",
                    str(jsonl_path),
                    "--manifest",
                    str(manifest_path),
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
            self.assertIn("# Atomic note audit", output.read_text(encoding="utf-8"))

    def test_generate_report_rejects_invalid_jsonl_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, _, manifest_path = write_synthetic_audit(tmp_path, count=1)
            invalid_jsonl = tmp_path / "invalid.jsonl"
            invalid_jsonl.write_text("{not json}\n", encoding="utf-8")
            output = tmp_path / "report.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_report",
                    "--jsonl",
                    str(invalid_jsonl),
                    "--manifest",
                    str(manifest_path),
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

    def test_generate_report_rejects_invalid_manifest_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, jsonl_path, _ = write_synthetic_audit(tmp_path, count=1)
            invalid_manifest = tmp_path / "manifest.json"
            invalid_manifest.write_text(
                json.dumps({"run_id": "bad-manifest", "priority_counts": {}}),
                encoding="utf-8",
            )
            output = tmp_path / "report.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_report",
                    "--jsonl",
                    str(jsonl_path),
                    "--manifest",
                    str(invalid_manifest),
                    "--output",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            self.assertIn(str(invalid_manifest), result.stderr)
            self.assertIn("Missing required keys", result.stderr)

    def test_generate_report_rejects_mismatched_manifest_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, manifest, jsonl_path, _ = write_synthetic_audit(tmp_path, count=1)
            mismatched_manifest_data = deepcopy(manifest)
            mismatched_manifest_data["run_id"] = "other-run"
            mismatched_manifest = tmp_path / "mismatched-manifest.json"
            mismatched_manifest.write_text(
                json.dumps(mismatched_manifest_data),
                encoding="utf-8",
            )
            output = tmp_path / "report.md"
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "shared.scripts.generate_report",
                    "--jsonl",
                    str(jsonl_path),
                    "--manifest",
                    str(mismatched_manifest),
                    "--output",
                    str(output),
                ],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(output.exists())
            self.assertIn("manifest run_id does not match audit rows", result.stderr)

    def test_generate_report_supports_direct_script_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, _, jsonl_path, manifest_path = write_synthetic_audit(tmp_path, count=1)
            output = tmp_path / "direct-report.md"
            script = REPO_ROOT / "shared" / "scripts" / "generate_report.py"
            result = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--jsonl",
                    str(jsonl_path),
                    "--manifest",
                    str(manifest_path),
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
