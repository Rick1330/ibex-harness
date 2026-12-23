"""Read one value from a Docker Compose ``.env`` stream.

Compose has specific rules, and a naive "split on the first `=`" reader gets
them wrong in ways that break the profile:

* an optional ``export`` prefix followed by any whitespace is ignored;
* the last assignment for a key wins, because that is the value Compose exports;
* an unquoted value ends at the first whitespace followed by ``#``;
* a quoted value is taken between matching quotes, so ``#`` inside it is data;
* unquoted and quoted values are interpolated: ``$NAME``, ``${NAME}``,
  ``${NAME:-default}`` and ``${NAME-default}`` resolve against earlier
  assignments and the process environment, and ``$$`` is a literal ``$``;
* a bare ``$`` that does not start a name (``$1``, a trailing ``$``) is literal:
  Compose only reads a bare ``$NAME`` when the name starts with a letter or
  underscore, so treating a digit as a name deleted text Compose keeps;
* ``${NAME:-${OTHER:-fallback}}`` nests: the closing brace is the one that
  matches the opening ``${``, and the default operand is itself interpolated;
* a double-quoted escape Compose does not define (a backslash before ``q``)
  keeps its backslash. Only Compose's own escapes decode: an escaped backslash,
  an escaped double quote, an escaped dollar, newline, tab, and carriage return.

Usage: ``python3 dotenv.py <key> < .env`` prints the value (empty when absent).
Reading standard input keeps this helper free of path handling: the caller
already owns the file descriptor.
"""

from __future__ import annotations

import os
import re
import string
import sys
from collections.abc import Callable, Mapping


class DotenvError(ValueError):
    """A Compose-style required-variable substitution failed."""


# A name may contain digits, but only after a letter or underscore: Compose's
# bare form is `$` followed by `[A-Za-z_][A-Za-z0-9_]*`, so `$1` is not a name.
NAME_CHARS = frozenset(string.ascii_letters + string.digits + "_")
NAME_START = frozenset(string.ascii_letters + "_")


def _comment_start(value: str) -> int:
    index = 0
    while True:
        index = value.find("#", index)
        if index == -1:
            return -1
        if index > 0 and value[index - 1].isspace():
            return index
        index += 1


def _closing_quote(value: str, quote: str) -> int:
    index = 1
    while index < len(value):
        if value[index] == "\\":
            index += 2
            continue
        if value[index] == quote:
            return index
        index += 1
    return -1


# Compose's double-quoted escapes. `\$` must not interpolate, so it becomes a
# sentinel that is turned back into `$` after interpolation.
ESCAPES = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\", "$": "\x00"}


def _unescape(value: str) -> str:
    out: list[str] = []
    index = 0
    while index < len(value):
        if value[index] == "\\" and index + 1 < len(value):
            following = value[index + 1]
            if following in ESCAPES:
                out.append(ESCAPES[following])
            else:
                # Compose leaves an escape it does not define untouched, so `\q`
                # is the two characters `\` and `q`. Dropping the backslash made
                # the value read here differ from the value Compose exports.
                out.append("\\")
                out.append(following)
            index += 2
            continue
        out.append(value[index])
        index += 1
    return "".join(out)


def _parse(raw: str) -> tuple[str, str | None]:
    """Return the value and its quote style, if any.

    Single quotes are literal: Compose neither strips comments nor interpolates
    inside them. Double quotes are taken between matching quotes, honour escaped
    quotes, and are still interpolated.
    """
    value = raw.strip()
    if value.startswith("'"):
        end = _closing_quote(value, "'")
        return (value[1:end] if end != -1 else value[1:]), "'"
    if value.startswith('"'):
        end = _closing_quote(value, '"')
        return _unescape(value[1:end] if end != -1 else value[1:]), '"'
    comment = _comment_start(value)
    return (value[:comment].strip() if comment != -1 else value), None


# An operand is an expression too, and Compose evaluates only the branch the
# operator selects. Operators therefore receive a zero-argument callable and
# interpolate the operand on that branch alone. Interpolating eagerly evaluated
# both branches, so `${SET:-${MISSING:?error}}` raised with `SET` set even though
# Compose resolves it to the value of `SET` and never reads the error branch.
Operand = Callable[[], str]


def _default_if_empty(value, operand: Operand) -> str:
    return value if value else operand()


def _default_if_unset(value, operand: Operand) -> str:
    return value if value is not None else operand()


def _required_if_empty(value, operand: Operand) -> str:
    if not value:
        raise DotenvError(operand() or "required variable is empty or unset")
    return value


def _required_if_unset(value, operand: Operand) -> str:
    if value is None:
        raise DotenvError(operand() or "required variable is unset")
    return value


def _alternate_if_empty(value, operand: Operand) -> str:
    return operand() if value else ""


def _alternate_if_unset(value, operand: Operand) -> str:
    return operand() if value is not None else ""


# Order matters: the colon forms are matched before their plain counterparts.
OPERATOR_FUNCS = {
    ":-": _default_if_empty,
    "-": _default_if_unset,
    ":?": _required_if_empty,
    "?": _required_if_unset,
    ":+": _alternate_if_empty,
    "+": _alternate_if_unset,
}


def _split_operator(expression: str) -> tuple[str, str | None, str]:
    expr = expression.strip()
    end = _name_end(expr, 0)
    if end == 0:
        return "", None, ""
    name, rest = expr[:end], expr[end:]
    for operator in OPERATOR_FUNCS:
        if rest.startswith(operator):
            return name, operator, rest[len(operator) :]
    return name, None, ""


def _lookup(expression: str, seen: dict[str, str], environ: Mapping[str, str]) -> str:
    name, operator, raw_operand = _split_operator(expression)
    if not name:
        return ""
    value = environ[name] if name in environ else seen.get(name)
    if operator is None:
        return value or ""
    # The operand is an expression too: Compose resolves `${A:-${B:-c}}` by
    # substituting the nested reference before applying the operator. Applying
    # the operator to the raw operand returned the literal text `${B:-c}`. The
    # substitution is deferred to the branch that yields the operand, so a
    # selected branch still nests and an unselected one is never evaluated.
    return OPERATOR_FUNCS[operator](value, lambda: _interpolate(raw_operand, seen, environ))


def _name_end(value: str, start: int) -> int:
    end = start
    while end < len(value) and value[end] in NAME_CHARS:
        end += 1
    return end


def _brace_step(value: str, position: int, depth: int) -> tuple[int, int]:
    """Return ``(next_position, depth)`` after reading the character at `position`.

    ``${`` opens a nesting level and is two characters wide, ``}`` closes one,
    and anything else is ordinary text. Deciding that here keeps the scan loop
    flat: the nesting it counts is the expression's, not the code's.
    """
    if value.startswith("${", position):
        return position + 2, depth + 1
    if value[position] == "}":
        return position + 1, depth - 1
    return position + 1, depth


def _matching_brace(value: str, index: int) -> int:
    """Return the `}` that closes the `${` opened at `index`, or -1.

    Expressions nest, so the first `}` does not necessarily close the outer
    one: in `${A:-${B:-c}}` it closes `B`. Counting depth finds the right brace
    and keeps a nested default from being returned as literal text. `index`
    points at the `$` of an opening `${`, so the first step raises the depth,
    and only a closing `}` lowers it back to zero.
    """
    depth = 0
    position = index
    while position < len(value):
        start = position
        position, depth = _brace_step(value, position, depth)
        if depth == 0:
            return start
    return -1


class _Expansion:
    """Interpolation state for one value: lookup context and output parts."""

    def __init__(self, seen: dict[str, str], environ: Mapping[str, str]) -> None:
        self.seen = seen
        self.environ = environ
        self.parts: list[str] = []

    def expand_braced(self, value: str, index: int) -> int:
        end = _matching_brace(value, index)
        if end == -1:
            self.parts.append(value[index:])
            return len(value)
        self.parts.append(_lookup(value[index + 2 : end], self.seen, self.environ))
        return end + 1

    def expand(self, value: str, index: int) -> int:
        following = value[index + 1 : index + 2]
        if following == "$":
            self.parts.append("$")
            return index + 2
        if following == "{":
            return self.expand_braced(value, index)
        if following not in NAME_START:
            # `$1`, `$?`, `$-` and a trailing `$` are literal text: a bare variable
            # name starts with a letter or underscore in Compose. Reading the digit
            # as the name `1` resolved it to the empty string, so an operator's
            # `.env` password containing `$1` reached this reader as a different
            # value than the one Compose interpolates into the container.
            self.parts.append("$")
            return index + 1
        end = _name_end(value, index + 1)
        self.parts.append(_lookup(value[index + 1 : end], self.seen, self.environ))
        return end

    def run(self, value: str) -> str:
        index = 0
        while index < len(value):
            if value[index] == "$":
                index = self.expand(value, index)
                continue
            self.parts.append(value[index])
            index += 1
        return "".join(self.parts)


def _interpolate(value: str, seen: dict[str, str], environ: Mapping[str, str]) -> str:
    return _Expansion(seen, environ).run(value)


EXPORT_PREFIX = re.compile(r"^export\s+")


def _assignment(raw: str):
    line = raw.lstrip()
    if not line.strip() or line.startswith("#"):
        return None
    line = EXPORT_PREFIX.sub("", line.rstrip("\r\n"), count=1)
    name, separator, rest = line.partition("=")
    if not separator:
        return None
    return name.strip(), rest


KEY_PATTERN = re.compile(r"[A-Za-z_]\w*", re.ASCII)


def _append_key(keys: list[str], seen: set[str], name: str) -> None:
    if KEY_PATTERN.fullmatch(name) and name not in seen:
        seen.add(name)
        keys.append(name)


def _continued_quote(rest: str) -> str | None:
    value = rest.lstrip()
    if not value.startswith(("'", '"')):
        return None
    opening = value[0]
    if _closing_quote(value, opening) == -1:
        return opening
    return None


def _closes_quote(raw: str, quote: str) -> bool:
    index = 0
    while index < len(raw):
        char = raw[index]
        if char == "\\":
            index += 2
            continue
        if char == quote:
            return True
        index += 1
    return False


def _line_content(raw: str) -> str:
    if raw.endswith("\n"):
        raw = raw[:-1]
    if raw.endswith("\r"):
        raw = raw[:-1]
    return raw


def _iter_assignments(lines):
    """Yield ``(name, rest)`` for each complete assignment, joining multiline quotes."""
    name = ""
    quote: str | None = None
    parts: list[str] = []
    for raw in lines:
        if quote is None:
            assignment = _assignment(raw)
            if assignment is None:
                continue
            name, rest = assignment
            quote = _continued_quote(rest)
            if quote is None:
                yield name, rest
                continue
            parts = [rest]
            continue
        parts.append("\n" + _line_content(raw))
        if _closes_quote(raw, quote):
            quote = None
            yield name, "".join(parts)
    if quote is not None:
        raise DotenvError("unterminated quoted value in env file")


def read_keys(lines) -> list[str]:
    """Return the unique assignment names in a Compose-style env stream.

    This is the key-only companion to :func:`read_values`: it never reads or
    returns a value, so a caller can unset inherited copies of the names by
    name without exposing a secret. It accepts the same ``KEY=`` grammar
    (including ``export`` followed by any whitespace) and skips continuation
    lines inside multiline single- or double-quoted values, so a ``PATH=/x``
    line embedded in a quoted value is not mistaken for an assignment. An
    unterminated quoted value raises :class:`DotenvError` rather than guessing
    where the value ended.
    """
    keys: list[str] = []
    seen: set[str] = set()
    for name, _rest in _iter_assignments(lines):
        _append_key(keys, seen, name)
    return keys


def read_values(lines, environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return every assignment in a Compose-style env stream.

    ``environ`` is the lookup environment interpolation resolves against;
    omitting it keeps the process environment. Callers that read an env file
    on behalf of a provider across a privilege boundary pass an explicit
    mapping so the operator's environment cannot leak into the result.
    """
    lookup_env: Mapping[str, str] = os.environ if environ is None else environ
    values: dict[str, str] = {}
    for name, rest in _iter_assignments(lines):
        parsed, quote = _parse(rest)
        if quote == "'":
            values[name] = parsed
        else:
            values[name] = _interpolate(parsed, values, lookup_env).replace("\x00", "$")
    return values


def read_value(lines, key: str, environ: Mapping[str, str] | None = None) -> str:
    return read_values(lines, environ=environ).get(key, "")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: dotenv.py <key> < .env", file=sys.stderr)
        return 2
    try:
        print(read_value(sys.stdin, argv[1]))
    except DotenvError as error:
        print(f"dotenv: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
