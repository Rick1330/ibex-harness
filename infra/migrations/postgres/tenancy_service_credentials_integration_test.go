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

// credentialUpsert identifies one bootstrap upsert of a per-org,
// purpose-bound AuthService credential digest.
type credentialUpsert struct {
	orgID   string
	purpose string
	hash    []byte
}

type credentialUpsertResult struct {
	outcome string
	hasID   bool
}

func (in credentialUpsert) upsert(
	f *tenancyFixture, ctx context.Context,
) (credentialUpsertResult, error) {
	var result credentialUpsertResult
	var id sql.NullString
	err := f.withRole(ctx, role("ibex_bootstrap"), func(tx *sql.Tx) error {
		if err := tx.QueryRowContext(ctx,
			`SELECT outcome, credential_id::text
			   FROM ibex_core.bootstrap_upsert_service_credential($1::uuid, $2, $3::bytea)`,
			in.orgID, in.purpose, in.hash).Scan(&result.outcome, &id); err != nil {
			return err
		}
		result.hasID = id.Valid
		return nil
	})
	return result, err
}

func credentialOutcomeHasID(outcome string) bool {
	switch outcome {
	case "inserted", "unchanged", "rotated":
		return true
	default:
		return false
	}
}

// assertUpsertCredential asserts one bootstrap upsert outcome and that an
// outcome which wrote or found a row returned its credential_id.
func assertUpsertCredential(
	f *tenancyFixture,
	ctx context.Context,
	in credentialUpsert,
	wantOutcome string,
) {
	f.t.Helper()
	result, err := in.upsert(f, ctx)
	if err != nil {
		f.t.Fatalf("upsert %s/%s: %v", in.purpose, wantOutcome, err)
	}
	if result.outcome != wantOutcome {
		f.t.Fatalf("outcome = %q, want %q", result.outcome, wantOutcome)
	}
	if credentialOutcomeHasID(result.outcome) && !result.hasID {
		f.t.Fatalf("outcome %q returned no credential_id", result.outcome)
	}
}

type serviceCredentialLookup struct {
	orgID, orgStatus, purpose string
	tokenHash                 []byte
}

func findServiceCredentialErr(
	f *tenancyFixture, ctx context.Context, hash []byte,
) (serviceCredentialLookup, error) {
	var row serviceCredentialLookup
	err := f.withRole(ctx, role("ibex_auth"), func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx,
			`SELECT org_id, org_status, purpose, token_hash
			   FROM ibex_core.auth_find_service_credential_by_hash($1::bytea)`, hash).
			Scan(&row.orgID, &row.orgStatus, &row.purpose, &row.tokenHash)
	})
	return row, err
}

func mustFindServiceCredential(
	f *tenancyFixture, ctx context.Context, hash []byte,
) serviceCredentialLookup {
	f.t.Helper()
	row, err := findServiceCredentialErr(f, ctx, hash)
	if err != nil {
		f.t.Fatalf("find service credential: %v", err)
	}
	return row
}

func digestFor(value string) []byte {
	sum := sha256.Sum256([]byte(value))
	return sum[:]
}

// TestServiceCredentialLifecycle proves the per-org, purpose-bound AuthService
// credential store (000082): insert, idempotent rerun, rotation invalidating
// the previous digest, and the active row shape seen by the auth lookup.
func TestServiceCredentialLifecycle(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-lifecycle")
	lifecycleHash := digestFor("lifecycle-credential-0123456789abcdef0123456789")
	rotatedHash := digestFor("rotated-credential-0123456789abcdef0123456789")
	in := credentialUpsert{orgID: orgID, purpose: "auth_lifecycle", hash: lifecycleHash}

	assertUpsertCredential(f, ctx, in, "inserted")
	assertUpsertCredential(f, ctx, in, "unchanged")

	row := mustFindServiceCredential(f, ctx, lifecycleHash)
	assertCredentialRowOrg(t, row, orgID, "auth_lifecycle")
	if !bytes.Equal(row.tokenHash, lifecycleHash) {
		t.Fatal("lookup token hash mismatch")
	}

	in.hash = rotatedHash
	assertUpsertCredential(f, ctx, in, "rotated")
	if _, err := findServiceCredentialErr(f, ctx, lifecycleHash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("previous digest still resolves: %v", err)
	}
	row = mustFindServiceCredential(f, ctx, rotatedHash)
	assertCredentialRowOrg(t, row, orgID, "auth_lifecycle")
}

func assertCredentialRowOrg(
	t *testing.T, row serviceCredentialLookup, orgID, purpose string,
) {
	t.Helper()
	if row.orgID != orgID {
		t.Fatalf("lookup org_id = %s, want %s", row.orgID, orgID)
	}
	if row.purpose != purpose {
		t.Fatalf("lookup purpose = %s, want %s", row.purpose, purpose)
	}
	if row.orgStatus != "active" {
		t.Fatalf("lookup org_status = %s, want active", row.orgStatus)
	}
}

// TestServiceCredentialDigestConflicts proves one digest cannot be minted for
// two organizations or two purposes, and a refused write leaves the original
// row untouched.
func TestServiceCredentialDigestConflicts(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-conflict-a")
	otherOrgID := f.seedEmptyOrg(ctx, "svc-cred-conflict-b")
	lifecycleHash := digestFor("lifecycle-credential-0123456789abcdef0123456789")
	issueHash := digestFor("issue-credential-0123456789abcdef0123456789abcd")
	assertUpsertCredential(f, ctx,
		credentialUpsert{orgID: orgID, purpose: "auth_lifecycle", hash: lifecycleHash},
		"inserted")

	assertUpsertCredential(f, ctx,
		credentialUpsert{orgID: otherOrgID, purpose: "auth_lifecycle", hash: lifecycleHash},
		"hash_conflict")
	assertUpsertCredential(f, ctx,
		credentialUpsert{orgID: orgID, purpose: "auth_issue", hash: lifecycleHash},
		"hash_conflict")
	if n := countRowsFor(f, ctx, false, otherOrgID); n != 0 {
		t.Fatalf("hash_conflict wrote %d rows for the other org", n)
	}
	if row := mustFindServiceCredential(f, ctx, lifecycleHash); row.orgID != orgID {
		t.Fatalf("hash_conflict changed the original row: %+v", row)
	}

	assertUpsertCredential(f, ctx,
		credentialUpsert{orgID: orgID, purpose: "auth_issue", hash: issueHash}, "inserted")
	if row := mustFindServiceCredential(f, ctx, issueHash); row.purpose != "auth_issue" {
		t.Fatalf("issue row = %+v", row)
	}
}

// TestServiceCredentialInputValidation proves a missing organization and
// out-of-range purpose/digest arguments are refused.
func TestServiceCredentialInputValidation(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-validation")
	hash := digestFor("validation-credential-0123456789abcdef0123456")

	assertUpsertCredential(f, ctx,
		credentialUpsert{orgID: uuid.NewString(), purpose: "auth_lifecycle", hash: hash},
		"org_missing")

	_, err := credentialUpsert{orgID: orgID, purpose: "other", hash: hash}.upsert(f, ctx)
	f.requireSQLSTATE(err, sqlState{code: "22023"})
	_, err = credentialUpsert{
		orgID: orgID, purpose: "auth_lifecycle", hash: []byte("short"),
	}.upsert(f, ctx)
	f.requireSQLSTATE(err, sqlState{code: "22023"})
}

func TestServiceCredentialRevocationAndRevival(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgID := f.seedEmptyOrg(ctx, "svc-cred-revoke")
	revokedHash := digestFor("revoked-credential-0123456789abcdef0123456789ab")
	replacementHash := digestFor("replacement-credential-0123456789abcdef0123456")

	in := credentialUpsert{orgID: orgID, purpose: "auth_lifecycle", hash: revokedHash}
	assertUpsertCredential(f, ctx, in, "inserted")
	revokeServiceCredential(f, ctx, orgID)
	if _, err := findServiceCredentialErr(f, ctx, revokedHash); !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("revoked digest still resolves: %v", err)
	}
	assertUpsertCredential(f, ctx, in, "revoked_refused")
	// A fresh digest replaces the revoked one and is active again.
	in.hash = replacementHash
	assertUpsertCredential(f, ctx, in, "rotated")
	if row := mustFindServiceCredential(f, ctx, replacementHash); row.orgID != orgID {
		t.Fatalf("replacement row = %+v", row)
	}
	assertRevokedDigestStaysRefused(f, ctx, credentialUpsert{
		orgID: orgID, purpose: "auth_lifecycle", hash: revokedHash,
	})
}

// assertRevokedDigestStaysRefused proves the revocation history outlives the
// live row: after a rotation, the old digest is still refused and unresolved.
func assertRevokedDigestStaysRefused(
	f *tenancyFixture, ctx context.Context, in credentialUpsert,
) {
	f.t.Helper()
	assertUpsertCredential(f, ctx, in, "revoked_refused")
	if _, err := findServiceCredentialErr(f, ctx, in.hash); !errors.Is(err, sql.ErrNoRows) {
		f.t.Fatalf("permanently revoked digest resolves: %v", err)
	}
}

func revokeServiceCredential(f *tenancyFixture, ctx context.Context, orgID string) {
	f.t.Helper()
	if err := f.withRole(ctx, role("ibex_service"), func(tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx, `
			UPDATE ibex_core.service_credentials
			   SET is_revoked = true, revoked_at = NOW()
			 WHERE org_id = $1::uuid AND purpose = 'auth_lifecycle'`, orgID)
		return err
	}); err != nil {
		f.t.Fatalf("revoke row: %v", err)
	}
}

func TestServiceCredentialInactiveOrgIsInvisible(t *testing.T) {
	cases := []struct {
		name       string
		slug       string
		credential string
		updateSQL  string
		wantUpsert string
	}{
		{
			name:       "deleted org",
			slug:       "svc-cred-deleted",
			credential: "deleted-org-credential-0123456789abcdef012345678",
			updateSQL:  `UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`,
			wantUpsert: "org_missing",
		},
		{
			name:       "suspended org",
			slug:       "svc-cred-suspended",
			credential: "suspended-org-credential-0123456789abcdef0123456",
			updateSQL:  `UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`,
			wantUpsert: "unchanged",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			f := newTenancyFixture(t)
			ctx := t.Context()
			orgID := f.seedEmptyOrg(ctx, tc.slug)
			in := credentialUpsert{
				orgID: orgID, purpose: "auth_lifecycle", hash: digestFor(tc.credential),
			}
			assertUpsertCredential(f, ctx, in, "inserted")
			if _, err := f.db.ExecContext(ctx, tc.updateSQL, orgID); err != nil {
				t.Fatalf("update organization: %v", err)
			}
			if _, err := findServiceCredentialErr(f, ctx, in.hash); !errors.Is(err, sql.ErrNoRows) {
				t.Fatalf("%s credential resolves: %v", tc.name, err)
			}
			assertUpsertCredential(f, ctx, in, tc.wantUpsert)
		})
	}
}

func TestServiceCredentialTableHasNoCapabilityLoginGrant(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	for _, table := range []string{
		"ibex_core.service_credentials",
		"ibex_core.service_credential_revocations",
	} {
		for _, login := range []string{"ibex_app", "ibex_runtime", "ibex_auth", "ibex_bootstrap", "ibex_worker"} {
			var allowed bool
			if err := f.db.QueryRowContext(ctx,
				`SELECT has_table_privilege($1::name, $2::text, 'SELECT')`,
				login, table).Scan(&allowed); err != nil {
				t.Fatalf("has_table_privilege %s on %s: %v", login, table, err)
			}
			if allowed {
				t.Fatalf("%s has SELECT on %s", login, table)
			}
		}
	}
}

func TestServiceCredentialPurgeDeletesOnlyScopedOrg(t *testing.T) {
	f := newTenancyFixture(t)
	ctx := t.Context()
	orgA := f.seedEmptyOrg(ctx, "svc-cred-purge-a")
	orgB := f.seedEmptyOrg(ctx, "svc-cred-purge-b")
	assertUpsertCredential(f, ctx, credentialUpsert{
		orgID: orgA, purpose: "auth_lifecycle",
		hash: digestFor("purge-a-credential-0123456789abcdef0123456789"),
	}, "inserted")
	assertUpsertCredential(f, ctx, credentialUpsert{
		orgID: orgB, purpose: "auth_lifecycle",
		hash: digestFor("purge-b-credential-0123456789abcdef0123456789"),
	}, "inserted")
	revokeServiceCredential(f, ctx, orgA)
	revokeServiceCredential(f, ctx, orgB)
	if deleted := purgeOrgServiceCredentials(f, ctx, orgA); deleted != 2 {
		t.Fatalf("purge deleted %d rows, want 2 (credential + revocation history)", deleted)
	}
	if n := countRowsFor(f, ctx, false, orgA); n != 0 {
		t.Fatalf("org A credentials remaining = %d", n)
	}
	if n := countRowsFor(f, ctx, false, orgB); n != 1 {
		t.Fatalf("org B credentials remaining = %d, want 1", n)
	}
	if n := countRowsFor(f, ctx, true, orgA); n != 0 {
		t.Fatalf("org A revocation history remaining = %d", n)
	}
	if n := countRowsFor(f, ctx, true, orgB); n != 1 {
		t.Fatalf("org B revocation history remaining = %d, want 1", n)
	}
}

func execDelete(ctx context.Context, tx *sql.Tx, statement, orgID string) (int64, error) {
	res, err := tx.ExecContext(ctx, statement, orgID)
	if err != nil {
		return 0, err
	}
	return res.RowsAffected()
}

// countRowsFor counts the live credentials or the revocation history for one
// org as the service owner. Two constant statements keep the SQL static.
func countRowsFor(f *tenancyFixture, ctx context.Context, history bool, orgID string) int {
	f.t.Helper()
	statement := `SELECT COUNT(*) FROM ibex_core.service_credentials WHERE org_id = $1::uuid`
	if history {
		statement = `SELECT COUNT(*) FROM ibex_core.service_credential_revocations WHERE org_id = $1::uuid`
	}
	var count int
	if err := f.withRole(ctx, role("ibex_service"), func(tx *sql.Tx) error {
		return tx.QueryRowContext(ctx, statement, orgID).Scan(&count)
	}); err != nil {
		f.t.Fatalf("count service credentials history=%v: %v", history, err)
	}
	return count
}

// purgeOrgServiceCredentials mirrors the org-deletion saga: the history goes
// before the live rows, under the purge role's org GUC.
func purgeOrgServiceCredentials(f *tenancyFixture, ctx context.Context, orgID string) int64 {
	f.t.Helper()
	var deleted int64
	if err := f.withRole(ctx, role("ibex_purge").withGUC(orgID), func(tx *sql.Tx) error {
		history, err := execDelete(ctx, tx,
			`DELETE FROM ibex_core.service_credential_revocations WHERE org_id = $1::uuid`, orgID)
		if err != nil {
			return err
		}
		live, err := execDelete(ctx, tx,
			`DELETE FROM ibex_core.service_credentials WHERE org_id = $1::uuid`, orgID)
		deleted = history + live
		return err
	}); err != nil {
		f.t.Fatalf("purge delete: %v", err)
	}
	return deleted
}
