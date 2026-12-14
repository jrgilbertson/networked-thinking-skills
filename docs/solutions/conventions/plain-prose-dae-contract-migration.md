---
title: Plain-Prose DAE Contract Migrations Need Parser, Fixture, and Prompt Alignment
date: 2026-07-03
last_updated: 2026-12-13
category: conventions
module: networked-thinking atomic-note audit
problem_type: convention
component: tooling
severity: medium
applies_when:
  - Changing deterministic atomic-note audit rules
  - Changing Networked Thinking atomic-note doctrine
  - Syncing generated skill artifacts from shared sources
tags: [atomic-notes, dae, doctrine, artifact-sync, contract-digest]
---

# Plain-Prose DAE Contract Migrations Need Parser, Fixture, and Prompt Alignment

## Context

The plain-prose DAE migration for non-Anki atomic notes looked like a documentation wording change, but it changed the deterministic audit contract. The accepted non-Anki shape moved from `## Definition` / `## Analogy` / `## Example` heading sections to three visible prose paragraphs after the H1, while Basic and Cloze Anki validation had to stay stable.

That meant doctrine, parser behavior, audit metadata, synthetic fixtures, generated skill-local copies, and deterministic goldens all had to move together. Leaving any one of those behind would either keep the old heading contract alive or make valid plain-prose notes fail audit.

## Guidance

Treat doctrine-shape changes as contract migrations, not isolated prose edits.

Start from the canonical shared source for generated runtime artifacts. Update shared doctrine and parser helpers first, then sync skill-local references and scripts from the shared files. The installable skill directories are checked in, but they are not the edit authority for generated copies.

Keep the deterministic parser contract narrow and explicit. For the plain-prose DAE migration, `has_dae_sections()` became a thin wrapper around `analyze_dae()`, and `analyze_dae()` evaluates accepted shapes rather than raw heading presence. Heading-only DAE can still be extracted by legacy helper tests, but it is no longer a valid non-Anki analysis candidate.

Use existing parser primitives before adding new semantics. The plain-prose candidate reuses the same rendered-word count, paragraph extraction, analogy detection, and `For example,` prefix check that Basic-card parsing already uses. The parser starts after the H1, skips structural `TARGET DECK:` metadata, and stops at a structural Anki `START` line or a trailing `Appendix:` or `Sources:` label. Markers inside code blocks do not end the region.

Keep component selection paragraph-aware. A plain-prose note needs separate Definition, Analogy, and Example paragraphs in that order. The same `For example,` paragraph should not satisfy both the analogy detector and the example detector, even if it contains wording like `is like`.

Use `compute_contract_digest()` in `shared/scripts/model_contract.py` to track changes to doctrine, rubric, finding rules, and the rendered prompt. A new `contract_digest` invalidates cached judgments automatically. Changes to parser code alone still need direct regression tests.

Update synthetic notes and their generator when the accepted shape changes. Test JSONL and Base output directly in the workflow and Base tests. The only checked-in golden is the Markdown report at `tests/golden/fixture-model-led-report.md`. Refresh it only for an intended report change.

## Why This Matters

The atomic-note skills are both authoring guidance and executable audit tooling. If the guidance changes without the parser, agents author notes that the audit rejects. Parser tests and synthetic fixtures show whether an edit changes the accepted shape. Digest checks keep earlier judgments from masking a change to the guidance.

## When to Apply

- When changing what counts as valid DAE for non-Anki or Anki-backed notes.
- When changing deterministic audit behavior, finding specificity, or audit metadata.
- When editing generated skill-local references or runtime helper copies.
- When fixture note shape changes require golden-output regeneration.

## Examples

Before the migration, heading presence alone could make `has_dae_sections()` true:

```python
headings = {heading.casefold() for heading in extract_headings(markdown)}
if {"definition", "analogy", "example"}.issubset(headings):
    return True
```

After the migration, the public helper follows the accepted analysis contract:

```python
def has_dae_sections(markdown: str) -> bool:
    return analyze_dae(markdown).present
```

Pair parser tests with audit tests. For example, verify that a lowercase DAE opening triggers the exact sentence-case check, while a lowercase list item in the Appendix does not. Use synthetic model judgments to test how the report presents quality findings.

## Related

- GitHub issue #13: `https://github.com/jrgilbertson/networked-thinking-skills/issues/13`
