"""Zero-dependency repository privacy, hygiene, and skill-package checks."""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence, Set as AbstractSet
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
from urllib.parse import unquote


ROOT = Path(__file__).resolve().parents[2]

# Split home-directory prefixes so this module contains no raw local path literal.
TILDE_HOME_PREFIX = "~" + "/"
_MAC_HOME_PREFIX = "/" + "Users" + "/"
_LINUX_HOME_PREFIX = "/" + "home" + "/"

_OBSIDIAN_SOCKET_LITERAL = TILDE_HOME_PREFIX + ".obsidian-cli.sock"
_CODEX_CONFIG_LITERAL = TILDE_HOME_PREFIX + ".codex/config.toml"

DEFAULT_HOME_PATH_ALLOWLIST: dict[str, frozenset[str]] = {
    ".compound-engineering/config.local.example.yaml": frozenset({_CODEX_CONFIG_LITERAL}),
    "docs/remediation.md": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "shared/references/remediation-context.md": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "shared/scripts/obsidian_cli.py": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "skills/atomic-note/references/remediation-context.md": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "skills/atomic-note/scripts/obsidian_cli.py": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "skills/atomic-note-audit/references/remediation-context.md": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "skills/atomic-note-audit/scripts/obsidian_cli.py": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
    "skills/managing-obsidian-tasks/scripts/obsidian_cli.py": frozenset({_OBSIDIAN_SOCKET_LITERAL}),
}

TRANSIENT_ARTIFACT_PREFIXES: tuple[str, ...] = (
    "docs/plans/",
    "docs/brainstorms/",
    "docs/ideation/",
    "docs/dogfood-reports/",
    "docs/reports/",
    "docs/pulse-reports/",
    "docs/superpowers/",
    "plans/",
    "outputs/",
    "tmp/",
)

# Synthetic vault fixtures and generated golden reports intentionally contain
# vault-relative links rather than repository-relative documentation links.
MARKDOWN_LINK_SKIP_PREFIXES: tuple[str, ...] = (
    "tests/fixtures/",
    "tests/golden/",
)

CANONICAL_SKILL_FRONTMATTER_KEYS: frozenset[str] = frozenset(
    {"name", "description", "license", "compatibility", "metadata"}
)
MAX_SKILL_DESCRIPTION_LENGTH = 1024

_GIT_REPO_ENV_VARS: frozenset[str] = frozenset(
    {
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_INDEX_FILE",
        "GIT_COMMON_DIR",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_PREFIX",
        "GIT_SUPER_PREFIX",
    }
)

_HOME_PATH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?<![A-Za-z0-9_.-])"
        + re.escape(_MAC_HOME_PREFIX)
        + r"[A-Za-z0-9._-]+(?:[/\\][^\s`'\"<>()\[\]{},;:]*)?"
    ),
    re.compile(
        r"(?<![A-Za-z0-9_.-])"
        + re.escape(_LINUX_HOME_PREFIX)
        + r"[A-Za-z0-9._-]+(?:[/\\][^\s`'\"<>()\[\]{},;:]*)?"
    ),
    re.compile(
        r"(?i)(?<![A-Za-z0-9_.-])[A-Za-z]:"
        + r"(?:\\\\|\\|/)"
        + "Users"
        + r"(?:\\\\|\\|/)"
        + r"[A-Za-z0-9._-]+(?:(?:\\\\|\\|/)[^\s`'\"<>()\[\]{},;:]*)?"
    ),
    re.compile(
        r"(?<![A-Za-z0-9_./\\-])"
        + re.escape(TILDE_HOME_PREFIX)
        + r"[^\s`'\"<>()\[\]{},;:]+"
    ),
)

_FENCE_OPEN_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})(.*)$")
_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
_FRONTMATTER_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)[ \t]*:[ \t]*(.*)$")
_SKILL_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_./:-])(?:\./)?((?:references|scripts|assets|schemas)/[A-Za-z0-9_./-]+)"
)
_EXTERNAL_SCHEMES = ("http://", "https://", "mailto:")


def _clean_git_env() -> dict[str, str]:
    """Strip inherited git repo-context variables so git commands target cwd only."""
    return {key: value for key, value in os.environ.items() if key not in _GIT_REPO_ENV_VARS}


def _list_repo_files(repo_root: Path) -> tuple[list[str], set[str], list[str]]:
    """Return sorted candidate POSIX paths, staged symlink paths, and git errors."""
    git_env = _clean_git_env()
    list_proc = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=repo_root,
        env=git_env,
        capture_output=True,
        check=False,
    )
    if list_proc.returncode != 0:
        stderr = list_proc.stderr.decode("utf-8", errors="replace").strip()
        return [], set(), [f"failed to list repository files via git ls-files: {stderr or list_proc.returncode}"]

    raw_entries = [entry for entry in list_proc.stdout.split(b"\x00") if entry]
    rel_paths = sorted({entry.decode("utf-8", errors="surrogateescape") for entry in raw_entries})

    stage_proc = subprocess.run(
        ["git", "ls-files", "--stage", "-z"],
        cwd=repo_root,
        env=git_env,
        capture_output=True,
        check=False,
    )
    if stage_proc.returncode != 0:
        stderr = stage_proc.stderr.decode("utf-8", errors="replace").strip()
        return [], set(), [f"failed to inspect git index modes via git ls-files --stage: {stderr or stage_proc.returncode}"]

    staged_symlinks: set[str] = set()
    for entry in stage_proc.stdout.split(b"\x00"):
        if not entry or b"\t" not in entry:
            continue
        meta, raw_path = entry.split(b"\t", 1)
        mode = meta.split(b" ", 1)[0]
        if mode == b"120000":
            staged_symlinks.add(raw_path.decode("utf-8", errors="surrogateescape"))

    return rel_paths, staged_symlinks, []


def _read_utf8_text(path: Path) -> str | None:
    raw = path.read_bytes()
    if b"\x00" in raw[:8192]:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _normalize_home_match(raw: str) -> str:
    stripped = raw.rstrip(".")
    if raw.startswith(TILDE_HOME_PREFIX) and len(stripped) <= len(TILDE_HOME_PREFIX):
        return raw
    return stripped or raw


def _check_home_paths(
    rel_path: str,
    text: str,
    allowlist: Mapping[str, AbstractSet[str]],
    used_allowlist: set[tuple[str, str]],
    violations: list[str],
) -> None:
    allowed = allowlist.get(rel_path, frozenset())
    for line_no, line in enumerate(text.splitlines(), 1):
        for pattern in _HOME_PATH_PATTERNS:
            for match in pattern.finditer(line):
                token = _normalize_home_match(match.group(0))
                if token in allowed:
                    used_allowlist.add((rel_path, token))
                else:
                    violations.append(
                        f"{rel_path}:{line_no}: unreviewed local home-directory path: {token}"
                    )


def _iter_non_fenced_lines(text: str) -> list[tuple[int, str]]:
    """Return (1-based line number, line) pairs outside CommonMark fenced code blocks."""
    result: list[tuple[int, str]] = []
    fence_char = ""
    fence_len = 0

    for line_no, line in enumerate(text.splitlines(), 1):
        if fence_char:
            stripped = line.lstrip(" ")
            leading_spaces = len(line) - len(stripped)
            tail = stripped.rstrip(" \t")
            if leading_spaces <= 3 and len(tail) >= fence_len and set(tail) == {fence_char}:
                fence_char = ""
                fence_len = 0
            continue

        open_match = _FENCE_OPEN_RE.match(line)
        if open_match:
            marker, info = open_match.group(1), open_match.group(2)
            if not (marker[0] == "`" and "`" in info):
                fence_char = marker[0]
                fence_len = len(marker)
                continue

        result.append((line_no, line))
    return result


def _skip_inline_code(line: str, start: int) -> int:
    end_ticks = start
    while end_ticks < len(line) and line[end_ticks] == "`":
        end_ticks += 1
    tick_len = end_ticks - start
    pos = end_ticks
    while pos < len(line):
        if line[pos] == "`":
            close_end = pos
            while close_end < len(line) and line[close_end] == "`":
                close_end += 1
            if close_end - pos == tick_len:
                return close_end
            pos = close_end
        else:
            pos += 1
    return end_ticks


def _find_matching_bracket(line: str, open_idx: int) -> int:
    depth = 1
    pos = open_idx + 1
    while pos < len(line):
        ch = line[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == "`":
            pos = _skip_inline_code(line, pos)
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return pos
        pos += 1
    return -1


def _consume_optional_title_and_close(line: str, pos: int) -> int:
    length = len(line)
    while pos < length and line[pos] in " \t":
        pos += 1
    if pos < length and line[pos] in ('"', "'"):
        quote = line[pos]
        pos += 1
        while pos < length:
            if line[pos] == "\\":
                pos += 2
                continue
            if line[pos] == quote:
                pos += 1
                break
            pos += 1
        while pos < length and line[pos] in " \t":
            pos += 1
    if pos < length and line[pos] == ")":
        return pos + 1
    return -1


def _parse_link_destination(line: str, open_paren_idx: int) -> tuple[str | None, int]:
    pos = open_paren_idx + 1
    length = len(line)
    while pos < length and line[pos] in " \t":
        pos += 1
    if pos >= length:
        return None, open_paren_idx + 1

    if line[pos] == "<":
        end_angle = line.find(">", pos + 1)
        if end_angle == -1:
            return None, open_paren_idx + 1
        target = line[pos + 1 : end_angle].strip()
        next_pos = _consume_optional_title_and_close(line, end_angle + 1)
        if next_pos == -1:
            return None, open_paren_idx + 1
        return target, next_pos

    start_target = pos
    paren_depth = 0
    target_end = -1
    while pos < length:
        ch = line[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch in " \t":
            target_end = pos
            break
        if ch == "(":
            paren_depth += 1
        elif ch == ")":
            if paren_depth == 0:
                return line[start_target:pos].strip(), pos + 1
            paren_depth -= 1
        pos += 1

    if target_end == -1:
        return None, open_paren_idx + 1

    next_pos = _consume_optional_title_and_close(line, target_end)
    if next_pos == -1:
        return None, open_paren_idx + 1
    return line[start_target:target_end].strip(), next_pos


def _extract_markdown_link_targets(line: str) -> list[str]:
    """Extract inline Markdown link/image destinations outside code spans."""
    targets: list[str] = []
    pos = 0
    length = len(line)
    while pos < length:
        ch = line[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == "`":
            pos = _skip_inline_code(line, pos)
            continue
        if line[pos : pos + 2] == "[[":
            close_wiki = line.find("]]", pos + 2)
            if close_wiki != -1:
                pos = close_wiki + 2
                continue
        if ch == "[":
            close_bracket = _find_matching_bracket(line, pos)
            if close_bracket != -1 and close_bracket + 1 < length and line[close_bracket + 1] == "(":
                target, next_pos = _parse_link_destination(line, close_bracket + 1)
                if target is not None:
                    targets.append(target)
                    targets.extend(_extract_markdown_link_targets(line[pos + 1 : close_bracket]))
                    pos = next_pos
                    continue
        pos += 1
    return targets


def _extract_relative_target(raw_target: str) -> str | None:
    target = raw_target.strip()
    if not target or target.startswith("#"):
        return None
    if target.lower().startswith(_EXTERNAL_SCHEMES):
        return None
    path_part = target.split("#", 1)[0].split("?", 1)[0].strip()
    if not path_part:
        return None
    return unquote(path_part)


def _check_markdown_links(
    repo_root: Path,
    rel_path: str,
    text: str,
    violations: list[str],
    *,
    skill_name: str | None = None,
    check_skill_md_depth: bool = False,
) -> set[tuple[int, str]]:
    """Validate relative Markdown links; return (line_no, normalized_target) flagged for depth."""
    flagged_depth: set[tuple[int, str]] = set()
    md_path = repo_root / rel_path
    skill_dir = (repo_root / "skills" / skill_name).resolve() if skill_name else None

    for line_no, line in _iter_non_fenced_lines(text):
        for raw_target in _extract_markdown_link_targets(line):
            rel_target = _extract_relative_target(raw_target)
            if rel_target is None:
                continue

            if rel_target.startswith("/"):
                violations.append(
                    f"{rel_path}:{line_no}: broken relative Markdown link (absolute path): {raw_target}"
                )
                continue

            resolved = (md_path.parent / rel_target).resolve()

            if skill_dir is not None and not resolved.is_relative_to(skill_dir):
                violations.append(
                    f"{rel_path}:{line_no}: relative Markdown link escapes skills/{skill_name}/: {raw_target}"
                )
                continue

            if not resolved.is_relative_to(repo_root) or not resolved.exists():
                violations.append(
                    f"{rel_path}:{line_no}: broken relative Markdown link: {raw_target}"
                )

            if check_skill_md_depth:
                posix_target = PurePosixPath(rel_target)
                parts = posix_target.parts
                if ".." in parts or len(parts) > 2:
                    violations.append(
                        f"{rel_path}:{line_no}: SKILL.md reference exceeds one directory level deep: {rel_target}"
                    )
                    flagged_depth.add((line_no, posix_target.as_posix()))

    return flagged_depth


def _unquote_yaml_scalar(value: str) -> str:
    text = value.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ('"', "'"):
        inner = text[1:-1]
        if text[0] == '"':
            return inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner.replace("''", "'")
    return text


def _parse_skill_frontmatter(rel_path: str, text: str) -> tuple[dict[str, str] | None, list[str]]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return None, [f"{rel_path}: missing YAML frontmatter delimited by ---"]

    raw_block = match.group(1)
    lines = raw_block.splitlines()
    fields: dict[str, str] = {}
    errors: list[str] = []
    idx = 0

    while idx < len(lines):
        line = lines[idx]
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            idx += 1
            continue

        if line[0] in (" ", "\t"):
            errors.append(f"{rel_path}: unexpected indented frontmatter line: {stripped}")
            idx += 1
            continue

        key_match = _FRONTMATTER_KEY_RE.match(line)
        if not key_match:
            errors.append(f"{rel_path}: malformed frontmatter line: {stripped}")
            idx += 1
            continue

        key = key_match.group(1)
        raw_val = key_match.group(2).strip()
        if key in fields:
            errors.append(f"{rel_path}: duplicate frontmatter key: {key}")

        idx += 1
        if raw_val in ("|", "|-", "|+", ">", ">-", ">+"):
            block_lines: list[str] = []
            block_indent: int | None = None
            while idx < len(lines):
                nxt = lines[idx]
                if not nxt.strip():
                    block_lines.append("")
                    idx += 1
                    continue
                indent = len(nxt) - len(nxt.lstrip(" "))
                if indent == 0:
                    break
                if block_indent is None:
                    block_indent = indent
                block_lines.append(nxt[min(indent, block_indent) :])
                idx += 1
            joiner = "\n" if raw_val.startswith("|") else " "
            fields[key] = joiner.join(part.strip() for part in block_lines if part.strip()).strip()
            continue

        continuation: list[str] = []
        while idx < len(lines):
            nxt = lines[idx]
            if not nxt.strip():
                idx += 1
                continue
            if nxt[0] in (" ", "\t"):
                continuation.append(nxt.strip())
                idx += 1
                continue
            break

        if key == "metadata":
            fields[key] = "\n".join([raw_val, *continuation]).strip() if raw_val else "\n".join(continuation)
        elif raw_val and continuation:
            fields[key] = _unquote_yaml_scalar(" ".join([raw_val, *continuation]))
        elif raw_val:
            fields[key] = _unquote_yaml_scalar(raw_val)
        else:
            fields[key] = _unquote_yaml_scalar(" ".join(continuation))

    return fields, errors


def _check_skill_md(
    skill_name: str,
    rel_path: str,
    text: str,
    flagged_depth: set[tuple[int, str]],
    violations: list[str],
) -> None:
    fields, parse_errors = _parse_skill_frontmatter(rel_path, text)
    violations.extend(parse_errors)
    if fields is not None:
        unknown_keys = sorted(set(fields) - CANONICAL_SKILL_FRONTMATTER_KEYS)
        if unknown_keys:
            violations.append(
                f"{rel_path}: non-canonical Agent Skills frontmatter field(s): {', '.join(unknown_keys)}"
            )

        name_value = fields.get("name", "").strip()
        if name_value != skill_name:
            violations.append(
                f"{rel_path}: frontmatter name {name_value!r} does not match directory name {skill_name!r}"
            )

        description = fields.get("description", "").strip()
        if not description:
            violations.append(f"{rel_path}: frontmatter description is missing or empty")
        elif len(description) > MAX_SKILL_DESCRIPTION_LENGTH:
            violations.append(
                f"{rel_path}: frontmatter description length {len(description)} exceeds {MAX_SKILL_DESCRIPTION_LENGTH} characters"
            )

    frontmatter_match = _FRONTMATTER_RE.match(text)
    body_start_line = text[: frontmatter_match.end()].count("\n") + 1 if frontmatter_match else 1
    body_text = text[frontmatter_match.end() :] if frontmatter_match else text
    for offset, line in enumerate(body_text.splitlines()):
        line_no = body_start_line + offset
        for match in _SKILL_REF_RE.finditer(line):
            ref = match.group(1).rstrip(".,;:)")
            posix_ref = PurePosixPath(ref)
            parts = posix_ref.parts
            normalized = posix_ref.as_posix()
            if (".." in parts or len(parts) > 2) and (line_no, normalized) not in flagged_depth:
                violations.append(
                    f"{rel_path}:{line_no}: SKILL.md reference exceeds one directory level deep: {ref}"
                )
                flagged_depth.add((line_no, normalized))


def check_repo_hygiene(
    root: Path = ROOT,
    *,
    home_path_allowlist: Mapping[str, AbstractSet[str]] | None = None,
) -> list[str]:
    """Run all repository hygiene checks and return a list of violation strings."""
    repo_root = root.resolve()
    allowlist = DEFAULT_HOME_PATH_ALLOWLIST if home_path_allowlist is None else home_path_allowlist

    rel_paths, staged_symlinks, list_errors = _list_repo_files(repo_root)
    if list_errors:
        return list_errors

    violations: list[str] = []
    used_allowlist: set[tuple[str, str]] = set()
    reported_symlinks: set[str] = set()
    discovered_skills: set[str] = set()

    for rel_path in sorted(staged_symlinks):
        violations.append(f"{rel_path}: disallowed symlink")
        reported_symlinks.add(rel_path)

    for rel_path in rel_paths:
        if any(rel_path.startswith(prefix) for prefix in TRANSIENT_ARTIFACT_PREFIXES):
            violations.append(f"{rel_path}: tracked or unignored transient working artifact")

        parts = PurePosixPath(rel_path).parts
        skill_name = parts[1] if len(parts) >= 2 and parts[0] == "skills" else None
        if skill_name is not None:
            discovered_skills.add(skill_name)

        full_path = repo_root / rel_path
        if full_path.is_symlink():
            if rel_path not in reported_symlinks:
                violations.append(f"{rel_path}: disallowed symlink")
                reported_symlinks.add(rel_path)
            continue

        if not full_path.is_file():
            continue

        text = _read_utf8_text(full_path)
        if text is None:
            continue

        _check_home_paths(rel_path, text, allowlist, used_allowlist, violations)

        if rel_path.endswith(".md") and not any(
            rel_path.startswith(prefix) for prefix in MARKDOWN_LINK_SKIP_PREFIXES
        ):
            is_skill_md = skill_name is not None and parts == ("skills", skill_name, "SKILL.md")
            flagged_depth = _check_markdown_links(
                repo_root,
                rel_path,
                text,
                violations,
                skill_name=skill_name,
                check_skill_md_depth=is_skill_md,
            )
            if is_skill_md and skill_name is not None:
                _check_skill_md(skill_name, rel_path, text, flagged_depth, violations)

    for skill_name in sorted(discovered_skills):
        skill_md_rel = f"skills/{skill_name}/SKILL.md"
        if not (repo_root / skill_md_rel).is_file():
            violations.append(f"{skill_md_rel}: missing required SKILL.md")

    for rel_path in sorted(allowlist):
        for literal in sorted(allowlist[rel_path]):
            if (rel_path, literal) not in used_allowlist:
                violations.append(
                    f"{rel_path}: unused home-path allowlist entry: {literal}"
                )

    return violations


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="repository root to inspect (defaults to this repository)",
    )
    args = parser.parse_args(argv)

    violations = check_repo_hygiene(args.root)
    if violations:
        for violation in violations:
            print(violation, file=sys.stderr)
        return 1
    print("repo_hygiene=ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
