---
name: atomic-note-audit
description: Use when auditing or improving Networked Thinking atomic notes in an Obsidian vault, or resuming selected numbered recommendations from an audit report.
compatibility: Python 3.11+; an authenticated local model runner for semantic review; running Obsidian with its official CLI and shared local temporary-file access for live publication; AnkiConnect for requested Anki checks.
---

# Atomic note audit

Review selected Atomic Notes with model judgment and exact integrity checks.
Deliver one numbered Markdown report that also records later decisions and
verified work. This skill supports batch audit and remediation on its own;
`atomic-note` is a companion for individual note authoring.

## Required references

- [Doctrine](references/doctrine.md): read before judging note quality; owns DAE, naming, sourcing, learner purpose, and Anki requirements.
- [Audit rubric](references/audit-rubric.md): read before interpreting findings, scores, buckets, or clean-note KPIs.
- [Model judgment prompt](references/model-judgment-prompt.md): use verbatim for model judgments.
- [Model judgment workflow](references/model-judgment-workflow.md): read before capturing, collecting, or applying judgments; owns runner commands and provenance.
- [Audit review record](references/audit-review-record.md): read before publishing or resuming a report; owns format, identity, outcome input, recovery, and guarded publication.
- [Remediation context](references/remediation-context.md): read **Source Evidence for Authoring and Review** before factual source checks or improvement proposals, and the mutation guidance before planning a source-note or card change; owns source review, approvals, Obsidian tooling, renames, Anki, and held decisions.
- [Install matrix](references/install-matrix.md): read for self-contained package requirements and audit helper dependencies.

## Audit folders

Check the vault root's `AGENTS.md`, `CLAUDE.md`, or guide note for folder locations.
Use session context or read the guide through `ObsidianAdapter` when app access is required.
The scripts use these defaults unless you pass vault-relative paths from the guide.

| Folder | Default | Override |
| --- | --- | --- |
| Atomic Notes | `Atomic Notes` | `--atomic-notes-folder` |
| Structure Notes | `Structure Notes` | `--structure-notes-folder` |
| Audit reports | `Reviews/Atomic Note Audits` | `--output-folder` |

Pass the first two flags to inventory capture and the last to publication.
Repeat `--output-folder` on every custom-folder refresh. The report must sit directly in that folder.

## Read-only audit

1. **Resolve scope and privacy first.** Name the vault and selected notes before reading or exporting them. Default to model review of every note in that scope; an intentional limit is partial coverage, not a whole-vault conclusion. Before model review of private content, confirm that the user accepts this provider/tool trust boundary. Reuse an existing confirmation for the same scope and destination. Use the active agent's existing authentication; do not collect API keys or add a model service.
2. **Capture unscored inventory and exact checks.** Use `scripts/audit_inventory.py`. Preserve source paths, hashes, captured content and scope in external working files. Raw prompts and logs stay external unless separately requested. If in-vault evidence was explicitly requested, use one `Evidence/` directory under the audit report folder. Follow vault instructions for every read: when app access is required, use the official CLI and `ObsidianAdapter` for selected paths, source reads, parent targets and link resolution. Supply the same app reader to collection and composition. Never fall back to raw filesystem reads. A path-preserving app-exported snapshot refreshed before final composition is also valid.
3. **Review meaning with the model.** Read the doctrine, rubric and model judgment workflow. Use the shared prompt and existing runner adapters. Validate each batch and resume only compatible source/prompt/model/runner results. Missing judgments have no heuristic substitute. Read-only Anki checks may use `notesInfo` and `cardsInfo`; never sync or change cards during an audit.
4. **Compose truthful results.** Recheck source hashes and compose validated judgments with separately attributed integrity evidence. Pending, failed, unavailable and stale reviews have null quality values and are never clean. Keep fact-checks unverified until checked against sources. For those checks, follow **Source Evidence for Authoring and Review** in the remediation context: consider relevant vault references, books, articles, highlights, and learner synthesis alongside appropriate external evidence. Keep conclusions separate from recorded model judgments. Anki unavailable or not requested means not checked. After an interruption, report accepted work and unfinished coverage.
5. **Publish one report.** Follow the audit review record reference. Use plain Markdown with the recommendation first, concise coverage, and one table: `#`, `Priority`, `Note`, `Recommendation`, `Action taken`. Organize review by concept as described below; the generator's initial priority order is a fallback until groups are chosen. Show each affected note once with all substantive actions. Keep unchanged notes as a count. Initialize actions as pending; suggestions are not completed fixes. Publish `<YYYYMMDDHHMM> Atomic note audit.md` directly in the audit report folder, with no per-run report folder. Capture user-local time once. Generate a Base only if requested.
6. **Finish read-only.** Return the report and actual coverage. The Markdown report is the durable source of truth; temporary data may be discarded and recreated from it. Preserve historical reports and locations. Audit findings authorize no note/card changes and no migration or cleanup.

## Resume selected items

1. Read the selected report through the required Obsidian app interface and export a fresh external snapshot. Recover its item/action IDs, recommendations and visible outcomes under the audit review record reference. Temporary audit files are optional.
2. Resolve the requested decisions or operations. Record held/declined decisions without calling a provider or Anki. Source/card changes follow **Remediation** below and its existing approvals.
3. Verify actual results before recording new completion. Keep previous work dated and separate from new findings; partial work names what remains. Prepare and publish the report update with its expected current text, then verify readback and links. Only that verified write makes the new outcome durable.

## Review by concept

Use conceptual relationships as the primary grouping and P0-through-P3 repair
priority within each group. Follow links, parent structure notes, aliases, shared references, and
the notes' meaning; a shared parent or word alone does not establish similarity.
Keep related concepts together when their definitions, boundaries, or examples
benefit from joint review. Let that relationship determine group size without a
numeric target; an unrelated note may stand alone. Urgent integrity failures may
interrupt this order. Honor explicitly selected item numbers.

Record each group's purpose and stable item numbers as brief visible prose in
the report, then reorder its existing rows without renumbering. Present the
group's shared issue and concise per-item recommendations. Reuse established
learner preferences and approvals; ask only about unresolved choices. Before
drafting, distinguish keep/refocus, retain without Anki, consolidate into an
existing note, and retire. A card's low recall value does not imply its note
should disappear. Check sources and overlapping notes before recommending
consolidation or deletion; keep ambiguous decisions held.

## Remediation

1. **Preview the changes.** Read **Source Evidence for Authoring and Review**
   in `references/remediation-context.md` before proposing improvements. Show
   the owner the exact edits and affected paths. Audit findings alone do not
   authorize writes.
2. **Check destructive changes per note.** Before a split, deletion, rename,
   or move, preview the target path, Anki status, backlinks, intended Obsidian
   CLI command, link cleanup, and whether deletion is permanent. Check the
   running vault's `trashOption` before requesting deletion approval. Omitting
   the CLI `permanent` flag follows that setting. Permanent deletion requires
   separate approval.
3. **Resolve learner decisions.** Get the owner's explicit approval for
   each change. Stop for an Anki-specific decision when a note has Anki markers
   or Obsidian-to-Anki identifiers. For `anki_yagni`, ask whether the card is
   worth memorizing for this learner, reusing an applicable decision already
   given for this scope. Medical students, professors, and other
   specialized learners may need memorization the auditor does not. Hold the
   note for that decision rather than automatically keeping or removing Anki.
   During long-running goals, loops, or autonomous
   batches, use the selected audit report as the remediation context's durable
   held-decision artifact for duplicate, YAGNI, split, delete, rehome, and
   factual-risk decisions.
   Chat history and checkpoint summaries are not sufficient.
4. **Apply approved operations through Obsidian.** Require official Obsidian
   skills and preflight, including a verified CLI binary. Reread the note
   immediately before writing. If the source or affected links differ from
   the preview, stop and get approval for the revised change.
   For decayed LaTeX, follow **Repair script** below. For other changes,
   use `python3 scripts/obsidian_cli.py`. Its resolver uses
   the registered `obsidian` command, rejects the macOS GUI executable, and
   checks the CLI fallback. If a sandbox prevents attachment to the running
   app, rerun in an approved unsandboxed context. Never substitute raw
   filesystem edits for app-context operations. When deleting a note with an
   Obsidian-to-Anki ID, follow the remediation context's `DELETE`, scan, verify,
   then delete sequence. Warn before scanning that plugin state files may
   change.
5. **Verify and report the result.** Read back each change and check paths,
   links, content, and Anki as the remediation context directs. Preserve timestamped
   reports, Bases, JSONL files, and manifests as historical artifacts unless
   the user requests a correction. Keep mechanical wikilink changes that an
   approved Obsidian-aware rename makes inside those reports.

## Repair script

Use this command only for decayed LaTeX. **It writes immediately.** Preview
each path, match, replacement, and count. Set `approved` to `true` only after
the owner explicitly approves that repair. Save `repairs.json` in a private
working directory as an array. Include each of these five keys exactly once per repair.

```json
[
  {
    "note_path": "Atomic Notes/Product.md",
    "approved": true,
    "find": "2\times7",
    "replace": "2\\times7",
    "expected_occurrences": 1
  }
]
```

Use a vault-relative `.md` path and a positive integer count. Include enough
context to match only the intended formula. Here JSON decodes `\t` to a tab
in the match and `\\` to a literal backslash in the replacement.

```bash
python3 scripts/remediate_notes.py --spec repairs.json --vault "My Vault"
```

Add `--obsidian-binary <bin>` to select a verified CLI. The script validates
the whole array, checks each count just before writing through Obsidian with
base64, then reads back the note to verify the exact repair. The write stops
if the note changed after the check.

Success prints `operation_count=` and `dispatched_note_count=` on stdout.
On failure or interruption, earlier writes remain. Capture stderr separately
for `dispatched_note=<path>` and `dispatched_note_count=` (stdout if stderr
fails). Inspect every listed note before retrying. The last write may have
landed even if verification failed.
