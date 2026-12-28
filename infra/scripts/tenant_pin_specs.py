#!/usr/bin/env python3
"""Package const/var spec parsing helpers for ``check-tenant-pin.py``."""

from __future__ import annotations

import re
from bisect import bisect_left
from itertools import accumulate
from typing import NamedTuple

from tenant_pin_lexer import _match_pair
from tenant_pin_literals import _string_literal_value


class SpecTexts(NamedTuple):
    raw_newlines: frozenset[int] = frozenset()
    nocomment: str | None = None
    sorted_raw: tuple[int, ...] = ()


class SpecScan(NamedTuple):
    masked: str
    texts: SpecTexts
    depths: list[int]


class SpecSpan(NamedTuple):
    start: int
    end: int
    is_var: bool


class PackageConsts(dict[str, str]):
    """Package string values plus package-variable write metadata."""

    def __init__(self) -> None:
        super().__init__()
        self.var_names: set[str] = set()
        self.multi_vars: set[str] = set()
        self.var_writes: dict[str, tuple[tuple[int, bool], ...]] = {}

    def var_invalid_at(self, name: str, absolute_position: int) -> bool:
        writes = self.var_writes.get(name)
        if writes is None:
            return False
        if name in self.multi_vars:
            return True
        return any(
            _write_invalidates(entry, absolute_position)
            for entry in writes
        )


def _write_invalidates(
    entry: tuple[int, bool], absolute_position: int
) -> bool:
    write_position, in_init = entry
    if in_init:
        return True
    return write_position < absolute_position


GROUPED_DECL = re.compile(r"\b(?:var|const)\s*\(")
SPEC_KEYWORD = re.compile(r"(?<![\w.])(const|var)\b")
_SINGLE_STRING = re.compile(r'(?s)^(?:"(?:[^"\\]|\\.)*"|`[^`]*`)$')
_TYPED_NAME = re.compile(r"^([^\W\d]\w*)(?:\s+(.+))?$")
_IDENT_FULL = re.compile(r"^[^\W\d]\w*$")
_LEADING_IDENT = re.compile(r"[^\W\d]\w*")
_ASSIGN_WRITE = re.compile(
    r"(?<![\w.])([^\W\d]\w*)\s*"
    r"(?:(?:[+\-*/%&|^]|<<|>>|&\^)?=(?!=)|\+\+|--)"
)
_INIT_FUNC = re.compile(r"\bfunc\s+init\s*\(\s*\)\s*\{")
_NON_TERMINATING_KEYWORDS = frozenset(
    {
        "case", "chan", "const", "default", "defer", "else", "for", "func",
        "go", "goto", "if", "import", "interface", "map", "package", "range",
        "select", "struct", "switch", "type", "var",
    }
)


def _space_at(text: str, index: int) -> bool:
    if index < 0:
        return False
    if index >= len(text):
        return False
    return text[index].isspace()


def _skip_space(text: str, index: int) -> int:
    while _space_at(text, index):
        index += 1
    return index


def _previous_significant(text: str, index: int) -> int:
    cursor = index - 1
    while _space_at(text, cursor):
        cursor -= 1
    return cursor


def _is_identifier_char(char: str) -> bool:
    if char.isalnum():
        return True
    return char == "_"


def _ident_char_before(text: str, index: int) -> bool:
    if index < 0:
        return False
    return _is_identifier_char(text[index])


def _identifier_ending_at(text: str, end: int) -> str:
    start = end
    while _ident_char_before(text, start - 1):
        start -= 1
    return text[start:end + 1]


def _is_statement_closer(char: str) -> bool:
    return char in "\"'`)]}"


def _is_increment_operator(text: str, index: int) -> bool:
    if index <= 0:
        return False
    if text[index] not in "+-":
        return False
    return text[index - 1] == text[index]


def _identifier_ends_statement(text: str, index: int) -> bool:
    word = _identifier_ending_at(text, index)
    if word == "":
        return True
    if not word.isidentifier():
        return True
    return word not in _NON_TERMINATING_KEYWORDS


def _token_ends_statement(text: str, index: int) -> bool:
    """True when the token ending at ``index`` permits a Go semicolon."""
    char = text[index]
    if _is_statement_closer(char):
        return True
    if _is_increment_operator(text, index):
        return True
    if not _is_identifier_char(char):
        return False
    return _identifier_ends_statement(text, index)


def _newline_ends_spec(nocomment: str, index: int) -> bool:
    cursor = _previous_significant(nocomment, index)
    if cursor < 0:
        return True
    return _token_ends_statement(nocomment, cursor)


def _nesting_step(depth: int, char: str) -> int:
    if char in "([{":
        return depth + 1
    if char in ")]}":
        return max(0, depth - 1)
    return depth


def _nesting_depths(text: str) -> list[int]:
    return list(accumulate(text, _nesting_step, initial=0))


def _brace_step(depth: int, char: str) -> int:
    if char == "{":
        return depth + 1
    if char == "}":
        return max(0, depth - 1)
    return depth


def _brace_depths(text: str) -> list[int]:
    """Brace depth before every offset in ``text``, in one O(n) pass."""
    return list(accumulate(text, _brace_step, initial=0))


def _is_separator_at(char: str, depth: int, separator: str) -> bool:
    if depth != 0:
        return False
    return char == separator


def _top_level_spans(text: str, separator: str = ",") -> list[tuple[int, int]]:
    """Spans of ``text`` split on ``separator`` outside bracket groups."""
    depths = _nesting_depths(text)
    cuts = [
        index
        for index, char in enumerate(text)
        if _is_separator_at(char, depths[index], separator)
    ]
    starts = [0, *(cut + 1 for cut in cuts)]
    ends = [*cuts, len(text)]
    return list(zip(starts, ends))


def _terminates_at(
    index: int,
    char: str,
    depth: int,
    texts: SpecTexts,
) -> bool:
    if depth != 0:
        return False
    if char == ";":
        return True
    if char != "\n":
        return False
    if index in texts.raw_newlines:
        return False
    if texts.nocomment is None:
        return True
    return _newline_ends_spec(texts.nocomment, index)


def _spec_end(scan: SpecScan, start: int) -> int:
    """End of one statement/spec, respecting raw strings and semicolon insertion."""
    masked = scan.masked
    base = scan.depths[start]
    return next(
        (
            position
            for position in range(start, len(masked))
            if _terminates_at(
                position,
                masked[position],
                scan.depths[position] - base,
                scan.texts,
            )
        ),
        len(masked),
    )


def _split_grouped_specs(
    body: str,
    texts: SpecTexts = SpecTexts(),
) -> list[tuple[int, str]]:
    """Split a grouped ``var``/``const`` body into top-level specs."""
    depths = _nesting_depths(body)
    cuts = [
        index
        for index, char in enumerate(body)
        if _terminates_at(index, char, depths[index], texts)
    ]
    starts = [0, *(cut + 1 for cut in cuts)]
    ends = [*cuts, len(body)]
    specs = [
        (start, body[start:end])
        for start, end in zip(starts, ends)
    ]
    return [(position, text) for position, text in specs if text.strip()]


def _sorted_raw(texts: SpecTexts) -> tuple[int, ...]:
    if texts.sorted_raw:
        return texts.sorted_raw
    return tuple(sorted(texts.raw_newlines))


def _relative_raw(
    offsets: tuple[int, ...], start: int, end: int
) -> tuple[int, ...]:
    low = bisect_left(offsets, start)
    high = bisect_left(offsets, end)
    return tuple(offset - start for offset in offsets[low:high])


def _optional_slice(text: str | None, start: int, end: int) -> str | None:
    if text is None:
        return None
    return text[start:end]


def _grouped_spans(
    scan: SpecScan, cursor: int, is_var: bool
) -> tuple[int, list[SpecSpan]] | None:
    masked = scan.masked
    closing = _match_pair(masked, cursor, "(", ")")
    if closing == -1:
        return None
    start = cursor + 1
    body_raw = _relative_raw(_sorted_raw(scan.texts), start, closing)
    texts = SpecTexts(
        frozenset(body_raw),
        _optional_slice(scan.texts.nocomment, start, closing),
        body_raw,
    )
    specs = _split_grouped_specs(masked[start:closing], texts)
    spans = [
        SpecSpan(start + offset, start + offset + len(spec), is_var)
        for offset, spec in specs
    ]
    return closing + 1, spans


def _consume_grouped_match(
    state: tuple[int, list[SpecSpan]],
    scan: SpecScan,
    cursor: int,
    is_var: bool,
) -> tuple[int, list[SpecSpan]]:
    grouped = _grouped_spans(scan, cursor, is_var)
    if grouped is None:
        return state
    skip_until, spans = state
    next_skip, group_spans = grouped
    spans.extend(group_spans)
    return next_skip, spans


def _is_grouped_keyword(masked: str, cursor: int) -> bool:
    if cursor >= len(masked):
        return False
    return masked[cursor] == "("


def _consume_spec_match(
    state: tuple[int, list[SpecSpan]],
    scan: SpecScan,
    match: re.Match[str],
) -> tuple[int, list[SpecSpan]]:
    skip_until, spans = state
    if match.start() < skip_until:
        return state
    masked = scan.masked
    cursor = _skip_space(masked, match.end())
    is_var = match.group(1) == "var"
    if _is_grouped_keyword(masked, cursor):
        return _consume_grouped_match(state, scan, cursor, is_var)
    end = _spec_end(scan, cursor)
    if masked[cursor:end].strip():
        spans.append(SpecSpan(cursor, end, is_var))
    return end, spans


def _package_spec_spans(
    masked: str,
    raw_newlines: frozenset[int] = frozenset(),
    nocomment: str | None = None,
) -> list[SpecSpan]:
    """Spans of package-level ``const``/``var`` specs, single or grouped."""
    brace_depths = _brace_depths(masked)
    scan = SpecScan(
        masked,
        SpecTexts(raw_newlines, nocomment, tuple(sorted(raw_newlines))),
        _nesting_depths(masked),
    )
    matches = (
        match
        for match in SPEC_KEYWORD.finditer(masked)
        if brace_depths[match.start()] == 0
    )
    state: tuple[int, list[SpecSpan]] = (0, [])
    for match in matches:
        state = _consume_spec_match(state, scan, match)
    return state[1]


def _spec_name_list(lhs: str) -> list[str] | None:
    """Names declared by one spec's LHS, or ``None`` for an unsupported shape."""
    text = lhs.strip()
    if not text:
        return None
    items = [text[start:end].strip() for start, end in _top_level_spans(text)]
    leading = items[:-1]
    if not all(_IDENT_FULL.fullmatch(item) for item in leading):
        return None
    match = _TYPED_NAME.match(items[-1])
    if match is None:
        return None
    return [*leading, match.group(1)]


def _plain_equals(
    text: str, index: int, char: str, depth: int
) -> bool:
    if depth != 0:
        return False
    if char != "=":
        return False
    before = text[index - 1] if index > 0 else ""
    after = text[index + 1] if index + 1 < len(text) else ""
    if before in "=!:<>":
        return False
    if after in "=>":
        return False
    return True


def _assignment_equals(masked_spec: str) -> int:
    """Offset of a spec's assignment ``=``, or -1 when absent."""
    depths = _nesting_depths(masked_spec)
    return next(
        (
            index
            for index, char in enumerate(masked_spec)
            if _plain_equals(masked_spec, index, char, depths[index])
        ),
        -1,
    )


def _spec_literal(nocomment: str, start: int, end: int) -> str | None:
    literal = nocomment[start:end].strip()
    if _SINGLE_STRING.fullmatch(literal) is None:
        return None
    return _string_literal_value(literal)


def _spec_string_pairs(
    masked: str, nocomment: str, start: int, end: int
) -> list[tuple[str, str]]:
    """Matched name/string pairs of one spec; empty when unsupported."""
    masked_spec = masked[start:end]
    equals = _assignment_equals(masked_spec)
    if equals == -1:
        return []
    names = _spec_name_list(masked_spec[:equals])
    if names is None:
        return []
    rhs_start = start + equals + 1
    spans = _top_level_spans(masked[rhs_start:end])
    if len(spans) != len(names):
        return []
    literals = [
        _spec_literal(nocomment, rhs_start + rel_start, rhs_start + rel_end)
        for rel_start, rel_end in spans
    ]
    if any(literal is None for literal in literals):
        return []
    return [
        (name, literal)
        for name, literal in zip(names, literals)
        if literal is not None
    ]


class _WriteContext(NamedTuple):
    var_names: frozenset[str]
    spec_ranges: tuple[tuple[int, int], ...]
    init_ranges: tuple[tuple[int, int], ...]


def _init_match_span(
    masked: str, match: re.Match[str]
) -> tuple[int, int] | None:
    brace = match.end() - 1
    close = _match_pair(masked, brace, "{", "}")
    if close == -1:
        return None
    return brace, close


def _init_body_spans(masked: str) -> list[tuple[int, int]]:
    spans = (
        _init_match_span(masked, match)
        for match in _INIT_FUNC.finditer(masked)
    )
    return [span for span in spans if span is not None]


def _in_any_range(
    position: int, ranges: tuple[tuple[int, int], ...]
) -> bool:
    return any(
        start <= position < end for start, end in ranges
    )


def _write_record(
    match: re.Match[str], context: _WriteContext
) -> tuple[str, int, bool] | None:
    name = match.group(1)
    if name not in context.var_names:
        return None
    start = match.start()
    if _in_any_range(start, context.spec_ranges):
        return None
    return name, start, _in_any_range(start, context.init_ranges)


def _package_var_writes(
    masked: str,
    var_names: frozenset[str],
    spec_ranges: tuple[tuple[int, int], ...],
    init_ranges: tuple[tuple[int, int], ...],
) -> dict[str, tuple[tuple[int, bool], ...]]:
    context = _WriteContext(var_names, spec_ranges, init_ranges)
    records = (
        _write_record(match, context)
        for match in _ASSIGN_WRITE.finditer(masked)
    )
    writes: dict[str, list[tuple[int, bool]]] = {}
    for name, position, in_init in (
        record for record in records if record is not None
    ):
        writes.setdefault(name, []).append((position, in_init))
    return {name: tuple(entries) for name, entries in writes.items()}


def _register_var(values: PackageConsts, name: str, is_multi: bool) -> None:
    values.var_names.add(name)
    if is_multi:
        values.multi_vars.add(name)


def _add_spec_pairs(
    values: PackageConsts, span: SpecSpan, pairs: list[tuple[str, str]]
) -> None:
    is_multi = len(pairs) > 1
    for name, value in pairs:
        values[name] = value
    if not span.is_var:
        return
    for name, _ in pairs:
        _register_var(values, name, is_multi)


def _package_consts(
    masked: str,
    nocomment: str,
    raw_newlines: frozenset[int] = frozenset(),
) -> PackageConsts:
    """Package-level string const/var values, for resolving SQL arguments."""
    spans = _package_spec_spans(masked, raw_newlines, nocomment)
    values = PackageConsts()
    for span in spans:
        pairs = _spec_string_pairs(masked, nocomment, span.start, span.end)
        _add_spec_pairs(values, span, pairs)
    spec_ranges = tuple((span.start, span.end) for span in spans)
    init_ranges = tuple(_init_body_spans(masked))
    writes = _package_var_writes(
        masked, frozenset(values.var_names), spec_ranges, init_ranges
    )
    values.var_writes = writes
    return values


def _lhs_items(lhs: str) -> list[str]:
    """Split an assignment LHS on top-level commas."""
    return [lhs[start:end].strip() for start, end in _top_level_spans(lhs)]


def _leading_ident(item: str) -> str | None:
    match = _LEADING_IDENT.match(item)
    if match is None:
        return None
    return match.group(0)


def _grouped_spec_names(spec: str) -> set[str]:
    head = spec.split("=", 1)[0]
    names = (_leading_ident(item) for item in _lhs_items(head))
    return {name for name in names if name is not None}


def _spec_binds_name(spec: str, name: str) -> bool:
    return name in _grouped_spec_names(spec)


def _grouped_match_offsets(
    code: str, match: re.Match[str], name: str
) -> list[int]:
    opening = code.find("(", match.start())
    closing = _match_pair(code, opening, "(", ")")
    if closing == -1:
        return []
    body = code[opening + 1:closing]
    # Binding names live before the spec's ``=``, so a raw-string newline that
    # splits a grouped local spec still leaves the LHS names in the first part.
    return [
        opening + 1 + start
        for start, spec in _split_grouped_specs(body)
        if _spec_binds_name(spec, name)
    ]


def _grouped_binding_offsets(name: str, code: str) -> list[int]:
    """Offsets where a grouped ``var (...)`` / ``const (...)`` binds ``name``."""
    offsets: list[int] = []
    for match in GROUPED_DECL.finditer(code):
        offsets.extend(_grouped_match_offsets(code, match, name))
    return offsets
