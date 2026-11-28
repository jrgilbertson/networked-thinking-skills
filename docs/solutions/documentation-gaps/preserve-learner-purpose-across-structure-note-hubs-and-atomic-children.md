---
title: Preserve Learner Purpose Across Structure-Note Hubs and Atomic Children
date: 2026-07-18
category: documentation-gaps
module: networked-thinking atomic-note authoring and audit
problem_type: documentation_gap
component: documentation
severity: medium
applies_when:
  - Authoring or revising a broad structure note for conceptual navigation, factual recall, trivia review, or a mix
  - Applying DAE and one-concept rules around a structure-note hub and its atomic children
  - Evaluating recall-oriented atomic notes without treating analytical synthesis as the only valid purpose
  - Using Anki-YAGNI when the learner has explicitly stated a memorization goal
  - Changing doctrine, rubric, or prompt semantics that require synchronized versions, fixtures, and generated artifacts
related_components:
  - assistant
  - testing_framework
tags: [atomic-notes, structure-notes, learner-purpose, factual-recall, trivia, anki-yagni, dae, doctrine]
---

# Preserve Learner Purpose Across Structure-Note Hubs and Atomic Children

## Context

Issue #22 exposed an ambiguity in atomic-note guidance: advice intended to favor
durable knowledge could be read as a mandate to privilege analytical synthesis
over factual recall. In practice, that could narrow a broad structure note such
as `Mythology` to comparison frameworks while demoting names, stories, and
trivia the learner explicitly wanted to remember. It also risked applying the
one-concept DAE constraint to the parent hub instead of to the Atomic Notes
linked beneath it.

The durable correction separates three decisions:

1. The learner chooses the collection's purpose: conceptual navigation,
   factual recall, trivia review, or a mix.
2. A Structure Note organizes that collection and may remain intentionally
   broad; it is not itself a DAE Atomic Note.
3. Each Atomic Note still meets the ordinary quality contract: one concept,
   Definition-Analogy-Example (DAE), useful connections, sourcing when
   appropriate, and factual-risk review for check-worthy claims.

The canonical doctrine states these boundaries directly and makes recall
orientation neutral rather than defective (`shared/references/doctrine.md`,
section `## Learner Purpose and Structure Notes`). The authoring workflow
carries the same distinction into source reading, nearby-topic scanning, and
recall selection (`skills/atomic-note/SKILL.md`, section `## Workflow`, steps
1–3).

## Guidance

Start with learner purpose, then apply the quality contract at the correct
level.

- Preserve the learner's conceptual, factual-recall, trivia, or mixed purpose.
  Do not silently reinterpret a broad topic as valuable only when it yields an
  analytical framework (`shared/references/doctrine.md`, section
  `## Learner Purpose and Structure Notes`).
- Treat a Structure Note as a navigation hub. Its breadth is not evidence that
  it should be split or rewritten as one atomic concept; the one-concept and
  DAE rules belong to its Atomic Notes (`shared/references/doctrine.md`,
  section `## Learner Purpose and Structure Notes`; `skills/atomic-note/SKILL.md`,
  section `## Workflow`, step 2: **Scan nearby topics**).
- Keep recall-oriented Atomic Notes fully atomic. Each covers one concept in
  DAE form, connects to the surrounding network, and sources factual claims
  when appropriate (`shared/references/doctrine.md`, section
  `## Learner Purpose and Structure Notes`). Check empirical, causal, current,
  source-attributed, and other check-worthy claims through the existing
  `factual_risk` contract (`shared/references/audit-rubric.md`, `factual_risk`
  definition).
- Keep Anki optional and learner-specific. An explicit wish to practice a fact
  is positive evidence of memorization utility, but it neither requires a card
  nor justifies turning every available fact into one
  (`shared/references/doctrine.md`, section
  `## Learner Purpose and Structure Notes`; `skills/atomic-note/SKILL.md`,
  section `## Workflow`, step 3: **Choose the note and recall purpose**).
- Apply `anki_yagni` to unclear learner utility, not merely to recall-oriented
  content. Explicit factual-recall or trivia intent is not by itself a reason
  to emit the finding; learner judgment remains required before removing Anki
  (`shared/references/audit-rubric.md`, `anki_yagni` definition). The model
  prompt repeats this constraint (`shared/references/model-judgment-prompt.md`,
  section `## Scoring Contract`).

When these semantics change, update the whole contract surface deliberately.
Issue #22 changes doctrine, rubric, and prompt behavior, so those three
contracts receive independent patch bumps while the schema remains unchanged
(`[tool.networked-thinking]` in `pyproject.toml`; `DOCTRINE_VERSION`,
`RUBRIC_VERSION`, and `PROMPT_VERSION` in `shared/scripts/audit_engine.py`).
Canonical sources remain under `shared/`; synchronize the checked-in
installable copies rather than hand-editing generated artifacts
(`sync_artifacts()` in `shared/scripts/sync_skill_artifacts.py`).

## Why This Matters

Learner intent is part of utility, not an exception to quality. If an auditor
assumes analytical synthesis is inherently more valuable than factual recall,
it can erase legitimate study goals, fragment useful navigation hubs, or remove
cards that serve an explicit practice purpose. Conversely, treating all
requested facts as automatically card-worthy would abandon the learner-specific
YAGNI safeguard.

The level distinction prevents both errors. Broad organization stays broad
where it helps navigation, while Atomic Notes retain the rigor that makes the
network trustworthy. This preserves factual recall without relaxing DAE,
connection, sourcing, or factual-risk requirements. The contract also preserves
analytical use when that is the learner's chosen purpose. Agent behavior under
these instructions has not been established by a reproducible behavioral eval.

The synthetic fixture encodes
the intended hub scope, child atomicity, sourcing, Anki decision, and absence of
a recall-orientation penalty
(`expected` in `tests/fixtures/atomic-note-skill/recall-friendly-structure-note.json`).
The contract test checks those properties and required guidance in the canonical
doctrine and installed skill
(`AtomicNoteSkillContractTest.test_guidance_supports_recall_friendly_structure_notes`
and `test_fake_mythology_structure_example_preserves_recall_goal_and_quality_bar`
in `tests/test_atomic_note_skill_examples.py`).
These checks validate fixtures and instructions, not an agent's execution of
the workflow.

## When to Apply

- When creating or revising a broad Structure Note for comparison, factual
  recall, trivia, or a mix.
- When a nearby-topic scan suggests narrowing or splitting a parent solely
  because the parent spans many concepts.
- When creating a recall-oriented Atomic Note whose DAE, connections, sourcing,
  and factual-risk checks must remain intact.
- When deciding whether to add or retain Anki for an explicitly requested fact
  or trivia item.
- When auditing `anki_yagni` and distinguishing explicit learner utility from
  content that merely appears low-stakes to the auditor.
- When changing doctrine that also affects audit decisions or model
  instructions; bump only the changed contracts, regenerate skill-local
  artifacts, and verify synchronization.
- When evaluating a skill-contract clarification, choose a regression check
  based on the observed failure. For behavior that requires model execution,
  compare captured prior and revised outputs in Promptfoo. Check triggering
  separately when the failure concerns skill selection.

## Examples

### Mixed-purpose Mythology hub

Before: “Because `Mythology` spans many figures, stories, motifs, and facts,
narrow it to reusable analytical frameworks or split it as though the hub were
one Atomic Note.”

After: Keep one broad `Mythology` navigation hub with sections for motif
comparison and learner-selected recall. Link each figure, story, or motif to a
one-concept DAE Atomic Note. Source factual claims when appropriate. Add Anki
only where the learner wants practice and the learner-specific YAGNI check
supports it.

### Explicit factual quiz recall

Before: “This is trivia or reference material, so an Anki card lacks analytical
value and should receive `anki_yagni`.”

After: Treat the learner's explicit quiz-practice request as evidence that
memorization is useful. Still create a sourced, connected, one-concept DAE note
and retain normal card-safety and YAGNI checks for concerns other than recall
orientation.

### Analytical use without trivia

If the learner asks for the invented Lantern-Bridge pattern as a reusable
analytical framework and does not want trivia study, create the analytical DAE
note, connect it to the appropriate parent, and omit Anki. Preserving recall as
a valid option does not impose recall on learners who did not choose it.

## Related

- [Issue #22](https://github.com/jrgilbertson/networked-thinking-skills/issues/22)
- [Contract migration and generated-artifact precedent](../conventions/plain-prose-dae-contract-migration.md)
- [Atomic-note naming and DAE invariant precedent](../conventions/keep-atomic-note-naming-pairs-aligned-with-obsidian-aware-renames.md)
- [Broader atomic-note quality regression coverage](https://github.com/jrgilbertson/networked-thinking-skills/issues/20)
