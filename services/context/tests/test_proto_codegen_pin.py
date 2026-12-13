"""Guard the protobuf plugin pin against the context runtime (ADR-0004).

``buf.gen.yaml`` declares a remote plugin without a version by letting it follow
the BSR's latest release. For Python that is fatal rather than cosmetic:
generated stubs embed their gencode version, and ``google.protobuf`` refuses to
load a module whose gencode is newer than the installed runtime::

    VersionError: Detected incompatible Protobuf Gencode/Runtime versions ...
    gencode 7.37.0 runtime 7.36.2

The runtime is locked in ``services/context/uv.lock``, so the plugin version is
part of the service's runtime contract. These tests fail when the pin is
dropped, when the generated tree was produced by a different plugin version than
the pin, and when the declared floor no longer covers the generated gencode.

They cover the Python plugin only. ``protocolbuffers/go``, ``grpc/go`` and
``bufbuild/es`` are still unpinned and have no equivalent check.
"""

from __future__ import annotations

import re
import sys
import tomllib
from importlib.metadata import version as installed_version
from pathlib import Path

import pytest

CONTEXT_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = CONTEXT_DIR.parents[1]
BUF_GEN = REPO_ROOT / "packages/proto/buf.gen.yaml"
GEN_PY = REPO_ROOT / "packages/proto/gen/python"
STUB = GEN_PY / "ibex/context/v1/context_pb2.py"

# The plugin line, with an optional ``:v<major>.<minor>`` tag. The BSR tags
# protoc plugins by the protoc release they wrap.
PYTHON_PLUGIN = re.compile(
    r"^\s*-\s*remote:\s*buf\.build/protocolbuffers/python(?::(?P<tag>\S+))?\s*$",
    re.MULTILINE,
)
PLUGIN_TAG = re.compile(r"v(?P<major>\d+)\.(?P<minor>\d+)")
# The stub states the gencode it needs on its fifth line.
GENCODE_HEADER = re.compile(
    r"^# Protobuf Python Version: (?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)$",
    re.MULTILINE,
)
# The declared floor, as a PEP 508 dependency string.
FLOOR = re.compile(r"protobuf>=(?P<major>\d+)\.(?P<minor>\d+)\.(?P<patch>\d+)")


def _python_plugin_tags() -> list[str | None]:
    """Every ``protocolbuffers/python`` plugin line and its tag, if any."""
    return [match["tag"] for match in PYTHON_PLUGIN.finditer(BUF_GEN.read_text(encoding="utf-8"))]


def _stub_gencode() -> tuple[int, int, int]:
    """The gencode version the generated stub demands."""
    if not STUB.is_file():
        pytest.fail(
            f"generated stub missing: {STUB} — run `bash infra/scripts/context-proto-gen.sh`"
        )
    match = GENCODE_HEADER.search(STUB.read_text(encoding="utf-8"))
    if match is None:
        pytest.fail(f"{STUB} has no '# Protobuf Python Version:' header")
    return int(match["major"]), int(match["minor"]), int(match["patch"])


def _declared_floor() -> tuple[int, int, int]:
    """The protobuf floor ``services/context`` declares for a fresh install."""
    with (CONTEXT_DIR / "pyproject.toml").open("rb") as handle:
        dependencies = tomllib.load(handle)["project"]["dependencies"]
    for dependency in dependencies:
        match = FLOOR.fullmatch(dependency.strip())
        if match is not None:
            return int(match["major"]), int(match["minor"]), int(match["patch"])
    pytest.fail("services/context/pyproject.toml declares no protobuf>=X.Y.Z floor")


def _parse_version(text: str) -> tuple[int, int, int]:
    """A ``X.Y.Z`` version string as a comparably ordered tuple."""
    major, minor, patch = (int(part) for part in text.split(".")[:3])
    return major, minor, patch


def _load_stub():  # type: ignore[no-untyped-def]
    """Import the generated messages from the tree on disk, not from PYTHONPATH."""
    if not STUB.is_file():
        pytest.fail(
            f"generated stub missing: {STUB} — run `bash infra/scripts/context-proto-gen.sh`"
        )
    if str(GEN_PY) not in sys.path:
        sys.path.insert(0, str(GEN_PY))
    from ibex.context.v1 import context_pb2

    return context_pb2


def test_python_plugin_is_pinned_once() -> None:
    """An unpinned plugin follows the BSR and breaks the runtime without warning."""
    tags = _python_plugin_tags()
    assert len(tags) == 1, f"expected exactly one protocolbuffers/python plugin, found {len(tags)}"
    tag = tags[0]
    assert tag is not None, (
        "buf.build/protocolbuffers/python must carry a :v<major>.<minor> tag; "
        "an untagged remote plugin resolves to the BSR's latest release"
    )
    assert PLUGIN_TAG.fullmatch(tag), f"unexpected plugin tag {tag!r}"


def test_generated_stub_matches_the_pinned_plugin() -> None:
    """A stub left behind by an older run must not outlive a pin change."""
    tag = _python_plugin_tags()[0]
    assert tag is not None
    pinned = PLUGIN_TAG.fullmatch(tag)
    assert pinned is not None
    gencode = _stub_gencode()
    # ``v36.2`` wraps protoc 36.2 and emits gencode ``7.36.2``; only the leading
    # component differs, so the pin and the stub must agree on the rest.
    assert gencode[1:] == (int(pinned["major"]), int(pinned["minor"])), (
        f"generated gencode {gencode} was not produced by the pinned plugin {tag}; "
        f"remove {GEN_PY} and re-run `bash infra/scripts/context-proto-gen.sh`"
    )


def test_declared_floor_and_runtime_cover_the_generated_stub() -> None:
    """The floor is what a fresh install gets; the lock is what CI gets."""
    gencode = _stub_gencode()
    floor = _declared_floor()
    assert floor >= gencode, (
        f"services/context declares protobuf>={'.'.join(map(str, floor))} but the generated "
        f"stub requires {'.'.join(map(str, gencode))}"
    )
    runtime = _parse_version(installed_version("protobuf"))
    assert runtime >= gencode, (
        f"installed protobuf {'.'.join(map(str, runtime))} is older than the generated gencode "
        f"{'.'.join(map(str, gencode))}; google.protobuf will refuse to load the stub"
    )


def test_generated_stub_loads_in_the_locked_runtime() -> None:
    """The import that raised VersionError in CI; it must load and describe the contract."""
    stub = _load_stub()
    assert stub.AssembleContextRequest.DESCRIPTOR.full_name == "ibex.context.v1.AssembleContextRequest"
