#!/usr/bin/env python3
"""Combined fixture table for ``check-tenant-pin.py`` regression tests."""

from __future__ import annotations

from tenant_pin_guc_fixtures import GUC_FIXTURES
from tenant_pin_later_statement_fixtures import LATER_STATEMENT_FIXTURES
from tenant_pin_parser_fixtures import PARSER_FIXTURES
from tenant_pin_s08_fixtures import S08_FIXTURES
from tenant_pin_s08_later_fixtures import S08_LATER_FIXTURES
from tenant_pin_s08_review_fixtures import S08_REVIEW_FIXTURES
from tenant_pin_s08_tail_fixtures import S08_TAIL_FIXTURES
from tenant_pin_s08_set_fixtures import S08_SET_FIXTURES
from tenant_pin_table_reference_fixtures import TABLE_REFERENCE_FIXTURES

TABLE_FIXTURES: dict[str, str] = {
    **GUC_FIXTURES,
    **TABLE_REFERENCE_FIXTURES,
    **PARSER_FIXTURES,
    **LATER_STATEMENT_FIXTURES,
    **S08_FIXTURES,
    **S08_LATER_FIXTURES,
    **S08_REVIEW_FIXTURES,
    **S08_TAIL_FIXTURES,
    **S08_SET_FIXTURES,
}
