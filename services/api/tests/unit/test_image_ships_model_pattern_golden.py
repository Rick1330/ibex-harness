"""The API runtime image must ship the model-pattern golden it reads at runtime.

`app/schemas/model_pattern_normalize.py` resolves the shared reject corpus from
the repository root — four parents above `app/schemas`, i.e. `/app/packages/...`
inside the image — so a runtime stage that forgets the copy turns every model
policy create into a `FileNotFoundError`. The Dockerfile is data, not an import,
so nothing else in the suite would notice; this pins the copy, and
`infra/scripts/check-api-image-fixture.sh` proves it inside a built image.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from app.schemas.model_pattern_normalize import _GOLDEN_PATH

_API = Path(__file__).resolve().parents[2]
_REPOSITORY = _API.parents[1]  # services/api -> repository root
_DOCKERFILE = _API / "Dockerfile"
_IMAGE_ROOT = "/app"


def _runtime_stage() -> str:
    """The last build stage, which is the image that ships."""
    text = _DOCKERFILE.read_text(encoding="utf-8")
    return text.rsplit("\nFROM ", 1)[1]


def _is_stage_copy(parts: list[str]) -> bool:
    """True for a COPY instruction that takes files from the build context."""
    if len(parts) < 3:
        return False
    if parts[0] != "COPY":
        return False
    return not any(part.startswith("--from") for part in parts)


def _runtime_copies() -> list[tuple[str, str]]:
    """(source, destination) for every COPY in the runtime stage, continuations joined."""
    stage = re.sub(r"\\\n\s*", " ", _runtime_stage())
    pairs: list[tuple[str, str]] = []
    for line in stage.splitlines():
        parts = line.strip().split()
        if _is_stage_copy(parts):
            pairs.append((parts[1], parts[-1]))
    return pairs


def _golden_relative_to_image_root() -> str:
    """The tail of the module's own constant, which is where the image must hold it."""
    return Path(*_GOLDEN_PATH.parts[-4:]).as_posix()


def test_the_runtime_stage_copies_the_golden_to_the_path_the_module_reads():
    relative = _golden_relative_to_image_root()
    expected = f"{_IMAGE_ROOT}/{relative}"
    copies = _runtime_copies()
    assert (relative, expected) in copies, (
        f"the runtime stage must COPY {relative} to {expected}; it copies {copies}"
    )


def test_the_module_reads_the_golden_from_that_relative_path():
    # The constant is what the server reads, so the copy above is only right if
    # the constant resolves to the repository root the Dockerfile mirrors. The
    # last four components alone do not pin that: a changed parents[] depth keeps
    # them and moves the path, which the image check would catch and this would not.
    relative = _golden_relative_to_image_root()
    assert relative == "packages/modelpolicy/testdata/model_pattern_golden.json"
    assert _GOLDEN_PATH == _REPOSITORY / relative, (
        f"the module resolves {_GOLDEN_PATH}, not {_REPOSITORY / relative}: the "
        "parents[] depth no longer matches the image root"
    )


def test_the_golden_it_ships_rejects_the_patterns_it_must():
    golden = _REPOSITORY / _golden_relative_to_image_root()
    assert golden.is_file(), f"{golden} is missing from the repository"
    rejects = json.loads(golden.read_text(encoding="utf-8"))["reject"]
    assert rejects, "the golden reject corpus is empty"
