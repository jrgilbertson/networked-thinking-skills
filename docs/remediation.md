# Remediation

Audit and remediation are separate phases. Audit recommendations do not mutate
notes. For installed-skill use, load source context from
`references/remediation-context.md` in the installed `atomic-note-audit` skill
root, and run the commands below from that root.

## Source context before proposals

Before proposing a note improvement, use **Source Evidence for Authoring and
Review** in the [shared remediation context](../shared/references/remediation-context.md).
Both skills use this guidance to connect relevant vault books, articles,
highlights, and learner synthesis with appropriate external evidence, preserve
attribution, and expose conflicts or gaps. Source reading remains read-only
until the normal mutation approvals are satisfied.

## Record selected audit outcomes

When work comes from an audit, use that Markdown report as the durable record of
held, declined, partial, and verified completed actions. Read it before resuming;
its item IDs remain stable even when rows move. Follow the installed
`references/audit-review-record.md` for outcome drafts and guarded publication.
The recorder changes no source notes/cards and calls no provider. Source/card
approval and verification below still apply. If an outcome write fails, inspect
the actual report and source/card state before any retry of the underlying work.

## Safety Gates

- Install the official Obsidian skills before mutation. Remediation requires
  `obsidian-cli`, `obsidian-markdown`, and `obsidian-bases` for vault-aware file
  edits, links, moves, and deletes.
- Use the actual Obsidian CLI binary for app-context commands. On current macOS
  installs this is often `obsidian-cli`, while `obsidian` may resolve to the GUI
  app binary and should not be used for CLI automation unless it is verified to
  print CLI help.
- Use a remediation plan with `plan_version`, `audit_run_id`, `mode`, and
  `operations`.
- Use dry-run manifests to validate a plan before execution:

```bash
python3 scripts/remediate_notes.py --plan /path/to/remediation-plan.json --manifest /tmp/networked-thinking-remediation/dry-run-manifest.json
```

- Destructive operations are `split`, `delete`, `rename`, and `move`. They
  require explicit approval on each operation and the destructive approval gate.
  The executable CLI flag for this gate is `--destructive-allowed`. This flag
  only permits destructive operations to pass plan validation and appear in the
  dry-run manifest; it does not apply changes to the vault:

```bash
python3 scripts/remediate_notes.py --plan /path/to/remediation-plan.json --manifest /tmp/networked-thinking-remediation/destructive-dry-run-manifest.json --destructive-allowed
```

- Split operations must include `delete_original: true` and approved
  `proposed_outputs` with `note_path` and `content` for each child note.
- Duplicate and overlap findings are review candidates only. Do not auto-merge
  notes.
- In autonomous audit-review batches, hold likely duplicate, overlap, or
  Anki-YAGNI notes instead of forcing them to a clean score. Summarize each hold
  at the batch checkpoint with the candidate note, the nearby overlapping note
  or memorization concern, and the recommended user decision. Do not delete,
  merge, remove Anki markers, or rewrite the held note until the learner
  approves the specific outcome.

## Execute Approved Edits

`--execute` applies a plan's `edit` operations to the vault. Every write goes
through the running Obsidian app; there is no filesystem fallback. It requires
`--vault`, and `--obsidian-binary` overrides the default `obsidian` when that
name resolves to the GUI app binary rather than the CLI:

```bash
python3 scripts/remediate_notes.py --plan /path/to/remediation-plan.json --manifest /tmp/networked-thinking-remediation/execute-manifest.json --execute --vault "My Vault" --obsidian-binary obsidian-cli
```

Execution is narrower than dry-run validation. `edit` is the only executable
operation, so a plan carrying any other operation writes nothing. Each
operation must state `approved: true`, even though `edit` passes dry-run
validation unapproved, and must carry `note_path`, `find`, `replace`, and a
positive `expected_occurrences`. The whole plan is checked before the first
write. `find` and `replace` are checked as a matched pair: `find` must carry a
control character, because that is the corruption being matched, and `replace`
must carry none, because it restores the literal backslash sequence. A
`replace` that still contains `find` is refused too, since it cannot repair.

Two gates then guard each note. Immediately before the write, the note's
current content must contain exactly `expected_occurrences` of `find`; a note
that changed since the plan was written is refused rather than repaired
blindly. Immediately after the write, the note is read back and must have the
matched string gone, no newly introduced decayed commands, no decayed command
concealed from the audit rather than repaired, and no change beyond the
replacement itself.

A failed gate halts the batch and leaves the completed writes in place. The
command then reports `dispatched_note=<path>` for each note it sent a write
for and `dispatched_note_count=<count>`, and the manifest records
`executed: true` with `dispatched_note_paths`. That list is the operator's
account of what to roll back. It names every note a write was sent for, including
one whose write may not have completed, so inspect each rather than assuming it
changed. On success the command prints `operation_count=` and
`dispatched_note_count=`.

## Obsidian CLI Routing

Run preflight before any vault mutation:

```bash
python3 scripts/preflight_obsidian.py --require-cli
```

For Claude Code installs, point preflight at Claude's skill directory:

```bash
python3 scripts/preflight_obsidian.py --require-cli --skills-root "$HOME/.claude/skills"
```

The default binary is `obsidian` (`DEFAULT_OBSIDIAN_BINARY` in
[`shared/scripts/obsidian_adapter.py`](../shared/scripts/obsidian_adapter.py)),
with automatic fallback to the app-bundled macOS `obsidian-cli` when `obsidian`
resolves to the macOS GUI binary. Override `--obsidian-binary` only when the
target environment uses a different executable for the official CLI:

```bash
python3 scripts/preflight_obsidian.py --require-cli --obsidian-binary /path/to/verified-obsidian-cli
```

Use the installed skill helper for app-context commands. It resolves the real
CLI binary, falls back to the app-bundled macOS `obsidian-cli`, and refuses the
macOS GUI binary when `obsidian` resolves to the wrong executable:

```bash
python3 scripts/obsidian_cli.py --vault "My Vault" eval code="app.vault.getFiles().length"
```

Verify the chosen binary against the running Obsidian app before relying on it:

```bash
type -a obsidian obsidian-cli
python3 scripts/obsidian_cli.py help
python3 scripts/obsidian_cli.py vault info=name
```

If `obsidian` resolves to the GUI app binary, use `obsidian-cli` or a verified
CLI shim instead. If `obsidian-cli` says it is unable to find Obsidian while the
app is running, check whether Obsidian owns the CLI socket:

```bash
lsof -U | grep .obsidian-cli.sock
```

When Obsidian owns `~/.obsidian-cli.sock` but the CLI still cannot attach from
Codex, rerun the Obsidian CLI command in an approved unsandboxed context. Do not
fall back to raw filesystem creates, moves, renames, deletes, Anki scans, or
link-sensitive edits.

Create atomic notes through Obsidian app-context APIs. Do not create notes with
direct filesystem path writes.

## Per-Note Destructive Dry Run

Before a destructive operation on one note, produce a human-readable dry-run
summary (target `note_path`, Anki status, backlinks, intended Obsidian CLI
command, link cleanup plan, and whether deletion is permanent) and obtain
explicit approval. If the note contains `TARGET DECK`, `START`, `END`, `Basic`,
`Cloze`, or Obsidian-to-Anki identifiers, stop and get an Anki-specific policy
before moving, splitting, or deleting it. The canonical operational rules live
in the [shared remediation context](../shared/references/remediation-context.md):

- **Deletion, `trashOption`, and Anki procedures:** Follow
  [Delete Notes](../shared/references/remediation-context.md#delete-notes) for
  per-note delete approval, `trashOption` and permanent-delete checks,
  `anki_yagni` stops, the `DELETE` + `scanVault()` deletion sequence, Cloze and
  `Basic`/`Cloze` replacement, and stale-ID repair.
- **Audit-output immutability:** Follow
  [Audit Outputs](../shared/references/remediation-context.md#audit-outputs)
  for keeping timestamped audit reports, Bases, JSONL files, and manifests
  immutable during remediation (while preserving automatic wikilink updates
  from approved Obsidian-aware renames).
- **In-place renames and splits:** Follow
  [Improve In Place](../shared/references/remediation-context.md#improve-in-place)
  and [Split Multi-Note Files](../shared/references/remediation-context.md#split-multi-note-files)
  for Obsidian-aware renames, automatic link-update checks, and child-note creation.

### Anki Sync Verification

After any sync-affecting Anki edit or stale-ID repair, prefer a JSON spec with
`verify_anki_notes.py` over ad hoc AnkiConnect probes. Choose
`representative_text` from rendered Anki field content; avoid snippets that
cross an Obsidian wikilink because Anki renders those as HTML:

```json
[
  {
    "note_path": "Atomic Notes/Example.md",
    "expected_model": "Basic",
    "expected_deck": "General",
    "expected_card_count": 1,
    "representative_text": "For example,"
  },
  {
    "note_path": "Atomic Notes/Reference Only.md",
    "anki": false
  }
]
```

```bash
python3 scripts/verify_anki_notes.py --vault /path/to/vault --spec /tmp/anki-verify.json
```

Do not treat a dry-run manifest or summary as permission to mutate the vault.
Approval must happen after the user sees the expected effects.

## Modes

- `improve-in-place`: Edit one DAE note while preserving its path unless a
  rename is separately approved.
- `split-multi-note`: Propose child notes, rebuild aliases and links, then
  delete the original only after approval and Obsidian-aware preflight. Create
  Anki-intended child notes through Obsidian app-context APIs before the first
  Obsidian-to-Anki scan; do not use direct filesystem path writes.
- `rehome-non-DAE`: Recommend a better home for source material or non-DAE
  notes. Do not move automatically.
- `link-parent`: Add or propose a structure-note link so the atomic note has a
  parent context.
- `mark-factual-risk`: Mark broad or high-risk claims for fact checking before
  treating them as reliable.
- `duplicate-overlap-review`: Compare candidate notes against related notes and
  decide whether to keep, rewrite, split, or manually merge.

## Minimal Plan Shape

```json
{
  "plan_version": "1.0.0",
  "audit_run_id": "baseline-YYYYMMDD",
  "mode": "improve-in-place",
  "operations": [
    {
      "operation": "edit",
      "note_path": "Atomic Notes/Example.md",
      "priority": "P1"
    }
  ]
}
```

Use `operation`, not the legacy `operation_type` key.
