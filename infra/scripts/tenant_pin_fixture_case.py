#!/usr/bin/env python3
"""Shared fixture-case helper for tenant-pin regression test modules."""

from __future__ import annotations

import unittest

from tenant_pin_table_fixtures import TABLE_FIXTURES
from tenant_pin_testkit import report, run_guard

READ_MESSAGE = "reads or writes ibex_core.agents"
WRITE_MESSAGE = "writes app.current_org_id"


class FixtureCase(unittest.TestCase):
    def assert_fixture(
        self,
        fixture: str,
        returncode: int,
        *,
        functions: tuple[str, ...] = (),
        messages: tuple[str, ...] = (),
    ):
        result = run_guard(TABLE_FIXTURES[fixture])
        self.assertEqual(result.returncode, returncode, report(result))
        for function in functions:
            self.assertIn(function, result.stderr)
        for message in messages:
            self.assertIn(message, result.stderr)
        return result
