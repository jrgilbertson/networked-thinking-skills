from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import PurePosixPath
import re


FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(?:(.*?)\r?\n)?---[ \t]*(?:\r?\n|\Z)", re.DOTALL)
WIKILINK_RE = re.compile(r"!\[\[([^\[\]\r\n]+)\]\]|\[\[([^\[\]\r\n]+)\]\]")
HEADING_RE = re.compile(r"^[ ]{0,3}#{1,6}[ \t]+([^\r\n]+?)[ \t]*\r?$", re.MULTILINE)
FENCE_START_RE = re.compile(r"^[ ]{0,3}(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"(`+)(?:(?!\1)[^\r\n])*?\1")
HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
HTML_TAG_RE = re.compile(r"<[^>]+>")
LIST_MARKER_RE = re.compile(r"(?:[-*+]|\d+[.)])[ \t]+")
WORD_RE = re.compile(r"\b[\w'-]+\b")
CLOZE_RE = re.compile(r"\{\{c\d+::(.*?)(?:::.*?)?\}\}")
TIMESTAMP_PREFIX_RE = re.compile(r"^\d{12}\s+")
BACK_LINE_RE = re.compile(r"^[ \t]*Back:[ \t]*(.*)$", re.IGNORECASE)
EXTRA_LINE_RE = re.compile(r"^[ \t]*Extra:[ \t]*(.*)$", re.IGNORECASE)
TRAILING_LABEL_LINE_RE = re.compile(
    r"^(?:appendix:|sources?:?)[ \t]*$",
    re.IGNORECASE,
)
DISPLAY_MATH_FENCE_RE = re.compile(r"^[ \t]*\$\$[ \t]*$")
TARGET_DECK_LINE_RE = re.compile(r"^[ \t]*TARGET DECK:[^\r\n]*$", re.IGNORECASE)
LEADING_INLINE_MATH_RE = re.compile(r"^\$[^$\r\n]+\$")
INLINE_MATH_SPAN_RE = re.compile(r"\$[^$\r\n]+\$")
LEADING_INLINE_CODE_RE = re.compile(r"^[*_]*(`+)(?:(?!\1)[^\r\n])+?\1")
NON_PROSE_OPENER_RE = re.compile(r"^\s*(?:#|[-*+]\s|\d+[.)]\s|>|\||!\[|[\w-]+::)")
# Control character, the letters left behind, and the command they reconstruct
# to. Longest suffix first, so the guard on the following character decides
# only the genuinely ambiguous tails.
DECAYED_LATEX_SUFFIXES = (
    ("\t", "imes", r"\times"),
    ("\t", "frac", r"\tfrac"),
    ("\t", "heta", r"\theta"),
    ("\t", "ext", r"\text"),
    ("\t", "an", r"\tan"),
    ("\n", "eq", r"\neq"),
    ("\t", "o", r"\to"),
)


@dataclass(frozen=True)
class DaeAnalysis:
    present: bool
    shape: str | None = None
    definition_word_count: int | None = None
    analogy_word_count: int | None = None
    example_word_count: int | None = None
    definition_too_short: bool = False
    definition_too_long: bool = False
    has_definition: bool = False
    has_analogy: bool = False
    has_example: bool = False


def extract_frontmatter(markdown: str) -> tuple[str | None, str]:
    match = FRONTMATTER_RE.match(markdown)
    if not match:
        return None, markdown
    return match.group(1) or "", markdown[match.end():]


def _line_break(line: str) -> str:
    if line.endswith("\r\n"):
        return "\r\n"
    if line.endswith("\n"):
        return "\n"
    return ""


def _is_closing_fence(line: str, fence_char: str, fence_length: int) -> bool:
    pattern = rf"^[ ]{{0,3}}{re.escape(fence_char)}{{{fence_length},}}[ \t]*(?:\r?\n)?\Z"
    return re.match(pattern, line) is not None


def _find_html_comment_start_outside_inline_code(line: str) -> int:
    search_start = 0
    for match in INLINE_CODE_RE.finditer(line):
        comment_start = line.find("<!--", search_start, match.start())
        if comment_start != -1:
            return comment_start
        search_start = match.end()
    return line.find("<!--", search_start)


def _active_list_content_indent(
    indent_width: int, list_contexts: list[tuple[int, int]]
) -> int | None:
    active_indents = [
        content_indent
        for _, content_indent in list_contexts
        if content_indent <= indent_width and indent_width - content_indent < 4
    ]
    if not active_indents:
        return None
    return max(active_indents)


def _list_marker_content_indent(
    line: str, content: str, list_marker: re.Match[str]
) -> int:
    leading_length = len(line) - len(content)
    marker_end = leading_length + list_marker.end()
    return len(line[:marker_end].expandtabs(4))


def _list_item_text(line: str, content: str, list_marker: re.Match[str]) -> str:
    leading_length = len(line) - len(content)
    return line[leading_length + list_marker.end():]


def _list_marker_prefix(line: str, content: str, list_marker: re.Match[str]) -> str:
    leading_length = len(line) - len(content)
    return line[:leading_length + list_marker.end()]


def _strip_indent_width(line: str, indent_width: int) -> str:
    index = 0
    width = 0
    while index < len(line) and width < indent_width:
        if line[index] == " ":
            width += 1
        elif line[index] == "\t":
            width += 4
        else:
            break
        index += 1
    if width >= indent_width:
        return line[index:]
    return line


def _update_list_contexts(
    list_contexts: list[tuple[int, int]],
    line: str,
    indent_width: int,
    content: str,
    list_marker: re.Match[str] | None,
    should_skip_update: bool,
) -> list[tuple[int, int]]:
    if should_skip_update or content.strip(" \t\r\n") == "":
        return list_contexts
    if list_marker is not None:
        content_indent = _list_marker_content_indent(line, content, list_marker)
        return [
            context
            for context in list_contexts
            if context[0] < indent_width
        ] + [(indent_width, content_indent)]
    return [
        context
        for context in list_contexts
        if context[1] <= indent_width
    ]


def _mask_fenced_code_blocks(markdown: str) -> str:
    masked_lines: list[str] = []
    in_fence = False
    fence_char = ""
    fence_length = 0
    fence_content_indent: int | None = None
    in_html_comment = False
    list_contexts: list[tuple[int, int]] = []

    for line in markdown.splitlines(keepends=True):
        indent_width = _indent_width(line)
        content = line.lstrip(" \t")
        list_marker = LIST_MARKER_RE.match(content)
        active_content_indent = _active_list_content_indent(indent_width, list_contexts)

        if in_fence:
            masked_lines.append(_line_break(line))
            fence_line = line
            if fence_content_indent is not None:
                fence_line = _strip_indent_width(line, fence_content_indent)
            if _is_closing_fence(fence_line, fence_char, fence_length):
                in_fence = False
                fence_content_indent = None
            continue

        if in_html_comment:
            masked_lines.append(line)
            if "-->" in line:
                in_html_comment = False
            continue

        if list_marker is not None and (
            not _is_indented_code_line(line) or active_content_indent is not None
        ):
            list_content_indent = _list_marker_content_indent(line, content, list_marker)
            list_fence_line = _list_item_text(line, content, list_marker)
            match = FENCE_START_RE.match(list_fence_line)
            if match:
                fence = match.group(1)
                in_fence = True
                fence_char = fence[0]
                fence_length = len(fence)
                fence_content_indent = list_content_indent
                masked_lines.append(_list_marker_prefix(line, content, list_marker) + _line_break(line))
                list_contexts = _update_list_contexts(
                    list_contexts,
                    line,
                    indent_width,
                    content,
                    list_marker,
                    False,
                )
                continue

        fence_line = line
        if active_content_indent is not None:
            fence_line = _strip_indent_width(line, active_content_indent)
        match = FENCE_START_RE.match(fence_line)
        if match:
            fence = match.group(1)
            in_fence = True
            fence_char = fence[0]
            fence_length = len(fence)
            fence_content_indent = active_content_indent
            masked_lines.append(_line_break(line))
            continue

        comment_start = _find_html_comment_start_outside_inline_code(line)
        if comment_start != -1 and not (
            _is_indented_code_line(line) and active_content_indent is None
        ):
            in_html_comment = "-->" not in line[comment_start + 4:]

        masked_lines.append(line)
        list_contexts = _update_list_contexts(
            list_contexts,
            line,
            indent_width,
            content,
            list_marker,
            _is_indented_code_line(line) and active_content_indent is None,
        )

    return "".join(masked_lines)


def _mask_indented_code_blocks(markdown: str) -> str:
    masked_lines: list[str] = []
    list_contexts: list[tuple[int, int]] = []

    for line in markdown.splitlines(keepends=True):
        indent_width = _indent_width(line)
        content = line.lstrip(" \t")
        list_marker = LIST_MARKER_RE.match(content)
        active_content_indent = _active_list_content_indent(indent_width, list_contexts)
        should_mask = _is_indented_code_line(line) and active_content_indent is None

        if should_mask:
            masked_lines.append(_line_break(line))
        else:
            masked_lines.append(line)

        list_contexts = _update_list_contexts(
            list_contexts,
            line,
            indent_width,
            content,
            list_marker,
            should_mask,
        )

    return "".join(masked_lines)


def _is_indented_code_line(line: str) -> bool:
    leading_whitespace = line[: len(line) - len(line.lstrip(" \t"))]
    return leading_whitespace.startswith("    ") or "\t" in leading_whitespace


def _indent_width(line: str) -> int:
    width = 0
    for char in line:
        if char == " ":
            width += 1
        elif char == "\t":
            width += 4
        else:
            break
    return width


def _mask_text_preserving_line_breaks(text: str) -> str:
    return "".join(char if char in "\r\n" else " " for char in text)


def _mask_html_comments(markdown: str) -> str:
    return HTML_COMMENT_RE.sub(lambda match: _mask_text_preserving_line_breaks(match.group(0)), markdown)


def _mask_inline_code_spans(markdown: str) -> str:
    return INLINE_CODE_RE.sub(lambda match: _mask_text_preserving_line_breaks(match.group(0)), markdown)


def _structural_markdown(markdown: str) -> str:
    _, body = extract_frontmatter(markdown)
    without_fenced_code = _mask_fenced_code_blocks(body)
    without_indented_code = _mask_indented_code_blocks(without_fenced_code)
    without_inline_code = _mask_inline_code_spans(without_indented_code)
    return _mask_html_comments(without_inline_code)


def extract_wikilinks(markdown: str) -> list[str]:
    targets: list[str] = []
    link_markdown = _wikilink_markdown(markdown)
    inline_code_spans = [
        (match.start(), match.end())
        for match in INLINE_CODE_RE.finditer(link_markdown)
    ]
    for match in WIKILINK_RE.finditer(link_markdown):
        if _is_contained_by_any_span(match.start(), match.end(), inline_code_spans):
            continue
        link = match.group(1) or match.group(2)
        target = link.split("|", 1)[0].strip()
        targets.append(target)
    return targets


def _wikilink_markdown(markdown: str) -> str:
    _, body = extract_frontmatter(markdown)
    without_fenced_code = _mask_fenced_code_blocks(body)
    without_indented_code = _mask_indented_code_blocks(without_fenced_code)
    return _mask_html_comments_outside_inline_code(without_indented_code)


def _is_contained_by_any_span(start: int, end: int, spans: list[tuple[int, int]]) -> bool:
    return any(span_start <= start and end <= span_end for span_start, span_end in spans)


def _is_position_inside_any_span(position: int, spans: list[tuple[int, int]]) -> bool:
    return any(span_start <= position < span_end for span_start, span_end in spans)


def _mask_html_comments_outside_inline_code(markdown: str) -> str:
    inline_code_spans = [
        (match.start(), match.end())
        for match in INLINE_CODE_RE.finditer(markdown)
    ]
    comment_ranges: list[tuple[int, int]] = []
    position = 0
    while True:
        start = markdown.find("<!--", position)
        if start == -1:
            break
        if _is_position_inside_any_span(start, inline_code_spans):
            position = start + 4
            continue
        end = markdown.find("-->", start + 4)
        if end == -1:
            comment_ranges.append((start, len(markdown)))
            break
        comment_ranges.append((start, end + 3))
        position = end + 3
    if not comment_ranges:
        return markdown
    chunks: list[str] = []
    position = 0
    for start, end in comment_ranges:
        chunks.append(markdown[position:start])
        chunks.append(_mask_text_preserving_line_breaks(markdown[start:end]))
        position = end
    chunks.append(markdown[position:])
    return "".join(chunks)


def pair_display_math_fences(body: str) -> tuple[dict[int, int], set[int]]:
    """Return (close_to_open, fence_lines) for non-masked $$ fences in body."""
    masked = _mask_html_comments(
        _mask_indented_code_blocks(_mask_fenced_code_blocks(body))
    )
    close_to_open: dict[int, int] = {}
    fence_lines: set[int] = set()
    open_line: int | None = None
    for idx, line in enumerate(masked.splitlines()):
        if DISPLAY_MATH_FENCE_RE.match(line):
            fence_lines.add(idx)
            if open_line is None:
                open_line = idx
            else:
                close_to_open[idx] = open_line
                open_line = None
    return close_to_open, fence_lines


def _normalize_heading_text(heading: str) -> str:
    return re.sub(r"\s+#+\s*$", "", heading.strip()).strip()


def extract_structural_heading_lines(markdown: str) -> list[tuple[int, int, str]]:
    """Return structural headings as body-relative line number, level, and text."""
    headings: list[tuple[int, int, str]] = []
    for line_number, line in enumerate(_structural_markdown(markdown).splitlines(keepends=True)):
        match = HEADING_RE.match(line)
        if match:
            marker = line.lstrip(" ").split(None, 1)[0]
            headings.append((line_number, len(marker), _normalize_heading_text(match.group(1))))
    return headings


def extract_headings(markdown: str) -> list[str]:
    return [
        heading
        for _, _, heading in extract_structural_heading_lines(markdown)
    ]


def has_dae_sections(markdown: str) -> bool:
    return analyze_dae(markdown).present


def analyze_dae(markdown: str) -> DaeAnalysis:
    analyses = [_analyze_plain_prose_dae(markdown)]
    analyses.extend(_analyze_anki_card_dae(card) for card in _extract_anki_card_texts(markdown))
    return max(analyses, key=_analysis_rank)


def count_rendered_words(markdown: str) -> int:
    text = _render_wikilinks_for_word_count(markdown)
    text = CLOZE_RE.sub(lambda match: match.group(1), text)
    text = HTML_COMMENT_RE.sub(" ", text)
    return len(WORD_RE.findall(text))


def count_anki_blocks(markdown: str) -> dict[str, int]:
    counts = {"START": 0, "END": 0}
    for line in _structural_markdown(markdown).splitlines():
        if line in counts:
            counts[line] += 1
    return counts


def _analysis_rank(analysis: DaeAnalysis) -> tuple[int, int, int, int]:
    return (
        int(analysis.present),
        int(analysis.definition_too_long),
        int(analysis.has_analogy) + int(analysis.has_example),
        analysis.definition_word_count or 0,
    )


def _analyze_plain_prose_dae(markdown: str) -> DaeAnalysis:
    paragraphs = _prose_paragraphs(_plain_prose_dae_region(markdown))
    if not paragraphs:
        return DaeAnalysis(present=False, shape="plain-prose")
    return _build_plain_prose_dae_analysis(paragraphs)


def _plain_prose_dae_region(markdown: str) -> str:
    _, body = extract_frontmatter(markdown)
    body_lines = body.splitlines()
    structural_lines = _structural_markdown(markdown).splitlines()
    start_line = 0
    for line_number, level, _ in extract_structural_heading_lines(markdown):
        if level == 1:
            start_line = line_number + 1
            break
    end_line = len(body_lines)
    for index, line in enumerate(structural_lines[start_line:], start=start_line):
        if line.strip() == "START" or TRAILING_LABEL_LINE_RE.match(line):
            end_line = index
            break
    region_lines = []
    for line, structural_line in zip(
        body_lines[start_line:end_line],
        structural_lines[start_line:end_line],
    ):
        if TARGET_DECK_LINE_RE.match(structural_line):
            continue
        region_lines.append(line)
    return "\n".join(region_lines).strip()


def _build_plain_prose_dae_analysis(paragraphs: list[str]) -> DaeAnalysis:
    component_paragraphs = paragraphs[1:]
    analogy_index = _first_matching_index(
        component_paragraphs,
        lambda paragraph: _looks_like_analogy(paragraph) and not _starts_with_example(paragraph),
    )
    min_example_index = 0 if analogy_index is None else analogy_index + 1
    example_index = _first_matching_index(
        component_paragraphs,
        _starts_with_example,
        start=min_example_index,
    )
    return _dae_analysis_from_components(
        "plain-prose",
        definition=paragraphs[0],
        analogy=component_paragraphs[analogy_index] if analogy_index is not None else None,
        example=component_paragraphs[example_index] if example_index is not None else None,
    )


def _analyze_anki_card_dae(card_text: str) -> DaeAnalysis:
    card_type, body = _split_card_type(card_text)
    if card_type == "basic":
        return _analyze_basic_card_dae(body)
    if card_type == "cloze":
        return _analyze_cloze_card_dae(body)
    return DaeAnalysis(present=False, shape=card_type or "anki")


def _analyze_basic_card_dae(card_body: str) -> DaeAnalysis:
    back_text = _extract_back_text(card_body)
    if back_text is None:
        return DaeAnalysis(present=False, shape="Basic")
    paragraphs = _prose_paragraphs(back_text)
    if not paragraphs:
        return DaeAnalysis(present=False, shape="Basic")
    return _build_dae_analysis(
        "Basic",
        definition=paragraphs[0],
        analogy_paragraphs=paragraphs[1:],
        example_paragraphs=paragraphs[1:],
    )


def _analyze_cloze_card_dae(card_body: str) -> DaeAnalysis:
    before_extra, extra = _split_extra_text(card_body)
    if extra is None:
        return DaeAnalysis(present=False, shape="Cloze")
    definition_paragraphs = _prose_paragraphs(before_extra)
    if not definition_paragraphs:
        return DaeAnalysis(present=False, shape="Cloze")
    extra_paragraphs = _prose_paragraphs(extra)
    return _build_dae_analysis(
        "Cloze",
        definition=definition_paragraphs[0],
        analogy_paragraphs=extra_paragraphs,
        example_paragraphs=extra_paragraphs,
    )


def _build_dae_analysis(
    shape: str,
    *,
    definition: str,
    analogy_paragraphs: list[str],
    example_paragraphs: list[str],
) -> DaeAnalysis:
    analogy = _first_matching_paragraph(analogy_paragraphs, _looks_like_analogy)
    example = _first_matching_paragraph(example_paragraphs, _starts_with_example)
    return _dae_analysis_from_components(
        shape,
        definition=definition,
        analogy=analogy,
        example=example,
    )


def _dae_analysis_from_components(
    shape: str,
    *,
    definition: str,
    analogy: str | None,
    example: str | None,
) -> DaeAnalysis:
    definition_word_count = count_rendered_words(definition)
    has_definition = definition_word_count > 0
    analogy_word_count = count_rendered_words(analogy) if analogy is not None else None
    example_word_count = count_rendered_words(example) if example is not None else None
    has_analogy = analogy_word_count is not None and analogy_word_count > 0
    has_example = example_word_count is not None and example_word_count > 0
    definition_too_short = has_definition and definition_word_count < 10
    definition_too_long = definition_word_count > 50
    return DaeAnalysis(
        present=(
            has_definition
            and not definition_too_short
            and not definition_too_long
            and has_analogy
            and has_example
        ),
        shape=shape,
        definition_word_count=definition_word_count if has_definition else None,
        analogy_word_count=analogy_word_count,
        example_word_count=example_word_count,
        definition_too_short=definition_too_short,
        definition_too_long=definition_too_long,
        has_definition=has_definition,
        has_analogy=has_analogy,
        has_example=has_example,
    )


def _dae_heading_sections(markdown: str) -> dict[str, str]:
    _, body = extract_frontmatter(markdown)
    body_lines = body.splitlines()
    structural_lines = _structural_markdown(markdown).splitlines()
    heading_lines = [
        (line_number, level, heading.casefold())
        for line_number, level, heading in extract_structural_heading_lines(markdown)
    ]
    first_trailing_label: int = len(body_lines)
    for i, line in enumerate(structural_lines):
        if TRAILING_LABEL_LINE_RE.match(line):
            first_trailing_label = i
            break
    sections: dict[str, str] = {}
    for index, (line_number, level, heading) in enumerate(heading_lines):
        if heading not in {"definition", "analogy", "example"}:
            continue
        end_line = len(body_lines)
        for next_line, next_level, _ in heading_lines[index + 1:]:
            if next_level <= level:
                end_line = next_line
                break
        # Clamp so plain trailing labels are never included in the section body.
        # Only apply when the trailing label is within (not before) this section.
        if first_trailing_label > line_number:
            end_line = min(end_line, first_trailing_label)
        sections[heading] = "\n".join(body_lines[line_number + 1:end_line]).strip()
    return sections


def _extract_anki_card_texts(markdown: str) -> list[str]:
    _, body = extract_frontmatter(markdown)
    body_lines = body.splitlines()
    structural_lines = _structural_markdown(markdown).splitlines()
    cards: list[str] = []
    start_line: int | None = None

    for index, line in enumerate(structural_lines):
        if line == "START":
            start_line = index
            continue
        if line == "END" and start_line is not None:
            cards.append("\n".join(body_lines[start_line + 1:index]).strip())
            start_line = None

    return cards


def _split_card_type(card_text: str) -> tuple[str | None, str]:
    lines = card_text.splitlines()
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped:
            return stripped.casefold(), "\n".join(lines[index + 1:])
    return None, ""


def _extract_back_text(card_body: str) -> str | None:
    lines = card_body.splitlines()
    for index, line in enumerate(lines):
        match = BACK_LINE_RE.match(line)
        if match:
            return "\n".join([match.group(1), *lines[index + 1:]]).strip()
    return None


def _split_extra_text(card_body: str) -> tuple[str, str | None]:
    lines = card_body.splitlines()
    for index, line in enumerate(lines):
        match = EXTRA_LINE_RE.match(line)
        if match:
            return (
                "\n".join(lines[:index]).strip(),
                "\n".join([match.group(1), *lines[index + 1:]]).strip(),
            )
    return card_body.strip(), None


def _prose_paragraphs(markdown: str) -> list[str]:
    markdown = _mask_fenced_code_blocks(markdown)
    markdown = _mask_indented_code_blocks(markdown)
    markdown = _mask_html_comments(markdown)
    paragraphs = []
    for paragraph in re.split(r"(?:\r?\n){2,}", markdown):
        stripped = paragraph.strip()
        if not stripped or _is_display_math_paragraph(stripped):
            continue
        if count_rendered_words(stripped) == 0:
            continue
        paragraphs.append(stripped)
    return paragraphs


def _is_display_math_paragraph(paragraph: str) -> bool:
    stripped = paragraph.strip()
    return stripped.startswith("$$") and stripped.endswith("$$")


def _looks_like_analogy(paragraph: str) -> bool:
    visible = _render_wikilinks_for_word_count(paragraph).casefold()
    return bool(
        re.search(r"\b(is|are|was|were) like\b", visible)
        or re.search(r"\blike (a|an|the)\b", visible)
        or "think of " in visible
        or "consider " in visible
        or "can be compared to" in visible
    )


def _starts_with_example(paragraph: str) -> bool:
    return re.match(r"^[ \t]*(?:[-*+][ \t]+)?For example,(?:\s|$)", paragraph, re.IGNORECASE) is not None


def _first_matching_paragraph(
    paragraphs: list[str],
    predicate: Callable[[str], bool],
) -> str | None:
    index = _first_matching_index(paragraphs, predicate)
    return paragraphs[index] if index is not None else None


def _first_matching_index(
    paragraphs: list[str],
    predicate: Callable[[str], bool],
    *,
    start: int = 0,
) -> int | None:
    for index, paragraph in enumerate(paragraphs[start:], start=start):
        if predicate(paragraph):
            return index
    return None


def _render_wikilinks_for_word_count(markdown: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if match.group(1):
            return ""
        link = match.group(2)
        if "|" in link:
            visible = link.split("|", 1)[1]
        else:
            visible = link.split("#", 1)[0].strip()
            if visible.endswith(".md"):
                visible = visible[:-3]
            visible = PurePosixPath(visible).name
            visible = TIMESTAMP_PREFIX_RE.sub("", visible)
        return visible.strip()

    return WIKILINK_RE.sub(replace, markdown)


def dae_section_paragraphs(markdown: str) -> list[tuple[str, str]]:
    """Return (section, first paragraph) pairs from every DAE location in the note."""
    found: list[tuple[str, str]] = []
    headed = _dae_heading_sections(markdown)
    if headed:
        # Read section bodies: a headed note's plain-prose region opens with the
        # `## Definition` heading line, which is not a Definition sentence.
        for section in ("definition", "analogy", "example"):
            headed_paragraphs = _drop_leading_non_prose(_prose_paragraphs(headed.get(section, "")))
            if headed_paragraphs:
                found.append((section, headed_paragraphs[0]))
    else:
        found.extend(_dae_paragraphs(_prose_paragraphs(_plain_prose_dae_region(markdown)), has_definition=True))
    for card in _extract_anki_card_texts(markdown):
        card_type, body = _split_card_type(card)
        if card_type == "basic":
            back_text = _extract_back_text(body)
            if back_text:
                found.extend(_dae_paragraphs(_prose_paragraphs(back_text), has_definition=True))
        elif card_type == "cloze":
            before_extra, extra = _split_extra_text(body)
            cloze_paragraphs = _drop_leading_non_prose(_prose_paragraphs(before_extra))
            if cloze_paragraphs:
                found.append(("definition", cloze_paragraphs[0]))
            if extra:
                found.extend(_dae_paragraphs(_prose_paragraphs(extra), has_definition=False))
    return found


def _drop_leading_non_prose(paragraphs: list[str]) -> list[str]:
    # Tag lines, lists, inline fields, images, tables, and callouts are not DAE sentences.
    rest = paragraphs
    while rest and NON_PROSE_OPENER_RE.match(rest[0]):
        rest = rest[1:]
    return rest


def _dae_paragraphs(paragraphs: list[str], *, has_definition: bool) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    rest = paragraphs
    if has_definition:
        rest = _drop_leading_non_prose(rest)
        if rest:
            found.append(("definition", rest[0]))
            rest = rest[1:]
    analogy = _first_matching_paragraph(
        rest,
        lambda paragraph: _looks_like_analogy(paragraph) and not _starts_with_example(paragraph),
    )
    if analogy is not None:
        found.append(("analogy", analogy))
    example = _first_matching_paragraph(rest, _starts_with_example)
    if example is not None:
        found.append(("example", example))
    return found


def dae_section_starts_lowercase(markdown: str) -> bool:
    return any(_paragraph_starts_lowercase(paragraph) for _, paragraph in dae_section_paragraphs(markdown))


def _paragraph_starts_lowercase(paragraph: str) -> bool:
    visible = _render_wikilinks_for_word_count(paragraph)
    visible = CLOZE_RE.sub(lambda match: match.group(1), visible)
    visible = HTML_COMMENT_RE.sub(" ", visible)
    visible = visible.strip()
    visible = re.sub(r"^(?:Extra|Back):\s*", "", visible, flags=re.IGNORECASE).strip()
    visible = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+|>\s*)+", "", visible).strip()
    if LEADING_INLINE_CODE_RE.match(visible):
        # Code is case-sensitive, so a closed leading code span stays as written.
        return False
    visible = re.sub(r"^[*_`]+", "", visible).lstrip()
    visible = HTML_TAG_RE.sub("", visible).lstrip()
    if not visible or LEADING_INLINE_MATH_RE.match(visible):
        return False
    first_word = visible.split(None, 1)[0]
    if any(character.isupper() for character in first_word):
        # Terms such as gRPC, pH, or iOS are correctly lowercase-initial.
        return False
    if "://" in first_word:
        return False
    # Judge only the first word: a numeral opener such as "404 is" has no letter to capitalize.
    for character in first_word:
        if character.isalnum():
            return character.isalpha() and character.islower()
    return False


def decayed_latex_commands(markdown: str) -> list[str]:
    """Return the LaTeX commands a note's control characters reconstruct to.

    A decoder that expands ``\\t`` and ``\\n`` in the text it writes turns a
    command whose name starts with ``t`` or ``n`` into a bare control character
    followed by the rest of its letters, so ``\\times`` lands on disk as a tab
    followed by ``imes``. The corrupted span still matches every math pattern
    the audit uses, so only the control character itself reveals it.
    """
    _, body = extract_frontmatter(markdown)
    masked = _mask_inline_code_spans(_mask_fenced_code_blocks(body))
    commands: set[str] = set()
    inside_display_math = False
    previous_line_leaves_math_open = False

    for line in masked.splitlines():
        starts_inside_display_math = inside_display_math
        # The line break before this line carried the decoded `\n`, so only a
        # break the surrounding math had already opened can be a decayed one.
        break_inside_math = starts_inside_display_math or previous_line_leaves_math_open
        previous_line_leaves_math_open = _leaves_inline_math_open(line)
        if _is_display_math_fence(line):
            inside_display_math = not inside_display_math
        if _is_table_row(line):
            # A bare tab in a cell is alignment or quoted bytes, but a tab
            # inside `$...$` is a command that decayed inside math, so scan
            # the math spans and leave the rest of the row alone.
            commands.update(
                _decayed_commands_in_line(_inline_math_only(line), break_inside_math)
            )
            continue
        # CommonMark reads a leading tab as indented code, but this corruption
        # produces one inside math, so context decides which it is.
        if _has_tab_indent(line) and not starts_inside_display_math:
            continue
        commands.update(_decayed_commands_in_line(line, break_inside_math))

    return sorted(commands)


def _is_display_math_fence(line: str) -> bool:
    # Counting `$$` by parity instead would let one stray marker, such as the
    # `$$$` of a price tier, invert display math for the rest of the note. A
    # single-line `$$...$$` equation opens and closes on its own line, so
    # tracking only the fence form still reads it correctly.
    return line.strip() == "$$"


def _leaves_inline_math_open(line: str) -> bool:
    return line.replace("$$", "").count("$") % 2 == 1


def _inline_math_only(line: str) -> str:
    """Blank everything outside `$...$`, keeping every offset where it was.

    The stand-in is a space, which can neither carry a control character nor
    open math, so a scan of the result reports only what sits inside inline
    math. Offsets are preserved because the reconstruction guard reads the
    characters around a match to decide whether it is genuinely decayed.
    """
    blanked = [" "] * len(line)
    for span in INLINE_MATH_SPAN_RE.finditer(line):
        blanked[span.start() : span.end()] = line[span.start() : span.end()]
    return "".join(blanked)


def _is_table_row(line: str) -> bool:
    for character in line:
        if character in " \t":
            continue
        return character == "|"
    return False


def _has_tab_indent(line: str) -> bool:
    for character in line:
        if character == "\t":
            return True
        if character != " ":
            return False
    return False


def _decayed_commands_in_line(line: str, break_inside_math: bool) -> set[str]:
    commands: set[str] = set()
    if break_inside_math:
        command = _reconstructed_command("\n", line, 0)
        if command is not None:
            commands.add(command)
    for index, character in enumerate(line):
        if character != "\t":
            continue
        command = _reconstructed_command("\t", line, index + 1)
        if command is not None:
            commands.add(command)
    return commands


def _reconstructed_command(decoded: str, line: str, start: int) -> str | None:
    # Matching by offset rather than by slicing: a decayed line carries runs of
    # tabs, and slicing the remainder per tab makes this quadratic in line
    # length on exactly the shape this detector exists to find.
    for decayed_character, suffix, command in DECAYED_LATEX_SUFFIXES:
        if decayed_character != decoded or not line.startswith(suffix, start):
            continue
        following_index = start + len(suffix)
        following = line[following_index:following_index + 1]
        # Without this guard `\to` fires on a tab before `overline` and `\neq`
        # on a line beginning `equation`.
        if following.isalpha():
            continue
        return command
    return None
