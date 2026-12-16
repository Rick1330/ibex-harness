"""Fifteenth-pass edge fixture data for the S14 guard tests."""

from __future__ import annotations


def _chain_source(helpers: int, *, safe: bool) -> str:
    if safe:
        lines = [
            "class Holder:",
            "    def __init__(self, value):",
            "        self.tuple = (value,)",
        ]
    else:
        lines = [
            "class Holder:",
            "    def __init__(self, e):",
            "        self.tuple = (e.__notes__,)",
        ]
    lines.extend(
        [
            "def f0(holder, raw):",
            "    notes, = holder.tuple",
            "    notes.append(raw)",
        ]
    )
    for index in range(1, helpers):
        lines.extend(
            [
                f"def f{index}(holder, raw):",
                f"    f{index - 1}(holder, raw)",
            ]
        )
    if safe:
        lines.extend(
            [
                "def safe(raw):",
                f"    f{helpers - 1}(Holder([]), raw)",
            ]
        )
    else:
        lines.extend(
            [
                "def leak(raw):",
                '    e = ValueError("fixed")',
                '    e.add_note("fixed")',
                f"    f{helpers - 1}(Holder(e), raw)",
                "    raise e",
            ]
        )
    return "\n".join(lines) + "\n"


FIFTEENTH_CASES: dict[
    str,
    tuple[dict[str, str], str, str, str | None, tuple[str, ...] | None],
] = {
    f"receiver_chain_depth_{depth}": (
        {"case.py": _chain_source(depth, safe=False)},
        "case.py",
        "exception_mutation",
        "holder.tuple",
        ("holder.tuple",),
    )
    for depth in (34, 40, 60)
}

FIFTEENTH_CLEAN_CASES: dict[str, dict[str, str]] = {
    f"safe_receiver_chain_depth_{depth}": {
        "case.py": _chain_source(depth, safe=True)
    }
    for depth in (34, 40, 60)
}


def fifteenth_fixture_names() -> frozenset[str]:
    return frozenset(FIFTEENTH_CASES) | frozenset(FIFTEENTH_CLEAN_CASES)
