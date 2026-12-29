#!/usr/bin/env python3
"""S08 standalone SET GUC-value regression fixtures."""

from __future__ import annotations

from tenant_pin_testkit import GO_PACKAGE, SQL_IMPORTS, go

S08_SET_FIXTURES: dict[str, str] = {
    "GUC_STANDALONE_SET_VALUE_SHAPES_UNPINNED": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func WriteStandaloneSetBareErrorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = error`)
        return err
    }

    func WriteStandaloneSetLocalBareErrorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = error`)
        return err
    }

    func WriteStandaloneSetSessionBareErrorShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET SESSION app.current_org_id = error`)
        return err
    }

    func WriteStandaloneSetDefaultShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = DEFAULT`)
        return err
    }

    func WriteStandaloneSetNumberShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = 42`)
        return err
    }

    func WriteStandaloneSetSignedNumberShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = -1`)
        return err
    }

    func WriteStandaloneSetBindShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = $1`, "acme")
        return err
    }

    func WriteStandaloneSetQuotedBraceShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = 'a{}b'`)
        return err
    }

    func WriteStandaloneSetQuotedPercentShape(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = 'a%s'`)
        return err
    }
"""),

    "GUC_STANDALONE_SET_VALUE_PROSE_CLEAN": go(GO_PACKAGE, SQL_IMPORTS, r"""
    func SetStandaloneMultiWordProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = failed to execute`)
        return err
    }

    func SetStandaloneTrailingGarbageProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = error trailing`)
        return err
    }

    func SetStandaloneOperatorGarbageProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = error + 1`)
        return err
    }

    func SetStandaloneUnquotedBraceProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = {}`)
        return err
    }

    func SetStandaloneEstringProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = E'acme'`)
        return err
    }

    func SetStandaloneUstringProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET LOCAL app.current_org_id = U&'acme'`)
        return err
    }

    func SetStandaloneQuotedTrailingGarbageProse(ctx context.Context, db *sql.DB) error {
        _, err := db.ExecContext(ctx, `SET app.current_org_id = 'acme' failed`)
        return err
    }

    func SetStandalonePinnedErrorClean(ctx context.Context, tx *sql.Tx) error {
        if _, err := tx.ExecContext(ctx, `SET LOCAL ROLE ibex_app`); err != nil {
            return err
        }
        _, err := tx.ExecContext(ctx, `SET LOCAL app.current_org_id = error`)
        return err
    }
"""),
}
