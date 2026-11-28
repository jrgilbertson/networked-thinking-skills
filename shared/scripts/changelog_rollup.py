"""Validate and roll up Keep a Changelog fragments from changelog.d/ into CHANGELOG.md."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
import os
from pathlib import Path
import re
import stat
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]

SECTION_ORDER: tuple[str, ...] = (
    "Added",
    "Changed",
    "Deprecated",
    "Removed",
    "Fixed",
    "Security",
)
SECTION_HEADINGS: dict[str, str] = {name.lower(): name for name in SECTION_ORDER}

FRAGMENT_NAME_RE = re.compile(r"^(?P<slug>[a-z0-9][a-z0-9_-]*)\.(?P<section>[a-z]+)\.md$")
RELEASE_VERSION_RE = re.compile(
    r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
    r"(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)
_HEADING_LINE_RE = re.compile(r"^[ ]{0,3}#{1,6}(?:[ \t]+|$)")
_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_H2_LABEL_RE = re.compile(r"^## \[([^\]]+)\](?:[ \t].*)?$")
_H3_HEADING_RE = re.compile(r"^###[ \t]+(.+?)[ \t]*$")
_LINK_DEF_RE = re.compile(r"^\[[^\]]+\]:[ \t]+\S+")


class ChangelogRollupError(ValueError):
    """Raised when changelog fragments, arguments, or CHANGELOG.md structure are invalid."""


@dataclass(frozen=True)
class Fragment:
    path: Path
    slug: str
    section: str
    content: str


@dataclass(frozen=True)
class RollupResult:
    rendered_text: str
    rolled_up_count: int
    target_heading: str
    deleted_files: tuple[Path, ...]


@dataclass
class _ReleaseBlock:
    heading_line: str
    label: str | None
    raw_lines: list[str]


def validate_release_version(release: str) -> str:
    """Validate that a --release value is a bare SemVer version string."""
    if not RELEASE_VERSION_RE.match(release):
        raise ChangelogRollupError(
            f"invalid release version {release!r}; expected SemVer like '0.5.0'"
        )
    return release


def _decode_utf8(raw: bytes, label: str) -> str:
    if b"\x00" in raw:
        raise ChangelogRollupError(f"{label}: file must be valid UTF-8 text")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ChangelogRollupError(f"{label}: file must be valid UTF-8 text") from exc


def validate_fragments(fragments_dir: Path) -> list[Fragment]:
    """Validate every entry in fragments_dir and return fragments sorted by filename."""
    try:
        dir_stat = fragments_dir.lstat()
    except FileNotFoundError as exc:
        raise ChangelogRollupError(f"fragments directory does not exist: {fragments_dir}") from exc
    except OSError as exc:
        raise ChangelogRollupError(f"cannot inspect fragments directory {fragments_dir}: {exc}") from exc

    if stat.S_ISLNK(dir_stat.st_mode):
        raise ChangelogRollupError(f"fragments directory must not be a symlink: {fragments_dir}")
    if not stat.S_ISDIR(dir_stat.st_mode):
        raise ChangelogRollupError(f"fragments directory is not a directory: {fragments_dir}")

    allowed_sections = ", ".join(SECTION_HEADINGS)
    fragments: list[Fragment] = []
    errors: list[str] = []

    for entry in sorted(fragments_dir.iterdir(), key=lambda path: path.name):
        try:
            entry_stat = entry.lstat()
        except OSError as exc:
            errors.append(f"{entry.name}: cannot inspect entry: {exc}")
            continue

        if stat.S_ISLNK(entry_stat.st_mode):
            errors.append(f"{entry.name}: symlinks are not allowed in {fragments_dir.name}/")
            continue
        if not stat.S_ISREG(entry_stat.st_mode):
            errors.append(f"{entry.name}: non-regular file is not allowed in {fragments_dir.name}/")
            continue

        if entry.name == "README.md":
            continue

        match = FRAGMENT_NAME_RE.match(entry.name)
        if not match:
            errors.append(
                f"{entry.name}: invalid fragment filename; expected <slug>.<section>.md "
                f"with slug matching [a-z0-9][a-z0-9_-]* and section in ({allowed_sections})"
            )
            continue

        section_key = match.group("section")
        section_heading = SECTION_HEADINGS.get(section_key)
        if section_heading is None:
            errors.append(
                f"{entry.name}: unknown changelog section {section_key!r}; "
                f"expected one of {allowed_sections}"
            )
            continue

        try:
            decoded = _decode_utf8(entry.read_bytes(), entry.name)
        except (ChangelogRollupError, OSError) as exc:
            errors.append(str(exc))
            continue

        normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
        lines = normalized.splitlines()
        while lines and not lines[-1].strip():
            lines.pop()

        if not lines:
            errors.append(f"{entry.name}: fragment is empty")
            continue

        file_errors: list[str] = []
        if not lines[0].startswith("- ") or not lines[0][2:].strip():
            file_errors.append(
                f"{entry.name}: fragment must start with '- ' followed by bullet text"
            )

        for line_no, line in enumerate(lines, start=1):
            if _HEADING_LINE_RE.match(line):
                file_errors.append(
                    f"{entry.name}:{line_no}: Markdown headings are not allowed inside changelog fragments"
                )

        if file_errors:
            errors.extend(file_errors)
            continue

        fragments.append(
            Fragment(
                path=entry,
                slug=match.group("slug"),
                section=section_heading,
                content="\n".join(lines),
            )
        )

    if errors:
        raise ChangelogRollupError("\n".join(errors))
    return fragments


def _fence_transition(line: str, fence_char: str, fence_len: int) -> tuple[str, int, bool]:
    """Track CommonMark fenced code blocks; returns (fence_char, fence_len, is_fence_or_inside)."""
    if fence_char:
        stripped = line.lstrip(" ")
        leading_spaces = len(line) - len(stripped)
        tail = stripped.rstrip(" \t")
        if leading_spaces <= 3 and len(tail) >= fence_len and set(tail) == {fence_char}:
            return "", 0, True
        return fence_char, fence_len, True

    open_match = _FENCE_OPEN_RE.match(line)
    if open_match:
        marker, info = open_match.group(1), open_match.group(2)
        if not (marker[0] == "`" and "`" in info):
            return marker[0], len(marker), True
    return "", 0, False


def _split_footer_link_defs(lines: list[str]) -> tuple[list[str], list[str]]:
    """Separate trailing Keep a Changelog reference-link definitions at EOF, if present."""
    end = len(lines)
    while end > 0 and not lines[end - 1].strip():
        end -= 1

    start = end
    while start > 0 and _LINK_DEF_RE.match(lines[start - 1]):
        start -= 1

    if start == end:
        return lines, []
    if start > 0 and lines[start - 1].strip():
        return lines, []

    body_end = start
    while body_end > 0 and not lines[body_end - 1].strip():
        body_end -= 1
    return lines[:body_end], lines[start:end]


def _parse_release_blocks(lines: list[str]) -> tuple[list[str], list[_ReleaseBlock]]:
    preamble: list[str] = []
    blocks: list[_ReleaseBlock] = []
    fence_char = ""
    fence_len = 0

    for line in lines:
        fence_char, fence_len, inside_fence = _fence_transition(line, fence_char, fence_len)
        if not inside_fence and line.startswith("## "):
            label_match = _H2_LABEL_RE.match(line)
            label = label_match.group(1) if label_match else None
            blocks.append(_ReleaseBlock(heading_line=line, label=label, raw_lines=[line]))
        elif blocks:
            blocks[-1].raw_lines.append(line)
        else:
            preamble.append(line)

    return preamble, blocks


def _trim_blank_edges(lines: Sequence[str]) -> list[str]:
    start = 0
    end = len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return list(lines[start:end])


def _render_subsections(
    heading_line: str,
    intro_lines: Sequence[str],
    canonical_bodies: dict[str, list[str]],
    extra_subsections: Sequence[tuple[str, list[str]]],
    grouped_fragments: dict[str, list[str]],
    *,
    has_following: bool,
) -> list[str]:
    rendered: list[str] = [heading_line]
    if intro_lines:
        rendered.append("")
        rendered.extend(intro_lines)

    for section_name in SECTION_ORDER:
        existing_lines = canonical_bodies.get(section_name)
        new_contents = grouped_fragments.get(section_name, [])
        if existing_lines is None and not new_contents:
            continue

        merged_lines: list[str] = []
        if existing_lines:
            merged_lines.extend(existing_lines)
        for content in new_contents:
            merged_lines.extend(content.splitlines())

        rendered.append("")
        rendered.append(f"### {section_name}")
        if merged_lines:
            rendered.append("")
            rendered.extend(merged_lines)

    for extra_heading, extra_body in extra_subsections:
        rendered.append("")
        rendered.append(extra_heading)
        if extra_body:
            rendered.append("")
            rendered.extend(extra_body)

    if has_following:
        rendered.append("")
    return rendered


def _merge_into_block(
    block: _ReleaseBlock,
    grouped_fragments: dict[str, list[str]],
    *,
    has_following: bool,
) -> _ReleaseBlock:
    heading_line = block.raw_lines[0]
    intro_raw: list[str] = []
    subsection_entries: list[tuple[str, str, list[str]]] = []
    fence_char = ""
    fence_len = 0

    for line in block.raw_lines[1:]:
        fence_char, fence_len, inside_fence = _fence_transition(line, fence_char, fence_len)
        sub_match = None if inside_fence else _H3_HEADING_RE.match(line)
        if sub_match:
            subsection_entries.append((line, sub_match.group(1), []))
        elif subsection_entries:
            subsection_entries[-1][2].append(line)
        else:
            intro_raw.append(line)

    canonical_bodies: dict[str, list[str]] = {}
    extra_subsections: list[tuple[str, list[str]]] = []
    seen_extra: set[str] = set()

    for raw_heading, sub_name, body_raw in subsection_entries:
        canonical_name = SECTION_HEADINGS.get(sub_name.casefold())
        trimmed_body = _trim_blank_edges(body_raw)
        if canonical_name is not None:
            if canonical_name in canonical_bodies:
                raise ChangelogRollupError(
                    f"duplicate '### {canonical_name}' heading under {heading_line}"
                )
            canonical_bodies[canonical_name] = trimmed_body
        else:
            key = sub_name.casefold()
            if key in seen_extra:
                raise ChangelogRollupError(
                    f"duplicate '### {sub_name}' heading under {heading_line}"
                )
            seen_extra.add(key)
            extra_subsections.append((raw_heading, trimmed_body))

    rendered = _render_subsections(
        heading_line,
        _trim_blank_edges(intro_raw),
        canonical_bodies,
        extra_subsections,
        grouped_fragments,
        has_following=has_following,
    )
    return _ReleaseBlock(heading_line=heading_line, label=block.label, raw_lines=rendered)


def _ensure_trailing_blank(lines: list[str]) -> None:
    if lines and lines[-1] != "":
        lines.append("")


def render_rolled_up_changelog(
    changelog_text: str,
    fragments: Sequence[Fragment],
    *,
    release: str | None = None,
    release_date: date | None = None,
) -> tuple[str, str]:
    """Render updated CHANGELOG.md text and return (rendered_text, target_heading)."""
    if release is not None:
        validate_release_version(release)

    normalized = changelog_text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = normalized.splitlines()
    body_lines, footer_lines = _split_footer_link_defs(raw_lines)
    preamble_lines, blocks = _parse_release_blocks(body_lines)

    unreleased_indices = [idx for idx, block in enumerate(blocks) if block.label == "Unreleased"]
    if len(unreleased_indices) > 1:
        raise ChangelogRollupError("changelog contains duplicate '## [Unreleased]' headings")

    if not fragments:
        if release is None:
            if not unreleased_indices:
                raise ChangelogRollupError("changelog is missing a '## [Unreleased]' heading")
            return normalized, blocks[unreleased_indices[0]].heading_line
        matching = [block for block in blocks if block.label == release]
        if len(matching) > 1:
            raise ChangelogRollupError(f"changelog contains duplicate '## [{release}]' headings")
        heading = (
            matching[0].heading_line
            if matching
            else f"## [{release}] - {(release_date or date.today()).isoformat()}"
        )
        return normalized, heading

    grouped_fragments: dict[str, list[str]] = {}
    for fragment in fragments:
        grouped_fragments.setdefault(fragment.section, []).append(fragment.content)

    if release is None:
        if not unreleased_indices:
            raise ChangelogRollupError("changelog is missing a '## [Unreleased]' heading")
        target_idx = unreleased_indices[0]
        has_following = target_idx < len(blocks) - 1 or bool(footer_lines)
        blocks[target_idx] = _merge_into_block(
            blocks[target_idx],
            grouped_fragments,
            has_following=has_following,
        )
        target_heading = blocks[target_idx].heading_line
    else:
        matching_indices = [idx for idx, block in enumerate(blocks) if block.label == release]
        if len(matching_indices) > 1:
            raise ChangelogRollupError(f"changelog contains duplicate '## [{release}]' headings")

        if matching_indices:
            target_idx = matching_indices[0]
            has_following = target_idx < len(blocks) - 1 or bool(footer_lines)
            blocks[target_idx] = _merge_into_block(
                blocks[target_idx],
                grouped_fragments,
                has_following=has_following,
            )
            target_heading = blocks[target_idx].heading_line
        else:
            effective_date = (release_date or date.today()).isoformat()
            target_heading = f"## [{release}] - {effective_date}"
            insert_idx = unreleased_indices[0] + 1 if unreleased_indices else 0
            if insert_idx > 0:
                _ensure_trailing_blank(blocks[insert_idx - 1].raw_lines)
            else:
                _ensure_trailing_blank(preamble_lines)
            has_following = insert_idx < len(blocks) or bool(footer_lines)
            rendered_new = _render_subsections(
                target_heading,
                (),
                {},
                (),
                grouped_fragments,
                has_following=has_following,
            )
            blocks.insert(
                insert_idx,
                _ReleaseBlock(heading_line=target_heading, label=release, raw_lines=rendered_new),
            )

    all_lines: list[str] = list(preamble_lines)
    for idx, block in enumerate(blocks):
        block_lines = list(block.raw_lines)
        if idx == len(blocks) - 1 and footer_lines:
            _ensure_trailing_blank(block_lines)
        all_lines.extend(block_lines)
    all_lines.extend(footer_lines)

    return "\n".join(all_lines) + "\n", target_heading


def _read_regular_changelog(changelog_path: Path) -> tuple[str, os.stat_result]:
    try:
        changelog_stat = changelog_path.lstat()
    except FileNotFoundError as exc:
        raise ChangelogRollupError(f"changelog file does not exist: {changelog_path}") from exc
    except OSError as exc:
        raise ChangelogRollupError(f"cannot inspect changelog {changelog_path}: {exc}") from exc

    if stat.S_ISLNK(changelog_stat.st_mode):
        raise ChangelogRollupError(f"changelog path must not be a symlink: {changelog_path}")
    if not stat.S_ISREG(changelog_stat.st_mode):
        raise ChangelogRollupError(f"changelog path must be a regular file: {changelog_path}")

    return _decode_utf8(changelog_path.read_bytes(), str(changelog_path)), changelog_stat


def _atomic_write_text(path: Path, text: str, mode: int) -> None:
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=path.parent,
            prefix=".changelog-rollup-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(text)
        os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


def rollup_changelog(
    *,
    fragments_dir: Path = ROOT / "changelog.d",
    changelog_path: Path = ROOT / "CHANGELOG.md",
    release: str | None = None,
    dry_run: bool = False,
    release_date: date | None = None,
) -> RollupResult:
    """Validate fragments and merge them into CHANGELOG.md (or preview on dry_run)."""
    if release is not None:
        validate_release_version(release)
    fragments = validate_fragments(fragments_dir)
    changelog_text, changelog_stat = _read_regular_changelog(changelog_path)
    rendered_text, target_heading = render_rolled_up_changelog(
        changelog_text,
        fragments,
        release=release,
        release_date=release_date,
    )

    if dry_run or not fragments:
        return RollupResult(
            rendered_text=rendered_text,
            rolled_up_count=0 if not fragments else len(fragments),
            target_heading=target_heading,
            deleted_files=(),
        )

    _atomic_write_text(changelog_path, rendered_text, stat.S_IMODE(changelog_stat.st_mode))
    deleted: list[Path] = []
    for fragment in fragments:
        fragment.path.unlink()
        deleted.append(fragment.path)

    return RollupResult(
        rendered_text=rendered_text,
        rolled_up_count=len(fragments),
        target_heading=target_heading,
        deleted_files=tuple(deleted),
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fragments-dir",
        type=Path,
        default=ROOT / "changelog.d",
        help="directory containing changelog fragments (default: changelog.d)",
    )
    parser.add_argument(
        "--changelog",
        type=Path,
        default=ROOT / "CHANGELOG.md",
        help="path to CHANGELOG.md (default: CHANGELOG.md)",
    )
    parser.add_argument(
        "--release",
        default=None,
        help="SemVer version (e.g. 0.5.0) to create or append under instead of [Unreleased]",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the merged changelog to stdout without writing files or deleting fragments",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate fragments without reading or modifying CHANGELOG.md",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    if args.check and args.dry_run:
        print("--check cannot be combined with --dry-run", file=sys.stderr)
        return 1
    if args.check and args.release is not None:
        print("--check cannot be combined with --release", file=sys.stderr)
        return 1

    try:
        if args.check:
            fragments = validate_fragments(args.fragments_dir)
            print(f"changelog_fragments=ok count={len(fragments)}")
            return 0

        result = rollup_changelog(
            fragments_dir=args.fragments_dir,
            changelog_path=args.changelog,
            release=args.release,
            dry_run=args.dry_run,
        )
    except (ChangelogRollupError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if args.dry_run:
        sys.stdout.write(result.rendered_text)
    else:
        print(f"rolled_up={result.rolled_up_count} target={result.target_heading}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
