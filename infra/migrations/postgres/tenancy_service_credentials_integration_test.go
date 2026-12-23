//go:build integration

package postgres

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"errors"
	"testing"

	"github.com/google/uuid"
)

// TestServiceCredentialLifecycle proves the per-org, purpose-bound AuthService
// credential store (000082): insert, idempotent rerun, rotation invalidates the
// previous digest, duplicate digests across orgs/purposes are refused without
// naming the other authority, and revoked rows are invisible to the lookup.
func TestServiceCredentialLifecycle(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-lifecycle")
	otherOrgID := f.seedEmptyOrg(ctx, "svc-cred-other")

	lifecycleHash := digestFor("lifecycle-credential-0123456789abcdef0123456789")
	issueHash := digestFor("issue-credential-0123456789abcdef0123456789abcd")
	rotatedHash := digestFor("rotated-credential-0123456789abcdef0123456789")

	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", lifecycleHash, "inserted")
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", lifecycleHash, "unchanged")

	row := findServiceCredential(f, ctx, lifecycleHash)
	if row.orgID != orgID || row.purpose != "auth_lifecycle" || row.orgStatus != "active" {
		t.Fatalf("lookup row = %+v", row)
	}
	if !bytes.Equal(row.tokenHash, lifecycleHash) {
		t.Fatal("lookup token hash mismatch")
	}

	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", rotatedHash, "rotated")
	if _, err := findServiceCredentialErr(f, ctx, lifecycleHash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("previous digest still resolves: %v", err)
	}
	row = findServiceCredential(f, ctx, rotatedHash)
	if row.orgID != orgID || row.purpose != "auth_lifecycle" {
		t.Fatalf("rotated row = %+v", row)
	}

	// Same digest in another org, and in another purpose of the same org, is
	// refused with the named outcome and cannot create a second row.
	assertUpsertCredential(f, ctx, otherOrgID, "auth_lifecycle", rotatedHash, "hash_conflict")
	assertUpsertCredential(f, ctx, orgID, "auth_issue", rotatedHash, "hash_conflict")
	if _, err := findServiceCredentialErr(f, ctx, rotatedHash); err != nil {
		t.Fatalf("hash_conflict changed the original row's resolution: %v", err)
	}
	if n := countServiceCredentialsFor(f, ctx, otherOrgID); n != 0 {
		t.Fatalf("hash_conflict wrote %d rows for the other org", n)
	}

	// A second purpose in the same org is independent and visible by digest.
	assertUpsertCredential(f, ctx, orgID, "auth_issue", issueHash, "inserted")
	if row := findServiceCredential(f, ctx, issueHash); row.purpose != "auth_issue" {
		t.Fatalf("issue row = %+v", row)
	}

	// Missing org and out-of-range parameters are refused.
	assertUpsertCredential(f, ctx, uuid.NewString(), "auth_lifecycle", lifecycleHash, "org_missing")
	if err := upsertServiceCredential(f, ctx, orgID, "other", lifecycleHash); err == nil {
		t.Fatal("unsupported purpose accepted")
	} else {
		f.requireSQLSTATE(err, sqlState{code: "22023"})
	}
	if err := upsertServiceCredential(f, ctx, orgID, "auth_lifecycle", []byte("short")); err == nil {
		t.Fatal("short digest accepted")
	} else {
		f.requireSQLSTATE(err, sqlState{code: "22023"})
	}
}

func TestServiceCredentialRevocationAndRevival(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-revoke")
	revokedHash := digestFor("revoked-credential-0123456789abcdef0123456789ab")
	replacementHash := digestFor("replacement-credential-0123456789abcdef0123456")

	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", revokedHash, "inserted")
	if err := f.withRole(ctx, role("ibex_service"), func(tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx, `
			UPDATE ibex_core.service_credentials
			   SET is_revoked = true, revoked_at = NOW()
			 WHERE org_id = $1::uuid AND purpose = 'auth_lifecycle'`, orgID)
		return err
	}); err != nil {
		t.Fatalf("revoke row: %v", err)
	}
	if _, err := findServiceCredentialErr(f, ctx, revokedHash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("revoked digest still resolves: %v", err)
	}
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", revokedHash, "revoked_refused")
	// A fresh digest replaces the revoked one and is active again.
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", replacementHash, "rotated")
	if row := findServiceCredential(f, ctx, replacementHash); row.orgID != orgID {
		t.Fatalf("replacement row = %+v", row)
	}
	if _, err := findServiceCredentialErr(f, ctx, revokedHash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("revoked digest resolves after replacement: %v", err)
	}
}

func TestServiceCredentialDeletedOrgIsInvisible(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-deleted")
	hash := digestFor("deleted-org-credential-0123456789abcdef012345678")
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", hash, "inserted")
	if _, err := f.db.ExecContext(ctx, `
		UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`, orgID); err != nil {
		t.Fatalf("soft delete org: %v", err)
	}
	if _, err := findServiceCredentialErr(f, ctx, hash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("deleted organization credential resolves: %v", err)
	}
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", hash, "org_missing")
}

func TestServiceCredentialTableHasNoCapabilityLoginGrant(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	for _, login := range []string{"ibex_app", "ibex_runtime", "ibex_auth", "ibex_bootstrap", "ibex_worker"} {
		var allowed bool
		if err := f.db.QueryRowContext(ctx,
			`SELECT has_table_privilege($1::name, 'ibex_core.service_credentials', 'SELECT')`,
			login).Scan(&allowed); err != nil {
			t.Fatalf("has_table_privilege %s: %v", login, err)
		}
		if allowed {
			t.Fatalf("%s has SELECT on service_credentials", login)
		}
	}
}

func digestFor(value string) []byte {
	sum := sha256.Sum256([]byte(value))
	return sum[:]
}

func upsertServiceCredential(f *tenancyFixture, ctx context.Context, orgID, purpose string, hash []byte) error {
	return f.withRole(ctx, role("ibex_bootstrap"), func(tx *sql.Tx) error {
		var outcome string
		var id sql.NullString
		return tx.QueryRowContext(ctx,
			`SELECT outcome, credential_id::text
			   FROM ibex_core.bootstrap_upsert_service_credential($1::uuid, $2, $3::bytea)`,
			orgID, purpose, hash).Scan(&outcome, &id)
	})
}

func assertUpsertCredential(
	f *tenancyFixture, ctx context.Context, orgID, purpose string, hash []byte, wantOutcome string,
) {
	f.t.Helper()
	if err := f.withRole(ctx, role("ibex_bootstrap"), func(tx *sql.Tx) error {
		var outcome string
		var id sql.NullString
		if err := tx.QueryRowContext(ctx,
			`SELECT outcome, credential_id::text
			   FROM ibex_core.bootstrap_upsert_service_credential($1::uuid, $2, $3::bytea)`,
			orgID, purpose, hash).Scan(&outcome, &id); err != nil {
			return err
		}
		if outcome != wantOutcome {
			f.t.Fatalf("outcome = %q, want %q", outcome, wantOutcome)
		}
		if (outcome == "inserted" || outcome == "unchanged" || outcome == "rotated") && !id.Valid {
			f.t.Fatalf("outcome %q returned no credential_id", outcome)
		}
		return nil
	}); err != nil {
		f.t.Fatalf("upsert %s/%s: %v", purpose, wantOutcome, err)
	}
}

type serviceCredentialLookup struct {
	orgID, orgStatus, purpose string
	tokenHash                 []byte
}

func findServiceCredential(f *tenancyFixture, ctx context.Context, hash []byte) serviceCredentialLookup {
	f.t.Helper()
	var row serviceCredentialLookup
	if err := f.withRole(ctx, role("ibex_auth"), func(tx *sql.Tx) error {
		return scanServiceCredential(tx.QueryRowContext(ctx,
			`SELECT org_id, org_status, purpose, token_hash
			   FROM ibex_core.auth_find_service_credential_by_hash($1::bytea)`, hash),
			&row)
	}); err != nil {
		f.t.Fatalf("find service credential: %v", err)
	}
	return row
}

func findServiceCredentialErr(f *tenancyFixture, ctx context.Context, hash []byte) (serviceCredentialLookup, error) {
	var row serviceCredentialLookup
	err := f.withRole(ctx, role("ibex_auth"), func(tx *sql.Tx) error {
		return scanServiceCredential(tx.QueryRowContext(ctx,
			`SELECT org_id, org_status, purpose, token_hash
			   FROM ibex_core.auth_find_service_credential_by_hash($1::bytea)`, hash),
			&row)
	})
	return row, err
}

func scanServiceCredential(row *sql.Row, out *serviceCredentialLookup) error {
	return row.Scan(&out.orgID, &out.orgStatus, &out.purpose, &out.tokenHash)
}

func countServiceCredentialsFor(f *tenancyFixture, ctx context.Context, orgID string) int {
	f.t.Helper()
	var count int
	if err := f.withRole(ctx, role("ibex_service"), func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx,
			`SELECT COUNT(*) FROM ibex_core.service_credentials WHERE org_id = $1::uuid`, orgID).
			Scan(&count)
	}); err != nil {
		f.t.Fatalf("count service credentials: %v", err)
	}
	return count
}

func TestServiceCredentialSuspendedOrgIsInvisible(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-suspended")
	hash := digestFor("suspended-org-credential-0123456789abcdef0123456")
	assertUpsertCredential(f, ctx, orgID, "auth_lifecycle", hash, "inserted")
	if _, err := f.db.ExecContext(ctx, `
		UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`, orgID); err != nil {
		t.Fatalf("suspend org: %v", err)
	}
	if _, err := findServiceCredentialErr(f, ctx, hash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("suspended organization credential resolves: %v", err)
	}
}

func TestServiceCredentialPurgeDeletesOnlyScopedOrg(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgA := f.seedEmptyOrg(ctx, "svc-cred-purge-a")
	orgB := f.seedEmptyOrg(ctx, "svc-cred-purge-b")
	hashA := digestFor("purge-a-credential-0123456789abcdef0123456789")
	hashB := digestFor("purge-b-credential-0123456789abcdef0123456789")
	assertUpsertCredential(f, ctx, orgA, "auth_lifecycle", hashA, "inserted")
	assertUpsertCredential(f, ctx, orgB, "auth_lifecycle", hashB, "inserted")
	var deleted int64
	if err := f.withRole(ctx, role("ibex_purge").withGUC(orgA), func(tx *sql.Tx) error {
		res, err := tx.ExecContext(ctx,
			`DELETE FROM ibex_core.service_credentials WHERE org_id = $1::uuid`, orgA)
		if err != nil {
			return err
		}
		deleted, err = res.RowsAffected()
		return err
	}); err != nil {
		t.Fatalf("purge delete: %v", err)
	}
	if deleted != 1 {
		t.Fatalf("purge deleted %d rows, want 1", deleted)
	}
	if n := countServiceCredentialsFor(f, ctx, orgA); n != 0 {
		t.Fatalf("org A credentials remaining = %d", n)
	}
	if n := countServiceCredentialsFor(f, ctx, orgB); n != 1 {
		t.Fatalf("org B credentials remaining = %d, want 1", n)
	}
}
