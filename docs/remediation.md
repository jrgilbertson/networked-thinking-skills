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

## Approve and verify changes

1. Preview the exact changes to each note, including any new paths, links,
   or cards. For a split, move, rename, or deletion, follow the
   [per-note destructive dry run](#per-note-destructive-dry-run) below.
2. Get the owner's explicit approval for each change. Keep duplicate, overlap,
   and Anki utility decisions on hold until the learner decides. Follow
   [Duplicate and Overlap Review](../shared/references/remediation-context.md#duplicate-and-overlap-review)
   to record them.
3. Run [Obsidian CLI preflight](#obsidian-cli-routing). Use the official
   `obsidian-cli`, `obsidian-markdown`, and `obsidian-bases` skills. Immediately
   before writing, read the note again in Obsidian. If the approved text,
   paths, or affected links have changed, stop and get approval for the
   revised preview.
4. Apply the approved change through the running Obsidian app. Read back the
   result and verify the content, paths, links, and any affected cards before
   recording completion. If verification fails, stop and inspect the actual
   state before retrying.

## Decayed-LaTeX Repair Script

Use `scripts/remediate_notes.py` only to restore LaTeX commands that turned
into control characters. It **writes immediately** through Obsidian using
base64 to protect backslashes. Preview the path, exact match, replacement,
and count for each repair. Set `approved` to `true` only after the owner
approves that repair.

Save the JSON array as `repairs.json` in a private working directory. Each
entry needs each of these five keys exactly once.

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

In JSON, `\t` in the match means a tab. The double backslash in the
replacement restores a literal `\times`. Include enough surrounding text to
identify the intended formula. A matching count alone cannot identify it.

```bash
python3 scripts/remediate_notes.py --spec repairs.json --vault "My Vault"
```

Pass `--obsidian-binary obsidian-cli` if needed. The helper validates the
whole array before reading a note. Use vault-relative Markdown paths without
control characters or line breaks. Counts must be positive integers. Each replacement must restore
only the decayed commands. Before each write it checks the current count and
rejects a command that runs into another letter, such as a newline and
`eq` at the start of a line that reads `equation`. If the note changes
between this check and the write, Obsidian refuses the repair.
Afterward it reads back the note and stops if the match remains,
another decayed command was hidden or introduced, or any other text changed.

On success, stdout reports `operation_count=` and `dispatched_note_count=`.
A failure or interruption leaves earlier writes in place. The helper reports
each distinct `dispatched_note=<path>` and `dispatched_note_count=` on stderr,
falling back to stdout. Capture stderr separately when piping output. Inspect
every listed note before retrying or rolling back, including the last one,
whose write may be incomplete.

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
