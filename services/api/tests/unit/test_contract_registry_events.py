"""Unit tests for the event surface of the contract registry check (GAP-003).

``events`` rows are checked against the event names declared in code, so these
tests pin the derivation, the coverage in both directions (a declared event
needs a row, a row needs a declared event), the contract-ID agreement, and the
failure a missing source file produces.

The REST, gRPC, and MCP halves live in ``test_contract_registry.py``,
``test_contract_registry_grpc.py``, and ``test_contract_registry_mcp.py``; the
workspace builder they share is in ``contract_registry_test_support.py``.
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType

import pytest

from tests.unit.contract_registry_test_support import (
    EVENT_KEY,
    EVENT_SOURCE,
    EVENT_SOURCE_FILE,
    WORKER_KEY,
    WorkspaceSpec,
    checked_rows,
    cli,
    event_row,
    events,
    model,
    save_registry,
    workspace,
    workspace_with_registry,
)


@pytest.fixture(scope="module")
def registry_check() -> ModuleType:
    """The CLI module: ``check``, ``main``, and the committed paths."""
    return cli


def test_event_derivation_is_mechanical() -> None:
    assert (
        events.event_contract_id("evidence-outbox", "evidence.run.committed")
        == "event.evidence-outbox.evidence-run-committed.v1"
    )
    assert (
        events.event_contract_id("worker", "ibex.worker.billing.budget_spent_rollup")
        == "event.worker.ibex-worker-billing-budget-spent-rollup.v1"
    )
    assert events.event_parts("worker/a.b") == ("worker", "a.b")
    assert events.event_parts("worker") is None
    assert events.event_parts("/event") is None


def test_declared_event_without_a_row_fails(tmp_path: Path) -> None:
    failures = checked_rows(tmp_path, WorkspaceSpec(events=[]))
    assert any(
        failure.startswith(f"missing-registration: event {EVENT_KEY} ")
        for failure in failures
    ), failures
    assert any(
        failure.startswith(f"missing-registration: event {WORKER_KEY} ")
        for failure in failures
    ), failures


def test_registered_event_no_longer_declared_fails(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    ghost = event_row(f"{EVENT_SOURCE}/ghost.event")
    paths = workspace(
        tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=[event_row(EVENT_KEY), event_row(WORKER_KEY), ghost])
    )
    failures = registry_check.check(paths)
    assert any(
        failure.startswith(f"stale-registration: event {EVENT_SOURCE}/ghost.event ")
        for failure in failures
    ), failures


def test_event_contract_id_must_match_the_derivation(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    rows = [event_row(EVENT_KEY, contract_id="event.test-source.invented.v1"), event_row(WORKER_KEY)]
    paths = workspace(tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=rows))
    failures = registry_check.check(paths)
    assert any(failure.startswith(f"contract-id-mismatch: {EVENT_KEY} ") for failure in failures), failures


def test_event_rows_must_be_sorted(tmp_path: Path, registry_check: ModuleType) -> None:
    paths, registry = workspace_with_registry(tmp_path)
    registry["events"] = list(reversed(registry["events"]))
    save_registry(paths, registry)
    failures = registry_check.check(paths)
    assert any(failure.startswith("unsorted-registry: events[") for failure in failures), failures


def test_duplicate_event_contract_id_fails(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    key = f"{EVENT_SOURCE}/other.event"
    rows = [
        event_row(EVENT_KEY),
        event_row(key, contract_id=event_row(EVENT_KEY)["contract_id"]),
        event_row(WORKER_KEY),
    ]
    paths = workspace(tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=rows))
    failures = registry_check.check(paths)
    assert any(failure.startswith("duplicate-contract: ") for failure in failures), failures


def test_event_evidence_must_exist(tmp_path: Path, registry_check: ModuleType) -> None:
    rows = [event_row(EVENT_KEY, evidence="missing/source.go"), event_row(WORKER_KEY)]
    paths = workspace(tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=rows))
    failures = registry_check.check(paths)
    assert any(failure.startswith(f"missing-evidence: {EVENT_KEY} ") for failure in failures), failures


def test_event_key_shape_is_checked(tmp_path: Path, registry_check: ModuleType) -> None:
    bad = {
        "key": "not-a-key",
        "contract_id": "event.x.y.v1",
        "owner": "api",
        "stability": "internal",
        "status": "shipped",
        "evidence": EVENT_SOURCE_FILE,
    }
    rows = [event_row(EVENT_KEY), event_row(WORKER_KEY), bad]
    paths = workspace(tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=rows))
    failures = registry_check.check(paths)
    assert any(failure.startswith("invalid-key: not-a-key ") for failure in failures), failures


def test_missing_events_array_fails(tmp_path: Path, registry_check: ModuleType) -> None:
    paths, registry = workspace_with_registry(tmp_path)
    del registry["events"]
    save_registry(paths, registry)
    assert registry_check.check(paths) == ['missing-field: registry needs an "events" array']


def _check_with_sources(
    tmp_path: Path,
    registry_check: ModuleType,
    event_sources: tuple[tuple[str, Path], ...],
) -> list[str]:
    paths = workspace(tmp_path, [("GET", "/v1/agents")])
    broken = model.RegistryPaths(
        inventory=paths.inventory,
        registry=paths.registry,
        doc=paths.doc,
        proto_root=paths.proto_root,
        mcp_records=paths.mcp_records,
        event_sources=event_sources,
        root=paths.root,
    )
    return registry_check.check(broken)


def test_missing_event_source_fails(tmp_path: Path, registry_check: ModuleType) -> None:
    failures = _check_with_sources(
        tmp_path, registry_check, ((EVENT_SOURCE, tmp_path / "absent.go"),)
    )
    assert any(failure.startswith("missing-event-source: ") for failure in failures), failures


def test_declaration_forms_are_all_recognized(tmp_path: Path) -> None:
    go_source = tmp_path / "events.go"
    go_source.write_text(
        'package event\n\nconst (\n'
        '\tEventTypeBlock = "block.event"\n'
        '\tEventTypeTyped string = "typed.event"\n'
        ')\n'
        'const EventTypeStandalone = "standalone.event"\n',
        encoding="utf-8",
    )
    py_source = tmp_path / "tasks.py"
    py_source.write_text(
        'TASK_ANNOTATED: str = "ibex.worker.test.annotated"\n'
        "TASK_SINGLE = 'ibex.worker.test.single'\n"
        'TASK_DOUBLE = "ibex.worker.test.double"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources(
        (("go", go_source), ("py", py_source))
    )
    assert failures == []
    assert sources["go"][1] == {"block.event", "typed.event", "standalone.event"}
    assert sources["py"][1] == {
        "ibex.worker.test.annotated",
        "ibex.worker.test.single",
        "ibex.worker.test.double",
    }


def test_commented_out_declaration_is_not_declared(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    paths = workspace(tmp_path, [("GET", "/v1/agents")])
    source = dict(paths.event_sources)[EVENT_SOURCE]
    source.write_text(
        'package event\n\n/*\nEventTypeThing = "test.happened"\n*/\n',
        encoding="utf-8",
    )
    failures = registry_check.check(paths)
    assert any(
        failure.startswith(f"stale-registration: event {EVENT_KEY} ")
        for failure in failures
    ), failures


def test_mistyped_enum_values_report_shape_failures_without_raising(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    rows = [
        event_row(EVENT_KEY, stability=[]),  # type: ignore[arg-type]
        event_row(WORKER_KEY, status={}),  # type: ignore[arg-type]
    ]
    paths = workspace(tmp_path, [("GET", "/v1/agents")], WorkspaceSpec(events=rows))
    failures = registry_check.check(paths)
    assert any(failure.startswith(f"invalid-field: {EVENT_KEY}.stability") for failure in failures), failures
    assert any(failure.startswith(f"invalid-field: {WORKER_KEY}.status") for failure in failures), failures


def test_unsupported_event_source_suffix_fails(
    tmp_path: Path, registry_check: ModuleType
) -> None:
    odd = tmp_path / "events.txt"
    odd.write_text("x", encoding="utf-8")
    failures = _check_with_sources(
        tmp_path, registry_check, ((EVENT_SOURCE, odd),)
    )
    assert any(failure.startswith("unsupported-event-source: ") for failure in failures), failures
