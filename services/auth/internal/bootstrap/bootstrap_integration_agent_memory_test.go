//go:build integration

package bootstrap

import (
	"context"
	"database/sql"
	"os"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	"github.com/Rick1330/ibex-harness/packages/crypto"
	"github.com/Rick1330/ibex-harness/packages/permissions"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
)

type agentTokenRow struct {
	id      uuid.UUID
	userID  uuid.NullUUID
	agentID uuid.UUID
	name    string
	hash    string
	prefix  string
	perms   int64
	revoked bool
}

type agentMemoryFixture struct {
	t           *testing.T
	ownerDB     *sql.DB
	bootstrapDB *sql.DB
	cfg         bootstrapConfig
	first       bootstrapResult
	secondAgent uuid.UUID
}

func newAgentMemoryFixture(t *testing.T) *agentMemoryFixture {
	t.Helper()
	skipWithoutPostgres(t)
	ownerDB, dsn := openIntegrationDB(t)
	testutil.ProvisionCapabilityLogins(t, dsn)
	cfg := newAgentMemoryBootstrapConfig(t, dsn)
	t.Cleanup(func() { cleanupBootstrapOrg(t, ownerDB, cfg.OrgSlug) })

	bootstrapDB := openBootstrapPool(t, cfg)
	first := runFirstBootstrap(t, bootstrapDB, cfg)
	f := &agentMemoryFixture{
		t: t, ownerDB: ownerDB, bootstrapDB: bootstrapDB, cfg: cfg, first: first,
	}
	f.secondAgent = f.createAgent("second-agent")
	return f
}

func skipWithoutPostgres(t *testing.T) {
	t.Helper()
	if os.Getenv("POSTGRES_TEST_DSN") == "" {
		t.Skip("POSTGRES_TEST_DSN not set")
	}
}

func newAgentMemoryBootstrapConfig(t *testing.T, dsn string) bootstrapConfig {
	t.Helper()
	cfg := newBootstrapConfig(
		t,
		openCapabilityDSN(t, dsn, "ibex_bootstrap", testutil.BootstrapLoginTestPassword),
		uuid.NewString(),
		"agent-memory@example.com",
	)
	cfg.OrgName = "Agent Memory Credentials"
	cfg.MemoryToken = generatePAT(t)
	cfg.MemoryCredentialKey = testMemoryCredentialKeyBase64
	cfg.MemoryCredentialKeyID = "v1"
	cfg.AllowSecondOrg = true
	return cfg
}

func openBootstrapPool(t *testing.T, cfg bootstrapConfig) *sql.DB {
	t.Helper()
	bootstrapDB, err := sql.Open("postgres", cfg.PostgresDSN)
	if err != nil {
		t.Fatalf("open bootstrap pool: %v", err)
	}
	t.Cleanup(func() { _ = bootstrapDB.Close() })
	return bootstrapDB
}

func runFirstBootstrap(t *testing.T, db *sql.DB, cfg bootstrapConfig) bootstrapResult {
	t.Helper()
	first, err := bootstrap(context.Background(), db, cfg)
	if err != nil {
		t.Fatalf("bootstrap first run: %v", err)
	}
	return first
}

func (f *agentMemoryFixture) createAgent(slug string) uuid.UUID {
	f.t.Helper()
	id := uuid.New()
	ctx, tx := openServiceTx(f.t, f.ownerDB)
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: literal statement with $n placeholders and every value bound.
	if _, err := tx.ExecContext(ctx, `
		INSERT INTO ibex_core.agents (id, org_id, created_by, name, slug, status)
		VALUES ($1, $2, $3, $4, $5, 'active')`,
		id.String(), f.first.OrgID.String(), f.first.UserID.String(), "Agent "+slug, slug); err != nil {
		f.t.Fatalf("insert agent %s: %v", slug, err)
	}
	if err := tx.Commit(); err != nil {
		f.t.Fatalf("commit insert agent: %v", err)
	}
	return id
}

func (f *agentMemoryFixture) runWithMap(entries ...mapEntry) bootstrapResult {
	f.t.Helper()
	f.cfg.MemoryCredentials = mapJSON(entries...)
	result, err := bootstrap(context.Background(), f.bootstrapDB, f.cfg)
	if err != nil {
		f.t.Fatalf("bootstrap with agent memory map: %v", err)
	}
	return result
}

func (f *agentMemoryFixture) runWithMapError(entries ...mapEntry) error {
	f.t.Helper()
	f.cfg.MemoryCredentials = mapJSON(entries...)
	_, err := bootstrap(context.Background(), f.bootstrapDB, f.cfg)
	return err
}

type mapEntry struct {
	orgID   uuid.UUID
	agentID uuid.UUID
	token   string
}

func mapJSON(entries ...mapEntry) string {
	parts := make([]string, 0, len(entries))
	for _, entry := range entries {
		parts = append(parts, `{"org_id":"`+entry.orgID.String()+`","agent_id":"`+
			entry.agentID.String()+`","token":"`+entry.token+`"}`)
	}
	return "[" + strings.Join(parts, ",") + "]"
}

func (f *agentMemoryFixture) row(tokenID uuid.UUID) agentTokenRow {
	f.t.Helper()
	ctx, tx := openServiceTx(f.t, f.ownerDB)
	var row agentTokenRow
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: literal statement with $n placeholders and every value bound.
	mustScan(f.t, tx.QueryRowContext(ctx, `
		SELECT id, user_id, agent_id, name, hash, prefix, permissions, is_revoked
		FROM ibex_core.tokens WHERE id = $1`, tokenID.String()),
		&row.id, &row.userID, &row.agentID, &row.name, &row.hash, &row.prefix,
		&row.perms, &row.revoked)
	return row
}

func (f *agentMemoryFixture) agentRows(agentID uuid.UUID) []agentTokenRow {
	f.t.Helper()
	ctx, tx := openServiceTx(f.t, f.ownerDB)
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: literal statement with $n placeholders and every value bound.
	rows, err := tx.QueryContext(ctx, `
		SELECT id, user_id, agent_id, name, hash, prefix, permissions, is_revoked
		FROM ibex_core.tokens
		WHERE org_id = $1 AND agent_id = $2 AND type = 'service_token' AND name = 'memory-agent-service'
		ORDER BY created_at, id`,
		f.first.OrgID.String(), agentID.String())
	if err != nil {
		f.t.Fatalf("list agent memory tokens: %v", err)
	}
	defer func() { _ = rows.Close() }()
	return scanAgentRows(f.t, rows)
}

func scanAgentRows(t *testing.T, rows *sql.Rows) []agentTokenRow {
	t.Helper()
	var out []agentTokenRow
	for rows.Next() {
		out = append(out, scanAgentRow(t, rows))
	}
	if err := rows.Err(); err != nil {
		t.Fatalf("iterate agent memory tokens: %v", err)
	}
	return out
}

func scanAgentRow(t *testing.T, rows *sql.Rows) agentTokenRow {
	t.Helper()
	var row agentTokenRow
	if err := rows.Scan(&row.id, &row.userID, &row.agentID, &row.name, &row.hash,
		&row.prefix, &row.perms, &row.revoked); err != nil {
		t.Fatalf("scan agent memory token: %v", err)
	}
	return row
}

func (f *agentMemoryFixture) legacyRow() agentTokenRow {
	f.t.Helper()
	ctx, tx := openServiceTx(f.t, f.ownerDB)
	var id uuid.UUID
	// nosemgrep: go_sql_rule-concat-sqli -- test fixture: literal statement with $n placeholders and every value bound.
	mustScan(f.t, tx.QueryRowContext(ctx, `
		SELECT id FROM ibex_core.tokens
		WHERE org_id = $1 AND type = 'service_token' AND name = 'memory-service' AND NOT is_revoked`,
		f.first.OrgID.String()), &id)
	return f.row(id)
}

func (f *agentMemoryFixture) execOwner(query string, args ...any) {
	f.t.Helper()
	f.execOwnerFn(func(ctx context.Context, tx *sql.Tx) error {
		_, err := tx.ExecContext(ctx, query, args...)
		return err
	})
}

func (f *agentMemoryFixture) execOwnerFn(fn func(context.Context, *sql.Tx) error) {
	f.t.Helper()
	ctx, tx := openServiceTx(f.t, f.ownerDB)
	if err := fn(ctx, tx); err != nil {
		f.t.Fatalf("owner statement: %v", err)
	}
	if err := tx.Commit(); err != nil {
		f.t.Fatalf("commit owner statement: %v", err)
	}
}

func assertAgentMemoryRow(t *testing.T, row agentTokenRow, agentID uuid.UUID, bearer string) {
	t.Helper()
	assertRowAgentAndUser(t, row, agentID)
	assertRowNameAndPermissions(t, row)
	assertRowActiveBearer(t, row, bearer)
}

func assertRowAgentAndUser(t *testing.T, row agentTokenRow, agentID uuid.UUID) {
	t.Helper()
	if row.agentID != agentID {
		t.Fatalf("row agent = %s, want %s", row.agentID, agentID)
	}
	if row.userID.Valid {
		t.Fatalf("row user_id = %s, want NULL", row.userID.UUID)
	}
}

func assertRowNameAndPermissions(t *testing.T, row agentTokenRow) {
	t.Helper()
	if row.name != "memory-agent-service" {
		t.Fatalf("row name = %q", row.name)
	}
	if row.perms != permissions.MemoryRead|permissions.MemoryWrite {
		t.Fatalf("row permissions = %d, want 3", row.perms)
	}
}

func assertRowActiveBearer(t *testing.T, row agentTokenRow, bearer string) {
	t.Helper()
	if row.revoked {
		t.Fatal("row must be active")
	}
	assertRowBearer(t, row, bearer)
}

func assertRowBearer(t *testing.T, row agentTokenRow, bearer string) {
	t.Helper()
	parsed, err := token.ParsePAT(bearer)
	if err != nil {
		t.Fatalf("parse bearer: %v", err)
	}
	if row.prefix != parsed.Prefix {
		t.Fatalf("row prefix = %q, want %q", row.prefix, parsed.Prefix)
	}
	assertStoredHashVerifies(t, bearer, row.hash)
}

func assertStoredHashVerifies(t *testing.T, bearer, hash string) {
	t.Helper()
	ok, err := crypto.VerifyToken(bearer, hash, crypto.ProductionParams())
	if err != nil {
		t.Fatalf("verify bearer: %v", err)
	}
	if !ok {
		t.Fatal("stored hash does not verify the bearer")
	}
}

func assertStoredHashRejects(t *testing.T, bearer, hash string) {
	t.Helper()
	ok, err := crypto.VerifyToken(bearer, hash, crypto.ProductionParams())
	if err != nil {
		t.Fatalf("verify retired bearer: %v", err)
	}
	if ok {
		t.Fatal("retired token still verifies after rotation")
	}
}

type lifecycleState struct {
	f            *agentMemoryFixture
	legacyBefore agentTokenRow
	legacyToken  string
	firstToken   string
	secondToken  string
	entries      []mapEntry
	firstRow     agentTokenRow
	secondRow    agentTokenRow
}

func TestBootstrapIntegrationAgentMemoryTokensLifecycle(t *testing.T) {
	f := newAgentMemoryFixture(t)
	s := lifecycleState{
		f: f, legacyBefore: f.legacyRow(), legacyToken: f.cfg.MemoryToken,
		firstToken: generatePAT(t), secondToken: generatePAT(t),
	}
	s.entries = []mapEntry{
		{f.first.OrgID, f.first.AgentID, s.firstToken},
		{f.first.OrgID, f.secondAgent, s.secondToken},
	}
	s.runInitial(t)
	s.runRerun(t)
	s.runRotation(t)
}

func (s *lifecycleState) runInitial(t *testing.T) {
	t.Helper()
	result := s.f.runWithMap(s.entries...)
	if result.AgentMemoryTokensManaged != 2 {
		t.Fatalf("managed = %d, want 2", result.AgentMemoryTokensManaged)
	}
	s.firstRow = s.f.agentRows(s.f.first.AgentID)[0]
	s.secondRow = s.f.agentRows(s.f.secondAgent)[0]
	assertAgentMemoryRow(t, s.firstRow, s.f.first.AgentID, s.firstToken)
	assertAgentMemoryRow(t, s.secondRow, s.f.secondAgent, s.secondToken)
	if s.firstRow.id == s.secondRow.id {
		t.Fatal("two agents share one managed row")
	}
	assertLegacyUnchanged(t, s.f, s.legacyBefore, s.legacyToken)
}

func (s *lifecycleState) runRerun(t *testing.T) {
	t.Helper()
	rerun := s.f.runWithMap(s.entries...)
	if rerun.AgentMemoryTokensManaged != 2 {
		t.Fatalf("rerun managed = %d, want 2", rerun.AgentMemoryTokensManaged)
	}
	assertSingleAgentRowID(t, s.f, s.f.first.AgentID, s.firstRow.id)
	assertSingleAgentRowID(t, s.f, s.f.secondAgent, s.secondRow.id)
}

func assertSingleAgentRowID(t *testing.T, f *agentMemoryFixture, agentID, rowID uuid.UUID) {
	t.Helper()
	rows := f.agentRows(agentID)
	if len(rows) != 1 {
		t.Fatalf("agent %s has %d managed rows, want 1", agentID, len(rows))
	}
	if rows[0].id != rowID {
		t.Fatal("rerun with the same map replaced the managed row")
	}
}

func (s *lifecycleState) runRotation(t *testing.T) {
	t.Helper()
	rotated := generatePAT(t)
	s.f.runWithMap(
		mapEntry{s.f.first.OrgID, s.f.first.AgentID, rotated},
		mapEntry{s.f.first.OrgID, s.f.secondAgent, s.secondToken},
	)
	rotatedRow := s.f.row(s.firstRow.id)
	assertAgentMemoryRow(t, rotatedRow, s.f.first.AgentID, rotated)
	assertRotationReplaced(t, s.firstRow, rotatedRow)
	assertStoredHashRejects(t, s.firstToken, rotatedRow.hash)
	assertLegacyUnchanged(t, s.f, s.legacyBefore, s.legacyToken)
}

func assertRotationReplaced(t *testing.T, before, after agentTokenRow) {
	t.Helper()
	if after.hash == before.hash {
		t.Fatal("rotation did not replace hash")
	}
	if after.prefix == before.prefix {
		t.Fatal("rotation did not replace prefix")
	}
}

func assertLegacyUnchanged(
	t *testing.T,
	f *agentMemoryFixture,
	before agentTokenRow,
	bearer string,
) {
	t.Helper()
	after := f.legacyRow()
	if after.id != before.id {
		t.Fatal("per-agent reconciliation replaced the legacy memory-service row")
	}
	assertAgentMemoryRowLegacy(t, after, f.first, bearer)
}

func assertAgentMemoryRowLegacy(
	t *testing.T,
	row agentTokenRow,
	result bootstrapResult,
	bearer string,
) {
	t.Helper()
	assertLegacyShape(t, row)
	assertLegacyBinding(t, row, result)
	if row.perms != permissions.MemoryRead|permissions.MemoryWrite {
		t.Fatalf("legacy row permissions = %d", row.perms)
	}
	assertStoredHashVerifies(t, bearer, row.hash)
}

func assertLegacyShape(t *testing.T, row agentTokenRow) {
	t.Helper()
	if row.name != "memory-service" {
		t.Fatalf("legacy row name = %q", row.name)
	}
	if row.revoked {
		t.Fatalf("legacy row is revoked: %+v", row)
	}
}

func assertLegacyBinding(t *testing.T, row agentTokenRow, result bootstrapResult) {
	t.Helper()
	if !row.userID.Valid {
		t.Fatalf("legacy row user_id is NULL: %+v", row)
	}
	if row.userID.UUID != result.UserID {
		t.Fatalf("legacy row user = %s, want %s", row.userID.UUID, result.UserID)
	}
	if row.agentID != result.AgentID {
		t.Fatalf("legacy row agent = %s, want %s", row.agentID, result.AgentID)
	}
}

func TestBootstrapIntegrationAgentMemoryTokensSkipsArchivedAgent(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	f.runWithMap(mapEntry{f.first.OrgID, f.secondAgent, firstToken})
	before := f.agentRows(f.secondAgent)[0]
	assertCredentialOpens(t, f, f.secondAgent, firstToken)

	archiveSecondAgent(t, f)
	retryToken := generatePAT(t)
	result := f.runWithMap(mapEntry{f.first.OrgID, f.secondAgent, retryToken})
	// The default agent has no map entry, so the configured key auto-mints its
	// token; the archived second agent's entry is the one skipped.
	if result.AgentMemoryTokensSkipped != 1 || result.AgentMemoryTokensManaged != 1 {
		t.Fatalf("managed=%d skipped=%d, want 1/1",
			result.AgentMemoryTokensManaged, result.AgentMemoryTokensSkipped)
	}
	after := f.row(before.id)
	if !after.revoked {
		t.Fatal("archived agent's managed token row was not revoked")
	}
	assertRowHashPrefixUnchanged(t, before, after)
	assertStoredHashRejects(t, retryToken, after.hash)
	assertNoCredentialForAgent(t, f, f.secondAgent)
}

func archiveSecondAgent(t *testing.T, f *agentMemoryFixture) {
	t.Helper()
	setSecondAgentStatus(t, f, "archived")
}

func setSecondAgentStatus(t *testing.T, f *agentMemoryFixture, status string) {
	t.Helper()
	f.execOwner(`UPDATE ibex_core.agents SET status = $1 WHERE id = $2 AND org_id = $3`,
		status, f.secondAgent.String(), f.first.OrgID.String())
}

func assertAgentMemoryError(t *testing.T, err error, wants ...string) {
	t.Helper()
	if err == nil {
		t.Fatal("expected an error, got nil")
	}
	for _, want := range wants {
		assertErrorMessageContains(t, err, want)
	}
}

func assertErrorMessageContains(t *testing.T, err error, want string) {
	t.Helper()
	if !strings.Contains(err.Error(), want) {
		t.Fatalf("error = %v, want substring %q", err, want)
	}
}

func assertNoAgentRows(t *testing.T, f *agentMemoryFixture, agentID uuid.UUID) {
	t.Helper()
	if rows := f.agentRows(agentID); len(rows) != 0 {
		t.Fatalf("agent has %d managed rows, want 0", len(rows))
	}
}

func TestBootstrapIntegrationAgentMemoryTokensRefusesRevokedAndRecovers(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	f.runWithMap(mapEntry{f.first.OrgID, f.secondAgent, firstToken})
	row := f.agentRows(f.secondAgent)[0]

	revokeManagedRow(t, f, row.id)
	retryToken := generatePAT(t)
	err := f.runWithMapError(mapEntry{f.first.OrgID, f.secondAgent, retryToken})
	assertAgentMemoryError(t, err, "memory-agent-service token", "revoked")
	assertNoSecretEcho(t, err, firstToken, retryToken)
	assertRevokedRowUnchanged(t, f, row)

	deleteManagedRow(t, f, row.id)
	freshToken := generatePAT(t)
	f.runWithMap(mapEntry{f.first.OrgID, f.secondAgent, freshToken})
	assertRecoveredRow(t, f, row.id, freshToken)
}

func revokeManagedRow(t *testing.T, f *agentMemoryFixture, id uuid.UUID) {
	t.Helper()
	f.execOwner(`UPDATE ibex_core.tokens
		SET is_revoked = true, revoked_at = NOW(), revoke_reason = 'test revoke'
		WHERE id = $1`, id.String())
}

func deleteManagedRow(t *testing.T, f *agentMemoryFixture, id uuid.UUID) {
	t.Helper()
	f.execOwner(`DELETE FROM ibex_core.tokens WHERE id = $1 AND is_revoked`, id.String())
}

func assertRevokedRowUnchanged(t *testing.T, f *agentMemoryFixture, before agentTokenRow) {
	t.Helper()
	after := f.row(before.id)
	if !after.revoked {
		t.Fatal("refused run cleared the revoked flag")
	}
	assertRowHashPrefixUnchanged(t, before, after)
}

func assertRowHashPrefixUnchanged(t *testing.T, before, after agentTokenRow) {
	t.Helper()
	if after.hash != before.hash {
		t.Fatalf("row hash changed: before=%q after=%q", before.hash, after.hash)
	}
	if after.prefix != before.prefix {
		t.Fatalf("row prefix changed: before=%q after=%q", before.prefix, after.prefix)
	}
}

func assertRecoveredRow(t *testing.T, f *agentMemoryFixture, oldID uuid.UUID, bearer string) {
	t.Helper()
	recovered := f.agentRows(f.secondAgent)
	if len(recovered) != 1 {
		t.Fatalf("recovery rows = %d, want 1", len(recovered))
	}
	if recovered[0].id == oldID {
		t.Fatal("recovery reused the deleted revoked row id")
	}
	assertAgentMemoryRow(t, recovered[0], f.secondAgent, bearer)
}

func TestBootstrapIntegrationAgentMemoryTokensRollsBackOrgMismatch(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, firstToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	rootRow := f.agentRows(f.first.AgentID)[0]
	secondRow := f.agentRows(f.secondAgent)[0]

	replacement := generatePAT(t)
	otherToken := generatePAT(t)
	err := f.runWithMapError(
		mapEntry{f.first.OrgID, f.first.AgentID, replacement},
		mapEntry{uuid.New(), f.secondAgent, otherToken},
	)
	assertAgentMemoryError(t, err, "entry 1", "not the bootstrapped organization")
	assertNoSecretEcho(t, err, replacement, otherToken)
	assertRowStillMatches(t, f, rootRow)
	assertRowStillMatches(t, f, secondRow)
}

func assertRowStillMatches(t *testing.T, f *agentMemoryFixture, before agentTokenRow) {
	t.Helper()
	after := f.row(before.id)
	assertRowHashPrefixUnchanged(t, before, after)
}

func TestBootstrapIntegrationAgentMemoryTokensRollbackOnSQLError(t *testing.T) {
	t.Run("insert rollback", func(t *testing.T) {
		assertInsertRollbackOnSQLError(t)
	})
	t.Run("update rollback", func(t *testing.T) {
		assertUpdateRollbackOnSQLError(t)
	})
}

func assertInsertRollbackOnSQLError(t *testing.T) {
	f := newAgentMemoryFixture(t)
	invalidAgent := uuid.New()
	firstInsert := generatePAT(t)
	secondInsert := generatePAT(t)
	err := f.runWithMapError(
		mapEntry{f.first.OrgID, f.secondAgent, firstInsert},
		mapEntry{f.first.OrgID, invalidAgent, secondInsert},
	)
	assertAgentMemoryError(t, err, "entry 1", "not an active agent", invalidAgent.String())
	assertNoSecretEcho(t, err, firstInsert, secondInsert)
	assertNoAgentRows(t, f, f.secondAgent)
}

func assertUpdateRollbackOnSQLError(t *testing.T) {
	f := newAgentMemoryFixture(t)
	firstToken := generatePAT(t)
	secondToken := generatePAT(t)
	f.runWithMap(
		mapEntry{f.first.OrgID, f.first.AgentID, firstToken},
		mapEntry{f.first.OrgID, f.secondAgent, secondToken},
	)
	before := f.agentRows(f.first.AgentID)[0]
	invalidAgent := uuid.New()
	firstUpdate := generatePAT(t)
	secondUpdate := generatePAT(t)
	err := f.runWithMapError(
		mapEntry{f.first.OrgID, f.first.AgentID, firstUpdate},
		mapEntry{f.first.OrgID, invalidAgent, secondUpdate},
	)
	assertAgentMemoryError(t, err, "entry 1", "not an active agent", invalidAgent.String())
	assertNoSecretEcho(t, err, firstUpdate, secondUpdate)
	assertRolledBackUpdate(t, f, before, firstToken)
}

func assertRolledBackUpdate(
	t *testing.T,
	f *agentMemoryFixture,
	before agentTokenRow,
	bearer string,
) {
	t.Helper()
	rows := f.agentRows(f.first.AgentID)
	if len(rows) != 1 {
		t.Fatalf("after rollback agent has %d managed rows, want 1", len(rows))
	}
	if rows[0].id != before.id {
		t.Fatal("rolled-back update changed the managed row id")
	}
	assertRowHashPrefixUnchanged(t, before, rows[0])
	assertAgentMemoryRow(t, rows[0], f.first.AgentID, bearer)
}

func TestBootstrapIntegrationAgentMemoryTokensRequireExistingOrg(t *testing.T) {
	skipWithoutPostgres(t)
	ownerDB, dsn := openIntegrationDB(t)
	testutil.ProvisionCapabilityLogins(t, dsn)
	cfg, bearer := newFirstRunMapConfig(t, dsn)
	t.Cleanup(func() { cleanupBootstrapOrg(t, ownerDB, cfg.OrgSlug) })
	bootstrapDB := openBootstrapPool(t, cfg)
	_, err := bootstrap(context.Background(), bootstrapDB, cfg)
	assertAgentMemoryError(t, err, "requires an existing organization")
	assertNoSecretEcho(t, err, bearer)
	assertNoOrganizations(t, ownerDB, cfg.OrgSlug)
}

func newFirstRunMapConfig(t *testing.T, dsn string) (bootstrapConfig, string) {
	t.Helper()
	cfg := newBootstrapConfig(
		t,
		openCapabilityDSN(t, dsn, "ibex_bootstrap", testutil.BootstrapLoginTestPassword),
		uuid.NewString(),
		"first-run-map@example.com",
	)
	cfg.OrgName = "First Run Map"
	cfg.MemoryToken = generatePAT(t)
	cfg.MemoryCredentialKey = testMemoryCredentialKeyBase64
	cfg.MemoryCredentialKeyID = "v1"
	cfg.AllowSecondOrg = true
	bearer := generatePAT(t)
	cfg.MemoryCredentials = mapJSON(mapEntry{uuid.New(), uuid.New(), bearer})
	return cfg, bearer
}

func assertNoOrganizations(t *testing.T, db *sql.DB, slug string) {
	t.Helper()
	if got := countOrganizations(t, db, slug); got != 0 {
		t.Fatalf("refused first run left %d organizations, want 0", got)
	}
}

func TestBootstrapIntegrationAgentMemoryTokenSQLError(t *testing.T) {
	f := newAgentMemoryFixture(t)
	_, tx := openServiceTx(t, f.ownerDB)
	cancelled, cancel := context.WithCancel(context.Background())
	cancel()
	entry := preparedAgentMemoryCredential{
		index: 0, orgID: f.first.OrgID, agentID: f.first.AgentID,
		token: generatePAT(t), hash: "hash-sql-error", prefix: "prefix-sql-error",
	}
	_, err := reconcileAgentMemoryCredential(
		testReconciler(cancelled, tx, f.first.OrgID, testMemoryCredentialKey(t)), entry,
	)
	if err == nil {
		t.Fatal("cancelled context did not fail the reconcile query")
	}
	assertAgentMemoryError(t, err, "write per-agent memory service token")
}
