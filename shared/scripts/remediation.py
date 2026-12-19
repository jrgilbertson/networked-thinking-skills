from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any
import unicodedata

from shared.scripts.markdown_parse import DECAYED_LATEX_SUFFIXES, decayed_latex_commands


class RemediationError(Exception):
    pass


# The on-disk byte sequence each decayed command leaves behind, so a write
# that hides one from the detector can be told from a write that repaired it.
DECAYED_FORMS = {command: character + suffix for character, suffix, command in DECAYED_LATEX_SUFFIXES}
REPAIR_KEYS = {"note_path", "approved", "find", "replace", "expected_occurrences"}


def validate_repairs(repairs: Any) -> list[dict[str, Any]]:
    """Validate the entire batch before the first read. Check live matches just before writing."""
    if not isinstance(repairs, list):
        raise RemediationError("spec must be a JSON array of repairs")

    validated = []
    for index, entry in enumerate(repairs):
        if not isinstance(entry, dict):
            raise RemediationError(f"Repair {index} must be an object")
        repair = dict(entry)
        extra = repair.keys() - REPAIR_KEYS
        if extra:
            raise RemediationError(f"Repair {index} has unsupported keys: {', '.join(sorted(map(str, extra)))}")
        missing = REPAIR_KEYS - repair.keys()
        if missing:
            raise RemediationError(f"Repair {index} requires {', '.join(sorted(missing))}")
        if repair["approved"] is not True:
            raise RemediationError(f"Repair {index} requires approval")

        path = repair["note_path"]
        if (
            not isinstance(path, str)
            or "\\" in path
            or ":" in path
            or any(ord(char) < 32 or ord(char) == 127 for char in path)
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or PurePosixPath(path).suffix != ".md"
        ):
            raise RemediationError(f"Repair {index} requires a vault-relative .md note_path")

        for key in ("find", "replace"):
            if not isinstance(repair[key], str) or not repair[key]:
                raise RemediationError(f"Repair {index} requires a non-empty {key}")
        expected = repair["expected_occurrences"]
        if type(expected) is not int or expected < 1:
            raise RemediationError(f"Repair {index} requires a positive integer expected_occurrences")
        _assert_replacement_repairs(repair, index)
        validated.append(repair)
    return validated


def _assert_replacement_repairs(repair: dict[str, Any], index: int) -> None:
    """Require exactly the fragment with its decayed commands restored.

    Check raw control characters before any write. The Markdown detector
    masks code and tab-indented lines, which would hide a leading tab in a
    fragment that actually occurs in the middle of a line. In particular,
    JSON `"\\times"` represents a tab followed by `imes`. The literal command
    needs a doubled backslash, `"\\\\times"`.
    """
    find, replace = repair["find"], repair["replace"]
    if find in replace:
        raise RemediationError(
            f"Repair {index} replacement contains the string it replaces, so it cannot repair"
        )
    if not any(unicodedata.category(character) == "Cc" for character in find):
        raise RemediationError(f"Repair {index} find carries no control character")
    carried = sorted({character for character in replace if _is_non_printing(character)})
    if carried:
        codepoints = ", ".join(f"U+{ord(character):04X}" for character in carried)
        raise RemediationError(
            f"Repair {index} replacement carries non-printing character(s) {codepoints}. "
            "Use only visible text in a replacement."
        )
    if _restored(find) != replace:
        raise RemediationError(
            f"Repair {index} replacement must equal its find string with the decay restored. "
            "A repair may change nothing else."
        )


def _commands_repaired_by(before: str, find: str) -> dict[str, int]:
    """Count commands within matched spans, including repeated commands.

    Use the character after each decayed form in the note. A fragment
    ending at the form would otherwise earn credit even if the next
    character in the note was a letter.
    """
    repaired: dict[str, int] = {}
    for span_start in _occurrences_of(before, find):
        span_end = span_start + len(find)
        for command, form in DECAYED_FORMS.items():
            for start in _occurrences_of(before, form):
                if start < span_start or start + len(form) > span_end:
                    continue
                following = before[start + len(form):start + len(form) + 1]
                if not following.isalpha():
                    repaired[command] = repaired.get(command, 0) + 1
    return repaired


def _visible_occurrences(text: str) -> dict[str, int]:
    """How many decayed occurrences the detector actually reports.

    Asks `decayed_latex_commands` rather than re-deriving its masking, so this
    cannot drift from the rules the audit applies. Each occurrence is tested
    by neutralising every other occurrence of the same command with a
    stand-in of identical length that keeps the leading control character, so
    the note's line structure and every mask stay exactly as they were and the
    only thing that changes is which occurrence is left to report.
    """
    counts: dict[str, int] = {}
    for command, form in DECAYED_FORMS.items():
        starts = _occurrences_of(text, form)
        if not starts:
            continue
        stand_in = form[0] + "Z" + form[2:]
        for kept in starts:
            probe = text
            for start in starts:
                if start != kept:
                    probe = probe[:start] + stand_in + probe[start + len(form):]
            if command in decayed_latex_commands(probe):
                counts[command] = counts.get(command, 0) + 1
    return counts


def _occurrences_of(text: str, form: str) -> list[int]:
    starts: list[int] = []
    start = text.find(form)
    while start != -1:
        starts.append(start)
        start = text.find(form, start + 1)
    return starts


def _restored(text: str) -> str:
    """Turn each decayed form in a string into the command it reconstructs to.

    The forward direction. Re-decaying the replacement and comparing it to the
    find string looks equivalent and is not: it rewrites commands that were
    already intact, so a find window holding one is refused although the
    repair is correct. `DECAYED_LATEX_SUFFIXES` is ordered longest suffix
    first, so no shorter form matches inside a longer one.
    """
    restored: list[str] = []
    index = 0
    while index < len(text):
        for character, suffix, command in DECAYED_LATEX_SUFFIXES:
            form = character + suffix
            if not text.startswith(form, index):
                continue
            following = text[index + len(form):index + len(form) + 1]
            if following.isalpha():
                continue
            restored.append(command)
            index += len(form)
            break
        else:
            restored.append(text[index])
            index += 1
    return "".join(restored)


def _is_non_printing(character: str) -> bool:
    """Control, format and line or paragraph separator characters.

    The range matters beyond the C0 block this repair removes, because
    `str.splitlines()` also breaks on U+0085, U+2028 and U+2029 while the
    app's own `split("\\n")` does not. A replacement carrying one of those
    moves the detector's line boundaries without moving the note's, which can
    push an unrepaired command into a line the detector skips.
    """
    return unicodedata.category(character) in {"Cc", "Cf", "Zl", "Zp"}


def assert_expected_occurrences(repair: dict[str, Any], content: str) -> None:
    """Check the current note immediately before dispatching the replacement."""
    find = repair["find"]
    actual = content.count(find)
    expected = repair["expected_occurrences"]
    if actual != expected:
        raise RemediationError(
            f"{repair['note_path']}: expected {expected} occurrence(s) "
            f"but the note contains {actual}"
        )

    # A fragment can end just before a letter in the note. For example, a
    # newline followed by "eq" also matches a line beginning with "equation".
    if find.endswith(tuple(DECAYED_FORMS.values())):
        for start in _occurrences_of(content, find):
            end = start + len(find)
            if content[end:end + 1].isalpha():
                raise RemediationError(
                    f"{repair['note_path']}: decayed command is followed by a letter"
                )


def assert_repair_landed(repair: dict[str, Any], before: str, after: str) -> None:
    """Check for remaining, hidden or new decay and verify the exact substitution."""
    note_path = repair["note_path"]
    if repair["find"] in after:
        raise RemediationError(f"{note_path}: write did not land, the matched string is still present")

    # Restoring `\neq` merges lines. If the first line is tab-indented,
    # this can hide a surviving command from the detector. Count each
    # occurrence so fixing one `\times` cannot excuse hiding another.
    # Unbalanced fences can mask the entire note, leaving only the exact
    # substitution and residual-match checks in that case.
    before_counts = _visible_occurrences(before)
    after_counts = _visible_occurrences(after)
    repaired = _commands_repaired_by(before, repair["find"])

    # A line merge can also reveal existing decay. Only a command whose
    # bytes were absent before the write can have been introduced.
    present_before = {command for command, form in DECAYED_FORMS.items() if form in before}

    concealed: list[str] = []
    introduced: list[str] = []
    for command in sorted(set(before_counts) | set(after_counts)):
        expected = before_counts.get(command, 0) - repaired.get(command, 0)
        actual = after_counts.get(command, 0)
        if actual < expected:
            concealed.append(command)
        elif actual > expected and command not in present_before:
            introduced.append(command)

    if introduced:
        raise RemediationError(
            f"{note_path}: write introduced decayed command(s) {', '.join(introduced)}"
        )
    if concealed:
        raise RemediationError(
            f"{note_path}: write concealed decayed command(s) {', '.join(concealed)} "
            "from the audit rather than repairing them"
        )

    if after != before.replace(repair["find"], repair["replace"]):
        raise RemediationError(f"{note_path}: write changed more than the matched string")
