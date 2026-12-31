package bootstrap

import (
	"bytes"
	"context"
	"crypto/sha256"
	"database/sql"
	"strings"
	"testing"

	"github.com/google/uuid"
)

const (
	testAuthLifecycleToken = "auth-lifecycle-0123456789abcdef0123456789abcdef"
	testAuthIssueToken     = "auth-issue-0123456789abcdef0123456789abcdefabcd"
)

func TestLoadBootstrapConfigAuthCredentials_validPair(t *testing.T) {
	cfg, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, map[string]string{
		"IBEX_AUTH_LIFECYCLE_TOKEN": testAuthLifecycleToken,
		"IBEX_AUTH_ISSUE_TOKEN":     testAuthIssueToken,
	})))
	if err != nil {
		t.Fatalf("loadBootstrapConfig: %v", err)
	}
	if cfg.AuthLifecycleToken != testAuthLifecycleToken || cfg.AuthIssueToken != testAuthIssueToken {
		t.Fatal("auth service credentials were not loaded")
	}
}

func TestLoadBootstrapConfigAuthCredentials_invalidPairs(t *testing.T) {
	cases := []struct {
		name    string
		extra   map[string]string
		wantErr string
	}{
		{
			name:    "only lifecycle",
			extra:   map[string]string{"IBEX_AUTH_LIFECYCLE_TOKEN": testAuthLifecycleToken},
			wantErr: "must be set together",
		},
		{
			name:    "only issue",
			extra:   map[string]string{"IBEX_AUTH_ISSUE_TOKEN": testAuthIssueToken},
			wantErr: "must be set together",
		},
		{
			name: "same value",
			extra: map[string]string{
				"IBEX_AUTH_LIFECYCLE_TOKEN": testAuthLifecycleToken,
				"IBEX_AUTH_ISSUE_TOKEN":     testAuthLifecycleToken,
			},
			wantErr: "must differ",
		},
		{
			name: "short lifecycle",
			extra: map[string]string{
				"IBEX_AUTH_LIFECYCLE_TOKEN": "too-short",
				"IBEX_AUTH_ISSUE_TOKEN":     testAuthIssueToken,
			},
			wantErr: "IBEX_AUTH_LIFECYCLE_TOKEN",
		},
		{
			name: "short issue",
			extra: map[string]string{
				"IBEX_AUTH_LIFECYCLE_TOKEN": testAuthLifecycleToken,
				"IBEX_AUTH_ISSUE_TOKEN":     "also-short",
			},
			wantErr: "IBEX_AUTH_ISSUE_TOKEN",
		},
		{
			name: "oversized lifecycle",
			extra: map[string]string{
				"IBEX_AUTH_LIFECYCLE_TOKEN": strings.Repeat("a", 513),
				"IBEX_AUTH_ISSUE_TOKEN":     testAuthIssueToken,
			},
			wantErr: "IBEX_AUTH_LIFECYCLE_TOKEN",
		},
		{
			name: "metadata-unsafe lifecycle",
			extra: map[string]string{
				"IBEX_AUTH_LIFECYCLE_TOKEN": strings.Repeat("a", 31) + "\n",
				"IBEX_AUTH_ISSUE_TOKEN":     testAuthIssueToken,
			},
			wantErr: "IBEX_AUTH_LIFECYCLE_TOKEN",
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			_, err := loadBootstrapConfig(mapGetenv(patFileEnv(t, tc.extra)))
			requireBootstrapAuthCredentialError(t, err, tc.wantErr)
		})
	}
}

func requireBootstrapAuthCredentialError(t *testing.T, err error, wantErr string) {
	t.Helper()
	if err == nil || !strings.Contains(err.Error(), wantErr) {
		t.Fatalf("error = %v, want %q", err, wantErr)
	}
	for _, secret := range []string{testAuthLifecycleToken, testAuthIssueToken} {
		if strings.Contains(err.Error(), secret) {
			t.Fatal("validation error echoed a credential value")
		}
	}
}

type writeCredentialCase struct {
	name    string
	f       faultConfig
	wantErr string
}

func TestWriteServiceCredentialOutcomes(t *testing.T) {
	orgID := uuid.New()
	tests := []writeCredentialCase{
		{
			name:    "query fails",
			f:       faultConfig{query: errInjected},
			wantErr: "write lifecycle service credential",
		},
		{
			name:    "scan fails",
			f:       faultConfig{scan: true},
			wantErr: "write lifecycle service credential",
		},
		{
			name: "inserted",
			f:    faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeInserted, uuid.NewString())}},
		},
		{
			name: "unchanged",
			f:    faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeUnchanged, uuid.NewString())}},
		},
		{
			name: "rotated",
			f:    faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeRotated, uuid.NewString())}},
		},
		{
			name:    "hash conflict",
			f:       faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeHashConflict, "")}},
			wantErr: "already bound to another organization or purpose",
		},
		{
			name:    "revoked",
			f:       faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeRevokedRefused, uuid.NewString())}},
			wantErr: "is revoked",
		},
		{
			name:    "org missing",
			f:       faultConfig{rows: []faultRow{serviceCredentialRow(credentialOutcomeOrgMissing, "")}},
			wantErr: "missing or soft-deleted",
		},
		{
			name:    "unknown outcome",
			f:       faultConfig{rows: []faultRow{serviceCredentialRow("sideways", uuid.NewString())}},
			wantErr: "unrecognised outcome",
		},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			db := openFaultDB(t, tc.f)
			tx := beginFaultTx(t, db)
			err := writeServiceCredential(context.Background(), tx, orgID,
				serviceCredentialSpec{purpose: "auth_lifecycle", value: testAuthLifecycleToken, label: "lifecycle"})
			assertWriteServiceCredentialOutcome(t, err, tc)
		})
	}
}

func assertWriteServiceCredentialOutcome(t *testing.T, err error, tc writeCredentialCase) {
	t.Helper()
	if tc.wantErr == "" {
		if err != nil {
			t.Fatalf("unexpected error: %v", err)
		}
		return
	}
	if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
		t.Fatalf("error = %v, want %q", err, tc.wantErr)
	}
	if strings.Contains(err.Error(), testAuthLifecycleToken) {
		t.Fatal("write error echoed the credential value")
	}
}

func TestWriteServiceCredentialBindsPurposeAndExpectedDigest(t *testing.T) {
	orgID := uuid.New()
	for _, tc := range []struct {
		purpose, value string
	}{
		{"auth_lifecycle", testAuthLifecycleToken},
		{"auth_issue", testAuthIssueToken},
	} {
		t.Run(tc.purpose, func(t *testing.T) {
			db := openFaultDB(t, faultConfig{rows: []faultRow{
				serviceCredentialRow(credentialOutcomeInserted, uuid.NewString()),
			}})
			tx := beginFaultTx(t, db)
			if err := writeServiceCredential(context.Background(), tx, orgID,
				serviceCredentialSpec{purpose: tc.purpose, value: tc.value, label: "label"}); err != nil {
				t.Fatalf("writeServiceCredential: %v", err)
			}
			if len(lastQueryValues) != 3 {
				t.Fatalf("bound arguments = %d, want 3", len(lastQueryValues))
			}
			if got := lastQueryValues[0].Value; got != orgID.String() {
				t.Fatalf("org argument = %v, want %s", got, orgID)
			}
			if got := lastQueryValues[1].Value; got != tc.purpose {
				t.Fatalf("purpose argument = %v, want %s", got, tc.purpose)
			}
			want := sha256.Sum256([]byte(tc.value))
			got, ok := lastQueryValues[2].Value.([]byte)
			if !ok || !bytes.Equal(got, want[:]) {
				t.Fatalf("digest argument = %v, want SHA-256(%s)", lastQueryValues[2].Value, tc.value)
			}
		})
	}
}

func TestReconcileAuthCredentialsWritesBothPurposes(t *testing.T) {
	orgID := uuid.New()
	cfg := bootstrapConfig{
		AuthLifecycleToken: testAuthLifecycleToken,
		AuthIssueToken:     testAuthIssueToken,
	}
	t.Run("success", func(t *testing.T) {
		db := openFaultDB(t, faultConfig{rows: []faultRow{
			serviceCredentialRow(credentialOutcomeInserted, uuid.NewString()),
			serviceCredentialRow(credentialOutcomeInserted, uuid.NewString()),
		}})
		tx := beginFaultTx(t, db)
		if err := reconcileAuthCredentials(context.Background(), tx, orgID, cfg); err != nil {
			t.Fatalf("reconcileAuthCredentials: %v", err)
		}
		if queryCalls != 2 {
			t.Fatalf("credential queries = %d, want 2", queryCalls)
		}
	})
	t.Run("second purpose failure stops the run", func(t *testing.T) {
		db := openFaultDB(t, faultConfig{
			query: errInjected, queryAfter: 1,
			rows: []faultRow{serviceCredentialRow(credentialOutcomeInserted, uuid.NewString())},
		})
		tx := beginFaultTx(t, db)
		err := reconcileAuthCredentials(context.Background(), tx, orgID, cfg)
		if err == nil || !strings.Contains(err.Error(), "write issue service credential") {
			t.Fatalf("error = %v", err)
		}
	})
}

func TestCreateIdentityReconcilesAuthCredentials(t *testing.T) {
	cfg := testConfig(t)
	cfg.AuthLifecycleToken = testAuthLifecycleToken
	cfg.AuthIssueToken = testAuthIssueToken
	db := openFaultDB(t, faultConfig{rows: []faultRow{
		identityRow(),
		serviceTokenRow(outcomeInserted, uuid.NewString()),
		agentMemorySweepRow(0, 0),
		serviceCredentialRow(credentialOutcomeInserted, uuid.NewString()),
		serviceCredentialRow(credentialOutcomeInserted, uuid.NewString()),
	}})
	tx := beginFaultTx(t, db)
	result, err := createIdentity(context.Background(), tx, cfg, uuid.New())
	if err != nil {
		t.Fatalf("createIdentity: %v", err)
	}
	if !result.AuthCredsManaged || !result.MemoryTokenManaged {
		t.Fatalf("managed flags: auth=%v memory=%v", result.AuthCredsManaged, result.MemoryTokenManaged)
	}
	if queryCalls != 5 {
		t.Fatalf("queries = %d, want 5 (identity, memory token, sweep, two credentials)", queryCalls)
	}
}

func TestWriteSummariesReportManagedAuthCredentials(t *testing.T) {
	result := bootstrapResult{OrgID: uuid.New(), AuthCredsManaged: true}
	var already strings.Builder
	writeAlreadyBootstrapped(&already, result)
	if !strings.Contains(already.String(), "auth service credentials") {
		t.Fatalf("already-bootstrapped summary = %q", already.String())
	}
	var complete strings.Builder
	writeBootstrapComplete(&complete, result)
	if !strings.Contains(complete.String(), "Auth credentials") {
		t.Fatalf("completion summary = %q", complete.String())
	}
}

func TestWriteOptionalMemoryTokenSkipsWhenUnset(t *testing.T) {
	db := openFaultDB(t, faultConfig{})
	tx := beginFaultTx(t, db)
	managed, err := writeOptionalMemoryToken(context.Background(), tx, bootstrapConfig{}, uuid.New())
	if err != nil || managed {
		t.Fatalf("managed=%v err=%v", managed, err)
	}
}

func TestReconcileServiceTokenAuthCredentialRowsUseBoundHash(t *testing.T) {
	// Directly exercise the SQL scan boundary with a nil query result row to
	// ensure a missing credential row is a query error, not a silent success.
	db := openFaultDB(t, faultConfig{})
	tx := beginFaultTx(t, db)
	var outcome sql.NullString
	var credentialID sql.NullString
	if err := tx.QueryRowContext(context.Background(), upsertServiceCredentialSQL,
		uuid.NewString(), "auth_lifecycle", []byte("01234567890123456789012345678901"),
	).Scan(&outcome, &credentialID); err == nil {
		t.Fatal("expected no-row scan error")
	}
}
