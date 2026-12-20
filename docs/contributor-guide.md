# Contributor Guide

Keep changes small, verified, and synthetic. Never commit real vault notes or
private user material. Tests, examples, and golden outputs must use synthetic
fixtures only.

## Development Loop

- Run tests before and after behavior changes.
- Update docs when behavior, schemas, prompts, or install paths change.
- Add notable changelog entries as fragments under `changelog.d/` instead of
  editing [`CHANGELOG.md`](../CHANGELOG.md) directly; see
  [`changelog.d/README.md`](../changelog.d/README.md) for naming and rollup commands.
- Keep generated fixture outputs deterministic when they are committed.
- Stage only intentional files. Ignore local caches such as `__pycache__`.
- `uv.lock` is ignored intentionally. Use the documented `lefthook`/`python3`
  checks as the repo validation contract; ad hoc `uv run` commands may create
  a local lockfile.

## Required Checks

```bash
lefthook run pre-commit --force --no-auto-install
```

Run any added doc-specific tests with the same change.

## Regression Checks

Start from an observed failure. Fix it at the appropriate layer, then choose
the cheapest reliable regression check. A skill change does not require a
behavioral eval by default. Tests and lint rules can check objective conditions;
hooks run or enforce checks.

Behavioral evals measure model-driven behavior and can use code assertions,
human review, or LLM judges. Use Promptfoo for repeatable model runs and reuse
deterministic helpers for grading. Add human judgment where code cannot reliably
grade the result, and validate any LLM judge against human labels before
trusting it. Preserve the actual inputs, outputs, and grading evidence so a
result can be inspected and reproduced. See
[Hamel's evals FAQ](https://hamel.dev/blog/posts/evals-faq/).

Get explicit approval before running evals or batch model runs. Automated tests
mock model calls. The vault-audit judgment collector is runtime functionality,
separate from the behavioral eval harness.

## Versioning

Use standard PEP 621 SemVer in [`pyproject.toml`](../pyproject.toml) (`[project].version`, synced with `.codex-plugin/plugin.json` and `.claude-plugin/plugin.json`) for package releases and install compatibility.

Inventory rows, model judgments, audit rows, and run manifests are temporary audit data.
Their schemas reject unknown fields (`additionalProperties: false`).

- `FORMAT_VERSION = "1.0.0"` in `shared/scripts/audit_review_report.py` governs the published Markdown report and its hidden ID markers.
- Each inventory row, stored judgment, and audit row carries a `contract_digest`.
  `compute_contract_digest()` in `shared/scripts/model_contract.py` hashes normalized
  doctrine and rubric text, finding specifications, DAE scoring rules, the rendered
  prompt, and batch instructions. A change to those inputs invalidates cached judgments.

## Privacy

- Do not add real Obsidian vault notes, names, highlights, meeting notes, or
  attachments.
- Do not paste private note content into tests, fixtures, issue examples, or
  docs.
- Private vault audits may inform calibration, but public tests, fixtures,
  docs, rubrics, prompts, thresholds, and examples must remain reusable and
  synthetic rather than personalized to one vault.
- Use `shared.scripts.make_fixture_vault` and `tests/fixtures/tiny-vault` for
  examples.
- Keep golden outputs under `tests/golden` synthetic and reproducible.

## Model-led audit contracts

Model-led audits use unscored inventory as the default review input and publish one recommendation-first Markdown report with report-only recovery, stable item/action identity, visible outcome history, and guarded direct-directory publication (hidden markers are limited to IDs and format information).
When upgrading, start with a fresh working directory and regenerate the inventory.
Custom runners must omit `schema_version` from their responses. The collector rejects
that extra field in both new and saved judgments. See [release history](../CHANGELOG.md).

Test both the default layout and the [folder flags](audit-workflow.md#folder-locations)
an agent would pass from a vault guide. Repeat `--output-folder` when refreshing
a report in a custom folder.

Canonical runtime changes belong under `shared/`; update the sync manifest when adding files and regenerate the installable skill.
`test_model_led_install.py` executes the current CLI chain from a copied skill with no repository imports or real provider call and verifies byte-identical `contract_digest` and `cache_key` parity against `shared/`.
`test_model_led_reporting.py` protects the plain Markdown hierarchy, links, coverage and small action queue against synthetic fixtures and `tests/golden/fixture-model-led-report.md`.

## Portable audit package checks

Keep the skill entrypoint focused on the reusable job, with conditional details in
package-local references and no research appendix. Declare actual environment
dependencies, bundle required helpers, and preserve one owner for each rule.
Run `skills-ref validate skills/atomic-note-audit` from a trusted available install;
if unavailable, inspect frontmatter, name-directory match, local links, and declared
dependencies directly and report that limitation. Run copied helpers outside the
checkout against synthetic filesystem fixtures. Node runs the generated publisher
JavaScript against a simulated app; no app vault is created or opened by tests.
A simulated app pass is not an actual Obsidian-rendering check.
