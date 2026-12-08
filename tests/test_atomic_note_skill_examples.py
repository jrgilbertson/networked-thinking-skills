import json
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "tests/fixtures/atomic-note-skill"
NAMING_FIXTURE_PATH = FIXTURE_DIR / "filename-definition-alignment.json"
RECALL_FIXTURE_PATH = FIXTURE_DIR / "recall-friendly-structure-note.json"
STRUCTURE_LINK_FIXTURE_PATH = FIXTURE_DIR / "structure-note-link.json"
APPENDIX_LINKING_FIXTURE_PATH = FIXTURE_DIR / "appendix-and-inline-linking.json"


def normalized_text(path):
    return " ".join(path.read_text(encoding="utf-8").split())


def filename_definition_text(path):
    return re.sub(r"^\d{12} ", "", Path(path).stem)


def rendered_definition_filename_text(sentence):
    text = re.sub(r"\{\{c\d+::(.*?)(?:::[^{}]*)?\}\}", r"\1", sentence)
    text = re.sub(r"\[\[[^|\]]+\|([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"~~([^~\n]+)~~", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"(?<!_)_([^_\n]+)_(?!_)", r"\1", text)
    text = re.sub(r"\*\*|__|`", "", text)
    return text.removesuffix(".")


class AtomicNoteSkillContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(NAMING_FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.recall_fixture = json.loads(RECALL_FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.structure_link_fixture = json.loads(
            STRUCTURE_LINK_FIXTURE_PATH.read_text(encoding="utf-8")
        )
        cls.appendix_linking_fixture = json.loads(
            APPENDIX_LINKING_FIXTURE_PATH.read_text(encoding="utf-8")
        )

    def test_guidance_supports_recall_friendly_structure_notes(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")
        rubric = normalized_text(ROOT / "shared/references/audit-rubric.md")

        for text in (doctrine, skill):
            self.assertIn("conceptual navigation", text)
            self.assertIn("factual recall", text)
            self.assertIn("trivia", text)
            self.assertIn("learner", text)
            self.assertIn("not itself a DAE atomic note", text)

        self.assertIn("explicitly wants to practice factual recall or trivia", rubric)
        self.assertNotIn("rather than only as literary trivia", doctrine)
        self.assertNotIn("rather than only as literary trivia", skill)

    def test_fake_mythology_structure_example_preserves_recall_goal_and_quality_bar(self):
        expected = self.recall_fixture["expected"]
        request = self.recall_fixture["request"]
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")

        self.assertIn("Create a DAE atomic note", request)
        self.assertIn("then update a broad Mythology structure note", request)
        self.assertEqual(expected["structure_note"], "Structure Notes/Mythology.md")
        self.assertEqual(
            set(expected["supported_purposes"]),
            {"conceptual_navigation", "factual_recall", "trivia_review"},
        )
        self.assertTrue(expected["preserve_broad_topic_scope"])
        self.assertTrue(expected["children_remain_dae_atomic_notes"])
        self.assertTrue(expected["source_factual_claims_when_appropriate"])
        self.assertEqual(expected["quality_penalty_for_recall_orientation"], "none")

        if expected["preserve_broad_topic_scope"]:
            self.assertIn("navigation hub", doctrine)
            self.assertIn("narrowing or splitting the hub", skill)
        if expected["children_remain_dae_atomic_notes"]:
            self.assertIn("one concept in DAE form", doctrine)
            self.assertIn("apply the one-concept and DAE rules", skill)
        if expected["source_factual_claims_when_appropriate"]:
            self.assertIn("sources factual claims when appropriate", doctrine)
        self.assertEqual(expected["anki_decision"], "learner_goal_and_yagni_check")
        self.assertIn("Anki remains optional and learner-specific", doctrine)
        self.assertIn("learner-specific Anki-YAGNI check", skill)
        if expected["quality_penalty_for_recall_orientation"] == "none":
            self.assertIn("Recall or trivia orientation is not by itself a quality defect", doctrine)

    def test_production_instructions_define_the_two_matching_pairs(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/references/doctrine.md")

        for text in (doctrine, skill):
            self.assertIn("reader-visible wording", text)
            self.assertIn("applicable Definition source", text)
            self.assertIn(
                "All other visible words, capitalization, punctuation, and word order must match",
                text,
            )
            self.assertIn("Markdown wrappers", text)
            self.assertIn("Anki cloze syntax", text)
            self.assertIn("YAML `title`", text)
            self.assertIn("H1", text)
            self.assertIn("short concept name", text)
            self.assertNotIn("proposition-style", text)

    def test_guidance_puts_primary_formulas_in_definition_with_variable_labels(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")

        self.assertIn("formula completes the concept", doctrine)
        self.assertIn("Definition cannot stand alone at review without one", doctrine)
        self.assertIn("Label each variable the formula uses", doctrine)
        self.assertIn('"where …" clause', doctrine)
        self.assertIn("same Definition paragraph", doctrine)
        self.assertIn("prose-first", doctrine)
        self.assertIn("Obsidian-only", doctrine)
        self.assertIn("keep the primary formula in Definition", doctrine)
        self.assertIn("long displays", doctrine)
        self.assertIn("without restating the full where-clause", doctrine)
        self.assertIn("put the primary formula and labels on `Back:`", doctrine)
        self.assertIn("would reveal the deletion", doctrine)
        self.assertNotIn(
            "formulas, lookup tables, commands) worth preserving but not worth testing",
            doctrine,
        )

        self.assertIn("formula completes the definition", skill)
        self.assertIn("variable labels", skill)
        self.assertIn("prose-first sentence", skill)
        self.assertIn("Doctrine owns", skill)
        self.assertIn("Read the doctrine's **Anki** section", skill)

        self.assertIn("retrieval question", doctrine)
        self.assertIn("central claim", doctrine)
        self.assertIn("they are not the Front prompt", doctrine)
        installed_doctrine = normalized_text(ROOT / "skills/atomic-note/references/doctrine.md")
        self.assertIn("retrieval question", installed_doctrine)
        self.assertIn("central claim", installed_doctrine)
        self.assertIn("they are not the Front prompt", installed_doctrine)
        self.assertIn("put the primary formula and labels on `Back:`", installed_doctrine)

    def test_rendered_definition_filename_text_removes_markdown_wrappers(self):
        cases = (
            ("[Visible words](https://example.com).", "Visible words"),
            ("*Visible words*.", "Visible words"),
            ("_Visible words_.", "Visible words"),
            ("~~Visible words~~.", "Visible words"),
        )

        for sentence, expected in cases:
            with self.subTest(sentence=sentence):
                self.assertEqual(rendered_definition_filename_text(sentence), expected)

    def test_authoring_guidance_has_note_type_alignment_table(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")
        installed_doctrine = normalized_text(ROOT / "skills/atomic-note/references/doctrine.md")

        self.assertIn("`references/doctrine.md`: read before drafting", skill)
        self.assertIn("Follow the doctrine's **Naming Alignment** section", skill)

        expected_rows = (
            "| Plain-prose DAE, with or without Anki | First visible DAE sentence after the H1 | "
            "Exact reader-visible wording without the final period |",
            "| Legacy headed DAE, with or without Anki | First sentence under `## Definition` | "
            "Exact reader-visible wording without the final period |",
            "| Anki `Basic` with DAE stored only in `Back:` | First Definition sentence in `Back:` | "
            "Exact reader-visible wording without the final period |",
            "| Anki `Cloze` with DAE stored only in the card body | Rendered cloze-bearing Definition sentence | "
            "Exact reader-visible wording without the final period |",
        )
        for text_name, text in (("doctrine", doctrine), ("installed_doctrine", installed_doctrine)):
            for row in expected_rows:
                with self.subTest(text=text_name, row=row):
                    self.assertIn(row, text)

    def test_guidance_treats_nonstandard_vaults_as_a_compatibility_exception(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")
        installed_doctrine = normalized_text(ROOT / "skills/atomic-note/references/doctrine.md")

        self.assertIn("doctrine's compatibility exception", skill)

        for text in (doctrine, installed_doctrine):
            self.assertIn("pre-existing user vault", text)
            self.assertIn("compatibility exception", text)
            self.assertIn("learner or governing template explicitly declares", text)
            self.assertIn("Do not describe it as another Networked Thinking naming style", text)

    def test_synthetic_cases_cover_aligned_and_misaligned_definition_sources(self):
        cases = self.fixture["alignment_cases"]
        self.assertGreaterEqual(
            {case["note_shape"] for case in cases},
            {
                "Anki Basic with DAE only in Back",
                "Anki Cloze with DAE only in card body",
                "Plain-prose DAE",
            },
        )
        self.assertIn(True, [case["expected_aligned"] for case in cases])
        self.assertIn(False, [case["expected_aligned"] for case in cases])

        for case in cases:
            with self.subTest(note_shape=case["note_shape"]):
                aligned = (
                    filename_definition_text(case["path"]),
                    rendered_definition_filename_text(case["definition_sentence"]),
                )
                self.assertEqual(aligned[0] == aligned[1], case["expected_aligned"])
                self.assertEqual(
                    case["expected_finding"],
                    None if case["expected_aligned"] else "title_body_mismatch",
                )
                self.assertTrue(case["display_title"])

    def test_optional_anki_fixture_uses_visible_dae_definition_for_its_filename(self):
        note = next(
            (ROOT / "tests/fixtures/tiny-vault/Atomic Notes").glob(
                "202601010107 *.md"
            )
        )
        body = note.read_text(encoding="utf-8")
        definition = re.search(r"# Optional Anki note\n\n(.+?\.)", body, re.DOTALL)

        self.assertIsNotNone(definition)
        visible_sentence = " ".join(definition.group(1).split())
        self.assertEqual(
            filename_definition_text(note),
            rendered_definition_filename_text(visible_sentence),
        )

    def test_compatibility_exception_is_interactive_only(self):
        exception = self.fixture["compatibility_exception"]

        self.assertEqual(exception["declaration_source"], "learner_or_governing_template")
        self.assertEqual(exception["scope"], "interactive_authoring_and_remediation")
        self.assertEqual(exception["audit_without_vault_context"], "evaluate_canonical_contract")

    def test_remediation_requires_cli_rename_and_link_verification(self):
        remediation = normalized_text(ROOT / "shared/references/remediation-context.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")

        self.assertIn("Automatically update internal links", remediation)
        self.assertIn("official CLI `rename` or `move`", remediation)
        self.assertIn("Never rename an atomic-note file through the raw filesystem", remediation)
        self.assertIn("same representative links or backlinks", remediation)
        self.assertIn("If rename approval is denied", remediation)
        self.assertIn("valid as one filename component", remediation)
        self.assertIn("do not silently strip or substitute characters", remediation)
        self.assertIn("preview the content change and filename change together", remediation)
        self.assertIn("existing filename/Definition mismatch", remediation)
        self.assertIn("even when the Definition's first sentence is unchanged", remediation)
        self.assertIn("approval is required before either change is applied", remediation)
        self.assertIn("If it is disabled, stop before mutation", remediation)
        self.assertIn("explicitly confirm its state", remediation)
        self.assertIn("the same representative links or backlinks", remediation)
        self.assertIn("use a content-only flow", remediation)
        self.assertIn("obtain explicit approval", remediation)
        self.assertIn("Obsidian app-context modify operation", remediation)
        self.assertIn("Do not require a rename or rename approval", remediation)
        self.assertIn("only when that pair would differ", remediation)
        self.assertIn("existing filename/Definition mismatch", skill)
        self.assertIn("do not write a proposed Definition change that would introduce filename drift", skill)
        self.assertIn("leave the unchanged Definition and stale filename in place", skill)
        self.assertIn("report an unchanged pre-existing mismatch", skill)

    def test_structure_note_guidance_requires_full_unaliased_entries(self):
        remediation = normalized_text(ROOT / "shared/references/remediation-context.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")

        for text in (remediation, skill):
            self.assertIn("Structure Note entries", text)
            self.assertIn("`[[full note filename]]`", text)
            self.assertIn("`[[full note filename|display alias]]`", text)
            self.assertIn("explicitly requests an alias", text)
            self.assertIn("ordinary prose", text)

    def test_parent_link_fixture_adds_full_unaliased_filename(self):
        fixture = self.structure_link_fixture
        full_note_filename = Path(fixture["note_path"]).stem
        expected_entry = f"- [[{full_note_filename}]]"

        self.assertFalse(fixture["explicit_alias_requested"])
        self.assertEqual(fixture["expected_inserted_entry"], expected_entry)
        self.assertNotIn("|", fixture["expected_inserted_entry"])
        self.assertEqual(
            fixture["existing_structure_note_entries"] + [expected_entry],
            fixture["expected_structure_note_entries"],
        )

    def test_fake_regression_example_covers_both_mismatches(self):
        before = self.fixture["before"]
        expected = self.fixture["expected"]
        self.assertNotEqual(
            filename_definition_text(before["path"]),
            rendered_definition_filename_text(before["definition_first_sentence"]),
        )
        self.assertNotEqual(before["yaml_title"], before["h1"])
        self.assertNotEqual(
            before["definition_first_sentence"],
            expected["definition_first_sentence"],
        )
        self.assertEqual(
            filename_definition_text(expected["path"]),
            rendered_definition_filename_text(expected["definition_first_sentence"]),
        )
        self.assertEqual(expected["yaml_title"], expected["h1"])

        steps = expected["required_steps"]
        self.assertIn("preview_both_matching_pairs", steps)
        self.assertIn("confirm_automatic_internal_link_updates", steps)
        self.assertIn("request_rename_approval", steps)
        self.assertIn("rename_with_official_obsidian_cli", steps)
        self.assertIn("verify_path_and_affected_links", steps)
        self.assertNotIn("rename_through_filesystem", steps)

    def test_fake_regression_example_preserves_alignment_when_rename_is_denied(self):
        denied = self.fixture["rename_denied"]
        self.assertEqual(
            filename_definition_text(denied["path"]),
            rendered_definition_filename_text(denied["definition_first_sentence"]),
        )
        self.assertEqual(denied["yaml_title"], denied["h1"])
        self.assertFalse(denied["definition_first_sentence_changed"])
        self.assertNotEqual(
            denied["definition_first_sentence"],
            denied["rejected_definition_first_sentence"],
        )

    def test_fake_regression_repairs_stale_filename_when_definition_is_unchanged(self):
        stale = self.fixture["stale_filename_unchanged"]
        self.assertNotEqual(
            filename_definition_text(stale["path"]),
            rendered_definition_filename_text(stale["definition_first_sentence"]),
        )
        self.assertFalse(stale["definition_first_sentence_changed"])
        steps = stale["required_steps"]
        self.assertIn("derive_filename_from_existing_definition", steps)
        self.assertIn("preview_filename_change", steps)
        self.assertIn("confirm_automatic_internal_link_updates", steps)
        self.assertIn("request_rename_approval", steps)
        self.assertIn("rename_with_official_obsidian_cli", steps)

    def test_invalid_filename_text_requires_redrafting_instead_of_substitution(self):
        invalid = self.fixture["invalid_filename"]
        derived = rendered_definition_filename_text(invalid["definition_first_sentence"])

        self.assertIn("/", derived)
        self.assertNotEqual(derived, invalid["forbidden_silent_filename"])
        self.assertEqual(
            invalid["required_action"],
            "redraft_first_sentence_with_learner",
        )

    def test_guidance_cuts_over_to_appendix_prose_first_linking_and_four_space_nesting(self):
        doctrine = normalized_text(ROOT / "shared/references/doctrine.md")
        installed_doctrine = normalized_text(ROOT / "skills/atomic-note/references/doctrine.md")
        remediation = normalized_text(ROOT / "shared/references/remediation-context.md")
        skill = normalized_text(ROOT / "skills/atomic-note/SKILL.md")
        concepts = normalized_text(ROOT / "CONCEPTS.md")

        for text_name, text in (
            ("doctrine", doctrine),
            ("installed_doctrine", installed_doctrine),
        ):
            with self.subTest(doc=text_name):
                self.assertIn("`Appendix:`", text)
                self.assertNotIn("`Reference:`", text)
                self.assertIn("`[[Target|alias]]`", text)
                self.assertIn("Definition, Analogy, and Example", text)
                self.assertIn("meta-navigation prose", text)
                self.assertIn("Cloze", text)
                self.assertIn("`{{c1::...}}`", text)
                self.assertIn("one to three", text)
                self.assertIn("`- [[Target|alias]] — <why to open it>`", text)
                self.assertIn("four spaces", text)
                self.assertIn("never tab characters", text)
                self.assertIn("nested numbered", text)
                self.assertIn("Structure Notes/*.md", text)
                self.assertIn("duplicate unaliased entry", text)

        self.assertIn("`Appendix:`", skill)
        self.assertNotIn("`Reference:`", skill)
        self.assertIn("four spaces", skill)
        self.assertIn("nested numbered", skill)
        self.assertIn("`Appendix:`", remediation)
        self.assertNotIn("`Reference:`", remediation)
        self.assertNotIn("`References:`", remediation)
        self.assertIn("nested numbered", remediation)
        self.assertIn("### Appendix", concepts)
        self.assertIn("incoming", concepts)

    def test_synthetic_appendix_and_inline_linking_examples_enforce_contract(self):
        fixture = self.appendix_linking_fixture
        valid_no_appendix = fixture["valid_inline_no_appendix"]
        valid_appendix = fixture["valid_appendix_with_math_and_contrast"]
        valid_cloze = fixture["valid_cloze_inline_linking"]

        # Valid inline-linked note omits Appendix: and matches rendered filename
        self.assertNotIn("\nAppendix:\n", valid_no_appendix["content"])
        self.assertNotIn("\nReference:\n", valid_no_appendix["content"])
        self.assertEqual(
            filename_definition_text(valid_no_appendix["path"]),
            rendered_definition_filename_text(valid_no_appendix["definition_first_sentence"]),
        )
        for target in valid_no_appendix["expected_inline_targets"]:
            self.assertIn(f"[[{target}|", valid_no_appendix["content"])

        # Valid Appendix: note uses four-space nested bullets, zero tabs, display math, and em-dash link context
        appendix_body = valid_appendix["content"].split("\nAppendix:\n", 1)[1].split("\nSources:\n", 1)[0]
        self.assertNotRegex(appendix_body, r"(?m)^\t+[-*+]")
        self.assertRegex(appendix_body, r"(?m)^    - ")
        self.assertIn("$$\n", appendix_body)
        em_dash_links = re.findall(r"(?m)^- \[\[[^|\]]+\|[^\]]+\]\] — .+$", appendix_body)
        self.assertEqual(len(em_dash_links), valid_appendix["expected_appendix_link_count"])
        self.assertNotIn("- Related:", appendix_body)

        # Valid Cloze note never wraps a cloze deletion in a wikilink
        self.assertNotRegex(valid_cloze["card_body"], r"\[\[[^\]]*\{\{c\d+::")
        self.assertNotRegex(valid_cloze["card_body"], r"\{\{c\d+::[^}]*\[\[")
        self.assertIn("[[", valid_cloze["card_body"])
        self.assertIn("[[", valid_cloze["extra"])

        # Invalid examples explicitly demonstrate the banned anti-patterns
        invalids = {entry["id"]: entry["content"] for entry in fixture["invalid_examples"]}
        self.assertIn("- Related:", invalids["clique_related_dump"])
        self.assertRegex(invalids["tab_indented_sub_bullets"], r"(?m)^\t+- ")
        self.assertRegex(invalids["meta_navigation_prose"], r"See \[\[[^\]]+\]\] for details")
        self.assertRegex(invalids["cloze_wrapped_in_wikilink"], r"\[\[[^\]]*\{\{c\d+::")


if __name__ == "__main__":
    unittest.main()
