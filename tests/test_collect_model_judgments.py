from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shlex
import sys
import tempfile
import unittest

from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.collect_model_judgments import (
    CodexRunner,
    CommandRunner,
    RunnerInvocationError,
    _build_runner,
    _parse_args,
    _runner_identity,
    collect_model_judgments,
    main,
    parse_model_output,
    render_batch_prompt,
)
from shared.scripts.model_contract import compute_contract_digest, inventory_cache_key
from shared.scripts.schema_validation import ValidationError


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_VAULT = REPO_ROOT / "tests" / "fixtures" / "tiny-vault"


def write_fixture_inventory(tmp_path: Path, *, limit: int | None = None) -> tuple[list[dict[str, object]], Path]:
    rows = inventory_vault(FIXTURE_VAULT, run_id="fixture-inventory")
    if limit is not None:
        rows = rows[:limit]
    inventory_path = tmp_path / "inventory.jsonl"
    inventory_path.write_text(
        "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
        encoding="utf-8",
    )
    return rows, inventory_path


def judgment_for(note_path: str, *, findings: list[dict[str, object]] | None = None) -> dict[str, object]:
    factual_risk = any(finding.get("code") == "factual_risk" for finding in findings or [])
    return {
        "note_path": note_path,
        "dimension_adjustments": {},
        "findings": findings or [],
        "factual_risk": factual_risk,
        "factual_risk_reason": "Synthetic factual risk reason." if factual_risk else None,
        "fact_check_required": factual_risk,
        "evidence": [],
    }


def stored_judgment_for(
    row: dict[str, object],
    *,
    runner: object,
    model_identity: str = "synthetic-model",
    contract_digest: str | None = None,
) -> dict[str, object]:
    digest = contract_digest if contract_digest is not None else str(row["contract_digest"])
    runner_id = _runner_identity(runner)
    cache_row = {**row, "contract_digest": digest}
    return {
        **judgment_for(str(row["note_path"])),
        "contract_digest": digest,
        "content_hash": str(row["content_hash"]),
        "cache_key": inventory_cache_key(
            cache_row,
            model_identity=model_identity,
            runner_identity=runner_id,
        ),
        "model_identity": model_identity,
        "runner_identity": runner_id,
        "run_id": str(row["run_id"]),
    }


def jsonl_for(judgments: list[dict[str, object]]) -> str:
    return "\n".join(json.dumps(judgment, sort_keys=True) for judgment in judgments) + "\n"


class FakeRunner:
    def __init__(self, outputs: list[str]):
        self.outputs = outputs
        self.prompts: list[str] = []

    def run(self, prompt: str, *, output_path: Path, stdout_path: Path, stderr_path: Path) -> None:
        if not self.outputs:
            raise AssertionError("fake runner has no output left")
        self.prompts.append(prompt)
        output_path.write_text(self.outputs.pop(0), encoding="utf-8")
        stdout_path.write_text("fake stdout", encoding="utf-8")
        stderr_path.write_text("", encoding="utf-8")


class BrokenRunner:
    def __init__(self):
        self.prompts: list[str] = []

    def run(self, prompt: str, *, output_path: Path, stdout_path: Path, stderr_path: Path) -> None:
        self.prompts.append(prompt)
        raise AssertionError("programmer bug")


class OSErrorRunner:
    def __init__(self):
        self.prompts: list[str] = []

    def run(self, prompt: str, *, output_path: Path, stdout_path: Path, stderr_path: Path) -> None:
        self.prompts.append(prompt)
        raise OSError("filesystem unavailable")


class InvocationFailureRunner:
    def __init__(self):
        self.prompts: list[str] = []

    def run(self, prompt: str, *, output_path: Path, stdout_path: Path, stderr_path: Path) -> None:
        self.prompts.append(prompt)
        raise RunnerInvocationError("runner command unavailable")


class CollectModelJudgmentsTest(unittest.TestCase):
    def test_cli_rejects_retired_audit_jsonl_flag(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as ctx:
            main(
                [
                    "--vault",
                    str(FIXTURE_VAULT),
                    "--inventory-jsonl",
                    "/tmp/inventory.jsonl",
                    "--audit-jsonl",
                    "/tmp/legacy.jsonl",
                    "--output-jsonl",
                    "/tmp/model-judgments.jsonl",
                    "--raw-dir",
                    "/tmp/model-raw",
                ]
            )
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("--audit-jsonl", stderr.getvalue())

    def test_build_runner_selects_codex_and_legacy_compatibility(self):
        args = _parse_args(
            [
                "--runner",
                "codex",
                "--vault",
                str(FIXTURE_VAULT),
                "--inventory-jsonl",
                "/tmp/inventory.jsonl",
                "--output-jsonl",
                "/tmp/model-judgments.jsonl",
                "--raw-dir",
                "/tmp/model-raw",
                "--codex-bin",
                "codex-test",
                "--model",
                "gpt-test",
                "--codex-sandbox",
                "read-only",
            ]
        )

        runner = _build_runner(args)

        self.assertIsInstance(runner, CodexRunner)
        self.assertEqual(runner.codex_bin, "codex-test")
        self.assertEqual(runner.model, "gpt-test")

        legacy_args = _parse_args(
            [
                "--vault",
                str(FIXTURE_VAULT),
                "--inventory-jsonl",
                "/tmp/inventory.jsonl",
                "--output-jsonl",
                "/tmp/model-judgments.jsonl",
                "--raw-dir",
                "/tmp/model-raw",
            ]
        )
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            legacy_runner = _build_runner(legacy_args)

        self.assertIsInstance(legacy_runner, CodexRunner)
        self.assertIn("compatibility path", stderr.getvalue())

    def test_build_runner_requires_command_template_for_command_runner(self):
        args = _parse_args(
            [
                "--runner",
                "command",
                "--vault",
                str(FIXTURE_VAULT),
                "--inventory-jsonl",
                "/tmp/inventory.jsonl",
                "--output-jsonl",
                "/tmp/model-judgments.jsonl",
                "--raw-dir",
                "/tmp/model-raw",
            ]
        )

        with self.assertRaises(ValidationError):
            _build_runner(args)

    def test_build_runner_rejects_command_template_for_codex_runner(self):
        for runner_option in ([], ["--runner", "codex"]):
            with self.subTest(runner_option=runner_option):
                args = _parse_args(
                    [
                        *runner_option,
                        "--command",
                        "fake-agent",
                        "--vault",
                        str(FIXTURE_VAULT),
                        "--inventory-jsonl",
                        "/tmp/inventory.jsonl",
                        "--output-jsonl",
                        "/tmp/model-judgments.jsonl",
                        "--raw-dir",
                        "/tmp/model-raw",
                    ]
                )

                with self.assertRaisesRegex(ValidationError, "--command requires --runner command"):
                    _build_runner(args)

    def test_build_runner_rejects_codex_options_for_command_runner(self):
        codex_only_options = [
            ("--codex-bin", "codex-test"),
            ("--model", "gpt-test"),
            ("--codex-sandbox", "read-only"),
            ("--load-user-config",),
        ]

        for option in codex_only_options:
            with self.subTest(option=option[0]):
                args = _parse_args(
                    [
                        "--runner",
                        "command",
                        "--command",
                        "fake-agent",
                        "--vault",
                        str(FIXTURE_VAULT),
                        "--inventory-jsonl",
                        "/tmp/inventory.jsonl",
                        "--output-jsonl",
                        "/tmp/model-judgments.jsonl",
                        "--raw-dir",
                        "/tmp/model-raw",
                        *option,
                    ]
                )

                with self.assertRaisesRegex(ValidationError, option[0]):
                    _build_runner(args)

    def test_command_runner_can_write_final_response_to_output_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, _ = write_fixture_inventory(tmp_path, limit=1)
            judgments = [judgment_for(str(rows[0]["note_path"]))]
            script = tmp_path / "write_output.py"
            script.write_text(
                "import sys\n"
                "output = sys.argv[1]\n"
                "prompt = sys.stdin.read()\n"
                "open(output, 'w', encoding='utf-8').write(prompt)\n"
                "print('fake stdout log')\n",
                encoding="utf-8",
            )
            command = " ".join(
                shlex.quote(part)
                for part in [sys.executable, str(script), "{output_path}"]
            )
            runner = CommandRunner(
                vault_root=FIXTURE_VAULT,
                command_template=command,
                timeout_seconds=10,
            )
            output_path = tmp_path / "last-message.jsonl"
            stdout_path = tmp_path / "stdout.log"
            stderr_path = tmp_path / "stderr.log"

            runner.run(
                jsonl_for(judgments),
                output_path=output_path,
                stdout_path=stdout_path,
                stderr_path=stderr_path,
            )

            self.assertEqual(parse_model_output(output_path.read_text(encoding="utf-8")), judgments)
            self.assertIn("fake stdout log", stdout_path.read_text(encoding="utf-8"))
            self.assertEqual(stderr_path.read_text(encoding="utf-8"), "")

    def test_command_runner_nonzero_exit_raises_invocation_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            script = tmp_path / "fail.py"
            script.write_text(
                "import sys\n"
                "sys.stderr.write('synthetic failure')\n"
                "raise SystemExit(3)\n",
                encoding="utf-8",
            )
            command = " ".join(shlex.quote(part) for part in [sys.executable, str(script)])
            runner = CommandRunner(
                vault_root=FIXTURE_VAULT,
                command_template=command,
                timeout_seconds=10,
            )
            output_path = tmp_path / "last-message.jsonl"
            stdout_path = tmp_path / "stdout.log"
            stderr_path = tmp_path / "stderr.log"

            with self.assertRaisesRegex(RunnerInvocationError, "exit 3"):
                runner.run(
                    "prompt",
                    output_path=output_path,
                    stdout_path=stdout_path,
                    stderr_path=stderr_path,
                )

            self.assertFalse(output_path.exists())
            self.assertIn("synthetic failure", stderr_path.read_text(encoding="utf-8"))

    def test_command_runner_format_errors_raise_invocation_error(self):
        invalid_templates = [
            "fake-agent {}",
            "fake-agent {output_path.name}",
        ]

        for command_template in invalid_templates:
            with self.subTest(command_template=command_template):
                runner = CommandRunner(
                    vault_root=FIXTURE_VAULT,
                    command_template=command_template,
                    timeout_seconds=10,
                )
                with tempfile.TemporaryDirectory() as tmp:
                    tmp_path = Path(tmp)

                    with self.assertRaisesRegex(RunnerInvocationError, "invalid command template"):
                        runner.run(
                            "prompt",
                            output_path=tmp_path / "last-message.jsonl",
                            stdout_path=tmp_path / "stdout.log",
                            stderr_path=tmp_path / "stderr.log",
                        )

    def test_collect_model_judgments_with_command_runner_stdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, inventory_path = write_fixture_inventory(tmp_path)
            script = tmp_path / "fake_agent.py"
            script.write_text(
                "import json\n"
                "import re\n"
                "import sys\n"
                "prompt = sys.stdin.read()\n"
                "for note_path in re.findall(r'Use this exact `note_path`: `([^`]+)`\\.', prompt):\n"
                "    print(json.dumps({\n"
                "        'note_path': note_path,\n"
                "        'dimension_adjustments': {},\n"
                "        'findings': [],\n"
                "        'factual_risk': False,\n"
                "        'factual_risk_reason': None,\n"
                "        'fact_check_required': False,\n"
                "        'evidence': [],\n"
                "    }, sort_keys=True))\n",
                encoding="utf-8",
            )
            command = " ".join(shlex.quote(part) for part in [sys.executable, str(script)])
            runner = CommandRunner(
                vault_root=FIXTURE_VAULT,
                command_template=command,
                timeout_seconds=10,
            )
            output = tmp_path / "model-judgments.jsonl"

            with redirect_stdout(io.StringIO()):
                count = collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    limit=2,
                    runner=runner,
                )

            self.assertEqual(count, 2)
            self.assertEqual(len(output.read_text(encoding="utf-8").splitlines()), 2)
            self.assertTrue((tmp_path / "raw" / "batch-00001-stdout.log").exists())

    def test_command_runner_output_path_placeholder_survives_relative_raw_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, inventory_path = write_fixture_inventory(tmp_path)
            script = tmp_path / "write_output.py"
            script.write_text(
                "import json\n"
                "import re\n"
                "import sys\n"
                "output = sys.argv[1]\n"
                "prompt = sys.stdin.read()\n"
                "with open(output, 'w', encoding='utf-8') as handle:\n"
                "    for note_path in re.findall(r'Use this exact `note_path`: `([^`]+)`\\.', prompt):\n"
                "        print(json.dumps({\n"
                "            'note_path': note_path,\n"
                "            'dimension_adjustments': {},\n"
                "            'findings': [],\n"
                "            'factual_risk': False,\n"
                "            'factual_risk_reason': None,\n"
                "            'fact_check_required': False,\n"
                "            'evidence': [],\n"
                "        }, sort_keys=True), file=handle)\n",
                encoding="utf-8",
            )
            command = " ".join(
                shlex.quote(part)
                for part in [sys.executable, str(script), "{output_path}"]
            )
            runner = CommandRunner(
                vault_root=FIXTURE_VAULT,
                command_template=command,
                timeout_seconds=10,
            )
            output = tmp_path / "model-judgments.jsonl"
            original_cwd = Path.cwd()

            try:
                os.chdir(tmp_path)
                with redirect_stdout(io.StringIO()):
                    count = collect_model_judgments(
                        vault_root=FIXTURE_VAULT,
                        inventory_jsonl=inventory_path,
                        output_jsonl=output,
                        raw_dir=Path("relative-raw"),
                        max_notes=1,
                        max_chars=100_000,
                        limit=1,
                        runner=runner,
                    )
            finally:
                os.chdir(original_cwd)

            self.assertEqual(count, 1)
            self.assertTrue((tmp_path / "relative-raw" / "batch-00001-last-message.jsonl").exists())

    def test_parse_model_output_accepts_jsonl_json_array_and_fence(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _ = write_fixture_inventory(Path(tmp), limit=2)
            judgments = [judgment_for(str(row["note_path"])) for row in rows]

            self.assertEqual(parse_model_output(jsonl_for(judgments)), judgments)
            self.assertEqual(parse_model_output(json.dumps(judgments)), judgments)
            self.assertEqual(parse_model_output(f"```jsonl\n{jsonl_for(judgments)}```"), judgments)

    def test_parse_model_output_rejects_non_object_line(self):
        with self.assertRaises(ValidationError):
            parse_model_output("[1]\n")

    def test_render_batch_prompt_contains_exact_note_paths_and_jsonl_instruction(self):
        with tempfile.TemporaryDirectory() as tmp:
            rows, _ = write_fixture_inventory(Path(tmp), limit=2)

            prompt = render_batch_prompt(FIXTURE_VAULT, rows)

            self.assertIn("Return strict JSONL only", prompt)
            self.assertIn("contract digest", prompt)
            self.assertIn(str(rows[0]["note_path"]), prompt)
            self.assertIn(str(rows[1]["content_hash"]), prompt)
            self.assertIn("NOTE_CONTENT_START", prompt)

    def test_render_batch_prompt_rejects_backslash_note_path(self):
        for bad_path in ("Atomic Notes\\Example.md", "..\\Outside.md"):
            with self.subTest(note_path=bad_path):
                row = {
                    "note_path": bad_path,
                    "content": "# Example\n",
                    "content_hash": "0" * 64,
                }
                with self.assertRaisesRegex(ValidationError, "note path must stay inside vault"):
                    render_batch_prompt(FIXTURE_VAULT, [row])

    def test_collect_model_judgments_writes_valid_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=3)
            judgments = [judgment_for(str(row["note_path"])) for row in rows]
            runner = FakeRunner([jsonl_for(judgments)])
            output = tmp_path / "model-judgments.jsonl"

            stdout = io.StringIO()
            with redirect_stdout(stdout):
                count = collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=3,
                    max_chars=100_000,
                    limit=3,
                    runner=runner,
                )

            self.assertEqual(count, 3)
            self.assertIn("completed=3", stdout.getvalue())
            stored = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(stored), 3)
            for judgment in stored:
                self.assertNotIn("schema_version", judgment)
            status = json.loads(output.with_suffix(".status.json").read_text(encoding="utf-8"))
            self.assertNotIn("schema_version", status)
            self.assertEqual(
                [judgment["contract_digest"] for judgment in stored],
                [compute_contract_digest()] * len(rows),
            )
            self.assertEqual(len(runner.prompts), 1)

    def test_collect_model_judgments_resumes_existing_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=3)
            remaining = [judgment_for(str(row["note_path"])) for row in rows[1:]]
            runner = FakeRunner([jsonl_for(remaining)])
            completed = stored_judgment_for(rows[0], runner=runner)
            output = tmp_path / "model-judgments.jsonl"
            output.write_text(jsonl_for([completed]), encoding="utf-8")

            with redirect_stdout(io.StringIO()):
                count = collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=3,
                    max_chars=100_000,
                    limit=3,
                    runner=runner,
                    model_identity="synthetic-model",
                )

            self.assertEqual(count, 3)
            self.assertNotIn(str(rows[0]["note_path"]), runner.prompts[0])

    def test_collect_model_judgments_reruns_stale_resumed_contract_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=1)
            runner = FakeRunner([jsonl_for([judgment_for(str(rows[0]["note_path"]))])])
            stale = stored_judgment_for(rows[0], runner=runner, contract_digest="0" * 64)
            output = tmp_path / "model-judgments.jsonl"
            output.write_text(jsonl_for([stale]), encoding="utf-8")

            with redirect_stdout(io.StringIO()):
                count = collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=1,
                    max_chars=100_000,
                    limit=1,
                    runner=runner,
                    model_identity="synthetic-model",
                )

            self.assertEqual(count, 1)
            self.assertEqual(len(runner.prompts), 1)
            stored = json.loads(output.read_text(encoding="utf-8").splitlines()[0])
            self.assertEqual(stored["contract_digest"], rows[0]["contract_digest"])

    def test_collect_model_judgments_rejects_resumed_judgment_without_contract_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=1)
            runner = FakeRunner([])
            output = tmp_path / "model-judgments.jsonl"
            output.write_text(jsonl_for([judgment_for(str(rows[0]["note_path"]))]), encoding="utf-8")

            with self.assertRaises(ValidationError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=1,
                    max_chars=100_000,
                    limit=1,
                    runner=runner,
                )

    def test_legacy_runner_output_fails_after_split_without_storing_judgments(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rows, inventory_path = write_fixture_inventory(directory, limit=2)
            legacy = [dict(judgment_for(row["note_path"]), schema_version="1.0.0") for row in rows]
            runner = FakeRunner([jsonl_for(legacy), jsonl_for(legacy[:1])])
            output = directory / "judgments.jsonl"

            with redirect_stdout(io.StringIO()), self.assertRaisesRegex(
                ValidationError, "unsupported keys: schema_version"
            ):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=directory / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    runner=runner,
                )
            self.assertEqual(len(runner.prompts), 2)
            self.assertEqual(output.read_text(encoding="utf-8"), "")
            status = json.loads(output.with_suffix(".status.json").read_text(encoding="utf-8"))
            self.assertEqual(status["states"][rows[0]["note_path"]]["status"], "failed")

    def test_legacy_resumed_judgment_fails_before_runner_invocation(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            rows, inventory_path = write_fixture_inventory(directory, limit=1)
            runner = FakeRunner([])
            output = directory / "judgments.jsonl"
            legacy = dict(stored_judgment_for(rows[0], runner=runner), schema_version="3.0.0")
            output.write_text(jsonl_for([legacy]), encoding="utf-8")

            with self.assertRaisesRegex(ValidationError, "unsupported keys: schema_version"):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=directory / "raw",
                    max_notes=1,
                    max_chars=100_000,
                    runner=runner,
                    model_identity="synthetic-model",
                )
            self.assertEqual(output.read_text(encoding="utf-8"), jsonl_for([legacy]))

    def test_collect_model_judgments_splits_and_retries_invalid_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=2)
            bad_batch = jsonl_for(
                [
                    judgment_for("Atomic Notes/Wrong.md"),
                    judgment_for(str(rows[1]["note_path"])),
                ]
            )
            first = jsonl_for([judgment_for(str(rows[0]["note_path"]))])
            second = jsonl_for([judgment_for(str(rows[1]["note_path"]))])
            runner = FakeRunner([bad_batch, first, second])
            output = tmp_path / "model-judgments.jsonl"

            with redirect_stdout(io.StringIO()):
                count = collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    limit=2,
                    runner=runner,
                )

            self.assertEqual(count, 2)
            self.assertEqual(len(runner.prompts), 3)

    def test_collect_model_judgments_does_not_split_programmer_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, inventory_path = write_fixture_inventory(tmp_path, limit=2)
            runner = BrokenRunner()

            with self.assertRaises(AssertionError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=tmp_path / "model-judgments.jsonl",
                    raw_dir=tmp_path / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    limit=2,
                    runner=runner,
                )

            self.assertEqual(len(runner.prompts), 1)

    def test_collect_model_judgments_does_not_split_os_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, inventory_path = write_fixture_inventory(tmp_path, limit=2)
            runner = OSErrorRunner()

            with self.assertRaises(OSError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=tmp_path / "model-judgments.jsonl",
                    raw_dir=tmp_path / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    limit=2,
                    runner=runner,
                )

            self.assertEqual(len(runner.prompts), 1)

    def test_collect_model_judgments_does_not_split_runner_invocation_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            _, inventory_path = write_fixture_inventory(tmp_path, limit=2)
            runner = InvocationFailureRunner()

            with self.assertRaises(RunnerInvocationError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=tmp_path / "model-judgments.jsonl",
                    raw_dir=tmp_path / "raw",
                    max_notes=2,
                    max_chars=100_000,
                    limit=2,
                    runner=runner,
                )

            self.assertEqual(len(runner.prompts), 1)

    def test_duplicate_existing_judgment_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            rows, inventory_path = write_fixture_inventory(tmp_path, limit=1)
            runner = FakeRunner([])
            duplicate = stored_judgment_for(rows[0], runner=runner)
            output = tmp_path / "model-judgments.jsonl"
            output.write_text(jsonl_for([duplicate, duplicate]), encoding="utf-8")

            with self.assertRaises(ValidationError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=inventory_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=1,
                    max_chars=100_000,
                    limit=1,
                    runner=runner,
                )

    def test_existing_judgment_outside_selected_rows_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            all_rows, _ = write_fixture_inventory(tmp_path, limit=2)
            selected_path = tmp_path / "selected-inventory.jsonl"
            selected_path.write_text(jsonl_for([all_rows[0]]), encoding="utf-8")
            runner = FakeRunner([])
            outside_selected_rows = stored_judgment_for(all_rows[1], runner=runner)
            output = tmp_path / "model-judgments.jsonl"
            output.write_text(jsonl_for([outside_selected_rows]), encoding="utf-8")

            with self.assertRaises(ValidationError):
                collect_model_judgments(
                    vault_root=FIXTURE_VAULT,
                    inventory_jsonl=selected_path,
                    output_jsonl=output,
                    raw_dir=tmp_path / "raw",
                    max_notes=1,
                    max_chars=100_000,
                    limit=1,
                    runner=runner,
                )


if __name__ == "__main__":
    unittest.main()
