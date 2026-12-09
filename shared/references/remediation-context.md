# Atomic Note Remediation Context

Audit and remediation are separate phases. Audit recommendations do not mutate notes.

## Source Evidence for Authoring and Review

Before drafting, improving, fact-checking, or proposing remediation, consider
relevant knowledge already in the vault. Inspect the note's `Sources:`,
`Appendix:`, inline citations, and source metadata. Follow
relevant links to books, articles, literature notes, highlights, and learner
synthesis; search for related source notes when useful context is not linked.
Read enough surrounding material to understand the claim in context. Keep this
reading scoped to the concept and claim under review, rather than traversing
every link or the whole vault.

Use vault material alongside appropriate external evidence. Neither location
establishes authority, and neither must always be consulted first. Seek primary
or authoritative external sources when local material is missing, incomplete,
stale, ambiguous, conflicting, or insufficient for the claim. Weigh relevance,
credibility, context, and currentness rather than assuming the newest source or
the saved source wins.

Distinguish an author's claim, a saved excerpt, and the learner's interpretation.
Preserve useful attribution and explain material conflicts and any proposed
resolution. Identify inaccessible or unchecked references and leave unresolved
claims uncertain; a citation alone is not verification. Apply existing vault-read
and provider-sharing rules to linked material too. If required app access is
unavailable, report the gap without substituting raw filesystem reads.

For audits, keep source-check conclusions separately attributed from recorded
model quality judgments and exact integrity evidence. Do not rewrite a model
judgment, its score, cache provenance, or clean status as though the model had
seen newly read sources. Source reading grants no permission to edit the note,
its references, linked material, or cards; follow the existing approval workflow
before mutations.

## Obsidian-Aware Mutation

Use the official Obsidian skills and the actual Obsidian CLI binary for
link-sensitive file operations. Prefer the registered `obsidian` command; the
bundled resolver rejects the macOS GUI executable and can fall back to the
app-bundled `obsidian-cli` binary.
When working from this repo, prefer `python3 -m shared.scripts.obsidian_cli` so
agents use the shared resolver and attach-failure hint instead of hard-coded
local binary paths.
If the CLI cannot reach the running Obsidian app from an agent sandbox, stop and
ask for approved unsandboxed execution. The official CLI uses a local Unix
socket such as `~/.obsidian-cli.sock`; in Codex CLI, sandboxed commands can fail
with "unable to find Obsidian" even when Obsidian is running and owns that
socket. Do not work around that by using raw filesystem writes for app-context
creates, moves, renames, deletes, Anki scans, or link-sensitive edits.

Create atomic notes through Obsidian app-context APIs. Do not create notes with
direct filesystem path writes.

When invoking app-context create or modify operations from a shell, pass note
content through a quote-safe transport such as a serialized JSON/base64 payload
or a helper that escapes content before eval. Do not inline Markdown content,
target strings, or replacement strings in shell quotes when they may contain
apostrophes, backticks, shell substitutions, or wikilinks; even small code-span
replacements can be interpreted by the shell before Obsidian sees them.
If a helper language builds the payload, also make the payload escape-safe for
Markdown math and backslashes. The Obsidian CLI decodes `\t` and `\n` in its
`content=` argument after the shell has already parsed the command line, so
any LaTeX command whose name starts with `t` or `n` reaches the vault
corrupted — `\theta`, one of the seven commands the audit detects, lands as a
bare tab followed by `heta`. A raw string in the helper language does not
prevent this; the decoding happens inside the CLI, after the helper has
handed the argument over. Use the quote-safe app-context transport above.

The audit detects exactly seven of those commands — `\times`, `\text`,
`\tfrac`, `\theta`, `\to`, `\tan`, and `\neq` — listed in
`DECAYED_LATEX_SUFFIXES` in `shared/scripts/markdown_parse.py`. Other
`t`/`n`-leading commands decay by the same mechanism but are outside that
detected set; `\nabla`, `\nu`, `\tilde`, and `\top` decay by the same rule. A note corrupted only by one
of those audits as clean. A clean audit proves none of the seven detected
commands decayed; it does not prove the note carries no decayed LaTeX at
all.

After a bulk write, and before running Obsidian-to-Anki, capture an audit
inventory in a private per-run temporary directory to check the vault for this
defect:

```bash
EVIDENCE="$(mktemp -d)"
python3 -m shared.scripts.audit_inventory --vault /path/to/vault --run-id post-write-YYYYMMDDHHMM --evidence-dir "$EVIDENCE"
```

Inspect `"$EVIDENCE/inventory.jsonl"` for failed `literal_corruption` integrity
checks; each failure names the reconstructed commands that decayed. Remove the
temporary directory (`rm -rf "$EVIDENCE"`) after inspection. This command ships
with `atomic-note-audit`; install both skills to use it. Obsidian-to-Anki syncs
only notes that carry a card block, so this atomic-note scan already covers
everything that can reach a card.

## Approve LaTeX Repairs Before Execute

`shared/scripts/remediate_notes.py --execute` is the only path that writes a
decayed-LaTeX repair into a note. `edit` is deliberately not one of
`DESTRUCTIVE_OPERATIONS`, so it does not need `--destructive-allowed` and
passes dry-run validation unapproved; the code's only approval check is
`validate_executable_plan`, which refuses any operation lacking
`approved: true` immediately before `--execute` runs it.

Set `approved: true` only from an owner-approved plan. Before setting it on
any `edit` operation, present the owner a batch preview naming each note
path, the decayed command being repaired, and the occurrence count. Obtain
the owner's explicit approval before setting `approved: true`. Never
self-approve an `edit` operation on the owner's behalf; the owner, not the
agent, decides whether a repair is written to the vault.

## Improve In Place

Improve one DAE note while preserving the file path unless a rename is explicitly approved.
Check the governing local template before drafting. Its short concept title
must not be confused with the Definition-derived filename. If its instructions
conflict with the applicable naming convention, report the conflict and reuse
the learner's established choice; do not silently migrate the template or vault.
Before previewing an improvement, choose the applicable Definition source.
Use the first visible DAE sentence after the H1 for plain-prose DAE, even when
the note also has an optional Anki card. Use the first sentence under
`## Definition` for a legacy headed note. Only when DAE exists solely inside an
Anki card, use the first Definition sentence in `Back:` for `Basic` or the
rendered cloze-bearing Definition sentence for `Cloze`.

Compare the timestamp-stripped filename with that reader-visible source without
its final period. Exclude only the timestamp, `.md` extension, Markdown
wrappers, wikilink brackets and targets (rendering `[[Target|alias]]` to
`alias`), Anki cloze syntax, and final period. All other visible words,
capitalization, punctuation, and word order must match. Separately compare the
YAML `title` with the H1 short concept name, then compare their shared short
concept with the Definition's concept.

When a learner or governing template explicitly declares that a pre-existing
user vault uses a different filename scheme, preserve it as a compatibility
exception unless the learner approves a migration. Do not infer another
Networked Thinking naming style from nearby inconsistencies.

When only the YAML/H1 pair or its semantic relationship to the Definition is
mismatched, and the applicable Definition source remains unchanged, use a
content-only flow. Preview the exact YAML and H1 edits and the concept correction,
obtain explicit approval, then apply the approved edits through an Obsidian
app-context modify operation. Verify that YAML `title` and H1 match, that their
shared short concept identifies the Definition's concept, and that the unchanged
filename/Definition pair remains aligned. Do not require a rename or rename
approval for this content-only path. If correcting the concept requires changing
the applicable Definition source, compare the resulting source with the filename
and use the rename flow below only when that pair would differ.

If this comparison detects an existing filename/Definition mismatch, or if the
proposed improvement would introduce one, derive and preview the exact filename
from the applicable Definition source. Do this even when the Definition's first
sentence is unchanged. When a Definition change requires a rename, preview the
content change and filename change together. Before requesting approval,
confirm that the derived text is valid as one filename component in the target
vault and platform. If it is not, redraft the Definition source with the
learner; do not silently strip or substitute characters. Obtain explicit rename
approval before applying the filename change. When a Definition change requires
a rename, approval is required before either change is applied. If rename
approval is denied, do not write a proposed Definition change that would
introduce filename drift; keep the original Definition or redraft it to remain
aligned. If the Definition was already unchanged, leave the stale filename in
place and report the remaining mismatch.

Before an approved rename, confirm in Obsidian's **Files and links** settings
that **Automatically update internal links** is enabled. If it is disabled,
stop before mutation and ask the learner to enable it. Inspect the setting
through Obsidian app context when the available interface exposes it; otherwise
ask the learner to inspect the setting and explicitly confirm its state. Record
a representative set of links or backlinks before mutation. Perform the
filename change with the official CLI `rename` or `move` command through the
verified Obsidian CLI resolver. Never rename an atomic-note file through the
raw filesystem. After the content and filename changes, verify both naming
pairs, the final path, and the same representative links or backlinks.
If a mutation fails, do not report success with a partially aligned note;
restore the prior state through Obsidian-aware tooling or stop and report the
exact state that needs recovery.

When fixing a missing parent link, insert the backlink into the relevant
structure note with line-aware logic that preserves the surrounding list nesting
and numbering. Verify the rendered source text after the write; do not rely on a
brittle exact multi-line replacement when Obsidian may have already updated
nearby wikilinks. Structure Note entries are index links, so use the complete
note filename stem, including its timestamp, as an unaliased wikilink:
`[[full note filename]]`. Do not shorten Structure Note entries to
`[[full note filename|display alias]]` unless the learner explicitly requests
an alias. This convention does not prohibit display aliases in ordinary prose
or other contexts where shorter link text improves readability.

Before writing and again on readback, check the final concept as a whole:
Definition, Anki question or cloze when present, aliases, Analogy, and Example
must describe the same idea. An alias must be an equivalent name, not merely a
neighboring concept. Weave mentioned atomic concept links inline in DAE prose
instead of keeping redundant link dumps, keep `Appendix:` strictly optional
(at most one to three unmentioned links with em-dash link context, and no
redundant forward parent link when the Structure Note holds the incoming
backlink), and indent nested sub-bullets and nested numbered list items with
four spaces, never tabs.

Check formula Definitions and teaching graphics against doctrine during
improve-in-place work too. For foundational or difficult formula-bearing
concepts, ensure the Definition (or Anki `Back:` Definition) pairs the symbolic
LaTeX formula and variable labels with a plain-English restatement in the same
Definition block within 10-50 rendered words, and move multi-step procedures,
common mistakes, and expanded worked algebra to `Appendix:` (or `Extra:` only
when appropriate for a `Cloze` card). When a note includes a primary teaching
graphic (`![[...]]`), place that single primary figure on its own line
immediately after the Example paragraph on the reviewed surface (plain-prose
body before `Appendix:` or `Sources:` for non-Anki notes, `Back:` before `END`
for Anki `Basic`, or `Extra:` before `END` by default for Anki `Cloze`, with
Cloze question-face placement after Definition only when explicitly confirmed
non-spoiling), leaving secondary diagrams in `Appendix:`. Moving an existing
`![[...]]` embed from `Appendix:` into `Back:` or `Extra:` without altering the
opening Definition sentence or Anki card model preserves both filename
alignment (no rename required) and the existing `<!--ID: ...-->` (treat it as a
normal synced update—no `DELETE`/recreate cycle—followed by an awaited
`scanVault()` and `verify_anki_notes` verification).

Verify useful parent and related links after a refocus; remove or replace
misleading relationships instead of preserving every old edge. Repair an
existing parent entry in place rather than adding a duplicate. Use the existing
source, link, and Anki checks for the chosen operation, and report what was
actually verified without implying a fresh whole-vault audit.

## Split Multi-Note Files

Create proposed child notes, rebuild aliases and links, then delete the original only after approval and Obsidian-aware preflight. When a child note is Anki-intended, create it through Obsidian app-context APIs, not direct filesystem path writes, before running the first Obsidian-to-Anki scan.

## Rehome Non-DAE Notes

Recommend a better home by default. Do not move the note automatically.

## Delete Notes

Delete only from an approved remediation plan or explicit per-note approval.
Before approval, report the target path, Anki status, backlinks, intended CLI
delete command, link cleanup plan, and whether deletion is permanent. Deleting
without the CLI `permanent` flag uses the vault's configured Obsidian
`trashOption`; check the running app and report whether that means system trash,
Obsidian `.trash`, or permanent deletion. Permanent delete requires a separate
explicit approval.

If a note contains `TARGET DECK`, `START`, `END`, `Basic`, `Cloze`, or
Obsidian-to-Anki identifiers, stop for an Anki-specific decision before deleting
or splitting it.

If an audit finding or review judgment raises `anki_yagni`, stop and ask whether
the card is worth memorizing for the learner's current use case. Do not remove
Anki markers, delete Anki cards, or keep the card by default. If the user chooses
to remove only the Anki card while keeping the Obsidian note, use the `DELETE`
marker and scan sequence, verify the old Anki note ID no longer resolves, then
promptly remove the ID-less `TARGET DECK`/`START`/`END` card block so a later
scan cannot recreate the card.

If the user approves deleting a note that has an Obsidian-to-Anki ID, do not
delete the Obsidian file first. Use this sequence exactly so the Anki note is
not orphaned:

1. Confirm Anki is open and AnkiConnect is reachable. Try
   `http://localhost:8765` if `http://127.0.0.1:8765` does not respond; some
   local AnkiConnect installs bind to one host name but not the other.
2. Add a standalone `DELETE` line immediately above the existing ID line, for
   example:

   ```markdown
   DELETE
   <!--ID: 1722884195648-->
   ```

3. Tell the user that the scan may update Obsidian-to-Anki plugin state files
   such as `.obsidian/plugins/obsidian-to-anki-plugin/data.json`.
4. Run the Obsidian-to-Anki vault scan in the running Obsidian app. When
   scanning from an app-context agent, prefer awaiting
   `app.plugins.plugins['obsidian-to-anki-plugin'].scanVault()` directly;
   command-dispatch helpers can return before existing Anki fields are updated.
5. Verify the Anki note ID no longer resolves in Anki and the `DELETE`/ID block
   was removed from the Obsidian note.
6. Delete the Obsidian note with Obsidian-aware tooling.

Delete the Obsidian note promptly after the successful scan. If an ID-less
`START`/`END` card block remains in the vault and a later scan runs, the plugin
can recreate the Anki card.

For an existing synced `Cloze` note, reducing or renumbering cloze deletions is
also an Anki replacement operation. Do not rely on a normal scan after editing:
removed cloze ordinals can leave stale Anki cards. Add `DELETE` above the
existing ID, run the awaited Obsidian-to-Anki vault scan, verify the old Anki note ID no
longer resolves and the note is ID-less, then force the plugin to rescan the
ID-less Obsidian note before recreating it. Either make a harmless app-context
content normalization or use the plugin's file-hash-cache clearing behavior; a
plain second scan can skip the unchanged ID-less file. Scan again to recreate
the Anki note. After recreation, verify the new ID is present and the number of
Anki cards equals the number of distinct current cloze ordinals. Do not delete
the Obsidian file for this cloze replacement case.

Changing a synced note between `Basic` and `Cloze` is also an Anki replacement
operation. A normal scan can leave the old Anki model and stale fields in place
even when the Obsidian block type has changed. Before changing the block type,
inspect the current Anki note model. If the model change is intentional, use the
delete-sync-recreate flow. If the existing model should remain, make the
Obsidian block match that model and verify deck, card count, model name, and a
representative field value after scanning.

If `Obsidian_to_Anki: Scan Vault` warns that a note ID from the vault does not
exist in Anki, recover based on the intended outcome. For a note that should
stay Anki-backed, remove only the stale `<!--ID: ...-->` marker through
Obsidian app-context tooling, scan again, and verify the newly written ID
resolves in Anki with the expected model, deck, card count, and representative
field content. For a note whose memorization value is uncertain, stop for a
learner decision instead of recreating the card automatically.

Do not add a `DELETE` marker for stale-ID repair. `DELETE` is for deleting a
real Anki note that still resolves; a stale ID means Anki already has no note
under that identifier. Removing only the stale ID lets Obsidian-to-Anki create a
fresh note while preserving the existing Obsidian card block.

## Audit Outputs

Timestamped audit reports, Bases, JSONL files, and manifests are immutable
historical artifacts by default. Remediation cleans live knowledge-graph files,
not prior audit outputs, unless the user explicitly asks for an audit artifact
correction. If an approved Obsidian-aware rename automatically updates
wikilinks inside audit reports, keep those mechanical link-maintenance changes.
Do not manually reverse Obsidian's automatic rename updates.

## Duplicate And Overlap Review

Flag candidates only. Do not auto-merge.

During autonomous audit-review batches, hold likely duplicate, overlap, or
Anki-YAGNI notes instead of forcing them to a clean score. Summarize each hold
at the batch checkpoint with the candidate note, the nearby overlapping note or
memorization concern, and the recommended user decision. Do not delete, merge,
remove Anki markers, or rewrite the held note until the learner approves the
specific outcome.

When the user asks the agent to use a long-running goal, loop, or autonomous
batch process to improve audit findings, maintain a durable held-decision
artifact in addition to chat summaries. For audit follow-up, that artifact is the
selected Markdown audit report: use its visible `Action taken` entries rather
than introducing a persistent external queue. Preserve the item numbers and
minimal action-identification markers. For work without an audit report, agree
on an appropriate durable artifact with the learner. Do not rely on chat history, goal state,
or checkpoint prose as the only record. The artifact must include each held
note link/path, hold reason, recommended decision, current status, and the next
action needed from the learner. Update it whenever a hold is added, resolved,
or intentionally deferred so pauses, crashes, and context compaction do not
erase the decision queue.
