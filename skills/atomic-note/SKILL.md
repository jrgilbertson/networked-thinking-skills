---
name: atomic-note
description: Use when creating or improving a Networked Thinking atomic note in DAE format.
---

# Atomic note

Create or improve one Networked Thinking atomic note. Install `atomic-note-audit`
alongside this skill for vault-wide audits and batch repairs; this skill supports
authoring on its own.

## Required references

- `references/doctrine.md`: read before drafting. Defines DAE, naming, sourcing,
  learner purpose, and optional Anki cards.
- `references/remediation-context.md`: read **Source Evidence for Authoring and
  Review** before drafting or improving; read the mutation guidance before any
  vault write. Owns source review, Obsidian tooling, content transport, approval,
  rename, and Anki replacement workflows.

## Workflow

1. **Read the source and doctrine.** Read the source material or existing note
   and `references/doctrine.md`. Follow **Source Evidence for Authoring and
   Review** in `references/remediation-context.md` to use relevant vault books,
   articles, highlights, and learner synthesis alongside appropriate external
   evidence. Identify the concept the note must explain and the learner's
   purpose: conceptual navigation, factual recall, trivia review, or a mix.
2. **Scan nearby topics.** Search exact duplicates, likely aliases, overlapping
   concepts, neighboring topic sections, backlinks, parent structure notes,
   siblings, and prerequisites. Decide whether to improve an existing note,
   create one, link an existing sibling or prerequisite inline in DAE prose, or
   create a missing connective note for a related concept without an atomic
   home. Parent membership belongs on the parent structure note as an incoming
   backlink rather than a forward link inside the child note. Preserve the
   learner's purpose in the parent structure note. A broad parent is a
   navigation hub, not itself a DAE atomic note; apply the one-concept and DAE
   rules to each atomic child instead of narrowing or splitting the hub because
   it spans a topic. A Mythology hub may support figure and motif comparisons
   alongside names, stories, and facts selected for trivia review.
3. **Choose the note and recall purpose.** Before drafting, decide whether to
   keep/refocus the note, retain it without Anki, consolidate it into an existing
   note, or retire it. Distinguish durable reference value from memorization
   value, applying the learner-specific Anki-YAGNI check and established preferences. Personal interests and
   factual recall are valid purposes. Resolve an unclear recall choice before
   drafting a card; reuse an applicable prior decision. Source/card removal
   still follows the remediation context's approval and verification rules.
4. **Draft the DAE and provenance.** Write Definition, Analogy, and Example
   paragraphs under the doctrine's DAE rules. For non-Anki notes, use plain
   prose after the H1 without `## Definition`, `## Analogy`, or `## Example`
   headings. Weave atomic concept links inline as `[[Target|alias]]` on first
   natural mention across Definition, Analogy, and Example without
   meta-navigation prose. Add useful aliases, numbered `Sources:`, and actual
   agent-access dates. Omit `Appendix:` when no non-card extras or unmentioned
   links are needed; when used, follow the doctrine's **Links, Appendix, and
   List Formatting** rules (optional Obsidian-only extras, at most one to three
   untyped `- [[Target|alias]] — <why to open it>` unmentioned links, and four
   spaces — never tabs — for nested sub-bullets and nested numbered items).
   Doctrine owns formula
   placement, variable labels, sentence-case exceptions, teaching graphic
   placement, and Anki visibility. When a formula completes the definition, put
   it in the Definition after a prose-first sentence. Write equations as LaTeX.
   For foundational or difficult formula-bearing concepts, pair the symbolic
   LaTeX formula and variable labels with a plain-English restatement in the
   same Definition block (within 10-50 rendered words) and keep multi-step
   procedures, common mistakes, and expanded worked algebra in `Appendix:`.
   When a note includes a primary teaching graphic (`![[...]]`), place that
   single primary figure on its own line immediately after the Example
   paragraph (before `Appendix:` or `Sources:` on non-Anki notes) and keep
   secondary diagrams in `Appendix:`.
5. **Check both naming pairs.** Follow the doctrine's **Naming Alignment**
   section to select the applicable Definition source for plain-prose, legacy
   headed, `Basic`, or `Cloze` notes. Match the timestamp-prefixed filename to
   that reader-visible source without its final period (comparing inline
   `[[Target|alias]]` links by rendered `alias` text without brackets or
   targets), and YAML `title` to the H1 short concept name. Validate the
   derived filename for the target vault and platform; redraft an invalid
   Definition source with the learner. Preserve a declared pre-existing
   filename scheme only under the doctrine's compatibility exception.
6. **Draft Anki only when selected.** Read the doctrine's **Anki** section
   before drafting a `Basic` or `Cloze` block, including Cloze wikilink safety
   and primary teaching graphic placement (`Back:` after Example for `Basic`;
   `Extra:` after Example by default for `Cloze`, or on the question face after
   Definition only when explicitly non-spoiling). For synced notes, preserve
   useful cloze ordinals; moving a `![[...]]` embed from `Appendix:` into
   `Back:` or `Extra:` without changing the opening Definition sentence or card
   model is a normal synced update that preserves the existing `<!--ID: ...-->`
   and filename alignment. Reducing or renumbering deletions, or changing
   between `Basic` and `Cloze`, requires the remediation context's
   delete-sync-recreate flow.
7. **Preview and write through Obsidian.** Read
   `references/remediation-context.md` before any vault mutation. Load the
   official Obsidian Markdown and file-management skills when available, verify
   the actual Obsidian CLI binary, and preview the note and both naming pairs.
   For an existing filename/Definition mismatch or a proposed change that would
   introduce one, follow **Improve In Place**, including explicit approval,
   automatic-link-update preflight, and official CLI `rename` or `move`. If
   rename approval is denied, do not write a proposed Definition change that
   would introduce filename drift. For a pre-existing mismatch, leave the
   unchanged Definition and stale filename in place; report an unchanged
   pre-existing mismatch. Use Obsidian-aware tooling and quote-safe, escape-safe
   content transport for vault writes. Never create or rename atomic notes
   through raw filesystem writes. Prefer `python3 scripts/obsidian_cli.py` for
   app-context CLI commands. If a sandbox prevents attachment to the running
   app, request approved unsandboxed CLI execution.
8. **Read back and verify.** Apply the remediation context's final conceptual
   consistency check. Verify DAE, both naming pairs, the final path, and
   links affected by a rename. If `content=` decoding corrupts a LaTeX command
   such as `\times` into a tab or newline followed by its remaining letters,
   restore it through the remediation context's safe transport. Read back the
   literal backslash sequence; a plain-text description does not repair the
   equation. For new Anki-intended notes, complete the doctrine's first-sync ID
   verification. After any sync-affecting edit, also verify model, deck, card
   count, and representative field content. Report any incomplete verification.

Update the relevant structure note so the new or improved note is findable via
an incoming parent backlink rather than a forward link inside `Appendix:`. For
Structure Note entries, use the complete filename stem, including its
timestamp, as an unaliased wikilink: `[[full note filename]]`. Use
`[[full note filename|display alias]]` only when the learner explicitly requests
an alias. Links in ordinary prose may use display aliases for readability.
