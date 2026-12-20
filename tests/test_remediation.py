import base64
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

from shared.scripts import remediate_notes
from shared.scripts.markdown_parse import decayed_latex_commands
from shared.scripts.obsidian_adapter import (
    CommandResult,
    ObsidianAdapter,
    build_replace_in_note_code,
)
from shared.scripts.remediate_notes import execute_repairs
from shared.scripts.remediation import (
    RemediationError,
    _commands_repaired_by,
    _visible_occurrences,
    assert_repair_landed,
    validate_repairs,
)
from tests.test_audit_report_publication import AppAdapter


REPO_ROOT = Path(__file__).resolve().parents[1]


CORRUPTED_NOTE = "# Ratio\n\nThe product is $2\times2\times7$.\n"
CLEAN_NOTE = "# Ratio\n\nThe product is $2\\times2\\times7$.\n"
ATOB_PATTERN = re.compile(r'atob\("([A-Za-z0-9+/=]+)"\)')


def decode_like_obsidian_cli(argument: str) -> str:
    """Decode an argument the way the Obsidian CLI decodes ``content=``.

    The CLI expands ``\\t`` and ``\\n`` after shell parsing, which is the
    mechanism that corrupted the vault in the first place. The fake applies it
    to every argument rather than only to ``content=``, so a transport that
    survives here survives a decoder stricter than the real one.
    """
    return argument.replace("\\t", "\t").replace("\\n", "\n")


def payload_of(call: list[str]) -> dict:
    """Decode the payload out of a recorded call, as the app would."""
    code = decode_like_obsidian_cli(call[-1])
    return json.loads(base64.b64decode(ATOB_PATTERN.search(code).group(1)).decode("utf-8"))


class FakeObsidianApp(ObsidianAdapter):
    """Stands in for the running app, but runs the real transport payload.

    Only ``run`` is replaced, so every test exercises the production encoding
    and decoding. Notes are real files, so assertions can read real bytes.
    """

    def __init__(self, root: Path, sabotage=None) -> None:
        super().__init__()
        self.root = root
        self.sabotage = sabotage
        self.calls: list[list[str]] = []
        self.written: list[str] = []

    def run(self, args: list[str]) -> CommandResult:
        self.calls.append(list(args))
        decoded = [decode_like_obsidian_cli(argument) for argument in args]
        if decoded and decoded[0].startswith("vault="):
            decoded = decoded[1:]
        if len(decoded) != 2 or decoded[0] != "eval" or not decoded[1].startswith("code="):
            return CommandResult(ok=False, stdout="", stderr=f"unsupported call: {decoded}", returncode=2)

        match = ATOB_PATTERN.search(decoded[1])
        if match is None:
            return CommandResult(ok=False, stdout="", stderr="no base64 payload in eval code", returncode=2)
        payload = json.loads(base64.b64decode(match.group(1)).decode("utf-8"))

        path = self.root / payload["path"]
        if not path.is_file():
            return CommandResult(ok=False, stdout="", stderr=f"missing file: {payload['path']}", returncode=1)
        content = path.read_bytes().decode("utf-8")

        if payload["action"] == "read":
            encoded = base64.b64encode(content.encode("utf-8")).decode("ascii")
            return CommandResult(ok=True, stdout=f'=> "{encoded}"\n', stderr="", returncode=0)

        if payload["action"] == "replace":
            occurrences = content.count(payload["find"])
            if occurrences != payload["expected_occurrences"]:
                return CommandResult(ok=False, stdout="", stderr="occurrence count changed", returncode=1)
            updated = content.replace(payload["find"], payload["replace"])
            if self.sabotage is not None:
                updated = self.sabotage(payload["path"], updated)
            path.write_bytes(updated.encode("utf-8"))
            self.written.append(payload["path"])
            return CommandResult(ok=True, stdout=f"=> {occurrences}\n", stderr="", returncode=0)

        return CommandResult(ok=False, stdout="", stderr=f"unknown action: {payload['action']}", returncode=2)


def repair(note_path: str, **overrides) -> dict:
    return {
        "note_path": note_path,
        "approved": True,
        "find": "\times",
        "replace": "\\times",
        "expected_occurrences": 2,
        **overrides,
    }


class ExecutePathTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.addCleanup(signal.signal, signal.SIGTERM, signal.getsignal(signal.SIGTERM))
        (self.root / "Atomic Notes").mkdir(parents=True)

    def write_note(self, name: str, content: str = CORRUPTED_NOTE) -> str:
        note_path = f"Atomic Notes/{name}"
        (self.root / note_path).write_bytes(content.encode("utf-8"))
        return note_path

    def spec_args(self, spec) -> list[str]:
        path = self.root / "repairs.json"
        path.write_text(json.dumps(spec), encoding="utf-8")
        return ["--spec", str(path), "--vault", "test-vault"]

    def assert_invalid_spec(self, spec, reason: str):
        with self.assertRaisesRegex(RemediationError, reason):
            validate_repairs(spec)
        with patch.object(remediate_notes, "ObsidianAdapter") as adapter:
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(remediate_notes.main(self.spec_args(spec)), 1)
        self.assertIn(reason, stderr.getvalue())
        self.assertIn("dispatched_note_count=0", stderr.getvalue())
        self.assertNotIn("Traceback", stderr.getvalue())
        adapter.assert_not_called()

    def test_legacy_plans_and_non_repair_fields_are_rejected_before_any_read(self):
        path = self.write_note("Untouched.md")
        self.assert_invalid_spec(
            {"plan_version": "1.0.0", "mode": "improve-in-place", "operations": [repair(path)]},
            "array",
        )
        for entry, key in (
            ({"operation": "delete", "note_path": path}, "operation"),
            ({"operation": "delete", "note_path": path, "approved": True}, "operation"),
            ({"operation": "split", "note_path": path, "approved": True}, "operation"),
            (repair(path, operation="edit"), "operation"),
            (repair(path, operation_type="edit"), "operation_type"),
            (repair(path, delete_original=True), "delete_original"),
            (repair(path, priority="P1"), "priority"),
        ):
            with self.subTest(entry=entry):
                self.assert_invalid_spec([repair(path), entry], key)
        self.assertEqual((self.root / path).read_bytes(), CORRUPTED_NOTE.encode())

    def test_repairs_require_all_five_fields_and_exact_types(self):
        entry = repair("Atomic Notes/Unchecked.md")
        for key in entry:
            with self.subTest(missing=key):
                self.assert_invalid_spec([{k: v for k, v in entry.items() if k != key}], key)
        self.assert_invalid_spec([None], "object")
        for key, invalid, reason in (
            ("approved", [False, 1, "true"], "approval"),
            ("find", ["", 1], "find"),
            ("replace", ["", 1], "replace"),
            ("expected_occurrences", [True, 0, -1, "1", 1.0], "expected_occurrences"),
        ):
            for value in invalid:
                with self.subTest(key=key, value=value):
                    self.assert_invalid_spec([entry, {**entry, key: value}], reason)

    def test_unsafe_note_paths_are_rejected_before_any_read(self):
        for path in (
            None, "", "/abs.md", "../escape.md", "Notes/../escape.md", "Notes/./same.md",
            "Notes//same.md", "Atomic Notes\\bad.md", "C:/bad.md", "Atomic Notes/not-md.txt",
            "line\nbreak.md", "tab\tname.md", "nul\x00.md", "del\x7f.md",
            "line\x85break.md", "line\u2028break.md", "line\u2029break.md",
        ):
            with self.subTest(path=path):
                self.assert_invalid_spec([repair("Atomic Notes/First.md"), repair(path)], "note_path")

    def test_repeated_fields_in_a_later_repair_stop_the_entire_batch(self):
        path = self.root / "duplicates.json"
        first = json.dumps(repair("First.md"))
        second = json.dumps(repair("Second.md"))
        for field in ('"approved": false', '"note_path": "Other.md"'):
            with self.subTest(field=field):
                duplicate = second.replace("{", "{" + field + ", ", 1)
                path.write_text(f"[{first}, {duplicate}]", encoding="utf-8")
                with patch.object(remediate_notes, "ObsidianAdapter") as adapter:
                    with contextlib.redirect_stderr(io.StringIO()) as stderr:
                        code = remediate_notes.main(["--spec", str(path), "--vault", "test-vault"])
                self.assertEqual(code, 1)
                self.assertIn("duplicate", stderr.getvalue())
                self.assertIn("dispatched_note_count=0", stderr.getvalue())
                adapter.assert_not_called()

    def test_execution_uses_the_validated_snapshot(self):
        first = self.write_note("First.md")
        second = self.write_note("Second.md")
        repairs = [repair(first), repair(second)]
        adapter = FakeObsidianApp(self.root)

        def mutate_original(path):
            if path == first:
                repairs[1]["replace"] = "unexpected"
                repairs.clear()

        written = execute_repairs(repairs, adapter, vault="test-vault", on_written=mutate_original)
        self.assertEqual(written, [first, second])
        self.assertEqual((self.root / second).read_bytes(), CLEAN_NOTE.encode())

    def test_execution_refuses_a_blank_vault_before_any_read(self):
        adapter = FakeObsidianApp(self.root)
        with self.assertRaisesRegex(RemediationError, "vault"):
            execute_repairs([repair("Atomic Notes/Untouched.md")], adapter, vault=" ")
        self.assertEqual(adapter.calls, [])

    def test_cli_requires_spec_and_nonblank_vault_and_refuses_retired_flags(self):
        valid = self.spec_args([])
        for args, flag in (
            (valid[:2], "--vault"),
            (valid[2:], "--spec"),
            (valid[:3] + [""], "--vault"),
            (valid[:3] + ["  "], "--vault"),
            (valid + ["--destructive-allowed"], "--destructive-allowed"),
            (valid + ["--execute"], "--execute"),
            (valid + ["--plan", "old.json"], "--plan"),
            (valid + ["--manifest", "out.json"], "--manifest"),
        ):
            with self.subTest(args=args), contextlib.redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit) as raised:
                    remediate_notes.main(args)
                self.assertEqual(raised.exception.code, 2)
                self.assertIn(flag, stderr.getvalue())

    def test_cli_handles_missing_or_invalid_spec_file_without_reading_notes(self):
        path = self.root / "bad.json"
        for content in (None, b"[", b"\xff"):
            with self.subTest(content=content), patch.object(remediate_notes, "ObsidianAdapter") as adapter:
                if content is not None:
                    path.write_bytes(content)
                with contextlib.redirect_stderr(io.StringIO()) as stderr:
                    code = remediate_notes.main(["--spec", str(path), "--vault", "test-vault"])
                self.assertEqual(code, 1)
                self.assertNotIn("Traceback", stderr.getvalue())
                self.assertIn("dispatched_note_count=0", stderr.getvalue())
                adapter.assert_not_called()

    def test_cli_reports_both_repair_and_distinct_note_counts(self):
        path = self.write_note("Both.md", "# T\n\n$2\times7$ and $a\neq b$\n")
        entries = [
            repair(path, expected_occurrences=1),
            repair(path, find="\neq", replace="\\neq", expected_occurrences=1),
        ]
        adapter = FakeObsidianApp(self.root)
        with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter) as make_adapter:
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                code = remediate_notes.main([*self.spec_args(entries), "--obsidian-binary", "custom-cli"])
        self.assertEqual(code, 0)
        self.assertEqual(stdout.getvalue().splitlines(), ["operation_count=2", "dispatched_note_count=1"])
        self.assertEqual(make_adapter.call_args.kwargs["binary"], "custom-cli")
        self.assertEqual([payload_of(c)["action"] for c in adapter.calls], ["read", "replace", "read"] * 2)
        self.assertTrue(all(c[0] == "vault=test-vault" for c in adapter.calls))
        self.assertEqual((self.root / path).read_bytes(), b"# T\n\n$2\\times7$ and $a\\neq b$\n")

    def test_cli_halt_reports_all_dispatched_notes_even_if_stderr_fails(self):
        class BrokenStderr:
            def write(self, message):
                raise failure

        for failure in (None, BrokenPipeError(), RuntimeError("logging shim")):
            with self.subTest(failure=failure):
                first = self.write_note("First.md")
                second = self.write_note("Second.md")
                third = self.write_note("Third.md")
                adapter = FakeObsidianApp(
                    self.root, sabotage=lambda path, updated: "" if path == second else updated
                )
                stderr = BrokenStderr() if failure else io.StringIO()
                with (
                    patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter),
                    contextlib.redirect_stderr(stderr),
                    contextlib.redirect_stdout(io.StringIO()) as stdout,
                ):
                    code = remediate_notes.main(self.spec_args([repair(first), repair(second), repair(third)]))
                self.assertEqual(code, 1)
                lines = (stdout if failure else stderr).getvalue().splitlines()
                self.assertIn("more than the matched string", lines[0])
                self.assertEqual(lines[1:], [
                    f"dispatched_note={first}", f"dispatched_note={second}", "dispatched_note_count=2",
                ])
                self.assertEqual(adapter.written, [first, second])
                self.assertEqual((self.root / third).read_bytes(), CORRUPTED_NOTE.encode())

    def test_execute_refuses_edit_without_approval(self):
        note_path = self.write_note("Unapproved.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, approved=False)]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn("approval", str(raised.exception))
        self.assertEqual(adapter.calls, [])
        self.assertEqual((self.root / note_path).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_execute_refuses_occurrence_count_mismatch(self):
        note_path = self.write_note(
            "Single.md",
            "# Ratio\n\nThe product is $2\times7$.\n",
        )
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, expected_occurrences=2)]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn("occurrence", str(raised.exception))
        self.assertIn(note_path, str(raised.exception))
        self.assertEqual(adapter.written, [])
        self.assertIn(b"\times", (self.root / note_path).read_bytes())

    def test_execute_applies_approved_edit_and_changes_only_the_match(self):
        note_path = self.write_note("Repairable.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path)]

        written = execute_repairs(repairs, adapter, vault="test-vault")

        self.assertEqual(written, [note_path])
        self.assertEqual((self.root / note_path).read_bytes(), CLEAN_NOTE.encode("utf-8"))

    def test_batch_writes_nothing_when_a_later_operation_is_unapproved(self):
        first = self.write_note("First.md")
        second = self.write_note("Second.md")
        third = self.write_note("Third.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [
            repair(first),
            repair(second, approved=False),
            repair(third),
        ]

        with self.assertRaises(RemediationError):
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertEqual(adapter.calls, [])
        for note_path in (first, second, third):
            self.assertEqual((self.root / note_path).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_replacement_backslash_reaches_disk_as_a_backslash(self):
        note_path = self.write_note("Backslash.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path)]

        execute_repairs(repairs, adapter, vault="test-vault")

        on_disk = (self.root / note_path).read_bytes()
        self.assertIn(b"\\times", on_disk)
        self.assertNotIn(b"\t", on_disk)

        write_calls = [call for call in adapter.calls if payload_of(call)["action"] == "replace"]
        self.assertEqual(len(write_calls), 1)
        # The argument the CLI would escape-decode carries no backslash at all,
        # so there is no `\t` left in it for the decoder to turn into a tab.
        self.assertNotIn("\\", "".join(write_calls[0]))
        self.assertEqual(payload_of(write_calls[0])["replace"], "\\times")

    def test_read_back_that_is_still_decayed_halts_the_batch(self):
        first = self.write_note("Good.md")
        second = self.write_note("Sabotaged.md")
        third = self.write_note("Untouched.md")

        def sabotage(path: str, updated: str) -> str:
            return CORRUPTED_NOTE if path == second else updated

        adapter = FakeObsidianApp(self.root, sabotage=sabotage)
        repairs = [repair(first), repair(second), repair(third)]
        written: list[str] = []

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault", on_written=written.append)

        self.assertIn(second, str(raised.exception))
        self.assertEqual(written, [first, second])
        self.assertEqual((self.root / first).read_bytes(), CLEAN_NOTE.encode("utf-8"))
        self.assertEqual((self.root / third).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_replacement_equal_to_the_find_string_is_refused_before_any_write(self):
        """The likeliest authoring slip: `"\\times"` in JSON is a tab, not a command.

        A spec that forgets to double the backslash asks for a substitution
        that cannot change anything, and the note would be certified repaired
        while still corrupt.
        """
        note_path = self.write_note("NoOp.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, replace="\times")]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn("replacement", str(raised.exception))
        self.assertEqual(adapter.calls, [])
        self.assertEqual((self.root / note_path).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_replacement_containing_the_find_string_is_refused_before_any_write(self):
        note_path = self.write_note("Reintroduces.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, replace="x\times")]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn("replacement", str(raised.exception))
        self.assertEqual(adapter.calls, [])

    def test_replacement_carrying_a_control_character_is_refused_before_any_write(self):
        """A replacement may never carry the corruption this repair removes.

        The shapes below all read as clean to `decayed_latex_commands`, which
        masks code spans, table rows and tab-indented lines. That masking is
        right for a note and wrong for a bare fragment, whose leading tab or
        pipe means something else entirely once spliced mid-line. The gate
        therefore asks about raw control characters, not about commands.
        """
        cases = {
            "mid-string": ("\\times \theta", "U+0009"),
            "code-span-masked": ("`\theta`", "U+0009"),
            "leading-tab-masked": ("\theta", "U+0009"),
            "table-row-masked": ("|\theta", "U+0009"),
            "bare-carriage-return": ("\\times\r", "U+000D"),
            "injected-newline": ("\\times\nX", "U+000A"),
        }
        for label, (replace, codepoint) in cases.items():
            with self.subTest(case=label):
                note_path = self.write_note(f"Carrier-{label}.md")
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, replace=replace)]

                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault")

                self.assertIn(codepoint, str(raised.exception))
                self.assertEqual(adapter.calls, [])
                self.assertEqual((self.root / note_path).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_replacement_carrying_a_line_breaking_or_invisible_character_is_refused(self):
        """Above U+007F sit the characters Python splits lines on.

        `decayed_latex_commands` reads the note with `str.splitlines()`, which
        breaks on U+0085, U+2028 and U+2029 where the app's `split("\\n")`
        does not. A replacement carrying one moves the detector's line
        boundaries and can push a decayed command into a skipped line.
        """
        for label, character in (
            ("line-separator", " "),
            ("paragraph-separator", " "),
            ("next-line", "\u0085"),
            ("c1-control", "\u0080"),
            ("zero-width-space", "​"),
            ("byte-order-mark", "﻿"),
        ):
            with self.subTest(case=label):
                note_path = self.write_note(f"Invisible-{label}.md")
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, replace=f"\\times{character}")]

                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault")

                self.assertIn("U+", str(raised.exception))
                self.assertEqual(adapter.calls, [])

    def test_replacement_that_is_not_the_exact_reconstruction_is_refused(self):
        """Close the masking vectors at the source, not at the read-back.

        A replacement must be its find string with the decay restored, and
        nothing else. Enumerating the characters that move a mask does not
        close this: backtick and table pipe were the first two, tilde fences,
        HTML comments and display-math delimiters are three more, and the next
        reader would have to guess whether the list is complete. Requiring the
        exact reconstruction has no list to be incomplete.

        This rule does not make the note unchangeable in every other respect,
        and an earlier version of this docstring wrongly claimed it did.
        Restoring `\\neq` deletes a line break, because that decay *is* a
        newline, so a repair can still merge two lines and move the masks that
        way. The read-back's occurrence counting is what covers that.
        """
        cases = {
            "adds-a-backtick": ("\times", "\\times`"),
            "adds-a-table-pipe": ("\times", "|\\times"),
            "adds-a-backtick-fence": ("\times", "\\times```"),
            "adds-a-tilde-fence": ("\times", "~~~\\times"),
            "opens-an-html-comment": ("\times", "\\times<!--"),
            "toggles-display-math": ("\times", "$$\\times"),
            "removes-a-backtick": ("`\times", "\\times"),
            "adds-plain-text": ("\times", "\\times and more"),
        }
        for label, (find, replace) in cases.items():
            with self.subTest(case=label):
                note_path = self.write_note(f"Masking-{label}.md")
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault")

                self.assertIn("decay restored", str(raised.exception))
                self.assertEqual(adapter.calls, [])

    def test_write_that_hides_one_occurrence_of_a_still_visible_command_is_refused(self):
        """The case the set-based concealment check structurally cannot see.

        Two `\\theta` occurrences, one visible and one already inside a code
        span. Adding a single backtick re-pairs every later backtick and flips
        which one is masked, so the command stays in `decayed_latex_commands`
        both before and after while a previously visible occurrence is hidden.
        """
        note = "# T\n\n$2\times7$ A \theta B `code` C \theta D\n"
        note_path = self.write_note("Flip.md", note)
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, replace="\\times`", expected_occurrences=1)]

        with self.assertRaises(RemediationError):
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertEqual(adapter.calls, [])
        self.assertEqual((self.root / note_path).read_bytes(), note.encode("utf-8"))

    def test_correct_repair_is_not_refused_over_bytes_the_detector_never_counted(self):
        """Decayed bytes the detector always ignored were never signal.

        `\\to` is a tab and one letter, `\\neq` a newline and two, so the raw
        sequences turn up in ordinary prose and code. The detector skips them
        by its masking and by the guard that the character after the suffix
        must not be a letter. A check that reads raw bytes instead sees
        corruption everywhere and refuses correct repairs — and because the
        note is recorded before the write, it halts the batch after modifying
        it, accusing the tool of hiding what it just fixed.
        """
        cases = {
            "tab-indented-line-starting-o": (
                "# Map\n\nThe map $a\to b$ is total.\n\n\toutput = f(x)\n",
                "\to b$",
                "\\to b$",
                "# Map\n\nThe map $a\\to b$ is total.\n\n\toutput = f(x)\n",
            ),
            "prose-line-starting-eq": (
                "# Bound\n\nThe value is $a\neq b$ here.\n\nequation three is tight.\n",
                "\neq b$",
                "\\neq b$",
                "# Bound\n\nThe value is $a\\neq b$ here.\n\nequation three is tight.\n",
            ),
            "already-masked-table-row": (
                "# Sym\n\nIn prose $2\times7$ holds.\n\n| $2\times3$ | product |\n",
                "In prose $2\times7$",
                "In prose $2\\times7$",
                "# Sym\n\nIn prose $2\\times7$ holds.\n\n| $2\times3$ | product |\n",
            ),
        }
        for label, (note, find, replace, expected) in cases.items():
            with self.subTest(case=label):
                note_path = self.write_note(f"Legit-{label}.md", note)
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

                self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])
                self.assertEqual((self.root / note_path).read_bytes(), expected.encode("utf-8"))

    def test_line_merging_repair_that_masks_a_survivor_is_refused(self):
        """`\\neq` is the one decay whose restoration deletes a line break.

        Every other command decays to a tab, so restoring it cannot change the
        note's line structure. Restoring `\\neq` merges the broken line into
        the line above, and if that line is tab-indented, the whole merged line
        leaves the detector's view — taking any decay still on it. Naming
        commands is not enough to see this: the operation here legitimately
        repairs one `\\times`, which must not license hiding a second one.

        A merge into a table row is no longer one of these, because the
        detector reads a row's `$...$` spans; the test below holds that line.
        """
        cases = {
            "merges-into-a-tab-indent": "# T\n\n\t$a\neq b$ and $2\times3$ then $2\times f$\n",
        }
        find = "\neq b$ and $2\times3$"
        replace = "\\neq b$ and $2\\times3$"
        for label, note in cases.items():
            with self.subTest(case=label):
                note_path = self.write_note(f"Merge-{label}.md", note)
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault")

                self.assertIn("\\times", str(raised.exception))
                # The survivor is still decayed on disk, which is the point.
                self.assertIn(b"\times f", (self.root / note_path).read_bytes())

    def test_line_merging_repair_into_a_table_row_leaves_the_survivor_visible(self):
        """The same merge into a table row is allowed, and must stay allowed.

        A real vault note holds `$\\tfrac14$` in table cells, so a row's math
        is scanned and a survivor there is reported rather than hidden. The
        write is therefore honest: it repairs what it claimed and conceals
        nothing. Re-broadening the row rule would turn this back into the
        concealment the test above refuses.
        """
        note = "# T\n\n| $a\neq b$ and $2\times3$ | $2\times f$ |\n"
        note_path = self.write_note("Merge-table-row.md", note)
        adapter = FakeObsidianApp(self.root)
        find = "\neq b$ and $2\times3$"
        replace = "\\neq b$ and $2\\times3$"
        repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

        self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])

        landed = (self.root / note_path).read_bytes()
        # The repair landed and the survivor is still on disk, still decayed.
        self.assertIn(b"$a\\neq b$ and $2\\times3$", landed)
        self.assertIn(b"\times f", landed)
        # And the detector still reports it, which is what makes this safe.
        self.assertEqual(
            decayed_latex_commands(landed.decode("utf-8")), ["\\times"]
        )

    def test_repairing_a_masked_match_cannot_excuse_hiding_a_visible_survivor(self):
        path = self.write_note("Hidden.md", "# T\n\n\t$2\times3$ and $a\neq b$ then $2\times f$\n")
        other = self.write_note("Next.md")
        adapter = FakeObsidianApp(self.root)
        entry = repair(
            path, find="2\times3$ and $a\neq", replace="2\\times3$ and $a\\neq", expected_occurrences=1
        )
        with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter):
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                self.assertEqual(remediate_notes.main(self.spec_args([entry, repair(other)])), 1)
        self.assertIn("concealed", stderr.getvalue())
        self.assertIn(f"dispatched_note={path}", stderr.getvalue())
        self.assertEqual(adapter.written, [path])

    def test_repair_that_reveals_existing_corruption_is_not_refused(self):
        """Revealing corruption already on disk must never halt a batch.

        A replacement carries no control character, so a write cannot put a
        decayed form into a note that did not hold one. Merging two lines can
        move an occurrence out of an inline-code span, which the audit then
        reports for the first time. That is the outcome this work wants, so
        asking about visibility alone reported the tool as the culprit.
        """
        note = "# T\n\n`code\neq b$` $2\times f$ `tail`\n"
        note_path = self.write_note("Reveal.md", note)
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, find="\neq b$", replace="\\neq b$", expected_occurrences=1)]

        self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])
        self.assertEqual(
            (self.root / note_path).read_bytes(),
            b"# T\n\n`code\\neq b$` $2\times f$ `tail`\n",
        )

    def test_a_trailing_decayed_form_is_credited_only_when_the_note_agrees(self):
        """The guard reads the note, not the end of the find string.

        A one-character slice past the end of `find` is `""`, which is not a
        letter, so a trailing decayed form used to be credited as repaired
        whether or not the detector had ever counted it — widening the set of
        commands a write is allowed to excuse.
        """
        note = "# T\n\nthe $a\tother thing\n"

        self.assertEqual(_commands_repaired_by(note, "$a\to", _visible_occurrences(note)), {})
        note = "# T\n\nthe $a\to b$\n"
        self.assertEqual(_commands_repaired_by(note, "$a\to", _visible_occurrences(note)), {"\\to": 1})

    def test_command_boundary_is_checked_in_the_note_before_dispatch(self):
        for note, find, replace, count in (
            ("# T\n\nequation three is tight.\n", "\neq", "\\neq", 1),
            ("# T\n\n$a\neq b$\nequation three is tight.\n", "\neq", "\\neq", 2),
            ("# T\n\n$a\toβ$\n", "$a\to", "$a\\to", 1),
        ):
            with self.subTest(note=note):
                path = self.write_note("Boundary.md", note)
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(path, find=find, replace=replace, expected_occurrences=count)]
                dispatched = []
                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault", on_written=dispatched.append)
                self.assertIn(path, str(raised.exception))
                self.assertEqual(dispatched, [])
                self.assertEqual([payload_of(call)["action"] for call in adapter.calls], ["read"])
                self.assertEqual((self.root / path).read_bytes(), note.encode())

    @unittest.skipUnless(shutil.which("node"), "Node executes the generated Obsidian code")
    def test_app_refuses_a_same_count_edit_between_validation_and_write(self):
        before = "The bound is $α\neq b$."
        path = self.write_note("Bound.md", before)
        edited = "See the following\nequation."
        entry = repair(path, find="\neq", replace="\\neq", expected_occurrences=1)
        for concurrent in (None, edited):
            with self.subTest(concurrent=concurrent):
                app = AppAdapter({path: before}, concurrent=concurrent, vaultRoot=str(self.root))
                adapter = ObsidianAdapter()
                with patch.object(adapter, "run", app.run):
                    if concurrent is None:
                        execute_repairs([entry], adapter, vault="test-vault")
                        self.assertEqual(app.files[path], "The bound is $α\\neq b$.")
                        self.assertEqual(app.writes, [path])
                    else:
                        with self.assertRaisesRegex(RemediationError, "changed after read"):
                            execute_repairs([entry], adapter, vault="test-vault")
                        self.assertEqual(app.files[path], edited)
                        self.assertEqual(app.writes, [])

    def test_transport_failure_is_reported_as_a_refusal_not_a_crash(self):
        """A real transport fault, rather than an application-level rejection."""
        note_path = self.write_note("Timeout.md")

        class TimingOutApp(FakeObsidianApp):
            def run(self, args: list[str]) -> CommandResult:
                if payload_of(args)["action"] == "replace":
                    return CommandResult(
                        ok=False,
                        stdout="",
                        stderr="Obsidian CLI command timed out after 30 seconds.",
                        returncode=124,
                    )
                return super().run(args)

        adapter = TimingOutApp(self.root)
        repairs = [repair(note_path)]
        dispatched: list[str] = []

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault", on_written=dispatched.append)

        self.assertIn("timed out", str(raised.exception))
        self.assertIn("inspect", str(raised.exception))
        self.assertEqual(dispatched, [note_path])

    def test_failed_reads_report_only_dispatched_notes(self):
        for after_write in (False, True):
            with self.subTest(after_write=after_write):
                path = self.write_note("Read.md")

                class FailingReadApp(FakeObsidianApp):
                    def run(self, args):
                        if payload_of(args)["action"] == "read" and bool(self.written) == after_write:
                            return CommandResult(ok=False, stdout="", stderr="read failed", returncode=1)
                        return super().run(args)

                adapter = FailingReadApp(self.root)
                with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter):
                    with contextlib.redirect_stderr(io.StringIO()) as stderr:
                        code = remediate_notes.main(self.spec_args([repair(path)]))
                self.assertEqual(code, 1)
                lines = stderr.getvalue().splitlines()
                self.assertIn("read failed", lines[0])
                if after_write:
                    self.assertEqual(lines[1:], [f"dispatched_note={path}", "dispatched_note_count=1"])
                else:
                    self.assertEqual(lines[1:], ["dispatched_note_count=0"])
                self.assertEqual(adapter.written, [path] if after_write else [])

    def test_cli_reports_written_notes_when_terminated_by_a_signal(self):
        """SIGTERM must reach the same account Ctrl-C already does.

        Python raises `KeyboardInterrupt` for SIGINT on its own; SIGTERM ends
        the process without raising, so a `kill`, a CI timeout or a supervisor
        stopping a long batch would otherwise lose the whole account.
        """
        note_path = self.write_note("Signalled.md")

        class SignallingApp(FakeObsidianApp):
            def run(self, args: list[str]) -> CommandResult:
                result = super().run(args)
                if payload_of(args)["action"] == "replace":
                    os.kill(os.getpid(), signal.SIGTERM)
                return result

        adapter = SignallingApp(self.root)

        with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter):
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(KeyboardInterrupt):
                    remediate_notes.main(self.spec_args([repair(note_path)]))

        self.assertEqual(stderr.getvalue().splitlines(), [f"dispatched_note={note_path}", "dispatched_note_count=1"])
        self.assertEqual(adapter.written, [note_path])

    def test_cli_success_survives_a_closed_stdout(self):
        """The work is already persisted; a broken pipe must not report failure."""
        note_path = self.write_note("Piped.md")
        adapter = FakeObsidianApp(self.root)

        class BrokenStdout(io.StringIO):
            def write(self, *args, **kwargs):
                raise BrokenPipeError(32, "Broken pipe")

        with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter):
            with contextlib.redirect_stdout(BrokenStdout()), contextlib.redirect_stderr(io.StringIO()) as stderr:
                return_code = remediate_notes.main(self.spec_args([repair(note_path)]))

        self.assertEqual(stderr.getvalue().splitlines(), ["operation_count=1", "dispatched_note_count=1"])
        self.assertEqual(return_code, 0)
        self.assertEqual((self.root / note_path).read_bytes(), CLEAN_NOTE.encode("utf-8"))

    def test_cli_success_survives_a_buffered_pipe_with_no_reader(self):
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as broken_stdout:
            result = subprocess.run(
                [
                    sys.executable, "-m", "shared.scripts.remediate_notes",
                    *self.spec_args([]), "--obsidian-binary", "unused",
                ],
                cwd=REPO_ROOT,
                env=dict(os.environ, PYTHONUNBUFFERED=""),
                stdout=broken_stdout,
                stderr=subprocess.PIPE,
                text=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.splitlines(), ["operation_count=0", "dispatched_note_count=0"])

    def test_newline_borne_repair_runs_through_the_real_transport(self):
        """The form whose restoration changes line structure, end to end.

        Every other read-back test uses a tab-decayed command, so this shape
        never reached `assert_repair_landed` before.
        """
        note = "# B\n\nThe value is $a\neq b$ here.\n\nA later $2\times7$ stays.\n"
        note_path = self.write_note("Newline.md", note)
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, find="\neq b$", replace="\\neq b$", expected_occurrences=1)]

        self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])
        self.assertEqual(
            (self.root / note_path).read_bytes(),
            b"# B\n\nThe value is $a\\neq b$ here.\n\nA later $2\times7$ stays.\n",
        )

    def test_find_window_holding_an_already_intact_command_is_accepted(self):
        """The rule must be forward, not reverse.

        Re-decaying the replacement and comparing to the find string refuses a
        window that happens to contain a command which was never corrupted,
        because re-decaying rewrites that intact command too.
        """
        note = "# T\n\nboth $2\times3$ and $2\\times4$ here\n"
        note_path = self.write_note("Intact.md", note)
        adapter = FakeObsidianApp(self.root)
        repairs = [
            repair(
                note_path,
                find="$2\times3$ and $2\\times4$",
                replace="$2\\times3$ and $2\\times4$",
                expected_occurrences=1,
            )
        ]

        self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])
        self.assertEqual(
            (self.root / note_path).read_bytes(),
            b"# T\n\nboth $2\\times3$ and $2\\times4$ here\n",
        )

    def test_write_that_conceals_another_decayed_command_is_refused(self):
        """The mirror of the `introduced` check, and the one it cannot see.

        A set difference only catches commands added. These replacements
        contain no control character and change exactly the bytes the spec
        asked for, yet each one hides a second decayed command from the audit
        by closing an inline-code span or starting a table row. Corruption the
        detector can no longer see is worse than corruption it reports.
        """
        cases = {
            "closes-a-code-span": (
                "# T\n\nvalue $2\times7$ and $x\theta y` end\n",
                "\times",
                "\\times`",
                True,
            ),
            # A `|` prefix no longer hides anything: the detector reads the
            # `$...$` spans of a table row, so the surviving `\theta` stays
            # reportable. Pre-flight still refuses this write on the
            # reconstruction rule, which is the gate that actually owns it.
            "starts-a-table-row": (
                "# T\n\nvalue $2\times7$ and $x\theta y$\n",
                "value $2\times",
                "|value $2\\times",
                False,
            ),
        }
        for label, (note, find, replace, conceals) in cases.items():
            with self.subTest(case=label):
                note_path = self.write_note(f"Conceal-{label}.md", note)
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

                # The reconstruction rule stops both of these in pre-flight,
                # so no write is attempted at all.
                with self.assertRaises(RemediationError) as raised:
                    execute_repairs(repairs, adapter, vault="test-vault")
                self.assertIn("decay restored", str(raised.exception))
                self.assertEqual(adapter.calls, [])

                # The read-back stays as the backstop, for a concealment the
                # static rule does not anticipate.
                operation = {"note_path": note_path, "find": find, "replace": replace}
                if conceals:
                    with self.assertRaises(RemediationError) as raised:
                        assert_repair_landed(operation, note, note.replace(find, replace))
                    self.assertIn("concealed", str(raised.exception))
                    self.assertIn("\\theta", str(raised.exception))
                else:
                    assert_repair_landed(operation, note, note.replace(find, replace))

    def test_find_without_a_control_character_is_refused_before_any_write(self):
        """This execute path is for control-character repairs only, by design.

        The refusal also moves earlier than the count gate would put it. A
        `find` that matches nothing is otherwise caught only after the note
        has been read, so requiring the corruption up front means an operation
        that is not this repair never reaches the adapter at all.
        """
        note_path = self.write_note("PlainEdit.md", "# T\n\nPOTATO here\n")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(note_path, find="POTATO", replace="CARROT", expected_occurrences=1)]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn("control character", str(raised.exception))
        self.assertEqual(adapter.calls, [])
        self.assertEqual((self.root / note_path).read_bytes(), b"# T\n\nPOTATO here\n")

    def test_both_decay_shapes_pass_the_replacement_rule(self):
        for label, find, replace in (
            ("tab-borne", "\times", "\\times"),
            ("newline-borne", "\neq b$", "\\neq b$"),
        ):
            with self.subTest(case=label):
                note_path = self.write_note(f"Contract-{label}.md", f"# T\n\n$a{find}$\n")
                adapter = FakeObsidianApp(self.root)
                repairs = [repair(note_path, find=find, replace=replace, expected_occurrences=1)]

                self.assertEqual(execute_repairs(repairs, adapter, vault="test-vault"), [note_path])
                self.assertEqual(
                    (self.root / note_path).read_bytes(),
                    f"# T\n\n$a{replace}$\n".encode("utf-8"),
                )

    def test_read_back_hazards_are_checked_even_when_the_transport_obeyed_the_spec(self):
        """The backstop behind the pre-flight refusals above.

        Equality with `before.replace(find, replace)` only proves the transport
        did what the spec said, so it cannot be the first question asked. These
        operations never reach a write in practice; the check stands for spec
        bugs not yet imagined.
        """
        note = "# T\n\nvalue $2\times7$\n"
        for replace, expected in (
            ("\times", "still present"),
            ("\\times \theta", "introduced decayed command"),
        ):
            with self.subTest(replace=replace):
                operation = repair("Atomic Notes/T.md", replace=replace, expected_occurrences=1)
                after = note.replace(operation["find"], operation["replace"])

                with self.assertRaises(RemediationError) as raised:
                    assert_repair_landed(operation, note, after)

                self.assertIn(expected, str(raised.exception))

    def test_two_commands_in_one_note_take_one_operation_each(self):
        note_path = self.write_note("Both.md", "# T\n\n$2\times7$ and $a\neq b$\n")
        adapter = FakeObsidianApp(self.root)
        repairs = [
            repair(note_path, expected_occurrences=1),
            repair(
                note_path,
                find="\neq b",
                replace="\\neq b",
                expected_occurrences=1,
            ),
        ]

        written = execute_repairs(repairs, adapter, vault="test-vault")

        # The first repair leaves the second command still decayed, which must
        # not read as a failed write, and the note is named once.
        self.assertEqual(written, [note_path])
        self.assertEqual(
            (self.root / note_path).read_bytes(),
            b"# T\n\n$2\\times7$ and $a\\neq b$\n",
        )

    def test_a_wrapped_read_is_decoded_whole_rather_than_truncated(self):
        """Base64 wrapped at a multiple of four is still valid base64.

        Decoding only the final line would hand back a short note that every
        later gate would then compare against, so the whole output is joined.
        """
        long_note = "# Long\n\n" + ("filler line\n" * 40) + "value $2\times7$\n"
        note_path = self.write_note("Wrapped.md", long_note)

        class WrappingApp(FakeObsidianApp):
            def run(self, args: list[str]) -> CommandResult:
                result = super().run(args)
                if payload_of(args)["action"] != "read":
                    return result
                token = result.stdout.strip().removeprefix("=>").strip().strip('"')
                wrapped = "\n".join(token[i:i + 76] for i in range(0, len(token), 76))
                return CommandResult(ok=True, stdout=f"=> {wrapped}\n", stderr="", returncode=0)

        adapter = WrappingApp(self.root)
        self.assertEqual(adapter.read_note(note_path, vault="test-vault"), long_note)

        repairs = [repair(note_path, expected_occurrences=1)]
        execute_repairs(repairs, adapter, vault="test-vault")

        self.assertEqual(
            (self.root / note_path).read_bytes(),
            long_note.replace("\times", "\\times").encode("utf-8"),
        )

    def test_a_write_interrupted_after_it_landed_is_still_reported(self):
        first = self.write_note("Committed.md")
        second = self.write_note("Never.md")

        class CrashAfterWriting(FakeObsidianApp):
            def run(self, args: list[str]) -> CommandResult:
                result = super().run(args)
                if payload_of(args)["action"] == "replace":
                    raise KeyboardInterrupt
                return result

        adapter = CrashAfterWriting(self.root)
        repairs = [repair(first), repair(second)]
        written: list[str] = []

        with self.assertRaises(KeyboardInterrupt):
            execute_repairs(repairs, adapter, vault="test-vault", on_written=written.append)

        # The note was mutated, so the rollback account must name it.
        self.assertEqual(adapter.written, [first])
        self.assertEqual(written, [first])

    def test_write_that_rewrites_the_whole_note_is_refused(self):
        note_path = self.write_note("Truncated.md")
        adapter = FakeObsidianApp(self.root, sabotage=lambda path, updated: "")
        repairs = [repair(note_path)]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn(note_path, str(raised.exception))
        self.assertIn("more than the matched string", str(raised.exception))

    def test_write_that_drops_the_match_instead_of_replacing_it_is_refused(self):
        note_path = self.write_note("Dropped.md")
        adapter = FakeObsidianApp(
            self.root,
            sabotage=lambda path, updated: updated.replace("\\times", ""),
        )
        repairs = [repair(note_path)]

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault")

        self.assertIn(note_path, str(raised.exception))

    def test_a_landed_write_is_reported_even_when_its_verification_fails(self):
        note_path = self.write_note("Unverified.md")
        adapter = FakeObsidianApp(self.root, sabotage=lambda path, updated: "")
        repairs = [repair(note_path)]
        written: list[str] = []

        with self.assertRaises(RemediationError):
            execute_repairs(repairs, adapter, vault="test-vault", on_written=written.append)

        # The vault changed, so the account of what changed must say so.
        self.assertEqual(written, [note_path])
        self.assertEqual(adapter.written, written)

    def test_cli_reports_written_notes_when_the_batch_is_interrupted(self):
        first = self.write_note("Before.md")
        second = self.write_note("After.md")

        class InterruptingApp(FakeObsidianApp):
            def run(self, args: list[str]) -> CommandResult:
                if payload_of(args)["path"] == second:
                    raise KeyboardInterrupt
                return super().run(args)

        adapter = InterruptingApp(self.root)

        with patch.object(remediate_notes, "ObsidianAdapter", return_value=adapter):
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(KeyboardInterrupt):
                    remediate_notes.main(self.spec_args([repair(first), repair(second)]))

        self.assertEqual(stderr.getvalue().splitlines(), [f"dispatched_note={first}", "dispatched_note_count=1"])
        self.assertEqual(adapter.written, [first])

    def test_write_that_corrupts_another_command_halts_the_batch(self):
        first = self.write_note("Collateral.md", "# Ratio\n\n$2\times7$ and $\\text{x}$.\n")
        second = self.write_note("Later.md")

        def sabotage(path: str, updated: str) -> str:
            # What a whole-note `content=` rewrite would do to the note's
            # other commands while repairing the asserted one.
            return updated.replace("\\text", "\text")

        adapter = FakeObsidianApp(self.root, sabotage=sabotage)
        repairs = [repair(first, expected_occurrences=1), repair(second)]
        written: list[str] = []

        with self.assertRaises(RemediationError) as raised:
            execute_repairs(repairs, adapter, vault="test-vault", on_written=written.append)

        self.assertIn(first, str(raised.exception))
        self.assertIn("\\text", str(raised.exception))
        self.assertEqual(written, [first])
        self.assertEqual((self.root / second).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))

    def test_eval_argument_survives_a_real_process_boundary(self):
        """Prove the encoding, not the fake: run the real adapter over execve.

        `FakeObsidianApp` replaces `run`, so it cannot show what a real process
        receives. This sends the production argument through a real subprocess
        and reads back the bytes that arrived.
        """
        landed = self.root / "argv.bin"
        eval_code = build_replace_in_note_code(
            "Atomic Notes/A.md",
            find="\times",
            replace="\\times",
            expected_occurrences=2,
            expected_text=CORRUPTED_NOTE,
        )
        code = ObsidianAdapter(binary=sys.executable).run(
            [
                "-c",
                "import sys, pathlib; pathlib.Path(sys.argv[1]).write_bytes(sys.argv[2].encode())",
                str(landed),
                "code=" + eval_code,
            ]
        )

        self.assertTrue(code.ok, code.stderr)
        arrived = landed.read_bytes()
        self.assertNotIn(b"\\", arrived)
        self.assertNotIn(b"\t", arrived)
        payload = json.loads(
            base64.b64decode(ATOB_PATTERN.search(arrived.decode("ascii")).group(1)).decode("utf-8")
        )
        self.assertEqual(payload["replace"], "\\times")
        self.assertEqual(payload["find"], "\times")
        self.assertNotIn(CORRUPTED_NOTE, payload.values())

    def test_newline_borne_repair_rejoins_the_split_math(self):
        note_path = self.write_note("Bound.md", "# Bound\n\nThe value is $a\neq b$.\n")
        adapter = FakeObsidianApp(self.root)
        repairs = [
            repair(
                note_path,
                find="\neq b$",
                replace="\\neq b$",
                expected_occurrences=1,
            )
        ]

        execute_repairs(repairs, adapter, vault="test-vault")

        self.assertEqual(
            (self.root / note_path).read_bytes(),
            b"# Bound\n\nThe value is $a\\neq b$.\n",
        )
        # A find string containing a real newline still travels as one argument.
        write_call = [call for call in adapter.calls if payload_of(call)["action"] == "replace"][0]
        self.assertNotIn("\n", "".join(write_call))

    def test_count_mismatch_mid_batch_keeps_completed_writes(self):
        first = self.write_note("Ahead.md")
        second = self.write_note("Stale.md", "# Ratio\n\nThe product is $2\times7$.\n")
        third = self.write_note("Behind.md")
        adapter = FakeObsidianApp(self.root)
        repairs = [repair(first), repair(second), repair(third)]
        written: list[str] = []

        with self.assertRaises(RemediationError):
            execute_repairs(repairs, adapter, vault="test-vault", on_written=written.append)

        self.assertEqual(written, [first])
        self.assertEqual((self.root / first).read_bytes(), CLEAN_NOTE.encode("utf-8"))
        self.assertEqual((self.root / third).read_bytes(), CORRUPTED_NOTE.encode("utf-8"))


if __name__ == "__main__":
    unittest.main()
