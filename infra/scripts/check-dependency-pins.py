#!/usr/bin/env python3
"""Fail when supported-profile dependency pins drift across compose and CI.

P1-04: ADR-0097 §8 resolves the data-plane pins once. Development, test, bundle,
`v1-single-node` and CI image references must all name those canonical pins:

* PostgreSQL + pgvector: ``pgvector/pgvector:0.8.6-pg16`` with digest
  ``sha256:ccc6e83d...``
* Redis: ``redis:7.4.2`` with the captured digest
  ``sha256:fbdbaea4...`` (plain Redis, not ``redis/redis-stack``)
* ClickHouse: ``clickhouse/clickhouse-server:24.8.14.39`` with the committed
  digest ``sha256:1ffa82ed...``
* MinIO: the Chainguard digest ``sha256:bd014394...``

This guard scans executable references (``image:`` lines, including the
list-item form, and Dockerfile ``FROM`` instructions with backslash
continuations joined) under ``infra/compose`` and ``.github/workflows``, plus
the operator-facing dependency tables that state the readable identities. The
table checks enforce canonical readable tags only; registry hosts and digests
are enforced on the executable references. YAML flow-style mappings (for
example ``{image: redis:7}``) are outside this bounded text scan. It is
stdlib-only and offline.

Out of scope and deliberately not scanned: the retired Helm chart's sentinel
digests (`37` decision 9; ADR-0097 §10) and the reference-only TEI compose file
(``infra/reference``; P1-05 is outside V1). Those are not supported artifacts.

Exit 1 on drift, 2 when the root cannot be read, 0 otherwise.

Usage:
    python3 infra/scripts/check-dependency-pins.py
    python3 infra/scripts/check-dependency-pins.py --root /tmp/fixture
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]

PGVECTOR_TAG = "0.8.6-pg16"
PGVECTOR_DIGEST = (
    "sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b"
)
REDIS_TAG = "7.4.2"
REDIS_DIGEST = (
    "sha256:fbdbaea47b9ae4ecc2082ecdb4e1cea81e32176ffb1dcf643d422ad07427e5d9"
)
CLICKHOUSE_TAG = "24.8.14.39"  # NOSONAR python:S1313 — version tag, not an IP address
CLICKHOUSE_DIGEST = (
    "sha256:1ffa82edee000a42c09313bd9f1293d94c570aee74babc1b3ca9983a35fa597b"
)
MINIO_DIGEST = (
    "sha256:bd014394a80898e68c149f2311fdf8d5a2c2f3bb2c33b9327ae6d02b4b065ae1"
)

IMAGE_LINE = re.compile(r"^[ \t]*(?:-[ \t]*)?image:[ \t]*(?P<ref>[^\s#]+)")
FROM_LINE = re.compile(
    r"^[ \t]*FROM(?:[ \t]+--[^\s]+)*[ \t]+(?P<ref>[^\s]+)", re.IGNORECASE
)
LIBRARY_PREFIX = re.compile(r"^library/")

CANONICAL_PGVECTOR = f"pgvector/pgvector:{PGVECTOR_TAG}@{PGVECTOR_DIGEST}"
CANONICAL_REDIS = f"redis:{REDIS_TAG}@{REDIS_DIGEST}"
CANONICAL_CLICKHOUSE = (
    f"clickhouse/clickhouse-server:{CLICKHOUSE_TAG}@{CLICKHOUSE_DIGEST}"
)
CANONICAL_MINIO = f"Chainguard MinIO digest {MINIO_DIGEST}"
DOCKER_HUB = ("", "docker.io", "index.docker.io")


def _accepted(
    registries: tuple[str, ...], tags: tuple[str, ...], digest: str
) -> frozenset[tuple[str, str, str]]:
    return frozenset(
        (registry, tag, digest) for registry in registries for tag in tags
    )


class PinSpec(NamedTuple):
    """Accepted ``(registry, tag, digest)`` triples for one repository."""

    accepted: frozenset[tuple[str, str, str]]
    expected: str


PIN_SPECS: dict[str, PinSpec] = {
    "pgvector/pgvector": PinSpec(
        _accepted(DOCKER_HUB, (PGVECTOR_TAG, ""), PGVECTOR_DIGEST),
        CANONICAL_PGVECTOR,
    ),
    "redis": PinSpec(
        _accepted(DOCKER_HUB, (REDIS_TAG,), REDIS_DIGEST), CANONICAL_REDIS
    ),
    "redis/redis-stack": PinSpec(frozenset(), CANONICAL_REDIS),
    "clickhouse/clickhouse-server": PinSpec(
        _accepted(DOCKER_HUB, (CLICKHOUSE_TAG,), CLICKHOUSE_DIGEST),
        CANONICAL_CLICKHOUSE,
    ),
    "chainguard/minio": PinSpec(
        _accepted(("cgr.dev",), ("latest", ""), MINIO_DIGEST), CANONICAL_MINIO
    ),
}

DOC_FILES = (
    "site/content/docs/12.deployment/01.docker-compose.md",
    "site/content/docs/12.deployment/05.v1-single-node.md",
)
DOC_REQUIRED = {
    DOC_FILES[0]: (
        (
            "pgvector/pgvector:0.8.6-pg16",
            re.compile(r"pgvector/pgvector:0\.8\.6-pg16(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))"),
        ),
        ("redis:7.4.2", re.compile(r"redis:7\.4\.2(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))")),
        (
            "clickhouse/clickhouse-server:24.8.14.39",
            re.compile(r"clickhouse/clickhouse-server:24\.8\.14\.39(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))"),
        ),
    ),
    DOC_FILES[1]: (
        (
            "pgvector/pgvector:0.8.6-pg16",
            re.compile(r"pgvector/pgvector:0\.8\.6-pg16(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))"),
        ),
        ("redis:7.4.2", re.compile(r"redis:7\.4\.2(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))")),
    ),
}
DOC_FORBIDDEN = (
    (
        "pgvector/pgvector:pg16",
        re.compile(r"pgvector/pgvector:pg16(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))"),
    ),
    ("redis/redis-stack", re.compile(r"redis/redis-stack(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-]))")),
    (
        "unsupported Redis tag",
        re.compile(
            r"(?<![0-9A-Za-z._-])redis:(?!7\.4\.2(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-])))[^\s`|]+"
        ),
    ),
    (
        "unsupported clickhouse tag",
        re.compile(
            r"clickhouse/clickhouse-server:(?!24\.8\.14\.39(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-])))[^\s`|]+"
        ),
    ),
    (
        "unsupported pgvector tag",
        re.compile(
            r"pgvector/pgvector:(?!0\.8\.6-pg16(?!(?:[0-9A-Za-z_-]|\.[0-9A-Za-z._-])))[^\s`|]+"
        ),
    ),
)
SCAN_GLOBS = (
    ("**/*.yml", Path("infra") / "compose"),
    ("**/*.yaml", Path("infra") / "compose"),
    ("**/Dockerfile", Path("infra") / "compose"),
    ("*.yml", Path(".github") / "workflows"),
    ("*.yaml", Path(".github") / "workflows"),
)


def _split_registry(ref: str) -> tuple[str, str]:
    first, sep, rest = ref.partition("/")
    if not sep:
        return "", ref
    if first == "localhost":
        return first, rest
    if "." in first:
        return first, rest
    if ":" in first:
        return first, rest
    return "", ref


def _parse_ref(raw: str) -> tuple[str, str, str, str]:
    """Return ``(registry, repository, tag, digest)``; absent parts are empty."""
    registry, ref = _split_registry(raw.strip("\"'"))
    ref = LIBRARY_PREFIX.sub("", ref)
    name_tag, _, digest = ref.partition("@")
    repository, _, tag = name_tag.partition(":")
    return registry, repository, tag, digest


def _ref_problem(reference: str) -> str | None:
    """Return a drift message for a supported dependency image, else ``None``."""
    registry, repository, tag, digest = _parse_ref(reference)
    spec = PIN_SPECS.get(repository)
    if spec is None:
        return None
    if (registry, tag, digest) in spec.accepted:
        return None
    return f"expected {spec.expected}, found {reference}"


def _target_files(root: Path) -> list[Path]:
    files: set[Path] = set()
    for pattern, relative in SCAN_GLOBS:
        base = root / relative
        if base.is_dir():
            files.update(base.glob(pattern))
    return sorted(files)


def _line_ref(line: str, is_dockerfile: bool) -> str | None:
    if line.lstrip().startswith("#"):
        return None
    match = IMAGE_LINE.match(line)
    if match is None:
        match = FROM_LINE.match(line) if is_dockerfile else None
    return match.group("ref") if match is not None else None


def _dockerfile_lines(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    buffer = ""
    start = 0
    for lineno, raw in enumerate(text.splitlines(), 1):
        if raw.lstrip().startswith("#"):
            continue
        if not buffer:
            start = lineno
        stripped = raw.rstrip()
        if stripped.endswith("\\"):
            buffer += stripped[:-1] + " "
            continue
        lines.append((start, buffer + raw))
        buffer = ""
    if buffer:
        lines.append((start, buffer))
    return lines


def _scan_file(path: Path, root: Path) -> list[str]:
    rel = path.relative_to(root).as_posix()
    text = path.read_text(encoding="utf-8")
    is_dockerfile = path.name == "Dockerfile"
    lines = (
        _dockerfile_lines(text)
        if is_dockerfile
        else list(enumerate(text.splitlines(), 1))
    )
    problems: list[str] = []
    for lineno, line in lines:
        reference = _line_ref(line, is_dockerfile)
        if reference is None:
            continue
        issue = _ref_problem(reference)
        if issue is not None:
            problems.append(f"{rel}:{lineno}: {issue}")
    return problems


def _doc_missing(
    rel: str, required: tuple[tuple[str, re.Pattern[str]], ...], text: str
) -> list[str]:
    return [
        f"{rel}: missing canonical pin {label}"
        for label, pattern in required
        if pattern.search(text) is None
    ]


def _doc_forbidden(rel: str, text: str) -> list[str]:
    return [
        f"{rel}: mutable or unsupported pin {label}"
        for label, pattern in DOC_FORBIDDEN
        if pattern.search(text) is not None
    ]


def _check_doc(
    root: Path, rel: str, required: tuple[tuple[str, re.Pattern[str]], ...]
) -> list[str]:
    path = root / rel
    if not path.is_file():
        return [f"{rel}: missing dependency documentation"]
    text = path.read_text(encoding="utf-8")
    return _doc_missing(rel, required, text) + _doc_forbidden(rel, text)


def _doc_problems(root: Path) -> list[str]:
    problems: list[str] = []
    for rel, required in DOC_REQUIRED.items():
        problems.extend(_check_doc(root, rel, required))
    return problems


def check_root(root: Path) -> list[str]:
    """Return every drift finding under ``root``."""
    problems: list[str] = []
    for path in _target_files(root):
        problems.extend(_scan_file(path, root))
    problems.extend(_doc_problems(root))
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if not root.is_dir():
        print(f"dependency-pin guard: root is not a directory: {root}", file=sys.stderr)
        return 2
    problems = check_root(root)
    if problems:
        for problem in problems:
            print(f"dependency-pin drift: {problem}", file=sys.stderr)
        return 1
    print("dependency-pin guard: canonical ADR-0097 §8 pins agree")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
