#!/usr/bin/env python3
"""Tests for infra/scripts/check-tenant-pin.py.

S08: the guard used to be file-scoped. It only looked at a file that contained a
literal ``set_config('app.current_org_id'``, and once it looked, a single ``SET
LOCAL ROLE`` or ``pgtenant.PinOrg`` anywhere in the file exempted every other
line. A second function that read a tenant table with no pin therefore passed,
and a file whose only pin was ``pgtenant.PinOrg`` (no GUC literal) was never
scanned at all.

The review that followed found four ways the rewrite still over-claimed:

* ``with*Tx`` was treated as a pinning signal, but ``withReaderTx`` and a raw
  ``withTx`` do not pin; only an explicit, body-verified set does.
* an exported function could delegate to an exempt lowercase helper and escape.
* the allowlist skipped a whole file instead of one named function.
* ``SET LOCAL ROLE <anything>`` counted as a pin, but only ``ibex_app`` enforces
  RLS; ``ibex_service`` is a full bypass.

Each fixture writes a scratch git checkout and runs the real script against it,
because the script's only interface is ``git`` in the current directory.

The S08 review follow-up also pins the parser shapes that used to slip through:
an INSERT with a column list, a shared SQL/GUC const, an inline ``interface{}``
or ``struct{}`` result type, a declared function type, a package-level func
literal, ``*sql.TxOptions``, an allowlisted root's nested literal, and a raw
string import path.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess  # nosec B404 - fixed argv, no shell, no user input
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from tenant_pin_testkit import (
    FIXTURE,
    GO_PACKAGE,
    MIGRATIONS,
    REPO,
    SCRIPT,
    SQL_IMPORTS,
    TENANT_IMPORTS,
    go,
    report,
    run_guard,
    run_guard_with_missing,
    scratch_env,
)
from tenant_pin_regressions import PinRuleRegressionTests  # noqa: F401
from tenant_pin_guc_tests import TenantPinGucTests  # noqa: F401
from tenant_pin_guc_pin_tests import TenantPinGucPinTests  # noqa: F401
from tenant_pin_guc_tail_tests import TenantPinGucTailTests  # noqa: F401
from tenant_pin_guc_prefix_tests import TenantPinGucPrefixTests  # noqa: F401
from tenant_pin_guc_prefix_boundary_tests import (  # noqa: F401
    TenantPinGucPrefixBoundaryTests,
)
from tenant_pin_later_tests import TenantPinLaterTests  # noqa: F401
from tenant_pin_later_grammar_tests import TenantPinLaterGrammarTests  # noqa: F401
from tenant_pin_s08_later_tests import TenantPinS08LaterTests  # noqa: F401
from tenant_pin_s08_review_tests import TenantPinS08ReviewTests  # noqa: F401
from tenant_pin_s08_tail_tests import TenantPinS08TailTests  # noqa: F401
from tenant_pin_guc_statement_tests import TenantPinGucStatementTests  # noqa: F401
from tenant_pin_guc_runtime_tests import TenantPinGucRuntimeTests  # noqa: F401
from tenant_pin_guard_tests import TenantPinParserRegressionTests  # noqa: F401
from tenant_pin_limit_tests import TenantPinLimitTests  # noqa: F401
from tenant_pin_table_tests import TenantPinTableTests  # noqa: F401

IMPORT_PATH = "github.com/Rick1330/ibex-harness/packages/privacyaudit"
IMPORT_FORMS = (f'"{IMPORT_PATH}"', f"`{IMPORT_PATH}`")


def service_import_offenders(
    repo: Path, env: dict[str, str] | None = None
) -> list[str]:
    """Tracked Go files that import the package in either Go string form.

    Go accepts a raw (backtick) import path as well as an interpreted one, so a
    scan for the quoted literal alone can miss the very import it exists to
    catch. ``git grep`` returns 1 when there is no match, which is not an error.
    ``env`` isolates a scratch checkout from a caller's git environment; the
    real repository is scanned with the inherited environment.
    """
    offenders: set[str] = set()
    for literal in IMPORT_FORMS:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        result = subprocess.run(  # nosec B603 B607 - fixed argv (git + literal), no shell, no user input
            ["git", "grep", "-l", "-F", literal, "--", "*.go"],
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode not in (0, 1):
            raise RuntimeError(f"git grep failed: {result.stderr.strip()}")
        offenders.update(line for line in result.stdout.splitlines() if line)
    return sorted(offenders)


def load_guard():
    """Import the hyphenated script as a module so ALLOWED can be inspected."""
    spec = importlib.util.spec_from_file_location("check_tenant_pin", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# Fixture bodies, keyed by the rule they exercise. One module-level mapping keeps
# the test module cohesive: every test reads the same data member.
FIXTURES: dict[str, str] = {
# The requested shape: one function delegates to pgtenant.PinOrg, a sibling
# reads a tenant table with no role pin and no GUC. Under the old guard the file
# did not even reach the candidate filter (no set_config literal); once it did,
# PinOrg exempted the whole file.
    "PGTENANT_PIN_AND_UNPINNED_READ": go(GO_PACKAGE, TENANT_IMPORTS, """
    func pinOne(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        return pgtenant.PinOrg(ctx, tx, orgID)
    }

    func readOne(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT id FROM ibex_core.directives WHERE org_id = $1`, uuid.Nil)
        return err
    }
"""),

# The pure whole-file exemption: the file is a candidate (it writes the GUC)
# and it contains a role pin, so the old guard never inspected the second
# function.
    "DIRECT_PIN_AND_UNPINNED_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func pinOne(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }

    func readOne(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.directives LIMIT 1`)
        return err
    }
"""),

# Control: the only function pins both parts and reads nothing.
    "PIN_ONLY": go(GO_PACKAGE, SQL_IMPORTS, """
    func pinOnly(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""),

# Control: pgtenant.PinOrg and the tenant read are in the same function.
    "PIN_THEN_READ": go(GO_PACKAGE, TENANT_IMPORTS, """
    func pinnedRead(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SELECT id FROM ibex_core.directives LIMIT 1`)
        return err
    }
"""),

# Control that keeps the current rule honest: a GUC write with no pin is the
# defect the guard already catches, so the scratch harness is proven live.
    "GUC_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func unpinned(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""),

# The heuristic's positive control: unexported and fed a transaction by the
# caller, so the guard assumes the caller pinned it and stays quiet.
    "UNEXPORTED_TX_HELPER_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func readAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# The `settle` helper is in the body-verified pinning set, so a func literal
# passed to it is assumed to run after the pin and is exempt.
    "SETTLE_PINNED_LITERAL": go(GO_PACKAGE, TENANT_IMPORTS, """
    func readViaSettle(ctx context.Context, db *sql.DB, orgID uuid.UUID) error {
        return settle(ctx, db, orgID, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

# `settle` is trusted only as the callee of a func literal. A named function
# that happens to be called `settle` is still scanned, so its own unpinned read
# is a violation.
    "SETTLE_NAMED_FUNCTION_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func settle(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# A literal passed to a helper whose name merely resembles `settle` is not
# exempt: the match is the exact callee name.
    "SETTLE_LOOKALIKE_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func readViaSettleAsync(ctx context.Context, db *sql.DB) error {
        return settleAsync(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

# The struct-carrying-tx positive control: an unexported method on a same-file
# struct whose body actually uses the embedded transaction is exempt.
    "STRUCT_TX_FIELD_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    type txStore struct {
        tx *sql.Tx
    }

    func (s *txStore) readAgents(ctx context.Context) error {
        _, err := s.tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# The struct-carrying-tx negative control: carrying the *sql.Tx field is not
# enough. `readFresh` ignores it and opens a new, unpinned transaction, so it
# must be scanned and reported.
    "STRUCT_IGNORES_TX_READ_FRESH": go(GO_PACKAGE, SQL_IMPORTS, """
    type freshStore struct {
        tx *sql.Tx
        db *sql.DB
    }

    func (s *freshStore) readFresh(ctx context.Context) error {
        tx, err := s.db.BeginTx(ctx, nil)
        if err != nil {
            return err
        }
        defer func() { _ = tx.Rollback() }()
        _, err = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# The heuristic is narrow: exported code that merely happens to take a
# transaction is still an entry point someone can call with an unpinned tx.
    "EXPORTED_TX_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# A definer call is not a table read: the reference is followed by ``(``.
    "DEFINER_CALL_ONLY": go(GO_PACKAGE, SQL_IMPORTS, """
    func readToken(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM ibex_core.auth_find_token_by_prefix($1)`, "ibex_pat")
        return err
    }

    func joinToken(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM local JOIN ibex_core.auth_find_token_by_prefix($1) ON true`, "ibex_pat")
        return err
    }

    func commaToken(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx,
            `SELECT * FROM local, ibex_core.auth_find_token_by_prefix($1)`, "ibex_pat")
        return err
    }

    func deleteUsingToken(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `DELETE FROM local USING ibex_core.auth_find_token_by_prefix($1)`)
        return err
    }

    func mergeUsingToken(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx,
            `MERGE INTO local USING ibex_core.auth_find_token_by_prefix($1) s ON true WHEN MATCHED THEN DO NOTHING`)
        return err
    }
"""),

# withReaderTx does NOT pin (services/auth/internal/repository/tenant.go:44-50),
# so a tenant read inside a literal passed to it is still an unpinned read.
    "WITH_READER_TX_READS_AGENTS": go(GO_PACKAGE, SQL_IMPORTS, """
    func readViaReader(ctx context.Context, db *sql.DB) error {
        return withReaderTx(ctx, db, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

# withTenant DOES pin (role and GUC, in order) before invoking the literal, so
# the same read behind it is exempt.
    "WITH_TENANT_READS_AGENTS": go(GO_PACKAGE, SQL_IMPORTS, """
    func readViaTenant(ctx context.Context, db *sql.DB, orgID string) error {
        return withTenant(ctx, db, orgID, func(tx *sql.Tx) error {
            _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        })
    }
"""),

# Exported -> lowercase delegation: the exported entry point takes an unpinned
# transaction and hands it to a helper that reads. The helper must not inherit
# the unexported-helper exemption when the only caller does not pin.
    "EXPORTED_DELEGATES_TO_LOWERCASE": go(GO_PACKAGE, SQL_IMPORTS, """
    func GetAgents(ctx context.Context, tx *sql.Tx) error {
        return getAgents(ctx, tx)
    }

    func getAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Only ibex_app enforces RLS. ibex_service is a full bypass, so a SET LOCAL
# ROLE for it is not a tenant pin.
    "SERVICE_ROLE_PIN_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func readAsService(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_service`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Control for the role pin: ibex_app plus the GUC is a real pin.
    "APP_ROLE_PIN_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func readAsApp(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx, `SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# KNOWN LIMITATION: the guard is not order-sensitive. A pin written *after* the
# tenant read still passes, because any pin text in the function body satisfies
# the rule. This fixture asserts today's behaviour, not a guarantee.
#
# Exported, and its transaction is opened from a *sql.DB argument rather than
# received as a *sql.Tx parameter, so the unexported-*sql.Tx helper exemption
# cannot be the reason it passes: stray pin text is.
    "PIN_AFTER_READ": go(GO_PACKAGE, TENANT_IMPORTS, """
    func ReadAgentsThenPin(ctx context.Context, db *sql.DB, orgID uuid.UUID) error {
        if _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`); err != nil {
            return err
        }
        tx, err := db.BeginTx(ctx, nil)
        if err != nil {
            return err
        }
        defer func() { _ = tx.Rollback() }()
        return pgtenant.PinOrg(ctx, tx, orgID)
    }
"""),

# KNOWN LIMITATION: the guard is not path-sensitive. A pin on only one branch of
# a conditional still passes, even though the read runs unpinned when that
# branch is not taken. This fixture asserts today's behaviour, not a guarantee.
#
# Exported, and its transaction is opened from a *sql.DB argument rather than
# received as a *sql.Tx parameter, so the unexported-*sql.Tx helper exemption
# cannot be the reason it passes: the branch-local pin text is.
    "CONDITIONAL_PIN": go(GO_PACKAGE, TENANT_IMPORTS, """
    func MaybePinnedReadAgents(
        ctx context.Context, db *sql.DB, orgID uuid.UUID, pin bool,
    ) error {
        tx, err := db.BeginTx(ctx, nil)
        if err != nil {
            return err
        }
        defer func() { _ = tx.Rollback() }()
        if pin {
            if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
                return err
            }
        }
        _, err = tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),



# Finding 1: a column list follows the table name in an INSERT, so the name is
# not a function call. The table is still a tenant write.
    "INSERT_WITH_COLUMN_LIST_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func InsertAgent(ctx context.Context, db *sql.DB, id, orgID string) error {
        _, err := db.ExecContext(ctx,
            `INSERT INTO ibex_core.agents (id, org_id) VALUES ($1, $2)`, id, orgID)
        return err
    }
"""),

# Control for finding 1: the same INSERT behind a real pin passes.
    "INSERT_WITH_COLUMN_LIST_PINNED": go(GO_PACKAGE, TENANT_IMPORTS, """
    func InsertAgent(ctx context.Context, tx *sql.Tx, orgID uuid.UUID, id string) error {
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx,
            `INSERT INTO ibex_core.agents (id, org_id) VALUES ($1, $2)`, id, orgID)
        return err
    }
"""),

# Finding 2: the SQL lives in a package-level const, so the call argument is a
# bare identifier and the tenant read is invisible to a literal-only scan.
    "SHARED_SQL_CONST_READ_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const selectAgents = `SELECT id FROM ibex_core.agents`

    func ReadAllAgents(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, selectAgents)
        return err
    }
"""),

# Finding 3: the GUC write lives in a const too, so the same resolution has to
# keep the "GUC without a pin" rule alive.
    "SHARED_GUC_CONST_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    const setOrgSQL = "SELECT set_config('app.current_org_id', $1, true)"

    func SetOrgUnpinned(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx, setOrgSQL, orgID)
        return err
    }
"""),

# Finding 5: the result type is an inline interface, whose braces must not be
# mistaken for the function body.
    "INLINE_INTERFACE_RESULT_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func LoadAgents(ctx context.Context, db *sql.DB) interface{} {
        rows, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        if err != nil {
            return err
        }
        defer rows.Close()
        return rows
    }
"""),

# Finding 5, struct form: an inline struct result type has the same shape.
    "INLINE_STRUCT_RESULT_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, """
    func LoadAgentRows(ctx context.Context, db *sql.DB) struct{ Rows *sql.Rows } {
        rows, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        if err != nil {
            return struct{ Rows *sql.Rows }{}
        }
        return struct{ Rows *sql.Rows }{Rows: rows}
    }
"""),

# Finding 6: ``var hook func()`` declares a function type, not a literal. The
# if-block that follows must stay with the real function, not become a body.
    "DECLARED_FUNC_TYPE_UNPINNED_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadWithHook(ctx context.Context, db *sql.DB) error {
        var hook func()
        if true {
            _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
            return err
        }
        _ = hook
        return nil
    }
"""),

# Finding 7: a package-level func literal is executable code with no named
# declaration, so it must be scanned as a unit of its own.
    "PACKAGE_LITERAL_UNPINNED_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    var SetOrg = func(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 8: ``*sql.TxOptions`` starts with ``*sql.Tx`` but is not a
# transaction, so it must not trigger the unexported-helper exemption.
    "TX_OPTIONS_LOOKALIKE_UNPINNED_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func readAgentsWithOpts(ctx context.Context, db *sql.DB, opts *sql.TxOptions) error {
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Generic call: ``read[int](tx)`` has a type argument list before ``(``, so
# the caller edge must still be recorded or the unexported helper inherits the
# no-caller exemption.
    "GENERIC_CALLER_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAll(ctx context.Context, tx *sql.Tx) error {
        return read[int](ctx, tx)
    }

    func read[T any](ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Generic declaration: ``[T any]`` must not stop the body from being parsed.
# Exported, so no helper exemption can mask a parse failure.
    "GENERIC_DECL_UNPINNED_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAgents[T any](db *sql.DB) error {
        _, err := db.QueryContext(context.Background(), `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Conduit trust: a pass-through must not launder trust for a caller it already
# rejected. GetAgents -> forward -> readAgents, with no pin anywhere.
    "THREE_HOP_CONDUIT_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    func GetAgents(ctx context.Context, tx *sql.Tx) error {
        return forward(ctx, tx)
    }

    func forward(ctx context.Context, tx *sql.Tx) error {
        return readAgents(ctx, tx)
    }

    func readAgents(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Context-first SQL argument: the const is the second argument of
# QueryContext, and the first argument is itself a call, not a bare name.
    "CONTEXT_FIRST_CONST_READ": go(GO_PACKAGE, SQL_IMPORTS, """
    const listAgents = `SELECT id FROM ibex_core.agents`

    func ReadViaBackground(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(context.Background(), listAgents)
        return err
    }
"""),

# Shadowed const: the local ``shadowQuery`` shadows the package const of the
# same name, so the const's pin text must not be imported into the function.
    "SHADOWED_CONST_NOT_RESOLVED": go(GO_PACKAGE, SQL_IMPORTS, """
    const shadowQuery = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadShadowed(ctx context.Context, db *sql.DB) error {
        shadowQuery := `SELECT id FROM ibex_core.agents`
        _, err := db.QueryContext(ctx, shadowQuery)
        return err
    }
"""),

# Log prose: a log line that merely mentions the pin symbol is not a call. The
# unpinned read beside it must still be reported.
    "LOG_STRING_PIN_LOOKALIKE": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogsPinText(ctx context.Context, db *sql.DB) error {
        log.Printf("expected pgtenant.PinOrg here")
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Control: a real pgtenant.PinOrg call still pins, even with the same
# misleading log line in the body.
    "REAL_PIN_WITH_LOG_LINE": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"

        "github.com/Rick1330/ibex-harness/packages/pgtenant"
        "github.com/google/uuid"
    )
""", """
    func RealPin(ctx context.Context, tx *sql.Tx, orgID uuid.UUID) error {
        log.Printf("expected pgtenant.PinOrg here")
        if err := pgtenant.PinOrg(ctx, tx, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 1: one log line names *both* pin symbols, with a format placeholder
# and surrounding prose, so it is not a pin statement. The unpinned read beside
# it must still be reported.
    "PROSE_LOG_WITH_BOTH_PIN_TOKENS": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogsFullPinThenReads(ctx context.Context, db *sql.DB) error {
        log.Printf(
            "expected SET LOCAL ROLE ibex_app; set_config('app.current_org_id', $1, true) first",
        )
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 1, hardest shape: the log literal is *exactly* a combined pin
# statement but carries the ``$1`` bind placeholder, which marks it as a log or
# error format string rather than an executed pin statement.
    "EXACT_COMBINED_LOG_WITH_BIND": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogsExactCombinedPin(ctx context.Context, db *sql.DB) error {
        log.Printf("SET LOCAL ROLE ibex_app; set_config('app.current_org_id', $1, true)")
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Finding 2: the read through the package const runs *before* a local binding of
# the same name in a later block. A shadow may hide the const only from the
# point it is declared, so the earlier read must be resolved and reported.
    "READ_BEFORE_LATER_SHADOW": go(GO_PACKAGE, SQL_IMPORTS, """
    const agentsQuery = `SELECT id FROM ibex_core.agents`

    func ReadBeforeShadow(ctx context.Context, db *sql.DB) error {
        _, err := db.QueryContext(ctx, agentsQuery)
        if err != nil {
            return err
        }
        if true {
            agentsQuery := `SELECT 1`
            _ = agentsQuery
        }
        return nil
    }
"""),

# Finding 3a: a local ``const`` of the package const's name shadows it, so the
# package's pin statement must not be imported into this unpinned read.
    "LOCAL_CONST_SHADOWS_PACKAGE_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadWithLocalConst(ctx context.Context, tx *sql.Tx) error {
        const pinSQL = `SELECT id FROM ibex_core.agents`
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }
"""),

# Finding 3b: a grouped ``var (...)`` of the package const's name shadows it for
# the same reason; the grouped form must be recognised, not just ``var name``.
    "GROUPED_VAR_SHADOWS_PACKAGE_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    const pinSQL = `SET LOCAL ROLE ibex_app; SELECT set_config('app.current_org_id', $1, true)`

    func ReadWithGroupedVar(ctx context.Context, tx *sql.Tx) error {
        var (
            pinSQL = `SELECT id FROM ibex_core.agents`
        )
        _, err := tx.QueryContext(ctx, pinSQL)
        return err
    }
"""),

# Finding 4: a bare identifier reference (``f := forward``) is a call edge to
# the declared function, so ``forward`` has a caller and cannot be vacuously
# trusted. The unpinned read it holds must be reported.
    "BARE_IDENTIFIER_CALL_EDGE": go(GO_PACKAGE, SQL_IMPORTS, """
    func GetAgents(ctx context.Context, tx *sql.Tx) error {
        f := forward
        return f(ctx, tx)
    }

    func forward(ctx context.Context, tx *sql.Tx) error {
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Greptile finding: a leading SQL comment is inside the Go string literal, so
# the rule sees it. It does not stop the literal from being an executed GUC
# write, and an unpinned function that writes the org GUC must still be flagged.
    "COMMENTED_GUC_WRITE_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func setOrgCommented(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx,
            `/* tenant scope */ SELECT set_config('app.current_org_id', $1, true)`, orgID)
        return err
    }
"""),

# Greptile finding: SQL keywords are case-insensitive. A lowercase SELECT is
# still a GUC write, and the trailing column alias does not change that.
    "LOWERCASE_SELECT_GUC_WRITE_WITHOUT_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func setOrgLowercase(ctx context.Context, tx *sql.Tx, orgID string) error {
        _, err := tx.ExecContext(ctx,
            `select set_config('app.current_org_id', $1, true) AS org_id`, orgID)
        return err
    }
"""),

# Control: a commented role pin plus a commented GUC write is still a pin, so
# the tenant read behind them passes.
    "COMMENTED_ROLE_AND_GUC_PIN": go(GO_PACKAGE, SQL_IMPORTS, """
    func ReadAsCommentedApp(ctx context.Context, tx *sql.Tx, orgID string) error {
        if _, err := tx.ExecContext(ctx, `/* pin */ SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        if _, err := tx.ExecContext(ctx,
            `/* scope */ SELECT set_config('app.current_org_id', $1, true)`, orgID); err != nil {
            return err
        }
        _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),

# Control: prose that merely names the call is not a GUC write. The unpinned
# read beside it is still reported, and the failure must be the read, not a
# phantom GUC write.
    "LOG_LINE_NAMING_SET_CONFIG": go(GO_PACKAGE, """
    import (
        "context"
        "database/sql"
        "log"
    )
""", """
    func LogsSetConfigThenReads(ctx context.Context, db *sql.DB) error {
        log.Print("failed to run set_config('app.current_org_id', $1, true)")
        _, err := db.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
        return err
    }
"""),
}


class TenantPinGuardTests(unittest.TestCase):
    def test_pgtenant_pin_in_one_function_does_not_exempt_an_unpinned_read(self) -> None:
        result = run_guard(FIXTURES["PGTENANT_PIN_AND_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_direct_pin_in_one_function_does_not_exempt_an_unpinned_read(self) -> None:
        result = run_guard(FIXTURES["DIRECT_PIN_AND_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_a_file_whose_only_function_pins_correctly_passes(self) -> None:
        result = run_guard(FIXTURES["PIN_ONLY"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_pin_and_read_in_the_same_function_pass(self) -> None:
        result = run_guard(FIXTURES["PIN_THEN_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_guc_write_without_any_pin_is_still_flagged(self) -> None:
        result = run_guard(FIXTURES["GUC_WITHOUT_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_an_unexported_helper_taking_a_tx_is_exempt(self) -> None:
        result = run_guard(FIXTURES["UNEXPORTED_TX_HELPER_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_literal_passed_to_settle_is_exempt(self) -> None:
        result = run_guard(FIXTURES["SETTLE_PINNED_LITERAL"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_settle_name_does_not_exempt_an_unpinned_named_function(self) -> None:
        result = run_guard(FIXTURES["SETTLE_NAMED_FUNCTION_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("settle", result.stderr)

    def test_a_literal_passed_to_a_settle_lookalike_is_not_exempt(self) -> None:
        result = run_guard(FIXTURES["SETTLE_LOOKALIKE_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("<func literal>", result.stderr)

    def test_a_struct_method_that_uses_its_tx_is_exempt(self) -> None:
        result = run_guard(FIXTURES["STRUCT_TX_FIELD_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_struct_method_that_ignores_its_tx_and_opens_a_fresh_one_is_flagged(self) -> None:
        result = run_guard(FIXTURES["STRUCT_IGNORES_TX_READ_FRESH"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("readFresh", result.stderr)

    def test_an_exported_function_taking_a_tx_is_not_exempt(self) -> None:
        result = run_guard(FIXTURES["EXPORTED_TX_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_a_definer_call_is_not_a_table_read(self) -> None:
        result = run_guard(FIXTURES["DEFINER_CALL_ONLY"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_literal_passed_to_with_reader_tx_is_not_exempt(self) -> None:
        result = run_guard(FIXTURES["WITH_READER_TX_READS_AGENTS"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_a_literal_passed_to_with_tenant_is_exempt(self) -> None:
        result = run_guard(FIXTURES["WITH_TENANT_READS_AGENTS"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_exported_delegation_to_a_lowercase_helper_is_not_exempt(self) -> None:
        result = run_guard(FIXTURES["EXPORTED_DELEGATES_TO_LOWERCASE"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("getAgents", result.stderr)

    def test_only_ibex_app_counts_as_a_role_pin(self) -> None:
        result = run_guard(FIXTURES["SERVICE_ROLE_PIN_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_ibex_app_with_the_guc_is_a_real_pin(self) -> None:
        result = run_guard(FIXTURES["APP_ROLE_PIN_READ"])
        self.assertEqual(result.returncode, 0, report(result))



    def test_an_insert_with_a_column_list_is_a_tenant_write(self) -> None:
        result = run_guard(FIXTURES["INSERT_WITH_COLUMN_LIST_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)
        self.assertIn("reads or writes ibex_core.agents", result.stderr)

    def test_an_insert_with_a_column_list_behind_a_pin_passes(self) -> None:
        result = run_guard(FIXTURES["INSERT_WITH_COLUMN_LIST_PINNED"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_shared_sql_const_is_scanned(self) -> None:
        result = run_guard(FIXTURES["SHARED_SQL_CONST_READ_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadAllAgents", result.stderr)

    def test_a_shared_guc_const_is_still_a_guc_write(self) -> None:
        result = run_guard(FIXTURES["SHARED_GUC_CONST_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("SetOrgUnpinned", result.stderr)

    def test_a_commented_guc_write_without_a_role_pin_is_flagged(self) -> None:
        result = run_guard(FIXTURES["COMMENTED_GUC_WRITE_WITHOUT_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("writes app.current_org_id", result.stderr)

    def test_a_lowercase_select_guc_write_without_a_role_pin_is_flagged(self) -> None:
        result = run_guard(FIXTURES["LOWERCASE_SELECT_GUC_WRITE_WITHOUT_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("writes app.current_org_id", result.stderr)

    def test_a_commented_role_and_guc_pair_still_pins(self) -> None:
        result = run_guard(FIXTURES["COMMENTED_ROLE_AND_GUC_PIN"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_log_line_mentioning_set_config_is_still_not_a_guc_write(self) -> None:
        result = run_guard(FIXTURES["LOG_LINE_NAMING_SET_CONFIG"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)
        self.assertNotIn("writes app.current_org_id", result.stderr)

    def test_an_inline_interface_result_does_not_hide_the_body(self) -> None:
        result = run_guard(FIXTURES["INLINE_INTERFACE_RESULT_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("LoadAgents", result.stderr)

    def test_an_inline_struct_result_does_not_hide_the_body(self) -> None:
        result = run_guard(FIXTURES["INLINE_STRUCT_RESULT_UNPINNED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("LoadAgentRows", result.stderr)

    def test_a_declared_func_type_does_not_swallow_the_following_block(self) -> None:
        result = run_guard(FIXTURES["DECLARED_FUNC_TYPE_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithHook", result.stderr)
        self.assertNotIn("<func literal>", result.stderr)

    def test_a_package_level_func_literal_is_scanned(self) -> None:
        result = run_guard(FIXTURES["PACKAGE_LITERAL_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn(FIXTURE, result.stderr)

    def test_sql_tx_options_is_not_a_sql_tx_helper(self) -> None:
        result = run_guard(FIXTURES["TX_OPTIONS_LOOKALIKE_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("readAgentsWithOpts", result.stderr)

    def test_a_generic_call_is_a_caller_edge(self) -> None:
        result = run_guard(FIXTURES["GENERIC_CALLER_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("read", result.stderr)

    def test_a_generic_declaration_body_is_parsed(self) -> None:
        result = run_guard(FIXTURES["GENERIC_DECL_UNPINNED_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadAgents", result.stderr)

    def test_a_rejected_conduit_cannot_launder_trust(self) -> None:
        result = run_guard(FIXTURES["THREE_HOP_CONDUIT_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("readAgents", result.stderr)

    def test_a_context_first_const_call_is_resolved(self) -> None:
        result = run_guard(FIXTURES["CONTEXT_FIRST_CONST_READ"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadViaBackground", result.stderr)

    def test_a_shadowed_const_is_not_resolved(self) -> None:
        result = run_guard(FIXTURES["SHADOWED_CONST_NOT_RESOLVED"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadShadowed", result.stderr)
        self.assertIn("reads or writes ibex_core.agents", result.stderr)

    def test_pin_text_in_a_log_string_is_not_a_pin(self) -> None:
        result = run_guard(FIXTURES["LOG_STRING_PIN_LOOKALIKE"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("LogsPinText", result.stderr)

    def test_a_real_pin_call_still_passes_beside_a_log_line(self) -> None:
        result = run_guard(FIXTURES["REAL_PIN_WITH_LOG_LINE"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_a_log_line_naming_both_pin_tokens_is_not_a_pin_statement(self) -> None:
        result = run_guard(FIXTURES["PROSE_LOG_WITH_BOTH_PIN_TOKENS"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("LogsFullPinThenReads", result.stderr)

    def test_an_exact_combined_statement_with_a_bind_placeholder_is_prose(self) -> None:
        result = run_guard(FIXTURES["EXACT_COMBINED_LOG_WITH_BIND"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("LogsExactCombinedPin", result.stderr)

    def test_a_read_through_a_const_before_a_later_shadow_is_reported(self) -> None:
        result = run_guard(FIXTURES["READ_BEFORE_LATER_SHADOW"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadBeforeShadow", result.stderr)
        self.assertIn("reads or writes ibex_core.agents", result.stderr)

    def test_a_local_const_shadowing_a_package_const_hides_its_pin(self) -> None:
        result = run_guard(FIXTURES["LOCAL_CONST_SHADOWS_PACKAGE_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithLocalConst", result.stderr)

    def test_a_grouped_var_shadowing_a_package_const_hides_its_pin(self) -> None:
        result = run_guard(FIXTURES["GROUPED_VAR_SHADOWS_PACKAGE_PIN"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("ReadWithGroupedVar", result.stderr)

    def test_a_bare_identifier_reference_is_a_call_edge(self) -> None:
        result = run_guard(FIXTURES["BARE_IDENTIFIER_CALL_EDGE"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertIn("forward", result.stderr)


class MatchPairTests(unittest.TestCase):
    """``_match_pair`` returns the index of the closing character itself."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()

    def test_empty_braces(self) -> None:
        self.assertEqual(self.guard._match_pair("{}", 0, "{", "}"), 1)

    def test_single_character_parens(self) -> None:
        self.assertEqual(self.guard._match_pair("(a)", 0, "(", ")"), 2)

    def test_nested_braces(self) -> None:
        self.assertEqual(self.guard._match_pair("{a{b}}", 0, "{", "}"), 5)

    def test_unbalanced_returns_minus_one(self) -> None:
        self.assertEqual(self.guard._match_pair("{", 0, "{", "}"), -1)


class DeletedTrackedFileTests(unittest.TestCase):
    """A tracked path with no working-tree file fails closed, never silently."""

    def test_a_deleted_tracked_go_file_fails_closed(self) -> None:
        result = run_guard_with_missing(FIXTURES["PIN_ONLY"])
        self.assertEqual(result.returncode, 1, report(result))
        self.assertNotIn("Traceback", result.stderr, report(result))
        self.assertIn("gone.go", result.stderr, report(result))
        self.assertIn("fail", result.stderr.lower(), report(result))


class KnownLimitTests(unittest.TestCase):
    """Assert the guard's *current* behaviour at its known blind spots.

    These are limitations, not guarantees: each one documents a shape the guard
    does not catch, so a green run is not misread as proof. They are ordinary
    passing assertions (no xfail) because the point is to notice if the
    behaviour ever changes, not to ask for a fix.
    """

    def test_pin_after_read_still_passes(self) -> None:
        result = run_guard(FIXTURES["PIN_AFTER_READ"])
        self.assertEqual(result.returncode, 0, report(result))

    def test_pin_on_one_branch_still_passes(self) -> None:
        result = run_guard(FIXTURES["CONDITIONAL_PIN"])
        self.assertEqual(result.returncode, 0, report(result))


class AllowlistSemanticsTests(unittest.TestCase):
    """An allowlist entry exempts one function, not the whole file."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()

    def test_an_allowlisted_function_does_not_hide_a_sibling(self) -> None:
        body = textwrap.dedent(
            """
            package fixture

            import (
                "context"
                "database/sql"
            )

            func AllowedRead(ctx context.Context, tx *sql.Tx) error {
                _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return err
            }

            func OtherRead(ctx context.Context, tx *sql.Tx) error {
                _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                return err
            }
            """
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.go"
            path.write_text(body, encoding="utf-8")
            original = self.guard.ALLOWED
            self.guard.ALLOWED = (
                self.guard.AllowlistEntry(
                    file=str(path),
                    function="AllowedRead",
                    reason="test: ibex_core.agents owner-DSN CLI path",
                    date="2026-12-06",
                ),
            )
            try:
                violations = self.guard.tenant_pin_violations(str(path))
            finally:
                self.guard.ALLOWED = original
        joined = "\n".join(violations)
        self.assertIn("OtherRead", joined, "a sibling function must still be scanned")
        self.assertNotIn("AllowedRead", joined, "the named function is exempt")


    def test_an_allowlisted_root_still_scans_its_nested_literal(self) -> None:
        body = textwrap.dedent(
            """
            package fixture

            import (
                "context"
                "database/sql"
            )

            func AllowedRoot(ctx context.Context, db *sql.DB) error {
                read := func(tx *sql.Tx) error {
                    _, err := tx.QueryContext(ctx, `SELECT id FROM ibex_core.agents`)
                    return err
                }
                return read(nil)
            }
            """
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.go"
            path.write_text(body, encoding="utf-8")
            original = self.guard.ALLOWED
            self.guard.ALLOWED = (
                self.guard.AllowlistEntry(
                    file=str(path),
                    function="AllowedRoot",
                    reason="test: ibex_core.agents owner-DSN CLI path",
                    date="2026-12-06",
                ),
            )
            try:
                violations = self.guard.tenant_pin_violations(str(path))
            finally:
                self.guard.ALLOWED = original
        joined = "\n".join(violations)
        self.assertIn(
            "<func literal>",
            joined,
            "an allowlisted root skips only its own violations; its nested func "
            "literal is still scanned",
        )


class PrivacyAuditImportGuardTests(unittest.TestCase):
    """The privacyaudit allowlist is justified by no service importing the package.

    Every ``packages/privacyaudit`` entry in ALLOWED rests on that package being
    an owner-DSN CLI path with no service caller. If a non-``cmd``, non-test file
    imports it, that justification is stale, so this test fails and forces a
    re-review rather than letting the exemption silently cover service code.
    """

    def test_no_service_imports_privacyaudit(self) -> None:
        offenders = [
            path
            for path in service_import_offenders(REPO)
            if not path.endswith("_test.go")
            and not path.startswith("infra/scripts/cmd/")
            and not path.startswith("packages/privacyaudit/")
        ]
        self.assertEqual(offenders, [], "")

    def test_a_raw_string_import_is_detected(self) -> None:
        """Go accepts a backtick import path; the detector must scan for it."""
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
            init = subprocess.run(  # nosec B603 B607 - fixed argv (git + repo path), no shell, no user input
                ["git", "init", "-q"],
                cwd=repo,
                env=scratch_env(repo),
                capture_output=True,
                text=True,
                check=False,
            )
            if init.returncode != 0:
                raise RuntimeError(f"git init failed: {init.stderr.strip()}")
            (repo / "service.go").write_text(
                "package service\n\nimport `" + IMPORT_PATH + "`\n",
                encoding="utf-8",
            )
            # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
            staged = subprocess.run(  # nosec B603 B607 - fixed argv (git + path), no shell, no user input
                ["git", "add", "--", "service.go"],
                cwd=repo,
                env=scratch_env(repo),
                capture_output=True,
                text=True,
                check=False,
            )
            if staged.returncode != 0:
                raise RuntimeError(f"git add failed: {staged.stderr.strip()}")
            self.assertIn(
                "service.go", service_import_offenders(repo, env=scratch_env(repo))
            )


class AllowlistAntiRotTests(unittest.TestCase):
    """Keep ALLOWED small, justified, and tied to the migrations it cites."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = load_guard()
        cls.allowed = cls.guard.ALLOWED

    def _function_names(self, path: str) -> set[str]:
        source = (REPO / path).read_text(encoding="utf-8", errors="replace")
        masked, _ = self.guard.lex(source)
        return {unit.name for unit in self.guard._declarations(masked) if unit.name}

    def test_allowlist_is_at_most_three_complete_entries(self) -> None:
        self.assertLessEqual(len(self.allowed), 3, "ALLOWED is growing; justify it")
        for entry in self.allowed:
            self.assertTrue(entry.file.endswith(".go"), f"{entry.file}: must be a Go file")
            self.assertIn("/", entry.file, f"{entry.file}: must be a repository path")
            self.assertTrue((REPO / entry.file).is_file(), f"missing allowlisted file: {entry.file}")
            self.assertTrue(entry.function, "every entry must name a function")
            self.assertTrue(entry.reason.strip(), "every entry must carry a reason")
            self.assertRegex(entry.date, r"^\d{4}-\d{2}-\d{2}$")

    def test_every_named_function_exists_in_its_file(self) -> None:
        for entry in self.allowed:
            names = self._function_names(entry.file)
            self.assertIn(
                entry.function,
                names,
                f"{entry.file}: allowlisted function {entry.function!r} does not exist",
            )

    def test_every_reason_names_an_ident_that_exists_in_migrations(self) -> None:
        corpus = "\n".join(
            migration.read_text(encoding="utf-8", errors="replace")
            for migration in MIGRATIONS.rglob("*")
            if migration.is_file()
        )
        migration_idents = set(
            re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", corpus)
        )
        self.assertTrue(migration_idents, "no ibex_core identifiers found in migrations")
        for entry in self.allowed:
            named = set(
                re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", entry.reason)
            )
            self.assertTrue(
                named, f"{entry.file}: reason must name the ibex_core identifier it relies on"
            )
            missing = sorted(named - migration_idents)
            self.assertEqual(missing, [], "")

    def test_each_ident_is_a_definer_function_or_the_file_is_owner_dsn_cli(self) -> None:
        corpus = "\n".join(
            migration.read_text(encoding="utf-8", errors="replace")
            for migration in MIGRATIONS.rglob("*")
            if migration.is_file()
        )
        definer_idents = self._definer_idents(corpus)
        for entry in self.allowed:
            named = set(re.findall(r"ibex_core\.([A-Za-z_][A-Za-z0-9_]*)", entry.reason))
            for ident in named:
                self.assertTrue(
                    ident in definer_idents or self._owner_dsn_cli(entry.file),
                    f"{entry.file}: {ident} is neither a SECURITY DEFINER function nor "
                    "the file an owner-DSN CLI path",
                )

    def _definer_idents(self, corpus: str) -> set[str]:
        idents: set[str] = set()
        pattern = re.compile(
            r"CREATE\s+(?:OR\s+REPLACE\s+)?FUNCTION\s+ibex_core\.([A-Za-z_]\w*)",
            re.IGNORECASE,
        )
        for match in pattern.finditer(corpus):
            rest = corpus[match.start():]
            following = re.search(r"\n\s*CREATE\s+", rest, re.IGNORECASE)
            window = rest[: following.start()] if following else rest
            if re.search(r"\bSECURITY\s+DEFINER\b", window, re.IGNORECASE):
                idents.add(match.group(1))
        return idents

    def _owner_dsn_cli(self, file: str) -> bool:
        """True when a ``main`` package under infra/scripts/cmd imports the file's package."""
        package_dir = Path(file).parent.as_posix()
        marker = f"/{package_dir}\""
        cmd_dir = REPO / "infra" / "scripts" / "cmd"
        if not cmd_dir.is_dir():
            return False
        for candidate in cmd_dir.rglob("*.go"):
            text = candidate.read_text(encoding="utf-8", errors="replace")
            if "package main" in text and marker in text:
                return True
        return False

    def test_no_entry_duplicates_another(self) -> None:
        pairs = [(entry.file, entry.function) for entry in self.allowed]
        self.assertEqual(len(pairs), len(set(pairs)), "")

    def test_allowlist_targets_files_and_functions_not_tx_receivers(self) -> None:
        for entry in self.allowed:
            self.assertNotIn(":", entry.file, f"{entry.file}: keys must be files, not file:function")
            self.assertNotRegex(entry.function, r"^with\w*Tx$", "with*Tx helpers are never allowlisted")

    def test_the_real_repository_is_clean(self) -> None:
        # nosemgrep: python.lang.security.audit.dangerous-subprocess-use-audit.dangerous-subprocess-use-audit
        result = subprocess.run(  # nosec B603 B607 - fixed argv (git/python + repo path), no shell, no user input
            [sys.executable, str(SCRIPT)],
            cwd=REPO,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, report(result))
        self.assertLessEqual(len(self.allowed), 3)


if __name__ == "__main__":
    unittest.main()
