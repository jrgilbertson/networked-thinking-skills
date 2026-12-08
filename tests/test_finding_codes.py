from pathlib import Path
import unittest

from shared.scripts.finding_codes import FINDING_MESSAGES


ROOT = Path(__file__).resolve().parents[1]


class FindingCodeContractTest(unittest.TestCase):
    def test_title_body_mismatch_covers_both_naming_pairs(self):
        message = FINDING_MESSAGES["title_body_mismatch"]

        self.assertIn("timestamp-stripped filename", message)
        self.assertIn("applicable Definition source", message)
        self.assertIn("exactly match", message)
        self.assertIn("YAML title and H1", message)
        self.assertIn("short concept name", message)
        self.assertIn("approved rename flow", message)
        self.assertIn("when that pair differs", message)
        self.assertIn("concept if it differs from the Definition", message)

    def test_dae_sentence_case_mentions_visible_letter_and_wikilink_alias(self):
        message = FINDING_MESSAGES["dae_sentence_case"]

        self.assertIn("Capitalize the first visible letter", message)
        self.assertIn("wikilink alias", message)
        self.assertIn("inline math", message)
        self.assertIn("Definition, Analogy, or Example", message)
        self.assertIn("mixed-case", message)
        self.assertIn("inline code", message)

    def test_decayed_latex_command_message_is_generic(self):
        message = FINDING_MESSAGES["decayed_latex_command"]

        self.assertIn("control character", message)
        self.assertIn("LaTeX command", message)
        self.assertNotIn(r"\times", message)

    def test_model_prompt_explains_canonical_filename_alignment(self):
        prompt = " ".join(
            (ROOT / "shared/references/model-judgment-prompt.md")
            .read_text(encoding="utf-8")
            .split()
        )

        self.assertIn("canonical Networked Thinking filename rule", prompt)
        self.assertIn("exactly match the reader-visible", prompt)
        self.assertIn(
            "All other visible words, capitalization, punctuation, and word order must match",
            prompt,
        )
        self.assertIn("title_body_mismatch", prompt)
        self.assertIn("first visible DAE sentence after the H1", prompt)
        self.assertIn("first Definition sentence in `Back:`", prompt)
        self.assertIn("rendered cloze-bearing Definition sentence", prompt)
        self.assertIn(
            "wikilink brackets and targets (rendering `[[Target|alias]]` to `alias`)",
            prompt,
        )
        self.assertIn("Anki cloze syntax", prompt)
        self.assertIn("model judgment evaluates the canonical contract", prompt)
        self.assertNotIn("provided vault context", prompt)
        self.assertNotIn("proposition-style", prompt)


if __name__ == "__main__":
    unittest.main()
