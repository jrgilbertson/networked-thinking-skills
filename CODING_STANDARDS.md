# Coding Standards

Repository-specific rules for Python helpers in `shared/scripts/`, synced skill copies
in `skills/`, and tests in `tests/`.

## Python Runtime And Packaging

- Target Python 3.11+ stdlib only (`requires-python = ">=3.11"`, `dependencies = []`
  in `pyproject.toml`); add no third-party runtime packages.
- Start every non-empty module in `shared/scripts/` with
  `from __future__ import annotations`.
- CLI entrypoints return an `int` exit code from `main(...)`, write errors to
  `sys.stderr`, and exit via `raise SystemExit(main())`.

## Canonical Shared Source And Skill Isolation

- Edit generated references, schemas, and scripts only under `shared/`, never in
  checked-in `skills/` copies. Update `ARTIFACT_SPECS` in
  `shared/scripts/sync_skill_artifacts.py` for added or moved files, then run
  `python3 -m shared.scripts.sync_skill_artifacts` and verify with `--check`.
- `sync_skill_artifacts.py` rewrites `from/import shared.scripts.` to sibling imports
  and fails on stale `shared/`, `shared.scripts`, `from shared`, `import shared`, or
  `../shared` references in generated skill files.
- Scripts in smaller skills (`atomic-note`: `obsidian_adapter.py`, `obsidian_cli.py`,
  `verify_anki_notes.py`) may import only stdlib modules and peers in their own
  `ARTIFACT_SPECS` slice so standalone installs run outside this repo (`PYTHONPATH=""`).

## Obsidian App-Context And Vault Safety

- Never substitute raw filesystem reads or writes for app-required Obsidian operations
  (`ObsidianAdapter`, `obsidian_cli.py`, `publish_audit_report.py`, app-context
  `inventory_vault`).
- Pass `obsidian eval` payloads as base64-encoded JSON (`_eval_code`,
  `decode_eval_base64_output` in `obsidian_adapter.py`; `build_publish_code` in
  `publish_audit_report.py`) so shell quotes and Obsidian CLI `\t`/`\n` escape decoding
  cannot corrupt Markdown, YAML, or LaTeX.
- Keep folder defaults in the scripts that use them. Agents pass custom paths
  from the vault guide via the [audit flags](docs/audit-workflow.md#folder-locations).
  Reject empty, `.`, and `..` segments, backslashes, colons, and ASCII controls
  in folder overrides. Verify the exact report folder on every publication.
- Reject absolute paths, `..` segments, backslashes (`\`), and symlinks whose
  `.resolve()` escapes `vault.resolve()` (`is_relative_to`, as in `source_path` in
  `shared/scripts/audit_inventory.py`).
- Resolve collector-owned paths (`vault_root`, `--raw-dir`) before invoking subprocesses
  with `cwd=vault_root` (`collect_model_judgments.py`) so relative paths never drift
  into the vault.

## Contracts, Schemas, And Runners

- Keep package SemVer in `[project].version` in `pyproject.toml` and the published
  Markdown report format in `FORMAT_VERSION = "1.0.0"` (`audit_review_report.py`).
- Inventory rows, model judgments, audit rows, and run manifests are temporary.
  Keep their schemas strict (`additionalProperties: false`). The three per-note
  objects carry `contract_digest`, a lazy SHA-256 from `compute_contract_digest()`
  in `model_contract.py` that invalidates cached judgments when guidance changes.
- Validate JSON inputs strictly with `_require_keys` and `_reject_extra_keys`
  (`schema_validation.py`, `model_contract.py`), using `type(value) is int` so booleans
  never pass as integers.
- Keep runner adapters behind `AgentRunner` in `collect_model_judgments.py`. Separate
  non-retryable invocation errors (`RunnerInvocationError`) from retryable model drift
  (`RETRYABLE_BATCH_ERRORS`: `ValidationError`, `subprocess.TimeoutExpired`), and
  reject runner-specific flags on incompatible runners.
- Serialize JSON/JSONL artifacts with `sort_keys=True` (`indent=2` for manifests and
  status files) for reproducible output. The only golden file is the Markdown
  report at `tests/golden/fixture-model-led-report.md`.

## Tests And Synthetic Fixtures

- Use stdlib `unittest` and synthetic fixtures only (`shared.scripts.make_fixture_vault`,
  `tests/fixtures/tiny-vault`); never open a real Obsidian vault or commit private data.
- Mock all model runners, Obsidian app calls (e.g. the simulated Node app harness in
  `tests/test_model_led_install.py`), and AnkiConnect clients in automated tests.
- Verify changes with `lefthook run pre-commit --force --no-auto-install`.
