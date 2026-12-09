from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
import re

from shared.scripts.audit_review_report import (
    ReviewError,
    ReviewOutcome,
    ReviewReport,
    add_item,
    identity,
    new_report,
    parse_report,
    render_report,
    table_safe,
)
from shared.scripts.finding_codes import FINDING_MESSAGES
from shared.scripts.scoring import BUCKET_ORDER, NO_CHANGE_BUCKET, PRIORITY_ORDER


def render_markdown_report(
    rows: Iterable[dict[str, object]],
    manifest: dict[str, object],
    *,
    existing_report: str | None = None,
) -> str:
    return _render_model_led_report(list(rows), manifest, existing_report=existing_report)


def _row_sort_key(row: dict[str, object]) -> tuple[int, int, str]:
    priority = _bucket_key(row)
    score = row.get("score")
    score_sort = score if isinstance(score, int) else 101
    return (
        BUCKET_ORDER.index(priority),
        score_sort,
        str(row.get("note_path") or row.get("note_link") or ""),
    )


def _bucket_key(row: dict[str, object]) -> str:
    priority = row.get("priority")
    if priority is None:
        return NO_CHANGE_BUCKET
    text = str(priority)
    if text not in PRIORITY_ORDER:
        raise ValueError(f"Unexpected priority value: {text!r}")
    return text


def _plain(value: object) -> str:
    text = " ".join(str(value).split())
    return re.sub(r"([\\`*_\[\]<>])", r"\\\1", text)


def _quality_action(code: str) -> str:
    short_actions = {
        "title_body_mismatch": "Align the filename, title and Definition.",
        "dae_sentence_case": "Capitalize the first visible letter of the affected DAE sentence.",
        "factual_risk": "Verify the flagged claim against its source.",
    }
    return short_actions.get(code, FINDING_MESSAGES[code])


def _model_led_actions(row: dict[str, object]) -> list[str]:
    checks = [c for c in row["integrity_checks"] if c["status"] == "failed"]
    exact_codes = {
        "frontmatter": "missing_frontmatter",
        "parent_link": "missing_parent",
        "card_markers": "malformed_anki",
        "literal_corruption": "decayed_latex_command",
    }
    represented = {exact_codes.get(c["code"]) for c in checks}
    actions = []
    for finding in row["findings"]:
        if finding["code"] in represented:
            continue
        action = _quality_action(finding["code"])
        reason = finding["message"]
        label = "Fact-check pending" if finding["code"] == "factual_risk" else "Note quality"
        suffix = "" if reason == action else " " + _report_text(reason)
        actions.append(f"**{_plain(action)}** {label}.{suffix}")
    for check in checks:
        label = "Anki integrity" if check["source"] == "anki" else "Exact integrity check"
        actions.append(f"**{_report_text(check['message'])}** {label}.")
    if row["review_status"] != "reviewed":
        actions.append(f"Complete model review ({row['review_status']}); quality is unscored.")
    return list(dict.fromkeys(actions))


def _action_advice(action: str) -> tuple[int, str] | None:
    matched = re.match(
        r"^\*\*(.*?)\*\* (Note quality|Fact-check pending|Exact integrity check|Anki integrity)\.",
        action,
    )
    if matched is None:
        return None
    integrity = matched[2] in {"Exact integrity check", "Anki integrity"}
    return (0, _plain(matched[1])) if integrity else (1, matched[1])


def _report_text(value: object) -> str:
    return str(value).strip().replace("<!--", "&lt;!--").replace("-->", "--&gt;")


def _render_model_led_report(
    rows: list[dict[str, object]],
    manifest: dict[str, object],
    *,
    existing_report: str | None = None,
) -> str:
    rows = sorted(rows, key=_row_sort_key)
    coverage = manifest["model_coverage"]
    total = manifest["total_notes"]
    unfinished = total - coverage["reviewed"]
    queue = [row for row in rows if row.get("priority") in PRIORITY_ORDER or row["review_status"] != "reviewed"]
    unchanged = sum(row["review_status"] == "reviewed" and row["clean"] and row["priority"] is None for row in rows)
    counts = {p: sum((row["priority"] or "P3") == p for row in queue) for p in PRIORITY_ORDER}
    if queue:
        first = next(p for p in PRIORITY_ORDER if counts[p])
        first_actions = []
        for row in queue:
            if (row["priority"] or "P3") == first:
                advice = [entry for action in _model_led_actions(row) if (entry := _action_advice(action)) is not None]
                first_actions.extend(text for _, text in sorted(advice, key=lambda entry: entry[0]))
        actions = list(dict.fromkeys(first_actions))
        recommendation = " ".join(actions[:2])
        recommendation += " Review related concepts together, with priority ordered within each group. Address urgent integrity failures first."
        if unfinished:
            recommendation += f" Finish model review for {unfinished} notes before treating this audit as complete."
    elif unfinished:
        recommendation = f"Finish model review for {unfinished} notes before drawing a conclusion."
    else:
        recommendation = "No actions were identified in the completed review and checks."
    lines = [
        "# Atomic note audit",
        "",
        "## Recommendation",
        "",
        recommendation,
        "",
        "## Coverage",
        "",
        f"At audit capture: {coverage['reviewed']} / {total} model-reviewed. {len(queue)} notes flagged; {unchanged} need no changes.",
    ]
    states = [f"{coverage[s]} {s}" for s in ("pending", "failed", "unavailable", "stale") if coverage[s]]
    if states:
        lines.append("Unfinished: " + "; ".join(states) + ".")
    pending_facts = sum(bool(row["fact_check_required"]) for row in rows)
    if pending_facts:
        lines.append(f"Fact-checks pending: {pending_facts}; model review does not verify those claims.")
    anki = manifest["integrity_coverage"].get("anki", {})
    checked = anki.get("passed", 0) + anki.get("failed", 0)
    lines.append(f"Anki: {checked} / {total} checked; {anki.get('not_checked', total)} not checked.")
    coverage_lines = lines[lines.index("## Coverage") + 2:]
    evidence = manifest.get("outputs", {}).get("evidence")
    suffix = "\n"
    if evidence:
        path = Path(str(evidence))
        link = path.resolve().as_uri() if path.is_absolute() else path.as_posix().replace(" ", "%20")
        suffix += f"[Supporting evidence](<{link}>) (optional temporary artifacts)\n"
    if existing_report is None:
        report = new_report(str(manifest["run_id"]), str(manifest["audit_mode"]), "\n".join(lines), suffix=suffix)
    else:
        report = parse_report(existing_report, run_id=str(manifest["run_id"]), scope=str(manifest["audit_mode"]))
        report.prefix = _refresh_recommendation(report, recommendation)
        report.prefix = _refresh_coverage(report.prefix, coverage_lines)
    for row in queue:
        actions = [
            (identity(str(row.get("content_hash", "unknown")) + "\0" + action), action)
            for action in _model_led_actions(row)
        ]
        add_item(report, str(row["note_path"]), str(row["priority"] or "P3"), actions)
    for decision in manifest.get("decisions", []):
        row = next(r for r in rows if r["note_path"] == decision["note_path"])
        action_id = "legacy-" + identity(str(decision))
        item = add_item(
            report,
            str(row["note_path"]),
            str(row["priority"] or "P3"),
            [(action_id, "Prior recorded decision; original action scope unknown.")],
        )
        event_id = "legacy-" + identity(str(decision))
        if not any(o.id == event_id for o in item.outcomes):
            label = "Held" if decision["status"] == "held" else "Reported completed"
            text = f"**{label} — date and verification unknown** Source: audit manifest. {_report_text(decision['message'])}"
            item.outcomes.append(ReviewOutcome(event_id, action_id, table_safe(text)))
    return render_report(report, include_summary=True)


def _refresh_recommendation(report: ReviewReport, recommendation: str) -> str:
    heading, coverage = "## Recommendation\n\n", "\n\n## Coverage\n\n"
    if report.prefix.count(heading) != 1 or report.prefix.count(coverage) != 1:
        raise ReviewError("Recommendation heading was edited; reconcile before regeneration")
    before, after = report.prefix.split(heading, 1)
    current, rest = after.split(coverage, 1)
    if current == recommendation:
        return report.prefix
    known_actions = set()
    for item in report.items:
        for action in item.actions:
            advice = _action_advice(action.text.replace(r"\|", "|"))
            if advice is not None:
                known_actions.add(advice[1])
    parts = current.rsplit(" Start with ", 1)
    generated = current == "No actions were identified in the completed review and checks." or re.fullmatch(
        r"Finish model review for [0-9]+ notes before drawing a conclusion\.", current
    ) is not None
    if len(parts) == 2:
        actions, next_steps = parts
        known = not actions or actions in known_actions or any(
            actions.startswith(first + " ") and actions[len(first) + 1:] in known_actions for first in known_actions
        )
        generated = known and re.fullmatch(
            r"P[0-3] \([0-9]+ notes?\), then work through the remaining priorities\."
            r"(?: Finish model review for [0-9]+ notes before treating this audit as complete\.)?",
            next_steps,
        ) is not None
    parts = current.rsplit(
        " Review related concepts together, with priority ordered within each group. Address urgent integrity failures first.",
        1,
    )
    if len(parts) == 2:
        actions, tail = parts
        known = not actions or actions in known_actions or any(
            actions.startswith(first + " ") and actions[len(first) + 1:] in known_actions for first in known_actions
        )
        generated = known and re.fullmatch(
            r"(?: Finish model review for [0-9]+ notes before treating this audit as complete\.)?",
            tail,
        ) is not None
    if not generated:
        raise ReviewError("Recommendation text was edited; reconcile before regeneration")
    return before + heading + recommendation + coverage + rest


def _refresh_coverage(prefix: str, coverage_lines: list[str]) -> str:
    heading = "## Coverage\n\n"
    if prefix.count(heading) != 1:
        raise ReviewError("Coverage heading was edited; reconcile before regeneration")
    before, after = prefix.split(heading, 1)
    managed = re.compile(r"^(?:At audit capture:|[0-9]+ / [0-9]+ model-reviewed\.|Unfinished:|Fact-checks pending:|Anki:)")
    generated = re.compile(
        r"(?:[0-9]+ / [0-9]+ model-reviewed\. [0-9]+ need action; [0-9]+ need no changes\."
        r"|At audit capture: [0-9]+ / [0-9]+ model-reviewed\. [0-9]+ notes flagged; [0-9]+ need no changes\."
        r"|Unfinished: [0-9]+ (?:pending|failed|unavailable|stale)"
        r"(?:; [0-9]+ (?:pending|failed|unavailable|stale))*\."
        r"|Fact-checks pending: [0-9]+; model review does not verify those claims\."
        r"|Anki: [0-9]+ / [0-9]+ checked; [0-9]+ not checked\.)"
    )
    retained = []
    for line in after.splitlines(keepends=True):
        if managed.match(line):
            if not generated.fullmatch(line.rstrip("\r\n")):
                raise ReviewError("Coverage summary was edited; reconcile before regeneration")
        else:
            retained.append(line)
    return before + heading + "\n".join(coverage_lines) + "\n" + "".join(retained)
