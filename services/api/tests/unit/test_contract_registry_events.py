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

import json
import re
from pathlib import Path
from types import ModuleType

import pytest

from tests.unit.contract_registry_test_support import (
    EVENT_KEY,
    EVENT_SOURCE,
    EVENT_SOURCE_FILE,
    LIFECYCLE_KEY,
    LIFECYCLE_SOURCE,
    WORKER_KEY,
    WORKER_SOURCE,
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
    worker_source = tmp_path / "tasks.py"
    worker_source.write_text(
        'TASK_ANNOTATED: str = "ibex.worker.test.annotated"\n'
        "TASK_SINGLE = 'ibex.worker.test.single'\n"
        'TASK_DOUBLE = "ibex.worker.test.double"\n',
        encoding="utf-8",
    )
    lifecycle_source = tmp_path / "lifecycle.py"
    lifecycle_source.write_text(
        'LIFECYCLE_EVENT_ANNOTATED: str = "created"\n'
        "LIFECYCLE_EVENT_SINGLE = 'content_updated'\n"
        'LIFECYCLE_EVENT_DOUBLE = "purged"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources(
        (
            ("go", go_source),
            (WORKER_SOURCE, worker_source),
            (LIFECYCLE_SOURCE, lifecycle_source),
        )
    )
    assert failures == []
    assert sources["go"][1] == {"block.event", "typed.event", "standalone.event"}
    assert sources[WORKER_SOURCE][1] == {
        "ibex.worker.test.annotated",
        "ibex.worker.test.single",
        "ibex.worker.test.double",
    }
    assert sources[LIFECYCLE_SOURCE][1] == {"created", "content_updated", "purged"}


def test_declaration_prefix_is_scoped_to_the_source(tmp_path: Path) -> None:
    worker_source = tmp_path / "tasks.py"
    worker_source.write_text(
        'TASK_OK = "ibex.worker.test.ok"\n'
        'LIFECYCLE_EVENT_CREATED = "created"\n',
        encoding="utf-8",
    )
    lifecycle_source = tmp_path / "lifecycle.py"
    lifecycle_source.write_text(
        'LIFECYCLE_EVENT_CREATED = "created"\n'
        'TASK_WRONG = "ibex.worker.test.wrong"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources(
        (
            (WORKER_SOURCE, worker_source),
            (LIFECYCLE_SOURCE, lifecycle_source),
        )
    )
    assert failures == []
    assert sources[WORKER_SOURCE][1] == {"ibex.worker.test.ok"}
    assert sources[LIFECYCLE_SOURCE][1] == {"created"}


def test_operator_events_source_derives_the_sse_event(tmp_path: Path) -> None:
    source = tmp_path / "operator_events.py"
    source.write_text(
        'from typing import Final\n\n'
        'OPERATOR_EVIDENCE_EVENT: Final = "operator.evidence"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources((("operator-events", source),))
    assert failures == []
    assert sources["operator-events"][1] == {"operator.evidence"}
    assert (
        events.event_key("operator-events", "operator.evidence")
        == "operator-events/operator.evidence"
    )
    assert (
        events.event_contract_id("operator-events", "operator.evidence")
        == "event.operator-events.operator-evidence.v1"
    )


def test_go_redis_invalidation_channel_derives_the_event(tmp_path: Path) -> None:
    source = tmp_path / "key.go"
    source.write_text(
        'package directive\n\n'
        'const EventTypeDirectiveUpdates = "directive_updates"\n\n'
        'const ChannelPrefix = EventTypeDirectiveUpdates + ":"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources((("directive", source),))
    assert failures == []
    assert sources["directive"][1] == {"directive_updates"}
    assert (
        events.event_contract_id("directive", "directive_updates")
        == "event.directive.directive-updates.v1"
    )


def test_operator_events_prefix_is_scoped_to_the_source(tmp_path: Path) -> None:
    operator = tmp_path / "operator_events.py"
    operator.write_text(
        'OPERATOR_EVIDENCE_EVENT: Final = "operator.evidence"\n'
        'TASK_WRONG = "ibex.worker.test.wrong"\n'
        'LIFECYCLE_EVENT_WRONG = "wrong"\n'
        'OPERATOR_OTHER_EVENT: Final = "operator.other"\n'
        'OPERATOR_EVIDENCEX = "no.underscore"\n',
        encoding="utf-8",
    )
    lifecycle = tmp_path / "lifecycle.py"
    lifecycle.write_text(
        'LIFECYCLE_EVENT_CREATED = "created"\n'
        'OPERATOR_EVIDENCE_EVENT = "operator.evidence"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources(
        (("operator-events", operator), (LIFECYCLE_SOURCE, lifecycle))
    )
    assert failures == []
    assert sources["operator-events"][1] == {"operator.evidence"}
    assert sources[LIFECYCLE_SOURCE][1] == {"created"}


def test_unknown_python_event_source_fails(tmp_path: Path) -> None:
    source = tmp_path / "events.py"
    source.write_text('TASK_OK = "ibex.worker.test.ok"\n', encoding="utf-8")
    _, failures = events.load_event_sources((("unknown-source", source),))
    assert any(
        failure.startswith("unsupported-event-source: unknown-source ")
        for failure in failures
    ), failures


def test_lifecycle_event_without_a_row_fails(tmp_path: Path) -> None:
    rows = [event_row(EVENT_KEY), event_row(WORKER_KEY)]
    failures = checked_rows(tmp_path, WorkspaceSpec(events=rows))
    assert any(
        failure.startswith(f"missing-registration: event {LIFECYCLE_KEY} ")
        for failure in failures
    ), failures


@pytest.mark.parametrize(
    "case",
    [
        pytest.param(
            (
                LIFECYCLE_SOURCE,
                '# LIFECYCLE_EVENT_CREATED = "created"\n',
                LIFECYCLE_KEY,
            ),
            id="lifecycle-line-comment",
        ),
        pytest.param(
            (
                EVENT_SOURCE,
                'package event\n\n/*\nEventTypeThing = "test.happened"\n*/\n',
                EVENT_KEY,
            ),
            id="go-block-comment",
        ),
    ],
)
def test_commented_out_declaration_is_not_declared(
    tmp_path: Path,
    registry_check: ModuleType,
    case: tuple[str, str, str],
) -> None:
    source_name, source_text, expected_key = case
    paths = workspace(tmp_path, [("GET", "/v1/agents")])
    source = dict(paths.event_sources)[source_name]
    source.write_text(source_text, encoding="utf-8")
    failures = registry_check.check(paths)
    assert any(
        failure.startswith(f"stale-registration: event {expected_key} ")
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

_RUNTIME_EVENT_ROWS = {
    "operator-events/operator.evidence": (
        "event.operator-events.operator-evidence.v1",
        "services/api/app/sse/operator_events.py",
    ),
    "directive/directive_updates": (
        "event.directive.directive-updates.v1",
        "packages/directive/key.go",
    ),
    "billing/budget_updates": (
        "event.billing.budget-updates.v1",
        "packages/billing/key.go",
    ),
    "ratelimit/ratelimit_config_updates": (
        "event.ratelimit.ratelimit-config-updates.v1",
        "packages/ratelimit/config_key.go",
    ),
    "modelpolicy/model_policy_updates": (
        "event.modelpolicy.model-policy-updates.v1",
        "packages/modelpolicy/key.go",
    ),
}


def test_committed_registry_registers_the_runtime_event_families() -> None:
    registry = json.loads(model.RegistryPaths.registry.read_text(encoding="utf-8"))
    keys = [row["key"] for row in registry["events"]]
    rows = {row["key"]: row for row in registry["events"]}
    assert len(registry["events"]) == 30
    assert keys == sorted(keys)
    assert len(keys) == len(set(keys))
    for key, (contract_id, evidence) in _RUNTIME_EVENT_ROWS.items():
        row = rows[key]
        assert row["contract_id"] == contract_id
        assert row["evidence"] == evidence
        assert row["owner"] == "api"
        assert row["status"] == "shipped"
        assert row["stability"] == "internal"

    sources, failures = events.load_event_sources(model.RegistryPaths.event_sources)
    assert failures == []
    derived = {
        events.event_key(source, name)
        for source, (_path, names) in sources.items()
        for name in names
    }
    assert derived == set(rows)
    assert _RUNTIME_EVENT_ROWS.keys() <= derived


def test_runtime_event_sources_fail_closed_on_missing_and_stale_rows(tmp_path: Path) -> None:
    operator = tmp_path / "operator_events.py"
    operator.write_text(
        'OPERATOR_EVIDENCE_EVENT: Final = "operator.evidence"\n', encoding="utf-8"
    )
    directive = tmp_path / "key.go"
    directive.write_text(
        'package directive\n\n'
        'const EventTypeDirectiveUpdates = "directive_updates"\n'
        'const ChannelPrefix = EventTypeDirectiveUpdates + ":"\n',
        encoding="utf-8",
    )
    sources, failures = events.load_event_sources(
        (("operator-events", operator), ("directive", directive))
    )
    assert failures == []

    missing = events.event_coverage_failures({"events": []}, sources)
    assert any(
        failure.startswith("missing-registration: event operator-events/operator.evidence ")
        for failure in missing
    ), missing
    assert any(
        failure.startswith("missing-registration: event directive/directive_updates ")
        for failure in missing
    ), missing

    registered = {
        "events": [
            event_row("operator-events/operator.evidence"),
            event_row("directive/directive_updates"),
        ]
    }
    empty_operator = tmp_path / "empty_operator.py"
    empty_operator.write_text("# no declarations\n", encoding="utf-8")
    empty_go = tmp_path / "empty_key.go"
    empty_go.write_text("package directive\n", encoding="utf-8")
    retired, retired_failures = events.load_event_sources(
        (("operator-events", empty_operator), ("directive", empty_go))
    )
    assert retired_failures == []
    stale = events.event_coverage_failures(registered, retired)
    assert any(
        failure.startswith("stale-registration: event operator-events/operator.evidence ")
        for failure in stale
    ), stale
    assert any(
        failure.startswith("stale-registration: event directive/directive_updates ")
        for failure in stale
    ), stale


_GO_RUNTIME_EVENTS = (
    ("packages/directive/key.go", "EventTypeDirectiveUpdates", "directive_updates"),
    ("packages/billing/key.go", "EventTypeBudgetUpdates", "budget_updates"),
    (
        "packages/ratelimit/config_key.go",
        "EventTypeRatelimitConfigUpdates",
        "ratelimit_config_updates",
    ),
    ("packages/modelpolicy/key.go", "EventTypeModelPolicyUpdates", "model_policy_updates"),
)


def test_go_runtime_event_constants_keep_their_channel_prefixes() -> None:
    for relative, const_name, event_value in _GO_RUNTIME_EVENTS:
        text = (model.REPO_ROOT / relative).read_text(encoding="utf-8")
        assert re.search(
            rf'^\s*const {const_name}\s*=\s*"{re.escape(event_value)}"\s*$',
            text,
            re.MULTILINE,
        ), f"{relative} no longer declares {const_name} = {event_value!r}"
        assert re.search(
            rf'^\s*const ChannelPrefix\s*=\s*{const_name}\s*\+\s*":"\s*$',
            text,
            re.MULTILINE,
        ), f"{relative} ChannelPrefix must be derived from {const_name} + ':'"


_GO_CHANNEL_EVENT_SOURCES = {
    "billing": ("packages/billing/key.go", "EventTypeBudgetUpdates"),
    "ratelimit": (
        "packages/ratelimit/config_key.go",
        "EventTypeRatelimitConfigUpdates",
    ),
    "modelpolicy": ("packages/modelpolicy/key.go", "EventTypeModelPolicyUpdates"),
    "directive": ("packages/directive/key.go", "EventTypeDirectiveUpdates"),
}

_PYTHON_CHANNEL_PREFIX_FILES = (
    ("services/api/app/budget_publish.py", "billing"),
    ("services/api/app/rate_limit_publish.py", "ratelimit"),
    ("services/api/app/model_policy_publish.py", "modelpolicy"),
    ("services/worker/app/tasks/billing_reconcile.py", "billing"),
    ("services/worker/app/tasks/org_deletion.py", "modelpolicy"),
)


def _go_channel_prefixes() -> dict[str, str]:
    prefixes: dict[str, str] = {}
    for source, (relative, const_name) in _GO_CHANNEL_EVENT_SOURCES.items():
        text = (model.REPO_ROOT / relative).read_text(encoding="utf-8")
        match = re.search(
            rf'^\s*const {const_name}\s*=\s*"([^"]+)"\s*$', text, re.MULTILINE
        )
        assert match, f"{relative} no longer declares {const_name}"
        prefixes[source] = f"{match.group(1)}:"
    return prefixes


def test_python_channel_prefixes_match_go_event_constants() -> None:
    expected = _go_channel_prefixes()
    for relative, source in _PYTHON_CHANNEL_PREFIX_FILES:
        text = (model.REPO_ROOT / relative).read_text(encoding="utf-8")
        literals = set(
            re.findall(
                r'^\s*_[A-Z_]*CHANNEL_PREFIX\s*=\s*"([^"]+)"',
                text,
                re.MULTILINE,
            )
        )
        literals.update(
            re.findall(r'channel\s*=\s*f"([a-z_]+_updates:)\{org_id\}"', text)
        )
        assert literals, f"{relative} must declare a channel prefix literal"
        assert literals == {expected[source]}, (
            f"{relative} channel prefixes {sorted(literals)} must equal "
            f"{expected[source]!r}"
        )
