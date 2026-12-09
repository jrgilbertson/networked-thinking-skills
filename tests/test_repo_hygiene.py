from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from shared.scripts import check_repo_hygiene as hygiene


ROOT = Path(__file__).resolve().parents[1]

MAC_HOME_SAMPLE = "/" + "Users" + "/example/vault"
LINUX_HOME_SAMPLE = "/" + "home" + "/example/vault"
WIN_HOME_SAMPLE = "C:" + "\\" + "Users" + "\\example\\vault"
TILDE_HOME_SAMPLE = "~" + "/private/notes.md"
ALLOWED_TILDE_SAMPLE = "~" + "/.example-tool.sock"


def _isolated_git_env() -> dict[str, str]:
    """Strip outer git hook env vars so temp-repo tests never touch the parent repo."""
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("GIT_") or key == "GIT_EXEC_PATH"
    }


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        env=_isolated_git_env(),
        capture_output=True,
        text=True,
        check=True,
    )


def _parse_lefthook_pre_commit_commands(text: str) -> dict[str, str]:
    """Parse `pre-commit.commands.<name>.run` entries from lefthook.yml using stdlib only."""
    commands: dict[str, str] = {}
    in_pre_commit = False
    commands_indent: int | None = None
    entry_indent: int | None = None
    current_command: str | None = None

    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))

        if indent == 0:
            in_pre_commit = stripped == "pre-commit:"
            commands_indent = None
            entry_indent = None
            current_command = None
            continue

        if not in_pre_commit:
            continue

        if commands_indent is None:
            if stripped == "commands:":
                commands_indent = indent
            continue

        if indent <= commands_indent:
            commands_indent = None
            entry_indent = None
            current_command = None
            continue

        if entry_indent is None:
            entry_indent = indent

        if indent == entry_indent:
            current_command = stripped[:-1].strip() if stripped.endswith(":") else None
            continue

        if current_command is not None and indent > entry_indent and stripped.startswith("run:"):
            run_cmd = stripped[4:].strip()
            if len(run_cmd) >= 2 and run_cmd[0] == run_cmd[-1] and run_cmd[0] in ('"', "'"):
                run_cmd = run_cmd[1:-1]
            commands[current_command] = run_cmd

    return commands


def _init_clean_repo(repo: Path) -> None:
    _git(repo, "init", "-q")
    (repo / "README.md").write_text("# Demo\n\nSee [Guide](docs/guide.md).\n", encoding="utf-8")
    (repo / "docs").mkdir(parents=True, exist_ok=True)
    (repo / "docs/guide.md").write_text("# Guide\n\nBack to [README](../README.md).\n", encoding="utf-8")
    skill_dir = repo / "skills/demo-skill"
    (skill_dir / "references").mkdir(parents=True, exist_ok=True)
    (skill_dir / "references/guide.md").write_text("# Skill Guide\n", encoding="utf-8")
    (skill_dir / "SKILL.md").write_text(
        "---\n"
        "name: demo-skill\n"
        "description: >\n"
        "  Use when verifying synthetic skill packaging rules.\n"
        "license: MIT\n"
        "compatibility: Python 3.11+\n"
        "metadata:\n"
        "  category: testing\n"
        "---\n\n"
        "# Demo skill\n\n"
        "Read [Skill guide](references/guide.md).\n",
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(
        repo,
        "-c",
        "user.name=Test Author",
        "-c",
        "user.email=test@example.com",
        "commit",
        "-q",
        "-m",
        "initial",
    )


class RepoHygieneLiveTest(unittest.TestCase):
    def test_live_repo_has_zero_hygiene_violations(self):
        violations = hygiene.check_repo_hygiene(ROOT)
        self.assertEqual(violations, [])

    def test_live_repo_cli_entrypoint_succeeds(self):
        result = subprocess.run(
            [sys.executable, "-m", "shared.scripts.check_repo_hygiene"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("repo_hygiene=ok", result.stdout)

    def test_gitignore_ignores_required_transient_paths(self):
        entries = {
            line.strip()
            for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        for prefix in hygiene.TRANSIENT_ARTIFACT_PREFIXES:
            with self.subTest(prefix=prefix):
                self.assertTrue(
                    prefix in entries or f"/{prefix}" in entries,
                    f".gitignore is missing {prefix!r} (or '/{prefix}')",
                )

    def test_lefthook_configures_hygiene_secrets_and_no_auto_install(self):
        text = (ROOT / "lefthook.yml").read_text(encoding="utf-8")
        self.assertIn("min_version: 2.1.10", text)
        self.assertIn("no_auto_install: true", text)

        pre_commit_commands = _parse_lefthook_pre_commit_commands(text)
        self.assertIn(
            "python3 -m shared.scripts.check_repo_hygiene",
            pre_commit_commands.get("repo-hygiene", ""),
        )
        self.assertEqual(
            pre_commit_commands.get("secrets"),
            "gitleaks dir --redact --no-banner --no-color .",
        )
        self.assertEqual(
            pre_commit_commands.get("secrets-staged"),
            "gitleaks git --pre-commit --staged --redact --no-banner --no-color .",
        )

        python_commands = {
            name: run_cmd
            for name, run_cmd in pre_commit_commands.items()
            if re.search(r"(?:^|\s)python3?(?:\s|$)", run_cmd)
        }
        for required in ("tests", "skill-artifacts", "repo-hygiene", "changelog-fragments"):
            self.assertIn(required, python_commands)
        self.assertNotIn("fixture-jsonl", pre_commit_commands)
        for name, run_cmd in python_commands.items():
            with self.subTest(command=name):
                self.assertTrue(
                    run_cmd.startswith("env PYTHONDONTWRITEBYTECODE=1 "),
                    f"pre-commit command {name!r} must suppress bytecode: {run_cmd!r}",
                )

    def test_ci_workflow_is_hardened_and_runs_hygiene_and_gitleaks(self):
        text = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
        self.assertNotIn("build-full-system", text)
        self.assertIn("permissions:\n  contents: read", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("python3 -m shared.scripts.check_repo_hygiene", text)
        self.assertIn("gitleaks", text)
        self.assertIn("dir --redact --no-banner --no-color .", text)


class RepoHygieneGuardrailTest(unittest.TestCase):
    def test_clean_temp_repo_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

    def test_ignores_inherited_git_hook_environment_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            (repo / "docs/leak.md").write_text(f"# Leak\n\n{MAC_HOME_SAMPLE}\n", encoding="utf-8")
            polluted_env = {
                "GIT_DIR": str(ROOT / ".git"),
                "GIT_WORK_TREE": str(ROOT),
                "GIT_INDEX_FILE": str(ROOT / ".git/index"),
            }
            with mock.patch.dict(os.environ, polluted_env, clear=False):
                violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("docs/leak.md" in v and "home-directory path" in v for v in violations),
                violations,
            )

    def test_rejects_local_home_directory_paths(self):
        samples = (
            ("macos", MAC_HOME_SAMPLE),
            ("linux", LINUX_HOME_SAMPLE),
            ("windows", WIN_HOME_SAMPLE),
            ("tilde", TILDE_HOME_SAMPLE),
        )
        for label, sample in samples:
            with self.subTest(kind=label), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _init_clean_repo(repo)
                (repo / "docs/leak.md").write_text(
                    f"# Notes\n\nPath: {sample}\n",
                    encoding="utf-8",
                )
                violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
                self.assertTrue(
                    any("docs/leak.md" in v and "home-directory path" in v for v in violations),
                    violations,
                )

    def test_allows_reviewed_home_path_and_rejects_unused_allowlist_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            (repo / "docs/socket.md").write_text(
                f"# Socket\n\nDefault socket: `{ALLOWED_TILDE_SAMPLE}`.\n",
                encoding="utf-8",
            )
            allowlist = {"docs/socket.md": frozenset({ALLOWED_TILDE_SAMPLE})}
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist=allowlist), [])

            stale_allowlist = {
                "docs/socket.md": frozenset({ALLOWED_TILDE_SAMPLE, TILDE_HOME_SAMPLE}),
            }
            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist=stale_allowlist)
            self.assertTrue(
                any("unused home-path allowlist entry" in v and TILDE_HOME_SAMPLE in v for v in violations),
                violations,
            )

    def test_rejects_home_path_in_staged_index_when_working_copy_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            leak_file = repo / "docs/leak.md"
            leak_text = f"# Notes\n\nPath: {MAC_HOME_SAMPLE}\n"
            leak_file.write_text(leak_text, encoding="utf-8")
            _git(repo, "add", "docs/leak.md")

            # Overwrite working copy with equal-length clean text without restaging.
            clean_text = f"# Notes\n\nPath: {'x' * len(MAC_HOME_SAMPLE)}\n"
            self.assertEqual(len(clean_text), len(leak_text))
            leak_file.write_text(clean_text, encoding="utf-8")

            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("docs/leak.md" in v and "staged" in v and "home-directory path" in v for v in violations),
                violations,
            )

            # Deleting the working copy while the leaked blob remains staged must still fail.
            leak_file.unlink()
            deleted_violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("docs/leak.md" in v and "staged" in v and "home-directory path" in v for v in deleted_violations),
                deleted_violations,
            )

            # Once the clean version is staged, hygiene passes.
            leak_file.write_text(clean_text, encoding="utf-8")
            _git(repo, "add", "docs/leak.md")
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

    def test_rejects_staged_markdown_and_skill_frontmatter_violations_when_fixed_only_in_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            skill_md = repo / "skills/demo-skill/SKILL.md"
            clean_skill_md = skill_md.read_text(encoding="utf-8")
            skill_md.write_text(
                "---\n"
                "name: demo-skill\n"
                "description: Valid description.\n"
                "author: unapproved\n"
                "---\n\n"
                "# Demo skill\n\n"
                "Read [Broken](references/missing.md).\n",
                encoding="utf-8",
            )
            _git(repo, "add", "skills/demo-skill/SKILL.md")

            # Restore clean working copy without restaging.
            skill_md.write_text(clean_skill_md, encoding="utf-8")

            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("skills/demo-skill/SKILL.md (staged)" in v and "non-canonical" in v for v in violations),
                violations,
            )
            self.assertTrue(
                any("skills/demo-skill/SKILL.md (staged)" in v and "references/missing.md" in v for v in violations),
                violations,
            )

            _git(repo, "add", "skills/demo-skill/SKILL.md")
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

    def test_does_not_duplicate_violations_when_staged_and_working_copy_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            leak_file = repo / "docs/leak.md"
            leak_file.write_text(f"# Notes\n\nPath: {LINUX_HOME_SAMPLE}\n", encoding="utf-8")
            _git(repo, "add", "docs/leak.md")

            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            matching = [v for v in violations if "docs/leak.md" in v and "home-directory path" in v]
            self.assertEqual(len(matching), 1, violations)

    def test_rejects_removed_and_ignored_link_target_even_when_present_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            _git(repo, "rm", "--cached", "-q", "skills/demo-skill/references/guide.md")
            (repo / ".gitignore").write_text("skills/demo-skill/references/guide.md\n", encoding="utf-8")
            _git(repo, "add", ".gitignore")
            self.assertTrue((repo / "skills/demo-skill/references/guide.md").is_file())

            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            matching = [
                v
                for v in violations
                if "skills/demo-skill/SKILL.md" in v and "references/guide.md" in v
            ]
            self.assertEqual(len(matching), 1, violations)

    def test_rejects_staged_markdown_linking_to_unstaged_file_until_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            (repo / "docs/new-note.md").write_text("# New note\n", encoding="utf-8")
            (repo / "docs/guide.md").write_text(
                "# Guide\n\nSee [New](new-note.md) and [README](../README.md).\n",
                encoding="utf-8",
            )
            _git(repo, "add", "docs/guide.md")

            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("docs/guide.md (staged)" in v and "new-note.md" in v for v in violations),
                violations,
            )

            _git(repo, "add", "docs/new-note.md")
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

    def test_allows_relative_directory_links_and_deduplicates_identical_broken_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            (repo / "README.md").write_text(
                "# Demo\n\nSee [Docs dir](docs/), [Docs](docs), and [Guide](docs/guide.md).\n",
                encoding="utf-8",
            )
            _git(repo, "add", "README.md")
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

            (repo / "README.md").write_text(
                "# Demo\n\nSee [Missing](docs/nope.md).\n",
                encoding="utf-8",
            )
            _git(repo, "add", "README.md")
            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            matching = [v for v in violations if "README.md" in v and "docs/nope.md" in v]
            self.assertEqual(len(matching), 1, violations)

    def test_rejects_tracked_transient_working_artifacts(self):
        transient_paths = (
            "docs/plans/2026-01-01-plan.md",
            "docs/brainstorms/idea.md",
            "docs/ideation/notes.md",
            "docs/dogfood-reports/run.md",
            "docs/reports/audit.md",
            "docs/pulse-reports/weekly.md",
            "docs/superpowers/spec.md",
            "plans/draft.md",
            "outputs/result.txt",
            "tmp/scratch.txt",
        )
        for rel_path in transient_paths:
            with self.subTest(path=rel_path), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _init_clean_repo(repo)
                target = repo / rel_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("# Transient\n", encoding="utf-8")
                _git(repo, "add", "-f", rel_path)
                violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
                self.assertTrue(
                    any(rel_path in v and "transient" in v for v in violations),
                    violations,
                )

    def test_rejects_disallowed_symlinks(self):
        for staged in (False, True):
            with self.subTest(staged=staged), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _init_clean_repo(repo)
                link_path = repo / "docs/linked-readme.md"
                os.symlink("../README.md", link_path)
                if staged:
                    _git(repo, "add", "docs/linked-readme.md")
                violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
                self.assertEqual(
                    sum(1 for v in violations if "docs/linked-readme.md" in v and "symlink" in v),
                    1,
                    violations,
                )

    def test_rejects_broken_relative_markdown_link_and_ignores_fences_and_external_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            (repo / "docs/guide.md").write_text(
                "# Guide\n\n"
                "External [site](https://example.com/nope), "
                "[mail](mailto:test@example.com), "
                "[anchor](#guide), "
                "[![Badge](https://example.com/badge.svg)](../README.md), "
                "[`code`](../README.md).\n\n"
                "```markdown\n"
                "[Fenced missing](does-not-exist.md)\n"
                "```\n\n"
                "Inline `[code missing](also-missing.md)`.\n",
                encoding="utf-8",
            )
            self.assertEqual(hygiene.check_repo_hygiene(repo, home_path_allowlist={}), [])

            (repo / "docs/guide.md").write_text(
                "# Guide\n\n"
                "See [Broken](missing-doc.md) and "
                "[![Badge](https://example.com/badge.svg)](missing-target.md).\n",
                encoding="utf-8",
            )
            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("docs/guide.md" in v and "missing-doc.md" in v for v in violations),
                violations,
            )
            self.assertTrue(
                any("docs/guide.md" in v and "missing-target.md" in v for v in violations),
                violations,
            )

    def test_rejects_cross_skill_and_repo_root_relative_links_inside_skill(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            other_skill = repo / "skills/other-skill"
            other_skill.mkdir(parents=True, exist_ok=True)
            (other_skill / "SKILL.md").write_text(
                "---\n"
                "name: other-skill\n"
                "description: Use for testing cross-skill link boundaries.\n"
                "---\n\n"
                "# Other skill\n",
                encoding="utf-8",
            )
            (repo / "skills/demo-skill/references/guide.md").write_text(
                "# Skill Guide\n\n"
                "Cross-skill [other](../../other-skill/SKILL.md)\n"
                "Repo-root [readme](../../../README.md)\n",
                encoding="utf-8",
            )
            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertTrue(
                any("../../other-skill/SKILL.md" in v and "escapes skills/demo-skill/" in v for v in violations),
                violations,
            )
            self.assertTrue(
                any("../../../README.md" in v and "escapes skills/demo-skill/" in v for v in violations),
                violations,
            )

    def test_rejects_multi_level_skill_md_file_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _init_clean_repo(repo)
            nested_ref = repo / "skills/demo-skill/references/nested/deep.md"
            nested_ref.parent.mkdir(parents=True, exist_ok=True)
            nested_ref.write_text("# Deep\n", encoding="utf-8")
            (repo / "skills/demo-skill/SKILL.md").write_text(
                "---\n"
                "name: demo-skill\n"
                "description: Use when verifying skill reference depth.\n"
                "---\n\n"
                "# Demo skill\n\n"
                "Read [Deep](./references/nested/deep.md) and run `scripts/sub/tool.py`.\n",
                encoding="utf-8",
            )
            violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
            self.assertEqual(
                sum(1 for v in violations if "references/nested/deep.md" in v and "one directory level" in v),
                1,
                violations,
            )
            self.assertTrue(
                any("scripts/sub/tool.py" in v and "one directory level" in v for v in violations),
                violations,
            )

    def test_rejects_invalid_skill_frontmatter(self):
        cases = (
            (
                "missing_frontmatter",
                "# No frontmatter\n",
                "missing YAML frontmatter",
            ),
            (
                "name_mismatch",
                "---\nname: wrong-name\ndescription: Valid description.\n---\n\n# Body\n",
                "frontmatter name",
            ),
            (
                "missing_description",
                "---\nname: demo-skill\n---\n\n# Body\n",
                "description",
            ),
            (
                "description_too_long",
                f"---\nname: demo-skill\ndescription: {'x' * 1025}\n---\n\n# Body\n",
                "1024",
            ),
            (
                "non_canonical_field",
                "---\nname: demo-skill\ndescription: Valid.\nauthor: someone\n---\n\n# Body\n",
                "non-canonical",
            ),
        )
        for label, content, expected in cases:
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp)
                _init_clean_repo(repo)
                (repo / "skills/demo-skill/SKILL.md").write_text(content, encoding="utf-8")
                violations = hygiene.check_repo_hygiene(repo, home_path_allowlist={})
                self.assertTrue(
                    any(expected in v for v in violations),
                    violations,
                )


if __name__ == "__main__":
    unittest.main()
