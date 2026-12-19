from __future__ import annotations

import argparse
from collections.abc import Callable
from contextlib import suppress
import json
from pathlib import Path
import signal
import sys
from typing import Any, TextIO

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from shared.scripts.obsidian_adapter import (
    COMMAND_TIMEOUT_SECONDS,
    DEFAULT_OBSIDIAN_BINARY,
    ObsidianAdapter,
    ObsidianTransportError,
)
from shared.scripts.remediation import (
    RemediationError,
    assert_expected_occurrences,
    assert_repair_landed,
    validate_repairs,
)


def execute_repairs(
    repairs: Any,
    adapter: ObsidianAdapter | None = None,
    *,
    vault: str,
    obsidian_binary: str = DEFAULT_OBSIDIAN_BINARY,
    on_written: Callable[[str], None] | None = None,
) -> list[str]:
    """Apply approved repairs through Obsidian and record each dispatched note once."""
    if not vault.strip():
        raise RemediationError("A vault name is required")
    validated = validate_repairs(repairs)
    if adapter is None:
        adapter = ObsidianAdapter(binary=obsidian_binary, timeout_seconds=COMMAND_TIMEOUT_SECONDS)

    dispatched: dict[str, None] = {}
    for repair in validated:
        note_path = repair["note_path"]
        try:
            before = adapter.read_note(note_path, vault=vault)
        except ObsidianTransportError as exc:
            raise RemediationError(str(exc)) from exc

        assert_expected_occurrences(repair, before)
        # An interrupt or timeout can arrive after the app writes the note
        # but before it replies. Record the path before sending the request.
        if note_path not in dispatched:
            dispatched[note_path] = None
            if on_written is not None:
                on_written(note_path)
        try:
            adapter.replace_in_note(
                note_path,
                find=repair["find"],
                replace=repair["replace"],
                expected_occurrences=repair["expected_occurrences"],
                expected_text=before,
                vault=vault,
            )
        except ObsidianTransportError as exc:
            raise RemediationError(f"{exc} Please inspect {note_path} before rerunning.") from exc

        try:
            after = adapter.read_note(note_path, vault=vault)
        except ObsidianTransportError as exc:
            raise RemediationError(str(exc)) from exc
        assert_repair_landed(repair, before, after)

    return list(dispatched)


def _unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    entry = dict(pairs)
    if len(entry) != len(pairs):
        raise RemediationError("Repair spec contains duplicate fields")
    return entry


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    dispatched: list[str] = []
    _install_termination_handler()
    try:
        repairs = json.loads(args.spec.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields)
        execute_repairs(
            repairs,
            vault=args.vault,
            obsidian_binary=args.obsidian_binary,
            on_written=dispatched.append,
        )
        _announce(f"operation_count={len(repairs)}")
        _announce(f"dispatched_note_count={len(dispatched)}")
    except (RemediationError, OSError, ValueError) as exc:
        _warn(str(exc))
        _report_dispatched(dispatched)
        return 1
    except BaseException:
        _report_dispatched(dispatched)
        raise
    return 0


def _install_termination_handler() -> None:
    """Route SIGTERM through the reporting path, where the platform allows it."""
    with suppress(AttributeError, ValueError, OSError):
        signal.signal(signal.SIGTERM, _raise_on_termination)


def _raise_on_termination(signal_number: int, frame: object) -> None:
    raise KeyboardInterrupt(f"terminated by signal {signal_number}")


def _emit(message: str, *streams: TextIO) -> None:
    for stream in streams:
        if stream is None:
            continue
        try:
            print(message, file=stream, flush=True)
            return
        except BrokenPipeError:
            # A buffered pipe would be flushed again at interpreter shutdown,
            # turning a completed repair into a failed run (exit status 120).
            # Capture shims may fail on close or omit it altogether.
            with suppress(Exception):
                stream.close()
        except Exception:
            continue


def _announce(message: str) -> None:
    _emit(message, sys.stdout, sys.stderr)


def _warn(message: str) -> None:
    _emit(message, sys.stderr, sys.stdout)


def _report_dispatched(dispatched: list[str]) -> None:
    for note_path in dispatched:
        _warn(f"dispatched_note={note_path}")
    _warn(f"dispatched_note_count={len(dispatched)}")


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Apply approved decayed-LaTeX repairs through Obsidian.")
    parser.add_argument("--spec", required=True, type=Path, help="JSON array of approved repairs.")
    parser.add_argument("--vault", required=True, help="Vault name to write to.")
    parser.add_argument("--obsidian-binary", default=DEFAULT_OBSIDIAN_BINARY)
    args = parser.parse_args(argv)
    if not args.vault.strip():
        parser.error("--vault requires a non-empty name")
    return args


if __name__ == "__main__":
    raise SystemExit(main())
