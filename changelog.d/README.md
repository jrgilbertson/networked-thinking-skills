# Changelog Fragments

Add one fragment file per pull request here instead of editing [`CHANGELOG.md`](../CHANGELOG.md) directly. Keeping entries in separate files prevents rebase and merge conflicts under `## [Unreleased]`.

## File Naming

Name each fragment `<slug>.<section>.md`:

- `<slug>`: lowercase letters, digits, hyphens, or underscores (`[a-z0-9][a-z0-9_-]*`), such as `82-changelog-fragments`.
- `<section>`: one of the six [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) section names:
  - `added` -> `### Added`
  - `changed` -> `### Changed`
  - `deprecated` -> `### Deprecated`
  - `removed` -> `### Removed`
  - `fixed` -> `### Fixed`
  - `security` -> `### Security`

Only `README.md` and valid `<slug>.<section>.md` regular UTF-8 files are allowed in this directory. Symlinks and subdirectories are rejected.

## Fragment Content

Start each fragment with a `- ` bullet line. Wrap multi-line bullets with two-space continuation lines. Do not include `##` or `###` (or any other Markdown) headings inside a fragment — the rollup script supplies the section heading from the filename.

Example (`changelog.d/82-changelog-fragments.added.md`):

```markdown
- Add `changelog.d/` fragment workflow and `shared/scripts/changelog_rollup.py`
  to prevent `CHANGELOG.md` merge conflicts.
```

## Rollup Commands

Run [`shared/scripts/changelog_rollup.py`](../shared/scripts/changelog_rollup.py) from the repository root:

```bash
# Validate fragments without writing (runs in pre-commit and CI)
python3 -m shared.scripts.changelog_rollup --check

# Preview the merged CHANGELOG.md output without modifying files
python3 -m shared.scripts.changelog_rollup --dry-run

# Merge fragments into ## [Unreleased] and delete rolled-up fragments
python3 -m shared.scripts.changelog_rollup

# Roll fragments into a release heading (creates ## [<version>] - YYYY-MM-DD or appends to an existing one)
python3 -m shared.scripts.changelog_rollup --release 0.5.0
```
