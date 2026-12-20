from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FindingCodeSpec:
    loss: int
    message: str


FINDING_CODE_SPECS: dict[str, FindingCodeSpec] = {
    "missing_frontmatter": FindingCodeSpec(
        loss=8,
        message="Add YAML frontmatter with the note's metadata.",
    ),
    "invalid_dae": FindingCodeSpec(
        loss=35,
        message="Add complete Definition, Analogy, and Example content.",
    ),
    "definition_too_long": FindingCodeSpec(
        loss=20,
        message="Shorten the Definition to 10-50 rendered words.",
    ),
    "missing_parent": FindingCodeSpec(
        loss=8,
        message="Link this note from a structure note.",
    ),
    "malformed_anki": FindingCodeSpec(
        loss=18,
        message="Balance START and END markers for Anki card blocks.",
    ),
    "decayed_latex_command": FindingCodeSpec(
        loss=18,
        message=(
            "Restore the LaTeX command a control character decayed into, and "
            "write the note so the transport cannot decode the escape again."
        ),
    ),
    "anki_yagni": FindingCodeSpec(
        loss=5,
        message="Confirm this Anki card is worth memorizing for the intended learner before keeping it.",
    ),
    "multi_note": FindingCodeSpec(
        loss=45,
        message="Split bundled ideas into separate atomic notes.",
    ),
    "misfiled_reference": FindingCodeSpec(
        loss=35,
        message="Move source-material notes out of Atomic Notes or rewrite them as DAE notes.",
    ),
    "weak_dae": FindingCodeSpec(
        loss=15,
        message="Strengthen the DAE content with concrete, self-contained explanations.",
    ),
    "not_atomic": FindingCodeSpec(
        loss=25,
        message="Rewrite the note around one durable concept.",
    ),
    "weak_definition": FindingCodeSpec(
        loss=18,
        message="Rewrite the Definition so it is complete, concise, and standalone.",
    ),
    "weak_analogy": FindingCodeSpec(
        loss=15,
        message="Replace the Analogy with a familiar concrete referent and shared relation.",
    ),
    "dae_sentence_case": FindingCodeSpec(
        loss=8,
        message=(
            "Capitalize the first visible letter of the Definition, Analogy, or Example, "
            "including a leading wikilink alias. A section that opens with inline math "
            "or inline code may keep that token first, a mixed-case first word such "
            "as gRPC or pH stays as written, and a first word with no letter to "
            "capitalize, such as a numeral or a URL, is exempt."
        ),
    ),
    "weak_example": FindingCodeSpec(
        loss=15,
        message="Replace the Example with a concrete case that starts with 'For example,'.",
    ),
    "unclear": FindingCodeSpec(
        loss=15,
        message="Rewrite unclear or misleading prose before relying on the note.",
    ),
    "title_body_mismatch": FindingCodeSpec(
        loss=15,
        message=(
            "Align each mismatched naming pair: make the timestamp-stripped filename "
            "exactly match the reader-visible applicable Definition source without its "
            "final period, using the approved rename flow when that pair differs; make "
            "the YAML title and H1 use the same short concept name, and correct that "
            "concept if it differs from the Definition."
        ),
    ),
    "duplicate_overlap": FindingCodeSpec(
        loss=8,
        message="Review this note against related notes for possible overlap.",
    ),
    "factual_risk": FindingCodeSpec(
        loss=8,
        message="Mark empirical, current, attributed, or sensitive-domain claims for fact checking.",
    ),
}

ALLOWED_FINDING_CODES = tuple(FINDING_CODE_SPECS)
FINDING_LOSSES = {code: spec.loss for code, spec in FINDING_CODE_SPECS.items()}
FINDING_MESSAGES = {code: spec.message for code, spec in FINDING_CODE_SPECS.items()}

DAE_COMPONENT_CODES = frozenset(
    {
        "definition_too_long",
        "weak_definition",
        "weak_dae",
        "weak_analogy",
        "weak_example",
    }
)
DAE_COMPONENT_LOSS_CAP = 35
