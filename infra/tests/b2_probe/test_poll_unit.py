"""The poll loops' budget and failure-message contracts."""

from __future__ import annotations

import unittest
from unittest import mock

from support_env import b2_probe

import b2_legs
import b2_poll


class _Response:
    def __init__(self, status: int, payload) -> None:
        self.status = status
        self.json = payload


class _Edge:
    def __init__(self, status: int = 200, payload=None) -> None:
        self.status = status
        self.payload = payload if payload is not None else {"results": [], "meta": {}}
        self.bounded: list[float] = []

    def call_bounded(self, method: str, path: str, timeout: float):
        self.bounded.append(timeout)
        return _Response(self.status, self.payload)

    def call(self, *args, **kwargs):
        raise AssertionError("the poll must always use the bounded request path")


class _Probe:
    def __init__(self, edge: _Edge | None = None, now: float = 0.0, poll_seconds: float = 1.0) -> None:
        self.edge_obj = edge or _Edge()
        self.now = now
        self.config = {"poll_seconds": poll_seconds}

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def jitter(self) -> float:
        return 0.5

    def edge(self, key: str) -> _Edge:
        return self.edge_obj

    def org(self, key: str):
        raise AssertionError("_list_page must not need the org")


class ListPageBudgetTests(unittest.TestCase):
    def test_the_first_request_is_bounded_by_the_poll_window(self):
        edge = _Edge()
        probe = _Probe(edge=edge)
        b2_poll._list_page(probe, "chat", {"request_id": "r"}, deadline=1.0)
        self.assertEqual(len(edge.bounded), 1)
        self.assertLessEqual(edge.bounded[0], 1.0)
        self.assertGreater(edge.bounded[0], 0.0)

    def test_every_page_recomputes_the_remaining_budget(self):
        edge = _Edge()
        probe = _Probe(edge=edge)
        b2_poll._list_page(probe, "chat", {"request_id": "r"}, deadline=1.0)
        probe.now = 0.6
        b2_poll._list_page(probe, "chat", {"request_id": "r", "cursor": "c"}, deadline=1.0)
        self.assertAlmostEqual(edge.bounded[0], 1.0, places=6)
        self.assertAlmostEqual(edge.bounded[1], 0.4, places=6)

    def test_a_zero_window_still_issues_one_bounded_attempt(self):
        edge = _Edge()
        probe = _Probe(edge=edge)
        b2_poll._list_page(probe, "chat", {"request_id": "r"}, deadline=0.0)
        self.assertEqual(edge.bounded, [0.001])


class ExpiryMessageTests(unittest.TestCase):
    def test_a_recovered_endpoint_is_not_reported_as_persistent_503(self):
        probe = _Probe()
        advances = iter([0.4, 2.0])

        def wait(probe, step, deadline, state):
            probe.now += next(advances)

        with mock.patch.object(b2_poll, "_trace_query", return_value={}), mock.patch.object(
            b2_poll, "_poll_trace", side_effect=[(None, 1), (None, 0)]
        ), mock.patch.object(b2_poll, "_wait_for_next_attempt", side_effect=wait):
            with self.assertRaises(b2_probe.ProbeFailure) as caught:
                b2_poll.wait_for_trace(probe, "chat", "r")
        self.assertIn("not observable", caught.exception.message)
        self.assertNotIn("503", caught.exception.message)


class _DetailEdge:
    """Records each detail request's budget and answers from a scripted list.

    ``answers`` holds one ``(status, seconds_spent)`` pair per request, and the
    last pair repeats, so a window wide enough for a retry stays observable.
    """

    def __init__(self, probe, answers: list[tuple[int, float]]) -> None:
        self.probe = probe
        self.answers = answers
        self.bounded: list[float] = []

    def call_bounded(self, method: str, path: str, timeout: float):
        self.bounded.append(timeout)
        status, spent = self.answers[min(len(self.bounded) - 1, len(self.answers) - 1)]
        self.probe.now += spent
        return _Response(status, {"run_id": "run"})

    def call(self, *args, **kwargs):
        raise AssertionError("the detail request must always be bounded by the poll window")


class _DetailProbe:
    def __init__(self, answers: list[tuple[int, float]], poll_seconds: float = 1.0) -> None:
        self.now = 0.0
        self.slept: list[float] = []
        self.config = {"poll_seconds": poll_seconds}
        self.edge_obj = _DetailEdge(self, answers)

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def jitter(self) -> float:
        return 0.5

    def edge(self, key: str) -> _DetailEdge:
        return self.edge_obj


class DetailDeadlineTests(unittest.TestCase):
    """The trace-detail poll obeys the same window as the list poll."""

    def test_the_first_detail_request_is_bounded_by_the_poll_window(self):
        probe = _DetailProbe([(200, 0.0)], poll_seconds=1.0)
        b2_legs._trace_detail(probe, "chat", "run")
        self.assertEqual(probe.edge_obj.bounded, [1.0])

    def test_a_zero_window_still_issues_one_bounded_detail_attempt(self):
        probe = _DetailProbe([(200, 0.0)], poll_seconds=0.0)
        b2_legs._trace_detail(probe, "chat", "run")
        self.assertEqual(probe.edge_obj.bounded, [0.001])

    def test_a_slow_first_detail_response_cannot_extend_the_window(self):
        # The response spends its whole budget and still answers 503: no retry
        # may follow, and the poll cannot outlast the one-second window.
        probe = _DetailProbe([(503, 1.0)], poll_seconds=1.0)
        with self.assertRaises(b2_probe.ProbeFailure) as caught:
            b2_legs._trace_detail(probe, "chat", "run")
        self.assertEqual(probe.edge_obj.bounded, [1.0])
        self.assertLessEqual(probe.now, 1.0)
        self.assertIn("503", caught.exception.message)

    def test_each_detail_retry_recomputes_the_remaining_budget(self):
        # A 10 s window, a first 503 that takes 6 s, then the bounded backoff
        # (2.0 s base * (0.5 + 0.5 * 0.5) = 1.5 s): the retry must ask for the
        # 2.5 s that is left, not the 10 s the poll started with.
        probe = _DetailProbe([(503, 6.0), (200, 0.0)], poll_seconds=10.0)
        body = b2_legs._trace_detail(probe, "chat", "run")
        self.assertEqual(probe.slept, [1.5])
        self.assertEqual(probe.edge_obj.bounded, [10.0, 2.5])
        self.assertLessEqual(probe.now, 10.0)
        self.assertEqual(body, {"run_id": "run"})


if __name__ == "__main__":
    unittest.main()
