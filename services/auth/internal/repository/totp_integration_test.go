//go:build integration

package repository_test

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/infra/testing/testutil"
	"github.com/Rick1330/ibex-harness/services/auth/internal/repository"
	"github.com/google/uuid"
)

func newTotpRepo(t *testing.T) (*repository.TotpSecretRepo, string, string) {
	t.Helper()
	dsn, cleanup := testutil.SetupPostgres(t)
	t.Cleanup(cleanup)
	db := testutil.OpenDB(t, dsn)
	t.Cleanup(func() { _ = db.Close() })
	orgID := testutil.SeedOrganization(t, db, "TOTP Org", "totp-"+uuid.NewString()[:8])
	userID := testutil.SeedUser(t, db, orgID, "totp-"+uuid.NewString()[:8]+"@example.com", "TOTP User")
	return repository.NewTotpSecretRepo(db), orgID, userID
}

func mustGet(t *testing.T, repo *repository.TotpSecretRepo, orgID, userID string) repository.TotpSecretRow {
	t.Helper()
	got, err := repo.Get(context.Background(), orgID, userID)
	if err != nil {
		t.Fatalf("get: %v", err)
	}
	return got
}

func TestIntegration_TotpSecretRepo_EmptyGet(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	if _, err := repo.Get(context.Background(), orgID, userID); !errors.Is(err, repository.ErrTotpSecretNotFound) {
		t.Fatalf("empty get: %v", err)
	}
}

func TestIntegration_TotpSecretRepo_UpsertAndReplace(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	ctx := context.Background()
	row := repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: []byte("cipher-one"), WrappedDEK: []byte("dek-one"), EncryptionKeyID: "v1",
	}
	if err := repo.UpsertPending(ctx, row); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	got := mustGet(t, repo, orgID, userID)
	if string(got.Ciphertext) != "cipher-one" {
		t.Fatalf("ciphertext=%q", got.Ciphertext)
	}
	if got.ConfirmedAt.Valid {
		t.Fatal("expected pending")
	}
	row.Ciphertext = []byte("cipher-two")
	row.WrappedDEK = []byte("dek-two")
	if err := repo.UpsertPending(ctx, row); err != nil {
		t.Fatalf("replace: %v", err)
	}
	got = mustGet(t, repo, orgID, userID)
	if string(got.Ciphertext) != "cipher-two" {
		t.Fatalf("ciphertext=%q", got.Ciphertext)
	}
}

func TestIntegration_TotpSecretRepo_ConfirmCAS(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	ctx := context.Background()
	ct := []byte("cipher-two")
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: ct, WrappedDEK: []byte("dek-two"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	at := time.Now().UTC().Truncate(time.Second)
	err := repo.ConfirmCiphertext(ctx, repository.ConfirmCiphertextParams{
		OrgID: orgID, UserID: userID, Ciphertext: []byte("wrong"), At: at,
	})
	if !errors.Is(err, repository.ErrTotpSecretNotFound) {
		t.Fatalf("cas miss: %v", err)
	}
	if err := repo.ConfirmCiphertext(ctx, repository.ConfirmCiphertextParams{
		OrgID: orgID, UserID: userID, Ciphertext: ct, At: at,
	}); err != nil {
		t.Fatalf("confirm cas: %v", err)
	}
	got := mustGet(t, repo, orgID, userID)
	if !got.ConfirmedAt.Valid {
		t.Fatal("expected confirmed")
	}
	if err := repo.Confirm(ctx, orgID, userID, at.Add(time.Minute)); !errors.Is(err, repository.ErrTotpSecretNotFound) {
		t.Fatalf("reconfirm: %v", err)
	}
}

func TestIntegration_TotpSecretRepo_ReEnroll(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	ctx := context.Background()
	ct := []byte("cipher-two")
	at := time.Now().UTC().Truncate(time.Second)
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: ct, WrappedDEK: []byte("dek-two"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	if err := repo.ConfirmCiphertext(ctx, repository.ConfirmCiphertextParams{
		OrgID: orgID, UserID: userID, Ciphertext: ct, At: at,
	}); err != nil {
		t.Fatalf("confirm: %v", err)
	}
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: []byte("cipher-three"), WrappedDEK: []byte("dek-3"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("re-upsert: %v", err)
	}
	got := mustGet(t, repo, orgID, userID)
	if got.ConfirmedAt.Valid {
		t.Fatal("expected pending again")
	}
	if err := repo.Confirm(ctx, orgID, userID, at); err != nil {
		t.Fatalf("legacy confirm: %v", err)
	}
}

func seedConfirmedTotp(t *testing.T, repo *repository.TotpSecretRepo, orgID, userID string) {
	t.Helper()
	ctx := context.Background()
	ct := []byte("cipher-" + uuid.NewString())
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: ct, WrappedDEK: []byte("dek"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	if err := repo.ConfirmCiphertext(ctx, repository.ConfirmCiphertextParams{
		OrgID: orgID, UserID: userID, Ciphertext: ct, At: time.Now().UTC(),
	}); err != nil {
		t.Fatalf("confirm: %v", err)
	}
}

type totpTarget struct {
	repo   *repository.TotpSecretRepo
	orgID  string
	userID string
}

func (target totpTarget) consumeStep(step int64) (bool, error) {
	return target.repo.ConsumeStep(context.Background(), target.orgID, target.userID, step)
}

func mustConsumeStep(t *testing.T, target totpTarget, step int64, want bool) {
	t.Helper()
	got, err := target.consumeStep(step)
	if err != nil {
		t.Fatalf("ConsumeStep(%d): %v", step, err)
	}
	if got != want {
		t.Fatalf("ConsumeStep(%d) = %v, want %v", step, got, want)
	}
}

func TestIntegration_TotpSecretRepo_ConsumeStep(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	seedConfirmedTotp(t, repo, orgID, userID)
	target := totpTarget{repo: repo, orgID: orgID, userID: userID}

	const first int64 = 1_000_000
	mustConsumeStep(t, target, first, true)
	mustConsumeStep(t, target, first, false) // same step replayed
	mustConsumeStep(t, target, first+1, true)
	mustConsumeStep(t, target, first, false) // older step
	mustConsumeStep(t, target, first+1, false)

	got := mustGet(t, repo, orgID, userID)
	if !got.LastUsedStep.Valid || got.LastUsedStep.Int64 != first+1 {
		t.Fatalf("last_used_step = %+v, want %d", got.LastUsedStep, first+1)
	}

	if err := repo.UpsertPending(context.Background(), repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: []byte("cipher-new"), WrappedDEK: []byte("dek-new"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("re-enroll: %v", err)
	}
	got = mustGet(t, repo, orgID, userID)
	if got.LastUsedStep.Valid {
		t.Fatalf("re-enrollment kept last_used_step: %+v", got.LastUsedStep)
	}
}

func TestIntegration_TotpSecretRepo_ConsumeStepRequiresConfirmed(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	ctx := context.Background()
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgID, UserID: userID,
		Ciphertext: []byte("pending"), WrappedDEK: []byte("dek"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("upsert: %v", err)
	}
	mustConsumeStep(t, totpTarget{repo: repo, orgID: orgID, userID: userID}, 123, false)
	got := mustGet(t, repo, orgID, userID)
	if got.LastUsedStep.Valid {
		t.Fatalf("pending row got last_used_step: %+v", got.LastUsedStep)
	}
}

func TestIntegration_TotpSecretRepo_ConsumeStepConcurrent(t *testing.T) {
	t.Parallel()
	repo, orgID, userID := newTotpRepo(t)
	seedConfirmedTotp(t, repo, orgID, userID)

	const step int64 = 777_777
	const workers = 8
	results, errs := runConcurrentConsumes(totpTarget{repo: repo, orgID: orgID, userID: userID}, step, workers)
	if len(errs) != 0 {
		t.Fatalf("concurrent ConsumeStep errors: %v", errs)
	}
	if winners := countTrue(results); winners != 1 {
		t.Fatalf("concurrent ConsumeStep winners = %d, want exactly 1", winners)
	}
	got := mustGet(t, repo, orgID, userID)
	if !got.LastUsedStep.Valid || got.LastUsedStep.Int64 != step {
		t.Fatalf("last_used_step = %+v, want %d", got.LastUsedStep, step)
	}
}

type consumeRun struct {
	target  totpTarget
	step    int64
	results chan<- bool
	errs    chan<- error
	wg      *sync.WaitGroup
}

func (run consumeRun) worker() {
	defer run.wg.Done()
	ok, err := run.target.consumeStep(run.step)
	if err != nil {
		run.errs <- err
		return
	}
	run.results <- ok
}

func runConcurrentConsumes(target totpTarget, step int64, workers int) ([]bool, []error) {
	results := make(chan bool, workers)
	errs := make(chan error, workers)
	var wg sync.WaitGroup
	run := consumeRun{target: target, step: step, results: results, errs: errs, wg: &wg}
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go run.worker()
	}
	wg.Wait()
	close(results)
	close(errs)
	return collectChan(results), collectChan(errs)
}

func collectChan[T any](ch <-chan T) []T {
	out := make([]T, 0, cap(ch))
	for v := range ch {
		out = append(out, v)
	}
	return out
}

func countTrue(results []bool) int {
	counts := make(map[bool]int, 2)
	for _, ok := range results {
		counts[ok]++
	}
	return counts[true]
}

func TestIntegration_TotpSecretRepo_ConsumeStepCrossTenantDenied(t *testing.T) {
	t.Parallel()
	dsn, cleanup := testutil.SetupPostgres(t)
	t.Cleanup(cleanup)
	db := testutil.OpenDB(t, dsn)
	t.Cleanup(func() { _ = db.Close() })

	orgA := testutil.SeedOrganization(t, db, "TOTP Consume A", "totp-ca-"+uuid.NewString()[:8])
	userA := testutil.SeedUser(t, db, orgA, "totp-ca-"+uuid.NewString()[:8]+"@example.com", "User A")
	orgB := testutil.SeedOrganization(t, db, "TOTP Consume B", "totp-cb-"+uuid.NewString()[:8])
	repo := repository.NewTotpSecretRepo(db)
	seedConfirmedTotp(t, repo, orgA, userA)

	mustConsumeStep(t, totpTarget{repo: repo, orgID: orgB, userID: userA}, 55, false)
	got := mustGet(t, repo, orgA, userA)
	if got.LastUsedStep.Valid {
		t.Fatalf("cross-tenant consume advanced org A row: %+v", got.LastUsedStep)
	}
	mustConsumeStep(t, totpTarget{repo: repo, orgID: orgA, userID: userA}, 55, true)
}

func TestIntegration_TotpSecretRepo_CrossTenantDenied(t *testing.T) {
	t.Parallel()
	dsn, cleanup := testutil.SetupPostgres(t)
	t.Cleanup(cleanup)
	db := testutil.OpenDB(t, dsn)
	t.Cleanup(func() { _ = db.Close() })

	orgA := testutil.SeedOrganization(t, db, "TOTP Org A", "totp-a-"+uuid.NewString()[:8])
	userA := testutil.SeedUser(t, db, orgA, "totp-a-"+uuid.NewString()[:8]+"@example.com", "User A")
	orgB := testutil.SeedOrganization(t, db, "TOTP Org B", "totp-b-"+uuid.NewString()[:8])
	repo := repository.NewTotpSecretRepo(db)
	ctx := context.Background()

	ct := []byte("cipher-org-a")
	if err := repo.UpsertPending(ctx, repository.TotpSecretRow{
		OrgID: orgA, UserID: userA,
		Ciphertext: ct, WrappedDEK: []byte("dek-a"), EncryptionKeyID: "v1",
	}); err != nil {
		t.Fatalf("upsert A: %v", err)
	}

	if _, err := repo.Get(ctx, orgB, userA); !errors.Is(err, repository.ErrTotpSecretNotFound) {
		t.Fatalf("cross-tenant get: %v", err)
	}
	err := repo.ConfirmCiphertext(ctx, repository.ConfirmCiphertextParams{
		OrgID: orgB, UserID: userA, Ciphertext: ct, At: time.Now().UTC(),
	})
	if !errors.Is(err, repository.ErrTotpSecretNotFound) {
		t.Fatalf("cross-tenant confirm: %v", err)
	}
	got := mustGet(t, repo, orgA, userA)
	if got.ConfirmedAt.Valid {
		t.Fatal("org A row must remain pending")
	}
}
