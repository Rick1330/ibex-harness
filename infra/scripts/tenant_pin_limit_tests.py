#!/usr/bin/env python3
"""S08 tenant-pin limit regression tests for ``check-tenant-pin.py``."""

from __future__ import annotations

from tenant_pin_fixture_case import FixtureCase, READ_MESSAGE
from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go, report, run_guard


class TenantPinLimitTests(FixtureCase):
    """Switch headers, own struct-tx fields, caller edges, grouped local specs."""

    def _assert_struct_tx_reported(
        self, fixture: str, functions: tuple[str, ...]
    ) -> None:
        result = self.assert_fixture(
            fixture, 1, functions=functions, messages=(READ_MESSAGE,)
        )
        self.assertEqual(
            result.stderr.count(READ_MESSAGE), len(functions), report(result)
        )

    def test_switch_and_type_switch_init_shadow_scope(self) -> None:
        result = self.assert_fixture(
            "SWITCH_INIT_SHADOW_SCOPE_UNPINNED",
            1,
            functions=(
                "ReadAfterSwitchInitShadow",
                "ReadAfterTypeSwitchInitShadow",
                "ReadAfterMultiNameSwitchInit",
                "ReadAfterSwitchSemicolonBody",
                "ReadAfterSwitchEmptyCondition",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 5, report(result))
        for name in (
            "CleanSwitchInitInsideShadow",
            "CleanTypeSwitchInitInsideShadow",
            "CleanSwitchCompositeInitInside",
        ):
            self.assertNotIn(name, result.stderr)

    def test_struct_tx_exemption_uses_own_receiver_field(self) -> None:
        result = self.assert_fixture(
            "STRUCT_TX_OWN_FIELD_SCOPE_UNPINNED",
            1,
            functions=("readOtherField",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))
        self.assertNotIn("resolveRaceRead", result.stderr)

    def test_method_value_is_a_caller_edge(self) -> None:
        result = self.assert_fixture(
            "METHOD_VALUE_CALLER_UNPINNED",
            1,
            functions=("getAgents",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))

    def test_parenthesised_selector_call_is_a_caller_edge(self) -> None:
        result = self.assert_fixture(
            "PAREN_SELECTOR_CALLER_UNPINNED",
            1,
            functions=("getAgents",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))

    def test_unrelated_method_value_and_field_selector_stay_clean(self) -> None:
        self.assert_fixture("METHOD_VALUE_CONTROL_CLEAN", 0)

    def test_local_grouped_continuation_does_not_create_false_shadow(self) -> None:
        result = self.assert_fixture(
            "LOCAL_GROUPED_CONTINUATION_UNPINNED",
            1,
            functions=("ReadAfterLocalGroupedContinuation",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))
        self.assert_fixture("LOCAL_GROUPED_CONTINUATION_PIN_CLEAN", 0)

    def test_local_grouped_multi_binding_still_shadows_package_pin(self) -> None:
        result = self.assert_fixture(
            "LOCAL_GROUPED_MULTI_BINDING_SHADOWS_UNPINNED",
            1,
            functions=("ReadWithGroupedMultiBinding",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))

    def test_switch_composite_header_semicolon_continuation(self) -> None:
        result = self.assert_fixture(
            "SWITCH_COMPOSITE_CONTINUATION_UNPINNED",
            1,
            functions=(
                "ReadCompositeEmptyCond",
                "ReadCompositeTypeGuard",
                "ReadCompositeCond",
                "ReadAfterTypeSwitchSemicolonComposite",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 4, report(result))
        self.assert_fixture("SWITCH_COMPOSITE_CONTINUATION_CLEAN", 0)

    def test_struct_tx_shadow_and_rebind_reject_credit(self) -> None:
        self._assert_struct_tx_reported(
            "STRUCT_TX_SHADOW_AND_REBIND_UNPINNED",
            (
                "readShadowedReceiver",
                "readReboundReceiver",
                "readRangeShadowReceiver",
                "readNestedVarShadow",
            ),
        )
        self.assert_fixture("STRUCT_TX_OWN_USE_CLEAN", 0)

    def test_helper_shadow_grouped_continuation_is_not_a_binding(self) -> None:
        self.assert_fixture("HELPER_GROUPED_CONTINUATION_CLEAN", 0)

    def test_switch_body_semicolon_cannot_reopen_header(self) -> None:
        result = self.assert_fixture(
            "SWITCH_BODY_SEMICOLON_REOPEN_UNPINNED",
            1,
            functions=(
                "SwitchBareBlock",
                "SwitchLabelBlock",
                "SwitchBareBlockNewline",
                "IfBareBlockAfter",
                "ForBareBlockAfter",
            ),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 6, report(result))
        self.assertIn("<func literal>", result.stderr)
        self.assert_fixture("SWITCH_BODY_SEMICOLON_STATEMENT_CLEAN", 0)

    def test_type_guard_nested_semicolons_are_not_header_breaks(self) -> None:
        result = self.assert_fixture(
            "TYPE_GUARD_NESTED_SEMICOLON_UNPINNED",
            1,
            functions=("ReadAfterTypeGuardStructSemicolon",),
            messages=(READ_MESSAGE,),
        )
        self.assertEqual(result.stderr.count(READ_MESSAGE), 1, report(result))
        self.assertNotIn("CleanTypeGuardStructSemicolon", result.stderr)
        self.assertNotIn("CleanTypeGuardInterfaceSemicolon", result.stderr)

    def test_struct_tx_rhs_and_header_shadow_controls_stay_clean(self) -> None:
        self.assert_fixture("STRUCT_TX_RHS_HEADER_SHADOW_CLEAN", 0)

    def test_struct_tx_non_tx_field_assign_stays_clean(self) -> None:
        self.assert_fixture("STRUCT_TX_NON_TX_FIELD_ASSIGN_CLEAN", 0)

    def test_struct_tx_decoy_and_rebind_are_reported(self) -> None:
        self._assert_struct_tx_reported(
            "STRUCT_TX_DECOY_AND_REBIND_UNPINNED",
            (
                "readDecoyOwnUse",
                "readFieldRebind",
                "readDerefRebind",
                "readHeaderShadowInside",
            ),
        )

    def test_many_nested_shadow_blocks_parse_within_timeout(self) -> None:
        blocks = "\n".join(
            "    { s := other; _ = s; s.tx.QueryContext(ctx, `SELECT 1`) }"
            for _ in range(1500)
        )
        source = go(
            GO_PACKAGE,
            SQL_IMPORTS,
            """
    type txStore struct{ tx *sql.Tx }
    type otherStore struct{ tx *sql.Tx }
    func (s *txStore) perfRead(ctx context.Context, other *otherStore) error {
""",
            blocks,
            """
        return nil
    }
""",
        )
        result = run_guard(source, timeout=5)
        self.assertEqual(result.returncode, 0, report(result))

    def test_parenthesized_wrapper_types_stay_clean(self) -> None:
        self.assert_fixture("PAREN_WRAPPER_TX_CLEAN", 0)

    def test_switch_guard_after_init_receiver_stays_clean(self) -> None:
        self.assert_fixture("SWITCH_GUARD_AFTER_INIT_RECEIVER_CLEAN", 0)

    def test_switch_case_local_shadow_scope(self) -> None:
        self.assert_fixture("SWITCH_CASE_LOCAL_SHADOW_CLEAN", 0)
        self._assert_struct_tx_reported(
            "SWITCH_CASE_LOCAL_SHADOW_UNPINNED",
            ("readCase1Local", "readCase2Local"),
        )

    def test_many_grouped_string_declarations_parse_within_timeout(self) -> None:
        specs = "\n".join(
            f'        s{index} = "value{index}"' for index in range(800)
        )
        source = go(
            GO_PACKAGE,
            """
    import "context"
""",
            f"""
    func ManyGroupedStrings(ctx context.Context) error {{
        var (
{specs}
        )
        _ = s0
        return nil
    }}
""",
        )
        result = run_guard(source, timeout=5)
        self.assertEqual(result.returncode, 0, report(result))
