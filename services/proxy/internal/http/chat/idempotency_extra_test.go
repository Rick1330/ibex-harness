package chat

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/Rick1330/ibex-harness/packages/idempotency"
	"github.com/Rick1330/ibex-harness/packages/logger"
	"github.com/Rick1330/ibex-harness/packages/metrics"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/auth"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/llm"
	"github.com/Rick1330/ibex-harness/services/proxy/internal/validation"
	"github.com/alicebob/miniredis/v2"
	"github.com/google/uuid"
	"github.com/redis/go-redis/v9"
)

const testChatOrgID = "11111111-1111-4111-8111-111111111111"

type errIdempotencyStore struct {
	claimErr   error
	commitErr  error
	releaseErr error
	claimOut   idempotency.Outcome
}

func (e errIdempotencyStore) Claim(context.Context, idempotency.Token, idempotency.Fingerprint) (idempotency.Outcome, error) {
	if e.claimErr != nil {
		return idempotency.Outcome{}, e.claimErr
	}
	return e.claimOut, nil
}

func (e errIdempotencyStore) Commit(context.Context, idempotency.Token, idempotency.Record) error {
	return e.commitErr
}

func (e errIdempotencyStore) Release(context.Context, idempotency.Token, idempotency.Fingerprint) error {
	return e.releaseErr
}

func TestUnit_OrgIDFromAuth(t *testing.T) {
	t.Parallel()
	req := httptest.NewRequest(http.MethodPost, "/", nil)
	if _, ok := orgIDFromAuth(req); ok {
		t.Fatal("expected missing auth")
	}
	req = req.WithContext(auth.WithContext(req.Context(), &auth.ValidateResult{OrgID: uuid.Nil}))
	if _, ok := orgIDFromAuth(req); ok {
		t.Fatal("expected invalid uuid")
	}
	org := uuid.MustParse(testChatOrgID)
	req = req.WithContext(auth.WithContext(context.Background(), &auth.ValidateResult{OrgID: org}))
	got, ok := orgIDFromAuth(req)
	if !ok || got != org {
		t.Fatalf("got %v ok=%v", got, ok)
	}
}

func TestUnit_HandleClaimOutcome_Default(t *testing.T) {
	t.Parallel()
	id := Idempotency{Metrics: metrics.NewProxy("t"), DocsBase: "", Log: logger.Discard("t")}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/", nil)
	claim, cont := id.handleOutcome(claimOutcomeParams{
		w: rec, r: req, orgID: uuid.New(), key: "k", fp: "fp",
		out: idempotency.Outcome{Kind: idempotency.Kind(99)},
	})
	if claim != nil || !cont {
		t.Fatalf("default: claim=%v cont=%v", claim, cont)
	}
}

func testRedisStore(t *testing.T) (idempotency.Store, *miniredis.Miniredis) {
	t.Helper()
	mr := miniredis.RunT(t)
	client := redis.NewClient(&redis.Options{Addr: mr.Addr()})
	t.Cleanup(func() {
		if err := client.Close(); err != nil {
			t.Errorf("redis close: %v", err)
		}
	})
	store, err := idempotency.NewRedisStore(client, idempotency.Config{TTL: time.Hour})
	if err != nil {
		t.Fatalf("NewRedisStore: %v", err)
	}
	return store, mr
}

func newIdForStore(store idempotency.Store) Idempotency {
	return Idempotency{
		Store: store, Timeout: time.Second,
		Metrics: metrics.NewProxy("t"), Log: logger.Discard("t"),
	}
}

type claimSeed struct {
	store idempotency.Store
	org   uuid.UUID
	key   string
	fp    idempotency.Fingerprint
}

func seedClaimForKey(t *testing.T, in claimSeed) (idempotency.Token, *Claim) {
	t.Helper()
	tkn := idempotency.Token{OrgID: in.org, Key: in.key}
	claim := &Claim{OrgID: in.org, Key: in.key, FP: in.fp}
	if _, err := in.store.Claim(context.Background(), tkn, in.fp); err != nil {
		t.Fatal(err)
	}
	return tkn, claim
}

func TestUnit_FinishIdempotency_OversizedReleases(t *testing.T) {
	t.Parallel()
	mrStore, _ := testRedisStore(t)
	id := newIdForStore(mrStore)
	org := uuid.MustParse(testChatOrgID)
	fp := idempotency.Fingerprint("fp")
	tkn, claim := seedClaimForKey(t, claimSeed{store: mrStore, org: org, key: "big", fp: fp})
	body := make([]byte, validation.MaxProviderResponseBytes+1)
	id.Finish(claim, http.StatusOK, body)
	out, err := mrStore.Claim(context.Background(), tkn, fp)
	if err != nil {
		t.Fatal(err)
	}
	if out.Kind != idempotency.KindMiss {
		t.Fatalf("after oversized release Kind=%v want Miss", out.Kind)
	}
}

func TestUnit_CommitAndRelease_ErrorPaths(t *testing.T) {
	t.Parallel()
	id := Idempotency{
		Store: errIdempotencyStore{
			commitErr:  context.DeadlineExceeded,
			releaseErr: context.DeadlineExceeded,
		},
		Timeout: time.Millisecond,
		Metrics: metrics.NewProxy("t"),
		Log:     logger.Discard("t"),
	}
	claim := &Claim{OrgID: uuid.New(), Key: "k", FP: "fp"}
	id.commit(claim, 200, []byte(`{}`))
	id.release(claim)
}

func TestUnit_ClaimIdempotency_InvalidOrgSkips(t *testing.T) {
	t.Parallel()
	id := Idempotency{
		Store:   idempotency.Noop(),
		Metrics: metrics.NewProxy("t"),
		Log:     logger.Discard("t"),
	}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/", nil)
	req = req.WithContext(auth.WithContext(req.Context(), &auth.ValidateResult{OrgID: uuid.Nil}))
	claim, cont := id.claim(rec, req, &llm.ChatCompletionRequest{Model: "m"}, "k")
	if claim != nil || !cont {
		t.Fatalf("claim=%v cont=%v", claim, cont)
	}
}

func TestUnit_ResolveIdempotency_NilStore(t *testing.T) {
	t.Parallel()
	id := Idempotency{Metrics: metrics.NewProxy("t"), Log: logger.Discard("t")}
	rec := httptest.NewRecorder()
	req := httptest.NewRequest(http.MethodPost, "/", nil)
	req.Header.Set(idempotencyHeader, "k")
	claim, cont := id.Resolve(rec, req, &llm.ChatCompletionRequest{Model: "m"})
	if claim != nil || !cont {
		t.Fatalf("nil store: claim=%v cont=%v", claim, cont)
	}
}

func TestUnit_CapturingWriter_CapAndStatus(t *testing.T) {
	t.Parallel()
	inner := httptest.NewRecorder()
	cw := &CapturingWriter{ResponseWriter: inner}
	n, err := cw.Write([]byte("hi"))
	if err != nil {
		t.Fatalf("write err=%v", err)
	}
	if n != 2 {
		t.Fatalf("write n=%d want 2", n)
	}
	if cw.Status != http.StatusOK {
		t.Fatalf("status=%d want %d", cw.Status, http.StatusOK)
	}
	if string(cw.CapturedBody()) != "hi" {
		t.Fatalf("body=%q", cw.CapturedBody())
	}
	big := []byte(strings.Repeat("x", int(validation.MaxProviderResponseBytes)))
	cw2 := &CapturingWriter{ResponseWriter: httptest.NewRecorder()}
	_, _ = cw2.Write(big)
	_, _ = cw2.Write([]byte("y"))
	if !cw2.ExceededLimit() {
		t.Fatal("expected ExceededLimit")
	}
	if cw2.CapturedBody() != nil {
		t.Fatal("expected captured body to be nil after cap")
	}
}

func TestUnit_CapturingWriter_FirstHeaderWins(t *testing.T) {
	t.Parallel()
	inner := httptest.NewRecorder()
	cw := &CapturingWriter{ResponseWriter: inner}
	cw.WriteHeader(http.StatusAccepted)
	cw.WriteHeader(http.StatusInternalServerError)
	_, _ = cw.Write([]byte(`{"ok":true}`))

	if cw.Status != http.StatusAccepted {
		t.Fatalf("captured status=%d want %d", cw.Status, http.StatusAccepted)
	}
	if inner.Code != http.StatusAccepted {
		t.Fatalf("forwarded status=%d want %d", inner.Code, http.StatusAccepted)
	}
}

func TestUnit_FinishCapture_CappedReleases(t *testing.T) {
	t.Parallel()
	mrStore, _ := testRedisStore(t)
	id := newIdForStore(mrStore)
	org := uuid.MustParse(testChatOrgID)
	fp := idempotency.Fingerprint("fp")
	tkn, claim := seedClaimForKey(t, claimSeed{store: mrStore, org: org, key: "cap", fp: fp})
	cw := &CapturingWriter{ResponseWriter: httptest.NewRecorder(), Status: http.StatusBadRequest}
	big := []byte(strings.Repeat("x", int(validation.MaxProviderResponseBytes)+1))
	_, _ = cw.Write(big)
	id.FinishCapture(claim, cw)
	out, err := mrStore.Claim(context.Background(), tkn, fp)
	if err != nil {
		t.Fatal(err)
	}
	if out.Kind != idempotency.KindMiss {
		t.Fatalf("kind=%v want miss after release", out.Kind)
	}
}

func TestUnit_FinishIdempotency_NilClaim(t *testing.T) {
	t.Parallel()
	id := Idempotency{Store: idempotency.Noop()}
	id.Finish(nil, 200, []byte(`{}`))
}

func TestFingerprint_coversToolsAndToolChoice(t *testing.T) {
	t.Parallel()
	base := &llm.ChatCompletionRequest{
		Model:    "gpt-4o",
		Messages: []llm.Message{{Role: "user", Content: "hi"}},
	}
	got, err := fingerprintRequest(base, "chat", false)
	if err != nil {
		t.Fatalf("base: %v", err)
	}

	withTools := *base
	withTools.Tools = json.RawMessage(`[{"type":"function","function":{"name":"f"}}]`)
	toolsFP, err := fingerprintRequest(&withTools, "chat", false)
	if err != nil {
		t.Fatalf("with tools: %v", err)
	}
	if toolsFP == got {
		t.Fatal("adding tools did not change the fingerprint; a reused key would replay a stale tool set")
	}

	withChoice := *base
	withChoice.ToolChoice = json.RawMessage(`"required"`)
	choiceFP, err := fingerprintRequest(&withChoice, "chat", false)
	if err != nil {
		t.Fatalf("with tool_choice: %v", err)
	}
	if choiceFP == got {
		t.Fatal("changing tool_choice did not change the fingerprint")
	}
}
