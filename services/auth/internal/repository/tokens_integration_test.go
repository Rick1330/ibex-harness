//go:build integration

package repository_test

import (
	"context"
	"database/sql"
	"errors"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
	"github.com/Rick1330/ibex-harness/services/auth/internal/token"
	"github.com/google/uuid"
)

// TestTokensRepository_CreateToken proves the insert round-trips and returns the
// caller-supplied id.
func TestTokensRepository_CreateToken(t *testing.T) {
	repo, db := setupTokensRepo(t)
	orgID := testutil.SeedOrganization(t, db, "Create Org", "create-"+uuid.NewString()[:8])
	rowID := uuid.New()
	id, err := repo.CreateToken(context.Background(), repository.CreateTokenParams{
		ID: rowID.String(), OrgID: orgID, Name: "integration-create", Description: "desc",
		// A unique hash: tokens.hash is UNIQUE, so a fixed value makes the test
		// fail on the second run against the same database.
		Hash: "hash-" + rowID.String(), Prefix: "ibex_pat_" + rowID.String(), Permissions: 42,
	})
	if err != nil {
		t.Fatalf("CreateToken: %v", err)
	}
	if id != rowID.String() {
		t.Fatalf("id: got %s want %s", id, rowID.String())
	}
}

func TestTokensRepository_RevokeToken_ErrNotFound(t *testing.T) {
	repo, db := setupTokensRepo(t)
	orgID := testutil.SeedOrganization(t, db, "Revoke Org", "revoke-"+uuid.NewString()[:8])
	err := repo.RevokeToken(context.Background(), repository.RevokeTokenInput{OrgID: orgID, TokenID: uuid.NewString()})
	if !errors.Is(err, repository.ErrNotFound) {
		t.Fatalf("expected ErrNotFound, got %v", err)
	}
}

// TestTokensRepository_RevokeToken_HappyPath proves an active token is revoked
// from within its own organisation.
func TestTokensRepository_RevokeToken_HappyPath(t *testing.T) {
	repo, db := setupTokensRepo(t)
	orgID := testutil.SeedOrganization(t, db, "Revoke OK Org", "revoke-ok-"+uuid.NewString()[:8])
	tokenID := uuid.New()
	bearer := "ibex_pat_" + tokenID.String() + "_revokeme"
	prefix := "ibex_pat_" + tokenID.String()
	hash, err := token.HashForTest(bearer, token.DefaultArgon2Params())
	if err != nil {
		t.Fatalf("hash: %v", err)
	}
	id, err := repo.InsertTestToken(context.Background(), repository.TestTokenParams{
		OrgID: orgID, Prefix: prefix, Hash: hash, Name: "revoke-me", Permissions: 1,
	})
	if err != nil {
		t.Fatalf("insert: %v", err)
	}
	if err = repo.RevokeToken(context.Background(), repository.RevokeTokenInput{OrgID: orgID, TokenID: id}); err != nil {
		t.Fatalf("RevokeToken: %v", err)
	}
	_, err = repo.FindActiveByPrefix(context.Background(), prefix)
	if !errors.Is(err, sql.ErrNoRows) {
		t.Fatalf("revoked token should not be active: %v", err)
	}
}

func createTokenForAgent(t *testing.T, repo *repository.TokensRepository, orgID, agentID string) error {
	t.Helper()
	rowID := uuid.New()
	_, err := repo.CreateToken(context.Background(), repository.CreateTokenParams{
		ID: rowID.String(), OrgID: orgID, Name: "agent-bound", AgentID: &agentID,
		Hash: "hash-" + rowID.String(), Prefix: "ibex_pat_" + rowID.String(), Permissions: 1,
	})
	return err
}

func TestTokensRepository_CreateTokenRejectsInactiveAgent(t *testing.T) {
	repo, db := setupTokensRepo(t)
	orgID := testutil.SeedOrganization(t, db, "Inactive Agent Org", "inactive-"+uuid.NewString()[:8])
	userID := testutil.SeedUser(t, db, orgID, "inactive@example.com", "Inactive")
	activeID := testutil.SeedAgent(t, db, orgID, userID, "Active", "active-"+uuid.NewString()[:8])
	if err := createTokenForAgent(t, repo, orgID, activeID); err != nil {
		t.Fatalf("active agent token: %v", err)
	}
	for _, status := range []string{"paused", "archived", "suspended"} {
		agentID := testutil.SeedAgentWithStatus(t, db, orgID, userID, "Inactive", "inactive-"+status+"-"+uuid.NewString()[:6], status)
		err := createTokenForAgent(t, repo, orgID, agentID)
		if !errors.Is(err, repository.ErrTokenAgentInactive) {
			t.Fatalf("%s agent token err = %v, want ErrTokenAgentInactive", status, err)
		}
	}
}

type agentTokenTarget struct {
	orgID   string
	agentID string
}

func beginAgentArchiveWithConcurrentToken(
	t *testing.T,
	repo *repository.TokensRepository,
	db *sql.DB,
	target agentTokenTarget,
) (*sql.Tx, <-chan error) {
	t.Helper()
	ctx := context.Background()
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		t.Fatalf("begin archive tx: %v", err)
	}
	// nosemgrep: go_sql_rule-concat-sqli -- parameterised UPDATE, $1/$2 bound arguments
	if _, err := tx.ExecContext(ctx, `
		UPDATE ibex_core.agents SET status = 'archived'
		WHERE id = $1::uuid AND org_id = $2::uuid`, target.agentID, target.orgID); err != nil {
		_ = tx.Rollback()
		t.Fatalf("archive update: %v", err)
	}
	done := make(chan error, 1)
	go createAgentTokenConcurrently(ctx, repo, target, done)
	return tx, done
}

func createAgentTokenConcurrently(
	ctx context.Context,
	repo *repository.TokensRepository,
	target agentTokenTarget,
	done chan<- error,
) {
	rowID := uuid.New()
	_, err := repo.CreateToken(ctx, repository.CreateTokenParams{
		ID: rowID.String(), OrgID: target.orgID, Name: "race-agent-bound", AgentID: &target.agentID,
		Hash: "hash-" + rowID.String(), Prefix: "ibex_pat_" + rowID.String(), Permissions: 1,
	})
	done <- err
}

// waitForBlockedTokenInsert proves the concurrent insert actually reached the
// database and is waiting on the archive transaction's row lock, so a run
// where the goroutine starts late cannot pass on the post-commit status alone.
func waitForBlockedTokenInsert(t *testing.T, db *sql.DB, tx *sql.Tx) {
	t.Helper()
	ctx := context.Background()
	var archivePID int
	if err := tx.QueryRowContext(ctx, `SELECT pg_backend_pid()`).Scan(&archivePID); err != nil {
		t.Fatalf("read archive backend pid: %v", err)
	}
	deadline := time.Now().Add(5 * time.Second)
	for time.Now().Before(deadline) {
		var blocked int
		if err := db.QueryRowContext(ctx, `
			SELECT count(*) FROM pg_locks
			WHERE NOT granted AND $1::int = ANY(pg_blocking_pids(pid))`, archivePID).
			Scan(&blocked); err != nil {
			t.Fatalf("read pg_locks: %v", err)
		}
		if blocked > 0 {
			return
		}
		time.Sleep(20 * time.Millisecond)
	}
	t.Fatal("token insert never blocked on the archive transaction")
}

func assertTokenCreateRejectedAfterArchive(t *testing.T, done <-chan error) {
	t.Helper()
	select {
	case err := <-done:
		if !errors.Is(err, repository.ErrTokenAgentInactive) {
			t.Fatalf("race token err = %v, want ErrTokenAgentInactive", err)
		}
	case <-time.After(10 * time.Second):
		t.Fatal("token create did not finish after archive commit")
	}
}

func TestTokensRepository_CreateTokenWaitsForAgentArchiveAndRejects(t *testing.T) {
	repo, db := setupTokensRepo(t)
	orgID := testutil.SeedOrganization(t, db, "Race Agent Org", "race-"+uuid.NewString()[:8])
	userID := testutil.SeedUser(t, db, orgID, "race@example.com", "Race")
	target := agentTokenTarget{
		orgID:   orgID,
		agentID: testutil.SeedAgent(t, db, orgID, userID, "Race", "race-"+uuid.NewString()[:8]),
	}
	tx, done := beginAgentArchiveWithConcurrentToken(t, repo, db, target)
	waitForBlockedTokenInsert(t, db, tx)
	if err := tx.Commit(); err != nil {
		t.Fatalf("commit archive: %v", err)
	}
	assertTokenCreateRejectedAfterArchive(t, done)
}
