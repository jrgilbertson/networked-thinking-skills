# AGENTS.md

Canonical project instructions for agents in this repo (Claude Code, Codex, Antigravity).

## Project Context

This public repo packages three standalone Obsidian skills and Python helpers for
Networked Thinking: `skills/atomic-note`, `skills/atomic-note-audit`, and
`skills/managing-obsidian-tasks`.

- Start with read-only audits before remediation; remediation can edit, split, relink,
  move, or delete vault files.
- Use Obsidian-aware tooling (`obsidian_cli.py`, `ObsidianAdapter`, or the official
  Obsidian CLI) for app-context operations; never fall back to raw filesystem I/O.
- Get user approval before live evals or batch model runs; tests mock model/app calls.

## Source Of Truth

- `shared/` is canonical for generated references, schemas, and scripts; edit those only
  under `shared/`, never in generated copies under `skills/atomic-note`,
  `skills/atomic-note-audit`, or `skills/managing-obsidian-tasks`.
- After editing `shared/`, sync with `python3 -m shared.scripts.sync_skill_artifacts`
  and verify with `--check`.
- Recommend installing `atomic-note` and `atomic-note-audit` together for full
  authoring-plus-audit workflows.

## Reference Docs

- [CODING_STANDARDS.md](CODING_STANDARDS.md): Python stdlib, skill import isolation, Obsidian
  transport/path safety, schema/runner contracts, synthetic tests; read before editing code.
- [docs/contributor-guide.md](docs/contributor-guide.md): dev loop, eval gate, SemVer contracts,
  privacy policy, package checks; read before changing contracts, evals, or docs.
- [CONCEPTS.md](CONCEPTS.md): shared domain vocabulary; read when orienting to terms.
- [docs/solutions/](docs/solutions/): documented fixes, conventions, and patterns
  (`module`, `tags`, `problem_type`); search before changing documented areas.

## Private and generated artifacts

- Never commit real Obsidian vault notes, attachments, or private user material; keep
  public tests, fixtures, examples, and goldens synthetic.
- Write generated user or audit outputs (raw prompts, runner logs, evidence, draft
  reports) to per-run temporary directories outside this working directory.
- Inspect `git status` and untracked paths before staging or committing to confirm no
  private, personal, or vault-derived material is included.

## Working artifacts

- Keep plans, brainstorms, ideation notes, and local reports in `.gitignore`-d transient
  paths (`/docs/plans/`, `/docs/brainstorms/`, `/docs/reports/`, etc.), never committed.

## Verification

```bash
lefthook run pre-commit --force --no-auto-install
```
