//go:build integration

package auth_test

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"testing"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	authv1 "github.com/Rick1330/ibex-harness/packages/proto/gen/go/ibex/auth/v1"
	"github.com/Rick1330/ibex-harness/services/auth/integrationtest"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/metadata"
	"google.golang.org/grpc/status"
)

const (
	serviceTokenMetadata = "x-ibex-service-token"
	expectedOrgMetadata  = "x-ibex-expected-org"
)

type serviceCredential struct {
	orgID   string
	purpose string
	raw     string
}

type serviceCredFixture struct {
	fixture    *integrationtest.AuthGRPCFixture
	client     authv1.AuthServiceClient
	owner      *sql.DB
	bootstrap  *sql.DB
	orgA       string
	orgB       string
	lifecycleA string
	issueA     string
	lifecycleB string
}

func newServiceCredFixture(t *testing.T) *serviceCredFixture {
	t.Helper()
	dsn, cleanup := testutil.SetupPostgres(t)
	t.Cleanup(cleanup)
	owner := testutil.OpenDB(t, dsn)
	t.Cleanup(func() { _ = owner.Close() })
	orgA := testutil.SeedOrganization(t, owner, "Service Cred A", "svc-cred-a-"+uuid.NewString()[:8])
	orgB := testutil.SeedOrganization(t, owner, "Service Cred B", "svc-cred-b-"+uuid.NewString()[:8])
	fx := integrationtest.StartAuthGRPCWithServiceCredentials(t, dsn)
	t.Cleanup(fx.Close)
	bootstrap := openCapabilityDB(t, dsn, "ibex_bootstrap", testutil.BootstrapLoginTestPassword)
	t.Cleanup(func() { _ = bootstrap.Close() })
	lifecycleA := uniqueCredential("lifecycle-a")
	issueA := uniqueCredential("issue-a")
	lifecycleB := uniqueCredential("lifecycle-b")
	for _, cred := range []serviceCredential{
		{orgID: orgA, purpose: token.ServiceCredentialPurposeLifecycle, raw: lifecycleA},
		{orgID: orgA, purpose: token.ServiceCredentialPurposeIssue, raw: issueA},
		{orgID: orgB, purpose: token.ServiceCredentialPurposeLifecycle, raw: lifecycleB},
	} {
		upsertServiceCredential(t, bootstrap, cred)
	}
	return &serviceCredFixture{
		fixture: fx, client: fx.Client, owner: owner, bootstrap: bootstrap,
		orgA: orgA, orgB: orgB,
		lifecycleA: lifecycleA, issueA: issueA, lifecycleB: lifecycleB,
	}
}

func uniqueCredential(label string) string {
	return label + "-" + uuid.NewString() + uuid.NewString()
}

func upsertServiceCredential(t *testing.T, db *sql.DB, cred serviceCredential) {
	t.Helper()
	digest := sha256.Sum256([]byte(cred.raw))
	var outcome string
	err := db.QueryRowContext(t.Context(), `
		SELECT outcome FROM ibex_core.bootstrap_upsert_service_credential($1::uuid, $2, $3::bytea)`,
		cred.orgID, cred.purpose, digest[:]).Scan(&outcome)
	if err != nil {
		t.Fatalf("bootstrap_upsert_service_credential: %v", err)
	}
	switch outcome {
	case "inserted", "rotated", "unchanged":
		return
	default:
		t.Fatalf("bootstrap_upsert_service_credential outcome = %q", outcome)
	}
}

func serviceCallContext(t *testing.T, credential, expectedOrg string) context.Context {
	t.Helper()
	md := metadata.MD{serviceTokenMetadata: []string{credential}}
	if expectedOrg != "" {
		md.Set(expectedOrgMetadata, expectedOrg)
	}
	return metadata.NewOutgoingContext(t.Context(), md)
}

func patCallContext(t *testing.T, bearer string) context.Context {
	t.Helper()
	md := metadata.MD{"authorization": []string{"Bearer " + bearer}}
	return metadata.NewOutgoingContext(t.Context(), md)
}

func callValidateOperatorSession(f *serviceCredFixture, ctx context.Context) error {
	_, err := f.client.ValidateOperatorSession(ctx, &authv1.ValidateOperatorSessionRequest{
		AccessToken: "access",
	})
	return err
}

func callIssueOperatorSession(f *serviceCredFixture, ctx context.Context) error {
	_, err := f.client.IssueOperatorSession(ctx, &authv1.IssueOperatorSessionRequest{
		RefreshToken: "refresh",
	})
	return err
}

func requireCode(t *testing.T, err error, want codes.Code) {
	t.Helper()
	if got := status.Code(err); got != want {
		t.Fatalf("status code = %v, want %v (err=%v)", got, want, err)
	}
}

func TestServiceCredentials_LiveAuthRoleReachesHandlers(t *testing.T) {
	f := newServiceCredFixture(t)
	if user := f.fixture.CurrentUser(t); user != "ibex_auth" {
		t.Fatalf("fixture connected as %q, want ibex_auth", user)
	}
	validateErr := callValidateOperatorSession(
		f, serviceCallContext(t, f.lifecycleA, f.orgA))
	requireCode(t, validateErr, codes.FailedPrecondition)
	issueErr := callIssueOperatorSession(
		f, serviceCallContext(t, f.issueA, f.orgA))
	requireCode(t, issueErr, codes.FailedPrecondition)
}

func TestServiceCredentials_PurposeAndOrgBinding(t *testing.T) {
	f := newServiceCredFixture(t)
	cases := []struct {
		name string
		ctx  context.Context
		call func(*serviceCredFixture, context.Context) error
	}{
		{
			name: "lifecycle credential on issue",
			ctx:  serviceCallContext(t, f.lifecycleA, f.orgA),
			call: callIssueOperatorSession,
		},
		{
			name: "issue credential on validate",
			ctx:  serviceCallContext(t, f.issueA, f.orgA),
			call: callValidateOperatorSession,
		},
		{
			name: "org B credential asserted as org A",
			ctx:  serviceCallContext(t, f.lifecycleB, f.orgA),
			call: callValidateOperatorSession,
		},
		{
			name: "missing expected org",
			ctx:  serviceCallContext(t, f.lifecycleA, ""),
			call: callValidateOperatorSession,
		},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			requireCode(t, tc.call(f, tc.ctx), codes.PermissionDenied)
		})
	}
}

func TestServiceCredentials_UnknownAndShortRefused(t *testing.T) {
	f := newServiceCredFixture(t)
	unknown := callValidateOperatorSession(
		f, serviceCallContext(t, "unknown-credential-"+uuid.NewString(), f.orgA))
	requireCode(t, unknown, codes.Unauthenticated)
	shortRaw := "short-" + uuid.NewString()[:20]
	upsertServiceCredential(t, f.bootstrap, serviceCredential{
		orgID: f.orgB, purpose: token.ServiceCredentialPurposeIssue, raw: shortRaw,
	})
	short := callIssueOperatorSession(
		f, serviceCallContext(t, shortRaw, f.orgB))
	requireCode(t, short, codes.Unauthenticated)
}

func TestServiceCredentials_PATAuthorizesManagementRPC(t *testing.T) {
	f := newServiceCredFixture(t)
	pat := testutil.SeedBootstrapAdminToken(t, f.owner, f.orgA)
	if _, err := f.client.ListTokens(
		patCallContext(t, pat), &authv1.ListTokensRequest{OrgId: f.orgA}); err != nil {
		t.Fatalf("ListTokens with admin PAT: %v", err)
	}
	serviceCtx := metadata.NewOutgoingContext(t.Context(),
		metadata.MD{serviceTokenMetadata: []string{f.lifecycleA}})
	_, err := f.client.ListTokens(serviceCtx, &authv1.ListTokensRequest{OrgId: f.orgA})
	requireCode(t, err, codes.Unauthenticated)
}

func TestServiceCredentials_RotationRefusesPreviousValue(t *testing.T) {
	f := newServiceCredFixture(t)
	rotated := uniqueCredential("lifecycle-a-rotated")
	upsertServiceCredential(t, f.bootstrap, serviceCredential{
		orgID: f.orgA, purpose: token.ServiceCredentialPurposeLifecycle, raw: rotated,
	})
	previous := callValidateOperatorSession(
		f, serviceCallContext(t, f.lifecycleA, f.orgA))
	requireCode(t, previous, codes.Unauthenticated)
	current := callValidateOperatorSession(
		f, serviceCallContext(t, rotated, f.orgA))
	requireCode(t, current, codes.FailedPrecondition)
}

func TestServiceCredentials_InactiveOrgRefused(t *testing.T) {
	f := newServiceCredFixture(t)
	if _, err := f.owner.ExecContext(t.Context(),
		`UPDATE ibex_core.organizations SET status = 'suspended' WHERE id = $1::uuid`,
		f.orgA); err != nil {
		t.Fatalf("suspend org A: %v", err)
	}
	if _, err := f.owner.ExecContext(t.Context(),
		`UPDATE ibex_core.organizations SET deleted_at = NOW() WHERE id = $1::uuid`,
		f.orgB); err != nil {
		t.Fatalf("soft-delete org B: %v", err)
	}
	suspended := callValidateOperatorSession(
		f, serviceCallContext(t, f.lifecycleA, f.orgA))
	requireCode(t, suspended, codes.Unauthenticated)
	deleted := callValidateOperatorSession(
		f, serviceCallContext(t, f.lifecycleB, f.orgB))
	requireCode(t, deleted, codes.Unauthenticated)
}
