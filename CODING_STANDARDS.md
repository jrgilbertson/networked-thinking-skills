# Coding Standards

Repository-specific rules for Python helpers in `shared/scripts/`, synced skill copies
in `skills/`, and tests in `tests/`.

## Python Runtime And Packaging

- Target Python 3.11+ stdlib only (`requires-python = ">=3.11"`, `dependencies = []`
  in `pyproject.toml`); add no third-party runtime packages.
- Start every non-empty module in `shared/scripts/` with
  `from __future__ import annotations`.
- CLI entrypoints return an `int` from `main(...)` (accepting
  `argv: list[str] | None = None` for `argparse` CLIs), write errors to `sys.stderr`,
  and exit via `raise SystemExit(main())`.

## Canonical Shared Source And Skill Isolation

- Edit generated references, schemas, and scripts only under `shared/`, never in
  checked-in `skills/` copies. Update `ARTIFACT_SPECS` in
  `shared/scripts/sync_skill_artifacts.py` for added or moved files, then run
  `python3 -m shared.scripts.sync_skill_artifacts` and verify with `--check`.
- `sync_skill_artifacts.py` rewrites `from/import shared.scripts.` to sibling imports
  and fails on stale `shared/`, `shared.scripts`, `from shared`, `import shared`, or
  `../shared` references in generated skill files.
- Scripts in smaller skills (`atomic-note`: `obsidian_adapter.py`, `obsidian_cli.py`,
  `verify_anki_notes.py`; `managing-obsidian-tasks`: `obsidian_adapter.py`,
  `obsidian_cli.py`) may import only stdlib modules and peers in their own
  `ARTIFACT_SPECS` slice so standalone installs run outside this repo (`PYTHONPATH=""`).

## Obsidian App-Context And Vault Safety

- Never substitute raw filesystem reads or writes for app-required Obsidian operations
  (`ObsidianAdapter`, `obsidian_cli.py`, `publish_audit_report.py`, app-context
  `inventory_vault`).
- Pass `obsidian eval` payloads as base64-encoded JSON (`_eval_code`,
  `decode_eval_base64_output` in `obsidian_adapter.py`; `build_publish_code` in
  `publish_audit_report.py`) so shell quotes and Obsidian CLI `\t`/`\n` escape decoding
  cannot corrupt Markdown, YAML, or LaTeX.
- Reject absolute paths, `..` segments, backslashes (`\`), and symlinks whose
  `.resolve()` escapes `vault.resolve()` (`is_relative_to`, as in `source_path` in
  `audit_inventory.py` and `_resolve_note_path` in `collect_model_judgments.py`).
- Resolve collector-owned paths (`vault_root`, `--raw-dir`) before invoking subprocesses
  with `cwd=vault_root` (`collect_model_judgments.py`) so relative paths never drift
  into the vault.

## Contracts, Schemas, And Runners

- Treat every version in `pyproject.toml` (`version`, `schema_version`,
  `doctrine_version`, `rubric_version`, `prompt_version`, `inventory_schema_version`,
  `model_judgment_schema_version`, `report_format_version`) as an independent SemVer
  contract; bump only what changed, keep historical readers working, and never rewrite
  stored audits.
- Validate JSON inputs strictly with `_require_keys` and `_reject_extra_keys`
  (`schema_validation.py`, `model_contract.py`), using `type(value) is int` so booleans
  never pass as integers.
- Keep runner adapters behind `AgentRunner` in `collect_model_judgments.py`. Separate
  non-retryable invocation errors (`RunnerInvocationError`) from retryable model drift
  (`RETRYABLE_BATCH_ERRORS`: `ValidationError`, `subprocess.TimeoutExpired`), and
  reject runner-specific flags on incompatible runners.
- Serialize JSON/JSONL artifacts with `sort_keys=True` (`indent=2` for manifests and
  status files) so `tests/golden/` outputs stay deterministic.

## Tests And Synthetic Fixtures

- Use stdlib `unittest` and synthetic fixtures only (`shared.scripts.make_fixture_vault`,
  `tests/fixtures/tiny-vault`); never open a real Obsidian vault or commit private data.
- Mock all model runners, Obsidian app calls (e.g. the simulated Node app harness in
  `tests/test_model_led_install.py`), and AnkiConnect clients in automated tests.
- Verify changes with `lefthook run pre-commit --force --no-auto-install`.
