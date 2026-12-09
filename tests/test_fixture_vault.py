import contextlib
import io
from pathlib import Path
import re
import tempfile
import unittest

from shared.scripts.audit_inventory import inventory_vault
from shared.scripts.make_fixture_vault import create_fixture_vault, main


REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKED_IN_VAULT = REPO_ROOT / "tests" / "fixtures" / "tiny-vault"

TAB_DECAYED_NOTE = "Atomic Notes/202601010111 Tab decayed equation note.md"
NEWLINE_DECAYED_NOTE = "Atomic Notes/202601010112 Newline decayed equation note.md"
QUOTED_CONTROL_CHARACTER_NOTE = (
    "Atomic Notes/202601010113 A tab inside a fenced code block or a table cell is "
    "quoted data rather than a command that decayed into it.md"
)
CLEAN_FIXTURE_NOTES = (
    "Atomic Notes/202601010101 A clean atomic note explains one durable idea in plain language "
    "and keeps the claim small enough to test against examples.md",
    "Atomic Notes/202601010107 Optional Anki cards can reinforce an atomic note when the prompt "
    "tests the central claim instead of repeating the heading.md",
    "Atomic Notes/202601010110 A source-backed atomic note keeps one durable idea in DAE form "
    "and adds optional trailing sections for connections and provenance.md",
    QUOTED_CONTROL_CHARACTER_NOTE,
)


def relative_markdown_files(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.md"))
    }


class FixtureVaultTest(unittest.TestCase):
    def test_fixture_contains_expected_folders_and_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = create_fixture_vault(Path(tmp) / "tiny-vault")
            self.assertTrue((root / "Atomic Notes").is_dir())
            self.assertTrue((root / "Structure Notes").is_dir())
            notes = sorted((root / "Atomic Notes").glob("*.md"))
            self.assertGreaterEqual(len(notes), 9)
            names = {note.name for note in notes}
            self.assertIn(
                "202601010101 A clean atomic note explains one durable idea in plain language "
                "and keeps the claim small enough to test against examples.md",
                names,
            )
            self.assertIn("202601010103 Multi note bundle.md", names)
            self.assertIn(
                "202601010110 A source-backed atomic note keeps one durable idea in DAE form "
                "and adds optional trailing sections for connections and provenance.md",
                names,
            )

    def test_main_accepts_target_and_prints_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "tiny-vault"
            stdout = io.StringIO()

            with contextlib.redirect_stdout(stdout):
                return_code = main(target)

            self.assertEqual(return_code, 0)
            self.assertIn(str(target), stdout.getvalue())
            self.assertTrue((target / "Atomic Notes").is_dir())

    def test_checked_in_vault_matches_the_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            generated = create_fixture_vault(Path(tmp) / "tiny-vault")

            self.assertEqual(
                relative_markdown_files(CHECKED_IN_VAULT),
                relative_markdown_files(generated),
            )

    def test_inventory_reports_decayed_commands_only_where_they_stand_unquoted(self):
        rows = {row["note_path"]: row for row in inventory_vault(CHECKED_IN_VAULT, run_id="fixture-check")}

        tab_check = next(
            check for check in rows[TAB_DECAYED_NOTE]["integrity_checks"] if check["code"] == "literal_corruption"
        )
        newline_check = next(
            check for check in rows[NEWLINE_DECAYED_NOTE]["integrity_checks"] if check["code"] == "literal_corruption"
        )
        quoted_check = next(
            check
            for check in rows[QUOTED_CONTROL_CHARACTER_NOTE]["integrity_checks"]
            if check["code"] == "literal_corruption"
        )

        self.assertEqual(tab_check["status"], "failed")
        self.assertIn(r"\times", tab_check["message"])
        self.assertEqual(newline_check["status"], "failed")
        self.assertIn(r"\neq", newline_check["message"])
        self.assertEqual(quoted_check["status"], "passed")

    def test_clean_fixture_filenames_match_definition_first_sentences(self):
        for rel_path in CLEAN_FIXTURE_NOTES:
            note_path = CHECKED_IN_VAULT / rel_path
            body = note_path.read_text(encoding="utf-8").split("---", 2)[2].strip()
            definition = body.partition("\n")[2].strip().split("\n\n", 1)[0]
            definition_sentence = " ".join(definition.splitlines())
            rendered_sentence = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", definition_sentence)
            rendered_sentence = re.sub(r"\[\[([^\]]+)\]\]", r"\1", rendered_sentence).removesuffix(".")
            filename_text = note_path.stem[13:]

            with self.subTest(note_path=rel_path):
                self.assertEqual(filename_text, rendered_sentence)

    def test_fixture_vault_uses_appendix_and_prose_first_inline_linking(self):
        for rel_path, text in relative_markdown_files(CHECKED_IN_VAULT).items():
            with self.subTest(path=rel_path):
                self.assertNotIn("Reference:", text)

        clean_note = (
            CHECKED_IN_VAULT
            / "Atomic Notes"
            / "202601010101 A clean atomic note explains one durable idea in plain language "
            "and keeps the claim small enough to test against examples.md"
        ).read_text(encoding="utf-8")
        self.assertNotIn("Appendix:", clean_note)
        self.assertIn("|examples]]", clean_note)

        appendix_note = (
            CHECKED_IN_VAULT
            / "Atomic Notes"
            / "202601010110 A source-backed atomic note keeps one durable idea in DAE form "
            "and adds optional trailing sections for connections and provenance.md"
        ).read_text(encoding="utf-8")
        self.assertIn("\nAppendix:\n", appendix_note)
        self.assertIn("\n    - ", appendix_note)
        self.assertIn("\n$$\n", appendix_note)
        self.assertIn(" — ", appendix_note)
        self.assertNotIn("\t-", appendix_note)


if __name__ == "__main__":
    unittest.main()
