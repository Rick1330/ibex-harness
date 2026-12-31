package http

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"

	"github.com/Rick1330/ibex-harness/packages/budgetledger"
)

// These tests pin the ADR-0106 §4 budget reservation key vectors against the
// Go proxy's chat reservation scheme and assert that it stays namespace-disjoint
// from the Python worker's extraction scheme.
const (
	reservationKeyVectorsRelativePath = "engineering/architecture-v2/contracts/budget-reservation-keys-v1-vectors.json"
	reservationKeyVectorsFormat       = "budget-reservation-keys.v1"
	reservationKeyVectorsContract     = "budget-reservation.v1"
	reservationKeyVectorsHash         = "sha256"
)

var lowercaseHexSHA256 = regexp.MustCompile(`^[0-9a-f]{64}$`)

type goChatVector struct {
	Name        string `json:"name"`
	RequestID   string `json:"request_id"`
	Key         string `json:"key"`
	RequestHash string `json:"request_hash"`
}

type pythonExtractionVector struct {
	Name        string `json:"name"`
	SessionID   string `json:"session_id"`
	Key         string `json:"key"`
	RequestHash string `json:"request_hash"`
}

type reservationKeyVectors struct {
	Format           string                   `json:"format"`
	Contract         string                   `json:"contract"`
	Hash             string                   `json:"hash"`
	GoChat           []goChatVector           `json:"go_chat"`
	PythonExtraction []pythonExtractionVector `json:"python_extraction"`
}

func loadReservationKeyVectors(t *testing.T) reservationKeyVectors {
	t.Helper()
	path := filepath.Join("..", "..", "..", "..", filepath.FromSlash(reservationKeyVectorsRelativePath))
	// nosemgrep: go_filesystem_rule-fileread -- fixed repository-relative path built from a constant; no user input.
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("read reservation key vectors: %v", err)
	}
	var vectors reservationKeyVectors
	if err := json.Unmarshal(raw, &vectors); err != nil {
		t.Fatalf("parse reservation key vectors: %v", err)
	}
	return vectors
}

func checkVectorName(t *testing.T, names map[string]struct{}, name string) {
	t.Helper()
	if name == "" {
		t.Fatal("vector has empty name")
	}
	if _, dup := names[name]; dup {
		t.Fatalf("duplicate vector name %q across reservation key schemes", name)
	}
	names[name] = struct{}{}
}

func checkRequestHash(t *testing.T, name, requestHash string) {
	t.Helper()
	if !lowercaseHexSHA256.MatchString(requestHash) {
		t.Fatalf("%s: request_hash %q is not 64 lowercase hex characters", name, requestHash)
	}
}

func TestBudgetReservationKeyVectorsHeader(t *testing.T) {
	t.Parallel()
	vectors := loadReservationKeyVectors(t)
	if vectors.Format != reservationKeyVectorsFormat {
		t.Fatalf("format = %q want %q", vectors.Format, reservationKeyVectorsFormat)
	}
	if vectors.Contract != reservationKeyVectorsContract {
		t.Fatalf("contract = %q want %q", vectors.Contract, reservationKeyVectorsContract)
	}
	if vectors.Hash != reservationKeyVectorsHash {
		t.Fatalf("hash = %q want %q", vectors.Hash, reservationKeyVectorsHash)
	}
	if len(vectors.GoChat) == 0 {
		t.Fatal("go_chat vectors are empty")
	}
	if len(vectors.PythonExtraction) == 0 {
		t.Fatal("python_extraction vectors are empty")
	}

	names := make(map[string]struct{}, len(vectors.GoChat)+len(vectors.PythonExtraction))
	for _, v := range vectors.GoChat {
		checkVectorName(t, names, v.Name)
		checkRequestHash(t, v.Name, v.RequestHash)
	}
	for _, v := range vectors.PythonExtraction {
		checkVectorName(t, names, v.Name)
		checkRequestHash(t, v.Name, v.RequestHash)
	}
}

func TestBudgetReservationKeyChatVectors(t *testing.T) {
	t.Parallel()
	vectors := loadReservationKeyVectors(t)
	for _, v := range vectors.GoChat {
		ctx := WithRequestID(context.Background(), v.RequestID)
		if got := budgetReservationKey(ctx); got != v.Key {
			t.Fatalf("%s: budgetReservationKey = %q want %q", v.Name, got, v.Key)
		}
		if got := budgetledger.HashRequest([]byte(v.Key)); got != v.RequestHash {
			t.Fatalf("%s: HashRequest = %q want %q", v.Name, got, v.RequestHash)
		}
		if !strings.HasPrefix(v.Key, "chat:") {
			t.Fatalf("%s: key %q must start with chat:", v.Name, v.Key)
		}
	}
}

func requireKeyPrefix(t *testing.T, name, key, prefix string) {
	t.Helper()
	if !strings.HasPrefix(key, prefix) {
		t.Fatalf("%s key %q must start with %s", name, key, prefix)
	}
}

func requireKeyNotPrefix(t *testing.T, name, key, prefix string) {
	t.Helper()
	if strings.HasPrefix(key, prefix) {
		t.Fatalf("%s key %q must not start with %s", name, key, prefix)
	}
}

func goChatKeySet(t *testing.T, vectors reservationKeyVectors) map[string]struct{} {
	t.Helper()
	keys := make(map[string]struct{}, len(vectors.GoChat))
	for _, v := range vectors.GoChat {
		requireKeyPrefix(t, "go_chat "+v.Name, v.Key, "chat:")
		requireKeyNotPrefix(t, "go_chat "+v.Name, v.Key, "extraction:")
		keys[v.Key] = struct{}{}
	}
	return keys
}

func pythonExtractionKeySet(
	t *testing.T, vectors reservationKeyVectors, goKeys map[string]struct{},
) map[string]struct{} {
	t.Helper()
	keys := make(map[string]struct{}, len(vectors.PythonExtraction))
	for _, v := range vectors.PythonExtraction {
		requireKeyPrefix(t, "python_extraction "+v.Name, v.Key, "extraction:")
		requireKeyNotPrefix(t, "python_extraction "+v.Name, v.Key, "chat:")
		if _, overlap := goKeys[v.Key]; overlap {
			t.Fatalf("python_extraction %s key %q also appears in go_chat", v.Name, v.Key)
		}
		keys[v.Key] = struct{}{}
	}
	return keys
}

func requireKeySetsDisjoint(t *testing.T, goKeys, pythonKeys map[string]struct{}) {
	t.Helper()
	for key := range goKeys {
		if _, overlap := pythonKeys[key]; overlap {
			t.Fatalf("go_chat key %q also appears in python_extraction", key)
		}
	}
}

func requirePythonSessionGoKey(t *testing.T, vector pythonExtractionVector) {
	t.Helper()
	ctx := WithRequestID(context.Background(), vector.SessionID)
	got := budgetReservationKey(ctx)
	want := "chat:" + vector.SessionID
	if got != want {
		t.Fatalf("python_extraction %s: Go key = %q want %q", vector.Name, got, want)
	}
	if got == vector.Key {
		t.Fatalf("python_extraction %s: Go key %q collides with extraction key %q", vector.Name, got, vector.Key)
	}
}

func TestBudgetReservationKeyNamespaceSeparation(t *testing.T) {
	t.Parallel()
	vectors := loadReservationKeyVectors(t)

	goKeys := goChatKeySet(t, vectors)
	pythonKeys := pythonExtractionKeySet(t, vectors, goKeys)
	requireKeySetsDisjoint(t, goKeys, pythonKeys)

	// A Go request carrying a Python session UUID as its request ID resolves
	// to a chat: key and can never reach the extraction: reservation.
	for _, vector := range vectors.PythonExtraction {
		requirePythonSessionGoKey(t, vector)
	}
}
