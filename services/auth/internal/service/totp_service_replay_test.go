package service_test

import (
	"context"
	"errors"
	"sync"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/services/auth/internal/service"
	"github.com/pquerna/otp/totp"
)

const stableStepMarginSeconds = 5

// awaitStableTOTPStep waits when the current time is close to a 30-second TOTP
// boundary so multi-call tests observe one step instead of crossing into the
// next one mid-test.
func awaitStableTOTPStep(t *testing.T) time.Time {
	t.Helper()
	now := time.Now().UTC()
	if rem := now.Unix() % 30; rem >= 30-stableStepMarginSeconds {
		time.Sleep(time.Duration(30-rem)*time.Second + 200*time.Millisecond)
		now = time.Now().UTC()
	}
	return now
}

func totpCodeAt(t *testing.T, secret string, at time.Time) string {
	t.Helper()
	code, err := totp.GenerateCode(secret, at)
	if err != nil {
		t.Fatal(err)
	}
	return code
}

func mustEnrollConfirmed(t *testing.T, svc *service.TotpService, store *memTOTPStore, ref service.TenantRef) string {
	t.Helper()
	if _, err := svc.BeginEnrollment(context.Background(), beginP(ref, "acct")); err != nil {
		t.Fatalf("begin: %v", err)
	}
	secret := store.plaintext(t, ref)
	code := totpCodeAt(t, secret, time.Now().UTC())
	if err := svc.ConfirmEnrollment(context.Background(), confirmP(ref, code)); err != nil {
		t.Fatalf("confirm: %v", err)
	}
	return secret
}

func newReplayService(t *testing.T) (*service.TotpService, *memTOTPStore) {
	t.Helper()
	kek, mk := mustMasterEncoded(t)
	store := &memTOTPStore{master: mk}
	svc, err := service.NewTotpService(store, kek, true, mustIssuer(t))
	if err != nil {
		t.Fatal(err)
	}
	return svc, store
}

func TestUnit_TotpService_StepUpRejectsReplayedCode(t *testing.T) {
	t.Parallel()
	svc, store := newReplayService(t)
	ref := service.TenantRef{Org: "replay-org", User: "replay-user"}
	now := awaitStableTOTPStep(t)
	secret := mustEnrollConfirmed(t, svc, store, ref)
	code := totpCodeAt(t, secret, now)

	tok, exp, err := svc.CreateStepUp(context.Background(), stepUpP(ref, code, 7))
	if err != nil {
		t.Fatalf("first step-up: %v", err)
	}
	if tok == "" || exp.IsZero() {
		t.Fatalf("first step-up tok=%q exp=%v", tok, exp)
	}
	tok, exp, err = svc.CreateStepUp(context.Background(), stepUpP(ref, code, 7))
	if !errors.Is(err, service.ErrTOTPInvalidCode) {
		t.Fatalf("replay err = %v, want ErrTOTPInvalidCode", err)
	}
	if tok != "" || !exp.IsZero() {
		t.Fatalf("replay issued proof tok=%q exp=%v", tok, exp)
	}
}

func TestUnit_TotpService_StepUpAcceptsNextStepAndRejectsOlder(t *testing.T) {
	t.Parallel()
	svc, store := newReplayService(t)
	ref := service.TenantRef{Org: "next-org", User: "next-user"}
	now := awaitStableTOTPStep(t)
	secret := mustEnrollConfirmed(t, svc, store, ref)

	nextCode := totpCodeAt(t, secret, now.Add(30*time.Second))
	if _, _, err := svc.CreateStepUp(context.Background(), stepUpP(ref, nextCode, 7)); err != nil {
		t.Fatalf("next-step step-up: %v", err)
	}
	for _, tc := range []struct {
		name string
		at   time.Time
	}{
		{name: "current step is now older", at: now},
		{name: "previous step is older", at: now.Add(-30 * time.Second)},
	} {
		if _, _, err := svc.CreateStepUp(
			context.Background(), stepUpP(ref, totpCodeAt(t, secret, tc.at), 7),
		); !errors.Is(err, service.ErrTOTPInvalidCode) {
			t.Fatalf("%s: err = %v, want ErrTOTPInvalidCode", tc.name, err)
		}
	}
}

type allowAllAttemptGate struct{}

func (allowAllAttemptGate) Allow(service.TenantRef) error { return nil }
func (allowAllAttemptGate) Reset(service.TenantRef)       {}
func (allowAllAttemptGate) Fail(service.TenantRef)        {}
func (allowAllAttemptGate) Release(service.TenantRef)     {}

func TestUnit_TotpService_StepUpConcurrentSameCode(t *testing.T) {
	t.Parallel()
	svc, store := newReplayService(t)
	svc.WithAttemptGate(allowAllAttemptGate{})
	ref := service.TenantRef{Org: "race-org", User: "race-user"}
	now := awaitStableTOTPStep(t)
	secret := mustEnrollConfirmed(t, svc, store, ref)
	code := totpCodeAt(t, secret, now)

	const workers = 8
	type result struct {
		tok string
		err error
	}
	results := make(chan result, workers)
	var wg sync.WaitGroup
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			tok, _, err := svc.CreateStepUp(context.Background(), stepUpP(ref, code, 7))
			results <- result{tok: tok, err: err}
		}()
	}
	wg.Wait()
	close(results)
	succeeded := 0
	for res := range results {
		switch {
		case res.err == nil:
			if res.tok == "" {
				t.Fatal("winner returned empty token")
			}
			succeeded++
		case errors.Is(res.err, service.ErrTOTPInvalidCode):
			if res.tok != "" {
				t.Fatal("loser returned a token")
			}
		default:
			t.Fatalf("unexpected concurrent error: %v", res.err)
		}
	}
	if succeeded != 1 {
		t.Fatalf("concurrent step-ups succeeded = %d, want exactly 1", succeeded)
	}
}

type errConsumeStore struct {
	*memTOTPStore
	consumeErr error
}

func (e *errConsumeStore) ConsumeStep(
	ctx context.Context, orgID, userID string, step int64,
) (bool, error) {
	if e.consumeErr != nil {
		return false, e.consumeErr
	}
	return e.memTOTPStore.ConsumeStep(ctx, orgID, userID, step)
}

func TestUnit_TotpService_StepUpStoreErrorReleasesAttemptGate(t *testing.T) {
	t.Parallel()
	kek, mk := mustMasterEncoded(t)
	store := &memTOTPStore{master: mk}
	consumeErr := errors.New("consume store down")
	svc, err := service.NewTotpService(&errConsumeStore{
		memTOTPStore: store, consumeErr: consumeErr,
	}, kek, true, mustIssuer(t))
	if err != nil {
		t.Fatal(err)
	}
	gate := mustRedisGate(t, 1)
	svc.WithAttemptGate(gate)
	ref := service.TenantRef{Org: "err-org", User: "err-user"}
	now := awaitStableTOTPStep(t)
	secret := mustEnrollConfirmed(t, svc, store, ref)
	code := totpCodeAt(t, secret, now)

	tok, _, err := svc.CreateStepUp(context.Background(), stepUpP(ref, code, 7))
	if !errors.Is(err, consumeErr) {
		t.Fatalf("step-up err = %v, want %v", err, consumeErr)
	}
	if tok != "" {
		t.Fatal("store error issued a token")
	}
	if err := gate.Allow(ref); err != nil {
		t.Fatalf("attempt reservation was not released: %v", err)
	}
}

func TestUnit_TotpService_StepUpReplayLocksOut(t *testing.T) {
	t.Parallel()
	svc, store := newReplayService(t)
	ref := service.TenantRef{Org: "lock-org", User: "lock-user"}
	now := awaitStableTOTPStep(t)
	secret := mustEnrollConfirmed(t, svc, store, ref)
	code := totpCodeAt(t, secret, now)

	if _, _, err := svc.CreateStepUp(context.Background(), stepUpP(ref, code, 7)); err != nil {
		t.Fatalf("first step-up: %v", err)
	}
	for i := 0; i < 5; i++ {
		if _, _, err := svc.CreateStepUp(
			context.Background(), stepUpP(ref, code, 7),
		); !errors.Is(err, service.ErrTOTPInvalidCode) {
			t.Fatalf("replay %d: err = %v, want ErrTOTPInvalidCode", i, err)
		}
	}
	if _, _, err := svc.CreateStepUp(
		context.Background(), stepUpP(ref, code, 7),
	); !errors.Is(err, service.ErrTOTPLockedOut) {
		t.Fatalf("after limit: err = %v, want ErrTOTPLockedOut", err)
	}
}
