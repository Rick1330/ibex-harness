#!/usr/bin/env python3
"""Tests for infra/scripts/check-dependency-pins.py."""

from __future__ import annotations

import importlib.util
import io
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-dependency-pins.py")
SPEC = importlib.util.spec_from_file_location("check_dependency_pins", SCRIPT)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load check-dependency-pins.py")
check_dependency_pins = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = check_dependency_pins
SPEC.loader.exec_module(check_dependency_pins)

PG = (
    "docker.io/pgvector/pgvector:0.8.6-pg16@"
    "sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b"
)
REDIS = (
    "docker.io/library/redis:7.4.2@"
    "sha256:fbdbaea47b9ae4ecc2082ecdb4e1cea81e32176ffb1dcf643d422ad07427e5d9"
)
CH = (
    "docker.io/clickhouse/clickhouse-server:24.8.14.39@"
    "sha256:1ffa82edee000a42c09313bd9f1293d94c570aee74babc1b3ca9983a35fa597b"
)


class Fixture:
    def __init__(self, root: Path) -> None:
        self.root = root

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip("\n"), encoding="utf-8")
        return path

    def clean(self) -> None:
        self.write(
            "infra/compose/dev/docker-compose.yml",
            f"""
            services:
              postgres:
                image: {PG}
              redis:
                image: {REDIS}
              clickhouse:
                image: {CH}
            """,
        )
        self.write(
            "infra/compose/v1-single-node/postgres/Dockerfile",
            "FROM pgvector/pgvector@sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b\n",
        )
        self.write(
            ".github/workflows/ci.yml",
            """
            jobs:
              test:
                services:
                  redis:
                    image: redis:7.4.2@sha256:fbdbaea47b9ae4ecc2082ecdb4e1cea81e32176ffb1dcf643d422ad07427e5d9
            """,
        )
        self.write(
            "site/content/docs/12.deployment/01.docker-compose.md",
            "| Postgres | `pgvector/pgvector:0.8.6-pg16` |\n"
            "| Redis | `redis:7.4.2` |\n"
            "| ClickHouse | `clickhouse/clickhouse-server:24.8.14.39` |\n",
        )
        self.write(
            "site/content/docs/12.deployment/05.v1-single-node.md",
            "| Postgres | `pgvector/pgvector:0.8.6-pg16` |\n"
            "| Redis | `redis:7.4.2` |\n",
        )


class DependencyPinGuardTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.fixture = Fixture(self.root)
        self.fixture.clean()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def problems(self) -> list[str]:
        return check_dependency_pins.check_root(self.root)

    def test_canonical_pins_pass_and_retired_or_reference_files_are_ignored(self) -> None:
        self.fixture.write(
            "infra/helm/ibex-harness/values.yaml",
            'images:\n  postgres: "pgvector/pgvector@sha256:ccc6e83d0000"\n  redis: "redis:7.4.2@sha256:eeeee"\n',
        )
        self.fixture.write(
            "infra/reference/tei-embeddings.compose.yaml",
            "services:\n  redis:\n    image: redis:7\n",
        )
        self.assertEqual(self.problems(), [])

    def test_mutable_pgvector_tag_fails(self) -> None:
        self.fixture.write(
            "infra/compose/dev/docker-compose.yml",
            "services:\n  postgres:\n    image: docker.io/pgvector/pgvector:pg16\n",
        )
        found = self.problems()
        self.assertTrue(any("infra/compose/dev/docker-compose.yml:3" in p for p in found), found)
        self.assertTrue(any("expected pgvector/pgvector:0.8.6-pg16@" in p for p in found), found)

    def test_redis_mutable_tag_and_stack_fail(self) -> None:
        for image in (
            "redis:7",
            "redis:7.4.1",
            "redis/redis-stack:7.4.0-v1",
            "redis:7.4.2@sha256:deadbeef",
        ):
            with self.subTest(image=image):
                self.fixture.write(
                    ".github/workflows/ci.yml",
                    f"jobs:\n  test:\n    services:\n      redis:\n        image: {image}\n",
                )
                found = self.problems()
                self.assertTrue(any(".github/workflows/ci.yml:5" in p for p in found), found)

    def test_unknown_registry_for_supported_repository_fails(self) -> None:
        for image in (
            "evil.example.com/redis:7.4.2@"
            "sha256:fbdbaea47b9ae4ecc2082ecdb4e1cea81e32176ffb1dcf643d422ad07427e5d9",
            "registry:5000/redis:7",
        ):
            with self.subTest(image=image):
                self.fixture.write(
                    ".github/workflows/ci.yml",
                    "jobs:\n  test:\n    services:\n      redis:\n"
                    f"        image: {image}\n",
                )
                found = self.problems()
                self.assertTrue(
                    any(".github/workflows/ci.yml:5" in p and "expected redis:7.4.2@" in p for p in found),
                    found,
                )

    def test_pgvector_wrong_digest_fails(self) -> None:
        self.fixture.write(
            "infra/compose/dev/docker-compose.yml",
            "services:\n  postgres:\n"
            "    image: docker.io/pgvector/pgvector:0.8.6-pg16@sha256:deadbeef\n",
        )
        found = self.problems()
        self.assertTrue(any("infra/compose/dev/docker-compose.yml:3" in p for p in found), found)

    def test_clickhouse_tag_or_missing_digest_fails(self) -> None:
        for image in (
            "clickhouse/clickhouse-server:24.8",
            "clickhouse/clickhouse-server:24.8.14.39",
        ):
            with self.subTest(image=image):
                self.fixture.write(
                    "infra/compose/test/docker-compose.yml",
                    f"services:\n  clickhouse:\n    image: docker.io/{image}\n",
                )
                found = self.problems()
                self.assertTrue(any("infra/compose/test/docker-compose.yml:3" in p for p in found), found)

    def test_minio_requires_chainguard_digest(self) -> None:
        self.fixture.write(
            "infra/compose/dev/docker-compose.yml",
            "services:\n  minio:\n    image: cgr.dev/chainguard/minio:latest\n",
        )
        found = self.problems()
        self.assertTrue(any("infra/compose/dev/docker-compose.yml:3" in p for p in found), found)

    def test_dockerfile_from_platform_option_does_not_bypass_guard(self) -> None:
        self.fixture.write(
            "infra/compose/v1-single-node/postgres/Dockerfile",
            "FROM --platform=linux/amd64 pgvector/pgvector:pg16\n",
        )
        found = self.problems()
        self.assertTrue(any("postgres/Dockerfile:1" in p and "expected pgvector/" in p for p in found), found)

    def test_dockerfile_from_platform_option_with_canonical_digest_passes(self) -> None:
        self.fixture.write(
            "infra/compose/v1-single-node/postgres/Dockerfile",
            "FROM --platform=linux/amd64 pgvector/pgvector@"
            "sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b\n",
        )
        self.assertEqual(self.problems(), [])

    def test_dockerfile_backslash_continued_from_is_joined(self) -> None:
        self.fixture.write(
            "infra/compose/v1-single-node/postgres/Dockerfile",
            "FROM --platform=linux/amd64 \\\n    pgvector/pgvector:pg16\n",
        )
        found = self.problems()
        self.assertTrue(any("postgres/Dockerfile:1" in p and "expected pgvector/" in p for p in found), found)
        self.fixture.write(
            "infra/compose/v1-single-node/postgres/Dockerfile",
            "FROM --platform=linux/amd64 \\\n    pgvector/pgvector@"
            "sha256:ccc6e83d6e35e931dc7c5def2022729d5a6c370318d099181995567ff1fb4d6b\n",
        )
        self.assertEqual(self.problems(), [])

    def test_dockerfile_comments_do_not_hide_from(self) -> None:
        cases = (
            ("# legacy note \\\nFROM pgvector/pgvector:pg16\n", "postgres/Dockerfile:2"),
            (
                "FROM --platform=linux/amd64 \\\n# mid-instruction note\npgvector/pgvector:pg16\n",
                "postgres/Dockerfile:1",
            ),
        )
        for text, location in cases:
            with self.subTest(text=text):
                self.fixture.write(
                    "infra/compose/v1-single-node/postgres/Dockerfile", text
                )
                found = self.problems()
                self.assertTrue(
                    any(location in p and "expected pgvector/" in p for p in found),
                    found,
                )

    def test_comment_only_image_line_is_ignored(self) -> None:
        self.fixture.write(
            "infra/compose/dev/docker-compose.yml",
            f"services:\n  postgres:\n    # image: pgvector/pgvector:pg16\n    image: {PG}\n",
        )
        self.assertEqual(self.problems(), [])

    def test_doc_mutable_pin_and_missing_canonical_text_fail(self) -> None:
        self.fixture.write(
            "site/content/docs/12.deployment/01.docker-compose.md",
            "| Redis | `redis/redis-stack:7.4.0-v1` |\n",
        )
        found = self.problems()
        self.assertTrue(any("01.docker-compose.md" in p and "redis/redis-stack" in p for p in found), found)
        self.assertTrue(any("01.docker-compose.md" in p and "missing canonical pin" in p for p in found), found)

    def test_doc_canonical_pins_at_sentence_end_pass(self) -> None:
        self.fixture.write(
            "site/content/docs/12.deployment/01.docker-compose.md",
            "The pins are pgvector/pgvector:0.8.6-pg16. Redis is redis:7.4.2. "
            "ClickHouse is clickhouse/clickhouse-server:24.8.14.39.\n",
        )
        self.assertEqual(self.problems(), [])

    def test_doc_additive_wrong_point_release_or_tag_fails(self) -> None:
        for tag in ("redis:7.4.1", "redis:latest", "redis:7.4.2..1"):
            with self.subTest(tag=tag):
                self.fixture.write(
                    "site/content/docs/12.deployment/01.docker-compose.md",
                    "| Postgres | `pgvector/pgvector:0.8.6-pg16` |\n"
                    "| Redis | `redis:7.4.2` |\n"
                    "| ClickHouse | `clickhouse/clickhouse-server:24.8.14.39` |\n"
                    f"| Legacy | `{tag}` |\n",
                )
                found = self.problems()
                self.assertTrue(
                    any(
                        "01.docker-compose.md" in p and "unsupported Redis tag" in p
                        for p in found
                    ),
                    found,
                )

    def test_cli_returns_one_on_drift_and_zero_when_clean(self) -> None:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(check_dependency_pins.main(["--root", str(self.root)]), 0)
            self.fixture.write(
                "infra/compose/dev/docker-compose.yml",
                "services:\n  redis:\n    image: redis:7\n",
            )
            self.assertEqual(check_dependency_pins.main(["--root", str(self.root)]), 1)

    def test_cli_missing_root_returns_two(self) -> None:
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(
                check_dependency_pins.main(["--root", str(self.root / "missing")]), 2
            )


if __name__ == "__main__":
    unittest.main()
