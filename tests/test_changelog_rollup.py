from __future__ import annotations

from datetime import date
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

from shared.scripts import changelog_rollup as rollup
from shared.scripts.sync_skill_artifacts import ARTIFACT_SPECS


ROOT = Path(__file__).resolve().parents[1]

SAMPLE_CHANGELOG = textwrap.dedent(
    """\
    # Changelog

    All notable changes to this project are documented here.

    ## [Unreleased]

    ### Added

    - Existing added item.

    ### Fixed

    - Existing fixed item.

    ## [0.1.0] - 2026-06-05

    ### Added

    - Initial release.
    """
)


def _write_fixture(
    root: Path,
    *,
    changelog_text: str = SAMPLE_CHANGELOG,
    fragments: dict[str, str] | None = None,
    include_readme: bool = True,
) -> tuple[Path, Path]:
    fragments_dir = root / "changelog.d"
    fragments_dir.mkdir(parents=True, exist_ok=True)
    if include_readme:
        (fragments_dir / "README.md").write_text("# Changelog fragments\n", encoding="utf-8")
    for name, body in (fragments or {}).items():
        (fragments_dir / name).write_text(body, encoding="utf-8")
    changelog_path = root / "CHANGELOG.md"
    changelog_path.write_text(changelog_text, encoding="utf-8")
    return fragments_dir, changelog_path


def _run_main(*argv: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with mock.patch.object(sys, "stdout", stdout), mock.patch.object(sys, "stderr", stderr):
        code = rollup.main(list(argv))
    return code, stdout.getvalue(), stderr.getvalue()


class ChangelogRollupCheckTest(unittest.TestCase):
    def test_check_passes_when_fragments_dir_has_only_readme_or_is_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fragments_dir, _ = _write_fixture(root)

            code, out, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertIn("changelog_fragments=ok", out)

            (fragments_dir / "README.md").unlink()
            code, out, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
            self.assertEqual(code, 0, err)
            self.assertIn("changelog_fragments=ok", out)

    def test_check_accepts_all_valid_sections_and_multiline_bullets(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fragments = {
                "01-add.added.md": "- Add fragment validation.\n  With a wrapped continuation line.\n",
                "02-change.changed.md": "- Update `## [Unreleased]` rollup ordering.\n",
                "03-deprecate.deprecated.md": "- Deprecate manual edits.\n",
                "04-remove.removed.md": "- Remove legacy helper.\n",
                "05-fix.fixed.md": "- Fix edge case for issue\n  #82 cleanly.\n",
                "06_sec.security.md": "- Reject symlinks during rollup.\n- Guard non-regular entries.\n",
            }
            fragments_dir, changelog_path = _write_fixture(root, fragments=fragments)
            before_changelog = changelog_path.read_text(encoding="utf-8")

            code, out, err = _run_main("--check", "--fragments-dir", str(fragments_dir))

            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertIn("count=6", out)
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), before_changelog)
            for name in fragments:
                self.assertTrue((fragments_dir / name).exists())

    def test_check_rejects_malformed_filenames_and_unknown_sections(self):
        invalid_names = (
            "added.md",
            "82-feature.md",
            "82.extra.added.md",
            "82-feature.unknown.md",
            "82-feature.Added.md",
            "82-feature.added.txt",
            "UPPER.added.md",
            ".hidden.added.md",
            "-leading-dash.added.md",
        )
        for bad_name in invalid_names:
            with self.subTest(filename=bad_name), tempfile.TemporaryDirectory() as tmp:
                fragments_dir, _ = _write_fixture(Path(tmp), fragments={bad_name: "- Valid bullet.\n"})

                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))

                self.assertEqual(code, 1)
                self.assertIn(bad_name, err)

    def test_check_rejects_empty_non_bullet_and_heading_fragments(self):
        invalid_bodies = {
            "empty": "",
            "whitespace": "   \n\n",
            "plain_paragraph": "Added a feature without a bullet.\n",
            "indented_bullet": "  - Indented first line.\n",
            "leading_blank_line": "\n- Bullet after blank line.\n",
            "bare_dash": "-   \n",
            "h2_heading": "- Bullet.\n\n## [0.5.0]\n",
            "h3_heading": "### Added\n\n- Bullet.\n",
            "h3_mid_fragment": "- First bullet.\n### Fixed\n- Second bullet.\n",
            "h1_heading": "- First bullet.\n# Top heading\n",
        }
        for label, body in invalid_bodies.items():
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                fragments_dir, _ = _write_fixture(
                    Path(tmp),
                    fragments={"82-sample.added.md": body},
                )

                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))

                self.assertEqual(code, 1)
                self.assertIn("82-sample.added.md", err)

    def test_check_rejects_invalid_utf8_fragment(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, _ = _write_fixture(Path(tmp))
            (fragments_dir / "82-binary.added.md").write_bytes(b"\xff\xfe- bad\n")

            code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))

            self.assertEqual(code, 1)
            self.assertIn("82-binary.added.md", err)
            self.assertIn("UTF-8", err)

    def test_check_rejects_symlinks_and_non_regular_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / "outside.md"
            outside.write_text("- External content.\n", encoding="utf-8")

            with self.subTest(case="symlinked_fragment"):
                fragments_dir = root / "case1"
                fragments_dir.mkdir()
                os.symlink(outside, fragments_dir / "82-link.added.md")
                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("symlink", err.lower())

            with self.subTest(case="dangling_symlink"):
                fragments_dir = root / "case2"
                fragments_dir.mkdir()
                os.symlink(root / "missing.md", fragments_dir / "82-broken.added.md")
                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("symlink", err.lower())

            with self.subTest(case="symlinked_readme"):
                fragments_dir = root / "case3"
                fragments_dir.mkdir()
                os.symlink(outside, fragments_dir / "README.md")
                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("symlink", err.lower())

            with self.subTest(case="symlinked_fragments_dir"):
                real_dir = root / "real_dir"
                real_dir.mkdir()
                link_dir = root / "link_dir"
                os.symlink(real_dir, link_dir)
                code, _, err = _run_main("--check", "--fragments-dir", str(link_dir))
                self.assertEqual(code, 1)
                self.assertIn("symlink", err.lower())

            with self.subTest(case="subdirectory_inside_fragments_dir"):
                fragments_dir = root / "case5"
                (fragments_dir / "nested").mkdir(parents=True)
                code, _, err = _run_main("--check", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("non-regular", err.lower())

            with self.subTest(case="dot_fragments_dir_error_label"):
                fragments_dir = root / "case6"
                fragments_dir.mkdir()
                os.symlink(outside, fragments_dir / "82-dot.added.md")
                env = {**os.environ, "PYTHONPATH": str(ROOT)}
                proc = subprocess.run(
                    [sys.executable, "-m", "shared.scripts.changelog_rollup", "--check", "--fragments-dir", "."],
                    cwd=fragments_dir,
                    env=env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 1)
                self.assertIn("symlinks are not allowed in .", proc.stderr)
                self.assertNotIn("in /", proc.stderr)


class ChangelogRollupMergeTest(unittest.TestCase):
    def test_dry_run_prints_merged_changelog_without_writing_or_deleting(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                fragments={
                    "20-second.added.md": "- Second new feature.\n",
                    "10-first.added.md": "- First new feature.\n",
                    "15-change.changed.md": "- Updated workflow.\n",
                },
            )
            original = changelog_path.read_text(encoding="utf-8")

            code, out, err = _run_main(
                "--dry-run",
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), original)
            self.assertTrue((fragments_dir / "10-first.added.md").exists())
            self.assertTrue((fragments_dir / "20-second.added.md").exists())
            self.assertTrue((fragments_dir / "15-change.changed.md").exists())
            expected = textwrap.dedent(
                """\
                # Changelog

                All notable changes to this project are documented here.

                ## [Unreleased]

                ### Added

                - Existing added item.
                - First new feature.
                - Second new feature.

                ### Changed

                - Updated workflow.

                ### Fixed

                - Existing fixed item.

                ## [0.1.0] - 2026-06-05

                ### Added

                - Initial release.
                """
            )
            self.assertEqual(out, expected)

    def test_default_write_merges_into_unreleased_in_canonical_order_and_deletes_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                fragments={
                    "01-sec.security.md": "- Enforce symlink rejection.\n",
                    "02-rem.removed.md": "- Drop obsolete shim.\n",
                    "03-dep.deprecated.md": "- Deprecate old flag.\n",
                    "04-chg.changed.md": "- Refine fragment parser.\n  Preserve wrapped text.\n",
                    "05-add.added.md": "- Add changelog rollup script.\n",
                    "06-fix.fixed.md": "- Fix trailing newline handling.\n",
                },
            )

            code, out, err = _run_main(
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertIn("rolled_up=6", out)
            self.assertTrue((fragments_dir / "README.md").exists())
            self.assertEqual([p.name for p in fragments_dir.iterdir()], ["README.md"])

            rendered = changelog_path.read_text(encoding="utf-8")
            expected = textwrap.dedent(
                """\
                # Changelog

                All notable changes to this project are documented here.

                ## [Unreleased]

                ### Added

                - Existing added item.
                - Add changelog rollup script.

                ### Changed

                - Refine fragment parser.
                  Preserve wrapped text.

                ### Deprecated

                - Deprecate old flag.

                ### Removed

                - Drop obsolete shim.

                ### Fixed

                - Existing fixed item.
                - Fix trailing newline handling.

                ### Security

                - Enforce symlink rejection.

                ## [0.1.0] - 2026-06-05

                ### Added

                - Initial release.
                """
            )
            self.assertEqual(rendered, expected)

    def test_write_preserves_unmodified_historical_sections_verbatim(self):
        changelog_with_quirks = textwrap.dedent(
            """\
            # Changelog

            ## [Unreleased]

            ### Removed

            - Removed before added in existing changelog.

            ### Added

            - First group item.

            - Second group item after internal blank line.

            ## [0.1.0] - 2026-06-05

            ### Fixed

            - Historical fixed before added must stay untouched.

            ### Added

            - Historical initial release.
            """
        )
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                changelog_text=changelog_with_quirks,
                fragments={"10-new.added.md": "- Rolled-up addition.\n"},
            )

            code, _, err = _run_main(
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            rendered = changelog_path.read_text(encoding="utf-8")
            self.assertIn(
                "- First group item.\n\n- Second group item after internal blank line.\n- Rolled-up addition.\n",
                rendered,
            )
            self.assertLess(rendered.index("### Added"), rendered.index("### Removed"))
            historical_tail = (
                "## [0.1.0] - 2026-06-05\n\n"
                "### Fixed\n\n"
                "- Historical fixed before added must stay untouched.\n\n"
                "### Added\n\n"
                "- Historical initial release.\n"
            )
            self.assertTrue(rendered.endswith(historical_tail))

    def test_write_with_no_fragments_is_a_noop(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(Path(tmp))
            before = changelog_path.read_text(encoding="utf-8")

            code, out, err = _run_main(
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            self.assertIn("rolled_up=0", out)
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), before)
            self.assertTrue((fragments_dir / "README.md").exists())

    def test_release_creates_new_release_heading_after_unreleased_and_deletes_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                fragments={
                    "10-fix.fixed.md": "- Fix release rollup.\n",
                    "05-add.added.md": "- Add changelog fragments.\n",
                },
            )

            result = rollup.rollup_changelog(
                fragments_dir=fragments_dir,
                changelog_path=changelog_path,
                release="0.5.0",
                release_date=date(2026, 11, 28),
            )

            self.assertEqual(result.rolled_up_count, 2)
            self.assertEqual(result.target_heading, "## [0.5.0] - 2026-11-28")
            self.assertEqual([p.name for p in fragments_dir.iterdir()], ["README.md"])

            expected = textwrap.dedent(
                """\
                # Changelog

                All notable changes to this project are documented here.

                ## [Unreleased]

                ### Added

                - Existing added item.

                ### Fixed

                - Existing fixed item.

                ## [0.5.0] - 2026-11-28

                ### Added

                - Add changelog fragments.

                ### Fixed

                - Fix release rollup.

                ## [0.1.0] - 2026-06-05

                ### Added

                - Initial release.
                """
            )
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), expected)

    def test_release_appends_to_existing_release_heading_preserving_date_and_entries(self):
        existing_release_changelog = textwrap.dedent(
            """\
            # Changelog

            ## [Unreleased]

            ### Added

            - Future work.

            ## [0.5.0] - 2026-11-20

            ### Fixed

            - Earlier release fix.

            ## [0.1.0] - 2026-06-05

            ### Added

            - Initial release.
            """
        )
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                changelog_text=existing_release_changelog,
                fragments={
                    "01-add.added.md": "- Late addition to release.\n",
                    "02-fix.fixed.md": "- Follow-up fix.\n",
                },
            )

            code, out, err = _run_main(
                "--release",
                "0.5.0",
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            self.assertIn("rolled_up=2", out)
            self.assertEqual([p.name for p in fragments_dir.iterdir()], ["README.md"])
            expected = textwrap.dedent(
                """\
                # Changelog

                ## [Unreleased]

                ### Added

                - Future work.

                ## [0.5.0] - 2026-11-20

                ### Added

                - Late addition to release.

                ### Fixed

                - Earlier release fix.
                - Follow-up fix.

                ## [0.1.0] - 2026-06-05

                ### Added

                - Initial release.
                """
            )
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), expected)

    def test_release_dry_run_previews_without_modifying_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                fragments={"01-add.added.md": "- Preview release item.\n"},
            )
            before = changelog_path.read_text(encoding="utf-8")

            code, out, err = _run_main(
                "--release",
                "0.5.0",
                "--dry-run",
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            self.assertIn(f"## [0.5.0] - {date.today().isoformat()}", out)
            self.assertIn("- Preview release item.", out)
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), before)
            self.assertTrue((fragments_dir / "01-add.added.md").exists())

    def test_preserves_trailing_reference_link_definitions(self):
        changelog_with_links = textwrap.dedent(
            """\
            # Changelog

            ## [Unreleased]

            ### Added

            - Old item.

            [unreleased]: https://example.com/compare/v0.1.0...HEAD
            """
        )
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                changelog_text=changelog_with_links,
                fragments={"01-fix.fixed.md": "- Fixed link footer preservation.\n"},
            )

            code, _, err = _run_main(
                "--fragments-dir",
                str(fragments_dir),
                "--changelog",
                str(changelog_path),
            )

            self.assertEqual(code, 0, err)
            expected = textwrap.dedent(
                """\
                # Changelog

                ## [Unreleased]

                ### Added

                - Old item.

                ### Fixed

                - Fixed link footer preservation.

                [unreleased]: https://example.com/compare/v0.1.0...HEAD
                """
            )
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), expected)

    def test_rejects_invalid_release_versions_flag_combos_and_broken_changelog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fragments_dir, changelog_path = _write_fixture(
                root,
                fragments={"01-add.added.md": "- Valid bullet.\n"},
            )

            for bad_version in ("", "v0.5.0", "[0.5.0]", "0.5", "Unreleased", "0.5.0 extra"):
                with self.subTest(bad_version=bad_version):
                    code, _, err = _run_main(
                        "--release",
                        bad_version,
                        "--fragments-dir",
                        str(fragments_dir),
                        "--changelog",
                        str(changelog_path),
                    )
                    self.assertEqual(code, 1)
                    self.assertIn("invalid release version", err.lower())

            with self.subTest(case="check_and_dry_run"):
                code, _, err = _run_main("--check", "--dry-run", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("--check", err)

            with self.subTest(case="check_and_release"):
                code, _, err = _run_main("--check", "--release", "0.5.0", "--fragments-dir", str(fragments_dir))
                self.assertEqual(code, 1)
                self.assertIn("--check", err)

            with self.subTest(case="missing_unreleased_heading"):
                bad_changelog = root / "NO_UNRELEASED.md"
                bad_changelog.write_text("# Changelog\n\n## [0.1.0] - 2026-06-05\n", encoding="utf-8")
                code, _, err = _run_main(
                    "--fragments-dir",
                    str(fragments_dir),
                    "--changelog",
                    str(bad_changelog),
                )
                self.assertEqual(code, 1)
                self.assertIn("[Unreleased]", err)
                self.assertTrue((fragments_dir / "01-add.added.md").exists())

            with self.subTest(case="symlinked_changelog"):
                link_changelog = root / "CHANGELOG_LINK.md"
                os.symlink(changelog_path, link_changelog)
                code, _, err = _run_main(
                    "--fragments-dir",
                    str(fragments_dir),
                    "--changelog",
                    str(link_changelog),
                )
                self.assertEqual(code, 1)
                self.assertIn("symlink", err.lower())
                self.assertTrue((fragments_dir / "01-add.added.md").exists())

            with self.subTest(case="duplicate_subsection_in_target"):
                dup_changelog = root / "DUP_SUBSECTION.md"
                dup_changelog.write_text(
                    "# Changelog\n\n## [Unreleased]\n\n### Added\n\n- A.\n\n### Added\n\n- B.\n",
                    encoding="utf-8",
                )
                code, _, err = _run_main(
                    "--fragments-dir",
                    str(fragments_dir),
                    "--changelog",
                    str(dup_changelog),
                )
                self.assertEqual(code, 1)
                self.assertIn("duplicate '### Added'", err)
                self.assertTrue((fragments_dir / "01-add.added.md").exists())

    def test_release_creates_heading_when_unreleased_is_last_section(self):
        unreleased_only = textwrap.dedent(
            """\
            # Changelog

            ## [Unreleased]

            ### Added

            - Pending work.
            """
        )
        with tempfile.TemporaryDirectory() as tmp:
            fragments_dir, changelog_path = _write_fixture(
                Path(tmp),
                changelog_text=unreleased_only,
                fragments={"01-add.added.md": "- Released feature.\n"},
            )

            rollup.rollup_changelog(
                fragments_dir=fragments_dir,
                changelog_path=changelog_path,
                release="0.5.0",
                release_date=date(2026, 11, 28),
            )

            expected = textwrap.dedent(
                """\
                # Changelog

                ## [Unreleased]

                ### Added

                - Pending work.

                ## [0.5.0] - 2026-11-28

                ### Added

                - Released feature.
                """
            )
            self.assertEqual(changelog_path.read_text(encoding="utf-8"), expected)


class ChangelogRollupRepoIntegrationTest(unittest.TestCase):
    def test_live_repo_cli_check_passes(self):
        result = subprocess.run(
            [sys.executable, "-m", "shared.scripts.changelog_rollup", "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("changelog_fragments=ok", result.stdout)

    def test_lefthook_and_ci_wire_changelog_fragment_check(self):
        lefthook = (ROOT / "lefthook.yml").read_text(encoding="utf-8")
        ci = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")

        self.assertIn("changelog-fragments:", lefthook)
        self.assertIn(
            "env PYTHONDONTWRITEBYTECODE=1 python3 -m shared.scripts.changelog_rollup --check",
            lefthook,
        )
        self.assertIn("python3 -m shared.scripts.changelog_rollup --check", ci)

    def test_changelog_rollup_is_not_shipped_in_skill_artifact_specs(self):
        for spec_name, spec in ARTIFACT_SPECS.items():
            with self.subTest(skill=spec_name):
                self.assertNotIn("changelog_rollup.py", spec.scripts)


if __name__ == "__main__":
    unittest.main()
